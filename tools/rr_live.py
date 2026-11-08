"""One screen of everything the memory readers know about the current match.

The individual probes (`rr_memdump.py board`, `rr_signals.py`, `rr_dps.py`) each
pay for their own class discovery and heap scans; this tool shares one process
handle and one board read, so a live check costs one connect (~15 s) and then
prints a single table per tick:

    board cells + rank + damage of the pawn standing there
    mana, wave, hand size, spawn cost

    python tools/rr_live.py
    python tools/rr_live.py --watch 1
    python tools/rr_live.py --json

It is a diagnostic, not a code path the app uses: `memory/live_source.py` wires
the same readers into the configurable board polling loop with its own caching.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _cell_label(row: int, column: int) -> str:
    return f"{chr(65 + max(0, min(25, int(row))))}{int(column) + 1}"


def _collect(reader, signals, dps, hand_reader=None) -> Dict[str, Any]:
    """One snapshot: board first, then the things that hang off it."""
    units = reader.read_units()
    snapshot: Dict[str, Any] = {
        "units": len(units),
        "player": getattr(getattr(reader, "_picked", None), "player", "") or "",
        "cells": {},
        "mana": None,
        "wave": None,
        "wave_total": None,
        "damage": {},
        "damage_rows": 0,
        "damage_key": "",
        "hand": [],
        "spawn_cost": None,
        "can_spawn": None,
        "error": "",
    }

    rows: List[Any] = []
    if dps is not None:
        try:
            rows = dps.snapshot()
        except Exception as exc:  # never let a probe kill the loop
            snapshot["error"] = f"damage: {exc}"
        snapshot["damage_rows"] = len(rows)

    ids: Dict[int, int] = {}
    if rows:
        try:
            # Key field is discovered from the live board: `HZHB` is shared by
            # several pawns, so it cannot identify a damage row.
            snapshot["damage"] = dps.cell_damage(
                units,
                klass=getattr(reader, "_unit_klass", None),
                prefer=(getattr(reader, "_unit_fields", None) or {}).get("type"),
            )
            snapshot["damage_key"] = str(dps.key_field or "")
        except Exception as exc:
            snapshot["error"] = f"damage map: {exc}"

    for unit in units:
        label = _cell_label(unit.row, unit.column)
        snapshot["cells"][label] = {
            "unit": unit.type_id,
            "rank": int(unit.rank),
            "upgrade": int(unit.upgrade),
            "damage": snapshot["damage"].get(label),
        }

    if signals is not None:
        try:
            live = signals.read(board_live=bool(units))
        except Exception as exc:
            live = None
            snapshot["error"] = f"signals: {exc}"
        if live is not None:
            snapshot["mana"] = live.mana
            snapshot["wave"] = live.wave
            snapshot["wave_total"] = live.wave_total
            snapshot["player"] = live.player or snapshot["player"]
            snapshot["timer"] = live.time_left
            snapshot["boss"] = live.boss

    if hand_reader is not None:
        try:
            hand = hand_reader.read(board_live=bool(units))
        except Exception as exc:
            hand = None
            snapshot["error"] = f"hand: {exc}"
        if hand is not None:
            snapshot["hand"] = list(hand.unit_slugs())
            snapshot["spawn_cost"] = hand.spawn_cost
            snapshot["can_spawn"] = hand.can_spawn
            snapshot["can_spawn_basis"] = hand.can_spawn_basis
            snapshot["hand_note"] = hand.note

    return snapshot


def _print(snapshot: Dict[str, Any], rows: int = 3, cols: int = 5, verbose: bool = False) -> None:
    if snapshot["units"] <= 0:
        print("доски нет (меню / загрузка / конец матча)", flush=True)
        if snapshot["error"]:
            print(f"  {snapshot['error']}", flush=True)
        return
    print(f"игрок: {snapshot['player'] or '?'}   юнитов: {snapshot['units']}", flush=True)
    # One line per board row with three lines per cell would be unreadable in a
    # console; instead print a compact per-cell list grouped by row.
    for r in range(rows):
        print(f"-- {chr(65 + r)} " + "-" * 60, flush=True)
        for c in range(cols):
            label = _cell_label(r, c)
            cell = snapshot["cells"].get(label)
            if not cell:
                print(f"   {label:<3} ---", flush=True)
                continue
            damage = cell["damage"]
            damage_text = f"урон {damage:>9.0f}" if isinstance(damage, (int, float)) else "урон       ?"
            print(
                f"   {label:<3} {cell['unit']:<10} r{cell['rank']}  {damage_text}"
                + (f"  lvl{cell['upgrade']}" if verbose and cell["upgrade"] > 1 else ""),
                flush=True,
            )
    parts = [f"мана {snapshot['mana']}" if snapshot["mana"] is not None else "мана ?"]
    if snapshot["wave"] is not None:
        total = snapshot.get("wave_total")
        parts.append(f"волна {snapshot['wave']}/{total}" if total else f"волна {snapshot['wave']}")
    else:
        parts.append("волна ?")
    if snapshot.get("timer"):
        parts.append(f"таймер {snapshot['timer']}")
    if snapshot.get("boss"):
        parts.append(f"босс {snapshot['boss']}")
    parts.append(f"строк урона: {snapshot['damage_rows']}")
    if snapshot.get("damage_key"):
        parts.append(f"ключ: {snapshot['damage_key']}")
    if snapshot.get("hand"):
        parts.append("рука: " + "/".join(snapshot["hand"]))
    if snapshot.get("spawn_cost") is not None:
        ready = snapshot.get("can_spawn")
        state = "ok" if ready is True else ("нельзя" if ready is False else "?")
        parts.append(f"спавн {snapshot['spawn_cost']} ({state})")
    if snapshot.get("hand_note"):
        parts.append(snapshot["hand_note"])
    print("   " + ", ".join(parts), flush=True)
    if snapshot["error"]:
        print(f"   ! {snapshot['error']}", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watch", type=float, default=0.0, help="seconds between snapshots (0 = once)")
    ap.add_argument("--count", type=int, default=0, help="stop after N snapshots (0 = forever with --watch)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--verbose", "-v", action="store_true", help="also print upgrade levels")
    ap.add_argument("--offsets", default="", help="path to offsets.json")
    args = ap.parse_args(argv)

    from memory.board_reader import BoardMemory
    from memory.dps import DamageStats
    from memory.hand import HandReader
    from memory.signals import SignalReader

    try:
        reader = BoardMemory(args.offsets) if args.offsets else BoardMemory()
    except Exception as exc:
        print(f"[-] не удалось открыть процесс: {exc}", flush=True)
        return 1
    started = time.perf_counter()
    reader.connect()
    cfg = getattr(reader, "cfg", None) or {}
    print(f"[+] подключено за {time.perf_counter() - started:.1f} с", flush=True)

    rows = int(cfg.get("grid_rows", 3) or 3)
    cols = int(cfg.get("grid_cols", 5) or 5)
    signals = SignalReader(
        reader.ic,
        cfg=cfg if isinstance(cfg, dict) else None,
        player_name=str((cfg or {}).get("player_name") or ""),
    )
    dps = DamageStats(reader.ic)
    hand_reader = HandReader(
        reader.ic,
        cfg=cfg,
        player_name=str((cfg or {}).get("player_name") or ""),
        deck_units=(cfg or {}).get("deck_units"),
        resolve_ids=False,  # levels are unknown between matches; skip the scan
    )

    # Finding GameScreen is a ~15-20 s heap sweep and it runs off-thread, so a
    # short `--count 3` run would print "мана ? / волна ?" while the reader is
    # actually fine.  Wait for the first discovery (bounded: no match = exit).
    wait_started = time.perf_counter()
    signals.ensure_discovery()
    while time.perf_counter() - wait_started < 30.0 and not signals.status()["screen"]:
        time.sleep(0.25)
    found = signals.status()["screen"]
    waited = time.perf_counter() - wait_started
    if found:
        print(f"[+] сигналы найдены за {waited:.1f} с", flush=True)
    elif waited >= 30.0:
        print("[-] сигналы не найдены за 30 с (матч не идёт?)", flush=True)

    # The hand is a second heap sweep, and it only starts once the screen is
    # known.  Without this wait the first (and, with `--count 1`, only)
    # snapshot printed an empty hand and a null spawn price even though the
    # reader finds both a few seconds later -- that looked like a broken hand
    # reader every time.
    if found and hand_reader is not None:
        hand_started = time.perf_counter()
        hand_reader.ensure_discovery()
        while (
            time.perf_counter() - hand_started < 30.0
            and not hand_reader.status().get("slots")
        ):
            time.sleep(0.25)
        hand_wait = time.perf_counter() - hand_started
        if hand_reader.status().get("slots"):
            print(f"[+] рука найдена за {hand_wait:.1f} с", flush=True)

    seen = 0
    while True:
        snapshot = _collect(reader, signals, dps, hand_reader)
        if args.json:
            print(json.dumps(snapshot, ensure_ascii=False), flush=True)
        else:
            _print(snapshot, rows=rows, cols=cols, verbose=args.verbose)
        seen += 1
        if args.count and seen >= args.count:
            return 0
        if args.watch <= 0:
            return 0
        print("", flush=True)
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
