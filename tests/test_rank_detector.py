"""
Unit tests for RankDetector and RankVoter.
Validates zero false data rule (no fake rank 1 fallback) and temporal majority voting.
"""

import numpy as np
import pytest

from vision.rank_detector import (
    NORM_WIDTH,
    STRIP_X0,
    STRIP_X1,
    STRIP_Y0,
    STRIP_Y1,
    RankDetector,
    RankVoter,
)


def test_empty_or_unoccupied_cell_returns_zero_rank():
    detector = RankDetector(confidence_threshold=0.70)

    # Empty array or None
    assert detector.detect_rank(np.zeros((0, 0, 3), dtype=np.uint8), True) == (0, 1.0)
    assert detector.detect_rank(None, True) == (0, 1.0)

    # Unoccupied cell crop
    crop = np.full((100, 100, 3), 128, dtype=np.uint8)
    assert detector.detect_rank(crop, is_occupied=False) == (0, 1.0)


def test_no_pips_returns_zero_and_zero_confidence():
    """
    CRITICAL: Never return (1, 0.70) when no pips are detected.
    Must return (0, 0.0) as unknown.
    """
    detector = RankDetector(confidence_threshold=0.70)
    # Uniform dark/textured cell without pips
    crop = np.zeros((120, 120, 3), dtype=np.uint8)
    rank, conf = detector.detect_rank(crop, is_occupied=True)
    assert rank == 0
    assert conf == 0.0

    # Noise texture
    np.random.seed(42)
    noisy_crop = np.random.randint(50, 100, (120, 120, 3), dtype=np.uint8)
    rank, conf = detector.detect_rank(noisy_crop, is_occupied=True)
    assert rank == 0
    assert conf == 0.0


def test_rank_voter_filtering_and_majority():
    voter = RankVoter(window=3, min_votes=2, threshold=0.70)

    # Low confidence should not be counted
    stable, conf = voter.update("A1", rank=3, conf=0.50)
    assert stable == 0

    # First vote for rank 2 (not yet majority >= 2)
    stable, conf = voter.update("A1", rank=2, conf=0.85)
    assert stable == 0

    # Second vote for rank 2 -> now stable rank 2!
    stable, conf = voter.update("A1", rank=2, conf=0.85)
    assert stable == 2
    assert conf == 0.90

    # One spurious frame of rank 4 (e.g. particles)
    stable, conf = voter.update("A1", rank=4, conf=0.85)
    assert stable == 2  # still stable rank 2!

    # Clear voter for cell A1
    voter.clear("A1")
    stable, _ = voter.update("A1", rank=0, conf=0.0)
    assert stable == 0


def test_detect_rank_debug_returns_annotated_image():
    detector = RankDetector()
    crop = np.full((120, 120, 3), 60, dtype=np.uint8)
    rank, conf, debug_img = detector.detect_rank_debug(crop)

    assert isinstance(debug_img, np.ndarray)
    assert debug_img.ndim == 3
    assert debug_img.shape[0] > 0 and debug_img.shape[1] > 0
    assert rank == 0
