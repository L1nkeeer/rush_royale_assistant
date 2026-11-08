"""
Regression tests for the numpy -> QImage conversion used by the preview HUD.

The old inline calls passed ``ndarray.data`` straight into QImage.  PyQt6 only
accepts a contiguous memoryview, so any board ROI slice (a strided view) made the
preview raise "argument 1 has unexpected type 'memoryview'" on every tick.  Those
exceptions filled debug/assistant.log with tens of thousands of tracebacks while
the rest of the pipeline kept running, which made the failure look invisible.
"""

import sys

import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

from ui.qt_image import bgr_to_qimage


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_contiguous_frame_converts(qapp):
    frame = np.full((40, 60, 3), 100, dtype=np.uint8)
    image = bgr_to_qimage(frame)
    assert image is not None
    assert (image.width(), image.height()) == (60, 40)


def test_strided_view_converts(qapp):
    """A ROI slice is not C-contiguous and used to raise TypeError."""
    buffer = np.zeros((60, 100, 3), dtype=np.uint8)
    view = buffer[10:50, 20:80]
    assert not view.flags["C_CONTIGUOUS"]

    image = bgr_to_qimage(view)
    assert image is not None
    assert (image.width(), image.height()) == (60, 40)

    # The returned image owns its pixels: dropping the source buffer must not
    # leave dangling memory behind the QImage.
    del buffer, view
    assert image.pixelColor(0, 0).getRgb()[0] == 0


def test_invalid_input_returns_none(qapp):
    assert bgr_to_qimage(None) is None
    assert bgr_to_qimage(np.zeros((0, 0, 3), dtype=np.uint8)) is None
    assert bgr_to_qimage(np.zeros((10, 10), dtype=np.uint8)) is None
    assert bgr_to_qimage(np.zeros((10, 10, 4), dtype=np.uint8)) is None


def test_preview_widget_survives_strided_frame(qapp):
    from ui.game_preview_widget import GamePreviewWidget

    widget = GamePreviewWidget()
    widget.resize(640, 360)

    buffer = np.full((300, 600, 3), 100, dtype=np.uint8)
    widget.set_frame(buffer[10:290, 20:580], fps=30.0, backend="DXGI", screen_state="IN_MATCH")

    assert widget._current_pixmap is not None
    assert (widget._current_pixmap.width(), widget._current_pixmap.height()) == (560, 280)
    widget.close()
