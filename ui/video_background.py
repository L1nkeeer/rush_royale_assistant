"""User-supplied video used as a decorative background for the assistant window.

The widget is deliberately self-contained and fails soft: when Qt Multimedia is
missing, the file does not exist, or the codec cannot be decoded, it simply paints
nothing. It never raises into the Qt event loop and never intercepts mouse input.

Usage:
    bg = VideoBackground(r"C:\\videos\\space.mp4", parent=central_widget,
                         dim=0.55)
    bg.setGeometry(central_widget.rect())
    bg.lower()          # keep it behind every other child
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QEvent, QRectF, Qt, QUrl
from PyQt6.QtGui import QColor, QImage, QPainter, QRadialGradient
from PyQt6.QtWidgets import QWidget

logger = logging.getLogger("VideoBackground")

try:  # Qt Multimedia is optional; the app must start without it.
    from PyQt6.QtMultimedia import QMediaPlayer, QVideoSink

    _HAS_QT_MULTIMEDIA = True
except Exception:  # pragma: no cover - depends on the wheel
    QMediaPlayer = None  # type: ignore[assignment]
    QVideoSink = None  # type: ignore[assignment]
    _HAS_QT_MULTIMEDIA = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}


class VideoBackground(QWidget):
    """Plays *video_path* on a loop and paints it "cover"-cropped behind the UI."""

    def __init__(
        self,
        video_path: Optional[str | Path] = None,
        parent: Optional[QWidget] = None,
        dim: float = 0.55,
        max_frame_width: int = 1600,
        poster_path: Optional[str | Path] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("video_background")
        # Decoration only: never steal clicks, focus or the system background.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._dim = min(0.95, max(0.0, float(dim)))
        self._max_frame_width = max(320, int(max_frame_width))
        self._image: Optional[QImage] = None
        self._poster: Optional[QImage] = None
        self._path: Optional[Path] = None
        # The background is decorative: 20 fps is plenty and keeps the GUI
        # thread free for the live preview and the dashboard timers.
        self._frame_interval = 1.0 / 20.0
        self._last_frame_t = 0.0
        self._frames_received = 0
        self._invalid_frames = 0
        self._last_warning = ""

        self._player = None
        self._sink = None
        if _HAS_QT_MULTIMEDIA:
            self._player = QMediaPlayer(self)
            self._sink = QVideoSink(self)
            self._player.setVideoSink(self._sink)
            self._sink.videoFrameChanged.connect(self._on_video_frame)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.errorOccurred.connect(self._on_player_error)
            loops = getattr(QMediaPlayer, "Loops", None)
            if loops is not None and hasattr(loops, "Infinite"):
                self._player.setLoops(loops.Infinite)

        if video_path:
            self.set_source(video_path)
        if poster_path:
            self._load_poster(poster_path)

    # ------------------------------------------------------------------ public API
    @property
    def is_available(self) -> bool:
        """True when a video file was accepted and a player exists."""
        return self._player is not None and self._path is not None

    @property
    def frames_received(self) -> int:
        return self._frames_received

    @property
    def source_path(self) -> Optional[Path]:
        return self._path

    def set_source(self, video_path: str | Path) -> bool:
        """Accepts any absolute or project-relative path. Returns True if loaded."""
        if not _HAS_QT_MULTIMEDIA:
            logger.info("Qt Multimedia is not available; video background disabled")
            return False

        raw = str(video_path or "").strip().strip('"')
        if not raw:
            return False

        path = Path(raw)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        try:
            path = path.resolve()
        except OSError:
            pass

        if not path.is_file():
            logger.info("Video background not found: %s", path)
            return False
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            logger.warning("Unsupported video background format: %s", path.suffix)
            return False

        self._path = path
        self._image = None
        self._frames_received = 0
        self._invalid_frames = 0
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()
        logger.info("Video background loaded: %s", path)
        return True

    def set_dim(self, dim: float) -> None:
        self._dim = min(0.95, max(0.0, float(dim)))
        self.update()

    def set_active(self, active: bool) -> None:
        """Pauses decoding when the background is hidden in the UI."""
        if not self.is_available:
            return
        if active:
            self._player.play()
        else:
            self._player.pause()

    def stop(self) -> None:
        """Releases the decoder; safe to call on application shutdown."""
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except Exception:
                pass
        self._image = None

    # ------------------------------------------------------------------ Qt events
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.is_available:
            self._player.play()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self.is_available:
            self._player.pause()

    def changeEvent(self, event) -> None:
        """Stops decoding while the main window is minimised."""
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange or not self.is_available:
            return
        window = self.window()
        if window is None:
            return
        if window.isMinimized():
            self._player.pause()
        else:
            self._player.play()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update()

    def paintEvent(self, event) -> None:
        image = self._image if self._image is not None else self._poster
        source = self._cover_source(image)
        if image is None or source is None:
            return  # fully transparent: the window background shows through
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            # One scaling pass, straight into the widget rect.  The previous
            # implementation built a new scaled QImage + copy for every frame,
            # which made the GUI thread stutter on slower machines.
            painter.drawImage(QRectF(self.rect()), image, source)
            if self._dim > 0.0:
                painter.fillRect(self.rect(), QColor(7, 8, 13, int(255 * self._dim)))
            # Soft vignette keeps the video from competing with the dashboard.
            width = max(1, self.width())
            height = max(1, self.height())
            vignette = QRadialGradient(width / 2.0, height / 2.0, max(width, height) * 0.78)
            vignette.setColorAt(0.0, QColor(0, 0, 0, 0))
            vignette.setColorAt(0.65, QColor(0, 0, 0, 35))
            vignette.setColorAt(1.0, QColor(0, 0, 0, 135))
            painter.fillRect(self.rect(), vignette)
        finally:
            painter.end()

    # ------------------------------------------------------------------ frame handling
    def _on_video_frame(self, frame) -> None:
        try:
            if frame is None or not frame.isValid():
                return
            image = frame.toImage()
            if image is None or image.isNull():
                self._invalid_frames += 1
                if self._invalid_frames == 30:
                    logger.warning(
                        "Video background: frames arrive but cannot be converted to QImage"
                    )
                return
            if image.width() > self._max_frame_width:
                image = image.scaledToWidth(
                    self._max_frame_width, Qt.TransformationMode.SmoothTransformation
                )
            now = time.monotonic()
            if now - self._last_frame_t < self._frame_interval:
                return  # throttle decorative playback to ~20 fps
            self._last_frame_t = now
            self._image = image
            self._frames_received += 1
            self.update()
        except Exception as exc:  # never let a decoder hiccup hit the UI loop
            self._invalid_frames += 1
            if self._invalid_frames == 1:
                logger.warning("Video background frame error: %s", exc)

    def _cover_source(self, image: Optional[QImage]) -> Optional[QRectF]:
        """Returns the source rect that cover-fits *image* into this widget."""
        if image is None or image.isNull():
            return None
        width = self.width()
        height = self.height()
        if width <= 0 or height <= 0:
            return None
        iw, ih = image.width(), image.height()
        if iw <= 0 or ih <= 0:
            return None
        scale = max(width / iw, height / ih)
        sw, sh = width / scale, height / scale
        return QRectF((iw - sw) / 2.0, (ih - sh) / 2.0, sw, sh)

    def _load_poster(self, poster_path: str | Path) -> None:
        """Still image shown until the first decoded frame (or if decoding fails)."""
        path = Path(poster_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.is_file():
            return
        image = QImage(str(path))
        if image.isNull():
            logger.info("Video background poster could not be loaded: %s", path)
            return
        if image.width() > self._max_frame_width:
            image = image.scaledToWidth(
                self._max_frame_width, Qt.TransformationMode.SmoothTransformation
            )
        self._poster = image
        self.update()

    def _on_media_status(self, status) -> None:
        if self._player is None:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            # Fallback for Qt builds without QMediaPlayer.Loops.
            self._player.setPosition(0)
            self._player.play()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            logger.warning("Video background could not be decoded: %s", self._path)

    def _on_player_error(self, *args) -> None:
        message = args[-1] if args else "unknown error"
        if message != self._last_warning:
            self._last_warning = str(message)
            logger.warning("Video background playback error: %s", message)
