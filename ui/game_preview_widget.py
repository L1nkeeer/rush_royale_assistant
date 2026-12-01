"""
Game Preview Widget with Aspect Ratio Preservation and Embedded Debug HUD.
Supports:
1. Aspect ratio preservation (Letterbox/Pillarbox).
2. Non-blocking paintEvent: in steady state a frame repaint is ~3 blits
   (backdrop bars, frame, cached overlay layer) with no per-paint allocations.
3. Three Debug Levels:
   - DEBUG OFF: Pure Rush Royale image.
   - DEBUG COMPACT: Thin cell borders + short 'R3 94%' tag.
   - DEBUG FULL: Cell ID (A1), Unit Name, Rank/Upgrade (R3/U2), Confidence (94%).
4. Adaptive Scaling: Fonts, borders, and margins scale dynamically with preview size.
5. Strict Cell Clamping: Overlay graphics never spill outside cell bounds or the board.
6. Idle canvas: the same artwork as the video poster, so switching the video
   background off does not change the identity of the window.

Performance notes (why the code looks the way it does):
* The captured frame is resized ONCE per frame with OpenCV straight to the
  physical (HiDPI-aware) draw size and converted to a native 32-bit QImage
  (Format_RGB32 == BGRA bytes on little-endian).  The old path did
  numpy -> QImage -> QPixmap upload -> Qt SmoothTransformation every frame,
  which is the single most expensive thing this widget did.
* Conversion buffers are preallocated and reused (no 8 MB allocation per frame).
* The debug HUD and tactical overlay are rendered into one transparent pixmap
  that is rebuilt only when the board state, recommendation, hover cell,
  geometry or debug level changes.  Every other frame just blits it.
* HUD chips (FPS | backend | state, REC badge) are cached pixmaps keyed by text.
* Fonts, pens, brushes and colours are module-level constants.
* Antialiasing is only enabled when building cached layers, never for blits.
* The widget declares itself opaque when it covers every pixel, so Qt skips
  clearing the background before each paint.
"""

from __future__ import annotations

import logging
import math
import time
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygon,
    QRegion,
)
from PyQt6.QtWidgets import QWidget

from app.config import BoardCalibration
from game.game_state import GameState
from ui.qt_image import bgr_to_qimage

logger = logging.getLogger("GamePreviewWidget")

ROW_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H"]
_ROW_INDEX = {ch: i for i, ch in enumerate(ROW_LETTERS)}

UNIT_SHORT_NAMES = {
    "coldmage": "Cold",
    "priestess": "Priest",
    "shaman": "Shaman",
    "witch": "Witch",
    "clock": "Clock",
    "demonologist": "Demon",
    "harlequin": "HQ",
    "dryad": "Dryad",
    "trapper": "Trap",
    "inquisitor": "Inq",
    "cultist": "Cult",
    "monk": "Monk",
    "blade_dancer": "BD",
    "bladedancer": "BD",
    "bruiser": "Bruiser",
    "boreas": "Boreas",
}

_KEYSTONE_UNITS = frozenset(("cultist", "inquisitor", "monk", "bladedancer", "blade_dancer"))

_last_error_log_times: Dict[str, float] = {}


def _log_throttled_error(key: str, msg: str, exc: Exception, interval: float = 5.0) -> None:
    now = time.monotonic()
    last = _last_error_log_times.get(key, 0.0)
    if now - last >= interval:
        _last_error_log_times[key] = now
        logger.error(f"{msg}: {exc}", exc_info=True)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        v = val.strip().upper().replace(",", ".")
        try:
            if v.endswith("K"):
                return float(v[:-1]) * 1_000.0
            if v.endswith("M"):
                return float(v[:-1]) * 1_000_000.0
            return float(v)
        except ValueError:
            return default
    return default


def _safe_int(val: Any, default: int = 0) -> int:
    f = _safe_float(val, float(default))
    return int(round(f))
_UNKNOWN_UNITS = frozenset(("unknown", "empty", "none", ""))

# --------------------------------------------------------------------------- #
# Static paint resources (created once, never per paint)
# --------------------------------------------------------------------------- #
_FONT_FAMILY = "Segoe UI"

_C_CANVAS = QColor("#080A11")
_C_SCRIM = QColor(6, 8, 14, 84)
_C_PLACEHOLDER = QColor("#AAA2B2")
_C_PLACEHOLDER_EXT = QColor(220, 230, 240, 210)
_C_CHIP_BG = QColor(18, 18, 20, 220)
_C_BADGE_BG = QColor(18, 18, 20, 230)
_C_CHIP_BORDER = QColor("#303642")
_C_TEXT = QColor("#F1F3F5")
_C_REC_DOT = QColor("#D26F6F")
_C_PAUSE_DOT = QColor("#D2A95C")

_C_BOARD = QColor("#8F98A6")
_C_HOVER_BORDER = QColor("#F1F3F5")
_C_HOVER_FILL = QColor(245, 245, 245, 20)
_C_OCC_BORDER = QColor(255, 255, 255, 45)
_C_EMPTY_BORDER = QColor(112, 112, 120, 50)
_C_PILL_BORDER = QColor(255, 255, 255, 30)
_C_PILL_BORDER_FULL = QColor(255, 255, 255, 35)
_C_PILL_BG = QColor(10, 14, 22, 50)
_C_PILL_BG_FULL = QColor(10, 14, 22, 55)
_C_SHADOW = QColor(0, 0, 0, 160)
_C_GOOD = QColor("#4ADE80")
_C_WARN = QColor("#FBBF24")
_C_BAD = QColor("#F87171")
_C_ID_HOVER = QColor(241, 243, 245, 180)
_C_ID_FAINT = QColor(160, 175, 195, 110)
_C_RU_TEXT = QColor("#E2E8F0")
_C_KEYSTONE_PEN = QColor(245, 158, 11, 170)
_C_KEYSTONE_FILL = QColor(245, 158, 11, 28)

_PEN_BOARD = QPen(_C_BOARD, 1, Qt.PenStyle.DashLine)
_PEN_HOVER = QPen(_C_HOVER_BORDER, 2)
_PEN_OCC = QPen(_C_OCC_BORDER, 1)
_PEN_EMPTY = QPen(_C_EMPTY_BORDER, 1)
_PEN_PILL = QPen(_C_PILL_BORDER, 1)
_PEN_PILL_FULL = QPen(_C_PILL_BORDER_FULL, 1)
_PEN_CHIP = QPen(_C_CHIP_BORDER, 1)
_PEN_KEYSTONE = QPen(_C_KEYSTONE_PEN, 2, Qt.PenStyle.SolidLine)

# Fonts are created lazily (after QApplication exists) and then reused.
_FONTS: Dict[tuple, QFont] = {}


def _font(size: int, bold: bool = True) -> QFont:
    key = (size, bold)
    f = _FONTS.get(key)
    if f is None:
        f = QFont(_FONT_FAMILY, size, QFont.Weight.Bold if bold else QFont.Weight.Normal)
        _FONTS[key] = f
    return f

# (accent, glow) per merge kind
_MERGE_PALETTE: Dict[str, Tuple[QColor, QColor]] = {
    "dryad_upgrade": (QColor("#10B981"), QColor(16, 185, 129, 65)),
    "harlequin_copy": (QColor("#A855F7"), QColor(168, 85, 247, 65)),
    "scrapper_consume": (QColor("#EC4899"), QColor(236, 72, 153, 65)),
}
_MERGE_DEFAULT = (QColor("#00F0FF"), QColor(0, 240, 255, 65))

_ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
_ALIGN_VCENTER = Qt.AlignmentFlag.AlignVCenter
_NO_BRUSH = Qt.BrushStyle.NoBrush


class DebugLevel(str, Enum):
    OFF = "OFF"
    COMPACT = "COMPACT"
    FULL = "FULL"


def _new_layer(w_log: int, h_log: int, dpr: float) -> QPixmap:
    """Transparent, HiDPI-aware pixmap for cached overlay layers."""
    pm = QPixmap(max(1, int(math.ceil(w_log * dpr))), max(1, int(math.ceil(h_log * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


class GamePreviewWidget(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        # Last frame handed to set_frame (kept so a resize can re-render it).
        self._current_frame: Optional[np.ndarray] = None
        self._has_frame: bool = False
        # Display-ready frame: native 32-bit QImage at the exact physical draw
        # size, plus the numpy buffer that backs it (must stay alive).
        self._frame_image: Optional[QImage] = None
        self._frame_buf: Optional[np.ndarray] = None
        self._resize_buf: Optional[np.ndarray] = None
        self._frame_image_key: Tuple[int, int, int] = (0, 0, 0)  # (w, h, frame_seq)
        self._frame_seq: int = 0
        self._frame_pending: bool = False  # frame arrived but not yet converted
        self._last_failed_frame_seq: int = -1
        self._raw_fps: float = 0.0
        self._pixmap_compat: Optional[QPixmap] = None
        self._pixmap_compat_seq: int = -1

        self._current_state: Optional[GameState] = None
        self._calibration: BoardCalibration = BoardCalibration()

        self._debug_level: DebugLevel = DebugLevel.OFF
        self._hovered_cell: Optional[Tuple[int, int]] = None

        self.fps_text: str = "0.0 FPS"
        self.backend_text: str = "AUTO"
        self.screen_state_text: str = "IDLE"
        self._target_draw_rect: QRect = QRect()
        # Capture failure goes on screen; it used to only reach the log file.
        self.capture_error: Optional[str] = None

        # Recording Status Badge
        self.recording_active: bool = False
        self.recording_paused: bool = False
        self.recording_duration: str = "00:00"

        # Tactical AI In-Game Overlay (enabled on widget, disabled by main window per user request)
        self._active_recommendation: Optional[Any] = None
        self._tactical_overlay_enabled: bool = True
        self._external_recommendation_source: bool = False
        self._external_background: bool = False
        self._auto_mode_active: bool = False
        self._rec_engine: Optional[Any] = None
        self._last_evaluated_state_hash: Optional[str] = None

        # Overlay cache (debug HUD + tactical layer in one pixmap).
        self._state_version: int = 0
        self._state_hash_seen: Optional[str] = None
        self._state_needs_check: bool = False
        self._rec_version: int = 0
        self._calib_version: int = 0
        self._overlay_pixmap: Optional[QPixmap] = None
        self._overlay_key: Optional[tuple] = None

        # HUD chip caches: text -> pixmap
        self._chip_cache: Dict[tuple, QPixmap] = {}
        self._hud_text_h: Optional[int] = None

        # Font-fit cache for FULL debug badges: (text, avail_w, base_pt) -> QFont
        self._fit_font_cache: Dict[tuple, QFont] = {}

        self.setMinimumSize(320, 240)
        self.setStyleSheet("background-color: #08070D; border: none;")
        self.setMouseTracking(True)
        # We paint every pixel ourselves; don't let Qt erase first.
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._update_opaque_flag()

        # The idle canvas is a still frame of the background artwork.
        self._backdrop: Optional[QImage] = None
        self._backdrop_scaled: Optional[QPixmap] = None
        self._backdrop_scaled_key: Tuple[int, int, float] = (0, 0, 0.0)
        default_backdrop = (
            Path(__file__).resolve().parent.parent / "assets" / "ui" / "background_poster.jpg"
        )
        if default_backdrop.is_file():
            self.set_backdrop(str(default_backdrop))

    # ------------------------------------------------------------------ #
    # Compatibility: some callers/tests read _current_pixmap directly.
    # Built lazily, never used in the hot path.
    # ------------------------------------------------------------------ #
    @property
    def _current_pixmap(self) -> Optional[QPixmap]:
        if not self._has_frame or self._current_frame is None:
            return None
        if self._pixmap_compat is None or self._pixmap_compat_seq != self._frame_seq:
            qimg = bgr_to_qimage(self._current_frame)
            self._pixmap_compat = QPixmap.fromImage(qimg) if qimg is not None else None
            self._pixmap_compat_seq = self._frame_seq
        return self._pixmap_compat

    def _update_opaque_flag(self) -> None:
        opaque = (not self._external_background) or self._has_frame
        if self.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent) != opaque:
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, opaque)

    @property
    def tactical_overlay_enabled(self) -> bool:
        return self._tactical_overlay_enabled

    def set_tactical_overlay_enabled(self, enabled: bool) -> None:
        if self._tactical_overlay_enabled != enabled:
            self._tactical_overlay_enabled = enabled
            self.update()

    def set_active_recommendation(self, rec: Optional[Any]) -> None:
        """Explicitly sets the active AI recommendation for tactical arrow overlay rendering."""
        self._active_recommendation = rec
        self._rec_version += 1
        self.update()

    def clear_frame(self) -> None:
        """Clears the stored frame and resets preview to idle placeholder canvas."""
        self._current_frame = None
        self._frame_image = None
        self._frame_buf = None
        self._has_frame = False
        self._frame_pending = False
        self._frame_seq += 1
        self._current_state = None
        self._active_recommendation = None
        self._last_evaluated_state_hash = None
        self._overlay_pixmap = None
        self._overlay_key = None
        self.screen_state_text = "IDLE"
        self._state_version += 1
        self._rec_version += 1
        self._update_opaque_flag()
        self.update()

    def set_external_recommendation_source(self, enabled: bool) -> None:
        """Uses recommendations supplied by ShadowAI instead of local fallback scoring."""
        self._external_recommendation_source = enabled
        self._active_recommendation = None
        self._rec_version += 1
        if enabled:
            self._rec_engine = None
            self._last_evaluated_state_hash = None
        self.update()

    def set_external_background(self, enabled: bool) -> None:
        """Lets a video background behind this widget show through while idle."""
        enabled = bool(enabled)
        if enabled == self._external_background:
            return
        self._external_background = enabled
        self.setStyleSheet(
            "background-color: transparent; border: none;"
            if self._external_background
            else "background-color: #08070D; border: none;"
        )
        self._update_opaque_flag()
        self.update()

    def set_backdrop(self, image_path: Optional[str]) -> None:
        """Sets the still artwork painted behind an empty or idle feed."""
        self._backdrop = None
        self._backdrop_scaled = None
        self._backdrop_scaled_key = (0, 0, 0.0)
        if image_path:
            path = Path(image_path)
            if not path.is_file():
                logger.warning("Preview backdrop not found: %s", path)
            else:
                image = QImage(str(path))
                if image.isNull():
                    logger.warning("Preview backdrop could not be decoded: %s", path)
                else:
                    if image.width() > 1920:
                        image = image.scaledToWidth(
                            1920, Qt.TransformationMode.SmoothTransformation
                        )
                    self._backdrop = image
        self.update()

    @staticmethod
    def _cover_source(image: QImage, width: int, height: int) -> QRect:
        """Returns the centred source rect that fills ``width`` x ``height``."""
        source_w = max(1, image.width())
        source_h = max(1, image.height())
        target_ratio = width / max(1, height)
        source_ratio = source_w / source_h
        if source_ratio > target_ratio:
            crop_w = max(1, int(round(source_h * target_ratio)))
            return QRect((source_w - crop_w) // 2, 0, crop_w, source_h)
        crop_h = max(1, int(round(source_w / target_ratio)))
        return QRect(0, (source_h - crop_h) // 2, source_w, crop_h)

    def _backdrop_for(self, width: int, height: int) -> Optional[QPixmap]:
        """Cover-cropped artwork with the scrim pre-baked, cached per geometry.

        Returned as a device-format QPixmap so drawing it is a plain memcpy-like
        blit instead of a format conversion + a second full-widget alpha fill.
        """
        if self._backdrop is None:
            return None
        dpr = self.devicePixelRatioF()
        key = (width, height, dpr)
        if self._backdrop_scaled is not None and self._backdrop_scaled_key == key:
            return self._backdrop_scaled
        pw = max(1, int(round(width * dpr)))
        ph = max(1, int(round(height * dpr)))
        cropped = self._backdrop.copy(self._cover_source(self._backdrop, width, height))
        scaled = cropped.scaled(
            pw, ph, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        ).convertToFormat(QImage.Format.Format_RGB32)
        p = QPainter(scaled)
        p.fillRect(scaled.rect(), _C_SCRIM)
        p.end()
        pm = QPixmap.fromImage(scaled)
        pm.setDevicePixelRatio(dpr)
        self._backdrop_scaled = pm
        self._backdrop_scaled_key = key
        return pm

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
        self._calib_version += 1
        self.update()

    def set_recording_status(self, active: bool, duration_str: str = "00:00", paused: bool = False) -> None:
        """Sets recording badge state for in-preview top-left indicator."""
        if (
            active == self.recording_active
            and duration_str == self.recording_duration
            and paused == self.recording_paused
        ):
            return
        self.recording_active = active
        self.recording_duration = duration_str
        self.recording_paused = paused
        self.update()

    def set_capture_error(self, message: Optional[str]) -> None:
        """Shows or clears the capture-failure banner."""
        cleaned = (message or "").strip() or None
        if cleaned == self.capture_error:
            return
        self.capture_error = cleaned
        self.update()

    def set_auto_mode_active(self, active: bool) -> None:
        pass

    def _feed_placeholder_text(self) -> str:
        if self.capture_error:
            return f"NO GAME FEED\n{self.capture_error}"
        return "RUSH ROYALE LIVE STREAM\nAwaiting game window feed..."

    # ------------------------------------------------------------------ #
    # Frame pipeline
    # ------------------------------------------------------------------ #
    def _fit_rect(self, src_w: int, src_h: int) -> QRect:
        """Aspect-preserving, centred draw rect (logical px) for a source size."""
        ww = max(1, self.width())
        wh = max(1, self.height())
        scale = min(ww / src_w, wh / src_h)
        dw = max(1, int(src_w * scale))
        dh = max(1, int(src_h * scale))
        return QRect((ww - dw) // 2, (wh - dh) // 2, dw, dh)

    def _prepare_frame_image(self) -> None:
        """Resize + convert the stored frame to a native QImage at draw size.

        Runs at most once per (frame, size): OpenCV resizes straight to the
        physical target size (one SIMD pass, GIL released) and writes BGRA
        into a reused buffer that QImage wraps without copying.
        """
        frame = self._current_frame
        if frame is None:
            self._frame_image = None
            return
        h, w = frame.shape[:2]
        rect = self._fit_rect(w, h)
        dpr = self.devicePixelRatioF()
        pw = max(1, int(round(rect.width() * dpr)))
        ph = max(1, int(round(rect.height() * dpr)))
        key = (pw, ph, self._frame_seq)
        self._target_draw_rect = rect
        if self._frame_image is not None and self._frame_image_key == key:
            return
        if self._frame_seq == self._last_failed_frame_seq:
            return

        try:
            if frame.dtype != np.uint8:
                # Rare path: let the project helper deal with exotic formats.
                qimg = bgr_to_qimage(frame)
                if qimg is None:
                    return
                img = qimg.scaled(
                    pw, ph, Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ).convertToFormat(QImage.Format.Format_RGB32)
                img.setDevicePixelRatio(dpr)
                self._frame_image = img
                self._frame_buf = None
                self._frame_image_key = key
                return

            channels = 1 if frame.ndim == 2 else frame.shape[2]
            if (w, h) != (pw, ph):
                interp = cv2.INTER_LINEAR
                rshape = (ph, pw) if channels == 1 else (ph, pw, channels)
                if self._resize_buf is None or self._resize_buf.shape != rshape:
                    self._resize_buf = np.empty(rshape, dtype=np.uint8)
                resized = cv2.resize(frame, (pw, ph), dst=self._resize_buf, interpolation=interp)
                if resized is not self._resize_buf:
                    self._resize_buf = resized
            else:
                resized = frame

            if self._frame_buf is None or self._frame_buf.shape != (ph, pw, 4):
                self._frame_buf = np.empty((ph, pw, 4), dtype=np.uint8)
            buf = self._frame_buf
            if channels == 4:
                np.copyto(buf, resized)
                buf[..., 3] = 255
            elif channels == 3:
                cv2.cvtColor(resized, cv2.COLOR_BGR2BGRA, dst=buf)
            else:
                cv2.cvtColor(resized, cv2.COLOR_GRAY2BGRA, dst=buf)

            # Format_RGB32 on little-endian == bytes B,G,R,A: the raster
            # engine's native format, so drawImage is a straight copy.
            img = QImage(buf.data, pw, ph, buf.strides[0], QImage.Format.Format_RGB32)
            img.setDevicePixelRatio(dpr)
            self._frame_image = img
            self._frame_image_key = key
        except Exception as e:  # never let a bad frame kill the paint loop
            self._last_failed_frame_seq = self._frame_seq
            logger.debug(f"Frame conversion failed: {e}")
            self._frame_image = None

    def set_frame(
        self,
        frame: Optional[np.ndarray],
        state: Optional[GameState] = None,
        fps: Optional[float] = None,
        backend: Optional[str] = None,
        screen_state: Optional[str] = None,
    ) -> None:
        """Updates frame and schedules repaint without blocking caller.

        Conversion is done here (not in paintEvent) so a capture engine that
        reuses its numpy buffer can never cause a torn frame, but it's skipped
        entirely while the widget is hidden/minimised and done lazily later.
        """
        if frame is not None and frame.size > 0:
            if self.isVisible() and not self.window().isMinimized():
                self._current_frame = frame
                self._frame_seq += 1
                if not self._has_frame:
                    self._has_frame = True
                    self._update_opaque_flag()
                self._prepare_frame_image()
                self._frame_pending = False
            else:
                # Frame conversion is deferred: copy buffer to prevent tearing
                self._current_frame = frame.copy()
                self._frame_seq += 1
                if not self._has_frame:
                    self._has_frame = True
                    self._update_opaque_flag()
                self._frame_pending = True

        if fps is not None:
            self._raw_fps = max(0.0, float(fps))
            self.fps_text = f"{self._raw_fps:.1f} FPS"
        if backend is not None:
            self.backend_text = backend.split("-")[0]
        if screen_state is not None:
            self.screen_state_text = screen_state

        if state is not None:
            self._current_state = state
            self._state_needs_check = True
            eff_screen = str(
                screen_state or getattr(state, "game_screen_state", "") or self.screen_state_text or ""
            ).upper()
            board_obj = getattr(state, "board", None)
            occupied = getattr(state, "occupied_cells_count", 0) or (
                sum(1 for c in getattr(board_obj, "cells", []) if not getattr(c, "is_empty", True))
                if board_obj is not None
                else 0
            )
            if eff_screen != "IN_MATCH" or occupied <= 0:
                if self._active_recommendation is not None:
                    self._active_recommendation = None
                    self._rec_version += 1
                self._last_evaluated_state_hash = None
            elif not self._external_recommendation_source and self._tactical_overlay_enabled:
                try:
                    s_hash = getattr(state, "frame_id", None) or (
                        state.compute_state_hash() if hasattr(state, "compute_state_hash") else None
                    )
                    if s_hash is None:
                        s_hash = f"seq_{self._frame_seq}"
                    s_hash_str = str(s_hash)
                    if s_hash_str != self._last_evaluated_state_hash:
                        self._last_evaluated_state_hash = s_hash_str
                        if self._rec_engine is None:
                            from ai.recommendation_engine import RecommendationEngine
                            self._rec_engine = RecommendationEngine()
                        from ai.recommendation_engine import AIConfidenceState
                        recs = self._rec_engine.get_top_recommendations(
                            state, confidence_state=AIConfidenceState.READY, top_n=1
                        )
                        self._active_recommendation = recs[0] if recs else None
                        self._rec_version += 1
                except Exception as e:
                    logger.debug(f"Tactical preview recommendation update skipped: {e}")

        self.update()

    def resizeEvent(self, event) -> None:
        # Geometry changed: frame image and overlay will be rebuilt lazily.
        self._frame_image_key = (0, 0, 0)
        super().resizeEvent(event)

    def changeEvent(self, event) -> None:
        if event is not None and event.type() == QEvent.Type.DevicePixelRatioChange:
            self._frame_image_key = (0, 0, 0)
            self._overlay_key = None
            self._backdrop_scaled_key = (0, 0, 0.0)
            self.update()
        super().changeEvent(event)

    # ------------------------------------------------------------------ #
    # Mouse
    # ------------------------------------------------------------------ #
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Tracks hovered board cell for interactive inspect label."""
        if self._debug_level == DebugLevel.OFF or self._target_draw_rect.isEmpty():
            self._hovered_cell = None
            super().mouseMoveEvent(event)
            return

        cell = self._pos_to_cell(event.position().toPoint())
        if cell != self._hovered_cell:
            self._hovered_cell = cell
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_cell is not None:
            self._hovered_cell = None
            self.update()
        super().leaveEvent(event)

    def _board_geometry(self, draw_rect: QRect) -> Tuple[int, int, int, int, int, int]:
        calib = self._calibration
        dw = draw_rect.width()
        dh = draw_rect.height()
        bx = draw_rect.x() + int(calib.board_top_left_x * dw)
        by = draw_rect.y() + int(calib.board_top_left_y * dh)
        bw = int(calib.board_width * dw)
        bh = int(calib.board_height * dh)
        return bx, by, bw, bh, max(1, calib.rows), max(1, calib.cols)

    def _pos_to_cell(self, pos: QPoint) -> Optional[Tuple[int, int]]:
        """Maps widget point to grid cell (row, col) if inside board."""
        draw_rect = self._target_draw_rect
        if not draw_rect.contains(pos):
            return None
        bx, by, bw, bh, rows, cols = self._board_geometry(draw_rect)
        px = pos.x() - bx
        py = pos.y() - by
        if px < 0 or py < 0 or px >= bw or py >= bh or bw <= 0 or bh <= 0:
            return None
        c = int(px * cols / bw)
        r = int(py * rows / bh)
        if 0 <= r < rows and 0 <= c < cols:
            return (r, c)
        return None

    # ------------------------------------------------------------------ #
    # Cached HUD chips
    # ------------------------------------------------------------------ #
    def _chip(self, key: tuple, builder) -> QPixmap:
        pm = self._chip_cache.get(key)
        if pm is None:
            if len(self._chip_cache) > 64:  # fps text changes; keep cache small
                self._chip_cache.clear()
            pm = builder()
            self._chip_cache[key] = pm
        return pm

    def _build_hud_chip(self, text: str, dpr: float) -> QPixmap:
        fm = QFontMetrics(_font(10))
        w = fm.horizontalAdvance(text) + 16
        h = fm.height() + 8
        pm = _new_layer(w + 1, h + 1, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRect(0, 0, w, h)
        p.setBrush(_C_CHIP_BG)
        p.setPen(_PEN_CHIP)
        p.drawRoundedRect(rect, 3, 3)
        p.setFont(_font(10))
        p.setPen(_C_TEXT)
        p.drawText(rect, _ALIGN_CENTER, text)
        p.end()
        return pm

    def _build_rec_badge(self, label: str, duration: str, paused: bool, dpr: float) -> QPixmap:
        fm = QFontMetrics(_font(10))
        full = f"●  {label} {duration}"
        w = fm.horizontalAdvance(full) + 18
        h = fm.height() + 8
        pm = _new_layer(w + 1, h + 1, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRect(0, 0, w, h)
        p.setBrush(_C_BADGE_BG)
        p.setPen(_PEN_CHIP)
        p.drawRoundedRect(rect, 4, 4)
        p.setFont(_font(10))
        dot_w = fm.horizontalAdvance("● ")
        p.setPen(_C_PAUSE_DOT if paused else _C_REC_DOT)
        p.drawText(QRect(8, 0, dot_w, h), _ALIGN_VCENTER, "●")
        p.setPen(_C_TEXT)
        p.drawText(QRect(8 + dot_w, 0, w - 8 - dot_w, h), _ALIGN_VCENTER, f"{label} {duration}")
        p.end()
        return pm

    # ------------------------------------------------------------------ #
    # Cached overlay layer (debug HUD + tactical)
    # ------------------------------------------------------------------ #
    def _refresh_state_version(self) -> None:
        """Bumps _state_version only if the board actually changed."""
        if not self._state_needs_check:
            return
        self._state_needs_check = False
        state = self._current_state
        s_hash = None
        if state is not None and hasattr(state, "compute_state_hash"):
            try:
                s_hash = state.compute_state_hash()
            except Exception:
                s_hash = None
        if s_hash is None or s_hash != self._state_hash_seen:
            self._state_hash_seen = s_hash
            self._state_version += 1

    def _overlay_layer(self, draw_rect: QRect) -> Optional[QPixmap]:
        want_debug = self._debug_level != DebugLevel.OFF
        want_tactical = self._tactical_overlay_enabled
        if self._current_state is None or not (want_debug or want_tactical):
            return None
        self._refresh_state_version()
        dpr = self.devicePixelRatioF()
        c = self._calibration
        calib_key = (
            round(getattr(c, "board_top_left_x", 0.0), 4),
            round(getattr(c, "board_top_left_y", 0.0), 4),
            round(getattr(c, "board_width", 0.0), 4),
            round(getattr(c, "board_height", 0.0), 4),
            getattr(c, "rows", 3),
            getattr(c, "cols", 5),
        )
        key = (
            draw_rect.x(), draw_rect.y(), draw_rect.width(), draw_rect.height(), dpr,
            self._debug_level, self._hovered_cell if want_debug else None, want_tactical,
            self.screen_state_text,
            self._state_version, self._rec_version, self._calib_version, calib_key,
        )
        if self._overlay_pixmap is not None and self._overlay_key == key:
            return self._overlay_pixmap

        # Layer covers just the frame rect; painted in widget coords via translate.
        pm = _new_layer(draw_rect.width(), draw_rect.height(), dpr)
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.translate(-draw_rect.x(), -draw_rect.y())
            if want_debug:
                self._paint_debug_hud(p, draw_rect)
            if want_tactical:
                self._paint_tactical_overlay(p, draw_rect)
        except Exception as e:
            _log_throttled_error("overlay_render", "Overlay render failed", e)
        finally:
            p.end()
        self._overlay_pixmap = pm
        self._overlay_key = key
        return pm

    # ------------------------------------------------------------------ #
    # Paint
    # ------------------------------------------------------------------ #
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            # Blits only: no AA / smooth transform needed (everything is
            # pre-scaled to exact physical size).
            rect = self.rect()

            if not self._has_frame:
                if not self._external_background:
                    backdrop = self._backdrop_for(max(1, self.width()), max(1, self.height()))
                    if backdrop is not None:
                        painter.drawPixmap(0, 0, backdrop)
                    else:
                        painter.fillRect(rect, _C_CANVAS)
                txt = self._feed_placeholder_text()
                if txt:
                    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
                    painter.setPen(_C_PLACEHOLDER_EXT if self._external_background else _C_PLACEHOLDER)
                    painter.setFont(_font(11))
                    painter.drawText(rect, _ALIGN_CENTER, txt)
                return

            if self._frame_pending or self._frame_image is None or self._frame_image_key[2] != self._frame_seq \
                    or self._frame_image_key[:2] == (0, 0):
                self._prepare_frame_image()
                self._frame_pending = False
            img = self._frame_image
            draw_rect = self._target_draw_rect
            if img is None or draw_rect.isEmpty():
                painter.fillRect(rect, _C_CANVAS)
                return

            # Letterbox/pillarbox bars only: the frame covers the rest, so we
            # don't overdraw the full widget with the backdrop every frame.
            if draw_rect != rect:
                bars = QRegion(rect).subtracted(QRegion(draw_rect))
                painter.setClipRegion(bars)
                backdrop = self._backdrop_for(max(1, self.width()), max(1, self.height()))
                if backdrop is not None:
                    painter.drawPixmap(0, 0, backdrop)
                else:
                    painter.fillRect(rect, _C_CANVAS)
                painter.setClipping(False)

            dx, dy = draw_rect.x(), draw_rect.y()
            painter.drawImage(dx, dy, img)

            dpr = self.devicePixelRatioF()

            # HUD chip: FPS | Backend | State
            dps_text = ""
            state_obj = self._current_state
            in_match_hud = (
                state_obj is not None
                and (
                    str(self.screen_state_text or "").upper() == "IN_MATCH"
                    or str(getattr(state_obj, "game_screen_state", "") or "").upper() == "IN_MATCH"
                )
                and (
                    getattr(state_obj, "occupied_cells_count", 0) > 0
                    or (getattr(state_obj, "board", None) is not None and getattr(state_obj.board, "occupied_count", 0) > 0)
                )
            )
            if in_match_hud and getattr(state_obj, "damage_rate", None) is not None:
                dr = _safe_float(state_obj.damage_rate, 0.0)
                dr_str = f"{dr / 1_000_000:.1f}M" if dr >= 1_000_000 else (f"{dr / 1_000:.0f}K" if dr >= 1_000 else f"{dr:.0f}")
                dps_text = f"   |   DPS {dr_str}/s"
            hud_text = f"{self.fps_text}   |   {self.backend_text}   |   {self.screen_state_text}{dps_text}"
            chip = self._chip(("hud", hud_text, dpr), lambda: self._build_hud_chip(hud_text, dpr))
            painter.drawPixmap(dx + 10, dy + 10, chip)

            if self.capture_error:
                p_text = f"CAPTURE ERROR: {self.capture_error}"
                fm = QFontMetrics(_font(11, True))
                bw = min(draw_rect.width() - 20, fm.horizontalAdvance(p_text) + 24)
                bh = fm.height() + 14
                bx = dx + (draw_rect.width() - bw) // 2
                by = dy + (draw_rect.height() - bh) // 2
                err_rect = QRect(bx, by, bw, bh)
                painter.setBrush(QColor(180, 20, 20, 220))
                painter.setPen(QPen(QColor(255, 100, 100), 1.5))
                painter.drawRoundedRect(err_rect, 6, 6)
                painter.setFont(_font(11, True))
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(err_rect, _ALIGN_CENTER, p_text)

            if self.recording_active:
                label = "PAUSED" if self.recording_paused else "REC"
                dur = self.recording_duration
                paused = self.recording_paused
                badge = self._chip(
                    ("rec", label, dur, paused, dpr),
                    lambda: self._build_rec_badge(label, dur, paused, dpr),
                )
                if self._hud_text_h is None:
                    self._hud_text_h = QFontMetrics(_font(10)).height() + 8
                painter.drawPixmap(dx + 10, dy + self._hud_text_h + 16, badge)

            overlay = self._overlay_layer(draw_rect)
            if overlay is not None:
                painter.drawPixmap(dx, dy, overlay)

        except Exception as e:
            _log_throttled_error("paint_event", "Error in GamePreviewWidget paintEvent", e)
        finally:
            painter.end()

    # ------------------------------------------------------------------ #
    # Overlay renderers (called only when the cached layer is rebuilt)
    # ------------------------------------------------------------------ #
    def _fit_font(self, base: QFont, text: str, avail_w: int) -> QFont:
        key = (text, avail_w, base.pointSize())
        f = self._fit_font_cache.get(key)
        if f is not None:
            return f
        f = QFont(base)
        pt = f.pointSize()
        fm = QFontMetrics(f)
        while pt > 5 and fm.horizontalAdvance(text) > avail_w:
            pt -= 1
            f.setPointSize(pt)
            fm = QFontMetrics(f)
        if len(self._fit_font_cache) > 512:
            self._fit_font_cache.clear()
        self._fit_font_cache[key] = f
        return f

    def _paint_debug_hud(self, painter: QPainter, draw_rect: QRect) -> None:
        """
        Paints compact, non-intrusive cell borders and metadata inside GamePreviewWidget.
        Strictly adheres to adaptive scaling and cell confinement.
        """
        state = self._current_state
        if state is None:
            return

        bx, by, bw, bh, rows, cols = self._board_geometry(draw_rect)
        cell_w = bw / cols
        cell_h = bh / rows

        painter.setPen(_PEN_BOARD)
        painter.setBrush(_NO_BRUSH)
        painter.drawRect(bx, by, bw, bh)

        font_size_sub = max(7, min(12, int(cell_h * 0.15)))
        font_size_badge = max(7, min(11, int(cell_h * 0.13)))
        font_cell_id = _font(font_size_badge, True)
        font_sub = _font(font_size_sub, False)

        level = self._debug_level
        hovered = self._hovered_cell
        pill_h = int(cell_h * 0.22)
        id_dy = int(cell_h * 0.18)
        cw = int(cell_w)
        ch = int(cell_h)
        get_cell = state.board.get_cell

        for r in range(rows):
            row_letter = ROW_LETTERS[r] if r < len(ROW_LETTERS) else f"R{r}"
            cy = int(by + r * cell_h)
            for c in range(cols):
                try:
                    cx = int(bx + c * cell_w)
                    board_cell = get_cell(r, c)
                    is_occupied = bool(board_cell and getattr(board_cell, "occupied", False) and not getattr(board_cell, "is_empty", False))
                    raw_conf = _safe_float(getattr(board_cell, "confidence", 0.0) if board_cell else 0.0, 0.0)
                    conf = int(max(0.0, min(1.0, raw_conf)) * 100)
                    is_hovered = hovered == (r, c)

                    if is_hovered:
                        painter.setPen(_PEN_HOVER)
                        painter.setBrush(_C_HOVER_FILL)
                    else:
                        painter.setPen(_PEN_OCC if is_occupied else _PEN_EMPTY)
                        painter.setBrush(_NO_BRUSH)
                    painter.drawRect(cx, cy, cw, ch)

                    if level == DebugLevel.COMPACT:
                        if is_occupied and board_cell is not None:
                            rank = _safe_int(getattr(board_cell, "rank", 1), 1)
                            pawn_dmg_raw = (getattr(state, "pawn_damage", None) or {}).get(getattr(board_cell, "label", ""))
                            pawn_dmg = _safe_float(pawn_dmg_raw, 0.0)
                            if pawn_dmg > 0:
                                dmg_k = f"{pawn_dmg/1e6:.1f}M" if pawn_dmg >= 1e6 else (f"{pawn_dmg/1e3:.0f}K" if pawn_dmg >= 1e3 else f"{pawn_dmg:.0f}")
                                tag_str = f"R{rank} • {dmg_k}"
                            else:
                                tag_str = f"R{rank} • {conf}%"
                            painter.setFont(font_sub)
                            tag_rect = QRect(cx + 3, cy + ch - pill_h - 2, cw - 6, pill_h)
                            painter.setPen(_PEN_PILL)
                            painter.setBrush(_C_PILL_BG)
                            painter.drawRoundedRect(tag_rect, 4, 4)
                            painter.setPen(_C_SHADOW)
                            painter.drawText(tag_rect.translated(1, 1), _ALIGN_CENTER, tag_str)
                            painter.setPen(_C_GOOD if conf >= 80 else _C_WARN)
                            painter.drawText(tag_rect, _ALIGN_CENTER, tag_str)
                        if is_hovered:
                            painter.setFont(font_cell_id)
                            painter.setPen(_C_ID_HOVER)
                            painter.drawText(cx + 4, cy + id_dy, f"{row_letter}{c + 1}")

                    elif level == DebugLevel.FULL:
                        painter.setFont(font_cell_id)
                        painter.setPen(_C_ID_FAINT)
                        painter.drawText(cx + 4, cy + id_dy, f"{row_letter}{c + 1}")

                        if is_occupied and board_cell is not None:
                            rank = _safe_int(getattr(board_cell, "rank", 1), 1)
                            upg = _safe_int(getattr(board_cell, "upgrade_level", 1), 1)
                            ru_str = f"R{rank}/U{upg}" if upg > 1 else f"R{rank}"
                            ru_w = max(22, int(cw * 0.30))
                            ru_h = max(13, int(cell_h * 0.18))
                            ru_rect = QRect(cx + cw - ru_w - 2, cy + 2, ru_w, ru_h)
                            painter.setPen(_PEN_PILL)
                            painter.setBrush(_C_PILL_BG)
                            painter.drawRoundedRect(ru_rect, 3, 3)
                            painter.setPen(_C_SHADOW)
                            painter.drawText(ru_rect.translated(1, 1), _ALIGN_CENTER, ru_str)
                            painter.setPen(_C_RU_TEXT)
                            painter.drawText(ru_rect, _ALIGN_CENTER, ru_str)

                            unit_name = str(getattr(board_cell, "unit_type", "") or "")
                            clean_key = unit_name.strip().lower()
                            short_name = UNIT_SHORT_NAMES.get(clean_key)
                            if short_name is None:
                                short_name = "?" if clean_key in _UNKNOWN_UNITS else unit_name.capitalize()[:7]

                            pawn_dmg_raw = (getattr(state, "pawn_damage", None) or {}).get(getattr(board_cell, "label", ""))
                            pawn_dmg = _safe_float(pawn_dmg_raw, 0.0)
                            if pawn_dmg > 0:
                                dmg_k = f"{pawn_dmg/1e6:.1f}M" if pawn_dmg >= 1e6 else (f"{pawn_dmg/1e3:.0f}K" if pawn_dmg >= 1e3 else f"{pawn_dmg:.0f}")
                                bottom_str = f"{short_name} • {dmg_k}"
                            else:
                                bottom_str = f"{short_name} {conf}%"
                            bottom_rect = QRect(cx + 2, cy + ch - pill_h - 2, cw - 4, pill_h)
                            painter.setFont(self._fit_font(font_sub, bottom_str, bottom_rect.width() - 4))
                            painter.setPen(_PEN_PILL_FULL)
                            painter.setBrush(_C_PILL_BG_FULL)
                            painter.drawRoundedRect(bottom_rect, 4, 4)
                            painter.setPen(_C_SHADOW)
                            painter.drawText(bottom_rect.translated(1, 1), _ALIGN_CENTER, bottom_str)
                            painter.setPen(_C_GOOD if conf >= 80 else (_C_WARN if conf >= 50 else _C_BAD))
                            painter.drawText(bottom_rect, _ALIGN_CENTER, bottom_str)
                except Exception:
                    continue

    def _paint_tactical_overlay(self, painter: QPainter, draw_rect: QRect) -> None:
        """
        Paints tactical AI overlays over the live stream:
        1. Golden protection aura around keystone DPS figures.
        2. Neon directional arrow Source -> Target for the #1 recommended merge.
        """
        state = self._current_state
        if state is None or getattr(state, "board", None) is None:
            return
        occupied_count = getattr(state, "occupied_cells_count", 0) or sum(
            1 for c in getattr(state.board, "cells", []) if not getattr(c, "is_empty", True)
        )
        eff_screen = str(self.screen_state_text or getattr(state, "game_screen_state", "") or "").upper()
        state_screen = str(getattr(state, "game_screen_state", "") or "").upper()
        if occupied_count <= 0 or (eff_screen != "IN_MATCH" and state_screen != "IN_MATCH"):
            return

        bx, by, bw, bh, rows, cols = self._board_geometry(draw_rect)
        cell_w = bw / cols
        cell_h = bh / rows

        def get_cell_coords(lbl: str) -> Optional[Tuple[float, float, QRectF]]:
            lbl = lbl.strip().upper()
            if len(lbl) < 2:
                return None
            r = _ROW_INDEX.get(lbl[0])
            if r is None:
                return None
            try:
                c = int(lbl[1:]) - 1
            except ValueError:
                return None
            if not (0 <= r < rows and 0 <= c < cols):
                return None
            x0 = bx + c * cell_w
            y0 = by + r * cell_h
            return x0 + cell_w / 2.0, y0 + cell_h / 2.0, QRectF(x0, y0, cell_w, cell_h)

        # 1. Golden Keystone Protection Aura
        painter.setPen(_PEN_KEYSTONE)
        painter.setBrush(_C_KEYSTONE_FILL)
        for cell in getattr(state.board, "cells", []):
            try:
                rank = _safe_int(getattr(cell, "rank", 0), 0)
                if getattr(cell, "is_empty", False) or rank < 3:
                    continue
                clean_unit = str(getattr(cell, "unit_type", "") or "").strip().lower()
                clean_unit_key = clean_unit.replace("_", "")
                if clean_unit in _KEYSTONE_UNITS or clean_unit_key in _KEYSTONE_UNITS:
                    coords = get_cell_coords(getattr(cell, "label", ""))
                    if coords:
                        painter.drawRoundedRect(coords[2].adjusted(3, 3, -3, -3), 6, 6)
            except Exception:
                continue

        # 2. Active Recommendation
        rec = self._active_recommendation
        if rec is None or not getattr(rec, "source_cell", None):
            return

        src_lbl = getattr(rec, "source_cell", "")
        tgt_lbl = getattr(rec, "target_cell", "")
        palette_kind = getattr(rec, "merge_kind", "standard")
        accent, glow = _MERGE_PALETTE.get(palette_kind, _MERGE_DEFAULT)

        # For clearance (Scrapper / Dragon consume):
        # Ensure arrow points from sacrificial food pawn INTO dragon/scrapper
        is_clearance = (
            palette_kind in ("scrapper_consume", "dragon_consume")
            or "consume" in str(getattr(rec, "reason", "")).lower()
            or "deadlock" in str(getattr(rec, "reason", "")).lower()
        )
        if is_clearance and self._current_state and hasattr(self._current_state, "board") and self._current_state.board:
            c_src = self._current_state.board.get_cell_by_label(src_lbl)
            c_tgt = self._current_state.board.get_cell_by_label(tgt_lbl)
            u_src = str(getattr(c_src, "unit_type", "")).lower() if c_src else ""
            u_tgt = str(getattr(c_tgt, "unit_type", "")).lower() if c_tgt else ""
            if any(s in u_src for s in ("scrapper", "dragon", "herodragon")) and not any(s in u_tgt for s in ("scrapper", "dragon", "herodragon")):
                src_lbl, tgt_lbl = tgt_lbl, src_lbl

        src_info = get_cell_coords(src_lbl) if src_lbl else None
        tgt_info = get_cell_coords(tgt_lbl) if tgt_lbl else None

        painter.setBrush(glow)
        if src_info:
            painter.setPen(QPen(accent, 2))
            painter.drawRoundedRect(src_info[2].adjusted(2, 2, -2, -2), 6, 6)
        if tgt_info:
            painter.setPen(QPen(accent, 2, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(tgt_info[2].adjusted(2, 2, -2, -2), 6, 6)

        if src_info and tgt_info and src_lbl != tgt_lbl:
            sx, sy, _ = src_info
            tx, ty, _ = tgt_info
            painter.setPen(QPen(glow, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(int(sx), int(sy), int(tx), int(ty))
            painter.setPen(QPen(accent, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(int(sx), int(sy), int(tx), int(ty))

            angle = math.atan2(ty - sy, tx - sx)
            arrow_size = min(cell_w, cell_h) * 0.24
            tip_x = tx - math.cos(angle) * (arrow_size * 0.3)
            tip_y = ty - math.sin(angle) * (arrow_size * 0.3)
            a1 = angle - math.pi / 6
            a2 = angle + math.pi / 6
            p1 = QPoint(int(tip_x), int(tip_y))
            p2 = QPoint(int(tip_x - arrow_size * math.cos(a1)), int(tip_y - arrow_size * math.sin(a1)))
            p3 = QPoint(int(tip_x - arrow_size * math.cos(a2)), int(tip_y - arrow_size * math.sin(a2)))
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygon([p1, p2, p3]))
