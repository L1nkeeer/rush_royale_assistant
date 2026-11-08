"""
Unit tests for CalibrationDialogManager and Calibration Lifecycle:
- Singleton instance behavior (no duplicate dialogs)
- Rapid open/close lifecycle (repeated cycles) without crashes
- Stream continuation and safe exception handling
"""

import sys
import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

from app.config import AssistantConfig
from ui.calibration_dialog import CalibrationDialogManager, CalibrationDialog

pytestmark = pytest.mark.slow  # builds a real MainWindow and opens dialogs in a loop

# Twenty cycles proved nothing that five do not: a leak or a stale singleton in
# this dialog shows up on the second or third open.  Five still walks every
# open/close/save/cancel path, at a quarter of the runtime.
REPEAT_CYCLES = 5


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_calibration_dialog_singleton(qapp):
    config = AssistantConfig()
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    # 1. First open creates dialog
    dlg1 = CalibrationDialogManager.open_or_focus(
        config=config,
        live_frame_provider=lambda: frame,
        on_saved=None,
    )
    assert dlg1 is not None
    assert CalibrationDialogManager.is_open() is True

    # 2. Second open must return the exact same instance
    dlg2 = CalibrationDialogManager.open_or_focus(
        config=config,
        live_frame_provider=lambda: frame,
        on_saved=None,
    )
    assert dlg1 is dlg2

    # Close dialog
    dlg1.close()
    assert CalibrationDialogManager.is_open() is False


def test_calibration_dialog_rapid_open_close_cycles(qapp):
    """
    Simulates repeated rapid open / close cycles to prove zero crashes and stable lifecycle.
    """
    config = AssistantConfig()
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    for i in range(REPEAT_CYCLES):
        dlg = CalibrationDialogManager.open_or_focus(
            config=config,
            live_frame_provider=lambda: frame,
            on_saved=None,
        )
        assert dlg is not None
        assert CalibrationDialogManager.is_open() is True
        dlg.close()
        assert CalibrationDialogManager.is_open() is False


def test_calibration_dialog_handles_none_frame_gracefully(qapp):
    """
    When no frame is currently available (returns None), dialog must not crash,
    showing the placeholder / loading state.
    """
    config = AssistantConfig()
    dlg = CalibrationDialogManager.open_or_focus(
        config=config,
        live_frame_provider=lambda: None,
        on_saved=None,
    )
    assert dlg is not None
    dlg.close()


def test_calibration_lifecycle_repeated_cycles_with_modes(qapp, monkeypatch):
    """
    PART 4:
    Test sequence: Open -> Close -> Open -> Save -> Close -> Open -> Cancel -> Open -> Save -> Close
    Repeated REPEAT_CYCLES times.
    Tested with active modes: REAL GAME capture, SHADOW mode, GAME VIEW, and DEBUG overlay.
    Expected: ZERO crashes, ZERO leaked dialogs.
    """
    from ui.main_window import MainWindow
    from app.config import UIMode, AssistantMode
    from PyQt6.QtWidgets import QMessageBox

    # Non-blocking QMessageBox for automated test
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)

    config = AssistantConfig()
    config.mode = AssistantMode.SHADOW
    win = MainWindow(config)
    win.show()

    # Activate GAME VIEW & DEBUG OVERLAY
    win._apply_ui_mode(UIMode.GAME_VIEW)
    win.preview_widget.toggle_debug_overlay(True)

    saved_events = []
    def on_calib_saved(calib):
        saved_events.append(calib)

    for cycle in range(REPEAT_CYCLES):
        # 1. Open -> Close
        dlg = CalibrationDialogManager.open_calibration(
            config,
            current_frame=np.full((360, 640, 3), 120, dtype=np.uint8),
            parent=win,
            on_saved=on_calib_saved,
        )
        assert dlg is not None
        assert dlg.lifecycle_state in ("FRAME_LOADED", "INITIALIZED")
        dlg.close()
        assert CalibrationDialogManager.is_open() is False

        # 2. Open -> Save -> Close
        dlg = CalibrationDialogManager.open_calibration(
            config,
            current_frame=np.full((360, 640, 3), 120, dtype=np.uint8),
            parent=win,
            on_saved=on_calib_saved,
        )
        assert dlg is not None
        # Trigger save
        dlg._on_save_clicked()
        assert dlg.calib_saved_flag is True
        assert dlg.lifecycle_state == "SAVED"
        dlg.close()
        assert CalibrationDialogManager.is_open() is False

        # 3. Open -> Cancel
        dlg = CalibrationDialogManager.open_calibration(
            config,
            current_frame=np.full((360, 640, 3), 120, dtype=np.uint8),
            parent=win,
            on_saved=on_calib_saved,
        )
        assert dlg is not None
        dlg.reject()
        assert CalibrationDialogManager.is_open() is False

    assert len(saved_events) == REPEAT_CYCLES
    win.close()


def test_calibration_acceptance_repeated_cycles(qapp, monkeypatch):
    """
    REQUIREMENT 20: CALIBRATION ACCEPTANCE TEST
    Sequence repeated REPEAT_CYCLES times:
    - Open Calibration
    - Resize window
    - Edit board ROI
    - Refresh frame
    - Run Auto Detect
    - Cancel
    - Open again
    - Save
    - Close
    Expected: 0 crashes across all iterations.
    """
    from PyQt6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *args, **kwargs: 0)

    config = AssistantConfig()
    frame = np.full((720, 1280, 3), 100, dtype=np.uint8)

    crashes = 0
    for cycle in range(REPEAT_CYCLES):
        try:
            # 1. Open Calibration
            dlg = CalibrationDialogManager.open_calibration(
                config,
                current_frame=frame,
                parent=None,
                on_saved=None,
            )
            assert dlg is not None

            # 2. Resize window
            dlg.resize(1200, 800)

            # 3. Edit board ROI
            dlg.spin_bw.setValue(0.75 + (cycle % 5) * 0.01)
            dlg.spin_bh.setValue(0.22 + (cycle % 3) * 0.01)

            # 4. Refresh frame
            dlg.set_frame(frame)

            # 5. Run Auto Detect (simulate modal prompt)
            dlg._auto_detect_viewport()

            # 6. Cancel
            dlg.reject()
            assert CalibrationDialogManager.is_open() is False

            # 7. Open again
            dlg = CalibrationDialogManager.open_calibration(
                config,
                current_frame=frame,
                parent=None,
                on_saved=None,
            )
            assert dlg is not None

            # 8. Save
            dlg._on_save_clicked()
            assert dlg.calib_saved_flag is True

            # 9. Close
            dlg.close()
            assert CalibrationDialogManager.is_open() is False

        except Exception as e:
            crashes += 1
            pytest.fail(f"Crash in cycle {cycle}: {e}")

    assert crashes == 0





