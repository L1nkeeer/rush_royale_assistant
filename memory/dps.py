"""Per-pawn damage straight out of the game's own statistics objects.

Why: auto-merge has to decide which pawn to level up, and rank plus unit type is
only a guess -- a rank-3 ColdMage next to a rank-1 Knight can be the weaker one.
The client already aggregates the real contribution itself:

    PlayerStatisticsData            one per player / per stats view
      _damageTotal   double         the number the end-of-match screen shows
      _pawnStatistics Dictionary<key, PawnStatistics>
    PawnStatistics                  one row per pawn id
      _damageModel / _criticalModel / _healModel   counter objects
      _mergeLevel / _mergeAmount / _summonAmount   ints
      _tagsById

Verified on the live client (build 2026-10, reflection only, no match running):

- both classes resolve by name and carry exactly the fields used here;
- `Dictionary<,>` is the .NET Core layout: `_entries` at +0x18, `_count` int32 at
  +0x20, entry array data at entries+0x20, stride 0x18 (`hash` int32, `next`
  int32, 8-byte key, 8-byte value pointer), free slots have `hash == -1`;
- outside a match every instance is default-constructed: `_damageTotal = 0.0`
  and `_pawnStatistics` has zero rows.  An empty snapshot is therefore a normal
  state, not an error.

NOT verified yet (the game is idle while this module was written):

- which `PawnController` field keys the dictionary.  `HZHB` was the first guess
  and it is **wrong**: on a live board several pawns share one `HZHB` value and
  it changes between runs, so it behaves like a counter, not an id.  The key is
  therefore discovered at runtime by `resolve_key_field` (a field qualifies only
  if its values hit the dictionary keys *and* are unique per pawn), used by
  `DamageStats.cell_damage()`.  `tools/rr_dps.py --map` prints the scoring.
- what the counters inside the three model objects are called.  They are dumped
  generically (`ModelDump`), and every chosen number is reported together with
  the field name it came from, so no decision here depends on guessing right.

Robustness rules learned from the board/signals readers: a failed read returns
``None``/``b""``, a garbage read returns anything, so every pointer is range
checked and every walk is capped.  Nothing in this module writes to the game.

Entry points:

    DamageStats(ic).snapshot()        -> List[PawnDamage], best damage first
    DamageStats(ic).cell_damage(units) -> {"A1": 48000.0, ...} for pawn_damage
    damage_by_cell(rows, units, ids)  -> same map when the caller knows the key
    pawn_ids(ic, units, field, width) -> PawnController address -> field value
"""

from __future__ import annotations

import logging
import math
import struct
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from memory.il2cpp import Field, Klass
from memory.winmem import proc_handle

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

logger = logging.getLogger(__name__)

STATS_NAME = "PlayerStatisticsData"
STATS_NAMESPACE = "Random.Game.Model.Statistics.Data"
PAWN_NAME = "PawnStatistics"
PAWN_NAMESPACE = "Random.Game.Model.Statistics"

# Field names, not offsets: the runtime layout is resolved through il2cpp's own
# field tables, so a patch that moves a field does not break this module.
STATS_FIELD_TOTAL = "_damageTotal"
STATS_FIELD_PAWNS = "_pawnStatistics"
PAWN_FIELD_LEVEL = "_mergeLevel"
PAWN_FIELD_AMOUNT = "_mergeAmount"
PAWN_FIELD_SUMMON = "_summonAmount"
MODEL_ROLES: Tuple[Tuple[str, str], ...] = (
    ("damage", "_damageModel"),
    ("critical", "_criticalModel"),
    ("heal", "_healModel"),
)

# Dictionary<,> layout.  Stable across .NET Core / il2cpp builds, and verified
# on this client by the probe that produced these field offsets.
BUCKETS_OFF = 0x10
ENTRIES_OFF = 0x18
COUNT_OFF = 0x20
ENTRY_ARRAY_LEN_OFF = 0x18
ENTRY_ARRAY_DATA_OFF = 0x20
ENTRY_STRIDE = 0x18
ENTRY_HASH_OFF = 0x00
ENTRY_KEY_OFF = 0x08
ENTRY_VALUE_OFF = 0x10
FREE_HASH = 0xFFFFFFFF  # `p.u32` is unsigned, so -1 reads as 0xFFFFFFFF

MAX_ROWS = 512
MAX_INSTANCES = 512

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF
_INT_LIMIT = 1_000_000_000


# --------------------------------------------------------------------- helpers
def _plausible(value: Optional[int]) -> bool:
    """A failed read returns ``None``; a garbage read can return anything."""
    return bool(value) and _PTR_MIN < int(value) < _PTR_MAX


def _read(ic, addr: int, size: int) -> bytes:
    if not _plausible(addr) or size <= 0:
        return b""
    try:
        data = ic.p.read(addr, size)
    except Exception:
        return b""
    return bytes(data) if data else b""


def _u64(ic, addr: int) -> int:
    if not _plausible(addr):
        return 0
    try:
        value = ic.p.u64(addr)
    except Exception:
        return 0
    return int(value) if value else 0


def _u32(ic, addr: int) -> int:
    if not _plausible(addr):
        return 0
    try:
        value = ic.p.u32(addr)
    except Exception:
        return 0
    return int(value) if value else 0


def _i32(ic, addr: int) -> int:
    raw = _read(ic, addr, 4)
    return int.from_bytes(raw, "little", signed=True) if len(raw) == 4 else 0


def read_double(ic, addr: int) -> Optional[float]:
    raw = _read(ic, addr, 8)
    if len(raw) < 8:
        return None
    return struct.unpack("<d", raw)[0]


def cell_label(row: int, column: int) -> str:
    """Board cell name ("A1"), the key `GameState.pawn_damage` uses."""
    return f"{chr(65 + max(0, min(25, row)))}{column + 1}"


def pawn_ids(ic, units, field: Field, width: int = 4) -> Dict[int, int]:
    """PawnController address -> the value of `field` for that pawn.

    `field` is the field that keys the damage dictionary; the caller resolves it
    (see `resolve_key_field`), because `HZHB` turned out to be a shared counter,
    not a per-pawn id.  `width` is 8 for a 64-bit id field.  A destroyed pawn
    keeps a readable object for a while, hence the None check.
    """
    out: Dict[int, int] = {}
    if _HAVE_RR_CORE and units:
        h_val = proc_handle(ic)
        if h_val:
            addrs = [int(getattr(u, "address", 0) or 0) for u in units]
            valid_idx = [i for i, a in enumerate(addrs) if a]
            if valid_idx:
                try:
                    mat = rr_core.batch_read_pawn_fields_py(
                        h_val, [addrs[i] for i in valid_idx], [int(field.offset)], int(width)
                    )
                    if mat and mat[0]:
                        for a, val in zip((addrs[i] for i in valid_idx), mat[0]):
                            if val is not None:
                                out[a] = int(val)
                        return out
                except Exception:
                    out.clear()
    for unit in units:
        address = getattr(unit, "address", 0)
        if not address:
            continue
        if width == 8:
            value = _u64(ic, address + field.offset)
        else:
            value = _safe_read_int(ic, address, field)
        if value is not None:
            out[address] = value
    return out


@dataclass(frozen=True)
class KeySource:
    """One numeric `PawnController` field scored against the dictionary keys."""

    name: str
    offset: int
    matched: int
    unique: int

    def __str__(self) -> str:
        return f"{self.name}@{self.offset:#x} matched={self.matched} unique={self.unique}"


def probe_key_sources(ic, klass: Klass, units, keys, width: int = 4) -> List[KeySource]:
    """Score every numeric field of the pawn class against the damage keys.

    `HZHB` looked like the id but is shared by every pawn on a freshly built
    board, so trusting one hard-coded field is wrong.  A field is the key only
    when two things hold at once: most live pawns' values are present in the
    dictionary **and** those values are distinct (a shared counter cannot
    identify a row).  `unique` counts distinct values, which is what separates a
    real id from an index-like counter.
    """
    if not units or not keys:
        return []
    found: List[KeySource] = []
    fields_to_probe = [f for f in ic.fields(klass) if f.offset >= 0x10]
    if _HAVE_RR_CORE and fields_to_probe:
        h_val = proc_handle(ic)
        if h_val:
            addrs = [int(getattr(u, "address", 0) or 0) for u in units]
            addrs = [a for a in addrs if a]
            if addrs:
                try:
                    mat = rr_core.batch_read_pawn_fields_py(
                        h_val, addrs, [int(f.offset) for f in fields_to_probe], int(width)
                    )
                    for field, row_vals in zip(fields_to_probe, mat):
                        matched = 0
                        uniq = set()
                        for v in row_vals:
                            if v is not None and int(v) in keys:
                                matched += 1
                                uniq.add(int(v))
                        if matched:
                            found.append(KeySource(field.name, field.offset, matched, len(uniq)))
                    found.sort(key=lambda source: (-source.unique, -source.matched, source.offset))
                    return found
                except Exception:
                    found.clear()
    for field in fields_to_probe:
        values: List[int] = []
        for unit in units:
            address = getattr(unit, "address", 0)
            if not address:
                continue
            value = _u64(ic, address + field.offset) if width == 8 else _safe_read_int(ic, address, field)
            if value is None:
                continue
            values.append(int(value))
        matched = sum(1 for value in values if value in keys)
        if not matched:
            continue
        unique = len({value for value in values if value in keys})
        found.append(KeySource(field.name, field.offset, matched, unique))
    found.sort(key=lambda source: (-source.unique, -source.matched, source.offset))
    return found


@dataclass(frozen=True)
class ResolvedKey:
    """The pawn field that keys the damage dictionary, and how wide it is."""

    field: Field
    width: int = 4

    def __str__(self) -> str:
        return f"{self.field.name}@{self.field.offset:#x} ({self.width * 8} bit)"


def resolve_key_field(
    ic,
    units,
    keys,
    *,
    klass: Optional[Klass] = None,
    prefer: Optional[Field] = None,
) -> Optional[ResolvedKey]:
    """The pawn field that really keys the damage dictionary, or ``None``.

    Tries 4- and 8-byte values (an id can be either) and accepts only a field
    that is unique across the matched pawns.  When nothing qualifies the caller
    must treat the damage map as unknown instead of guessing: a wrong mapping
    would attribute one pawn's damage to another cell.
    """
    if not units or not keys:
        return None
    if klass is None:
        klass = _class_of(ic, getattr(units[0], "address", 0))
    if klass is None:
        return None
    candidates: List[Tuple[KeySource, int]] = []
    for width in (4, 8):
        for source in probe_key_sources(ic, klass, units, keys, width=width):
            if source.unique < 2:  # one id for several pawns: not an id
                continue
            if source.unique * 2 < source.matched:  # too many collisions
                continue
            candidates.append((source, width))
    if not candidates:
        return None
    if prefer is not None:
        for source, width in candidates:
            if source.name == prefer.name:
                field = ic.field(klass, prefer.name)
                if field is not None:
                    return ResolvedKey(field, width)
    candidates.sort(key=lambda item: (-item[0].unique, -item[0].matched, item[1]))
    source, width = candidates[0]
    field = ic.field(klass, source.name)
    return ResolvedKey(field, width) if field is not None else None



def _class_of(ic, addr: int) -> Optional[Klass]:
    if not _plausible(addr):
        return None
    try:
        return ic.class_of(addr)
    except Exception:
        return None


def _read_string(ic, addr: int, limit: int = 48) -> str:
    try:
        return ic.read_string(addr, limit) or ""
    except Exception:
        return ""


def _safe_read_int(ic, obj: int, field: Field) -> Optional[int]:
    if not _plausible(obj):
        return None
    try:
        return ic.read_field_int(obj, field)
    except Exception:
        return None


def _class_fields(ic, klass: Klass, cache: Optional[Dict[int, Dict[str, Field]]] = None) -> Dict[str, Field]:
    """Field table of one class, memoised by class address."""
    if cache is not None:
        cached = cache.get(klass.address)
        if cached is not None:
            return cached
    table: Dict[str, Field] = {}
    try:
        for f in ic.fields(klass):
            table.setdefault(f.name, f)
    except Exception:
        logger.debug("field table unreadable for %s", klass, exc_info=True)
    if cache is not None:
        cache[klass.address] = table
    return table


def _field(table: Dict[str, Field], name: str) -> Optional[Field]:
    f = table.get(name)
    if f is not None:
        return f
    low = name.lower()
    for key, value in table.items():
        if key.lower() == low:
            return value
    return None


# ------------------------------------------------------------------- dictionary
@dataclass(frozen=True)
class DictEntry:
    """One used slot of a `Dictionary<,>` entries array."""

    index: int
    hash: int
    key: int
    value: int
    key64: int = 0

    @property
    def is_int32_key(self) -> bool:
        """True when the key's high word is padding/sign, i.e. the key is an int.

        A genuine `long` key below 2**32 is indistinguishable from an `int` key,
        but it also has the same numeric value, so the distinction never matters
        when matching against `PawnController.HZHB`.
        """
        return (self.key64 >> 32) in (0, 0xFFFFFFFF)


def dict_entries(ic, table: int, limit: int = MAX_ROWS) -> List[DictEntry]:
    """Used entries of the Dictionary whose managed object is `table`.

    The whole entries array is read in one call instead of five reads per slot:
    a live tick may walk this table several times per second.  A garbage header
    yields an empty list, never an exception -- a partly readable array yields
    the rows that could be read.
    """
    if not _plausible(table):
        return []
    if _HAVE_RR_CORE:
        h_val = proc_handle(ic)
        if h_val:
            try:
                raw_rows = rr_core.batch_read_dict_entries_py(h_val, int(table), max(1, int(limit)))
                return [
                    DictEntry(index=i, hash=h, key=k, value=v, key64=k64)
                    for i, h, k, v, k64 in raw_rows
                ]
            except Exception:
                pass
    count = _u32(ic, table + COUNT_OFF)
    entries = _u64(ic, table + ENTRIES_OFF)
    if not _plausible(entries) or count <= 0:
        return []

    # `_count` is authoritative but can be a leftover garbage value; the array
    # length is a second opinion and `limit` is the hard cap.
    capacity = _u32(ic, entries + ENTRY_ARRAY_LEN_OFF)
    slots = min(count, max(1, int(limit)))
    if 0 < capacity < slots:
        slots = capacity
    if slots <= 0:
        return []

    raw = _read(ic, entries + ENTRY_ARRAY_DATA_OFF, slots * ENTRY_STRIDE)
    if len(raw) < ENTRY_STRIDE:
        return []
    slots = len(raw) // ENTRY_STRIDE

    out: List[DictEntry] = []
    for i in range(slots):
        base = i * ENTRY_STRIDE
        hash_ = int.from_bytes(raw[base + ENTRY_HASH_OFF : base + ENTRY_HASH_OFF + 4], "little")
        if hash_ == FREE_HASH:
            continue
        key_offset = base + ENTRY_KEY_OFF
        key64 = int.from_bytes(raw[key_offset : key_offset + 8], "little")
        upper = int.from_bytes(raw[key_offset + 4 : key_offset + 8], "little")
        # An `int` key is 4 bytes plus padding, so the high half is 0 (or the
        # sign extension 0xFFFFFFFF); a real `long` key keeps its high word.
        key = int.from_bytes(raw[key_offset : key_offset + 4], "little", signed=True) if upper in (0, 0xFFFFFFFF) else key64
        value = int.from_bytes(raw[base + ENTRY_VALUE_OFF : base + ENTRY_VALUE_OFF + 8], "little")
        out.append(DictEntry(index=i, hash=hash_, key=key, value=value, key64=key64))
    return out


# ----------------------------------------------------------------------- models
@dataclass(frozen=True)
class ModelField:
    """One field of a counter object, decoded without knowing its type.

    il2cpp's field table gives a name, an offset and an opaque `Il2CppType*`
    pointer whose encoding moves between builds, so the value is decoded by
    width instead: the gap to the next field gives the width (4 or 8 bytes) and
    both the integer and the float reading of those bytes are kept.  The probe
    prints both; `number()` reports which one looked like a real number.
    """

    name: str
    offset: int
    size: int = 8
    wide: bool = True
    readable: bool = True
    raw: int = 0
    int_value: Optional[int] = None
    float_value: Optional[float] = None
    int32_value: Optional[int] = None
    float32_value: Optional[float] = None
    ptr_class: str = ""
    text: str = ""

    def number(self) -> Optional[float]:
        """Best-effort numeric reading of this field, or None."""
        if not self.readable:
            return None
        if self.wide:
            integer = self.int_value
            real = self.float_value
            real_ok = real is not None and math.isfinite(real) and 1e-3 <= abs(real) <= _INT_LIMIT
            if not real_ok and integer is not None and abs(integer) < 1e12:
                return float(integer)
            if real_ok:
                return float(real)
            return float(integer) if integer is not None and abs(integer) < 1e12 else None
        integer = self.int32_value
        real = self.float32_value
        real_ok = real is not None and math.isfinite(real) and 1e-3 <= abs(real) <= _INT_LIMIT
        if real_ok and (integer is None or abs(integer) > _INT_LIMIT):
            return float(real)
        if integer is not None and abs(integer) <= _INT_LIMIT:
            return float(integer)
        return float(real) if real_ok else None

    def describe(self) -> str:
        head = f"0x{self.offset:03X} {self.name:<26}"
        if not self.readable:
            return head + "unreadable"
        if self.ptr_class:
            return head + f"<{self.ptr_class}> 0x{self.raw:X}"
        if self.text:
            return head + f'"{self.text}"'
        number = self.number()
        extra = ""
        if not self.wide and self.float32_value is not None:
            extra = f"  (f32 {self.float32_value:.6g})"
        elif self.wide and self.float_value is not None:
            extra = f"  (f64 {self.float_value:.6g})"
        return f"{head}{number if number is not None else '?':>14}{extra}"


@dataclass(frozen=True)
class ModelDump:
    """All fields of one `_damageModel` / `_criticalModel` / `_healModel`."""

    role: str
    address: int
    class_name: str
    namespace: str = ""
    fields: Tuple[ModelField, ...] = ()

    def field(self, name: str) -> Optional[ModelField]:
        low = name.lower()
        for f in self.fields:
            if f.name.lower() == low:
                return f
        return None

    def numbers(self) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for f in self.fields:
            if f.ptr_class or f.text:
                continue
            value = f.number()
            if value is not None:
                out[f.name] = value
        return out


def decode_field(ic, obj: int, f: Field, span: int) -> ModelField:
    """Read one field of `obj` by width (`span == next field offset - offset`)."""
    size = 4 if 0 < span < 8 else 8
    raw = _read(ic, obj + f.offset, size)
    if len(raw) < 4:
        return ModelField(name=f.name, offset=f.offset, size=size, wide=size >= 8, readable=False)

    int32_value = int.from_bytes(raw[:4], "little", signed=True)
    float32_value = struct.unpack("<f", raw[:4])[0]
    wide = size >= 8 and len(raw) >= 8
    raw_u64 = int.from_bytes(raw[:8], "little") if wide else int.from_bytes(raw, "little")
    int64 = int.from_bytes(raw[:8], "little", signed=True) if wide else None
    float64 = struct.unpack("<d", raw[:8])[0] if wide else None

    ptr_class = ""
    text = ""
    if wide and _plausible(raw_u64):
        klass = _class_of(ic, raw_u64)
        if klass is not None:
            ptr_class = klass.name
            if klass.name == "String":
                text = _read_string(ic, raw_u64)

    return ModelField(
        name=f.name,
        offset=f.offset,
        size=size,
        wide=wide,
        readable=True,
        raw=raw_u64,
        int_value=int64,
        float_value=float64,
        int32_value=int32_value,
        float32_value=float32_value,
        ptr_class=ptr_class,
        text=text,
    )


def dump_model(ic, addr: int, role: str = "", cache: Optional[Dict[int, Dict[str, Field]]] = None) -> Optional[ModelDump]:
    """Every field of a counter object, generically.

    `cache` is shared with the caller so the il2cpp field table of a model class
    is resolved once per tick rather than once per row.
    """
    klass = _class_of(ic, addr)
    if klass is None:
        return None
    fields = list(_class_fields(ic, klass, cache).values())
    fields.sort(key=lambda f: f.offset)
    decoded: List[ModelField] = []
    for i, f in enumerate(fields):
        if f.offset < 0x10:  # object header
            continue
        span = (fields[i + 1].offset - f.offset) if i + 1 < len(fields) else 8
        decoded.append(decode_field(ic, addr, f, span))
    return ModelDump(
        role=role,
        address=addr,
        class_name=klass.name,
        namespace=klass.namespace,
        fields=tuple(decoded),
    )


def _pick_number(dump: Optional[ModelDump], keywords: Tuple[str, ...]) -> Tuple[Optional[float], str]:
    """(value, field name) of the most plausible counter in `dump`.

    Field names inside the model objects are unknown, so a keyword hint is tried
    first ("total", "damage", ...) and the largest numeric field is the fallback.
    The field name travels with the value, so a caller can see what was used.
    """
    if dump is None:
        return None, ""
    candidates: List[Tuple[str, float]] = []
    for f in dump.fields:
        if f.ptr_class or f.text:
            continue
        value = f.number()
        if value is not None:
            candidates.append((f.name, value))
    if not candidates:
        return None, ""
    for keyword in keywords:
        for name, value in candidates:
            if keyword in name.lower():
                return value, name
    name, value = max(candidates, key=lambda item: abs(item[1]))
    return value, name


# -------------------------------------------------------------------- pawn rows
@dataclass(frozen=True)
class PawnDamage:
    """One `PawnStatistics` row, ready for a damage ranking.

    `damage` / `critical` / `heal` are best-effort picks out of the model
    objects; `sources` records which field each number came from, because the
    model field names are not verified yet.
    """

    key: int
    stats: int = 0
    damage: Optional[float] = None
    critical: Optional[float] = None
    heal: Optional[float] = None
    merge_level: int = 0
    merge_amount: int = 0
    summon_amount: int = 0
    models: Tuple[ModelDump, ...] = ()
    sources: Tuple[Tuple[str, str], ...] = ()

    def total(self) -> float:
        return float(self.damage or 0.0)

    def source(self, role: str) -> str:
        for name, field_name in self.sources:
            if name == role:
                return field_name
        return ""

    def model(self, role: str) -> Optional[ModelDump]:
        for dump in self.models:
            if dump.role == role:
                return dump
        return None

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "damage": self.damage,
            "critical": self.critical,
            "heal": self.heal,
            "merge_level": self.merge_level,
            "merge_amount": self.merge_amount,
            "summon_amount": self.summon_amount,
            "damage_source": self.source("damage"),
            "models": {m.role: {"class": m.class_name, "numbers": m.numbers()} for m in self.models},
        }

    def line(self, verbose: bool = False) -> str:
        numbers = " ".join(
            f"{role}={'-' if value is None else f'{value:.0f}':>10}"
            for role, value in (("dmg", self.damage), ("crit", self.critical), ("heal", self.heal))
        )
        text = (
            f"{self.key:>8}  {numbers}  "
            f"lvl={self.merge_level:<2} amt={self.merge_amount:<3} sum={self.summon_amount:<3}"
        )
        if verbose:
            text += "  [" + ", ".join(f"{r}:{n}" for r, n in self.sources) + "]"
        return text


def read_pawn_models(ic, obj: int, cache: Optional[Dict[int, Dict[str, Field]]] = None,
                     pawn_name: str = PAWN_NAME, stats_name: str = STATS_NAME) -> List[ModelDump]:
    """The three counter objects hanging off one `PawnStatistics`.

    A dead `PawnStatistics` (the client keeps them for a while after a match)
    can hold a pointer to a neighbouring object, so the target class is checked:
    a counter model is never another statistics object.
    """
    klass = _class_of(ic, obj)
    if klass is None:
        return []
    table = _class_fields(ic, klass, cache)
    out: List[ModelDump] = []
    for role, field_name in MODEL_ROLES:
        f = _field(table, field_name)
        if f is None:
            continue
        pointer = _u64(ic, obj + f.offset)
        if not _plausible(pointer):
            continue
        target = _class_of(ic, pointer)
        if target is None or target.name in (pawn_name, stats_name):
            continue
        dump = dump_model(ic, pointer, role, cache)
        if dump is not None:
            out.append(dump)
    return out


def read_pawn(ic, entry: DictEntry, *, fields: Optional[Dict[str, Field]] = None,
              cache: Optional[Dict[int, Dict[str, Field]]] = None,
              models: bool = True, pawn_name: str = PAWN_NAME,
              stats_name: str = STATS_NAME,
              pawn_field_level: str = PAWN_FIELD_LEVEL,
              pawn_field_amount: str = PAWN_FIELD_AMOUNT,
              pawn_field_summon: str = PAWN_FIELD_SUMMON) -> Optional[PawnDamage]:
    """Turn one dictionary entry into a row, or None when it is not a pawn row.

    Value pointers are validated by class name rather than by `_class_of` being
    non-None: a freed object leaves a stale class pointer behind often enough
    that only the name check keeps garbage out of the ranking.
    """
    value = entry.value
    klass = _class_of(ic, value)
    if klass is None or klass.name != pawn_name:
        return None
    table = fields if fields is not None else _class_fields(ic, klass, cache)

    def int_field(name: str) -> int:
        f = _field(table, name)
        return _i32(ic, value + f.offset) if f is not None else 0

    dumps: Tuple[ModelDump, ...] = (
        tuple(read_pawn_models(ic, value, cache, pawn_name=pawn_name, stats_name=stats_name))
        if models
        else ()
    )
    by_role = {dump.role: dump for dump in dumps}

    damage, damage_src = _pick_number(by_role.get("damage"), ("total", "damage", "amount", "value", "count"))
    critical, critical_src = _pick_number(by_role.get("critical"), ("total", "crit", "damage", "amount", "value", "count"))
    heal, heal_src = _pick_number(by_role.get("heal"), ("total", "heal", "amount", "value", "count"))

    return PawnDamage(
        key=entry.key,
        stats=value,
        damage=damage,
        critical=critical,
        heal=heal,
        merge_level=int_field(pawn_field_level),
        merge_amount=int_field(pawn_field_amount),
        summon_amount=int_field(pawn_field_summon),
        models=dumps,
        sources=(("damage", damage_src), ("critical", critical_src), ("heal", heal_src)),
    )


# ----------------------------------------------------------------------- reader
def damage_by_cell(rows: Sequence[PawnDamage], units, ids: Dict[int, int]) -> Dict[str, float]:
    """Cell label -> damage, the shape `GameState.pawn_damage` expects.

    `ids` maps a PawnController address to its match id (see `pawn_ids`).  Rows
    whose key has no live pawn are dropped: a merged-away pawn must not keep
    damage on a cell it no longer occupies.  A pawn with a row of 0.0 is kept as
    0.0 -- "has not dealt damage yet" and "no data" are different facts for the
    evaluator.
    """
    by_key = {row.key: row.total() for row in rows}
    out: Dict[str, float] = {}
    for unit in units:
        key = ids.get(getattr(unit, "address", 0))
        if key is None or key not in by_key:
            continue
        row = int(getattr(unit, "row", 0))
        column = int(getattr(unit, "column", 0))
        out[cell_label(row, column)] = by_key[key]
    return out


@dataclass
class Candidate:
    """One `PlayerStatisticsData` object found by the last scan."""

    addr: int
    rows: List[PawnDamage]
    total: float = 0.0

    @property
    def count(self) -> int:
        return len(self.rows)

    def keys(self, limit: int = 10) -> List[int]:
        return [row.key for row in self.rows[:limit]]

    def label(self) -> str:
        return f"0x{self.addr:X} rows={self.count} _damageTotal={self.total:.1f}"


class DamageStats:
    """Cached reader of the per-pawn statistics of the running match.

    A heap scan for `PlayerStatisticsData` costs ~2 s, a read of a known object
    costs a few pointer reads, so the instance list and the chosen object are
    cached.  The cache is revalidated by reading it: when a cached object stops
    yielding rows (the match ended, its objects were collected) the reader scans
    again.  Between matches every instance is empty by design, so failed scans
    back off from `rescan_interval` up to `max_backoff` instead of burning two
    seconds on every tick.

    `snapshot()` never raises: a dead process, a moved class or a garbage
    dictionary all produce an empty list.
    """

    def __init__(
        self,
        ic,
        *,
        cfg: Optional[dict] = None,
        instance_limit: int = MAX_INSTANCES,
        max_rows: int = MAX_ROWS,
        instance_ttl: float = 5.0,
        rescan_interval: float = 10.0,
        max_backoff: float = 60.0,
        object_ttl: float = 120.0,
    ):
        self.ic = ic
        self.instance_limit = int(instance_limit)
        self.max_rows = int(max_rows)
        self.instance_ttl = float(instance_ttl)
        self.rescan_interval = float(rescan_interval)
        self.max_backoff = float(max_backoff)
        # A cached statistics object is not trusted forever: the client keeps
        # the previous match's objects alive, so a new match could otherwise be
        # served rows from the old one.  The caller also drops the cache on a
        # match-token change; this TTL is the backstop.
        self.object_ttl = float(object_ttl)

        # Class and field names come from memory/offsets.json (`stats` block),
        # so a patch that renames them is a config edit rather than a code edit.
        # `cfg` may be the whole offsets document or just its `stats` section.
        stats_cfg: dict = {}
        if isinstance(cfg, dict):
            nested = cfg.get("stats")
            stats_cfg = nested if isinstance(nested, dict) else cfg
        self.stats_name = str(stats_cfg.get("class") or STATS_NAME)
        self.stats_namespace = str(stats_cfg.get("namespace") or STATS_NAMESPACE)
        self.pawn_name = str(stats_cfg.get("pawn_class") or PAWN_NAME)
        self.pawn_namespace = str(stats_cfg.get("pawn_namespace") or PAWN_NAMESPACE)
        self.total_field_name = str(stats_cfg.get("damage_total_field") or STATS_FIELD_TOTAL)
        self.pawn_field_name = str(stats_cfg.get("pawn_stats_field") or STATS_FIELD_PAWNS)

        self._klass: Optional[Klass] = None
        self._stats_fields: Dict[str, Field] = {}
        self._field_cache: Dict[int, Dict[str, Field]] = {}
        self._instances: List[int] = []
        self._instances_at = 0.0
        self._addr = 0
        self._addr_at = 0.0
        self._scanned_at = 0.0
        self._backoff = self.rescan_interval
        self._last_rows: List[PawnDamage] = []
        self._key: Optional[ResolvedKey] = None
        self._key_stats = 0

        # Filled by `scan()`: every statistics object and its rows, best first.
        self.candidates: List[Candidate] = []
        self.scans = 0
        self.scan_ms = 0.0
        self.error = ""

    # ------------------------------------------------------------------ setup
    def _ensure_class(self) -> Optional[Klass]:
        if self._klass is None:
            klass = self.ic.find_class(self.stats_name, self.stats_namespace) or self.ic.find_class(self.stats_name)
            if klass is not None:
                self._klass = klass
                self._stats_fields = _class_fields(self.ic, klass, self._field_cache)
        return self._klass

    def _pawn_field(self) -> Optional[Field]:
        return _field(self._stats_fields, self.pawn_field_name)

    def _total_field(self) -> Optional[Field]:
        return _field(self._stats_fields, self.total_field_name)

    def _instance_addrs(self, force: bool = False) -> List[int]:
        now = time.monotonic()
        if not force and self._instances and (now - self._instances_at) < self.instance_ttl:
            return self._instances
        klass = self._ensure_class()
        if klass is None:
            return []
        found: List[int] = []
        for addr in self.ic.instances(klass, limit=self.instance_limit):
            other = _class_of(self.ic, addr)
            if other is None or other.name != klass.name:
                continue
            found.append(addr)
        self._instances = found
        self._instances_at = now
        return found

    # ------------------------------------------------------------------- read
    def _rows(self, addr: int) -> List[PawnDamage]:
        """Rows of one statistics object; empty for a default-constructed one."""
        f = self._pawn_field()
        if f is None or not addr:
            return []
        table = _u64(self.ic, addr + f.offset)
        if _HAVE_RR_CORE and table:
            h_val = proc_handle(self.ic)
            if h_val:
                try:
                    raw_rows = rr_core.batch_read_pawn_stats_py(
                        h_val,
                        int(table),
                        int(self.max_rows),
                        self.pawn_name,
                        self.stats_name,
                        PAWN_FIELD_LEVEL,
                        PAWN_FIELD_AMOUNT,
                        PAWN_FIELD_SUMMON,
                        True,
                    )
                    rows: List[PawnDamage] = []
                    for key, stats_addr, lvl, amt, summ, raw_models in raw_rows:
                        dumps: List[ModelDump] = []
                        for role, m_addr, cname, cns, raw_fields in raw_models:
                            m_fields = tuple(
                                ModelField(
                                    name=fn,
                                    offset=foff,
                                    size=fsize,
                                    wide=fwide,
                                    readable=fread,
                                    raw=fraw,
                                    int_value=fi64,
                                    float_value=ff64,
                                    int32_value=fi32,
                                    float32_value=ff32,
                                    ptr_class=fpcls,
                                    text=ftxt,
                                )
                                for (
                                    fn,
                                    foff,
                                    fsize,
                                    fwide,
                                    fread,
                                    fraw,
                                    fi64,
                                    ff64,
                                    fi32,
                                    ff32,
                                    fpcls,
                                    ftxt,
                                ) in raw_fields
                            )
                            dumps.append(
                                ModelDump(
                                    role=role,
                                    address=int(m_addr),
                                    class_name=cname,
                                    namespace=cns,
                                    fields=m_fields,
                                )
                            )
                        dumps_t = tuple(dumps)
                        by_role = {d.role: d for d in dumps_t}
                        damage, damage_src = _pick_number(
                            by_role.get("damage"), ("total", "damage", "amount", "value", "count")
                        )
                        critical, critical_src = _pick_number(
                            by_role.get("critical"), ("total", "crit", "damage", "amount", "value", "count")
                        )
                        heal, heal_src = _pick_number(
                            by_role.get("heal"), ("total", "heal", "amount", "value", "count")
                        )
                        rows.append(
                            PawnDamage(
                                key=int(key),
                                stats=int(stats_addr),
                                damage=damage,
                                critical=critical,
                                heal=heal,
                                merge_level=int(lvl),
                                merge_amount=int(amt),
                                summon_amount=int(summ),
                                models=dumps_t,
                                sources=(
                                    ("damage", damage_src),
                                    ("critical", critical_src),
                                    ("heal", heal_src),
                                ),
                            )
                        )
                    rows.sort(key=lambda r: (-r.total(), r.key))
                    return rows
                except Exception as exc:
                    logger.debug("batch_read_pawn_stats_py failed, falling back: %s", exc)
        entries = dict_entries(self.ic, table, self.max_rows)
        rows: List[PawnDamage] = []
        for entry in entries:
            row = read_pawn(
                self.ic,
                entry,
                cache=self._field_cache,
                pawn_name=self.pawn_name,
                stats_name=self.stats_name,
            )
            if row is not None:
                rows.append(row)
        rows.sort(key=lambda r: (-r.total(), r.key))
        return rows

    def _damage_total(self, addr: int) -> float:
        f = self._total_field()
        if f is None or not addr:
            return 0.0
        value = read_double(self.ic, addr + f.offset)
        return float(value) if value is not None and math.isfinite(value) else 0.0

    # ------------------------------------------------------------------- scan
    def scan(self) -> List[PawnDamage]:
        """Force a heap sweep: every statistics object, rows read and ranked."""
        started = time.perf_counter()
        self.error = ""
        self.scans += 1
        try:
            klass = self._ensure_class()
            if klass is None:
                self.error = f"class not found: {self.stats_name}"
                self._scanned_at = time.monotonic()
                self._backoff = min(self._backoff * 2.0, self.max_backoff)
                return []
            candidates: List[Candidate] = []
            for addr in self._instance_addrs(force=True):
                rows = self._rows(addr)
                candidates.append(Candidate(addr=addr, rows=rows, total=self._damage_total(addr)))
            candidates.sort(key=lambda c: (c.count, c.total), reverse=True)
            self.candidates = candidates
            best = candidates[0] if candidates and candidates[0].count else None
            if best is not None:
                self._addr = best.addr
                self._addr_at = time.monotonic()
                self._last_rows = best.rows
                self._backoff = self.rescan_interval
                return best.rows
            self._addr = 0
            self._last_rows = []
            # Not in a match: default-constructed objects are normal, so slow
            # the sweep down instead of retrying at full rate.
            self._backoff = min(self._backoff * 2.0, self.max_backoff)
            return []
        except Exception as exc:  # process died, access lost, garbage header
            self.error = str(exc)
            logger.debug("damage stats scan failed", exc_info=True)
            self._addr = 0
            self._last_rows = []
            self._backoff = min(self._backoff * 2.0, self.max_backoff)
            return []
        finally:
            self._scanned_at = time.monotonic()
            self.scan_ms = (time.perf_counter() - started) * 1000.0

    # --------------------------------------------------------------- snapshot
    def snapshot(self, force: bool = False) -> List[PawnDamage]:
        """Ranked pawn rows, best damage first; empty when not in a match.

        Cheap path: read the cached object, a few pointer reads.  A cached
        object that stops yielding rows triggers one sweep so a new match is
        picked up; everything else is rate limited by the backoff.
        """
        if self.ic is None:
            return []
        self.error = ""
        try:
            now = time.monotonic()
            stale = False
            if self._addr and not force:
                if self.object_ttl > 0 and (now - self._addr_at) > self.object_ttl:
                    stale = True
                else:
                    rows = self._rows(self._addr)
                    if rows:
                        self._last_rows = rows
                        return rows
                    stale = True
            if stale:
                self._addr = 0
            due = (now - self._scanned_at) >= self._backoff if self._scanned_at else True
            if force or stale or due:
                return self.scan()
            return []
        except Exception as exc:
            self.error = str(exc)
            logger.debug("damage stats read failed", exc_info=True)
            return []

    # ---------------------------------------------------------------- helpers
    @property
    def rows(self) -> List[PawnDamage]:
        """Rows of the last successful read, without touching the process."""
        return self._last_rows

    @property
    def in_match(self) -> bool:
        return bool(self._last_rows)

    @property
    def addr(self) -> int:
        return self._addr

    def damage_by_key(self) -> Dict[int, float]:
        return {row.key: row.total() for row in self._last_rows}

    def damage_by_cell(self, units, ids: Dict[int, int]) -> Dict[str, float]:
        """Last snapshot mapped onto board cells (see module `damage_by_cell`)."""
        return damage_by_cell(self._last_rows, units, ids)

    def cell_damage(self, units, *, klass=None, prefer: Optional[Field] = None) -> Dict[str, float]:
        """Cell label -> damage, resolving the dictionary key by itself.

        `HZHB` is shared by several pawns, so the key field is discovered from
        the live board (see `resolve_key_field`) and cached per statistics
        object: resolution costs one small read per numeric pawn field, which is
        fine once per match but not per tick.  Returns an empty map when no field
        qualifies — unknown damage is better than damage on the wrong cell.
        """
        rows = self._last_rows
        if not rows or not units:
            return {}
        if self._key is None or self._key_stats != self._addr:
            keys = {row.key for row in rows}
            self._key = resolve_key_field(self.ic, units, keys, klass=klass, prefer=prefer)
            self._key_stats = self._addr
            if self._key is not None:
                logger.info("damage dictionary key: %s", self._key)
            else:
                logger.info("damage dictionary key not found among pawn fields")
        if self._key is None:
            return {}
        ids = pawn_ids(self.ic, units, self._key.field, width=self._key.width)
        return damage_by_cell(rows, units, ids)

    @property
    def key_field(self) -> Optional[ResolvedKey]:
        """The resolved key of the last `cell_damage()` call, for diagnostics."""
        return self._key

    def best(self) -> Optional[PawnDamage]:
        return self._last_rows[0] if self._last_rows else None

    def invalidate(self) -> None:
        """Drop every cache; the next `snapshot()` sweeps the heap."""
        self._addr = 0
        self._addr_at = 0.0
        self._last_rows = []
        self._scanned_at = 0.0
        self._instances = []
        self._instances_at = 0.0
        self._backoff = self.rescan_interval
        self._key = None
        self._key_stats = 0

    def rescan(self) -> List[PawnDamage]:
        self.invalidate()
        return self.scan()

    def status(self) -> dict:
        return {
            "addr": self._addr,
            "rows": len(self._last_rows),
            "instances": len(self._instances),
            "candidates": len(self.candidates),
            "scans": self.scans,
            "scan_ms": self.scan_ms,
            "backoff": self._backoff,
            "key": str(self._key) if self._key is not None else "",
            "error": self.error,
        }
