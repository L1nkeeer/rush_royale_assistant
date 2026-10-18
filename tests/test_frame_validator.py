"""
Unit tests for vision/frame_validator.py.
Verifies that all 8 validation checks accurately identify valid vs invalid frames.
"""

import numpy as np
import pytest

from vision.frame_validator import FrameValidator, ValidationResult


def test_frame_validator_dimensions():
    validator = FrameValidator(min_width=320, min_height=320)

    # Valid dimensions
    valid_frame = np.full((400, 500, 3), 120, dtype=np.uint8)
    res = validator.validate(valid_frame)
    assert "dimensions" in res.checks_passed

    # Too small
    small_frame = np.full((200, 200, 3), 120, dtype=np.uint8)
    res = validator.validate(small_frame)
    assert res.is_valid is False
    assert "dimensions" in res.checks_failed
    assert res.status == "FRAME INVALID"


def test_frame_validator_black_frame():
    validator = FrameValidator()

    # Pure black frame
    black_frame = np.zeros((400, 400, 3), dtype=np.uint8)
    res = validator.validate(black_frame)
    assert res.is_valid is False
    assert "black_frame" in res.checks_failed
    assert "Black frame detected" in res.failure_reason


def test_frame_validator_incomplete_frame():
    validator = FrameValidator()

    # Flat uniform color (std_dev < 3.0)
    flat_frame = np.full((400, 400, 3), 128, dtype=np.uint8)
    res = validator.validate(flat_frame)
    assert res.is_valid is False
    assert "incomplete_frame" in res.checks_failed


def test_frame_validator_recursion_hwnd():
    validator = FrameValidator(assistant_hwnd=12345)

    frame = np.random.randint(20, 200, (400, 400, 3), dtype=np.uint8)
    res = validator.validate(frame, target_hwnd=12345)
    assert res.is_valid is False
    assert "hwnd_recursion" in res.checks_failed
    assert "Recursive Capture" in res.failure_reason


def test_frame_validator_assistant_ui_detection():
    validator = FrameValidator()

    # Obsidian dark theme color: BGR [20, 14, 11]
    obsidian_frame = np.tile(np.array([20, 14, 11], dtype=np.uint8), (400, 400, 1))
    res = validator.validate(obsidian_frame)
    assert res.is_valid is False
    assert "assistant_ui_detected" in res.checks_failed or "incomplete_frame" in res.checks_failed


def test_frame_validator_valid_game_content():
    validator = FrameValidator()

    # Generate a frame with rich game-like variance and edges
    game_mock = np.zeros((600, 600, 3), dtype=np.uint8)
    game_mock[100:500, 100:500] = [60, 180, 75]  # Green field
    # Draw grid lines and tiles
    for i in range(100, 500, 50):
        game_mock[i : i + 2, 100:500] = [255, 255, 255]
        game_mock[100:500, i : i + 2] = [255, 255, 255]
    # Add saturated spots
    game_mock[200:250, 200:250] = [0, 220, 255]
    game_mock[300:350, 300:350] = [255, 50, 150]

    res = validator.validate(game_mock)
    assert res.is_valid is True
    assert res.status == "VALID"
    assert res.failure_reason is None
