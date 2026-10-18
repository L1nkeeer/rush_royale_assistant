"""
Integration test for Real Window-Targeted Capture of WinRR.exe.
Validates that capture targets only the game window, avoids recursion,
and stores verified frame into debug/real_game_capture.png.
"""

from pathlib import Path
import cv2
import numpy as np
import pytest

from app.config import CaptureSource
from vision.recursion_detector import RecursionDetector
from vision.screen_capture import ScreenCaptureEngine


def test_winrr_real_window_capture():
    # Fake assistant HWND to test validation
    fake_assistant_hwnd = 99999999

    engine = ScreenCaptureEngine(source=CaptureSource.REAL_GAME, assistant_hwnd=fake_assistant_hwnd)
    
    # 1 & 2. Find and bind WinRR.exe window
    bound = engine.auto_bind_game_window()
    if not bound:
        pytest.skip("Could not find WinRR.exe window. Ensure Rush Royale is running.")
    assert engine.target_hwnd != 0
    assert "winrr" in engine.target_process_name.lower() or "rush royale" in engine.target_title.lower()

    # 3. Resolve client rectangle
    w, h = engine.target_client_size
    assert w >= 200, f"Client width too small: {w}"
    assert h >= 200, f"Client height too small: {h}"

    # 8 & 9. Confirm target != assistant
    assert engine.target_hwnd != fake_assistant_hwnd
    valid, msg = engine.recursion_detector.validate_target(engine.target_hwnd)
    assert valid is True

    # 4. Capture one frame via PrintWindow
    frame, is_mock = engine.capture_frame()
    assert is_mock is False, "Frame must be captured from REAL GAME, not mock."
    assert frame is not None, f"Capture failed: {engine.last_error_message}"
    assert isinstance(frame, np.ndarray)
    assert frame.shape[0] == h
    assert frame.shape[1] == w

    # 10. Confirm captured frame does not contain recursive UI or black frame
    is_valid_frame, frame_msg = engine.recursion_detector.inspect_frame(frame, engine.target_hwnd)
    assert is_valid_frame is True, f"Frame failed inspection: {frame_msg}"
    assert engine.recursion_detector.is_recursive_detected is False
    assert engine.recursion_detector.is_black_frame is False

    # 5. Save verified capture to debug/real_game_capture.png
    debug_dir = Path(__file__).resolve().parent.parent / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    out_path = debug_dir / "real_game_capture.png"
    cv2.imwrite(str(out_path), frame)
    assert out_path.exists()

    # 6 & 7. Output diagnostics
    print(f"\nCaptured Frame Dimensions: {frame.shape[1]}x{frame.shape[0]}")
    print(f"Target HWND: {engine.target_hwnd} (Process: {engine.target_process_name}, PID: {engine.target_pid})")
    print(f"Assistant HWND: {fake_assistant_hwnd}")
    print(f"Frame Hash: {engine.recursion_detector.last_frame_hash}")
    print(f"Target != Assistant: {engine.target_hwnd != fake_assistant_hwnd}")
    print(f"Recursive Capture Detected: {engine.recursion_detector.is_recursive_detected}")
    print(f"Saved Verified Capture: {out_path}")
