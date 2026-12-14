"""
Robust multi-backend screen capture engine for Rush Royale.

Backends
  1. DXGI Desktop Duplication (BetterCam) - fast path (40+ FPS) while the game is
     visible and nothing is drawn on top of it.
  2. PrintWindow(PW_CLIENTONLY | PW_RENDERFULLCONTENT) - window-isolated fallback.

Windows Graphics Capture is not advertised until it has a real implementation.
MSS is allowed ONLY for explicit Desktop/Region capture mode.
Never silently falls back to Desktop Capture or Mock in REAL_GAME mode.

Performance notes
  * DXGI grabs only the game's client region (BGR straight from BetterCam, no full-screen
    conversion, no cvtColor).
  * Static scenes (menus, pause): DXGI reports "no new frame" - the last good frame is
    served instead of dropping to the slow PrintWindow path.
  * PrintWindow uses one persistent DIB section; pixels are read zero-copy.
  * Monitor lookup, obstruction scan, identity and frame validation are cached / strided.
  * Optional frame pacing (max_fps) keeps the rate flat instead of bursty.
  * Per-thread Per-Monitor-V2 DPI awareness: correct client sizes and crop offsets at any
    Windows scale (100/125/150 %) without touching the host app's own DPI mode.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import functools
import json
import logging
import os
import platform
import threading
import time
import weakref
from ctypes import wintypes
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

try:
    import rr_core as _rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core as _rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _rr_core = None
        _HAVE_RR_CORE = False

logger = logging.getLogger("ScreenCapture")


def fast_bgra_to_bgr_roi(
    src_bgra: np.ndarray,
    roi_x: int = 0,
    roi_y: int = 0,
    roi_w: Optional[int] = None,
    roi_h: Optional[int] = None,
    out: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Strips alpha and crops a BGRA frame using Rust parallel SIMD-unrolled packing."""
    src_h, src_w = src_bgra.shape[:2]
    rw = int(roi_w if roi_w is not None else (src_w - roi_x))
    rh = int(roi_h if roi_h is not None else (src_h - roi_y))
    if out is None or out.shape != (rh, rw, 3) or not out.flags.c_contiguous:
        out = np.empty((rh, rw, 3), dtype=np.uint8)
    if (
        _HAVE_RR_CORE
        and hasattr(_rr_core, "bgra_ptr_to_bgr_roi_into_py")
        and src_bgra.dtype == np.uint8
        and src_bgra.ndim == 3
        and src_bgra.shape[2] == 4
        and src_bgra.flags.c_contiguous
    ):
        if _rr_core.bgra_ptr_to_bgr_roi_into_py(
            int(src_bgra.ctypes.data),
            int(src_w),
            int(src_h),
            int(roi_x),
            int(roi_y),
            rw,
            rh,
            int(out.ctypes.data),
        ):
            return out
    roi = src_bgra[roi_y : roi_y + rh, roi_x : roi_x + rw]
    return np.ascontiguousarray(cv2.cvtColor(roi, cv2.COLOR_BGRA2BGR))
IS_WINDOWS = platform.system() == "Windows"
_desktop_attachment = threading.local()
_dpi_local = threading.local()

# --------------------------------------------------------------------------- tuning
INVALID_FRAME_RECOVERY_THRESHOLD = 30
DEFAULT_MAX_FPS = 60.0                 # frame pacing cap; 0 disables pacing
# Process allowlist for REAL_GAME mode: a hardcoded exe name silently refuses
# capture when the game runs under a wrapper, so the list is configurable.
DEFAULT_TARGET_PROCESS_NAMES = ("winrr",)
DXGI_STATIC_CACHE_S = 5.0              # serve cached frame this long, then probe with PrintWindow
OBSTRUCTION_CHECK_INTERVAL_S = 0.10    # z-order scan rate
IDENTITY_CHECK_INTERVAL_S = 0.50
MONITOR_CACHE_TTL_S = 2.0
# (kind -> backend key -> min seconds between checks); PrintWindow is the failure-prone
# backend (black frames) so it is validated every frame.
CONTENT_CHECK_INTERVAL = {"DXGI": 0.25, "PrintWindow": 0.10}
VALIDATE_INTERVAL = {"DXGI": 0.10, "PrintWindow": 0.0}

PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2
GW_HWNDPREV = 3
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
DWMWA_CLOAKED = 14
MONITOR_DEFAULTTONEAREST = 2
DPI_CONTEXT_PER_MONITOR_AWARE_V2 = -4

_set_thread_dpi = None
_user32 = None
_gdi32 = None
_dwmapi = None
_winmm = None

if IS_WINDOWS:
    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    # Private DLL handles: our argtypes/restypes do not leak into other libraries that
    # use the shared ctypes.windll.user32 object.
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _winmm = ctypes.WinDLL("winmm")

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _HMONITOR = getattr(wintypes, "HMONITOR", wintypes.HANDLE)

    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    _user32.PrintWindow.restype = wintypes.BOOL
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.ClientToScreen.restype = wintypes.BOOL
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = _HMONITOR
    _user32.GetMonitorInfoW.argtypes = [_HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.OpenWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
    _user32.OpenWindowStationW.restype = wintypes.HANDLE
    _user32.SetProcessWindowStation.argtypes = [wintypes.HANDLE]
    _user32.SetProcessWindowStation.restype = wintypes.BOOL
    _user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _user32.OpenDesktopW.restype = wintypes.HANDLE
    _user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    _user32.SetThreadDesktop.restype = wintypes.BOOL
    _user32.GetProcessWindowStation.argtypes = []
    _user32.GetProcessWindowStation.restype = wintypes.HANDLE
    _user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
    _user32.GetThreadDesktop.restype = wintypes.HANDLE
    _user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _user32.GetUserObjectInformationW.restype = wintypes.BOOL

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.GdiFlush.argtypes = []
    _gdi32.GdiFlush.restype = wintypes.BOOL

    _dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    _winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
    _winmm.timeBeginPeriod.restype = wintypes.UINT
    _winmm.timeEndPeriod.argtypes = [wintypes.UINT]
    _winmm.timeEndPeriod.restype = wintypes.UINT

    try:  # Windows 10 1607+
        _set_thread_dpi = _user32.SetThreadDpiAwarenessContext
        _set_thread_dpi.argtypes = [ctypes.c_void_p]
        _set_thread_dpi.restype = ctypes.c_void_p
    except AttributeError:
        _set_thread_dpi = None
else:
    class _MonitorInfo:  # type: ignore[no-redef]
        pass

    class BITMAPINFOHEADER:  # type: ignore[no-redef]
        pass

    class BITMAPINFO:  # type: ignore[no-redef]
        pass


@contextlib.contextmanager
def _per_monitor_dpi():
    """Temporarily makes the *calling thread* Per-Monitor-V2 DPI aware.

    Window/monitor geometry is then reported in real physical pixels, which is what
    DXGI and PrintWindow work in. The previous awareness is restored on exit, so a
    GUI thread (Qt/Tk) is not affected.

    Per-thread fast path: the capture worker runs one ``capture_frame`` after
    another on the same thread, and each call pushed and popped the DPI context
    several times (nested ``@_dpi_aware`` methods). A depth counter means only
    the outermost context flips awareness; nested contexts skip the redundant
    Win32 calls, halving the per-frame overhead at 60 FPS.
    """
    depth = int(getattr(_dpi_local, "depth", 0))
    if _set_thread_dpi is not None:
        if depth == 0:
            # Only the outermost context on this thread actually flips the
            # awareness; nested contexts (capture_frame -> _query_monitor) are
            # already correct and skip the redundant Win32 call entirely.
            try:
                _dpi_local.previous = _set_thread_dpi(
                    ctypes.c_void_p(DPI_CONTEXT_PER_MONITOR_AWARE_V2)
                )
            except Exception:
                _dpi_local.previous = None
        _dpi_local.depth = depth + 1
    try:
        yield
    finally:
        if _set_thread_dpi is not None:
            if depth == 0:
                # Outermost exit restores the thread to its original awareness.
                prev = getattr(_dpi_local, "previous", None)
                if prev:
                    try:
                        _set_thread_dpi(prev)
                    except Exception:
                        pass
            _dpi_local.depth = depth


def _dpi_aware(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _per_monitor_dpi():
            return func(*args, **kwargs)
    return wrapper


def _user_object_name(handle: object) -> str:
    """Returns the WinSta/Desktop name for a Win32 user object handle."""
    if not IS_WINDOWS or not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(128)
        needed = wintypes.DWORD(0)
        ok = _user32.GetUserObjectInformationW(
            wintypes.HANDLE(handle),
            2,  # UOI_NAME
            ctypes.byref(buf),
            ctypes.sizeof(buf),
            ctypes.byref(needed),
        )
        return str(buf.value).strip() if ok else ""
    except Exception:
        return ""


def attach_windows_desktop_station() -> bool:
    """Attaches current thread to winsta0\\default desktop station on Windows."""
    if not IS_WINDOWS:
        return True
    if getattr(_desktop_attachment, "attempted", False):
        return bool(getattr(_desktop_attachment, "attached", False))
    _desktop_attachment.attempted = True
    try:
        cur_winsta = _user_object_name(_user32.GetProcessWindowStation())
        cur_desk = _user_object_name(
            _user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        )
        if cur_winsta.lower() == "winsta0" and cur_desk.lower() == "default":
            _desktop_attachment.attached = True
            return True
    except Exception:
        pass
    try:
        hwinsta = _user32.OpenWindowStationW("winsta0", False, 0x037F)
        if hwinsta:
            _user32.SetProcessWindowStation(hwinsta)
        hdesk = _user32.OpenDesktopW("default", 0, False, 0x01FF)
        if hdesk:
            _user32.SetThreadDesktop(hdesk)
        _desktop_attachment.attached = bool(hdesk)
        return _desktop_attachment.attached
    except Exception as e:
        _desktop_attachment.attached = False
        logger.warning(f"Could not attach to desktop station: {e}")
        return False


# The desktop must be attached before pywin32 / project modules are imported.
if IS_WINDOWS:
    attach_windows_desktop_station()
    import win32api
    import psutil

from enum import Enum

class CaptureSource(str, Enum):
    REAL_GAME = "REAL_GAME"
    SCREEN_REGION = "SCREEN_REGION"
    MOCK = "MOCK"
    MOCK_SIMULATOR = "MOCK_SIMULATOR"
    IMAGE_STREAM = "IMAGE_STREAM"
    REPLAY = "REPLAY"
    SYNTHETIC = "SYNTHETIC"
from vision.frame_validator import FrameValidator, ValidationResult
from vision.mock_generator import MockMatchSimulator
from vision.self_capture_detector import SelfCaptureDetector


def _backend_key(backend_name: str) -> str:
    return "DXGI" if backend_name.startswith("DXGI") else "PrintWindow"


def _normalized_process_names(names: Optional[Sequence[str]]) -> List[str]:
    """Normalizes a configured process allowlist, falling back to the default."""
    cleaned = [str(name).strip().lower() for name in (names or []) if str(name or "").strip()]
    return cleaned or list(DEFAULT_TARGET_PROCESS_NAMES)


class ScreenCaptureEngine:
    def __init__(
        self,
        target_window_title: str = "Rush Royale",
        source: CaptureSource = CaptureSource.REAL_GAME,
        assistant_hwnd: int = 0,
        preferred_backend: str = "AUTO",
        max_fps: float = DEFAULT_MAX_FPS,
        raw_frame_copy: bool = True,
        target_process_names: Optional[Sequence[str]] = None,
    ):
        """
        max_fps:         pacing cap for capture_frame (0 = unpaced).
        raw_frame_copy:  keep an independent copy of each frame for last_raw_captured_frame
                         and static-scene reuse. Set False only if nothing downstream
                         modifies returned frames in place (saves ~0.5 ms/frame).
        target_process_names: process allowlist for REAL_GAME mode, matched as
                         case-insensitive substrings. Defaults to WinRR.exe.
        """
        self.target_window_title = target_window_title
        self.source = source
        self.assistant_hwnd = assistant_hwnd
        self.preferred_backend = preferred_backend  # "AUTO", "DXGI", "PrintWindow"
        self.max_fps = float(max_fps)
        self.raw_frame_copy = raw_frame_copy
        self.target_process_names = _normalized_process_names(target_process_names)

        # Validators & Self-Capture Prevention
        self.frame_validator = FrameValidator(min_width=320, min_height=320, assistant_hwnd=assistant_hwnd)
        self.self_capture_detector = SelfCaptureDetector(
            assistant_hwnd, target_process_names=self.target_process_names
        )

        # Raw capture storage
        self.last_raw_captured_frame: Optional[np.ndarray] = None
        self._last_good_frame: Optional[np.ndarray] = None
        self._last_good_origin: Tuple[int, int] = (0, 0)
        self._last_new_frame_t: float = 0.0

        # Target window details
        self.target_hwnd: int = 0
        self.target_pid: int = 0
        self.target_process_name: str = ""
        self.target_title: str = ""
        self.target_window_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self.target_client_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self.target_client_size: Tuple[int, int] = (0, 0)
        self._client_origin: Tuple[int, int] = (0, 0)  # client (0,0) in screen coordinates

        # Diagnostics & State
        self.capture_backend: str = "PrintWindow-PW_RENDERFULLCONTENT"
        self.last_frame_time: float = time.monotonic()
        self.current_fps: float = 0.0
        self.capture_ms: float = 0.0
        self.frame_id: int = 0
        self.last_frame_is_new: bool = True
        self.last_frame_shape: Tuple[int, int] = (0, 0)
        self.last_error_message: str = ""
        self.last_validation: Optional[ValidationResult] = None
        self.consecutive_invalid_frames: int = 0
        self._dxgi_backoff_until: float = 0.0
        self._dxgi_screen_share_detected: bool = False
        self._last_return_t: float = 0.0
        self._next_deadline: float = 0.0
        self._check_state: Dict[str, Tuple[float, str]] = {}
        self._identity_result: Tuple[bool, str] = (True, "")
        self._obstruction_next_check: float = 0.0
        self._obstructed: bool = False
        self._monitor_cache_key: Any = None
        self._monitor_cache_expiry: float = 0.0
        self._monitor_cache_value: Optional[Tuple[Tuple[int, int, int, int], int]] = None

        # Backend Benchmark Results ("WGC" kept so existing UI code reading it keeps working)
        self.backend_benchmarks: Dict[str, float] = {
            "PrintWindow": 0.0,
            "WGC": 0.0,
            "DXGI": 0.0,
        }

        # Persistent GDI surface for PrintWindow
        self._pw_flags: Optional[int] = None
        self._mem_dc = None
        self._dib = None
        self._old_bitmap = None
        self._dib_ptr: int = 0
        self._dib_size: Tuple[int, int] = (0, 0)
        self._dib_view: Optional[np.ndarray] = None
        self._gdi_lock = threading.RLock()
        self._dxgi_lock = threading.RLock()
        self._capture_lock = threading.RLock()
        self._closed = False
        self._timer_period_active = False
        self._mss_local = threading.local()
        self._atexit_callback = self._register_atexit_close()

        # BetterCam / DXGI
        self._bettercam_instance = None
        self._dxgi_available = False
        self._dxgi_output_index: Optional[int] = None
        self._dxgi_monitor_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._dxgi_bound_rect: Optional[Tuple[int, int, int, int]] = None

        self.mock_simulator: Optional[MockMatchSimulator] = None
        if self.source == CaptureSource.MOCK_SIMULATOR:
            self.mock_simulator = MockMatchSimulator()

        if IS_WINDOWS:
            # 1 ms timer resolution: time.sleep() in the pacer / DXGI wait is otherwise ~15 ms
            try:
                _winmm.timeBeginPeriod(1)
                self._timer_period_active = True
            except Exception:
                pass

        if IS_WINDOWS and self.source == CaptureSource.REAL_GAME:
            self.auto_bind_game_window()
        if self.source == CaptureSource.REAL_GAME and self.preferred_backend in ("DXGI", "AUTO"):
            self._init_dxgi(self._target_monitor_output_index())

    # ------------------------------------------------------------------ lifecycle
    def _register_atexit_close(self):
        """Registers cleanup without keeping discarded engine instances alive."""
        engine_ref = weakref.ref(self)

        def close_at_exit() -> None:
            engine = engine_ref()
            if engine is not None:
                engine.close()

        atexit.register(close_at_exit)
        return close_at_exit

    @staticmethod
    def _release_camera(camera) -> None:
        if camera is None:
            return
        # Prevent AttributeError inside BetterCam.__del__ or release()
        if not hasattr(camera, "is_capturing"):
            try:
                camera.is_capturing = False
            except Exception:
                pass
        try:
            camera.release()
        except Exception:
            try:
                camera.stop()
            except Exception:
                pass

    def _shutdown_dxgi(self) -> None:
        # Releasing the duplication object while a capture thread is inside
        # grab() frees memory under it and crashes the process.  If the lock
        # cannot be taken, leave the device alone: the process is shutting down
        # (or the driver is wedged), and a leaked camera is better than an
        # access violation.
        if not self._dxgi_lock.acquire(timeout=2.0):
            logger.warning("DXGI device is busy; skipping teardown to avoid a use-after-free.")
            return
        try:
            camera = self._bettercam_instance
            self._bettercam_instance = None
            self._dxgi_available = False
            self._dxgi_bound_rect = None
            self._release_camera(camera)
        finally:
            self._dxgi_lock.release()

    def set_preferred_backend(self, backend: str) -> None:
        """Dynamically switches preferred capture backend without recreating engine."""
        b = str(backend).upper().strip()
        if b in ("AUTO", "DXGI", "PRINTWINDOW"):
            target_b = "PrintWindow" if b == "PRINTWINDOW" else b
            if self.preferred_backend != target_b:
                self.preferred_backend = target_b
                logger.info(f"Capture backend preference updated to: {self.preferred_backend}")
                if self.preferred_backend == "PrintWindow":
                    self._shutdown_dxgi()
                elif self.preferred_backend in ("DXGI", "AUTO") and not self._dxgi_available:
                    self._dxgi_backoff_until = 0.0
                    self._dxgi_screen_share_detected = False
                    self._init_dxgi(self._target_monitor_output_index(), force=True)

    # ------------------------------------------------------------------ monitors / DXGI
    @_dpi_aware
    def _query_monitor(self, hwnd: int) -> Optional[Tuple[Tuple[int, int, int, int], int]]:
        """Returns (monitor_rect, enum_index) for the monitor holding hwnd.

        Cached while the window rect is unchanged - this used to run three Win32 calls
        plus an EnumDisplayMonitors() on every single frame.
        """
        key = (hwnd, self.target_window_rect)
        now = time.monotonic()
        if key == self._monitor_cache_key and now < self._monitor_cache_expiry:
            return self._monitor_cache_value

        value = None
        try:
            monitor = _user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(_MonitorInfo)
            if monitor and _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcMonitor
                rect = (r.left, r.top, r.right, r.bottom)
                index = 0
                # EnumDisplayMonitors() items are (hMonitor, hdcMonitor, (l, t, r, b));
                # the rect is item[2].
                for i, item in enumerate(win32api.EnumDisplayMonitors()):
                    if len(item) > 2 and isinstance(item[2], tuple):
                        mon_rect = item[2]
                    elif isinstance(item[0], tuple):
                        mon_rect = item[0]
                    else:
                        continue
                    if mon_rect == rect:
                        index = i
                        break
                value = (rect, index)
        except Exception as e:
            logger.debug(f"Could not resolve target monitor for DXGI: {e}")

        self._monitor_cache_key = key
        self._monitor_cache_expiry = now + MONITOR_CACHE_TTL_S
        self._monitor_cache_value = value
        return value

    def _target_monitor_output_index(self, hwnd: Optional[int] = None) -> int:
        """Returns the preferred BetterCam output index and caches that monitor's screen rect."""
        if not IS_WINDOWS:
            return 0
        target = hwnd or self.target_hwnd
        if not target:
            return 0
        info = self._query_monitor(target)
        if info is None:
            return 0
        self._dxgi_monitor_rect = info[0]
        return info[1]

    @staticmethod
    def _camera_matches_monitor(camera, rect: Tuple[int, int, int, int]) -> bool:
        """Verifies a BetterCam output really is the monitor we want (indexes can differ)."""
        if rect == (0, 0, 0, 0):
            return True
        try:  # exact: DXGI output desktop coordinates (BetterCam internals, best effort)
            dc = camera._output.desc.DesktopCoordinates
            return (dc.left, dc.top, dc.right, dc.bottom) == rect
        except Exception:
            pass
        cw = getattr(camera, "width", None)
        ch = getattr(camera, "height", None)
        if not cw or not ch:
            return True
        return (int(cw), int(ch)) == (rect[2] - rect[0], rect[3] - rect[1])

    def _init_dxgi(self, output_index: int = 0, force: bool = False) -> None:
        if not IS_WINDOWS:
            return
        with self._dxgi_lock:
            if self.preferred_backend == "PrintWindow":
                self._shutdown_dxgi()
                return
            target_rect = self._dxgi_monitor_rect
            if (
                not force
                and self._bettercam_instance is not None
                and self._dxgi_bound_rect == target_rect
            ):
                return
            self._shutdown_dxgi()
            try:
                import bettercam
                # Guard against unhandled AttributeError inside BetterCam.__del__
                if hasattr(bettercam, "bettercam") and hasattr(bettercam.bettercam, "BetterCam"):
                    if not hasattr(bettercam.bettercam.BetterCam, "is_capturing"):
                        setattr(bettercam.bettercam.BetterCam, "is_capturing", False)
            except ImportError as e:
                self._dxgi_backoff_until = float("inf")
                logger.warning(f"bettercam is not installed, DXGI disabled: {e}")
                return

            try:
                monitor_count = max(1, len(win32api.EnumDisplayMonitors()))
            except Exception:
                monitor_count = 1
            order = [output_index] + [i for i in range(monitor_count) if i != output_index]

            last_error: Optional[BaseException] = None
            for idx in order:
                camera = None
                try:
                    # output_color="BGR": frames come out ready for OpenCV, no cvtColor needed.
                    camera = bettercam.create(output_idx=idx, output_color="BGR")
                    if camera is None:
                        continue
                    if not self._camera_matches_monitor(camera, target_rect):
                        self._release_camera(camera)
                        camera = None
                        continue
                    self._bettercam_instance = camera
                    self._dxgi_available = True
                    self._dxgi_output_index = idx
                    self._dxgi_bound_rect = target_rect
                    self._dxgi_screen_share_detected = False
                    logger.info(f"DXGI Desktop Duplication initialized on output {idx} via bettercam.")
                    return
                except (Exception, BaseException) as e:
                    last_error = e
                    self._release_camera(camera)

            self._dxgi_available = False
            self._bettercam_instance = None
            err_str = str(last_error).lower()
            is_access_denied = "-2147024891" in err_str or "access denied" in err_str or "0x80070005" in err_str
            if is_access_denied:
                self._dxgi_screen_share_detected = True
                self._dxgi_backoff_until = time.monotonic() + 60.0
                logger.warning("DXGI bettercam blocked by screen demonstration / access restriction (E_ACCESSDENIED). Falling back to PrintWindow.")
            else:
                self._dxgi_backoff_until = time.monotonic() + 15.0
                logger.warning(
                    f"DXGI bettercam initialization failed (no matching output or access denied): {last_error}"
                )

    def set_assistant_hwnd(self, hwnd: int) -> None:
        self.assistant_hwnd = hwnd
        self.frame_validator.set_assistant_hwnd(hwnd)
        self.self_capture_detector.set_assistant_hwnd(hwnd)
        self._check_state.pop("identity", None)
        self._obstruction_next_check = 0.0

    # ------------------------------------------------------------------ DXGI eligibility
    @_dpi_aware
    def is_assistant_overlapping_target(self) -> bool:
        """
        Checks if the assistant window overlaps the game's client area on the desktop.
        If it does, DXGI Desktop Duplication would capture the assistant's pixels,
        so window-isolated PrintWindow must be used instead.
        """
        if not IS_WINDOWS or self.assistant_hwnd == 0 or self.target_hwnd == 0:
            return False
        if (
            not _user32.IsWindow(self.assistant_hwnd)
            or not _user32.IsWindowVisible(self.assistant_hwnd)
            or _user32.IsIconic(self.assistant_hwnd)
        ):
            return False

        arect = wintypes.RECT()
        if not _user32.GetWindowRect(self.assistant_hwnd, ctypes.byref(arect)):
            return False
        ox, oy = self._client_origin
        w, h = self.target_client_size
        overlap_x = max(0, min(arect.right, ox + w) - max(arect.left, ox))
        overlap_y = max(0, min(arect.bottom, oy + h) - max(arect.top, oy))
        return (overlap_x > 20) and (overlap_y > 20)

    def _is_ignorable_overlay(self, hwnd: int) -> bool:
        """Windows above the game that do not actually hide it."""
        # Cloaked (virtual desktops, suspended UWP) windows are not drawn.
        cloaked = ctypes.c_int(0)
        try:
            if _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
                return True
        except Exception:
            pass
        # Click-through layered overlays (GPU/FPS overlays, input helpers): DXGI would
        # still show them, but they are permanent on many systems and would pin us to
        # the slow path forever. The content inspector still guards against the assistant UI.
        ex_style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if (ex_style & WS_EX_LAYERED) and (ex_style & WS_EX_TRANSPARENT):
            return True
        # The game's own popups/tooltips are part of the game.
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == self.target_pid

    def _scan_obstruction(self) -> bool:
        ox, oy = self._client_origin
        w, h = self.target_client_size
        left, top, right, bottom = ox, oy, ox + w, oy + h
        rect = wintypes.RECT()
        hwnd = _user32.GetWindow(self.target_hwnd, GW_HWNDPREV)
        for _ in range(1024):  # walk the z-order from the target up to the top
            if not hwnd:
                break
            if _user32.IsWindowVisible(hwnd) and not _user32.IsIconic(hwnd) and _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                overlap_x = min(right, rect.right) - max(left, rect.left)
                overlap_y = min(bottom, rect.bottom) - max(top, rect.top)
                if overlap_x > 20 and overlap_y > 20 and not self._is_ignorable_overlay(hwnd):
                    return True
            hwnd = _user32.GetWindow(hwnd, GW_HWNDPREV)
        return False

    def _is_target_obstructed(self) -> bool:
        """True if ANY window (not only the assistant) covers part of the game client area."""
        now = time.monotonic()
        if now < self._obstruction_next_check:
            return self._obstructed
        self._obstruction_next_check = now + OBSTRUCTION_CHECK_INTERVAL_S
        try:
            self._obstructed = self._scan_obstruction()
        except Exception as e:
            logger.debug(f"Obstruction scan failed: {e}")
            self._obstructed = False
        return self._obstructed

    def _dxgi_eligible(self) -> bool:
        if self.preferred_backend not in ("DXGI", "AUTO"):
            return False
        now = time.monotonic()
        if not self._dxgi_available:
            if now >= self._dxgi_backoff_until:
                self._init_dxgi(self._target_monitor_output_index())
            if not self._dxgi_available:
                return False
        if now < self._dxgi_backoff_until:
            return False
        if self.is_assistant_overlapping_target():
            return False
        return not self._is_target_obstructed()

    # ------------------------------------------------------------------ misc info
    def save_raw_frame(self, filepath: str = "debug/raw_capture.png") -> bool:
        """Saves untouched raw frame from backend before any scaling, annotations, or vision processing."""
        if self.last_raw_captured_frame is None or self.last_raw_captured_frame.size == 0:
            return False
        try:
            folder = os.path.dirname(os.path.abspath(filepath))
            os.makedirs(folder, exist_ok=True)
            cv2.imwrite(filepath, self.last_raw_captured_frame)
            logger.info(f"Raw capture saved to: {filepath}")

            h, w = self.last_raw_captured_frame.shape[:2]
            meta_path = os.path.join(folder, "raw_capture_metadata.json")
            metadata = {
                "timestamp": time.time(),
                "backend": self.capture_backend,
                "hwnd": self.target_hwnd,
                "pid": self.target_pid,
                "process": self.target_process_name,
                "window_title": self.target_title,
                "frame_width": w,
                "frame_height": h,
            }
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(metadata, f, indent=2)
            logger.info(f"Raw capture metadata saved to: {meta_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to save raw frame or metadata: {e}")
            return False

    def get_capture_source_info(self) -> Dict[str, Any]:
        """Returns comprehensive capture source metadata for debug panel."""
        is_valid_target = (
            self.target_hwnd != 0 and
            self.target_hwnd != self.assistant_hwnd and
            (self.target_pid != os.getpid())
        )
        return {
            "mode": self.source.value if hasattr(self.source, "value") else str(self.source),
            "target_title": self.target_title or "None",
            "target_process": self.target_process_name or "None",
            "target_hwnd": self.target_hwnd,
            "target_pid": self.target_pid,
            "assistant_hwnd": self.assistant_hwnd,
            "assistant_pid": os.getpid(),
            "target_valid": "YES" if is_valid_target else "NO",
            "backend": self.capture_backend.split("-")[0] if self.capture_backend else "None",
            "preferred_backend": self.preferred_backend,
            "screen_share_blocked": "YES" if getattr(self, "_dxgi_screen_share_detected", False) else "NO",
            "recursive": "YES" if self.self_capture_detector.is_recursion_detected else "NO",
            "desktop_capture": "NO",
            "frame_dimensions": f"{self.target_client_size[0]}x{self.target_client_size[1]}",
            "fps": round(self.current_fps, 1),
            "capture_ms": round(self.capture_ms, 2),
            "last_error": self.last_error_message,
        }

    # ------------------------------------------------------------------ window discovery
    @_dpi_aware
    def list_available_windows(self) -> List[Dict[str, Any]]:
        """Lists all visible top-level windows with metadata."""
        if not IS_WINDOWS:
            return []

        attach_windows_desktop_station()
        windows: List[Dict[str, Any]] = []

        def enum_cb(hwnd, _):
            try:
                if _user32.IsWindowVisible(hwnd):
                    length = _user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        _user32.GetWindowTextW(hwnd, buff, length + 1)
                        title = buff.value.replace("\r", "").replace("\n", "").strip()

                        rect = wintypes.RECT()
                        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
                        w = rect.right - rect.left
                        h = rect.bottom - rect.top

                        if w > 120 and h > 120 and title:
                            pid = wintypes.DWORD()
                            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                            try:
                                pname = psutil.Process(pid.value).name()
                            except Exception:
                                pname = "unknown"

                            is_assistant = (self.assistant_hwnd != 0 and hwnd == self.assistant_hwnd) or (
                                "rushcode" in title.lower()
                                or ("rush royale ai" in title.lower() and "assistant" in title.lower())
                            )

                            windows.append({
                                "hwnd": hwnd,
                                "title": title,
                                "process": pname,
                                "pid": pid.value,
                                "width": w,
                                "height": h,
                                "is_assistant": is_assistant,
                            })
            except Exception:
                pass
            return True

        callback = _WNDENUMPROC(enum_cb)
        _user32.EnumWindows(callback, 0)
        return windows

    def _find_window_for_process(self, pid: int) -> int:
        """Returns the largest top-level window owned by a process, even if hidden."""
        if not IS_WINDOWS:
            return 0
        candidate = {"hwnd": 0, "area": 0}

        def enum_cb(hwnd, _):
            try:
                if hwnd == self.assistant_hwnd or not _user32.IsWindow(hwnd):
                    return True
                owner_pid = wintypes.DWORD()
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
                if owner_pid.value != pid:
                    return True
                rect = wintypes.RECT()
                if _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                    if area > candidate["area"]:
                        candidate["hwnd"] = hwnd
                        candidate["area"] = area
            except Exception:
                pass
            return True

        callback = _WNDENUMPROC(enum_cb)
        _user32.EnumWindows(callback, 0)
        return int(candidate["hwnd"])

    def matches_target_process(self, process_name: Optional[str]) -> bool:
        """
        True when *process_name* passes the configured allowlist.

        Matching is a case-insensitive substring test so "winrr" still catches
        WinRR.exe, while a wrapper/emulator exe can be added through config.
        """
        if not process_name:
            return False
        lowered = str(process_name).lower()
        return any(token in lowered for token in self.target_process_names)

    @_dpi_aware
    def auto_bind_game_window(self) -> bool:
        """Finds and binds to the game window dynamically without a hardcoded PID."""
        windows = self.list_available_windows()

        # Priority 1: configured game executable (required in REAL_GAME mode)
        for w in windows:
            if not w["is_assistant"] and self.matches_target_process(w["process"]):
                if self.bind_window_by_hwnd(w["hwnd"]):
                    logger.debug(f"Auto-bound to {w['process']} (HWND: {w['hwnd']}, PID: {w['pid']})")
                    return True

        # The game can own an inactive or hidden top-level window. Locate it by
        # PID as a fallback so a rebind does not depend on window visibility.
        if IS_WINDOWS:
            for proc in psutil.process_iter(["pid", "name"]):
                if not self.matches_target_process(proc.info.get("name")):
                    continue
                hwnd = self._find_window_for_process(int(proc.info["pid"]))
                if hwnd and self.bind_window_by_hwnd(hwnd):
                    logger.debug(f"Auto-bound to hidden {proc.info.get('name')} window (HWND: {hwnd}, PID: {proc.info['pid']})")
                    return True

        if self.source == CaptureSource.REAL_GAME:
            logger.warning(
                f"Game process not found among visible windows (allowlist: {self.target_process_names})."
            )
            return False

        # Priority 2: Window title containing 'Rush Royale' (for other sources)
        for w in windows:
            if not w["is_assistant"] and "rush royale" in w["title"].lower():
                if self.bind_window_by_hwnd(w["hwnd"]):
                    logger.debug(f"Auto-bound to window title: {w['title']}")
                    return True

        return False

    @_dpi_aware
    def bind_window_by_hwnd(self, hwnd: int) -> bool:
        if not IS_WINDOWS:
            return False

        attach_windows_desktop_station()

        if not _user32.IsWindow(hwnd):
            self.last_error_message = f"Invalid window handle: {hwnd}"
            return False

        if self.assistant_hwnd != 0 and hwnd == self.assistant_hwnd:
            self.last_error_message = "ERROR: Target window is the assistant itself."
            logger.error(self.last_error_message)
            return False

        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            pname = psutil.Process(pid.value).name()
        except Exception:
            pname = "unknown"

        # PRIMARY: in REAL_GAME mode the bound process must pass the allowlist
        if self.source == CaptureSource.REAL_GAME and not self.matches_target_process(pname):
            self.last_error_message = (
                f"ERROR: Target process '{pname}' is not in the game allowlist "
                f"{self.target_process_names} in REAL GAME mode."
            )
            logger.error(self.last_error_message)
            return False

        length = _user32.GetWindowTextLengthW(hwnd)
        buff = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buff, length + 1)
        title = buff.value.replace("\r", "").replace("\n", "").strip()

        crect = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(crect))
        w = max(0, crect.right - crect.left)
        h = max(0, crect.bottom - crect.top)
        if w < 100 or h < 100:
            self.last_error_message = f"Target client area is unusable ({w}x{h})."
            return False

        wrect = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(wrect))

        self.target_hwnd = hwnd
        self.target_pid = pid.value
        self.target_process_name = pname
        self.target_title = title
        self.target_window_rect = (wrect.left, wrect.top, wrect.right, wrect.bottom)
        self.target_client_rect = (crect.left, crect.top, crect.right, crect.bottom)
        self.target_client_size = (w, h)
        self.last_error_message = ""

        # Reset everything that is tied to the previous window
        self._release_gdi_cache()
        self._pw_flags = None
        self._last_good_frame = None
        self._monitor_cache_key = None
        self._obstruction_next_check = 0.0
        self._check_state.clear()
        if self._bettercam_instance is not None:
            self._init_dxgi(self._target_monitor_output_index(hwnd), force=True)

        logger.info(
            f"Bound target: {pname} (PID: {pid.value}, HWND: {hwnd}, Client: {w}x{h}, Title: '{title}')"
        )
        return True

    @_dpi_aware
    def refresh_target_geometry(self) -> bool:
        """Updates client/window rectangles and the client origin (screen coords)."""
        if not IS_WINDOWS or not self.target_hwnd:
            return False
        if not _user32.IsWindow(self.target_hwnd):
            return False

        crect = wintypes.RECT()
        wrect = wintypes.RECT()
        point = wintypes.POINT(0, 0)
        _user32.GetClientRect(self.target_hwnd, ctypes.byref(crect))
        _user32.GetWindowRect(self.target_hwnd, ctypes.byref(wrect))
        _user32.ClientToScreen(self.target_hwnd, ctypes.byref(point))
        w = crect.right - crect.left
        h = crect.bottom - crect.top

        self.target_client_rect = (crect.left, crect.top, crect.right, crect.bottom)
        self.target_window_rect = (wrect.left, wrect.top, wrect.right, wrect.bottom)
        self.target_client_size = (w, h)
        self._client_origin = (point.x, point.y)
        return w > 50 and h > 50

    # ------------------------------------------------------------------ pacing / strides
    def _pace(self) -> None:
        """Deadline-based frame pacing: flat, drift-free frame rate."""
        if self.max_fps <= 0:
            return
        interval = 1.0 / self.max_fps
        now = time.perf_counter()
        if self._next_deadline <= 0.0 or now > self._next_deadline + interval:
            self._next_deadline = now  # first call, or we fell behind: resync
        elif now < self._next_deadline:
            time.sleep(self._next_deadline - now)
        self._next_deadline += interval

    def _check_due(self, kind: str, backend: str, interval: float) -> bool:
        """Time-based stride. Always due on a backend switch or while frames are failing."""
        now = time.monotonic()
        last_t, last_backend = self._check_state.get(kind, (0.0, ""))
        if backend != last_backend or self.consecutive_invalid_frames > 0 or (now - last_t) >= interval:
            self._check_state[kind] = (now, backend)
            return True
        return False

    # ------------------------------------------------------------------ main entry
    @_dpi_aware
    def capture_frame(self) -> Tuple[Optional[np.ndarray], bool]:
        """
        Captures a frame according to the selected source with strict fallback hierarchy:
        DXGI when the game is visible and unobstructed, otherwise isolated PrintWindow.

        Returns (frame_bgr, is_mock). `self.last_frame_is_new` / `self.frame_id` tell the
        caller whether the pixels changed since the previous call (static scene) so the
        vision pipeline can skip re-processing identical frames.
        """
        if getattr(self, "_closed", False):
            return None, False

        with self._capture_lock:
            if getattr(self, "_closed", False):
                return None, False
            return self._capture_frame_locked()

    def _capture_frame_locked(self) -> Tuple[Optional[np.ndarray], bool]:
        self._pace()
        start_t = time.perf_counter()

        # 1. EXPLICIT MOCK SIMULATOR MODE
        if self.source == CaptureSource.MOCK_SIMULATOR:
            if self.mock_simulator is None:
                self.mock_simulator = MockMatchSimulator()
            frame, _ = self.mock_simulator.tick()
            self.frame_id += 1
            self.last_frame_is_new = True
            self._update_timing(start_t, frame.shape[:2])
            return frame, True

        # 2. REAL GAME SOURCE
        if not IS_WINDOWS:
            self.last_error_message = "Real game capture only supported on Windows."
            return None, False
        attach_windows_desktop_station()

        # Ensure target HWND is bound
        if not self.target_hwnd or not _user32.IsWindow(self.target_hwnd):
            if not self.auto_bind_game_window():
                self.last_error_message = "Rush Royale (WinRR.exe) window not found."
                return None, False

        # HARD TARGET VALIDATION (strided: identity does not change between frames)
        if self._check_due("identity", "", IDENTITY_CHECK_INTERVAL_S):
            self._identity_result = self.self_capture_detector.validate_target_identity(
                self.target_hwnd, self.target_pid, self.target_process_name
            )
        valid_id, id_msg = self._identity_result
        if not valid_id:
            self.last_error_message = f"CAPTURE ERROR: Invalid target window ({id_msg})"
            logger.error(
                f"TARGET HWND: {self.target_hwnd}, PID: {self.target_pid}, PROCESS: {self.target_process_name}, TITLE: '{self.target_title}' | "
                f"ASSISTANT HWND: {self.assistant_hwnd}, PID: {os.getpid()}"
            )
            return None, False

        if _user32.IsIconic(self.target_hwnd):
            self.last_error_message = "Target window is minimized."
            return None, False

        if not self.refresh_target_geometry():
            self.last_error_message = "Target window is gone or has an invalid client area."
            return None, False
        w, h = self.target_client_size
        if w < 100 or h < 100:
            self.last_error_message = f"Invalid client dimensions ({w}x{h})."
            return None, False

        frame_bgr: Optional[np.ndarray] = None
        backend_used = ""
        is_new = True
        content_checked = False

        # --- DXGI fast path (only when nothing covers the game)
        if self._dxgi_eligible():
            result = self._capture_dxgi(self.target_hwnd, w, h)
            if result is not None:
                frame_bgr, is_new = result
                backend_used = "DXGI-Desktop-Duplication"

                if not is_new:
                    # Static scene: the cached frame was already fully validated.
                    self.capture_backend = backend_used
                    self.last_frame_is_new = False
                    self._update_timing(start_t, frame_bgr.shape[:2])
                    return frame_bgr, False

                if self._check_due("content", "DXGI", CONTENT_CHECK_INTERVAL["DXGI"]):
                    valid_content, cmsg = self.self_capture_detector.inspect_frame_content(
                        frame_bgr, self.target_hwnd, self.target_pid
                    )
                    if not valid_content:
                        logger.warning(f"DXGI captured assistant UI: {cmsg}. Falling back to PrintWindow.")
                        # Use isolated PrintWindow briefly, then recheck DXGI.
                        self._dxgi_backoff_until = time.monotonic() + 5.0
                        frame_bgr = None
                        backend_used = ""
                    else:
                        content_checked = True

        # --- Fallback: PrintWindow - window-isolated, immune to overlapping windows
        if frame_bgr is None:
            frame_bgr = self._capture_printwindow(self.target_hwnd, w, h)
            is_new = True
            if frame_bgr is not None:
                backend_used = "PrintWindow-PW_RENDERFULLCONTENT"

        # STRICT RULE: Never silently fall back to Desktop capture or Mock in REAL_GAME mode!
        if frame_bgr is None:
            self.last_error_message = (
                "CAPTURE FAILED: All window capture backends failed for WinRR.exe. "
                "Silent desktop fallback is prohibited in REAL GAME mode."
            )
            return None, False

        key = _backend_key(backend_used)
        self.capture_backend = backend_used
        # One independent copy serves both the raw-frame debug dump and static-scene reuse.
        stored = frame_bgr.copy() if self.raw_frame_copy else frame_bgr
        self.last_raw_captured_frame = stored

        # Hard Self-Capture Content Check (strided)
        if not content_checked and self._check_due("content", key, CONTENT_CHECK_INTERVAL[key]):
            valid_content, cmsg = self.self_capture_detector.inspect_frame_content(
                frame_bgr, self.target_hwnd, self.target_pid
            )
            if not valid_content:
                self._record_invalid_frame(f"FRAME INVALID: {cmsg}")
                return None, False

        # Fast Frame Validation (strided on DXGI, every frame on PrintWindow)
        if self._check_due("validate", key, VALIDATE_INTERVAL[key]):
            val_result = self.frame_validator.validate(frame_bgr, target_hwnd=self.target_hwnd, deep_check=False)
            self.last_validation = val_result
            if not val_result.is_valid:
                self._record_invalid_frame(f"FRAME INVALID: {val_result.failure_reason}")
                return None, False

        self.consecutive_invalid_frames = 0
        self.last_error_message = ""
        self._last_good_frame = stored
        self._last_good_origin = self._client_origin
        self._last_new_frame_t = time.monotonic()
        self.frame_id += 1
        self.last_frame_is_new = True
        self._update_timing(start_t, frame_bgr.shape[:2])
        return frame_bgr, False

    def _record_invalid_frame(self, message: str) -> None:
        """Records an invalid frame and periodically rebuilds stale capture state."""
        self.consecutive_invalid_frames += 1
        self.last_error_message = message
        if self.consecutive_invalid_frames < INVALID_FRAME_RECOVERY_THRESHOLD:
            return
        logger.warning("Too many invalid frames; rebinding the game window and checking capture backends.")
        self._release_gdi_cache()
        self._pw_flags = None
        self._last_good_frame = None
        if not getattr(self, "_dxgi_screen_share_detected", False):
            self._dxgi_backoff_until = 0.0
        if self.auto_bind_game_window() and self.preferred_backend in ("DXGI", "AUTO"):
            self._init_dxgi(self._target_monitor_output_index(), force=True)
        self.consecutive_invalid_frames = 0

    # ------------------------------------------------------------------ PrintWindow
    def _ensure_dib(self, width: int, height: int) -> bool:
        """(Re)creates the persistent memory DC + top-down 32-bit DIB section."""
        if self._mem_dc and self._dib and self._dib_size == (width, height):
            return True
        self._release_gdi_cache()

        screen_dc = _user32.GetDC(None)
        if not screen_dc:
            return False
        try:
            mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        finally:
            _user32.ReleaseDC(None, screen_dc)
        if not mem_dc:
            return False

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        p_bits = ctypes.c_void_p()
        dib = _gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(p_bits), None, 0)
        if not dib or not p_bits.value:
            if dib:
                _gdi32.DeleteObject(dib)
            _gdi32.DeleteDC(mem_dc)
            return False

        self._old_bitmap = _gdi32.SelectObject(mem_dc, dib)
        self._mem_dc = mem_dc
        self._dib = dib
        self._dib_ptr = int(p_bits.value)
        self._dib_size = (width, height)
        buf = (ctypes.c_ubyte * (width * height * 4)).from_address(self._dib_ptr)
        self._dib_view = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
        return True

    def _capture_printwindow(self, hwnd: int, width: int, height: int) -> Optional[np.ndarray]:
        """Isolated PrintWindow capture with a persistent DIB section (pure Win32 GDI).

        Uses PW_CLIENTONLY so the bitmap (client-sized) matches what is rendered;
        without it a window with a frame/title bar came out shifted and cropped.
        """
        if not IS_WINDOWS or not hwnd or getattr(self, "_closed", False):
            return None

        if hasattr(_user32, "IsHungAppWindow") and _user32.IsHungAppWindow(hwnd):
            logger.debug(f"Target window {hwnd} is not responding (hung); skipping PrintWindow.")
            return None

        with self._gdi_lock:
            if getattr(self, "_closed", False):
                return None
            try:
                if not self._ensure_dib(width, height):
                    return None
                # Zero the surface so a failed paint shows up as black (and is rejected by
                # the validator) instead of silently returning the previous frame.
                ctypes.memset(self._dib_ptr, 0, width * height * 4)

                if self._pw_flags is not None:
                    candidates = (self._pw_flags,)
                else:
                    candidates = (PW_CLIENTONLY | PW_RENDERFULLCONTENT, PW_CLIENTONLY)
                ok = False
                for flags in candidates:
                    if _user32.PrintWindow(hwnd, self._mem_dc, flags):
                        self._pw_flags = flags
                        ok = True
                        break
                if not ok:
                    self._pw_flags = None
                    return None

                _gdi32.GdiFlush()
                if (
                    _HAVE_RR_CORE
                    and hasattr(_rr_core, "bgra_ptr_to_bgr_roi_into_py")
                    and self._dib_ptr
                ):
                    out_bgr = np.empty((height, width, 3), dtype=np.uint8)
                    if _rr_core.bgra_ptr_to_bgr_roi_into_py(
                        int(self._dib_ptr),
                        int(width),
                        int(height),
                        0,
                        0,
                        int(width),
                        int(height),
                        int(out_bgr.ctypes.data),
                    ):
                        return out_bgr
                # Zero-copy view of the DIB -> single conversion/copy into a fresh BGR frame.
                return cv2.cvtColor(self._dib_view, cv2.COLOR_BGRA2BGR)
            except Exception as e:
                logger.debug(f"PrintWindow capture error: {e}")
                return None

    def _release_gdi_cache(self) -> None:
        """Frees the persistent PrintWindow surface (safe to call repeatedly)."""
        # The capture thread paints into this DIB while holding _gdi_lock.
        # Previously a timed-out acquire fell through and deleted the surface
        # anyway, which crashed the capture thread with an access violation
        # (see debug/assistant_crash.log).
        if not self._gdi_lock.acquire(timeout=2.0):
            logger.warning("PrintWindow surface is busy; skipping release to avoid a use-after-free.")
            return
        try:
            self._dib_view = None
            mem_dc, dib, old = self._mem_dc, self._dib, self._old_bitmap
            self._mem_dc = None
            self._dib = None
            self._old_bitmap = None
            self._dib_ptr = 0
            self._dib_size = (0, 0)
            if mem_dc:
                try:
                    if old:
                        _gdi32.SelectObject(mem_dc, old)
                except Exception:
                    pass
                try:
                    if dib:
                        _gdi32.DeleteObject(dib)
                except Exception:
                    pass
                try:
                    _gdi32.DeleteDC(mem_dc)
                except Exception:
                    pass
        finally:
            self._gdi_lock.release()

    # ------------------------------------------------------------------ DXGI
    def _capture_dxgi(self, hwnd: int, width: int, height: int) -> Optional[Tuple[np.ndarray, bool]]:
        """DXGI Desktop Duplication, region-grabbed straight in BGR.

        Returns (frame, is_new) or None. When the screen did not change (BetterCam returns
        None for 'no new frame') the last validated frame is served as is_new=False, instead
        of dropping to the slow PrintWindow path as the old code did.
        """
        with self._dxgi_lock:
            if not self._dxgi_available or self._bettercam_instance is None:
                return None
            try:
                info = self._query_monitor(hwnd)
                if info is None:
                    return None
                monitor_rect, monitor_index = info
                if monitor_rect != self._dxgi_bound_rect:
                    self._dxgi_monitor_rect = monitor_rect
                    self._init_dxgi(monitor_index)
                    if self._bettercam_instance is None:
                        return None

                # Client region relative to the duplicated monitor
                ox, oy = self._client_origin
                x1 = ox - monitor_rect[0]
                y1 = oy - monitor_rect[1]
                x2 = x1 + width
                y2 = y1 + height
                mon_w = monitor_rect[2] - monitor_rect[0]
                mon_h = monitor_rect[3] - monitor_rect[1]
                if x1 < 0 or y1 < 0 or x2 > mon_w or y2 > mon_h:
                    return None

                camera = self._bettercam_instance
                region = (x1, y1, x2, y2)
                frame = camera.grab(region=region)
                if frame is None and not getattr(self, "_closed", False):
                    # Brief 1ms yield if desktop duplication didn't have a fresh frame ready yet,
                    # avoiding a busy-spin loop that hammers the DirectX driver thousands of times.
                    time.sleep(0.001)
                    frame = camera.grab(region=region)

                if frame is not None:
                    if frame.ndim != 3 or frame.shape[0] != height or frame.shape[1] != width:
                        return None
                    if frame.shape[2] == 4:
                        frame = fast_bgra_to_bgr_roi(frame)
                    return frame, True

                # No new frame: static scene. Serve the last good frame for a while, then
                # let one PrintWindow capture confirm the game is still alive.
                good = self._last_good_frame
                if (
                    good is not None
                    and good.shape[0] == height
                    and good.shape[1] == width
                    and self._last_good_origin == self._client_origin
                    and (time.monotonic() - self._last_new_frame_t) <= DXGI_STATIC_CACHE_S
                ):
                    return (good.copy() if self.raw_frame_copy else good), False
                return None
            except Exception as e:
                err_str = str(e).lower()
                is_access_denied = "-2147024891" in err_str or "access denied" in err_str or "0x80070005" in err_str
                if is_access_denied:
                    self._dxgi_screen_share_detected = True
                    self._dxgi_backoff_until = time.monotonic() + 60.0
                    logger.warning(
                        "DXGI capture blocked by screen demonstration / streaming (E_ACCESSDENIED). "
                        "Safely falling back to PrintWindow for 60s."
                    )
                else:
                    self._dxgi_backoff_until = time.monotonic() + 15.0
                    logger.warning(
                        f"DXGI capture error (screen sharing active or display mode change): {e}. "
                        "Safely backing off and falling back to PrintWindow."
                    )
                self._shutdown_dxgi()
                return None

    # ------------------------------------------------------------------ benchmark
    @_dpi_aware
    def benchmark_backends(self) -> Dict[str, float]:
        """Benchmarks available backends and returns measured FPS for each."""
        results = {"PrintWindow": 0.0, "WGC": 0.0, "DXGI": 0.0}
        if not self.target_hwnd or not self.refresh_target_geometry():
            return results

        w, h = self.target_client_size

        t0 = time.perf_counter()
        pw_count = 0
        while time.perf_counter() - t0 < 0.5:
            if self._capture_printwindow(self.target_hwnd, w, h) is not None:
                pw_count += 1
        results["PrintWindow"] = round(pw_count / max(0.001, time.perf_counter() - t0), 1)

        if self._dxgi_available:
            t0 = time.perf_counter()
            dx_count = 0
            while time.perf_counter() - t0 < 0.5:
                if self._capture_dxgi(self.target_hwnd, w, h) is not None:
                    dx_count += 1
            results["DXGI"] = round(dx_count / max(0.001, time.perf_counter() - t0), 1)

        self.backend_benchmarks = results
        logger.info(f"Capture Backend Benchmarks: {results}")
        return results

    # ------------------------------------------------------------------ explicit desktop mode
    def capture_explicit_desktop(self, region: Optional[Tuple[int, int, int, int]] = None) -> Optional[np.ndarray]:
        """MSS capture: Allowed ONLY for explicit Desktop/Region mode."""
        sct = getattr(self._mss_local, "sct", None)
        if sct is None:
            import mss
            sct = mss.mss()  # created once per thread instead of on every call
            self._mss_local.sct = sct
        if region:
            rx, ry, rw, rh = region
            bbox = {"top": ry, "left": rx, "width": rw, "height": rh}
        else:
            bbox = sct.monitors[1]
        img = np.array(sct.grab(bbox))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    # ------------------------------------------------------------------ timing / diagnostics
    def _update_timing(self, start_t: float, shape: Tuple[int, int]) -> None:
        """current_fps is the real frame-to-frame rate seen by the caller;
        capture_ms is the cost of this capture call alone."""
        now = time.perf_counter()
        capture_ms = (now - start_t) * 1000.0
        self.capture_ms = round(capture_ms if self.capture_ms <= 0.0 else self.capture_ms * 0.85 + capture_ms * 0.15, 2)
        if self._last_return_t > 0.0:
            instantaneous_fps = 1.0 / max(1e-3, now - self._last_return_t)
            self.current_fps = round(
                instantaneous_fps if self.current_fps <= 0.0 else self.current_fps * 0.85 + instantaneous_fps * 0.15,
                1,
            )
        self._last_return_t = now
        self.last_frame_time = time.monotonic()
        self.last_frame_shape = shape

    def get_diagnostics(self) -> Dict[str, Any]:
        """Returns comprehensive capture diagnostics."""
        is_visible = False
        is_minimized = False
        if IS_WINDOWS and self.target_hwnd:
            is_visible = bool(_user32.IsWindowVisible(self.target_hwnd))
            is_minimized = bool(_user32.IsIconic(self.target_hwnd))

        target_not_assistant = (
            self.target_hwnd != 0
            and self.assistant_hwnd != 0
            and self.target_hwnd != self.assistant_hwnd
        )

        val_status = "NOT_EVALUATED"
        val_failed_checks = []
        if self.last_validation:
            val_status = self.last_validation.status
            val_failed_checks = self.last_validation.checks_failed

        return {
            "source": self.source.value,
            "target_process": self.target_process_name or "None",
            "target_pid": self.target_pid,
            "target_hwnd": self.target_hwnd,
            "assistant_hwnd": self.assistant_hwnd,
            "target_not_assistant": target_not_assistant,
            "window_visible": is_visible,
            "window_minimized": is_minimized,
            "client_size": f"{self.target_client_size[0]} x {self.target_client_size[1]}",
            "capture_backend": self.capture_backend,
            "fps": self.current_fps,
            "capture_ms": self.capture_ms,
            "frame_id": self.frame_id,
            "frame_is_new": self.last_frame_is_new,
            "dxgi_available": self._dxgi_available,
            "dxgi_output": self._dxgi_output_index,
            "target_obstructed": self._obstructed,
            "frame_size": f"{self.last_frame_shape[1]} x {self.last_frame_shape[0]}",
            "last_frame_hash": self.frame_validator.last_frame_hash or "N/A",
            "validator_status": val_status,
            "validator_failed_checks": val_failed_checks,
            "is_recursive": self.self_capture_detector.is_recursion_detected,
            "is_black_frame": getattr(self.frame_validator, "is_black_frame", False),
            "backend_benchmarks": self.backend_benchmarks,
            "last_error": self.last_error_message or "None",
        }

    def close(self) -> None:
        """Explicitly releases native capture resources; safe to call repeatedly."""
        if getattr(self, "_closed", False):
            return
        self._closed = True
        if getattr(self, "_atexit_callback", None) is not None:
            try:
                atexit.unregister(self._atexit_callback)
            except Exception:
                pass
        try:
            self._release_gdi_cache()
        finally:
            try:
                self._shutdown_dxgi()
            finally:
                if getattr(self, "_timer_period_active", False):
                    try:
                        _winmm.timeEndPeriod(1)
                    except Exception:
                        pass
                    self._timer_period_active = False
                try:
                    sct = getattr(getattr(self, "_mss_local", None), "sct", None)
                    if sct is not None:
                        sct.close()
                except Exception:
                    pass

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
