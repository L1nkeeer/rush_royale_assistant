"""Dump real EnemyController instances and their _health target (read-only).

Why v2: scanning with `Il2Cpp.instances()` + `class_of` accepts addresses
inside the EnemyController *class object itself* (0x...FC40 and friends),
which produced garbage health classes (a field-less generic, ICollection).
Real enemies come from the monitor-checked sweep (`instance_map` in
rr_statprobe: header qword == class, monitor qword == 0).

For each real enemy this prints:
- unity liveness (native ptr / GameObject active),
- the `_health` pointer and the class it actually resolves to,
- if that class is LettersText: its `Text` string (candidate HP label),
- EnemyController's own i32 fields HZLM / HZZQ / HZZJ, which in the earlier
  dump looked like max/current-style pairs (3243/3243, 3318/3308, ...).

`--watch N` re-reads the same addresses every N seconds and prints only
rows whose text or numeric fields changed, to see which value tracks HP.

Usage:

    python tools/rr_healthprobe.py [--limit 20] [--watch 1]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.il2cpp import Il2Cpp, Klass  # noqa: E402
from memory.unity import inspect as unity_inspect  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402
from tools.rr_statprobe import instance_map  # noqa: E402

ENEMY = ("EnemyController", "Random.Game.Controllers.Enemies")
NUM_FIELDS = ("HZLM", "HZZQ", "HZZJ")


def plausible(ptr: Optional[int]) -> bool:
    return bool(ptr) and ptr > 0x10000


def field_by_name(ic: Il2Cpp, klass: Klass, name: str):
    for f in ic.fields(klass):
        if f.name == name:
            return f
    for _owner, f in ic.all_fields(klass):
        if f.name == name:
            return f
    return None


def read_row(ic: Il2Cpp, addr: int, f_health, num_fields: Dict) -> dict:
    row: dict = {"addr": addr}
    u = unity_inspect(ic, addr)
    row["live"] = u.live
    row["active"] = u.active
    health = ic.p.u64(addr + f_health.offset) or 0
    row["health"] = health
    row["health_class"] = ""
    row["text"] = ""
    if plausible(health):
        hk = ic.class_of(health)
        if hk is not None:
            row["health_class"] = hk.name
            tf = field_by_name(ic, hk, "Text")
            if tf is not None:
                row["text"] = ic.read_field_string(health, tf) or ""
    for name, f in num_fields.items():
        row[name] = ic.p.i32(addr + f.offset)
    return row


def fmt_row(row: dict) -> str:
    nums = " ".join(f"{name}={row.get(name)}" for name in NUM_FIELDS)
    return (
        f"0x{row['addr']:X} live={row['live']} active={row['active']} "
        f"health=0x{row['health']:X} <{row['health_class']}> "
        f"text={row['text']!r} {nums}"
    )


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--watch", type=float, default=0.0)
    parser.add_argument("--process", nargs="*", default=["WinRR.exe", "winrr"])
    args = parser.parse_args(argv)
    try:
        proc = Process.by_name(args.process)
    except ProcessError as exc:
        print(f"[-] {exc}")
        return 1
    ic = Il2Cpp(proc)
    klass = ic.find_class(*ENEMY) or ic.find_class(ENEMY[0])
    if klass is None:
        print("[-] EnemyController not found")
        return 1
    f_health = field_by_name(ic, klass, "_health")
    if f_health is None:
        print("[-] EnemyController._health not found")
        return 1
    num_fields = {}
    for name in NUM_FIELDS:
        f = field_by_name(ic, klass, name)
        if f is not None:
            num_fields[name] = f
    addrs = instance_map(ic, [klass]).get(klass.address) or []
    print(f"[+] real EnemyController instances: {len(addrs)}", flush=True)
    addrs = addrs[: args.limit]
    previous: Dict[int, dict] = {}
    for addr in addrs:
        row = read_row(ic, addr, f_health, num_fields)
        previous[addr] = row
        print(fmt_row(row), flush=True)
    if not args.watch:
        return 0
    print(f"[*] watching {len(addrs)} address(es); Ctrl+C to stop", flush=True)
    try:
        while True:
            time.sleep(max(0.2, args.watch))
            changed = 0
            for addr in addrs:
                row = read_row(ic, addr, f_health, num_fields)
                before = previous.get(addr) or {}
                if any(row.get(k) != before.get(k) for k in ("text", "health", *NUM_FIELDS)):
                    print(f"[{time.strftime('%H%M%S')}] {fmt_row(row)}", flush=True)
                    changed += 1
                previous[addr] = row
            if not changed:
                print(f"[{time.strftime('%H%M%S')}] (no row changed)", flush=True)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
