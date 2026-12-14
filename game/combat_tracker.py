"""
Combat tracker for tactical in-game overlay and AI decisions:
1. Tracks Scrapper (Утильщик) eat counts per cell (0..3 before board rank up).
2. Tracks Enchanted Sword (Зачарованный Меч) blue orb buffs per combat pawn (0..10).
3. Tracks Boss threats and targeted cells (Warlock meteor, Assassin blades, Dark Priest curse)
   to trigger emergency dodge arrows.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Set

from game.action import ActionRecord
from game.cell import Cell
from game.game_state import GameState
from game.units import unit_slug
from vision.dodge_detector import BossStrikeDetector

try:
    import rr_core as _rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core as _rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _rr_core = None
        _HAVE_RR_CORE = False

logger = logging.getLogger("CombatTracker")

SCRAPPER_SLUGS = frozenset(("scrapper", "dragon", "herodragon", "pawnherodragon", "дракон", "утильщик", "скраппер"))
SWORD_SLUGS = frozenset(("sword", "mysticalsword", "волшебныймеч", "меч"))
KEYSTONE_DPS_SLUGS = frozenset(
    (
        "inquisitor",
        "cultist",
        "monk",
        "bladedancer",
        "blade_dancer",
        "demonhunter",
        "demon_hunter",
        "bruiser",
        "boreas",
        "genie",
        "tesla",
        "zealot",
        "riding_hood",
    )
)

CHEMIST_SLUGS = frozenset(("chemist", "химик"))
TRAPPER_SLUGS = frozenset(("trapper", "траппер", "ловушечник"))
SHARPSHOOTER_SLUGS = frozenset(("sharpshooter", "снайпер"))

THREAT_BOSSES = {
    "WARLOCK": "warlock",
    "КОЛДУН": "warlock",
    "ASSASSIN": "assassin",
    "АССАСИН": "assassin",
    "PRIEST": "priest",
    "СВЯЩЕННИК": "priest",
    "ГРАНДМАСТЕР": "priest",
    "GRANDMASTER": "priest",
}

DEBUFF_PENALTIES = {
    "warlock": -40.0,
    "assassin": -50.0,
    "priest": -60.0,
    "curse": -100.0,
    "pudding": -25.0,
}


class CombatTracker:
    """Tracks pawn stacks (Scrapper absorbs, Sword orbs) and boss threat targets."""

    def __init__(self):
        self.scrapper_stacks: Dict[str, int] = {}  # cell_label -> eat count (0..3)
        self.sword_stacks: Dict[str, int] = {}     # cell_label -> orb count (0..10)
        self.targeted_cells: Dict[str, str] = {}   # cell_label -> boss threat type
        self.boss_armor_broken_pct: float = 0.0
        self.pawn_armor_debuff: Dict[str, float] = {}   # cell_label -> negative %
        self.pawn_shred_output: Dict[str, float] = {}   # cell_label -> positive %
        self._dodged_cells: Set[str] = set()
        self._threat_start_time: float = 0.0
        self._strike_detector = BossStrikeDetector()

    def reset(self) -> None:
        """Resets tracking state on new match start."""
        self.scrapper_stacks.clear()
        self.sword_stacks.clear()
        self.targeted_cells.clear()
        self.boss_armor_broken_pct = 0.0
        self.pawn_armor_debuff.clear()
        self.pawn_shred_output.clear()
        self._dodged_cells.clear()
        self._threat_start_time = 0.0
        self._strike_detector.reset()

    def update(
        self,
        state: GameState,
        action: Optional[ActionRecord] = None,
        frame: Optional[object] = None,
        calib: Optional[object] = None,
        viewport_offset: Optional[tuple] = None,
    ) -> None:
        """Updates combat counters based on current board state and recent actions."""
        if state is None or state.board is None:
            return

        board = state.board
        if _HAVE_RR_CORE and hasattr(_rr_core, "compute_combat_step_py"):
            cells_payload = []
            for cell in board.cells:
                is_empty = bool(cell.is_empty)
                u_clean = "" if is_empty else unit_slug(cell.unit_type).lower().replace("_", "")
                cells_payload.append((
                    cell.label,
                    u_clean,
                    int(cell.rank or 0),
                    int(getattr(cell, "upgrade_level", 1) or 1),
                    is_empty,
                ))
            upgrades_raw = getattr(state, "upgrade_levels", None) or {}
            upgrades_int = {}
            for uk, uv in upgrades_raw.items():
                try:
                    upgrades_int[str(uk)] = int(uv or 1)
                except (TypeError, ValueError):
                    pass

            act_tuple = None
            if action is not None and getattr(action, "is_player_action", True):
                act_raw = getattr(action, "action_type", getattr(action, "action", None))
                act_val = str(getattr(act_raw, "value", act_raw) or "").upper()
                mkind = str(getattr(action, "merge_kind", "") or "").lower()
                act_unit = unit_slug(getattr(action, "unit_type", "")).lower().replace("_", "")
                act_tuple = (
                    True,
                    act_val,
                    str(getattr(action, "source_cell", None) or ""),
                    str(getattr(action, "target_cell", None) or ""),
                    mkind,
                    act_unit,
                )

            (
                self.scrapper_stacks,
                self.sword_stacks,
                self.targeted_cells,
                dodged,
                self.pawn_shred_output,
                self.pawn_armor_debuff,
                self.boss_armor_broken_pct,
            ) = _rr_core.compute_combat_step_py(
                cells_payload,
                upgrades_int,
                self.scrapper_stacks,
                self.sword_stacks,
                self.targeted_cells,
                act_tuple,
            )
            if dodged:
                self._dodged_cells.add(dodged)
                logger.info(f"Targeted cell {dodged} successfully dodged threat via merge!")
        else:
            live_labels: Set[str] = set()

            # 1. Update Scrapper stacks
            for cell in board.cells:
                if cell.is_empty:
                    continue
                lbl = cell.label
                live_labels.add(lbl)
                u_clean = unit_slug(cell.unit_type).lower().replace("_", "")
                if u_clean in SCRAPPER_SLUGS and lbl not in self.scrapper_stacks:
                    self.scrapper_stacks[lbl] = 0

            for lbl in list(self.scrapper_stacks.keys()):
                if lbl not in live_labels:
                    self.scrapper_stacks.pop(lbl, None)
            for lbl in list(self.sword_stacks.keys()):
                if lbl not in live_labels:
                    self.sword_stacks.pop(lbl, None)

            if action is not None and getattr(action, "is_player_action", True):
                src_lbl = getattr(action, "source_cell", None)
                tgt_lbl = getattr(action, "target_cell", None)
                if src_lbl in self.targeted_cells:
                    self.targeted_cells.pop(src_lbl, None)
                    self._dodged_cells.add(src_lbl)
                    logger.info(f"Targeted cell {src_lbl} successfully dodged threat via merge!")

                act_raw = getattr(action, "action_type", getattr(action, "action", None))
                act_val = str(getattr(act_raw, "value", act_raw) or "").upper()
                mkind = str(getattr(action, "merge_kind", "") or "").lower()
                both_scrappers = bool(src_lbl in self.scrapper_stacks and tgt_lbl in self.scrapper_stacks)
                is_consume_act = (
                    act_val == "CONSUME"
                    or mkind in ("scrapper_consume", "dragon_consume")
                    or (
                        act_val == "MERGE"
                        and mkind in ("", "standard")
                        and bool(src_lbl and tgt_lbl)
                        and not both_scrappers
                        and (tgt_lbl in self.scrapper_stacks or src_lbl in self.scrapper_stacks)
                    )
                )
                is_sword_merge = act_val == "MERGE" and mkind not in ("dryad_upgrade", "harlequin_copy", "scrapper_consume", "dragon_consume")

                if is_consume_act:
                    if tgt_lbl and tgt_lbl in self.scrapper_stacks:
                        curr = self.scrapper_stacks.get(tgt_lbl, 0)
                        self.scrapper_stacks[tgt_lbl] = (curr + 1) % 4
                    elif src_lbl and src_lbl in self.scrapper_stacks:
                        curr = self.scrapper_stacks.pop(src_lbl, 0)
                        if tgt_lbl:
                            self.scrapper_stacks[tgt_lbl] = (curr + 1) % 4

                act_unit = unit_slug(getattr(action, "unit_type", "")).lower().replace("_", "")
                if is_sword_merge and act_unit in SWORD_SLUGS:
                    dps_cells = []
                    for cell in board.cells:
                        if cell.is_empty or cell.label in (src_lbl, tgt_lbl):
                            continue
                        c_clean = unit_slug(cell.unit_type).lower().replace("_", "")
                        if c_clean in KEYSTONE_DPS_SLUGS or cell.rank >= 2:
                            dps_cells.append(cell.label)
                    if not dps_cells:
                        dps_cells = [c.label for c in board.cells if not c.is_empty and c.label not in (src_lbl, tgt_lbl)]
                    if dps_cells:
                        target_dps = dps_cells[0]
                        cur_orbs = self.sword_stacks.get(target_dps, 0)
                        self.sword_stacks[target_dps] = min(10, cur_orbs + 1)

            self.pawn_shred_output.clear()
            self.pawn_armor_debuff.clear()
            shred_candidates: List[float] = []
            upgrades = getattr(state, "upgrade_levels", {}) or {}
            for cell in board.cells:
                if cell.is_empty:
                    continue
                lbl = cell.label
                u_clean = unit_slug(cell.unit_type).lower().replace("_", "")
                r = max(1, int(cell.rank or 1))
                upg = int(upgrades.get(u_clean, 1) or getattr(cell, "upgrade_level", 1) or 1)
                if u_clean in CHEMIST_SLUGS:
                    shred = min(77.0, 38.0 + (r - 1) * 6.5 + (upg - 1) * 2.5)
                    self.pawn_shred_output[lbl] = round(shred, 1)
                    shred_candidates.append(shred)
                elif u_clean in TRAPPER_SLUGS:
                    shred = min(55.0, 25.0 + (r - 1) * 5.0 + (upg - 1) * 2.0)
                    self.pawn_shred_output[lbl] = round(shred, 1)
                    shred_candidates.append(shred)
                elif u_clean in SHARPSHOOTER_SLUGS:
                    shred = min(40.0, 20.0 + (r - 1) * 3.0)
                    self.pawn_shred_output[lbl] = round(shred, 1)
                    shred_candidates.append(shred)
            if shred_candidates:
                primary_shred = max(shred_candidates)
                secondary = [s for s in shred_candidates if s != primary_shred]
                self.boss_armor_broken_pct = round(min(80.0, primary_shred + sum(s * 0.25 for s in secondary)), 1)
            else:
                self.boss_armor_broken_pct = 0.0

        # 3. Process Boss Threat & Dodge Detection (Visual HSV strike detector + timer fallback)
        visual_targets: Dict[str, str] = {}
        if frame is not None:
            try:
                visual_targets = self._strike_detector.detect_targeted_cells(
                    frame,
                    state,
                    calib=calib,
                    viewport_offset=viewport_offset,
                )
            except Exception:
                logger.debug("Visual dodge detection failed", exc_info=True)

        if visual_targets:
            for lbl, threat in visual_targets.items():
                if lbl not in self._dodged_cells:
                    self.targeted_cells[lbl] = threat
            self._threat_start_time = time.monotonic()

        upcoming = str(getattr(state, "upcoming_boss", "") or "").upper()
        boss_timer = getattr(state, "boss_timer_sec", None)
        threat_type = None

        for b_key, b_val in THREAT_BOSSES.items():
            if b_key in upcoming:
                threat_type = b_val
                break

        # Check if threat boss is approaching or active
        is_threat_active = False
        if threat_type:
            # Active when countdown is under 12s or 0 (boss fight active)
            if boss_timer is not None and (0.0 <= boss_timer <= 12.0):
                is_threat_active = True
            elif not boss_timer or boss_timer <= 0:
                is_threat_active = True

        # Fallback heuristic only when no live camera frame or no visual strike active
        if frame is None and is_threat_active and threat_type:
            if not self.targeted_cells:
                # Target the highest priority vulnerable unit (highest rank or DPS)
                best_target: Optional[Cell] = None
                best_rank = -1
                for cell in board.cells:
                    if cell.is_empty or cell.label in self._dodged_cells:
                        continue
                    # Check if cell has a mergeable pair on board (so it can dodge!)
                    has_pair = any(
                        p.label != cell.label
                        and not p.is_empty
                        and p.rank == cell.rank
                        and (
                            unit_slug(p.unit_type) == unit_slug(cell.unit_type)
                            or unit_slug(p.unit_type) == "mime"
                            or unit_slug(cell.unit_type) == "mime"
                        )
                        for p in board.cells
                    )
                    score = cell.rank * 10 + (5 if has_pair else 0)
                    if score > best_rank:
                        best_rank = score
                        best_target = cell

                if best_target is not None:
                    self.targeted_cells[best_target.label] = threat_type
                    self._threat_start_time = time.monotonic()
                    logger.info(f"Boss threat ({threat_type}) targeted on cell {best_target.label}!")

        # Clear expired threats after 8s (or 3s once visual detector stops seeing it)
        if self.targeted_cells and not visual_targets and (time.monotonic() - self._threat_start_time > (3.0 if frame is not None else 8.0)):
            self.targeted_cells.clear()
        if not is_threat_active and not visual_targets:
            self._dodged_cells.clear()

        # 4. Sync debuffs for current targeted_cells (after visual/fallback boss update)
        self.pawn_armor_debuff.clear()
        if self.targeted_cells:
            for cell in board.cells:
                if not cell.is_empty and cell.label in self.targeted_cells:
                    t_threat = self.targeted_cells[cell.label]
                    self.pawn_armor_debuff[cell.label] = DEBUFF_PENALTIES.get(t_threat.lower(), -40.0)

        # 5. Apply tracked values into state
        self.apply_to(state)

    def apply_to(self, state: GameState) -> None:
        """Applies tracked stacks, armor shred, and targeted cells to GameState and Cells."""
        if state is None:
            return

        # Combine scrapper stacks and sword stacks into pawn_stacks
        combined_stacks: Dict[str, int] = {}
        combined_stacks.update(self.scrapper_stacks)
        combined_stacks.update(self.sword_stacks)

        state.pawn_stacks = dict(combined_stacks)
        state.targeted_cells = dict(self.targeted_cells)
        state.boss_armor_broken_pct = self.boss_armor_broken_pct
        state.pawn_armor_debuff = dict(self.pawn_armor_debuff)
        state.pawn_shred_output = dict(self.pawn_shred_output)

        if state.board and state.board.cells:
            for cell in state.board.cells:
                lbl = cell.label
                cell.stacks = combined_stacks.get(lbl, 0)
                cell.is_targeted = lbl in self.targeted_cells
                cell.debuff_type = self.targeted_cells.get(lbl, "")
                if lbl in self.pawn_shred_output:
                    cell.armor_shred = self.pawn_shred_output[lbl]
                elif lbl in self.pawn_armor_debuff:
                    cell.armor_shred = self.pawn_armor_debuff[lbl]
                else:
                    cell.armor_shred = 0.0


def find_emergency_dodge_move(
    state: Optional[GameState],
    targeted_cells: Optional[Dict[str, str]] = None,
) -> Optional[tuple[str, str, str, str]]:
    """Finds an emergency escape move for a boss-targeted cell.

    Returns `(source_cell, target_cell, merge_kind, reason)` or `None`.
    Supports Portal Keeper swaps, standard / Mime merges, and Dragon / Scrapper consumes.
    """
    if state is None or getattr(state, "board", None) is None:
        return None
    board = state.board
    cells = getattr(board, "cells", []) or []
    t_map: Dict[str, str] = dict(targeted_cells if targeted_cells is not None else (getattr(state, "targeted_cells", None) or {}))
    for c in cells:
        if getattr(c, "is_targeted", False) and c.label not in t_map:
            t_map[c.label] = str(getattr(c, "debuff_type", "") or "boss")
    if not t_map:
        return None

    if _HAVE_RR_CORE and hasattr(_rr_core, "find_emergency_dodge_move_py"):
        payload = [
            (
                c.label,
                str(getattr(c, "unit_type", "") or ""),
                int(getattr(c, "rank", 1) or 1),
                not getattr(c, "is_empty", True) and bool(getattr(c, "occupied", True)),
                c.label in t_map or bool(getattr(c, "is_targeted", False)),
            )
            for c in cells
        ]
        return _rr_core.find_emergency_dodge_move_py(payload, t_map)

    targeted_occupied = [
        c for c in cells
        if not getattr(c, "is_empty", True)
        and getattr(c, "occupied", True)
        and (c.label in t_map or getattr(c, "is_targeted", False))
    ]
    if not targeted_occupied:
        return None

    targeted_labels = {c.label for c in targeted_occupied}

    def _prio(cell: Cell) -> tuple[int, int]:
        u = unit_slug(cell.unit_type).lower().replace("_", "")
        is_carry = 1 if u in KEYSTONE_DPS_SLUGS else 0
        return (int(cell.rank or 1), is_carry)

    targeted_occupied.sort(key=_prio, reverse=True)
    others = [c for c in cells if not getattr(c, "is_empty", True) and getattr(c, "occupied", True)]

    for cell in targeted_occupied:
        u_clean = unit_slug(cell.unit_type).lower().replace("_", "")
        rank = max(1, int(cell.rank or 1))
        threat = t_map.get(cell.label, "boss")

        # 1. Portal Keeper swap (preserves unit & rank; safe destination preferred)
        pk_candidates = [
            p for p in others
            if p.label != cell.label
            and int(p.rank or 1) == rank
            and unit_slug(p.unit_type).lower().replace("_", "") == "portalkeeper"
        ]
        if pk_candidates:
            pk_candidates.sort(key=lambda p: p.label in targeted_labels)
            p = pk_candidates[0]
            return (
                p.label,
                cell.label,
                "portal_swap",
                f"Dodge {threat}: Portal Keeper swap {p.label} <-> {cell.label}",
            )

        # 2. Standard / Mime merge away from the targeted tile
        if rank < 7:
            merge_candidates = [
                p for p in others
                if p.label != cell.label
                and int(p.rank or 1) == rank
                and (
                    unit_slug(p.unit_type).lower().replace("_", "") == u_clean
                    or unit_slug(p.unit_type).lower().replace("_", "") == "mime"
                    or u_clean == "mime"
                )
            ]
            if merge_candidates:
                merge_candidates.sort(key=lambda p: p.label in targeted_labels)
                p = merge_candidates[0]
                p_u = unit_slug(p.unit_type).lower().replace("_", "")
                mkind = "mime_merge" if (p_u == "mime" or u_clean == "mime") else "standard"
                return (
                    cell.label,
                    p.label,
                    mkind,
                    f"Dodge {threat}: merge {cell.label} -> {p.label}",
                )

        # 3. Feed targeted pawn into Flicker Dragon or Scrapper (if legal)
        consumers = [
            p for p in others
            if p.label != cell.label
            and unit_slug(p.unit_type).lower().replace("_", "") in SCRAPPER_SLUGS
        ]
        if consumers and u_clean not in ("dryad", "harlequin"):
            consumers.sort(
                key=lambda p: (
                    p.label in targeted_labels,
                    0 if "dragon" in unit_slug(p.unit_type).lower() else 1,
                    -int(p.rank or 1),
                )
            )
            for p in consumers:
                p_clean = unit_slug(p.unit_type).lower().replace("_", "")
                p_raw = str(getattr(p, "unit_type", "") or "").lower()
                is_dragon = "dragon" in p_clean or "dragon" in p_raw
                if is_dragon:
                    return (
                        cell.label,
                        p.label,
                        "dragon_consume",
                        f"Dodge {threat}: feed {cell.label} -> Dragon {p.label}",
                    )
                if int(p.rank or 1) >= rank and int(p.rank or 1) < 7:
                    return (
                        cell.label,
                        p.label,
                        "scrapper_consume",
                        f"Dodge {threat}: feed {cell.label} -> Scrapper {p.label}",
                    )

    return None
