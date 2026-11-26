"""
3D Spinning Monochrome ASCII Skull Startup Animation for Rush Royale AI Assistant.
Plays 60 pre-rasterized Gouraud-shaded frames of a real 3D anatomical skull mesh
matching the classic skull54.png monochrome hacker aesthetic.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
from typing import Dict, List, Tuple

from app.skull_frames import SKULL_FRAMES

_RESET = "\033[0m"
_HIDE_CURSOR = "\033[?25l"
_SHOW_CURSOR = "\033[?25h"

_CHAR_SHADE: Dict[str, int] = {
    ".": 115,
    ",": 128,
    ":": 145,
    ";": 162,
    "i": 180,
    "?": 196,
    "7": 212,
    "L": 225,
    "S": 236,
    "d": 244,
    "$": 251,
    "%": 255,
}

SIDE_LOGO: List[str] = [
    "",
    r"  ___ _   _ ___ _  _   ___  _____   ___   _    ___ ",
    r" | _ \ | | / __| || | | _ \/ _ \ \ / /_\ | |  | __|",
    r" |   / |_| \__ \ __ | |   / (_) \ V / _ \| |__| _| ",
    r" |_|_\\___/|___/_||_| |_|_\\___/ |_/_/ \_\____|___|",
    r" --------------------------------------------------",
    r"  TACTICAL AI  //  MEMORY + RUST + ESP + LEARNER",
    "",
]

_BOOT_STEPS: List[Tuple[int, str]] = [
    (20, "KERNEL & MEMORY OFFSETS"),
    (40, "RR_CORE RUST EXPECTIMAX"),
    (60, "DXGI CAPTURE & VISION"),
    (82, "IMITATION POLICY ENGINE"),
    (100, "TACTICAL ESP OVERLAY"),
]


def _enable_windows_ansi() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        if not handle or handle == -1:
            return False
        mode = ctypes.c_ulong()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if not (mode.value & 0x0004):
            if not kernel32.SetConsoleMode(handle, mode.value | 0x0004):
                return False
        return True
    except Exception:
        return False


def _supports_unicode() -> bool:
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    return "utf" in enc


def _fg(r: int, g: int, b: int) -> str:
    return f"\033[38;2;{max(0, min(255, r))};{max(0, min(255, g))};{max(0, min(255, b))}m"


def render_skull_frame(
    frame_idx: int = -1,
    progress_pct: int = 100,
    stage_idx: int = len(_BOOT_STEPS) - 1,
    spin_tick: int = 0,
    use_unicode: bool = True,
) -> str:
    """Renders one TrueColor monochrome frame from the 60-frame 3D skull sequence."""
    skull_lines = SKULL_FRAMES[frame_idx % len(SKULL_FRAMES)]
    term_cols = shutil.get_terminal_size((120, 30)).columns
    show_side = term_cols >= 115
    fill_ch = "█" if use_unicode else "="
    empty_ch = "░" if use_unicode else "-"
    spinner = "|/-\\"[spin_tick % 4]
    white_rgb = (248, 250, 255)
    dim_white_rgb = (165, 172, 186)

    lines_out: List[str] = []
    for r_idx, raw in enumerate(skull_lines):
        buf: List[str] = []
        last_shade: int | None = None
        for ch in raw:
            if ch == " ":
                if last_shade is not None:
                    buf.append(_RESET)
                    last_shade = None
                buf.append(" ")
                continue
            shade = _CHAR_SHADE.get(ch, 220)
            if shade != last_shade:
                buf.append(_fg(shade, shade, min(255, shade + 3)))
                last_shade = shade
            buf.append(ch)
        if last_shade is not None:
            buf.append(_RESET)

        if show_side:
            side = ""
            if r_idx < len(SIDE_LOGO):
                if SIDE_LOGO[r_idx]:
                    side = f" {_fg(*white_rgb)}{SIDE_LOGO[r_idx].ljust(51)}{_RESET}"
            elif 9 <= r_idx < 9 + len(_BOOT_STEPS):
                s_i = r_idx - 9
                _, label = _BOOT_STEPS[s_i]
                if progress_pct >= 100 or s_i < stage_idx:
                    txt = f"[OK] {label}".ljust(38)
                    side = f"   {_fg(*white_rgb)}{txt}{_RESET}"
                elif s_i == stage_idx:
                    txt = f"[{spinner}]  {label}...".ljust(38)
                    side = f"   {_fg(*white_rgb)}{txt}{_RESET}"
                else:
                    txt = f"[..] {label}".ljust(38)
                    side = f"   {_fg(*dim_white_rgb)}{txt}{_RESET}"
            elif r_idx == 16:
                bar_w = 30
                filled = int(round((max(0, min(100, progress_pct)) / 100.0) * bar_w))
                bar = f"{_fg(*white_rgb)}{fill_ch * filled}{_fg(75, 82, 96)}{empty_ch * (bar_w - filled)}{_RESET}"
                side = f"   {_fg(*dim_white_rgb)}[{_RESET}{bar}{_fg(*dim_white_rgb)}]{_RESET} {_fg(*white_rgb)}{progress_pct:3d}%{_RESET}"
            elif r_idx == 18:
                status_txt = "SYSTEM ONLINE // READY" if progress_pct >= 100 else "INITIALIZING 3D ENGINE..."
                side = f"   {_fg(*white_rgb)}{status_txt.ljust(38)}{_RESET}"
            buf.append(side)

        lines_out.append("".join(buf))

    if not show_side:
        bar_w = 34
        filled = int(round((max(0, min(100, progress_pct)) / 100.0) * bar_w))
        bar = f"{_fg(*white_rgb)}{fill_ch * filled}{_fg(75, 82, 96)}{empty_ch * (bar_w - filled)}{_RESET}"
        _, cur_label = _BOOT_STEPS[min(stage_idx, len(_BOOT_STEPS) - 1)]
        lines_out.append(
            f"  {_fg(*dim_white_rgb)}[{_RESET}{bar}{_fg(*dim_white_rgb)}]{_RESET} {_fg(*white_rgb)}{progress_pct:3d}%  {cur_label.ljust(30)}{_RESET}"
        )

    return "\n".join(lines_out)


def play_startup_animation(enabled: bool = True, duration_scale: float = 1.0) -> None:
    """Plays the 60-frame 3D spinning skull animation in the console."""
    if not enabled or sys.stdout is None:
        return
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    is_tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
    ansi_ok = is_tty and _enable_windows_ansi()
    use_unicode = _supports_unicode()

    if not ansi_ok:
        try:
            plain = render_skull_frame(frame_idx=-1, progress_pct=100, use_unicode=False)
            sys.stdout.write(re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", plain) + "\n\n")
            sys.stdout.flush()
        except Exception:
            pass
        return

    total_frames = len(SKULL_FRAMES)
    target_frame_sec = 0.036 * duration_scale  # ~28 FPS (~2.15 sec full 360° spin)
    try:
        sys.stdout.write(_HIDE_CURSOR + "\033[2J\033[H")
        sys.stdout.flush()

        for f in range(total_frames):
            t_start = time.perf_counter()
            u = f / float(max(1, total_frames - 1))
            pct = 100 if u >= 0.96 else int(round(6 + 94 * u))
            stage_idx = min(len(_BOOT_STEPS) - 1, int(u * len(_BOOT_STEPS)))

            frame_str = render_skull_frame(
                frame_idx=f,
                progress_pct=pct,
                stage_idx=stage_idx,
                spin_tick=f,
                use_unicode=use_unicode,
            )
            sys.stdout.write("\033[H" + frame_str)
            sys.stdout.flush()

            elapsed = time.perf_counter() - t_start
            rem = target_frame_sec - elapsed
            if rem > 0:
                time.sleep(rem)

        sys.stdout.write("\n\n")
        sys.stdout.flush()
    except Exception:
        pass
    finally:
        try:
            sys.stdout.write(_SHOW_CURSOR)
            sys.stdout.flush()
        except Exception:
            pass
