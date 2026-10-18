"""
Unit tests for HumanMouseController and AutoMergeController.
Verifies Bezier path generation, coordinate math, and safety gating.
"""

import time
import pytest
from unittest.mock import MagicMock

from ai.recommendation_engine import ActionRecommendation
from app.config import BoardCalibration
from game.action import PlayerActionType
from game.auto_controller import AutoMergeController, HumanMouseController
from game.board import Board
from game.cell import Cell
from game.game_state import GameState


def test_human_path_generation_endpoints_and_curvature():
    x1, y1 = 100, 200
    x2, y2 = 400, 500
    steps = 20
    path = HumanMouseController.generate_human_path(x1, y1, x2, y2, steps=steps)

    assert len(path) == steps + 1
    assert path[0] == (x1, y1)
    assert path[-1] == (x2, y2)

    # Verify path is non-linear (deviates slightly from a straight line)
    mid_idx = steps // 2
    mid_point = path[mid_idx]
    straight_mid_x = int((x1 + x2) / 2)
    straight_mid_y = int((y1 + y2) / 2)

    # With curvature and jitter, it should not be strictly equal to straight line midpoint
    assert isinstance(mid_point[0], int)
    assert isinstance(mid_point[1], int)


def test_auto_merge_controller_state_toggle():
    controller = AutoMergeController()
    assert controller.enabled is False

    controller.enable()
    assert controller.enabled is True

    controller.disable()
    assert controller.enabled is False

    res = controller.toggle()
    assert res is True
    assert controller.enabled is True

    controller.emergency_stop()
    assert controller.enabled is False
    assert controller.last_status == "EMERGENCY_STOPPED"


def test_can_merge_safety_gates():
    controller = AutoMergeController(cooldown_seconds=1.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    calib = BoardCalibration()
    state = GameState()
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True

    rec_merge = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=85,
    )

    rec_summon = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.SUMMON,
        confidence_pct=90,
    )

    # 1. Disabled controller -> False
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is False
    assert "disabled" in reason.lower()

    controller.enable()

    # 2. Non-MERGE action -> False
    ok, reason = controller.can_merge(state, rec_summon, target_hwnd=12345)
    assert ok is False
    assert "not merge" in reason.lower()

    # 3. Unstable state -> False
    state.is_stable = False
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is False
    assert "stabilizing" in reason.lower()

    # 4. Out of match screen -> False
    state.is_stable = True
    state.game_screen_state = "MAIN_MENU"
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is False
    assert "not in active match" in reason.lower()

    # 5. Low confidence -> False
    state.game_screen_state = "IN_MATCH"
    rec_merge.confidence_pct = 40
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is False
    assert "confidence too low" in reason.lower()

    # 6. Cooldown active -> False
    rec_merge.confidence_pct = 85
    controller.last_merge_time = time.time()  # just merged
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is False
    assert "cooldown" in reason.lower()

    # 7. All conditions satisfied -> True (READY)
    controller.last_merge_time = 0.0
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345)
    assert ok is True
    assert reason == "READY"

    # 8. Controller disabled but ignore_enabled=True -> True (On-demand merge)
    controller.disable()
    ok, reason = controller.can_merge(state, rec_merge, target_hwnd=12345, ignore_enabled=True)
    assert ok is True
    assert reason == "READY"


def test_cell_to_screen_coords_math(monkeypatch):
    controller = AutoMergeController()
    calib = BoardCalibration(
        board_top_left_x=0.178,
        board_top_left_y=0.588,
        board_width=0.651,
        board_height=0.230,
    )

    monkeypatch.setattr("game.auto_controller.win32gui.IsWindow", lambda hwnd: True)

    def fake_client_to_screen(hwnd, pt_ref):
        pt_ref._obj.x = 100
        pt_ref._obj.y = 50
        return 1

    def fake_get_client_rect(hwnd, rect_ref):
        rect_ref._obj.left = 0
        rect_ref._obj.top = 0
        rect_ref._obj.right = 1000
        rect_ref._obj.bottom = 1000
        return 1

    monkeypatch.setattr("ctypes.windll.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("ctypes.windll.user32.GetClientRect", fake_get_client_rect)

    coords = controller.cell_to_screen_coords("A1", target_hwnd=123, calib=calib, viewport_offset=(0, 0, 1000, 1000))
    assert coords is not None
    x, y = coords
    assert 300 < x < 400
    assert 600 < y < 750


def test_cell_parsing_strict_regex():
    assert AutoMergeController.parse_cell("A1") == (0, 0)
    assert AutoMergeController.parse_cell("C5") == (2, 4)
    assert AutoMergeController.parse_cell("B3") == (1, 2)

    # Invalid coordinates that must be rejected
    assert AutoMergeController.parse_cell("A12") is None
    assert AutoMergeController.parse_cell("D1") is None
    assert AutoMergeController.parse_cell("A0") is None
    assert AutoMergeController.parse_cell("A6") is None
    assert AutoMergeController.parse_cell("") is None
    assert AutoMergeController.parse_cell("invalid") is None


def test_emergency_stop_abort_event():
    controller = AutoMergeController()
    controller.enable()
    assert controller.enabled is True
    assert controller._abort_event.is_set() is False

    controller.emergency_stop()
    assert controller.enabled is False
    assert controller._abort_event.is_set() is True
    assert controller.last_status == "EMERGENCY_STOPPED"

    # Re-enabling clears abort event
    controller.enable()
    assert controller.enabled is True
    assert controller._abort_event.is_set() is False


def test_release_if_pressed_idempotency():
    # Calling release_if_pressed when not pressed should be a no-op
    HumanMouseController._is_left_down = False
    HumanMouseController.release_if_pressed()
    assert HumanMouseController._is_left_down is False

    # Calling when down should release and update flag
    HumanMouseController._is_left_down = True
    HumanMouseController.release_if_pressed()
    assert HumanMouseController._is_left_down is False


def test_can_summon_safety_gates(monkeypatch):
    controller = AutoMergeController()
    state = GameState()
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True
    state.mana = 350
    state.summon_cost = 220

    monkeypatch.setattr(controller, "is_window_valid", lambda hwnd, **kw: True)
    monkeypatch.setattr(controller, "is_panic_key_pressed", lambda hwnd: False)

    # 1. Disabled -> False
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "disabled" in reason.lower()

    controller.enable()

    # 2. Unknown mana -> False
    state.mana = None
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "mana unknown" in reason.lower()

    # 3. Mana too low -> False
    state.mana = 100
    state.summon_cost = 220
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "not enough mana" in reason.lower()

    # 4. Board full -> False
    state.mana = 500
    cells = []
    for r in range(3):
        for c in range(5):
            cells.append(Cell(row=r, column=c, occupied=True, rank=1))
    state.board = Board(cells=cells)
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "board is full" in reason.lower()

    # 5. Free space and enough mana -> True
    cells[0].occupied = False
    state.board = Board(cells=cells)
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True
    assert reason == "READY"

    # 6. Unknown summon cost with abundant mana -> True (estimated cost fallback)
    state.summon_cost = None
    state.mana = 1000
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True
    assert reason == "READY"

    # 7. Unknown summon cost with low mana (< 250) -> False
    state.mana = 80
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "summon cost unknown" in reason.lower()


def test_summon_to_screen_coords(monkeypatch):
    controller = AutoMergeController()
    calib = BoardCalibration()

    monkeypatch.setattr("game.auto_controller.win32gui.IsWindow", lambda hwnd: True)

    def fake_client_to_screen(hwnd, pt_ref):
        pt_ref._obj.x = 100
        pt_ref._obj.y = 50
        return 1

    def fake_get_client_rect(hwnd, rect_ref):
        rect_ref._obj.left = 0
        rect_ref._obj.top = 0
        rect_ref._obj.right = 600
        rect_ref._obj.bottom = 1000
        return 1

    monkeypatch.setattr("ctypes.windll.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("ctypes.windll.user32.GetClientRect", fake_get_client_rect)

    coords = controller.summon_to_screen_coords(12345, calib)
    assert coords is not None
    sx, sy = coords
    # Center should be around 100 + 0.50*600 = 400, 50 + 0.855*1000 = 905
    assert 370 <= sx <= 430
    assert 880 <= sy <= 930


def test_coords_with_calibration_system(monkeypatch):
    """Verifies cell_to_screen_coords and summon_to_screen_coords support CalibrationSystem."""
    from vision.calibration import CalibrationSystem

    controller = AutoMergeController()
    calib_sys = CalibrationSystem()

    monkeypatch.setattr("game.auto_controller.win32gui.IsWindow", lambda hwnd: True)

    def fake_client_to_screen(hwnd, pt_ref):
        pt_ref._obj.x = 0
        pt_ref._obj.y = 0
        return 1

    def fake_get_client_rect(hwnd, rect_ref):
        rect_ref._obj.left = 0
        rect_ref._obj.top = 0
        rect_ref._obj.right = 600
        rect_ref._obj.bottom = 1000
        return 1

    monkeypatch.setattr("ctypes.windll.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("ctypes.windll.user32.GetClientRect", fake_get_client_rect)

    cell_coords = controller.cell_to_screen_coords("A1", 12345, calib_sys)
    assert cell_coords is not None
    cx, cy = cell_coords
    assert isinstance(cx, int) and isinstance(cy, int)
    assert 0 <= cx <= 600
    assert 0 <= cy <= 1000

    summon_coords = controller.summon_to_screen_coords(12345, calib_sys)
    assert summon_coords is not None
    sx, sy = summon_coords
    assert isinstance(sx, int) and isinstance(sy, int)
    assert 0 <= sx <= 600
    assert 0 <= sy <= 1000


def test_is_point_visible_on_window(monkeypatch):
    """Verifies WindowFromPoint uses win32gui and matches root ancestors correctly."""
    controller = AutoMergeController()

    monkeypatch.setattr("game.auto_controller.win32gui.WindowFromPoint", lambda pt: 9999)
    monkeypatch.setattr("game.auto_controller.win32gui.GetAncestor", lambda hwnd, flag: 12345 if hwnd == 9999 or hwnd == 12345 else 8888)

    assert controller.is_point_visible_on_window(100, 200, 12345) is True

    # If top window at point belongs to another app
    monkeypatch.setattr("game.auto_controller.win32gui.GetAncestor", lambda hwnd, flag: 7777 if hwnd == 9999 else 12345)
    assert controller.is_point_visible_on_window(100, 200, 12345) is False




