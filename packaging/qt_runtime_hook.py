"""Force frozen PyQt6 to load its bundled Qt DLLs before any extension import."""

import os
import sys
from pathlib import Path


if sys.platform.startswith("win") and getattr(sys, "frozen", False):
    _root = Path(sys._MEIPASS)
    # PyInstaller discovers an ICU DLL from Poppler through PATH and places it
    # in the extraction root. It is not compatible with the Qt wheel and makes
    # Qt6Core fail with WinError 127. Let Qt use Windows' ICU instead.
    _foreign_icu = _root / "icuuc.dll"
    try:
        _foreign_icu.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass

    _qt_root = _root / "PyQt6" / "Qt6"
    _qt_bin = _qt_root / "bin"
    if _qt_bin.is_dir():
        if hasattr(os, "add_dll_directory"):
            # Keep the handle alive for the whole process; closing it can make
            # dependent Qt DLLs resolve against an unrelated installation.
            _qt_dll_directory = os.add_dll_directory(str(_qt_bin))
        os.environ["PATH"] = str(_qt_bin) + os.pathsep + os.environ.get("PATH", "")
    if (_qt_root / "plugins").is_dir():
        os.environ["QT_PLUGIN_PATH"] = str(_qt_root / "plugins")
