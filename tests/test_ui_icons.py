"""The generated icon set and logo are wired into the UI."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QPushButton

from ui.icons import ICON_DIR, apply_icon, ui_icon


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


EXPECTED = {
    "record", "pause", "stop", "merge", "summon",
    "scan", "mana", "wave", "boss", "alert",
    "play", "forward", "loop", "target", "shield",
    "link", "network", "energy", "map", "settings",
}


def test_all_icons_were_extracted(qapp):
    present = {p.stem.removeprefix("icon_").removesuffix("_24") for p in ICON_DIR.glob("*.png")}
    missing = EXPECTED - present
    assert not missing, f"missing icons: {sorted(missing)}"
    for name in EXPECTED:
        icon = ui_icon(name)
        assert icon is not None and not icon.isNull(), name
        assert (ICON_DIR / f"icon_{name}_24.png").is_file(), name


def test_apply_icon_sets_button_icon(qapp):
    button = QPushButton("TEST")
    assert apply_icon(button, "merge", 16) is True
    assert not button.icon().isNull()


def test_apply_icon_is_safe_for_unknown_name(qapp):
    button = QPushButton("TEST")
    assert apply_icon(button, "does_not_exist") is False
    assert button.icon().isNull()
