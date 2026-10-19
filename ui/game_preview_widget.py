"""
Game Preview Widget with Aspect Ratio Preservation and Embedded Debug HUD.
Supports:
1. Aspect ratio preservation (Letterbox/Pillarbox).
2. Non-blocking paintEvent (< 2ms) using direct QPainter blitting.
3. Three Debug Levels:
   - DEBUG OFF: Pure Rush Royale image.
   - DEBUG COMPACT: Thin cell borders + short 'R3 94%' tag.
   - DEBUG FULL: Cell ID (A1), Unit Name, Rank/Upgrade (R3/U2), Confidence (94%).
4. Adaptive Scaling: Fonts, borders, and margins scale dynamically with preview size.
5. Strict Cell Clamping: Overlay graphics never spill outside cell bounds or the board.
6. Cosmic dark theme: black-violet canvas with a soft orbital glow.
"""

from __future__ import annotations

import logging
import math
from enum import Enum
from typing import Any, Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import QPoint, QRect, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from app.config import BoardCalibration
from game.game_state import GameState

logger = logging.getLogger("GamePreviewWidget")

ROW_LETTERS = ["A", "B", "C", "D", "E"]


class DebugLevel(str, Enum):
    OFF = "OFF"
    COMPACT = "COMPACT"
    FULL = "FULL"


class GamePreviewWidget(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._current_frame: Optional[np.ndarray] = None
        self._current_pixmap: Optional[QPixmap] = None
        self._current_state: Optional[GameState] = None
        self._calibration: BoardCalibration = BoardCalibration()

        self._debug_level: DebugLevel = DebugLevel.OFF
        self._hovered_cell: Optional[Tuple[int, int]] = None

        self.fps_text: str = "0.0 FPS"
        self.backend_text: str = "AUTO"
        self.screen_state_text: str = "IDLE"
        self._target_draw_rect: QRect = QRect()

        # Recording Status Badge
        self.recording_active: bool = False
        self.recording_paused: bool = False
        self.recording_duration: str = "00:00"

        # Tactical AI In-Game Overlay
        self._active_recommendation: Optional[Any] = None
        self._tactical_overlay_enabled: bool = True
        self._external_recommendation_source: bool = False
        self._external_background: bool = False
        self._rec_engine: Optional[Any] = None
        self._last_evaluated_state_hash: Optional[str] = None

        self.setMinimumSize(320, 240)
        self.setStyleSheet("background-color: #08070D; border: none;")
        self.setMouseTracking(True)

    @property
    def tactical_overlay_enabled(self) -> bool:
        return self._tactical_overlay_enabled

    def set_tactical_overlay_enabled(self, enabled: bool) -> None:
        self._tactical_overlay_enabled = enabled
        self.update()

    def set_active_recommendation(self, rec: Optional[Any]) -> None:
        """Explicitly sets the active AI recommendation for tactical arrow overlay rendering."""
        self._active_recommendation = rec
        self.update()

    def set_external_recommendation_source(self, enabled: bool) -> None:
        """Uses recommendations supplied by ShadowAI instead of local fallback scoring."""
        self._external_recommendation_source = enabled
        if enabled:
            self._rec_engine = None
            self._last_evaluated_state_hash = None

    def set_external_background(self, enabled: bool) -> None:
        """Lets a video background behind this widget show through while idle.

        The widget normally paints an opaque cosmic canvas.  When a VideoBackground
        is active it becomes transparent instead, so the video is visible until a
        real game frame arrives (the frame itself is always drawn opaquely).
        """
        self._external_background = bool(enabled)
        self.setStyleSheet(
            "background-color: transparent; border: none;"
            if self._external_background
            else "background-color: #08070D; border: none;"
        )
        self.update()

    @property
    def debug_overlay_enabled(self) -> bool:
        return self._debug_level != DebugLevel.OFF

    @debug_overlay_enabled.setter
    def debug_overlay_enabled(self, enabled: bool) -> None:
        self._debug_level = DebugLevel.COMPACT if enabled else DebugLevel.OFF
        self.update()

    @property
    def debug_level(self) -> str:
        return self._debug_level.value

    def set_debug_level(self, level: str) -> None:
        """Sets debug overlay level: 'OFF', 'COMPACT', or 'FULL'."""
        try:
            self._debug_level = DebugLevel(level.upper())
        except Exception:
            self._debug_level = DebugLevel.OFF
        self.update()

    def toggle_debug_overlay(self, enabled: bool) -> None:
        self.debug_overlay_enabled = enabled

    def set_calibration(self, calib: BoardCalibration) -> None:
        self._calibration = calib

    def set_recording_status(self, active: bool, duration_str: str = "00:00", paused: bool = False) -> None:
        """Sets recording badge state for in-preview top-left indicator."""
        self.recording_active = active
        self.recording_duration = duration_str
        self.recording_paused = paused
        self.update()

    def set_frame(
        self,
        frame: Optional[np.ndarray],
        state: Optional[GameState] = None,
        fps: float = 0.0,
        backend: str = "DXGI",
        screen_state: str = "IN_MATCH",
    ) -> None:
        """Updates frame and schedules repaint without blocking caller."""
        if frame is not None and frame.size > 0:
            self._current_frame = frame
            # Keep the captured game frame at native resolution whenever possible.
            # The old 720px cap downscaled a 1009px frame and then upscaled it
            # during painting, which made text and portraits visibly blurry.
            scale = min(1.0, 1920.0 / max(1, frame.shape[1]), 1200.0 / max(1, frame.shape[0]))
            if scale < 1.0:
                h, w = frame.shape[:2]
                resized = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            else:
                resized = frame

            rh, rw = resized.shape[:2]
            bytes_per_line = resized.strides[0]
            if hasattr(QImage.Format, "Format_BGR888"):
                qimg = QImage(resized.data, rw, rh, bytes_per_line, QImage.Format.Format_BGR888)
            else:
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                qimg = QImage(rgb.data, rw, rh, rgb.strides[0], QImage.Format.Format_RGB888)
            self._current_pixmap = QPixmap.fromImage(qimg)

        if state is not None:
            self._current_state = state
            if not self._external_recommendation_source and self._tactical_overlay_enabled:
                # Keep the widget useful in isolation (and for its rendering
                # tests), while MainWindow disables this fallback and supplies
                # the real ShadowAI recommendation from its worker.
                try:
                    s_hash = state.compute_state_hash() if hasattr(state, "compute_state_hash") else str(id(state))
                    if s_hash != self._last_evaluated_state_hash:
                        self._last_evaluated_state_hash = s_hash
                        if self._rec_engine is None:
                            from ai.recommendation_engine import RecommendationEngine
                            self._rec_engine = RecommendationEngine()
                        from ai.recommendation_engine import AIConfidenceState
                        recs = self._rec_engine.get_top_recommendations(
                            state, confidence_state=AIConfidenceState.READY, top_n=1
                        )
                        self._active_recommendation = recs[0] if recs else None
                except Exception as e:
                    logger.debug(f"Tactical preview recommendation update skipped: {e}")

        if fps > 0:
            self.fps_text = f"{fps:.1f} FPS"
        if backend:
            self.backend_text = backend.split("-")[0]
        if screen_state:
            self.screen_state_text = screen_state

        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Tracks hovered board cell for interactive inspect label."""
        if self._debug_level == DebugLevel.OFF or self._target_draw_rect.isEmpty():
            self._hovered_cell = None
            super().mouseMoveEvent(event)
            return

        pos = event.position().toPoint()
        cell = self._pos_to_cell(pos)
        if cell != self._hovered_cell:
            self._hovered_cell = cell
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_cell is not None:
            self._hovered_cell = None
            self.update()
        super().leaveEvent(event)

    def _pos_to_cell(self, pos: QPoint) -> Optional[Tuple[int, int]]:
        """Maps widget point to grid cell (row, col) if inside board."""
        draw_rect = self._target_draw_rect
        if not draw_rect.contains(pos):
            return None

        calib = self._calibration
        dw = draw_rect.width()
        dh = draw_rect.height()
        ox = draw_rect.x()
        oy = draw_rect.y()

        bx = ox + int(calib.board_top_left_x * dw)
        by = oy + int(calib.board_top_left_y * dh)
        bw = int(calib.board_width * dw)
        bh = int(calib.board_height * dh)

        board_rect = QRect(bx, by, bw, bh)
        if not board_rect.contains(pos):
            return None

        rows = max(1, calib.rows)
        cols = max(1, calib.cols)
        c = int((pos.x() - bx) / (bw / cols))
        r = int((pos.y() - by) / (bh / rows))

        if 0 <= r < rows and 0 <= c < cols:
            return (r, c)
        return None

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            if self._external_background and (
                self._current_pixmap is None or self._current_pixmap.isNull()
            ):
                # The video is already dimmed globally: draw no scrim here so the
                # wallpaper stays clean, only the waiting hint floats on top.
                painter.setPen(QPen(QColor(220, 230, 240, 210), 1))
                painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter,
                    "RUSH ROYALE LIVE STREAM\nAwaiting game window feed (WinRR.exe)...",
                )
                return

            # Cosmic canvas keeps an empty feed visually consistent with the
            # dark violet application theme. The glow is painted here instead
            # of using a bitmap so it scales cleanly with the preview widget.
            width = max(1, self.width())
            height = max(1, self.height())
            bg = QRadialGradient(width * 0.78, height * 0.22, max(width, height) * 1.25)
            bg.setColorAt(0.0, QColor("#151A2A"))
            bg.setColorAt(0.28, QColor("#0E1220"))
            bg.setColorAt(0.66, QColor("#090B12"))
            bg.setColorAt(1.0, QColor("#07070B"))
            painter.fillRect(self.rect(), bg)

            # The planet is mostly black, like the reference. A few transparent
            # gradients build a soft glass-like rim instead of a solid pink fill.
            planet_cx = width * 0.78
            planet_cy = height * 0.24
            planet_radius = min(width, height) * 0.48
            planet_rect = QRectF(
                planet_cx - planet_radius,
                planet_cy - planet_radius,
                planet_radius * 2,
                planet_radius * 2,
            )

            # Wide, transparent halo gives a genuine soft-focus impression
            # while keeping the overall canvas nearly black.
            halo = QRadialGradient(
                planet_cx,
                planet_cy + planet_radius * 0.62,
                planet_radius * 1.18,
            )
            halo.setColorAt(0.0, QColor(93, 105, 175, 48))
            halo.setColorAt(0.38, QColor(65, 76, 145, 30))
            halo.setColorAt(0.72, QColor(35, 43, 92, 14))
            halo.setColorAt(1.0, QColor(8, 9, 15, 0))
            painter.fillRect(self.rect(), halo)

            base = QRadialGradient(planet_cx * 1.05, planet_cy * 0.72, planet_radius * 1.25)
            base.setColorAt(0.0, QColor("#080A11"))
            base.setColorAt(0.58, QColor("#0B0D17"))
            base.setColorAt(0.84, QColor("#121628"))
            base.setColorAt(1.0, QColor("#1A1D34"))
            painter.setPen(QPen(QColor(88, 96, 139, 105), 1))
            painter.setBrush(base)
            painter.drawEllipse(planet_rect)

            # A blurred lower glow is clipped inside the sphere. Wide alpha
            # falloff gives the Liquid Glass look without an eye-searing edge.
            clip_path = QPainterPath()
            clip_path.addEllipse(planet_rect)
            painter.save()
            painter.setClipPath(clip_path)
            rim = QRadialGradient(
                planet_cx,
                planet_cy + planet_radius * 0.92,
                planet_radius * 0.78,
            )
            rim.setColorAt(0.0, QColor(153, 160, 204, 118))
            rim.setColorAt(0.18, QColor(105, 116, 174, 88))
            rim.setColorAt(0.48, QColor(66, 76, 132, 50))
            rim.setColorAt(0.82, QColor(28, 34, 70, 16))
            rim.setColorAt(1.0, QColor(8, 8, 13, 0))
            painter.fillRect(planet_rect, rim)
            painter.restore()

            if self._current_pixmap is None or self._current_pixmap.isNull():
                painter.setPen(QPen(QColor("#AAA2B2"), 1))
                painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter,
                    "RUSH ROYALE LIVE STREAM\nAwaiting game window feed (WinRR.exe)...",
                )
                return

            # 2. Draw scaled pixmap preserving aspect ratio
            widget_size = self.size()
            if widget_size.width() <= 0 or widget_size.height() <= 0:
                return
            transform = (
                Qt.TransformationMode.SmoothTransformation
                if widget_size.width() <= self._current_pixmap.width()
                and widget_size.height() <= self._current_pixmap.height()
                else Qt.TransformationMode.FastTransformation
            )
            scaled_pixmap = self._current_pixmap.scaled(
                widget_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                transform,
            )

            # Center pixmap inside widget
            dx = (self.width() - scaled_pixmap.width()) // 2
            dy = (self.height() - scaled_pixmap.height()) // 2
            self._target_draw_rect = QRect(dx, dy, scaled_pixmap.width(), scaled_pixmap.height())

            painter.drawPixmap(dx, dy, scaled_pixmap)

            # 3. Clean Monochrome Top-Left HUD Info Chip (FPS | Backend | State)
            hud_text = f"{self.fps_text}   |   {self.backend_text}   |   {self.screen_state_text}"
            painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            metrics = painter.fontMetrics()
            text_w = metrics.horizontalAdvance(hud_text) + 16
            text_h = metrics.height() + 8

            hud_rect = QRect(dx + 10, dy + 10, text_w, text_h)
            painter.setBrush(QColor(18, 18, 20, 220))
            painter.setPen(QPen(QColor("#303642"), 1))
            painter.drawRoundedRect(hud_rect, 3, 3)

            painter.setPen(QColor("#F1F3F5"))
            painter.drawText(hud_rect, Qt.AlignmentFlag.AlignCenter, hud_text)

            # 3b. Embedded In-Preview Recording Badge (● REC 00:42)
            if self.recording_active:
                rec_label = "PAUSED" if self.recording_paused else "REC"
                dot_color = QColor("#D2A95C") if self.recording_paused else QColor("#D26F6F")
                rec_full_text = f"●  {rec_label} {self.recording_duration}"

                painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
                rmetrics = painter.fontMetrics()
                rec_w = rmetrics.horizontalAdvance(rec_full_text) + 18
                rec_h = rmetrics.height() + 8
                badge_rect = QRect(dx + 10, dy + text_h + 16, rec_w, rec_h)

                # Background & Border
                painter.setBrush(QColor(18, 18, 20, 230))
                painter.setPen(QPen(QColor("#303642"), 1))
                painter.drawRoundedRect(badge_rect, 4, 4)

                # Draw Accent Dot
                dot_w = rmetrics.horizontalAdvance("● ")
                painter.setPen(dot_color)
                painter.drawText(
                    QRect(badge_rect.x() + 8, badge_rect.y(), dot_w, badge_rect.height()),
                    Qt.AlignmentFlag.AlignVCenter,
                    "●",
                )

                # Draw Text
                painter.setPen(QColor("#F1F3F5"))
                painter.drawText(
                    QRect(badge_rect.x() + 8 + dot_w, badge_rect.y(), badge_rect.width() - 8 - dot_w, badge_rect.height()),
                    Qt.AlignmentFlag.AlignVCenter,
                    f"{rec_label} {self.recording_duration}",
                )

            # 4. Embedded In-Preview Debug HUD (Compact / Full levels)
            if self._debug_level != DebugLevel.OFF and self._current_state is not None:
                self._paint_debug_hud(painter, self._target_draw_rect)

            # 5. Tactical In-Game AI Overlay (Neon Move Arrows & Keystone Protection)
            if self._tactical_overlay_enabled and self._current_state is not None:
                self._paint_tactical_overlay(painter, self._target_draw_rect)

        except Exception as e:
            logger.error(f"Error in GamePreviewWidget paintEvent: {e}", exc_info=True)
        finally:
            painter.end()

    def _paint_debug_hud(self, painter: QPainter, draw_rect: QRect) -> None:
        """
        Paints compact, non-intrusive cell borders and metadata inside GamePreviewWidget.
        Strictly adheres to adaptive scaling and cell confinement.
        """
        state = self._current_state
        if state is None:
            return

        dw = draw_rect.width()
        dh = draw_rect.height()
        ox = draw_rect.x()
        oy = draw_rect.y()

        calib = self._calibration
        bx = ox + int(calib.board_top_left_x * dw)
        by = oy + int(calib.board_top_left_y * dh)
        bw = int(calib.board_width * dw)
        bh = int(calib.board_height * dh)

        rows = max(1, calib.rows)
        cols = max(1, calib.cols)
        cell_w = bw / cols
        cell_h = bh / rows

        # Draw outer board boundary (thin graphite line)
        painter.setPen(QPen(QColor("#8F98A6"), 1, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(bx, by, bw, bh)

        # Adaptive typography scaling based on cell height
        font_size_main = max(8, min(14, int(cell_h * 0.18)))
        font_size_sub = max(7, min(12, int(cell_h * 0.15)))
        font_size_badge = max(7, min(11, int(cell_h * 0.13)))

        font_cell_id = QFont("Segoe UI", font_size_badge, QFont.Weight.Bold)
        font_main = QFont("Segoe UI", font_size_main, QFont.Weight.Bold)
        font_sub = QFont("Segoe UI", font_size_sub, QFont.Weight.Normal)

        level = self._debug_level

        for r in range(rows):
            for c in range(cols):
                cx = int(bx + c * cell_w)
                cy = int(by + r * cell_h)
                cw = int(cell_w)
                ch = int(cell_h)

                cell_rect = QRect(cx, cy, cw, ch)
                inner_rect = QRect(cx + 2, cy + 2, cw - 4, ch - 4)

                row_letter = ROW_LETTERS[r] if r < len(ROW_LETTERS) else f"R{r}"
                cell_label = f"{row_letter}{c + 1}"

                board_cell = state.board.get_cell(r, c)
                is_occupied = board_cell and board_cell.occupied and not board_cell.is_empty
                unit_name = board_cell.unit_type if (is_occupied and board_cell) else ""
                rank = board_cell.rank if (is_occupied and board_cell) else 0
                upg = board_cell.upgrade_level if (is_occupied and board_cell) else 1
                conf = int((board_cell.confidence if board_cell else 0.0) * 100)

                is_hovered = (self._hovered_cell == (r, c))

                # 1. Thin Cell Border (Monochrome Graphite)
                if is_hovered:
                    pen_color = QColor("#F1F3F5")  # Highlighted white border on hover
                    fill_color = QColor(245, 245, 245, 20)
                    pen_width = 2
                elif is_occupied:
                    pen_color = QColor(255, 255, 255, 45)  # Subtle translucent border
                    fill_color = Qt.BrushStyle.NoBrush  # 100% transparent fill so pawn graphics are crystal clear!
                    pen_width = 1
                else:
                    pen_color = QColor(112, 112, 120, 50)  # Dark muted gray for empty
                    fill_color = Qt.BrushStyle.NoBrush
                    pen_width = 1

                painter.setPen(QPen(pen_color, pen_width))
                painter.setBrush(fill_color)
                painter.drawRect(cell_rect)

                # 2. DEBUG COMPACT LEVEL: Thin border + short 'R3 • 94%'
                if level == DebugLevel.COMPACT:
                    if is_occupied:
                        tag_str = f"R{rank} • {conf}%"
                        painter.setFont(font_sub)
                        # Draw glass pill at bottom center strictly inside cell
                        tag_rect = QRect(cx + 3, cy + ch - int(cell_h * 0.22) - 2, cw - 6, int(cell_h * 0.22))
                        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
                        painter.setBrush(QColor(10, 14, 22, 50))
                        painter.drawRoundedRect(tag_rect, 4, 4)
                        text_color = QColor("#4ADE80") if conf >= 80 else QColor("#FBBF24")
                        # Drop shadow for readability
                        painter.setPen(QColor(0, 0, 0, 160))
                        painter.drawText(tag_rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, tag_str)
                        painter.setPen(text_color)
                        painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag_str)

                    # If hovered, also show small cell ID in top corner
                    if is_hovered:
                        painter.setFont(font_cell_id)
                        painter.setPen(QColor(241, 243, 245, 180))
                        painter.drawText(cx + 4, cy + int(cell_h * 0.18), cell_label)

                # 3. DEBUG FULL LEVEL: Transparent glassmorphic badges with clear pawn center
                elif level == DebugLevel.FULL:
                    # Top-left Cell ID (faint, subtle)
                    painter.setFont(font_cell_id)
                    painter.setPen(QColor(160, 175, 195, 110))
                    painter.drawText(cx + 4, cy + int(cell_h * 0.18), cell_label)

                    if is_occupied:
                        # Top-right Rank & Upgrade badge: R3 (compact glass pill)
                        ru_str = f"R{rank}" + (f"/U{upg}" if upg > 1 else "")
                        ru_w = max(22, int(cw * 0.30))
                        ru_h = max(13, int(cell_h * 0.18))
                        ru_rect = QRect(cx + cw - ru_w - 2, cy + 2, ru_w, ru_h)
                        painter.setFont(font_cell_id)
                        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
                        painter.setBrush(QColor(10, 14, 22, 50))
                        painter.drawRoundedRect(ru_rect, 3, 3)
                        # Drop shadow + text
                        painter.setPen(QColor(0, 0, 0, 160))
                        painter.drawText(ru_rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, ru_str)
                        painter.setPen(QColor("#E2E8F0"))
                        painter.drawText(ru_rect, Qt.AlignmentFlag.AlignCenter, ru_str)

                        # Center of cell is 100% CLEAR: pawn face, body, and star animations are completely visible!

                        # Bottom: Sleek translucent pill with Unit Name + Confidence
                        short_name = unit_name[:9] if len(unit_name) > 9 else unit_name
                        if short_name in ("UNKNOWN", "EMPTY", ""):
                            short_name = "?"

                        bottom_str = f"{short_name} {conf}%"
                        bottom_rect = QRect(cx + 2, cy + ch - int(cell_h * 0.22) - 2, cw - 4, int(cell_h * 0.22))
                        painter.setFont(font_sub)
                        painter.setPen(QPen(QColor(255, 255, 255, 35), 1))
                        painter.setBrush(QColor(10, 14, 22, 55))
                        painter.drawRoundedRect(bottom_rect, 4, 4)

                        text_color = QColor("#4ADE80") if conf >= 80 else (QColor("#FBBF24") if conf >= 50 else QColor("#F87171"))
                        # Drop shadow + text
                        painter.setPen(QColor(0, 0, 0, 160))
                        painter.drawText(bottom_rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, bottom_str)
                        painter.setPen(text_color)
                        painter.drawText(bottom_rect, Qt.AlignmentFlag.AlignCenter, bottom_str)

    def _paint_tactical_overlay(self, painter: QPainter, draw_rect: QRect) -> None:
        """
        Paints real-time in-game tactical AI overlays directly over the live Rush Royale stream:
        1. Golden protection aura around keystone DPS figures (Cultist center, Monk intersection).
        2. Neon tactical directional arrows from Source -> Target for the #1 recommended merge.
        3. Floating tactical pill banner at the bottom showing the exact recommended action & reasoning.
        """
        state = self._current_state
        if state is None or getattr(state, "board", None) is None:
            return

        dw = draw_rect.width()
        dh = draw_rect.height()
        ox = draw_rect.x()
        oy = draw_rect.y()

        calib = self._calibration
        bx = ox + int(calib.board_top_left_x * dw)
        by = oy + int(calib.board_top_left_y * dh)
        bw = int(calib.board_width * dw)
        bh = int(calib.board_height * dh)

        rows = max(1, calib.rows)
        cols = max(1, calib.cols)
        cell_w = bw / cols
        cell_h = bh / rows

        def get_cell_coords(lbl: str) -> Optional[Tuple[float, float, QRectF]]:
            lbl = lbl.strip().upper()
            if len(lbl) < 2:
                return None
            row_char = lbl[0]
            if row_char not in ROW_LETTERS:
                return None
            r = ROW_LETTERS.index(row_char)
            try:
                c = int(lbl[1:]) - 1
            except ValueError:
                return None
            if not (0 <= r < rows and 0 <= c < cols):
                return None
            cx = bx + c * cell_w + cell_w / 2.0
            cy = by + r * cell_h + cell_h / 2.0
            rect = QRectF(bx + c * cell_w, by + r * cell_h, cell_w, cell_h)
            return cx, cy, rect

        # 1. Golden Keystone Protection Aura
        for cell in state.board.cells:
            if not cell.is_empty and cell.rank >= 2:
                u = cell.unit_type.strip().lower()
                if u in ("cultist", "inquisitor", "monk", "bladedancer") and cell.rank >= 3:
                    coords = get_cell_coords(cell.label)
                    if coords:
                        _, _, cr = coords
                        painter.save()
                        painter.setPen(QPen(QColor(245, 158, 11, 170), 2, Qt.PenStyle.SolidLine))
                        painter.setBrush(QColor(245, 158, 11, 28))
                        painter.drawRoundedRect(cr.adjusted(3, 3, -3, -3), 6, 6)
                        painter.restore()

        # 2. Render Active Recommendation Arrow & Source/Target highlights
        rec = self._active_recommendation
        if rec is None or not getattr(rec, "source_cell", None):
            return

        src_lbl = getattr(rec, "source_cell", "")
        tgt_lbl = getattr(rec, "target_cell", "")
        kind = getattr(rec, "merge_kind", "standard")

        # Select color palette based on merge type
        if kind == "dryad_upgrade":
            accent = QColor("#10B981")  # Emerald green for guaranteed promotion
            glow = QColor(16, 185, 129, 65)
        elif kind == "harlequin_copy":
            accent = QColor("#A855F7")  # Cyber violet for Harlequin copy
            glow = QColor(168, 85, 247, 65)
        elif kind == "scrapper_consume":
            accent = QColor("#EC4899")  # Neon pink for Scrapper feed
            glow = QColor(236, 72, 153, 65)
        else:
            accent = QColor("#00F0FF")  # Electric cyan for standard merge
            glow = QColor(0, 240, 255, 65)

        src_info = get_cell_coords(src_lbl) if src_lbl else None
        tgt_info = get_cell_coords(tgt_lbl) if tgt_lbl else None

        if src_info:
            sx, sy, s_rect = src_info
            painter.save()
            painter.setPen(QPen(accent, 2))
            painter.setBrush(glow)
            painter.drawRoundedRect(s_rect.adjusted(2, 2, -2, -2), 6, 6)
            painter.restore()

        if tgt_info:
            tx, ty, t_rect = tgt_info
            painter.save()
            painter.setPen(QPen(accent, 2, Qt.PenStyle.DashLine))
            painter.setBrush(glow)
            painter.drawRoundedRect(t_rect.adjusted(2, 2, -2, -2), 6, 6)
            painter.restore()

        # Draw Neon Tactical Arrow from Source to Target
        if src_info and tgt_info and src_lbl != tgt_lbl:
            sx, sy, _ = src_info
            tx, ty, _ = tgt_info
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            # Outer glow beam
            glow_pen = QPen(glow, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(glow_pen)
            painter.drawLine(int(sx), int(sy), int(tx), int(ty))

            # Core neon line
            core_pen = QPen(accent, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(core_pen)
            painter.drawLine(int(sx), int(sy), int(tx), int(ty))

            # Directed arrowhead polygon
            angle = math.atan2(ty - sy, tx - sx)
            arrow_size = min(cell_w, cell_h) * 0.24
            tip_x = tx - math.cos(angle) * (arrow_size * 0.3)
            tip_y = ty - math.sin(angle) * (arrow_size * 0.3)

            p1 = QPoint(int(tip_x), int(tip_y))
            p2 = QPoint(
                int(tip_x - arrow_size * math.cos(angle - math.pi / 6)),
                int(tip_y - arrow_size * math.sin(angle - math.pi / 6)),
            )
            p3 = QPoint(
                int(tip_x - arrow_size * math.cos(angle + math.pi / 6)),
                int(tip_y - arrow_size * math.sin(angle + math.pi / 6)),
            )
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon([p1, p2, p3])
            painter.restore()

        # 3. In-Preview Floating Tactical Pill (Bottom Center)
        banner_text = getattr(rec, "action_summary", "")
        conf = getattr(rec, "confidence_pct", 0)
        why = getattr(rec, "why_points", [])
        top_why = why[0] if why else ""

        full_pill_text = f"★ AI BEST MOVE: {banner_text} ({conf}%) | {top_why}"
        painter.save()
        font_pill = QFont("Segoe UI", max(9, int(cell_h * 0.15)), QFont.Weight.Bold)
        painter.setFont(font_pill)
        p_metrics = painter.fontMetrics()
        p_w = p_metrics.horizontalAdvance(full_pill_text) + 26
        p_h = p_metrics.height() + 10
        pill_rect = QRect(ox + (dw - p_w) // 2, oy + dh - p_h - 12, p_w, p_h)

        # Gradient pill background
        painter.setBrush(QColor(14, 16, 24, 235))
        painter.setPen(QPen(accent, 1.5))
        painter.drawRoundedRect(pill_rect, p_h // 2, p_h // 2)

        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, full_pill_text)
        painter.restore()
