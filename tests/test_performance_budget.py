"""
Performance regression guards for the dashboard's background.

Two budgets are pinned here, both measured on the GUI thread:

* a decoded video frame may only dirty the preview rectangle -- when it dirtied
  the whole window, every translucent panel above it repainted (measured ~98
  widgets per frame, ~2500 paint events a second), and idle CPU went to ~370% of
  a core in the offscreen harness;
* one repaint of the preview or the poster stays in the low milliseconds.  The
  old canvas rebuilt gradients and re-scaled images on every paint.

Budgets are deliberately generous (roughly 2x the measured value) so they catch a
structural regression -- a full-window repaint, a per-frame rescale -- without
failing on a slow machine.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from pathlib import Path

import cv2
import numpy as np
import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from ui.backdrop import StaticBackdrop
from ui.game_preview_widget import GamePreviewWidget
from ui.main_window import (
    PREVIEW_INTERVAL_ACTIVE_MS,
    PREVIEW_INTERVAL_IDLE_MS,
    preview_interval,
)
from ui.video_background import VideoBackground, _cover_crop_and_scale

PROJECT_ROOT = Path(__file__).resolve().parent.parent
POSTER = PROJECT_ROOT / "assets" / "ui" / "background_poster.jpg"
VIDEO = PROJECT_ROOT / "assets" / "video" / "background_loop.mp4"

PREVIEW_PAINT_BUDGET_MS = 6.0
POSTER_PAINT_BUDGET_MS = 10.0
FRAME_HANDLER_BUDGET_MS = 1.5
DECODE_BUDGET_MS = 30.0


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _frame(width: int = 1280, height: int = 720) -> np.ndarray:
    """A frame with structure: a flat colour would not exercise the scaler."""
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:, :, 0] = np.linspace(0, 255, width, dtype=np.uint8)[None, :]
    image[:, :, 1] = np.linspace(0, 255, height, dtype=np.uint8)[:, None]
    image[:, :, 2] = 64
    return image


def _qimage(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0xFF203040)
    return image


def _mean_ms(function, repeats: int) -> float:
    start = time.perf_counter()
    for _ in range(repeats):
        function()
    return (time.perf_counter() - start) * 1000.0 / max(1, repeats)


def _best_ms(function, repeats: int = 12, batches: int = 3) -> float:
    """Fastest of a few batches of paints.

    These widgets paint offscreen, but the wall clock still includes whatever
    else the machine is doing -- a live recording on another core easily adds a
    millisecond here.  Scheduling noise only ever *adds* time, so the minimum
    batch is the honest estimate of the paint cost.  A structural regression (a
    per-frame rescale, a full-window repaint) raises even the best batch.
    """
    return min(_mean_ms(function, repeats) for _ in range(batches))


# --------------------------------------------------------------- repaint scope


def test_a_frame_only_repaints_the_visible_rect(qapp):
    """A decoded frame must not dirty the whole window."""
    widget = VideoBackground(None)
    widget.resize(900, 700)
    visible = QRect(120, 60, 400, 300)
    widget.set_visible_rect(visible)
    widget.show()
    qapp.processEvents()

    regions = []
    original = VideoBackground.paintEvent

    def recorder(self, event):
        regions.append(event.region().boundingRect())
        original(self, event)

    VideoBackground.paintEvent = recorder
    try:
        widget._on_decoder_frame(_qimage(900, 700))
        qapp.processEvents()
    finally:
        VideoBackground.paintEvent = original
        widget.hide()
        widget.deleteLater()

    assert regions, "the frame did not schedule any repaint"
    for region in regions:
        assert visible.contains(region), (
            f"frame repainted {region}, outside the visible rect {visible}"
        )


def test_without_a_visible_rect_the_widget_uses_its_full_area(qapp):
    widget = VideoBackground(None)
    widget.resize(640, 480)
    widget.set_visible_rect(None)
    widget.show()
    qapp.processEvents()

    regions = []
    original = VideoBackground.paintEvent

    def recorder(self, event):
        regions.append(event.region().boundingRect())
        original(self, event)

    VideoBackground.paintEvent = recorder
    try:
        widget._on_decoder_frame(_qimage(640, 480))
        qapp.processEvents()
    finally:
        VideoBackground.paintEvent = original
        widget.hide()
        widget.deleteLater()

    assert any(region == widget.rect() for region in regions)


def test_frame_handler_stays_cheap(qapp):
    widget = VideoBackground(None)
    widget.resize(1280, 720)
    widget.set_visible_rect(QRect(0, 0, 1280, 720))
    image = _qimage(1280, 720)

    mean = _best_ms(lambda: widget._on_decoder_frame(image), 12)
    widget.deleteLater()
    assert mean < FRAME_HANDLER_BUDGET_MS, f"frame handler took {mean:.2f} ms"


# ------------------------------------------------------------------ paint cost


def test_preview_paint_stays_within_budget(qapp):
    widget = GamePreviewWidget()
    widget.resize(700, 900)
    widget.set_frame(_frame(1920, 1080), fps=60.0, backend="DXGI", screen_state="IN_MATCH")

    target = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    widget.render(target)  # first paint also scales the frame; measure steady state
    mean = _best_ms(lambda: widget.render(target), 12)
    widget.deleteLater()
    assert mean < PREVIEW_PAINT_BUDGET_MS, f"preview paint took {mean:.2f} ms/frame"


@pytest.mark.skipif(not POSTER.is_file(), reason="poster asset missing")
def test_poster_paint_stays_within_budget(qapp):
    widget = StaticBackdrop(None, str(POSTER))
    widget.resize(1268, 1031)

    target = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    widget.render(target)  # warm the cover crop / overlay cache
    mean = _best_ms(lambda: widget.render(target), 12)
    widget.deleteLater()
    assert mean < POSTER_PAINT_BUDGET_MS, f"poster paint took {mean:.2f} ms/frame"


# --------------------------------------------------------------------- decoding


@pytest.mark.skipif(not VIDEO.is_file(), reason="background video missing")
def test_decode_into_a_720p_window_stays_within_budget():
    """Decoding runs off the GUI thread, but it still has to fit a 24 fps budget."""
    capture = cv2.VideoCapture(str(VIDEO))
    assert capture.isOpened(), "could not open the background video"
    try:
        frames = []
        for _ in range(12):
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
    finally:
        capture.release()

    assert len(frames) >= 5, "background video too short to benchmark"

    def decode_once(index: int) -> None:
        _cover_crop_and_scale(frames[index % len(frames)], 1280, 720)

    start = time.perf_counter()
    for index in range(len(frames)):
        decode_once(index)
    mean = (time.perf_counter() - start) * 1000.0 / len(frames)
    assert mean < DECODE_BUDGET_MS, f"decode + rescale took {mean:.2f} ms/frame"


# --------------------------------------------------------------- preview timer


def test_idle_preview_timer_runs_slow():
    assert preview_interval(recording=False) == PREVIEW_INTERVAL_IDLE_MS
    assert preview_interval(recording=True) == PREVIEW_INTERVAL_ACTIVE_MS
    assert PREVIEW_INTERVAL_IDLE_MS >= 4 * PREVIEW_INTERVAL_ACTIVE_MS, (
        "the idle tick must be visibly cheaper than the live one"
    )

