"""
Rushcode - Main Application Entrypoint.
"""

from __future__ import annotations

import argparse
import faulthandler
import logging
import logging.handlers
import os
import sys
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APPLICATION_ROOT = (
    Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else PROJECT_ROOT
)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import AssistantConfig, CaptureSource

_fault_log_handle = None

LOG_MAX_BYTES = 10485760  # 10 MB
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
        self._counts = {}
        self._last_reset = time.monotonic()

    def filter(self, record: logging.LogRecord) -> bool:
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

        decision = (count & (count - 1)) == 0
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

        debug_dir = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "Rushcode" / "debug"
        debug_dir.mkdir(parents=True, exist_ok=True)

    log_path = debug_dir / "assistant.log"

    try:
        if log_path.is_file() and log_path.stat().st_size > LOG_MAX_BYTES * 2:
            log_path.unlink()
    except OSError:
        pass

    repeat_filter = RepeatCollapseFilter()

    file_handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    file_handler.addFilter(repeat_filter)
    handlers: list[logging.Handler] = [file_handler]
    if sys.stderr is not None:
        stream_handler = logging.StreamHandler()
        stream_handler.addFilter(repeat_filter)
        handlers.append(stream_handler)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
        force=True,
    )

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
        logger.critical(
            f"Uncaught exception in thread {args.thread.name}:",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    threading.excepthook = handle_thread_exception


def interval_to_vision_fps(interval_ms: int) -> int:
    """Milliseconds between vision samples -> `vision_fps`, clamped 1..60."""
    try:
        ms = max(1, int(interval_ms))
    except (TypeError, ValueError):
        return 15
    return max(1, min(60, int(round(1000.0 / ms))))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rushcode Game Assistant")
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
    parser.add_argument(
        "--no-banner",
        action="store_true",
        help="Disable animated startup skull banner",
    )
    parser.add_argument(
        "--legacy-ui",
        action="store_true",
        help="Use legacy PyQt6 widgets instead of Hybrid Rushcode UI",
    )
    parser.add_argument(
        "--lightweight",
        "--webview2",
        action="store_true",
        help="Launch Qt-free WebView2/Edge shell + Rust Direct2D ESP overlay",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run headless Rust WebUI server + Direct2D ESP without browser/Qt",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.no_banner:
        from app.banner import play_startup_animation

        play_startup_animation(enabled=True)
    setup_logging(level=logging.DEBUG if args.debug else logging.INFO)
    setup_exception_hook()

    logger = logging.getLogger("Main")
    logger.info("Initializing Rushcode...")

    use_lightweight = (
        bool(getattr(args, "lightweight", False))
        or bool(getattr(args, "headless", False))
        or os.environ.get("RUSHCODE_LIGHTWEIGHT", "").strip().lower() in ("1", "true", "yes")
    )
    if use_lightweight:
        from ui.lightweight_shell import run_lightweight

        return run_lightweight(args)

    from PyQt6.QtWidgets import QApplication
    from ui.main_window import MainWindow
    from ui.theme import DARK_STYLESHEET

    config = AssistantConfig.load()
    if args.mock:
        config.capture_source = CaptureSource.MOCK_SIMULATOR
        config.board_source = "CV"
        config.video_capture_disabled = False
        config.save_on_close = False
    if args.window:
        config.target_window_title = args.window
    if args.interval:
        config.vision_fps = interval_to_vision_fps(args.interval)
    if getattr(args, "legacy_ui", False):
        config.use_hybrid_ui = False

    if bool(getattr(config, "use_hybrid_ui", True)):
        try:
            from ui.hybrid_shell import register_hybrid_scheme

            register_hybrid_scheme()
        except Exception as exc:
            logger.warning("Hybrid WebEngine scheme registration skipped: %s", exc)

    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("rushcode.app.v1")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("Rushcode")
    app.setOrganizationName("Rushcode")
    app.setStyleSheet(DARK_STYLESHEET)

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
