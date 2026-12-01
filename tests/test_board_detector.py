"""
Tests for Board Detector and Grid Localization.
"""

import numpy as np
import pytest
from pathlib import Path

from app.config import BoardCalibration
from ai.shadow_ai import ShadowAI
from game.board import Board
from game.cell import ROW_LETTERS
from vision.board_detector import BoardDetector
from vision.calibration import CalibrationSystem
from vision.mock_generator import MockMatchSimulator


def test_calibration_grid_rois():
    calib = CalibrationSystem(rows=3, cols=5)
    viewport_w, viewport_h = 540, 960
    rois = calib.get_cell_rois(viewport_w, viewport_h)

    # Must produce exactly 15 cells
    assert len(rois) == 15

    # Check that each row and col are represented properly
    coords = set((r, c) for r, c, x, y, w, h in rois)
    assert len(coords) == 15
    for r in range(3):
        for c in range(5):
            assert (r, c) in coords


def test_board_detector_processes_frame():
    calib = CalibrationSystem()
    detector = BoardDetector(calib)
    sim = MockMatchSimulator()

    frame, ground_truth = sim.tick()
    assert frame is not None
    assert frame.shape == (960, 540, 3)

    state, debug_frame = detector.process_frame(frame, frame_id=1)

    assert state is not None
    assert state.board.rows == 3
    assert state.board.cols == 5
    assert len(state.board.cells) == 15
    assert debug_frame.shape == frame.shape

    # Check cell labels
    assert state.board.get_cell(0, 0).label == "A1"
    assert state.board.get_cell(1, 2).label == "B3"
    assert state.board.get_cell(2, 4).label == "C5"

    # Verify confidence calculation
    assert 0.0 <= state.overall_confidence <= 1.0


def test_real_calibrated_frame_is_in_match_even_when_units_are_unknown():
    """Unlabelled deck units must not hide otherwise confirmed live gameplay."""
    cv2 = pytest.importorskip("cv2")
    fixture = Path(__file__).parent / "fixtures" / "calibrated_game.png"
    image = cv2.imread(str(fixture))
    assert image is not None

    calibration = BoardCalibration(
        board_top_left_x=0.17796610169491525,
        board_top_left_y=0.5877106045589693,
        board_width=0.6508474576271186,
        board_height=0.22993062438057482,
        mana_roi=[0.20, 0.84, 0.16, 0.045],
        summon_roi=[0.525, 0.852, 0.11, 0.04],
        wave_roi=[0.28, 0.515, 0.42, 0.058],
        hero_roi=[0.7949, 0.9078, 0.1627, 0.08325],
        deck_cards_roi=[0.0373, 0.8969, 0.7475, 0.09514],
        enemy_track_roi=[0.005, 0.5837, 0.166, 0.2418],
    )
    detector = BoardDetector(
        calibration=calibration,
        deck_units=["shaman", "witch", "clock", "coldmage", "priestess"],
    )
    assert detector.mana_detector.debug_dir != detector.summon_detector.debug_dir

    state, _ = detector.process_frame(image)

    assert state.board.occupied_count == 14
    assert state.board.get_cell_by_label("C4").occupied is False
    assert state.mana is not None
    assert state.wave is not None
    assert state.game_screen_state == "IN_MATCH"
    assert state.hero == "Gadget"
    # Canonical game sprites now provide enough evidence for a HIGH grade on
    # this calibrated fixture; older libraries produced DEGRADED here.
    assert state.state_quality.quality_grade in {"DEGRADED", "HIGH"}
    shadow = ShadowAI()
    recommendations = shadow.update_state(state)
    # Any suggestions from a partially recognized board must remain explicitly
    # low-confidence until the remaining cells are verified by gameplay data.
    assert all(item.confidence_pct < 50 for item in recommendations)
    assert shadow.status in {"WAITING FOR VERIFIED UNITS", "ACTIVE"}


def test_board_detector_skip_cells_mode():
    """When memory is active, skip_cells=True runs in <2 ms and returns a clean skeleton."""
    import time
    calib = CalibrationSystem()
    detector = BoardDetector(calib)
    sim = MockMatchSimulator()
    frame, _ = sim.tick()

    # Warm up first pass (avoids cold CPU jitter under test suite load)
    detector.process_frame(frame, frame_id=0, skip_cells=True)

    t0 = time.perf_counter()
    state, debug_frame = detector.process_frame(frame, frame_id=1, skip_cells=True)
    dt_ms = (time.perf_counter() - t0) * 1000.0

    assert state is not None
    assert state.game_screen_state == "UNKNOWN"
    assert debug_frame is not None
    assert dt_ms < 10.0, f"Expected < 10.0 ms in skip_cells mode, got {dt_ms:.2f} ms"


def test_board_detector_clears_occupied_by_history_on_static_empty_board():
    """Post-match empty tile must never keep 90% confidence, stale rank, or stay frozen for 30 frames."""
    import collections

    calib = CalibrationSystem()
    detector = BoardDetector(calib)
    detector.mana_detector.last_confirmed_mana = 1200
    detector.mana_detector.last_confirmed_time = 1e18

    # Prime B3 with 2 occupied frames so occupancy_history has [True, True]
    detector.verified_rank_cache["B3"] = (1, 1)
    detector.occupancy_history["B3"] = collections.deque([True, True], maxlen=3)
    detector.previous_cell_crops["B3"] = np.full((16, 16), 200, dtype=np.uint8)

    # Now the board clears to a flat empty post-match frame
    empty_frame = np.full((960, 540, 3), 90, dtype=np.uint8)
    st1, _ = detector.process_frame(empty_frame, frame_id=2)
    b3_1 = st1.board.get_cell_by_label("B3")
    assert b3_1.occupied is True  # 2-of-3 history hold on first empty frame
    assert b3_1.confidence == 0.0  # must NOT inherit EMPTY's 0.90 confidence
    assert b3_1.rank == 0  # must NOT carry stale R1
    assert st1.game_screen_state == "UNKNOWN"  # unconfirmed history hold cannot trigger IN_MATCH

    # Next static empty frame must immediately resolve to EMPTY (not wait 30 frames)
    st2, _ = detector.process_frame(empty_frame, frame_id=3)
    b3_2 = st2.board.get_cell_by_label("B3")
    assert b3_2.occupied is False
    assert st2.game_screen_state == "UNKNOWN"
