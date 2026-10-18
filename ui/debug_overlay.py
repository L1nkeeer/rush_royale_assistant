"""
Transparent HUD & Debug Overlay for Rush Royale.
Positions directly over the game window to display 15 cell labels, ranks, and confidence.
Includes an explicit [X] close button and cleanly hides without sticking to screen.
"""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from game.board import Board
from game.game_state import GameState


class DebugOverlay(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        # Frameless, stays on top, transparent background
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SubWindow
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.current_state: Optional[GameState] = None
        self.overlay_enabled: bool = True
        self.on_closed_callback: Optional[Callable[[], None]] = None

        # Dragging state
        self._dragging = False
        self._drag_pos = QPoint()

        self._init_banner_ui()

    def _init_banner_ui(self) -> None:
        """Adds a draggable top HUD banner with an explicit [X] close button."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.banner_widget = QWidget(self)
        self.banner_widget.setFixedSize(480, 52)
        self.banner_widget.setStyleSheet("""
            background-color: rgba(18, 21, 27, 238);
            border: 1px solid #303642;
            border-radius: 7px;
        """)

        banner_layout = QHBoxLayout(self.banner_widget)
        banner_layout.setContentsMargins(10, 4, 8, 4)

        self.info_label = QLabel("Rush Royale Live Overlay - [Active]", self.banner_widget)
        self.info_label.setStyleSheet("color: #9B86A9; font-weight: 700; font-size: 11px; border: none; background: transparent;")
        banner_layout.addWidget(self.info_label)

        banner_layout.addStretch()

        # Close button [X]
        self.btn_close = QPushButton("✕", self.banner_widget)
        self.btn_close.setFixedSize(22, 22)
        self.btn_close.setToolTip("Close Overlay")
        self.btn_close.setStyleSheet("""
            QPushButton {
                background-color: #2B1D20;
                color: #E7A1A1;
                border: 1px solid #D26F6F;
                border-radius: 5px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #392326;
            }
        """)
        self.btn_close.clicked.connect(self.close_overlay)
        banner_layout.addWidget(self.btn_close)

        layout.addWidget(self.banner_widget)

    def close_overlay(self) -> None:
        self.hide()
        if self.on_closed_callback:
            self.on_closed_callback()

    def update_state(self, state: GameState) -> None:
        if not self.isVisible():
            return
        self.current_state = state
        merges_count = len(state.available_merges)
        upgrades_count = len(state.available_upgrades)
        self.info_label.setText(
            f"Merges: {merges_count} | Upgrades: {upgrades_count} | Danger: {int(state.danger_level * 100)}% | Board: {state.occupied_cells_count}/15"
        )
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            # Check if clicked on banner
            if self.banner_widget.geometry().contains(event.pos()):
                self._dragging = True
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        if not self.current_state:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        board = self.current_state.board
        font_main = QFont("Segoe UI", 9, QFont.Weight.Bold)
        font_small = QFont("Segoe UI", 8)

        # Draw the 15 cells
        for cell in board.cells:
            bx, by, bw, bh = cell.bbox
            if bw <= 0 or bh <= 0:
                continue

            rect = QRect(bx, by, bw, bh)

            if not cell.is_empty:
                if cell.is_known:
                    pen = QPen(QColor(189, 166, 107, 210), 2)
                    bg_color = QColor(189, 166, 107, 24)
                else:
                    pen = QPen(QColor(210, 111, 111, 220), 2)
                    bg_color = QColor(210, 111, 111, 28)
            else:
                pen = QPen(QColor(143, 152, 166, 120), 1)
                bg_color = QColor(12, 14, 18, 14)

            painter.setPen(pen)
            painter.fillRect(rect, bg_color)
            painter.drawRect(rect)

            # Cell Label (A1..C5)
            painter.setFont(font_main)
            painter.setPen(QColor(255, 255, 255, 240))
            painter.drawText(bx + 5, by + 14, cell.label)

            if not cell.is_empty:
                painter.setFont(font_small)
                # Unit Type
                painter.setPen(QColor(231, 234, 238, 230))
                painter.drawText(bx + 5, by + 28, f"Unit: {cell.unit_type[:6]}")

                # Rank & Upgrade
                painter.setPen(QColor(228, 210, 155, 230))
                painter.drawText(bx + 5, by + 42, f"Rank: {cell.rank} | Up: {cell.upgrade_level}")

                # Confidence
                conf_pct = int(cell.confidence * 100)
                conf_color = QColor(121, 184, 135) if conf_pct >= 75 else QColor(210, 169, 92)
                painter.setPen(conf_color)
                painter.drawText(bx + 5, by + 56, f"Conf: {conf_pct}%")

        painter.end()
