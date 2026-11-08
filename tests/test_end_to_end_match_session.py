"""
Phase 21: End-to-End Match Session Integration Test.
Simulates a complete real match lifecycle through the production MatchSessionService coordinator:
Match Start -> State Extraction -> DiffTracker -> Action Confirmation -> SQLite Persistence
-> ShadowAI Comparison -> Replay Tagging -> Match End -> LearningEngine Profile Update.

ZERO manual calls to internal callbacks.
"""

import time
from pathlib import Path
import pytest

from app.config import AssistantConfig, AssistantMode, CaptureSource
from data.database import Database
from data.recorder import MatchRecorder
from data.storage import ScreenshotStorage
from game.action import ActionLifecycleState, PlayerActionType
from game.board import Board, Cell
from game.game_state import GameState
from game.match_session import MatchSessionService, MatchSessionState

pytestmark = pytest.mark.slow  # drives a whole session through the coordinator


@pytest.fixture
def session_env(tmp_path: Path):
    config = AssistantConfig()
    config.data_dir = tmp_path
    config.capture_source = CaptureSource.MOCK_SIMULATOR
    config.current_mode = AssistantMode.SHADOW
    config.confidence_threshold = 0.70
    db = Database(config.db_path)
    storage = ScreenshotStorage(config.screenshots_dir)
    from unittest.mock import Mock
    capture = Mock()
    capture.capture_frame.return_value = (None, True)
    recorder = MatchRecorder(config, db, storage, capture_engine=capture)
    session = MatchSessionService(recorder=recorder, database=db)
    return session, db, recorder


def test_end_to_end_match_session_lifecycle(session_env):
    session, db, recorder = session_env

    # 1. Match starts through production coordinator
    match_id = session.start_match(match_id="test_match_e2e_001")
    assert match_id == "test_match_e2e_001"
    assert session.session_state == MatchSessionState.RECORDING
    assert recorder.match_actions_count == 0
    assert recorder.match_merges_count == 0
    assert recorder.match_summons_count == 0

    # 2. Build synthetic GameState #1 (Initial board state with two Inquisitors at B2 and B3)
    board1 = Board(rows=3, cols=5)
    c_b2 = board1.get_cell_by_label("B2")
    c_b2.unit_type = "Inquisitor"
    c_b2.rank = 1
    c_b2.occupied = True

    c_b3 = board1.get_cell_by_label("B3")
    c_b3.unit_type = "Inquisitor"
    c_b3.rank = 1
    c_b3.occupied = True

    state1 = GameState(
        board=board1,
        mana=300,
        wave=1,
        hero="Trainer",
        hero_ability="READY",
        game_screen_state="IN_MATCH",
        overall_confidence=0.92,
    )

    # Feed State #1 via production process_game_state (same method called by vision worker)
    recorder.process_game_state(state1)

    # Initial state should be selectively queued for persistence
    assert recorder.latest_state == state1

    # 3. Build synthetic GameState #2 (Candidate transition: merge B3 into B2)
    board2 = Board(rows=3, cols=5)
    c_b2_2 = board2.get_cell_by_label("B2")
    c_b2_2.unit_type = "Inquisitor"
    c_b2_2.rank = 2
    c_b2_2.occupied = True

    c_b3_2 = board2.get_cell_by_label("B3")
    c_b3_2.unit_type = "EMPTY"
    c_b3_2.rank = 0
    c_b3_2.occupied = False

    state2 = GameState(
        board=board2,
        mana=300,
        wave=1,
        hero="Trainer",
        hero_ability="READY",
        game_screen_state="IN_MATCH",
        overall_confidence=0.92,
    )

    # Feed State #2 (Observation 1 of candidate change)
    act2 = recorder.process_game_state(state2)
    assert act2 is None  # Stabilization requires confirmation frame

    # 4. Build synthetic GameState #3 (Observation 2: stable confirming observation)
    state3 = GameState(
        board=board2,
        mana=300,
        wave=1,
        hero="Trainer",
        hero_ability="READY",
        game_screen_state="IN_MATCH",
        overall_confidence=0.92,
    )

    # Feed State #3 (Confirming observation)
    confirmed_action = recorder.process_game_state(state3)

    # 5. Verify action confirmation and live match counters
    assert confirmed_action is not None
    assert confirmed_action.action_type == PlayerActionType.MERGE
    assert confirmed_action.source_cell == "B3"
    assert confirmed_action.target_cell == "B2"
    assert confirmed_action.rank_before == 1
    assert confirmed_action.rank_after == 2
    assert confirmed_action.lifecycle_state == ActionLifecycleState.CONFIRMED

    # Per-match live counters updated
    assert recorder.match_merges_count == 1
    assert recorder.match_actions_count == 1

    # 6. Replay Buffer tagged with confirmed action
    assert len(recorder.replay_buffer._tagged_actions) >= 1
    assert recorder.replay_buffer._tagged_actions[0].action_type == PlayerActionType.MERGE

    # 7. ShadowAI comparison triggered
    assert len(recorder.shadow_ai.recent_comparisons) >= 1
    comp = recorder.shadow_ai.recent_comparisons[-1]
    assert comp.player_action_type == "MERGE"
    assert comp.difference is not None
    assert comp.state_hash is not None

    # 8. Finish match through production coordinator
    summary = session.finish_match()
    assert session.session_state == MatchSessionState.COMPLETED
    assert summary["match_id"] == match_id

    # 9. Verify SQLite Persistence (Actions, States, Shadow evaluations)
    actions = db.get_match_action_records(match_id)
    assert len(actions) == 1
    saved_action = actions[0]
    assert saved_action.action_type == PlayerActionType.MERGE
    assert saved_action.source_cell == "B3"
    assert saved_action.target_cell == "B2"
    assert saved_action.rank_before == 1
    assert saved_action.rank_after == 2

    # Verify Shadow evaluations persisted in DB
    shadow_evals = db.get_shadow_evaluations(match_id)
    assert len(shadow_evals) >= 1
    assert shadow_evals[0]["player_action"] != ""

    # 10. Verify LearningEngine execution and player profile update
    assert "learning_result" in summary
    learning = summary["learning_result"]
    assert learning["actions_analyzed"] == 1
    assert "player_profile_before" in learning
    assert "player_profile_after" in learning

    profile_before = learning["player_profile_before"]
    profile_after = learning["player_profile_after"]
    # Total matches observed increased by 1
    assert profile_after["total_matches_observed"] == profile_before["total_matches_observed"] + 1

    print("\n[SUCCESS] End-to-End match session lifecycle fully verified through production pipeline.")
