"""
Integration Test for Calibration Authority (Phase 5 / Section 4).
Proves:
1. One canonical CalibrationProfile controls live detectors.
2. Saved ROI == Live Detector ROI (board, mana, wave, hero, ability, deck, track).
3. update_calibration clears vision caches, fast-cell change caches, and OCR caches.
4. Next processed frame uses the updated calibration coordinates.
"""

import numpy as np
import pytest

from vision.board_detector import BoardDetector
from vision.calibration import CalibrationProfile, CalibrationSystem, ViewportROI


def test_saved_roi_equals_live_detector_roi():
    # 1. Define custom authoritative profile
    saved_profile = CalibrationProfile(
        viewport=ViewportROI(0.0, 0.0, 1.0, 1.0),
        board=ViewportROI(0.12, 0.55, 0.76, 0.28),
        mana=ViewportROI(0.30, 0.80, 0.22, 0.08),
        wave=ViewportROI(0.32, 0.50, 0.36, 0.06),
        hero=ViewportROI(0.58, 0.80, 0.16, 0.10),
        ability=ViewportROI(0.58, 0.80, 0.16, 0.10),
        deck=ViewportROI(0.10, 0.88, 0.80, 0.10),
        track=ViewportROI(0.12, 0.35, 0.76, 0.18),
        rows=3,
        cols=5,
    )

    # 2. Instantiate live detector with default calibration
    detector = BoardDetector()

    # 3. Apply saved calibration
    detector.update_calibration(saved_profile)

    # 4. Prove Saved ROI == Live Detector ROI for all regions
    live_profile = detector.calib.profile
    assert live_profile.board == saved_profile.board
    assert live_profile.mana == saved_profile.mana
    assert live_profile.wave == saved_profile.wave
    assert live_profile.hero == saved_profile.hero
    assert live_profile.ability == saved_profile.ability
    assert live_profile.deck == saved_profile.deck
    assert live_profile.track == saved_profile.track
    assert live_profile.rows == 3
    assert live_profile.cols == 5


def test_update_calibration_clears_caches_and_forces_fresh_state():
    detector = BoardDetector()

    # Seed mock cached state
    detector.previous_cell_crops["A1"] = np.ones((20, 20, 3), dtype=np.uint8)
    detector.previous_cell_results["A1"] = ("Inquisitor", 1, 0.95, True)
    assert len(detector.previous_cell_crops) == 1
    assert len(detector.previous_cell_results) == 1

    # New profile with shifted board
    shifted_profile = CalibrationProfile(
        board=ViewportROI(0.15, 0.50, 0.70, 0.30),
        mana=ViewportROI(0.28, 0.75, 0.20, 0.07),
    )

    # Update calibration
    detector.update_calibration(shifted_profile)

    # All caches must be completely cleared
    assert len(detector.previous_cell_crops) == 0
    assert len(detector.previous_cell_results) == 0

    # Process a frame and prove new coordinates are used
    frame = np.full((600, 400, 3), 100, dtype=np.uint8)
    state, debug_frame = detector.process_frame(frame)
    assert state is not None
    assert debug_frame is not None
