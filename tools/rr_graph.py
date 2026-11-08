"""Walk the live il2cpp object graph from one root and print what is reachable.

`memory/board_reader.py` proves the pawn chain and `memory/signals.py` proves the
match HUD, but both only follow paths that were already known.  When a number is
missing from memory (per-pawn damage was the open question), the useful question
is the opposite one: *what hangs off the live match screen at all?*  This tool
answers it by following reference fields breadth-first and printing each object's
class plus its scalar fields, so a counter can be found by reading the graph
instead of guessing class names.

Roots, in order of trust:

    --screen            the verified live GameScreen (same check as signals.py)
    --class Name        first live instance of an exact class name
    --addr 0x...        a known object address

Everything is external and read-only.

Usage:

    python tools/rr_graph.py --screen --depth 3
    python tools/rr_graph.py --screen --depth 4 --grep damage
    python tools/rr_graph.py --class GameController --depth 3 --numbers
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import time
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.il2cpp import Field, Il2Cpp, Klass  # noqa: E402
from memory.signals import SignalReader  # noqa: E402
from memory.unity import is_live  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402

CONFIG = ROOT / "memory" / "offsets.json"

_PTR_MIN = 0x10000
_PTR_MAX = 0x7FFFFFFFFFFF

# Unity/UI plumbing dominates a graph walk and carries no game numbers.
NOISE_NAMESPACES = (
    "UnityEngine",
    "TMPro",
    "TextMeshPro",
    "DG.Tweening",
    "Core.Assets",
    "MessagePack",
)
# A node whose class is listed here is printed but never expanded.
NOISE_CLASSES = {
    "String",
    "Transform",
    "GameObject",
    "RectTransform",
    "CanvasRenderer",
    "MonoBehaviour",
}


def utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def fmt(value: float) -> str:
    if value != value:
        return "NaN"
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.6g}"


def scalar(field: Field, raw: bytes) -> str:
    """Decode one field: pointer, int, float or double."""
    if len(raw) >= 8:
        value = int.from_bytes(raw[:8], "little")
        if _PTR_MIN < value < _PTR_MAX and value % 8 == 0:
            return f"ptr 0x{value:X}"
        double = struct.unpack("<d", raw[:8])[0]
        if double == double and abs(double) < 1e15 and (double == 0.0 or 1e-6 < abs(double) < 1e12):
            if double == int(double):
                return f"{int(double)}"
            return f"{double:.6g}"
        return f"0x{value:X}"
    if len(raw) >= 4:
        int_value = int.from_bytes(raw[:4], "little", signed=True)
        float_value = struct.unpack("<f", raw[:4])[0]
        if float_value and abs(float_value) > 1e-6 and abs(float_value) < 1e9 and float_value != int_value:
            return f"{int_value} (f {float_value:.4g})"
        return f"{int_value}"
    return f"0x{int.from_bytes(raw, 'little'):X}"


def field_span(fields: Sequence[Field], field: Field) -> int:
    later = [f.offset for f in fields if f.offset > field.offset]
    end = min(later) if later else field.offset + 8
    return max(1, min(16, end - field.offset))


def field_table(ic: Il2Cpp, klass: Klass) -> List[Field]:
    """Own + inherited fields, deduplicated by offset (derived wins)."""
    by_offset: Dict[int, Field] = {}
    for _owner, field in ic.all_fields(klass):
        by_offset.setdefault(field.offset, field)
    return [by_offset[off] for off in sorted(by_offset)]


def describe(ic: Il2Cpp, addr: int, klass: Klass) -> Tuple[str, List[Tuple[Field, int, Klass]]]:
    """Scalar line for one node + its reference children."""
    proc = ic.p
    if klass.name.endswith("[]"):
        # SZARRAY: element type is in the class name; only references can be
        # followed, value-type arrays carry no pointers.
        items = ic.array(addr)
        children = []
        for index, item in enumerate(items):
            if not item:
                continue
            child = ic.class_of(item)
            if child is not None:
                children.append((Field(f"[{index}]", 0, 0), item, child))
        return f"length={len(items)}", children

    fields = field_table(ic, klass)
    numbers: List[str] = []
    children: List[Tuple[Field, int, Klass]] = []
    for field in fields:
        if field.offset < 0x10:
            continue
        span = field_span(fields, field)
        size = 8 if span >= 8 else span
        raw = proc.read(addr + field.offset, size)
        if len(raw) != size:
            continue
        if size == 8:
            value = int.from_bytes(raw, "little")
            if _PTR_MIN < value < _PTR_MAX and value % 8 == 0:
                child = ic.class_of(value)
                if child is not None:
                    children.append((field, value, child))
                    continue
        numbers.append(f"{field.name}={scalar(field, raw)}")
    return ", ".join(numbers), children


def walk(ic: Il2Cpp, root: int, depth: int, *, max_nodes: int, grep: str,
         numbers: bool, show_noise: bool) -> None:
    seen = {root}
    queue: List[Tuple[int, int]] = [(root, 0)]
    printed = 0
    while queue and printed < max_nodes:
        addr, level = queue.pop(0)
        klass = ic.class_of(addr)
        if klass is None:
            continue
        ns = f"{klass.namespace}." if klass.namespace else ""
        numbers_text, children = describe(ic, addr, klass)
        interesting = not grep or grep.lower() in klass.name.lower() or (
            numbers and grep.lower() in numbers_text.lower()
        )
        if interesting:
            printed += 1
            print(f"{'  ' * level}<{ns}{klass.name}> @0x{addr:X} depth={level}")
            if numbers and numbers_text:
                print(f"{'  ' * level}   {numbers_text}")
            for field, child_addr, child in children:
                print(f"{'  ' * level}   .{field.name} -> <{child.name}> @0x{child_addr:X}")
                if not show_noise and (child.namespace.startswith(NOISE_NAMESPACES) or child.name in NOISE_CLASSES):
                    print(f"{'  ' * level}      (skipped: UI/noise)")
        if level >= depth:
            continue
        for _field, child_addr, child in children:
            if child_addr in seen:
                continue
            if not show_noise and (child.namespace.startswith(NOISE_NAMESPACES) or child.name in NOISE_CLASSES):
                continue
            seen.add(child_addr)
            queue.append((child_addr, level + 1))
    if queue:
        print(f"[!] stopped at {printed} printed / {len(seen)} visited nodes (raise --max-nodes)")


def find_live_screen(ic: Il2Cpp, cfg: dict) -> int:
    """Verified live GameScreen, or 0.  Same check the reader uses."""
    reader = SignalReader(ic, cfg, str(cfg.get("player_name") or ""))
    started = time.perf_counter()
    addr = reader._scan()
    print(f"[+] GameScreen scan: {'0x%X' % addr if addr else 'not found'} "
          f"in {time.perf_counter() - started:.1f}s", flush=True)
    if not addr:
        return 0
    return addr


def first_live_instance(ic: Il2Cpp, klass: Klass) -> int:
    for addr in ic.instances(klass, limit=4096):
        k = ic.class_of(addr)
        if k is None or k.name != klass.name:
            continue
        return addr
    return 0


def main(argv=None) -> int:
    utf8_stdout()
    cfg = {}
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        names = cfg.get("process_names", ["WinRR.exe", "winrr"])
    except Exception:
        names = ["WinRR.exe", "winrr"]

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--screen", action="store_true", help="root at the live GameScreen")
    parser.add_argument("--class", dest="klass", default="", help="root at a live instance by class name")
    parser.add_argument("--addr", type=lambda s: int(s, 0), default=0, help="root at a known address")
    parser.add_argument("--depth", type=int, default=3, help="reference hops to expand")
    parser.add_argument("--max-nodes", type=int, default=400)
    parser.add_argument("--grep", default="", help="only print nodes/numbers containing this text")
    parser.add_argument("--numbers", action="store_true", help="print scalar fields of every node")
    parser.add_argument("--noise", action="store_true", help="include UnityEngine/TMP plumbing")
    parser.add_argument("--process", nargs="*", default=names)
    args = parser.parse_args(argv)

    try:
        proc = Process.by_name(args.process)
    except ProcessError as exc:
        print(f"[-] {exc}")
        return 1

    ic = Il2Cpp(proc)
    root = args.addr
    if not root and args.screen:
        root = find_live_screen(ic, cfg)
    elif not root and args.klass:
        klass = ic.find_class(args.klass)
        if klass is None:
            print(f"[-] class not found: {args.klass}")
            return 1
        root = first_live_instance(ic, klass)
        print(f"[+] first instance of {args.klass}: {'0x%X' % root if root else 'none'}", flush=True)
    if not root:
        print("[-] no root: pass --screen, --class or --addr")
        return 1

    walk(ic, root, max(0, args.depth), max_nodes=args.max_nodes, grep=args.grep,
         numbers=args.numbers, show_noise=args.noise)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
