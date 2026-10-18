from pathlib import Path

import cv2

from app.config import BoardCalibration
from vision.calibration import CalibrationSystem
from vision.wave_detector import WaveDetector


def test_bedlam_is_recognized_from_the_boss_portrait():
    frame = cv2.imread(str(Path(__file__).parent / "fixtures" / "bedlam_game.png"))
    assert frame is not None

    calibration = CalibrationSystem(BoardCalibration())
    result = WaveDetector().detect_wave(calibration.wave_roi.crop(frame))

    assert result.boss_name == "Бедлам"
    assert result.status == "OK"
