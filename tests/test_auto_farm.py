"""Tests for the AutoFarmController and continuous matchmaking logic."""

import threading
import time
from unittest.mock import MagicMock

import pytest

from app.config import AssistantConfig, BoardCalibration
from game.auto_controller import AutoMergeController, HumanMouseController
from game.auto_farm import AutoFarmController, FarmMode, FarmState
from game.game_state import GameState


@pytest.fixture
def mock_controller():
    ctrl = MagicMock(spec=AutoMergeController)
    ctrl.enabled = False
    ctrl.is_executing = False
    ctrl._stop_latch = threading.Event()
    ctrl.is_panic_key_pressed.return_value = False
    ctrl.is_window_valid.return_value = True

    def _fake_roi_click(*args, **kwargs):
        cb = kwargs.get("on_completed")
        if callable(cb):
            cb(True)
        return True

    ctrl.execute_roi_click_async.side_effect = _fake_roi_click
    return ctrl


def test_auto_farm_initial_state(mock_controller):
    farm = AutoFarmController(mock_controller)
    assert farm.enabled is False
    assert farm.state == FarmState.STOPPED
    assert farm.matches_started == 0
    assert farm.matches_completed == 0


def test_auto_farm_start_stop_toggle(mock_controller):
    farm = AutoFarmController(mock_controller)
    state_changes = []
    farm.on_state_changed = lambda s, msg: state_changes.append(s)

    farm.start(max_matches=5, mode=FarmMode.COOP_CHAPTER_6)
    assert farm.enabled is True
    assert farm.state == FarmState.LOBBY_WAITING
    assert farm.farm_mode == FarmMode.COOP_CHAPTER_6
    assert farm.max_matches == 5
    assert FarmState.LOBBY_WAITING in state_changes

    farm.stop("test stop")
    assert farm.enabled is False
    assert farm.state == FarmState.STOPPED
    assert FarmState.STOPPED in state_changes

    farm.toggle()
    assert farm.enabled is True
    farm.toggle()
    assert farm.enabled is False


def test_auto_farm_set_mode(mock_controller):
    cfg = AssistantConfig()
    farm = AutoFarmController(mock_controller, config=cfg)
    farm.set_mode(FarmMode.COOP_ENDLESS)
    assert farm.farm_mode == FarmMode.COOP_ENDLESS
    assert cfg.auto_farm_mode == "COOP_ENDLESS"

    farm.set_mode("coop_chapter_6")
    assert farm.farm_mode == FarmMode.COOP_CHAPTER_6


def test_auto_farm_transitions_to_match_when_board_active(mock_controller):
    farm = AutoFarmController(mock_controller)
    started_matches = []
    farm.on_match_started = lambda n: started_matches.append(n)

    farm.start(mode=FarmMode.COOP_CHAPTER_6)
    assert farm.state == FarmState.LOBBY_WAITING

    # Active match state with occupied cells
    state = GameState()
    state.board.get_cell_by_label("A1").occupied = True
    state.mana = 250
    state.game_screen_state = "IN_MATCH"

    calib = BoardCalibration()
    farm.tick(state, target_hwnd=1234, calib=calib)

    assert farm.state == FarmState.IN_MATCH
    assert farm.matches_started == 1
    assert started_matches == [1]
    mock_controller.enable.assert_called_once()


def test_auto_farm_coop_chapter6_navigation_flow(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_CHAPTER_6)
    farm.lobby_delay_sec = 0.01
    farm.step_delay_sec = 0.01
    farm.start()

    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    # 1. In lobby, timer expires -> clicks coop tab
    time.sleep(0.02)
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.NAVIGATING_COOP
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_tab"

    # Simulate click completed
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0

    # 2. Select Chapter 6
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.SELECTING_FLOOR
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_chapter6"

    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0

    # 3. Click Coop Battle
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.CLICKING_BATTLE
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_battle"

    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0

    # 4. Confirm Random Partner
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.CONFIRMING_PARTNER
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_random_partner"

    farm._action_in_flight = False

    # 5. Transitions to Matchmaking
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.MATCHMAKING


def test_auto_farm_coop_endless_floor_selection(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_ENDLESS)
    farm.lobby_delay_sec = 0.01
    farm.step_delay_sec = 0.01
    farm.start()

    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    time.sleep(0.02)
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.NAVIGATING_COOP

    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0

    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.SELECTING_FLOOR
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_endless"


def test_auto_farm_pvp_flow(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.PVP)
    farm.lobby_delay_sec = 0.01
    farm.step_delay_sec = 0.01
    farm.start()

    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    time.sleep(0.02)
    farm.tick(state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.CLICKING_BATTLE
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "battle_button"


def test_auto_farm_match_ends_and_clicks_continue(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.results_settle_delay_sec = 0.05
    finished_matches = []
    farm.on_match_finished = lambda n, dur: finished_matches.append((n, dur))

    farm.start()

    # 1. Match is active
    state_match = GameState(mana=300, game_screen_state="IN_MATCH")
    state_match.board.get_cell_by_label("A1").occupied = True
    calib = BoardCalibration()

    farm.tick(state_match, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.IN_MATCH

    # 2. Match finishes (no cells, no mana, state UNKNOWN)
    state_ended = GameState(mana=None, game_screen_state="UNKNOWN")

    farm._last_in_match_seen = time.monotonic() - 3.0
    farm._match_start_time = time.monotonic() - 20.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)

    assert farm.state == FarmState.MATCH_ENDED
    assert farm.matches_completed == 1
    assert len(finished_matches) == 1

    # 3. Results settle delay passes -> clicks continue
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)

    assert farm.state == FarmState.LEAVING_RESULTS
    mock_controller.execute_roi_click_async.assert_called()
    last_call = mock_controller.execute_roi_click_async.call_args_list[-1]
    assert last_call[1].get("action_name") == "results_continue"


def test_auto_farm_stops_when_max_matches_reached(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.start(max_matches=1)
    farm.matches_completed = 1
    farm.state = FarmState.COOLDOWN
    farm.cooldown_delay_sec = 0.01
    farm._state_entered_time = time.monotonic() - 1.0

    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    farm.tick(state, target_hwnd=1234, calib=calib)

    assert farm.enabled is False
    assert farm.state == FarmState.STOPPED
    assert "Лимит матчей" in farm.status_message


def test_auto_farm_panic_key_aborts_immediately(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.start()
    mock_controller.is_panic_key_pressed.return_value = True

    calib = BoardCalibration()
    state = GameState()
    farm.tick(state, target_hwnd=1234, calib=calib)

    assert farm.enabled is False
    assert farm.state == FarmState.STOPPED
    assert "Аварийная остановка" in farm.status_message


def test_auto_farm_full_cycle_to_next_match(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_ENDLESS)
    farm.results_settle_delay_sec = 0.01
    farm.results_dismiss_interval_sec = 0.01
    farm.cooldown_delay_sec = 0.01
    farm.lobby_delay_sec = 0.01
    farm.step_delay_sec = 0.01
    farm.start()

    calib = BoardCalibration()
    state_match = GameState(mana=300, game_screen_state="IN_MATCH")
    state_match.board.get_cell_by_label("A1").occupied = True

    # 1. In match
    farm.tick(state_match, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.IN_MATCH

    # 2. Match ends
    state_ended = GameState(mana=None, game_screen_state="UNKNOWN")
    farm._last_in_match_seen = time.monotonic() - 2.0
    farm._match_start_time = time.monotonic() - 30.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.MATCH_ENDED

    # 3. Clicks continue #1
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 1

    # 4. Clicks continue #2
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 2

    # Clicks continue #3 (popup continue)
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 3

    # Clicks continue #4
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 4

    # 5. Results clicks complete -> Cooldown
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.COOLDOWN

    # 6. Cooldown expires -> Lobby Waiting
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LOBBY_WAITING

    # 7. Lobby delay expires -> Clicks Co-Op tab -> Navigating Co-Op
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.NAVIGATING_COOP

    # 8. Selects floor -> Selecting Floor
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.SELECTING_FLOOR

    # 9. Clicks battle ("Играть") -> Clicking Battle
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.CLICKING_BATTLE

    # 10. Clicks random partner ("Случайный") -> Confirming Partner
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.CONFIRMING_PARTNER

    # 11. Transitions to Matchmaking
    farm._action_in_flight = False
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.MATCHMAKING

    # 12. New match starts!
    farm.tick(state_match, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.IN_MATCH
    assert farm.matches_started == 2



def test_auto_controller_execute_roi_click(monkeypatch):
    controller = AutoMergeController()
    monkeypatch.setattr(controller, "_client_rect", lambda *a, **k: (100, 100, 800, 600))
    monkeypatch.setattr(controller, "is_point_visible_on_window", lambda *a, **k: True)
    monkeypatch.setattr(controller, "is_panic_key_pressed", lambda *a, **k: False)

    clicks = []
    monkeypatch.setattr(
        HumanMouseController,
        "click_at",
        classmethod(lambda cls, x, y, **k: clicks.append((x, y)) or True),
    )

    completed = []
    roi = (0.35, 0.82, 0.30, 0.08)
    ok = controller.execute_roi_click_async(
        roi,
        target_hwnd=1234,
        action_name="test_click",
        check_occlusion=False,
        on_completed=lambda success: completed.append(success),
    )
    assert ok is True
    for _ in range(50):
        if completed:
            break
        time.sleep(0.01)

    assert completed == [True]


def test_auto_farm_multi_tap_results_dismissal(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.results_settle_delay_sec = 0.01
    farm.max_results_clicks = 3
    farm.start()

    calib = BoardCalibration()
    state_ended = GameState(mana=None, game_screen_state="UNKNOWN")

    # Start in MATCH_ENDED
    farm.state = FarmState.MATCH_ENDED
    farm._state_entered_time = time.monotonic() - 1.0

    # Click 1: transition to LEAVING_RESULTS
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 1

    # Simulate click 1 finish
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 2.0

    # Click 2
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 2

    # Simulate click 2 finish
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 2.0

    # Click 3
    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.LEAVING_RESULTS
    assert farm._results_clicks_done == 3

    # Simulate click 3 finish -> should transition to COOLDOWN
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 2.0

    farm.tick(state_ended, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.COOLDOWN


def test_auto_farm_coop_no_maps_dialog_confirmation(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_CHAPTER_6)
    farm.start()
    farm.state = FarmState.MATCHMAKING
    farm._state_entered_time = time.monotonic() - 2.0  # elapsed > 1.5 s

    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    farm.tick(state, target_hwnd=1234, calib=calib)

    assert farm._no_maps_confirmed is True
    last_call = mock_controller.execute_roi_click_async.call_args_list[-1]
    assert last_call[1].get("action_name") == "coop_confirm_dialog"


def _make_lobby_test_frame(kind: str):
    import numpy as np

    frame = np.full((640, 360, 3), 150, dtype=np.uint8)
    h, w = frame.shape[:2]

    def paint_bgr(rx: float, ry: float, rw: float, rh: float, bgr: tuple[int, int, int]) -> None:
        x1, y1 = int(rx * w), int(ry * h)
        x2, y2 = int((rx + rw) * w), int((ry + rh) * h)
        frame[y1:y2, x1:x2] = bgr

    blue_bgr = (220, 120, 20)
    yellow_bgr = (20, 200, 240)
    red_bgr = (40, 40, 230)

    if kind == "RESULTS_CONTINUE":
        paint_bgr(0.35, 0.925, 0.25, 0.05, blue_bgr)
    elif kind == "MODAL_AD_CONTINUE":
        paint_bgr(0.0, 0.0, 1.0, 0.35, (25, 25, 25))
        paint_bgr(0.51, 0.545, 0.30, 0.07, blue_bgr)
    elif kind == "MODAL_GENERIC":
        paint_bgr(0.0, 0.0, 1.0, 0.35, (30, 30, 30))
        paint_bgr(0.86, 0.37, 0.05, 0.04, red_bgr)
    elif kind == "LOBBY_MAIN":
        paint_bgr(0.32, 0.76, 0.40, 0.09, yellow_bgr)
        paint_bgr(0.75, 0.75, 0.20, 0.09, blue_bgr)
    elif kind == "DUNGEON_SCREEN":
        paint_bgr(0.36, 0.64, 0.28, 0.06, yellow_bgr)
    elif kind == "PARTNER_SCREEN":
        paint_bgr(0.52, 0.37, 0.34, 0.06, blue_bgr)
        paint_bgr(0.89, 0.03, 0.06, 0.04, red_bgr)
    return frame


def test_auto_farm_visual_screen_classification_and_no_false_confirm(mock_controller):
    from game.auto_farm import inspect_lobby_screen

    for expected in (
        "RESULTS_CONTINUE",
        "MODAL_AD_CONTINUE",
        "MODAL_GENERIC",
        "LOBBY_MAIN",
        "DUNGEON_SCREEN",
        "PARTNER_SCREEN",
    ):
        frame = _make_lobby_test_frame(expected)
        kind, _ = inspect_lobby_screen(frame)
        assert kind == expected

    # Ensure MATCHMAKING does NOT blindly click middle card when PARTNER_SCREEN (no modal) is visible
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_CHAPTER_6)
    farm.start()
    farm.state = FarmState.MATCHMAKING
    farm._state_entered_time = time.monotonic() - 2.0
    farm.tick(
        GameState(mana=None, game_screen_state="UNKNOWN"),
        target_hwnd=1234,
        calib=BoardCalibration(),
        frame=_make_lobby_test_frame("PARTNER_SCREEN"),
    )
    assert farm._no_maps_confirmed is False
    assert mock_controller.execute_roi_click_async.call_count == 0


def test_auto_farm_visual_dungeon_skips_dummy_chapter_click(mock_controller):
    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_CHAPTER_6)
    farm.lobby_delay_sec = 0.01
    farm.step_delay_sec = 0.01
    farm.start()
    calib = BoardCalibration()
    state = GameState(mana=None, game_screen_state="UNKNOWN")

    # In LOBBY_MAIN -> clicks coop_tab
    time.sleep(0.02)
    farm.tick(state, target_hwnd=1234, calib=calib, frame=_make_lobby_test_frame("LOBBY_MAIN"))
    assert farm.state == FarmState.NAVIGATING_COOP
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_tab"

    # Once DUNGEON_SCREEN ("Играть") is already visible -> clicks coop_battle directly
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state, target_hwnd=1234, calib=calib, frame=_make_lobby_test_frame("DUNGEON_SCREEN"))
    assert farm.state == FarmState.CLICKING_BATTLE
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_battle"

    # Once PARTNER_SCREEN ("Случайный") is visible -> clicks coop_random_partner
    farm._action_in_flight = False
    farm._state_entered_time = time.monotonic() - 1.0
    farm.tick(state, target_hwnd=1234, calib=calib, frame=_make_lobby_test_frame("PARTNER_SCREEN"))
    assert farm.state == FarmState.CONFIRMING_PARTNER
    assert mock_controller.execute_roi_click_async.call_args[1]["action_name"] == "coop_random_partner"


def test_auto_farm_tracks_waves_wins_and_endless_time(mock_controller):
    from game.board import Board

    farm = AutoFarmController(mock_controller)
    farm.set_mode(FarmMode.COOP_ENDLESS)
    farm.lobby_delay_sec = 0.0
    farm.match_exit_debounce_sec = 0.0
    farm.start()

    calib = BoardCalibration()
    board = Board()
    board.set_cell(0, "Cultist", rank=2, confidence=0.95)
    in_match_state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=300,
        wave=18,
        danger_level=0.2,
    )
    setattr(in_match_state, "player_lives", 3)

    farm.tick(in_match_state, target_hwnd=1234, calib=calib)
    farm._in_match_streak_start = time.monotonic() - 2.0
    farm.tick(in_match_state, target_hwnd=1234, calib=calib)
    assert farm.state == FarmState.IN_MATCH

    time.sleep(0.05)
    farm.tick(in_match_state, target_hwnd=1234, calib=calib)
    assert farm.endless_time_sec > 0.0

    lobby_state = GameState(game_screen_state="UNKNOWN", mana=None)
    farm._last_in_match_seen = time.monotonic() - 1.0
    farm.tick(lobby_state, target_hwnd=1234, calib=calib)

    assert farm.state == FarmState.MATCH_ENDED
    assert farm.matches_played == 1
    assert farm.matches_won == 1
    assert farm.total_waves_cleared == 18
    stats = farm.get_stats()
    assert stats["battles"] == 1
    assert stats["wins"] == 1
    assert stats["wavesCleared"] == 18
    assert stats["avgWave"] == pytest.approx(18.0)
