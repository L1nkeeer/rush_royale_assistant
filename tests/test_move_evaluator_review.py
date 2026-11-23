"""Regression tests for the 2026-11 move_evaluator review.

Pins:
- a standard merge loses BOTH pawns, so a top-DPS target is a penalty too;
- Dryad/Harlequin merges only lose the source, Scrapper loses the eaten pawn;
- Cold Mage redundancy counts the same rank only, through the shared normalizer;
- survival value and the "reduces unit count" caution never fire together;
- NULL profile columns / a None upgrade_levels map do not raise;
- the forward-simulation combat gain is capped so it cannot dominate the score;
- a neutral WAIT is not labelled with a "+".
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ai import merge_policy
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction
from game.action import PlayerActionType
from game.board import Board
from game.game_state import GameState


def _state(cells, danger=0.2, pawn_damage=None):
    board = Board()
    for idx, unit, rank in cells:
        board.set_cell(idx=idx, unit_type=unit, rank=rank)
    state = GameState(board=board, danger_level=danger)
    if pawn_damage is not None:
        state.pawn_damage = dict(pawn_damage)
    return state


def _merge(source="A1", target="A2", unit="ColdMage", rank=2, kind="standard"):
    return CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell=source,
        target_cell=target,
        unit_type=unit,
        rank=rank,
        merge_kind=kind,
    )


# --------------------------------------------------------------- normalizer
def test_norm_unit_accepts_every_spelling_the_pipeline_produces():
    assert merge_policy.norm_unit("ColdMage") == "coldmage"
    assert merge_policy.norm_unit("cold_mage") == "coldmage"
    assert merge_policy.norm_unit("Cold-Mage") == "coldmage"
    assert merge_policy.norm_unit("cold mage") == "coldmage"
    assert merge_policy.norm_unit("MageCold") == "coldmage"
    assert merge_policy.norm_unit("Clock of Power") == "clock"
    assert merge_policy.norm_unit(" WitchDoctor ") == "shaman"
    # A prefab spelling still resolves to the same policy entry.
    assert merge_policy.get_policy("Clock of Power") is merge_policy.get_policy("clock")


# --------------------------------------------------------------- lost pawns
def test_dryad_promotion_onto_the_top_dealer_is_not_penalised():
    """Only the Dryad is consumed; the target is promoted, not lost."""
    cells = [(0, "Dryad", 2), (1, "Cultist", 2), (2, "ColdMage", 1)]
    base = MoveEvaluator().evaluate(_merge("A1", "A2", "Dryad", 2, "dryad_upgrade"), _state(cells))[0]

    state = _state(cells, pawn_damage={"A2": 48000.0, "B1": 12000.0})
    score, factors, _reason, why = MoveEvaluator().evaluate(
        _merge("A1", "A2", "Dryad", 2, "dryad_upgrade"), state
    )

    assert not any("top damage dealer" in w for w in why)
    assert factors.bad_merge == 0.0
    # The Dryad's label is missing from a non-empty map, so its damage is
    # unknown rather than assumed to be zero.
    assert score == pytest.approx(base)


def test_scrapper_eating_the_top_dealer_is_penalised():
    """Scrapper survives; the eaten pawn (the target here) is what disappears."""
    cells = [(0, "Scrapper", 1), (1, "Cultist", 1), (2, "ColdMage", 1)]
    state = _state(cells, pawn_damage={"A2": 48000.0, "A3": 12000.0})

    _score, factors, _reason, why = MoveEvaluator().evaluate(
        _merge("A1", "A2", "Scrapper", 1, "scrapper_consume"), state
    )

    assert factors.bad_merge > 0.0
    assert any("top damage dealer" in w for w in why)


def test_missing_damage_label_is_unknown_not_zero_damage_bonus():
    """A non-empty damage map does not establish zero damage for omitted cells."""
    state = _state(
        [(0, "ColdMage", 2), (1, "ColdMage", 2), (2, "Cultist", 1)],
        pawn_damage={"A3": 48000.0},
    )

    _score, factors, _reason, why = MoveEvaluator().evaluate(_merge(), state)

    assert factors.merge_value == pytest.approx(2.5 + 2 * 0.8)
    assert "+ its copy deals no damage" not in why


def test_explicit_zero_damage_label_keeps_zero_damage_bonus():
    state = _state(
        [(0, "ColdMage", 2), (1, "ColdMage", 2), (2, "Cultist", 1)],
        pawn_damage={"A1": 0.0, "A2": 0.0, "A3": 48000.0},
    )

    _score, factors, _reason, why = MoveEvaluator().evaluate(_merge(), state)

    assert factors.merge_value > 2.5 + 2 * 0.8
    assert "+ its copy deals no damage" in why


# --------------------------------------------------------------- cold mage count
def test_redundant_cc_counts_only_the_same_rank():
    # Four rank-2 Cold Mages under different spellings -> redundant.
    cells = [
        (0, "ColdMage", 2),
        (1, "ColdMage", 2),
        (2, "cold_mage", 2),
        (3, "Cold-Mage", 2),
    ]
    _score, _factors, _reason, why = MoveEvaluator().evaluate(_merge(), _state(cells))
    assert "+ reduce redundant CC" in why

    # Three mages at different ranks are the only legal partners for each
    # other rank: not redundant.
    cells = [(0, "ColdMage", 2), (1, "ColdMage", 2), (2, "ColdMage", 1), (3, "ColdMage", 3)]
    _score, _factors, _reason, why = MoveEvaluator().evaluate(_merge(), _state(cells))
    assert "+ reduce redundant CC" not in why
    assert "+ keep crowd control" in why


# --------------------------------------------------------------- danger logic
def test_survival_and_caution_are_mutually_exclusive():
    thin = _state([(0, "ColdMage", 2), (1, "ColdMage", 2)], danger=0.8)
    _s, _f, _r, thin_why = MoveEvaluator().evaluate(_merge(), thin)

    assert "+ survival value" not in thin_why
    assert "- caution: reduces unit count" in thin_why

    full = _state(
        [
            (0, "ColdMage", 2),
            (1, "ColdMage", 2),
            (2, "Cultist", 1),
            (3, "Cultist", 1),
            (4, "Dryad", 1),
            (5, "Shaman", 1),
        ],
        danger=0.8,
    )
    _s, _f, _r, full_why = MoveEvaluator().evaluate(_merge(), full)

    assert "+ survival value" in full_why
    assert "- caution: reduces unit count" not in full_why


# --------------------------------------------------------------- None safety
def test_null_profile_columns_fall_back_to_defaults():
    state = _state([(0, "ColdMage", 2), (1, "ColdMage", 2)])
    profile = {
        "merge_aggressiveness": None,
        "risk_tolerance": None,
        "space_management": None,
        "upgrade_priority": None,
        "ability_usage": None,
        "deck": None,
    }

    score, factors, _reason, _why = MoveEvaluator().evaluate(_merge(), state, profile)

    assert isinstance(score, float)
    assert isinstance(factors.board_space_gain, float)

    upgrade = CandidateAction(action_type=PlayerActionType.UPGRADE, unit_type="ColdMage")
    score, _factors, _reason, _why = MoveEvaluator().evaluate(upgrade, state, profile)
    assert isinstance(score, float)


def test_none_upgrade_levels_map_does_not_raise():
    state = _state([(0, "ColdMage", 2), (1, "ColdMage", 2)])
    state.upgrade_levels = None
    state.deck_units = []

    score, _factors, _reason, _why = MoveEvaluator().evaluate(_merge(), state)

    assert isinstance(score, float)


# --------------------------------------------------------------- power scale
def test_forward_simulation_gain_is_capped():
    class _StubSimulator:
        def simulate_merge(self, candidate, state, player_deck=None):
            return SimpleNamespace(
                brick_probability=0.0,
                is_deterministic=False,
                expected_value=1000.0,
                dps_probability=1.0,
            )

        def evaluate_board_simple_power(self, board):
            return 0.0

    evaluator = MoveEvaluator()
    evaluator.simulator = _StubSimulator()
    state = _state([(0, "ColdMage", 2), (1, "ColdMage", 2)])

    _score, factors, _reason, _why = evaluator.evaluate(_merge(rank=2), state)

    # Base 2.0 * rank + capped gain 5.0 * dps_weight(1.2) * (0.8 + 0.4).
    assert factors.combat_gain == pytest.approx(2.0 * 2 + 5.0 * 1.2 * 1.2)


# --------------------------------------------------------------- WAIT label
def test_neutral_wait_is_not_labelled_as_a_positive():
    # Full board, medium danger: no branch awards points.
    cells = [(idx, "ColdMage", 1) for idx in range(13)]
    state = _state(cells, danger=0.3)

    _score, _factors, _reason, why = MoveEvaluator().evaluate(
        CandidateAction(action_type=PlayerActionType.WAIT), state
    )

    assert any("neutral" in w for w in why)
    assert not any(w.startswith("+ hold action") for w in why)
