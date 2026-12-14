"""Exact match signals read from the il2cpp heap: mana, wave, timer, boss.

The board reader (`memory/board_reader.py`) already proves that runtime il2cpp
reflection works on this build.  This module uses the same classes to read the
handful of numbers the CV pipeline still guesses:

    GameScreen._playerViews[i]._mpText                       -> mana   ("1303")
    GameScreen._pveDungeonWavesView._wavesCountText          -> wave   ("Волна 13/25")
    GameScreen._pveDungeonWavesView._wavesProgressText       -> boss   ("2 волны до босса")
    GameScreen._pveDungeonEndlessWaveView._timeText          -> timer  ("02:30")
    GameScreen._pveDungeonEndlessWaveView._bossTimeText      -> boss timer
    GameScreen._gameOverlayView._waveView._waveText          -> legacy fallback ("Wave 7")

Design notes, learned the hard way on a live client:

- `GameScreen` is the anchor: every number above hangs off one object.  Finding
  it means scanning the heap (~7-14 s), so it is discovered **once per match in
  a background thread**; a cached address costs ~10 pointer reads per tick.
- `_waveText` is non-empty only while a match is running, which is what tells a
  live screen apart from the prefabs and finished matches that stay in the heap.
  **The overlay `_waveView` is *not* the match wave**: on a live client it points
  at the inactive `WavePrologue` prefab whose label is frozen at "Wave 1".  The
  real counter is `GameScreen._pveDungeonWavesView` (PVE/endless runs); the
  endless timer lives next to it in `_pveDungeonEndlessWaveView`.
- Some labels are wrapped (`_nicknameText` is a `NicknameComponent` whose own
  `_text` is the TMP object), so text lookup allows one level of indirection.
- Nothing here writes to the game; the handle is opened read-only.

The caller decides what is fresh: `read()` returns a snapshot with a timestamp
and `live_source` only applies it while the board itself is live.
"""

from __future__ import annotations

import logging
import re
import struct
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from memory.unity import is_live, inspect, spec as unity_spec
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

# Field *names* live in offsets.json ("signals" block) so a game patch can be
# handled without touching code; these are the fallbacks for an older config.
DEFAULTS: Dict[str, str] = {
    "screen_class": "GameScreen",
    # Game-over banner view on GameScreen; an ACTIVE GameObject only in the
    # last seconds of a match (rr_signals reads the same field).
    "screen_game_over": "_gameOver",
    "screen_namespace": "Random.Game.View",
    "screen_players": "_playerViews",
    "screen_overlay": "_gameOverlayView",
    "player_nickname": "_nicknameText",
    "player_mana": "_mpText",
    "overlay_wave_view": "_waveView",
    "wave_text": "_waveText",
    "wave_counter": "_waveCounterText",
    "time_left": "_timeLeftText",
    "boss_name": "_bossName",
    # Real match counters (verified live): the overlay wave/timer labels are
    # hidden prefabs, these two sub-views are what the player sees.
    "screen_pve_waves": "_pveDungeonWavesView",
    "pve_waves_count": "_wavesCountText",
    "pve_waves_progress": "_wavesProgressText",
    "screen_endless_wave": "_pveDungeonEndlessWaveView",
    "endless_time": "_timeText",
    "endless_boss_time": "_bossTimeText",
    # Ability readiness.  HeroAbilityButtonView._chargeProgress is a
    # UnityEngine.UI.Image whose m_FillAmount is the charge (0..1); the battle
    # spell has a filler image plus a Button that the game disables while the
    # spell is unavailable.  Names only, offsets are resolved by reflection.
    "player_hero_ability": "_heroAbilityButton",
    "hero_charge_progress": "_chargeProgress",
    "hero_fill_member": "m_FillAmount",
    "player_battle_skills": "_battleSkillsView",
    "battle_spell_view": "_battleSpellView",
    "battle_spell_filler": "_filler",
    "battle_spell_button": "_button",
    "spell_fill_member": "m_FillAmount",
    "button_interactable_member": "m_Interactable",
}

# `m_FillAmount` is a float; a full ring is 1.0.  The small tolerance absorbs
# the game's own rounding when a charge is displayed as "ready".
ABILITY_READY_FILL = 0.99

SCAN_COOLDOWN_SEC = 30.0
RETRY_AFTER_FAILED_SCAN_SEC = 3.0
_INT_RE = re.compile(r"\d+")
_WAVE_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_CLOCK_RE = re.compile(r"(\d+)\s*:\s*(\d+)")


def _plausible(ptr: Optional[int]) -> bool:
    return bool(ptr) and ptr > 0x10000


def parse_wave_text(text: str) -> Tuple[Optional[int], Optional[int]]:
    """"Волна 13/25" -> (13, 25); "Wave 7" -> (7, None); "" -> (None, None)."""
    m = _WAVE_RE.search(str(text or ""))
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _INT_RE.search(str(text or ""))
    return (int(m.group(0)), None) if m else (None, None)


class CooldownEstimator:
    """Estimates remaining cooldown in seconds from charge (0.0..1.0) and time delta."""

    def __init__(self, default_cooldown_sec: float = 30.0):
        self.default_cooldown = default_cooldown_sec
        self.last_charge: Optional[float] = None
        self.last_time: float = 0.0
        self.smoothed_rate: Optional[float] = None

    def reset(self) -> None:
        self.last_charge = None
        self.last_time = 0.0
        self.smoothed_rate = None

    def update(self, charge: Optional[float], now: float) -> Optional[float]:
        """Returns estimated seconds remaining until charge reaches 1.0."""
        if charge is None:
            return None
        if charge >= ABILITY_READY_FILL:
            self.last_charge = charge
            self.last_time = now
            return 0.0

        if self.last_charge is not None:
            dt = now - self.last_time
            if dt >= 0.2:
                dc = charge - self.last_charge
                if dc > 0.001 and dt < 6.0:
                    instant_rate = dc / dt
                    if 0.005 <= instant_rate <= 0.5:
                        if self.smoothed_rate is None:
                            self.smoothed_rate = instant_rate
                        else:
                            self.smoothed_rate = 0.3 * instant_rate + 0.7 * self.smoothed_rate
                elif dc < -0.2:
                    # Ability was just cast, rate stays learned
                    pass
                self.last_charge = charge
                self.last_time = now
        else:
            self.last_charge = charge
            self.last_time = now

        remaining = max(0.0, 1.0 - charge)
        if self.smoothed_rate and self.smoothed_rate > 0.005:
            return max(0.0, min(120.0, round(remaining / self.smoothed_rate, 1)))
        return max(0.0, min(120.0, round(remaining * self.default_cooldown, 1)))


@dataclass(frozen=True)
class MatchSignals:
    mana: Optional[int] = None
    wave: Optional[int] = None
    wave_total: Optional[int] = None
    time_left: str = ""
    boss: str = ""
    boss_time: str = ""
    player: str = ""
    opponent: str = ""
    screen: int = 0
    stamp: float = 0.0
    # Ability readiness read from the local player's HUD widgets.  `None`
    # means "not read" (menu, destroyed widget, older offsets), never "not
    # ready": the automation must not press on a guess.
    hero_charge: Optional[float] = None
    hero_ready: Optional[bool] = None
    battle_spell_charge: Optional[float] = None
    battle_spell_ready: Optional[bool] = None
    my_hero_cooldown_sec: Optional[float] = None
    # Opponent / teammate signals from memory
    opponent_mana: Optional[int] = None
    opponent_hero_charge: Optional[float] = None
    opponent_hero_ready: Optional[bool] = None
    opponent_hero_cooldown_sec: Optional[float] = None
    opponent_battle_spell_charge: Optional[float] = None
    opponent_battle_spell_ready: Optional[bool] = None
    # True while the game's own game-over banner (GameScreen._gameOver) is an
    # active GameObject — the only honest in-memory "match finished" marker.
    # None means "not read" (older offsets, probe tools).
    game_over: Optional[bool] = None

    def fresh(self, max_age: float = 1.5) -> bool:
        return (time.monotonic() - self.stamp) <= max_age

    @property
    def time_left_sec(self) -> Optional[float]:
        """Timer as seconds ("02:30" -> 150.0), None when the label is empty."""
        m = _CLOCK_RE.search(str(self.time_left or ""))
        if not m:
            return None
        return float(int(m.group(1)) * 60 + int(m.group(2)))

    @property
    def boss_time_sec(self) -> Optional[float]:
        """Boss countdown (`_bossTimeText`), None when the label is empty."""
        m = _CLOCK_RE.search(str(self.boss_time or ""))
        if not m:
            return None
        return float(int(m.group(1)) * 60 + int(m.group(2)))


class SignalReader:
    """Reads mana/wave/timer/boss from one `GameScreen` object."""

    def __init__(self, ic: Any, cfg: Optional[Dict[str, str]] = None, player_name: str = ""):
        self.ic = ic
        raw = dict(cfg or {})
        # Accept either the whole offsets file or just its "signals" block: the
        # first is what `live_source` hands over, the second is what the probe
        # tools used to pass.
        part = raw.get("signals") if isinstance(raw.get("signals"), dict) else raw
        self.cfg = {**DEFAULTS, **part}
        self._ucfg = raw  # native-layout offsets ("unity") live at the top level
        self.player_name = str(player_name or "").strip().lower()
        if self.player_name in ("auto", "*"):
            self.player_name = ""
        self._fields: Dict[str, Dict[str, Any]] = {}
        self._text_member: Dict[str, Any] = {}
        self._screen = 0
        self._lock = threading.Lock()
        self._discovering = False
        self._next_attempt = 0.0
        self._my_cooldown = CooldownEstimator(30.0)
        self._opp_cooldown = CooldownEstimator(30.0)
        self._rust_session = None
        self._rust_handle = 0
        self.scans = 0
        self.scan_ms = 0.0
        self.error = ""

    # ---------------------------------------------------------------- helpers
    def field(self, klass, name: str):
        table = self._fields.get(klass.name)
        if table is None:
            table = {f.name: f for f in self.ic.fields(klass)}
            self._fields[klass.name] = table
        f = table.get(name)
        if f is not None:
            return f
        for _owner, inherited in self.ic.all_fields(klass):
            if inherited.name == name:
                table[name] = inherited
                return inherited
        return None

    def ptr(self, obj: int, offset: int) -> int:
        return self.ic.p.u64(obj + offset) or 0

    def text_of(self, obj: int, depth: int = 2) -> str:
        if not _plausible(obj) or depth <= 0:
            return ""
        klass = self.ic.class_of(obj)
        if klass is None:
            return ""
        member = self._text_member.get(klass.name)
        if member is None:
            member = False
            for _owner, f in self.ic.all_fields(klass):
                if f.name == "m_text":
                    member = f
                    break
            if member is False:
                for f in self.ic.fields(klass):
                    if f.name == "_text":
                        member = f
                        break
            self._text_member[klass.name] = member
        if member is False:
            return ""
        if member.name == "_text":
            return self.text_of(self.ptr(obj, member.offset), depth - 1)
        return self.ic.read_field_string(obj, member) or ""

    @staticmethod
    def _first_int(text: str) -> Optional[int]:
        m = _INT_RE.search(str(text or ""))
        return int(m.group(0)) if m else None

    # ----------------------------------------------------------------- screen
    def _players(self, screen: int) -> Optional[List[int]]:
        klass = self.ic.class_of(screen)
        if klass is None or klass.name != self.cfg["screen_class"]:
            return None
        f = self.field(klass, self.cfg["screen_players"])
        if f is None:
            return None
        arr = self.ptr(screen, f.offset)
        if not _plausible(arr):
            return None
        try:
            if self.ic.array_len(arr) != 2:
                return None
            players = self.ic.array(arr)
        except Exception:
            return None
        if len(players) != 2 or not all(_plausible(p) and self.ic.class_of(p) for p in players):
            return None
        return players

    def _wave_text(self, screen: int) -> str:
        # Live client: the visible counter is a sub-view of GameScreen.  The
        # overlay `_waveView` is an inactive prologue prefab on this build and
        # must stay a *fallback* only, otherwise the wave is always "1".
        raw = self._view_text(screen, "screen_pve_waves", "pve_waves_count")
        if raw:
            return raw
        klass = self.ic.class_of(screen)
        if klass is None:
            return ""
        f = self.field(klass, self.cfg["screen_overlay"])
        overlay = self.ptr(screen, f.offset) if f else 0
        ok = self.ic.class_of(overlay) if overlay else None
        if ok is None:
            return ""
        f = self.field(ok, self.cfg["overlay_wave_view"])
        wave_view = self.ptr(overlay, f.offset) if f else 0
        wk = self.ic.class_of(wave_view) if wave_view else None
        if wk is None:
            return ""
        f = self.field(wk, self.cfg["wave_text"])
        if not is_live(self.ic, wave_view, self._ucfg):
            # Same trap as the sub-views: this prefab keeps "Wave 1" forever.
            return ""
        return self.text_of(self.ptr(wave_view, f.offset)) if f else ""

    def _view_text(self, screen: int, view_key: str, text_key: str) -> str:
        """Text of a GameScreen sub-view, but only while that view is live.

        `_pveDungeonEndlessWaveView` keeps a stale "02:30" after the mode is
        switched off, so an inactive view must contribute nothing instead of a
        frozen number.
        """
        klass = self.ic.class_of(screen)
        if klass is None:
            return ""
        f = self.field(klass, self.cfg[view_key])
        view = self.ptr(screen, f.offset) if f else 0
        if not _plausible(view) or not self.ic.class_of(view):
            return ""
        if not is_live(self.ic, view, self._ucfg):
            return ""
        vk = self.ic.class_of(view)
        tf = self.field(vk, self.cfg[text_key])
        return self.text_of(self.ptr(view, tf.offset)) if tf else ""

    def _overlay_text(self, screen: int, cfg_key: str) -> str:
        klass = self.ic.class_of(screen)
        if klass is None:
            return ""
        f = self.field(klass, self.cfg["screen_overlay"])
        overlay = self.ptr(screen, f.offset) if f else 0
        ok = self.ic.class_of(overlay) if overlay else None
        if ok is None:
            return ""
        f = self.field(ok, self.cfg[cfg_key])
        return self.text_of(self.ptr(overlay, f.offset)) if f else ""

    def _player_mana(self, player: int) -> Optional[int]:
        klass = self.ic.class_of(player)
        if klass is None:
            return None
        f = self.field(klass, self.cfg["player_mana"])
        if f is None:
            return None
        return self._first_int(self.text_of(self.ptr(player, f.offset)))

    def _player_nick(self, player: int) -> str:
        klass = self.ic.class_of(player)
        if klass is None:
            return ""
        f = self.field(klass, self.cfg["player_nickname"])
        return self.text_of(self.ptr(player, f.offset)) if f else ""

    # ------------------------------------------------------------ abilities
    def _read_float(self, obj: int, field_name: str) -> Optional[float]:
        """Float field of a managed object (`Image.m_FillAmount`), or None."""
        if not _plausible(obj):
            return None
        klass = self.ic.class_of(obj)
        if klass is None:
            return None
        f = self.field(klass, field_name)
        if f is None:
            return None
        try:
            raw = self.ic.p.read(obj + f.offset, 4)
        except Exception:
            return None
        if len(raw) < 4:
            return None
        value = struct.unpack("<f", bytes(raw))[0]
        # NaN/inf from a half-initialised widget must not look like a charge.
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return float(value)

    def _read_bool(self, obj: int, field_name: str) -> Optional[bool]:
        """Boolean field (`Selectable.m_Interactable`), or None when absent."""
        if not _plausible(obj):
            return None
        klass = self.ic.class_of(obj)
        if klass is None:
            return None
        f = self.field(klass, field_name)
        if f is None:
            return None
        try:
            raw = self.ic.p.read(obj + f.offset, 1)
        except Exception:
            return None
        return bool(raw[0]) if raw else None

    def _linked(self, obj: int, field_name: str) -> int:
        """Pointer field of a managed object, or 0."""
        if not _plausible(obj):
            return 0
        klass = self.ic.class_of(obj)
        if klass is None:
            return 0
        f = self.field(klass, field_name)
        return self.ptr(obj, f.offset) if f else 0

    def _player_abilities(
        self, player: int
    ) -> Tuple[Optional[float], Optional[bool], Optional[float], Optional[bool]]:
        """(hero charge, hero ready, spell charge, spell ready) for one player.

        Both widgets hang off `PlayerView`.  The hero button has no Button
        component on this build (`_button == 0`), so its readiness is the
        radial `Image.m_FillAmount`; the battle spell also exposes a Button and
        must be both full and interactable.
        """
        hero_charge: Optional[float] = None
        hero_ready: Optional[bool] = None
        spell_charge: Optional[float] = None
        spell_ready: Optional[bool] = None

        hero_view = self._linked(player, self.cfg["player_hero_ability"])
        if _plausible(hero_view) and is_live(self.ic, hero_view, self._ucfg):
            progress = self._linked(hero_view, self.cfg["hero_charge_progress"])
            hero_charge = self._read_float(progress, self.cfg["hero_fill_member"])
            if hero_charge is not None:
                hero_ready = hero_charge >= ABILITY_READY_FILL

        skills = self._linked(player, self.cfg["player_battle_skills"])
        spell_view = self._linked(skills, self.cfg["battle_spell_view"])
        if _plausible(spell_view) and is_live(self.ic, spell_view, self._ucfg):
            filler = self._linked(spell_view, self.cfg["battle_spell_filler"])
            spell_charge = self._read_float(filler, self.cfg["spell_fill_member"])
            if spell_charge is not None:
                button = self._linked(spell_view, self.cfg["battle_spell_button"])
                interactable = (
                    self._read_bool(button, self.cfg["button_interactable_member"])
                    if button
                    else None
                )
                # `None` means the build has no Button on this view; the fill
                # alone is then the only evidence, and it is still exact.
                spell_ready = spell_charge >= ABILITY_READY_FILL and interactable is not False

        return hero_charge, hero_ready, spell_charge, spell_ready

    def _game_over_active(self, screen: int) -> bool:
        """True while the game-over banner (GameScreen._gameOver) is active.

        The banner object exists for the whole match but becomes an ACTIVE
        GameObject only in the last seconds, which makes it the only honest
        in-memory "match finished" marker (rr_signals reads the same field).
        """
        ptr = self._linked(screen, self.cfg.get("screen_game_over", "_gameOver"))
        return bool(ptr) and is_live(self.ic, ptr)

    def _get_rust_session(self):
        if not _HAVE_RR_CORE:
            return None
        h_val = proc_handle(self.ic)
        if not h_val:
            return None
        if self._rust_session is not None and self._rust_handle == h_val:
            return self._rust_session
        u = unity_spec(self._ucfg)
        sess = rr_core.SignalsSession(
            h_val,
            self.cfg["screen_class"],
            self.cfg["screen_players"],
            self.cfg["screen_overlay"],
            self.cfg.get("screen_game_over", "_gameOver"),
            self.cfg["player_nickname"],
            self.cfg["player_mana"],
            self.cfg["overlay_wave_view"],
            self.cfg["wave_text"],
            self.cfg["time_left"],
            self.cfg["boss_name"],
            self.cfg["screen_pve_waves"],
            self.cfg["pve_waves_count"],
            self.cfg["pve_waves_progress"],
            self.cfg["screen_endless_wave"],
            self.cfg["endless_time"],
            self.cfg["endless_boss_time"],
            self.cfg["player_hero_ability"],
            self.cfg["hero_charge_progress"],
            self.cfg["hero_fill_member"],
            self.cfg["player_battle_skills"],
            self.cfg["battle_spell_view"],
            self.cfg["battle_spell_filler"],
            self.cfg["battle_spell_button"],
            self.cfg["spell_fill_member"],
            self.cfg["button_interactable_member"],
            u["native_ptr_offset"],
            u["gameobject_offset"],
            u["active_offset"],
        )
        self._rust_session = sess
        self._rust_handle = h_val
        return sess

    def read_screen(self, screen: int) -> Optional[MatchSignals]:
        """One snapshot, or None when this object is not a live match screen."""
        sess = self._get_rust_session()
        if sess is not None and screen:
            try:
                raw = sess.read_screen(int(screen))
                if raw is None:
                    return None
                wave_raw, time_raw, boss_time_raw, boss, overlay_time, game_over, p0, p1 = raw
                players_raw = (p0, p1)
                nicks = [p0[0], p1[0]]
                mine = -1
                if self.player_name:
                    for i, nick in enumerate(nicks):
                        if self.player_name in nick.strip().lower():
                            mine = i
                            break
                else:
                    mine = 0
                other = (1 if mine == 0 else 0) if mine >= 0 else -1

                if mine >= 0:
                    mp = players_raw[mine]
                    mana = self._first_int(mp[1])
                    hero_charge = mp[2]
                    hero_ready = (hero_charge >= ABILITY_READY_FILL) if hero_charge is not None else None
                    spell_charge = mp[3]
                    spell_ready = (
                        spell_charge >= ABILITY_READY_FILL and mp[4] is not False
                    ) if spell_charge is not None else None
                else:
                    mana = None
                    hero_charge = hero_ready = spell_charge = spell_ready = None

                if other >= 0:
                    op = players_raw[other]
                    opp_mana = self._first_int(op[1])
                    opp_hero_charge = op[2]
                    opp_hero_ready = (
                        opp_hero_charge >= ABILITY_READY_FILL
                    ) if opp_hero_charge is not None else None
                    opp_spell_charge = op[3]
                    opp_spell_ready = (
                        opp_spell_charge >= ABILITY_READY_FILL and op[4] is not False
                    ) if opp_spell_charge is not None else None
                else:
                    opp_mana = None
                    opp_hero_charge = opp_hero_ready = opp_spell_charge = opp_spell_ready = None

                now = time.monotonic()
                my_cd_sec = self._my_cooldown.update(hero_charge, now)
                opp_cd_sec = self._opp_cooldown.update(opp_hero_charge, now) if other >= 0 else None
                wave, wave_total = parse_wave_text(wave_raw)

                return MatchSignals(
                    mana=mana,
                    wave=wave,
                    wave_total=wave_total,
                    time_left=time_raw or overlay_time,
                    boss=boss,
                    boss_time=boss_time_raw,
                    player=nicks[mine] if mine >= 0 else "",
                    opponent=(",".join(n for i, n in enumerate(nicks) if i != mine)[:40] if mine >= 0 else ""),
                    screen=screen,
                    stamp=now,
                    hero_charge=hero_charge,
                    hero_ready=hero_ready,
                    battle_spell_charge=spell_charge,
                    battle_spell_ready=spell_ready,
                    my_hero_cooldown_sec=my_cd_sec,
                    opponent_mana=opp_mana,
                    opponent_hero_charge=opp_hero_charge,
                    game_over=bool(game_over),
                    opponent_hero_ready=opp_hero_ready,
                    opponent_hero_cooldown_sec=opp_cd_sec,
                    opponent_battle_spell_charge=opp_spell_charge,
                    opponent_battle_spell_ready=opp_spell_ready,
                )
            except Exception as exc:
                logger.debug("SignalsSession.read_screen failed, falling back: %s", exc)

        # The managed wrapper outlives its Unity object: a finished match leaves
        # a GameScreen that still reads "Wave 1" and a frozen mana (measured: 578
        # destroyed and 851 inactive wrappers vs 1 active clone in a live match).
        # Liveness is 4 pointer reads and it is checked before any label is
        # parsed, so a stale screen can never win a scan.
        if not is_live(self.ic, screen, self._ucfg):
            return None
        players = self._players(screen)
        if players is None:
            return None
        wave_raw = self._wave_text(screen)
        time_raw = self._view_text(screen, "screen_endless_wave", "endless_time")
        boss_time_raw = self._view_text(screen, "screen_endless_wave", "endless_boss_time")
        if not wave_raw and not time_raw:
            # Only a running match fills one of the counters; prefabs and the
            # boards of finished matches leave them empty.  Endless runs have a
            # timer but no wave counter, so either one proves the match is live.
            return None
        nicks = [self._player_nick(p) for p in players]
        mine = -1
        if self.player_name:
            for i, nick in enumerate(nicks):
                if self.player_name in nick.strip().lower():
                    mine = i
                    break
        elif players:
            mine = 0
        other = (1 if mine == 0 else 0) if (mine >= 0 and len(players) > 1) else -1

        # Never show the opponent's mana as ours.  When the nickname is
        # configured but did not match (loading), report "unknown" for this tick
        # and retry; `read_screen` is cheap and runs every frame.
        mana = self._player_mana(players[mine]) if mine >= 0 else None

        # Ability widgets belong to the local player too.  When the nickname is
        # configured but has not matched yet, reading player[0] could describe
        # the opponent, so report "unknown" and retry next tick instead.
        ability_player = players[mine] if mine >= 0 else 0
        hero_charge, hero_ready, spell_charge, spell_ready = self._player_abilities(ability_player)

        # Opponent / teammate stats from memory
        opp_mana = self._player_mana(players[other]) if other >= 0 else None
        opp_hero_charge, opp_hero_ready, opp_spell_charge, opp_spell_ready = (
            self._player_abilities(players[other]) if other >= 0 else (None, None, None, None)
        )

        now = time.monotonic()
        my_cd_sec = self._my_cooldown.update(hero_charge, now)
        opp_cd_sec = self._opp_cooldown.update(opp_hero_charge, now) if other >= 0 else None

        wave: Optional[int] = None
        wave_total: Optional[int] = None
        wave, wave_total = parse_wave_text(wave_raw)

        boss = self._view_text(screen, "screen_pve_waves", "pve_waves_progress")
        if not boss:
            boss = self._overlay_text(screen, "boss_name")
        return MatchSignals(
            mana=mana,
            wave=wave,
            wave_total=wave_total,
            time_left=time_raw or self._overlay_text(screen, "time_left"),
            boss=boss,
            boss_time=boss_time_raw,
            player=nicks[mine] if mine >= 0 else "",
            opponent=(",".join(n for i, n in enumerate(nicks) if i != mine)[:40] if mine >= 0 else ""),
            screen=screen,
            stamp=now,
            hero_charge=hero_charge,
            hero_ready=hero_ready,
            battle_spell_charge=spell_charge,
            battle_spell_ready=spell_ready,
            my_hero_cooldown_sec=my_cd_sec,
            opponent_mana=opp_mana,
            opponent_hero_charge=opp_hero_charge,
            # The game's own game-over banner: an ACTIVE GameObject only in
            # the last seconds of a match.
            game_over=self._game_over_active(screen),
            opponent_hero_ready=opp_hero_ready,
            opponent_hero_cooldown_sec=opp_cd_sec,
            opponent_battle_spell_charge=opp_spell_charge,
            opponent_battle_spell_ready=opp_spell_ready,
        )

    # -------------------------------------------------------------- discovery
    def _scan(self) -> int:
        """Find and verify the live GameScreen.  Runs off the board thread."""
        started = time.perf_counter()
        try:
            klass = self.ic.find_class(self.cfg["screen_class"], self.cfg["screen_namespace"])
            if klass is None:
                self.error = "GameScreen not found"
                return 0
            # Reverse instances to test newest instantiated GameScreen first.
            # In long sessions, 1400+ destroyed wrappers precede the active screen;
            # reversed order finds the live match in <5 ms instead of 30+ seconds.
            instances = list(self.ic.instances(klass, limit=4096))
            for addr in reversed(instances):
                k = self.ic.class_of(addr)
                if k is None or k.name != klass.name:
                    continue
                if self.read_screen(addr) is not None:
                    return addr
            self.error = "no live GameScreen"
            return 0
        except Exception as exc:  # process died, access lost
            self.error = str(exc)
            return 0
        finally:
            self.scans += 1
            self.scan_ms = (time.perf_counter() - started) * 1000.0

    def _discover(self) -> None:
        found = self._scan()
        with self._lock:
            self._screen = found
            self._discovering = False
            if not found:
                # A scan that starts while the match is still loading fails;
                # the old code then waited the full 30 s cooldown.  Retry soon
                # (the search itself already takes 10-20 s).
                self._next_attempt = time.monotonic() + RETRY_AFTER_FAILED_SCAN_SEC
        if found:
            logger.info("match signals: GameScreen @0x%X in %.0f ms", found, self.scan_ms)
        else:
            logger.debug("match signals: %s", self.error or "not found")

    def ensure_discovery(self) -> None:
        with self._lock:
            if self._screen or self._discovering:
                return
            now = time.monotonic()
            if now < self._next_attempt:
                return
            self._discovering = True
            self._next_attempt = now + SCAN_COOLDOWN_SEC
        threading.Thread(target=self._discover, name="match-signals-scan", daemon=True).start()

    def forget(self) -> None:
        # A cached screen that stopped being live means the match ended; the
        # next match must be discovered at once, not after the 30 s cooldown
        # that was armed for the previous successful scan.
        with self._lock:
            self._screen = 0
            self._next_attempt = 0.0
            self._my_cooldown.reset()
            self._opp_cooldown.reset()

    # -------------------------------------------------------------------- read
    @property
    def match_token(self) -> int:
        """Address of the live `GameScreen`: one value per match instance.

        Readers that cache per-match data (per-pawn damage) compare it between
        ticks; a changed token means the previous match's objects must be
        dropped instead of being mapped onto the new board.
        """
        with self._lock:
            return int(self._screen or 0)

    def read(self, board_live: bool = False) -> Optional[MatchSignals]:
        """Cheap read of the cached screen; never scans on the calling thread."""
        with self._lock:
            screen = self._screen
        if screen:
            snapshot = self.read_screen(screen)
            if snapshot is not None:
                return snapshot
            self.forget()
        if board_live:
            self.ensure_discovery()
        return None

    def is_discovering(self) -> bool:
        """Lightweight discovery flag without the status() process-memory reads."""
        with self._lock:
            return bool(self._discovering)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            screen = self._screen
        name = ""
        if screen:
            try:
                name = inspect(self.ic, screen, self._ucfg).name
            except Exception:
                name = ""
        return {
            "screen": screen,
            "screen_name": name,
            "discovering": self._discovering,
            "scans": self.scans,
            "scan_ms": self.scan_ms,
            "error": self.error,
        }
