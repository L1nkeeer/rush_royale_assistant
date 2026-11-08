"""Image pawn recognition is removed: pawn identity comes from memory.

These tests pin the new contract for ``UnitDetector.detect_cell``:
- constructing a detector does not load the reference library;
- detecting a cell never loads the library or the ONNX classifier;
- an occupied crop comes back UNKNOWN, never a guessed unit;
- occupancy still works: a flat empty tile is reported EMPTY.
"""

from __future__ import annotations

import numpy as np

from vision.unit_detector import UnitDetector


def _crop(seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, size=(64, 64, 3), dtype=np.uint8)


def _project(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    real = tmp_path / "real_samples"
    real.mkdir()
    return assets, real


def test_detect_cell_never_loads_the_recognition_library(tmp_path):
    assets, real = _project(tmp_path)
    detector = UnitDetector(assets_dir=str(assets), real_samples_dir=str(real))

    assert detector.is_loaded is False, "constructing a detector must not read 2177 crops"
    assert detector.reference_cache == {}

    result = detector.detect_cell(_crop())

    assert detector.is_loaded is False
    assert detector.reference_cache == {}
    assert result.unit == "UNKNOWN"
    assert result.confidence < 0.70


def test_occupied_crop_is_not_recognised_from_the_image(tmp_path):
    assets, real = _project(tmp_path)
    detector = UnitDetector(assets_dir=str(assets), real_samples_dir=str(real))

    result = detector.detect_cell(_crop(1), cell_name="B2")

    assert result.unit == "UNKNOWN"
    assert result.top_5 == []


def test_flat_crop_is_still_reported_empty(tmp_path):
    assets, real = _project(tmp_path)
    detector = UnitDetector(assets_dir=str(assets), real_samples_dir=str(real))

    flat = np.full((64, 64, 3), 120, dtype=np.uint8)
    result = detector.detect_cell(flat, cell_name="A1")

    assert result.unit == "EMPTY"
