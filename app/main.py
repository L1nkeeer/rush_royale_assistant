"""
Rush Royale AI Game Assistant - Main Application Entrypoint.
"""

from __future__ import annotations

import argparse
import faulthandler
import logging
import logging.handlers
import sys
import time
from pathlib import Path

import os
import threading

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
APPLICATION_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else PROJECT_ROOT
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication

from app.config import AssistantConfig, CaptureSource
from ui.main_window import MainWindow
from ui.theme import DARK_STYLESHEET


_fault_log_handle = None

# Rotating diagnostics: 10 MB x 5 keeps recent history without letting a single
# session produce a 100 MB text file.
LOG_MAX_BYTES = 10 * 1024 * 1024
LOG_BACKUP_COUNT = 5


class RepeatCollapseFilter(logging.Filter):
    """
    Collapses identical, rapidly repeating records.

    A single broken paint path used to write 57k identical tracebacks into
    debug/assistant.log in one session and bury every other message.  Records are
    emitted on counts 1, 2, 4, 8, ... (log2 backoff) with the repeat count in the
    message, and the counters reset after a quiet period so a later burst is
    visible again.
    """

    def __init__(self, reset_after_seconds: float = 300.0, max_keys: int = 5000):
        super().__init__()
        self.reset_after_seconds = reset_after_seconds
        self.max_keys = max_keys
        self._counts: dict[tuple[str, int, str], int] = {}
        self._last_reset = time.monotonic()

    def filter(self, record: logging.LogRecord) -> bool:
        # The same filter instance sits on every handler, and logging calls
        # filters once per handler.  Without this marker a brand-new record
        # was counted twice, so the file log labelled every first occurrence
        # "(repeated 2x)" and genuine repeats were halved (2 -> 4).
        decision = getattr(record, "_repeat_decision", None)
        if decision is not None:
            return decision

        now = time.monotonic()
        if now - self._last_reset > self.reset_after_seconds:
            self._counts.clear()
            self._last_reset = now

        try:
            key = (record.name, record.levelno, record.getMessage())
        except Exception:
            record._repeat_decision = True
            return True

        count = self._counts.get(key, 0) + 1
        self._counts[key] = count

        if len(self._counts) > self.max_keys:
            self._counts.clear()
            self._counts[key] = count

        decision = (count & (count - 1)) == 0  # emit on 1, 2, 4, 8...
        if decision and count > 1:
            record.msg = f"{record.getMessage()} (repeated {count}x)"
            record.args = ()
        record._repeat_decision = decision
        return decision


def setup_logging(level: int = logging.INFO) -> None:
    """Configure console + persistent diagnostics for unexpected exits."""
    global _fault_log_handle
    try:
        debug_dir = APPLICATION_ROOT / "debug"
        debug_dir.mkdir(parents=True, exist_ok=True)
    except (PermissionError, OSError):
        import tempfile
        debug_dir = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "RushRoyaleAI" / "debug"
        try:
            debug_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            debug_dir = Path(tempfile.gettempdir())
    log_path = debug_dir / "assistant.log"
    # A legacy log from before rotation can be 100+ MB.  Rotating it would just
    # rename it to assistant.log.1 and keep the bytes, so drop oversized files
    # once at startup instead.
    try:
        if log_path.is_file() and log_path.stat().st_size > LOG_MAX_BYTES * 2:
            log_path.unlink()
    except OSError:
        pass
    repeat_filter = RepeatCollapseFilter()
    # A long session used to grow this file past 100 MB: every frame loop line
    # was appended and nothing ever trimmed it.  Rotate instead.
    file_handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    stream_handler = logging.StreamHandler()
    # Handler-level filters see every record, including records propagated from
    # module loggers, which logger-level filters would not.
    file_handler.addFilter(repeat_filter)
    stream_handler.addFilter(repeat_filter)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[stream_handler, file_handler],
        force=True,
    )
    # Native capture/Qt faults cannot be caught by a Python try/except. Keep a
    # small faulthandler trail so the next restart identifies the failing
    # thread instead of looking like a silent crash.
    if _fault_log_handle is None:
        try:
            _fault_log_handle = open(debug_dir / "assistant_crash.log", "a", encoding="utf-8")
            faulthandler.enable(_fault_log_handle, all_threads=True)
        except Exception:
            _fault_log_handle = None


def setup_exception_hook() -> None:
    """Installs global exception hook so uncaught PyQt/thread exceptions are logged to assistant.log."""
    def handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger = logging.getLogger("CrashHandler")
        logger.critical("Uncaught top-level exception:", exc_info=(exc_type, exc_value, exc_traceback))
    sys.excepthook = handle_exception

    def handle_thread_exception(args):
        logger = logging.getLogger("CrashHandler")
        logger.critical(f"Uncaught exception in thread {args.thread.name}:", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    threading.excepthook = handle_thread_exception


def interval_to_vision_fps(interval_ms: int) -> int:
    """Milliseconds between vision samples -> `vision_fps`, clamped 1..60."""
    try:
        ms = max(1, int(interval_ms))
    except (TypeError, ValueError):
        return 15
    return max(1, min(60, int(round(1000.0 / ms))))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rush Royale AI Game Assistant")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run in mock/simulation mode with synthetic frames",
    )
    parser.add_argument(
        "--window",
        type=str,
        default=None,
        help="Target window title substring to capture (e.g. 'Rush Royale')",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Vision sampling interval in milliseconds (sets vision_fps; default: ~67ms / 15 FPS)",
    )
    parser.add_argument(
        "--auto-start",
        action="store_true",
        help="Automatically begin recording on launch",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable detailed debug logging",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    setup_logging(level=logging.DEBUG if args.debug else logging.INFO)
    setup_exception_hook()
    logger = logging.getLogger("Main")
    logger.info("Initializing Rush Royale AI Game Assistant...")

    # Load configuration
    config = AssistantConfig.load()
    if args.mock:
        config.capture_source = CaptureSource.MOCK_SIMULATOR
        # A simulated run must not overwrite the persisted real-game capture
        # source: closing the window after `--mock` used to leave config.json
        # pointing at the simulator, so the next plain launch captured nothing.
        config.save_on_close = False
    if args.window:
        config.target_window_title = args.window
    if args.interval:
        # `capture_interval_ms` used to absorb this flag and was never read, so
        # the option silently did nothing.  The vision loop is the one that
        # samples frames for the detector, so the interval drives its rate.
        config.vision_fps = interval_to_vision_fps(args.interval)

    # Set AppUserModelID on Windows so taskbar groups under the application
    # and displays the application icon instead of python.exe.
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "rushroyale.ai.assistant.v1"
            )
        except Exception:
            pass

    # Start Qt Application
    app = QApplication(sys.argv)
    app.setApplicationName("Rush Royale AI Assistant")
    app.setOrganizationName("Antigravity")
    app.setStyleSheet(DARK_STYLESHEET)
    # Dark title bars are installed per dialog (`install_dark_titlebar`), not as
    # an application-wide event filter: see `ui/theme.py` for the reason.

    # Generated window icon (silently skipped if the asset is missing).
    from PyQt6.QtGui import QIcon

    icon_candidates = (
        Path(APPLICATION_ROOT) / "assets" / "ui" / "app_icon.ico",
        Path(PROJECT_ROOT) / "assets" / "ui" / "app_icon.ico",
        Path(APPLICATION_ROOT) / "assets" / "ui" / "app_icon.png",
        Path(PROJECT_ROOT) / "assets" / "ui" / "app_icon.png",
        Path(APPLICATION_ROOT) / "assets" / "ui" / "logo_mark.svg",
        Path(PROJECT_ROOT) / "assets" / "ui" / "logo_mark.svg",
    )
    loaded_icon = None
    for icon_path in icon_candidates:
        if icon_path.is_file():
            icon = QIcon(str(icon_path))
            if not icon.isNull():
                loaded_icon = icon
                app.setWindowIcon(icon)
                break

    window = MainWindow(config)
    if loaded_icon is not None and not loaded_icon.isNull():
        window.setWindowIcon(loaded_icon)
    window.show()

    if args.auto_start:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(600, window._start_recording)

    logger.info("Application started successfully in OBSERVE mode.")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
