"""Guards for the optional user-supplied video background."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

from ui.game_preview_widget import GamePreviewWidget
from ui.video_background import VideoBackground


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def test_missing_file_is_ignored(qapp, tmp_path):
    bg = VideoBackground(tmp_path / "nope.mp4")
    assert bg.is_available is False
    assert bg.source_path is None
    # Painting an empty background must not raise.
    bg.resize(320, 180)
    pixmap = bg.grab()
    assert pixmap.isNull() is False


def test_unsupported_suffix_is_rejected(qapp, tmp_path):
    clip = tmp_path / "clip.txt"
    clip.write_bytes(b"not a video")
    bg = VideoBackground()
    assert bg.set_source(clip) is False
    assert bg.is_available is False


def test_cover_source_fills_widget_aspect(qapp):
    bg = VideoBackground()
    bg._image = QImage(1600, 900, QImage.Format.Format_RGB32)
    bg._image.fill(QColor("#204060"))
    bg.resize(400, 300)
    source = bg._cover_source(bg._image)
    assert source is not None
    # Cover-fit: the source keeps the widget aspect ratio and never upscales
    # beyond the image bounds.
    assert abs(source.width() / source.height() - 400 / 300) < 0.01
    assert source.left() >= 0 and source.top() >= 0
    assert source.right() <= bg._image.width() + 0.01
    assert source.bottom() <= bg._image.height() + 0.01
    assert bg.grab().isNull() is False
    bg._image = None
    assert bg._cover_source(bg._image) is None


def test_preview_becomes_transparent_for_video_background(qapp):
    widget = GamePreviewWidget()
    widget.resize(640, 360)
    widget.set_external_background(True)
    assert widget._external_background is True
    assert "transparent" in widget.styleSheet()
    widget.set_external_background(False)
    assert widget._external_background is False
    assert "transparent" not in widget.styleSheet()


def test_poster_is_loaded_as_a_fallback_frame(qapp):
    from pathlib import Path

    poster = (
        Path(__file__).resolve().parent.parent
        / "assets"
        / "ui"
        / "background_poster.jpg"
    )
    if not poster.is_file():
        pytest.skip("poster asset not present")
    bg = VideoBackground()
    bg.resize(800, 450)
    bg._load_poster(poster)
    assert bg._poster is not None
    source = bg._cover_source(bg._poster)
    assert source is not None
    assert abs(source.width() / source.height() - 800 / 450) < 0.01
