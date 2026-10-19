"""
Unit and integration tests for Sprint 1 P0 fixes:
- Thread safety and lifecycle in ScreenCaptureEngine (P0-1, P0-2, P0-3, P0-4)
- Database corruption resilience and auto-recovery (P0-5)
- Resilient config loading, field filtering, atomic save & backup (P0-7)
- MatchRecorder finalization state isolation (P0-9)
- Auto-mode safety defaults (P0-12)
"""

import json
from pathlib import Path

import pytest

from app.config import AssistantConfig, AssistantMode, BoardCalibration, MergeMode
from data.database import Database
from data.recorder import MatchRecorder, RecordingSessionState
from data.storage import ScreenshotStorage
from vision.screen_capture import CaptureSource, ScreenCaptureEngine


def test_config_resilient_loading(tmp_path: Path):
    cfg_file = tmp_path / "noisy_config.json"
    noisy_data = {
        "current_mode": "shadow",  # lowercase enum
        "merge_mode": "manual",
        "unknown_junk_field": 42,
        "another_bad_field": {"nested": "value"},
        "calibration": {
            "rows": 3,
            "cols": 5,
            "bad_roi_field": "ignore_me",
        },
    }
    cfg_file.write_text(json.dumps(noisy_data), encoding="utf-8")

    cfg = AssistantConfig.load(cfg_file)
    assert cfg.current_mode == AssistantMode.SHADOW
    assert cfg.merge_mode == MergeMode.MANUAL
    assert cfg.calibration.rows == 3
    assert cfg.calibration.cols == 5


def test_config_atomic_save_and_backup(tmp_path: Path):
    cfg_file = tmp_path / "test_config.json"
    cfg = AssistantConfig()
    cfg.window_width = 1400
    cfg.save(cfg_file)

    assert cfg_file.exists()
    bak_file = cfg_file.with_name(f"{cfg_file.name}.bak")
    assert not bak_file.exists()

    # Second save should create a backup of the previous config
    cfg.window_width = 1600
    cfg.save(cfg_file)
    assert bak_file.exists()
    assert '"window_width": 1400' in bak_file.read_text(encoding="utf-8")
    assert '"window_width": 1600' in cfg_file.read_text(encoding="utf-8")


def test_database_corruption_auto_recovery(tmp_path: Path):
    db_file = tmp_path / "corrupt_test.sqlite3"
    db_file.write_text("NOT A VALID SQLITE DATABASE FILE", encoding="utf-8")

    # Initializing Database should not raise, but instead backup corrupt file and recreate
    db = Database(db_file)
    with db._get_connection() as conn:
        row = conn.execute("SELECT count(*) FROM matches").fetchone()
        assert row[0] == 0

    backups = list(tmp_path.glob("*.corrupt.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "NOT A VALID SQLITE DATABASE FILE"


def test_screen_capture_closed_guard():
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    frame, is_mock = engine.capture_frame()
    assert frame is not None
    assert is_mock is True

    engine.close()
    assert engine._closed is True

    # After close, capture_frame immediately returns (None, False) without error
    frame_after, is_mock_after = engine.capture_frame()
    assert frame_after is None
    assert is_mock_after is False

    # Calling close again is safe and idempotent
    engine.close()


def test_screen_capture_has_capture_lock():
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    assert hasattr(engine, "_capture_lock")
    assert hasattr(engine, "_gdi_lock")
    assert hasattr(engine, "_dxgi_lock")
    engine.close()


def test_recorder_finalized_flag(tmp_path: Path):
    cfg = AssistantConfig()
    db = Database(tmp_path / "rec_test.sqlite3")
    storage = ScreenshotStorage(tmp_path / "screens")
    recorder = MatchRecorder(cfg, db, storage)

    assert recorder._finalized is False
    recorder.start_recording()
    assert recorder._finalized is False

    # Calling stop_recording should set _finalized
    recorder.stop_recording()
    assert recorder._finalized is True
    assert recorder.recording_state == RecordingSessionState.COMPLETED


def test_default_config_json_merge_mode_manual():
    root_cfg = Path(__file__).resolve().parent.parent / "config.json"
    if root_cfg.exists():
        data = json.loads(root_cfg.read_text(encoding="utf-8"))
        assert data.get("merge_mode") == "MANUAL"
