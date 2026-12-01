"""Compact always-on-top floating Mini HUD bar for live match monitoring."""

from __future__ import annotations

import logging
import re
import sys
from typing import Optional

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

logger = logging.getLogger("MiniHudWidget")

_WDA_EXCLUDEFROMCAPTURE = 0x00000011
_DEFAULT_ACCENT = "#8FE8CC"
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_MONO_FONT = "'JetBrains Mono', 'Cascadia Mono', 'Consolas', monospace"


def _normalize_hex(hex_color: str) -> str:
    candidate = str(hex_color or "").strip()
    if _HEX_COLOR_RE.match(candidate):
        return candidate.upper()
    return _DEFAULT_ACCENT


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    norm = _normalize_hex(hex_color)
    return int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16)


class MiniHudWidget(QWidget):
    """Thin obsidian DeadCode-styled status pill floating above the desktop."""

    toggle_farm_requested = pyqtSignal()
    show_main_requested = pyqtSignal()
    closed_by_user = pyqtSignal()
    position_changed = pyqtSignal(int, int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Rushcode Mini HUD")

        self._drag_offset: Optional[QPoint] = None
        self._dragging: bool = False
        self._exclude_applied: bool = False
        self._accent_hex: str = _DEFAULT_ACCENT
        self._last_farm_active: bool = False

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.pill = QFrame(self)
        self.pill.setObjectName("miniHudPill")

        row = QHBoxLayout(self.pill)
        row.setContentsMargins(10, 5, 8, 5)
        row.setSpacing(8)

        self._status_dot = QLabel("")
        self._status_dot.setObjectName("miniHudDot")
        self._status_dot.setFixedSize(7, 7)

        self._brand_badge = QLabel("RUSHCODE")
        self._brand_badge.setObjectName("miniHudBrand")

        self.lbl_wave = QLabel("W: —")
        self.lbl_danger = QLabel("D: 0%")
        self.lbl_dps = QLabel("DPS: —")
        self.lbl_rec = QLabel("Ход: —")
        self.lbl_rec.setMaximumWidth(210)

        self.btn_farm = QPushButton("ФАРМ: ВЫКЛ")
        self.btn_farm.setObjectName("miniHudFarmBtn")
        self.btn_farm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_farm.clicked.connect(self.toggle_farm_requested.emit)

        self.btn_main = QPushButton("Окно")
        self.btn_main.setObjectName("miniHudMainBtn")
        self.btn_main.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_main.setToolTip("Показать главное окно ассистента")
        self.btn_main.clicked.connect(self.show_main_requested.emit)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("miniHudCloseBtn")
        self.btn_close.setFixedSize(22, 22)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("Скрыть Mini HUD")
        self.btn_close.clicked.connect(self._on_close_clicked)

        row.addWidget(self._status_dot)
        row.addWidget(self._brand_badge)
        row.addWidget(self._sep())
        row.addWidget(self.lbl_wave)
        row.addWidget(self._sep())
        row.addWidget(self.lbl_danger)
        row.addWidget(self._sep())
        row.addWidget(self.lbl_dps)
        row.addWidget(self._sep())
        row.addWidget(self.lbl_rec)
        row.addWidget(self.btn_farm)
        row.addWidget(self.btn_main)
        row.addWidget(self.btn_close)

        outer.addWidget(self.pill)
        self._apply_theme_styles()
        self._update_farm_btn_style(False)
        self.setFixedHeight(38)
        self.adjustSize()

    @staticmethod
    def _sep() -> QLabel:
        lbl = QLabel("│")
        lbl.setStyleSheet(
            f"color: rgba(255, 255, 255, 28); font-family: {_MONO_FONT}; "
            "font-size: 11px; font-weight: 400; background: transparent;"
        )
        return lbl

    def _apply_theme_styles(self) -> None:
        r, g, b = _hex_to_rgb(self._accent_hex)
        self.pill.setStyleSheet(
            f"QFrame#miniHudPill {{"
            f"  background-color: rgba(6, 10, 9, 242);"
            f"  border: 1px solid rgba({r}, {g}, {b}, 72);"
            f"  border-radius: 10px;"
            f"}}"
            f"QLabel {{"
            f"  color: #E2ECE6;"
            f"  font-family: {_MONO_FONT};"
            f"  font-size: 11px;"
            f"  font-weight: 600;"
            f"  background: transparent;"
            f"}}"
            f"QLabel#miniHudDot {{"
            f"  background-color: {self._accent_hex};"
            f"  border-radius: 3px;"
            f"}}"
            f"QLabel#miniHudBrand {{"
            f"  color: rgba({r}, {g}, {b}, 215);"
            f"  font-family: {_MONO_FONT};"
            f"  font-size: 10px;"
            f"  font-weight: 700;"
            f"  letter-spacing: 0.8px;"
            f"  background: transparent;"
            f"}}"
            f"QPushButton#miniHudMainBtn {{"
            f"  background-color: rgba(255, 255, 255, 10);"
            f"  color: #C9D6CF;"
            f"  border: 1px solid rgba(255, 255, 255, 28);"
            f"  border-radius: 6px;"
            f"  padding: 3px 8px;"
            f"  font-family: {_MONO_FONT};"
            f"  font-size: 10px;"
            f"  font-weight: 700;"
            f"}}"
            f"QPushButton#miniHudMainBtn:hover {{"
            f"  background-color: rgba({r}, {g}, {b}, 26);"
            f"  color: {self._accent_hex};"
            f"  border-color: rgba({r}, {g}, {b}, 125);"
            f"}}"
            f"QPushButton#miniHudCloseBtn {{"
            f"  background-color: rgba(255, 255, 255, 8);"
            f"  color: #82938B;"
            f"  border: 1px solid rgba(255, 255, 255, 22);"
            f"  border-radius: 6px;"
            f"  padding: 0px;"
            f"  font-family: {_MONO_FONT};"
            f"  font-size: 12px;"
            f"  font-weight: 700;"
            f"}}"
            f"QPushButton#miniHudCloseBtn:hover {{"
            f"  background-color: rgba(255, 92, 108, 42);"
            f"  color: #FF7E8A;"
            f"  border-color: rgba(255, 92, 108, 145);"
            f"}}"
        )

    def _update_farm_btn_style(self, farm_active: bool) -> None:
        r, g, b = _hex_to_rgb(self._accent_hex)
        if farm_active:
            self.btn_farm.setStyleSheet(
                f"QPushButton#miniHudFarmBtn {{"
                f"  background-color: rgba({r}, {g}, {b}, 34);"
                f"  color: {self._accent_hex};"
                f"  border: 1px solid rgba({r}, {g}, {b}, 150);"
                f"  border-radius: 6px;"
                f"  padding: 3px 9px;"
                f"  font-family: {_MONO_FONT};"
                f"  font-size: 10px;"
                f"  font-weight: 700;"
                f"}}"
                f"QPushButton#miniHudFarmBtn:hover {{"
                f"  background-color: rgba({r}, {g}, {b}, 54);"
                f"  border-color: {self._accent_hex};"
                f"}}"
            )
        else:
            self.btn_farm.setStyleSheet(
                f"QPushButton#miniHudFarmBtn {{"
                f"  background-color: rgba(255, 255, 255, 10);"
                f"  color: #93A49C;"
                f"  border: 1px solid rgba(255, 255, 255, 28);"
                f"  border-radius: 6px;"
                f"  padding: 3px 9px;"
                f"  font-family: {_MONO_FONT};"
                f"  font-size: 10px;"
                f"  font-weight: 700;"
                f"}}"
                f"QPushButton#miniHudFarmBtn:hover {{"
                f"  background-color: rgba({r}, {g}, {b}, 22);"
                f"  color: {self._accent_hex};"
                f"  border-color: rgba({r}, {g}, {b}, 115);"
                f"}}"
            )

    def set_accent_color(self, hex_color: str) -> None:
        """Synchronize the Mini HUD accent highlight with DeadCode theme settings."""
        norm = _normalize_hex(hex_color)
        if norm == self._accent_hex:
            return
        self._accent_hex = norm
        self._apply_theme_styles()
        self._update_farm_btn_style(self._last_farm_active)

    def _on_close_clicked(self) -> None:
        self.hide()
        self.closed_by_user.emit()

    def _apply_exclude_from_capture(self) -> None:
        if self._exclude_applied or sys.platform != "win32":
            return
        try:
            import ctypes
            from PyQt6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None and app.platformName().lower() == "offscreen":
                return
            hwnd = int(self.winId())
            if hwnd:
                ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, _WDA_EXCLUDEFROMCAPTURE)
                self._exclude_applied = True
        except Exception as exc:
            logger.debug("Could not apply WDA_EXCLUDEFROMCAPTURE on MiniHudWidget: %s", exc)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_exclude_from_capture()

    def update_hud(
        self,
        wave_text: str,
        danger_pct: float,
        dps_text: str,
        rec_text: str,
        farm_active: bool,
        mode_text: str = "",
    ) -> None:
        w = (wave_text or "—").strip()
        self.lbl_wave.setText(f"W: {w}")

        try:
            dp = max(0.0, float(danger_pct))
        except (TypeError, ValueError):
            dp = 0.0
        if dp < 40.0:
            d_color = "#6CE8B5"
        elif dp <= 70.0:
            d_color = "#F3C46B"
        else:
            d_color = "#FF6E7A"
        self.lbl_danger.setText(f"D: {int(round(dp))}%")
        self.lbl_danger.setStyleSheet(
            f"color: {d_color}; font-family: {_MONO_FONT}; font-size: 11px; font-weight: 700; background: transparent;"
        )

        d_str = (dps_text or "—").strip()
        self.lbl_dps.setText(f"DPS: {d_str}")

        rec_clean = " ".join((rec_text or "—").split())
        if len(rec_clean) > 28:
            rec_clean = rec_clean[:27] + "…"
        self.lbl_rec.setText(f"Ход: {rec_clean}")

        self._last_farm_active = bool(farm_active)
        if farm_active:
            suffix = f" ({mode_text})" if mode_text else ""
            self.btn_farm.setText(f"ФАРМ: ВКЛ{suffix}")
        else:
            self.btn_farm.setText("ФАРМ: ВЫКЛ")
        self._update_farm_btn_style(self._last_farm_active)
        self.adjustSize()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._drag_offset = None
            pos = self.pos()
            self.position_changed.emit(int(pos.x()), int(pos.y()))
            event.accept()
            return
        super().mouseReleaseEvent(event)
