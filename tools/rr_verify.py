"""Side-by-side check of the memory board against what is on screen.

    python tools/rr_verify.py                # one board read + window capture
    python tools/rr_verify.py --watch 0.5    # keep checking

The capture is taken before and after the read; if the two frames differ the
game moved under us and the comparison is not trustworthy, which the tool says
out loud instead of pretending. Everything is read-only.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import hashlib
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.board_reader import BoardMemory  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402


def find_window(title: str) -> int:
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value.strip() == title:
            found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return found[0] if found else 0


def capture(hwnd: int):
    from PIL import Image

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    hdc = user32.GetWindowDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
    gdi32.SelectObject(memdc, bmp)
    user32.PrintWindow(hwnd, memdc, 2)

    class BitmapInfo(ctypes.Structure):
        _fields_ = [
            ("biSize", wt.DWORD),
            ("biWidth", wt.LONG),
            ("biHeight", wt.LONG),
            ("biPlanes", wt.WORD),
            ("biBitCount", wt.WORD),
            ("biCompression", wt.DWORD),
            ("biSizeImage", wt.DWORD),
            ("biXPelsPerMeter", wt.LONG),
            ("biYPelsPerMeter", wt.LONG),
            ("biClrUsed", wt.DWORD),
            ("biClrImportant", wt.DWORD),
            ("colors", wt.DWORD * 3),
        ]

    info = BitmapInfo()
    info.biSize = 40
    info.biWidth = width
    info.biHeight = -height
    info.biPlanes = 1
    info.biBitCount = 32
    buffer = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memdc, bmp, 0, height, buffer, ctypes.byref(info), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(hwnd, hdc)
    return Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")


def crop_board(image, calibration_path: Path):
    """Cut the calibrated board out of a frame, at 4x."""
    import json

    from PIL import Image  # noqa: F401

    cfg = json.loads(calibration_path.read_text(encoding="utf-8"))
    cal = cfg.get("calibration") or cfg
    left = float(cal.get("board_top_left_x", 0.178)) * image.width
    top = float(cal.get("board_top_left_y", 0.588)) * image.height
    width = float(cal.get("board_width", 0.651)) * image.width
    height = float(cal.get("board_height", 0.23)) * image.height
    box = (int(left), int(top), int(left + width), int(top + height))
    crop = image.crop(box)
    return crop.resize((crop.width * 4, crop.height * 4))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(ROOT / "memory" / "offsets.json"))
    parser.add_argument("--calibration", default=str(ROOT / "config.json"))
    parser.add_argument("--window", default="Rush Royale")
    parser.add_argument("--out", default=str(Path.home() / "AppData" / "Local" / "Temp" / "opencode"))
    parser.add_argument("--watch", type=float, default=0.0, help="repeat every N seconds")
    args = parser.parse_args()

    try:
        bm = BoardMemory(Path(args.config), proc=Process.by_name(["WinRR.exe"]))
        bm.connect()
    except (ProcessError, OSError, ValueError, KeyError) as exc:
        print(f"[-] {exc}")
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    hwnd = find_window(args.window)

    while True:
        stamp = time.strftime("%H%M%S")
        before = capture(hwnd) if hwnd else None
        t0 = time.perf_counter()
        units = bm.read_units()
        elapsed = (time.perf_counter() - t0) * 1000.0
        after = capture(hwnd) if hwnd else None

        stable = ""
        if before is not None and after is not None:
            same = hashlib.md5(before.tobytes()).digest() == hashlib.md5(after.tobytes()).digest()
            stable = "static" if same else "CHANGED during read"
        print(
            f"[{stamp}] last_ok={bm.last_ok} units={len(units)} read={elapsed:.1f} ms {stable}",
            flush=True,
        )
        for group in bm.groups():
            print(
                f"    {group.label():<62} linked={group.linked} live={bm._live_cells(group)}",
                flush=True,
            )
        # Grid size comes from the memory offsets; a hardcoded 3x5 crashed with
        # IndexError on any 4-row board and silently dropped units otherwise.
        rows = max(1, int(bm.cfg.get("grid_rows", 3) or 3))
        cols = max(1, int(bm.cfg.get("grid_cols", 5) or 5))
        grid = [[None] * cols for _ in range(rows)]
        out_of_range = 0
        for unit in units:
            if 0 <= unit.row < rows and 0 <= unit.column < cols:
                grid[unit.row][unit.column] = unit
            else:
                out_of_range += 1
        if out_of_range:
            print(
                f"    [!] {out_of_range} unit(s) outside the {rows}x{cols} grid",
                flush=True,
            )
        for r in range(rows):
            cells = []
            for c in range(cols):
                unit = grid[r][c]
                label = f"{chr(65 + r)}{c + 1}: " + (f"{unit.type_id} r{unit.rank}" if unit else "---")
                cells.append(f"{label:<22}")
            print("    " + "".join(cells), flush=True)

        if before is not None:
            full = out_dir / f"rr_{stamp}.png"
            before.save(full)
            crop_board(before, Path(args.calibration)).save(out_dir / f"rr_{stamp}_board.png")
            print(f"    captured {full}", flush=True)

        if not args.watch:
            return 0
        time.sleep(max(0.2, args.watch))


if __name__ == "__main__":
    raise SystemExit(main())
