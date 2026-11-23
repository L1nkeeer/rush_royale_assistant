"""Regression: the tactical overlay must actually paint visible content.

Covers the live failure where the overlay window appeared over the game but
composited nothing (self-render had 0 non-zero pixels). The test feeds a small
but realistic battle state (occupied cells, one targeted cell, one merge
recommendation) and requires the rendered frame to contain visible pixels.
"""
import os
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from types import SimpleNamespace


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _make_board():
    from game.game_state import Board

    board = Board(rows=3, cols=5)
    cells = {}
    for row in range(3):
        for col in range(5):
            c = board.get_cell(row, col)
            c.occupied = False
            c.unit_type = "EMPTY"
            c.rank = 0
            c.confidence = 0.0
            cells[c.label] = c
    # Keystone candidate
    cells["A1"].occupied = True
    cells["A1"].unit_type = "cultist"
    cells["A1"].rank = 3
    cells["A1"].confidence = 0.99
    # Occupied, targeted by a boss threat -> dodge marker expected
    cells["A2"].occupied = True
    cells["A2"].unit_type = "knight"
    cells["A2"].rank = 2
    cells["A2"].confidence = 0.99
    cells["A2"].is_targeted = True
    return board


def _nonzero_px(img):
    ptr = img.constBits()
    ptr.setsize(int(img.sizeInBytes()))
    arr = (
        np.frombuffer(ptr, dtype=np.uint8)
        .reshape(int(img.bytesPerLine() // 4), img.height(), 4)
        .transpose(1, 0, 2)
    )
    return int((arr.reshape(-1, 4).max(axis=1) > 0).sum()), arr


def _require_visible(img, threshold, label, tmp_path):
    nonzero, arr = _nonzero_px(img)
    result_path = Path(__file__).resolve().parents[1] / "debug" / "overlay_paint_result.txt"
    ys, xs = np.nonzero(arr.reshape(arr.shape[0], arr.shape[1], 4).max(axis=2) > 0)
    sample = list(zip(xs[:5].tolist(), ys[:5].tolist()))
    with result_path.open("a", encoding="utf-8") as fh:
        fh.write(f"{label}: nonzero_px={nonzero} first_px={sample}\n")
    assert (
        nonzero > threshold
    ), f"{label}: rendered {nonzero} visible px (need >{threshold})"


def test_overlay_renders_visible_content(qapp, tmp_path):
    from PyQt6.QtGui import QImage

    from app.config import AssistantConfig
    from game.game_state import GameState
    from ui.in_game_overlay import InGameTacticalOverlay

    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(cfg)
    overlay.set_target_hwnd(0)
    overlay.setGeometry(0, 0, 583, 1000)

    try:
        state = GameState(board=_make_board(), mana=60, wave=1)
        rec = SimpleNamespace(
            action_type="MERGE",
            source_cell="A2",
            target_cell="A3",
            priority=1,
            reason="test",
            score=1.0,
        )
        overlay.update_tactical(recommendation=rec, state=state, target_hwnd=0)

        img = QImage(overlay.width(), overlay.height(), QImage.Format.Format_ARGB32)
        img.fill(0)
        overlay.render(img)

        _require_visible(img, 2000, "full_state_render", tmp_path)
    except Exception:
        result_path = Path(__file__).resolve().parents[1] / "debug" / "overlay_paint_result.txt"
        with result_path.open("a", encoding="utf-8") as fh:
            fh.write("full_state_render EXCEPTION:\n" + traceback.format_exc() + "\n")
        raise


def test_overlay_status_chip_paints_even_without_recommendation(qapp, tmp_path):
    """The manual-mode status chip draws unconditionally; empty state must not blank the overlay."""
    from PyQt6.QtGui import QImage

    from app.config import AssistantConfig
    from ui.in_game_overlay import InGameTacticalOverlay

    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(cfg)
    overlay.set_target_hwnd(0)
    overlay.setGeometry(0, 0, 583, 1000)

    img = QImage(overlay.width(), overlay.height(), QImage.Format.Format_ARGB32)
    img.fill(0)
    overlay.render(img)

    _require_visible(img, 200, "status_chip_only", tmp_path)
