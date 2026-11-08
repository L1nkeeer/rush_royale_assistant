"""
Unit tests for data/mappers.py verifying lossless roundtrip between
Domain objects and SQLite rows.
"""

import sqlite3
import time
from game.action import ActionLifecycleState, ActionRecord, EventCategory, PlayerActionType
from game.board import Board
from game.game_state import GameState
from data.mappers import (
    action_record_to_db_row,
    db_row_to_action_record,
    game_state_to_db_row,
    db_row_to_game_state,
)


def test_action_record_mapper_roundtrip():
    original_action = ActionRecord(
        action_id="act_test_12345",
        match_id="match_test_99",
        timestamp=time.time(),
        action=PlayerActionType.MERGE,
        event_category=EventCategory.PLAYER_ACTION,
        lifecycle_state=ActionLifecycleState.CONFIRMED,
        source_cell="B2",
        target_cell="B3",
        unit_type="Inquisitor",
        rank_before=2,
        rank_after=3,
        upgrade_before=1,
        upgrade_after=1,
        upgrade_level=1,
        confidence=0.98,
        mana_before=450,
        mana_after=450,
        wave=3,
        enemy_state={"boss": "Bedlam", "count": 5},
        hero_state="READY",
        state_before={"board": {}, "mana": 450},
        state_after={"board": {}, "mana": 450},
        result="Merged B2 -> B3",
        score=9.2,
        screenshot_before="debug/before.png",
        screenshot_after="debug/after.png",
    )

    db_row = action_record_to_db_row(original_action, match_id=original_action.match_id)
    reconstructed = db_row_to_action_record(db_row)

    assert reconstructed.action_id == original_action.action_id
    assert reconstructed.match_id == original_action.match_id
    assert reconstructed.action == PlayerActionType.MERGE
    assert reconstructed.event_category == EventCategory.PLAYER_ACTION
    assert reconstructed.lifecycle_state == ActionLifecycleState.CONFIRMED
    assert reconstructed.source_cell == "B2"
    assert reconstructed.target_cell == "B3"
    assert reconstructed.unit_type == "Inquisitor"
    assert reconstructed.rank_before == 2
    assert reconstructed.rank_after == 3
    assert reconstructed.confidence == 0.98
    assert reconstructed.mana_before == 450
    assert reconstructed.mana_after == 450
    assert reconstructed.enemy_state == {"boss": "Bedlam", "count": 5}
    assert reconstructed.result == "Merged B2 -> B3"
    assert reconstructed.score == 9.2
    assert reconstructed.screenshot_before == "debug/before.png"
    assert reconstructed.screenshot_after == "debug/after.png"


def test_game_state_mapper_roundtrip():
    board = Board(rows=3, cols=5)
    c1 = board.get_cell_by_label("A1")
    c1.occupied = True
    c1.unit_type = "Boreas"
    c1.rank = 2

    original_state = GameState(
        timestamp=time.time(),
        frame_id=42,
        board=board,
        mana=600,
        wave=5,
        danger_level=0.35,
        hero="Trainer",
        hero_ability="READY",
        upgrade_levels={"boreas": 2},
        overall_confidence=0.91,
    )

    db_row = game_state_to_db_row(original_state, match_id="match_test_99")
    reconstructed = db_row_to_game_state(db_row)

    assert reconstructed.frame_id == 42
    assert reconstructed.mana == 600
    assert reconstructed.wave == 5
    assert reconstructed.danger_level == 0.35
    assert reconstructed.hero == "Trainer"
    assert reconstructed.hero_ability == "READY"
    assert reconstructed.upgrade_levels == {"boreas": 2}
    assert reconstructed.damage_rate is None
    assert reconstructed.damage_rate_hits == 0
    c_rec = reconstructed.board.get_cell_by_label("A1")
    assert c_rec is not None
    assert c_rec.occupied is True
    assert c_rec.unit_type == "Boreas"
    assert c_rec.rank == 2


def test_game_state_mapper_roundtrip_with_damage_rate():
    original_state = GameState(
        timestamp=time.time(),
        frame_id=105,
        mana=1200,
        wave=8,
        danger_level=0.45,
        damage_rate=274000.0,
        damage_rate_hits=15,
    )
    db_row = game_state_to_db_row(original_state, match_id="match_test_100")
    assert db_row["damage_rate"] == 274000.0
    assert db_row["damage_rate_hits"] == 15

    reconstructed = db_row_to_game_state(db_row)
    assert reconstructed.damage_rate == 274000.0
    assert reconstructed.damage_rate_hits == 15
