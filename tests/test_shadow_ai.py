"""
Tests for Shadow AI and Player Decision Comparison.
"""

import time
import pytest

from ai.shadow_ai import ShadowAI
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState, StateQuality


def test_shadow_ai_comparison():
    shadow = ShadowAI()
    state = GameState(overall_confidence=0.9)
    # Setup two mergeable units
    c1 = state.board.get_cell_by_label("B2")
    c2 = state.board.get_cell_by_label("B3")
    c1.occupied = True
    c1.unit_type = "Inquisitor"
    c1.rank = 2
    c2.occupied = True
    c2.unit_type = "Inquisitor"
    c2.rank = 2

    # Step 1: Update AI prediction
    recs = shadow.update_state(state)
    assert len(recs) > 0

    # Step 2: Simulate player making the recommended merge.  Real actions carry
    # the pre-action snapshot (DiffTracker fills state_before); without it the
    # shadow comparison is skipped instead of scoring against the wrong board.
    player_action = ActionRecord(
        timestamp=time.time(),
        action=PlayerActionType.MERGE,
        source_cell="B2",
        target_cell="B3",
        unit_type="Inquisitor",
        rank_before=2,
        rank_after=3,
        score=10.0,
        state_before=state.to_dict(),
    )

    comparison = shadow.on_player_action(player_action)
    assert comparison is not None
    assert comparison.concordance is True
    assert "PLAYER ACTION" in comparison.to_display_text()
    assert "AI ACTION" in comparison.to_display_text()
    assert comparison.player_outcome_power > 0


def test_shadow_ai_waits_when_most_occupied_cells_are_unknown():
    state = GameState(
        overall_confidence=0.9,
        state_quality=StateQuality(overall_quality=0.9, unit_quality=0.9),
    )
    state.board.set_cell(0, "ColdMage", confidence=0.95)
    for index in (1, 2, 3):
        state.board.set_cell(index, "UNKNOWN", confidence=0.45)

    shadow = ShadowAI()

    assert shadow.update_state(state) == []
    assert shadow.status == "WAITING FOR VERIFIED UNITS"
