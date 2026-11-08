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


def test_database_game_state_damage_rate_persistence(tmp_path: Path):
    db_file = tmp_path / "test_damage_rate.sqlite3"
    db = Database(db_file)
    match_id = "match_dr_001"
    db.create_match(match_id)

    st1 = GameState(frame_id=1, mana=200, wave=2, damage_rate=150000.0, damage_rate_hits=6)
    st2 = GameState(frame_id=2, mana=250, wave=2, damage_rate=None, damage_rate_hits=0)

    db.log_game_state(match_id, st1)
    db.log_game_state(match_id, st2)

    states = db.get_match_game_states(match_id)
    assert len(states) == 2
    assert states[0].damage_rate == 150000.0
    assert states[0].damage_rate_hits == 6
    assert states[1].damage_rate is None
    assert states[1].damage_rate_hits == 0


def test_database_game_states_migration_adds_damage_rate_columns(tmp_path: Path):
    import sqlite3

    db_file = tmp_path / "legacy.sqlite3"
    # Create legacy table without damage_rate and damage_rate_hits
    conn = sqlite3.connect(str(db_file))
    conn.execute("""
        CREATE TABLE matches (
            match_id TEXT PRIMARY KEY,
            started_at REAL NOT NULL,
            ended_at REAL,
            duration_sec REAL,
            result TEXT DEFAULT 'UNKNOWN',
            total_actions INTEGER DEFAULT 0,
            player_style_snapshot TEXT
        );
    """)
    conn.execute("""
        CREATE TABLE game_states (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT NOT NULL,
            frame_idx INTEGER NOT NULL,
            timestamp REAL NOT NULL,
            board_json TEXT NOT NULL,
            mana INTEGER,
            wave INTEGER,
            danger_level REAL,
            free_cells_count INTEGER,
            overall_confidence REAL,
            hero TEXT,
            hero_ability TEXT,
            upgrade_levels_json TEXT,
            FOREIGN KEY(match_id) REFERENCES matches(match_id) ON DELETE CASCADE
        );
    """)
    conn.commit()
    conn.close()

    # Open with Database class to trigger migrations
    db = Database(db_file)
    match_id = "legacy_match_001"
    db.create_match(match_id)

    st = GameState(frame_id=10, mana=500, wave=4, damage_rate=320000.0, damage_rate_hits=8)
    db.log_game_state(match_id, st)

    states = db.get_match_game_states(match_id)
    assert len(states) == 1
    assert states[0].damage_rate == 320000.0
    assert states[0].damage_rate_hits == 8


def test_database_observation_statistics_damage_rate_and_correlations(tmp_path: Path):
    db_file = tmp_path / "stats_test.sqlite3"
    db = Database(db_file)
    match_id = "match_stats_001"
    db.create_match(match_id)

    # 3 samples with perfect positive correlation between wave/danger and damage_rate
    db.log_game_state(match_id, GameState(frame_id=1, wave=1, danger_level=0.1, damage_rate=10000.0))
    db.log_game_state(match_id, GameState(frame_id=2, wave=2, danger_level=0.2, damage_rate=20000.0))
    db.log_game_state(match_id, GameState(frame_id=3, wave=3, danger_level=0.3, damage_rate=30000.0))
    # 1 sample with NULL damage_rate (must be excluded from stats and correlation)
    db.log_game_state(match_id, GameState(frame_id=4, wave=4, danger_level=0.4, damage_rate=None))

    stats = db.get_observation_statistics()
    assert stats["damage_rate_samples"] == 3
    assert stats["avg_damage_rate"] == 20000.0
    assert stats["max_damage_rate"] == 30000.0
    assert stats["damage_rate_wave_correlation"] == 1.0
    assert stats["damage_rate_danger_correlation"] == 1.0
