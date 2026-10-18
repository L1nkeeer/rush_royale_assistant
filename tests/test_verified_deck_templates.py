from pathlib import Path

import cv2

from app.config import AssistantConfig
from vision.board_detector import BoardDetector


def test_verified_templates_recognize_the_current_deck_scale():
    """Manual labels from a live frame must be usable by the runtime detector."""
    frame = cv2.imread(str(Path(__file__).parent / "fixtures" / "bedlam_game.png"))
    assert frame is not None

    config = AssistantConfig.load()
    detector = BoardDetector(config.calibration, deck_units=config.deck_units)
    state, _ = detector.process_frame(frame)

    assert [cell.unit_type for cell in state.board.cells] == [
        "Priestess", "ColdMage", "ColdMage", "Witch", "Shaman",
        "Priestess", "ColdMage", "Priestess", "ColdMage", "Witch",
        "ColdMage", "Shaman", "Clock", "ColdMage", "EMPTY",
    ]
