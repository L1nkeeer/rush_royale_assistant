"""One live run that answers the per-pawn damage question.

Run this **inside a match** (the board must be live).  It collects, in one pass:

1. the board: every pawn with its prefab name, rank and `PawnController.HZHB`;
2. every statistics object (`PawnStatisticsData`, `PawnStatistics`,
   `DamageModel`, `PlayerStatisticsData`) with its numbers;
3. who references the damage event objects (`DamageLog`, `GivenDamageData`) --
   a live `List<>`/ring buffer shows up here as `Owner._field`;
4. `--watch N`: re-reads those numbers every N seconds and prints only changes,
   which is how a real counter is told from a dead object.

Verdict rules, printed at the end:

- numbers change while pawns attack  -> a live damage source exists;
- everything stays 0 / every event instance is a pooled shell -> no live
  per-pawn damage in this build, and the assistant must not invent one.

Read-only: the game handle is opened with `PROCESS_VM_READ`.
"""

from __future__ import annotations

import argparse
import struct
import time
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.board_reader import BoardMemory  # noqa: E402
from memory.dps import cell_label  # noqa: E402
from memory.il2cpp import Field, Il2Cpp, Klass  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402
from tools.rr_statprobe import (  # noqa: E402
    heap_regions,
    objects_with_class,
    owners_of,
    type_code,
    type_size,
)

CONFIG = ROOT / "memory" / "offsets.json"

STATS_CLASSES = ("PawnStatistics", "PawnStatisticsData", "PlayerStatisticsData", "DamageModel")
EVENT_CLASSES = ("DamageLog", "GivenDamageData")


def utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def number_fields(ic: Il2Cpp, klass: Klass) -> List[Tuple[Field, int]]:
    """(field, byte size) for fields that are numbers by declared type.

    The size comes from the Il2CppType code, not from the gap to the next
    field: `PawnStatistics._mergeLevel` is int32 followed by int32, and
    `DamageModel._damage` is int64 even though the results screen shows it as
    a damage total.
    """
    out: List[Tuple[Field, int]] = []
    for field in sorted(ic.fields(klass), key=lambda f: f.offset):
        code = type_code(ic.p, field)
        if code in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            out.append((field, type_size(ic.p, field)))
    return out


def read_number(ic: Il2Cpp, addr: int, field: Field, size: int) -> Optional[float]:
    raw = ic.p.read(addr + field.offset, size)
    if len(raw) != size:
        return None
    code = type_code(ic.p, field)
    if code == 0x0D:
        return struct.unpack("<d", raw)[0]
    if code == 0x0C:
        return struct.unpack("<f", raw)[0]
    return float(int.from_bytes(raw, "little", signed=code in (0x08, 0x0A)))


def numeric_fields(ic: Il2Cpp, klass: Klass, addr: int) -> List[Tuple[str, Optional[float]]]:
    out: List[Tuple[str, Optional[float]]] = []
    for field, size in number_fields(ic, klass):
        value = read_number(ic, addr, field, size)
        if value is None:
            continue
        if value != value or abs(value) == float("inf"):  # NaN/inf: garbage, not a counter
            continue
        out.append((field.name, value))
    return out


def fmt(value: Optional[float]) -> str:
    if value is None:
        return "-"
    return f"{value:.6g}"


def snapshot(ic: Il2Cpp, klasses: Sequence[Klass], cap: int,
             regions: Optional[Sequence[Tuple[int, int]]] = None) -> Dict[Tuple[int, str], Optional[float]]:
    out: Dict[Tuple[int, str], Optional[float]] = {}
    for klass in klasses:
        for addr in objects_with_class(ic, klass, cap=cap, regions=regions):
            for name, value in numeric_fields(ic, klass, addr):
                out[(addr, name)] = value
    return out


def main(argv=None) -> int:
    utf8_stdout()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--watch", type=float, default=0.0,
                        help="seconds between change-only snapshots (0 = one shot)")
    parser.add_argument("--seconds", type=float, default=30.0,
                        help="how long --watch runs")
    parser.add_argument("--instances", type=int, default=32, help="instances sampled per class")
    parser.add_argument("--allow-empty", action="store_true",
                        help="continue without a live board (post-match inspection; "
                             "instances are then unfiltered, so metadata false "
                             "positives can appear)")
    parser.add_argument("--process", nargs="*", default=["WinRR.exe", "winrr"])
    args = parser.parse_args(argv)

    try:
        proc = Process.by_name(args.process)
    except ProcessError as exc:
        print(f"[-] {exc}")
        return 1

    ic = Il2Cpp(proc)
    board = BoardMemory(CONFIG, proc=proc)
    board.connect()
    units = board.read_units()
    print(f"[board] {len(units)} pawn(s)", flush=True)
    for unit in sorted(units, key=lambda u: (u.row, u.column)):
        print(f"   {cell_label(unit.row, unit.column):<4} {unit.type_id:<12} "
              f"rank={unit.rank} pawn=0x{unit.address:X}", flush=True)
    if not units and not args.allow_empty:
        print("[-] no live board: start a match, then re-run "
              "(or --allow-empty to inspect what survives the match)", flush=True)
        return 1

    names = list(STATS_CLASSES) + list(EVENT_CLASSES)
    resolved = ic.find_exact_many([(name, None) for name in names])
    klasses = {name: klass for (name, _ns), klass in resolved.items() if klass is not None}

    # Only objects in the same regions as the live board count: metadata tables
    # otherwise answer the "header points at the class" test and look like rows.
    regions = heap_regions(proc, [unit.address for unit in units])
    if regions:
        print(f"[heap] {len(regions)} region(s) shared with the board", flush=True)
    else:
        print("[heap] no board anchor: instances are unfiltered", flush=True)

    print("\n[stats] instances and numbers", flush=True)
    for name in STATS_CLASSES:
        klass = klasses.get(name)
        if klass is None:
            print(f"   {name}: NOT FOUND", flush=True)
            continue
        instances = objects_with_class(ic, klass, cap=args.instances, regions=regions)
        print(f"   <{klass.namespace}.{name}> instances={len(instances)}", flush=True)
        for addr in instances:
            values = " ".join(f"{field}={fmt(value)}" for field, value in numeric_fields(ic, klass, addr))
            print(f"      @0x{addr:X} {values or '(no numbers)'}", flush=True)

    print("\n[events] owners of the damage event objects", flush=True)
    referenced: List[int] = []
    for name in EVENT_CLASSES:
        klass = klasses.get(name)
        if klass is None:
            print(f"   {name}: NOT FOUND", flush=True)
            continue
        instances = objects_with_class(ic, klass, cap=64, regions=regions)
        referenced.extend(instances)
        print(f"   {name}: {len(instances)} instance(s)", flush=True)
        for owner, oklass, offset, field in owners_of(ic, instances):
            ns = f"{oklass.namespace}." if oklass.namespace else ""
            print(f"      owner {ns}{oklass.name}.{field} @0x{offset:03X} 0x{owner:X}", flush=True)

    if not args.watch:
        print("\n[?] one snapshot taken; use --watch 1 during combat to see changes", flush=True)
        return 0

    watched = [k for k in klasses.values() if k.name in STATS_CLASSES]
    before = snapshot(ic, watched, args.instances, regions)
    print(f"\n[watch] {args.seconds:.0f}s, {len(before)} numbers; changes only", flush=True)
    deadline = time.monotonic() + max(1.0, args.seconds)
    changes = 0
    try:
        while time.monotonic() < deadline:
            time.sleep(max(0.2, args.watch))
            after = snapshot(ic, watched, args.instances, regions)
            for key, value in after.items():
                if before.get(key) != value:
                    changes += 1
                    print(f"[{time.strftime('%H%M%S')}] 0x{key[0]:X}.{key[1]}: "
                          f"{fmt(before.get(key))} -> {fmt(value)}", flush=True)
            before = after
    except KeyboardInterrupt:
        pass
    print(f"\n[verdict] {changes} number change(s)", flush=True)
    if changes:
        print("[+] a live counter moved: it can be mapped onto the board", flush=True)
    else:
        print("[!] no statistics number changed while pawns were attacking -- this build does "
              "not keep a live per-pawn damage total; do not synthesize one", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
