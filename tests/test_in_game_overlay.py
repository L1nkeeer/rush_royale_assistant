import sys
import pytest
from PyQt6.QtWidgets import QApplication
from app.config import AssistantConfig
from game.game_state import Board, GameState
from ui.in_game_overlay import InGameTacticalOverlay


def test_in_game_overlay_initialization(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        assert overlay._target_hwnd == 0
        assert overlay._recommendation is None
        assert overlay._geom_timer.isActive() is True
    finally:
        overlay.close()


def test_in_game_overlay_update_tactical(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        class DummyRec:
            action_type = "MERGE"
            source_cell = "A1"
            target_cell = "A2"
            unit_type = "shaman"
            merge_kind = "shaman_boost"

        board = Board(rows=3, cols=5)
        # Put an inquisitor at B3 (keystone)
        c = board.get_cell_by_label("B3")
        if c:
            c.unit_type = "inquisitor"
            c.rank = 3
            c.occupied = True

        state = GameState(game_screen_state="IN_MATCH", board=board)
        overlay.update_tactical(
            recommendation=DummyRec(),
            state=state,
            target_hwnd=12345,
        )

        assert overlay._target_hwnd == 12345
        assert overlay._recommendation is not None
        assert overlay._recommendation.source_cell == "A1"
        assert overlay._recommendation.target_cell == "A2"
    finally:
        overlay.close()


def test_in_game_overlay_anim_tick(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_animated_pulse=True,
        in_game_overlay_line_width=4,
        in_game_overlay_opacity=0.9,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        class DummyRec:
            action_type = "MERGE"
            source_cell = "A1"
            target_cell = "A2"
            unit_type = "shaman"

        overlay._recommendation = DummyRec()
        overlay.show()
        init_phase = overlay._anim_phase
        overlay._on_anim_tick()
        assert overlay._anim_phase != init_phase
    finally:
        overlay.close()


def test_in_game_overlay_board_geometry(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        bx, by, bw, bh, rows, cols = overlay._board_geometry(1920, 1080)
        assert rows == 3
        assert cols == 5
        assert bw > 0
        assert bh > 0
        assert bx > 0
        assert by > 0
    finally:
        overlay.close()


def test_calc_available_summons():
    from ui.in_game_overlay import calc_available_summons

    assert calc_available_summons(None) == 0
    assert calc_available_summons(0) == 0
    assert calc_available_summons(50, 100) == 0
    assert calc_available_summons(100, 100) == 1
    # 100 + 110 + 120 = 330
    assert calc_available_summons(350, 100) == 3


def test_in_game_overlay_dodge_and_stacks(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_dodge_helper=True,
        in_game_overlay_stacks_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        board = Board(rows=3, cols=5)
        c1 = board.get_cell_by_label("A1")
        if c1:
            c1.unit_type = "scrapper"
            c1.rank = 2
            c1.occupied = True
            c1.stacks = 3

        c2 = board.get_cell_by_label("B2")
        if c2:
            c2.unit_type = "coldmage"
            c2.rank = 1
            c2.occupied = True
            c2.is_targeted = True

        c3 = board.get_cell_by_label("B3")
        if c3:
            c3.unit_type = "coldmage"
            c3.rank = 1
            c3.occupied = True

        state = GameState(game_screen_state="IN_MATCH", board=board, pawn_stacks={"A1": 3}, targeted_cells={"B2": "assassin"})
        overlay.update_tactical(
            recommendation=None,
            state=state,
            target_hwnd=12345,
        )
        assert overlay._state.targeted_cells.get("B2") == "assassin"
        assert overlay._state.pawn_stacks.get("A1") == 3
    finally:
        overlay.close()

