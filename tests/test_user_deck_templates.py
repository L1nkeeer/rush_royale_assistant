from pathlib import Path

import cv2

from vision.mana_detector import ManaDetector
from vision.unit_detector import UnitDetector
from vision.board_detector import BoardDetector
from app.config import BoardCalibration


DECK = ("witch", "shaman", "clock", "coldmage", "priestess")


def test_user_deck_crops_are_loaded_and_classified():
    """The supplied card crops must remain usable as real training examples."""
    detector = UnitDetector(confidence_threshold=0.70, deck_units=list(DECK))
    checked = 0
    correct = 0
    for slug in DECK:
        for path in sorted((Path("dataset/units") / slug).glob("template_user_*.png")):
            image = cv2.imread(str(path))
            assert image is not None, path
            result = detector.detect_cell(image, cell_name=f"{slug}_{path.name}")
            checked += 1
            if result.unit.lower() == slug:
                correct += 1
    # The user can curate this folder between runs.  Keep the regression
    # meaningful without requiring a stale fixed number of source crops.
    assert checked >= 5
    assert correct >= checked - 1


def test_user_mana_crop_reads_exact_value():
    image = cv2.imread(str(Path("tests/fixtures/mana_27757.png")))
    assert image is not None
    value, confidence = ManaDetector(max_ocr_fps=100).detect_mana(image)
    assert value == 27757
    assert confidence >= 0.60


def test_real_deck_frame_keeps_shaman_and_witch_distinct():
    """A clean gameplay frame is the regression guard for the reported mix-up."""
    image = cv2.imread(str(Path("tests/fixtures/real_deck_game.png")))
    assert image is not None
    detector = BoardDetector(
        calibration=BoardCalibration(),
        deck_units=list(DECK),
    )
    state, _ = detector.process_frame(image)
    expected = [
        "Shaman", "Shaman", "Shaman", "Priestess", "Clock",
        "Witch", "Witch", "Priestess", "Priestess", "Shaman",
        "Witch", "ColdMage", "Shaman", "ColdMage", "Clock",
    ]
    assert [cell.unit_type for cell in state.board.cells] == expected
    assert state.mana == 15580
    assert state.hero == "Gadget"
