"""
Advanced Mana Detector Tests (Phase 14 / Section 6).
Verifies:
1. Multi-digit values: 500, 4500, 7909, 7930 accurately recognized.
2. Sudden unexplained drop (e.g. 416 -> 1) rejected as OCR_INVALID.
3. debug/mana_crop.png and debug/mana_failure.json artifacts created on failure.
4. Structured ManaDetectionResult contains value, confidence, timestamp, roi, source.
"""

import json
from pathlib import Path
import time
import cv2
import numpy as np
import pytest

from vision.mana_detector import ManaDetector, ManaDetectionResult


def _render_mana_image(value: int, font_scale: float = 0.9, thickness: int = 2) -> np.ndarray:
    """Renders synthetic mana flask numeric crop resembling Rush Royale HUD."""
    text = str(value)
    canvas = np.zeros((40, 140, 3), dtype=np.uint8)
    # Bright cyan / white text (V > 200, S < 100)
    cv2.putText(
        canvas,
        text,
        (15, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (245, 245, 245),
        thickness,
        cv2.LINE_AA,
    )
    return canvas


@pytest.mark.parametrize("expected_mana", [500, 4500, 7909, 7930])
def test_mana_multi_digit_recognition(expected_mana, tmp_path):
    detector = ManaDetector(debug_dir=str(tmp_path / "debug"))
    img = _render_mana_image(expected_mana)

    # First reading initializes
    val, conf = detector.detect_mana(img, expected_mana=expected_mana)
    assert val == expected_mana
    assert conf >= 0.50

    # Structured result
    res = detector.detect_mana_result(img, expected_mana=expected_mana)
    assert isinstance(res, ManaDetectionResult)
    assert res.value == expected_mana
    assert res.status == "OK"
    assert res.source == "CANONICAL_MANA_DETECTOR"


def test_mana_unexplained_drop_rejected(tmp_path):
    detector = ManaDetector(debug_dir=str(tmp_path / "debug"))

    # Establish high confirmed mana: 416
    img_416 = _render_mana_image(416)
    val1, _ = detector.detect_mana(img_416)
    assert val1 == 416
    assert detector.last_confirmed_mana == 416

    # Sudden glitch drop to 1
    img_1 = _render_mana_image(1)
    val2, conf2 = detector.detect_mana(img_1)

    # Must be rejected as OCR_INVALID (returns None, not 1)
    assert val2 is None
    assert detector.last_diagnostic.status == "OCR_INVALID"
    assert detector.ocr_failures_count >= 1

    # Failure artifact must be generated
    fail_file = Path(tmp_path / "debug" / "mana_failure.json")
    assert fail_file.exists()

    with open(fail_file, "r", encoding="utf-8") as f:
        data = json.load(f)
        assert data["previous_value"] == 416
        assert data["reason_for_rejection"] == "UNEXPLAINED_MANA_DROP"
        assert "ROI" in data
        assert "backend" in data


def test_mana_repeated_low_reading_after_spend_is_accepted(tmp_path):
    """Spending all mana (>200 -> 2) must not blind the detector forever.

    The first low frame is still rejected as a possible OCR glitch; the second
    consecutive agreeing reading is a real state and is confirmed.
    """
    detector = ManaDetector(debug_dir=str(tmp_path / "debug"))

    assert detector.detect_mana(_render_mana_image(416))[0] == 416
    assert detector.detect_mana(_render_mana_image(2))[0] is None
    assert detector.last_diagnostic.status == "OCR_INVALID"

    # The OCR interval cache reuses the rejected result for a stable crop, so
    # let one 5 FPS tick elapse before the confirming read.
    time.sleep(0.25)
    value, confidence = detector.detect_mana(_render_mana_image(2))
    assert value == 2
    assert confidence >= 0.50
    assert detector.last_confirmed_mana == 2
    assert detector.last_diagnostic.status == "OK"


def test_mana_failure_artifact_on_noise(tmp_path):
    detector = ManaDetector(debug_dir=str(tmp_path / "debug"))
    noise = np.random.randint(0, 50, (30, 80, 3), dtype=np.uint8)

    val, conf = detector.detect_mana(noise)
    assert val is None

    fail_file = Path(tmp_path / "debug" / "mana_failure.json")
    assert fail_file.exists()

    with open(fail_file, "r", encoding="utf-8") as f:
        data = json.load(f)
        assert data["reason_for_rejection"] in ("NO_DIGITS_FOUND", "WEAK_DIGIT_MATCH")
        assert data["confidence"] == 0.0


def test_mana_detector_reads_scaled_real_game_capture():
    """The same HUD must work when PrintWindow returns a smaller viewport."""
    fixture = Path(r"C:\Users\bykir\AppData\Local\Temp\codex-clipboard-6393fdab-089f-40ec-b601-59960f23a04f.png")
    if not fixture.exists():
        pytest.skip("User-provided gameplay fixture is not available")

    from app.config import AssistantConfig
    from vision.calibration import CalibrationSystem

    frame = cv2.imread(str(fixture))
    detector = ManaDetector(debug_dir="debug/test_mana_scaled")
    mana = CalibrationSystem(AssistantConfig.load().calibration).mana_roi.crop(frame)

    value, confidence = detector.detect_mana(mana)

    assert value == 9484
    assert confidence >= 0.45
