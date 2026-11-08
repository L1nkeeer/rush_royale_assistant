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

