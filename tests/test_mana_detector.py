"""
Tests for ManaDetector and DatasetManager.
"""

from pathlib import Path
import cv2
import numpy as np
import pytest

from game.game_state import GameState
from vision.dataset_manager import DatasetManager
from vision.mana_detector import ManaDetector


def test_mana_detector_synthetic_digits():
    detector = ManaDetector()
    # Create an image with digits "4500"
    img = np.zeros((30, 80, 3), dtype=np.uint8)
    cv2.putText(img, "4500", (5, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

    mana, conf = detector.detect_mana(img)
    assert conf >= 0.50
    # Should detect 4500
    assert mana == 4500


def test_dataset_manager_capture(tmp_path: Path):
    mgr = DatasetManager(tmp_path)
    state = GameState()
    # Setup cell with bbox
    c = state.board.get_cell(0, 0)
    c.occupied = True
    c.unit_type = "Inquisitor"
    c.rank = 2
    c.bbox = (10, 10, 40, 40)

    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    res = mgr.capture_dataset_snapshot(frame, state)

    assert res["cells_saved"] > 0
    assert (tmp_path / "full_frames").exists()
    assert (tmp_path / "units" / "inquisitor").exists()
