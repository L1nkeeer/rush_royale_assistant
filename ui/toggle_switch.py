"""A slim iOS-style toggle used instead of the square QCheckBox indicator."""

from __future__ import annotations

from PyQt6.QtCore import QPropertyAnimation, QRectF, QSize, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QAbstractButton


class ToggleSwitch(QAbstractButton):
    """Rounded track + sliding knob + label; supports the QAbstractButton API."""

    TRACK_W = 32
    TRACK_H = 16
    KNOB = 11

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        font = self.font()
        font.setPointSizeF(8.25)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self._knob = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self.toggled.connect(self._animate)

    # ------------------------------------------------------------------ animation
    def _get_knob(self) -> float:
        return self._knob

    def _set_knob(self, value: float) -> None:
        self._knob = max(0.0, min(1.0, float(value)))
        self.update()

    knob = pyqtProperty(float, _get_knob, _set_knob)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    # ------------------------------------------------------------------ geometry
    def sizeHint(self) -> QSize:
        text_w = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(self.TRACK_W + 7 + text_w + 4, max(24, self.fontMetrics().height() + 6))

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            checked = self.isChecked()
            track = QRectF(1.0, (self.height() - self.TRACK_H) / 2.0, self.TRACK_W, self.TRACK_H)

            if checked:
                painter.setPen(QPen(QColor(46, 156, 201, 90), 4.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(track.adjusted(-1.5, -1.5, 1.5, 1.5), 9.0, 9.0)
                painter.setPen(QPen(QColor("#5FD8F5"), 1.0))
                painter.setBrush(QColor("#155C7A"))
            else:
                painter.setPen(QPen(QColor("#2E4A60"), 1.0))
                painter.setBrush(QColor("#0F1D2A"))
            painter.drawRoundedRect(track, self.TRACK_H / 2.0, self.TRACK_H / 2.0)

            travel = self.TRACK_W - 6 - self.KNOB
            knob_x = 3.0 + self._knob * travel
            knob_y = track.y() + (self.TRACK_H - self.KNOB) / 2.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#EAF9FF") if checked else QColor("#7E93A8"))
            painter.drawEllipse(QRectF(knob_x, knob_y, self.KNOB, self.KNOB))

            painter.setPen(QColor("#C9D6E4") if self.isEnabled() else QColor("#5A6A7A"))
            painter.drawText(
                QRectF(self.TRACK_W + 7.0, 0.0, self.width() - self.TRACK_W - 7.0, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )
        finally:
            painter.end()
