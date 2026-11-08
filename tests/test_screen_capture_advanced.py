"""
Unit tests for ScreenCaptureEngine optimizations:
- Multi-monitor EnumDisplayMonitors tuple parsing.
- Dynamic preferred_backend switching (AUTO, DXGI, PrintWindow).
- Screen share / E_ACCESSDENIED backoff behavior.
- AutoMergeController coordinate clamping bounds safety.
- AssistantConfig capture_backend persistence.
"""

from unittest.mock import patch

from app.config import AssistantConfig, CaptureSource
from game.auto_controller import AutoMergeController
from vision.screen_capture import ScreenCaptureEngine


def test_config_capture_backend_roundtrip(tmp_path):
    """Verifies capture_backend is serialized and normalized correctly."""
    cfg = AssistantConfig(capture_backend="PrintWindow", base_dir=tmp_path, data_dir=tmp_path / "data")
    target_json = tmp_path / "config.json"
    cfg.save(target_json)

    loaded = AssistantConfig.load(target_json)
    assert loaded.capture_backend == "PrintWindow"

    # Test invalid string normalization
    cfg_invalid = AssistantConfig(capture_backend="UNKNOWN_MODE", base_dir=tmp_path, data_dir=tmp_path / "data")
    cfg_invalid.save(target_json)
    loaded_default = AssistantConfig.load(target_json)
    assert loaded_default.capture_backend == "AUTO"


def test_monitor_output_index_tuple_unpacking():
    """Verifies that _target_monitor_output_index unpacks EnumDisplayMonitors tuples correctly."""
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    engine.target_hwnd = 12345

    # Windows EnumDisplayMonitors returns list of (PyHANDLE, PyHANDLE, (left, top, right, bottom))
    mock_monitors = [
        (1001, 2001, (0, 0, 1920, 1080)),
        (1002, 2002, (1920, 0, 3840, 1080)),
    ]

    def mock_get_monitor_info(hmon, info_ptr):
        info = info_ptr._obj
        info.rcMonitor.left = 1920
        info.rcMonitor.top = 0
        info.rcMonitor.right = 3840
        info.rcMonitor.bottom = 1080
        return 1

    with patch("win32api.EnumDisplayMonitors", return_value=mock_monitors):
        with patch("vision.screen_capture._user32.MonitorFromWindow", return_value=1002):
            with patch("vision.screen_capture._user32.GetMonitorInfoW", side_effect=mock_get_monitor_info):
                idx = engine._target_monitor_output_index(12345)
                assert idx == 1
                assert engine._dxgi_monitor_rect == (1920, 0, 3840, 1080)


def test_screen_capture_preferred_backend_switch():
    """Verifies set_preferred_backend cleanly transitions between backends."""
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR, preferred_backend="AUTO")
    assert engine.preferred_backend == "AUTO"

    # Switch to PrintWindow
    engine.set_preferred_backend("PrintWindow")
    assert engine.preferred_backend == "PrintWindow"
    assert engine._dxgi_available is False

    # Switch to DXGI
    engine.set_preferred_backend("DXGI")
    assert engine.preferred_backend == "DXGI"


def test_auto_controller_coordinate_clamping():
    """Verifies that coordinates are strictly clamped inside target window client bounds."""
    controller = AutoMergeController()

    # Extreme calibration with 1.5x width/height
    class WildCalib:
        board_top_left_x = 0.95
        board_top_left_y = 0.95
        board_width = 0.50
        board_height = 0.50

    def mock_get_client_rect(hwnd, rect_ptr):
        rect = rect_ptr._obj
        rect.left = 0
        rect.top = 0
        rect.right = 600
        rect.bottom = 1000
        return 1

    def mock_client_to_screen(hwnd, pt_ptr):
        pt = pt_ptr._obj
        pt.x = 100
        pt.y = 200
        return 1

    with patch("win32gui.IsWindow", return_value=True):
        with patch("game.auto_controller.user32.GetClientRect", side_effect=mock_get_client_rect):
            with patch("game.auto_controller.user32.ClientToScreen", side_effect=mock_client_to_screen):
                coords = controller.cell_to_screen_coords("C5", 9999, WildCalib())
                assert coords is not None
                x, y = coords
                # Client bounds in screen space: [100, 700] x [200, 1200]
                # Clamped with 5px margin: 105 <= x <= 695, 205 <= y <= 1195
                assert 105 <= x <= 695
                assert 205 <= y <= 1195


def test_fps_optimization_settings(tmp_path):
    """Verifies FPS boost configuration, engine defaults, and BGR preview rendering."""
    import sys
    import numpy as np
    from PyQt6.QtWidgets import QApplication
    from app.config import AssistantConfig
    from data.database import Database
    from data.recorder import MatchRecorder
    from data.storage import ScreenshotStorage
    from ui.game_preview_widget import GamePreviewWidget

    app = QApplication.instance() or QApplication(sys.argv)

    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    assert cfg.capture_fps == 60
    assert cfg.preview_fps == 60

    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    assert engine.max_fps == 60.0

    db = Database(tmp_path / "test.db")
    storage = ScreenshotStorage(tmp_path / "screenshots")
    recorder = MatchRecorder(cfg, db, storage)
    assert recorder.capture.max_fps == 60.0

    widget = GamePreviewWidget()
    test_frame = np.zeros((100, 100, 3), dtype=np.uint8)
    test_frame[:, :, 0] = 255  # Blue in BGR
    widget.set_frame(test_frame, fps=60.0)
    assert widget._current_pixmap is not None
    assert not widget._current_pixmap.isNull()
    assert widget.fps_text == "60.0 FPS"


class _BusyLock:
    """Lock stub that always reports a timeout, so the caller must not proceed."""

    def acquire(self, timeout=None):  # noqa: ARG002
        return False

    def release(self):  # pragma: no cover - must never be called
        raise AssertionError("release() called on a lock that was not acquired")


def test_release_gdi_cache_does_not_free_surface_when_busy():
    """A timed-out acquire must not delete the DIB a capture thread is using."""
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    engine._gdi_lock = _BusyLock()
    engine._dib_view = object()
    engine._dib_ptr = 0x1000
    engine._dib_size = (64, 32)

    engine._release_gdi_cache()

    assert engine._dib_view is not None
    assert engine._dib_ptr == 0x1000
    assert engine._dib_size == (64, 32)


def test_shutdown_dxgi_does_not_release_camera_when_busy():
    """A timed-out acquire must not release the duplication object in use."""
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    sentinel = object()
    engine._bettercam_instance = sentinel
    engine._dxgi_available = True
    engine._dxgi_lock = _BusyLock()

    engine._shutdown_dxgi()

    assert engine._bettercam_instance is sentinel

