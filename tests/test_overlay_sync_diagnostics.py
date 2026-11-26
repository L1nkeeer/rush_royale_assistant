import sys
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication

from app.config import AssistantConfig
from ui import in_game_overlay as overlay_module
from ui.in_game_overlay import InGameTacticalOverlay


def test_overlay_geometry_sync_logs_winapi_failure(monkeypatch, tmp_path, caplog):
    """A failed game-client geometry query must be visible in diagnostics."""
    # Fresh QApplication init on the real "windows" platform has shown flaky
    # fail-fast aborts (0xC0000409) when several runs share the machine;
    # the test only needs the Qt object graph, not a real on-screen window.
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    def fail_geometry(hwnd, rect):
        raise OSError("simulated WinAPI failure")

    fake_user32 = SimpleNamespace(
        IsWindow=lambda hwnd: True,
        IsIconic=lambda hwnd: False,
        IsWindowVisible=lambda hwnd: True,
        GetClientRect=fail_geometry,
    )
    monkeypatch.setattr(overlay_module, "IS_WINDOWS", True)
    monkeypatch.setattr(overlay_module, "_user32", fake_user32, raising=False)
    monkeypatch.setattr(
        overlay_module,
        "win32gui",
        SimpleNamespace(GetForegroundWindow=lambda: 10),
        raising=False,
    )

    overlay = InGameTacticalOverlay(
        AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    )
    overlay._session_active = True
    overlay._target_hwnd = 10
    try:
        with caplog.at_level("ERROR", logger="InGameOverlay"):
            overlay._sync_geometry()
        assert "Overlay geometry sync failed" in caplog.text
        assert "simulated WinAPI failure" in caplog.text
    finally:
        overlay.close()
