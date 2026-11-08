"""
Humanized Auto-Merge Controller for Rush Royale.
Executes mouse drag-and-drop actions between board cells using:
1. Cubic Bezier curves with natural human-like lateral curvature.
2. Elapsed-time (perf_counter) velocity profiles (Smoothstep acceleration / deceleration).
3. Micro-jitter and randomized hesitation delays.
4. Intra-cell randomized landing targets (never clicks exact pixel center).
5. Comprehensive safety guardrails:
   - DPI-awareness (Per-Monitor V2) to prevent coordinate shifts at 125%/150% scaling.
   - Foreground and occlusion checks (GetForegroundWindow, WindowFromPoint).
   - Panic key listener (F10 global, ESC in-game) with abort Event.
   - SendInput API with automatic mouse_event fallback and ctypes argtypes on 64-bit.
   - Guaranteed mouse-release via global tracking and atexit handler.
   - Strict cell regex validation (re.fullmatch).
"""

from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
import logging
import math
import os
import random
import re
import threading
import time
from typing import Any, Callable, List, Optional, Tuple

logger = logging.getLogger("AutoMergeController")

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    import win32api
    import win32con
    import win32gui

    try:
        from vision.screen_capture import attach_windows_desktop_station
    except Exception:
        attach_windows_desktop_station = lambda: False

    _desktop_attached_threads: set[int] = set()
    _attach_lock: threading.Lock = threading.Lock()

    def key_name_to_vk(key_name: str) -> Optional[int]:
        """Converts a key label (e.g. 'F9', 'Space', 'Esc', 'Q') to a Windows virtual key code."""
        name = (key_name or "").strip().upper()
        if not name:
            return None
        if name.startswith("F") and name[1:].isdigit():
            num = int(name[1:])
            if 1 <= num <= 24:
                return 0x70 + (num - 1)
        if name in ("ESC", "ESCAPE"):
            return 0x1B
        if name == "SPACE":
            return 0x20
        if name in ("TAB",):
            return 0x09
        if len(name) == 1 and ("A" <= name <= "Z" or "0" <= name <= "9"):
            return ord(name)
        return None

    def _ensure_desktop_attached() -> None:
        """Attaches current thread to desktop window station at most once per thread."""
        tid = threading.get_ident()
        if tid not in _desktop_attached_threads:
            with _attach_lock:
                if tid not in _desktop_attached_threads:
                    try:
                        attach_windows_desktop_station()
                    except Exception:
                        pass
                    _desktop_attached_threads.add(tid)

    user32 = ctypes.windll.user32

    # Prevent 64-bit handle truncation by defining explicit ctypes argtypes/restype
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user32.SetCursorPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware.argtypes = []
        user32.SetProcessDPIAware.restype = wintypes.BOOL
    except Exception:
        pass

    def init_platform() -> bool:
        """Initializes platform settings (DPI awareness). Safe to call multiple times."""
        if not IS_WINDOWS:
            return True
        # Per-Monitor V2 (Windows 10 1703+)
        try:
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return True
            err = ctypes.get_last_error()
            if err == 5:  # ERROR_ACCESS_DENIED: already set by manifest or Qt
                return True
        except Exception:
            pass

        # Per-Monitor (Windows 8.1+)
        try:
            shcore = ctypes.windll.shcore
            shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
            shcore.SetProcessDpiAwareness.restype = ctypes.c_long
            hr = shcore.SetProcessDpiAwareness(2)
            if hr == 0 or hr == -2147024891:  # S_OK or E_ACCESSDENIED
                return True
        except Exception:
            pass

        # System DPI Aware (Windows Vista+)
        try:
            return bool(user32.SetProcessDPIAware())
        except Exception:
            return False

    def _init_dpi_awareness() -> None:
        init_platform()

    _init_dpi_awareness()

else:
    def init_platform() -> bool:
        return True

    def _ensure_desktop_attached() -> None:
        pass


class _TimerResolution:
    """Scoped 1ms timer resolution context manager on Windows."""

    def __enter__(self):
        if IS_WINDOWS:
            try:
                ctypes.windll.winmm.timeBeginPeriod(1)
            except Exception:
                pass
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if IS_WINDOWS:
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:
                pass


# Modern SendInput Win32 structures
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else wintypes.DWORD),
    ]


class INPUT(ctypes.Structure):
    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]

    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_union", _INPUT_UNION),
    ]


INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

CELL_REGEX = re.compile(r"^[A-C][1-5]$")


class HumanMouseController:
    """Simulates realistic human-like mouse cursor motion and clicks on Windows."""

    _shutting_down: bool = False
    _is_left_down: bool = False
    _btn_lock: threading.Lock = threading.Lock()

    @staticmethod
    def get_cursor_pos() -> Tuple[int, int]:
        if not IS_WINDOWS:
            return 0, 0
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
        return 0, 0

    @staticmethod
    def set_cursor_pos(x: int, y: int) -> bool:
        if IS_WINDOWS:
            res = user32.SetCursorPos(int(x), int(y))
            return bool(res)
        return False

    @classmethod
    def mouse_down(cls) -> None:
        with cls._btn_lock:
            if cls._shutting_down:
                logger.warning("mouse_down rejected during application shutdown")
                return
            if cls._is_left_down:
                return
            if IS_WINDOWS:
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi.dwFlags = MOUSEEVENTF_LEFTDOWN
                res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
                if res != 1:
                    err = ctypes.get_last_error()
                    logger.warning(
                        "SendInput MOUSEEVENTF_LEFTDOWN failed (res=%d, err=%d), attempting fallback",
                        res,
                        err,
                    )
                    try:
                        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    except Exception:
                        logger.error("mouse_event fallback failed for LEFTDOWN", exc_info=True)
            cls._is_left_down = True

    @classmethod
    def mouse_up(cls) -> None:
        with cls._btn_lock:
            if not cls._is_left_down:
                return
            if IS_WINDOWS:
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi.dwFlags = MOUSEEVENTF_LEFTUP
                res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
                if res == 1:
                    cls._is_left_down = False
                else:
                    err = ctypes.get_last_error()
                    logger.warning(
                        "SendInput MOUSEEVENTF_LEFTUP failed (res=%d, err=%d), attempting fallback",
                        res,
                        err,
                    )
                    try:
                        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                        cls._is_left_down = False
                    except Exception:
                        logger.error("mouse_event fallback failed for LEFTUP", exc_info=True)
            else:
                cls._is_left_down = False

    @classmethod
    def release_if_pressed(cls) -> None:
        """Safely releases left mouse button only if currently held down."""
        cls.mouse_up()

    @staticmethod
    def _interruptible_sleep(
        duration: float,
        stop_check: Optional[Callable[[], bool]] = None,
        step: float = 0.01,
    ) -> bool:
        """Sleeps in small steps, checking stop_check. Returns False if aborted, True if completed."""
        if duration <= 0:
            return True
        deadline = time.perf_counter() + duration
        while True:
            if stop_check and stop_check():
                return False
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            time.sleep(min(remaining, step))
        return True

    @classmethod
    def generate_human_path(
        cls,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        steps: int = 20,
    ) -> List[Tuple[int, int]]:
        """
        Generates human-like trajectory using Cubic Bezier with slight lateral curvature,
        smooth acceleration/deceleration, and minor micro-jitter.
        """
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy)

        if dist < 2:
            return [(x1, y1), (x2, y2)]

        # Perpendicular normal vector
        nx = -dy / dist
        ny = dx / dist

        # Human hands naturally curve slightly in one direction (6% - 14% deviation)
        side = random.choice([-1, 1])
        curvature = random.uniform(0.06, 0.14) * dist * side

        # Two control points for Cubic Bezier
        c1x = x1 + dx * random.uniform(0.25, 0.40) + nx * curvature * random.uniform(0.8, 1.2)
        c1y = y1 + dy * random.uniform(0.25, 0.40) + ny * curvature * random.uniform(0.8, 1.2)

        c2x = x1 + dx * random.uniform(0.60, 0.75) + nx * curvature * random.uniform(0.6, 1.0)
        c2y = y1 + dy * random.uniform(0.60, 0.75) + ny * curvature * random.uniform(0.6, 1.0)

        points: List[Tuple[int, int]] = []
        for i in range(steps + 1):
            t = i / float(steps)
            # Smoothstep easing (ease-in and ease-out)
            te = 3.0 * (t ** 2) - 2.0 * (t ** 3)

            # Cubic Bezier calculation
            u = 1.0 - te
            px = (u ** 3) * x1 + 3.0 * (u ** 2) * te * c1x + 3.0 * u * (te ** 2) * c2x + (te ** 3) * x2
            py = (u ** 3) * y1 + 3.0 * (u ** 2) * te * c1y + 3.0 * u * (te ** 2) * c2y + (te ** 3) * y2

            # Micro-jitter proportional to mid-motion
            if 0 < i < steps:
                jitter_env = 4.0 * t * (1.0 - t)
                px += random.uniform(-0.8, 0.8) * jitter_env
                py += random.uniform(-0.8, 0.8) * jitter_env

            points.append((int(round(px)), int(round(py))))

        return points

    @classmethod
    def move_smooth(
        cls,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        duration: Optional[float] = None,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """
        Moves cursor along human curve driven by continuous elapsed time (perf_counter).
        Guarantees exact duration regardless of Windows timer resolution.
        """
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy)

        if dist < 2:
            cls.set_cursor_pos(x2, y2)
            return True

        total_time = duration if duration is not None else random.uniform(0.12, 0.22)
        total_time = max(0.04, total_time)

        # Lateral curvature
        nx = -dy / dist
        ny = dx / dist
        side = random.choice([-1, 1])
        curvature = random.uniform(0.06, 0.14) * dist * side

        c1x = x1 + dx * random.uniform(0.25, 0.40) + nx * curvature * random.uniform(0.8, 1.2)
        c1y = y1 + dy * random.uniform(0.25, 0.40) + ny * curvature * random.uniform(0.8, 1.2)
        c2x = x1 + dx * random.uniform(0.60, 0.75) + nx * curvature * random.uniform(0.6, 1.0)
        c2y = y1 + dy * random.uniform(0.60, 0.75) + ny * curvature * random.uniform(0.6, 1.0)

        t0 = time.perf_counter()
        last_check_t = 0.0
        while True:
            now = time.perf_counter()
            # Throttle stop_check calls to at most once per 15ms to avoid Win32 message queue flooding
            if stop_check and (now - last_check_t >= 0.015):
                last_check_t = now
                if stop_check():
                    return False

            progress = (now - t0) / total_time
            if progress >= 1.0:
                break

            # Smoothstep easing
            te = 3.0 * (progress ** 2) - 2.0 * (progress ** 3)
            u = 1.0 - te

            px = (u ** 3) * x1 + 3.0 * (u ** 2) * te * c1x + 3.0 * u * (te ** 2) * c2x + (te ** 3) * x2
            py = (u ** 3) * y1 + 3.0 * (u ** 2) * te * c1y + 3.0 * u * (te ** 2) * c2y + (te ** 3) * y2

            # Micro-jitter peaks at midpoint, 0 at endpoints
            jitter_env = 4.0 * progress * (1.0 - progress)
            px += random.uniform(-0.8, 0.8) * jitter_env
            py += random.uniform(-0.8, 0.8) * jitter_env

            cls.set_cursor_pos(int(round(px)), int(round(py)))
            time.sleep(0.001)

        cls.set_cursor_pos(x2, y2)
        return True

    @classmethod
    def drag_and_drop(
        cls,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """
        Executes a human-like drag-and-drop from (x1, y1) to (x2, y2).
        Guarantees mouse button release in finally block and prevents jump artifacts.
        """
        if not IS_WINDOWS:
            return False

        pressed = False
        try:
            cur_x, cur_y = cls.get_cursor_pos()
            # 1. Smooth approach to source cell without jump
            dist_to_src = math.hypot(x1 - cur_x, y1 - cur_y)
            if dist_to_src > 3:
                approach_dur = random.uniform(0.10, 0.18) if dist_to_src > 30 else 0.05
                if not cls.move_smooth(cur_x, cur_y, x1, y1, duration=approach_dur, stop_check=stop_check):
                    return False
            else:
                cls.set_cursor_pos(x1, y1)

            if stop_check and stop_check():
                return False

            # 2. Brief human hesitation before pressing down
            if not cls._interruptible_sleep(random.uniform(0.035, 0.075), stop_check=stop_check):
                return False

            # 3. Press left mouse button
            cls.mouse_down()
            pressed = True

            # 4. Small drag-start hold delay (allows UI to register drag gesture)
            if not cls._interruptible_sleep(random.uniform(0.05, 0.10), stop_check=stop_check):
                return False

            if stop_check and stop_check():
                return False

            # 5. Smooth drag along Bezier path from (x1, y1) to (x2, y2)
            drag_duration = random.uniform(0.18, 0.32)
            if not cls.move_smooth(x1, y1, x2, y2, duration=drag_duration, stop_check=stop_check):
                return False

            # 6. Settle pause over target cell before releasing
            if not cls._interruptible_sleep(random.uniform(0.04, 0.08), stop_check=stop_check):
                return False

            # 7. Release left mouse button
            cls.mouse_up()
            pressed = False
            return True

        finally:
            if pressed:
                # The drag was interrupted mid-path.  Releasing right there can
                # drop the pawn on whatever cell the cursor happens to be over -
                # if it holds the same unit the game counts a merge nobody asked
                # for.  Return to the source cell first: dropping a pawn on its
                # own cell is a cancel, not a merge.
                try:
                    cls.set_cursor_pos(x1, y1)
                except Exception:
                    logger.debug("Could not return the cursor to the drag source", exc_info=True)
            cls.release_if_pressed()

    @classmethod
    def click_at(
        cls,
        x: int,
        y: int,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """
        Executes a human-like mouse click at (x, y).
        Approaches smoothly with micro-jitter, pauses, clicks, and releases.
        """
        if not IS_WINDOWS:
            return False

        try:
            cur_x, cur_y = cls.get_cursor_pos()
            dist = math.hypot(x - cur_x, y - cur_y)
            if dist > 3:
                approach_dur = random.uniform(0.12, 0.22) if dist > 30 else 0.06
                if not cls.move_smooth(cur_x, cur_y, x, y, duration=approach_dur, stop_check=stop_check):
                    return False
            else:
                cls.set_cursor_pos(x, y)

            if stop_check and stop_check():
                return False

            # Natural hesitation before pressing down
            if not cls._interruptible_sleep(random.uniform(0.035, 0.070), stop_check=stop_check):
                return False

            cls.mouse_down()

            # Click hold duration
            if not cls._interruptible_sleep(random.uniform(0.045, 0.080), stop_check=stop_check):
                return False

            cls.mouse_up()

            # Post-click settle pause
            if not cls._interruptible_sleep(random.uniform(0.030, 0.060), stop_check=stop_check):
                return False
            return True
        finally:
            cls.release_if_pressed()


def _on_exit_cleanup() -> None:
    HumanMouseController._shutting_down = True
    HumanMouseController.release_if_pressed()


# Register cleanup at exit so no stuck mouse buttons ever occur
atexit.register(_on_exit_cleanup)


class AutoMergeController:
    """Coordinates automated pawn merging with security gating, cooldowns, and panic hooks."""

    def __init__(self, cooldown_seconds: float = 1.1, min_confidence_pct: int = 60):
        self.enabled: bool = False
        self.is_executing: bool = False
        self.cooldown_seconds: float = cooldown_seconds
        self.min_confidence_pct: int = min_confidence_pct
        self.last_merge_time: float = 0.0
        self.total_merges_executed: int = 0
        self.last_status: str = "IDLE"
        self._lock = threading.RLock()
        self._worker_thread: Optional[threading.Thread] = None
        self._abort_event = threading.Event()
        # Set by emergency_stop and cleared only by enable(): a panic must not
        # be undone by the next queued action.
        self._stop_latch = threading.Event()
        # One-shot abort generation.  `disable()` bumps it so the drag that is
        # already running stops, but the *next* explicit action (F8/Space in
        # SEMI-AUTO/MANUAL) captures the new value and runs normally.  A plain
        # Event cannot express that: it stays set until enable(), which made
        # manual actions die with "ABORTED" after any mode switch.
        self._abort_generation: int = 0
        self.is_executing_since: float = 0.0
        # (source, target, pair signature, stamp): the same pair may not be
        # dragged twice while its two cells still look unchanged.
        self._last_merge_signature: Optional[Tuple[str, str, str, float]] = None
        self._pending_merge_signature: Optional[Tuple[str, str, str, float]] = None
        # How long an unchanged pair stays blocked.
        #
        # Measured on the live 2026-10-30 session.  The log stamps seconds, so
        # a repeat logged as "2 s apart" really happened 2.0-2.9 s later; the
        # same-pair cluster sits in that bucket (571 of 1066 repeats).
        #
        # That bucket is the board lag: the memory reader still shows the
        # pre-merge board for ~2-3 s after the click.  A 1.2 s window expired
        # *inside* the lag and the pair was dragged again the moment the
        # recommendation was re-emitted - the "it merges the same thing twice"
        # report.  Covering the whole bucket needs 3.0 s; 2.5 s only reaches
        # the middle of it (43 % of repeats against 70 %).
        #
        # A longer window is safe because it only applies while the two cells'
        # signature is unchanged: the moment a real merge lands, the signature
        # differs and the pair is released immediately.  A drag that genuinely
        # failed is retried after 3 s instead of 1.2 s, which is still far
        # below the 10 Hz poll that would be needed to notice it sooner.
        self.repeat_guard_seconds: float = 3.0

        self.summon_cooldown_seconds: float = 1.0
        self.last_summon_time: float = 0.0
        self.total_summons_executed: int = 0
        self.auto_summon_enabled: bool = True

        # Ability automation.  Readiness is exact (memory), the cooldown is a
        # floor between clicks so a missed click is retried, not spammed.
        self.hero_ability_cooldown_seconds: float = 1.0
        self.battle_spell_cooldown_seconds: float = 1.0
        self.last_hero_ability_time: float = 0.0
        self.last_battle_spell_time: float = 0.0
        self.total_hero_abilities: int = 0
        self.total_battle_spells: int = 0
        self.auto_hero_ability_enabled: bool = True
        self.auto_battle_spell_enabled: bool = True
        # A summon must cost mana.  If the source keeps reporting the same
        # value across several clicks while the board has free space, the
        # number is stale (a frozen memory field or an OCR value that stopped
        # updating) and further clicks only spam the game.  This is the guard
        # for the 2026-10-28 "summon click (repeated 64x)" loop.
        self._summon_mana_probe: Optional[Tuple[float, int]] = None
        self._summon_mana_attempts: int = 0
        # Number of *successful* clicks that may see the same mana value before
        # the source is declared stale.  The memory reader lags 2-3 s behind the
        # game and a summon costs ~1 s of cooldown, so three legitimate clicks
        # can easily read one old value; four clicks span >= 4 s and clear the
        # lag window.  Keep this >= (memory lag / summon_cooldown_seconds).
        self.max_summons_without_mana_change: int = 4
        # After this much silence the guard lets one probe click through, so a
        # transient OCR freeze does not end summoning for the whole match.  A
        # genuinely frozen source then re-trips it on the next click pair.
        self.mana_probe_reset_seconds: float = 30.0

        # Callbacks
        self.on_merge_started: Optional[Callable[[str, str], None]] = None
        self.on_merge_completed: Optional[Callable[[str, str, bool], None]] = None
        self.on_summon_started: Optional[Callable[[], None]] = None
        self.on_summon_completed: Optional[Callable[[bool], None]] = None
        self.on_ability_started: Optional[Callable[[str], None]] = None
        self.on_ability_completed: Optional[Callable[[str, bool], None]] = None
        self.on_panic_stopped: Optional[Callable[[], None]] = None

        self.target_hwnd: int = 0
        self._panic_listener_running = threading.Event()
        self._panic_listener_thread: Optional[threading.Thread] = None
        self._start_panic_listener()

    def _start_panic_listener(self) -> None:
        if not IS_WINDOWS:
            return
        self._panic_listener_running.set()

        def _loop():
            while self._panic_listener_running.is_set():
                try:
                    thwnd = getattr(self, "target_hwnd", 0)
                    if self.is_panic_key_pressed(thwnd):
                        self.emergency_stop()
                except Exception:
                    pass
                time.sleep(0.015)

        self._panic_listener_thread = threading.Thread(
            target=_loop, daemon=True, name="PanicKeyPoller"
        )
        self._panic_listener_thread.start()

    def shutdown(self) -> None:
        self._panic_listener_running.clear()
        if self._panic_listener_thread and self._panic_listener_thread.is_alive():
            self._panic_listener_thread.join(timeout=0.2)

    def clear_stop_latch(self) -> None:
        """Clears the emergency stop latch without forcing enabled=True."""
        with self._lock:
            self._stop_latch.clear()
            self._abort_event.clear()
            if self.last_status == "EMERGENCY_STOPPED":
                self.last_status = "IDLE" if not self.enabled else "ACTIVE"
        logger.info("Auto-merge controller stop latch cleared")

    def enable(self) -> None:
        with self._lock:
            self._abort_event.clear()
            self._stop_latch.clear()
            self.enabled = True
            self.last_status = "ACTIVE"
        logger.info("Auto-merge controller ENABLED")

    def disable(self) -> None:
        # Stop an in-flight drag, but do not latch: switching to MANUAL must not
        # require F9 before the next explicit F8/Space action works.
        #
        # The generation bump is what stops the drag: an action that started
        # before this call sees a different generation and aborts, while an
        # action started after it captures the new value and proceeds.
        with self._lock:
            self._abort_generation += 1
            self._abort_event.set()
            self.enabled = False
            if self.last_status != "EMERGENCY_STOPPED":
                self.last_status = "DISABLED"
            worker = self._worker_thread

        # If a worker thread is running, let it exit cleanly and return cursor to source.
        # Only force-release from the caller thread if worker is dead or times out.
        if worker is not None and worker.is_alive() and worker != threading.current_thread():
            worker.join(timeout=0.25)

        with self._lock:
            still_executing = self.is_executing

        if still_executing or worker is None:
            HumanMouseController.release_if_pressed()
        logger.info("Auto-merge controller DISABLED")

    def toggle(self) -> bool:
        with self._lock:
            if self.enabled:
                self.disable()
            else:
                self.enable()
            return self.enabled

    def emergency_stop(self) -> None:
        """Instantly signals abort, disables controller, and releases mouse safely."""
        with self._lock:
            already = self._stop_latch.is_set()
            self._abort_generation += 1
            self._abort_event.set()
            self._stop_latch.set()
            self.enabled = False
            self.last_status = "EMERGENCY_STOPPED"
            worker = self._worker_thread

        if already:
            # F10/ESC is polled every 50 ms from the GUI; a held key must not
            # repeat the release + callback + warning 20 times per second.
            return

        cur_thread = threading.current_thread()
        if worker is not None and worker.is_alive() and worker != cur_thread:
            worker.join(timeout=0.25)

        with self._lock:
            still_executing = self.is_executing

        if (still_executing or worker is None) and cur_thread != worker:
            HumanMouseController.release_if_pressed()

        logger.warning("Auto-merge EMERGENCY STOP triggered!")
        if self.on_panic_stopped:
            try:
                self.on_panic_stopped()
            except Exception:
                logger.exception("Error in on_panic_stopped callback")

    def poll_panic(self, target_hwnd: Optional[int] = None) -> bool:
        """Polls emergency stop keys and triggers emergency_stop if active."""
        if IS_WINDOWS:
            _ensure_desktop_attached()
        if self.is_panic_key_pressed(target_hwnd):
            self.emergency_stop()
            return True
        return False

    _panic_consecutive_errors: int = 0
    _panic_error_lock: threading.Lock = threading.Lock()
    _custom_panic_vk: int = 0x79  # Default F10

    @classmethod
    def set_panic_key(cls, key_name: str) -> None:
        """Sets the virtual key code for the global panic key."""
        if IS_WINDOWS and "key_name_to_vk" in globals():
            vk = key_name_to_vk(key_name)
            if vk:
                cls._custom_panic_vk = vk

    @classmethod
    def is_panic_key_pressed(cls, target_hwnd: Optional[int] = None) -> bool:
        """
        Checks if emergency stop key is pressed.
        F10 (or configured panic key) is a global panic key anywhere in Windows.
        ESC acts as panic key when Rush Royale or Assistant is foreground.
        """
        if not IS_WINDOWS:
            return False
        try:
            # Global panic key (default F10 or user configured)
            vk = getattr(cls, "_custom_panic_vk", 0x79) or 0x79
            if bool(win32api.GetAsyncKeyState(vk) & 0x8000):
                with cls._panic_error_lock:
                    cls._panic_consecutive_errors = 0
                return True

            # ESC scoped to active game / assistant
            if bool(win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 0x8000):
                fg = win32gui.GetForegroundWindow()
                if fg:
                    if target_hwnd:
                        root_fg = win32gui.GetAncestor(fg, win32con.GA_ROOT)
                        root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT)
                        if root_fg == root_target or fg == target_hwnd:
                            with cls._panic_error_lock:
                                cls._panic_consecutive_errors = 0
                            return True
                    # Also match if foreground is any window of the current process (settings, calibration, etc.)
                    try:
                        fg_pid = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
                        if fg_pid.value == os.getpid():
                            with cls._panic_error_lock:
                                cls._panic_consecutive_errors = 0
                            return True
                    except Exception:
                        pass
                else:
                    with cls._panic_error_lock:
                        cls._panic_consecutive_errors = 0
                    return True
            with cls._panic_error_lock:
                cls._panic_consecutive_errors = 0
            return False
        except Exception as e:
            with cls._panic_error_lock:
                cls._panic_consecutive_errors += 1
                consecutive = cls._panic_consecutive_errors
            if consecutive <= 3 or consecutive % 50 == 0:
                logger.warning("Error checking panic key (consecutive=%d): %s", consecutive, e)
            if consecutive >= 5:
                logger.critical("Repeated errors querying panic key; triggering fail-safe panic!")
                return True
            return False

    @staticmethod
    def parse_cell(cell_label: str) -> Optional[Tuple[int, int]]:
        """Strictly validates and parses cell label (e.g. 'A1'..'C5')."""
        if not cell_label or not isinstance(cell_label, str):
            return None
        label = cell_label.strip().upper()
        if not CELL_REGEX.fullmatch(label):
            return None
        row = ord(label[0]) - ord("A")
        col = int(label[1]) - 1
        return row, col

    def _client_rect(self, target_hwnd: int) -> Optional[Tuple[int, int, int, int]]:
        if not IS_WINDOWS or not target_hwnd or not win32gui.IsWindow(target_hwnd):
            return None
        try:
            pt = wintypes.POINT(0, 0)
            if not user32.ClientToScreen(target_hwnd, ctypes.byref(pt)):
                return None
            rect = wintypes.RECT()
            if not user32.GetClientRect(target_hwnd, ctypes.byref(rect)):
                return None
            return (
                pt.x,
                pt.y,
                max(1, rect.right - rect.left),
                max(1, rect.bottom - rect.top),
            )
        except Exception as e:
            logger.error(f"Could not get window coordinates: {e}")
            return None

    def _client_origin(self, target_hwnd: int) -> Optional[Tuple[int, int]]:
        rect = self._client_rect(target_hwnd)
        if rect is not None:
            return rect[0], rect[1]
        return None

    def _is_action_in_progress(self) -> Tuple[bool, str]:
        """Checks if an action is currently running; safely clears stuck flags only if thread is dead."""
        with self._lock:
            is_executing = self.is_executing
            executing_since = self.is_executing_since
            worker = self._worker_thread

        if not is_executing:
            return False, ""

        now = time.monotonic()
        if (now - executing_since) > 5.0:
            if worker is not None and worker.is_alive():
                logger.warning(
                    "Worker thread %s is still alive after %.1f s; not resetting is_executing",
                    getattr(worker, "name", "unknown"),
                    now - executing_since,
                )
                return True, "Action currently in progress (worker busy)"
            else:
                with self._lock:
                    if self.is_executing and self.is_executing_since == executing_since:
                        self.is_executing = False
                        self._worker_thread = None
                        logger.warning(
                            "Cleared a stuck is_executing flag after %.1f s (no active thread)",
                            now - executing_since,
                        )
                with self._lock:
                    if not self.is_executing:
                        return False, ""

        return True, "Action currently in progress"

    def cell_to_screen_coords(
        self,
        cell_label: str,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        """
        Translates a cell label (e.g. 'A1', 'C5') into absolute screen coordinates.
        Adds subtle intra-cell randomization (never clicks exact center).
        """
        parsed = self.parse_cell(cell_label)
        if parsed is None:
            return None
        row, col = parsed

        # Get client rect in screen coordinates
        rect = self._client_rect(target_hwnd)
        if rect is None:
            return None
        client_x, client_y, client_w, client_h = rect

        # Viewport inside client
        if viewport_offset and len(viewport_offset) == 4:
            vx, vy, vw, vh = viewport_offset
        else:
            vx, vy, vw, vh = 0, 0, client_w, client_h

        # Board normalized coordinates from calibration (supports CalibrationSystem, CalibrationProfile, or BoardCalibration)
        if hasattr(calib, "profile") and hasattr(calib.profile, "board"):
            b_obj = calib.profile.board
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        elif hasattr(calib, "board_roi") and hasattr(calib.board_roi, "x"):
            b_obj = calib.board_roi
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        elif hasattr(calib, "board") and hasattr(calib.board, "x"):
            b_obj = calib.board
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        else:
            bt_x = getattr(calib, "board_top_left_x", 0.178)
            bt_y = getattr(calib, "board_top_left_y", 0.588)
            bw_ratio = getattr(calib, "board_width", 0.651)
            bh_ratio = getattr(calib, "board_height", 0.230)

        # Board pixel rect
        board_x = client_x + vx + int(bt_x * vw)
        board_y = client_y + vy + int(bt_y * vh)
        board_w = int(bw_ratio * vw)
        board_h = int(bh_ratio * vh)

        cell_w = board_w / 5.0
        cell_h = board_h / 3.0

        center_x = board_x + (col + 0.5) * cell_w
        center_y = board_y + (row + 0.5) * cell_h

        # Intra-cell random jitter (+-15% of cell size)
        jitter_max_x = cell_w * 0.15
        jitter_max_y = cell_h * 0.15
        target_x = int(round(center_x + random.uniform(-jitter_max_x, jitter_max_x)))
        target_y = int(round(center_y + random.uniform(-jitter_max_y, jitter_max_y)))

        # Safety clamp strictly inside game client area bounds
        min_x = client_x + 5
        max_x = client_x + client_w - 5
        min_y = client_y + 5
        max_y = client_y + client_h - 5
        target_x = max(min_x, min(max_x, target_x))
        target_y = max(min_y, min(max_y, target_y))

        return target_x, target_y

    @staticmethod
    def is_window_valid(target_hwnd: int, check_foreground: bool = True) -> bool:
        """Verifies window exists, is visible, not minimized, and is in foreground."""
        if not IS_WINDOWS or not target_hwnd:
            return False
        try:
            if not win32gui.IsWindow(target_hwnd):
                return False
            if win32gui.IsIconic(target_hwnd):
                return False
            if not win32gui.IsWindowVisible(target_hwnd):
                return False

            if check_foreground:
                fg_hwnd = win32gui.GetForegroundWindow()
                if not fg_hwnd:
                    return False
                root_fg = win32gui.GetAncestor(fg_hwnd, win32con.GA_ROOT)
                root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT)
                if root_fg != root_target:
                    return False

            return True
        except Exception:
            return False

    @staticmethod
    def is_point_visible_on_window(x: int, y: int, target_hwnd: int) -> bool:
        """Verifies that the pixel at (x, y) belongs to target window and is not obscured."""
        if not IS_WINDOWS or not target_hwnd:
            return True
        try:
            wnd_at_pt = win32gui.WindowFromPoint((int(x), int(y)))
            if not wnd_at_pt:
                return False
            root_at_pt = win32gui.GetAncestor(wnd_at_pt, win32con.GA_ROOT)
            root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT)
            return root_at_pt == root_target
        except Exception:
            return False

    @staticmethod
    def pair_key(src: str, tgt: str) -> Tuple[str, str]:
        """Direction-independent key of the two cells a merge touches.

        Dragging A onto B and B onto A is the *same* merge: one pawn
        disappears, the other ranks up.  The guard used to store the ordered
        pair, so after `B4 -> C1` the reverse `C1 -> B4` was a different key
        and fired immediately, giving the visible ping-pong
        (`A2 -> A4`, `A4 -> A2`, `B3 -> B4`, `B4 -> B3`, ...) on stale board
        snapshots.  Sorting the labels makes both directions one key.
        """
        a, b = str(src).strip().upper(), str(tgt).strip().upper()
        return (a, b) if a <= b else (b, a)

    @staticmethod
    def pair_signature(state: Any, src: str, tgt: str) -> str:
        """Signature of the TWO cells a merge touches, and nothing else.

        The repeat guard used the whole-board signature, so any unrelated
        change (a summon landing on a freed cell, another merge elsewhere)
        re-armed the same pair and the drag fired twice: 69 same-pair repeats
        inside 3 s in the 2026-10-30 match.  Only the two cells involved can
        tell us whether this specific merge has already been applied.

        Cells are emitted in `pair_key` order, so the reverse drag produces
        the identical signature and is caught by the same guard.
        """
        board = getattr(state, "board", None)
        if board is None:
            return ""

        def cell_sig(label: str) -> str:
            cell = board.get_cell_by_label(label)
            if cell is None:
                return f"{label}:missing"
            return (
                f"{label}:{getattr(cell, 'unit_type', '')}:"
                f"{getattr(cell, 'rank', 0)}:{int(bool(getattr(cell, 'occupied', False)))}"
            )

        first, second = AutoMergeController.pair_key(src, tgt)
        return f"{cell_sig(first)}|{cell_sig(second)}"

    @staticmethod
    def _merge_legality(state: Any, src: str, tgt: str, merge_kind: str) -> Tuple[bool, str]:
        """Re-check the move on the board that is about to be clicked.

        `can_merge` used to validate only the label syntax, so a recommendation
        scored on an older snapshot could drag from an empty cell or merge two
        units that no longer match.  Every legality question — direction, rank,
        rank ceiling and the owner vetoes — is answered by the single source of
        truth in ai.merge_policy, re-run here on the freshest board.
        """
        board = getattr(state, "board", None)
        if board is None:
            return False, "No board in state"

        # Lazy import: merge_policy is a pure strategy module; deferring keeps
        # this module importable without pulling in the whole ai package.
        from ai import merge_policy

        view = merge_policy.damage_view_from_state(state)
        danger = float(getattr(state, "danger_level", 0.0) or 0.0)
        verdict = merge_policy.check_merge(board, src, tgt, merge_kind, view, danger=danger)
        return bool(verdict.allowed), verdict.reason

    def can_merge(
        self,
        state: Any,
        recommendation: Any,
        target_hwnd: int,
        ignore_enabled: bool = False,
        check_foreground: bool = True,
    ) -> Tuple[bool, str]:
        """Validates all prerequisites before executing an auto-merge without mutating state."""
        with self._lock:
            enabled = self.enabled
            is_executing = self.is_executing
            executing_since = self.is_executing_since
            last_merge_time = self.last_merge_time
            last_signature = self._last_merge_signature

        if state is None:
            return False, "No game state"

        if not enabled and not ignore_enabled:
            return False, "Auto-merge disabled"

        if self._stop_latch.is_set():
            return False, "Emergency stop latched (F9 to re-enable)"

        # A worker that died before its `finally` (or a thread that never
        # started) must not freeze automation forever.  The reset is re-checked
        # under the lock: a new action may have started between the read above
        # and this block, and clearing *its* flag would let a second drag run
        # in parallel.
        if is_executing and (time.monotonic() - executing_since) > 5.0:
            with self._lock:
                if self.is_executing and self.is_executing_since == executing_since:
                    self.is_executing = False
                    logger.warning(
                        "Cleared a stuck is_executing flag after %.1f s",
                        time.monotonic() - executing_since,
                    )
                is_executing = self.is_executing
        if is_executing:
            return False, "Action currently in progress"

        if self.is_panic_key_pressed(target_hwnd):
            return False, "Emergency stop key active"

        # Check recommendation
        if recommendation is None:
            return False, "No recommendation available"

        action_type = getattr(recommendation, "action_type", None)
        action_val = getattr(action_type, "value", str(action_type))
        if action_val != "MERGE":
            return False, f"Recommendation is not MERGE ({action_val})"

        conf = getattr(recommendation, "confidence_pct", 0)
        if conf < self.min_confidence_pct:
            return False, f"Confidence too low ({conf}% < {self.min_confidence_pct}%)"

        src = getattr(recommendation, "source_cell", None)
        tgt = getattr(recommendation, "target_cell", None)
        # Normalise once here: the guard keys, the legality check and the
        # "same cell" test must all see the same spelling.  "a1" vs "A1 " used
        # to be two different cells, up to dragging a cell onto itself.
        if isinstance(src, str):
            src = src.strip().upper()
        if isinstance(tgt, str):
            tgt = tgt.strip().upper()
        if not src or not tgt or src == tgt:
            return False, f"Invalid source or target cell ({src} -> {tgt})"

        if not self.parse_cell(src) or not self.parse_cell(tgt):
            return False, f"Malformed cell coordinate ({src} -> {tgt})"

        merge_kind = str(getattr(recommendation, "merge_kind", "standard") or "standard")

        # Check screen state
        screen_state = getattr(state, "game_screen_state", "IN_MATCH")
        if screen_state != "IN_MATCH":
            return False, f"Not in active match ({screen_state})"

        # Check state stability
        if not getattr(state, "is_stable", True):
            return False, "Board state is stabilizing"

        legal, why = self._merge_legality(state, src, tgt, merge_kind)
        if not legal:
            return False, why

        # Same pair, same two cells: the previous drag has not been confirmed
        # yet (CV lags behind the animation, memory can miss one tick).  Drag
        # it again and the second click lands on an empty cell.
        #
        # The signature is deliberately the PAIR, not the whole board: keying
        # on the board meant an unrelated summon elsewhere re-armed the exact
        # same merge, which is the "merges the same thing twice" report.
        #
        # The pair is direction-independent (`pair_key`): dragging B onto A
        # after A onto B is the same merge, and treating it as a new key
        # produced the visible ping-pong on stale snapshots.
        signature = self.pair_signature(state, src, tgt)
        now_mono = time.monotonic()
        pair = self.pair_key(src, tgt)
        if (
            last_signature is not None
            and self.pair_key(last_signature[0], last_signature[1]) == pair
            and last_signature[2] == signature
            and (now_mono - last_signature[3]) < self.repeat_guard_seconds
        ):
            return False, "Waiting for the board to confirm the previous merge"

        # Monotonic: a system clock jump must not skip or freeze the cooldown.
        if (now_mono - last_merge_time) < self.cooldown_seconds:
            return False, "Cooldown in progress"

        try:
            window_ok = self.is_window_valid(target_hwnd, check_foreground=check_foreground)
        except TypeError:
            window_ok = self.is_window_valid(target_hwnd)

        if not window_ok:
            return False, "Game window not focused or visible"

        with self._lock:
            self._pending_merge_signature = (src, tgt, signature, now_mono)
        return True, "READY"

    def execute_merge_async(
        self,
        source_cell: str,
        target_cell: str,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
    ) -> bool:
        """
        Launches drag-and-drop in a background thread to prevent Qt UI freezes.
        Returns True if action was initiated.
        """
        # Labels may arrive padded or lower-cased from OCR/UI; the guard keys,
        # the screen lookup and the status text must all agree.
        source_cell = str(source_cell).strip().upper()
        target_cell = str(target_cell).strip().upper()
        pair = self.pair_key(source_cell, target_cell)

        with self._lock:
            if self.is_executing:
                return False
            if self._stop_latch.is_set():
                self.last_status = "ABORTED"
                return False
            # Capture the one-shot abort generation.  A disable()/mode switch
            # that happened *before* this action is already spent; one that
            # happens while it runs bumps the generation and stops the drag.
            generation = self._abort_generation
            self.is_executing = True
            self.is_executing_since = time.monotonic()
            pending = self._pending_merge_signature
            self._pending_merge_signature = None
            # Only arm the repeat guard when the approval belongs to the exact
            # pair being dragged.  A stale approval for A/B used to block A/B
            # while C/D was dragged with no guard at all.
            if pending is not None and self.pair_key(pending[0], pending[1]) != pair:
                pending = None

        try:
            src_coords = self.cell_to_screen_coords(source_cell, target_hwnd, calib, viewport_offset)
            tgt_coords = self.cell_to_screen_coords(target_cell, target_hwnd, calib, viewport_offset)
        except Exception:
            logger.exception("Failed to translate merge cells to screen coordinates")
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False

        if not src_coords or not tgt_coords:
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False

        # Verify target cells are not covered by other windows
        if check_occlusion:
            if not self.is_point_visible_on_window(src_coords[0], src_coords[1], target_hwnd) or \
               not self.is_point_visible_on_window(tgt_coords[0], tgt_coords[1], target_hwnd):
                with self._lock:
                    self.is_executing = False
                    self.last_status = "WINDOW_OBSCURED"
                logger.warning("Auto-merge aborted: target window is obscured by another application")
                return False

        # Arm the repeat guard only now, when the drag is actually about to be
        # sent.  Arming it before the coordinate/occlusion checks blocked the
        # pair for 3 s even though no click had happened.
        if pending is not None:
            with self._lock:
                self._last_merge_signature = pending

        def _stop_check() -> bool:
            if self.is_panic_key_pressed(target_hwnd):
                self.emergency_stop()
                return True
            return (
                self._abort_generation != generation
                or self._stop_latch.is_set()
            )

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
                if self._abort_generation != generation or self._stop_latch.is_set():
                    with self._lock:
                        self.last_status = "ABORTED"
                    return
                logger.info(f"Executing auto-merge: {source_cell} -> {target_cell} ({src_coords} -> {tgt_coords})")
                if self.on_merge_started:
                    try:
                        self.on_merge_started(source_cell, target_cell)
                    except Exception:
                        logger.exception("Error in on_merge_started callback")

                success = HumanMouseController.drag_and_drop(
                    src_coords[0],
                    src_coords[1],
                    tgt_coords[0],
                    tgt_coords[1],
                    stop_check=_stop_check,
                )

                if success:
                    with self._lock:
                        self.total_merges_executed += 1
                        self.last_merge_time = time.monotonic()
                        self.last_status = f"MERGED {source_cell}->{target_cell}"
                        # Restart the repeat-guard window when the DRAG ENDS,
                        # not when `can_merge` approved it.  The stamp used to
                        # be taken before the ~1 s drag, so with a 3.0 s window
                        # the board only had ~2 s to show the merge and the same
                        # pair fired again (measured: `A3 -> B1` at 22:59:37 and
                        # 22:59:40, exactly on the boundary).
                        if self._last_merge_signature is not None:
                            self._last_merge_signature = (
                                self._last_merge_signature[0],
                                self._last_merge_signature[1],
                                self._last_merge_signature[2],
                                time.monotonic(),
                            )
                    logger.info(f"Auto-merge succeeded: {source_cell} -> {target_cell}")
                else:
                    with self._lock:
                        self.last_status = "ABORTED"
                        # Nothing moved: allow the same pair to be retried once
                        # the cooldown expires instead of blocking it as if the
                        # merge had already happened.
                        self._last_merge_signature = None
                    logger.warning("Auto-merge drag aborted")

            except Exception as e:
                with self._lock:
                    self.last_status = f"ERROR: {e}"
                    self._last_merge_signature = None
                logger.error(f"Error during auto-merge: {e}", exc_info=True)
            finally:
                HumanMouseController.release_if_pressed()
                with self._lock:
                    self.is_executing = False
                if self.on_merge_completed:
                    try:
                        self.on_merge_completed(source_cell, target_cell, success)
                    except Exception:
                        logger.exception("Error in on_merge_completed callback")

        worker_thread = threading.Thread(target=_worker, daemon=True, name="AutoMergeWorker")
        worker_thread.start()
        return True

    def summon_to_screen_coords(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        """
        Translates summon button into absolute screen coordinates.
        Adds subtle intra-button randomization (never clicks exact pixel center).
        """
        if not IS_WINDOWS or not target_hwnd or not win32gui.IsWindow(target_hwnd):
            return None

        try:
            pt = wintypes.POINT(0, 0)
            user32.ClientToScreen(target_hwnd, ctypes.byref(pt))
            rect = wintypes.RECT()
            user32.GetClientRect(target_hwnd, ctypes.byref(rect))
            client_x = pt.x
            client_y = pt.y
            client_w = max(1, rect.right - rect.left)
            client_h = max(1, rect.bottom - rect.top)
        except Exception as e:
            logger.error(f"Could not get window coordinates for summon: {e}")
            return None

        if viewport_offset and len(viewport_offset) == 4:
            vx, vy, vw, vh = viewport_offset
        else:
            vx, vy, vw, vh = 0, 0, client_w, client_h

        # The summon button center is located at normalized (0.50, 0.855)
        # calib.summon_roi / profile.summon is (0.525, 0.852, 0.110, 0.040)
        s_roi = None
        if hasattr(calib, "profile") and hasattr(calib.profile, "summon"):
            s_obj = calib.profile.summon
            s_roi = (s_obj.x, s_obj.y, s_obj.w, s_obj.h)
        elif hasattr(calib, "summon") and hasattr(calib.summon, "x"):
            s_obj = calib.summon
            s_roi = (s_obj.x, s_obj.y, s_obj.w, s_obj.h)
        elif hasattr(calib, "summon_roi"):
            s_roi = calib.summon_roi

        if s_roi and len(s_roi) == 4:
            # Center of the button is slightly to the left of the cost text
            btn_cx = client_x + vx + int((s_roi[0] - 0.025) * vw)
            btn_cy = client_y + vy + int((s_roi[1] + s_roi[3] * 0.5) * vh)
        else:
            btn_cx = client_x + vx + int(0.50 * vw)
            btn_cy = client_y + vy + int(0.855 * vh)

        target_x = int(round(btn_cx + random.uniform(-10.0, 10.0)))
        target_y = int(round(btn_cy + random.uniform(-5.0, 5.0)))

        # Safety clamp strictly inside game client area bounds
        min_x = client_x + 5
        max_x = client_x + client_w - 5
        min_y = client_y + 5
        max_y = client_y + client_h - 5
        target_x = max(min_x, min(max_x, target_x))
        target_y = max(min_y, min(max_y, target_y))

        return target_x, target_y

    def can_summon(
        self,
        state: Any,
        target_hwnd: int,
        ignore_enabled: bool = False,
        check_foreground: bool = True,
    ) -> Tuple[bool, str]:
        """Validates all prerequisites before executing an auto-summon without mutating state."""
        with self._lock:
            enabled = self.enabled
            is_executing = self.is_executing
            executing_since = self.is_executing_since
            last_summon_time = self.last_summon_time

        if not enabled and not ignore_enabled:
            return False, "Auto-summon disabled"

        if self._stop_latch.is_set():
            return False, "Emergency stop latched (F9 to re-enable)"

        if is_executing and (time.monotonic() - executing_since) > 5.0:
            with self._lock:
                if self.is_executing and self.is_executing_since == executing_since:
                    self.is_executing = False
                    logger.warning(
                        "Cleared a stuck is_executing flag after %.1f s",
                        time.monotonic() - executing_since,
                    )
                is_executing = self.is_executing
        if is_executing:
            return False, "Action currently in progress"

        if self.is_panic_key_pressed(target_hwnd):
            return False, "Emergency stop key active"

        # Check screen state
        screen_state = getattr(state, "game_screen_state", "IN_MATCH")
        if screen_state != "IN_MATCH":
            return False, f"Not in active match ({screen_state})"

        # Check state stability
        if not getattr(state, "is_stable", True):
            return False, "Board state is stabilizing"

        # Check free board space
        board = getattr(state, "board", None)
        cells = getattr(board, "cells", []) if board else []
        total_cells = int(getattr(board, "total_cells", 15) or 15) if board else 15
        occupied = sum(1 for c in cells if getattr(c, "occupied", False))
        if occupied >= total_cells:
            return False, f"Board is full ({occupied}/{total_cells} cells occupied)"

        # The hand reader reports the spawn button's own state.  When it is
        # explicitly disabled (full hand, freezes, a blocked spawn) a click does
        # nothing, so spending a cooldown on it is pure noise.  `None` means
        # "nobody looked", which must not block the old CV path.
        if getattr(state, "can_spawn", None) is False:
            return False, "Spawn button is disabled"

        # Check mana
        mana = getattr(state, "mana", None)
        if mana is None:
            return False, "Mana unknown"

        summon_cost = getattr(state, "summon_cost", None)
        # OCR can hand back "1 7 9", "n/a" or a float-ish string; int() on that
        # used to raise straight out of can_summon.  Unparseable means "unknown"
        # and falls through to the estimate below.
        cost_value: Optional[int] = None
        if summon_cost is not None:
            try:
                cost_value = int(summon_cost)
            except (TypeError, ValueError):
                cost_value = None
        if cost_value is not None and cost_value <= 0:
            # A partially rendered "0" price must not turn into a free click.
            return False, f"Summon cost invalid ({summon_cost})"
        if cost_value is None:
            # Fallback estimation when summon button OCR is temporarily obscured:
            # Base summon cost is 100, + 10 per pawn (capped at ~250 on a 15-cell board).
            # If the player has abundant mana (>= 250 or >= estimated_cost), proceed safely!
            estimated_cost = 100 + max(0, min(14, occupied)) * 10
            if mana >= max(250, estimated_cost):
                cost_value = estimated_cost
            else:
                return False, "Summon cost unknown"

        if mana < cost_value:
            return False, f"Not enough mana ({mana} < {cost_value})"

        if (time.monotonic() - last_summon_time) < self.summon_cooldown_seconds:
            return False, "Summon cooldown in progress"

        try:
            window_ok = self.is_window_valid(target_hwnd, check_foreground=check_foreground)
        except TypeError:
            window_ok = self.is_window_valid(target_hwnd)

        if not window_ok:
            return False, "Game window not focused or visible"

        mana_block = self._mana_guard_blocked(mana)
        if mana_block:
            return False, mana_block

        return True, "READY"

    def _mana_guard_blocked(self, mana: Optional[int]) -> Optional[str]:
        """Single source of truth for the frozen-mana guard.

        ``can_summon`` and ``execute_summon_async`` both ask here, and
        ``_register_summon_mana`` trips it with the *same* comparison, so the
        UI can actually see ``MANA_STALE`` before clicks start being refused.
        The old pair used ``>= 3`` to block and ``> 3`` to mark stale, which
        meant the status branch was unreachable.
        """
        if mana is None:
            return None
        with self._lock:
            probe = self._summon_mana_probe
            attempts = self._summon_mana_attempts
        if probe is None:
            return None
        if int(probe[1]) != int(mana):
            return None
        if (time.monotonic() - probe[0]) > self.mana_probe_reset_seconds:
            return None
        if attempts >= self.max_summons_without_mana_change:
            return f"Mana is not updating ({mana} unchanged)"
        return None

    def _register_summon_mana(self, mana: Optional[int]) -> bool:
        """Track whether the mana source still moves after a *successful* summon.

        A successful summon always spends mana.  When the same value survives
        ``max_summons_without_mana_change`` successful clicks in a row, the
        source is frozen (memory field stuck, OCR buffer repeating) and clicking
        again would only repeat an action the game is not accepting.

        This used to run *before* the click, so aborted and failed clicks were
        counted as evidence of a frozen source.
        """
        if mana is None:
            return True
        now = time.monotonic()
        with self._lock:
            probe = self._summon_mana_probe
            attempts = self._summon_mana_attempts
            changed = probe is not None and int(probe[1]) != int(mana)
            if probe is None or changed or (now - probe[0]) > self.mana_probe_reset_seconds:
                attempts = 1
            else:
                attempts += 1
            self._summon_mana_probe = (now, int(mana))
            self._summon_mana_attempts = attempts
            stale = attempts >= self.max_summons_without_mana_change
            if stale:
                self.last_status = "MANA_STALE"
            elif changed and self.last_status == "MANA_STALE":
                # The source started moving again: drop the stale marker so the
                # UI does not keep showing a block that is already gone.
                self.last_status = "ACTIVE" if self.enabled else "IDLE"
        if stale:
            logger.warning(
                "Auto-summon blocked: mana stayed at %s across %s successful "
                "clicks; the mana source looks stale (memory field frozen or "
                "OCR stuck)",
                mana,
                attempts,
            )
        return not stale

    def execute_summon_async(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
        mana: Optional[int] = None,
    ) -> bool:
        """
        Launches summon button click in a background thread.
        Returns True if action was initiated.
        """
        with self._lock:
            if self.is_executing:
                return False
            if self._stop_latch.is_set():
                self.last_status = "ABORTED"
                return False
            # See execute_merge_async: a spent one-shot abort must not block a
            # brand-new manual action.
            generation = self._abort_generation
            self.is_executing = True
            self.is_executing_since = time.monotonic()

        try:
            btn_coords = self.summon_to_screen_coords(target_hwnd, calib, viewport_offset)
        except Exception:
            logger.exception("Failed to translate the summon button to screen coordinates")
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False
        if not btn_coords:
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False

        if check_occlusion and not self.is_point_visible_on_window(btn_coords[0], btn_coords[1], target_hwnd):
            with self._lock:
                self.is_executing = False
                self.last_status = "WINDOW_OBSCURED"
            logger.warning("Auto-summon aborted: target window is obscured by another application")
            return False

        mana_block = self._mana_guard_blocked(mana)
        if mana_block:
            with self._lock:
                self.is_executing = False
                self.last_status = "MANA_STALE"
            logger.warning("Auto-summon aborted: %s", mana_block)
            return False

        def _stop_check() -> bool:
            if self.is_panic_key_pressed(target_hwnd):
                self.emergency_stop()
                return True
            return (
                self._abort_generation != generation
                or self._stop_latch.is_set()
            )

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
                if self._abort_generation != generation or self._stop_latch.is_set():
                    with self._lock:
                        self.last_status = "ABORTED"
                    return
                logger.info(f"Executing auto-summon at screen coords {btn_coords}")
                if self.on_summon_started:
                    try:
                        self.on_summon_started()
                    except Exception:
                        logger.exception("Error in on_summon_started callback")

                success = HumanMouseController.click_at(
                    btn_coords[0],
                    btn_coords[1],
                    stop_check=_stop_check,
                )

                if success:
                    # Only a click that actually landed is evidence about the
                    # mana source; aborted/failed clicks used to be counted too.
                    fresh = self._register_summon_mana(mana)
                    with self._lock:
                        self.total_summons_executed += 1
                        self.last_summon_time = time.monotonic()
                        self.last_status = "SUMMONED_UNIT" if fresh else "MANA_STALE"
                    logger.info("Auto-summon click succeeded")
                else:
                    with self._lock:
                        self.last_status = "ABORTED"
                    logger.warning("Auto-summon click aborted")

            except Exception as e:
                with self._lock:
                    self.last_status = f"ERROR: {e}"
                logger.error(f"Error during auto-summon: {e}", exc_info=True)
            finally:
                HumanMouseController.release_if_pressed()
                with self._lock:
                    self.is_executing = False
                if self.on_summon_completed:
                    try:
                        self.on_summon_completed(success)
                    except Exception:
                        logger.exception("Error in on_summon_completed callback")

        worker_thread = threading.Thread(target=_worker, daemon=True, name="AutoSummonWorker")
        worker_thread.start()
        return True

    # ------------------------------------------------------------- abilities
    # Both abilities are ordinary HUD buttons: readiness comes from memory
    # (GameState.hero_ability_ready / battle_spell_ready) and the click goes
    # through the same human-like mouse path as merges and summons.  The hero
    # button has no UnityEngine.UI.Button on this build, so its centre comes
    # from the calibrated hero ROI; the battle spell has a hexagon ROI.
    def _ability_settings(self, kind: str) -> Tuple[str, bool, float, float, str]:
        """(label, feature toggle, cooldown, last press, readiness field)."""
        if kind == "battle_spell":
            return (
                "Battle spell",
                self.auto_battle_spell_enabled,
                self.battle_spell_cooldown_seconds,
                self.last_battle_spell_time,
                "battle_spell_ready",
            )
        return (
            "Hero ability",
            self.auto_hero_ability_enabled,
            self.hero_ability_cooldown_seconds,
            self.last_hero_ability_time,
            "hero_ability_ready",
        )

    def can_press_ability(
        self,
        kind: str,
        state: Any,
        target_hwnd: int,
        ignore_enabled: bool = False,
        check_foreground: bool = True,
    ) -> Tuple[bool, str]:
        """Validates all prerequisites before pressing an ability, without mutating state."""
        with self._lock:
            enabled = self.enabled
            is_executing = self.is_executing
            executing_since = self.is_executing_since
            label, feature, cooldown, last_press, ready_field = self._ability_settings(kind)

        if not feature:
            return False, f"{label} automation disabled"

        if not enabled and not ignore_enabled:
            return False, "Auto-merge disabled"

        if self._stop_latch.is_set():
            return False, "Emergency stop latched (F9 to re-enable)"

        if is_executing and (time.monotonic() - executing_since) > 5.0:
            with self._lock:
                if self.is_executing and self.is_executing_since == executing_since:
                    self.is_executing = False
                    logger.warning(
                        "Cleared a stuck is_executing flag after %.1f s",
                        time.monotonic() - executing_since,
                    )
                is_executing = self.is_executing
        if is_executing:
            return False, "Action currently in progress"

        if self.is_panic_key_pressed(target_hwnd):
            return False, "Emergency stop key active"

        screen_state = getattr(state, "game_screen_state", "IN_MATCH")
        if screen_state != "IN_MATCH":
            return False, f"Not in active match ({screen_state})"

        if not getattr(state, "is_stable", True):
            return False, "Board state is stabilizing"

        # `None` means "not measured"; only an explicit True is safe to press.
        # A blind click would spend the ability on a guess.
        if getattr(state, ready_field, None) is not True:
            return False, f"{label} not ready"

        if (time.monotonic() - last_press) < cooldown:
            return False, f"{label} cooldown in progress"

        try:
            window_ok = self.is_window_valid(target_hwnd, check_foreground=check_foreground)
        except TypeError:
            window_ok = self.is_window_valid(target_hwnd)

        if not window_ok:
            return False, "Game window not focused or visible"

        return True, "READY"

    def can_press_hero_ability(
        self,
        state: Any,
        target_hwnd: int,
        ignore_enabled: bool = False,
        check_foreground: bool = True,
    ) -> Tuple[bool, str]:
        return self.can_press_ability(
            "hero", state, target_hwnd, ignore_enabled, check_foreground
        )

    def can_press_battle_spell(
        self,
        state: Any,
        target_hwnd: int,
        ignore_enabled: bool = False,
        check_foreground: bool = True,
    ) -> Tuple[bool, str]:
        return self.can_press_ability(
            "battle_spell", state, target_hwnd, ignore_enabled, check_foreground
        )

    @staticmethod
    def _roi_tuple(roi: Any) -> Optional[Tuple[float, float, float, float]]:
        if roi is None:
            return None
        if isinstance(roi, (list, tuple)) and len(roi) >= 4:
            try:
                return (float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))
            except (TypeError, ValueError):
                return None
        if all(hasattr(roi, name) for name in ("x", "y", "w", "h")):
            return (float(roi.x), float(roi.y), float(roi.w), float(roi.h))
        return None

    def _resolve_roi(
        self, calib: Any, profile_name: str, calib_name: str
    ) -> Optional[Tuple[float, float, float, float]]:
        """Find a normalized ROI in either CalibrationSystem or BoardCalibration."""
        profile = getattr(calib, "profile", None)
        if profile is not None:
            roi = self._roi_tuple(getattr(profile, profile_name, None))
            if roi:
                return roi
        roi = self._roi_tuple(getattr(calib, calib_name, None))
        if roi:
            return roi
        return self._roi_tuple(getattr(calib, profile_name, None))

    def _client_rect(self, target_hwnd: int) -> Optional[Tuple[int, int, int, int]]:
        if not IS_WINDOWS or not target_hwnd or not win32gui.IsWindow(target_hwnd):
            return None
        try:
            pt = wintypes.POINT(0, 0)
            user32.ClientToScreen(target_hwnd, ctypes.byref(pt))
            rect = wintypes.RECT()
            user32.GetClientRect(target_hwnd, ctypes.byref(rect))
            return (
                pt.x,
                pt.y,
                max(1, rect.right - rect.left),
                max(1, rect.bottom - rect.top),
            )
        except Exception as e:
            logger.error(f"Could not get window coordinates: {e}")
            return None

    def _roi_to_screen_coords(
        self,
        target_hwnd: int,
        roi: Tuple[float, float, float, float],
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        jitter_x: float = 6.0,
        jitter_y: float = 4.0,
    ) -> Optional[Tuple[int, int]]:
        """Centre of a normalized ROI in absolute screen coordinates."""
        rect = self._client_rect(target_hwnd)
        if rect is None:
            return None
        client_x, client_y, client_w, client_h = rect
        if viewport_offset and len(viewport_offset) == 4:
            vx, vy, vw, vh = viewport_offset
        else:
            vx, vy, vw, vh = 0, 0, client_w, client_h

        rx, ry, rw, rh = roi
        cx = client_x + vx + int((rx + rw * 0.5) * vw)
        cy = client_y + vy + int((ry + rh * 0.5) * vh)
        target_x = int(round(cx + random.uniform(-jitter_x, jitter_x)))
        target_y = int(round(cy + random.uniform(-jitter_y, jitter_y)))

        min_x = client_x + 5
        max_x = client_x + client_w - 5
        min_y = client_y + 5
        max_y = client_y + client_h - 5
        return (
            max(min_x, min(max_x, target_x)),
            max(min_y, min(max_y, target_y)),
        )

    def ability_to_screen_coords(
        self,
        kind: str,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        if kind == "battle_spell":
            roi = self._resolve_roi(calib, "battle_spell", "battle_spell_roi")
        else:
            roi = self._resolve_roi(calib, "hero", "hero_roi")
        if roi is None:
            logger.error("No ROI configured for %s", kind)
            return None
        return self._roi_to_screen_coords(target_hwnd, roi, viewport_offset)

    def execute_ability_async(
        self,
        kind: str,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
    ) -> bool:
        """Launches an ability click in a background thread."""
        label = "battle spell" if kind == "battle_spell" else "hero ability"
        with self._lock:
            if self.is_executing:
                return False
            if self._stop_latch.is_set():
                self.last_status = "ABORTED"
                return False
            generation = self._abort_generation
            self.is_executing = True
            self.is_executing_since = time.monotonic()

        try:
            coords = self.ability_to_screen_coords(kind, target_hwnd, calib, viewport_offset)
        except Exception:
            logger.exception("Failed to translate the %s to screen coordinates", label)
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False
        if not coords:
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False

        if check_occlusion and not self.is_point_visible_on_window(
            coords[0], coords[1], target_hwnd
        ):
            with self._lock:
                self.is_executing = False
                self.last_status = "WINDOW_OBSCURED"
            logger.warning("Auto-%s aborted: target window is obscured", label)
            return False

        def _stop_check() -> bool:
            if self.is_panic_key_pressed(target_hwnd):
                self.emergency_stop()
                return True
            return (
                self._abort_generation != generation
                or self._stop_latch.is_set()
            )

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
                if self._abort_generation != generation or self._stop_latch.is_set():
                    with self._lock:
                        self.last_status = "ABORTED"
                    return
                logger.info(f"Executing auto-{label} at screen coords {coords}")
                if self.on_ability_started:
                    try:
                        self.on_ability_started(kind)
                    except Exception:
                        logger.exception("Error in on_ability_started callback")

                success = HumanMouseController.click_at(
                    coords[0],
                    coords[1],
                    stop_check=_stop_check,
                )

                if success:
                    with self._lock:
                        if kind == "battle_spell":
                            self.total_battle_spells += 1
                            self.last_battle_spell_time = time.monotonic()
                        else:
                            self.total_hero_abilities += 1
                            self.last_hero_ability_time = time.monotonic()
                        self.last_status = "ABILITY_USED"
                    logger.info("Auto-%s click succeeded", label)
                else:
                    with self._lock:
                        self.last_status = "ABORTED"
                    logger.warning("Auto-%s click aborted", label)

            except Exception as e:
                with self._lock:
                    self.last_status = f"ERROR: {e}"
                logger.error(f"Error during auto-{label}: {e}", exc_info=True)
            finally:
                HumanMouseController.release_if_pressed()
                with self._lock:
                    self.is_executing = False
                if self.on_ability_completed:
                    try:
                        self.on_ability_completed(kind, success)
                    except Exception:
                        logger.exception("Error in on_ability_completed callback")

        worker_thread = threading.Thread(
            target=_worker, daemon=True, name="AutoAbilityWorker"
        )
        worker_thread.start()
        return True

    def execute_hero_ability_async(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
    ) -> bool:
        return self.execute_ability_async(
            "hero", target_hwnd, calib, viewport_offset, check_occlusion
        )

    def execute_battle_spell_async(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
    ) -> bool:
        return self.execute_ability_async(
            "battle_spell", target_hwnd, calib, viewport_offset, check_occlusion
        )

    def execute_roi_click_async(
        self,
        roi: Tuple[float, float, float, float],
        target_hwnd: int,
        action_name: str = "roi_click",
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
        on_completed: Optional[Callable[[bool], None]] = None,
    ) -> bool:
        """Executes a human-like mouse click inside a normalized ROI in a background thread."""
        with self._lock:
            if self.is_executing:
                return False
            if self._stop_latch.is_set():
                self.last_status = "ABORTED"
                return False
            generation = self._abort_generation
            self.is_executing = True
            self.is_executing_since = time.monotonic()

        coords = self._roi_to_screen_coords(target_hwnd, roi, viewport_offset)
        if not coords:
            with self._lock:
                self.is_executing = False
                self.last_status = "COORDINATE_ERROR"
            return False

        if check_occlusion and not self.is_point_visible_on_window(
            coords[0], coords[1], target_hwnd
        ):
            with self._lock:
                self.is_executing = False
                self.last_status = "WINDOW_OBSCURED"
            logger.warning("Auto-%s aborted: target window is obscured", action_name)
            return False

        def _stop_check() -> bool:
            if self.is_panic_key_pressed(target_hwnd):
                self.emergency_stop()
                return True
            return (
                self._abort_generation != generation
                or self._stop_latch.is_set()
            )

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
                if self._abort_generation != generation or self._stop_latch.is_set():
                    with self._lock:
                        self.last_status = "ABORTED"
                    return
                logger.info("Executing auto-%s at screen coords %s", action_name, coords)
                success = HumanMouseController.click_at(
                    coords[0],
                    coords[1],
                    stop_check=_stop_check,
                )
                with self._lock:
                    self.last_status = f"{action_name.upper()}_COMPLETED" if success else "ABORTED"
            except Exception as e:
                with self._lock:
                    self.last_status = f"ERROR: {e}"
                logger.error("Error during auto-%s: %s", action_name, e, exc_info=True)
            finally:
                HumanMouseController.release_if_pressed()
                with self._lock:
                    self.is_executing = False
                if on_completed:
                    try:
                        on_completed(success)
                    except Exception:
                        logger.exception("Error in on_completed callback for %s", action_name)

        worker_thread = threading.Thread(
            target=_worker, daemon=True, name=f"AutoClickWorker_{action_name}"
        )
        worker_thread.start()
        return True
