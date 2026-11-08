"""
Board Simulator: Expectimax and Monte Carlo forward simulation for Rush Royale.
Simulates all probabilistic merge outcomes across player deck cards (20% per card)
and deterministic special actions (Dryad targeted promotion, Harlequin copy, Scrapper consumption).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ai.move_generator import CandidateAction
from ai.merge_policy import norm_unit as _norm_unit
from game.action import PlayerActionType
from game.board import Board
from game.cell import Cell
from game.game_state import GameState


# Canonical DPS vs Support classification for brick risk calculations.
# `_norm_unit` is merge_policy's single normalizer (case, spaces, '_', '-' and
# known prefab aliases), so a unit cannot be "coldmage" for the policy and
# something else for the simulator.


CORE_DPS_UNITS = {
    "cultist", "bladedancer", "inquisitor", "monk", "demonhunter",
    "boreas", "trapper", "tesla", "bruiser", "corsair", "zealot", "engineer"
}

SUPPORT_UNITS = {
    "dryad", "harlequin", "mime", "scrapper", "shaman", "witch",
    "clock", "coldmage", "priestess", "sword", "mysticalsword", "chemist",
    "summoner", "portalkeeper", "portal_keeper", "knightstatue",
    "knight_statue", "grindstone"
}


@dataclass
class SimulatedOutcome:
    unit_type: str
    rank: int
    probability: float
    is_brick: bool
    combat_value: float
    resulting_board: Board


@dataclass
class SimulationResult:
    action: CandidateAction
    is_deterministic: bool
    expected_value: float
    brick_probability: float
    dps_probability: float
    space_freed: int
    outcomes: List[SimulatedOutcome] = field(default_factory=list)
    summary_note: str = ""


class BoardSimulator:
    def __init__(self):
        pass

    def clone_board(self, board: Board) -> Board:
        """Creates an independent deep copy of the game board."""
        new_board = Board(rows=board.rows, cols=board.cols)
        new_cells = []
        for c in board.cells:
            cloned_cell = Cell(
                row=c.row,
                column=c.column,
                occupied=c.occupied,
                unit_type=c.unit_type,
                rank=c.rank,
                upgrade_level=c.upgrade_level,
                confidence=c.confidence,
                bbox=c.bbox,
                reference_asset=c.reference_asset,
                match_method=c.match_method,
            )
            new_cells.append(cloned_cell)
        new_board.cells = new_cells
        return new_board

    def apply_merge(
        self,
        board: Board,
        src_label: str,
        tgt_label: str,
        result_unit: str,
        result_rank: int,
    ) -> Board:
        """
        Applies a merge on a cloned board:
        - Source cell is cleared.
        - Target cell receives result_unit at result_rank.
        """
        c_src = board.get_cell_by_label(src_label)
        c_tgt = board.get_cell_by_label(tgt_label)

        if c_src is not None:
            c_src.occupied = False
            c_src.unit_type = "EMPTY"
            c_src.rank = 0
            c_src.confidence = 1.0

        if c_tgt is not None:
            c_tgt.occupied = True
            c_tgt.unit_type = result_unit
            c_tgt.rank = result_rank
            c_tgt.confidence = 1.0

        return board

    def evaluate_board_simple_power(self, board: Board) -> float:
        """
        Calculates baseline combat power for a simulated board.
        DPS units scale quadratically with rank (Rank 1=1x, Rank 2=2.4x, Rank 3=4.5x, Rank 4=7x).
        Support units provide flat or diminishing combat value.
        """
        power = 0.0
        for c in board.cells:
            if c.is_empty:
                continue
            u = _norm_unit(c.unit_type)
            rank_multiplier = c.rank ** 1.3
            if u in CORE_DPS_UNITS:
                power += 3.0 * rank_multiplier
            elif u in ("knightstatue", "knight_statue", "grindstone"):
                # Aura buffs adjacent units
                adj = board.get_adjacent_cells(c)
                adj_dps = sum(1 for n in adj if _norm_unit(n.unit_type) in CORE_DPS_UNITS)
                power += 2.0 * rank_multiplier + adj_dps * 1.5
            elif u in ("chemist", "trapper", "sword", "mysticalsword"):
                power += 1.8 * rank_multiplier
            else:
                power += 0.8 * rank_multiplier
        return round(power, 2)

    def simulate_merge(
        self,
        action: CandidateAction,
        state: GameState,
        player_deck: Optional[List[str]] = None,
    ) -> SimulationResult:
        """
        Performs Expectimax evaluation across all possible outcomes for a candidate merge.
        """
        if action.action_type != PlayerActionType.MERGE:
            return SimulationResult(
                action=action,
                is_deterministic=True,
                expected_value=0.0,
                brick_probability=0.0,
                dps_probability=0.0,
                space_freed=0,
            )

        src_cell = state.board.get_cell_by_label(action.source_cell or "")
        tgt_cell = state.board.get_cell_by_label(action.target_cell or "")

        if src_cell is None or tgt_cell is None:
            return SimulationResult(
                action=action,
                is_deterministic=True,
                expected_value=0.0,
                brick_probability=0.0,
                dps_probability=0.0,
                space_freed=0,
            )

        new_rank = min(7, src_cell.rank + 1)
        kind = action.merge_kind

        # --- 1. DETERMINISTIC SPECIAL ACTIONS ---
        # Case A: Dryad targeted upgrade
        if kind == "dryad_upgrade":
            promoted_unit = tgt_cell.unit_type if _norm_unit(src_cell.unit_type) == "dryad" else src_cell.unit_type
            # Dryad promotes the unit it is dropped onto: the resulting rank is
            # the TARGET's rank + 1, not the dryad's own rank + 1.
            dryad_new_rank = min(7, tgt_cell.rank + 1)
            cloned = self.clone_board(state.board)
            self.apply_merge(cloned, action.source_cell or "", action.target_cell or "", promoted_unit, dryad_new_rank)
            new_rank = dryad_new_rank
            power = self.evaluate_board_simple_power(cloned)
            outcome = SimulatedOutcome(
                unit_type=promoted_unit,
                rank=new_rank,
                probability=1.0,
                is_brick=False,
                combat_value=power,
                resulting_board=cloned,
            )
            return SimulationResult(
                action=action,
                is_deterministic=True,
                expected_value=power,
                brick_probability=0.0,
                dps_probability=1.0 if _norm_unit(promoted_unit) in CORE_DPS_UNITS else 0.0,
                space_freed=1,
                outcomes=[outcome],
                summary_note=f"100% deterministic promotion of {promoted_unit} to Rank {new_rank}",
            )

        # Case B: Harlequin copy
        if kind == "harlequin_copy":
            copied_unit = tgt_cell.unit_type if _norm_unit(src_cell.unit_type) == "harlequin" else src_cell.unit_type
            cloned = self.clone_board(state.board)
            # Harlequin copies without increasing rank
            self.apply_merge(cloned, action.source_cell or "", action.target_cell or "", copied_unit, src_cell.rank)
            power = self.evaluate_board_simple_power(cloned)
            outcome = SimulatedOutcome(
                unit_type=copied_unit,
                rank=src_cell.rank,
                probability=1.0,
                is_brick=False,
                combat_value=power,
                resulting_board=cloned,
            )
            return SimulationResult(
                action=action,
                is_deterministic=True,
                expected_value=power,
                brick_probability=0.0,
                dps_probability=1.0 if _norm_unit(copied_unit) in CORE_DPS_UNITS else 0.0,
                space_freed=1,
                outcomes=[outcome],
                summary_note=f"100% deterministic duplicate of {copied_unit} at Rank {src_cell.rank}",
            )

        # Case C: Scrapper consume
        if kind == "scrapper_consume":
            cloned = self.clone_board(state.board)
            c_s = cloned.get_cell_by_label(action.source_cell or "")
            c_t = cloned.get_cell_by_label(action.target_cell or "")
            if c_s is not None and c_t is not None:
                if _norm_unit(c_s.unit_type) == "scrapper":
                    self.apply_merge(cloned, action.source_cell or "", action.target_cell or "", c_s.unit_type, c_s.rank)
                else:
                    c_s.occupied = False
                    c_s.unit_type = "EMPTY"
                    c_s.rank = 0
            power = self.evaluate_board_simple_power(cloned) + 2.0  # value of charge
            outcome = SimulatedOutcome(
                unit_type="Scrapper",
                rank=src_cell.rank,
                probability=1.0,
                is_brick=False,
                combat_value=power,
                resulting_board=cloned,
            )
            return SimulationResult(
                action=action,
                is_deterministic=True,
                expected_value=power,
                brick_probability=0.0,
                dps_probability=0.0,
                space_freed=1,
                outcomes=[outcome],
                summary_note="Deterministic consumption freeing board space and charging buffs",
            )

        # --- 2. PROBABILISTIC MERGE (Expectimax over 5 deck cards) ---
        # Determine deck candidate cards
        deck = player_deck
        if not deck or len(deck) < 2:
            # Fallback to unique units present on board or common deck
            present_units = list({c.unit_type for c in state.board.cells if not c.is_empty and c.is_known})
            if len(present_units) >= 3:
                deck = present_units[:5]
            else:
                deck = ["Inquisitor", "Dryad", "Harlequin", "KnightStatue", "Scrapper"]

        prob_per_card = 1.0 / len(deck)
        outcomes: List[SimulatedOutcome] = []
        expected_power = 0.0
        total_brick_prob = 0.0
        total_dps_prob = 0.0

        for card in deck:
            c_name = _norm_unit(card)
            cloned = self.clone_board(state.board)
            self.apply_merge(cloned, action.source_cell or "", action.target_cell or "", card, new_rank)
            p_val = self.evaluate_board_simple_power(cloned)

            # Define brick: getting a support unit (Dryad/Harlequin/Mime) at Rank >= 3 or 4
            # where it can no longer easily be merged and cannot deal damage.
            is_brick = False
            if new_rank >= 3 and c_name in {"dryad", "harlequin", "mime", "scrapper", "priestess"}:
                if state.danger_level > 0.35:
                    is_brick = True
                    total_brick_prob += prob_per_card

            if c_name in CORE_DPS_UNITS:
                total_dps_prob += prob_per_card

            outcome = SimulatedOutcome(
                unit_type=card,
                rank=new_rank,
                probability=prob_per_card,
                is_brick=is_brick,
                combat_value=p_val,
                resulting_board=cloned,
            )
            outcomes.append(outcome)
            expected_power += prob_per_card * p_val

        summary = (
            f"Expectimax EV={expected_power:.1f} across {len(deck)} cards | "
            f"DPS prob: {int(total_dps_prob * 100)}% | Brick risk: {int(total_brick_prob * 100)}%"
        )

        return SimulationResult(
            action=action,
            is_deterministic=False,
            expected_value=round(expected_power, 2),
            brick_probability=round(total_brick_prob, 3),
            dps_probability=round(total_dps_prob, 3),
            space_freed=1,
            outcomes=outcomes,
            summary_note=summary,
        )
