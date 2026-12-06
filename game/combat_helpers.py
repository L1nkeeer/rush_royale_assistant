"""Combat decision helpers for deck mana power-ups and event barrel feeding."""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from ai.archetypes import ArchetypeEngine
from ai.modifier_advisor import extract_viewport
from game.units import unit_slug

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    _HAS_CV = True
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore
    np = None  # type: ignore
    _HAS_CV = False

UPGRADE_COST_BY_LEVEL: Dict[int, int] = {1: 100, 2: 200, 3: 400, 4: 700}

_CARRY_DPS_SLUGS = frozenset({
    "bard", "banshee", "boreas", "bruiser", "corsair", "cultist", "demonhunter",
    "bladedancer", "dancer", "engineer", "genie", "inquisitor", "meteor", "monk",
    "ridinghood", "sentry", "tesla", "treant", "twilight", "phoenix",
})
_UTILITY_LOW_UPGRADE_SLUGS = frozenset({
    "dryad", "harlequin", "mime", "summoner", "scrapper", "priestess", "portal",
    "portalkeeper", "demonologist", "cauldron", "shaman", "stasis", "witch",
    "clock", "trapper", "chemist", "frost", "coldmage", "icemage", "sword",
    "enchantedsword", "knightstatue", "grindstone", "banner", "hex",
    "gunslinger", "kobold", "reaper", "vampire", "executioner",
})
_BARREL_FODDER_SLUGS = frozenset({
    "dryad", "harlequin", "mime", "summoner", "scrapper", "priestess", "portal",
})
_DEFAULT_DECK_ROI = (0.037, 0.897, 0.747, 0.095)
_DEFAULT_BARREL_ROI = (0.885, 0.675, 0.095, 0.068)

try:
    from vision.upgrade_detector import UpgradeDetector as _UpgradeDetector
except Exception:  # pragma: no cover
    _UpgradeDetector = None  # type: ignore


def _norm_slug(name: Optional[str]) -> str:
    return unit_slug(name or "")


def _resolve_deck_roi(calib: Any) -> Tuple[float, float, float, float]:
    if calib is None:
        return _DEFAULT_DECK_ROI
    prof = getattr(calib, "profile", None)
    roi = getattr(prof, "deck", None) if prof is not None else None
    if roi is None:
        roi = getattr(calib, "deck_cards_roi", None)
    if roi is None:
        roi = getattr(calib, "deck", None)
    if isinstance(roi, (list, tuple)) and len(roi) >= 4:
        return (float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))
    if all(hasattr(roi, attr) for attr in ("x", "y", "w", "h")):
        return (float(roi.x), float(roi.y), float(roi.w), float(roi.h))
    return _DEFAULT_DECK_ROI


def _inspect_deck_card_slot(
    frame: Optional[Any],
    slot_idx: int,
    calib: Any = None,
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[bool, Optional[int]]:
    """
    Returns (has_cyan_mana_cost, detected_badge_level) for card `slot_idx` (0..4).
    Checks both the bottom cyan mana bottle/price and top-left `MAX` / `L.1` badge.
    """
    vp = extract_viewport(frame, viewport_offset)
    if vp is None or not _HAS_CV or not (0 <= slot_idx < 5):
        return True, None
    try:
        h, w = vp.shape[:2]
        dx, dy, dw, dh = _resolve_deck_roi(calib)
        slot_w = dw / 5.0
        x1 = max(0, int((dx + slot_idx * slot_w) * w))
        x2 = min(w, int((dx + (slot_idx + 1) * slot_w) * w))
        y_top = max(0, int(dy * h))
        y_bot = min(h, int((dy + dh) * h))
        y1 = max(0, int((dy + dh * 0.70) * h))
        y2 = min(h, int((dy + dh * 1.06) * h))
        if x2 <= x1 or y2 <= y1:
            return True, None

        hsv = cv2.cvtColor(vp[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        # Active upgrade price is cyan/sky-blue mana bottle + digits.
        # Plain white/gold `MAX` banners or no-cost passive cards lack cyan pixels.
        cyan = float(
            np.mean(
                (hsv[:, :, 0] >= 80)
                & (hsv[:, :, 0] <= 114)
                & (hsv[:, :, 1] >= 65)
                & (hsv[:, :, 2] >= 135)
            )
        )
        has_cyan = cyan >= 0.012

        badge_lvl: Optional[int] = None
        if _UpgradeDetector is not None and (y_bot - y_top) >= 16 and (x2 - x1) >= 20:
            card_crop = vp[y_top:y_bot, x1:x2]
            det_lvl, det_conf = _UpgradeDetector._read_badge(card_crop)
            if det_lvl is not None and det_conf >= 0.80 and int(det_lvl) in (1, 5):
                badge_lvl = int(det_lvl)

        # If a bright cyan mana cost flask + digits is clearly shown at the bottom,
        # never let a stray top-left bright pixel classify the card as MAX.
        if has_cyan:
            return True, (1 if badge_lvl == 1 else None)
        if badge_lvl is not None and badge_lvl >= 5:
            return False, 5
        return False, badge_lvl
    except Exception:
        return True, None


def _card_has_mana_upgrade_badge(
    frame: Optional[Any],
    slot_idx: int,
    calib: Any = None,
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> bool:
    """True when slot `slot_idx` displays a cyan mana cost and is NOT marked MAX."""
    has_cost, badge_lvl = _inspect_deck_card_slot(
        frame, slot_idx, calib=calib, viewport_offset=viewport_offset
    )
    if badge_lvl is not None and badge_lvl >= 5:
        return False
    return has_cost


class DeckUpgradeTracker:
    """
    Tracks per-slot deck upgrade levels (L1..L5) across a live match using:
    1) Expected mana decrease confirmation after clicking slot `i`
    2) Visual `MAX` badge detection in `deck_roi`
    3) Automatic lockout when clicking a slot causes no mana spend (already MAX / unupgradable)
    """

    def __init__(self) -> None:
        self.slot_levels: Dict[int, int] = {i: 1 for i in range(5)}
        self.slot_cooldowns: Dict[int, float] = {}
        self.locked_until: Dict[int, float] = {}
        self.no_drop_strikes: Dict[int, int] = {}
        self.pending_click: Optional[Tuple[int, int, int, float]] = None
        self._deck_sig: Tuple[str, ...] = ()
        self._had_match_activity: bool = False
        self._non_match_ticks: int = 0

    def reset(self) -> None:
        self.slot_levels = {i: 1 for i in range(5)}
        self.slot_cooldowns.clear()
        self.locked_until.clear()
        self.no_drop_strikes.clear()
        self.pending_click = None
        self._had_match_activity = False
        self._non_match_ticks = 0

    def observe(
        self,
        state: Any,
        frame: Optional[Any] = None,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        calib: Any = None,
        now: Optional[float] = None,
    ) -> None:
        if state is None:
            return
        cur_t = time.monotonic() if now is None else now
        if getattr(state, "game_screen_state", "IN_MATCH") != "IN_MATCH":
            self._non_match_ticks += 1
            if self._non_match_ticks >= 4 and self._had_match_activity:
                self.reset()
            return
        self._non_match_ticks = 0

        board = getattr(state, "board", None)
        cells = getattr(board, "cells", []) if board else []
        occupied = sum(
            1 for c in cells if getattr(c, "occupied", False) and not getattr(c, "is_empty", True)
        )
        mana_raw = getattr(state, "mana", None)
        try:
            mana_val = int(mana_raw) if mana_raw is not None else None
        except (TypeError, ValueError):
            mana_val = None

        deck_sig = tuple(_norm_slug(u) for u in (getattr(state, "hand_units", None) or getattr(state, "deck_units", None) or [])[:5])
        if deck_sig and any(deck_sig) and self._deck_sig and deck_sig != self._deck_sig and occupied <= 1:
            self.reset()
        if deck_sig and any(deck_sig):
            self._deck_sig = deck_sig

        if occupied >= 3 or any(lvl > 1 for lvl in self.slot_levels.values()):
            self._had_match_activity = True
        elif occupied == 0 and self._had_match_activity and mana_val is not None and mana_val <= 600:
            self.reset()

        # Check pending upgrade confirmation via mana delta (2.8s window covers high >500ms ping)
        if self.pending_click is not None and mana_val is not None:
            p_slot, mana_before, expected_cost, ts = self.pending_click
            dt = cur_t - ts
            if mana_val <= mana_before - max(60, int(expected_cost * 0.70)):
                self.slot_levels[p_slot] = min(5, max(self.slot_levels.get(p_slot, 1), 1) + 1)
                self.no_drop_strikes[p_slot] = 0
                self.locked_until.pop(p_slot, None)
                self.pending_click = None
            elif dt >= 1.45:
                strikes = self.no_drop_strikes.get(p_slot, 0) + 1
                self.no_drop_strikes[p_slot] = strikes
                if strikes >= 2:
                    # Clicking twice caused zero mana decrease -> card is already MAX or unupgradable
                    self.slot_levels[p_slot] = 5
                    self.locked_until[p_slot] = cur_t + 45.0
                else:
                    self.locked_until[p_slot] = cur_t + 12.0
                self.pending_click = None

        # Sync explicit visual badges (`MAX` / `L.1`) when available
        state_upgs = dict(getattr(state, "upgrade_levels", {}) or {})
        for idx in range(5):
            lvl_u = state_upgs.get(f"unit_{idx + 1}")
            if isinstance(lvl_u, (int, float)) and int(lvl_u) >= 5:
                self.slot_levels[idx] = 5

        if frame is not None:
            for idx in range(5):
                has_cost, badge_lvl = _inspect_deck_card_slot(
                    frame, idx, calib=calib, viewport_offset=viewport_offset
                )
                if badge_lvl == 5:
                    self.slot_levels[idx] = 5
                elif not has_cost and self._had_match_activity and self.slot_levels.get(idx, 1) >= 4:
                    self.slot_levels[idx] = 5

    def record_click(
        self,
        slot_idx: int,
        mana_before: Optional[int],
        expected_cost: int,
        now: Optional[float] = None,
    ) -> None:
        cur_t = time.monotonic() if now is None else now
        self.slot_cooldowns[slot_idx] = cur_t
        self.locked_until[slot_idx] = max(self.locked_until.get(slot_idx, 0.0), cur_t + 2.4)
        if mana_before is not None:
            self.pending_click = (int(slot_idx), int(mana_before), int(expected_cost), cur_t)


class HeroCooldownTracker:
    """
    Persistent Hero ability cooldown tracker that prevents double-pressing while on
    cooldown and preserves active cooldown across temporary memory rescan gaps.
    """

    def __init__(self) -> None:
        self.last_press_time: float = 0.0
        self.cooldown_until: float = 0.0
        self.waiting_for_drop: bool = False
        self.saw_cooldown_cycle: bool = False
        self._non_match_ticks: int = 0

    def reset(self) -> None:
        self.last_press_time = 0.0
        self.cooldown_until = 0.0
        self.waiting_for_drop = False
        self.saw_cooldown_cycle = False
        self._non_match_ticks = 0

    def record_press(self, now: Optional[float] = None, min_cooldown_sec: float = 15.0) -> None:
        cur_t = time.monotonic() if now is None else now
        self.last_press_time = cur_t
        self.cooldown_until = max(self.cooldown_until, cur_t + max(4.0, float(min_cooldown_sec)))
        self.waiting_for_drop = True
        self.saw_cooldown_cycle = False

    def observe(
        self,
        state: Any,
        now: Optional[float] = None,
        min_cooldown_sec: float = 15.0,
    ) -> None:
        if state is None:
            return
        cur_t = time.monotonic() if now is None else now
        if getattr(state, "game_screen_state", "IN_MATCH") != "IN_MATCH":
            self._non_match_ticks += 1
            if self._non_match_ticks >= 4:
                self.reset()
            return
        self._non_match_ticks = 0

        charge = getattr(state, "hero_ability_charge", None)
        ready = getattr(state, "hero_ability_ready", None)
        cd_sec = getattr(state, "my_hero_cooldown_sec", None)

        if (charge is not None and float(charge) < 0.90) or (ready is False):
            self.waiting_for_drop = False
            self.saw_cooldown_cycle = True

        if cd_sec is not None:
            try:
                cd_f = float(cd_sec)
                if cd_f > 0.2:
                    self.cooldown_until = cur_t + cd_f
                elif ready is True and not self.waiting_for_drop:
                    self.cooldown_until = 0.0
            except (TypeError, ValueError):
                pass

        # Guard window immediately after click before HUD/memory reflects cooldown drop
        post_guard = max(4.0, min(8.0, float(min_cooldown_sec) * 0.5))
        if self.waiting_for_drop and (cur_t - self.last_press_time) < post_guard:
            state.hero_ability_ready = False
            state.hero_ability = "COOLDOWN"
            state.my_hero_cooldown_sec = round(max(1.0, self.cooldown_until - cur_t), 1)
            return

        # Memory rescan / temporary None gap while still known to be on cooldown
        if (ready is None or ready is False) and cur_t < self.cooldown_until:
            state.hero_ability_ready = False
            state.hero_ability = "COOLDOWN"
            if cd_sec is None:
                state.my_hero_cooldown_sec = round(max(0.5, self.cooldown_until - cur_t), 1)

    def can_trigger(
        self,
        state: Any,
        trigger_mode: str = "always",
        now: Optional[float] = None,
        min_cooldown_sec: float = 15.0,
    ) -> Tuple[bool, str]:
        if state is None or getattr(state, "hero_ability_ready", None) is not True:
            return False, "Hero not ready"
        cur_t = time.monotonic() if now is None else now
        floor = max(3.0, float(min_cooldown_sec))
        since_press = cur_t - self.last_press_time
        if self.last_press_time > 0.0:
            if since_press < floor and not (self.saw_cooldown_cycle and since_press >= max(4.0, floor * 0.5)):
                return False, f"Hero CD guard ({since_press:.1f}s < {floor:.0f}s)"
        mode = str(trigger_mode or "always").strip().lower()
        danger_known = bool(getattr(state, "danger_known", False))
        danger = float(getattr(state, "danger_level", 0.0) or 0.0)
        boss_sec = getattr(state, "boss_timer_sec", None)
        boss_soon = boss_sec is not None and float(boss_sec) <= 10.0
        if mode == "danger_55":
            if not ((danger_known and danger >= 0.55) or boss_soon):
                return False, "Waiting for 55% threat"
        elif mode == "boss_crit":
            if not ((danger_known and danger >= 0.75) or boss_soon):
                return False, "Waiting for boss / 75% threat"
        return True, "READY"


def choose_deck_upgrade_slot(
    state: Any,
    fallback_deck_units: Optional[Iterable[str]] = None,
    frame: Optional[Any] = None,
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
    calib: Any = None,
    slot_cooldowns: Optional[Mapping[int, float]] = None,
    now: Optional[float] = None,
    cooldown_sec: float = 4.5,
    known_levels: Optional[Mapping[int, int]] = None,
    locked_until: Optional[Mapping[int, float]] = None,
    max_level: int = 5,
    mana_reserve: int = 0,
    priority: str = "dps_only",
    allowed_slots: Optional[Iterable[int]] = None,
) -> Optional[Tuple[int, str, int]]:
    """
    Selects the best deck card slot (0..4) for mana power-up (L1->L5) and returns
    (slot_idx, slug, mana_cost), or None if summoning should take precedence or no slot qualifies.
    """
    if state is None:
        return None
    if getattr(state, "game_screen_state", "IN_MATCH") != "IN_MATCH":
        return None
    mana = getattr(state, "mana", None)
    if mana is None:
        return None
    try:
        mana_val = int(mana)
    except (TypeError, ValueError):
        return None

    board = getattr(state, "board", None)
    cells = getattr(board, "cells", []) if board else []
    occupied = sum(1 for c in cells if getattr(c, "occupied", False) and not getattr(c, "is_empty", True))
    total_cells = int(getattr(board, "total_cells", 15) or 15) if board else 15
    free_cells = max(0, total_cells - occupied)
    summon_cost = int(getattr(state, "summon_cost", None) or 100)

    # Establish early board presence first unless mana already overflowed
    if occupied < 6 and mana_val < 450:
        return None

    # Resolve unit slugs per card slot (0..4)
    raw_slots = list(getattr(state, "hand_units", []) or [])
    if len(raw_slots) < 5:
        deck_list = list(getattr(state, "deck_units", []) or fallback_deck_units or [])
        for i in range(5):
            if i >= len(raw_slots):
                raw_slots.append(deck_list[i] if i < len(deck_list) else "")

    # Aggregate live board rank, DPS, and current upgrade level per unit slug
    rank_sum: Dict[str, int] = {}
    dmg_sum: Dict[str, float] = {}
    board_lvl: Dict[str, int] = {}
    pawn_damage = dict(getattr(state, "pawn_damage", {}) or {})
    state_upgrades = dict(getattr(state, "upgrade_levels", {}) or {})

    for cell in cells:
        if getattr(cell, "is_empty", True) or not getattr(cell, "occupied", False):
            continue
        slug = _norm_slug(getattr(cell, "unit_type", ""))
        if not slug or slug in ("unknown", "empty", "none"):
            continue
        r = max(1, int(getattr(cell, "rank", 1) or 1))
        rank_sum[slug] = rank_sum.get(slug, 0) + r
        lbl = getattr(cell, "label", "")
        dmg_sum[slug] = dmg_sum.get(slug, 0.0) + float(pawn_damage.get(lbl, 0.0) or 0.0)
        ulvl = int(getattr(cell, "upgrade_level", 1) or 1)
        if slug not in board_lvl or ulvl > board_lvl[slug]:
            board_lvl[slug] = ulvl

    total_board_dmg = sum(dmg_sum.values())
    cur_t = time.monotonic() if now is None else now
    cd_map = slot_cooldowns or {}
    locks = locked_until or {}
    k_lvls = known_levels or {}
    cap_lvl = max(1, min(5, int(max_level)))
    reserve_mana = max(0, int(mana_reserve))
    prio_mode = str(priority or "dps_only").strip().lower()
    allowed_set = set()
    if allowed_slots is not None:
        for s in allowed_slots:
            try:
                si = int(s)
                if 0 <= si < 5:
                    allowed_set.add(si)
            except (TypeError, ValueError):
                continue

    # Detect whether any known carry-DPS card is present on board/hand so utility fodder isn't upgraded instead
    has_carry_on_board = any((slug in _CARRY_DPS_SLUGS and r > 0) for slug, r in rank_sum.items())

    best: Optional[Tuple[float, int, str, int]] = None
    for idx in range(5):
        if allowed_set and idx not in allowed_set:
            continue
        if (cur_t - float(cd_map.get(idx, 0.0))) < cooldown_sec:
            continue
        if float(locks.get(idx, 0.0)) > cur_t:
            continue
        slug = _norm_slug(raw_slots[idx] if idx < len(raw_slots) else "")
        if not allowed_set and prio_mode in ("dps_only", "selected_slots"):
            # Only upgrade explicit DPS carry units (or highest-DPS unit on board when no standard carry slug matches)
            if slug in _UTILITY_LOW_UPGRADE_SLUGS:
                continue
            if has_carry_on_board and slug not in _CARRY_DPS_SLUGS:
                continue
        if not allowed_set and prio_mode == "dps_first" and has_carry_on_board and slug in _UTILITY_LOW_UPGRADE_SLUGS:
            # Never burn carry mana on utility fodder in dps_first once a carry is on board
            continue
        if slug in _UTILITY_LOW_UPGRADE_SLUGS:
            # Utility merge fodder typically isn't worth early upgrades (and slot 4 often has no cost)
            role_mult = 0.08
        elif slug in _CARRY_DPS_SLUGS:
            role_mult = 2.6
        elif slug:
            role_mult = 1.0
        else:
            role_mult = 0.35

        badge_lvl: Optional[int] = None
        if frame is not None:
            has_cost, badge_lvl = _inspect_deck_card_slot(
                frame, idx, calib=calib, viewport_offset=viewport_offset
            )
            if not has_cost or (badge_lvl is not None and badge_lvl >= 5):
                continue

        # Must have active presence on board before spending mana upgrading it
        on_board_ranks = rank_sum.get(slug, 0)
        if slug and rank_sum and on_board_ranks <= 0:
            continue

        cur_lvl = max(
            int(board_lvl.get(slug, 1) or 1),
            int(state_upgrades.get(slug, state_upgrades.get(f"unit_{idx + 1}", 1)) or 1),
            int(k_lvls.get(idx, 1) or 1),
            int(badge_lvl or 1),
        )
        cur_lvl = max(1, min(5, cur_lvl))
        if cur_lvl >= cap_lvl:
            continue

        cost = UPGRADE_COST_BY_LEVEL.get(cur_lvl, 700)
        if mana_val < cost + reserve_mana:
            continue
        # Reserve summon mana unless board is mostly full (>= 11)
        if free_cells > 0 and occupied < 11 and mana_val < (cost + summon_cost + reserve_mana):
            continue

        dmg_share = (dmg_sum.get(slug, 0.0) / total_board_dmg) if total_board_dmg > 0 else 0.0
        presence = float(on_board_ranks) if on_board_ranks > 0 else 1.0
        if prio_mode == "cheapest":
            roi_score = (1000.0 / float(cost)) + role_mult * 0.5 + presence * 0.05
        elif prio_mode == "even":
            roi_score = float(6 - cur_lvl) * 50.0 + role_mult * 2.0 - (float(cost) / 200.0)
        else:
            raw_value = (presence + dmg_share * 8.0) * role_mult
            roi_score = raw_value / (float(cost) / 100.0)

        if best is None or roi_score > best[0]:
            best = (roi_score, idx, slug or f"slot_{idx + 1}", cost)

    if best is None:
        return None
    return best[1], best[2], best[3]


def is_event_barrel_visible(
    frame: Optional[Any],
    barrel_roi: Tuple[float, float, float, float] = _DEFAULT_BARREL_ROI,
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> bool:
    """True when the wooden event barrel beside the right edge of the board is visible."""
    vp = extract_viewport(frame, viewport_offset)
    if vp is None:
        return False
    try:
        h, w = vp.shape[:2]
        rx, ry, rw, rh = barrel_roi
        x1, y1 = max(0, int(rx * w)), max(0, int(ry * h))
        x2, y2 = min(w, int((rx + rw) * w)), min(h, int((ry + rh) * h))
        if x2 <= x1 or y2 <= y1:
            return False
        hsv = cv2.cvtColor(vp[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        wood_mask = (hsv[:, :, 0] >= 6) & (hsv[:, :, 0] <= 25) & (hsv[:, :, 1] >= 85) & (hsv[:, :, 2] >= 65) & (hsv[:, :, 2] <= 230)
        return float(np.mean(wood_mask)) >= 0.22
    except Exception:
        return False


def select_barrel_sacrifice_cell(
    state: Any,
    config: Optional[Any] = None,
    recent_cells: Optional[Mapping[str, float]] = None,
    now: Optional[float] = None,
    cell_cooldown_sec: float = 5.0,
) -> Optional[Tuple[str, str]]:
    """
    Chooses the lowest-value occupied pawn to drag into the Event Barrel when the
    board is full (15/15). Protects high-rank carries and archetype keystone formations.
    """
    board = getattr(state, "board", None)
    cells = getattr(board, "cells", []) if board else []
    occupied = [
        c for c in cells
        if getattr(c, "occupied", False)
        and not getattr(c, "is_empty", True)
        and str(getattr(c, "unit_type", "")).upper() not in ("", "EMPTY", "NONE", "UNKNOWN", "?")
    ]
    if len(occupied) < 15:
        return None

    engine = ArchetypeEngine()
    arch_override = getattr(config, "deck_archetype", None) if config is not None else None
    arch = engine.detect_archetype(state, override=arch_override)
    protected = engine.find_protected_cells(state, arch)

    pawn_damage = dict(getattr(state, "pawn_damage", {}) or {})
    total_dmg = sum(float(v or 0.0) for v in pawn_damage.values())
    counts: Dict[str, int] = {}
    for c in occupied:
        s = _norm_slug(getattr(c, "unit_type", ""))
        counts[s] = counts.get(s, 0) + 1

    cur_t = time.monotonic() if now is None else now
    rec = recent_cells or {}

    best: Optional[Tuple[float, str, str]] = None
    for c in occupied:
        lbl = str(getattr(c, "label", "")).upper()
        if not lbl or (cur_t - float(rec.get(lbl, 0.0))) < cell_cooldown_sec:
            continue
        rank = max(1, int(getattr(c, "rank", 1) or 1))
        slug = _norm_slug(getattr(c, "unit_type", ""))
        dmg = float(pawn_damage.get(lbl, 0.0) or 0.0)
        dmg_share = (dmg / total_dmg) if total_dmg > 0 else 0.0

        # Lower cost = better candidate to sacrifice into the barrel
        cost = float(rank * 100) + dmg_share * 250.0
        if lbl in protected:
            cost += 500.0
        if slug in _CARRY_DPS_SLUGS:
            cost += 80.0
            if counts.get(slug, 0) <= 1:
                cost += 120.0
        elif slug in _BARREL_FODDER_SLUGS:
            cost -= 25.0
        if counts.get(slug, 0) >= 3 and rank == 1:
            cost -= 15.0

        if best is None or cost < best[0]:
            reason = f"Feed {c.unit_type} R{rank} ({lbl}) into Event Barrel"
            best = (cost, lbl, reason)

    if best is None:
        return None
    return best[1], best[2]
