"""
Tests for DiffTracker and Player Action deduction.
"""

import pytest

from game.action import PlayerActionType
from game.board import Board
from game.diff_tracker import DiffTracker
from game.game_state import GameState


def test_diff_tracker_detects_merge():
    tracker = DiffTracker()

    state_before = GameState(mana=500, wave=2)
    c1 = state_before.board.get_cell_by_label("B2")
    c2 = state_before.board.get_cell_by_label("B3")
    c1.occupied = True
    c1.unit_type = "Inquisitor"
    c1.rank = 2
    c2.occupied = True
    c2.unit_type = "Inquisitor"
    c2.rank = 2

    # Player merges B2 into B3: B2 becomes empty, B3 rank becomes 3
    state_after = GameState(mana=500, wave=2)
    # Copy board state
    for r in range(3):
        for c in range(5):
            cell_prev = state_before.board.get_cell(r, c)
            cell_curr = state_after.board.get_cell(r, c)
            cell_curr.occupied = cell_prev.occupied
            cell_curr.unit_type = cell_prev.unit_type
            cell_curr.rank = cell_prev.rank

    c1_after = state_after.board.get_cell_by_label("B2")
    c2_after = state_after.board.get_cell_by_label("B3")
    c1_after.occupied = False
    c1_after.unit_type = "EMPTY"
    c1_after.rank = 0
    c2_after.rank = 3

    action = tracker.detect_action(state_before, state_after)
    assert action is not None
    assert action.action == PlayerActionType.MERGE
    assert action.source_cell == "B2"
    assert action.target_cell == "B3"
    assert action.rank_before == 2
    assert action.rank_after == 3


def test_diff_tracker_detects_summon():
    tracker = DiffTracker()
    state_before = GameState(mana=350, wave=2)

    state_after = GameState(mana=250, wave=2)
    new_cell = state_after.board.get_cell_by_label("A1")
    new_cell.occupied = True
    new_cell.unit_type = "Dryad"
    new_cell.rank = 1

    action = tracker.detect_action(state_before, state_after)
    assert action is not None
    assert action.action == PlayerActionType.SUMMON
    assert action.target_cell == "A1"
    assert action.unit_type == "Dryad"
    assert action.mana_before == 350
    assert action.mana_after == 250


def test_diff_tracker_detects_upgrade():
    tracker = DiffTracker()
    state_before = GameState(mana=350, wave=2)
    state_before.upgrade_levels["unit_1"] = 1

    state_after = GameState(mana=250, wave=2)
    state_after.upgrade_levels["unit_1"] = 2

    action = tracker.detect_action(state_before, state_after)
    assert action is not None
    assert action.action == PlayerActionType.UPGRADE
    assert action.unit_type == "unit_1"
    assert action.upgrade_level == 2
