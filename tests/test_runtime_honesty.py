"""
Tests for runtime honesty: repeated-log collapse, capture-error surfacing and the
configurable game-process allowlist.

Each of these guards a failure mode that used to be silent: 57k identical
tracebacks in debug/assistant.log, a dead preview that kept the last good frame,
and a hardcoded ``WinRR.exe`` check that refused a valid window.
"""

import logging
import sys

import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

from app.main import RepeatCollapseFilter
from vision.screen_capture import ScreenCaptureEngine, _normalized_process_names
from vision.self_capture_detector import SelfCaptureDetector


# ------------------------------------------------------------------ log collapse


class _Collector(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _logger_with_filter():
    logger = logging.getLogger("TestRepeatCollapse")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.INFO)
    collector = _Collector()
    collector.addFilter(RepeatCollapseFilter())
    logger.addHandler(collector)
    return logger, collector


def test_repeated_records_collapse_with_log2_backoff():
    logger, collector = _logger_with_filter()
    for _ in range(16):
        logger.info("TypeError: arguments did not match any overloaded call")

    assert len(collector.messages) == 5  # counts 1, 2, 4, 8, 16
    assert collector.messages[0] == "TypeError: arguments did not match any overloaded call"
    assert "repeated 2x" in collector.messages[1]
    assert "repeated 16x" in collector.messages[-1]


def test_distinct_records_are_never_dropped():
    logger, collector = _logger_with_filter()
    logger.info("first")
    logger.info("second")
    logger.info("third")
    assert collector.messages == ["first", "second", "third"]


# ------------------------------------------------------------------- allowlist


def test_process_names_are_normalized():
    assert _normalized_process_names(None) == ["winrr"]
    assert _normalized_process_names([]) == ["winrr"]
    assert _normalized_process_names([" WinRR.exe ", ""]) == ["winrr.exe"]


def test_engine_matches_configured_process_only():
    engine = ScreenCaptureEngine(source=engine_source())
    assert engine.matches_target_process("WinRR.exe")
    assert engine.matches_target_process("winrr")
    assert not engine.matches_target_process("explorer.exe")
    assert not engine.matches_target_process("")
    assert not engine.matches_target_process(None)


def test_engine_accepts_extra_processes_from_config():
    engine = ScreenCaptureEngine(source=engine_source(), target_process_names=["winrr", "myemulator"])
    assert engine.matches_target_process("MyEmulator.exe")
    assert engine.matches_target_process("WinRR.exe")
    assert not engine.matches_target_process("explorer.exe")


def engine_source():
    from app.config import CaptureSource

    return CaptureSource.MOCK_SIMULATOR


def test_self_capture_detector_uses_allowlist():
    detector = SelfCaptureDetector(target_process_names=["winrr", "myemulator"])
    ok, _ = detector.validate_target_identity(target_hwnd=123, target_pid=4242, target_process="MyEmulator.exe")
    assert ok

    rejected, reason = detector.validate_target_identity(target_hwnd=123, target_pid=4242, target_process="explorer.exe")
    assert not rejected
    assert "allowlist" in reason


def test_self_capture_detector_skips_name_check_without_allowlist():
    detector = SelfCaptureDetector()
    ok, _ = detector.validate_target_identity(target_hwnd=123, target_pid=4242, target_process="")
    assert ok


# ------------------------------------------------------------- capture banner


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_preview_shows_capture_error_instead_of_last_frame(qapp):
    from ui.game_preview_widget import GamePreviewWidget

    widget = GamePreviewWidget()
    widget.set_frame(np.full((60, 80, 3), 40, dtype=np.uint8))

    assert "Awaiting game window feed" in widget._feed_placeholder_text()

    widget.set_capture_error("ERROR: Target process 'explorer.exe' is not in the game allowlist ['winrr'].")
    text = widget._feed_placeholder_text()
    assert text.startswith("NO GAME FEED")
    assert "explorer.exe" in text

    widget.set_capture_error(None)
    assert widget._feed_placeholder_text() == "RUSH ROYALE LIVE STREAM\nAwaiting game window feed..."
    widget.close()
