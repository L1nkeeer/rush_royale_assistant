"""
Tests for critical game mechanics and simulation fixes:
1. Directional merge validity (Dryad, Harlequin, Scrapper).
2. BoardSimulator Scrapper consume behavior (preserves Scrapper).
3. Protected cells target check and Mime wildcard synergy.
4. Monk 3x5 grid lines and archetype detection by unit power.
5. ActionRecommendation rank field and ShadowAI ABILITY concordance.
6. PlayerStyle risk_tolerance and space_management updates.
"""

import pytest

from ai.archetypes import ArchetypeEngine, DeckArchetype
from ai.board_simulator import BoardSimulator
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction, MoveGenerator
from ai.player_model import PlayerStyle
from ai.recommendation_engine import ActionRecommendation, AIConfidenceState, RecommendationEngine
from ai.shadow_ai import ShadowAI
from game.action import ActionRecord, PlayerActionType
from game.board import Board
from game.cell import Cell
from game.game_state import GameState


def test_directional_merge_legality():
    gen = MoveGenerator()
    board = Board()
    # A1: Dryad (r1), A2: Inquisitor (r1), A3: Harlequin (r1), A4: Scrapper (r1), A5: Cultist (r1)
    board.set_cell(0, unit_type="Dryad", rank=1)
    board.set_cell(1, unit_type="Inquisitor", rank=1)
    board.set_cell(2, unit_type="Harlequin", rank=1)
    board.set_cell(3, unit_type="Scrapper", rank=1)
    board.set_cell(4, unit_type="Cultist", rank=1)

    c_dryad = board.get_cell_by_label("A1")
    c_inq = board.get_cell_by_label("A2")
    c_hq = board.get_cell_by_label("A3")
    c_scrapper = board.get_cell_by_label("A4")
    c_cultist = board.get_cell_by_label("A5")

    # Legal: Dryad -> Inquisitor
    meta_dryad_legal = gen._determine_merge_meta(c_dryad, c_inq)
    assert meta_dryad_legal is not None
    assert meta_dryad_legal[0] == "dryad_upgrade"

    # Illegal: Inquisitor -> Dryad
    assert gen._determine_merge_meta(c_inq, c_dryad) is None

    # Legal: Harlequin -> Inquisitor
    meta_hq_legal = gen._determine_merge_meta(c_hq, c_inq)
    assert meta_hq_legal is not None
    assert meta_hq_legal[0] == "harlequin_copy"

    # Illegal: Inquisitor -> Harlequin
    assert gen._determine_merge_meta(c_inq, c_hq) is None

    # Legal: Scrapper -> Pawn and Pawn -> Scrapper
    meta_scrap_1 = gen._determine_merge_meta(c_scrapper, c_inq)
    meta_scrap_2 = gen._determine_merge_meta(c_inq, c_scrapper)
    assert meta_scrap_1 is not None and meta_scrap_1[0] == "scrapper_consume"
    assert meta_scrap_2 is not None and meta_scrap_2[0] == "scrapper_consume"

    # Illegal: Inquisitor -> Cultist (different regular units)
    assert gen._determine_merge_meta(c_inq, c_cultist) is None


def test_board_simulator_scrapper_preservation():
    sim = BoardSimulator()
    board = Board()
    board.set_cell(0, unit_type="Scrapper", rank=1)  # A1
    board.set_cell(1, unit_type="Boreas", rank=1)    # A2
    state = GameState(board=board)

    # 1. Scrapper (A1) dragged onto Boreas (A2)
    cand_drag_scrapper = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Scrapper",
        rank=1,
        merge_kind="scrapper_consume",
    )
    res_1 = sim.simulate_merge(cand_drag_scrapper, state)
    cloned_board_1 = res_1.outcomes[0].resulting_board
    # Scrapper should now be on A2, and A1 should be empty!
    c_a1_1 = cloned_board_1.get_cell_by_label("A1")
    c_a2_1 = cloned_board_1.get_cell_by_label("A2")
    assert c_a1_1.is_empty
    assert not c_a2_1.is_empty
    assert c_a2_1.unit_type.lower() == "scrapper"

    # 2. Boreas (A2) dragged onto Scrapper (A1)
    cand_feed_pawn = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A2",
        target_cell="A1",
        unit_type="Boreas",
        rank=1,
        merge_kind="scrapper_consume",
    )
    res_2 = sim.simulate_merge(cand_feed_pawn, state)
    cloned_board_2 = res_2.outcomes[0].resulting_board
    c_a1_2 = cloned_board_2.get_cell_by_label("A1")
    c_a2_2 = cloned_board_2.get_cell_by_label("A2")
    # A2 is cleared, Scrapper remains on A1!
    assert c_a2_2.is_empty
    assert not c_a1_2.is_empty
    assert c_a1_2.unit_type.lower() == "scrapper"


def test_protected_target_cell_penalty_and_dryad_exception():
    arch = ArchetypeEngine()
    board = Board()
    # Central Cultist cross: B3 is center (idx 7)
    board.set_cell(7, unit_type="Cultist", rank=2)   # B3 center
    board.set_cell(6, unit_type="Cultist", rank=2)   # B2
    board.set_cell(8, unit_type="Cultist", rank=2)   # B4
    board.set_cell(2, unit_type="Cultist", rank=2)   # A3
    board.set_cell(12, unit_type="Cultist", rank=2)  # C3
    board.set_cell(0, unit_type="Cultist", rank=2)   # A1 corner
    board.set_cell(1, unit_type="Dryad", rank=2)     # A2 Dryad

    state = GameState(board=board)
    protected = arch.find_protected_cells(state, DeckArchetype.CULTIST)
    assert "B3" in protected

    # Merging peripheral A1 INTO protected B3 (target is protected) -> FATAL PENALTY
    eval_break_tgt = arch.evaluate_action_synergy(
        src_label="A1",
        tgt_label="B3",
        unit_type="Cultist",
        rank=2,
        merge_kind="standard",
        state=state,
    )
    assert eval_break_tgt.synergy_score_delta <= -14.0
    assert "BREAKS PROTECTED" in (eval_break_tgt.critical_warning or "")

    # Promoting protected B3 using Dryad from A2 -> NOT penalized, granted promotion bonus!
    eval_dryad = arch.evaluate_action_synergy(
        src_label="A2",
        tgt_label="B3",
        unit_type="Dryad",
        rank=2,
        merge_kind="dryad_upgrade",
        state=state,
    )
    assert eval_dryad.synergy_score_delta > 0
    assert any("guaranteed core DPS promotion" in r for r in eval_dryad.why_reasons)


def test_mime_wildcard_synergy_effective_unit():
    arch = ArchetypeEngine()
    board = Board()
    # 2 Inquisitors: A2 has Inquisitor, A1 has Mime
    board.set_cell(0, unit_type="Mime", rank=1)        # A1
    board.set_cell(1, unit_type="Inquisitor", rank=1)  # A2
    board.set_cell(2, unit_type="Inquisitor", rank=1)  # A3 (total 2 Inquisitors)

    state = GameState(board=board)
    # Merging Mime (A1) into Inquisitor (A2) -> candidate.unit_type is "Mime"
    eval_res = arch.evaluate_action_synergy(
        src_label="A1",
        tgt_label="A2",
        unit_type="Mime",
        rank=1,
        merge_kind="mime_merge",
        state=state,
    )
    # Should resolve effective unit as Inquisitor and recognize activation from 2 -> 1!
    assert eval_res.synergy_score_delta >= 10.0
    assert any("ACTIVATES Inquisitors" in r for r in eval_res.why_reasons)


def test_monk_grid_thresholds():
    arch = ArchetypeEngine()
    board = Board()
    # 3x5 board. Horizontal line = 5 cells (row 1: B1..B5), Vertical line = 3 cells (col 2: A3..C3)
    # Put only 4 Monks on row 1 (B1..B4) -> line not yet complete
    for col in range(4):
        board.set_cell(1 * 5 + col, unit_type="Monk", rank=1)

    state_incomplete = GameState(board=board)
    eval_incomplete = arch.evaluate_action_synergy(
        src_label="B1",
        tgt_label="B2",
        unit_type="Monk",
        rank=1,
        merge_kind="standard",
        state=state_incomplete,
    )
    assert not any("breaks completed Monk horizontal line" in r for r in eval_incomplete.why_reasons)

    # Now add the 5th Monk at B5 (row 1 is now a FULL 5-monk line)
    board.set_cell(1 * 5 + 4, unit_type="Monk", rank=1)
    state_complete = GameState(board=board)
    eval_complete = arch.evaluate_action_synergy(
        src_label="B1",
        tgt_label="B2",
        unit_type="Monk",
        rank=1,
        merge_kind="standard",
        state=state_complete,
    )
    assert any("breaks completed Monk horizontal line" in r for r in eval_complete.why_reasons)


def test_action_recommendation_rank_and_ability_matching():
    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.HERO_ABILITY,
        rank=3,
        confidence_pct=85,
        confidence_state=AIConfidenceState.READY,
    )
    assert rec.rank == 3

    # PlayerActionType.ABILITY matches HERO_ABILITY in ShadowAI
    action = ActionRecord(action=PlayerActionType.ABILITY)
    assert ShadowAI._action_matches(action, rec) is True


def test_player_style_dynamic_metrics():
    style = PlayerStyle()
    init_risk = style.risk_tolerance
    init_space = style.space_management

    # Feed actions with high rank merges and space management
    actions = [
        ActionRecord(action=PlayerActionType.MERGE, rank_before=3),
        ActionRecord(action=PlayerActionType.MERGE, rank_before=4),
        ActionRecord(action=PlayerActionType.SUMMON),
    ]
    style.update_from_actions(actions)
    assert style.total_matches_observed == 1
    assert style.risk_tolerance != init_risk
    assert style.space_management != init_space
