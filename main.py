"""
Rush Royale AI Game Assistant - Root Entrypoint.
Delegates to app.main for application startup.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


# Make the bundled Qt DLL directory win over any Qt installation in PATH.
# This runs before app.main imports PyQt6.QtWidgets, which avoids the common
# Windows "procedure not found" error caused by mixing Qt6 versions.
_qt_dll_directory = None
_qt_preloaded_dlls = []


def _prepare_qt_runtime() -> None:
    global _qt_dll_directory, _qt_preloaded_dlls
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "rushroyale.ai.assistant.v1"
            )
        except Exception:
            pass
    if not sys.platform.startswith("win") or not getattr(sys, "frozen", False):
        return
    qt_bin = Path(sys._MEIPASS) / "PyQt6" / "Qt6" / "bin"
    if not qt_bin.is_dir():
        return
    if hasattr(os, "add_dll_directory"):
        _qt_dll_directory = os.add_dll_directory(str(qt_bin))
    os.environ["PATH"] = str(qt_bin) + os.pathsep + os.environ.get("PATH", "")

    # Loading by absolute path prevents a system-wide Qt installation from
    # being picked up by PyQt6 extension modules before the bundled Qt DLLs.
    import ctypes

    for dll_name in ("Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll"):
        _qt_preloaded_dlls.append(ctypes.WinDLL(str(qt_bin / dll_name)))


_prepare_qt_runtime()

# Ensure root directory is in sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def _maybe_start_auto_update() -> None:
    """Checks GitHub releases in the background for the installed desktop app."""
    if "--no-update" in sys.argv:
        return
    try:
        from app.auto_update import start_background_check

        start_background_check()
    except Exception:  # update checks must never prevent the app from starting
        pass


_maybe_start_auto_update()

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
