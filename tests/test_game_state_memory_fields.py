"""The memory-only fields on GameState.

These three are filled from the il2cpp heap (`memory/dps.py`, `memory/hand.py`),
which means they must default to "unknown" rather than to a plausible-looking
zero: the CV pipeline has no idea about damage per pawn or the hand, and a fake
`0` would silently win comparisons in the evaluator.
"""

from game.game_state import GameState


def test_memory_fields_start_unknown():
    state = GameState()

    assert state.pawn_damage == {}
    assert state.hand_units == []
    assert state.can_spawn is None


def test_memory_fields_are_not_shared_between_states():
    first = GameState()
    first.pawn_damage["A1"] = 100.0
    first.hand_units.append("coldmage")

    second = GameState()

    assert second.pawn_damage == {}
    assert second.hand_units == []


def test_can_spawn_distinguishes_false_from_unknown():
    """`False` means memory said "no mana", `None` means nobody looked."""
    assert GameState().can_spawn is None
    state = GameState(can_spawn=False)
    assert state.can_spawn is False


def test_danger_is_unknown_until_the_track_was_read():
    """0.0 is a real "no danger", so it cannot double as "not measured"."""
    assert GameState().danger_known is False
    assert GameState(danger_level=0.0, danger_known=True).danger_known is True


def test_danger_known_survives_serialization():
    state = GameState(danger_level=0.42, danger_known=True)

    restored = GameState.from_dict(state.to_dict())

    assert restored.danger_known is True
    assert restored.danger_level == 0.42
