"""Probe the player's hand, its levels and the next spawn price.

The hand is the last piece of match state that the merge planner still takes
from the deck image.  This tool is the measuring instrument for
`memory/hand.py`:

    python tools/rr_hand.py                 one-shot dump (hand, cost, readiness)
    python tools/rr_hand.py --watch 1       repeat while a match runs
    python tools/rr_hand.py --tree          every field of PlayerView -> hand
    python tools/rr_hand.py --slots-raw     raw words of each slot object

`--tree` and `--slots-raw` also work between matches: the client keeps prefab
`GameScreen`s in the heap, and their hand objects are enough to inspect the
layout when no `PlayerHandPawn` is alive.

Nothing here writes to the game; the process handle is opened read-only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.hand import HandReader, HandSnapshot  # noqa: E402
from memory.il2cpp import Il2Cpp  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF


def _utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _plausible(value: Optional[int]) -> bool:
    return bool(value) and _PTR_MIN < int(value) < _PTR_MAX


def _printable(text: str) -> bool:
    return bool(text) and all(32 <= ord(ch) < 127 for ch in text)


def _describe(ic: Il2Cpp, value: int) -> str:
    if not _plausible(value):
        return ""
    try:
        klass = ic.class_of(value)
        if klass is not None:
            if klass.name == "String":
                text = ic.read_string(value, 64) or ""
                return f"<String> {text!r}"
            return f"<{klass.name}>"
        text = ic.p.cstr(value, 48)
        if _printable(text):
            return repr(text)
        int32 = ic.p.i32(value)
        if int32 is not None and abs(int32) < 1_000_000:
            return f"int {int32}"
    except Exception:
        pass
    return ""


def _fmt_bool(value: Optional[bool]) -> str:
    return "?" if value is None else ("yes" if value else "no")


def _fmt_cost(value: Optional[int]) -> str:
    return "?" if value is None else str(value)


def _levels(snap: HandSnapshot) -> str:
    return "[" + ",".join("?" if s.level is None else str(s.level) for s in snap.slots) + "]"


def _print_snapshot(snap: HandSnapshot, verbose: bool = False) -> None:
    print(
        f"hand={len(snap.slots)} slots  screen=0x{snap.screen:X}  "
        f"player=0x{snap.player:X}  hand=0x{snap.hand:X}  "
        f"button=0x{snap.spawn_button:X}  strategy=0x{snap.strategy:X}",
        flush=True,
    )
    if snap.player_name:
        print(f"player: {snap.player_name!r}", flush=True)
    for slot in snap.slots:
        print(f"  {slot.line()}", flush=True)
    print(
        f"spawn cost: {_fmt_cost(snap.spawn_cost)}  "
        f"(text={snap.cost_text!r})  mana: {_fmt_cost(snap.mana)}  "
        f"can_spawn: {_fmt_bool(snap.can_spawn)} [{snap.can_spawn_basis}]",
        flush=True,
    )
    print(
        f"button interactable: {_fmt_bool(snap.button_interactable)}  "
        f"spawn_state: {_fmt_cost(snap.spawn_state)}",
        flush=True,
    )
    if verbose and snap.note:
        print(f"note: {snap.note}", flush=True)


def _print_short(snap: HandSnapshot) -> None:
    slugs = ",".join(s.slug or "?" for s in snap.slots) or "-"
    print(
        f"{time.strftime('%H:%M:%S')}  hand=[{slugs}]  "
        f"cost={_fmt_cost(snap.spawn_cost)}  mana={_fmt_cost(snap.mana)}  "
        f"can_spawn={_fmt_bool(snap.can_spawn)} [{snap.can_spawn_basis}]  "
        f"lvl={_levels(snap)}",
        flush=True,
    )


# --------------------------------------------------------------------- probes
def _field_rows(ic: Il2Cpp, obj: int, limit: int = 64) -> List[Tuple[int, str, int, str]]:
    klass = ic.class_of(obj)
    if klass is None:
        return []
    rows = []
    seen = set()
    try:
        source = ic.all_fields(klass)
    except Exception:
        source = []
    for _owner, f in source:
        if f.offset < 0x10 or (f.name, f.offset) in seen:
            continue
        seen.add((f.name, f.offset))
        try:
            raw = ic.p.u64(obj + f.offset)
        except Exception:
            continue
        rows.append((f.offset, f.name, int(raw or 0), _describe(ic, int(raw or 0))))
        if len(rows) >= limit:
            break
    return rows


def _dump_object(
    ic: Il2Cpp,
    obj: int,
    label: str = "",
    depth: int = 3,
    indent: int = 0,
    seen: Optional[set] = None,
    limit: int = 64,
) -> None:
    seen = seen if seen is not None else set()
    if not _plausible(obj):
        print(f"{' ' * indent}{label}: (null)", flush=True)
        return
    klass = ic.class_of(obj)
    if klass is None:
        print(f"{' ' * indent}{label}: 0x{obj:X} (not an object)", flush=True)
        return
    if obj in seen:
        print(f"{' ' * indent}{label}: 0x{obj:X} <{klass.name}> (seen)", flush=True)
        return
    seen.add(obj)

    ns = f"{klass.namespace}." if klass.namespace else ""
    print(f"{' ' * indent}{label}: 0x{obj:X} <{ns}{klass.name}>", flush=True)
    if klass.name.endswith("[]"):
        try:
            count = ic.array_len(obj)
            items = ic.array(obj) if count else []
        except Exception:
            count, items = 0, []
        print(f"{' ' * indent}  [{count} elements]", flush=True)
        if depth > 0:
            for i, item in enumerate(items[:8]):
                _dump_object(ic, item, f"[{i}]", depth - 1, indent + 4, seen, limit)
        return

    for offset, name, raw, extra in _field_rows(ic, obj, limit):
        print(f"{' ' * indent}  0x{offset:03X} {name:<28} 0x{raw:X} {extra}", flush=True)
        if depth <= 0 or not extra.startswith("<"):
            continue
        if extra.startswith("<String>"):
            continue
        if raw in seen:
            continue
        _dump_object(ic, raw, name, depth - 1, indent + 4, seen, limit)


def tree(reader: HandReader, depth: int = 3) -> int:
    snap = reader.discover_now(allow_stale=True)
    status = reader.status()
    if snap is None:
        print(f"no hand objects found: {status.get('error') or 'not in a match'}", flush=True)
        return 1
    print(
        f"screen=0x{snap.screen:X} player=0x{snap.player:X} "
        f"hand=0x{snap.hand:X} button=0x{snap.spawn_button:X} "
        f"strategy=0x{snap.strategy:X}",
        flush=True,
    )
    print(
        f"slots={len(snap.slots)} pawns={status.get('pawns', 0)} "
        f"ordered={status.get('ordered')} id_map={status.get('id_map', 0)} "
        f"scan={status.get('scan_ms', 0):.0f} ms",
        flush=True,
    )
    print("", flush=True)

    seen: set = set()
    _dump_object(reader.ic, snap.player, "PlayerView", depth, 0, seen)
    if snap.hand and snap.hand != snap.player:
        print("", flush=True)
        _dump_object(reader.ic, snap.hand, "PlayerHandView", depth, 0, seen)
    if snap.spawn_button:
        print("", flush=True)
        _dump_object(reader.ic, snap.spawn_button, "SpawnButtonView", depth, 0, seen)
    if snap.strategy:
        print("", flush=True)
        _dump_object(reader.ic, snap.strategy, "PlayerHandDefaultStrategy", depth, 0, seen)
    return 0


def _raw_words(ic: Il2Cpp, obj: int, label: str, start: int = 0x10, count: int = 16) -> None:
    print(f"{label} 0x{obj:X}", flush=True)
    for i in range(count):
        offset = start + i * 8
        try:
            raw = ic.p.u64(obj + offset)
        except Exception:
            continue
        extra = _describe(ic, int(raw or 0))
        print(f"  0x{offset:03X}  0x{int(raw or 0):016X}  {extra}", flush=True)


def slots_raw(reader: HandReader) -> int:
    snap = reader.discover_now(allow_stale=True)
    if snap is None:
        print(f"no hand objects found: {reader.status().get('error') or 'not in a match'}", flush=True)
        return 1
    print(
        f"slots={len(snap.slots)} pawns={reader.status().get('pawns', 0)} "
        f"ordered={reader.status().get('ordered')}",
        flush=True,
    )
    for slot in snap.slots:
        print("", flush=True)
        print(
            f"slot {slot.index + 1}: {slot.slug or '?'} level={slot.level} "
            f"asc={slot.ascension} id=0x{slot.raw_id:X} match={slot.match}",
            flush=True,
        )
        if slot.address:
            _raw_words(reader.ic, slot.address, "PlayerHandPawn")
        else:
            print("  (no PlayerHandPawn object; the name came from the sprite)", flush=True)

    if snap.strategy:
        print("", flush=True)
        _raw_words(reader.ic, snap.strategy, "strategy", 0x10, 16)
    return 0


# ----------------------------------------------------------------------- main
def _load_config() -> Tuple[dict, Optional[List[str]], str]:
    offsets: dict = {}
    try:
        offsets = json.loads((ROOT / "memory" / "offsets.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    deck: Optional[List[str]] = None
    try:
        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        value = config.get("deck_units")
        if isinstance(value, list) and value:
            deck = [str(v) for v in value]
    except Exception:
        pass
    return offsets, deck, str(offsets.get("player_name") or "")


def _watch(reader: HandReader, interval: float) -> int:
    print(f"watching every {interval:g} s (Ctrl+C to stop)", flush=True)
    try:
        while True:
            snap = reader.read(board_live=True)
            if snap is None:
                status = reader.status()
                if status.get("discovering"):
                    print(f"{time.strftime('%H:%M:%S')}  discovering GameScreen ...", flush=True)
                else:
                    print(
                        f"{time.strftime('%H:%M:%S')}  no live hand "
                        f"({status.get('error') or 'not in a match'})",
                        flush=True,
                    )
            else:
                _print_short(snap)
            time.sleep(max(0.05, interval))
    except KeyboardInterrupt:
        print("", flush=True)
        return 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--watch", type=float, default=0.0, metavar="N", help="repeat every N seconds")
    ap.add_argument("--tree", action="store_true", help="walk PlayerView -> hand objects")
    ap.add_argument("--slots-raw", action="store_true", help="dump raw words of each slot")
    ap.add_argument("--stale", action="store_true", help="allow prefab/stale screens (no live match needed)")
    ap.add_argument("--depth", type=int, default=3, help="recursion depth for --tree (default 3)")
    ap.add_argument("--process", nargs="*", default=None, help="process name(s)")
    return ap.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    _utf8_output()
    args = parse_args(argv)
    try:
        proc = Process.by_name(args.process or ["WinRR.exe", "winrr"])
    except ProcessError as exc:
        print(f"game not running: {exc}", flush=True)
        return 2
    print(f"[+] pid {proc.pid}", flush=True)
    try:
        ic = Il2Cpp(proc)
        offsets, deck, player = _load_config()
        reader = HandReader(ic, cfg=offsets, player_name=player, deck_units=deck)

        if args.tree:
            return tree(reader, max(0, args.depth))
        if args.slots_raw:
            return slots_raw(reader)
        if args.watch > 0:
            return _watch(reader, args.watch)

        snap = reader.discover_now(allow_stale=args.stale)
        if snap is None:
            status = reader.status()
            print(
                f"no live hand: {status.get('error') or 'not in a match'} "
                f"(scan {status.get('scan_ms', 0):.0f} ms)",
                flush=True,
            )
            print("  outside a match, run: python tools/rr_hand.py --tree --stale", flush=True)
            return 1
        _print_snapshot(snap, verbose=True)
        return 0
    finally:
        try:
            proc.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
