"""Board state straight out of the game's managed heap.

No vision, no OCR, no icon sorting. The chain in this build:

    BoardSlotController   one per board cell, the debug string in `HLMZ`
                          carries "... index: N, isEffectSlot: False"
      -> _slotController  SlotController (the cell view)
           -> _mergeText  TextMeshProUGUI whose `m_text` is the merge rank "1".."7"

    PawnController        one per pawn view
      -> <HZHM>           the SlotController it currently sits on
      -> HZHB             the pawn's type id inside the current match

`offsets.json` stores class and field *names* only, never numbers: the runtime
layout is resolved through il2cpp's own reflection tables, so a game patch that
moves a field does not move us.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from memory.il2cpp import Field, Il2Cpp, Klass
from memory.winmem import Process, ProcessError, proc_handle
from game.units import slug_from_animation

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

DEFAULT_CONFIG = Path(__file__).with_name("offsets.json")

logger = logging.getLogger("BoardMemory")

_INDEX_RE = re.compile(r"index:\s*(\d+)")
_PLAYER_RE = re.compile(r"Player:\s*(.*?)\s+index:", re.S)
_EFFECT_RE = re.compile(r"isEffectSlot:\s*(\w+)")

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF


def _plausible_ptr(value: Optional[int]) -> bool:
    """A failed read returns ``None``; a garbage read can return anything."""
    return value is not None and _PTR_MIN < value < _PTR_MAX


@dataclass
class MemUnit:
    row: int
    column: int
    type_id: str
    rank: int
    upgrade: int = 1
    address: int = 0
    slot: int = 0
    # False when the merge label was missing and `rank` fell back to 1.  The
    # board still needs a number (a cell with rank 0 is "empty"), but quality
    # and decisions must know that this rank is a guess.
    rank_known: bool = True

    def to_cell(self) -> dict:
        return {
            "row": self.row,
            "column": self.column,
            "unit_type": self.type_id,
            "rank": self.rank,
            "upgrade_level": self.upgrade,
        }


@dataclass
class BoardGroup:
    """All BoardSlotController objects that belong to one board."""

    player: str
    group_id: int
    cells: Dict[int, int] = dc_field(default_factory=dict)  # index -> SlotController
    linked: bool = False
    slots: int = 0
    # The BoardSlotController objects this group was built from.  Keeping them
    # lets a live tick refresh one board (15 objects) instead of all of them.
    objects: List[int] = dc_field(default_factory=list)

    @property
    def occupied(self) -> int:
        return len(self.cells)

    def label(self) -> str:
        return f"player={self.player!r} board={self.group_id} slots={self.slots} pawns={self.occupied}"


class BoardMemory:
    def __init__(self, config: Path = DEFAULT_CONFIG, proc: Optional[Process] = None):
        self.config_path = Path(config)
        self.cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.proc = proc
        self.ic: Optional[Il2Cpp] = None
        self._board_klass: Optional[Klass] = None
        self._unit_klass: Optional[Klass] = None
        self._board_fields: Dict[str, Field] = {}
        self._unit_fields: Dict[str, Field] = {}
        self._rank_field: Optional[Field] = None
        self._rank_member: Optional[Field] = None
        self._rank_member_class: Optional[str] = None
        self._pawn_field: Optional[Field] = None
        self._slot_klass: Optional[Klass] = None
        self._groups_cache: Tuple[float, List[BoardGroup]] = (0.0, [])
        self._groups_ttl = 2.0
        # Board objects found by the last heap scan; reused until a new match.
        self._board_objs: List[int] = []
        # A full `instances()` sweep costs a heap read; the pawn set changes on
        # a merge, not on every video frame.
        self._pawns_cache: Tuple[float, Dict[int, List[int]]] = (0.0, {})
        self._pawns_ttl = 0.5
        self.last_ok = False
        self._warned_type_ids = False
        self._warned_player = False
        # Cell index -> (rank, slug, read tick). Pawns are destroyed and
        # re-created during merges, so a cell can miss its pawn for a frame; the
        # slot is held for exactly one read — long enough to bridge that frame,
        # short enough that a consumed unit cannot linger on screen.
        self._cell_names: Dict[int, Tuple[int, str, int]] = {}
        self._read_tick = 0
        # Which board we settled on, as the set of its cell objects. `HLMX` is a
        # per-tick match counter, so it cannot be used as a board identity.
        self._pick_key: Optional[Tuple[int, ...]] = None
        # The live BoardGroup we are reading, refreshed in place every tick.
        self._picked: Optional[BoardGroup] = None
        # Between matches every board in the heap is stale; re-scan rarely.
        self._last_board_refresh = 0.0
        self._board_refresh_interval = 10.0

    # ------------------------------------------------------------------ setup
    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.close()
            except Exception:
                pass
            self.proc = None
        self.ic = None

    def connect(self) -> None:
        opened_here = self.proc is None
        if opened_here:
            self.proc = Process.by_name(self.cfg.get("process_names", ["WinRR.exe"]))
        try:
            self.ic = Il2Cpp(self.proc)
            self._groups_cache = (0.0, [])
            self._board_objs = []
            self._pawns_cache = (0.0, {})
            self._pawn_field = None
            self._slot_klass = None
            self._rank_field = None
            self._rank_member = None
            self._rank_member_class = None
            self._cell_names = {}
            self._pick_key = None
            self._picked = None
            self._last_board_refresh = 0.0

            board_name = self.cfg.get("board_class")
            unit_name = self.cfg.get("unit_class")
            if not board_name or not unit_name:
                raise RuntimeError("offsets.json: board_class / unit_class is empty")
            board_ns = self.cfg.get("board_namespace")
            unit_ns = self.cfg.get("unit_namespace")
            resolved = self.ic.find_exact_many([(board_name, board_ns), (unit_name, unit_ns)])
            self._board_klass = resolved[(board_name, board_ns)]
            self._unit_klass = resolved[(unit_name, unit_ns)]
            if self._board_klass is None:
                raise RuntimeError(f"class not found: {board_name}")
            if self._unit_klass is None:
                raise RuntimeError(f"class not found: {unit_name}")

            self._board_fields = self._resolve(
                self._board_klass,
                {
                    "index": self.cfg.get("board_index_field"),
                    "group": self.cfg.get("board_group_field"),
                    "slot": self.cfg.get("board_slot_field"),
                    "link": self.cfg.get("board_link_field"),
                },
            )
        except Exception:
            if opened_here:
                self.close()
            raise
        self._unit_fields = self._resolve(
            self._unit_klass,
            {
                "slot": self.cfg.get("unit_slot_field"),
                "type": self.cfg.get("unit_id_field"),
            },
        )
        # Warm the board + slot-name caches once, here: the first live read must
        # not pay for a heap scan in the middle of a match.
        try:
            self.read_units(exhaustive=True)
        except Exception:  # no board yet (menu / loading) — next read retries
            logger.debug("board pre-warm skipped", exc_info=True)

    def _resolve(self, klass: Klass, wanted: Dict[str, Optional[str]]) -> Dict[str, Field]:
        out: Dict[str, Field] = {}
        for key, fname in wanted.items():
            if not fname:
                continue
            if isinstance(fname, int) or str(fname).strip().lower().startswith("0x"):
                off = fname if isinstance(fname, int) else int(fname, 16)
                out[key] = Field(f"0x{off:X}", int(off), 0)
                continue
            candidates = [c.strip() for c in str(fname).split(",") if c.strip()]
            f = None
            for cand in candidates:
                f = self.ic.field(klass, cand)
                if f is not None:
                    break
            if f is None:
                available = ", ".join(x.name for x in self.ic.fields(klass))
                raise RuntimeError(f"{klass.name}: no field {fname!r} (have: {available})")
            out[key] = f
        return out

    # ------------------------------------------------------------------ boards
    def groups(self) -> List[BoardGroup]:
        """Every board the client currently holds: his own, the opponent's and
        a couple of template/test boards. They are told apart by the player
        name and board id that the game itself puts in each cell's debug string.
        """
        if self.ic is None:
            self.connect()
        stamp, cached = self._groups_cache
        if cached and (time.monotonic() - stamp) < self._groups_ttl:
            return cached

        ordered: List[BoardGroup] = []
        if self._board_objs:
            # Board objects live for the whole match; re-reading them is a few
            # pointer reads, while re-scanning the heap costs ~2.5 s.
            ordered = self._build_groups(self._board_objs)
            if not ordered:
                self._board_objs = []
        if not ordered:
            self._board_objs = list(self.ic.instances(self._board_klass, limit=400))
            ordered = self._build_groups(self._board_objs)
        # `HLMX` is a per-tick match counter, not a board id: it changes while
        # you play, and boards left over from earlier matches keep a frozen
        # value. What separates the live board from those corpses is the
        # `<HLMC>` link: only the boards in the running match have it filled.
        ordered = sorted(ordered, key=lambda g: (g.linked, g.occupied), reverse=True)
        self._groups_cache = (time.monotonic(), ordered)
        return ordered

    def _build_groups(self, objects: List[int]) -> List[BoardGroup]:
        groups: Dict[Tuple[str, int], BoardGroup] = {}
        slot_field = self._board_fields["index"]
        group_f = self._board_fields.get("group")
        slot_ptr_f = self._board_fields.get("slot")
        link_f = self._board_fields.get("link")

        if _HAVE_RR_CORE and objects:
            h_val = proc_handle(self.proc)
            if h_val:
                try:
                    raw = rr_core.batch_read_board_groups_py(
                        h_val,
                        objects,
                        self._board_klass.address if self._board_klass else 0,
                        self._board_klass.name if self._board_klass else "",
                        slot_field.offset,
                        group_f.offset if group_f else 0,
                        slot_ptr_f.offset if slot_ptr_f else 0,
                        link_f.offset if link_f else 0,
                    )
                    for obj, debug, gid, slot, link, slot_valid in raw:
                        m = _INDEX_RE.search(debug)
                        if not m:
                            continue
                        eff = _EFFECT_RE.search(debug)
                        if eff and eff.group(1).lower() == "true":
                            continue
                        pm = _PLAYER_RE.search(debug)
                        player = pm.group(1) if pm else ""
                        key = (player, int(gid or 0))
                        group = groups.get(key)
                        if group is None:
                            group = groups[key] = BoardGroup(player, int(gid or 0))
                        group.objects.append(obj)
                        group.slots += 1
                        if link_f and link:
                            group.linked = True
                        if slot_ptr_f and slot and slot_valid:
                            group.cells.setdefault(int(m.group(1)), slot)
                    return list(groups.values())
                except Exception as exc:
                    logger.debug("batch_read_board_groups_py failed: %s", exc)

        for obj in objects:
            klass = self.ic.class_of(obj)
            if klass is None or klass.name != self._board_klass.name:
                continue
            debug = self.ic.read_field_string(obj, slot_field) or ""
            m = _INDEX_RE.search(debug)
            if not m:
                continue
            eff = _EFFECT_RE.search(debug)
            if eff and eff.group(1).lower() == "true":
                continue
            pm = _PLAYER_RE.search(debug)
            player = pm.group(1) if pm else ""
            gid = self.ic.read_field_int(obj, group_f) if group_f else 0
            key = (player, int(gid or 0))
            group = groups.get(key)
            if group is None:
                group = groups[key] = BoardGroup(player, int(gid or 0))
            group.objects.append(obj)
        for group in groups.values():
            self._fill_group(group)
        return list(groups.values())

    def _fill_group(self, group: BoardGroup) -> None:
        """Re-read one group's cells from the board objects it was built from.

        A board is 15 `BoardSlotController` objects, so this is 15 debug-string
        reads — cheap enough to run on every live tick, unlike `groups()`, which
        has to walk every board the client keeps in the heap.
        """
        slot_field = self._board_fields["index"]
        slot_ptr_f = self._board_fields.get("slot")
        link_f = self._board_fields.get("link")
        group.cells = {}
        group.linked = False
        group.slots = 0

        if _HAVE_RR_CORE and group.objects:
            h_val = proc_handle(self.proc)
            if h_val:
                try:
                    raw = rr_core.batch_read_board_groups_py(
                        h_val,
                        group.objects,
                        self._board_klass.address if self._board_klass else 0,
                        self._board_klass.name if self._board_klass else "",
                        slot_field.offset,
                        0,
                        slot_ptr_f.offset if slot_ptr_f else 0,
                        link_f.offset if link_f else 0,
                    )
                    for _obj, debug, _gid, slot, link, slot_valid in raw:
                        m = _INDEX_RE.search(debug)
                        if not m:
                            continue
                        eff = _EFFECT_RE.search(debug)
                        if eff and eff.group(1).lower() == "true":
                            continue
                        group.slots += 1
                        if link_f and link:
                            group.linked = True
                        if slot_ptr_f and slot and slot_valid:
                            group.cells.setdefault(int(m.group(1)), slot)
                    return
                except Exception as exc:
                    logger.debug("batch_read_board_groups_py (_fill_group) failed: %s", exc)

        for obj in group.objects:
            klass = self.ic.class_of(obj)
            if klass is None or klass.name != self._board_klass.name:
                continue
            debug = self.ic.read_field_string(obj, slot_field) or ""
            m = _INDEX_RE.search(debug)
            if not m:
                continue
            eff = _EFFECT_RE.search(debug)
            if eff and eff.group(1).lower() == "true":
                continue
            group.slots += 1
            if link_f and self.ic.read_field_ptr(obj, link_f):
                group.linked = True
            if slot_ptr_f:
                slot = self.ic.read_field_ptr(obj, slot_ptr_f)
                if slot and self.ic.class_of(slot):
                    group.cells.setdefault(int(m.group(1)), slot)

    def refresh_boards(self) -> None:
        """Forget the cached board objects and scan for them again.

        Needed when a new match starts: the boards of the previous match stay
        alive in the heap, so a cached list keeps looking valid.
        """
        self._board_objs = []
        self._groups_cache = (0.0, [])
        self._picked = None
        self._cell_names = {}

    def _configured_player_name(self) -> str:
        wanted = str(self.cfg.get("player_name") or "").strip().lower()
        return "" if wanted in ("auto", "*") else wanted

    def pick_board(
        self, groups: Optional[List[BoardGroup]] = None, opponent: Optional[str] = None
    ) -> Optional[BoardGroup]:
        if groups is not None:
            return self._pick_from(groups, opponent=opponent)
        if opponent:
            self._current_opponent = opponent.strip().lower()
        active_opp = opponent or getattr(self, "_current_opponent", "")
        wanted = self._configured_player_name()
        # Steady state: keep the board we already settled on if it matches the current opponent and has live pawns
        if self._picked is not None:
            if active_opp:
                all_g = self.groups()
                opp_gids = {g.group_id for g in all_g if active_opp in g.player.lower()}
                # Without a configured nickname the opponent's name is the only
                # reliable discriminator.  Both boards share the match group id,
                # so a previously latched opponent board must be dropped here.
                if not wanted and active_opp.lower() in self._picked.player.lower():
                    self._picked = None
                elif opp_gids and self._picked.group_id not in opp_gids:
                    self._picked = None
            if self._picked is not None:
                self._fill_group(self._picked)
                if self._live_cells(self._picked) > 0:
                    return self._picked
                self._picked = None
        groups = self.groups()
        chosen = self._pick_from(groups, opponent=active_opp) if groups else None
        if chosen is not None and (chosen.linked or self._live_cells(chosen) > 0):
            self._picked = chosen
            return chosen
        # Nothing in the cached list looks alive. A match that started after our
        # last heap scan created fresh BoardSlotController objects, and the old
        # ones keep looking valid forever, so the cache must be dropped here —
        # otherwise the assistant keeps reading the board of a finished match.
        if self._rescan_due():
            self.refresh_boards()
            fresh = self.groups()
            if fresh:
                chosen = self._pick_from(fresh, opponent=active_opp) or chosen
                if chosen and (chosen.linked or self._live_cells(chosen) > 0):
                    self._picked = chosen
                    return chosen
        return None

    def _rescan_due(self) -> bool:
        if (time.monotonic() - self._last_board_refresh) < self._board_refresh_interval:
            return False
        self._last_board_refresh = time.monotonic()
        return True

    def _pick_from(
        self, groups: List[BoardGroup], opponent: Optional[str] = None
    ) -> Optional[BoardGroup]:
        if not groups:
            return None
        wanted = self._configured_player_name()
        target_opp = (opponent or getattr(self, "_current_opponent", "") or "").strip().lower()
        if not wanted and target_opp:
            # Both live boards share one match group id; exclude the board whose
            # in-memory debug label carries the opponent nickname.
            own = [g for g in groups if target_opp not in g.player.lower()]
            if own:
                groups = own
        if wanted:
            matched = [g for g in groups if wanted in g.player.lower()]
            # Never fall back to every board when the configured nickname does
            # not match: the opponent's board is alive too, so the assistant
            # would happily show and merge 15 enemy units as ours.  An unnamed
            # board is the only honest fallback.
            pool = matched or [g for g in groups if not g.player.strip()]
            if not pool:
                if not self._warned_player:
                    self._warned_player = True
                    logger.warning(
                        "memory board: no board for player %r (seen: %s)",
                        self.cfg.get("player_name"),
                        ", ".join(sorted({g.player for g in groups if g.player})) or "-",
                    )
                return None
        else:
            pool = list(groups)
        if len(pool) == 1:
            return pool[0]

        # 1. Exact match with current match's opponent group id:
        if target_opp:
            opp_gids = {g.group_id for g in groups if target_opp in g.player.lower()}
            by_opp = [g for g in pool if g.group_id in opp_gids and (g.linked or self._live_cells(g))]
            if by_opp:
                return by_opp[0]

        # 2. Boards of finished matches stay alive in the heap and still show rank text.
        # Prefer linked boards, active opponent match, live cells, and NEWEST groups in heap (+i):
        all_opp_gids = {g.group_id for g in groups if g.player.strip() and wanted not in g.player.lower()}
        scored = []
        for i, g in enumerate(pool):
            has_paired_opp = int(g.group_id in all_opp_gids)
            live = self._live_cells(g)
            scored.append((int(g.linked), int(live > 0), has_paired_opp, live, i, g))
        scored.sort(key=lambda item: (item[0], item[1], item[2], item[3], item[4]), reverse=True)
        best = scored[0][5]
        if not best.linked and self._live_cells(best) == 0:
            return None
        return best

    def _group_key(self, group: BoardGroup) -> Tuple[int, ...]:
        return tuple(sorted(group.cells.values()))

    def _pawn_alive(self, pawn: int) -> bool:
        """A destroyed view keeps a managed object whose native pointer is null."""
        if not pawn or self.ic is None:
            return False
        return _plausible_ptr(self.ic.p.u64(pawn + 0x10))

    def _ensure_slot_fields(self, slot: int) -> None:
        if not slot or self.ic is None:
            return
        if self._pawn_field is None:
            self._pawn_of_slot(slot)
        if self._rank_field is None or self._rank_member is None:
            self._rank_of(slot)

    def _live_cells(self, group: BoardGroup) -> int:
        """Cells whose pawn is still a real live view in the engine."""
        if _HAVE_RR_CORE and group.cells:
            h_val = proc_handle(self.proc)
            if h_val:
                slots = [s for s in group.cells.values() if s]
                if slots:
                    self._ensure_slot_fields(slots[0])
                    if self._pawn_field is not None:
                        try:
                            cells = rr_core.batch_read_board_cells_py(
                                h_val,
                                slots,
                                0,
                                0,
                                self._pawn_field.offset,
                                self._unit_klass.address if self._unit_klass else 0,
                                self._unit_klass.name if self._unit_klass else "",
                                0x20,
                                0x50,
                                "",
                            )
                            return sum(1 for _r, pawn, alive, _p in cells if pawn and alive)
                        except Exception:
                            pass
        live = 0
        for slot in group.cells.values():
            pawn = self._pawn_of_slot(slot)
            if pawn and self._pawn_alive(pawn):
                live += 1
        return live

    # ------------------------------------------------------------------- units
    def _pawn_index(self, force: bool = False) -> Dict[int, List[int]]:
        """SlotController address -> PawnController objects currently on it."""
        stamp, cached = self._pawns_cache
        if not force and cached and (time.monotonic() - stamp) < self._pawns_ttl:
            return cached
        out: Dict[int, List[int]] = {}
        slot_f = self._unit_fields.get("slot")
        if slot_f is None:
            return out
        for obj in self.ic.instances(self._unit_klass, limit=600):
            klass = self.ic.class_of(obj)
            if klass is None or klass.name != self._unit_klass.name:
                continue
            slot = self.ic.read_field_ptr(obj, slot_f)
            if slot and self.ic.class_of(slot):
                out.setdefault(slot, []).append(obj)
        self._pawns_cache = (time.monotonic(), out)
        return out

    def _pawn_of_slot(self, slot: int) -> Optional[int]:
        """PawnController sitting on this cell, straight from the slot view.

        SlotController keeps the pawn in ``unit_pawn_field`` (``<HZSJ>…``), so a
        board read is ~6 pointer reads per cell instead of a full heap sweep.
        """
        name = self.cfg.get("unit_pawn_field")
        if not name:
            return None
        if self._pawn_field is None:
            klass = self.ic.class_of(slot)
            if klass is None:
                return None
            candidates = [c.strip().lower() for c in str(name).split(",") if c.strip()]
            for _owner, f in self.ic.all_fields(klass):
                if f.name.lower() in candidates:
                    self._pawn_field = f
                    break
            if self._pawn_field is None:
                return None
        return self.ic.read_field_ptr(slot, self._pawn_field)

    def _rank_of(self, slot: int) -> Optional[int]:
        if self.ic is None or not slot:
            return None
        klass = self.ic.class_of(slot)
        if klass is None:
            return None
        if self._slot_klass is None or self._slot_klass.name != klass.name:
            self._slot_klass = klass
            self._rank_field = self.ic.field(klass, self.cfg.get("rank_text_field", ""))
        if self._rank_field is None:
            return None
        text_obj = self.ic.read_field_ptr(slot, self._rank_field)
        if not text_obj:
            return None
        text_klass = self.ic.class_of(text_obj)
        if text_klass is None:
            return None
        member = self.cfg.get("rank_text_member", "m_text")
        if self._rank_member is None or self._rank_member_class != text_klass.name:
            self._rank_member_class = text_klass.name
            self._rank_member = None
            for _owner, f in self.ic.all_fields(text_klass):
                if f.name == member:
                    self._rank_member = f
                    break
        if self._rank_member is None:
            return None
        raw = self.ic.read_field_string(text_obj, self._rank_member) or ""
        digits = re.sub(r"\D", "", raw)
        return int(digits) if digits else None

    # --------------------------------------------------------- prefab identity
    def _prefab_name(self, pawn: int) -> Optional[str]:
        """Unit prefab name, read from Unity's native object.

        The managed `PawnController` has no type field: the unit only exists as
        the prefab instance behind it. Native layout in this build:

            pawn + 0x10          -> native object
            native + 0x20        -> native GameObject
            gameobject + 0x50    -> char* name ("PawnMageCold(Clone)")

        The name is stable across matches, unlike `HZHB`, which is a per-match
        instance id.
        """
        if not pawn or self.ic is None:
            return None
        spec = self.cfg.get("prefab_name") or {}
        go_off = int(str(spec.get("gameobject_offset", "0x20")), 0)
        name_off = int(str(spec.get("name_offset", "0x50")), 0)
        prefix = str(spec.get("prefix", "Pawn"))

        native = self.ic.p.u64(pawn + 0x10)
        if not _plausible_ptr(native):
            return None
        game_object = self.ic.p.u64(native + go_off)
        if not _plausible_ptr(game_object):
            return None
        name_ptr = self.ic.p.u64(game_object + name_off)
        if not _plausible_ptr(name_ptr):
            return None
        raw = self.ic.p.cstr(name_ptr, 64)
        if not raw or not all(32 <= ord(ch) < 127 for ch in raw):
            return None
        if prefix and not raw.startswith(prefix):
            return None
        short = raw[len(prefix):] if prefix else raw
        short = short.replace("(Clone)", "").strip()
        return short or None

    def read_units(
        self, exhaustive: bool = False, opponent: Optional[str] = None
    ) -> List[MemUnit]:
        """Units on the player's board.

        Steady state costs ~2 ms: every cell is resolved through
        `SlotController.<HZSJ>` (pawn) and `_mergeText` (rank), both direct
        pointer reads.  `exhaustive=True` additionally sweeps the heap to name
        cells whose pawn link is momentarily empty — that sweep is what makes a
        one-shot dump complete, and what a live loop must avoid.
        """
        if self.ic is None:
            self.connect()
        group = self.pick_board(opponent=opponent)
        self.last_ok = bool(group is not None and self._live_cells(group))
        if group is None:
            return []
        # A different board means a different match: the per-slot name cache
        # belongs to the previous one and would leak old unit names onto cells
        # whose pawn link is momentarily empty.
        key = self._group_key(group) if self.last_ok else self._pick_key
        if self.last_ok and key != self._pick_key:
            self._cell_names = {}
            self._pick_key = key
        if not self.last_ok:
            # Only boards of finished matches are left in the heap: their cells
            # and rank text still read fine, but nothing is spawned behind them.
            # Report "no board" so the caller keeps the last real state instead
            # of clearing a board that the game is about to replace.
            return []
        if not self.cfg.get("type_ids") and not self._warned_type_ids:
            self._warned_type_ids = True
            logger.debug(
                "offsets.json has no type_ids: units without a readable prefab "
                "will be reported as id_<n>."
            )
        rows = int(self.cfg.get("grid_rows", 3))
        cols = int(self.cfg.get("grid_cols", 5))
        units: List[MemUnit] = []
        self._read_tick += 1
        # A heap sweep is a one-shot tool: while the game runs, the pawn link on
        # the slot is always there, and a sweep inside the read loop would stall
        # the board for seconds without adding anything.
        sweep = self._pawn_index(force=True) if exhaustive else None

        sorted_items = [(idx, s) for idx, s in sorted(group.cells.items()) if (0 <= idx < rows * cols)]
        batch_by_slot: Dict[int, Tuple[Optional[int], int, bool, Optional[str]]] = {}
        if _HAVE_RR_CORE and sorted_items:
            h_val = proc_handle(self.proc)
            if h_val:
                valid_slots = [s for _idx, s in sorted_items if s]
                if valid_slots:
                    self._ensure_slot_fields(valid_slots[0])
                    spec = self.cfg.get("prefab_name") or {}
                    go_off = int(str(spec.get("gameobject_offset", "0x20")), 0)
                    name_off = int(str(spec.get("name_offset", "0x50")), 0)
                    prefix = str(spec.get("prefix", "Pawn"))
                    try:
                        b_cells = rr_core.batch_read_board_cells_py(
                            h_val,
                            valid_slots,
                            self._rank_field.offset if self._rank_field else 0,
                            self._rank_member.offset if self._rank_member else 0,
                            self._pawn_field.offset if self._pawn_field else 0,
                            self._unit_klass.address if self._unit_klass else 0,
                            self._unit_klass.name if self._unit_klass else "",
                            go_off,
                            name_off,
                            prefix,
                        )
                        for s, row_tuple in zip(valid_slots, b_cells):
                            batch_by_slot[s] = row_tuple
                    except Exception as e:
                        logger.debug("batch_read_board_cells_py failed: %s", e)

        for index, slot in sorted_items:
            if slot in batch_by_slot:
                rank, b_pawn, b_alive, prefab = batch_by_slot[slot]
                pawn = b_pawn if (b_pawn and b_alive) else None
                if pawn is None and sweep is not None:
                    for candidate in sweep.get(slot) or []:
                        if self._prefab_name(candidate):
                            pawn = candidate
                            prefab = self._prefab_name(pawn)
                            break
            else:
                rank = self._rank_of(slot)
                # `read_field_ptr` returns 0 for an empty field; a bare `is None`
                # test then treated every empty cell as a live pawn ("UNKNOWN").
                pawn = self._pawn_of_slot(slot) or None
                if pawn:
                    klass = self.ic.class_of(pawn)
                    if klass is None or klass.name != self._unit_klass.name:
                        pawn = None
                    elif not self._pawn_alive(pawn):
                        # Merged away / sold: the managed PawnController survives for
                        # a while with its native object destroyed. Treating it as a
                        # unit made the pawn stay on the board until something new
                        # spawned in that cell.
                        pawn = None
                if pawn is None and sweep is not None:
                    for candidate in sweep.get(slot) or []:
                        if self._prefab_name(candidate):
                            pawn = candidate
                            break
                prefab = self._prefab_name(pawn) if pawn else None
            # "MageCold" / "PawnMageCold(Clone)" -> "coldmage", i.e. the slug the
            # deck, the CV pipeline and DISPLAY_NAMES already agree on.
            label = slug_from_animation(prefab) if prefab else ""
            held = False
            if not label:
                # No pawn, or a pawn whose prefab is not readable (it is being
                # created or destroyed). Keep the unit we saw on this cell in the
                # previous read only once: a merge changes the rank, and a pawn
                # that was merged away must not sit on the board until something
                # else spawns in its cell.
                cached = self._cell_names.get(index)
                if cached and (self._read_tick - cached[2]) <= 3:
                    if rank is None or cached[0] == rank or cached[0] is None:
                        label, rank = cached[1], rank or cached[0]
                        held = True
            if pawn is None:
                # No pawn sitting on this slot: the cell is empty regardless of stale rank UI text.
                self._cell_names.pop(index, None)
                continue
            if not label:
                # A live pawn whose prefab is unreadable is not an empty cell.
                label = "UNKNOWN"
            elif not held:
                self._cell_names[index] = (rank, label, self._read_tick)
            units.append(
                MemUnit(
                    # The client numbers cells from the bottom row up, while the
                    # CV pipeline and the UI have always called the top row "A".
                    # Without this flip the board is drawn upside down (correct
                    # units, wrong rows).
                    row=(rows - 1) - index // cols,
                    column=index % cols,
                    type_id=label,
                    rank=rank or 1,
                    address=pawn or 0,
                    slot=slot,
                    rank_known=(rank is not None),
                )
            )
        units.sort(key=lambda u: u.row * cols + u.column)
        return units

    # ------------------------------------------------------------------ output
    def read_grid(self, exhaustive: bool = True) -> List[List[Optional[MemUnit]]]:
        rows = int(self.cfg.get("grid_rows", 3))
        cols = int(self.cfg.get("grid_cols", 5))
        grid: List[List[Optional[MemUnit]]] = [[None] * cols for _ in range(rows)]
        for u in self.read_units(exhaustive=exhaustive):
            grid[u.row][u.column] = u
        return grid

    def snapshot(self, fmt=None) -> str:
        """Full board as text; a one-shot dump may pay for one heap sweep."""
        group = self.pick_board()
        lines = []
        if group is not None:
            lines.append(f"[board] {group.label()}")
        for r, row in enumerate(self.read_grid(exhaustive=True)):
            cells = []
            for c, u in enumerate(row):
                name = f"{chr(65 + r)}{c + 1}"
                label = fmt(u.type_id) if (u is not None and fmt) else (u.type_id if u is not None else "")
                cells.append(f"{name}: ---" if u is None else f"{name}: {label} r{u.rank}")
            lines.append(" | ".join(cells))
        return "\n".join(lines)


def attach(config: Path = DEFAULT_CONFIG) -> BoardMemory:
    bm = BoardMemory(config)
    try:
        bm.connect()
    except Exception:
        bm.close()
        raise
    return bm


if __name__ == "__main__":
    try:
        bm = attach()
    except ProcessError as exc:
        raise SystemExit(f"game not running: {exc}")
    print(bm.snapshot())
