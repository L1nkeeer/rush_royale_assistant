"""
Phase 4: Merge Ground-Truth Verification Test.
Verifies that:
1. Valid merge (same unit, same rank before -> source empty, target rank+1 after) is CONFIRMED.
2. Invalid merge (different unit types, different ranks, or target rank not incremented) is REJECTED.
"""

import pytest
from game.action import ActionLifecycleState, PlayerActionType
from game.board import Board
from game.diff_tracker import DiffTracker
from game.game_state import GameState


def test_valid_merge_ground_truth():
    tracker = DiffTracker(stabilization_frames=2)

    # Base state: B2 and B3 occupied by Boreas R1
    b1 = Board(rows=3, cols=5)
    c1 = b1.get_cell_by_label("B2")
    c1.unit_type = "Boreas"
    c1.rank = 1
    c1.occupied = True

    c2 = b1.get_cell_by_label("B3")
    c2.unit_type = "Boreas"
    c2.rank = 1
    c2.occupied = True

    s1 = GameState(board=b1, game_screen_state="IN_MATCH")
    tracker.process_state(s1)

    # Candidate state: B3 merged into B2 (B2 -> Boreas R2, B3 -> EMPTY)
    b2 = Board(rows=3, cols=5)
    c1_2 = b2.get_cell_by_label("B2")
    c1_2.unit_type = "Boreas"
    c1_2.rank = 2
    c1_2.occupied = True

    c2_2 = b2.get_cell_by_label("B3")
    c2_2.unit_type = "EMPTY"
    c2_2.rank = 0
    c2_2.occupied = False

    s2 = GameState(board=b2, game_screen_state="IN_MATCH")
    act_cand = tracker.process_state(s2)
    assert act_cand is None  # Needs stabilization

    # Confirming state: stable post-state
    s3 = GameState(board=b2, game_screen_state="IN_MATCH")
    act_confirmed = tracker.process_state(s3)

    assert act_confirmed is not None
    assert act_confirmed.action_type == PlayerActionType.MERGE
    assert act_confirmed.source_cell == "B3"
    assert act_confirmed.target_cell == "B2"
    assert act_confirmed.unit_type == "Boreas"
    assert act_confirmed.rank_before == 1
    assert act_confirmed.rank_after == 2
    assert act_confirmed.lifecycle_state == ActionLifecycleState.CONFIRMED


def test_invalid_merge_rejected_when_ranks_mismatch():
    tracker = DiffTracker(stabilization_frames=2)

    # Base state: B2 is Boreas R1, B3 is Boreas R2 (mismatched ranks cannot merge!)
    b1 = Board(rows=3, cols=5)
    c1 = b1.get_cell_by_label("B2")
    c1.unit_type = "Boreas"
    c1.rank = 1
    c1.occupied = True

    c2 = b1.get_cell_by_label("B3")
    c2.unit_type = "Boreas"
    c2.rank = 2
    c2.occupied = True

    s1 = GameState(board=b1, game_screen_state="IN_MATCH")
    tracker.process_state(s1)

    # Candidate state: B3 becomes empty, B2 becomes R3
    b2 = Board(rows=3, cols=5)
    c1_2 = b2.get_cell_by_label("B2")
    c1_2.unit_type = "Boreas"
    c1_2.rank = 3
    c1_2.occupied = True

    c2_2 = b2.get_cell_by_label("B3")
    c2_2.unit_type = "EMPTY"
    c2_2.rank = 0
    c2_2.occupied = False

    s2 = GameState(board=b2, game_screen_state="IN_MATCH")
    tracker.process_state(s2)
    s3 = GameState(board=b2, game_screen_state="IN_MATCH")
    act = tracker.process_state(s3)

    # Must NOT confirm a MERGE action
    assert act is None or act.action_type != PlayerActionType.MERGE


def test_invalid_merge_rejected_when_units_mismatch():
    tracker = DiffTracker(stabilization_frames=2)

    # Base state: B2 is Boreas R1, B3 is Harlequin R1 (different units cannot regular merge)
    b1 = Board(rows=3, cols=5)
    c1 = b1.get_cell_by_label("B2")
    c1.unit_type = "Boreas"
    c1.rank = 1
    c1.occupied = True

    c2 = b1.get_cell_by_label("B3")
    c2.unit_type = "Inquisitor"
    c2.rank = 1
    c2.occupied = True

    s1 = GameState(board=b1, game_screen_state="IN_MATCH")
    tracker.process_state(s1)

    # Candidate state: B3 empty, B2 rank 2
    b2 = Board(rows=3, cols=5)
    c1_2 = b2.get_cell_by_label("B2")
    c1_2.unit_type = "Boreas"
    c1_2.rank = 2
    c1_2.occupied = True

    c2_2 = b2.get_cell_by_label("B3")
    c2_2.unit_type = "EMPTY"
    c2_2.rank = 0
    c2_2.occupied = False

    s2 = GameState(board=b2, game_screen_state="IN_MATCH")
    tracker.process_state(s2)
    s3 = GameState(board=b2, game_screen_state="IN_MATCH")
    act = tracker.process_state(s3)

    # Must NOT confirm a standard MERGE between different regular units
    assert act is None or act.action_type != PlayerActionType.MERGE
