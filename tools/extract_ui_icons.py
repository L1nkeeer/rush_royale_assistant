"""Extract usable monochrome icons from the generated 5x5 icon sheet.

The sheet is a presentation JPEG (white line icons on a dark background, with
grey labels).  This script isolates the largest bright component in every cell,
turns the dark background into alpha, trims the result and writes 128 px and
24 px transparent PNGs plus a review montage.

Usage:
    python tools/extract_ui_icons.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Row-major names for the 5x5 sheet.  The fifth row duplicates the fourth in
# the generated sheet, so it is intentionally skipped.
NAMES = [
    ["record", "pause", "stop", "merge", "summon"],
    ["scan", "mana", "wave", "boss", "alert"],
    ["play", "forward", "loop", "target", "shield"],
    ["link", "network", "energy", "map", "settings"],
]


def extract_cell(cell_bgr: np.ndarray) -> np.ndarray | None:
    """Returns a white RGBA icon cropped from one sheet cell, or None."""
    gray = cv2.cvtColor(cell_bgr, cv2.COLOR_BGR2GRAY)
    mask = (gray > 170).astype(np.uint8)
    if not mask.any():
        return None

    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = []
    cell_h, cell_w = gray.shape[:2]
    for idx in range(1, count):
        x, y, w, h, area = stats[idx]
        # Ignore the grey labels (small, near the bottom) and border noise.
        if area < 18 or w < 4 or h < 4:
            continue
        if y > cell_h * 0.86:
            continue
        if w > cell_w * 0.95 or h > cell_h * 0.95:
            continue
        boxes.append((x, y, w, h))

    if not boxes:
        return None
    # Several icons (scan/summon) consist of separate strokes: use the union of
    # every significant component so no bracket is cropped away.
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    w = x1 - x0
    h = y1 - y0
    pad = 8
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(cell_w, x1 + pad)
    y1 = min(cell_h, y1 + pad)
    crop = cell_bgr[y0:y1, x0:x1]
    crop_gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)

    # Dark background -> transparent, bright strokes -> opaque, soft edges kept.
    alpha = np.clip((crop_gray - 28.0) / (190.0 - 28.0), 0.0, 1.0)
    alpha = np.power(alpha, 0.85)
    rgba = np.zeros((crop.shape[0], crop.shape[1], 4), dtype=np.uint8)
    rgba[:, :, :3] = 255
    rgba[:, :, 3] = (alpha * 255.0).astype(np.uint8)

    # Trim fully transparent margins, then centre on a square canvas.
    ys, xs = np.nonzero(rgba[:, :, 3] > 8)
    if len(ys) == 0:
        return None
    top, bottom = int(ys.min()), int(ys.max()) + 1
    left, right = int(xs.min()), int(xs.max()) + 1
    rgba = rgba[top:bottom, left:right]
    side = max(rgba.shape[0], rgba.shape[1])
    margin = max(2, int(side * 0.10))
    canvas = np.zeros((side + 2 * margin, side + 2 * margin, 4), dtype=np.uint8)
    oy = (canvas.shape[0] - rgba.shape[0]) // 2
    ox = (canvas.shape[1] - rgba.shape[1]) // 2
    canvas[oy : oy + rgba.shape[0], ox : ox + rgba.shape[1]] = rgba
    return canvas


def save_icon(rgba: np.ndarray, name: str, out_dir: Path) -> tuple[int, int]:
    img = cv2.cvtColor(rgba, cv2.COLOR_BGRA2RGBA)
    big = cv2.resize(img, (128, 128), interpolation=cv2.INTER_AREA)
    small = cv2.resize(img, (24, 24), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out_dir / f"icon_{name}.png"), cv2.cvtColor(big, cv2.COLOR_RGBA2BGRA))
    cv2.imwrite(str(out_dir / f"icon_{name}_24.png"), cv2.cvtColor(small, cv2.COLOR_RGBA2BGRA))
    return img.shape[1], img.shape[0]


def build_montage(icons: dict[str, np.ndarray], out_path: Path) -> None:
    tile = 128
    pad = 16
    cols = 5
    rows = (len(icons) + cols - 1) // cols
    width = cols * (tile + pad) + pad
    height = rows * (tile + pad + 18) + pad
    canvas = np.full((height, width, 3), 18, dtype=np.uint8)
    for idx, (name, rgba) in enumerate(icons.items()):
        r, c = divmod(idx, cols)
        x = pad + c * (tile + pad)
        y = pad + r * (tile + pad + 18)
        icon = cv2.resize(rgba, (tile, tile), interpolation=cv2.INTER_AREA)
        alpha = icon[:, :, 3:4].astype(np.float32) / 255.0
        rgb = icon[:, :, :3].astype(np.float32)
        region = canvas[y : y + tile, x : x + tile].astype(np.float32)
        canvas[y : y + tile, x : x + tile] = (rgb * alpha + region * (1 - alpha)).astype(np.uint8)
        cv2.putText(canvas, name, (x, y + tile + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), canvas)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", default=str(PROJECT_ROOT / "assets" / "ui" / "reference" / "icons_sheet.jpg"))
    parser.add_argument("--out", default=str(PROJECT_ROOT / "assets" / "ui" / "icons"))
    parser.add_argument("--montage", default=str(PROJECT_ROOT / "debug" / "icons_preview.png"))
    args = parser.parse_args()

    sheet = cv2.imread(args.sheet, cv2.IMREAD_COLOR)
    if sheet is None:
        print(f"Sheet not found: {args.sheet}")
        return 1
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    height, width = sheet.shape[:2]
    cell_w = width / 5.0
    cell_h = height / 5.0
    icons: dict[str, np.ndarray] = {}
    for row, names in enumerate(NAMES):
        for col, name in enumerate(names):
            x0 = int(col * cell_w)
            y0 = int(row * cell_h)
            cell = sheet[y0 : int(y0 + cell_h), x0 : int(x0 + cell_w)]
            rgba = extract_cell(cell)
            if rgba is None:
                print(f"  MISS  {name}")
                continue
            icons[name] = rgba
            w, h = save_icon(rgba, name, out_dir)
            print(f"  OK    {name:9s} trimmed {w}x{h}")

    build_montage(icons, Path(args.montage))
    print(f"icons: {len(icons)} -> {out_dir}")
    print(f"montage: {args.montage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
