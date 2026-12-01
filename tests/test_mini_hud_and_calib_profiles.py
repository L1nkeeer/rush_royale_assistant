"""Tests for MiniHudWidget and resolution/aspect calibration profiles."""

from __future__ import annotations

import json
import time

import numpy as np
import pytest

from app.config import (
    AssistantConfig,
    BoardCalibration,
    calibration_profile_key,
    find_matching_calibration_profile,
)
from app.telegram_bot import TelegramBotService
from ui.mini_hud_widget import MiniHudWidget


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_calibration_profile_roundtrip_and_aspect_matching(tmp_path):
    calib = BoardCalibration(board_top_left_x=0.22, board_top_left_y=0.61)
    d = calib.to_dict()
    assert isinstance(d["mana_roi"], list)
    restored = BoardCalibration.from_dict(d)
    assert restored.board_top_left_x == pytest.approx(0.22)
    assert restored.board_top_left_y == pytest.approx(0.61)

    assert calibration_profile_key(1280, 720) == "1280x720"
    assert calibration_profile_key(0, 720) == ""

    profiles = {
        "1280x720": calib.to_dict(),
        "600x1000": BoardCalibration(board_top_left_x=0.19).to_dict(),
    }

    # Exact hit
    k, p = find_matching_calibration_profile(profiles, 1280, 720)
    assert k == "1280x720"
    assert p is profiles["1280x720"]

    # Close aspect-ratio hit (1920x1080 matches 16:9 1280x720)
    k2, p2 = find_matching_calibration_profile(profiles, 1920, 1080)
    assert k2 == "1280x720"
    assert p2 is profiles["1280x720"]

    # Out of tolerance miss (1000x1000 square)
    k3, p3 = find_matching_calibration_profile(profiles, 1000, 1000)
    assert k3 is None
    assert p3 is None

    # AssistantConfig save/load roundtrip with new fields
    cfg_path = tmp_path / "config.json"
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        telegram_alerts_enabled=False,
        mini_hud_enabled=True,
        mini_hud_x=150,
        mini_hud_y=90,
        calibration_profiles=profiles,
    )
    cfg.save(cfg_path)
    loaded = AssistantConfig.load(cfg_path)
    assert loaded.telegram_alerts_enabled is False
    assert loaded.mini_hud_enabled is True
    assert loaded.mini_hud_x == 150
    assert loaded.mini_hud_y == 90
    assert "1280x720" in loaded.calibration_profiles
    assert loaded.calibration_profiles["600x1000"]["board_top_left_x"] == pytest.approx(0.19)


def test_mini_hud_widget_display_and_signals(qapp):
    hud = MiniHudWidget()
    hud.update_hud("7/15", 82.0, "3.4M/s", "MERGE A1->B1", True, "Гл.6")
    assert "7/15" in hud.lbl_wave.text()
    assert "82%" in hud.lbl_danger.text()
    assert "3.4M/s" in hud.lbl_dps.text()
    assert "MERGE A1->B1" in hud.lbl_rec.text()
    assert "ФАРМ: ВКЛ" in hud.btn_farm.text()

    toggled: list[bool] = []
    shown: list[bool] = []
    closed: list[bool] = []
    hud.toggle_farm_requested.connect(lambda: toggled.append(True))
    hud.show_main_requested.connect(lambda: shown.append(True))
    hud.closed_by_user.connect(lambda: closed.append(True))

    hud.btn_farm.click()
    hud.btn_main.click()
    hud.show()
    hud.btn_close.click()

    assert toggled == [True]
    assert shown == [True]
    assert closed == [True]
    assert hud.isVisible() is False


def test_mainwindow_mini_hud_and_calibration_autoswitch(qapp, tmp_path, monkeypatch):
    from ui.main_window import MainWindow

    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        board_source="CV",
        calibration_profiles={
            "800x600": BoardCalibration(board_top_left_x=0.25, board_top_left_y=0.60).to_dict(),
            "540x960": BoardCalibration(board_top_left_x=0.17, board_top_left_y=0.58).to_dict(),
        },
    )
    cfg.save_on_close = False
    monkeypatch.setattr(TelegramBotService, "start", lambda self: setattr(self, "_running", True))

    win = MainWindow(cfg)
    try:
        assert hasattr(win, "btn_mini_hud")
        assert hasattr(win, "mini_hud")

        win.btn_mini_hud.setChecked(True)
        qapp.processEvents()
        assert win.config.mini_hud_enabled is True
        assert win.mini_hud.isVisible() is True

        win.mini_hud.btn_close.click()
        qapp.processEvents()
        assert win.config.mini_hud_enabled is False
        assert win.btn_mini_hud.isChecked() is False

        # Auto-switch calibration profile when frame dimensions change
        win.latest_raw_frame = np.zeros((600, 800, 3), dtype=np.uint8)
        win._maybe_autoswitch_calibration_profile()
        assert win.config.calibration.board_top_left_x == pytest.approx(0.25)
        assert win._active_calib_profile_key == "800x600"

        win.latest_raw_frame = np.zeros((960, 540, 3), dtype=np.uint8)
        win._maybe_autoswitch_calibration_profile()
        assert win.config.calibration.board_top_left_x == pytest.approx(0.17)
        assert win._active_calib_profile_key == "540x960"

        # CalibrationDialog applies saved profile into spinboxes cleanly
        from ui.calibration_dialog import CalibrationDialog

        cdlg = CalibrationDialog(win.config, current_frame=win.latest_raw_frame, parent=win)
        assert cdlg.combo_calib_profiles.count() == 2
        idx_800 = cdlg.combo_calib_profiles.findData("800x600")
        assert idx_800 >= 0
        cdlg.combo_calib_profiles.setCurrentIndex(idx_800)
        cdlg._on_apply_profile_clicked()
        assert cdlg.spin_bx.value() == pytest.approx(0.25)
        cdlg.close()
    finally:
        win._closing = True
        win.close()
        qapp.processEvents()
