"""The player's hand and the next spawn price, read from the il2cpp heap.

The board reader proves that runtime il2cpp reflection works on this build; the
signals reader proved that a ``GameScreen`` can be found once per match and then
read for a few pointer reads per tick.  This module adds the two facts the merge
planner still guesses from the deck image:

    GameScreen._playerViews[i]._playerHand         PlayerHandView
      -> _playerHandUIController                   PlayerHandUIController
        -> _strategies[0]                          PlayerHandDefaultStrategy
          -> <Sprite[5]>                            the five hand icons in slot order
          -> <PlayerHandPawn[]/List> (when present) level + ascension per slot

    PlayerView._spawnButton                        SpawnButtonView
      -> _costText                                 TMP label ("120", "1 030", "—")
      -> <Nullable<int>>                           the same price, unchecked fallback
      -> _button                                   Button/Selectable

What is **verified** on the live client (build 2026-10):

- the chain from ``PlayerView`` to the strategy and to a ``Sprite[5]`` resolves;
- the sprite native names are ``PawnWitchDoctor_icon``, ``PawnWitch_icon``,
  ``PawnMasterDial_icon``, ``PawnMageCold_icon``, ``PawnPriestess_icon`` for the
  configured deck, and ``game.units.slug_from_animation`` turns those into
  ``shaman, witch, clock, coldmage, priestess`` -- exactly ``config.json``'s
  ``deck_units``.  That is the slot -> unit mapping used here;
- the spawn price is the text in ``SpawnButtonView._costText``; a nullable int
  field mirrored it ("120", "1030", "1170" were seen live);
- ``Selectable.m_Interactable`` is **not** a mana gate: it stayed ``True`` while
  the price was above the current mana, so it is only used as a hard veto.

What is **not verified yet** (the game was between matches while this module was
written; no live ``PlayerHandPawn`` existed to inspect):

- which container orders the ``PlayerHandPawn`` objects.  When an array/list of
  them is found hanging off the hand or the strategy, its order is used and
  levels are attached; otherwise the slots still carry their verified unit
  names and ``level``/``ascension`` stay ``None``;
- that ``PlayerHandPawn.Fraction.Id`` equals a ``PawnConfig`` id field.  A
  bounded, optional id -> slug lookup is attempted only when no ordered
  container is found; a miss leaves the slot name from the sprite, never a
  guess;
- the true "can spawn" condition.  It is reported as ``False`` only when the
  button says "not interactable"; otherwise ``mana >= cost`` is used as an
  honest lower bound (basis ``"mana>=cost"``), or ``None`` with basis
  ``"unknown"`` when either number is missing.  Game rules can still refuse a
  spawn that this reports as possible, hence the raw values are exposed too.

Robustness rules copied from the board/signals readers: every pointer is range
checked, every walk is capped, ``read()`` never scans the heap on the calling
thread (a background thread discovers the screen once per match) and nothing in
this module writes to the game process.

Entry points:

    HandReader(ic).read(board_live=True)   -> Optional[HandSnapshot]
    HandReader(ic).discover_now()          -> Optional[HandSnapshot] (one-shot)
    HandReader(ic).status()                -> diagnostic dict
    parse_cost_text("1 200")               -> 1200
    slug_from_sprite("PawnMageCold_icon")  -> "coldmage"
    derive_can_spawn(...)                  -> (Optional[bool], basis)
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field as dc_field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from game.units import DISPLAY_NAMES, slug_from_animation
from memory.il2cpp import Field, Klass
from memory.unity import is_live, spec as unity_spec
from memory.winmem import proc_handle

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

logger = logging.getLogger(__name__)

# Class and field *names*.  The offsets are resolved through il2cpp's own field
# tables at discovery time; a patch that moves a field does not break the names.
HAND_DEFAULTS: Dict[str, str] = {
    "player_view_class": "PlayerView",
    "player_view_namespace": "Random.Game.View",
    "player_hand_field": "_playerHand",
    "hand_view_class": "PlayerHandView",
    "hand_pawn_class": "PlayerHandPawn",
    "spawn_button_field": "_spawnButton",
    "spawn_cost_field": "_costText",
}

# The same screen names `memory/signals.py` uses.  Kept here as well so this
# module has no import-time dependency on the signals reader.
SIGNAL_DEFAULTS: Dict[str, str] = {
    "screen_class": "GameScreen",
    "screen_namespace": "Random.Game.View",
    "screen_players": "_playerViews",
    "screen_overlay": "_gameOverlayView",
    "player_nickname": "_nicknameText",
    "player_mana": "_mpText",
    "overlay_wave_view": "_waveView",
    "wave_text": "_waveText",
}

SCAN_COOLDOWN_SEC = 30.0
RETRY_AFTER_FAILED_SCAN_SEC = 3.0
MAX_SCAN_INSTANCES = 4096
MAX_WALK_DEPTH = 4
MAX_WALK_BUDGET = 600
MAX_PAWN_CONFIG_INSTANCES = 2048
MAX_PAWN_CONFIG_READS = 6000

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF
_INT_LIMIT = 1_000_000_000

_COST_CLEAN = re.compile(r"[^\d]+")
_INT_RE = re.compile(r"\d+")
_PAWN_KEY_RE = re.compile(r"^pawn_([A-Za-z0-9_]+)_name$")

# Best-effort offsets, used only when a field name is missing from the build.
_LEVEL_OFF = 0x10
_ASCENSION_OFF = 0x20
_FRACTION_OFF = 0x30
_CONFIG_ID_OFF = 0x10
_SPRITE_NATIVE_OFF = 0x10
_SPRITE_NAME_OFF = 0x20
_NAME_SCAN_END = 0x60


# --------------------------------------------------------------------- helpers
def _plausible_ptr(value: Optional[int]) -> bool:
    return bool(value) and _PTR_MIN < int(value) < _PTR_MAX


def parse_cost_text(text: Any) -> Optional[int]:
    """Price out of a TMP label: ``"120"``, ``"1 200"``, ``"1,030"`` -> int.

    ``"—"`` / an empty label means "no price right now" and returns ``None`` --
    the hand can be empty or the button can be hidden.  More than nine digits is
    treated as garbage, not as a price.
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    digits = _COST_CLEAN.sub("", raw)
    if not digits or len(digits) > 9:
        return None
    try:
        return int(digits)
    except ValueError:  # pragma: no cover - the regex already guarantees digits
        return None


def slug_from_key(key: Any) -> str:
    """``"pawn_engineer_name"`` -> ``"engineer"``, the project's unit id.

    A localisation key is not a sprite name: ``slug_from_sprite`` strips an
    ``_icon`` suffix and expects the prefab spelling, so feeding it
    ``pawn_mage_cold_name`` always produced ``""`` and the PawnConfig mapping
    silently never matched.  Underscores are word separators here, so they are
    removed before the shared alias table is consulted.
    """
    text = str(key or "").strip()
    match = _PAWN_KEY_RE.match(text)
    if not match:
        return ""
    stem = re.sub(r"[^A-Za-z0-9]", "", match.group(1))
    if not stem:
        return ""
    return slug_from_animation("Pawn" + stem)


def slug_from_sprite(name: Any) -> str:
    """``"PawnWitchDoctor_icon"`` -> ``"shaman"``, the project's unit id.

    The client names its hand sprites after the pawn prefab plus ``_icon``,
    which is exactly what ``game.units.slug_from_animation`` understands.  The
    aliases (``witchdoctor`` -> ``shaman``, ``masterdial`` -> ``clock``,
    ``magecold`` -> ``coldmage``) live there and are shared with the CV side.
    """
    text = str(name or "").strip()
    if not text:
        return ""
    text = re.sub(r"\s*\(clone\)\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"_icon$", "", text, flags=re.IGNORECASE)
    return slug_from_animation(text)


def display_name_for(slug: str) -> str:
    """Human label for a slug, or the slug itself when it is not in the table."""
    key = str(slug or "").strip()
    if not key:
        return ""
    return DISPLAY_NAMES.get(key) or key.title()


def derive_can_spawn(
    button_interactable: Optional[bool],
    mana: Optional[int],
    spawn_cost: Optional[int],
) -> Tuple[Optional[bool], str]:
    """Best honest answer to "can I place a pawn now?".

    A disabled button is a real veto, so it wins.  Otherwise the price is
    compared with the mana label.  The comparison is *not* the game's own rule
    (there can be board/state restrictions), so the caller gets the basis string
    and the raw numbers to judge.  ``None`` means "not enough information".
    """
    if button_interactable is False:
        return False, "button"
    if mana is not None and spawn_cost is not None:
        return mana >= spawn_cost, "mana>=cost"
    return None, "unknown"


# ---------------------------------------------------------------------- data
@dataclass(frozen=True)
class HandSlot:
    """One card in the hand, in the client's own slot order (0 = leftmost)."""

    index: int
    raw_id: int = 0
    slug: str = ""
    display_name: str = ""
    level: Optional[int] = None
    ascension: Optional[int] = None
    address: int = 0
    sprite: str = ""
    # How the name/metadata was attached:
    #   sprite     - name from the verified hand sprite, no pawn object matched
    #   order      - name from the sprite + level from an ordered pawn container
    #   config-id  - pawn matched through the (unverified) PawnConfig id map
    #   none       - nothing but an address
    match: str = "none"

    def line(self) -> str:
        name = self.display_name or self.slug or "?"
        tag = f" ({self.slug})" if self.slug and self.display_name.lower() != self.slug.lower() else ""
        return (
            f"{self.index + 1}. {name}{tag}  "
            f"lvl={'?' if self.level is None else self.level}  "
            f"asc={'?' if self.ascension is None else self.ascension}  "
            f"id={('0x%X' % self.raw_id) if self.raw_id else '-'}  [{self.match}]"
        )

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "slug": self.slug,
            "display_name": self.display_name,
            "level": self.level,
            "ascension": self.ascension,
            "raw_id": self.raw_id,
            "address": self.address,
            "sprite": self.sprite,
            "match": self.match,
        }


@dataclass(frozen=True)
class HandSnapshot:
    """One cheap read of the hand, spawn price and readiness.

    ``fresh()`` follows ``MatchSignals``: the caller decides whether a snapshot
    is still current.  Addresses are kept so the probe tool can walk the exact
    objects the snapshot came from.
    """

    slots: Tuple[HandSlot, ...] = ()
    spawn_cost: Optional[int] = None
    can_spawn: Optional[bool] = None
    can_spawn_basis: str = "unknown"
    cost_text: str = ""
    mana: Optional[int] = None
    button_interactable: Optional[bool] = None
    spawn_state: Optional[int] = None
    screen: int = 0
    player: int = 0
    hand: int = 0
    spawn_button: int = 0
    strategy: int = 0
    player_name: str = ""
    note: str = ""
    stamp: float = 0.0

    def fresh(self, max_age: float = 1.5) -> bool:
        return (time.monotonic() - self.stamp) <= max_age

    def slot(self, slug: str) -> Optional[HandSlot]:
        key = str(slug or "").strip().lower()
        for slot in self.slots:
            if slot.slug.lower() == key:
                return slot
        return None

    def unit_slugs(self) -> Tuple[str, ...]:
        return tuple(s.slug for s in self.slots if s.slug)

    def to_dict(self) -> dict:
        return {
            "slots": [s.to_dict() for s in self.slots],
            "slugs": list(self.unit_slugs()),
            "spawn_cost": self.spawn_cost,
            "can_spawn": self.can_spawn,
            "can_spawn_basis": self.can_spawn_basis,
            "cost_text": self.cost_text,
            "mana": self.mana,
            "button_interactable": self.button_interactable,
            "spawn_state": self.spawn_state,
            "screen": self.screen,
            "player": self.player,
            "hand": self.hand,
            "spawn_button": self.spawn_button,
            "strategy": self.strategy,
            "player_name": self.player_name,
            "note": self.note,
        }


@dataclass
class _PawnData:
    address: int
    raw_id: int = 0
    level: Optional[int] = None
    ascension: Optional[int] = None
    slug: str = ""


@dataclass
class _Cache:
    """Addresses and resolved offsets for the running match."""

    screen: int = 0
    player: int = 0
    hand: int = 0
    controller: int = 0
    strategy: int = 0
    spawn_button: int = 0
    icons: Tuple[int, ...] = ()
    icon_names: Tuple[str, ...] = ()
    icon_slugs: Tuple[str, ...] = ()
    pawns: Tuple[int, ...] = ()
    ordered_pawns: bool = False
    id_slugs: Dict[int, str] = dc_field(default_factory=dict)
    player_name: str = ""

    players_off: int = 0
    overlay_off: int = 0
    wave_view_off: int = 0
    wave_text_off: int = 0

    nickname_off: int = 0
    mana_off: int = 0
    hand_off: int = 0
    spawn_button_off: int = 0
    controller_off: int = 0
    strategies_off: int = 0
    cost_text_off: int = 0
    cost_nullable_off: int = 0
    state_nullable_off: int = 0
    interactive_off: int = 0
    interactive_obj: int = 0

    pawn_level_off: int = _LEVEL_OFF
    pawn_ascension_off: int = _ASCENSION_OFF
    pawn_fraction_off: int = _FRACTION_OFF


# --------------------------------------------------------------------- reader
class HandReader:
    """Cached hand/spawn reader with one background heap scan per match."""

    def __init__(
        self,
        ic: Any,
        cfg: Optional[Dict[str, Any]] = None,
        player_name: str = "",
        deck_units: Optional[Sequence[str]] = None,
        *,
        resolve_ids: bool = True,
    ):
        self.ic = ic
        raw = dict(cfg or {})
        hand_part = raw.get("hand") if isinstance(raw.get("hand"), dict) else raw
        signal_part = raw.get("signals") if isinstance(raw.get("signals"), dict) else {}

        self.cfg = dict(HAND_DEFAULTS)
        for key in HAND_DEFAULTS:
            value = (hand_part or {}).get(key)
            if isinstance(value, str) and value.strip():
                self.cfg[key] = value.strip()

        self.scfg = dict(SIGNAL_DEFAULTS)
        for key in SIGNAL_DEFAULTS:
            value = (signal_part or {}).get(key)
            if isinstance(value, str) and value.strip():
                self.scfg[key] = value.strip()

        # Native-layout offsets ("unity" block) are read from the whole config,
        # not from its "signals" part.
        self._ucfg = raw

        name = str(player_name or raw.get("player_name") or "").strip()
        if name.lower() in ("auto", "*"):
            name = ""
        self.player_name = name
        deck = deck_units if deck_units is not None else raw.get("deck_units")
        self.deck_units = tuple(str(u).strip().lower() for u in (deck or []) if str(u).strip())
        self.resolve_ids = bool(resolve_ids)

        self._lock = threading.Lock()
        self._cache: Optional[_Cache] = None
        self._discovering = False
        self._last_scan = 0.0
        self._next_attempt = 0.0
        self._field_tables: Dict[Tuple[int, bool], Dict[str, Field]] = {}
        self._text_member: Dict[str, Any] = {}
        self._rust_session = None
        self._rust_handle = 0

        self.scans = 0
        self.scan_ms = 0.0
        self.error = ""

    # ---------------------------------------------------------------- helpers
    def _table(self, klass: Klass, inherited: bool = False) -> Dict[str, Field]:
        key = (klass.address, bool(inherited))
        table = self._field_tables.get(key)
        if table is not None:
            return table
        table = {}
        try:
            if inherited:
                source = self.ic.all_fields(klass)
            else:
                source = [(klass, f) for f in self.ic.fields(klass)]
        except Exception:
            source = []
        for _owner, f in source:
            table.setdefault(f.name, f)
        self._field_tables[key] = table
        return table

    def _field(self, klass: Optional[Klass], name: str, inherited: bool = True) -> Optional[Field]:
        if klass is None or not name:
            return None
        return self._table(klass, inherited).get(name)

    def _class(self, addr: int) -> Optional[Klass]:
        if not _plausible_ptr(addr):
            return None
        try:
            return self.ic.class_of(addr)
        except Exception:
            return None

    def _u64(self, addr: int) -> int:
        if not _plausible_ptr(addr):
            return 0
        try:
            value = self.ic.p.u64(addr)
        except Exception:
            return 0
        return int(value) if value else 0

    def _u32(self, addr: int) -> Optional[int]:
        if not _plausible_ptr(addr):
            return None
        try:
            value = self.ic.p.u32(addr)
        except Exception:
            return None
        return int(value) if value is not None else None

    def _i32(self, addr: int) -> Optional[int]:
        if not _plausible_ptr(addr):
            return None
        try:
            value = self.ic.p.i32(addr)
        except Exception:
            return None
        return int(value) if value is not None else None

    def _u8(self, addr: int) -> Optional[int]:
        if not _plausible_ptr(addr):
            return None
        try:
            raw = self.ic.p.read(addr, 1)
        except Exception:
            return None
        return raw[0] if raw else None

    def _array(self, addr: int) -> List[int]:
        if not _plausible_ptr(addr):
            return []
        try:
            if self.ic.array_len(addr) <= 0:
                return []
            return list(self.ic.array(addr))
        except Exception:
            return []

    def _class_name(self, addr: int) -> str:
        klass = self._class(addr)
        return klass.name if klass is not None else ""

    def ptr(self, obj: int, offset: int) -> int:
        return self._u64(obj + offset) if obj else 0

    def text_of(self, obj: int, depth: int = 2) -> str:
        """TMP text of a label, allowing one ``_text`` wrapper level.

        Same rule as ``memory/signals.py``: ``m_text`` lives on a base class, so
        the inherited field table is searched; a ``NicknameComponent``-style
        wrapper exposes its TMP child as ``_text``.
        """
        if not _plausible_ptr(obj) or depth <= 0:
            return ""
        klass = self._class(obj)
        if klass is None:
            return ""
        member = self._text_member.get(klass.name)
        if member is None:
            member = self._field(klass, "m_text", inherited=True)
            if member is None and depth > 1:
                member = self._field(klass, "_text", inherited=False)
            self._text_member[klass.name] = member if member is not None else False
        if member is False or member is None:
            return ""
        if member.name == "_text":
            return self.text_of(self._u64(obj + member.offset), depth - 1)
        try:
            return self.ic.read_field_string(obj, member) or ""
        except Exception:
            return ""

    @staticmethod
    def _first_int(text: str) -> Optional[int]:
        match = _INT_RE.search(str(text or ""))
        return int(match.group(0)) if match else None

    # -------------------------------------------------------------- the screen
    def _players(self, screen: int) -> Optional[List[int]]:
        klass = self._class(screen)
        if klass is None or klass.name != self.scfg["screen_class"]:
            return None
        f = self._field(klass, self.scfg["screen_players"])
        if f is None:
            return None
        arr = self._u64(screen + f.offset)
        if not _plausible_ptr(arr):
            return None
        try:
            if self.ic.array_len(arr) != 2:
                return None
            players = list(self.ic.array(arr))
        except Exception:
            return None
        if len(players) != 2 or not all(_plausible_ptr(p) and self._class(p) for p in players):
            return None
        return players

    def _screen_live(self, screen: int) -> bool:
        """A running match: active native object *and* a non-empty wave label.

        The wave label alone is not enough - a destroyed `GameScreen` keeps its
        last text forever and once won a scan with a frozen mana.  Both checks
        stay: the label separates a running match from an idle menu that still
        has a live screen object.
        """
        return is_live(self.ic, screen, self._ucfg) and bool(self._wave_text(screen))

    def _wave_text(self, screen: int) -> str:
        klass = self._class(screen)
        if klass is None:
            return ""
        f = self._field(klass, self.scfg["screen_overlay"])
        overlay = self._u64(screen + f.offset) if f else 0
        ok = self._class(overlay)
        if ok is None:
            return ""
        f = self._field(ok, self.scfg["overlay_wave_view"])
        wave_view = self._u64(overlay + f.offset) if f else 0
        wk = self._class(wave_view)
        if wk is None:
            return ""
        f = self._field(wk, self.scfg["wave_text"])
        return self.text_of(self._u64(wave_view + f.offset)) if f else ""

    def _nickname(self, player: int, offset: int = 0) -> str:
        if not offset:
            klass = self._class(player)
            f = self._field(klass, self.scfg["player_nickname"])
            offset = f.offset if f else 0
        return self.text_of(self._u64(player + offset)).strip() if offset else ""

    def _mana(self, player: int, offset: int = 0) -> Optional[int]:
        if not offset:
            klass = self._class(player)
            f = self._field(klass, self.scfg["player_mana"])
            offset = f.offset if f else 0
        if not offset:
            return None
        return self._first_int(self.text_of(self._u64(player + offset)))

    # ------------------------------------------------------------ object walks
    def _sprite_name(self, sprite: int) -> str:
        """Native sprite name (``PawnMageCold_icon``) from a UnityEngine.Sprite.

        Layout used by the board reader for prefab names: managed object -> native
        object at +0x10, then a char* name inside the native object.  The exact
        field moves between Unity versions, so a few plausible slots are tried
        instead of trusting one offset.
        """
        native = self._u64(sprite + _SPRITE_NATIVE_OFF)
        if not _plausible_ptr(native):
            return ""
        try:
            for off in range(_SPRITE_NAME_OFF, _NAME_SCAN_END, 8):
                name_ptr = self.ic.p.u64(native + off)
                if not _plausible_ptr(name_ptr):
                    continue
                raw = self.ic.p.cstr(name_ptr, 64)
                if raw and all(32 <= ord(ch) < 127 for ch in raw):
                    return raw
        except Exception:
            return ""
        return ""

    def _sprite_array(self, obj: int) -> Tuple[int, Tuple[int, ...]]:
        """(field offset, sprite objects) of the hand icon array on `obj`."""
        klass = self._class(obj)
        if klass is None:
            return 0, ()
        try:
            fields = list(self._table(klass, inherited=True).values())
        except Exception:
            return 0, ()
        for f in fields:
            if f.offset < 0x10:
                continue
            arr = self._u64(obj + f.offset)
            if not _plausible_ptr(arr):
                continue
            items = self._array(arr)
            if not items:
                continue
            element = self._class(items[0])
            if element is not None and element.name == "Sprite":
                return f.offset, tuple(items)
        return 0, ()

    def _items_array(self, obj: int) -> List[int]:
        """Elements of an array, or of a ``List<T>`` (``_items`` at +0x10)."""
        items = self._array(obj)
        if items:
            return items
        klass = self._class(obj)
        if klass is None or "List" not in klass.name:
            return []
        return self._array(self._u64(obj + 0x10))

    def _pawn_array(self, obj: int, wanted: str) -> Tuple[int, Tuple[int, ...]]:
        """(field offset, ordered hand pawns) when the object holds such a list."""
        klass = self._class(obj)
        if klass is None:
            return 0, ()
        try:
            fields = list(self._table(klass, inherited=True).values())
        except Exception:
            return 0, ()
        for f in fields:
            if f.offset < 0x10:
                continue
            ptr = self._u64(obj + f.offset)
            if not _plausible_ptr(ptr):
                continue
            items = self._items_array(ptr)
            if len(items) < 2:
                continue
            first = self._class(items[0])
            if first is not None and first.name == wanted:
                return f.offset, tuple(items)
        return 0, ()

    def _walk_pawns(self, roots: Sequence[int], wanted: str) -> Tuple[Tuple[int, ...], bool]:
        """(pawns, ordered) -- an ordered container is preferred over a BFS.

        The BFS is bounded (depth 4, 600 pointer reads) and only accepts objects
        whose class name is exactly `wanted`.  It runs on the discovery thread,
        never inside `read()`.
        """
        for root in roots:
            if not _plausible_ptr(root):
                continue
            _off, items = self._pawn_array(root, wanted)
            if items:
                return items, True

        found: List[int] = []
        seen = set()
        queue: List[Tuple[int, int]] = [(r, 0) for r in roots if _plausible_ptr(r)]
        budget = MAX_WALK_BUDGET
        while queue and budget > 0:
            obj, depth = queue.pop(0)
            if obj in seen:
                continue
            seen.add(obj)
            klass = self._class(obj)
            if klass is None:
                continue
            if klass.name == wanted:
                if obj not in found:
                    found.append(obj)
                continue
            if depth >= MAX_WALK_DEPTH:
                continue
            try:
                fields = list(self._table(klass, inherited=True).values())
            except Exception:
                continue
            for f in fields:
                if f.offset < 0x10 or f.offset > 0x400:
                    continue
                if budget <= 0:
                    break
                budget -= 1
                ptr = self._u64(obj + f.offset)
                if not _plausible_ptr(ptr) or ptr in seen:
                    continue
                target = self._class(ptr)
                if target is None:
                    continue
                if target.name == wanted:
                    if ptr not in found:
                        found.append(ptr)
                    continue
                if "[]" in target.name or "List" in target.name or "Dictionary" in target.name:
                    for item in self._items_array(ptr):
                        if self._class_name(item) == wanted and item not in found:
                            found.append(item)
                    continue
                if len(queue) < 200:
                    queue.append((ptr, depth + 1))
        return tuple(found), False

    # --------------------------------------------------------------- hand chain
    def _hand_chain(self, player: int) -> Optional[Dict[str, Any]]:
        """Resolve PlayerView -> hand -> controller -> strategy -> icons."""
        pklass = self._class(player)
        if pklass is None:
            return None
        f_hand = self._field(pklass, self.cfg["player_hand_field"])
        if f_hand is None:
            return None
        hand = self._u64(player + f_hand.offset)
        hklass = self._class(hand)
        if hklass is None or hklass.name != self.cfg["hand_view_class"]:
            return None

        controller = 0
        f = (
            self._field(hklass, "_playerHandUIController")
            or self._field(hklass, "_controller")
            or self._field(hklass, "_handController")
        )
        if f is not None:
            controller = self._u64(hand + f.offset)
        cklass = self._class(controller)
        if cklass is None:
            # A build without the controller still exposes the icons somewhere
            # on the hand view; the strategy is simply unknown then.
            off, icons = self._sprite_array(hand)
            return {
                "hand": hand,
                "controller": 0,
                "strategy": 0,
                "icons": icons,
                "controller_off": 0,
                "strategies_off": 0,
                "icons_off": off,
            }

        f_strategies = self._field(cklass, "_strategies")
        strategies_off = f_strategies.offset if f_strategies else 0
        strategy = 0
        if f_strategies is not None:
            arr = self._u64(controller + strategies_off)
            for item in self._array(arr):
                klass = self._class(item)
                if klass is not None and "Strategy" in klass.name:
                    strategy = item
                    break

        icons_off = 0
        icons: Tuple[int, ...] = ()
        if strategy:
            icons_off, icons = self._sprite_array(strategy)
        if not icons:
            icons_off, icons = self._sprite_array(hand)
        return {
            "hand": hand,
            "controller": controller,
            "strategy": strategy,
            "icons": icons,
            "controller_off": f.offset if f is not None else 0,
            "strategies_off": strategies_off,
            "icons_off": icons_off,
        }

    # ----------------------------------------------------------- pawn metadata
    def _pawn_offsets(self, pawns: Sequence[int]) -> Tuple[int, int, int]:
        """Level/AscensionRank/Fraction offsets, by name when available."""
        for pawn in pawns:
            klass = self._class(pawn)
            if klass is None or klass.name != self.cfg["hand_pawn_class"]:
                continue
            table = self._table(klass, inherited=True)
            level = table.get("Level")
            ascension = table.get("AscensionRank")
            fraction = table.get("Fraction")
            return (
                level.offset if level else _LEVEL_OFF,
                ascension.offset if ascension else _ASCENSION_OFF,
                fraction.offset if fraction else _FRACTION_OFF,
            )
        return _LEVEL_OFF, _ASCENSION_OFF, _FRACTION_OFF

    @staticmethod
    def _sane_int(value: Optional[int], limit: int) -> Optional[int]:
        if value is None or value < 0 or value > limit:
            return None
        return int(value)

    def _pawn_data(self, pawn: int, cache: _Cache) -> _PawnData:
        data = _PawnData(address=pawn)
        if self._class_name(pawn) != self.cfg["hand_pawn_class"]:
            return data
        # The value types are opaque to reflection; the first int of each is the
        # best available reading and is clamped so garbage stays None.
        data.level = self._sane_int(self._i32(pawn + cache.pawn_level_off), 999)
        data.ascension = self._sane_int(self._i32(pawn + cache.pawn_ascension_off), 99)
        fraction = self._u64(pawn + cache.pawn_fraction_off)
        if _plausible_ptr(fraction):
            raw = self._u32(fraction + _CONFIG_ID_OFF)
            data.raw_id = int(raw or 0)
        data.slug = cache.id_slugs.get(data.raw_id, "") if data.raw_id else ""
        return data

    def _pawn_config_slugs(self, wanted: Sequence[int]) -> Dict[int, str]:
        """Best-effort ``fraction id -> unit slug`` from `PawnConfig` objects.

        The id field is obfuscated per build, so every numeric field of a config
        is considered and only values that hit a wanted hand id are kept.  The
        unit name comes from the config's localisation key
        (``pawn_engineer_name``), which `slug_from_sprite` understands.  This is
        an *unverified* mapping: a miss returns an empty dict and callers must
        keep the sprite-derived name instead of guessing.
        """
        wanted_set = {int(v) for v in wanted if v}
        if not self.resolve_ids or not wanted_set:
            return {}
        try:
            klass = self.ic.find_class("PawnConfig")
        except Exception:
            klass = None
        if klass is None:
            return {}
        try:
            fields = [f for _o, f in self.ic.all_fields(klass) if f.offset >= 0x10]
        except Exception:
            return {}
        if not fields:
            return {}
        fields = fields[:24]
        if _HAVE_RR_CORE:
            h_val = proc_handle(self.ic)
            if h_val:
                try:
                    addrs = list(self.ic.instances(klass, limit=MAX_PAWN_CONFIG_INSTANCES))
                    pairs = rr_core.batch_read_pawn_configs_py(
                        h_val,
                        addrs,
                        klass.name,
                        [int(f.offset) for f in fields],
                        list(wanted_set),
                        MAX_PAWN_CONFIG_READS,
                    )
                    out_rust: Dict[int, str] = {}
                    for val, key_text in pairs:
                        slug = slug_from_key(key_text)
                        if slug:
                            out_rust[int(val)] = slug
                    return out_rust
                except Exception:
                    pass
        out: Dict[int, str] = {}
        reads = 0
        try:
            addrs = list(self.ic.instances(klass, limit=MAX_PAWN_CONFIG_INSTANCES))
        except Exception:
            return {}
        for addr in addrs:
            if reads >= MAX_PAWN_CONFIG_READS or len(out) >= len(wanted_set):
                break
            if self._class_name(addr) != klass.name:
                continue
            slug = ""
            for f in fields:
                reads += 1
                ptr = self._u64(addr + f.offset)
                if not _plausible_ptr(ptr):
                    continue
                try:
                    text = self.ic.read_string(ptr, 64) or ""
                except Exception:
                    continue
                if _PAWN_KEY_RE.match(text):
                    slug = slug_from_key(text)
                    break
            if not slug:
                continue
            for f in fields:
                if reads >= MAX_PAWN_CONFIG_READS:
                    break
                reads += 1
                value = self._u32(addr + f.offset)
                if value in wanted_set:
                    out[int(value)] = slug
        return out

    # ------------------------------------------------------------ spawn button
    def _spawn_fields(self, button: int) -> Tuple[int, int, int, int, int]:
        """(cost text off, nullable cost, nullable state, interactable off, object)."""
        klass = self._class(button)
        if klass is None:
            return 0, 0, 0, 0, 0
        cost_text = self._field(klass, self.cfg["spawn_cost_field"])
        cost_nullable = self._field(klass, "HPXP", inherited=True)
        state_nullable = self._field(klass, "HPXD", inherited=True)

        interactive_off = 0
        button_field = self._field(klass, "_button")
        target = self._u64(button + button_field.offset) if button_field else 0
        target_klass = self._class(target)
        f = self._field(target_klass, "m_Interactable", inherited=True)
        if f is not None:
            interactive_off = f.offset
        return (
            cost_text.offset if cost_text else 0,
            cost_nullable.offset if cost_nullable else 0,
            state_nullable.offset if state_nullable else 0,
            interactive_off,
            target if target_klass is not None else 0,
        )

    def _nullable_int(self, obj: int, offset: int) -> Optional[int]:
        """``Nullable<int>``: hasValue byte at +0, value int32 at +4."""
        if not offset or not _plausible_ptr(obj):
            return None
        if not self._u8(obj + offset):
            return None
        return self._sane_int(self._i32(obj + offset + 4), _INT_LIMIT)

    def _cost_text(self, button: int, offset: int) -> str:
        if not offset or not _plausible_ptr(button):
            return ""
        return self.text_of(self._u64(button + offset)).strip()

    # --------------------------------------------------------------- discovery
    def _screen_offsets(self, screen: int, cache: _Cache) -> None:
        klass = self._class(screen)
        if klass is None:
            return
        f = self._field(klass, self.scfg["screen_players"])
        cache.players_off = f.offset if f else 0
        f = self._field(klass, self.scfg["screen_overlay"])
        cache.overlay_off = f.offset if f else 0
        overlay = self._u64(screen + cache.overlay_off) if cache.overlay_off else 0
        oklass = self._class(overlay)
        f = self._field(oklass, self.scfg["overlay_wave_view"])
        cache.wave_view_off = f.offset if f else 0
        wave_view = self._u64(overlay + cache.wave_view_off) if cache.wave_view_off else 0
        wklass = self._class(wave_view)
        f = self._field(wklass, self.scfg["wave_text"])
        cache.wave_text_off = f.offset if f else 0

    def _choose_player(self, players: Sequence[int], nickname_off: int) -> int:
        if self.player_name:
            needle = self.player_name.strip().lower()
            for i, player in enumerate(players):
                if needle and needle in self._nickname(player, nickname_off).lower():
                    return i
        if self.deck_units:
            wanted = set(self.deck_units)
            best_index = -1
            best_score = 0
            for i, player in enumerate(players):
                chain = self._hand_chain(player)
                if not chain:
                    continue
                slugs = {slug_from_sprite(self._sprite_name(s)) for s in chain["icons"]}
                score = len((slugs - {""}) & wanted)
                if score > best_score:
                    best_score, best_index = score, i
            if best_score >= 2:
                return best_index
        if self.player_name:
            # The nickname is configured but has not rendered yet (first
            # seconds of a match).  Guessing player[0] is the *opponent* on
            # this build, which would make the bot spawn from the enemy hand
            # and read the enemy mana.  Report "not resolved" and retry.
            return -1
        return 0

    def _scan_screen(self, screen: int, require_live: bool) -> Optional[_Cache]:
        players = self._players(screen)
        if players is None:
            return None
        if require_live and not self._screen_live(screen):
            return None

        cache = _Cache(screen=screen)
        self._screen_offsets(screen, cache)

        pklass = self._class(players[0])
        f = self._field(pklass, self.scfg["player_nickname"])
        cache.nickname_off = f.offset if f else 0
        f = self._field(pklass, self.scfg["player_mana"])
        cache.mana_off = f.offset if f else 0
        f = self._field(pklass, self.cfg["player_hand_field"])
        cache.hand_off = f.offset if f else 0
        f = self._field(pklass, self.cfg["spawn_button_field"])
        cache.spawn_button_off = f.offset if f else 0

        mine = self._choose_player(players, cache.nickname_off)
        if mine < 0:
            # Discovery is retried by the caller; do not cache a guess.
            return None
        player = players[mine]
        cache.player = player
        cache.player_name = self._nickname(player, cache.nickname_off)

        if cache.spawn_button_off:
            button = self._u64(player + cache.spawn_button_off)
            if self._class(button) is not None:
                cache.spawn_button = button
                (
                    cache.cost_text_off,
                    cache.cost_nullable_off,
                    cache.state_nullable_off,
                    cache.interactive_off,
                    cache.interactive_obj,
                ) = self._spawn_fields(button)

        chain = self._hand_chain(player)
        if chain is None:
            if require_live:
                return None
            return cache
        cache.hand = chain["hand"]
        cache.controller = chain["controller"]
        cache.strategy = chain["strategy"]
        cache.controller_off = chain["controller_off"]
        cache.strategies_off = chain["strategies_off"]
        cache.icons = chain["icons"]
        # Sprite names are content, not offsets: read them once here so the
        # live ``read()`` stays at a few pointer reads and never pays for five
        # native-object walks per tick.
        cache.icon_names = tuple(self._sprite_name(s) for s in cache.icons)
        cache.icon_slugs = tuple(slug_from_sprite(n) for n in cache.icon_names)

        roots = [cache.strategy, cache.hand, cache.controller]
        cache.pawns, cache.ordered_pawns = self._walk_pawns(roots, self.cfg["hand_pawn_class"])
        if cache.pawns:
            (
                cache.pawn_level_off,
                cache.pawn_ascension_off,
                cache.pawn_fraction_off,
            ) = self._pawn_offsets(cache.pawns)
            if not cache.ordered_pawns:
                ids = []
                for pawn in cache.pawns:
                    fraction = self._u64(pawn + cache.pawn_fraction_off)
                    if _plausible_ptr(fraction):
                        value = self._u32(fraction + _CONFIG_ID_OFF)
                        if value:
                            ids.append(int(value))
                cache.id_slugs = self._pawn_config_slugs(ids)
        return cache

    def _scan(self, allow_stale: bool = False) -> Optional[_Cache]:
        """Heap pass: pick a live GameScreen and resolve its hand chain."""
        started = time.perf_counter()
        self.error = ""
        try:
            try:
                klass = self.ic.find_class(self.scfg["screen_class"], self.scfg["screen_namespace"])
            except Exception:
                klass = None
            if klass is None:
                self.error = f"class not found: {self.scfg['screen_class']}"
                return None
            candidates = []
            try:
                for addr in self.ic.instances(klass, limit=MAX_SCAN_INSTANCES):
                    if self._class_name(addr) != klass.name:
                        continue
                    cache = self._scan_screen(addr, require_live=not allow_stale)
                    if cache is not None:
                        if not allow_stale:
                            return cache
                        candidates.append(cache)
            except Exception as exc:
                self.error = str(exc)
                return None
            if allow_stale and candidates:
                # Prefer the screen with a hand over a bare prefab, then the one
                # with the non-empty wave label.
                candidates.sort(
                    key=lambda c: (bool(c.hand), bool(self._wave_text(c.screen))),
                    reverse=True,
                )
                return candidates[0]
            self.error = "no live GameScreen (not in a match)"
            return None
        finally:
            self.scan_ms = (time.perf_counter() - started) * 1000.0

    def _discover(self) -> None:
        self.scans += 1
        cache = self._scan()
        with self._lock:
            self._cache = cache
            self._discovering = False
            if cache is None:
                # A scan started while the match was still loading used to
                # block retries for the full 30 s cooldown.
                self._next_attempt = time.monotonic() + RETRY_AFTER_FAILED_SCAN_SEC
        if cache is not None:
            logger.info(
                "hand: GameScreen @0x%X hand @0x%X in %.0f ms",
                cache.screen,
                cache.hand,
                self.scan_ms,
            )
        else:
            logger.debug("hand: %s", self.error or "not found")

    def ensure_discovery(self) -> None:
        with self._lock:
            if self._cache is not None or self._discovering:
                return
            now = time.monotonic()
            if now < self._next_attempt:
                return
            self._discovering = True
            self._last_scan = now
            self._next_attempt = now + SCAN_COOLDOWN_SEC
        threading.Thread(target=self._discover, name="hand-scan", daemon=True).start()

    def forget(self) -> None:
        with self._lock:
            self._cache = None

    def discover_now(self, allow_stale: bool = False) -> Optional[HandSnapshot]:
        """Synchronous discovery for probe tools.  Not for the live loop."""
        self.scans += 1
        cache = self._scan(allow_stale=allow_stale)
        with self._lock:
            self._cache = cache
            self._discovering = False
        if cache is None:
            return None
        return self._compose(cache, verify_match=False, require_hand=False)

    # -------------------------------------------------------------------- read
    def _verify(self, cache: _Cache) -> bool:
        klass = self._class(cache.screen)
        if klass is None or klass.name != self.scfg["screen_class"]:
            return False
        # Cheap per-read liveness: when the match ends the native screen goes
        # away while the managed wrapper keeps the last hand/cost forever.
        if not is_live(self.ic, cache.screen, self._ucfg):
            return False
        if cache.players_off:
            arr = self._u64(cache.screen + cache.players_off)
            try:
                if not _plausible_ptr(arr) or self.ic.array_len(arr) != 2:
                    return False
                players = self.ic.array(arr)
            except Exception:
                return False
            # The screen outlives a single match: if it is reused, the cached
            # PlayerView/PlayerHandView objects belong to the *previous* match
            # and keep frozen mana/hand/cost.  Two reads prove they are still
            # the ones this screen points at.
            if cache.player and cache.player not in players:
                return False
            if cache.player and cache.hand_off and cache.hand:
                if self._u64(cache.player + cache.hand_off) != cache.hand:
                    return False
            if cache.player and cache.spawn_button_off and cache.spawn_button:
                if self._u64(cache.player + cache.spawn_button_off) != cache.spawn_button:
                    return False
        if cache.overlay_off and cache.wave_view_off and cache.wave_text_off:
            overlay = self._u64(cache.screen + cache.overlay_off)
            wave_view = self._u64(overlay + cache.wave_view_off)
            if not self.text_of(self._u64(wave_view + cache.wave_text_off)):
                return False
        return True

    def _get_rust_session(self):
        if not _HAVE_RR_CORE:
            return None
        h_val = proc_handle(self.ic)
        if not h_val:
            return None
        if self._rust_session is not None and self._rust_handle == h_val:
            return self._rust_session
        u = unity_spec(self._ucfg)
        sess = rr_core.HandSession(
            h_val,
            self.scfg["screen_class"],
            self.cfg["hand_view_class"],
            self.cfg["hand_pawn_class"],
            u["native_ptr_offset"],
            u["gameobject_offset"],
            u["active_offset"],
        )
        self._rust_session = sess
        self._rust_handle = h_val
        return sess

    def read(self, board_live: bool = False) -> Optional[HandSnapshot]:
        """Cheap read of the cached hand; never scans on the calling thread.

        ``board_live`` only decides whether a background discovery may be
        started when nothing is cached yet, exactly like `SignalReader.read`.
        """
        with self._lock:
            cache = self._cache
        if cache is None:
            if board_live:
                self.ensure_discovery()
            return None
        sess = self._get_rust_session()
        if sess is not None:
            snapshot = self._compose(cache, verify_match=True)
            if snapshot is None:
                self.forget()
                if board_live:
                    self.ensure_discovery()
            return snapshot
        if not self._verify(cache):
            self.forget()
            if board_live:
                self.ensure_discovery()
            return None
        snapshot = self._compose(cache, verify_match=False)
        if snapshot is None:
            self.forget()
            if board_live:
                self.ensure_discovery()
        return snapshot

    def _compose_slots(self, cache: _Cache, data: Sequence[_PawnData]) -> Tuple[HandSlot, ...]:
        icons = cache.icons
        names = list(cache.icon_names)
        slugs = list(cache.icon_slugs)
        if len(names) != len(icons):
            names = [self._sprite_name(s) for s in icons]
            slugs = [slug_from_sprite(n) for n in names]
        icon_slugs = slugs
        assigned: Dict[int, _PawnData] = {}
        used = set()
        if data and icons:
            if cache.ordered_pawns and len(data) == len(icons):
                for i, item in enumerate(data):
                    assigned[i] = item
                    used.add(item.address)
            else:
                for i, slug in enumerate(icon_slugs):
                    if not slug:
                        continue
                    for item in data:
                        if item.address in used:
                            continue
                        if item.slug == slug:
                            assigned[i] = item
                            used.add(item.address)
                            break

        slots: List[HandSlot] = []
        for i in range(len(icons)):
            slug = icon_slugs[i] if i < len(icon_slugs) else ""
            item = assigned.get(i)
            if item is not None and item.slug:
                slug = item.slug or slug
            sprite_name = names[i] if i < len(names) else ""
            if item is not None:
                match = "order" if cache.ordered_pawns and len(data) == len(icons) else "config-id"
            elif slug:
                match = "sprite"
            else:
                match = "none"
            slots.append(
                HandSlot(
                    index=i,
                    raw_id=item.raw_id if item is not None else 0,
                    slug=slug,
                    display_name=display_name_for(slug),
                    level=item.level if item is not None else None,
                    ascension=item.ascension if item is not None else None,
                    address=item.address if item is not None else 0,
                    sprite=sprite_name,
                    match=match,
                )
            )

        if not icons:
            for i, item in enumerate(data):
                slug = item.slug
                slots.append(
                    HandSlot(
                        index=i,
                        raw_id=item.raw_id,
                        slug=slug,
                        display_name=display_name_for(slug),
                        level=item.level,
                        ascension=item.ascension,
                        address=item.address,
                        match="config-id" if slug else "none",
                    )
                )
        return tuple(slots)

    def _compose(
        self,
        cache: _Cache,
        verify_match: bool = True,
        require_hand: bool = True,
    ) -> Optional[HandSnapshot]:
        sess = self._get_rust_session()
        if sess is not None:
            try:
                raw = sess.verify_and_compose(
                    bool(verify_match),
                    bool(require_hand),
                    int(cache.screen),
                    int(cache.player),
                    int(cache.hand),
                    int(cache.spawn_button),
                    int(cache.players_off),
                    int(cache.overlay_off),
                    int(cache.wave_view_off),
                    int(cache.wave_text_off),
                    int(cache.mana_off),
                    int(cache.hand_off),
                    int(cache.spawn_button_off),
                    int(cache.cost_text_off),
                    int(cache.cost_nullable_off),
                    int(cache.state_nullable_off),
                    int(cache.interactive_off),
                    int(cache.interactive_obj),
                    int(cache.pawn_level_off),
                    int(cache.pawn_ascension_off),
                    int(cache.pawn_fraction_off),
                    [int(p) for p in cache.pawns],
                )
                if raw is None:
                    return None
                (
                    hand_ok,
                    _button_ok,
                    cost_text,
                    cost_nullable,
                    mana_text,
                    interactive,
                    spawn_state,
                    pawn_rows,
                ) = raw
                cost = parse_cost_text(cost_text)
                if cost is None:
                    cost = cost_nullable
                mana = self._first_int(mana_text) if cache.player else None
                can_spawn, basis = derive_can_spawn(interactive, mana, cost)

                data: List[_PawnData] = []
                for p_addr, raw_id, lvl, asc in pawn_rows:
                    slug = cache.id_slugs.get(int(raw_id), "") if raw_id else ""
                    data.append(
                        _PawnData(
                            address=int(p_addr),
                            raw_id=int(raw_id),
                            level=lvl,
                            ascension=asc,
                            slug=slug,
                        )
                    )
                slots = self._compose_slots(cache, data)
                notes: List[str] = []
                if not slots:
                    notes.append("hand is empty" if hand_ok else "hand view not resolved")
                elif any(s.slug and s.level is None for s in slots):
                    notes.append("slot levels unavailable (PlayerHandPawn order not resolved)")
                if not cost_text and cost is None:
                    notes.append("spawn price not readable")

                return HandSnapshot(
                    slots=slots,
                    spawn_cost=cost,
                    can_spawn=can_spawn,
                    can_spawn_basis=basis,
                    cost_text=cost_text,
                    mana=mana,
                    button_interactable=interactive,
                    spawn_state=spawn_state,
                    screen=cache.screen,
                    player=cache.player,
                    hand=cache.hand,
                    spawn_button=cache.spawn_button,
                    strategy=cache.strategy,
                    player_name=cache.player_name,
                    note="; ".join(notes),
                    stamp=time.monotonic(),
                )
            except Exception as exc:
                logger.debug("HandSession.verify_and_compose failed, falling back: %s", exc)

        if verify_match and not self._verify(cache):
            return None

        hand_klass = self._class(cache.hand)
        if hand_klass is not None and hand_klass.name != self.cfg["hand_view_class"]:
            hand_klass = None
        button_klass = self._class(cache.spawn_button) if cache.spawn_button else None
        if require_hand and hand_klass is None and button_klass is None:
            return None

        # The cached address can be freed and reused by another class; reading
        # its "Nullable<int>" slots anyway would fabricate a spawn price.
        button_ok = button_klass is not None
        cost_text = self._cost_text(cache.spawn_button, cache.cost_text_off) if button_ok else ""
        cost = parse_cost_text(cost_text)
        if cost is None and button_ok:
            cost = self._nullable_int(cache.spawn_button, cache.cost_nullable_off)
        mana = self._mana(cache.player, cache.mana_off) if cache.player else None

        interactive: Optional[bool] = None
        if button_ok and cache.interactive_obj and cache.interactive_off:
            value = self._u8(cache.interactive_obj + cache.interactive_off)
            if value is not None:
                interactive = bool(value)
        spawn_state = (
            self._nullable_int(cache.spawn_button, cache.state_nullable_off)
            if button_ok
            else None
        )
        can_spawn, basis = derive_can_spawn(interactive, mana, cost)

        data: List[_PawnData] = []
        for pawn in cache.pawns:
            item = self._pawn_data(pawn, cache)
            if item.address:
                data.append(item)
        slots = self._compose_slots(cache, data)

        notes: List[str] = []
        if not slots:
            notes.append("hand is empty" if hand_klass is not None else "hand view not resolved")
        elif any(s.slug and s.level is None for s in slots):
            notes.append("slot levels unavailable (PlayerHandPawn order not resolved)")
        if not cost_text and cost is None:
            notes.append("spawn price not readable")

        return HandSnapshot(
            slots=slots,
            spawn_cost=cost,
            can_spawn=can_spawn,
            can_spawn_basis=basis,
            cost_text=cost_text,
            mana=mana,
            button_interactable=interactive,
            spawn_state=spawn_state,
            screen=cache.screen,
            player=cache.player,
            hand=cache.hand,
            spawn_button=cache.spawn_button,
            strategy=cache.strategy,
            player_name=cache.player_name,
            note="; ".join(notes),
            stamp=time.monotonic(),
        )

    # ------------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        with self._lock:
            cache = self._cache
            busy = self._discovering
        return {
            "screen": cache.screen if cache else 0,
            "player": cache.player if cache else 0,
            "hand": cache.hand if cache else 0,
            "controller": cache.controller if cache else 0,
            "strategy": cache.strategy if cache else 0,
            "spawn_button": cache.spawn_button if cache else 0,
            "slots": len(cache.icons) if cache else 0,
            "pawns": len(cache.pawns) if cache else 0,
            "ordered": bool(cache.ordered_pawns) if cache else False,
            "id_map": len(cache.id_slugs) if cache else 0,
            "player_name": cache.player_name if cache else "",
            "discovering": busy,
            "scans": self.scans,
            "scan_ms": self.scan_ms,
            "error": self.error,
        }

    def peek(self) -> Optional[HandSnapshot]:
        """Snapshot of the cached objects without a liveness re-check."""
        with self._lock:
            cache = self._cache
        if cache is None:
            return None
        return self._compose(cache, verify_match=False, require_hand=False)


__all__ = [
    "HandReader",
    "HandSlot",
    "HandSnapshot",
    "derive_can_spawn",
    "display_name_for",
    "parse_cost_text",
    "slug_from_key",
    "slug_from_sprite",
]
