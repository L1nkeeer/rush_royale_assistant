"""Settings tab: theme retinting, font scaling, button visibility, config.

The Qt tests build a real MainWindow offscreen.  No game process is touched:
the memory board source is stubbed, so the suite stays fast and read-only.
"""

import json
import sys
import types

import pytest
from PyQt6.QtWidgets import QApplication

from app.config import AssistantConfig
from ui.theme import (
    DARK_STYLESHEET,
    DEFAULT_HUE,
    THEME_PRESETS,
    Theme,
    apply_theme,
    build_stylesheet,
    hue_name,
)

pytestmark = pytest.mark.slow  # builds a real MainWindow (detector + theme load)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


# --------------------------------------------------------------------- theme
def _hue_of(colour: str) -> float:
    """Hue angle of "#RRGGBB", 0..360."""
    import colorsys

    raw = colour.lstrip("#")
    r, g, b = (int(raw[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360.0


def test_stock_theme_is_unchanged():
    assert build_stylesheet() == DARK_STYLESHEET


def test_default_preset_is_the_stock_theme():
    """The "по умолчанию" preset must not be a retint: its hue is the skin's."""
    hue, saturation, brightness = THEME_PRESETS["Космос (по умолчанию)"]
    assert hue == DEFAULT_HUE
    assert build_stylesheet(hue, saturation, brightness) == DARK_STYLESHEET


def test_retint_keeps_semantic_colours_and_text():
    purple = build_stylesheet(hue=272, saturation=1.05)

    # START green and STOP red must not follow the accent.
    assert "#43A96F" in purple
    assert "#C9566B" in purple
    # The START surface and its hover stay green as a pair: only the background
    # used to be retinted (hue exactly 150), which made the button red/violet.
    assert "#173D2A" in purple
    assert "#1D5036" in purple
    # Light text keeps its hue (it is not chrome).
    assert "#C9D6E4" in purple
    # The stock cyan accent is gone.
    assert "#2E9CC9" not in purple


def test_light_accent_borders_follow_the_preset():
    """Hover/focus/checked frames are pale but chromatic: they are chrome.

    They used to be skipped by a lightness-only guard (`#C080FF` has L=0.75),
    so an emerald button had a green body and a violet frame as soon as the
    pointer touched it.
    """
    emerald = build_stylesheet(hue=152, saturation=1.05, brightness=1.02)
    for stock_frame in ("#C080FF", "#D19AFF", "#A965FF", "#8F63FF", "#EE70FF"):
        assert stock_frame not in emerald
    # Pale text is just as light, so it needs the chroma test to survive.
    assert "#F3EBFF" in emerald
    assert "#F5FAFF" in emerald


def test_pale_border_that_looks_like_text_still_follows_the_preset():
    """`#B6C2FF` is the replay hover frame, not text.

    Its chroma (0.286) is below the text threshold, so a colour-only rule
    would leave the replay button with a pale blue frame in every preset.  The
    property decides: `border-color:` is chrome, `color:` is text.
    """
    emerald = build_stylesheet(hue=152, saturation=1.05, brightness=1.02)
    assert "#B6C2FF" not in emerald
    # ...while the tab text that is just as pale stays exactly as it was.
    assert "#C6EBFF" in emerald
    assert "#A995BC" in emerald


def test_selectors_and_comments_are_never_recoloured():
    """Only values of declarations may be retinted.

    A hex-looking object id (`QWidget#beef12`) or a hex inside a comment must
    survive verbatim; rewriting them produced broken selectors.
    """
    base = (
        "QWidget#beef12 { color: #C6EBFF; border-color: #B6C2FF; }\n"
        "/* legacy accent #59417A */\n"
    )
    retinted = build_stylesheet(hue=152, saturation=1.0, brightness=1.0, base=base)
    assert "QWidget#beef12" in retinted
    assert "/* legacy accent #59417A */" in retinted
    assert "border-color: #B6C2FF" not in retinted
    assert "color: #C6EBFF" in retinted


def test_retint_produces_valid_qss():
    for hue in (0, 24, 152, 197, 272, 330):
        text = build_stylesheet(hue=hue, saturation=1.2, brightness=0.8, font_scale=1.2)
        assert text.count("{") == text.count("}")
        assert "font-size: 0" not in text


def test_accent_lands_on_the_requested_hue():
    palette = apply_theme(hue=272, saturation=1.0)
    # The accent follows the slider instead of staying at the stock hue.
    assert _hue_of(palette["ACCENT"]) == pytest.approx(272, abs=2.0)
    # Semantic palette entries are untouched.
    assert palette["SUCCESS"] == "#4C765E"
    assert palette["ERROR"] == "#8A4D5B"


def test_stock_palette_is_installed_verbatim():
    """At the stock hue the painters must read the skin's own colours."""
    palette = apply_theme()
    assert palette["ACCENT"] == "#C080FF"
    assert palette["BORDER"] == "#3B2A62"
    assert Theme.ACCENT == "#C080FF"


def test_font_scale_grows_and_shrinks_text():
    bigger = build_stylesheet(font_scale=1.2)
    smaller = build_stylesheet(font_scale=0.8)
    assert "font-size: 14px" in bigger  # 12 px base
    assert "font-size: 10px" in smaller  # 12 -> 9.6 -> 10
    assert "font-size: 7px" in build_stylesheet(font_scale=0.3)


def test_compact_density_appends_tight_metrics():
    compact = build_stylesheet(density="compact")
    assert "min-height: 16px" in compact
    assert "min-height: 16px" not in build_stylesheet(density="normal")


def test_hue_names_cover_the_wheel():
    assert hue_name(197) == "голубой"
    assert hue_name(272) == "фиолетовый"
    assert hue_name(0) == "красный"
    assert hue_name(359) == "розовый"


def test_apply_theme_is_idempotent():
    apply_theme(hue=272)
    first = Theme.ACCENT
    apply_theme(hue=272)
    assert Theme.ACCENT == first
    apply_theme()  # back to stock


# -------------------------------------------------------------------- config
def test_customization_defaults():
    cfg = AssistantConfig()
    # The shipped skin is violet, so the slider starts where the skin is.
    assert cfg.ui_hue == DEFAULT_HUE == 270
    assert (cfg.ui_hue, cfg.ui_saturation, cfg.ui_brightness) == (270, 1.0, 1.0)
    assert cfg.ui_font_scale == 1.0
    assert cfg.ui_density == "normal"
    # The main panel is decluttered by default: rare buttons live in Settings.
    assert cfg.hidden_buttons == ["frame", "replay", "scan"]


def test_legacy_stock_hue_is_migrated_but_a_choice_is_kept(tmp_path):
    """197 used to mean "stock"; stock is 270 now, so old configs follow it."""
    path = tmp_path / "config.json"
    AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data").save(path)

    data = json.loads(path.read_text(encoding="utf-8"))
    data["ui_hue"] = 197
    path.write_text(json.dumps(data), encoding="utf-8")
    assert AssistantConfig.load(path).ui_hue == DEFAULT_HUE

    data["ui_hue"] = 152
    path.write_text(json.dumps(data), encoding="utf-8")
    assert AssistantConfig.load(path).ui_hue == 152


def test_config_sanitizes_appearance(tmp_path):
    cfg = AssistantConfig(
        ui_hue=999,
        ui_saturation=99.0,
        ui_brightness=-5.0,
        ui_font_scale=42.0,
        ui_density="ХАОС",
        hidden_buttons=["frame", 3, None, "x" * 200],
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
    )
    path = tmp_path / "config.json"
    cfg.save(path)
    loaded = AssistantConfig.load(path)

    assert loaded.ui_hue == 999 % 360
    assert loaded.ui_saturation == 1.6
    assert loaded.ui_brightness == 0.6
    assert loaded.ui_font_scale == 1.4
    assert loaded.ui_density == "normal"
    assert loaded.hidden_buttons == ["frame", "x" * 64]


def test_config_accepts_string_hidden_buttons(tmp_path):
    import json

    path = tmp_path / "config.json"
    AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data").save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["hidden_buttons"] = "scan"
    path.write_text(json.dumps(data), encoding="utf-8")

    assert AssistantConfig.load(path).hidden_buttons == ["scan"]


# ----------------------------------------------------------------------- ui
@pytest.fixture(scope="module")
def _window(qapp, tmp_path_factory):
    """Built once per module: detector + theme load cost ~5 s per window."""
    from ui.main_window import MainWindow

    data_dir = tmp_path_factory.mktemp("ui_customization") / "data"
    cfg = AssistantConfig(save_on_close=False, data_dir=data_dir)
    win = MainWindow(cfg)
    yield win
    win.recorder.shutdown_board_source()
    win.close()


@pytest.fixture
def main_window(_window):
    """The shared window, with the settings these tests touch reset first."""
    win = _window
    fresh = AssistantConfig()
    appearance_changed = (
        win.config.ui_hue,
        win.config.ui_font_scale,
        win.config.ui_density,
    ) != (fresh.ui_hue, fresh.ui_font_scale, fresh.ui_density)
    win.config.hidden_buttons = list(fresh.hidden_buttons)
    win.config.ui_hue = fresh.ui_hue
    win.config.ui_font_scale = fresh.ui_font_scale
    win.config.ui_density = fresh.ui_density
    win.config.board_source = fresh.board_source
    board_source = getattr(win.recorder, "board_source", None)
    if board_source is not None and hasattr(board_source, "mode"):
        board_source.mode = fresh.board_source
    win.apply_button_visibility()
    if appearance_changed:
        # Rebuilding the stylesheet costs over a second; only do it when the
        # previous test actually retinted the window.
        win.apply_appearance()
    yield win


def test_sidebar_hides_rare_buttons_by_default(main_window):
    win = main_window
    assert win.btn_save_raw.isHidden()
    assert win.btn_open_replay_ctrl.isHidden()
    assert win.btn_scan_assets.isHidden()
    # The row collapses when everything in it is hidden.
    assert win.row_tools.isHidden()
    # Match-critical controls stay.
    assert not win.btn_start.isHidden()
    assert not win.btn_dataset.isHidden()
    assert not win.btn_settings.isHidden()


def test_visibility_is_driven_by_config(main_window):
    win = main_window
    win.config.hidden_buttons = []
    win.apply_button_visibility()
    assert not win.btn_save_raw.isHidden()
    assert not win.row_tools.isHidden()

    win.config.hidden_buttons = ["calibration", "dataset"]
    win.apply_button_visibility()
    assert win.btn_dataset.isHidden()
    assert win.row_dataset_calib.isHidden()
    assert not win.row_tools.isHidden()  # other row is unaffected


def test_ability_toggles_drive_config_and_controller(main_window):
    win = main_window
    assert "abilities" in win._toggle_widgets
    assert win._toggle_widgets["abilities"] is win.row_abilities

    hero = win.chk_auto_hero_ability
    spell = win.chk_auto_battle_spell
    original_hero = win.config.auto_hero_ability_enabled
    original_spell = win.config.auto_battle_spell_enabled
    try:
        hero.setChecked(False)
        assert win.config.auto_hero_ability_enabled is False
        assert win.auto_controller.auto_hero_ability_enabled is False

        spell.setChecked(False)
        assert win.config.auto_battle_spell_enabled is False
        assert win.auto_controller.auto_battle_spell_enabled is False

        hero.setChecked(True)
        spell.setChecked(True)
        assert win.config.auto_hero_ability_enabled is True
        assert win.auto_controller.auto_battle_spell_enabled is True
    finally:
        hero.setChecked(bool(original_hero))
        spell.setChecked(bool(original_spell))


def test_appearance_applies_without_restart(main_window):
    win = main_window
    win.config.ui_hue = 272
    win.config.ui_font_scale = 1.2
    win.config.ui_density = "compact"
    win.apply_appearance()

    sheet = win.styleSheet()
    assert "#2E9CC9" not in sheet
    assert "font-size: 14px" in sheet
    assert "min-height: 16px" in sheet


def test_settings_dialog_edits_the_live_config(main_window, monkeypatch):
    from ui.settings_dialog import TAB_BUTTONS, TAB_SOURCE, SettingsDialog

    win = main_window
    # Never open a real read handle to the game from a test.
    monkeypatch.setattr(win.recorder.board_source, "start", lambda: None)
    monkeypatch.setattr(win.recorder.board_source, "stop", lambda: None)

    dlg = SettingsDialog(win, win)
    assert dlg.tabs.count() == 6
    assert [dlg.tabs.tabText(i) for i in range(6)] == [
        "Внешний вид",
        "Кнопки",
        "Горячие клавиши",
        "Оверлей (ESP)",
        "Захват и доска",
        "Прочее",
    ]
    dlg.show()

    # Theme
    dlg.slider_hue.setValue(152)
    dlg.slider_font.setValue(110)
    dlg._commit_appearance()
    assert win.config.ui_hue == 152
    assert win.config.ui_font_scale == pytest.approx(1.1)

    # Buttons
    dlg.open_tab(TAB_BUTTONS)
    dlg._apply_visibility_preset(set())
    assert win.config.hidden_buttons == []
    assert not win.btn_save_raw.isHidden()

    # Board source goes through the recorder
    dlg.open_tab(TAB_SOURCE)
    dlg.combo_board.setCurrentIndex(1)  # MEMORY
    assert win.config.board_source == "MEMORY"
    assert win.recorder.board_source.mode == "MEMORY"

    dlg.close()


# ------------------------------------------------------- GUI safety regression
def test_space_merge_shortcut_is_not_application_wide(main_window):
    from PyQt6.QtCore import Qt

    win = main_window
    # Space must stay local: an ApplicationShortcut stole it from Settings
    # checkboxes and executed a real in-game merge.
    assert win.shortcut_single_merge_space.context() != Qt.ShortcutContext.ApplicationShortcut
    # Emergency stop still has to work while another window has focus: F10 is
    # the application-wide panic key.
    assert win.shortcut_emergency_f10.context() == Qt.ShortcutContext.ApplicationShortcut


def test_escape_stays_inside_the_window(main_window):
    """Esc must reach dialogs (including message boxes), not be swallowed.

    It used to be an ApplicationShortcut, so no dialog in the app could be
    dismissed with Esc.  The 50 ms panic poller still reads the physical key
    through GetAsyncKeyState, so automation still stops from any window.
    """
    from PyQt6.QtCore import Qt

    assert main_window.shortcut_emergency_stop.context() != Qt.ShortcutContext.ApplicationShortcut


def test_reset_match_view_clears_stale_match_data(main_window):
    win = main_window
    win._shadow_compared_count = 7
    win._shadow_agreement_count = 5
    win.list_actions.addItem("A1 -> B2")
    win.lbl_rec_action.setText("BEST MOVE:\n  stale")

    win._reset_match_view()

    assert win._shadow_compared_count == 0
    assert win._shadow_agreement_count == 0
    assert win.list_actions.count() == 0
    assert "Waiting" in win.lbl_rec_action.text()


def test_start_capture_runs_off_the_gui_thread(main_window, qapp, monkeypatch):
    import threading

    from PyQt6.QtWidgets import QMessageBox

    win = main_window
    calls = {}
    warnings = []

    def fake_capture():
        calls["thread"] = threading.current_thread().name
        return None, False

    monkeypatch.setattr(win.recorder.capture, "capture_frame", fake_capture)
    monkeypatch.setattr(
        win.recorder.capture, "get_diagnostics", lambda: {"target_process": "WinRR.exe"}
    )
    monkeypatch.setattr(
        win.recorder.frame_buffer, "get_latest_preview_frame", lambda: (None, 0, 0.0)
    )
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a))
    )
    monkeypatch.setattr(win, "isVisible", lambda: True)
    win.latest_raw_frame = None
    begun = []
    monkeypatch.setattr(win, "_begin_recording", lambda: begun.append(True))

    win._start_recording()

    worker = win._preflight_thread
    assert worker is not None, "the blocking capture must be handed to a thread"
    worker.join(5.0)
    for _ in range(200):
        qapp.processEvents()
        if win._preflight_thread is None:
            break

    assert calls.get("thread") != threading.main_thread().name
    assert begun == []  # no frame -> recording must not start
    assert warnings  # the user is told why
    assert win.btn_start.isEnabled()
    assert win.btn_start.text() == "START"


def test_frameless_resize_8_directions(main_window):
    """Verifies that all 8 border zones support resizing and protect interactive controls."""
    import ctypes
    from ctypes import wintypes
    from PyQt6.QtCore import QPoint
    from ui.main_window import (
        _HTLEFT, _HTRIGHT, _HTTOP, _HTBOTTOM,
        _HTTOPLEFT, _HTTOPRIGHT, _HTBOTTOMLEFT, _HTBOTTOMRIGHT,
        _HTCLIENT, _WM_NCHITTEST
    )

    win = main_window
    w, h = win.width(), win.height()

    def hit(cx, cy):
        pt = wintypes.POINT(int(cx), int(cy))
        ctypes.windll.user32.ClientToScreen(int(win.winId()), ctypes.byref(pt))
        lParam = (pt.x & 0xFFFF) | ((pt.y & 0xFFFF) << 16)
        msg = wintypes.MSG()
        msg.message = _WM_NCHITTEST
        msg.lParam = lParam
        msg.hwnd = int(win.winId())
        return win.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))

    # 4 corners
    assert hit(2, 2) == (True, _HTTOPLEFT)
    assert hit(w - 2, 2) == (True, _HTTOPRIGHT)
    assert hit(2, h - 2) == (True, _HTBOTTOMLEFT)
    assert hit(w - 2, h - 2) == (True, _HTBOTTOMRIGHT)

    # 4 edges
    assert hit(2, h // 2) == (True, _HTLEFT)
    assert hit(w - 2, h // 2) == (True, _HTRIGHT)
    assert hit(w // 2, 2) == (True, _HTTOP)
    assert hit(w // 2, h - 2) == (True, _HTBOTTOM)

    # Center is client area (not intercepted)
    assert hit(w // 2, h // 2) == (False, 0)

    # Center and interactive buttons are client area (not intercepted as resize)
    assert hit(w // 2, h // 2) == (False, 0)
    btn = win.btn_win_close
    p_btn = btn.mapTo(win, QPoint(btn.width() // 2, btn.height() // 2))
    assert hit(p_btn.x(), p_btn.y()) in ((False, 0), (True, _HTCLIENT))



def test_board_metric_follows_the_real_grid(main_window):
    import numpy as np

    from game.board import Board
    from game.game_state import GameState

    win = main_window
    # The memory source reads its grid from offsets.json.  A 4x5 board used to
    # be displayed as "0 / 15", which is simply the wrong capacity.
    state = GameState(board=Board(rows=4, cols=5), overall_confidence=0.9)
    win._handle_frame_impl(state, np.zeros((8, 8, 3), np.uint8), 60.0)

    assert win.lbl_board.text() == "0 / 20"


def test_inspect_table_clears_rows_from_the_previous_frame(main_window):
    import numpy as np

    from game.game_state import GameState

    def detection(cell):
        return types.SimpleNamespace(
            cell=cell,
            unit="Inquisitor",
            rank=1,
            upgrade=0,
            confidence=0.9,
            reference_asset="",
            match_method="test",
            library_version="v1",
        )

    win = main_window
    win._handle_frame_impl(
        GameState(frame_id=1, unit_detections=[detection("A1"), detection("A2")]),
        np.zeros((8, 8, 3), np.uint8),
        60.0,
    )
    assert win.table_unit_inspect.item(0, 0).text() == "A1"
    assert win.table_unit_inspect.item(1, 0).text() == "A2"

    # The next frame has no detections: stale A1/A2 rows must not stay on screen.
    win._handle_frame_impl(
        GameState(frame_id=2, unit_detections=[]), np.zeros((8, 8, 3), np.uint8), 60.0
    )
    assert win.table_unit_inspect.item(0, 0).text() == ""
    assert win.table_unit_inspect.item(1, 0).text() == ""
    assert win.table_unit_inspect.item(2, 0) is None


def test_asset_scanner_cancel_restores_the_buttons(qapp):
    from ui.asset_scanner_dialog import AssetScannerDialog

    dlg = AssetScannerDialog()
    # State left behind by start_scan() + cancel_scan(): the worker suppresses
    # scan_finished, so only QThread.finished is emitted.
    dlg._is_closing = False
    dlg._result_received = False
    dlg.btn_start.setEnabled(False)
    dlg.btn_cancel.setEnabled(False)
    dlg.btn_close.setEnabled(False)

    dlg._on_thread_finished()

    assert dlg.btn_start.isEnabled()
    assert not dlg.btn_cancel.isEnabled()
    assert dlg.btn_close.isEnabled()
    assert "cancel" in dlg.lbl_status.text().lower()
    dlg.close()


def _labeling_dialog(qapp, tmp_path):
    import numpy as np

    from ui.labeling_dialog import LabelingDialog
    from vision.dataset_manager import DatasetManager

    return LabelingDialog(np.full((64, 64, 3), 120, np.uint8), DatasetManager(tmp_path), "A1")


def test_labeling_dialog_explains_an_empty_unit_name(qapp, tmp_path, monkeypatch):
    from ui.labeling_dialog import QMessageBox

    dlg = _labeling_dialog(qapp, tmp_path)
    dlg.combo.setEditText("   ")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))

    dlg._save_label()

    # The old handler just returned: the dialog stayed open with no explanation.
    assert warnings
    assert dlg.result() == 0
    dlg.close()


def test_labeling_dialog_surfaces_a_save_error(qapp, tmp_path, monkeypatch):
    from ui.labeling_dialog import QMessageBox

    dlg = _labeling_dialog(qapp, tmp_path)
    dlg.combo.setEditText("Dryad")

    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(dlg.dataset_manager, "label_unit_crop", fail)
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: errors.append(a))

    dlg._save_label()

    # The exception must not escape the slot and the item must not be accepted.
    assert errors
    assert dlg.result() == 0
    dlg.close()


def test_dashboard_displays_dps_and_enemy_hp(qapp):
    import numpy as np
    from app.config import AssistantConfig
    from game.game_state import GameState
    from ui.main_window import MainWindow

    cfg = AssistantConfig()
    win = MainWindow(cfg)

    # State with live damage_rate and enemy HP
    st1 = GameState(
        frame_id=1,
        damage_rate=274000.0,
        damage_rate_hits=12,
        enemy_hp_total=1800000.0,
        enemy_hp_visible=3,
        enemy_hp_damage=600000.0,
    )
    win._handle_frame_impl(st1, np.zeros((8, 8, 3), np.uint8), 60.0)

    assert win.lbl_dps.text() == "274K"
    assert "274,000 / с" in win.lbl_obs_dps.text()
    assert "12 хитов" in win.lbl_obs_dps.text()
    assert "1,800,000" in win.lbl_obs_enemy_hp.text()
    assert "3 на поле" in win.lbl_obs_enemy_hp.text()

    # State with unknown damage_rate and enemy HP
    st2 = GameState(frame_id=2, damage_rate=None, enemy_hp_total=None)
    win._handle_frame_impl(st2, np.zeros((8, 8, 3), np.uint8), 60.0)

    assert win.lbl_dps.text() == "UNKNOWN"
    assert win.lbl_obs_dps.text() == "—"
    assert win.lbl_obs_enemy_hp.text() == "—"
    win.close()


