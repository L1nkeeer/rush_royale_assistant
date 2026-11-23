"""Merge scoring driven by the real per-pawn damage from memory.

`state.pawn_damage` is filled by `memory/dps.py` (cell label -> damage).  The
evaluator must keep its old behaviour when the map is empty, because the CV
pipeline has no damage numbers at all: a merge score must never change just
because the memory reader is unavailable.

The interesting case is two copies of the same unit and rank.  They look
identical on the board, but only one of them can be shooting: the other is
blocked, out of range or simply worse placed.  Merging the one that deals
nothing is free; merging the one that carries the board costs real damage.
"""

import pytest

from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction
from game.action import PlayerActionType
from game.board import Board
from game.game_state import GameState


def _state(pawn_damage=None):
    board = Board()
    board.set_cell(idx=0, unit_type="ColdMage", rank=2)   # A1, source
    board.set_cell(idx=1, unit_type="ColdMage", rank=2)   # A2, target
    state = GameState(board=board, danger_level=0.2)
    if pawn_damage is not None:
        state.pawn_damage = dict(pawn_damage)
    return state


def _candidate(source="A1", target="A2"):
    return CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell=source,
        target_cell=target,
        unit_type="ColdMage",
        rank=2,
    )


def _score(state, source="A1"):
    return MoveEvaluator().evaluate(_candidate(source=source), state)


def test_empty_damage_map_keeps_the_old_score():
    """No memory numbers -> scores must be exactly what they were before."""
    before = _score(_state())[0]
    after = _score(_state(pawn_damage={}))[0]

    assert before == pytest.approx(after)


def test_merging_pawns_that_deal_nothing_is_encouraged():
    # A standard merge consumes BOTH pawns, so both must be idle.  B1 is the
    # board's top dealer here; it is not part of the merge.
    state = _state(pawn_damage={"A1": 0.0, "A2": 0.0, "B1": 48000.0})
    base = _score(_state())[0]

    score, factors, _reason, why = _score(state)

    assert score > base
    assert factors.merge_value > 2.5
    assert any("deals no damage" in w for w in why)


def test_merging_the_top_damage_dealer_is_penalised():
    state = _state(pawn_damage={"A1": 48000.0, "A2": 300.0})
    base = _score(_state())[0]

    score, factors, _reason, why = _score(state)

    assert score < base
    assert factors.bad_merge > 0.0
    assert any("top damage dealer" in w for w in why)


def test_target_that_is_the_top_dealer_also_triggers_the_penalty():
    """The merge consumes the target too: only checking the source missed this."""
    state = _state(pawn_damage={"A1": 300.0, "A2": 48000.0})
    base = _score(_state())[0]

    score, factors, _reason, why = _score(state)

    assert score < base
    assert factors.bad_merge > 0.0
    assert any("top damage dealer" in w for w in why)


def test_middle_of_the_pack_is_neutral():
    """Neither consumed pawn is the board's top dealer, so nothing changes."""
    state = _state(pawn_damage={"A1": 20000.0, "A2": 30000.0, "B1": 48000.0})
    base = _score(_state())[0]

    score, factors, _reason, _why = _score(state)

    assert score == pytest.approx(base)
    assert factors.bad_merge == 0.0


def test_all_zero_damage_does_not_turn_every_merge_into_a_bonus():
    """Before the first attack every pawn reads 0: that is not information."""
    state = _state(pawn_damage={"A1": 0.0, "A2": 0.0})
    base = _score(_state())[0]

    score, _factors, _reason, _why = _score(state)

    assert score == pytest.approx(base)


def test_garbage_values_are_ignored_instead_of_raising():
    state = _state(pawn_damage={"A1": "n/a", "A2": None, "B1": 10.0})

    score, _factors, _reason, _why = _score(state)

    assert isinstance(score, float)


def test_missing_damage_label_is_not_assumed_to_be_zero():
    state = _state(pawn_damage={"A5": 48000.0})

    score, _factors, _reason, why = _score(state, source="A1")

    assert score == pytest.approx(_score(_state())[0])
    assert not any("deals no damage" in w for w in why)
