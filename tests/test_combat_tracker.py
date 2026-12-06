import pytest
from game.action import ActionRecord, PlayerActionType
from game.cell import Cell
from game.combat_tracker import CombatTracker
from game.game_state import Board, GameState


def test_combat_tracker_scrapper_absorb():
    tracker = CombatTracker()
    board = Board(rows=3, cols=5)

    # Place a Scrapper on B3
    c_scrapper = board.get_cell_by_label("B3")
    c_scrapper.unit_type = "scrapper"
    c_scrapper.rank = 2
    c_scrapper.occupied = True

    # Place a food unit on B2
    c_food = board.get_cell_by_label("B2")
    c_food.unit_type = "coldmage"
    c_food.rank = 1
    c_food.occupied = True

    state = GameState(game_screen_state="IN_MATCH", board=board)
    tracker.update(state, action=None)

    # Scrapper should be initialized with 0 stacks
    assert tracker.scrapper_stacks.get("B3") == 0
    assert state.pawn_stacks.get("B3") == 0
    assert c_scrapper.stacks == 0

    # Simulate feeding food into Scrapper
    action = ActionRecord(
        action=PlayerActionType.MERGE,
        source_cell="B2",
        target_cell="B3",
        unit_type="scrapper",
    )
    tracker.update(state, action=action)
    assert tracker.scrapper_stacks.get("B3") == 1
    assert state.pawn_stacks.get("B3") == 1

    # Feed 3 more times -> cycle back
    for expected in [2, 3, 0]:
        tracker.update(state, action=action)
        assert tracker.scrapper_stacks.get("B3") == expected


def test_combat_tracker_sword_orbs():
    tracker = CombatTracker()
    board = Board(rows=3, cols=5)

    # Place Inquisitor (DPS) on C3 and Sword on A1 and A2
    c_inq = board.get_cell_by_label("C3")
    c_inq.unit_type = "inquisitor"
    c_inq.rank = 3
    c_inq.occupied = True

    c_s1 = board.get_cell_by_label("A1")
    c_s1.unit_type = "sword"
    c_s1.rank = 1
    c_s1.occupied = True

    state = GameState(game_screen_state="IN_MATCH", board=board)
    tracker.update(state, action=None)

    # Merge Sword
    action = ActionRecord(
        action=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="sword",
    )
    tracker.update(state, action=action)

    # Inquisitor should receive a sword orb
    assert tracker.sword_stacks.get("C3") == 1
    assert state.pawn_stacks.get("C3") == 1
    assert c_inq.stacks == 1


def test_combat_tracker_boss_threat_and_dodge():
    tracker = CombatTracker()
    board = Board(rows=3, cols=5)

    # High rank unit on A1 and partner on A2
    c1 = board.get_cell_by_label("A1")
    c1.unit_type = "cultist"
    c1.rank = 2
    c1.occupied = True

    c2 = board.get_cell_by_label("A2")
    c2.unit_type = "cultist"
    c2.rank = 2
    c2.occupied = True

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        upcoming_boss="КОЛДУН (WARLOCK)",
        boss_timer_sec=5.0,  # Imminent meteor threat!
    )
    tracker.update(state, action=None)

    # A1 should be marked as targeted by warlock
    assert "A1" in tracker.targeted_cells
    assert tracker.targeted_cells["A1"] == "warlock"
    assert state.targeted_cells.get("A1") == "warlock"
    assert c1.is_targeted is True

    # Now simulate emergency dodge merge: A1 -> A2
    dodge_action = ActionRecord(
        action=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="cultist",
    )
    tracker.update(state, action=dodge_action)

    # Threat on A1 should be cleared (successful dodge!)
    assert "A1" not in tracker.targeted_cells
    assert c1.is_targeted is False


def test_combat_tracker_armor_shred():
    tracker = CombatTracker()
    board = Board(rows=3, cols=5)

    # Place Chemist Rank 3 on B1
    c_chem = board.get_cell_by_label("B1")
    c_chem.unit_type = "chemist"
    c_chem.rank = 3
    c_chem.occupied = True

    # Place Trapper Rank 2 on B2
    c_trap = board.get_cell_by_label("B2")
    c_trap.unit_type = "trapper"
    c_trap.rank = 2
    c_trap.occupied = True

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        upcoming_boss="BEDLAM",
        boss_timer_sec=15.0,
        upgrade_levels={"chemist": 3, "trapper": 1},
    )
    tracker.update(state, action=None)

    # Chemist shred: 38 + (3-1)*6.5 + (3-1)*2.5 = 38 + 13 + 5 = 56.0%
    assert state.pawn_shred_output.get("B1") == 56.0
    assert c_chem.armor_shred == 56.0

    # Trapper shred: 25 + (2-1)*5.0 = 30.0%
    assert state.pawn_shred_output.get("B2") == 30.0
    assert c_trap.armor_shred == 30.0

    # Boss total shred should be combined (primary 56% + secondary 30*0.25 = 63.5%)
    assert state.boss_armor_broken_pct == 63.5


def test_boss_strike_detector_and_emergency_dodge_moves():
    import numpy as np
    from app.config import BoardCalibration
    from game.combat_tracker import find_emergency_dodge_move
    from vision.dodge_detector import BossStrikeDetector

    calib = BoardCalibration()
    board = Board(rows=3, cols=5)
    board.set_cell(0, "Cultist", rank=2, confidence=0.98)       # A1
    board.set_cell(4, "Cultist", rank=2, confidence=0.98)       # A5
    board.set_cell(7, "HeroDragon", rank=1, confidence=0.98)    # B3 (Flicker Dragon)
    board.set_cell(12, "PortalKeeper", rank=2, confidence=0.98) # C3

    state = GameState(game_screen_state="IN_MATCH", board=board, mana=200)
    detector = BossStrikeDetector()

    # Calm portrait viewport (600x1000) with natural red/purple Cultist background must NOT trigger
    calm = np.full((1000, 600, 3), (45, 35, 65), dtype=np.uint8)
    vp = (0, 0, 600, 1000)
    for step in range(3):
        res_calm = detector.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=10.0 + step * 0.1)
        assert res_calm == {}

    # Compute pixel bbox of A1 using default board ROI (0.178, 0.588, 0.651, 0.230)
    ax1, ay1 = int(0.178 * 600), int(0.588 * 1000)
    ax2, ay2 = int((0.178 + 0.651 / 5.0) * 600), int((0.588 + 0.230 / 3.0) * 1000)

    # Simulate Warlock meteor bright orange-red ring (BGR) on A1 across 2 frames
    warlock_frame = calm.copy()
    warlock_frame[ay1:ay2, ax1:ax2] = (15, 95, 250)  # Bright orange-red BGR
    detector.detect_targeted_cells(warlock_frame, state, calib=calib, viewport_offset=vp, now=11.0)
    res_warlock = detector.detect_targeted_cells(warlock_frame, state, calib=calib, viewport_offset=vp, now=11.1)
    assert res_warlock.get("A1") == "warlock"

    # Simulate Assassin magenta/purple strike on A5 on a fresh detector
    det2 = BossStrikeDetector()
    for step in range(2):
        assert det2.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=20.0 + step * 0.1) == {}
    a5_x1 = int((0.178 + 4 * 0.651 / 5.0) * 600)
    a5_x2 = int((0.178 + 5 * 0.651 / 5.0) * 600)
    assassin_frame = calm.copy()
    assassin_frame[ay1:ay2, a5_x1:a5_x2] = (210, 40, 235)  # Intense magenta-violet BGR
    det2.detect_targeted_cells(assassin_frame, state, calib=calib, viewport_offset=vp, now=21.0)
    res_assassin = det2.detect_targeted_cells(assassin_frame, state, calib=calib, viewport_offset=vp, now=21.1)
    assert res_assassin.get("A5") == "assassin"

    # Test find_emergency_dodge_move priorities:
    # 1. Portal Keeper swap saves targeted A1 Rank 2 -> C3 PortalKeeper Rank 2
    state.targeted_cells = {"A1": "warlock"}
    mv_pk = find_emergency_dodge_move(state)
    assert mv_pk is not None and mv_pk[0] == "C3" and mv_pk[1] == "A1" and mv_pk[2] == "portal_swap"

    # 2. Standard merge saves A1 when no PortalKeeper exists
    board.cells[12].unit_type = ""
    board.cells[12].occupied = False
    board.cells[12].rank = 0
    mv_std = find_emergency_dodge_move(state)
    assert mv_std is not None and mv_std[0] == "A1" and mv_std[1] == "A5" and mv_std[2] == "standard"

    # 3. Dragon consume saves A1 when neither PortalKeeper nor duplicate pair exists
    board.cells[4].unit_type = ""
    board.cells[4].occupied = False
    board.cells[4].rank = 0
    mv_drg = find_emergency_dodge_move(state)
    assert mv_drg is not None and mv_drg[0] == "A1" and mv_drg[1] == "B3" and mv_drg[2] == "dragon_consume"


def test_boss_strike_detector_matches_real_target_ring_template():
    import cv2
    import numpy as np
    from pathlib import Path
    from app.config import BoardCalibration
    from vision.dodge_detector import BossStrikeDetector

    tmpl_path = Path("assets/ui/dodge_templates/boss_target_ring.png")
    assert tmpl_path.is_file(), "Extracted boss_target_ring.png template must exist"
    ring = cv2.imread(str(tmpl_path), cv2.IMREAD_UNCHANGED)
    assert ring is not None and ring.shape[2] == 4

    calib = BoardCalibration()
    board = Board(rows=3, cols=5)
    board.set_cell(0, "Cultist", rank=2, confidence=0.98)
    state = GameState(game_screen_state="IN_MATCH", board=board, mana=200)

    detector = BossStrikeDetector()
    calm = np.full((1000, 600, 3), (45, 50, 55), dtype=np.uint8)
    vp = (0, 0, 600, 1000)
    assert detector.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=1.0) == {}

    # Composite real target reticle onto cell A1
    cw = int(0.651 * 600 / 5.0)
    ch = int(0.230 * 1000 / 3.0)
    ax1, ay1 = int(0.178 * 600), int(0.588 * 1000)
    ts = int(min(cw, ch) * 0.85)
    scaled_ring = cv2.resize(ring, (ts, ts), interpolation=cv2.INTER_AREA)
    rx = ax1 + (cw - ts) // 2
    ry = ay1 + (ch - ts) // 2
    strike_frame = calm.copy()
    alpha = scaled_ring[:, :, 3:4].astype(np.float32) / 255.0
    roi = strike_frame[ry : ry + ts, rx : rx + ts].astype(np.float32)
    strike_frame[ry : ry + ts, rx : rx + ts] = (
        scaled_ring[:, :, :3].astype(np.float32) * alpha + roi * (1.0 - alpha)
    ).astype(np.uint8)

    hits = detector.detect_targeted_cells(strike_frame, state, calib=calib, viewport_offset=vp, now=1.2)
    assert "A1" in hits


def test_boss_strike_detector_ignores_tribunal_caster_flicker_and_high_ping_upgrade():
    import numpy as np
    from app.config import BoardCalibration
    from game.combat_helpers import DeckUpgradeTracker, choose_deck_upgrade_slot
    from vision.dodge_detector import BossStrikeDetector

    calib = BoardCalibration()
    board = Board(rows=3, cols=5)
    board.set_cell(5, "Shaman", rank=1, confidence=0.98)  # B1
    state = GameState(game_screen_state="IN_MATCH", board=board, mana=600, upcoming_boss="TRIBUNAL")

    detector = BossStrikeDetector()
    calm = np.full((1000, 600, 3), (45, 35, 65), dtype=np.uint8)
    vp = (0, 0, 600, 1000)
    assert detector.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=1.0) == {}

    # Purple Shaman flicker while boss is Tribunal must NOT false-trigger Assassin dodge
    bx1, by1 = int(0.178 * 600), int((0.588 + 0.230 / 3.0) * 1000)
    bx2, by2 = int((0.178 + 0.651 / 5.0) * 600), int((0.588 + 2 * 0.230 / 3.0) * 1000)
    shaman_flicker = calm.copy()
    shaman_flicker[by1:by2, bx1:bx2] = (175, 50, 165)
    assert detector.detect_targeted_cells(shaman_flicker, state, calib=calib, viewport_offset=vp, now=1.1) == {}
    assert detector.detect_targeted_cells(shaman_flicker, state, calib=calib, viewport_offset=vp, now=1.2) == {}

    # High-ping DeckUpgradeTracker: pending click locks slot for >1.5s until mana drops or 2.8s expires
    tracker = DeckUpgradeTracker()
    st_up = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        hand_units=["Cultist", "Dryad", "Harlequin", "Sword", "Scrapper"],
        mana=600,
        summon_cost=100,
    )
    st_up.board.set_cell(0, "Cultist", rank=2)
    tracker.observe(st_up, now=10.0)
    tracker.record_click(0, mana_before=600, expected_cost=100, now=10.0)
    tracker.observe(st_up, now=11.5)  # 1.5s later mana still 600 due to lag -> must stay locked
    pick = choose_deck_upgrade_slot(
        st_up,
        slot_cooldowns=tracker.slot_cooldowns,
        known_levels=tracker.slot_levels,
        locked_until=tracker.locked_until,
        priority="dps_only",
        now=11.5,
    )
    assert pick is None


