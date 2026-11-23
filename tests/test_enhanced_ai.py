"""
Tests for Two-Stage AI Enhancements:
1. Image pawn recognition is removed (pawn identity comes from memory).
2. Spatial Layout & Synergy Heuristics (Strategy AI - Brain):
   - Cultist Cross Pattern
   - Blade Dancer Collision / Checkerboard
   - Knight Statue Aura Protection
   - Dryad Guaranteed Upgrade
"""

import time
import numpy as np
import pytest

from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction, MoveGenerator
from ai.recommendation_engine import RecommendationEngine, AIConfidenceState
from game.action import PlayerActionType
from game.board import Board
from game.game_state import GameState
from vision.unit_detector import UnitDetector


def test_cultist_cross_protection():
    """Verifies that MoveEvaluator penalizes breaking the core of a Cultist cross."""
    board = Board()
    # Build cross: B3 is center (row=1, col=2), surrounded by Cultists at B2, B4, A3, C3
    board.set_cell(idx=7, unit_type="Cultist", rank=2)   # B3 center
    board.set_cell(idx=6, unit_type="Cultist", rank=2)   # B2
    board.set_cell(idx=8, unit_type="Cultist", rank=2)   # B4
    board.set_cell(idx=2, unit_type="Cultist", rank=2)   # A3
    board.set_cell(idx=12, unit_type="Cultist", rank=2)  # C3

    state = GameState(board=board, danger_level=0.2)
    evaluator = MoveEvaluator()

    # Candidate 1: Merge center B3 into B2 (breaks cross center)
    cand_break = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="B3",
        target_cell="B2",
        unit_type="Cultist",
        rank=2,
    )
    score_break, factors_break, reason_break, why_break = evaluator.evaluate(cand_break, state)

    # Candidate 2: Merge non-center A3 into non-cross A2 (suppose A2 has Cultist)
    board.set_cell(idx=1, unit_type="Cultist", rank=2)   # A2
    cand_wing = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A2",
        target_cell="A1",
        unit_type="Cultist",
        rank=2,
    )
    score_wing, factors_wing, reason_wing, why_wing = evaluator.evaluate(cand_wing, state)

    print(f"\nBreak Cultist Cross Score: {score_break} (bad_merge={factors_break.bad_merge})")
    assert factors_break.bad_merge >= 8.0, "Breaking Cultist cross center must be heavily penalized"
    assert any("breaks Cultist cross center" in w for w in why_break)
    assert score_break < score_wing


def test_cultist_cross_wings_protection():
    """Verifies that all 4 wings of an active Cultist cross are also protected."""
    from ai.archetypes import ArchetypeEngine, DeckArchetype

    board = Board()
    board.set_cell(idx=7, unit_type="Cultist", rank=2)   # B3 center
    board.set_cell(idx=6, unit_type="Cultist", rank=2)   # B2 left wing
    board.set_cell(idx=8, unit_type="Cultist", rank=2)   # B4 right wing
    board.set_cell(idx=2, unit_type="Cultist", rank=2)   # A3 top wing
    board.set_cell(idx=12, unit_type="Cultist", rank=2)  # C3 bottom wing

    state = GameState(board=board)
    engine = ArchetypeEngine()
    protected = engine.find_protected_cells(state, DeckArchetype.CULTIST)

    # Core center + all 4 wings must be protected
    assert "B3" in protected
    assert "B2" in protected
    assert "B4" in protected
    assert "A3" in protected
    assert "C3" in protected



def test_blade_dancer_collision_resolution():
    """Verifies that MoveEvaluator prioritizes resolving Blade Dancer orthogonal collisions."""
    board = Board()
    # Place two touching Blade Dancers at A1 and A2
    board.set_cell(idx=0, unit_type="BladeDancer", rank=1)  # A1
    board.set_cell(idx=1, unit_type="BladeDancer", rank=1)  # A2 (touching A1 orthogonally!)
    # Safe cell at C5 (no adjacent BD)
    board.set_cell(idx=14, unit_type="empty", rank=0)       # C5

    state = GameState(board=board, danger_level=0.1)
    evaluator = MoveEvaluator()

    # Merge A1 into A2 resolves collision
    cand_resolve = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="BladeDancer",
        rank=1,
    )
    score, factors, reason, why_pts = evaluator.evaluate(cand_resolve, state)

    print(f"\nResolve Blade Dancer collision: score={score}, why={why_pts}")
    assert any("resolves Blade Dancer collision" in w for w in why_pts)
    assert factors.combat_gain >= 4.5


def test_dryad_guaranteed_promotion_bonus():
    """Verifies that merging Dryad into a core DPS gets the promotion bonus."""
    board = Board()
    board.set_cell(idx=0, unit_type="Dryad", rank=1)       # A1 Dryad
    board.set_cell(idx=1, unit_type="Inquisitor", rank=1)  # A2 Inquisitor

    state = GameState(board=board, danger_level=0.1)
    evaluator = MoveEvaluator()

    cand_dryad = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Dryad",
        rank=1,
    )
    score, factors, reason, why_pts = evaluator.evaluate(cand_dryad, state)

    print(f"\nDryad promotion: score={score}, why={why_pts}")
    assert any("guaranteed core DPS promotion" in w for w in why_pts)
    assert factors.combat_gain >= 5.5
