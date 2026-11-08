"""User-supplied video used as a decorative background for the assistant window.

The widget is deliberately self-contained and fails soft: when the file is
missing, OpenCV cannot decode it, or the codec is unsupported, it paints the
poster instead. It never raises into the Qt event loop and never intercepts
mouse input.

Decoding runs in its own thread.  The previous implementation pulled frames
through ``QMediaPlayer``/``QVideoSink``, which delivers every decoded frame to
the GUI thread and makes ``frame.toImage()`` a GUI-thread cost: measured 13.7 ms
per frame at 1080p, i.e. a third of the GUI thread spent converting frames that
a 20 fps throttle then discarded.  The throttle also beat against the 24 fps
source (50 ms cap vs 41.7 ms frames) and produced a visible 12 fps stutter.

Now the worker decodes, converts and paces; the GUI thread only receives a ready
QImage and paints it.

Usage:
    bg = VideoBackground(r"C:\\videos\\space.mp4", parent=central_widget,
                         dim=0.55)
    bg.setGeometry(central_widget.rect())
    bg.lower()          # keep it behind every other child
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Optional

import cv2
from PyQt6.QtCore import QEvent, QRect, QRectF, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QWidget

from ui.qt_image import bgr_to_qimage

logger = logging.getLogger("VideoBackground")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}

# A decorative background does not need more than this; a 60 fps source is
# sampled down instead of played at half speed.
DEFAULT_FPS_CAP = 30.0


def _cover_crop_and_scale(frame, width: int, height: int):
    """Center-crops *frame* to the widget aspect and scales it to width x height."""
    ih, iw = frame.shape[:2]
    if iw <= 0 or ih <= 0:
        return frame
    if iw == width and ih == height:
        return frame
    scale = max(width / iw, height / ih)
    crop_w = min(iw, max(1, int(round(width / scale))))
    crop_h = min(ih, max(1, int(round(height / scale))))
    x0 = max(0, (iw - crop_w) // 2)
    y0 = max(0, (ih - crop_h) // 2)
    roi = frame[y0:y0 + crop_h, x0:x0 + crop_w]
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    return cv2.resize(roi, (width, height), interpolation=interpolation)


def build_dim_overlay(width: int, height: int, dim: float) -> QPixmap:
    """Dim + vignette laid over the artwork.

    Shared by the video widget and the static poster behind the panels: the two
    are composited side by side, so any difference in the overlay would read as a
    seam along the preview edge.
    """
    width = max(1, int(width))
    height = max(1, int(height))
    overlay = QPixmap(width, height)
    overlay.fill(QColor(0, 0, 0, 0))
    painter = QPainter(overlay)
    try:
        if dim > 0.0:
            painter.fillRect(overlay.rect(), QColor(7, 8, 13, int(255 * dim)))
        # Soft vignette keeps the video from competing with the dashboard.
        vignette = QRadialGradient(width / 2.0, height / 2.0, max(width, height) * 0.78)
        vignette.setColorAt(0.0, QColor(0, 0, 0, 0))
        vignette.setColorAt(0.65, QColor(0, 0, 0, 35))
        vignette.setColorAt(1.0, QColor(0, 0, 0, 135))
        painter.fillRect(overlay.rect(), vignette)
    finally:
        painter.end()
    return overlay


def draw_cover_image(painter: QPainter, rect, image: QImage) -> None:
    """Draws *image* cover-fitted into *rect* with one scaling pass."""
    if image is None or image.isNull():
        return
    width = rect.width()
    height = rect.height()
    iw, ih = image.width(), image.height()
    if width <= 0 or height <= 0 or iw <= 0 or ih <= 0:
        return
    scale = max(width / iw, height / ih)
    source_w, source_h = width / scale, height / scale
    source = QRectF((iw - source_w) / 2.0, (ih - source_h) / 2.0, source_w, source_h)
    painter.drawImage(QRectF(rect), image, source)


class _FrameDecoder(QThread):
    """Decodes *path* on a loop and emits ready-to-paint QImages."""

    frame_ready = pyqtSignal(QImage)
    failed = pyqtSignal(str)

    def __init__(
        self,
        path: Path,
        max_width: int,
        fps_cap: float = DEFAULT_FPS_CAP,
        parent: Optional[QThread] = None,
    ) -> None:
        super().__init__(parent)
        self._path = path
        self._max_width = max(320, int(max_width))
        self._fps_cap = max(1.0, float(fps_cap))
        self._stop = threading.Event()
        self._active = threading.Event()
        self._active.set()
        # Widget size, set from the GUI thread.  Frames are cropped and scaled to
        # it in here, so the GUI thread only blits a ready bitmap instead of
        # running a smooth cover-scale on every paint (~4 ms at 1268x1031).
        self._target = (0, 0)
        self._target_lock = threading.Lock()

    # ------------------------------------------------------------------ control
    def set_target_size(self, width: int, height: int) -> None:
        with self._target_lock:
            self._target = (max(0, int(width)), max(0, int(height)))

    def _current_target(self) -> tuple[int, int]:
        with self._target_lock:
            return self._target

    def set_active(self, active: bool) -> None:
        if active:
            self._active.set()
        else:
            self._active.clear()

    def stop(self) -> None:
        self._stop.set()
        self._active.set()  # wake the pause wait so the thread can exit

    # ---------------------------------------------------------------------- run
    def run(self) -> None:  # noqa: C901 - a decode loop is a loop
        capture = cv2.VideoCapture(str(self._path))
        if not capture.isOpened():
            capture.release()
            self.failed.emit(f"could not open {self._path.name}")
            return

        source_fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
        if not (1.0 <= source_fps <= 240.0):
            source_fps = 24.0
        # Play every frame unless the source is faster than the cap; dropping
        # every Nth frame keeps the clip at real speed instead of slow motion.
        skip = max(1, int(round(source_fps / self._fps_cap)))
        effective_fps = source_fps / skip
        interval = 1.0 / effective_fps

        logger.info(
            "Video background decode: %.0fx%.0f @ %.2f fps (%.2f fps effective, skip %d)",
            capture.get(cv2.CAP_PROP_FRAME_WIDTH),
            capture.get(cv2.CAP_PROP_FRAME_HEIGHT),
            source_fps,
            effective_fps,
            skip,
        )

        next_frame_at = time.perf_counter()
        try:
            while not self._stop.is_set():
                if not self._active.is_set():
                    # Paused (hidden window): no decoding, no CPU.
                    self._stop.wait(0.1)
                    next_frame_at = time.perf_counter()
                    continue

                ok, frame = capture.read()
                if not ok or frame is None:
                    # Loop.  Frame 0 is a keyframe, so the seek is immediate; the
                    # crossfade baked into the asset hides the seam.
                    capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = capture.read()
                    if not ok or frame is None:
                        # Some backends refuse the seek; reopen as the fallback.
                        capture.release()
                        capture = cv2.VideoCapture(str(self._path))
                        ok, frame = capture.read()
                    if not ok or frame is None:
                        self.failed.emit("decode failed at loop point")
                        return
                    next_frame_at = time.perf_counter()
                else:
                    for _ in range(skip - 1):
                        if self._stop.is_set() or not capture.grab():
                            break

                if frame.shape[1] > self._max_width:
                    scale = self._max_width / float(frame.shape[1])
                    frame = cv2.resize(
                        frame,
                        (self._max_width, max(1, int(round(frame.shape[0] * scale)))),
                        interpolation=cv2.INTER_AREA,
                    )

                target_w, target_h = self._current_target()
                if target_w >= 64 and target_h >= 64:
                    frame = _cover_crop_and_scale(frame, target_w, target_h)

                image = bgr_to_qimage(frame)
                if image is not None:
                    self.frame_ready.emit(image)

                next_frame_at += interval
                delay = next_frame_at - time.perf_counter()
                if delay > 0:
                    self._stop.wait(delay)
                else:
                    # Behind schedule (slow disk, another heavy thread): resync
                    # instead of accumulating a burst of catch-up frames.
                    next_frame_at = time.perf_counter()
        except Exception as exc:  # never let a decoder bug kill the process
            self.failed.emit(str(exc))
        finally:
            capture.release()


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
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._dim = min(0.95, max(0.0, float(dim)))
        self._max_frame_width = max(320, int(max_frame_width))
        self._image: Optional[QImage] = None
        self._visible_rect: Optional[QRect] = None
        self._poster: Optional[QImage] = None
        self._path: Optional[Path] = None
        self._frames_received = 0
        self._invalid_frames = 0
        self._last_warning = ""
        self._decoder: Optional[_FrameDecoder] = None
        self._overlay: Optional[QPixmap] = None

        if video_path:
            self.set_source(video_path)
        if poster_path:
            self._load_poster(poster_path)

    # ------------------------------------------------------------------ public API
    @property
    def is_available(self) -> bool:
        """True when a video file was accepted and a decoder exists."""
        return self._decoder is not None and self._path is not None

    @property
    def frames_received(self) -> int:
        return self._frames_received

    @property
    def source_path(self) -> Optional[Path]:
        return self._path

    def set_source(self, video_path: str | Path) -> bool:
        """Accepts any absolute or project-relative path. Returns True if loaded."""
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

        self._stop_decoder()
        self._path = path
        self._image = None
        self._frames_received = 0
        self._invalid_frames = 0

        decoder = _FrameDecoder(path, max_width=self._max_frame_width, parent=self)
        decoder.set_target_size(self.width(), self.height())
        decoder.frame_ready.connect(self._on_decoder_frame)
        decoder.failed.connect(self._on_decoder_failed)
        self._decoder = decoder
        decoder.start()

        logger.info("Video background loaded: %s", path)
        return True

    def set_dim(self, dim: float) -> None:
        self._dim = min(0.95, max(0.0, float(dim)))
        self._overlay = None
        self.update()

    def set_visible_rect(self, rect: Optional[QRect]) -> None:
        """Restricts repainting to the unoccluded viewport when set."""
        self._visible_rect = rect
        if rect is not None:
            self.update(rect)
        else:
            self.update()

    def set_active(self, active: bool) -> None:
        """Pauses decoding when the background is hidden in the UI."""
        if self._decoder is not None:
            self._decoder.set_active(bool(active))

    def stop(self) -> None:
        """Releases the decoder; safe to call on application shutdown."""
        self._stop_decoder()
        self._image = None

    def _stop_decoder(self, wait_ms: int = 300) -> None:
        decoder = self._decoder
        self._decoder = None
        if decoder is None:
            return
        try:
            decoder.frame_ready.disconnect()
        except Exception:
            pass
        try:
            decoder.failed.disconnect()
        except Exception:
            pass
        decoder.stop()
        # A blocking wait(3000) here froze the GUI (settings reload, window
        # close).  A bounded grace is enough for local files; if the decoder is
        # still inside VideoCapture.read(), detach it from the widget so
        # deleting the widget cannot destroy a running QThread.
        if decoder.isRunning() and not decoder.wait(wait_ms):
            logger.warning("Video background decoder did not stop in %s ms; detaching", wait_ms)
            try:
                decoder.finished.connect(decoder.deleteLater)
                decoder.setParent(None)
            except Exception:
                logger.exception("Could not detach the video decoder thread")

    # ------------------------------------------------------------------ Qt events
    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.set_active(True)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.set_active(False)

    def changeEvent(self, event) -> None:
        """Stops decoding while the main window is minimised."""
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange or not self.is_available:
            return
        window = self.window()
        if window is None:
            return
        self.set_active(not window.isMinimized())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # The dim/vignette overlay is size dependent; rebuild it once per resize
        # instead of allocating a gradient on every frame.
        self._overlay = None
        if self._decoder is not None:
            # Frames are pre-scaled in the decoder thread; tell it the new size.
            self._decoder.set_target_size(self.width(), self.height())
        self.update()

    def paintEvent(self, event) -> None:
        image = self._image if self._image is not None else self._poster
        if image is None or image.isNull():
            return  # fully transparent: the window background shows through

        source = self._cover_source(image)
        if source is None:
            return

        painter = QPainter(self)
        try:
            if (
                source.x() == 0
                and source.y() == 0
                and abs(source.width() - self.width()) < 0.5
                and abs(source.height() - self.height()) < 0.5
            ):
                # Decoder already cropped and scaled to the widget: plain blit.
                painter.drawImage(0, 0, image)
            else:
                # One scaling pass, straight into the widget rect.  Building a
                # scaled QImage copy per frame is what used to stutter.
                draw_cover_image(painter, self.rect(), image)
            overlay = self._overlay_pixmap()
            if overlay is not None:
                painter.drawPixmap(0, 0, overlay)
        finally:
            painter.end()

    # ------------------------------------------------------------------ overlay
    def _overlay_pixmap(self) -> Optional[QPixmap]:
        """Dim + vignette, pre-rendered for the current widget size."""
        width = max(1, self.width())
        height = max(1, self.height())
        if self._overlay is not None and self._overlay.width() == width:
            return self._overlay
        self._overlay = build_dim_overlay(width, height, self._dim)
        return self._overlay

    # ------------------------------------------------------------------ frame handling
    def _on_decoder_frame(self, image: QImage) -> None:
        if image is None or image.isNull():
            self._invalid_frames += 1
            return
        self._image = image
        self._frames_received += 1
        if self._visible_rect is not None:
            self.update(self._visible_rect)
            return
        window = self.window()
        if window is not None and hasattr(window, "centralWidget"):
            central = window.centralWidget()
            if central is not None:
                central.update()
                return
        self.update()

    def _on_decoder_failed(self, message: str) -> None:
        if message != self._last_warning:
            self._last_warning = message
            logger.warning("Video background playback error: %s", message)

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
