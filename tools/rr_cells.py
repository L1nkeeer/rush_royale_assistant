"""Check the memory reader against an independent oracle: the dataset icons.

    python tools/rr_cells.py            # one frame
    python tools/rr_cells.py --watch 1  # keep checking

For every cell this prints three things side by side:

    cell  memory:  slug rN   (what the il2cpp reader says)
          image:   slug @0.94 (nearest dataset template for the pixels on screen)
          -> ok / MISMATCH / no signal

It also times the read, the board rebuild and the pick, so a stall shows up
instead of hiding behind a single average.  Read-only, no injection.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from memory.board_reader import BoardMemory  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402
from rr_verify import capture, find_window  # noqa: E402

SIZE = 32
INSET = 0.15


def descriptor(image: "Image.Image") -> np.ndarray:
    """Per-channel-normalised thumbnail of the icon.

    Subtracting the mean of each channel removes the cell background tint, which
    otherwise dominates the comparison; the inset drops the plate edge, which is
    drawn differently for the two board frames.
    """
    w, h = image.size
    inner = image.crop((int(w * INSET), int(h * INSET), int(w * (1 - INSET)), int(h * (1 - INSET))))
    arr = np.asarray(inner.convert("RGB").resize((SIZE, SIZE), Image.LANCZOS), dtype=np.float32)
    arr = arr - arr.reshape(-1, 3).mean(axis=0)
    flat = arr.ravel()
    norm = float(np.linalg.norm(flat))
    return flat / norm if norm else flat


def load_templates(dataset: Path) -> Dict[str, List[np.ndarray]]:
    out: Dict[str, List[np.ndarray]] = {}
    for unit_dir in sorted(p for p in dataset.iterdir() if p.is_dir()):
        vectors = []
        for png in sorted(unit_dir.glob("*.png"))[:400]:
            try:
                vectors.append(descriptor(Image.open(png)))
            except Exception:
                continue
        if vectors:
            out[unit_dir.name] = vectors
    return out


def best_match(crop: "Image.Image", templates: Dict[str, List[np.ndarray]]) -> Tuple[str, float, float]:
    vec = descriptor(crop)
    best_slug, best_score, runner_up = "", -1.0, -1.0
    for slug, vectors in templates.items():
        score = max(float(vec @ v) for v in vectors)
        if score > best_score:
            best_slug, runner_up, best_score = slug, best_score, score
        elif score > runner_up:
            runner_up = score
    return best_slug, best_score, runner_up


def cell_box(width: int, height: int, cal: dict, index: int) -> Tuple[int, int, int, int]:
    rows, cols = int(cal.get("rows", 3)), int(cal.get("cols", 5))
    left = float(cal.get("board_top_left_x", 0.178)) * width
    top = float(cal.get("board_top_left_y", 0.588)) * height
    bw = float(cal.get("board_width", 0.651)) * width
    bh = float(cal.get("board_height", 0.23)) * height
    cw, ch = bw / cols, bh / rows
    r, c = divmod(index, cols)
    return (
        int(left + c * cw),
        int(top + r * ch),
        int(left + (c + 1) * cw),
        int(top + (r + 1) * ch),
    )


def _read_calibration(config_path: Path) -> dict:
    """Calibration block of config.json, or defaults when it is unusable.

    A missing or hand-edited file used to raise out of json.loads and abort
    the whole tool with a traceback.
    """
    try:
        data = json.loads(config_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError) as exc:
        print(f"[!] {config_path}: {exc} — using default calibration", file=sys.stderr)
        return {}
    calib = data.get("calibration") if isinstance(data, dict) else None
    return calib if isinstance(calib, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offsets", default=str(ROOT / "memory" / "offsets.json"))
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--dataset", default=str(ROOT / "dataset" / "units"))
    parser.add_argument("--window", default="Rush Royale")
    parser.add_argument("--out", default=str(Path.home() / "AppData" / "Local" / "Temp" / "opencode"))
    parser.add_argument("--watch", type=float, default=0.0)
    parser.add_argument("--bench", type=int, default=0, help="time N reads and exit (N >= 1)")
    args = parser.parse_args()

    if args.bench < 0:
        parser.error("--bench expects a positive number of reads")

    try:
        bm = BoardMemory(Path(args.offsets), proc=Process.by_name(["WinRR.exe"]))
        bm.connect()
    except (ProcessError, OSError, ValueError, KeyError) as exc:
        print(f"[-] {exc}")
        return 1

    cal = _read_calibration(Path(args.config))
    # The memory reader's own offsets are the source of truth for the grid.
    # The 15-cell hardcode used to skip row D on a 4x5 board and still report
    # "stable_cells=N/15" and exit 0.
    rows = int(bm.cfg.get("grid_rows", cal.get("rows", 3)) or 3)
    cols = int(bm.cfg.get("grid_cols", cal.get("cols", 5)) or 5)
    rows, cols = max(1, rows), max(1, cols)
    cell_count = rows * cols
    cal = {**cal, "rows": rows, "cols": cols}
    dataset = Path(args.dataset)
    if not dataset.is_dir():
        print(f"[-] dataset not found: {dataset}", file=sys.stderr)
        return 1
    templates = load_templates(dataset)
    print("templates: " + ", ".join(f"{k}:{len(v)}" for k, v in templates.items()), flush=True)

    hwnd = find_window(args.window)
    if not hwnd:
        print("[-] game window not found")
        return 1
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.bench:
        times = []
        for _ in range(args.bench):
            t0 = time.perf_counter()
            bm.read_units()
            times.append((time.perf_counter() - t0) * 1000.0)
            time.sleep(0.05)
        times.sort()
        n = len(times)
        print(
            f"reads={n} min={times[0]:.1f} p50={times[n // 2]:.1f} "
            f"p95={times[max(0, int(n * 0.95) - 1)]:.1f} max={times[-1]:.1f} ms"
        )
        return 0

    while True:
        frame = capture(hwnd)
        t0 = time.perf_counter()
        units = bm.read_units()
        read_ms = (time.perf_counter() - t0) * 1000.0
        if bm._picked is None:
            print("[-] active board not found (game is in lobby/menu)", flush=True)
            if not args.watch:
                return 1
            time.sleep(max(0.2, args.watch))
            continue
        after = capture(hwnd)
        # Units idle-animate, so two frames are never byte-identical. What
        # matters is that the board did not change under the read.
        before_classes = [
            best_match(frame.crop(cell_box(frame.width, frame.height, cal, i)), templates)[0]
            for i in range(cell_count)
        ]
        after_classes = [
            best_match(after.crop(cell_box(after.width, after.height, cal, i)), templates)[0]
            for i in range(cell_count)
        ]
        stable_cells = sum(1 for x, y in zip(before_classes, after_classes) if x == y)
        static = stable_cells >= cell_count - 1

        by_cell = {(u.row, u.column): u for u in units}
        print(
            f"[{time.strftime('%H%M%S')}] units={len(units)} read={read_ms:.1f} ms "
            f"stable_cells={stable_cells}/{cell_count} group={bm._picked.label() if bm._picked else '-'}",
            flush=True,
        )
        if not static:
            print("    board moved while reading: labels below may be a frame late", flush=True)

        montage = Image.new("RGB", (cols * 96, rows * 100), (16, 16, 16))
        draw = ImageDraw.Draw(montage)
        bad = 0
        checked = 0
        for index in range(cell_count):
            row, col = divmod(index, cols)
            crop = frame.crop(cell_box(frame.width, frame.height, cal, index))
            slug, score, runner = best_match(crop, templates)
            unit = by_cell.get((row, col))
            raw = ""
            if unit is not None and unit.address:
                try:
                    raw = bm._prefab_name(unit.address) or ""
                except Exception:
                    raw = ""
            mem = (f"{unit.type_id} r{unit.rank}" + (f" [{raw}]" if raw else "")) if unit else "---"
            screen = "empty" if slug == "empty" else slug
            if unit is None:
                ok = screen == "empty"
                verdict = "ok" if ok else f"MISMATCH screen={screen}"
            else:
                checked += 1
                ok = screen == unit.type_id
                verdict = "ok" if ok else f"MISMATCH screen={screen}"
                if not ok:
                    bad += 1
            print(
                f"    {chr(65 + row)}{col + 1}  memory: {mem:<18} image: {slug:<10} "
                f"{score:.2f} (next {runner:.2f})  -> {verdict}",
                flush=True,
            )
            tile = crop.resize((94, 96), Image.LANCZOS)
            montage.paste(tile, (col * 96 + 1, row * 100 + 2))
            draw.text((col * 96 + 2, row * 100 + 1), f"{chr(65 + row)}{col + 1} {mem[:10]}", fill=(255, 255, 0))

        print(f"    agree {checked - bad}/{checked}", flush=True)
        stamp = time.strftime("%H%M%S")
        montage.save(out_dir / f"rr_cells_{stamp}.png")
        if not args.watch:
            return 0 if bad == 0 else 2
        time.sleep(max(0.2, args.watch))


if __name__ == "__main__":
    raise SystemExit(main())
