import pytest
from game.action import PlayerActionType
from game.board import Board
from game.cell import Cell
from game.game_state import GameState
from ai import merge_policy
from ai.move_generator import MoveGenerator, CandidateAction
from ai.move_evaluator import MoveEvaluator
from ui.main_window import MainWindow

def test_genie_merge_policy_rules():
    board = Board(rows=3, cols=5)
    view = merge_policy.DamageView()

    # R1 Genie into R1 Genie -> allowed
    board.set_cell(0, "genie", rank=1)
    board.set_cell(1, "genie", rank=1)
    v1 = merge_policy.check_merge(board, "A1", "A2", "standard", view)
    assert v1.allowed is True

    # R2 Genie into R2 Genie -> allowed
    board.set_cell(0, "genie", rank=2)
    board.set_cell(1, "genie", rank=2)
    v2 = merge_policy.check_merge(board, "A1", "A2", "standard", view)
    assert v2.allowed is True

    # R3 Genie into R3 Genie -> BLOCKED by guard_rank=3 veto
    board.set_cell(0, "genie", rank=3)
    board.set_cell(1, "genie", rank=3)
    v3 = merge_policy.check_merge(board, "A1", "A2", "standard", view)
    assert v3.allowed is False
    assert "guard" in v3.reason.lower()


def test_summoner_freely_merged_at_any_rank():
    board = Board(rows=3, cols=5)
    view = merge_policy.DamageView()

    board.set_cell(0, "summoner", rank=1)
    board.set_cell(1, "summoner", rank=1)
    assert merge_policy.check_merge(board, "A1", "A2", "standard", view).allowed is True

    board.set_cell(0, "summoner", rank=4)
    board.set_cell(1, "summoner", rank=4)
    assert merge_policy.check_merge(board, "A1", "A2", "standard", view).allowed is True


def test_dragon_corner_swap_logic():
    # Setup state with dragon in center (B3) and strong Genie in corner (A1)
    state = GameState()
    # Fill cells so board is active
    c_b3 = state.board.get_cell_by_label("B3")
    c_b3.occupied = True
    c_b3.unit_type = "herodragon"
    c_b3.rank = 1

    c_a1 = state.board.get_cell_by_label("A1")
    c_a1.occupied = True
    c_a1.unit_type = "genie"
    c_a1.rank = 4

    # Instantiate MainWindow._find_dragon_corner_swap as unbound method with mock
    class DummyWindow:
        pass
    dummy = DummyWindow()
    dummy._find_dragon_corner_swap = MainWindow._find_dragon_corner_swap.__get__(dummy, DummyWindow)

    swap = dummy._find_dragon_corner_swap(state)
    assert swap is not None
    src_lbl, tgt_lbl, desc = swap
    assert src_lbl == "B3"
    assert tgt_lbl == "A1"
    assert "Flicker dragon corner swap" in desc


def test_move_evaluator_genie_and_harlequin_priorities():
    evaluator = MoveEvaluator()
    state = GameState(mana=500, wave=1)

    # Dryad upgrade on Genie should receive massive combat/ability boost
    c_dryad = state.board.get_cell_by_label("A1")
    c_dryad.occupied = True
    c_dryad.unit_type = "dryad"
    c_dryad.rank = 2

    c_genie = state.board.get_cell_by_label("B2")
    c_genie.occupied = True
    c_genie.unit_type = "genie"
    c_genie.rank = 2

    cand_dryad = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="B2",
        unit_type="dryad",
        rank=2,
        merge_kind="dryad_upgrade",
    )
    score_dryad, factors_dryad, reason_dryad, why_points_dryad = evaluator.evaluate(cand_dryad, state)
    assert any("Genie hyper-carry" in w for w in why_points_dryad)

    # Harlequin copy Summoner when board has space should be highly rewarded
    c_hq = state.board.get_cell_by_label("A5")
    c_hq.occupied = True
    c_hq.unit_type = "harlequin"
    c_hq.rank = 1

    c_sum = state.board.get_cell_by_label("C1")
    c_sum.occupied = True
    c_sum.unit_type = "summoner"
    c_sum.rank = 1

    cand_hq = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A5",
        target_cell="C1",
        unit_type="harlequin",
        rank=1,
        merge_kind="harlequin_copy",
    )
    score_hq, factors_hq, reason_hq, why_points_hq = evaluator.evaluate(cand_hq, state)
    assert any("Harlequin copy Summoner" in w for w in why_points_hq)
