"""UI Package for Rush Royale Game Assistant.

Exports are resolved lazily (PEP 562) so importing a Qt-free submodule such as
`ui.lightweight_shell` or `ui.native_overlay` does not drag `PyQt6` / `cv2` into
the process.
"""
from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "DARK_STYLESHEET": ("ui.theme", "DARK_STYLESHEET"),
    "MainWindow": ("ui.main_window", "MainWindow"),
    "DebugOverlay": ("ui.debug_overlay", "DebugOverlay"),
    "CalibrationDialog": ("ui.calibration_dialog", "CalibrationDialog"),
    "ReplayDialog": ("ui.replay_view", "ReplayDialog"),
    "LabelingDialog": ("ui.labeling_dialog", "LabelingDialog"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    value = getattr(importlib.import_module(module_name), attr)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
