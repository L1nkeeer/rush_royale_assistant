"""Read-only survey of statistics-like il2cpp classes.

`memory/dps.py` already reads the two classes the game *looks* like it uses
(`PlayerStatisticsData` -> `PawnStatistics`).  That path is documented as
returning zeros during a live match, so the question "where does per-pawn
damage actually live?" needs a wider net than one class name.

This tool answers the three questions in one run:

1. which classes carry fields that look like counters
   (`damage|dps|score|dealt|kill|count|total|stat`)?
2. how many live instances of each of them exist right now?
3. what do those fields actually contain -- and which of them *change* between
   two ticks (``--watch``)?

Everything is external/read-only: `memory.winmem.Process` opens the game with
`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`.

Usage:

    python tools/rr_statprobe.py                       # class + instance survey
    python tools/rr_statprobe.py --filter damage       # only matching classes
    python tools/rr_statprobe.py --watch 1             # print fields that change
    python tools/rr_statprobe.py --class PawnStatistics --watch 1
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from memory.il2cpp import Field, Il2Cpp, Klass  # noqa: E402
from memory.winmem import MEM_MAPPED, MEM_PRIVATE, Process, ProcessError  # noqa: E402

CONFIG = ROOT / "memory" / "offsets.json"

DEFAULT_KEYWORDS = (
    "damage",
    "dps",
    "statistic",
    "stat",
    "score",
    "dealt",
    "kill",
    "battle",
    "result",
)

# Field names that are worth showing even when the class name says nothing.
FIELD_HINTS = ("damage", "dps", "score", "dealt", "kill", "count", "total", "stat", "value", "sum")

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF


# --------------------------------------------------------------------- helpers
def utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def fmt_num(value: float) -> str:
    if value != value:  # NaN
        return "NaN"
    if value == int(value) and abs(value) < 1e15:
        return f"{int(value)}"
    if abs(value) >= 1000 or (value and abs(value) < 1e-3):
        return f"{value:.6g}"
    return f"{value:.4g}"


def is_interesting_field(name: str) -> bool:
    low = name.lower()
    return any(h in low for h in FIELD_HINTS)


def pointer_like(value: int) -> bool:
    return _PTR_MIN < value < _PTR_MAX and value % 8 == 0


# Il2CppTypeEnum (metadata), read from `type_ptr + 0x0A`.  Guessing a field's
# size from the distance to the next field is wrong whenever an int32 is
# followed by 4 bytes of alignment padding: `_id` then reads as a double.
# `DamageModel._damage` is i64 and `PlayerStatisticsData._damageTotal` is i64,
# not the `double` earlier revisions assumed.
TYPE_CODES: Dict[int, Tuple[str, int]] = {
    0x01: ("void", 0), 0x02: ("bool", 1), 0x03: ("char", 2),
    0x04: ("i8", 1), 0x05: ("u8", 1), 0x06: ("i16", 2), 0x07: ("u16", 2),
    0x08: ("i32", 4), 0x09: ("u32", 4), 0x0A: ("i64", 8), 0x0B: ("u64", 8),
    0x0C: ("f32", 4), 0x0D: ("f64", 8), 0x0E: ("string", 8),
    0x0F: ("ptr", 8), 0x10: ("byref", 8), 0x11: ("struct", 8),
    0x12: ("class", 8), 0x13: ("var", 8), 0x14: ("array", 8),
    0x15: ("generic", 8), 0x18: ("iptr", 8), 0x19: ("uptr", 8),
    0x1B: ("fnptr", 8), 0x1C: ("object", 8), 0x1D: ("szarray", 8),
    0x1E: ("mvar", 8),
}
_SIGNED = frozenset({0x04, 0x06, 0x08, 0x0A})
_FLOATS = frozenset({0x0C, 0x0D})


def type_code(proc: Process, field: Field) -> int:
    if not field.type_ptr:
        return 0
    return proc.u8(field.type_ptr + 0x0A) or 0


def type_size(proc: Process, field: Field) -> int:
    """Declared byte size, or 0 when the type is unknown."""
    return TYPE_CODES.get(type_code(proc, field), ("?", 0))[1]


def type_name(proc: Process, field: Field) -> str:
    code = type_code(proc, field)
    return TYPE_CODES.get(code, (f"code{code:#04x}", 0))[0]


def decode_typed(proc: Process, addr: int, field: Field) -> Optional[str]:
    """One field as text, using its declared type instead of a guessed span."""
    code = type_code(proc, field)
    size = TYPE_CODES.get(code, ("?", 0))[1]
    if size == 0:
        return None
    raw = proc.read(addr + field.offset, size)
    if len(raw) != size:
        return None
    if code == 0x0D:
        return fmt_num(struct.unpack("<d", raw)[0])
    if code == 0x0C:
        return fmt_num(struct.unpack("<f", raw)[0])
    if code == 0x02:
        return "true" if raw[0] else "false"
    value = int.from_bytes(raw, "little", signed=code in _SIGNED)
    if size == 8 and pointer_like(value):
        return f"ptr 0x{value:X}"
    return str(value)


# ------------------------------------------------------------------ surveying
def survey_classes(ic: Il2Cpp, keywords: Sequence[str], limit: int = 400) -> List[Klass]:
    """Classes whose name contains a keyword; field-less ones are dropped."""
    return ic.find_classes(list(keywords), limit=limit)


def instance_map(ic: Il2Cpp, klasses: Sequence[Klass], per_class: int = 512) -> Dict[int, List[int]]:
    """One heap pass -> addresses whose object header is one of `klasses`.

    `Il2Cpp.instances()` walks the whole heap per class; probing 200 classes
    that way takes minutes.  Searching for every class pointer in a single
    sorted array costs one pass.

    A qword equal to a class pointer is not necessarily an object: class
    references also sit inside static tables, arrays and other objects, and
    those produced garbage readings.  A real il2cpp object has the monitor
    word (header + 8) still zero, so that is required before an address is
    reported as an instance.
    """
    targets = sorted({k.address for k in klasses})
    if not targets:
        return {}
    arr = np.array(targets, dtype=np.uint64)
    by_class: Dict[int, List[int]] = {addr: [] for addr in targets}
    proc = ic.p
    with ic._sweep_lock:  # share the reader's sweep lock with the live threads
        for base, buf in proc.iter_regions_parallel(
            workers=8, types=(MEM_PRIVATE, MEM_MAPPED), max_size=1 << 31
        ):
            usable = len(buf) // 8 * 8
            if usable < 8:
                continue
            q = np.frombuffer(buf[:usable], dtype=np.uint64)
            idx = np.searchsorted(arr, q)
            np.clip(idx, 0, len(arr) - 1, out=idx)
            hits = np.flatnonzero(arr[idx] == q)
            for i in hits:
                klass_addr = int(q[i])
                bucket = by_class[klass_addr]
                if len(bucket) >= per_class:
                    continue
                addr = base + int(i) * 8
                if int(i) + 1 >= len(q) or int(q[int(i) + 1]) != 0:
                    continue  # class reference, not an object header
                bucket.append(addr)
    return by_class


def spans(klass: Klass, fields: Sequence[Field]) -> Dict[str, int]:
    """Byte span per field: distance to the next field, clamped to sane sizes."""
    ordered = sorted(fields, key=lambda f: f.offset)
    out: Dict[str, int] = {}
    for i, field in enumerate(ordered):
        nxt = ordered[i + 1].offset if i + 1 < len(ordered) else field.offset + 8
        out[field.name] = max(1, min(16, nxt - field.offset))
    return out


def decode(proc: Process, addr: int, field: Field, span: int) -> Optional[str]:
    """One field as `int` / `float` / `ptr` / hex, or None if unreadable."""
    size = 8 if span >= 8 else (4 if span >= 4 else span)
    raw = proc.read(addr + field.offset, size)
    if len(raw) != size:
        return None
    if size == 8:
        value = int.from_bytes(raw, "little")
        if pointer_like(value):
            return f"ptr 0x{value:X}"
        as_float = int.from_bytes(raw, "little", signed=False)
        return f"{value}"
    if size == 4:
        value = int.from_bytes(raw, "little", signed=True)
        return f"{value}"
    return f"0x{int.from_bytes(raw, 'little'):X}"


def field_text(proc: Process, addr: int, field: Field, span: Dict[str, int]) -> Optional[str]:
    """Typed value, falling back to the offset span when the type is unknown."""
    typed = decode_typed(proc, addr, field)
    if typed is None:
        return decode(proc, addr, field, span.get(field.name, 8))
    return typed


def value_snapshot(proc: Process, addr: int, fields: Sequence[Field], span: Dict[str, int]) -> Dict[str, Optional[str]]:
    return {f.name: field_text(proc, addr, f, span) for f in fields}


def heap_regions(proc: Process, refs: Sequence[int]) -> List[Tuple[int, int]]:
    """Committed regions that contain at least one verified live object.

    Class names and field tables also live in private memory, so "header points
    at the class and monitor is 0" still admits metadata table entries that look
    like objects.  Regions shared with a verified pawn are the managed heap; the
    metadata cluster is not among them (measured: 15 pawns -> 10 regions, all
    false positives outside).
    """
    wanted = [r for r in refs if r]
    if not wanted:
        return []
    out: List[Tuple[int, int]] = []
    for region in proc.regions():
        base, size = region.base, region.size
        if any(base <= ref < base + size for ref in wanted):
            out.append((base, size))
    return out


def in_regions(addr: int, regions: Optional[Sequence[Tuple[int, int]]]) -> bool:
    if not regions:
        return True
    return any(base <= addr < base + size for base, size in regions)


def objects_with_class(ic: Il2Cpp, klass: Klass, cap: int = 256,
                       regions: Optional[Sequence[Tuple[int, int]]] = None) -> List[int]:
    """Addresses whose object header is exactly `klass` (runtime copy)."""
    arr = np.array([klass.address], dtype=np.uint64)
    out: List[int] = []
    with ic._sweep_lock:
        for base, buf in ic.p.iter_regions_parallel(
            workers=8, types=(MEM_PRIVATE, MEM_MAPPED), max_size=1 << 31
        ):
            usable = len(buf) // 8 * 8
            if usable < 8:
                continue
            q = np.frombuffer(buf[:usable], dtype=np.uint64)
            for i in np.nonzero(q == arr[0])[0]:
                if int(i) + 1 >= len(q) or int(q[int(i) + 1]) != 0:
                    continue
                addr = base + int(i) * 8
                if addr < 0x100000000 or not in_regions(addr, regions):
                    continue
                out.append(addr)
                if len(out) >= cap:
                    return out
    return out


def owners_of(ic: Il2Cpp, targets: Sequence[int], limit: int = 40) -> List[Tuple[int, Klass, int, str]]:
    """Which object holds a reference to each of `targets`?

    Answers "who owns this list/array/model" without knowing the owner's name:
    find a pointer to the target, then walk plausible field offsets back to an
    object header and keep the offset that is a declared field of that class.
    """
    if not targets:
        return []
    proc = ic.p
    arr = np.array(sorted(set(targets)), dtype=np.uint64)
    hits = ic._pointer_hits(arr)
    out: List[Tuple[int, Klass, int, str]] = []
    seen = set()
    for loc, _value in hits:
        for offset in range(0x10, 0x400, 8):
            owner = loc - offset
            if owner <= 0x100000000:
                continue
            klass = ic.class_of(owner)
            if klass is None:
                continue
            field = next((f for f in ic.fields(klass) if f.offset == offset), None)
            if field is None:
                continue
            key = (owner, offset)
            if key in seen:
                break
            seen.add(key)
            out.append((owner, klass, offset, field.name))
            break
        if len(out) >= limit:
            break
    return out


def fields_of_type(ic: Il2Cpp, klass: Klass, limit: int = 400) -> List[Tuple[Klass, Field, int]]:
    """Every field whose declared type is `klass` (or an array of it).

    Three hops, because a field never stores the class pointer it was declared
    with:

        class + 0x20      -> byval_arg, an inline Il2CppType
        Il2CppType + 0x00 -> the canonical class pointer (``data.klass``)
        Il2CppType + 0x0A -> type code: 0x12 class, 0x11 struct, 0x14/0x1C array

    The class object this reader finds by name is a *runtime copy* in writable
    memory; field tables point at the canonical metadata class instead, which is
    why matching the copy's address found nothing.  Type structs live in
    read-only metadata, so both sweeps must include read-only regions.
    """
    proc = ic.p
    canonical = proc.u64(klass.address + 0x20) or klass.address
    codes = {0x11, 0x12, 0x14, 0x1C}
    type_addrs: List[int] = []
    for loc, _value in ic._pointer_hits(np.array([canonical], dtype=np.uint64), writable=False):
        code = proc.u8(loc + 0x0A)
        if code in codes:
            type_addrs.append(loc)
    if not type_addrs:
        return []
    targets = np.array(sorted(set(type_addrs)), dtype=np.uint64)
    out: List[Tuple[Klass, Field, int]] = []
    seen = set()
    for loc, value in ic._pointer_hits(targets, writable=False):
        type_addr = int(value)
        code = proc.u8(type_addr + 0x0A) or 0
        name_ptr = proc.u64(loc - 8)
        parent = proc.u64(loc + 8)
        offset = proc.i32(loc + 0x10)
        if not name_ptr or not parent or not ic.looks_like_class(parent):
            continue
        name = proc.cstr(name_ptr, 64)
        if not name or len(name) > 64 or offset is None or offset < 0 or offset > 0x4000:
            continue
        owner = ic._read_klass(parent)
        if owner is None:
            continue
        key = (owner.address, name)
        if key in seen:
            continue
        seen.add(key)
        out.append((owner, Field(name, offset, type_addr), code))
        if len(out) >= limit:
            break
    return out


def classes_by_field(ic: Il2Cpp, needles: Sequence[str], limit: int = 400) -> List[Tuple[Klass, List[Tuple[str, int]]]]:
    """Every class that declares a field whose name contains one of `needles`.

    Class-name search misses the interesting thing: the *field* is named
    `_damage`, the class can be called `QWZ`.  An il2cpp field entry is
    `{name_ptr, type, parent_class, offset}`, so every qword pointing at a
    matching name string is a field entry; its parent is the class that owns it.
    """
    words = [w.lower() for w in needles]
    strings = {
        addr: text
        for addr, text in ic._scan_name_strings(list(needles)).items()
        if any(w in text.lower() for w in words)
    }
    if not strings:
        return []
    targets = np.array(sorted(strings), dtype=np.uint64)
    found: Dict[int, Tuple[Klass, Dict[str, int]]] = {}
    proc = ic.p
    for loc, name_ptr in ic._pointer_hits(targets):
        name = strings.get(name_ptr)
        if not name:
            continue
        parent = proc.u64(loc + 0x10)
        if not parent or not ic.looks_like_class(parent):
            continue
        klass = ic._read_klass(parent)
        if klass is None:
            continue
        offset = proc.i32(loc + 0x18)
        if offset is None or offset < 0 or offset > 0x4000:
            continue
        entry = found.setdefault(klass.address, (klass, {}))
        entry[1][name] = offset
        if len(found) >= limit:
            break
    out = [(klass, sorted(fields.items(), key=lambda item: item[1])) for klass, fields in found.values()]
    out.sort(key=lambda item: (item[0].namespace.lower(), item[0].name.lower()))
    return out


# ------------------------------------------------------------------- printing
def print_class(klass: Klass, fields: Sequence[Field], instances: int, inst_addrs: Sequence[int],
                proc: Process, limit: int, ic: Optional[Il2Cpp] = None,
                only_fields: Optional[Sequence[str]] = None) -> None:
    ns = f"{klass.namespace}." if klass.namespace else ""
    print(f"<{ns}{klass.name}> 0x{klass.address:X} fields={len(fields)} instances={instances}")
    if ic is not None:
        parent = ic.parent_of(klass)
        names = []
        seen = {klass.address}
        while parent is not None and parent.address not in seen and len(names) < 8:
            seen.add(parent.address)
            names.append(f"{parent.namespace + '.' if parent.namespace else ''}{parent.name}")
            parent = ic.parent_of(parent)
        if names:
            print(f"   base: {' <- '.join(names)}")
    span = spans(klass, fields)
    for field in sorted(fields, key=lambda f: f.offset):
        if only_fields is not None and field.name not in only_fields:
            continue
        mark = "*" if is_interesting_field(field.name) else " "
        kind = type_name(proc, field)
        if type_size(proc, field) == 0:
            kind = f"span={span[field.name]}"
        print(f"   {mark} 0x{field.offset:03X} {field.name:<32} {kind}")
    for addr in list(inst_addrs)[:limit]:
        values = value_snapshot(proc, addr, fields, span)
        if only_fields is not None:
            values = {name: value for name, value in values.items() if name in only_fields}
        shown = ", ".join(
            f"{name}={value}" for name, value in values.items()
            if value is not None and value not in ("0", "0.0")
        )
        print(f"   @0x{addr:X}: {shown or '(all zero)'}")
    print(flush=True)


# ----------------------------------------------------------------------- main
def main(argv=None) -> int:
    utf8_stdout()
    try:
        names = json.loads(CONFIG.read_text(encoding="utf-8")).get(
            "process_names", ["WinRR.exe", "winrr"]
        )
    except Exception:
        names = ["WinRR.exe", "winrr"]

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--keywords", nargs="*", default=list(DEFAULT_KEYWORDS),
                        help="class-name substrings to collect")
    parser.add_argument("--filter", default="",
                        help="only classes whose name contains this substring")
    parser.add_argument("--prefix", default="",
                        help="only classes whose namespace starts with this")
    parser.add_argument("--class", dest="only_class", nargs="*", default=[],
                        help="debug: dump exactly these class names (one heap pass)")
    parser.add_argument("--fields", nargs="*", default=[],
                        help="find every class that declares a field matching these substrings "
                             "(e.g. --fields _damage Damage Dps)")
    parser.add_argument("--type", dest="type_of", default="",
                        help="find every field whose declared type is this class "
                             "(e.g. --type DamageLog)")
    parser.add_argument("--owners", default="",
                        help="find live instances of this class and the objects that reference them")
    parser.add_argument("--limit", type=int, default=300, help="classes to show")
    parser.add_argument("--instances", type=int, default=3, help="instances printed per class")
    parser.add_argument("--watch", type=float, default=0.0,
                        help="re-read every N seconds and print only changed fields")
    parser.add_argument("--process", nargs="*", default=names)
    args = parser.parse_args(argv)

    try:
        proc = Process.by_name(args.process)
    except ProcessError as exc:
        print(f"[-] {exc}")
        return 1

    ic = Il2Cpp(proc)
    started = time.perf_counter()
    focus: Dict[int, List[str]] = {}
    if args.owners:
        klass = ic.find_class(args.owners)
        if klass is None:
            print(f"[-] class not found: {args.owners}")
            return 1
        instances = objects_with_class(ic, klass, cap=256)
        print(f"[+] {len(instances)} live {args.owners} instance(s)", flush=True)
        for addr in instances[: args.instances or 8]:
            print(f"   @0x{addr:X}", flush=True)
        owners = owners_of(ic, instances)
        print(f"[+] {len(owners)} owner field(s)", flush=True)
        for owner, oklass, offset, field in owners:
            ns = f"{oklass.namespace}." if oklass.namespace else ""
            print(f"   {ns}{oklass.name}.{field} @0x{offset:03X} -> owner 0x{owner:X}", flush=True)
        return 0
    if args.type_of:
        klass = ic.find_class(args.type_of)
        if klass is None:
            print(f"[-] class not found: {args.type_of}")
            return 1
        hits = fields_of_type(ic, klass)
        print(f"[+] {len(hits)} field(s) typed {args.type_of}", flush=True)
        for owner, field, code in hits:
            ns = f"{owner.namespace}." if owner.namespace else ""
            kind = {0x11: "struct", 0x12: "class", 0x14: "array", 0x1C: "array"}.get(code, f"type{code:#04x}")
            print(f"   {ns}{owner.name}.{field.name} @0x{field.offset:03X}  {kind}", flush=True)
        return 0
    if args.fields:
        pairs = classes_by_field(ic, args.fields)
        klasses = [klass for klass, _fields in pairs]
        focus = {klass.address: [name for name, _off in fields] for klass, fields in pairs}
        print(f"[+] {len(klasses)} class(es) declaring a matching field", flush=True)
        for klass, matches in pairs:
            ns = f"{klass.namespace}." if klass.namespace else ""
            text = ", ".join(f"{name}@0x{off:03X}" for name, off in matches)
            print(f"   {ns}{klass.name}: {text}", flush=True)
    elif args.only_class:
        resolved = ic.find_exact_many([(name, None) for name in args.only_class])
        klasses = [k for k in resolved.values() if k is not None]
        missing = [name for (name, _ns), k in resolved.items() if k is None]
        if missing:
            print(f"[-] not found: {', '.join(missing)}", flush=True)
    else:
        klasses = survey_classes(ic, args.keywords)
        if args.filter:
            needle = args.filter.lower()
            klasses = [k for k in klasses if needle in k.name.lower()]
        if args.prefix:
            prefix = args.prefix.lower()
            klasses = [k for k in klasses if k.namespace.lower().startswith(prefix)]
    print(f"[+] {len(klasses)} class(es) in {time.perf_counter() - started:.1f}s", flush=True)

    if not klasses:
        print("[-] nothing matched; widen --keywords")
        return 1

    addrs = instance_map(ic, klasses)
    rows: List[Tuple[Klass, List[Field], int, List[int]]] = []
    for klass in klasses:
        fields = ic.fields(klass)
        if not fields:
            continue
        inst = addrs.get(klass.address) or []
        rows.append((klass, fields, len(inst), inst))

    rows.sort(key=lambda row: (-row[2], row[0].name.lower()))
    for klass, fields, count, inst in rows:
        print_class(klass, fields, count, inst, proc, args.instances, ic,
                    only_fields=focus.get(klass.address))

    if not args.watch or not rows:
        return 0

    # Watch mode: keep the same instance addresses, diff every field.
    def watched(klass: Klass, fields: Sequence[Field]) -> List[Field]:
        names = focus.get(klass.address)
        return [f for f in fields if names is None or f.name in names]

    print(f"[*] watching {sum(len(r[3]) for r in rows)} instance(s); Ctrl+C to stop", flush=True)
    previous: Dict[Tuple[int, str], Optional[str]] = {}
    for _klass, fields, _count, inst in rows:
        span = spans(_klass, fields)
        for addr in inst:
            for field in watched(_klass, fields):
                previous[(addr, field.name)] = field_text(proc, addr, field, span)
    try:
        while True:
            time.sleep(max(0.2, args.watch))
            changed = 0
            for klass, fields, _count, inst in rows:
                span = spans(klass, fields)
                for addr in inst:
                    for field in watched(klass, fields):
                        value = field_text(proc, addr, field, span)
                        key = (addr, field.name)
                        before = previous.get(key)
                        if value != before:
                            print(f"[{time.strftime('%H%M%S')}] 0x{addr:X} "
                                  f"{klass.name}.{field.name}: {before} -> {value}", flush=True)
                            previous[key] = value
                            changed += 1
            if not changed:
                print(f"[{time.strftime('%H%M%S')}] (no field changed)", flush=True)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
