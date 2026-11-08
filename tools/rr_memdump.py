"""Reversing console for the live client.

    python tools/rr_memdump.py probe                 # classes worth looking at
    python tools/rr_memdump.py probe --filter merge  # narrow
    python tools/rr_memdump.py fields BoardManager
    python tools/rr_memdump.py instances Unit --limit 5
    python tools/rr_memdump.py board                 # uses memory/offsets.json

Everything is read-only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.il2cpp import Il2Cpp, Klass  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402

CONFIG = ROOT / "memory" / "offsets.json"
KEYWORDS = ("board", "unit", "merge", "cell", "slot", "grid", "match", "tower")
INTERESTING = ("type", "rank", "level", "id", "row", "col", "x", "y", "index", "units", "cells")


def open_game(names):
    try:
        return Process.by_name(names)
    except ProcessError as exc:
        raise SystemExit(f"[-] {exc}")


def fmt_value(ic: Il2Cpp, obj: int, f) -> str:
    raw = ic.p.read(obj + f.offset, 8)
    if len(raw) < 8:
        return "?"
    as_int = int.from_bytes(raw, "little", signed=True)
    if -100000 < as_int < 100000:
        return str(as_int)
    ptr = int.from_bytes(raw, "little")
    target = ic.class_of(ptr)
    if target:
        if target.name == "String":
            return f'"{ic.read_string(ptr)}"'
        return f"<{target.name} 0x{ptr:X}>"
    s = ic.p.cstr(ptr, 40)
    if s and all(32 <= ord(c) < 127 for c in s):
        return f'"{s}"'
    return f"0x{ptr:X}"


def resolve(ic: Il2Cpp, name: str, namespace=None) -> Klass | None:
    k = ic.find_class(name, namespace)
    if k is None and namespace is None and "." in name:
        head, tail = name.rsplit(".", 1)
        k = ic.find_class(tail, head) or ic.find_class(tail)
    return k


def cmd_probe(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    print(f"[+] pid {proc.pid}, {len(proc.modules)} modules")
    ga = proc.module("GameAssembly.dll")
    if ga:
        print(f"[+] GameAssembly.dll @ 0x{ga.base:X} size 0x{ga.size:X}")

    kws = args.keywords or list(KEYWORDS)
    print(f"[*] scanning classes matching {kws} ...")
    classes = ic.find_classes(kws, limit=args.max)
    print(f"[+] {len(classes)} classes\n")

    rows = []
    for k in classes:
        fields = ic.fields(k)
        hits = sum(1 for f in fields if any(t in f.name.lower() for t in INTERESTING))
        rows.append((hits, len(fields), k, fields))
    rows.sort(key=lambda r: (-r[0], -r[1]))

    for hits, count, k, fields in rows:
        if args.filter and args.filter.lower() not in k.name.lower():
            continue
        if args.field and not any(args.field.lower() in f.name.lower() for f in fields):
            continue
        if hits == 0 and not args.all:
            continue
        ns = f"{k.namespace}." if k.namespace else ""
        names = ", ".join(f"{f.name}" for f in fields[:16])
        more = "" if len(fields) <= 16 else f" (+{len(fields) - 16})"
        print(f"{ns}{k.name}  0x{k.address:X}  fields={count}  score={hits}")
        print(f"    {names}{more}")
    return 0


def cmd_fields(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    k = resolve(ic, args.class_name, args.namespace)
    if not k:
        print(f"[-] class not found: {args.class_name}")
        return 1
    print(f"[+] {k}")
    for f in ic.fields(k):
        print(f"    0x{f.offset:03X}  {f.name}")
    return 0


def cmd_instances(args) -> int:
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    k = resolve(ic, args.class_name, args.namespace)
    if not k:
        print(f"[-] class not found: {args.class_name}")
        return 1
    fields = ic.fields(k)
    print(f"[+] {k}  fields={len(fields)}")
    addrs = ic.instances(k, limit=args.limit)
    print(f"[+] {len(addrs)} object candidates (limit {args.limit})\n")
    for obj in addrs[: args.limit]:
        klass = ic.class_of(obj)
        print(f"0x{obj:X}  <{klass.name if klass else '?'}>")
        for f in fields[:20]:
            print(f"    {f.name:<24} {fmt_value(ic, obj, f)}")
        print()
    return 0


def liveness(ic: Il2Cpp, obj: int, fields) -> int:
    """How many reference fields resolve to a real object/string. Templates and
    freed prefabs score 0 and are skipped by `dump`."""
    score = 0
    for f in fields:
        ptr = ic.p.u64(obj + f.offset)
        if not ptr or ptr < 0x10000:
            continue
        if ic.class_of(ptr):
            score += 1
            continue
        s = ic.p.cstr(ptr, 24)
        if s and all(32 <= ord(c) < 127 for c in s):
            score += 1
    return score


def cmd_dump(args) -> int:
    """Live objects of one class, whole field table, values resolved."""
    proc = open_game(args.process)
    ic = Il2Cpp(proc)
    k = resolve(ic, args.class_name, args.namespace)
    if not k:
        print(f"[-] class not found: {args.class_name}")
        return 1
    if args.inherit:
        pairs = ic.all_fields(k)
        fields = [f for _owner, f in pairs]
        owner_of = {id(f): owner.name for owner, f in pairs}
    else:
        fields = ic.fields(k)
        owner_of = {}
    print(f"[+] {k}  fields={len(fields)}")
    cands = [a for a in ic.instances(k, limit=args.scan) if ic.class_of(a) and ic.class_of(a).name == k.name]
    scored = sorted(((liveness(ic, a, fields), a) for a in cands), reverse=True)
    live = [a for s, a in scored if s >= 3]
    print(f"[+] {len(cands)} objects of this class, {len(live)} look live, showing {min(args.limit, len(live))}\n")
    for obj in live[: args.limit]:
        print(f"0x{obj:X}  liveness={liveness(ic, obj, fields)}")
        shown = fields if args.all else fields[: args.fields]
        for f in shown:
            tag = f"{owner_of.get(id(f), '')}." if owner_of else ""
            print(f"    0x{f.offset:03X} {tag}{f.name:<34} {fmt_value(ic, obj, f)}")
        print()
    return 0


def cmd_board(args) -> int:
    from memory.board_reader import BoardMemory

    bm = BoardMemory(Path(args.config) if args.config else CONFIG)
    try:
        bm.connect()
        if args.groups:
            groups = bm.groups()
            print(f"[+] {len(groups)} boards on the heap")
            chosen = bm.pick_board(groups)
            for g in groups:
                mark = "*" if g is chosen else " "
                live = bm._live_cells(g)
                print(f" {mark} {g.label():<62} linked={g.linked} live={live}")
            print()
        from memory.board_source import display_name

        if not args.watch:
            print(bm.snapshot(display_name))
            return 0
        # One connect, many reads: `connect()` is the 20 s part, a warm read is
        # ~6 ms, so this is the mode to use while actually sitting in a match.
        while True:
            print(bm.snapshot(display_name), flush=True)
            print(flush=True)
            time.sleep(max(0.1, args.watch))
    except KeyboardInterrupt:
        return 0
    except (RuntimeError, ProcessError) as exc:
        print(f"[-] {exc}")
        return 1
    return 0


def cmd_link(args) -> int:
    """Resolve a pawn type id (PawnController.HZHB) back to its PawnConfig.

    The client keeps an int -> config map per match; the dictionary entries sit
    in the heap as `id` followed by the config pointer, so one sweep over the
    heap is enough to name every id on the board.
    """
    import numpy as np

    from memory.board_reader import BoardMemory

    proc = open_game(args.process)
    ic = Il2Cpp(proc)

    configs = config_map(ic)
    if not configs:
        print("[-] no PawnConfig objects found")
        return 1
    print(f"[+] {len(configs)} pawn configs known (e.g. {sorted(set(configs.values()))[:4]})")
    by_addr = {addr: name for addr, name in configs.items()}

    ids = [int(x) for x in (args.ids or [])]
    if not ids:
        bm = BoardMemory(CONFIG, proc=proc)
        bm.connect()
        ids = sorted({int(u.type_id[3:]) for u in bm.read_units() if u.type_id.startswith("id_")})
    if not ids:
        print("[-] no pawn ids: pass them explicitly with --ids")
        return 1
    print(f"[*] looking up {ids} ...")

    wanted = np.array(ids, dtype=np.int32)
    found = {}
    samples = {}
    for base, buf in proc.iter_regions_parallel(max_size=1 << 31):
        usable = len(buf) // 4 * 4
        if usable < 4:
            continue
        words = np.frombuffer(buf[:usable], dtype=np.int32)
        for i in np.flatnonzero(np.isin(words, wanted)):
            addr = base + int(i) * 4
            pid = int(words[i])
            for off in (8, 0x10, 0x18, 0x20, 0x24, 0x28):
                ptr = proc.u64(addr + off)
                if ptr in by_addr:
                    found.setdefault(pid, set()).add(by_addr[ptr])
                elif ptr > 0x10000:
                    klass = ic.class_of(ptr)
                    if klass and ("pawn" in klass.name.lower() or "config" in klass.name.lower()):
                        samples.setdefault(pid, set()).add(f"+0x{off:X} {klass.name}")
    for pid in ids:
        names = sorted(found.get(pid, []))
        extra = sorted(samples.get(pid, []))
        line = f"  {pid:6d} -> {', '.join(names) if names else '?'}"
        if extra:
            line += f"   (candidates: {', '.join(extra[:4])})"
        print(line)
    return 0 if found else 1


def config_map(ic: Il2Cpp) -> dict:
    """PawnConfig address -> localisation key ("pawn_dryad_name")."""
    k = resolve(ic, "Random.Configs.PawnConfig")
    if not k:
        return {}
    name_field = None
    out = {}
    for obj in ic.instances(k, limit=400):
        klass = ic.class_of(obj)
        if klass is None or klass.name != k.name:
            continue
        if name_field is None:
            for f in ic.fields(k):
                if f.offset < 0x10:
                    continue
                s = ic.read_field_string(obj, f)
                if s and s.startswith("pawn_") and s.endswith("_name"):
                    name_field = f
                    out[obj] = s
                    break
            continue
        s = ic.read_field_string(obj, name_field)
        if s:
            out[obj] = s
    return out


def main() -> int:
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    p = argparse.ArgumentParser(description="Rush Royale memory reversing console")
    p.add_argument("--process", nargs="*", default=cfg.get("process_names", ["WinRR.exe"]))
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("probe", help="list candidate classes and their fields")
    sp.add_argument("--keywords", nargs="*", default=None)
    sp.add_argument("--filter", default=None, help="only class names containing this")
    sp.add_argument("--field", default=None, help="only classes having a field with this substring")
    sp.add_argument("--max", type=int, default=200)
    sp.add_argument("--all", action="store_true", help="include classes with no hit fields")
    sp.set_defaults(func=cmd_probe)

    sf = sub.add_parser("fields", help="dump field offsets of one class")
    sf.add_argument("class_name")
    sf.add_argument("--namespace", default=None)
    sf.set_defaults(func=cmd_fields)

    si = sub.add_parser("instances", help="dump live instances of one class")
    si.add_argument("class_name")
    si.add_argument("--namespace", default=None)
    si.add_argument("--limit", type=int, default=5)
    si.set_defaults(func=cmd_instances)

    sd = sub.add_parser("dump", help="live objects of a class with resolved values")
    sd.add_argument("class_name")
    sd.add_argument("--namespace", default=None)
    sd.add_argument("--limit", type=int, default=3)
    sd.add_argument("--scan", type=int, default=64)
    sd.add_argument("--fields", type=int, default=40)
    sd.add_argument("--all", action="store_true")
    sd.add_argument("--inherit", action="store_true", help="include base-class fields")
    sd.set_defaults(func=cmd_dump)

    sb = sub.add_parser("board", help="read the board with memory/offsets.json")
    sb.add_argument("--config", default=None)
    sb.add_argument("--groups", action="store_true", help="list every board found on the heap")
    sb.add_argument("--watch", type=float, default=0.0,
                    help="keep reading every N seconds (one connect, live board)")
    sb.set_defaults(func=cmd_board)

    sl = sub.add_parser("link", help="map pawn type ids (HZHB) to PawnConfig names")
    sl.add_argument("ids", nargs="*", type=int, help="pawn ids; omit to take the current board")
    sl.add_argument("--ids", nargs="*", type=int, default=None)
    sl.set_defaults(func=cmd_link)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
