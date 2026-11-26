"""
Action tracking pipeline with multi-frame stabilization.
Eliminates spurious transitions and animation artifacts by verifying:
frame t-2, frame t-1 -> ACTION WINDOW -> frame t, frame t+1 -> STABLE STATE.
"""

from __future__ import annotations

import collections
from typing import Deque, Optional, Tuple

from game.action import (
    ActionLifecycleState,
    ActionRecord,
    EventCategory,
    PlayerActionType,
    StateEventType,
)
from game.game_state import GameState


class DiffTracker:
    def __init__(self, stabilization_frames: int = 2):
        self.stabilization_frames = stabilization_frames
        self.last_stable_state: Optional[GameState] = None
        self.pending_candidate_state: Optional[GameState] = None
        self.pending_counter: int = 0
        self.lifecycle_state: ActionLifecycleState = ActionLifecycleState.NO_CHANGE
        self.recent_states: Deque[GameState] = collections.deque(maxlen=6)
        self.match_start_time: Optional[float] = None
        # A single rendered frame can contain several completed merges. Keep
        # confirmed records queued so every merge is persisted and counted.
        self.pending_actions: Deque[ActionRecord] = collections.deque()

    def set_match_start_time(self, started_at: Optional[float]) -> None:
        self.match_start_time = started_at

    def reset(self) -> None:
        self.last_stable_state = None
        self.pending_candidate_state = None
        self.pending_counter = 0
        self.lifecycle_state = ActionLifecycleState.NO_CHANGE
        self.recent_states.clear()
        self.pending_actions.clear()

    def process_state(
        self,
        current_state: GameState,
        frame_id: int = 0,
        screenshot_before: Optional[str] = None,
        screenshot_after: Optional[str] = None,
    ) -> Optional[ActionRecord]:
        """Alias for process_frame_state accepting frame_id."""
        return self.process_frame_state(current_state, screenshot_before, screenshot_after)

    def process_frame_state(
        self,
        current_state: GameState,
        screenshot_before: Optional[str] = None,
        screenshot_after: Optional[str] = None,
    ) -> Optional[ActionRecord]:
        """
        Feeds a newly detected GameState into the stabilization pipeline.
        DiffTracker exclusively owns candidate state and multi-frame confirmation.
        Returns a confirmed ActionRecord ONLY when the candidate stabilizes across
        the required consecutive frames.
        """
        self.recent_states.append(current_state)

        # 1. Baseline initialization
        if self.last_stable_state is None:
            self.last_stable_state = current_state
            if self.pending_actions:
                action = self.pending_actions.popleft()
                self.lifecycle_state = ActionLifecycleState.CONFIRMED
                action.lifecycle_state = ActionLifecycleState.CONFIRMED
                return action
            self.lifecycle_state = ActionLifecycleState.NO_CHANGE
            return None

        # 2. Check if current_state differs from last_stable_state
        has_changed_from_stable = self._states_differ(self.last_stable_state, current_state)
        if not has_changed_from_stable:
            # Board is identical to baseline stable state
            if self.pending_candidate_state is not None:
                # Candidate disappeared before confirmation -> REJECTED
                new_lifecycle = ActionLifecycleState.REJECTED
            else:
                new_lifecycle = ActionLifecycleState.NO_CHANGE
            self.pending_candidate_state = None
            self.pending_counter = 0
            self.last_stable_state = current_state
            if self.pending_actions:
                action = self.pending_actions.popleft()
                self.lifecycle_state = ActionLifecycleState.CONFIRMED
                action.lifecycle_state = ActionLifecycleState.CONFIRMED
                return action
            self.lifecycle_state = new_lifecycle
            return None

        # 3. State has changed from baseline stable: check candidate confirmation
        if (
            self.pending_candidate_state is not None
            and not self._states_differ(self.pending_candidate_state, current_state)
        ):
            self.pending_counter += 1
            self.lifecycle_state = ActionLifecycleState.STABILIZING
        else:
            self.pending_candidate_state = current_state
            self.pending_counter = 1
            self.lifecycle_state = ActionLifecycleState.CANDIDATE

        # 4. Confirm action only after state is stable for required consecutive frames
        if self.pending_counter >= self.stabilization_frames:
            stable_after = self.pending_candidate_state
            actions = self._deduce_actions(
                self.last_stable_state,
                stable_after,
                screenshot_before=screenshot_before,
                screenshot_after=screenshot_after,
            )

            # Update baseline stable state
            self.last_stable_state = stable_after
            self.pending_candidate_state = None
            self.pending_counter = 0

            if actions:
                for action in actions:
                    action.lifecycle_state = ActionLifecycleState.CONFIRMED
                self.pending_actions.extend(actions)

        if self.pending_actions:
            action = self.pending_actions.popleft()
            if action.is_player_action:
                self.lifecycle_state = ActionLifecycleState.CONFIRMED
            else:
                self.lifecycle_state = ActionLifecycleState.NO_CHANGE
            return action

        return None

    def _states_differ(self, s1: GameState, s2: GameState) -> bool:
        """Compares board occupancy, ranks, unit types, upgrade levels, and hero status."""
        for r in range(s1.board.rows):
            for c in range(s1.board.cols):
                c1 = s1.board.get_cell(r, c)
                c2 = s2.board.get_cell(r, c)
                if not c1 or not c2:
                    continue
                if (
                    c1.occupied != c2.occupied
                    or c1.rank != c2.rank
                    or (c1.is_known and c2.is_known and c1.unit_type != c2.unit_type)
                ):
                    return True

        if s1.hero_ability != s2.hero_ability:
            return True

        if getattr(s1, "hero_ability_ready", None) is True and getattr(s2, "hero_ability_ready", None) is False:
            return True

        if self._battle_spell_triggered(s1, s2):
            return True

        # Check upgrade levels.  Walking only s1 missed a key that appeared in
        # s2 (e.g. the first level of a faction upgrade bought in the same
        # stabilized step): the difference was invisible and no upgrade action
        # was ever recorded.
        for k in set(s1.upgrade_levels) | set(s2.upgrade_levels):
            if s1.upgrade_levels.get(k) != s2.upgrade_levels.get(k):
                return True

        return False

    @staticmethod
    def _norm_wave(wave: object) -> Optional[int]:
        if isinstance(wave, int):
            return wave
        if isinstance(wave, str) and wave.isdigit():
            return int(wave)
        return None

    @staticmethod
    def _battle_spell_triggered(prev: GameState, curr: GameState) -> bool:
        if getattr(prev, "battle_spell_ready", None) is True and getattr(curr, "battle_spell_ready", None) is False:
            return True
        c1 = getattr(prev, "battle_spell_charge", None)
        c2 = getattr(curr, "battle_spell_charge", None)
        if isinstance(c1, (int, float)) and isinstance(c2, (int, float)):
            if c1 >= 0.99 and c2 < 0.50:
                return True
        return False

    @staticmethod
    def _hero_ability_triggered(prev: GameState, curr: GameState) -> bool:
        if prev.hero_ability == "READY" and curr.hero_ability in ("ACTIVE", "COOLDOWN"):
            return True
        if getattr(prev, "hero_ability_ready", None) is True and getattr(curr, "hero_ability_ready", None) is False:
            return True
        return False

    def _compute_match_timing(self, curr: GameState) -> Tuple[float, str]:
        elapsed = 0.0
        if self.match_start_time is not None and curr.timestamp:
            elapsed = max(0.0, float(curr.timestamp) - float(self.match_start_time))
        mins, secs = divmod(int(elapsed), 60)
        return round(elapsed, 2), f"{mins:02d}:{secs:02d}"

    def _populate_action_context(self, action: ActionRecord, prev: GameState, curr: GameState) -> ActionRecord:
        elapsed_sec, minute_str = self._compute_match_timing(curr)
        total_cells = max(1, getattr(prev.board, "total_cells", 15))
        occupied_before = getattr(prev.board, "occupied_count", 0)
        occupancy_pct = round((occupied_before / total_cells) * 100.0, 1)

        action.match_elapsed_sec = elapsed_sec
        action.match_minute_str = minute_str
        action.board_occupied_before = occupied_before
        action.board_total_cells = total_cells
        action.board_occupancy_pct = occupancy_pct
        if prev.mana is not None:
            action.mana_before = int(prev.mana)
        if curr.mana is not None:
            action.mana_after = int(curr.mana)

        ctx = dict(action.enemy_state or {})
        ctx.update({
            "match_elapsed_sec": elapsed_sec,
            "match_time": minute_str,
            "time_left": getattr(prev, "time_left", "") or "",
            "mana": prev.mana,
            "mana_after": curr.mana,
            "summon_cost": getattr(prev, "summon_cost", None),
            "board_occupied": occupied_before,
            "board_total": total_cells,
            "board_occupancy_pct": occupancy_pct,
            "danger": round(float(getattr(prev, "danger_level", 0.0) or 0.0), 3),
            "boss": getattr(prev, "upcoming_boss", "UNKNOWN"),
            "boss_timer_sec": getattr(prev, "boss_timer_sec", None),
            "damage_rate": getattr(prev, "damage_rate", None),
            "enemy_hp_total": getattr(prev, "enemy_hp_total", None),
            "pawn_stacks": dict(getattr(prev, "pawn_stacks", None) or {}),
            "deck_units": list(getattr(prev, "deck_units", None) or []),
        })
        action.enemy_state = ctx
        return action

    def _deduce_actions(
        self,
        prev: GameState,
        curr: GameState,
        screenshot_before: Optional[str] = None,
        screenshot_after: Optional[str] = None,
    ) -> list[ActionRecord]:
        raw_actions = self._deduce_actions_core(prev, curr, screenshot_before, screenshot_after)
        return [self._populate_action_context(a, prev, curr) for a in raw_actions]

    def _deduce_actions_core(
        self,
        prev: GameState,
        curr: GameState,
        screenshot_before: Optional[str] = None,
        screenshot_after: Optional[str] = None,
    ) -> list[ActionRecord]:
        """Infers one or more actions between two stabilized states."""
        derived: list[ActionRecord] = []

        # 1. Hero Ability usage.  This used to return immediately, so a merge
        # or summon that stabilized in the same window was never recorded.
        if self._hero_ability_triggered(prev, curr):
            derived.append(ActionRecord(
                timestamp=curr.timestamp,
                action=PlayerActionType.HERO_ABILITY,
                event_category=EventCategory.PLAYER_ACTION,
                lifecycle_state=ActionLifecycleState.CONFIRMED,
                mana_before=prev.mana or 0,
                mana_after=curr.mana or 0,
                wave=self._norm_wave(curr.wave) or 1,
                hero_state=curr.hero_ability,
                state_before=prev.to_dict(),
                state_after=curr.to_dict(),
                game_state_before=prev.to_dict(),
                board_state_after=curr.board.to_dict(),
                result="Hero ability activated",
                merge_kind="hero_ability",
                screenshot_before=screenshot_before,
                screenshot_after=screenshot_after,
            ))

        # 1.5 Battle Spell usage (ABILITY).
        if self._battle_spell_triggered(prev, curr):
            derived.append(ActionRecord(
                timestamp=curr.timestamp,
                action=PlayerActionType.ABILITY,
                event_category=EventCategory.PLAYER_ACTION,
                lifecycle_state=ActionLifecycleState.CONFIRMED,
                mana_before=prev.mana or 0,
                mana_after=curr.mana or 0,
                wave=self._norm_wave(curr.wave) or 1,
                hero_state=curr.hero_ability,
                state_before=prev.to_dict(),
                state_after=curr.to_dict(),
                game_state_before=prev.to_dict(),
                board_state_after=curr.board.to_dict(),
                result="Battle spell activated",
                merge_kind="battle_spell",
                screenshot_before=screenshot_before,
                screenshot_after=screenshot_after,
            ))

        # 2. Deck Upgrades.  Iterate the union: a slot that was unreadable in
        # prev can first appear at level 2+, and the old prev-only loop dropped
        # that upgrade entirely.
        for unit_key in set(prev.upgrade_levels) | set(curr.upgrade_levels):
            prev_lvl = int(prev.upgrade_levels.get(unit_key, 1))
            curr_lvl = int(curr.upgrade_levels.get(unit_key, prev_lvl))
            if curr_lvl > prev_lvl:
                derived.append(ActionRecord(
                    timestamp=curr.timestamp,
                    action=PlayerActionType.UPGRADE,
                    event_category=EventCategory.PLAYER_ACTION,
                    lifecycle_state=ActionLifecycleState.CONFIRMED,
                    unit_type=unit_key,
                    upgrade_before=prev_lvl,
                    upgrade_after=curr_lvl,
                    upgrade_level=curr_lvl,
                    mana_before=prev.mana,
                    mana_after=curr.mana,
                    wave=self._norm_wave(curr.wave),
                    hero_state=curr.hero_ability,
                    state_before=prev.to_dict(),
                    state_after=curr.to_dict(),
                    game_state_before=prev.to_dict(),
                    board_state_after=curr.board.to_dict(),
                    result=f"Upgraded {unit_key} to level {curr_lvl}",
                    screenshot_before=screenshot_before,
                    screenshot_after=screenshot_after,
                ))

        # Only hero/upgrade changed: no board event to add.
        board_changed = False
        for r in range(prev.board.rows):
            for c in range(prev.board.cols):
                c1 = prev.board.get_cell(r, c)
                c2 = curr.board.get_cell(r, c)
                if not c1 or not c2:
                    continue
                if (
                    c1.occupied != c2.occupied
                    or c1.rank != c2.rank
                    or (c1.is_known and c2.is_known and c1.unit_type != c2.unit_type)
                ):
                    board_changed = True
                    break
            if board_changed:
                break
        if not board_changed:
            return derived

        # 3. Analyze Cells
        freed = []
        filled = []
        rank_up = []

        for r in range(prev.board.rows):
            for c in range(prev.board.cols):
                c_prev = prev.board.get_cell(r, c)
                c_curr = curr.board.get_cell(r, c)
                if not c_prev or not c_curr:
                    continue

                if not c_prev.is_empty and c_curr.is_empty:
                    freed.append(c_prev)
                elif c_prev.is_empty and not c_curr.is_empty:
                    filled.append(c_curr)
                elif not c_prev.is_empty and not c_curr.is_empty:
                    if c_curr.rank > c_prev.rank:
                        rank_up.append((c_prev, c_curr))

        # 4. Strict Ground Truth Confirmed MERGE:
        # Must verify:
        # - BEFORE: source occupied (rank R), target occupied (rank R), same unit type
        # - AFTER: source becomes EMPTY, target becomes occupied (rank R + 1)
        # If any condition is violated: REJECT MERGE
        if len(freed) >= 1 and len(freed) == len(rank_up) and not filled:
            # Pair each freed source with a target that had the same rank. This
            # also handles several merges completed between two observations.
            targets_by_rank = collections.defaultdict(list)
            for pair in rank_up:
                targets_by_rank[pair[0].rank].append(pair)
            merge_pairs = []
            for src in sorted(freed, key=lambda cell: cell.label):
                candidates = targets_by_rank.get(src.rank, [])
                if not candidates:
                    merge_pairs = []
                    break
                src_u = src.unit_type.strip().lower().replace("_", "").replace("-", "")
                match_idx = 0
                for idx, (t_prev, _t_curr) in enumerate(candidates):
                    t_u = t_prev.unit_type.strip().lower().replace("_", "").replace("-", "")
                    if src_u == t_u:
                        match_idx = idx
                        break
                merge_pairs.append((src, candidates.pop(match_idx)))

            merge_actions = []
            for src, (tgt_prev, tgt_curr) in merge_pairs:
                source_before_valid = src.occupied and src.rank >= 1
                target_before_valid = tgt_prev.occupied and tgt_prev.rank == src.rank
                wildcards = {"mime", "harlequin", "dryad", "scrapper"}
                u_src = src.unit_type.strip().lower().replace("_", "").replace("-", "")
                u_tgt = tgt_prev.unit_type.strip().lower().replace("_", "").replace("-", "")
                same_unit_type = (
                    src.is_known
                    and tgt_prev.is_known
                    and (u_src == u_tgt or u_src in wildcards or u_tgt in wildcards)
                )
                # Boss effects can hide both identities temporarily. The board
                # transition remains deterministic, so count it as unverified.
                unverified_same_type = src.unit_type == "UNKNOWN" and tgt_prev.unit_type == "UNKNOWN"
                curr_src_cell = curr.board.get_cell_by_label(src.label)
                source_after_empty = curr_src_cell is not None and curr_src_cell.is_empty
                target_after_valid = tgt_curr.occupied and tgt_curr.rank == src.rank + 1
                if not (
                    source_before_valid
                    and target_before_valid
                    and (same_unit_type or unverified_same_type)
                    and source_after_empty
                    and target_after_valid
                ):
                    merge_actions = []
                    break
                if u_src == "dryad":
                    mkind = "dryad_upgrade"
                elif u_src == "harlequin":
                    mkind = "harlequin_copy"
                elif u_src == "mime" or u_tgt == "mime":
                    mkind = "mime_merge"
                else:
                    mkind = "standard"
                merge_actions.append(ActionRecord(
                    timestamp=curr.timestamp,
                    action=PlayerActionType.MERGE,
                    event_category=EventCategory.PLAYER_ACTION,
                    lifecycle_state=ActionLifecycleState.CONFIRMED,
                    source_cell=src.label,
                    target_cell=tgt_curr.label,
                    unit_type=tgt_curr.unit_type if tgt_curr.is_known else "UNKNOWN",
                    rank_before=src.rank,
                    rank_after=tgt_curr.rank,
                    mana_before=prev.mana,
                    mana_after=curr.mana,
                    wave=self._norm_wave(curr.wave),
                    hero_state=curr.hero_ability,
                    state_before=prev.to_dict(),
                    state_after=curr.to_dict(),
                    game_state_before=prev.to_dict(),
                    board_state_after=curr.board.to_dict(),
                    result=(
                        f"Merged {src.label} -> {tgt_curr.label} (Rank {src.rank} -> {tgt_curr.rank})"
                        + (" [unit identity unverified]" if unverified_same_type else "")
                    ),
                    merge_kind=mkind,
                    screenshot_before=screenshot_before,
                    screenshot_after=screenshot_after,
                ))

            if merge_actions and len(merge_actions) == len(freed):
                return derived + merge_actions
            if len(freed) == 1 and len(rank_up) == 1:
                src = freed[0]
                t_prev, t_curr = rank_up[0]
                scrapper_aliases = ("scrapper", "herodragon", "dragon", "pawnherodragon", "дракончик", "дракон")
                scrapper_cell = next(
                    (
                        c for c in getattr(curr.board, "cells", [])
                        if c and not c.is_empty
                        and c.unit_type.strip().lower().replace("_", "").replace("-", "") in scrapper_aliases
                    ),
                    None,
                )
                if scrapper_cell is not None and t_curr.rank == t_prev.rank + 1 and src.rank <= scrapper_cell.rank:
                    return derived + [ActionRecord(
                        timestamp=curr.timestamp,
                        action=PlayerActionType.CONSUME,
                        event_category=EventCategory.PLAYER_ACTION,
                        lifecycle_state=ActionLifecycleState.CONFIRMED,
                        source_cell=src.label,
                        target_cell=scrapper_cell.label,
                        unit_type=src.unit_type,
                        rank_before=src.rank,
                        rank_after=0,
                        mana_before=prev.mana,
                        mana_after=curr.mana,
                        wave=self._norm_wave(curr.wave),
                        hero_state=curr.hero_ability,
                        state_before=prev.to_dict(),
                        state_after=curr.to_dict(),
                        game_state_before=prev.to_dict(),
                        board_state_after=curr.board.to_dict(),
                        result=f"Scrapper consume {src.label} -> {scrapper_cell.label} (board rank-up {t_curr.label})",
                        merge_kind="scrapper_consume",
                        screenshot_before=screenshot_before,
                        screenshot_after=screenshot_after,
                    )]
                return derived + [ActionRecord(
                    timestamp=curr.timestamp,
                    action=PlayerActionType.OTHER,
                    event_category=EventCategory.STATE_EVENT,
                    lifecycle_state=ActionLifecycleState.REJECTED,
                    event_type=StateEventType.BOARD_CHANGED.value,
                    wave=self._norm_wave(curr.wave),
                    result="REJECTED_MERGE: Post-state does not match expected merge criteria",
                    screenshot_before=screenshot_before,
                    screenshot_after=screenshot_after,
                )]

        # 5. Confirmed SUMMON: exactly 1 cell filled, none freed
        if len(filled) == 1 and len(freed) == 0 and not rank_up and filled[0].rank == 1 and filled[0].is_known:
            summoned = filled[0]
            return derived + [ActionRecord(
                timestamp=curr.timestamp,
                action=PlayerActionType.SUMMON,
                event_category=EventCategory.PLAYER_ACTION,
                lifecycle_state=ActionLifecycleState.CONFIRMED,
                target_cell=summoned.label,
                unit_type=summoned.unit_type,
                rank_before=0,
                rank_after=summoned.rank,
                mana_before=prev.mana,
                mana_after=curr.mana,
                wave=self._norm_wave(curr.wave),
                hero_state=curr.hero_ability,
                state_before=prev.to_dict(),
                state_after=curr.to_dict(),
                game_state_before=prev.to_dict(),
                board_state_after=curr.board.to_dict(),
                result=f"Summoned {summoned.unit_type} on {summoned.label}",
                screenshot_before=screenshot_before,
                screenshot_after=screenshot_after,
            )]

        # 6. Confirmed RELOCATION (e.g. Flicker/Dragon moving to empty cell): 1 freed, 1 filled, rank and unit same
        if len(freed) == 1 and len(filled) == 1 and not rank_up:
            src = freed[0]
            tgt = filled[0]
            src_u = src.unit_type.strip().lower().replace("_", "").replace("-", "")
            tgt_u = tgt.unit_type.strip().lower().replace("_", "").replace("-", "")
            if src.rank == tgt.rank and (src_u == tgt_u or not src.is_known or not tgt.is_known):
                dragon_aliases = ("scrapper", "herodragon", "dragon", "pawnherodragon", "дракончик", "дракон")
                is_dragon = src_u in dragon_aliases or tgt_u in dragon_aliases
                label = "Дракончик" if is_dragon else "Пешка"
                return derived + [ActionRecord(
                    timestamp=curr.timestamp,
                    action=PlayerActionType.SWAP,
                    event_category=EventCategory.PLAYER_ACTION,
                    lifecycle_state=ActionLifecycleState.CONFIRMED,
                    source_cell=src.label,
                    target_cell=tgt.label,
                    unit_type=tgt.unit_type if tgt.is_known else src.unit_type,
                    rank_before=src.rank,
                    rank_after=tgt.rank,
                    mana_before=prev.mana,
                    mana_after=curr.mana,
                    wave=self._norm_wave(curr.wave),
                    hero_state=curr.hero_ability,
                    state_before=prev.to_dict(),
                    state_after=curr.to_dict(),
                    game_state_before=prev.to_dict(),
                    board_state_after=curr.board.to_dict(),
                    result=f"{label}: перемещение {src.label} -> {tgt.label} ({tgt.unit_type} R{tgt.rank})",
                    screenshot_before=screenshot_before,
                    screenshot_after=screenshot_after,
                )]

        # 7. Confirmed SWAP: 2 cells exchanged positions directly (0 freed, 0 filled)
        if not freed and not filled:
            changed_cells = []
            for r in range(prev.board.rows):
                for c in range(prev.board.cols):
                    c1 = prev.board.get_cell(r, c)
                    c2 = curr.board.get_cell(r, c)
                    if c1 and c2 and not c1.is_empty and not c2.is_empty:
                        if c1.rank != c2.rank or c1.unit_type != c2.unit_type:
                            changed_cells.append((c1, c2))
            if len(changed_cells) == 2:
                (a_prev, a_curr), (b_prev, b_curr) = changed_cells[0], changed_cells[1]
                a_u_p = a_prev.unit_type.strip().lower().replace("_", "").replace("-", "")
                b_u_c = b_curr.unit_type.strip().lower().replace("_", "").replace("-", "")
                b_u_p = b_prev.unit_type.strip().lower().replace("_", "").replace("-", "")
                a_u_c = a_curr.unit_type.strip().lower().replace("_", "").replace("-", "")
                if (
                    a_prev.rank == b_curr.rank and b_prev.rank == a_curr.rank
                    and (a_u_p == b_u_c or not a_prev.is_known or not b_curr.is_known)
                    and (b_u_p == a_u_c or not b_prev.is_known or not a_curr.is_known)
                ):
                    dragon_aliases = ("scrapper", "herodragon", "dragon", "pawnherodragon", "дракончик", "дракон")
                    is_dragon = (a_u_p in dragon_aliases or b_u_p in dragon_aliases)
                    tag = "Дракончик (обмен)" if is_dragon else "Обмен местами"
                    return derived + [ActionRecord(
                        timestamp=curr.timestamp,
                        action=PlayerActionType.SWAP,
                        event_category=EventCategory.PLAYER_ACTION,
                        lifecycle_state=ActionLifecycleState.CONFIRMED,
                        source_cell=a_prev.label,
                        target_cell=b_prev.label,
                        unit_type=f"{a_prev.unit_type} <-> {b_prev.unit_type}",
                        rank_before=a_prev.rank,
                        rank_after=b_prev.rank,
                        mana_before=prev.mana,
                        mana_after=curr.mana,
                        wave=self._norm_wave(curr.wave),
                        hero_state=curr.hero_ability,
                        state_before=prev.to_dict(),
                        state_after=curr.to_dict(),
                        game_state_before=prev.to_dict(),
                        board_state_after=curr.board.to_dict(),
                        result=f"{tag}: {a_prev.label} ({a_prev.unit_type} R{a_prev.rank}) <-> {b_prev.label} ({b_prev.unit_type} R{b_prev.rank})",
                        screenshot_before=screenshot_before,
                        screenshot_after=screenshot_after,
                    )]

        # 8. Confirmed DRAGON/SCRAPPER CONSUME: 1 cell freed, 0 filled, 0 rank_up
        if len(freed) == 1 and not filled and not rank_up:
            src = freed[0]
            dragon_aliases = ("scrapper", "herodragon", "dragon", "pawnherodragon", "дракончик", "дракон")
            dragon_cell = None
            for r in range(curr.board.rows):
                for c in range(curr.board.cols):
                    cell = curr.board.get_cell(r, c)
                    if cell and not cell.is_empty:
                        u_name = cell.unit_type.strip().lower().replace("_", "").replace("-", "")
                        if u_name in dragon_aliases:
                            dragon_cell = cell
                            break
                if dragon_cell:
                    break

            if dragon_cell is not None:
                return derived + [ActionRecord(
                    timestamp=curr.timestamp,
                    action=PlayerActionType.CONSUME,
                    event_category=EventCategory.PLAYER_ACTION,
                    lifecycle_state=ActionLifecycleState.CONFIRMED,
                    source_cell=src.label,
                    target_cell=dragon_cell.label,
                    unit_type=src.unit_type,
                    rank_before=src.rank,
                    rank_after=0,
                    mana_before=prev.mana,
                    mana_after=curr.mana,
                    wave=self._norm_wave(curr.wave),
                    hero_state=curr.hero_ability,
                    state_before=prev.to_dict(),
                    state_after=curr.to_dict(),
                    game_state_before=prev.to_dict(),
                    board_state_after=curr.board.to_dict(),
                    result=f"Дракончик поглотил {src.label} ({src.unit_type} R{src.rank})",
                    screenshot_before=screenshot_before,
                    screenshot_after=screenshot_after,
                )]

        # 9. General board change -> STATE_EVENT, never a fake "OTHER" player action
        return derived + [ActionRecord(
            timestamp=curr.timestamp,
            action=PlayerActionType.OTHER,
            event_category=EventCategory.STATE_EVENT,
            lifecycle_state=ActionLifecycleState.NO_CHANGE,
            event_type=StateEventType.BOARD_CHANGED.value,
            mana_before=prev.mana,
            mana_after=curr.mana,
            wave=self._norm_wave(curr.wave),
            hero_state=curr.hero_ability,
            state_before=prev.to_dict(),
            state_after=curr.to_dict(),
            game_state_before=prev.to_dict(),
            board_state_after=curr.board.to_dict(),
            result="Board state stabilized (complex change)",
            screenshot_before=screenshot_before,
            screenshot_after=screenshot_after,
        )]

    # Legacy convenience method for single-pair checks in unit tests
    def detect_action(
        self,
        prev_state: GameState,
        curr_state: GameState,
        screenshot_before: Optional[str] = None,
        screenshot_after: Optional[str] = None,
    ) -> Optional[ActionRecord]:
        if not self._states_differ(prev_state, curr_state):
            return None
        actions = self._deduce_actions(
            prev_state, curr_state, screenshot_before, screenshot_after
        )
        return actions[0] if actions else None
