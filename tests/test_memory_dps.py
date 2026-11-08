"""Damage reader: dictionary parsing, key/value extraction, graceful empties.

No game process is touched: a sparse fake address space and a fake il2cpp
reflection layer stand in for the client, so the whole file runs offline in
milliseconds.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace

from memory.dps import (
    PAWN_NAME,
    PAWN_NAMESPACE,
    STATS_NAME,
    STATS_NAMESPACE,
    DamageStats,
    DictEntry,
    PawnDamage,
    cell_label,
    damage_by_cell,
    decode_field,
    dict_entries,
    read_pawn_models,
)
from memory.il2cpp import Field, Klass

MODEL_NS = "Random.Game.Model.Statistics"


# --------------------------------------------------------------------- fakes
class FakeMem:
    """Sparse byte space: reads stop at the first unreadable byte."""

    def __init__(self) -> None:
        self.blocks = []

    def put(self, addr: int, data: bytes) -> None:
        self.blocks.append((int(addr), bytes(data)))

    def read(self, addr: int, size: int) -> bytes:
        addr = int(addr)
        out = bytearray()
        while len(out) < size:
            # newest write wins: the tests overwrite fields on purpose
            for base, data in reversed(self.blocks):
                if base <= addr < base + len(data):
                    take = min(size - len(out), base + len(data) - addr)
                    out += data[addr - base : addr - base + take]
                    addr += take
                    break
            else:
                break
        return bytes(out)

    def u32(self, addr: int):
        data = self.read(addr, 4)
        return int.from_bytes(data, "little") if len(data) == 4 else None

    def u64(self, addr: int):
        data = self.read(addr, 8)
        return int.from_bytes(data, "little") if len(data) == 8 else None

    def i32(self, addr: int):
        data = self.read(addr, 4)
        return int.from_bytes(data, "little", signed=True) if len(data) == 4 else None


class FakeIc:
    """Just enough reflection for `memory.dps`: classes, fields, instances."""

    def __init__(self) -> None:
        self.p = FakeMem()
        self.classes = {}
        self.tables = {}
        self.objects = {}
        self.scans = 0
        self._next = 0x100000

    # -- allocation ------------------------------------------------------
    def alloc(self, size: int) -> int:
        addr = self._next
        self._next += (size + 0xFFF) & ~0xFFF
        return addr

    def put(self, addr: int, data: bytes) -> None:
        self.p.put(addr, data)

    def add_class(self, name: str, namespace: str, fields) -> Klass:
        klass = Klass(self.alloc(0x200), name, namespace)
        self.classes[klass.address] = klass
        self.tables[klass.address] = [Field(n, off, 0) for n, off in fields]
        self.objects[klass.address] = []
        return klass

    def add_object(self, klass: Klass) -> int:
        obj = self.alloc(0x100)
        self.put(obj, struct.pack("<Q", klass.address))
        self.objects[klass.address].append(obj)
        return obj

    # -- reflection API used by memory.dps --------------------------------
    def find_class(self, name: str, namespace=None):
        for klass in self.classes.values():
            if klass.name == name and (namespace is None or klass.namespace == namespace):
                return klass
        return None

    def fields(self, klass: Klass):
        return self.tables.get(klass.address, [])

    def class_of(self, addr: int):
        pointer = self.p.u64(addr)
        return self.classes.get(pointer) if pointer else None

    def instances(self, klass: Klass, limit: int = 256):
        self.scans += 1
        return list(self.objects.get(klass.address, []))[:limit]

    def read_string(self, addr: int, limit: int = 128) -> str:
        return ""


class BrokenIc:
    """A reader that must degrade instead of raising."""

    def __init__(self) -> None:
        self.p = FakeMem()

    def find_class(self, name: str, namespace=None):
        raise RuntimeError("process is gone")


def put_dict(ic: FakeIc, slots, *, count=None, entries_len=None, capacity=None) -> int:
    """Build a `Dictionary<,>`: header + entries array, like il2cpp lays it out."""
    capacity = capacity if capacity is not None else max(1, len(slots))
    entries = ic.alloc(0x20 + capacity * 0x18)
    payload = bytearray()
    for i in range(capacity):
        slot = slots[i] if i < len(slots) else None
        if slot is None:
            payload += struct.pack("<IIQQ", 0xFFFFFFFF, 0xFFFFFFFF, 0, 0)
        else:
            key, value = slot
            payload += struct.pack("<IIqQ", i + 1, 0xFFFFFFFF, key, value)
    ic.put(entries + 0x18, struct.pack("<I", capacity if entries_len is None else entries_len))
    ic.put(entries + 0x20, bytes(payload))

    header = ic.alloc(0x40)
    ic.put(header + 0x18, struct.pack("<Q", entries))
    ic.put(header + 0x20, struct.pack("<I", len(slots) if count is None else count))
    return header


# ------------------------------------------------------------------ dictionary
def test_entries_skip_free_slots_and_read_int_keys():
    ic = FakeIc()
    table = put_dict(ic, [(-7, 0x1111), None, (42, 0x2222), None])

    entries = dict_entries(ic, table, limit=16)

    assert [e.index for e in entries] == [0, 2]
    assert [e.key for e in entries] == [-7, 42]
    assert [e.value for e in entries] == [0x1111, 0x2222]
    assert all(e.is_int32_key for e in entries)


def test_long_key_keeps_its_high_word():
    ic = FakeIc()
    big = 0x1_0000_0009
    table = put_dict(ic, [(big, 0xAABB)])

    (entry,) = dict_entries(ic, table)

    assert entry.key == big
    assert entry.key64 == big
    assert entry.is_int32_key is False


def test_garbage_count_is_capped_not_fatal():
    ic = FakeIc()
    table = put_dict(ic, [(1, 0x10), (2, 0x20)], count=0xFFFFFFF0, entries_len=0xFFFFFFF0)

    rows = dict_entries(ic, table, limit=8)

    assert len(rows) == 2
    assert [r.key for r in rows] == [1, 2]


def test_zero_and_negative_counts_read_as_empty():
    ic = FakeIc()
    assert dict_entries(ic, put_dict(ic, [])) == []
    assert dict_entries(ic, put_dict(ic, [(1, 2)], count=0)) == []


def test_bad_table_pointer_is_empty():
    ic = FakeIc()
    assert dict_entries(ic, 0) == []
    assert dict_entries(ic, 0x10) == []

    header = ic.alloc(0x40)
    ic.put(header + 0x20, struct.pack("<I", 5))  # count without an entries pointer
    assert dict_entries(ic, header) == []


def test_truncated_entries_array_yields_the_readable_rows():
    ic = FakeIc()
    table = put_dict(ic, [(1, 0x10), (2, 0x20), (3, 0x30)])
    entries_ptr = ic.p.u64(table + 0x18)
    # pretend the last slot cannot be read: drop everything from slot 2 on
    ic.p.blocks = [(base, data) for base, data in ic.p.blocks if not (base == entries_ptr + 0x20)]
    ic.put(entries_ptr + 0x20, struct.pack("<IIqQ", 1, 0xFFFFFFFF, 1, 0x10) + struct.pack("<IIqQ", 2, 0xFFFFFFFF, 2, 0x20))

    rows = dict_entries(ic, table)

    assert [r.key for r in rows] == [1, 2]


# ----------------------------------------------------------------------- world
def build_world() -> tuple[FakeIc, dict]:
    ic = FakeIc()
    stats_klass = ic.add_class(STATS_NAME, STATS_NAMESPACE, [
        ("_id", 0x10), ("_damageTotal", 0x18), ("_abilityUses", 0x20), ("_pawnStatistics", 0x28),
    ])
    pawn_klass = ic.add_class(PAWN_NAME, PAWN_NAMESPACE, [
        ("_damageModel", 0x10), ("_criticalModel", 0x18), ("_healModel", 0x20),
        ("_mergeLevel", 0x28), ("_mergeAmount", 0x2C), ("_summonAmount", 0x30),
        ("_tagsById", 0x38),
    ])
    damage_klass = ic.add_class("PawnDamageModel", MODEL_NS, [
        ("_count", 0x10), ("_value", 0x14), ("_extra", 0x18),
    ])
    crit_klass = ic.add_class("PawnCriticalModel", MODEL_NS, [("_hits", 0x10)])

    damage = ic.add_object(damage_klass)
    ic.put(damage + 0x10, struct.pack("<i", 7))
    ic.put(damage + 0x14, struct.pack("<f", 12.5))
    ic.put(damage + 0x18, struct.pack("<d", 99.5))

    critical = ic.add_object(crit_klass)
    ic.put(critical + 0x10, struct.pack("<q", 3))

    pawn = ic.add_object(pawn_klass)
    ic.put(pawn + 0x10, struct.pack("<Q", damage))
    ic.put(pawn + 0x18, struct.pack("<Q", critical))
    ic.put(pawn + 0x28, struct.pack("<i", 3))
    ic.put(pawn + 0x2C, struct.pack("<i", 4))
    ic.put(pawn + 0x30, struct.pack("<i", 1))

    stats = ic.add_object(stats_klass)
    ic.put(stats + 0x18, struct.pack("<d", 4242.0))
    table = put_dict(ic, [(101, pawn)])
    ic.put(stats + 0x28, struct.pack("<Q", table))

    return ic, {"stats": stats, "pawn": pawn, "damage": damage, "critical": critical,
                "stats_klass": stats_klass, "pawn_klass": pawn_klass}


# ---------------------------------------------------------------------- reader
def test_snapshot_reads_rows_and_models():
    ic, world = build_world()
    reader = DamageStats(ic)

    rows = reader.snapshot()

    assert len(rows) == 1
    row = rows[0]
    assert row.key == 101
    assert row.damage == 12.5          # `_value`, chosen by name hint
    assert row.source("damage") == "_value"
    assert row.critical == 3.0         # 8-byte int in a wide field
    assert row.heal is None            # model pointer is null
    assert (row.merge_level, row.merge_amount, row.summon_amount) == (3, 4, 1)

    damage_model = row.model("damage")
    assert damage_model is not None
    assert damage_model.class_name == "PawnDamageModel"
    assert damage_model.numbers() == {"_count": 7.0, "_value": 12.5, "_extra": 99.5}
    assert reader.damage_by_key() == {101: 12.5}
    assert reader.best().key == 101


def test_snapshot_caches_instances_between_ticks():
    ic, world = build_world()
    reader = DamageStats(ic)

    reader.snapshot()
    reader.snapshot()
    reader.snapshot()

    assert ic.scans == 1
    assert reader.scans == 1

    reader.rescan()
    assert ic.scans == 2


def test_cached_statistics_object_expires(monkeypatch):
    """A statistics object from the previous match must not be trusted forever."""
    clock = [1000.0]
    monkeypatch.setattr("memory.dps.time.monotonic", lambda: clock[0])
    ic, world = build_world()
    reader = DamageStats(ic, object_ttl=5.0, rescan_interval=60.0)

    reader.snapshot()
    assert reader.scans == 1

    clock[0] += 1.0
    reader.snapshot()
    assert reader.scans == 1  # inside the TTL: cheap read, no sweep

    clock[0] += 10.0  # past the TTL, still inside the 60 s scan backoff
    reader.snapshot()
    assert reader.scans == 2


def test_default_constructed_instance_is_an_empty_snapshot():
    ic, world = build_world()
    table = put_dict(ic, [])
    ic.put(world["stats"] + 0x28, struct.pack("<Q", table))
    reader = DamageStats(ic)

    assert reader.snapshot() == []
    assert reader.rows == []
    assert reader.in_match is False
    assert reader.status()["rows"] == 0
    assert reader.error == ""


def test_garbage_values_are_skipped():
    ic, world = build_world()
    table = put_dict(ic, [(1, 0xFFFFFFFFFFFF), (2, 0x10), (3, world["pawn"])])
    ic.put(world["stats"] + 0x28, struct.pack("<Q", table))

    rows = DamageStats(ic).snapshot()

    assert [row.key for row in rows] == [3]


def test_dead_reader_degrades_to_empty():
    reader = DamageStats(BrokenIc())

    assert reader.snapshot() == []
    assert reader.status()["rows"] == 0
    assert "gone" in reader.error


def test_reader_without_an_ic_reports_empty():
    assert DamageStats(None).snapshot() == []


def test_read_pawn_models_works_without_a_dictionary():
    """`--models` must be able to describe the classes outside a match."""
    ic, world = build_world()

    dumps = read_pawn_models(ic, world["pawn"])

    assert [d.role for d in dumps] == ["damage", "critical"]
    assert dumps[0].numbers()["_value"] == 12.5


def test_model_pointer_to_a_statistics_object_is_ignored():
    """Dead PawnStatistics objects point at neighbours; that is not a model."""
    ic, world = build_world()
    ic.put(world["pawn"] + 0x20, struct.pack("<Q", world["pawn"]))  # _healModel -> itself

    dumps = read_pawn_models(ic, world["pawn"])

    assert [d.role for d in dumps] == ["damage", "critical"]


# ------------------------------------------------------------------ field dump
def test_decode_field_uses_the_gap_to_the_next_field():
    ic = FakeIc()
    klass = ic.add_class("Model", MODEL_NS, [("_a", 0x10), ("_b", 0x14), ("_c", 0x18)])
    obj = ic.add_object(klass)
    ic.put(obj + 0x10, struct.pack("<i", 5))
    ic.put(obj + 0x14, struct.pack("<f", 2.5))
    ic.put(obj + 0x18, struct.pack("<d", 1.25))

    fields = ic.fields(klass)
    a = decode_field(ic, obj, fields[0], fields[1].offset - fields[0].offset)
    b = decode_field(ic, obj, fields[1], fields[2].offset - fields[1].offset)
    c = decode_field(ic, obj, fields[2], 8)

    assert (a.size, a.wide) == (4, False)
    assert a.number() == 5.0
    assert b.number() == 2.5
    assert c.number() == 1.25


def test_entry_dataclass_accepts_a_raw_key_value_pair():
    entry = DictEntry(index=0, hash=1, key=9, value=0x1234)
    assert entry.is_int32_key is True


# ------------------------------------------------------------- board wiring
def test_cell_labels_match_the_board_reader():
    assert cell_label(0, 0) == "A1"
    assert cell_label(1, 1) == "B2"
    assert cell_label(2, 4) == "C5"


def test_damage_by_cell_maps_rows_through_pawn_ids():
    units = [
        SimpleNamespace(row=0, column=0, address=0x1000),
        SimpleNamespace(row=1, column=1, address=0x2000),
        SimpleNamespace(row=2, column=4, address=0x3000),  # no HZHB read
    ]
    ids = {0x1000: 7, 0x2000: 9}
    rows = [
        PawnDamage(key=7, damage=48000.0),
        PawnDamage(key=9, damage=0.0),
        PawnDamage(key=42, damage=999.0),  # row without a live pawn
    ]

    # a pawn that has not dealt damage yet stays 0.0; unmapped rows are dropped
    assert damage_by_cell(rows, units, ids) == {"A1": 48000.0, "B2": 0.0}


def test_reader_exposes_the_cell_map_of_its_last_snapshot():
    ic, world = build_world()
    reader = DamageStats(ic)
    reader.snapshot()

    units = [SimpleNamespace(row=0, column=0, address=0xDEAD)]

    assert reader.damage_by_cell(units, {0xDEAD: 101}) == {"A1": 12.5}
    assert reader.damage_by_cell([], {}) == {}

def test_class_and_field_names_come_from_offsets_config():
    ic, world = build_world()
    cfg = {
        "stats": {
            "class": STATS_NAME,
            "namespace": STATS_NAMESPACE,
            "damage_total_field": "_damageTotal",
            "pawn_stats_field": "_pawnStatistics",
            "pawn_class": PAWN_NAME,
            "pawn_namespace": PAWN_NAMESPACE,
        }
    }
    reader = DamageStats(ic, cfg=cfg)

    assert reader.stats_name == STATS_NAME
    assert reader.pawn_field_name == "_pawnStatistics"
    assert reader.snapshot()[0].key == 101


def test_renamed_class_in_config_is_reported_instead_of_guessed():
    ic, world = build_world()
    reader = DamageStats(ic, cfg={"class": "PatchedStatisticsData"})

    assert reader.snapshot() == []
    assert "PatchedStatisticsData" in reader.error
