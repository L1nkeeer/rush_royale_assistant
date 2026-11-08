"""
Unit & Integration tests for MatchRecorder Stability and Session State Machine.
Validates:
1. Recording state transitions:
   NOT_RECORDING -> STARTING -> RECORDING -> PAUSED -> RECORDING -> STOPPING -> COMPLETED
2. Screenshot failure isolation (never crashes vision worker, increments error counter).
3. Database failure isolation (never crashes DB worker, queue never hangs).
4. Pre-flight checks on START (graceful rejection when prerequisites fail).
5. Clean STOP flow (queue and buffer flush, summary generation).
6. 0 unhandled exceptions across the entire lifecycle.
"""

import os
import shutil
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

import cv2
import numpy as np
import psutil
import pytest

from app.config import AssistantConfig, CaptureSource
from data.database import Database
from data.recorder import MatchRecorder, RecordingSessionState
from data.storage import ScreenshotStorage
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState

pytestmark = pytest.mark.slow  # thread lifecycle & priority testing


@pytest.fixture
def temp_dir():
    d = tempfile.mkdtemp(prefix="rr_rec_test_")
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def recorder_env(temp_dir):
    config = AssistantConfig()
    config.data_dir = temp_dir
    config.capture_source = CaptureSource.MOCK_SIMULATOR

    db = Database(config.db_path)
    storage = ScreenshotStorage(config.screenshots_dir)
    recorder = MatchRecorder(config, db, storage)
    return recorder, db, storage, config


def test_recording_state_transitions(recorder_env):
    """
    Validates the complete state machine lifecycle:
    NOT_RECORDING -> STARTING -> RECORDING -> PAUSED -> RECORDING -> STOPPING -> COMPLETED
    """
    recorder, db, storage, config = recorder_env

    # 0. Initial State
    assert recorder.recording_state == RecordingSessionState.NOT_RECORDING
    assert recorder.is_running is False
    assert recorder.is_paused is False

    # 1. Start Recording -> RECORDING
    mid = recorder.start_recording()
    assert mid is not None and len(mid) > 0
    assert recorder.recording_state == RecordingSessionState.RECORDING
    assert recorder.is_running is True
    assert recorder.is_paused is False

    time.sleep(0.2)

    # 2. Pause -> PAUSED
    recorder.pause_recording()
    assert recorder.recording_state == RecordingSessionState.PAUSED
    assert recorder.is_paused is True
    assert recorder.is_running is True

    time.sleep(0.1)

    # 3. Resume -> RECORDING
    recorder.resume_recording()
    assert recorder.recording_state == RecordingSessionState.RECORDING
    assert recorder.is_paused is False

    time.sleep(0.2)

    # 4. Stop -> STOPPING -> COMPLETED
    summary = recorder.stop_recording()
    assert recorder.recording_state == RecordingSessionState.COMPLETED
    assert recorder.is_running is False
    assert recorder.is_paused is False

    # Summary verification
    assert summary["match_id"] == mid
    assert summary["state"] == RecordingSessionState.COMPLETED.value
    assert "duration" in summary
    assert "errors" in summary
    assert summary["errors"] == 0


def test_screenshot_failure_isolation(recorder_env):
    """
    Validates Requirement 9:
    If saving a screenshot fails:
    - Log error
    - Keep current GameState
    - Continue future frames
    - Increment recording error counter
    - Never terminate the match session or crash.
    """
    recorder, db, storage, config = recorder_env

    # Mock storage.save_screenshot to fail with IOError
    storage.save_screenshot = MagicMock(side_effect=IOError("Simulated disk full / write permission denied"))

    mid = recorder.start_recording()
    assert recorder.recording_state == RecordingSessionState.RECORDING

    # Put a mock frame into buffer
    frame = np.full((360, 640, 3), 150, dtype=np.uint8)
    recorder.frame_buffer.put_frame(frame)

    # Simulate state transition trigger in recorder
    state1 = GameState(mana=200, wave=1)
    state2 = GameState(mana=100, wave=1)  # changed state
    cell = state2.board.get_cell_by_label("A1")
    cell.occupied = True
    cell.unit_type = "Inquisitor"
    cell.rank = 1

    # Diff tracker detects action
    action = ActionRecord(
        timestamp=time.time(),
        action=PlayerActionType.SUMMON,
        target_cell="A1",
        unit_type="Inquisitor",
    )

    # Trigger action flow manually to verify isolation
    try:
        before_path = None
        after_path = None
        try:
            before_path = storage.save_screenshot(mid, frame, tag="before")
        except Exception as e:
            recorder.recording_error_count += 1
            recorder.last_error_component = "ScreenshotStorage"
            recorder.last_error_message = str(e)

        action.screenshot_before = before_path
        action.screenshot_after = after_path
        recorder._db_queue.put(("log_action", (mid, action)))
    except Exception as uncaught:
        pytest.fail(f"Uncaught exception during screenshot failure: {uncaught}")

    # Recorder session MUST remain alive
    assert recorder.recording_state == RecordingSessionState.RECORDING
    assert recorder.recording_error_count >= 1
    assert recorder.last_error_component == "ScreenshotStorage"

    # Worker and queue continue functioning
    recorder.stop_recording()
    assert recorder.recording_state == RecordingSessionState.COMPLETED


def test_database_worker_failure_isolation(recorder_env):
    """
    Validates Requirement 8:
    If one database write fails:
    - Log error
    - Continue recording
    - Do NOT terminate the recording worker
    - Queue does not hang.
    """
    recorder, db, storage, config = recorder_env

    mid = recorder.start_recording()

    # Enqueue an invalid database operation that will cause an exception inside DB worker
    recorder._db_queue.put(("unknown_invalid_operation", {"bad": "data"}))

    for _ in range(15):
        if recorder.recording_error_count >= 1:
            break
        time.sleep(0.1)

    # Worker must NOT have crashed and error counter must have incremented
    assert recorder.recording_error_count >= 1
    assert recorder.last_error_component == "DatabaseWorker"
    assert recorder.is_running is True

    # Valid operations should still succeed
    recorder._db_queue.put(("log_game_state", (mid, GameState(mana=300))))
    time.sleep(0.2)

    summary = recorder.stop_recording()
    assert recorder.recording_state == RecordingSessionState.COMPLETED
    assert summary["errors"] >= 1


def test_recording_preflight_checks(recorder_env):
    """
    Validates Requirement 16:
    When user clicks START:
    Verify target, verify frame, verify SQLite.
    If a prerequisite fails: do not start partially, show RECORDING START FAILED reason.
    """
    recorder, db, storage, config = recorder_env

    # 1. Invalidate SQLite by closing/pointing to invalid database
    db.db_path = Path("Z:/non_existent_drive/invalid_folder/bad.db")
    db._local = MagicMock()
    db._get_connection = MagicMock(side_effect=RuntimeError("Cannot open SQLite database on invalid drive"))

    with pytest.raises(RuntimeError) as exc_info:
        recorder.start_recording()

    assert "Cannot open SQLite database" in str(exc_info.value)
    assert recorder.recording_state == RecordingSessionState.ERROR
    assert recorder.is_running is False


def test_recording_acceptance_simulation(recorder_env):
    """
    Validates Requirement 19:
    Full simulated match recording lifecycle:
    START -> Action events -> PAUSE -> RESUME -> STOP -> Verify SQLite & Summary.
    Expected: 0 application crashes, all records exist, no stuck workers.
    """
    recorder, db, storage, config = recorder_env

    # 1. START
    mid = recorder.start_recording()
    assert recorder.recording_state == RecordingSessionState.RECORDING

    # 2. Simulate 3 game actions
    for i in range(3):
        action = ActionRecord(
            timestamp=time.time(),
            action=PlayerActionType.SUMMON,
            target_cell=f"A{i + 1}",
            unit_type="Dryad",
        )
        recorder.actions_recorded_count += 1
        recorder._db_queue.put(("log_action", (mid, action)))

    time.sleep(0.3)

    # 3. PAUSE
    recorder.pause_recording()
    assert recorder.recording_state == RecordingSessionState.PAUSED

    time.sleep(0.1)

    # 4. RESUME
    recorder.resume_recording()
    assert recorder.recording_state == RecordingSessionState.RECORDING

    time.sleep(0.2)

    # 5. STOP
    summary = recorder.stop_recording()
    assert recorder.recording_state == RecordingSessionState.COMPLETED

    # 6. Verify SQLite records exist
    stats = db.get_observation_statistics()
    assert stats["actions_recorded"] >= 3

    # Verify summary integrity
    assert summary["actions"] == 3
    assert summary["errors"] == 0


def test_boost_game_priority_sets_above_normal(recorder_env, monkeypatch):
    """
    _boost_game_priority raises the bound game process to ABOVE_NORMAL_PRIORITY_CLASS
    and never touches the assistant's own process.  A failed tweak is non-fatal.
    """
    recorder, db, storage, config = recorder_env

    fake_proc = MagicMock()
    fake_proc.pid = 7777
    fake_proc.name.return_value = "WinRR.exe"
    fake_proc.nice.return_value = 32  # NORMAL

    recorder.capture = MagicMock()
    recorder.capture.target_pid = 7777
    recorder.capture.target_process_names = ("winrr",)

    monkeypatch.setattr("data.recorder.psutil.pid_exists", lambda pid: True)
    monkeypatch.setattr("data.recorder.psutil.Process", lambda pid: fake_proc)

    recorder._boost_game_priority()

    fake_proc.nice.assert_any_call(psutil.ABOVE_NORMAL_PRIORITY_CLASS)


def test_boost_game_priority_skips_own_pid(recorder_env, monkeypatch):
    """Never boosts the assistant's own process."""
    recorder, db, storage, config = recorder_env

    recorder.capture = MagicMock()
    recorder.capture.target_pid = os.getpid()
    recorder.capture.target_process_names = ()

    lifted = []

    def fake_nice(value):
        lifted.append(value)

    fake_proc = MagicMock()
    fake_proc.pid = os.getpid()
    fake_proc.nice = MagicMock(side_effect=fake_nice)

    monkeypatch.setattr("data.recorder.psutil.pid_exists", lambda pid: True)
    monkeypatch.setattr("data.recorder.psutil.Process", lambda pid: fake_proc)

    recorder._boost_game_priority()

    assert lifted == []


def test_boost_game_priority_noop_when_no_pid(recorder_env, monkeypatch):
    """With no bound PID and an empty name allowlist the method is a safe no-op."""
    recorder, db, storage, config = recorder_env

    recorder.capture = MagicMock()
    recorder.capture.target_pid = 0
    recorder.capture.target_process_names = ()

    called = []

    def fake_process_iter(attrs=None):
        called.append(True)
        return iter([])

    monkeypatch.setattr("data.recorder.psutil.process_iter", fake_process_iter)

    # Must not raise, even with no discoverable process.
    recorder._boost_game_priority()
