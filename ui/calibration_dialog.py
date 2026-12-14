"""
Interactive Board & Viewport Calibration Dialog.
Implements:
1. Balanced 58% Left Preview / 42% Right Controls layout with zero wasted space.
2. Aspect-ratio preserved, smoothly scaled, centered preview that automatically resizes.
3. Thin white/gray/silver ROI outlines with 3x5 board grid and small A1–C5 labels.
4. Grouped ROI control sections (Board, Mana, Wave, Hero, Deck) with live geometry status pills.
5. CALIBRATION STATUS summary section with save disabled on any invalid ROI.
6. Non-destructive Auto-Detect proposing values via [APPLY SUGGESTION] and [KEEP CURRENT].
7. Comprehensive exception safety wrapping every action: failure displays CALIBRATION ERROR [RETRY]/[CLOSE] without terminating main app.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QPixmap, QResizeEvent
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import (
    AssistantConfig,
    BoardCalibration,
    calibration_profile_key,
)
from ui.qt_image import bgr_to_qimage
from ui.theme import install_dark_titlebar
from vision.calibration import CalibrationSystem, ViewportROI

logger = logging.getLogger("CalibrationDialog")


class CalibrationDialogManager:
    """Singleton Manager guaranteeing exactly one CalibrationDialog instance exists."""
    _instance: Optional[CalibrationDialog] = None

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.isVisible()

    @classmethod
    def open_calibration(
        cls,
        config: AssistantConfig,
        current_frame: Optional[np.ndarray] = None,
        parent: Optional[QWidget] = None,
        live_frame_provider: Optional[Any] = None,
        on_saved: Optional[Any] = None,
    ) -> Optional[CalibrationDialog]:
        try:
            # 1. OPEN / LOAD CURRENT FRAME
            if current_frame is None and live_frame_provider is not None:
                try:
                    current_frame = live_frame_provider()
                except Exception as frame_err:
                    logger.warning(f"Frame provider error: {frame_err}")
                    current_frame = None

            if cls._instance is not None and cls._instance.isVisible():
                cls._instance.raise_()
                cls._instance.activateWindow()
                if current_frame is not None:
                    cls._instance.set_frame(current_frame)
                return cls._instance

            # 2. INITIALIZE
            dialog = CalibrationDialog(config, current_frame=current_frame, parent=parent)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            if on_saved is not None:
                dialog.calib_saved.connect(on_saved)
            cls._instance = dialog
            dialog.finished.connect(cls._on_dialog_finished)
            dialog.show()
            return dialog
        except Exception as e:
            logger.exception(f"Critical error initializing calibration dialog: {e}")
            if parent is not None:
                msg_box = QMessageBox(parent)
                install_dark_titlebar(msg_box)
                msg_box.setIcon(QMessageBox.Icon.Critical)
                msg_box.setWindowTitle("CALIBRATION ERROR")
                msg_box.setText("CALIBRATION ERROR")
                msg_box.setInformativeText(f"Component: Initialization\nError: {e}\n\nThe main application will remain running.")
                btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
                msg_box.addButton("CLOSE", QMessageBox.ButtonRole.RejectRole)
                msg_box.exec()
                if msg_box.clickedButton() == btn_retry:
                    return cls.open_calibration(
                        config=config,
                        current_frame=current_frame,
                        parent=parent,
                        live_frame_provider=live_frame_provider,
                        on_saved=on_saved,
                    )
            return None

    @classmethod
    def open_or_focus(
        cls,
        config: AssistantConfig,
        current_frame: Optional[np.ndarray] = None,
        parent: Optional[QWidget] = None,
        live_frame_provider: Optional[Any] = None,
        on_saved: Optional[Any] = None,
    ) -> Optional[CalibrationDialog]:
        return cls.open_calibration(
            config=config,
            current_frame=current_frame,
            parent=parent,
            live_frame_provider=live_frame_provider,
            on_saved=on_saved,
        )

    @classmethod
    def _on_dialog_finished(cls, result: int) -> None:
        cls._instance = None


class CalibrationDialog(QDialog):
    calib_saved = pyqtSignal(object)
    frame_captured = pyqtSignal(object, str)

    def __init__(
        self,
        config: AssistantConfig,
        current_frame: Optional[np.ndarray] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.calib_saved_flag: bool = False
        self.lifecycle_state: str = "INITIALIZED"
        self.config = config
        self.calib_system = CalibrationSystem(config.calibration)
        self.current_frame: Optional[np.ndarray] = current_frame.copy() if current_frame is not None else None
        self._refresh_thread: Optional[threading.Thread] = None
        self._closed: bool = False
        self.frame_captured.connect(self._on_frame_captured)

        self.setWindowTitle("Rush Royale - Visual Calibration Tool")
        self.setMinimumSize(980, 640)
        self.resize(1160, 740)

        # Allow maximize, minimize, resize
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self._init_ui()

        if self.current_frame is not None and self.current_frame.size > 0:
            self.lifecycle_state = "FRAME_LOADED"
            self._update_preview()
        else:
            self.lifecycle_state = "AWAITING_FRAME"
            self.lbl_preview.setText("CALIBRATION PREVIEW\nAwaiting live game frame (WinRR.exe)...\n\nClick [REFRESH FRAME] to capture from stream.")

        self._run_full_validation()

    def set_frame(self, frame: np.ndarray) -> None:
        """Updates frame safely from live stream."""
        try:
            if frame is not None and frame.size > 0:
                self.current_frame = frame.copy()
                self.lifecycle_state = "FRAME_LOADED"
                self._update_preview()
                self._run_full_validation()
        except Exception as e:
            self._handle_safe_exception("load frame", e)

    def _init_ui(self) -> None:
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(4)

        # ----------------------------------------------------
        # LEFT: Large Preview Area (~58% Width)
        # ----------------------------------------------------
        left_box = QFrame()
        left_box.setStyleSheet(
            "background-color: #0C1621; border: 1px solid #1E3448; border-radius: 12px;"
        )
        left_layout = QVBoxLayout(left_box)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)

        header_row = QHBoxLayout()
        lbl_preview_title = QLabel("CALIBRATION PREVIEW")
        lbl_preview_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #F1F3F5; letter-spacing: 0.5px;")
        header_row.addWidget(lbl_preview_title)

        header_row.addStretch()

        self.lbl_viewport_info = QLabel("Viewport: Auto-detecting...")
        self.lbl_viewport_info.setStyleSheet("font-size: 10px; font-weight: 700; color: #8EA3B6;")
        header_row.addWidget(self.lbl_viewport_info)
        left_layout.addLayout(header_row)

        self.lbl_preview = QLabel("Loading frame...")
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setStyleSheet(
            "background: qradialgradient(cx: 0.70, cy: 0.18, radius: 1.15, stop: 0 #122033, stop: 0.55 #0A121C, stop: 1 #070B11); border: 1px solid #2E5A78; border-radius: 12px;"
        )
        self.lbl_preview.setMinimumSize(480, 480)
        left_layout.addWidget(self.lbl_preview, stretch=1)

        # Bottom Preview Toolbar
        tb_layout = QHBoxLayout()
        tb_layout.setSpacing(6)

        btn_refresh = QPushButton("REFRESH FRAME FROM STREAM")
        btn_refresh.setStyleSheet(
            "background-color: #0E1B26; border: 1px solid #2E5A78; color: #F1F3F5; font-weight: 700; padding: 6px 12px;"
        )
        btn_refresh.clicked.connect(self._on_refresh_clicked)
        self.btn_refresh = btn_refresh
        tb_layout.addWidget(btn_refresh)

        btn_auto_detect = QPushButton("AUTO-DETECT VIEWPORT")
        btn_auto_detect.setStyleSheet(
            "background-color: #1E3448; border: 1px solid #2E5A78; color: #F1F3F5; font-weight: 700; padding: 6px 12px;"
        )
        btn_auto_detect.clicked.connect(self._auto_detect_viewport)
        tb_layout.addWidget(btn_auto_detect)

        left_layout.addLayout(tb_layout)
        self.splitter.addWidget(left_box)

        # ----------------------------------------------------
        # RIGHT: Structured Controls & Validation (~42% Width)
        # ----------------------------------------------------
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setStyleSheet("background-color: #081018; border: none;")

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(4, 4, 4, 4)
        right_layout.setSpacing(6)

        calib = self.config.calibration

        # 0. RESOLUTION PROFILES Group
        prof_frame = QFrame()
        prof_frame.setStyleSheet("background-color: #0C1621; border: 1px solid #1E3448; border-radius: 12px;")
        prof_layout = QVBoxLayout(prof_frame)
        prof_layout.setContentsMargins(6, 6, 6, 6)
        prof_layout.setSpacing(4)
        lbl_prof = QLabel("RESOLUTION PROFILES")
        lbl_prof.setStyleSheet("font-size: 10px; font-weight: 800; color: #F1F3F5; letter-spacing: 0.5px;")
        prof_layout.addWidget(lbl_prof)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(6)
        self.combo_calib_profiles = QComboBox()
        self.combo_calib_profiles.setStyleSheet(
            "QComboBox { background-color: #151920; border: 1px solid #303642; border-radius: 5px; color: #F1F3F5; font-size: 11px; padding: 4px 6px; }"
        )
        prof_row.addWidget(self.combo_calib_profiles, 1)
        self.btn_apply_profile = QPushButton("Применить")
        self.btn_apply_profile.clicked.connect(self._on_apply_profile_clicked)
        prof_row.addWidget(self.btn_apply_profile)
        self.btn_delete_profile = QPushButton("Удалить")
        self.btn_delete_profile.clicked.connect(self._on_delete_profile_clicked)
        prof_row.addWidget(self.btn_delete_profile)
        prof_layout.addLayout(prof_row)
        right_layout.addWidget(prof_frame)

        # 1. PLAYER BOARD Group
        self.grp_board, self.lbl_board_status, (self.spin_bx, self.spin_by, self.spin_bw, self.spin_bh) = (
            self._create_roi_group("PLAYER BOARD", calib.board_top_left_x, calib.board_top_left_y, calib.board_width, calib.board_height)
        )
        right_layout.addWidget(self.grp_board)

        # 2. MANA Group
        mx, my, mw, mh = calib.mana_roi
        self.grp_mana, self.lbl_mana_status, (self.spin_mx, self.spin_my, self.spin_mw, self.spin_mh) = (
            self._create_roi_group("MANA", mx, my, mw, mh)
        )
        right_layout.addWidget(self.grp_mana)

        sx, sy, sw, sh = calib.summon_roi
        self.grp_summon, self.lbl_summon_status, (self.spin_sx, self.spin_sy, self.spin_sw, self.spin_sh) = self._create_roi_group("SUMMON COST", sx, sy, sw, sh)
        right_layout.addWidget(self.grp_summon)

        # 3. WAVE Group
        wx, wy, ww, wh = calib.wave_roi
        self.grp_wave, self.lbl_wave_status, (self.spin_wx, self.spin_wy, self.spin_ww, self.spin_wh) = (
            self._create_roi_group("WAVE", wx, wy, ww, wh)
        )
        right_layout.addWidget(self.grp_wave)

        # 4. HERO Group
        hx, hy, hw, hh = calib.hero_roi
        self.grp_hero, self.lbl_hero_status, (self.spin_hx, self.spin_hy, self.spin_hw, self.spin_hh) = (
            self._create_roi_group("HERO", hx, hy, hw, hh)
        )
        right_layout.addWidget(self.grp_hero)

        # 4b. BATTLE SPELL Group.  The hero button has no Button component and
        # the spell is a separate hexagon, so both need their own clickable ROI.
        bsx, bsy, bsw, bsh = calib.battle_spell_roi
        self.grp_spell, self.lbl_spell_status, (self.spin_bsx, self.spin_bsy, self.spin_bsw, self.spin_bsh) = (
            self._create_roi_group("BATTLE SPELL", bsx, bsy, bsw, bsh)
        )
        right_layout.addWidget(self.grp_spell)

        # 5. DECK CARDS Group
        dx, dy, dw, dh = calib.deck_cards_roi
        self.grp_deck, self.lbl_deck_status, (self.spin_dx, self.spin_dy, self.spin_dw, self.spin_dh) = (
            self._create_roi_group("DECK", dx, dy, dw, dh)
        )
        right_layout.addWidget(self.grp_deck)

        # 6. DANGER / enemy track.  This ROI feeds the DANGER tile, but it was
        # not editable anywhere, so a wrong track could never be corrected.
        ex, ey, ew, eh = calib.enemy_track_roi
        self.grp_danger, self.lbl_danger_status, (self.spin_ex, self.spin_ey, self.spin_ew, self.spin_eh) = (
            self._create_roi_group("DANGER (ENEMY TRACK)", ex, ey, ew, eh)
        )
        right_layout.addWidget(self.grp_danger)

        # 6. CALIBRATION STATUS Summary Block
        self.grp_summary = QFrame()
        self.grp_summary.setStyleSheet("background-color: #0C1621; border: 1px solid #1E3448; border-radius: 12px; padding: 6px;")
        sum_layout = QVBoxLayout(self.grp_summary)
        sum_layout.setContentsMargins(6, 6, 6, 6)
        sum_layout.setSpacing(4)

        lbl_sum_title = QLabel("CALIBRATION STATUS")
        lbl_sum_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #F1F3F5;")
        sum_layout.addWidget(lbl_sum_title)

        status_grid = QGridLayout()
        status_grid.setSpacing(4)

        self.lbl_sum_view = self._add_status_indicator(status_grid, 0, 0, "Game View:")
        self.lbl_sum_board = self._add_status_indicator(status_grid, 0, 1, "Board:")
        self.lbl_sum_mana = self._add_status_indicator(status_grid, 1, 0, "Mana:")
        self.lbl_sum_wave = self._add_status_indicator(status_grid, 1, 1, "Wave:")
        self.lbl_sum_hero = self._add_status_indicator(status_grid, 2, 0, "Hero:")
        self.lbl_sum_deck = self._add_status_indicator(status_grid, 2, 1, "Deck:")
        self.lbl_sum_danger = self._add_status_indicator(status_grid, 3, 0, "Danger:")
        self.lbl_sum_spell = self._add_status_indicator(status_grid, 3, 1, "Spell:")

        sum_layout.addLayout(status_grid)
        right_layout.addWidget(self.grp_summary)

        # Bottom Action Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(6)

        self.btn_save = QPushButton("SAVE & APPLY CALIBRATION")
        self.btn_save.setStyleSheet(
            "QPushButton { background-color: #101A26; color: #C9D6E4; font-weight: 800; border: 1px solid #2E5A78; border-radius: 5px; padding: 8px 12px; }"
            "QPushButton:hover { background-color: #C9B57C; }"
            "QPushButton:focus { border: 1px solid #F3E6BF; }"
            "QPushButton:disabled { background-color: #1E3448; color: #66707E; border: 1px solid #303642; }"
        )
        self.btn_save.clicked.connect(self._on_save_clicked)
        btn_box.addWidget(self.btn_save, stretch=2)

        btn_close = QPushButton("CLOSE")
        btn_close.setStyleSheet(
            "background-color: #0E1B26; border: 1px solid #2E5A78; color: #E7EAEE; font-weight: 700; padding: 8px 12px;"
        )
        btn_close.clicked.connect(self.close)
        btn_box.addWidget(btn_close, stretch=1)

        right_layout.addLayout(btn_box)

        right_scroll.setWidget(right_panel)
        self.splitter.addWidget(right_scroll)

        # 58% Left, 42% Right ratio
        self.splitter.setSizes([670, 470])
        main_layout.addWidget(self.splitter)
        self._refresh_profile_combo()

    def _refresh_profile_combo(self, select_key: Optional[str] = None) -> None:
        if not hasattr(self, "combo_calib_profiles"):
            return
        self.combo_calib_profiles.blockSignals(True)
        self.combo_calib_profiles.clear()
        profiles = getattr(self.config, "calibration_profiles", {}) or {}
        if not profiles:
            self.combo_calib_profiles.addItem("Нет сохранённых профилей", "")
            self.btn_apply_profile.setEnabled(False)
            self.btn_delete_profile.setEnabled(False)
        else:
            for k in sorted(profiles.keys()):
                self.combo_calib_profiles.addItem(k, k)
            self.btn_apply_profile.setEnabled(True)
            self.btn_delete_profile.setEnabled(True)
            if select_key:
                idx = self.combo_calib_profiles.findData(select_key)
                if idx >= 0:
                    self.combo_calib_profiles.setCurrentIndex(idx)
        self.combo_calib_profiles.blockSignals(False)

    def _apply_calibration_to_spins(self, calib: BoardCalibration) -> None:
        groups = [
            ((self.spin_bx, self.spin_by, self.spin_bw, self.spin_bh),
             (calib.board_top_left_x, calib.board_top_left_y, calib.board_width, calib.board_height)),
            ((self.spin_mx, self.spin_my, self.spin_mw, self.spin_mh), calib.mana_roi),
            ((self.spin_sx, self.spin_sy, self.spin_sw, self.spin_sh), calib.summon_roi),
            ((self.spin_wx, self.spin_wy, self.spin_ww, self.spin_wh), calib.wave_roi),
            ((self.spin_hx, self.spin_hy, self.spin_hw, self.spin_hh), calib.hero_roi),
            ((self.spin_bsx, self.spin_bsy, self.spin_bsw, self.spin_bsh), calib.battle_spell_roi),
            ((self.spin_dx, self.spin_dy, self.spin_dw, self.spin_dh), calib.deck_cards_roi),
            ((self.spin_ex, self.spin_ey, self.spin_ew, self.spin_eh), calib.enemy_track_roi),
        ]
        for spins, vals in groups:
            for sp, val in zip(spins, vals):
                sp.blockSignals(True)
                sp.setValue(float(val))
                sp.blockSignals(False)
        self._on_param_changed()

    def _on_apply_profile_clicked(self) -> None:
        key = self.combo_calib_profiles.currentData()
        if not key:
            return
        profiles = getattr(self.config, "calibration_profiles", {}) or {}
        raw = profiles.get(key)
        if not isinstance(raw, dict):
            return
        calib = BoardCalibration.from_dict(raw)
        self._apply_calibration_to_spins(calib)

    def _on_delete_profile_clicked(self) -> None:
        key = self.combo_calib_profiles.currentData()
        if not key:
            return
        profiles = getattr(self.config, "calibration_profiles", None)
        if isinstance(profiles, dict) and key in profiles:
            profiles.pop(key, None)
            if getattr(self.config, "save_on_close", True):
                try:
                    self.config.save()
                except Exception:
                    pass
            self._refresh_profile_combo()

    def _create_roi_group(
        self, title: str, x: float, y: float, w: float, h: float
    ) -> Tuple[QFrame, QLabel, Tuple[QDoubleSpinBox, QDoubleSpinBox, QDoubleSpinBox, QDoubleSpinBox]]:
        frame = QFrame()
        frame.setStyleSheet("background-color: #0C1621; border: 1px solid #1E3448; border-radius: 12px;")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        header = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 10px; font-weight: 800; color: #F1F3F5; letter-spacing: 0.5px;")
        header.addWidget(lbl_t)

        header.addStretch()

        lbl_live = QLabel("LIVE")
        lbl_live.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #8EA3B6; background-color: #0E1B26; border: 1px solid #1E3448; border-radius: 8px; padding: 1px 4px;"
        )
        header.addWidget(lbl_live)

        lbl_val = QLabel("РАЗМЕР ОК")
        lbl_val.setStyleSheet(
            "font-size: 10px; font-weight: 800; color: #79B887; background-color: rgba(121, 184, 135, 30); border: 1px solid #79B887; border-radius: 8px; padding: 1px 4px;"
        )
        lbl_val.setToolTip("Проверяются только размеры ROI и границы кадра, не содержимое.")
        header.addWidget(lbl_val)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)

        spin_x = self._create_spin(x)
        spin_y = self._create_spin(y)
        spin_w = self._create_spin(w)
        spin_h = self._create_spin(h)

        self._add_grid_param(grid, 0, 0, "X:", spin_x)
        self._add_grid_param(grid, 0, 1, "Y:", spin_y)
        self._add_grid_param(grid, 1, 0, "Width:", spin_w)
        self._add_grid_param(grid, 1, 1, "Height:", spin_h)

        layout.addLayout(grid)
        return frame, lbl_val, (spin_x, spin_y, spin_w, spin_h)

    def _add_grid_param(self, grid: QGridLayout, row: int, col: int, label: str, widget: QWidget) -> None:
        box = QHBoxLayout()
        box.setSpacing(4)
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #8EA3B6; min-width: 40px;")
        box.addWidget(lbl)
        box.addWidget(widget)
        container = QWidget()
        container.setLayout(box)
        grid.addWidget(container, row, col)

    def _add_status_indicator(self, grid: QGridLayout, row: int, col: int, label: str) -> QLabel:
        box = QHBoxLayout()
        box.setContentsMargins(2, 1, 2, 1)
        lbl_name = QLabel(label)
        lbl_name.setStyleSheet("font-size: 10px; color: #8EA3B6;")
        box.addWidget(lbl_name)

        lbl_state = QLabel("РАЗМЕР ОК")
        lbl_state.setStyleSheet("font-size: 10px; font-weight: 800; color: #79B887;")
        lbl_state.setToolTip("Проверяются только размеры ROI и границы кадра, не содержимое.")
        box.addWidget(lbl_state)
        box.addStretch()

        container = QWidget()
        container.setLayout(box)
        grid.addWidget(container, row, col)
        return lbl_state

    def _create_spin(self, initial_val: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.00, 1.00)
        spin.setSingleStep(0.01)
        spin.setDecimals(3)
        spin.setValue(initial_val)
        spin.setStyleSheet(
            "QDoubleSpinBox { background-color: #151920; border: 1px solid #303642; border-radius: 5px; color: #F1F3F5; font-size: 11px; padding: 4px 6px; }"
            "QDoubleSpinBox:hover { border-color: #2E5A78; }"
            "QDoubleSpinBox:focus { border: 1px solid #71558E; }"
        )
        spin.valueChanged.connect(self._on_param_changed)
        return spin

    def _on_param_changed(self) -> None:
        try:
            self._update_preview()
            self._run_full_validation()
        except Exception as e:
            self._handle_safe_exception("ROI editing", e)

    def _on_refresh_clicked(self) -> None:
        """Pulls a frame without freezing the dialog on a blocking capture call."""
        try:
            parent = self.parent()
            if parent and hasattr(parent, "recorder") and hasattr(parent.recorder, "frame_buffer"):
                frame, _, _ = parent.recorder.frame_buffer.get_latest_preview_frame()
                if frame is not None:
                    self.set_frame(frame)
                    return

            if self._refresh_thread is not None and self._refresh_thread.is_alive():
                return
            capture_engine = getattr(getattr(parent, "recorder", None), "capture", None)
            self.btn_refresh.setEnabled(False)
            self.btn_refresh.setText("ЗАХВАТ КАДРА…")
            self._refresh_thread = threading.Thread(
                target=self._run_refresh_capture,
                args=(capture_engine,),
                name="CalibrationRefresh",
                daemon=True,
            )
            self._refresh_thread.start()
        except Exception as e:
            self._handle_safe_exception("refresh frame", e)

    def _run_refresh_capture(self, capture_engine: Optional[Any] = None) -> None:
        frame = None
        error = ""
        try:
            if capture_engine is not None and not self._closed:
                frame, _ = capture_engine.capture_frame()
        except Exception as exc:
            error = str(exc)
            logger.error("Calibration frame capture failed: %s", exc, exc_info=True)
        if self._closed:
            return
        try:
            self.frame_captured.emit(frame, error)
        except RuntimeError:
            # Dialog C++ object was deleted while capture_frame() was blocking.
            return

    @pyqtSlot(object, str)
    def _on_frame_captured(self, frame, error: str) -> None:
        self._refresh_thread = None
        if self._closed:
            return
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("REFRESH FRAME FROM STREAM")
        if frame is not None and getattr(frame, "size", 0) > 0:
            self.set_frame(frame)
            return
        detail = f"\n\n{error}" if error else ""
        QMessageBox.warning(
            self,
            "No Frame Available",
            "Could not obtain live game frame. Ensure Rush Royale is running." + detail,
        )

    def _auto_detect_viewport(self) -> None:
        """
        Auto-detects viewport non-destructively.
        Proposes suggested values without overwriting manual configs automatically.
        """
        if self.current_frame is None or self.current_frame.size == 0:
            QMessageBox.warning(self, "Auto-Detect Viewport", "No active frame available to auto-detect.")
            return

        try:
            vx, vy, vw, vh = self.calib_system.detect_game_viewport(self.current_frame)
            # This used to offer APPLY / KEEP CURRENT, but detection is
            # recomputed from every frame by _update_preview(): "apply" only
            # rewrote the label with the same numbers and changed nothing.
            # Say what actually happens instead of showing a fake choice.
            msg_box = QMessageBox(self)
            install_dark_titlebar(msg_box)
            msg_box.setIcon(QMessageBox.Icon.Information)
            msg_box.setWindowTitle("Viewport Auto-Detection")
            msg_box.setText("Viewport is detected from each frame automatically.")
            msg_box.setInformativeText(
                f"Frame: {self.current_frame.shape[1]}x{self.current_frame.shape[0]}\n"
                f"Detected viewport:\n"
                f"  X: {vx}\n  Y: {vy}\n  Width: {vw}\n  Height: {vh}\n\n"
                "The preview and the ROI validation already use these values, "
                "so there is nothing to apply or save."
            )
            msg_box.addButton(QMessageBox.StandardButton.Ok)
            msg_box.exec()
            self.lbl_viewport_info.setText(f"Viewport: {vw}x{vh} @ ({vx}, {vy})")
            logger.info(f"Viewport auto-detected: ({vx}, {vy}, {vw}, {vh})")

        except Exception as e:
            self._handle_safe_exception("auto-detect", e)

    def _update_preview(self) -> None:
        """Draws calibrated ROIs with thin white/gray outlines and A1-C5 labels, smoothly scaled."""
        if self.current_frame is None or self.current_frame.size == 0:
            return

        try:
            canvas = self.current_frame.copy()
            vx, vy, vw, vh = self.calib_system.detect_game_viewport(canvas)
            self.lbl_viewport_info.setText(f"Viewport: {vw}x{vh} @ ({vx}, {vy})")

            # 1. Thin Viewport Boundary (Subtle Gray)
            cv2.rectangle(canvas, (vx, vy), (vx + vw, vy + vh), (160, 160, 165), 1)
            cv2.putText(canvas, f"VIEWPORT ({vw}x{vh})", (vx + 6, vy + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 185), 1)

            # 2. Player Board (Thin White/Silver Outline)
            bx = vx + int(self.spin_bx.value() * vw)
            by = vy + int(self.spin_by.value() * vh)
            bw = int(self.spin_bw.value() * vw)
            bh = int(self.spin_bh.value() * vh)

            rows = max(1, min(10, int(getattr(self.config.calibration, "rows", 3) or 3)))
            cols = max(1, min(10, int(getattr(self.config.calibration, "cols", 5) or 5)))
            cv2.rectangle(canvas, (bx, by), (bx + bw, by + bh), (240, 240, 245), 2)
            cv2.putText(canvas, f"BOARD {rows}x{cols}", (bx + 6, by - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (240, 240, 245), 1)

            # Draw Dynamic Grid with Small A1..E5 Labels
            cell_w = max(1, bw // cols)
            cell_h = max(1, bh // rows)
            for r in range(rows):
                row_ch = chr(ord("A") + r) if r < 26 else str(r)
                for c in range(cols):
                    cx = bx + c * cell_w
                    cy = by + r * cell_h
                    # Thin gray cell divider
                    cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + cell_h), (130, 130, 135), 1)
                    # Small cell label (e.g. A1)
                    label_str = f"{row_ch}{c + 1}"
                    cv2.putText(
                        canvas,
                        label_str,
                        (cx + 4, cy + 13),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.32,
                        (220, 220, 225),
                        1,
                    )

            # 3. Mana Flask ROI (Thin White/Gray)
            mx = vx + int(self.spin_mx.value() * vw)
            my = vy + int(self.spin_my.value() * vh)
            mw = int(self.spin_mw.value() * vw)
            mh = int(self.spin_mh.value() * vh)
            cv2.rectangle(canvas, (mx, my), (mx + mw, my + mh), (210, 210, 215), 1)
            cv2.putText(canvas, "MANA", (mx + 4, my - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 215), 1)

            sx = vx + int(self.spin_sx.value()*vw)
            sy = vy + int(self.spin_sy.value()*vh)
            sw, sh = int(self.spin_sw.value()*vw), int(self.spin_sh.value()*vh)
            cv2.rectangle(canvas, (sx,sy), (sx+sw,sy+sh), (210,210,215), 1)
            cv2.putText(canvas, "SUMMON", (sx,sy-4), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (210,210,215), 1)

            # 4. Wave / Boss ROI (Thin White/Gray)
            wx = vx + int(self.spin_wx.value() * vw)
            wy = vy + int(self.spin_wy.value() * vh)
            ww = int(self.spin_ww.value() * vw)
            wh = int(self.spin_wh.value() * vh)
            cv2.rectangle(canvas, (wx, wy), (wx + ww, wy + wh), (210, 210, 215), 1)
            cv2.putText(canvas, "WAVE", (wx + 4, wy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 215), 1)

            # 5. Hero Avatar & Ability ROI (Thin White/Gray)
            hx = vx + int(self.spin_hx.value() * vw)
            hy = vy + int(self.spin_hy.value() * vh)
            hw = int(self.spin_hw.value() * vw)
            hh = int(self.spin_hh.value() * vh)
            cv2.rectangle(canvas, (hx, hy), (hx + hw, hy + hh), (210, 210, 215), 1)
            cv2.putText(canvas, "HERO", (hx + 4, hy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 215), 1)

            # 5b. Battle spell hexagon (Thin White/Gray)
            bx2 = vx + int(self.spin_bsx.value() * vw)
            by2 = vy + int(self.spin_bsy.value() * vh)
            bw2 = int(self.spin_bsw.value() * vw)
            bh2 = int(self.spin_bsh.value() * vh)
            cv2.rectangle(canvas, (bx2, by2), (bx2 + bw2, by2 + bh2), (210, 210, 215), 1)
            cv2.putText(canvas, "SPELL", (bx2 + 4, by2 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (210, 210, 215), 1)

            # 6. Deck Cards ROI (Thin White/Gray)
            dx = vx + int(self.spin_dx.value() * vw)
            dy = vy + int(self.spin_dy.value() * vh)
            dw = int(self.spin_dw.value() * vw)
            dh = int(self.spin_dh.value() * vh)
            cv2.rectangle(canvas, (dx, dy), (dx + dw, dy + dh), (180, 180, 185), 1)
            cv2.putText(canvas, "DECK", (dx + 4, dy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (180, 180, 185), 1)

            # 7. Enemy Track / Danger ROI
            ex = vx + int(self.spin_ex.value() * vw)
            ey = vy + int(self.spin_ey.value() * vh)
            ew = int(self.spin_ew.value() * vw)
            eh = int(self.spin_eh.value() * vh)
            cv2.rectangle(canvas, (ex, ey), (ex + ew, ey + eh), (180, 200, 230), 1)
            cv2.putText(canvas, "DANGER", (ex + 4, ey - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (180, 200, 230), 1)

            # Render smoothly preserving aspect ratio
            qimg = bgr_to_qimage(canvas)
            if qimg is None or qimg.isNull():
                return
            pix = QPixmap.fromImage(qimg)

            target_size = self.lbl_preview.size()
            if target_size.width() > 10 and target_size.height() > 10:
                scaled = pix.scaled(
                    target_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.lbl_preview.setPixmap(scaled)

        except Exception as e:
            self._handle_safe_exception("preview rendering", e)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_preview()

    def _validate_individual_rois(self) -> Dict[str, Tuple[bool, str]]:
        """Validates each ROI independently and returns dict of results."""
        results = {}

        # 1. Board
        bw = self.spin_bw.value()
        bh = self.spin_bh.value()
        bx = self.spin_bx.value()
        by = self.spin_by.value()
        b_valid = True
        b_msg = "OK"
        if bw < 0.20 or bh < 0.10:
            b_valid = False
            b_msg = "Board dimensions too small"
        elif bx + bw > 1.05 or by + bh > 1.05:
            b_valid = False
            b_msg = "Board bounds overflow viewport"
        results["board"] = (b_valid, b_msg)

        # 2. Mana
        mw = self.spin_mw.value()
        mh = self.spin_mh.value()
        mx = self.spin_mx.value()
        my = self.spin_my.value()
        m_valid = mw >= 0.04 and mh >= 0.02 and (mx + mw <= 1.05) and (my + mh <= 1.05)
        results["mana"] = (m_valid, "OK" if m_valid else "Mana ROI invalid")

        sx, sy, sw, sh = self.spin_sx.value(), self.spin_sy.value(), self.spin_sw.value(), self.spin_sh.value()
        s_valid = sw >= 0.04 and sh >= 0.02 and sx+sw <= 1.0 and sy+sh <= 1.0
        results["summon"] = (s_valid, "OK" if s_valid else "Summon ROI invalid")

        # 3. Wave
        ww = self.spin_ww.value()
        wh = self.spin_wh.value()
        wx = self.spin_wx.value()
        wy = self.spin_wy.value()
        w_valid = ww >= 0.04 and wh >= 0.02 and (wx + ww <= 1.05) and (wy + wh <= 1.05)
        results["wave"] = (w_valid, "OK" if w_valid else "Wave ROI invalid")

        # 4. Hero
        hw = self.spin_hw.value()
        hh = self.spin_hh.value()
        hx = self.spin_hx.value()
        hy = self.spin_hy.value()
        h_valid = hw >= 0.04 and hh >= 0.02 and (hx + hw <= 1.05) and (hy + hh <= 1.05)
        results["hero"] = (h_valid, "OK" if h_valid else "Hero ROI invalid")

        # 4b. Battle spell
        bsw = self.spin_bsw.value()
        bsh = self.spin_bsh.value()
        bsx = self.spin_bsx.value()
        bsy = self.spin_bsy.value()
        bs_valid = bsw >= 0.02 and bsh >= 0.02 and (bsx + bsw <= 1.05) and (bsy + bsh <= 1.05)
        results["battle_spell"] = (bs_valid, "OK" if bs_valid else "Battle spell ROI invalid")

        # 5. Deck
        dw = self.spin_dw.value()
        dh = self.spin_dh.value()
        dx = self.spin_dx.value()
        dy = self.spin_dy.value()
        d_valid = dw >= 0.10 and dh >= 0.03 and (dx + dw <= 1.05) and (dy + dh <= 1.05)
        results["deck"] = (d_valid, "OK" if d_valid else "Deck ROI invalid")

        # 6. Enemy track (DANGER)
        ew = self.spin_ew.value()
        eh = self.spin_eh.value()
        ex = self.spin_ex.value()
        ey = self.spin_ey.value()
        e_valid = ew >= 0.04 and eh >= 0.02 and (ex + ew <= 1.05) and (ey + eh <= 1.05)
        results["danger"] = (e_valid, "OK" if e_valid else "Enemy track ROI invalid")

        return results

    def _run_full_validation(self) -> bool:
        """Updates individual group status pills, summary indicators, and enables/disables SAVE button."""
        try:
            has_frame = self.current_frame is not None and self.current_frame.size > 0
            val_results = self._validate_individual_rois()

            # Update Game View summary
            self._update_badge(self.lbl_sum_view, has_frame)

            # Update Board
            b_valid, _ = val_results["board"]
            self._update_badge(self.lbl_board_status, b_valid)
            self._update_badge(self.lbl_sum_board, b_valid)

            # Update Mana
            m_valid, _ = val_results["mana"]
            self._update_badge(self.lbl_mana_status, m_valid)
            self._update_badge(self.lbl_sum_mana, m_valid)

            # Update Wave
            w_valid, _ = val_results["wave"]
            self._update_badge(self.lbl_wave_status, w_valid)
            self._update_badge(self.lbl_sum_wave, w_valid)

            # Update Hero
            h_valid, _ = val_results["hero"]
            self._update_badge(self.lbl_hero_status, h_valid)
            self._update_badge(self.lbl_sum_hero, h_valid)

            # Update Battle spell
            bs_valid, _ = val_results["battle_spell"]
            self._update_badge(self.lbl_spell_status, bs_valid)
            self._update_badge(self.lbl_sum_spell, bs_valid)

            # Update Deck
            d_valid, _ = val_results["deck"]
            self._update_badge(self.lbl_deck_status, d_valid)
            self._update_badge(self.lbl_sum_deck, d_valid)

            s_valid, _ = val_results["summon"]
            self._update_badge(self.lbl_summon_status, s_valid)
            e_valid, _ = val_results["danger"]
            self._update_badge(self.lbl_danger_status, e_valid)
            self._update_badge(self.lbl_sum_danger, e_valid)
            all_valid = b_valid and m_valid and w_valid and h_valid and d_valid and s_valid and e_valid and bs_valid

            # SAVE must be disabled if any required ROI is invalid
            self.btn_save.setEnabled(all_valid)
            return all_valid

        except Exception as e:
            self._handle_safe_exception("validation", e)
            self.btn_save.setEnabled(False)
            return False

    def _update_badge(self, label: QLabel, valid: bool) -> None:
        # This checks geometry only (size and viewport bounds).  Calling it
        # "VALID" made a ROI that pointed at the wrong part of the screen look
        # confirmed, so the badge now says what was actually verified.
        if valid:
            label.setText("РАЗМЕР ОК")
            label.setStyleSheet("font-size: 10px; font-weight: 800; color: #79B887;")
        else:
            label.setText("ПРОВЕРЬТЕ")
            label.setStyleSheet("font-size: 10px; font-weight: 800; color: #C9566B;")
        label.setToolTip(
            "Проверены только размеры ROI и выход за границы кадра. "
            "Содержимое (мана, волна, герой) здесь не распознаётся."
        )

    def _on_save_clicked(self) -> None:
        """Validates all ROIs safely, auto-saves to config, and notifies application."""
        try:
            if not self._run_full_validation():
                QMessageBox.warning(self, "Invalid Calibration", "Please adjust all invalid ROI coordinates before saving.")
                return

            calib = self.config.calibration
            calib.board_top_left_x = self.spin_bx.value()
            calib.board_top_left_y = self.spin_by.value()
            calib.board_width = self.spin_bw.value()
            calib.board_height = self.spin_bh.value()

            calib.summon_roi = (self.spin_sx.value(), self.spin_sy.value(), self.spin_sw.value(), self.spin_sh.value())
            calib.mana_roi = (
                self.spin_mx.value(), self.spin_my.value(),
                self.spin_mw.value(), self.spin_mh.value()
            )
            calib.wave_roi = (
                self.spin_wx.value(), self.spin_wy.value(),
                self.spin_ww.value(), self.spin_wh.value()
            )
            calib.hero_roi = (
                self.spin_hx.value(), self.spin_hy.value(),
                self.spin_hw.value(), self.spin_hh.value()
            )
            calib.battle_spell_roi = (
                self.spin_bsx.value(), self.spin_bsy.value(),
                self.spin_bsw.value(), self.spin_bsh.value()
            )
            calib.deck_cards_roi = (
                self.spin_dx.value(), self.spin_dy.value(),
                self.spin_dw.value(), self.spin_dh.value()
            )
            calib.enemy_track_roi = (
                self.spin_ex.value(), self.spin_ey.value(),
                self.spin_ew.value(), self.spin_eh.value()
            )

            # Update calibration system canonically
            self.calib_system.update_profile(calib)

            saved_profile_key = ""
            if self.current_frame is not None and getattr(self.current_frame, "size", 0) > 0:
                fh, fw = self.current_frame.shape[:2]
                saved_profile_key = calibration_profile_key(fw, fh)
                if saved_profile_key:
                    if not isinstance(getattr(self.config, "calibration_profiles", None), dict):
                        self.config.calibration_profiles = {}
                    self.config.calibration_profiles[saved_profile_key] = calib.to_dict()
                    self._refresh_profile_combo(select_key=saved_profile_key)

            # Auto-save to config.json when allowed
            if getattr(self.config, "save_on_close", True):
                self.config.save()
            self.calib_saved_flag = True
            self.lifecycle_state = "SAVED"
            self.calib_saved.emit(self.config.calibration)

            res_str = f"{self.current_frame.shape[1]}x{self.current_frame.shape[0]}" if self.current_frame is not None else "1920x1080"
            prof_line = f"Profile Key: {saved_profile_key}\n" if saved_profile_key else ""

            QMessageBox.information(
                self,
                "CALIBRATION SAVED",
                f"CALIBRATION SAVED\n\n"
                f"Profile: WinRR.exe\n"
                f"{prof_line}"
                f"Resolution: {res_str}\n"
                f"Geometry of all ROIs: OK\n"
                f"(only size and viewport bounds are checked,\n"
                f" the content inside each ROI is not verified here)\n\n"
                f"Game View: frame present\n"
                f"Board (3x5): geometry OK\n"
                f"Mana ROI: geometry OK\n"
                f"Wave ROI: geometry OK\n"
                f"Hero ROI: geometry OK\n"
                f"Deck ROI: geometry OK\n"
                f"Danger ROI: geometry OK\n\n"
                f"Calibration applied immediately to live vision pipeline."
            )
            self.accept()
        except Exception as e:
            self._handle_safe_exception("save", e)

    def _handle_safe_exception(self, operation: str, err: Exception) -> None:
        """Displays user-friendly CALIBRATION ERROR dialog with RETRY and CLOSE options without crashing app."""
        logger.error(f"Calibration error during [{operation}]: {err}", exc_info=True)
        try:
            msg_box = QMessageBox(self)
            install_dark_titlebar(msg_box)
            msg_box.setIcon(QMessageBox.Icon.Critical)
            msg_box.setWindowTitle("CALIBRATION ERROR")
            msg_box.setText("CALIBRATION ERROR")
            msg_box.setInformativeText(f"Operation: {operation}\nError: {err}\n\nThe main application will remain running.")
            btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
            btn_close = msg_box.addButton("CLOSE", QMessageBox.ButtonRole.RejectRole)
            msg_box.exec()
            if msg_box.clickedButton() == btn_retry:
                if operation in ("refresh frame", "load frame"):
                    self._on_refresh_clicked()
                elif operation == "auto-detect":
                    self._auto_detect_viewport()
                elif operation == "save":
                    self._on_save_clicked()
                elif operation == "preview rendering":
                    self._update_preview()
            elif msg_box.clickedButton() == btn_close:
                self.close()
        except Exception as dialog_err:
            logger.error(f"Failed to display error dialog: {dialog_err}")

    def closeEvent(self, event) -> None:
        self._closed = True
        try:
            if self.lifecycle_state != "SAVED":
                self.lifecycle_state = "CLOSED"
        except Exception:
            pass
        super().closeEvent(event)
