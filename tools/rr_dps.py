"""Per-pawn damage: which pawn actually does the work.

`DamageLog` is a rolling event log (Tick / OwnerId / OwnerType / Damage) and is
too chatty to scan.  `PlayerStatisticsData._pawnStatistics` is the aggregated
view instead, read by `memory/dps.py`:

    PlayerStatisticsData
      _damageTotal   double
      _pawnStatistics Dictionary<key, PawnStatistics>
    PawnStatistics
      _damageModel / _criticalModel / _healModel   counter objects
      _mergeLevel / _mergeAmount / _summonAmount

Modes:

    python tools/rr_dps.py                 one snapshot of the best instance
    python tools/rr_dps.py --watch 1       keep reading (cached instance)
    python tools/rr_dps.py --keys          every statistics object + row count
    python tools/rr_dps.py --models        full field tables of the counter objects
    python tools/rr_dps.py --map           dictionary keys vs the live board (HZHB)

`--map` is the verification command: it cross-references the damage rows against
the pawns the board reader sees, tries **every** integer field of
`PawnController` (not just the documented `HZHB`, which turned out to be shared
by every pawn on a newly built board) and also compares `_mergeLevel` with the
cell's rank.  Run it **during a match** -- the key hypothesis cannot be tested
outside one, because every statistics object is then default-constructed
(0 rows).

Everything is read-only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.dps import (  # noqa: E402
    PAWN_NAME,
    PAWN_NAMESPACE,
    STATS_NAME,
    DamageStats,
    ModelDump,
    PawnDamage,
    cell_label,
    pawn_ids,
    read_pawn_models,
)
from memory.il2cpp import Il2Cpp, Klass  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402

CONFIG = ROOT / "memory" / "offsets.json"


# ------------------------------------------------------------------- plumbing
def utf8_stdout() -> None:
    """The console may be cp1251; unit names and Cyrillic nicks must not crash."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def open_game(names: Optional[List[str]]) -> Process:
    try:
        return Process.by_name(names or ["WinRR.exe", "winrr"])
    except ProcessError as exc:
        raise SystemExit(f"[-] {exc}")


def fmt_num(value: Optional[float]) -> str:
    if value is None:
        return "-"
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    return f"{value:.4g}"


# -------------------------------------------------------------------- snapshot
def print_header(reader: DamageStats, rows: List[PawnDamage], read_ms: float) -> None:
    addr = f"0x{reader.addr:X}" if reader.addr else "-"
    print(
        f"[{time.strftime('%H%M%S')}] stats@{addr} rows={len(rows)} "
        f"scan={reader.scan_ms:.0f}ms call={read_ms:.1f}ms",
        flush=True,
    )


def print_rows(rows: List[PawnDamage], verbose: bool = False) -> None:
    print(f"  {'key':>8}  {'damage':>12}  {'crit':>10}  {'heal':>10}  level", flush=True)
    for row in rows:
        print("  " + row.line(verbose), flush=True)


EMPTY_HINT = (
    "[!] no live pawn statistics: outside a match every PlayerStatisticsData is\n"
    "    default-constructed (_damageTotal=0.0, _pawnStatistics has 0 rows).\n"
    "    Start a match and run this again."
)


def cmd_snapshot(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    reader = DamageStats(ic)
    first = True
    while True:
        started = time.perf_counter()
        rows = reader.snapshot(force=first)
        read_ms = (time.perf_counter() - started) * 1000.0
        first = False
        print_header(reader, rows, read_ms)
        if rows:
            print_rows(rows, verbose=args.verbose)
            if args.verbose:
                best = reader.best()
                if best is not None:
                    print(f"  [pick] key={best.key} damage={fmt_num(best.damage)} "
                          f"field={best.source('damage') or '?'}", flush=True)
        else:
            print(EMPTY_HINT, flush=True)
            if reader.error:
                print(f"[!] {reader.error}", flush=True)
        print(flush=True)
        if args.watch <= 0:
            return 0
        time.sleep(max(0.1, args.watch))


# ------------------------------------------------------------------------ keys
def keys_text(ic: Il2Cpp, keys: List[int], limit: int = 8) -> str:
    """Dictionary keys as text; a key that points at a String is decoded.

    The key type is not documented: an `int` key reads as a small number, a
    `long` as a wider one, but a boxed/string key leaves a pointer in the same
    slot.  Resolving that pointer is what tells them apart.
    """
    parts: List[str] = []
    for key in keys[:limit]:
        text = str(key)
        if 0x10000 < key < 0x7FFFFFFFFFFF and key > 0x7FFFFFFF:
            klass = ic.class_of(key)
            if klass is not None:
                if klass.name == "String":
                    text = repr(ic.read_string(key, 40))
                else:
                    text = f"<{klass.name}>"
        parts.append(text)
    if len(keys) > limit:
        parts.append("...")
    return ", ".join(parts)


def cmd_keys(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    reader = DamageStats(ic)
    reader.scan()
    if reader.error:
        print(f"[-] {reader.error}", flush=True)
    print(f"[+] {len(reader.candidates)} {STATS_NAME} objects "
          f"(scan {reader.scan_ms:.0f} ms)", flush=True)
    if not reader.candidates:
        print(EMPTY_HINT, flush=True)
        return 0
    total = 0
    for cand in reader.candidates[: args.limit]:
        mark = "*" if cand.addr == reader.addr else " "
        total += cand.count
        print(f" {mark} {cand.label():<62} keys=[{keys_text(ic, cand.keys())}]", flush=True)
    print(f"[+] {total} rows in the shown objects; '*' is the instance snapshot() would use",
          flush=True)
    return 0


# ---------------------------------------------------------------------- models
def print_model(dump: ModelDump) -> None:
    role = f" role={dump.role}" if dump.role else ""
    namespace = f"{dump.namespace}." if dump.namespace else ""
    print(f"<{namespace}{dump.class_name}>{role} 0x{dump.address:X} fields={len(dump.fields)}",
          flush=True)
    for field in dump.fields:
        print(f"    {field.describe()}", flush=True)
    numbers = dump.numbers()
    if numbers:
        print("    numbers: " + ", ".join(f"{n}={fmt_num(v)}" for n, v in numbers.items()),
              flush=True)
    print(flush=True)


def print_class_table(ic: Il2Cpp, klass: Klass) -> None:
    fields = sorted(ic.fields(klass), key=lambda f: f.offset)
    print(f"<{klass.name}> fields={len(fields)}", flush=True)
    for i, field in enumerate(fields):
        span = (fields[i + 1].offset - field.offset) if i + 1 < len(fields) else 8
        print(f"    0x{field.offset:03X} {field.name:<28} span={span}", flush=True)
    print(flush=True)


def collect_models(ic: Il2Cpp, reader: DamageStats) -> Dict[str, ModelDump]:
    """Model dumps from live rows, else from any PawnStatistics on the heap."""
    found: Dict[str, ModelDump] = {}

    def absorb(dumps) -> None:
        for dump in dumps:
            found.setdefault(dump.class_name, dump)

    for cand in reader.candidates:
        for row in cand.rows:
            absorb(row.models)
    if found:
        return found
    pawn_klass = ic.find_class(PAWN_NAME, PAWN_NAMESPACE) or ic.find_class(PAWN_NAME)
    if pawn_klass is not None:
        for addr in ic.instances(pawn_klass, limit=64):
            other = ic.class_of(addr)
            if other is None or other.name != pawn_klass.name:
                continue
            absorb(read_pawn_models(ic, addr))
    return found


def cmd_models(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    reader = DamageStats(ic)
    reader.snapshot(force=True)
    if reader.error:
        print(f"[-] {reader.error}", flush=True)

    dumps = collect_models(ic, reader)
    if dumps:
        print(f"[+] {len(dumps)} counter class(es) reachable, values from the heap\n", flush=True)
        for dump in dumps.values():
            print_model(dump)

    # Model pointers are null outside a match, so the class tables are also
    # resolved by name: that is the only way to see the field names while the
    # game sits in the menu.
    known = {dump.class_name for dump in dumps.values()}
    classes = [
        klass for klass in ic.find_classes(["damagemodel", "criticalmodel", "healmodel"], limit=40)
        if klass.name not in known
    ][:12]
    for klass in classes:
        print(f"[+] {klass} -- no live instance reachable, field table only", flush=True)
        print_class_table(ic, klass)

    if dumps or classes:
        if not dumps:
            print("[*] every model pointer is null (normal outside a match); start a match\n"
                  "    and re-run to see the numbers next to these fields.", flush=True)
        return 0
    print("[-] no counter class found by instance or by name", flush=True)
    return 1


# ------------------------------------------------------------------------- map
def unit_id_field(ic: Il2Cpp, bm):
    """`PawnController.HZHB`, resolved through offsets.json (name, not offset)."""
    cfg = bm.cfg
    field_name = cfg.get("unit_id_field") or "HZHB"
    klass = ic.find_class(cfg.get("unit_class"), cfg.get("unit_namespace"))
    if klass is None:
        return None, None
    return klass, ic.field(klass, field_name)


def probe_key_sources(ic: Il2Cpp, klass, units, keys) -> List[Tuple[str, int, int]]:
    """(field name, offset, matched pawns) for every PawnController int field.

    The dictionary key type is not documented and `HZHB` turns out to be shared
    by every pawn on a freshly built board, so the probe does not trust one
    field: every 4-byte field of the pawn class is read and counted against the
    live keys.  A field with a full score is the real key; no hit at all means
    the key is not a pawn field (a config id or a string, most likely).
    """
    if not units or not keys:
        return []
    found: List[Tuple[str, int, int]] = []
    for field in ic.fields(klass):
        if field.offset < 0x10:  # object header
            continue
        matched = 0
        for unit in units:
            if not unit.address:
                continue
            value = ic.read_field_int(unit.address, field)
            if value is not None and value in keys:
                matched += 1
        if matched:
            found.append((field.name, field.offset, matched))
    found.sort(key=lambda item: (-item[2], item[1]))
    return found


def cmd_map(args) -> int:
    from memory.board_reader import BoardMemory

    proc = open_game(args.process)
    bm = BoardMemory(Path(args.config) if args.config else CONFIG, proc=proc)
    bm.connect()
    ic = bm.ic
    units = bm.read_units()
    reader = DamageStats(ic)
    rows = reader.snapshot(force=True)
    by_key = {row.key: row for row in rows}
    klass, hzhb = unit_id_field(ic, bm)

    # `HZHB` is the documented guess, but on a freshly built board every pawn
    # carries the same value in it, so it is not trusted blindly: every integer
    # field of PawnController is scored against the live dictionary keys and the
    # best one is used for the cell table.
    key_field = hzhb
    matched_hzhb = 0
    sources: List[Tuple[str, int, int]] = []
    if klass is not None and rows and units:
        sources = probe_key_sources(ic, klass, units, set(by_key))
        if sources:
            matched_hzhb = next(
                (count for name, _off, count in sources if hzhb is not None and name == hzhb.name),
                0,
            )
            best_name, _best_off, best_count = sources[0]
            if hzhb is not None and best_name != hzhb.name and best_count > matched_hzhb:
                key_field = ic.field(klass, best_name)
    pid_of_pawn = pawn_ids(ic, units, key_field) if key_field is not None else {}

    print(f"[board] {len(units)} pawn(s) on the board, {len(rows)} damage row(s), "
          f"stats@{'0x%X' % reader.addr if reader.addr else '-'}", flush=True)
    if sources:
        print("\n[probe] PawnController field -> dictionary key matches:", flush=True)
        for name, offset, count in sources[:6]:
            mark = "*" if key_field is not None and name == key_field.name else " "
            print(f"   {mark} {name:<26} 0x{offset:03X}  {count}/{len(units)} pawns", flush=True)
        if hzhb is not None and key_field is not None and key_field.name != hzhb.name:
            print(f"[probe] HZHB @0x{hzhb.offset:X} matched {matched_hzhb}/{len(units)}; "
                  f"using {key_field.name} @0x{key_field.offset:X} instead", flush=True)
    print(flush=True)
    # Without any statistics row there is no dictionary key to show, only the
    # raw PawnController value the column is read from -- say so instead of
    # labelling a candidate id as "key".
    print(f"  {'cell':<5} {'unit':<16} {'rank':>4} {'key' if rows else 'raw':>8} {'lvl':>4} "
          f"{'damage':>12} {'crit':>10} {'heal':>10}", flush=True)
    if not rows:
        print(f"  ('raw' is PawnController.{key_field.name if key_field else '?'} only; "
              f"there are no statistics keys to compare it with)", flush=True)

    matched = 0
    level_eq = 0
    level_off = 0
    seen = set()
    for unit in sorted(units, key=lambda u: (u.row, u.column)):
        pid = pid_of_pawn.get(unit.address)
        row = by_key.get(pid) if pid is not None else None
        if row is not None:
            matched += 1
            seen.add(row.key)
            level_eq += int(row.merge_level == unit.rank)
            level_off += int(row.merge_level + 1 == unit.rank)
        label = cell_label(unit.row, unit.column)
        print(
            f"  {label:<5} {str(unit.type_id)[:16]:<16} {unit.rank:>4} "
            f"{'-' if pid is None else pid:>8} "
            f"{'-' if row is None else row.merge_level:>4} "
            f"{fmt_num(row.damage) if row else '-':>12} "
            f"{fmt_num(row.critical) if row else '-':>10} "
            f"{fmt_num(row.heal) if row else '-':>10}",
            flush=True,
        )

    orphans = [row for row in rows if row.key not in seen]
    if orphans:
        print("\n  rows that matched no live pawn (sold, merged away, or key is not HZHB):",
              flush=True)
        for row in orphans[: args.limit]:
            print(f"    key={row.key:<8} damage={fmt_num(row.damage):>12} "
                  f"lvl={row.merge_level} field={row.source('damage') or '?'}", flush=True)

    missing = [
        (cell_label(u.row, u.column), pid, u.type_id)
        for u in units
        if (pid := pid_of_pawn.get(u.address)) is not None and pid not in by_key
    ]
    if missing:
        print("\n  live pawns without a statistics row:", flush=True)
        for label, pid, name in missing[: args.limit]:
            print(f"    {label:<5} key={pid:<8} {name}", flush=True)

    distinct = len(set(pid_of_pawn.values())) if pid_of_pawn else 0
    unique = bool(pid_of_pawn) and distinct == len(pid_of_pawn)
    field_name = key_field.name if key_field is not None else "?"

    print(flush=True)
    print(f"[verify] rows={len(rows)} pawns={len(units)} matched={matched}", flush=True)
    if matched:
        print(f"[verify] key field: PawnController.{field_name} "
              f"(HZHB matched {matched_hzhb}/{len(units)})", flush=True)
        print(f"[verify] _mergeLevel == board rank: {level_eq}/{matched}, "
              f"== rank-1: {level_off}/{matched}", flush=True)
        if (level_eq + level_off) >= matched and matched >= 2 and unique:
            if hzhb is not None and key_field is not None and key_field.name == hzhb.name:
                print("[+] CONFIRMED: dictionary keys are PawnController.HZHB values and "
                      "_mergeLevel tracks the board rank", flush=True)
            else:
                print(f"[+] CONFIRMED: dictionary keys are PawnController.{field_name} values "
                      f"(the HZHB hypothesis was wrong)", flush=True)
        elif not unique:
            print(f"[?] {field_name} is not unique per pawn ({distinct} distinct values for "
                  f"{len(pid_of_pawn)} pawns), so it cannot be the dictionary key", flush=True)
        else:
            print("[?] keys hit live pawns, but _mergeLevel does not track the rank yet -- "
                  "inspect the rows before trusting the mapping", flush=True)
    else:
        if rows and units and not sources:
            print("[-] the keys are not an int field of PawnController; they are probably a "
                  "pawn config id or a string -- inspect them with --keys", flush=True)
        elif rows:
            print("[-] no dictionary key matched a live pawn: inspect the keys with --keys",
                  flush=True)
        else:
            print("[-] no statistics rows yet: the key hypothesis cannot be tested", flush=True)
        if not rows:
            print(EMPTY_HINT, flush=True)
    return 0


# ------------------------------------------------------------------------ main
def main(argv=None) -> int:
    utf8_stdout()
    try:
        process_names = json.loads(CONFIG.read_text(encoding="utf-8")).get(
            "process_names", ["WinRR.exe", "winrr"]
        )
    except Exception:
        process_names = ["WinRR.exe", "winrr"]

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--keys", action="store_true", help="list candidate statistics objects")
    modes.add_argument("--models", action="store_true", help="dump the counter classes' fields")
    modes.add_argument("--map", action="store_true", help="cross-reference keys with the live board")
    parser.add_argument("--watch", type=float, default=0.0,
                        help="keep a snapshot running, re-reading every N seconds")
    parser.add_argument("--limit", type=int, default=10, help="rows/objects to show")
    parser.add_argument("--verbose", action="store_true",
                        help="show which model field each number came from")
    parser.add_argument("--process", nargs="*", default=process_names)
    parser.add_argument("--config", default=None, help="offsets.json for --map")
    args = parser.parse_args(argv)

    try:
        if args.map:
            return cmd_map(args)
        if args.models:
            return cmd_models(args)
        if args.keys:
            return cmd_keys(args)
        return cmd_snapshot(args)
    except KeyboardInterrupt:
        return 0
    except (ProcessError, RuntimeError) as exc:
        print(f"[-] {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
