"""
Tests for AI #2 (Strategy & Decision Engine):
1. Expectimax Board Simulator & Monte Carlo Rollouts
2. Meta Archetype Models (Inquisitor 1/4/7 rules, Monk Intersections, Demon Hunter, Cultist, Blade Dancer)
3. Boss Threat Forecaster (Tribunal, Warlock, Bedlam)
4. Full End-to-End Recommendation Engine Integration
"""

import pytest

from ai.archetypes import ArchetypeEngine, DeckArchetype
from ai.board_simulator import BoardSimulator
from ai.boss_advisor import BossAdvisor, BossType
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction, MoveGenerator
from ai.recommendation_engine import AIConfidenceState, RecommendationEngine
from game.action import PlayerActionType
from game.board import Board
from game.game_state import GameState


def test_expectimax_board_simulator_dryad():
    """Verifies that Dryad promotions are simulated deterministically with zero brick risk."""
    sim = BoardSimulator()
    board = Board()
    board.set_cell(idx=0, unit_type="Dryad", rank=1)       # A1
    board.set_cell(idx=1, unit_type="Inquisitor", rank=1)  # A2
    state = GameState(board=board, danger_level=0.1)

    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Dryad",
        rank=1,
        merge_kind="dryad_upgrade",
    )

    res = sim.simulate_merge(cand, state)
    assert res.is_deterministic is True
    assert res.brick_probability == 0.0
    assert len(res.outcomes) == 1
    assert res.outcomes[0].unit_type == "Inquisitor"
    assert res.outcomes[0].rank == 2
    assert res.expected_value > 0.0


def test_expectimax_probabilistic_deck_rollout():
    """Verifies that standard merges evaluate all 5 deck card outcomes at 20% probability."""
    sim = BoardSimulator()
    board = Board()
    board.set_cell(idx=0, unit_type="Boreas", rank=2)
    board.set_cell(idx=1, unit_type="Boreas", rank=2)
    state = GameState(board=board, danger_level=0.6)  # High danger triggers brick check

    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Boreas",
        rank=2,
        merge_kind="standard",
    )

    deck = ["Boreas", "Cultist", "Dryad", "Harlequin", "Chemist"]
    res = sim.simulate_merge(cand, state, player_deck=deck)

    assert res.is_deterministic is False
    assert len(res.outcomes) == 5
    for out in res.outcomes:
        assert abs(out.probability - 0.20) < 1e-4
        assert out.rank == 3

    # Rank 3 Dryad or Harlequin in high danger are classified as bricks
    assert res.brick_probability >= 0.40  # 2 support cards out of 5


def test_inquisitor_threshold_rules():
    """Verifies that Inquisitor count 1, 4, 7 activation rules are strictly enforced."""
    arch = ArchetypeEngine()
    board = Board()

    # Case A1: Board with 2 Inquisitors -> merging via Mime brings count to 1 (guaranteed ACTIVATION!)
    board.set_cell(idx=0, unit_type="Inquisitor", rank=1)
    board.set_cell(idx=1, unit_type="Inquisitor", rank=1)
    state = GameState(board=board, danger_level=0.2)

    eval_a = arch.evaluate_action_synergy(
        src_label="A1",
        tgt_label="A2",
        unit_type="Inquisitor",
        rank=1,
        merge_kind="mime_merge",
        state=state,
    )
    assert eval_a.synergy_score_delta >= 10.0
    assert any("ACTIVATES Inquisitors" in r for r in eval_a.why_reasons)

    # Case A2: Standard merge of two Inquisitors has 80% risk of losing both (drops to 0)
    eval_std = arch.evaluate_action_synergy(
        src_label="A1",
        tgt_label="A2",
        unit_type="Inquisitor",
        rank=1,
        merge_kind="standard",
        state=state,
    )
    assert eval_std.synergy_score_delta < 0
    assert any("high risk" in r for r in eval_std.why_reasons)

    # Case B: Board with 4 Inquisitors -> merging drops count to 3 (DEACTIVATES!)
    board.set_cell(idx=2, unit_type="Inquisitor", rank=1)
    board.set_cell(idx=3, unit_type="Inquisitor", rank=1)
    state_4 = GameState(board=board, danger_level=0.2)

    eval_b = arch.evaluate_action_synergy(
        src_label="A1",
        tgt_label="A2",
        unit_type="Inquisitor",
        rank=1,
        merge_kind="standard",
        state=state_4,
    )
    assert eval_b.synergy_score_delta <= -12.0
    assert any("deactivates Inquisitor bonus" in r for r in eval_b.why_reasons)


def test_monk_intersection_protection():
    """Verifies that Monks at column and row intersections are marked protected."""
    arch = ArchetypeEngine()
    board = Board()

    # Create full column 2 (A3, B3, C3) and row B (B1..B5) with Monks
    # Center intersection is B3 (row=1, col=2, idx=7)
    for r in range(3):
        for c in range(5):
            if r == 1 or c == 2:
                board.set_cell(idx=r * 5 + c, unit_type="Monk", rank=2)

    state = GameState(board=board)
    protected = arch.find_protected_cells(state, DeckArchetype.MONK)
    assert "B3" in protected, "Monk at column/row intersection must be protected"

    eval_res = arch.evaluate_action_synergy(
        src_label="B3",
        tgt_label="B2",
        unit_type="Monk",
        rank=2,
        merge_kind="standard",
        state=state,
    )
    assert eval_res.synergy_score_delta <= -14.0
    assert any("destroys protected MONK keystone" in r for r in eval_res.why_reasons)


def test_boss_advisor_tribunal_and_warlock():
    """Verifies boss advisor behavior for Tribunal mana banking and Warlock meteor evasion."""
    advisor = BossAdvisor()
    board = Board()
    board.set_cell(idx=0, unit_type="DemonHunter", rank=3)
    board.set_cell(idx=1, unit_type="DemonHunter", rank=3)

    # 1. Tribunal incoming in 10s
    state_tribunal = GameState(
        board=board,
        mana=450,
        upcoming_boss="TRIBUNAL",
        boss_timer_sec=10.0,
    )

    merge_rank3 = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="DemonHunter",
        rank=3,
    )
    adv_merge = advisor.advise_for_action(merge_rank3, state_tribunal)
    assert adv_merge.action_modifier < 0.0
    assert any("Tribunal imminent" in p for p in adv_merge.why_points)

    wait_act = CandidateAction(action_type=PlayerActionType.WAIT)
    adv_wait = advisor.advise_for_action(wait_act, state_tribunal)
    assert adv_wait.action_modifier > 0.0

    # 2. Warlock targeting cell A1
    state_warlock = GameState(
        board=board,
        upcoming_boss="WARLOCK",
        boss_timer_sec=5.0,
    )
    adv_evacuate = advisor.advise_for_action(merge_rank3, state_warlock, targeted_tiles=["A1"])
    assert adv_evacuate.action_modifier >= 7.0
    assert any("SAVES unit from Warlock meteor" in p for p in adv_evacuate.why_points)


def test_recommendation_engine_end_to_end():
    """Verifies that RecommendationEngine ranks and explains moves using the enhanced AI."""
    board = Board()
    # A1 Dryad, A2 Inquisitor, C5 Inquisitor
    board.set_cell(idx=0, unit_type="Dryad", rank=1)
    board.set_cell(idx=1, unit_type="Inquisitor", rank=1)
    board.set_cell(idx=14, unit_type="Inquisitor", rank=1)

    # Confidence is deliberately scaled by the board's own certainty: a state
    # without any confidence value must not report a high-confidence move.
    state = GameState(board=board, danger_level=0.15, mana=200, overall_confidence=0.95)
    engine = RecommendationEngine()
    recs = engine.get_top_recommendations(state, confidence_state=AIConfidenceState.READY, top_n=3)

    assert len(recs) >= 1
    best_move = recs[0]
    print(f"\nBest Recommended Move:\n{best_move.to_display_string()}")
    assert best_move.confidence_pct >= 70
    assert len(best_move.why_points) >= 1


def test_game_preview_widget_tactical_overlay_paint():
    """Verifies that GamePreviewWidget paints the tactical AI arrow and pill banner smoothly."""
    from PyQt6.QtWidgets import QApplication
    from ui.game_preview_widget import GamePreviewWidget
    import numpy as np

    app = QApplication.instance() or QApplication([])

    widget = GamePreviewWidget()
    widget.resize(640, 480)

    board = Board()
    board.set_cell(idx=0, unit_type="Dryad", rank=1)       # A1
    board.set_cell(idx=1, unit_type="Inquisitor", rank=1)  # A2
    state = GameState(board=board, danger_level=0.1, mana=100)

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    widget.set_frame(dummy_frame, state=state, fps=30.0, backend="DXGI", screen_state="IN_MATCH")

    # Trigger repaint
    widget.repaint()
    assert widget._active_recommendation is not None
    assert widget.tactical_overlay_enabled is True
