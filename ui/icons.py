"""Icon helpers for the dashboard buttons.

Icons live in ``assets/ui/icons`` as transparent PNGs (128 px + 24 px) that were
extracted from the generated asset sheet by ``tools/extract_ui_icons.py``.
Everything degrades gracefully: a missing icon simply leaves the button as text.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QIcon

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = PROJECT_ROOT / "assets" / "ui" / "icons"


def ui_icon(name: str) -> Optional[QIcon]:
    """Returns a QIcon for *name* or None when the asset is absent."""
    big = ICON_DIR / f"icon_{name}.png"
    if not big.is_file():
        return None
    icon = QIcon()
    small = ICON_DIR / f"icon_{name}_24.png"
    if small.is_file():
        icon.addFile(str(small), QSize(24, 24))
    icon.addFile(str(big), QSize(128, 128))
    return None if icon.isNull() else icon


def apply_icon(button, name: str, size: int = 16) -> bool:
    """Adds an icon to a QAbstractButton; returns False when unavailable."""
    icon = ui_icon(name)
    if icon is None:
        return False
    button.setIcon(icon)
    button.setIconSize(QSize(size, size))
    return True
