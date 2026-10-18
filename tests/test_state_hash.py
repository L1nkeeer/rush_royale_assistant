"""
Unit tests for Expanded GameState Hash and Separation of Visual vs Game State Change:
- Expanded hash fields validation
- Animation-only vs actual state change distinction
- Shadow AI recommendation caching
"""

import time
import pytest

from game.board import Board, Cell
from game.game_state import GameState
from ai.shadow_ai import ShadowAI


def test_expanded_gamestate_hash_contains_all_fields():
    state = GameState(overall_confidence=0.9)
    state.board.set_cell(0, "inq", 2, 0.95, upgrade_level=3)
    state.mana = 250
    state.wave = 3
    state.hero = "Trainer"
    state.hero_ability = "READY"
    state.enemies = 5
    state.danger_level = 0.42
    state.game_screen_state = "IN_MATCH"

    h = state.compute_state_hash()
    assert "inq" in h
    assert ":2:3" in h  # rank 2, upgrade 3
    assert "M:250" in h
    assert "W:3" in h
    assert "H:Trainer:READY" in h
    assert "E:5_0.42" in h
    assert "D:0.42" in h
    assert "S:IN_MATCH" in h


def test_animation_only_does_not_trigger_state_change():
    """
    Visual animation changes (e.g. frame_id, timestamp, small render artifacts)
    must NOT trigger a game state change if board, rank, mana, wave, etc. are identical.
    """
    state1 = GameState(frame_id=100, timestamp=1.0)
    state1.board.set_cell(0, "dh", 1, 0.9)
    state1.mana = 100
    state1.wave = 1

    # State 2 has newer frame_id and timestamp, but same board/resources
    state2 = GameState(frame_id=101, timestamp=1.033)
    state2.board.set_cell(0, "dh", 1, 0.9)
    state2.mana = 100
    state2.wave = 1

    assert state1.compute_state_hash() == state2.compute_state_hash()
    assert not state2.has_game_state_changed(state1)

    # Now state 3 actually changes (unit merged or rank changed)
    state3 = GameState(frame_id=102, timestamp=1.066)
    state3.board.set_cell(0, "dh", 2, 0.9)
    state3.mana = 100
    state3.wave = 1

    assert state3.compute_state_hash() != state1.compute_state_hash()
    assert state3.has_game_state_changed(state1)


def test_shadow_ai_caches_on_unchanged_state():
    ai = ShadowAI()
    state = GameState(overall_confidence=0.9)
    state.board.set_cell(0, "cultist", 1, 0.9)
    state.board.set_cell(1, "cultist", 1, 0.9)
    state.mana = 150

    recs1 = ai.update_state(state)
    assert len(recs1) > 0

    # Evaluate again on state with identical hash
    identical_state = GameState(overall_confidence=0.9)
    identical_state.board.set_cell(0, "cultist", 1, 0.9)
    identical_state.board.set_cell(1, "cultist", 1, 0.9)
    identical_state.mana = 150

    recs2 = ai.update_state(identical_state)
    assert recs1 == recs2
    assert ai.last_explanation is not None
