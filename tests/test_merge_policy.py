"""Tests for ai.merge_policy (single source of truth for merge legality).

Covers the game-mechanics rules (R1-R6), the owner house-rules (R7-R11) and
the integration points that consume the policy (move_generator, evaluator,
auto_controller, board_simulator, and the shadow cache key).
"""

import pytest

from ai import merge_policy
from ai.board_simulator import BoardSimulator
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction, MoveGenerator
from game.action import PlayerActionType
from game.auto_controller import AutoMergeController
from game.board import Board
from game.game_state import GameState


def _board(*cells):
    """Build a board from (label, unit_type, rank) tuples."""
    board = Board()
    for label, unit_type, rank in cells:
        board.get_cell_by_label(label).occupied = True
        board.get_cell_by_label(label).unit_type = unit_type
        board.get_cell_by_label(label).rank = rank
        board.get_cell_by_label(label).confidence = 0.95
    return board


def _check(board, src, tgt, kind, danger=0.0, view=None):
    view = view if view is not None else merge_policy.damage_view_from_state(None)
    return merge_policy.check_merge(board, src, tgt, kind, view, danger=danger)


# --------------------------------------------------------------------------
# R1: scrapper is rank-flex; dryad follows the same-rank rule (client strings).
# --------------------------------------------------------------------------
def test_dryad_requires_equal_rank_but_scrapper_is_rank_flex():
    # Base dryad: the game rejects a cross-rank merge with
    # gameplay_error_merge_pawn_level, so a r1 dryad cannot promote a r3 unit.
    board = _board(("A1", "Dryad", 1), ("A2", "Inquisitor", 3))
    assert not board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))
    # Equal ranks are fine.
    board = _board(("A1", "Dryad", 3), ("A2", "Inquisitor", 3))
    assert board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))
    # Scrapper stays rank-flex (talent since update 24.0 absorbs lower ranks).
    board = _board(("A1", "Scrapper", 2), ("A2", "Boreas", 5))
    assert board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))


def test_mime_and_harlequin_are_rank_locked():
    board = _board(("A1", "Mime", 1), ("A2", "Inquisitor", 2))
    assert not board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))
    board = _board(("A1", "Harlequin", 1), ("A2", "Inquisitor", 2))
    assert not board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))
    # Equal rank still merges.
    board = _board(("A1", "Mime", 2), ("A2", "Inquisitor", 2))
    assert board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))


def test_rank_7_never_merges_even_for_flex_wildcards():
    board = _board(("A1", "Scrapper", 1), ("A2", "Inquisitor", 7))
    assert not board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))
    board = _board(("A1", "Scrapper", 7), ("A2", "Inquisitor", 1))
    assert not board.get_cell_by_label("A1").is_mergeable_with(board.get_cell_by_label("A2"))


def test_find_available_merges_pairs_dryad_only_at_equal_rank():
    board = _board(("A1", "Dryad", 3), ("A2", "ColdMage", 3))
    labels = {(a.label, b.label) for a, b in board.find_available_merges()}
    assert ("A1", "A2") in labels

    # Cross-rank dryad is rejected by the game, so it must not be a candidate.
    board = _board(("A1", "Dryad", 1), ("A2", "ColdMage", 3))
    labels = {(a.label, b.label) for a, b in board.find_available_merges()}
    assert ("A1", "A2") not in labels


# --------------------------------------------------------------------------
# R2: dryad must be the source of its own upgrade.
# --------------------------------------------------------------------------
def test_dryad_upgrade_direction():
    board = _board(("A1", "Dryad", 1), ("A2", "Inquisitor", 1))
    ok = _check(board, "A1", "A2", "dryad_upgrade")
    assert ok.allowed
    bad = _check(board, "A2", "A1", "dryad_upgrade")
    assert not bad.allowed
    assert "dryad" in bad.reason


def test_dryad_upgrade_rejects_non_dryad_source():
    board = _board(("A1", "Shaman", 1), ("A2", "Inquisitor", 1))
    bad = _check(board, "A1", "A2", "dryad_upgrade")
    assert not bad.allowed


def test_dryad_upgrade_rejects_cross_rank_pair():
    # The exact bug seen in-game: Dryad r1 dragged onto a r3 Demon Hunter.
    board = _board(("A1", "Dryad", 1), ("A2", "DemonHunter", 3))
    bad = _check(board, "A1", "A2", "dryad_upgrade")
    assert not bad.allowed
    assert "same merge rank" in bad.reason


def test_generator_rejects_cross_rank_dryad_pair():
    board = _board(("A1", "Dryad", 1), ("A2", "DemonHunter", 3))
    state = GameState(board=board, danger_level=0.1)
    recs = MoveGenerator().generate_all_candidates(state)
    kinds = {c.merge_kind for c in recs if c.action_type == PlayerActionType.MERGE}
    assert "dryad_upgrade" not in kinds


# --------------------------------------------------------------------------
# R3: harlequin / mime require equal ranks.
# --------------------------------------------------------------------------
def test_harlequin_and_mime_rank_equality():
    board = _board(("A1", "Harlequin", 1), ("A2", "Inquisitor", 2))
    assert not _check(board, "A1", "A2", "harlequin_copy").allowed
    board = _board(("A1", "Mime", 1), ("A2", "Inquisitor", 2))
    assert not _check(board, "A1", "A2", "mime_merge").allowed


# --------------------------------------------------------------------------
# R7: attacker guard veto (rank >= guard_rank for DPS with guard_veto=True).
# --------------------------------------------------------------------------
def test_witch_guard_veto_at_rank_5():
    board = _board(("A1", "Witch", 5), ("A2", "Witch", 5))
    bad = _check(board, "A1", "A2", "standard")
    assert not bad.allowed
    assert "not merged" in bad.reason


def test_witch_guard_allows_standard_merge_below_rank_5():
    board = _board(("A1", "Witch", 3), ("A2", "Witch", 3))
    assert _check(board, "A1", "A2", "standard").allowed


def test_support_guard_is_scoring_only_not_veto():
    # Clock has guard_rank=2 but guard_veto=False: a standard r2+r2 merge is allowed.
    board = _board(("A1", "Clock", 2), ("A2", "Clock", 2))
    assert _check(board, "A1", "A2", "standard").allowed


# --------------------------------------------------------------------------
# R9: danger veto blocks attacking/CONTROL standard merges, not dryad upgrades.
# --------------------------------------------------------------------------
def test_danger_veto_blocks_witch_and_keeps_dryad():
    board = _board(("A1", "Witch", 3), ("A2", "Witch", 3))
    assert not _check(board, "A1", "A2", "standard", danger=0.8).allowed

    # Dryad upgrade stays legal under pressure, but only at equal ranks.
    board = _board(("A1", "Dryad", 3), ("A2", "Witch", 3))
    assert _check(board, "A1", "A2", "dryad_upgrade", danger=0.8).allowed


def test_danger_veto_blocks_control_unit():
    board = _board(("A1", "ColdMage", 1), ("A2", "ColdMage", 1))
    assert not _check(board, "A1", "A2", "standard", danger=0.8).allowed


def test_danger_veto_does_not_block_swords():
    # Enchanted Sword is a SPECIAL merge-buff pawn: merging it is its purpose,
    # so board pressure must not veto it.
    for unit in ("Sword", "MysticalSword"):
        board = _board(("A1", unit, 2), ("A2", unit, 2))
        verdict = _check(board, "A1", "A2", "standard", danger=0.8)
        assert verdict.allowed, f"{unit} merge vetoed under danger: {verdict.reason}"


# --------------------------------------------------------------------------
# standard merge: different units and ranks are rejected.
# --------------------------------------------------------------------------
def test_standard_merge_rejects_different_units_and_ranks():
    board = _board(("A1", "Shaman", 2), ("A2", "Witch", 2))
    assert not _check(board, "A1", "A2", "standard").allowed
    board = _board(("A1", "Shaman", 2), ("A2", "Shaman", 3))
    assert not _check(board, "A1", "A2", "standard").allowed


def test_unknown_merge_kind_rejected():
    board = _board(("A1", "Shaman", 2), ("A2", "Shaman", 2))
    assert not _check(board, "A1", "A2", "teleport").allowed


# --------------------------------------------------------------------------
# Integration: move generator filters vetoed candidates.
# --------------------------------------------------------------------------
def test_generator_filters_witch_guard_veto():
    board = _board(("A1", "Witch", 5), ("A2", "Witch", 5))
    state = GameState(board=board, danger_level=0.1)
    recs = MoveGenerator().generate_all_candidates(state)
    merges = [c for c in recs if c.action_type == PlayerActionType.MERGE]
    assert not any(
        c.merge_kind == "standard" and c.source_cell == "A1" for c in merges
    )


def test_generator_keeps_dryad_upgrade_on_dps_target():
    board = _board(("A1", "Dryad", 1), ("A2", "Inquisitor", 1))
    state = GameState(board=board, danger_level=0.1)
    recs = MoveGenerator().generate_all_candidates(state)
    kinds = {c.merge_kind for c in recs if c.action_type == PlayerActionType.MERGE}
    assert "dryad_upgrade" in kinds


# --------------------------------------------------------------------------
# Integration: board simulator promotes the TARGET for dryad_upgrade.
# --------------------------------------------------------------------------
def test_board_simulator_dryad_promotes_target_rank():
    sim = BoardSimulator()
    board = _board(("A1", "Dryad", 3), ("A2", "Inquisitor", 3))
    state = GameState(board=board, danger_level=0.1)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Dryad",
        rank=3,
        merge_kind="dryad_upgrade",
    )
    res = sim.simulate_merge(cand, state)
    assert res.outcomes[0].rank == 4  # target 3 + 1, NOT dryad 3 + 1


# --------------------------------------------------------------------------
# Integration: auto_controller._merge_legality checks direction / rank ceiling.
# --------------------------------------------------------------------------
def test_merge_legality_rejects_reversed_dryad_on_live_board():
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    board = _board(("A1", "Inquisitor", 1), ("A2", "Dryad", 1))
    state = GameState(board=board, danger_level=0.1)
    ok, _ = controller._merge_legality(state, "A1", "A2", "dryad_upgrade")
    assert ok is False


def test_merge_legality_accepts_valid_dryad_upgrade():
    controller = AutoMergeController(cooldown_seconds=0.0, min_confidence_pct=60)
    board = _board(("A1", "Dryad", 1), ("A2", "Inquisitor", 1))
    state = GameState(board=board, danger_level=0.1)
    ok, _ = controller._merge_legality(state, "A1", "A2", "dryad_upgrade")
    assert ok is True


# --------------------------------------------------------------------------
# Evaluator: dryad_bonus only rewards a DPS/priority target.
# --------------------------------------------------------------------------
def test_evaluator_dryad_bonus_targets_dps():
    board = _board(("A1", "Dryad", 1), ("A2", "Inquisitor", 1))
    state = GameState(board=board, danger_level=0.1)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Dryad",
        rank=1,
        merge_kind="dryad_upgrade",
    )
    score, factors, _, why = MoveEvaluator().evaluate(cand, state)
    assert factors.merge_value >= 3.0
    assert any("guaranteed core DPS promotion" in w for w in why)


def test_damage_signature_distinguishes_known_from_unknown():
    u = merge_policy.damage_signature(GameState())
    assert u[1] == "unknown"
    state = GameState()
    state.pawn_damage = {"A1": 0.0, "A2": 100.0}
    view = merge_policy.damage_view_from_state(state)
    assert view.known
    assert view.share_of("A1") == 0.0
    assert merge_policy.damage_signature(state)[1] == "known"


# --------------------------------------------------------------------------
# Deck policies (2026-11-07 owner rules: Priestess battery, Shaman boost, ColdMage)
# --------------------------------------------------------------------------
def test_deck_policy_rules_for_priestess_shaman_coldmage():
    """Priestess is an economy battery (merge without guard), Shaman is a support

    boost (merge without guard), and ColdMage has no copy limits.
    """
    priestess_policy = merge_policy.get_policy("priestess")
    assert priestess_policy.role == merge_policy.Role.ECONOMY
    assert priestess_policy.guard_rank is None
    assert priestess_policy.guard_veto is False

    shaman_policy = merge_policy.get_policy("shaman")
    assert shaman_policy.role == merge_policy.Role.SUPPORT
    assert shaman_policy.guard_rank is None
    assert shaman_policy.guard_veto is False

    coldmage_policy = merge_policy.get_policy("coldmage")
    assert coldmage_policy.max_copies is None

    # Priestess and Shaman at rank 5 are still allowed to merge (unlike Witch).
    board_priestess = _board(("A1", "Priestess", 5), ("A2", "Priestess", 5))
    assert _check(board_priestess, "A1", "A2", "standard").allowed

    board_shaman = _board(("A1", "Shaman", 5), ("A2", "Shaman", 5))
    assert _check(board_shaman, "A1", "A2", "standard").allowed

    # ColdMage has no copy surplus limit
    board_cold = _board(
        ("A1", "ColdMage", 1),
        ("A2", "ColdMage", 1),
        ("A3", "ColdMage", 1),
        ("A4", "ColdMage", 1),
    )
    assert merge_policy.copy_surplus(board_cold, "coldmage") == 0


def test_priestess_battery_merge_evaluation():
    """Priestess merges generate instant mana, rewarded by ability + merge value."""
    board = _board(("A1", "Priestess", 1), ("A2", "Priestess", 1))
    state = GameState(board=board, danger_level=0.1)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Priestess",
        rank=1,
        merge_kind="standard",
    )
    score, factors, _, why = MoveEvaluator().evaluate(cand, state)
    assert factors.ability_value >= 2.0
    assert factors.future_merge_value >= 1.5
    assert "+ Priestess mana potential" in why


def test_shaman_boost_merge_evaluation():
    """Shaman merges provide high ability_value for immediate execution."""
    board = _board(("A1", "Shaman", 1), ("A2", "Shaman", 1))
    state = GameState(board=board, danger_level=0.1)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Shaman",
        rank=1,
        merge_kind="standard",
    )
    score, factors, _, why = MoveEvaluator().evaluate(cand, state)
    assert factors.ability_value >= 3.5
    assert "+ Shaman boost" in why


def test_priestess_emergency_mana_recovery_evaluation():
    """When starved for mana, Priestess gets an emergency mana recovery boost."""
    board = _board(("A1", "Priestess", 1), ("A2", "Priestess", 1))
    state = GameState(board=board, danger_level=0.1, mana=50, summon_cost=100)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Priestess",
        rank=1,
        merge_kind="standard",
    )
    score, factors, _, why = MoveEvaluator().evaluate(cand, state)
    assert factors.ability_value >= 7.0  # base 2.0 + emergency 5.0
    assert "+ emergency mana recovery" in why


def test_witch_curse_tempo_evaluation():
    """Witch low ranks get tempo buff/curse scoring, higher ranks get opponent pressure."""
    # Rank 1 Witch
    board_r1 = _board(("A1", "Witch", 1), ("A2", "Witch", 1))
    state = GameState(board=board_r1, danger_level=0.1)
    cand_r1 = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Witch",
        rank=1,
        merge_kind="standard",
    )
    score_r1, factors_r1, _, why_r1 = MoveEvaluator().evaluate(cand_r1, state)
    assert factors_r1.ability_value >= 3.0
    assert "+ Witch curse/buff tempo" in why_r1

    # Rank 3 Witch
    board_r3 = _board(("A1", "Witch", 3), ("A2", "Witch", 3))
    cand_r3 = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Witch",
        rank=3,
        merge_kind="standard",
    )
    score_r3, factors_r3, _, why_r3 = MoveEvaluator().evaluate(cand_r3, state)
    assert factors_r3.ability_value >= 3.0
    assert "+ opponent pressure" in why_r3


def test_shaman_low_rank_boost_evaluation():
    """Rank <= 2 Shaman gets higher ability_value and merge_value boost."""
    board = _board(("A1", "Shaman", 1), ("A2", "Shaman", 1))
    state = GameState(board=board, danger_level=0.1)
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Shaman",
        rank=1,
        merge_kind="standard",
    )
    score, factors, _, why = MoveEvaluator().evaluate(cand, state)
    assert factors.ability_value >= 4.5
    assert factors.merge_value >= 1.5
    assert "+ Shaman boost" in why