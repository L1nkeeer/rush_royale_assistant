"""Tests for 0-unit match start, modifier picking, deck mana power-ups, and event barrel."""

from __future__ import annotations

import json
import numpy as np

from ai.modifier_advisor import (
    choose_best_modifier,
    is_modifier_choice_modal,
    score_modifier_text,
)
from app.config import AssistantConfig, BoardCalibration
from game.auto_controller import AutoMergeController, HumanMouseController
from game.auto_farm import AutoFarmController, FarmMode, FarmState
from game.board import Board
from game.combat_helpers import (
    DeckUpgradeTracker,
    HeroCooldownTracker,
    _card_has_mana_upgrade_badge,
    choose_deck_upgrade_slot,
    is_event_barrel_visible,
    select_barrel_sacrifice_cell,
)
from game.game_state import GameState
from vision.board_detector import BoardDetector


def test_empty_board_match_start_unlocks_summon_and_autofarm():
    # Synthetic live in-match frame: yellow summon button at bottom, no lobby coop tab
    frame = np.full((640, 360, 3), 80, dtype=np.uint8)
    h, w = frame.shape[:2]
    # Yellow in BGR: B=20, G=200, R=240
    frame[int(0.84 * h) : int(0.89 * h), int(0.42 * w) : int(0.58 * w)] = (20, 200, 240)

    cfg = AssistantConfig(board_source="MEMORY")
    det = BoardDetector(cfg)
    state, _ = det.process_frame(frame, frame_id=1, skip_cells=True)
    assert state.game_screen_state == "IN_MATCH"

    # Memory source in MEMORY mode reporting 0 units must NOT block 0-unit match start
    class _MemStub:
        mode = "MEMORY"
        state = "ready"
        units = 0

    from unittest.mock import MagicMock

    ctrl = MagicMock(spec=AutoMergeController)
    ctrl.enabled = False
    ctrl._stop_latch = __import__("threading").Event()
    ctrl.is_panic_key_pressed.return_value = False
    farm = AutoFarmController(ctrl, config=cfg)
    farm.start(mode=FarmMode.COOP_CHAPTER_6)
    farm.tick(state, target_hwnd=1234, calib=BoardCalibration(), board_source=_MemStub())
    assert farm.state == FarmState.IN_MATCH
    ctrl.enable.assert_called_once()


def test_can_summon_allows_early_100_mana_at_empty_board(monkeypatch):
    ctrl = AutoMergeController()
    ctrl.enable()
    monkeypatch.setattr(ctrl, "is_window_valid", lambda *a, **k: True)
    monkeypatch.setattr(ctrl, "is_panic_key_pressed", lambda *a, **k: False)

    state = GameState(game_screen_state="IN_MATCH", mana=120, summon_cost=None)
    ok, reason = ctrl.can_summon(state, target_hwnd=1234)
    assert ok is True
    assert reason == "READY"


def test_modifier_advisor_scoring_and_visual_gating():
    s_spawn, hits_spawn = score_modifier_text(
        "На поле появляется грибная клетка, слияние и повышение ранга в которой призывает новую пешку."
    )
    s_boss_rank, hits_boss = score_modifier_text(
        "Убийство босса и, с шансом 30%, убийство минибосса повысит ранг слияния 3 пешек."
    )
    s_small_mana, _ = score_modifier_text("Клетка даёт дополнительную ману при слиянии.")
    s_curse, _ = score_modifier_text("Враги быстрее и уменьшает урон пешек.")
    assert s_boss_rank > s_spawn > s_small_mana > 0
    assert s_curse < 0
    assert len(hits_spawn) >= 2 and len(hits_boss) >= 2

    # Purple modifier modal + summon bar
    frame = np.full((640, 360, 3), 70, dtype=np.uint8)
    h, w = frame.shape[:2]
    purple_bgr = (210, 60, 180)
    frame[int(0.27 * h) : int(0.49 * h), int(0.06 * w) : int(0.49 * w)] = purple_bgr
    frame[int(0.51 * 0.0 + 0.27 * h) : int(0.49 * h), int(0.51 * w) : int(0.94 * w)] = purple_bgr
    frame[int(0.84 * h) : int(0.89 * h), int(0.42 * w) : int(0.58 * w)] = (20, 200, 240)

    assert is_modifier_choice_modal(frame) is True
    res = choose_best_modifier(frame)
    assert res.detected is True
    assert res.roi in ((0.10, 0.28, 0.35, 0.19), (0.55, 0.28, 0.35, 0.19))

    # Also verify Purple + Blue card modifier modal (e.g. rank-up vs mana traps)
    frame_pb = np.full((640, 360, 3), 70, dtype=np.uint8)
    frame_pb[int(0.27 * h) : int(0.49 * h), int(0.06 * w) : int(0.49 * w)] = purple_bgr
    frame_pb[int(0.27 * h) : int(0.49 * h), int(0.51 * w) : int(0.94 * w)] = (230, 140, 30)  # Blue in BGR
    frame_pb[int(0.84 * h) : int(0.89 * h), int(0.42 * w) : int(0.58 * w)] = (20, 200, 240)
    assert is_modifier_choice_modal(frame_pb) is True


def test_choose_deck_upgrade_slot_prioritizes_dps_and_skips_no_cost_card():
    board = Board()
    # Cultist R3 (lvl 1), Dryad R1 (lvl 1), Harlequin R1 (lvl 1) + populate 8 cells
    board.set_cell(0, "Cultist", rank=3, confidence=1.0, upgrade_level=1)
    board.set_cell(1, "Cultist", rank=2, confidence=1.0, upgrade_level=1)
    board.set_cell(2, "Dryad", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(3, "Harlequin", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(4, "Witch", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(5, "Clock", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(6, "KnightStatue", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(7, "Cultist", rank=2, confidence=1.0, upgrade_level=1)

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=450,
        summon_cost=150,
        hand_units=["dryad", "witch", "knightstatue", "cultist", "harlequin"],
        pawn_damage={"A1": 180000.0, "A2": 90000.0, "B3": 80000.0},
    )

    pick = choose_deck_upgrade_slot(state, calib=BoardCalibration())
    assert pick is not None
    slot_idx, slug, cost = pick
    assert slug == "cultist"
    assert slot_idx == 3
    assert cost == 100

    # Synthetic deck strip where slot 4 (harlequin) has 0 bright cost pixels and slot 3 (cultist) has bright cost
    frame = np.zeros((640, 360, 3), dtype=np.uint8)
    h, w = frame.shape[:2]
    # Paint slot 3 bottom strip bright cyan/white (cost "100"), leave slot 4 black
    dx, dy, dw, dh = (0.037, 0.897, 0.747, 0.095)
    sw = dw / 5.0
    x1 = int((dx + 3 * sw) * w)
    x2 = int((dx + 4 * sw) * w)
    y1 = int((dy + dh * 0.72) * h)
    y2 = int((dy + dh) * h)
    frame[y1:y2, x1:x2] = (235, 220, 120)

    pick_cv = choose_deck_upgrade_slot(state, frame=frame, calib=BoardCalibration())
    assert pick_cv is not None and pick_cv[0] == 3


def test_event_barrel_visibility_and_safe_sacrifice_selection():
    board = Board()
    # Fill all 15 cells, including Cultist cross centered at B3 + R1 Witch/Harlequin clutter
    for idx in range(15):
        board.set_cell(idx, "Witch", rank=1, confidence=1.0)
    # Cross at B3 (idx 7), top A3 (2), bottom C3 (12), left B2 (6), right B4 (8)
    board.set_cell(7, "Cultist", rank=4, confidence=1.0)
    board.set_cell(2, "Cultist", rank=3, confidence=1.0)
    board.set_cell(12, "Cultist", rank=3, confidence=1.0)
    board.set_cell(6, "Cultist", rank=3, confidence=1.0)
    board.set_cell(8, "Cultist", rank=3, confidence=1.0)
    board.set_cell(0, "Harlequin", rank=1, confidence=1.0)  # Best sacrificial pawn (A1)

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        pawn_damage={"B3": 450000.0, "A3": 120000.0},
    )
    cfg = AssistantConfig(deck_archetype="CULTIST")
    res = select_barrel_sacrifice_cell(state, config=cfg)
    assert res is not None
    cell_lbl, _ = res
    assert cell_lbl == "A1"

    # Visual barrel check: warm wood barrel beside B5
    frame = np.full((640, 360, 3), 120, dtype=np.uint8)
    h, w = frame.shape[:2]
    assert is_event_barrel_visible(frame) is False
    # Paint warm wood orange-brown (H ~ 15 in OpenCV) in barrel ROI
    frame[int(0.675 * h) : int(0.743 * h), int(0.885 * w) : int(0.980 * w)] = (50, 110, 180)
    assert is_event_barrel_visible(frame) is True


def test_auto_controller_deck_upgrade_and_barrel_drag(monkeypatch):
    ctrl = AutoMergeController()
    ctrl.enable()
    monkeypatch.setattr(ctrl, "_client_rect", lambda *a, **k: (0, 0, 600, 1050))
    monkeypatch.setattr(ctrl, "is_point_visible_on_window", lambda *a, **k: True)
    monkeypatch.setattr(ctrl, "is_panic_key_pressed", lambda *a, **k: False)

    clicks = []
    drags = []
    monkeypatch.setattr(HumanMouseController, "click_at", classmethod(lambda cls, x, y, **k: clicks.append((x, y)) or True))
    monkeypatch.setattr(
        HumanMouseController,
        "drag_and_drop",
        classmethod(lambda cls, x1, y1, x2, y2, **k: drags.append((x1, y1, x2, y2)) or True),
    )

    done = []
    assert ctrl.execute_deck_upgrade_async(2, 1234, BoardCalibration(), on_completed=lambda ok: done.append(ok))
    import time
    for _ in range(40):
        if done:
            break
        time.sleep(0.01)
    assert done == [True] and len(clicks) == 1
    assert ctrl.total_upgrades_executed == 1

    done2 = []
    assert ctrl.execute_cell_to_roi_drag_async(
        "A1", (0.885, 0.675, 0.095, 0.068), 1234, BoardCalibration(), on_completed=lambda ok: done2.append(ok)
    )
    for _ in range(40):
        if done2:
            break
        time.sleep(0.01)
    assert done2 == [True] and len(drags) == 1
    assert drags[0][2] > drags[0][0]  # Barrel x is to the right of A1
    assert ctrl.total_barrel_feeds_executed == 1


def test_upgrade_skips_max_level_and_tracks_mana_drop():
    import cv2

    frame = np.zeros((640, 360, 3), dtype=np.uint8)
    h, w = frame.shape[:2]
    dx, dy, dw, dh = (0.037, 0.897, 0.747, 0.095)
    sw = dw / 5.0

    # Slot 0: cyan mana cost bottle + numeral at bottom -> valid L1..L4 card
    x0_1, x0_2 = int(dx * w), int((dx + sw) * w)
    y_bot1, y_bot2 = int((dy + dh * 0.74) * h), int((dy + dh) * h)
    frame[y_bot1:y_bot2, x0_1:x0_2] = (235, 220, 120)  # cyan-blue in BGR

    # Slot 1: bright white/gold MAX glow at bottom/top-left without cyan price -> MAX card
    x1_1, x1_2 = int((dx + sw) * w), int((dx + 2 * sw) * w)
    frame[y_bot1:y_bot2, x1_1:x1_2] = (240, 240, 240)  # plain bright white/silver, no cyan
    y_top1 = int(dy * h)
    # Paint gold/yellow MAX-style top-left pixels inside slot 1
    frame[y_top1 : y_top1 + 10, x1_1 + 2 : x1_1 + 30] = (0, 215, 255)

    calib = BoardCalibration()
    assert _card_has_mana_upgrade_badge(frame, 0, calib=calib) is True
    assert _card_has_mana_upgrade_badge(frame, 1, calib=calib) is False

    board = Board()
    for i in range(10):
        board.set_cell(i, "Cultist" if i % 2 == 0 else "BladeDancer", rank=2, confidence=1.0, upgrade_level=1)

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=600,
        summon_cost=100,
        hand_units=["cultist", "bladedancer", "dryad", "harlequin", "witch"],
    )

    tracker = DeckUpgradeTracker()
    tracker.observe(state, frame=frame, calib=calib, now=10.0)
    pick = choose_deck_upgrade_slot(
        state,
        frame=frame,
        calib=calib,
        known_levels=tracker.slot_levels,
        locked_until=tracker.locked_until,
        max_level=5,
        mana_reserve=100,
        now=10.0,
    )
    assert pick is not None and pick[0] == 0 and pick[2] == 100

    # Simulate clicking slot 0 at t=10.0, mana drops 600 -> 500 -> confirms lvl 1 -> 2
    tracker.record_click(0, 600, 100, now=10.0)
    state.mana = 500
    tracker.observe(state, frame=frame, calib=calib, now=10.5)
    assert tracker.slot_levels[0] == 2

    # Simulate clicking slot 0 when card is actually MAX (mana stays flat across 2 clicks -> auto-locks L5)
    tracker.record_click(0, 500, 200, now=15.0)
    tracker.observe(state, frame=frame, calib=calib, now=16.5)
    assert tracker.locked_until.get(0, 0.0) > 16.5
    tracker.record_click(0, 500, 200, now=30.0)
    tracker.observe(state, frame=frame, calib=calib, now=31.5)
    assert tracker.slot_levels[0] == 5

    # Also test max_level cap and mana_reserve on a fresh tracker
    state2 = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=300,
        summon_cost=100,
        hand_units=["cultist", "bladedancer", "dryad", "harlequin", "witch"],
    )
    assert (
        choose_deck_upgrade_slot(
            state2,
            known_levels={0: 2, 1: 2},
            max_level=2,
            now=40.0,
        )
        is None
    )
    assert (
        choose_deck_upgrade_slot(
            state2,
            known_levels={0: 1, 1: 1},
            mana_reserve=250,
            now=40.0,
        )
        is None
    )
    # Priority "cheapest" picks lower-cost slot 1 (100 mana) even if slot 0 (400 mana) has higher DPS
    pick_cheap = choose_deck_upgrade_slot(
        GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=900,
            summon_cost=100,
            hand_units=["cultist", "bladedancer", "dryad", "harlequin", "witch"],
        ),
        known_levels={0: 3, 1: 1},
        max_level=5,
        priority="cheapest",
        now=41.0,
    )
    assert pick_cheap is not None and pick_cheap[0] == 1 and pick_cheap[2] == 100


def test_hero_cooldown_ring_detector_and_tracker():
    import cv2

    det = BoardDetector(AssistantConfig())

    # Partial cooldown ring (~40% yellow gold left arc + ~60% blue right arc) -> must be COOLDOWN
    partial_ring = np.full((80, 80, 3), 65, dtype=np.uint8)
    cv2.ellipse(partial_ring, (40, 40), (32, 32), 0, -40, 180, (235, 130, 25), 6)  # Blue uncharged arc
    cv2.ellipse(partial_ring, (40, 40), (32, 32), 0, 180, 310, (15, 220, 255), 6)  # Yellow gold charge arc
    assert det._detect_hero_ability(partial_ring) == "COOLDOWN"

    # Full 360° gold ring (0..360) with no blue rim -> READY
    full_gold = np.full((80, 80, 3), 65, dtype=np.uint8)
    cv2.circle(full_gold, (40, 40), 32, (15, 220, 255), 7)
    assert det._detect_hero_ability(full_gold) == "READY"

    # Full green glow -> READY
    full_green = np.full((80, 80, 3), (45, 220, 55), dtype=np.uint8)
    assert det._detect_hero_ability(full_green) == "READY"

    # HeroCooldownTracker retains cooldown across momentary None memory rescan gaps
    tracker = HeroCooldownTracker()
    tracker.record_press(now=100.0, min_cooldown_sec=15.0)
    st_fast = GameState(game_screen_state="IN_MATCH", hero_ability_ready=True, hero_ability="READY")
    tracker.observe(st_fast, now=101.0, min_cooldown_sec=15.0)
    assert st_fast.hero_ability_ready is False
    assert st_fast.hero_ability == "COOLDOWN"

    # Memory reports real 25s cooldown, then temporary None gap -> must still stay COOLDOWN!
    st_mem = GameState(
        game_screen_state="IN_MATCH",
        hero_ability_ready=False,
        hero_ability_charge=0.2,
        my_hero_cooldown_sec=25.0,
    )
    tracker.observe(st_mem, now=103.0, min_cooldown_sec=15.0)
    st_gap = GameState(game_screen_state="IN_MATCH", hero_ability_ready=None, hero_ability="UNKNOWN")
    tracker.observe(st_gap, now=110.0, min_cooldown_sec=15.0)
    assert st_gap.hero_ability_ready is False
    assert st_gap.hero_ability == "COOLDOWN"
    assert st_gap.my_hero_cooldown_sec >= 15.0

    # Once ready after cooldown elapsed, trigger mode gates threat threshold properly
    st_ready = GameState(
        game_screen_state="IN_MATCH",
        hero_ability_ready=True,
        hero_ability="READY",
        danger_known=True,
        danger_level=0.35,
    )
    tracker.observe(st_ready, now=132.0, min_cooldown_sec=15.0)
    ok_always, _ = tracker.can_trigger(st_ready, trigger_mode="always", now=132.0, min_cooldown_sec=15.0)
    ok_high, _ = tracker.can_trigger(st_ready, trigger_mode="danger_55", now=132.0, min_cooldown_sec=15.0)
    assert ok_always is True
    assert ok_high is False


def test_upgrade_dps_only_and_allowed_slots():
    board = Board(rows=3, cols=5)
    board.set_cell(0, "Cultist", rank=3, confidence=1.0, upgrade_level=3)
    board.set_cell(1, "Shaman", rank=2, confidence=1.0, upgrade_level=1)
    board.set_cell(2, "Stasis", rank=2, confidence=1.0, upgrade_level=1)
    board.set_cell(3, "Demonologist", rank=1, confidence=1.0, upgrade_level=1)
    board.set_cell(4, "Dryad", rank=1, confidence=1.0, upgrade_level=1)

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=750,
        summon_cost=100,
        hand_units=["cultist", "shaman", "stasis", "demonologist", "dryad"],
    )

    # Default dps_only must skip cheap L1 supports and upgrade carry Cultist (slot 0)
    pick_dps = choose_deck_upgrade_slot(state, priority="dps_only", now=50.0)
    assert pick_dps is not None and pick_dps[0] == 0 and pick_dps[1] == "cultist"

    # Even if Cultist is already max level, dps_only does not burn mana on Shaman/Stasis/Dryad
    assert choose_deck_upgrade_slot(state, known_levels={0: 5}, priority="dps_only", now=51.0) is None

    # Explicit slot filter overrides auto filter and picks only from allowed_slots
    pick_slot = choose_deck_upgrade_slot(
        state,
        priority="selected_slots",
        allowed_slots=[2],
        now=52.0,
    )
    assert pick_slot is not None and pick_slot[0] == 2 and pick_slot[1] == "stasis"
