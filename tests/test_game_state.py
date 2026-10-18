"""
Tests for GameState, Board queries, Rules Engine, and AI Move Generation.
"""

import pytest

from ai.move_generator import MoveGenerator
from ai.recommendation_engine import RecommendationEngine
from ai.rules_engine import RulesEngine
from game.action import PlayerActionType
from game.board import Board
from game.cell import Cell
from game.game_state import GameState


def test_board_cell_lookups():
    board = Board(rows=3, cols=5)
    assert board.total_cells == 15

    # Test label lookup
    cell_b3 = board.get_cell_by_label("B3")
    assert cell_b3 is not None
    assert cell_b3.row == 1
    assert cell_b3.column == 2
    assert cell_b3.label == "B3"

    cell_a1 = board.get_cell_by_label("a1")
    assert cell_a1 is not None
    assert cell_a1.row == 0
    assert cell_a1.column == 0

    assert board.get_cell_by_label("Z9") is None


def test_available_merges():
    board = Board(rows=3, cols=5)

    c1 = board.get_cell(0, 0)
    c2 = board.get_cell(0, 1)
    c3 = board.get_cell(0, 2)

    # Place two DemonHunters rank 1
    c1.occupied = True
    c1.unit_type = "DemonHunter"
    c1.rank = 1
    c1.confidence = 0.95

    c2.occupied = True
    c2.unit_type = "DemonHunter"
    c2.rank = 1
    c2.confidence = 0.95

    # Place one Inquisitor rank 1 (different unit)
    c3.occupied = True
    c3.unit_type = "Inquisitor"
    c3.rank = 1
    c3.confidence = 0.95

    merges = board.find_available_merges()
    assert len(merges) == 1
    pair = merges[0]
    assert pair[0].label == "A1"
    assert pair[1].label == "A2"


def test_rules_engine_rank7_cannot_merge():
    c1 = Cell(0, 0, occupied=True, unit_type="DemonHunter", rank=7, confidence=0.95)
    c2 = Cell(0, 1, occupied=True, unit_type="DemonHunter", rank=7, confidence=0.95)

    assert not RulesEngine.is_valid_merge(c1, c2)


def test_recommendation_engine_generates_top_moves():
    state = GameState()
    # Set up board with mergeable units
    c1 = state.board.get_cell(1, 1)  # B2
    c2 = state.board.get_cell(1, 2)  # B3
    c1.occupied = True
    c1.unit_type = "Inquisitor"
    c1.rank = 2
    c1.confidence = 0.95

    c2.occupied = True
    c2.unit_type = "Inquisitor"
    c2.rank = 2
    c2.confidence = 0.95

    rec_engine = RecommendationEngine()
    recs = rec_engine.get_top_recommendations(state, top_n=3)

    assert len(recs) > 0
    best = recs[0]
    assert best.rank_order == 1
    assert best.action_type in (PlayerActionType.MERGE, PlayerActionType.SUMMON, PlayerActionType.WAIT)
    assert len(best.reason) > 0
    assert best.confidence_pct > 0
