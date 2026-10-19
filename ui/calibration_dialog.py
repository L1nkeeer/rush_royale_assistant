"""
Interactive Board & Viewport Calibration Dialog.
Implements:
1. Balanced 58% Left Preview / 42% Right Controls layout with zero wasted space.
2. Aspect-ratio preserved, smoothly scaled, centered preview that automatically resizes.
3. Thin white/gray/silver ROI outlines with 3x5 board grid and small A1–C5 labels.
4. Grouped ROI control sections (Board, Mana, Wave, Hero, Deck) with live VALID/INVALID status pills.
5. CALIBRATION STATUS summary section with save disabled on any invalid ROI.
6. Non-destructive Auto-Detect proposing values via [APPLY SUGGESTION] and [KEEP CURRENT].
7. Comprehensive exception safety wrapping every action: failure displays CALIBRATION ERROR [RETRY]/[CLOSE] without terminating main app.
"""

from __future__ import annotations

import logging
import traceback
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPixmap, QResizeEvent
from PyQt6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import AssistantConfig, BoardCalibration
from ui.theme import DARK_STYLESHEET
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
                msg_box.setIcon(QMessageBox.Icon.Critical)
                msg_box.setWindowTitle("CALIBRATION ERROR")
                msg_box.setText("CALIBRATION ERROR")
                msg_box.setInformativeText(f"Component: Initialization\nError: {e}\n\nThe main application will remain running.")
                btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
                btn_close = msg_box.addButton("CLOSE", QMessageBox.ButtonRole.RejectRole)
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

    def __init__(
        self,
        config: AssistantConfig,
        current_frame: Optional[np.ndarray] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.calib_saved_flag: bool = False
        self.lifecycle_state: str = "INITIALIZED"
        self.config = config
        self.calib_system = CalibrationSystem(config.calibration)
        self.current_frame: Optional[np.ndarray] = current_frame.copy() if current_frame is not None else None

        self.setWindowTitle("Rush Royale - Visual Calibration Tool")
        self.setStyleSheet(DARK_STYLESHEET)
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

        # 5. DECK CARDS Group
        dx, dy, dw, dh = calib.deck_cards_roi
        self.grp_deck, self.lbl_deck_status, (self.spin_dx, self.spin_dy, self.spin_dw, self.spin_dh) = (
            self._create_roi_group("DECK", dx, dy, dw, dh)
        )
        right_layout.addWidget(self.grp_deck)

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

        lbl_val = QLabel("VALID")
        lbl_val.setStyleSheet(
            "font-size: 10px; font-weight: 800; color: #79B887; background-color: rgba(121, 184, 135, 30); border: 1px solid #79B887; border-radius: 8px; padding: 1px 4px;"
        )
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

        lbl_state = QLabel("VALID")
        lbl_state.setStyleSheet("font-size: 10px; font-weight: 800; color: #79B887;")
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
        """Pulls the latest frame from parent window's recorder buffer safely."""
        try:
            parent = self.parent()
            if parent and hasattr(parent, "recorder") and hasattr(parent.recorder, "frame_buffer"):
                frame, _, _ = parent.recorder.frame_buffer.get_latest_preview_frame()
                if frame is not None:
                    self.set_frame(frame)
                    return

            if parent and hasattr(parent, "recorder") and hasattr(parent.recorder, "capture"):
                frame, _ = parent.recorder.capture.capture_frame()
                if frame is not None:
                    self.set_frame(frame)
                    return

            QMessageBox.warning(self, "No Frame Available", "Could not obtain live game frame. Ensure Rush Royale is running.")
        except Exception as e:
            self._handle_safe_exception("refresh frame", e)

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
            msg_box = QMessageBox(self)
            msg_box.setIcon(QMessageBox.Icon.Information)
            msg_box.setWindowTitle("Viewport Auto-Detection")
            msg_box.setText("Suggested values found.")
            msg_box.setInformativeText(
                f"Game viewport detected at:\n"
                f"  X: {vx}\n  Y: {vy}\n  Width: {vw}\n  Height: {vh}\n\n"
                f"Would you like to apply these suggestions or keep current coordinates?"
            )
            btn_apply = msg_box.addButton("APPLY SUGGESTION", QMessageBox.ButtonRole.AcceptRole)
            btn_keep = msg_box.addButton("KEEP CURRENT", QMessageBox.ButtonRole.RejectRole)
            btn_apply.setStyleSheet("background-color: #101A26; color: #C9D6E4; border: 1px solid #2E5A78; font-weight: 700; padding: 5px 10px;")
            btn_keep.setStyleSheet("background-color: #1E3448; color: #F1F3F5; font-weight: 700; padding: 4px 10px;")

            msg_box.exec()

            if msg_box.clickedButton() == btn_apply:
                self.lbl_viewport_info.setText(f"Viewport: {vw}x{vh} @ ({vx}, {vy})")
                self._update_preview()
                self._run_full_validation()
                logger.info(f"Viewport suggestions applied: ({vx}, {vy}, {vw}, {vh})")
            else:
                logger.info("Kept current viewport settings.")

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

            cv2.rectangle(canvas, (bx, by), (bx + bw, by + bh), (240, 240, 245), 2)
            cv2.putText(canvas, "BOARD 3x5", (bx + 6, by - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (240, 240, 245), 1)

            # Draw 3x5 Grid with Small A1-C5 Labels
            cell_w = bw // 5
            cell_h = bh // 3
            row_labels = ["A", "B", "C"]
            for r in range(3):
                for c in range(5):
                    cx = bx + c * cell_w
                    cy = by + r * cell_h
                    # Thin gray cell divider
                    cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + cell_h), (130, 130, 135), 1)
                    # Small cell label (e.g. A1)
                    label_str = f"{row_labels[r]}{c + 1}"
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

            # 6. Deck Cards ROI (Thin White/Gray)
            dx = vx + int(self.spin_dx.value() * vw)
            dy = vy + int(self.spin_dy.value() * vh)
            dw = int(self.spin_dw.value() * vw)
            dh = int(self.spin_dh.value() * vh)
            cv2.rectangle(canvas, (dx, dy), (dx + dw, dy + dh), (180, 180, 185), 1)
            cv2.putText(canvas, "DECK", (dx + 4, dy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (180, 180, 185), 1)

            # Render smoothly preserving aspect ratio
            rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
            rh, rw, rc = rgb.shape
            qimg = QImage(rgb.data, rw, rh, rc * rw, QImage.Format.Format_RGB888)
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

        # 5. Deck
        dw = self.spin_dw.value()
        dh = self.spin_dh.value()
        dx = self.spin_dx.value()
        dy = self.spin_dy.value()
        d_valid = dw >= 0.10 and dh >= 0.03 and (dx + dw <= 1.05) and (dy + dh <= 1.05)
        results["deck"] = (d_valid, "OK" if d_valid else "Deck ROI invalid")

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

            # Update Deck
            d_valid, _ = val_results["deck"]
            self._update_badge(self.lbl_deck_status, d_valid)
            self._update_badge(self.lbl_sum_deck, d_valid)

            s_valid, _ = val_results["summon"]
            self._update_badge(self.lbl_summon_status, s_valid)
            all_valid = b_valid and m_valid and w_valid and h_valid and d_valid and s_valid

            # SAVE must be disabled if any required ROI is invalid
            self.btn_save.setEnabled(all_valid)
            return all_valid

        except Exception as e:
            self._handle_safe_exception("validation", e)
            self.btn_save.setEnabled(False)
            return False

    def _update_badge(self, label: QLabel, valid: bool) -> None:
        if valid:
            label.setText("VALID")
            label.setStyleSheet("font-size: 10px; font-weight: 800; color: #79B887;")
        else:
            label.setText("INVALID")
            label.setStyleSheet("font-size: 10px; font-weight: 800; color: #C9566B;")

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
            calib.deck_cards_roi = (
                self.spin_dx.value(), self.spin_dy.value(),
                self.spin_dw.value(), self.spin_dh.value()
            )

            # Update calibration system
            self.calib_system.board_tl_x = calib.board_top_left_x
            self.calib_system.board_tl_y = calib.board_top_left_y
            self.calib_system.board_w = calib.board_width
            self.calib_system.board_h = calib.board_height
            self.calib_system.mana_roi = ViewportROI(*calib.mana_roi)
            self.calib_system.profile.summon = ViewportROI(*calib.summon_roi)
            self.calib_system.wave_roi = ViewportROI(*calib.wave_roi)
            self.calib_system.hero_roi = ViewportROI(*calib.hero_roi)

            # Auto-save to config.json
            self.config.save()
            self.calib_saved_flag = True
            self.lifecycle_state = "SAVED"
            self.calib_saved.emit(self.config.calibration)

            res_str = f"{self.current_frame.shape[1]}x{self.current_frame.shape[0]}" if self.current_frame is not None else "1920x1080"

            QMessageBox.information(
                self,
                "CALIBRATION SAVED",
                f"CALIBRATION SAVED\n\n"
                f"Profile: WinRR.exe\n"
                f"Resolution: {res_str}\n"
                f"Game View: VALID\n"
                f"Board (3x5): VALID\n"
                f"Mana ROI: VALID\n"
                f"Wave ROI: VALID\n"
                f"Hero ROI: VALID\n"
                f"Deck ROI: VALID\n\n"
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
        try:
            if self.lifecycle_state != "SAVED":
                self.lifecycle_state = "CLOSED"
        except Exception:
            pass
        super().closeEvent(event)
