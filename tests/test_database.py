"""
Tests for Database persistence and repository queries.
"""

import time
from pathlib import Path

import pytest

from data.database import Database
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState


def test_database_crud(tmp_path: Path):
    db_file = tmp_path / "test_assistant.sqlite3"
    db = Database(db_file)

    match_id = "test_match_001"
    db.create_match(match_id)

    # Verify match created
    match_data = db.get_match(match_id)
    assert match_data is not None
    assert match_data["match_id"] == match_id
    assert match_data["result"] == "UNKNOWN"

    # Log state
    state = GameState(mana=250, wave=3, danger_level=0.2)
    state_id = db.log_game_state(match_id, state)
    assert state_id > 0

    # Log action
    action = ActionRecord(
        timestamp=time.time(),
        action=PlayerActionType.MERGE,
        source_cell="B2",
        target_cell="B3",
        unit_type="Inquisitor",
        rank_before=2,
        rank_after=3,
        mana_before=250,
        mana_after=250,
        wave=3,
        result="Rank increased",
        score=8.5,
    )
    action_id = db.log_action(match_id, action)
    assert action_id > 0

    # Retrieve match actions
    actions = db.get_match_actions(match_id)
    assert len(actions) == 1
    assert actions[0]["action_type"] == "MERGE"
    assert actions[0]["source_cell"] == "B2"
    assert actions[0]["target_cell"] == "B3"
    assert actions[0]["score"] == 8.5

    # Finish match
    db.finish_match(match_id, result="VICTORY")
    updated_match = db.get_match(match_id)
    assert updated_match["result"] == "VICTORY"
    assert updated_match["total_actions"] == 1
    assert updated_match["duration_sec"] is not None

    # Test Player Profile
    prof = db.get_player_profile()
    assert prof is not None
    assert "merge_aggressiveness" in prof
    assert prof["merge_aggressiveness"] > 0
