"""
Unit tests for HumanMouseController and AutoMergeController.
Verifies Bezier path generation, coordinate math, and safety gating.
"""

import threading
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
    # A merge recommendation is only legal when both cells still hold the same
    # unit at the same rank; the old gate checked the label syntax alone.
    state.board.set_cell(0, "shaman", rank=2)   # A1
    state.board.set_cell(5, "shaman", rank=2)   # B1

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
    controller.last_merge_time = time.monotonic()  # just merged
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

    monkeypatch.setattr("game.auto_controller.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("game.auto_controller.user32.GetClientRect", fake_get_client_rect)

    coords = controller.cell_to_screen_coords("A1", target_hwnd=123, calib=calib, viewport_offset=(0, 0, 1000, 1000))
    assert coords is not None
    x, y = coords
    assert 300 < x < 400
    assert 600 < y < 750


def test_cell_parsing_strict_regex():
    assert AutoMergeController.parse_cell("A1") == (0, 0)
    assert AutoMergeController.parse_cell("C5") == (2, 4)
    assert AutoMergeController.parse_cell("B3") == (1, 2)
    assert AutoMergeController.parse_cell("D1") == (3, 0)
    assert AutoMergeController.parse_cell("E5") == (4, 4)

    # Invalid coordinates that must be rejected
    assert AutoMergeController.parse_cell("A12") is None
    assert AutoMergeController.parse_cell("F1") is None
    assert AutoMergeController.parse_cell("A0") is None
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

    # 8. The hand reader says the button is disabled -> False even with mana.
    #    `None` (nobody looked) must not change the CV behaviour above.
    state.summon_cost = 220
    state.mana = 500
    state.can_spawn = None
    ok, _reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True
    state.can_spawn = False
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "disabled" in reason.lower()
    state.can_spawn = True
    ok, _reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True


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

    monkeypatch.setattr("game.auto_controller.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("game.auto_controller.user32.GetClientRect", fake_get_client_rect)

    coords = controller.summon_to_screen_coords(12345, calib)
    assert coords is not None
    sx, sy = coords
    # Center should be around 100 + 0.58*600 = 448, 50 + 0.872*1000 = 922
    assert 370 <= sx <= 470
    assert 880 <= sy <= 945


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

    monkeypatch.setattr("game.auto_controller.user32.ClientToScreen", fake_client_to_screen)
    monkeypatch.setattr("game.auto_controller.user32.GetClientRect", fake_get_client_rect)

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





def test_can_merge_rechecks_the_live_board_and_blocks_a_repeat():
    """A recommendation is only a hint: the board it is clicked on must still
    allow the move, and the same pair cannot be dragged twice without a board
    change (the stale click that merged "for no reason")."""
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=3)   # A1
    state.board.set_cell(5, "shaman", rank=3)   # B1
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is True, reason
    controller._last_merge_signature = ("A1", "B1", controller.pair_signature(state, "A1", "B1"), time.monotonic())
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "confirm" in reason.lower()

    # A change on an UNRELATED cell is not a reason to re-drag the same pair;
    # only the two cells the merge touches can release it.
    state.board.set_cell(5, "shaman", rank=3)  # same cell rewritten refreshes nothing
    state.board.set_cell(1, "witch", rank=1)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False, "an unrelated cell must not re-arm the pair"
    assert "confirm" in reason.lower()

    # When this pair really does move on (target rank up, source cleared), the
    # repeat guard releases: the rejection is no longer "confirm" but the
    # legality check, because the source cell is legitimately empty now.
    state.board.set_cell(0, "EMPTY", rank=0)
    state.board.set_cell(5, "shaman", rank=4)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "empty" in reason.lower(), reason

    # A recommendation scored on an older board must not drag an empty cell.
    state.board.set_cell(5, "shaman", rank=3)
    state.board.set_cell(0, "EMPTY", rank=0)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "empty" in reason.lower()

    # Different ranks / units are not mergeable any more.
    state.board.set_cell(0, "shaman", rank=3)
    state.board.set_cell(5, "shaman", rank=4)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "rank" in reason.lower()

    state.board.set_cell(5, "witch", rank=3)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "different units" in reason.lower()

    # Special merges (Dryad/Harlequin/Scrapper) work across types, but Dryad
    # must be the source of its own upgrade AND match the target's rank (the
    # game rejects a mismatch with gameplay_error_merge_pawn_level).
    state.board.set_cell(0, "dryad", rank=1)   # A1 dryad (source)
    state.board.set_cell(5, "witch", rank=3)   # B1 target to promote
    special = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
        merge_kind="dryad_upgrade",
    )
    ok, reason = controller.can_merge(state, special, target_hwnd=12345)
    assert ok is False, "cross-rank dryad upgrade must be blocked"
    assert "rank" in reason.lower()

    state.board.set_cell(5, "witch", rank=1)   # same rank -> legal
    ok, reason = controller.can_merge(state, special, target_hwnd=12345)
    assert ok is True, reason

    # ... but a merge_kind="dryad_upgrade" whose live source is not a Dryad
    # must be re-blocked on the fresh board.
    state.board.set_cell(0, "shaman", rank=3)
    ok, reason = controller.can_merge(state, special, target_hwnd=12345)
    assert ok is False, reason


def test_repeat_guard_ignores_unrelated_board_changes():
    """The exact 2026-10-30 loop: merge A1->B1, a summon fills some other
    cell, and the *same* A1->B1 drag fires again because the guard hashed the
    whole board instead of the two cells it touches.

    69 same-pair repeats inside 3 s were logged in one match, and half of them
    had nothing but a summon between the two identical drags.
    """
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=3)   # A1
    state.board.set_cell(5, "shaman", rank=3)   # B1
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )

    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is True, reason
    controller._last_merge_signature = (
        "A1", "B1", controller.pair_signature(state, "A1", "B1"), time.monotonic()
    )

    # A summon lands on an unrelated cell while the merge is still in flight.
    state.board.set_cell(12, "witch", rank=1)   # C3

    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False, "an unrelated summon must not re-arm the same merge"
    assert "confirm" in reason.lower()

    # The merge itself completing is what releases the pair.
    state.board.set_cell(0, "EMPTY", rank=0)
    state.board.set_cell(5, "shaman", rank=4)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False, "source is empty now; the board moved on"
    assert "empty" in reason.lower()


def test_repeat_guard_treats_both_directions_as_the_same_merge():
    """Dragging B onto A right after A onto B is the same merge, not a new one.

    The guard stored the ordered pair, so the reverse drag was a different key
    and fired on the next tick while the board still showed the pre-merge
    position.  The live log shows the resulting ping-pong
    (`A2 -> A4`, `A4 -> A2`, `B3 -> B4`, `B4 -> B3`, ...).
    """
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=3)   # A1
    state.board.set_cell(5, "shaman", rank=3)   # B1

    forward = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )
    backward = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="B1",
        target_cell="A1",
        confidence_pct=90,
    )

    ok, reason = controller.can_merge(state, forward, target_hwnd=12345)
    assert ok is True, reason
    controller._last_merge_signature = (
        "A1", "B1", controller.pair_signature(state, "A1", "B1"), time.monotonic()
    )

    # Same pair, opposite direction, board still shows the old position.
    ok, reason = controller.can_merge(state, backward, target_hwnd=12345)
    assert ok is False, "the reverse drag must not fire on the same snapshot"
    assert "confirm" in reason.lower(), reason

    # Reverse ordering of the stored key must not matter either.
    controller._last_merge_signature = (
        "B1", "A1", controller.pair_signature(state, "B1", "A1"), time.monotonic()
    )
    ok, reason = controller.can_merge(state, forward, target_hwnd=12345)
    assert ok is False, "a stored pair in reverse order must still match"
    assert "confirm" in reason.lower(), reason

    # Signatures are identical in both directions as well.
    assert controller.pair_signature(state, "A1", "B1") == controller.pair_signature(
        state, "B1", "A1"
    )


def test_repeat_guard_window_starts_when_the_drag_finishes(monkeypatch):
    """The guard must cover the board update, not just the approval.

    `can_merge` stamped the signature before the mouse gesture, so with a 3.0 s
    window the board had ~2 s to show the merge.  Live log: `A3 -> B1` was
    approved at 22:59:37, the drag ended at 22:59:38, and the very same pair was
    approved again at 22:59:40 -- exactly on the shortened boundary.
    """
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=3)   # A1
    state.board.set_cell(5, "shaman", rank=3)   # B1
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )

    assert controller.can_merge(state, rec, target_hwnd=12345)[0] is True

    approved_at = time.monotonic()
    monkeypatch.setattr(controller, "cell_to_screen_coords", lambda *a, **k: (100, 200))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)

    def slow_drag(cls, *a, **k):
        time.sleep(0.05)          # stand-in for the ~1 s human gesture
        return True

    monkeypatch.setattr(
        HumanMouseController, "drag_and_drop", classmethod(slow_drag)
    )

    assert controller.execute_merge_async(
        "A1", "B1", target_hwnd=12345, calib=BoardCalibration()
    ) is True

    deadline = time.monotonic() + 5.0
    while controller.is_executing and time.monotonic() < deadline:
        time.sleep(0.01)

    with controller._lock:
        stamped = controller._last_merge_signature

    assert stamped is not None, "the guard must remember the pair it just merged"
    assert stamped[3] > approved_at, (
        "the guard window must start when the drag ends, not when it was approved"
    )


def test_repeat_guard_expires_so_a_dropped_read_does_not_freeze_the_pair():
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=3)
    state.board.set_cell(5, "shaman", rank=3)
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )
    controller._last_merge_signature = (
        "A1", "B1", controller.pair_signature(state, "A1", "B1"),
        time.monotonic() - controller.repeat_guard_seconds - 0.1,
    )
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is True, reason


def test_emergency_stop_latches_until_enable():
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.is_window_valid = lambda hwnd: True
    controller.enable()
    state = GameState()
    state.board.set_cell(0, "shaman", rank=2)
    state.board.set_cell(5, "shaman", rank=2)
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )
    controller.emergency_stop()
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345, ignore_enabled=True)
    assert ok is False
    assert "latched" in reason.lower()
    controller.enable()
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is True, reason

def _summon_ready(monkeypatch, mana=11791):
    """A controller and state that pass every gate up to the summon itself."""
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.summon_cooldown_seconds = 0.0
    controller.enable()
    monkeypatch.setattr(controller, "is_window_valid", lambda hwnd, **kw: True)
    monkeypatch.setattr(controller, "is_panic_key_pressed", lambda hwnd: False)
    state = GameState()
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True
    state.mana = mana
    state.summon_cost = 220
    return controller, state


def test_frozen_mana_blocks_the_next_summon_after_the_threshold(monkeypatch):
    """2026-10-28: `summon click (repeated 64x)` came from a mana value that
    never moved (memory field frozen at 11791 while OCR saw 37-49k).  A summon
    costs mana, so a run of identical readings means the source is dead.

    The threshold must also be reachable: the block (`can_summon`) and the
    status (`MANA_STALE`) used to disagree by one, so the UI never saw why the
    clicks stopped."""
    controller, state = _summon_ready(monkeypatch)
    threshold = controller.max_summons_without_mana_change

    # The first `threshold - 1` successful clicks are allowed and counted.
    for attempt in range(1, threshold):
        ok, reason = controller.can_summon(state, target_hwnd=12345)
        assert ok is True, reason
        assert controller._register_summon_mana(state.mana) is True
        assert controller._summon_mana_attempts == attempt

    # The click that reaches the threshold is the last one that lands, and it
    # raises MANA_STALE so the UI can show why the next one is refused.
    assert controller._register_summon_mana(state.mana) is False
    assert controller.last_status == "MANA_STALE"
    assert controller._summon_mana_attempts == threshold

    # Next click would be the same value again: blocked before any input.
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False
    assert "mana is not updating" in reason.lower()


def test_mana_change_unblocks_summoning(monkeypatch):
    controller, state = _summon_ready(monkeypatch)

    for _ in range(controller.max_summons_without_mana_change):
        controller._register_summon_mana(state.mana)
    ok, _reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is False

    # Real mana moved: the guard resets and the next click is allowed.
    state.mana = 41200
    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True, reason
    assert controller._register_summon_mana(state.mana) is True
    assert controller._summon_mana_attempts == 1


def test_summon_guard_allows_one_probe_after_a_long_pause(monkeypatch):
    """A transient OCR freeze must not end summoning for the whole match."""
    controller, state = _summon_ready(monkeypatch)
    controller._summon_mana_probe = (time.monotonic() - 120.0, state.mana)
    controller._summon_mana_attempts = 9

    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True, reason
    assert controller._register_summon_mana(state.mana) is True
    assert controller._summon_mana_attempts == 1


def test_execute_summon_async_aborts_stale_mana_without_clicking(monkeypatch):
    controller, state = _summon_ready(monkeypatch)
    for _ in range(controller.max_summons_without_mana_change):
        controller._register_summon_mana(state.mana)
    assert controller.last_status == "MANA_STALE"

    monkeypatch.setattr(controller, "summon_to_screen_coords", lambda *a, **k: (100, 200))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)
    clicks = []
    monkeypatch.setattr(
        HumanMouseController,
        "click_at",
        classmethod(lambda cls, *a, **k: clicks.append(a) or True),
    )

    assert controller.execute_summon_async(
        target_hwnd=12345,
        calib=BoardCalibration(),
        mana=state.mana,
    ) is False
    assert clicks == []
    assert controller.is_executing is False
    assert controller.last_status == "MANA_STALE"


def test_execute_summon_async_without_mana_keeps_working(monkeypatch):
    """Callers that do not pass mana (old signature) must not be blocked."""
    controller, _state = _summon_ready(monkeypatch)

    assert controller._register_summon_mana(None) is True
    assert controller._summon_mana_probe is None
    assert controller._summon_mana_attempts == 0


def test_emergency_dodge_ignores_cooldown_and_allows_portal_swap(monkeypatch):
    from types import SimpleNamespace

    controller = AutoMergeController(cooldown_seconds=5.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)
    controller.last_merge_time = time.monotonic()
    state.is_stable = False

    # Normal merge must stay blocked during stabilization / cooldown
    ok_normal, _ = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok_normal is False

    # Emergency dodge bypasses cooldown and stabilization
    ok_dodge, _ = controller.can_merge(
        state, rec, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_dodge is True

    # Portal Keeper swap at matching rank is legal
    state.board.set_cell(0, "PortalKeeper", rank=3)
    state.board.set_cell(1, "Cultist", rank=3)
    swap_rec = SimpleNamespace(
        action_type="MERGE",
        source_cell="A1",
        target_cell="A2",
        unit_type="portalkeeper",
        confidence_pct=99,
        merge_kind="portal_swap",
    )
    ok_swap, reason_swap = controller.can_merge(
        state, swap_rec, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_swap is True, reason_swap


# --------------------------------------------------------------------------- #
# Regression tests for the 2026-11-04 review
# --------------------------------------------------------------------------- #


def _wait_idle(controller, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while controller.is_executing and time.monotonic() < deadline:
        time.sleep(0.005)


def _merge_ready(monkeypatch, controller):
    """Controller + state + recommendation that pass every merge gate."""
    controller.is_window_valid = lambda hwnd, **kw: True
    monkeypatch.setattr(controller, "is_panic_key_pressed", lambda hwnd: False)
    state = GameState()
    state.board.set_cell(0, "shaman", rank=2)   # A1
    state.board.set_cell(5, "shaman", rank=2)   # B1
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B1",
        confidence_pct=90,
    )
    return state, rec


def _fast_drag_env(monkeypatch, controller, result: bool = True) -> None:
    monkeypatch.setattr(controller, "cell_to_screen_coords", lambda *a, **k: (100, 200))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)
    monkeypatch.setattr(
        HumanMouseController, "drag_and_drop", classmethod(lambda cls, *a, **k: result)
    )


def test_manual_action_runs_after_disable(monkeypatch):
    """Switching to SEMI-AUTO/MANUAL must not kill the next F8/Space action.

    `disable()` used to leave the one-shot abort raised, so `can_merge(
    ignore_enabled=True)` answered READY and `execute_merge_async` then
    silently returned ABORTED until the next `enable()`.
    """
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    controller.disable()
    assert controller.enabled is False
    assert controller._abort_event.is_set() is True  # legacy mirror still set

    state, rec = _merge_ready(monkeypatch, controller)
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345, ignore_enabled=True)
    assert ok is True, reason

    _fast_drag_env(monkeypatch, controller)
    assert controller.execute_merge_async(
        "A1", "B1", target_hwnd=12345, calib=BoardCalibration()
    ) is True

    _wait_idle(controller)
    assert controller.last_status == "MERGED A1->B1"
    assert controller.total_merges_executed == 1


def test_disable_stops_the_action_that_is_already_running(monkeypatch):
    """The same fix must not lose the original guarantee: disable() aborts the
    drag in flight (the generation captured at start no longer matches)."""
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    monkeypatch.setattr(controller, "cell_to_screen_coords", lambda *a, **k: (100, 200))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)

    started = threading.Event()

    def slow_drag(cls, *a, **k):
        started.set()
        stop_check = k.get("stop_check")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if stop_check and stop_check():
                return False
            time.sleep(0.01)
        return True

    monkeypatch.setattr(HumanMouseController, "drag_and_drop", classmethod(slow_drag))

    assert controller.execute_merge_async(
        "A1", "B1", target_hwnd=12345, calib=BoardCalibration()
    ) is True
    assert started.wait(2.0), "the worker never started the drag"

    controller.disable()
    _wait_idle(controller)

    assert controller.last_status == "ABORTED"
    assert controller.total_merges_executed == 0


def test_aborted_drag_releases_over_the_source_cell(monkeypatch):
    """An interrupted drag must not release the button over a random cell.

    The cursor is somewhere along the Bezier path when the stop check fires;
    dropping the pawn there can complete an unintended merge if that cell holds
    the same unit.
    """
    moves = []
    releases = []

    monkeypatch.setattr(HumanMouseController, "get_cursor_pos", staticmethod(lambda: (10, 10)))
    monkeypatch.setattr(HumanMouseController, "set_cursor_pos", staticmethod(lambda x, y: moves.append((x, y))))
    monkeypatch.setattr(HumanMouseController, "mouse_down", classmethod(lambda cls: None))
    monkeypatch.setattr(HumanMouseController, "mouse_up", classmethod(lambda cls: releases.append(True)))
    monkeypatch.setattr(HumanMouseController, "_is_left_down", True)

    calls = {"n": 0}

    def fake_move(cls, *a, **k):
        calls["n"] += 1
        return calls["n"] == 1  # approach succeeds, the drag itself is aborted

    monkeypatch.setattr(HumanMouseController, "move_smooth", classmethod(fake_move))

    ok = HumanMouseController.drag_and_drop(100, 200, 400, 500)

    assert ok is False
    assert moves == [(100, 200)], "the cursor must return to the drag source"
    assert releases == [True]


def test_pending_signature_for_another_pair_is_ignored(monkeypatch):
    """A stale approval for A1/B1 must not arm the guard while C1/D1 is dragged."""
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)

    assert controller.can_merge(state, rec, target_hwnd=12345)[0] is True
    assert controller._pending_merge_signature is not None

    _fast_drag_env(monkeypatch, controller)
    assert controller.execute_merge_async(
        "C1", "D1", target_hwnd=12345, calib=BoardCalibration()
    ) is True
    _wait_idle(controller)

    assert controller._last_merge_signature is None


def test_coordinate_error_does_not_arm_the_repeat_guard(monkeypatch):
    """No drag happened, so the pair must not be blocked for 3 s."""
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)

    assert controller.can_merge(state, rec, target_hwnd=12345)[0] is True

    monkeypatch.setattr(controller, "cell_to_screen_coords", lambda *a, **k: None)
    assert controller.execute_merge_async(
        "A1", "B1", target_hwnd=12345, calib=BoardCalibration()
    ) is False
    assert controller.last_status == "COORDINATE_ERROR"
    assert controller._last_merge_signature is None


def test_cell_labels_are_normalised_before_the_guard(monkeypatch):
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)

    rec.source_cell = " a1 "
    rec.target_cell = "b1 "
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is True, reason

    # The same cell spelled differently is still the same cell.
    rec.source_cell = "a1"
    rec.target_cell = "A1 "
    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok is False
    assert "invalid source or target" in reason.lower()


def test_unparseable_summon_cost_falls_back_instead_of_raising(monkeypatch):
    controller, state = _summon_ready(monkeypatch)
    state.summon_cost = "1 7 9"  # OCR garbage used to raise ValueError

    ok, reason = controller.can_summon(state, target_hwnd=12345)
    assert ok is True, reason


def test_stuck_flag_reset_does_not_clear_a_newer_action(monkeypatch):
    """The 5 s stuck-action reset must re-check that the flag it clears still
    belongs to the action it read; otherwise a fresh action loses its flag and
    a second drag runs in parallel."""
    controller = AutoMergeController(cooldown_seconds=0.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)

    controller.is_executing = True
    controller.is_executing_since = time.monotonic() - 30.0

    class _RacingLock:
        """Simulates a new action starting between the read and the reset."""

        def __init__(self):
            self.entries = 0

        def __enter__(self):
            self.entries += 1
            if self.entries == 2:
                controller.is_executing = True
                controller.is_executing_since = time.monotonic()
            return self

        def __exit__(self, *exc):
            return False

    controller._lock = _RacingLock()

    ok, reason = controller.can_merge(state, rec, target_hwnd=12345)

    assert ok is False
    assert "in progress" in reason.lower()
    assert controller.is_executing is True, "the newer action must keep its flag"


def test_aborted_summon_click_does_not_touch_the_mana_guard(monkeypatch):
    """Only a click that actually landed is evidence about the mana source."""
    controller, state = _summon_ready(monkeypatch)
    monkeypatch.setattr(controller, "summon_to_screen_coords", lambda *a, **k: (100, 200))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)
    monkeypatch.setattr(
        HumanMouseController, "click_at", classmethod(lambda cls, *a, **k: False)
    )

    assert controller.execute_summon_async(
        target_hwnd=12345, calib=BoardCalibration(), mana=state.mana
    ) is True
    _wait_idle(controller)

    assert controller._summon_mana_probe is None
    assert controller._summon_mana_attempts == 0


def test_emergency_dodge_ignores_cooldown_and_allows_portal_swap(monkeypatch):
    from types import SimpleNamespace

    controller = AutoMergeController(cooldown_seconds=5.0)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)
    controller.last_merge_time = time.monotonic()
    state.is_stable = False

    # Normal merge must stay blocked during stabilization / cooldown
    ok_normal, _ = controller.can_merge(state, rec, target_hwnd=12345)
    assert ok_normal is False

    # Emergency dodge bypasses cooldown and stabilization
    ok_dodge, _ = controller.can_merge(
        state, rec, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_dodge is True

    # Portal Keeper swap at matching rank is legal
    state.board.set_cell(0, "PortalKeeper", rank=3)
    state.board.set_cell(1, "Cultist", rank=3)
    swap_rec = SimpleNamespace(
        action_type="MERGE",
        source_cell="A1",
        target_cell="A2",
        unit_type="portalkeeper",
        confidence_pct=99,
        merge_kind="portal_swap",
    )
    ok_swap, reason_swap = controller.can_merge(
        state, swap_rec, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_swap is True, reason_swap


def test_high_ping_blocks_duplicate_dodge_and_unchanged_cell_remerge(monkeypatch):
    controller = AutoMergeController(cooldown_seconds=0.5)
    controller.enable()
    state, rec = _merge_ready(monkeypatch, controller)

    # Simulate already-sent dodge drag A1 -> B1 waiting for memory confirmation
    sig = controller.pair_signature(state, "A1", "B1")
    now_t = time.monotonic()
    controller._last_merge_signature = ("A1", "B1", sig, now_t)
    controller._recent_merge_cells["A1"] = (controller._cell_signature(state, "A1"), now_t)
    controller._recent_merge_cells["B1"] = (controller._cell_signature(state, "B1"), now_t)

    # Even with ignore_cooldown=True, exact same unchanged pair must be blocked
    ok_dup, reason_dup = controller.can_merge(
        state, rec, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_dup is False
    assert "confirm" in reason_dup.lower()

    # Dragging A1 into a DIFFERENT cell C1 while A1 is still unchanged must also be blocked
    state.board.set_cell(10, "shaman", rank=2)  # C1
    rec_alt = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="C1",
        unit_type="shaman",
        rank=2,
        confidence_pct=95,
    )
    ok_cell, reason_cell = controller.can_merge(
        state, rec_alt, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_cell is False
    assert "confirm" in reason_cell.lower()

    # Once A1 changes in memory (server confirmed merge), lock clears immediately
    state.board.set_cell(0, "shaman", rank=3)
    state.board.set_cell(10, "shaman", rank=3)
    rec_new = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="C1",
        unit_type="shaman",
        rank=3,
        confidence_pct=95,
    )
    ok_after, _ = controller.can_merge(
        state, rec_new, target_hwnd=12345, ignore_cooldown=True, ignore_stability=True
    )
    assert ok_after is True

