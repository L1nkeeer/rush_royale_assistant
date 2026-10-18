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
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("AutoMergeController")

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    import win32api
    import win32con
    import win32gui

    try:
        from vision.screen_capture import attach_windows_desktop_station
    except ImportError:
        attach_windows_desktop_station = lambda: False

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
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    # DPI-awareness initialization
    def _init_dpi_awareness() -> None:
        try:
            # Per-Monitor V2 (Windows 10 1703+)
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                # Per-Monitor (Windows 8.1+)
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    user32.SetProcessDPIAware()
                except Exception:
                    pass

    _init_dpi_awareness()

    # Request 1ms timer resolution on Windows to avoid 15.6ms sleep jitter
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
        atexit.register(lambda: ctypes.windll.winmm.timeEndPeriod(1))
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

    _is_left_down: bool = False
    _btn_lock: threading.Lock = threading.Lock()

    @staticmethod
    def get_cursor_pos() -> Tuple[int, int]:
        if not IS_WINDOWS:
            return 0, 0
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    @staticmethod
    def set_cursor_pos(x: int, y: int) -> None:
        if IS_WINDOWS:
            user32.SetCursorPos(int(x), int(y))

    @classmethod
    def mouse_down(cls) -> None:
        with cls._btn_lock:
            if cls._is_left_down:
                return
            if IS_WINDOWS:
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi.dwFlags = MOUSEEVENTF_LEFTDOWN
                res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
                if res != 1:
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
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
                if res != 1:
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            cls._is_left_down = False

    @classmethod
    def release_if_pressed(cls) -> None:
        """Safely releases left mouse button only if currently held down."""
        cls.mouse_up()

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
            time.sleep(random.uniform(0.035, 0.075))

            # 3. Press left mouse button
            cls.mouse_down()

            # 4. Small drag-start hold delay (allows UI to register drag gesture)
            time.sleep(random.uniform(0.05, 0.10))

            if stop_check and stop_check():
                return False

            # 5. Smooth drag along Bezier path from (x1, y1) to (x2, y2)
            drag_duration = random.uniform(0.18, 0.32)
            if not cls.move_smooth(x1, y1, x2, y2, duration=drag_duration, stop_check=stop_check):
                return False

            # 6. Settle pause over target cell before releasing
            time.sleep(random.uniform(0.04, 0.08))

            # 7. Release left mouse button
            cls.mouse_up()
            return True

        finally:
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
            time.sleep(random.uniform(0.035, 0.070))

            cls.mouse_down()

            # Click hold duration
            time.sleep(random.uniform(0.045, 0.080))

            cls.mouse_up()

            # Post-click settle pause
            time.sleep(random.uniform(0.030, 0.060))
            return True
        finally:
            cls.release_if_pressed()


# Register cleanup at exit so no stuck mouse buttons ever occur
atexit.register(HumanMouseController.release_if_pressed)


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
        self._lock = threading.Lock()
        self._abort_event = threading.Event()

        self.summon_cooldown_seconds: float = 1.0
        self.last_summon_time: float = 0.0
        self.total_summons_executed: int = 0
        self.auto_summon_enabled: bool = True

        # Callbacks
        self.on_merge_started: Optional[Callable[[str, str], None]] = None
        self.on_merge_completed: Optional[Callable[[str, str, bool], None]] = None
        self.on_summon_started: Optional[Callable[[], None]] = None
        self.on_summon_completed: Optional[Callable[[bool], None]] = None
        self.on_panic_stopped: Optional[Callable[[], None]] = None

    def enable(self) -> None:
        with self._lock:
            self._abort_event.clear()
            self.enabled = True
            self.last_status = "ACTIVE"
        logger.info("Auto-merge controller ENABLED")

    def disable(self) -> None:
        with self._lock:
            self.enabled = False
            self.last_status = "DISABLED"
        logger.info("Auto-merge controller DISABLED")

    def toggle(self) -> bool:
        if self.enabled:
            self.disable()
        else:
            self.enable()
        return self.enabled

    def emergency_stop(self) -> None:
        """Instantly signals abort, disables controller, and releases mouse."""
        with self._lock:
            self._abort_event.set()
            self.enabled = False
            self.last_status = "EMERGENCY_STOPPED"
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
            attach_windows_desktop_station()
        if self.is_panic_key_pressed(target_hwnd):
            self.emergency_stop()
            return True
        return False

    @staticmethod
    def is_panic_key_pressed(target_hwnd: Optional[int] = None) -> bool:
        """
        Checks if emergency stop key is pressed.
        F10 is a global panic key anywhere in Windows.
        ESC acts as panic key when Rush Royale or Assistant is foreground.
        """
        if not IS_WINDOWS:
            return False
        try:
            # F10 global
            if bool(win32api.GetAsyncKeyState(0x79) & 0x8000):
                return True

            # ESC scoped to active game / assistant
            if bool(win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 0x8000):
                if target_hwnd:
                    fg = win32gui.GetForegroundWindow()
                    if fg:
                        root_fg = win32gui.GetAncestor(fg, win32con.GA_ROOT)
                        root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT)
                        if root_fg == root_target or fg == target_hwnd:
                            return True
                else:
                    return True
            return False
        except Exception:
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
        if not IS_WINDOWS or not target_hwnd or not win32gui.IsWindow(target_hwnd):
            return None

        parsed = self.parse_cell(cell_label)
        if parsed is None:
            return None
        row, col = parsed

        # Get client rect in screen coordinates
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
            logger.error(f"Could not get window coordinates: {e}")
            return None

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
            last_merge_time = self.last_merge_time

        if not enabled and not ignore_enabled:
            return False, "Auto-merge disabled"

        if self._abort_event.is_set():
            return False, "Controller aborted"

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
        if not src or not tgt or src == tgt:
            return False, f"Invalid source or target cell ({src} -> {tgt})"

        if not self.parse_cell(src) or not self.parse_cell(tgt):
            return False, f"Malformed cell coordinate ({src} -> {tgt})"

        # Check screen state
        screen_state = getattr(state, "game_screen_state", "IN_MATCH")
        if screen_state != "IN_MATCH":
            return False, f"Not in active match ({screen_state})"

        # Check state stability
        if not getattr(state, "is_stable", True):
            return False, "Board state is stabilizing"

        now = time.time()
        if (now - last_merge_time) < self.cooldown_seconds:
            return False, "Cooldown in progress"

        try:
            window_ok = self.is_window_valid(target_hwnd, check_foreground=check_foreground)
        except TypeError:
            window_ok = self.is_window_valid(target_hwnd)

        if not window_ok:
            return False, "Game window not focused or visible"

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
        with self._lock:
            if self.is_executing:
                return False
            self.is_executing = True
            self._abort_event.clear()

        src_coords = self.cell_to_screen_coords(source_cell, target_hwnd, calib, viewport_offset)
        tgt_coords = self.cell_to_screen_coords(target_cell, target_hwnd, calib, viewport_offset)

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

        def _stop_check() -> bool:
            return self._abort_event.is_set() or self.is_panic_key_pressed(target_hwnd)

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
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
                        self.last_merge_time = time.time()
                        self.last_status = f"MERGED {source_cell}->{target_cell}"
                    logger.info(f"Auto-merge succeeded: {source_cell} -> {target_cell}")
                else:
                    with self._lock:
                        self.last_status = "ABORTED"
                    logger.warning("Auto-merge drag aborted")

            except Exception as e:
                with self._lock:
                    self.last_status = f"ERROR: {e}"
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
            last_summon_time = self.last_summon_time

        if not enabled and not ignore_enabled:
            return False, "Auto-summon disabled"

        if self._abort_event.is_set():
            return False, "Controller aborted"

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
        occupied = sum(1 for c in cells if getattr(c, "occupied", False))
        if occupied >= 15:
            return False, "Board is full (15/15 cells occupied)"

        # Check mana
        mana = getattr(state, "mana", None)
        if mana is None:
            return False, "Mana unknown"

        summon_cost = getattr(state, "summon_cost", None)
        if summon_cost is None:
            # Fallback estimation when summon button OCR is temporarily obscured:
            # Base summon cost is 100, + 10 per pawn (capped at ~250 on a 15-cell board).
            # If the player has abundant mana (>= 250 or >= estimated_cost), proceed safely!
            estimated_cost = 100 + max(0, min(14, occupied)) * 10
            if mana >= max(250, estimated_cost):
                summon_cost = estimated_cost
            else:
                return False, "Summon cost unknown"

        if mana < summon_cost:
            return False, f"Not enough mana ({mana} < {summon_cost})"

        now = time.time()
        if (now - last_summon_time) < self.summon_cooldown_seconds:
            return False, "Summon cooldown in progress"

        try:
            window_ok = self.is_window_valid(target_hwnd, check_foreground=check_foreground)
        except TypeError:
            window_ok = self.is_window_valid(target_hwnd)

        if not window_ok:
            return False, "Game window not focused or visible"

        return True, "READY"

    def execute_summon_async(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        check_occlusion: bool = True,
    ) -> bool:
        """
        Launches summon button click in a background thread.
        Returns True if action was initiated.
        """
        with self._lock:
            if self.is_executing:
                return False
            self.is_executing = True
            self._abort_event.clear()

        btn_coords = self.summon_to_screen_coords(target_hwnd, calib, viewport_offset)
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

        def _stop_check() -> bool:
            return self._abort_event.is_set() or self.is_panic_key_pressed(target_hwnd)

        def _worker():
            success = False
            try:
                if IS_WINDOWS:
                    attach_windows_desktop_station()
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
                    with self._lock:
                        self.total_summons_executed += 1
                        self.last_summon_time = time.time()
                        self.last_status = "SUMMONED_UNIT"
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
