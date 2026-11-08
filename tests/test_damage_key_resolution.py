"""Finding the field that keys the damage dictionary.

`HZHB` was the obvious guess for "the pawn's match id" and it is wrong: on a live
board several pawns share one value and the number changes between runs, so it
behaves like a counter.  The client does not tell us the dictionary's key type
either, so the reader scores every numeric `PawnController` field against the
live dictionary keys and accepts only a field whose values are unique per pawn.

These tests pin that rule down: a shared counter must be rejected even though it
"matches", and a mis-mapping must produce no map at all rather than damage on the
wrong cell.
"""

from types import SimpleNamespace

import pytest

from memory.dps import (
    DamageStats,
    PawnDamage,
    probe_key_sources,
    resolve_key_field,
)
from memory.il2cpp import Field

KLASS = SimpleNamespace(name="PawnController", address=0x1000)


class FakeMem:
    def __init__(self, words):
        self.words = dict(words)

    def u64(self, addr):
        return self.words.get(addr, 0)

    def u32(self, addr):
        return self.words.get(addr, 0) & 0xFFFFFFFF


class FakeIc:
    """Just enough of Il2Cpp for the key probe."""

    def __init__(self, fields, values):
        self._fields = list(fields)
        self.values = dict(values)          # (addr, field name) -> int
        self.p = FakeMem({})

    def fields(self, klass):
        return list(self._fields)

    def field(self, klass, name):
        for f in self._fields:
            if f.name == name:
                return f
        return None

    def read_field_int(self, obj, field):
        return self.values.get((obj, field.name))


def _fields(*spec):
    return [Field(name=name, offset=offset, type_ptr=0) for name, offset in spec]


def _units(*spec):
    return [SimpleNamespace(address=addr, row=row, column=col) for addr, row, col in spec]


def test_shared_counter_is_rejected_and_unique_field_wins():
    """Both pawns read 9105 in `HZHB`; only the second field identifies them."""
    fields = _fields(("HZHB", 0x30), ("HZCI", 0x38))
    ic = FakeIc(
        fields,
        {
            (0x20000, "HZHB"): 9105,
            (0x30000, "HZHB"): 9105,
            (0x20000, "HZCI"): 11,
            (0x30000, "HZCI"): 12,
        },
    )
    units = _units((0x20000, 0, 0), (0x30000, 0, 1))

    resolved = resolve_key_field(ic, units, {11, 12}, klass=KLASS)

    assert resolved is not None
    assert resolved.field.name == "HZCI"
    assert resolved.width == 4


def test_counter_alone_yields_no_key():
    """The old HZHB hypothesis: matches the keys but is not an id."""
    fields = _fields(("HZHB", 0x30))
    ic = FakeIc(fields, {(0x20000, "HZHB"): 9105, (0x30000, "HZHB"): 9105})
    units = _units((0x20000, 0, 0), (0x30000, 0, 1))

    assert probe_key_sources(ic, KLASS, units, {9105})
    assert resolve_key_field(ic, units, {9105}, klass=KLASS) is None


def test_no_matching_field_means_unknown_not_a_guess():
    fields = _fields(("HHAA", 0x30), ("HHAB", 0x38))
    ic = FakeIc(fields, {(0x20000, "HHAA"): 1, (0x30000, "HHAB"): 2})
    units = _units((0x20000, 0, 0), (0x30000, 0, 1))

    assert resolve_key_field(ic, units, {77, 78}, klass=KLASS) is None


def test_missing_units_or_keys_short_circuit():
    ic = FakeIc(_fields(("HZCI", 0x38)), {})
    assert resolve_key_field(ic, [], {1, 2}, klass=KLASS) is None
    assert resolve_key_field(ic, _units((0x20000, 0, 0)), set(), klass=KLASS) is None


def test_cell_damage_maps_rows_onto_cells_once_the_key_is_known():
    fields = _fields(("HZCI", 0x38))
    ic = FakeIc(fields, {(0x20000, "HZCI"): 11, (0x30000, "HZCI"): 12})
    units = _units((0x20000, 0, 0), (0x30000, 2, 4))
    stats = DamageStats(ic)
    stats._addr = 0x9000
    stats._last_rows = [
        PawnDamage(key=11, damage=0.0),
        PawnDamage(key=12, damage=48000.0),
    ]

    assert stats.cell_damage(units, klass=KLASS) == {"A1": 0.0, "C5": 48000.0}
    assert stats.key_field is not None and stats.key_field.field.name == "HZCI"


def test_cell_damage_is_empty_without_a_resolved_key():
    ic = FakeIc(_fields(("HHAA", 0x30)), {})
    stats = DamageStats(ic)
    stats._addr = 0x9000
    stats._last_rows = [PawnDamage(key=1, damage=500.0)]

    assert stats.cell_damage(_units((0x20000, 0, 0)), klass=KLASS) == {}
    assert stats.key_field is None


def test_cell_damage_is_empty_without_rows():
    stats = DamageStats(FakeIc([], {}))
    assert stats.cell_damage(_units((0x20000, 0, 0)), klass=KLASS) == {}
