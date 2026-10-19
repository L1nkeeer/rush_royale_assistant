"""Minimal painted window controls for the frameless main window."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QPushButton


class WindowControlButton(QPushButton):
    """Ghost minimise / maximise / close button drawn with thin strokes."""

    def __init__(self, kind: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(26, 22)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            hovered = self.underMouse()
            if hovered:
                bg = QColor("#8E2F3C") if self._kind == "close" else QColor(38, 62, 84, 200)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(
                    QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 6.0, 6.0
                )
            color = QColor("#F2F8FC") if hovered else QColor("#9FB4C6")
            painter.setPen(QPen(color, 1.35))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            w, h = self.width(), self.height()
            if self._kind == "close":
                painter.drawLine(9, 7, w - 9, h - 7)
                painter.drawLine(w - 9, 7, 9, h - 7)
            elif self._kind == "max":
                painter.drawRect(9, 7, w - 18, h - 14)
            else:  # minimise
                painter.drawLine(9, h // 2, w - 9, h // 2)
        finally:
            painter.end()
