"""
Rush Royale AI Game Assistant - Main Application Entrypoint.
"""

from __future__ import annotations

import argparse
import faulthandler
import logging
import sys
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
from ui.theme import DARK_STYLESHEET, DarkDialogFilter


_fault_log_handle = None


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
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    stream_handler = logging.StreamHandler()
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
        help="Frame capture interval in milliseconds (default: 250ms)",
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
    if args.window:
        config.target_window_title = args.window
    if args.interval:
        config.capture_interval_ms = args.interval

    # Start Qt Application
    app = QApplication(sys.argv)
    app.setApplicationName("Rush Royale AI Assistant")
    app.setOrganizationName("Antigravity")
    app.setStyleSheet(DARK_STYLESHEET)
    # Dialogs get the same dark chrome as the frameless main window.
    app.installEventFilter(DarkDialogFilter(app))

    # Generated window icon (silently skipped if the asset is missing).
    from PyQt6.QtGui import QIcon

    icon_candidates = (
        Path(APPLICATION_ROOT) / "assets" / "ui" / "app_icon.ico",
        Path(PROJECT_ROOT) / "assets" / "ui" / "app_icon.ico",
        Path(APPLICATION_ROOT) / "assets" / "ui" / "logo_mark.svg",
        Path(PROJECT_ROOT) / "assets" / "ui" / "logo_mark.svg",
    )
    for icon_path in icon_candidates:
        if icon_path.is_file():
            icon = QIcon(str(icon_path))
            if not icon.isNull():
                app.setWindowIcon(icon)
            break

    window = MainWindow(config)
    window.show()

    if args.auto_start:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(600, window._start_recording)

    logger.info("Application started successfully in OBSERVE mode.")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
