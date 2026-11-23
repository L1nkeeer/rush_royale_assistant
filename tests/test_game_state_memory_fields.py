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


def test_combat_fields_survive_serialization():
    from game.cell import Cell
    cell = Cell(row=0, column=0, occupied=True, unit_type="chemist", rank=2, stacks=3, is_targeted=True, debuff_type="assassin", armor_shred=45.0)
    c_dict = cell.to_dict()
    restored_cell = Cell.from_dict(c_dict)
    assert restored_cell.stacks == 3
    assert restored_cell.is_targeted is True
    assert restored_cell.debuff_type == "assassin"
    assert restored_cell.armor_shred == 45.0

    state = GameState(
        pawn_stacks={"A1": 3, "B2": 7},
        targeted_cells={"A1": "assassin"},
        boss_armor_broken_pct=45.0,
        pawn_armor_debuff={"A1": -50.0},
        pawn_shred_output={"C1": 45.0},
        pawn_damage={"A1": 150000.0},
    )
    s_dict = state.to_dict()
    restored_state = GameState.from_dict(s_dict)
    assert restored_state.pawn_stacks == {"A1": 3, "B2": 7}
    assert restored_state.targeted_cells == {"A1": "assassin"}
    assert restored_state.boss_armor_broken_pct == 45.0
    assert restored_state.pawn_armor_debuff == {"A1": -50.0}
    assert restored_state.pawn_shred_output == {"C1": 45.0}
    assert restored_state.pawn_damage == {"A1": 150000.0}
