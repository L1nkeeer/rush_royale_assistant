"""
Unit tests for Self-Capture Prevention & Hard Target Validation:
- Target HWND != Assistant HWND
- Target PID != Assistant PID
- Assistant UI fingerprinting
- Raw frame diagnostics export
"""

import os
import tempfile
import numpy as np
import pytest

from vision.self_capture_detector import SelfCaptureDetector
from vision.screen_capture import ScreenCaptureEngine
from app.config import CaptureSource


def test_self_capture_identity_validation():
    detector = SelfCaptureDetector(assistant_hwnd=12345)

    # 1. Target HWND == Assistant HWND -> Must fail
    valid, msg = detector.validate_target_identity(12345, 9999, "WinRR.exe")
    assert not valid
    assert "equals Assistant HWND" in msg

    # 2. Target PID == Assistant PID -> Must fail
    valid, msg = detector.validate_target_identity(67890, os.getpid(), "WinRR.exe")
    assert not valid
    assert "equals Assistant process PID" in msg

    # 3. Legitimate WinRR.exe target -> Must succeed
    valid, msg = detector.validate_target_identity(67890, 9999, "WinRR.exe")
    assert valid


def test_self_capture_assistant_theme_fingerprint():
    detector = SelfCaptureDetector(assistant_hwnd=100)

    # Frame filled with assistant dark theme #101114 (BGR ~ 20, 17, 16)
    dark_assistant_frame = np.zeros((400, 400, 3), dtype=np.uint8)
    dark_assistant_frame[:, :, 0] = 20
    dark_assistant_frame[:, :, 1] = 17
    dark_assistant_frame[:, :, 2] = 16

    valid, msg = detector.inspect_frame_content(dark_assistant_frame, target_hwnd=200, target_pid=999)
    assert not valid
    assert "Assistant dark UI fingerprint" in msg

    # Frame with real game colors (bright green grass, stone board, vibrant elements)
    game_frame = np.zeros((400, 400, 3), dtype=np.uint8)
    game_frame[:, :, 0] = 60   # Blue
    game_frame[:, :, 1] = 160  # Vibrant Green
    game_frame[:, :, 2] = 80   # Red

    valid, msg = detector.inspect_frame_content(game_frame, target_hwnd=200, target_pid=999)
    assert valid


def test_save_raw_frame():
    engine = ScreenCaptureEngine(source=CaptureSource.MOCK_SIMULATOR)
    dummy_frame = np.full((100, 100, 3), 128, dtype=np.uint8)
    engine.last_raw_captured_frame = dummy_frame

    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = os.path.join(tmpdir, "test_raw.png")
        ok = engine.save_raw_frame(out_path)
        assert ok is True
        assert os.path.exists(out_path)
        assert os.path.getsize(out_path) > 0
        
        # Verify metadata JSON schema
        meta_path = os.path.join(tmpdir, "raw_capture_metadata.json")
        assert os.path.exists(meta_path)
        import json
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        for req_field in ["timestamp", "backend", "hwnd", "pid", "process", "window_title", "frame_width", "frame_height"]:
            assert req_field in meta, f"Missing required field: {req_field}"


def test_dxgi_overlap_rule_disables_dxgi():
    """
    Requirement 2: If Assistant window overlaps the WinRR.exe client area:
    DISABLE DXGI FOR REAL GAME CAPTURE and use PrintWindow.
    """
    engine = ScreenCaptureEngine(source=CaptureSource.REAL_GAME)
    engine.assistant_hwnd = 1001
    engine.target_hwnd = 2002
    engine._dxgi_available = True
    engine.preferred_backend = "DXGI"

    # Simulate overlapping windows
    engine.is_assistant_overlapping_target = lambda: True
    assert engine.is_assistant_overlapping_target() is True

    # Capture frame should not select DXGI when overlapping
    # In unit test without real HWNDs, it will proceed to PrintWindow (which safely handles missing hwnd)
    with pytest.MonkeyPatch.context() as mp:
        dxgi_called = []
        pw_called = []
        mp.setattr(engine, "_capture_dxgi", lambda hwnd, w, h: dxgi_called.append(True) or np.zeros((100, 100, 3), dtype=np.uint8))
        mp.setattr(engine, "_capture_printwindow", lambda hwnd, w, h: pw_called.append(True) or np.zeros((100, 100, 3), dtype=np.uint8))
        engine.target_client_size = (800, 600)
        import win32gui
        import ctypes
        mp.setattr(win32gui, "IsWindow", lambda h: True)
        mp.setattr(ctypes.windll.user32, "IsIconic", lambda h: 0)
        import vision.screen_capture
        if hasattr(vision.screen_capture, "_user32") and vision.screen_capture._user32:
            mp.setattr(vision.screen_capture._user32, "IsWindow", lambda h: 1)
            mp.setattr(vision.screen_capture._user32, "IsIconic", lambda h: 0)
        mp.setattr(engine.self_capture_detector, "validate_target_identity", lambda h, p, pr: (True, "OK"))
        # Geometry is validated before capture; this test only exercises
        # the overlapping-window backend decision.
        mp.setattr(engine, "refresh_target_geometry", lambda: True)

        # When overlapping == True: DXGI MUST NOT be called!
        frame, is_mock = engine.capture_frame()
        assert len(dxgi_called) == 0, "DXGI was called despite assistant overlapping WinRR.exe client area!"
        assert len(pw_called) == 1, "PrintWindow must be used when assistant overlaps target."
        assert engine.capture_backend == "PrintWindow-PW_RENDERFULLCONTENT"
