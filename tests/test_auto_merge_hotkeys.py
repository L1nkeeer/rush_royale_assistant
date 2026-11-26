import pytest
from app.config import AssistantConfig, MergeMode
from game.auto_controller import AutoMergeController, key_name_to_vk
from data.recorder import MatchRecorder
from data.database import Database
from data.storage import ScreenshotStorage


def test_key_name_to_vk():
    assert key_name_to_vk("F9") == 0x78
    assert key_name_to_vk("F8") == 0x77
    assert key_name_to_vk("F7") == 0x76
    assert key_name_to_vk("F10") == 0x79
    assert key_name_to_vk("ESC") == 0x1B
    assert key_name_to_vk("Escape") == 0x1B
    assert key_name_to_vk("Space") == 0x20
    assert key_name_to_vk("A") == ord("A")
    assert key_name_to_vk("Z") == ord("Z")
    assert key_name_to_vk("") is None


def test_panic_key_customization():
    AutoMergeController.set_panic_key("F12")
    assert getattr(AutoMergeController, "_custom_panic_vk") == 0x7B
    # Reset back to default F10
    AutoMergeController.set_panic_key("F10")
    assert getattr(AutoMergeController, "_custom_panic_vk") == 0x79


def test_config_hotkey_fields(tmp_path):
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        hotkey_auto_merge="F6",
        hotkey_single_merge="F5",
        hotkey_single_summon="F4",
        hotkey_emergency_stop="F11",
        video_capture_disabled=True,
    )
    assert cfg.hotkey_auto_merge == "F6"
    assert cfg.hotkey_single_merge == "F5"
    assert cfg.hotkey_single_summon == "F4"
    assert cfg.hotkey_emergency_stop == "F11"
    assert cfg.video_capture_disabled is True


def test_video_capture_dormant_in_auto_mode(tmp_path):
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        merge_mode=MergeMode.AUTO,
        board_source="MEMORY",
    )
    db = Database(tmp_path / "test.db")
    storage = ScreenshotStorage(tmp_path / "screenshots")
    recorder = MatchRecorder(cfg, db, storage)
    try:
        # In AUTO mode with MEMORY board source, video capture should be dormant
        assert recorder.is_video_capture_dormant() is True

        # In MANUAL mode without video_capture_disabled, it should NOT be dormant
        cfg.merge_mode = MergeMode.MANUAL
        assert recorder.is_video_capture_dormant() is False

        # If video_capture_disabled is explicitly set, it should be dormant even in MANUAL
        cfg.video_capture_disabled = True
        assert recorder.is_video_capture_dormant() is True
    finally:
        recorder.shutdown_board_source()


def test_shipped_config_enables_live_video_capture(tmp_path):
    """A freshly generated REAL_GAME config must not silently disable screen capture."""
    default_cfg = AssistantConfig()
    assert default_cfg.capture_source.value == "REAL_GAME"
    assert default_cfg.video_capture_disabled is False

    fresh_path = tmp_path / "config.json"
    cfg = AssistantConfig.load(fresh_path)

    assert cfg.capture_source.value == "REAL_GAME"
    assert cfg.video_capture_disabled is False, (
        "Default config disables video capture, preventing live frames in MANUAL mode"
    )


def test_settings_dialog_hotkeys_tab(tmp_path):
    import sys
    from PyQt6.QtWidgets import QApplication, QWidget
    from ui.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication(sys.argv)

    class DummyMainWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.config = AssistantConfig(
                base_dir=tmp_path,
                data_dir=tmp_path / "data",
                hotkey_auto_merge="F9",
                hotkey_single_merge="F8",
                hotkey_single_summon="F7",
                hotkey_emergency_stop="F10",
            )
            self.updated = False

        def update_hotkeys(self):
            self.updated = True

        def persist_settings(self):
            pass

    dummy = DummyMainWindow()
    dlg = SettingsDialog(dummy, dummy)
    assert hasattr(dlg, "key_auto_merge")
    assert dlg.key_auto_merge.keySequence().toString() == "F9"
    assert dlg.key_single_merge.keySequence().toString() == "F8"
    assert dlg.key_single_summon.keySequence().toString() == "F7"
    assert dlg.key_emergency_stop.keySequence().toString() == "F10"

    # Simulate resetting to default
    dlg._reset_hotkeys_default()
    assert dummy.updated is True
    dlg.close()
