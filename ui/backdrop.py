"""Static artwork painted behind the dashboard.

Why this exists: when the animated background is off, the dashboard still needs
one continuous wallpaper instead of a theme gradient with a separate poster
inside the preview.  Painting it here -- behind every panel -- keeps the artwork
unbroken, and the preview stays transparent over it.

It is also cheap by construction: the cover crop is computed once per size change
and cached, so a repaint is a single blit.  The video widget only dirties the
preview rectangle (see ``VideoBackground.set_visible_rect``), which is what keeps
the widget tree from repainting with every decoded frame.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from ui.video_background import build_dim_overlay

DEFAULT_DIM = 0.55


def cover_source(image: QImage, width: int, height: int) -> QRect:
    """Source rectangle that cover-fits *image* into width x height."""
    iw, ih = image.width(), image.height()
    if iw <= 0 or ih <= 0 or width <= 0 or height <= 0:
        return QRect()
    scale = max(width / iw, height / ih)
    source_w = max(1, int(round(width / scale)))
    source_h = max(1, int(round(height / scale)))
    left = max(0, (iw - source_w) // 2)
    top = max(0, (ih - source_h) // 2)
    return QRect(left, top, min(source_w, iw), min(source_h, ih))


class StaticBackdrop(QWidget):
    """Paints the poster frame once, behind every panel.

    The widget is input-transparent and never takes focus; it is purely
    decorative.  The cover crop and the blur happen once per size change and the
    result is cached, so a repaint is a single image blit.
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        image_path: Optional[str] = None,
        dim: float = DEFAULT_DIM,
    ) -> None:
        super().__init__(parent)
        self._image = QImage()
        self._dim = max(0.0, min(1.0, float(dim)))
        self._overlay: Optional[QPixmap] = None
        self._rendered: Optional[QImage] = None
        self._rendered_size: Tuple[int, int] = (0, 0)
        self._composed: Optional[QPixmap] = None
        self._composed_key: Tuple[int, int, float] = (0, 0, 0.0)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoFillBackground(False)
        if image_path:
            self.set_image(image_path)

    # ------------------------------------------------------------------ state
    @property
    def has_image(self) -> bool:
        return not self._image.isNull()

    def set_image(self, image_path: Optional[str]) -> bool:
        """Loads the poster.  Missing or unreadable files clear the artwork."""
        self._image = QImage()
        if image_path:
            path = Path(image_path)
            if not path.is_absolute():
                path = Path(__file__).resolve().parent.parent / path
            if path.is_file():
                loaded = QImage(str(path))
                if not loaded.isNull():
                    self._image = loaded
        self._invalidate()
        return not self._image.isNull()

    def set_dim(self, dim: float) -> None:
        """Sets the dim/vignette strength; must match the video widget."""
        value = max(0.0, min(1.0, float(dim)))
        if abs(value - self._dim) < 1e-3:
            return
        self._dim = value
        self._overlay = None
        self.update()

    # ------------------------------------------------------------------ paint
    def _invalidate(self) -> None:
        self._rendered = None
        self._rendered_size = (0, 0)
        self._overlay = None
        self._composed = None
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._invalidate()

    def _render(self) -> Optional[QImage]:
        """Cover fit of the artwork for the current size."""
        if self._image.isNull():
            return None
        width = max(1, self.width())
        height = max(1, self.height())
        if self._rendered is not None and self._rendered_size == (width, height):
            return self._rendered

        source = cover_source(self._image, width, height)
        if source.isEmpty():
            return None
        self._rendered = self._image.copy(source).scaled(
            width,
            height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._rendered_size = (width, height)
        return self._rendered

    def _overlay_pixmap(self) -> Optional[QPixmap]:
        width = max(1, self.width())
        height = max(1, self.height())
        if self._overlay is not None and self._overlay.width() == width:
            return self._overlay
        self._overlay = build_dim_overlay(width, height, self._dim)
        return self._overlay

    def _composed_pixmap(self) -> Optional[QPixmap]:
        """Artwork and dim/vignette flattened into one pixmap.

        Two full-window blits per repaint cost about twice as much as one, and
        neither half changes without a resize -- so the composition is cached and
        a repaint is a single ``drawPixmap``.
        """
        if self._image.isNull():
            return None
        width = max(1, self.width())
        height = max(1, self.height())
        key = (width, height, round(self._dim, 3))
        if self._composed is not None and self._composed_key == key:
            return self._composed

        rendered = self._render()
        if rendered is None:
            return None
        composed = QPixmap.fromImage(rendered)
        overlay = self._overlay_pixmap()
        if overlay is not None:
            painter = QPainter(composed)
            try:
                painter.drawPixmap(0, 0, overlay)
            finally:
                painter.end()
        self._composed = composed
        self._composed_key = key
        return composed

    def paintEvent(self, event) -> None:
        composed = self._composed_pixmap()
        if composed is None:
            return  # let the theme background show through
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, composed)
        finally:
            painter.end()

