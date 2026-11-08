"""
Unit tests for In-Preview Debug HUD Stability and Responsive Mode Switching:
- Zero crashes on toggling DEBUG OVERLAY repeatedly (20+ cycles)
- Stable mode transitions: FULL_DASHBOARD, COMPACT, GAME_VIEW
- GamePreviewWidget paint cycle stability
"""

import sys
import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

from app.config import AssistantConfig, UIMode
from game.game_state import GameState
from ui.game_preview_widget import GamePreviewWidget
from ui.main_window import MainWindow

pytestmark = pytest.mark.slow  # real MainWindow builds & 25x HUD toggling cycles


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_game_preview_widget_overlay_toggling_stability(qapp):
    """
    Toggles in-preview debug HUD 25 times rapidly with live frame and GameState.
    Guarantees zero crashes and clean state handling.
    """
    widget = GamePreviewWidget()
    widget.resize(640, 360)

    frame = np.full((720, 1280, 3), 100, dtype=np.uint8)
    state = GameState()
    state.board.set_cell(0, "inq", 2, 0.95)
    state.board.set_cell(1, "cultist", 1, 0.90)

    widget.set_frame(frame, state=state, fps=30.0, backend="DXGI", screen_state="IN_MATCH")

    widget.show()
    for i in range(25):
        widget.toggle_debug_overlay(i % 2 == 0)
        widget.repaint()

    assert not widget.isHidden()
    widget.close()


def test_main_window_modes_stability(qapp):
    """
    Tests responsive mode transitions on MainWindow:
    FULL_DASHBOARD -> COMPACT -> GAME_VIEW -> FULL_DASHBOARD
    """
    config = AssistantConfig()
    win = MainWindow(config)
    win.show()

    # 1. Start in Full Dashboard
    win._apply_ui_mode(UIMode.FULL_DASHBOARD)
    assert not win.left_sidebar.isHidden()
    assert not win.right_panel.isHidden()
    assert win.floating_game_view_bar.isHidden()

    # 2. Transition to Compact Mode
    win._apply_ui_mode(UIMode.COMPACT)
    assert not win.left_sidebar.isHidden()
    assert win.right_panel.isHidden()
    assert win.floating_game_view_bar.isHidden()

    # 3. Transition to Game View Mode
    win._apply_ui_mode(UIMode.GAME_VIEW)
    assert win.left_sidebar.isHidden()
    assert win.right_panel.isHidden()
    assert not win.floating_game_view_bar.isHidden()

    # 4. Restore Full Dashboard
    win._apply_ui_mode(UIMode.FULL_DASHBOARD)
    assert not win.left_sidebar.isHidden()
    assert not win.right_panel.isHidden()
    assert win.floating_game_view_bar.isHidden()

    # 5. Toggle debug overlay repeatedly through checkbox
    for i in range(10):
        win.chk_debug_overlay.setChecked(i % 2 == 0)

    win.close()
