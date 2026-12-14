"""
Fast contract, bundle parity, and bidirectional HybridBridge tests
comparing the Web UI (`ui_prototype/` & `web_reference/`) with the Desktop build (`ui/web_dist/`).
"""

from __future__ import annotations

import json
import re
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import AssistantConfig, BoardCalibration, CaptureSource, MergeMode
from game.board import Board
from game.game_state import GameState
from ui.hybrid_bridge import HybridBridge

ROOT = Path(__file__).resolve().parent.parent
UI_PROTO = ROOT / "ui_prototype"
WEB_DIST = ROOT / "ui" / "web_dist"
STANDALONE_HTML = ROOT / "web_reference" / "RUSHCODE_UI_reference.html"


# ---------------------------------------------------------------------------
# 1. Bundle & Standalone HTML parity
# ---------------------------------------------------------------------------


def test_desktop_bundle_matches_web_build():
    web_dist = UI_PROTO / "dist"
    assert (WEB_DIST / "index.html").is_file(), "Missing ui/web_dist/index.html"
    assert (web_dist / "index.html").is_file(), "Missing ui_prototype/dist/index.html"
    assert (WEB_DIST / "index.html").read_bytes() == (web_dist / "index.html").read_bytes()

    desktop_assets = sorted((WEB_DIST / "assets").glob("*"))
    web_assets = sorted((web_dist / "assets").glob("*"))
    assert [p.name for p in desktop_assets] == [p.name for p in web_assets]
    assert len(desktop_assets) >= 2
    for d_file, w_file in zip(desktop_assets, web_assets):
        assert d_file.read_bytes() == w_file.read_bytes(), f"Asset mismatch: {d_file.name}"

    assert STANDALONE_HTML.is_file(), "Missing web_reference/RUSHCODE_UI_reference.html"
    html_text = STANDALONE_HTML.read_text(encoding="utf-8")
    assert len(html_text.encode("utf-8")) > 400_000
    for title in (
        "ОБЩЕЕ",
        "АТМОСФЕРА И ФОН",
        "АНИМАЦИИ И ГЛИТЧИ",
        "ИНТЕРФЕЙС И ПРОИЗВОДИТЕЛЬНОСТЬ",
        "Стандарт Rushcode",
        "Максимум эффектов",
        "Тихий UI (0 анимаций)",
    ):
        assert title in html_text, f"Missing '{title}' in standalone HTML reference"


# ---------------------------------------------------------------------------
# 2. UI Guardrails: Zero native <select> and zero backdrop-filter: blur()
# ---------------------------------------------------------------------------


def test_zero_native_selects_and_zero_backdrop_blur():
    src_root = UI_PROTO / "src"
    comment_re = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
    for path in list(src_root.rglob("*.ts")) + list(src_root.rglob("*.tsx")) + list(src_root.rglob("*.css")):
        code_only = comment_re.sub("", path.read_text(encoding="utf-8")).lower()
        assert "<select" not in code_only, f"Native <select> found in {path}"
        assert "backdrop-filter: blur" not in code_only, f"backdrop-filter: blur found in {path}"
        assert "backdrop-blur" not in code_only, f"Tailwind backdrop-blur found in {path}"

    for css_file in (WEB_DIST / "assets").glob("*.css"):
        css = css_file.read_text(encoding="utf-8").lower()
        assert "backdrop-filter:blur" not in css and "backdrop-filter: blur" not in css


# ---------------------------------------------------------------------------
# 3. Command Contract & Catalog Parity
# ---------------------------------------------------------------------------


def test_all_frontend_commands_have_bridge_handlers():
    src_root = UI_PROTO / "src"
    dispatched: set[str] = set()
    cmd_re = re.compile(r'dispatchDesktopCommand\(\s*"([^"]+)"')
    for path in list(src_root.rglob("*.ts")) + list(src_root.rglob("*.tsx")):
        dispatched.update(cmd_re.findall(path.read_text(encoding="utf-8")))

    bridge_ts = (src_root / "lib" / "desktopBridge.ts").read_text(encoding="utf-8")
    native_block = re.search(r"export type NativeToolId\s*=([^;]+);", bridge_ts, re.DOTALL)
    assert native_block is not None
    dispatched.update(re.findall(r'"([^"]+)"', native_block.group(1)))

    bridge_py = (ROOT / "ui" / "hybrid_bridge.py").read_text(encoding="utf-8")
    handled = set(re.findall(r'action\s*==\s*"([^"]+)"', bridge_py))

    missing = sorted(dispatched - handled)
    assert not missing, f"Frontend commands missing in HybridBridge: {missing}"


def test_catalog_files_and_modules_present_in_desktop_and_standalone():
    catalog_text = (UI_PROTO / "src" / "data" / "deadcodeCatalog.ts").read_text(encoding="utf-8")
    files_section = catalog_text.split("DEADCODE_FILES", 1)[1].split("DEADCODE_MODULES", 1)[0]
    file_ids = re.findall(r'id:\s*"([^"]+\.py)"', files_section)
    assert len(file_ids) == 10

    key_modules = [
        "LiveArena",
        "AutoHero",
        "MenuConfig",
        "WindowCapture",
        "FarmCycle",
        "EspMaster",
        "ThemeSelector",
    ]

    desktop_js = "\n".join(p.read_text(encoding="utf-8") for p in (WEB_DIST / "assets").glob("*.js"))
    standalone_text = STANDALONE_HTML.read_text(encoding="utf-8")

    for token in file_ids + key_modules:
        assert token in desktop_js, f"{token} missing in desktop JS bundle"
        assert token in standalone_text, f"{token} missing in standalone HTML"


# ---------------------------------------------------------------------------
# 4. Bidirectional HybridBridge Sync & GameState Serialization
# ---------------------------------------------------------------------------


def _make_stub_main_window(tmp_path: Path):
    cfg = AssistantConfig(data_dir=tmp_path, save_on_close=False)

    fake_windows = [
        {"hwnd": 111, "title": "Rushcode", "process": "python.exe", "pid": 100, "width": 1280, "height": 800},
        {"hwnd": 222, "title": "Rush Royale", "process": "WinRR.exe", "pid": 200, "width": 640, "height": 1080},
        {"hwnd": 333, "title": "Notepad", "process": "notepad.exe", "pid": 300, "width": 800, "height": 600},
    ]

    capture = SimpleNamespace(
        assistant_hwnd=111,
        target_hwnd=0,
        target_window_title="",
        last_error_message="",
        list_available_windows=lambda: list(fake_windows),
        matches_target_process=lambda p: "winrr" in str(p).lower(),
        bind_window_by_hwnd=lambda hwnd: _do_bind(capture, hwnd, fake_windows),
        auto_bind_game_window=lambda: _do_bind(capture, 222, fake_windows),
    )

    def _do_bind(cap_obj, hwnd: int, wins: list[dict]) -> bool:
        for w in wins:
            if w["hwnd"] == hwnd:
                cap_obj.target_hwnd = hwnd
                cap_obj.target_window_title = w["title"]
                return True
        cap_obj.last_error_message = "Window not found"
        return False

    detector = SimpleNamespace(calib=cfg.calibration, set_calibration=lambda c: setattr(detector, "calib", c))
    recorder = SimpleNamespace(
        is_running=False,
        is_paused=False,
        frames_processed=0,
        capture=capture,
        detector=detector,
    )

    auto_ctrl = SimpleNamespace(
        cooldown_seconds=0.6,
        total_merges_executed=0,
        total_summons_executed=0,
        auto_summon_enabled=True,
        auto_hero_ability_enabled=True,
        auto_battle_spell_enabled=True,
    )
    auto_farm = SimpleNamespace(
        enabled=False,
        matches_played=0,
        matches_won=0,
        max_matches=0,
        set_mode=lambda m: setattr(auto_farm, "mode", m),
    )

    class _FakeDb:
        def get_observation_statistics(self):
            return {"matches": 12, "states": 345}

    mw = SimpleNamespace(
        config=cfg,
        recorder=recorder,
        auto_controller=auto_ctrl,
        auto_farm=auto_farm,
        in_game_overlay=SimpleNamespace(set_target_hwnd=lambda h: None, set_session_active=lambda a: None),
        preview_widget=SimpleNamespace(set_debug_overlay=lambda v: None),
        telegram_bot=SimpleNamespace(is_configured=False),
        db=_FakeDb(),
        latest_game_state=None,
        _last_explanation=None,
        _last_recommendations=[],
        preview_fps=60.0,
        match_start_time=None,
        snapshots_captured_count=0,
        last_event_text="Ожидание",
        _calls=[],
        isMaximized=lambda: False,
        persist_settings=lambda: mw._calls.append("persist"),
        update_deck_archetype=lambda arch: setattr(cfg, "deck_archetype", arch),
        _apply_merge_mode=lambda mode: setattr(cfg, "merge_mode", mode),
        _on_auto_summon_toggled=lambda val: setattr(cfg, "auto_summon_enabled", bool(val)),
        _on_auto_hero_ability_toggled=lambda val: setattr(cfg, "auto_hero_ability_enabled", bool(val)),
        _on_auto_battle_spell_toggled=lambda val: setattr(cfg, "auto_battle_spell_enabled", bool(val)),
        _on_farm_max_matches_changed=lambda val: setattr(cfg, "auto_farm_max_matches", int(val)),
        _on_auto_farm_toggled=lambda val: setattr(cfg, "auto_farm_enabled", bool(val)),
        update_in_game_overlay=lambda: mw._calls.append("overlay"),
        _toggle_mini_hud=lambda vis: setattr(cfg, "mini_hud_enabled", bool(vis)),
        set_board_source=lambda s: setattr(cfg, "board_source", s),
        set_capture_backend=lambda b: setattr(cfg, "capture_backend", b),
        update_hotkeys=lambda: mw._calls.append("hotkeys"),
        _init_telegram_service=lambda: mw._calls.append("tg_init"),
        _update_real_game_pipeline_state=lambda: mw._calls.append("pipeline"),
        _start_recording=lambda: setattr(recorder, "is_running", True),
        _pause_recording=lambda: setattr(recorder, "is_paused", True),
        _resume_recording=lambda: (setattr(recorder, "is_paused", False), mw._calls.append("resume")),
        _begin_recording=lambda: (setattr(recorder, "is_paused", False), mw._calls.append("begin")),
        _stop_recording=lambda: (setattr(recorder, "is_running", False), setattr(recorder, "is_paused", False)),
        _execute_single_merge_now=lambda: mw._calls.append("merge_now"),
        _execute_single_summon_now=lambda: mw._calls.append("summon_now"),
        _emergency_stop_auto_merge=lambda: (setattr(cfg, "merge_mode", MergeMode.MANUAL), mw._calls.append("estop")),
        _open_calibration=lambda: mw._calls.append("open_calibration"),
        _open_window_picker=lambda: mw._calls.append("open_window_picker"),
        _open_autolabel=lambda: mw._calls.append("open_autolabel"),
        _open_replay=lambda: mw._calls.append("open_replay"),
        _open_asset_scanner=lambda: mw._calls.append("open_asset_scanner"),
        _train_ai_from_replays=lambda: mw._calls.append("train_ai"),
        _capture_dataset_snapshot=lambda: mw._calls.append("capture_snapshot"),
        _save_raw_frame=lambda: mw._calls.append("save_raw_frame"),
        showMinimized=lambda: None,
        _toggle_maximize=lambda: None,
        close=lambda: None,
        windowHandle=lambda: None,
    )
    return mw


def test_bridge_bidirectional_command_sync_and_profile_roundtrip(tmp_path):
    mw = _make_stub_main_window(tmp_path)
    bridge = HybridBridge(mw)  # type: ignore[arg-type]
    cfg = mw.config

    # 1. All 7 deck archetypes
    for ru, code in (
        ("Авто", "AUTO"),
        ("Культист", "CULTIST"),
        ("Танцовщица", "BLADE_DANCER"),
        ("Инквизитор", "INQUISITOR"),
        ("Монах", "MONK"),
        ("ДХ", "DEMON_HUNTER"),
        ("Универсал", "GENERAL"),
    ):
        bridge.dispatchCommand("set_deck_archetype", json.dumps({"archetype": ru}))
        assert cfg.deck_archetype == code
        snap = json.loads(bridge.getInitialState())
        assert snap["deckArchetype"] == ru

    # 2. Automation & Merge modes
    for web_mode, enum_mode in (("manual", MergeMode.MANUAL), ("hotkey", MergeMode.SEMI_AUTO), ("autopilot", MergeMode.AUTO)):
        bridge.dispatchCommand("set_merge_mode", json.dumps({"mergeMode": web_mode}))
        assert cfg.merge_mode == enum_mode

    bridge.dispatchCommand("set_auto_summon", '{"enabled": false}')
    bridge.dispatchCommand("set_auto_hero", '{"enabled": false}')
    bridge.dispatchCommand("set_auto_spell", '{"enabled": true}')
    bridge.dispatchCommand("set_auto_upgrade", '{"enabled": false}')
    bridge.dispatchCommand("set_auto_modifier", '{"enabled": false}')
    bridge.dispatchCommand("set_event_barrel", '{"enabled": false}')
    bridge.dispatchCommand("set_merge_delay", '{"delaySec": 0.45}')
    assert cfg.auto_summon_enabled is False
    assert cfg.auto_hero_ability_enabled is False
    assert cfg.auto_battle_spell_enabled is True
    assert cfg.auto_upgrade_enabled is False
    assert cfg.auto_modifier_enabled is False
    assert cfg.event_barrel_enabled is False
    assert mw.auto_controller.cooldown_seconds == pytest.approx(0.45)

    # 3. ESP layers, style, MiniHUD
    bridge.dispatchCommand("set_esp_enabled", '{"enabled": true}')
    bridge.dispatchCommand(
        "set_esp_layers",
        json.dumps({"layers": {"mergeArrows": False, "goldProtection": False, "dodgeHelper": True}}),
    )
    bridge.dispatchCommand("set_esp_style", '{"lineWidth": 4, "opacity": 72}')
    bridge.dispatchCommand("set_mini_hud", '{"visible": true}')
    assert cfg.in_game_overlay_animated_pulse is False
    assert cfg.in_game_overlay_keystone_aura is False
    assert cfg.in_game_overlay_dodge_helper is True
    assert cfg.in_game_overlay_line_width == 4
    assert cfg.in_game_overlay_opacity == pytest.approx(0.72)
    assert cfg.mini_hud_enabled is True

    # 4. Farm, capture, hotkeys, telegram, preview debug, buffer
    bridge.dispatchCommand("set_farm_mode", '{"farmMode": "pvp"}')
    bridge.dispatchCommand("set_farm_limit", '{"limit": 7}')
    bridge.dispatchCommand("set_capture_source", '{"source": "memory"}')
    bridge.dispatchCommand("set_disable_dxgi", '{"disabled": true}')
    bridge.dispatchCommand("set_preview_debug", '{"mode": "off"}')
    bridge.dispatchCommand("set_replay_buffer_cap", '{"cap": 4000}')
    bridge.dispatchCommand(
        "set_hotkeys",
        json.dumps({"moduleBinds": {"LiveArena": "F5", "AutoMerge": "F11"}}),
    )
    bridge.dispatchCommand(
        "set_telegram",
        json.dumps({"token": "tok123", "chatId": "999", "notifyMatches": False}),
    )
    assert cfg.auto_farm_mode == "PVP"
    assert cfg.auto_farm_max_matches == 7
    assert cfg.board_source == "MEMORY"
    assert cfg.capture_backend == "PrintWindow"
    assert cfg.display_debug_overlay is False
    assert cfg.hotkey_toggle_overlay == "F5"
    assert cfg.hotkey_auto_merge == "F11"
    assert cfg.telegram_bot_token == "tok123"
    assert cfg.telegram_chat_id == "999"
    assert cfg.telegram_notify_victories is False

    # 5. Window enumeration (assistant_hwnd excluded) & binding
    snap_init = json.loads(bridge.getInitialState())
    hwnds = [w["hwnd"] for w in snap_init["availableWindows"]]
    assert 111 not in hwnds
    assert 222 in hwnds
    bridge.dispatchCommand("bind_window", '{"hwnd": 222}')
    assert mw.recorder.capture.target_hwnd == 222

    # 6. Full GuiSettingsPayload roundtrip
    gui_payload = {
        "activeThemeId": "custom",
        "themeAccent": "#8FE8CC",
        "themeSurface": "#050808",
        "themeTint": 34,
        "themeMode": "dark",
        "liveBackground": True,
        "noiseEnabled": True,
        "noiseStrength": 42,
        "scanlinesEnabled": False,
        "cursorWakeEnabled": True,
        "auroraSpeed": 1.4,
        "glitchesEnabled": True,
        "crtTearEnabled": False,
        "decodeOnSwitchEnabled": True,
        "ecgPulseEnabled": True,
        "compileBarEnabled": False,
        "reaperAnimEnabled": True,
        "uiTransitionsEnabled": False,
        "animSpeed": 1.3,
        "footerHintsEnabled": False,
        "menuQuality": "Высокий",
        "menuStyleMode": "Обычный",
        "fontScale": 110,
        "density": "compact",
        "backdropPoster": False,
        "language": "en",
    }
    bridge.dispatchCommand("save_gui_settings", json.dumps(gui_payload))
    snap_after_gui = json.loads(bridge.getInitialState())
    for k, v in gui_payload.items():
        assert snap_after_gui["guiSettings"][k] == v

    # 7. Real saved UI profile save + reload
    bridge.dispatchCommand("save_config_profile", '{"name": "TestProfile"}')
    assert cfg.deck_archetype == "GENERAL"
    snap_profiles = json.loads(bridge.getInitialState())
    assert len(snap_profiles["savedConfigs"]) == 1
    pid = snap_profiles["savedConfigs"][0]["id"]

    # Mutate deck & decode setting, then reload saved profile
    bridge.dispatchCommand("set_deck_archetype", '{"archetype": "Авто"}')
    bridge.dispatchCommand("save_gui_settings", '{"decodeOnSwitchEnabled": false}')
    assert cfg.deck_archetype == "AUTO"

    bridge.dispatchCommand("load_config_profile", json.dumps({"id": pid}))
    assert cfg.deck_archetype == "GENERAL"
    assert cfg.gui_settings["decodeOnSwitchEnabled"] is True


def test_bridge_live_gamestate_board_and_arrows_serialization(tmp_path):
    mw = _make_stub_main_window(tmp_path)
    bridge = HybridBridge(mw)  # type: ignore[arg-type]

    board = Board()
    board.set_cell(0, "Cultist", rank=4, confidence=0.98)   # A1
    board.cells[0].is_targeted = True
    board.set_cell(1, "Dryad", rank=2, confidence=0.96)     # A2
    board.set_cell(7, "Harlequin", rank=1, confidence=0.95) # B3

    gs = GameState(
        board=board,
        mana=640,
        summon_cost=190,
        wave=9,
        time_left="0:24",
        danger_level=0.78,
        danger_known=True,
        overall_confidence=0.97,
        damage_rate=345000.0,
        pawn_damage={"A1": 310000.0, "A2": 20000.0, "B3": 15000.0},
        pawn_stacks={"A1": 12},
        hero_ability_ready=True,
        opponent_mana=410,
        opponent_hero_cooldown_sec=7.0,
        enemy_hp_total=125000.0,
    )

    mw.recorder.is_running = True
    mw.latest_game_state = gs
    mw._last_recommendations = [
        SimpleNamespace(from_cell="A2", to_cell="A1", reason="Повысить Культиста A1")
    ]
    mw._last_explanation = SimpleNamespace(
        best_action="Повысить A2 → A1",
        confidence_pct=94,
        why_points=["Босс нацелен на A1", "Выгодный апгрейд ранга"],
        alternatives=[{"action": "Призвать", "score": "70%"}],
    )

    snap = bridge.build_snapshot(include_config=False)
    assert snap["sessionState"] == "running"
    assert snap["scenario"] == "threat"
    assert snap["wave"] == 9
    assert snap["waveTimerSec"] == 24
    assert snap["mana"] == 640
    assert snap["threatPct"] == 78
    assert snap["totalDps"] == 345000
    assert snap["opponentHero"] == "КД 7с"

    cells = {c["coord"]: c for c in snap["board"]}
    assert len(cells) == 15
    assert cells["A1"]["unit"] == "cultist"
    assert cells["A1"]["slug"] == "cultist"
    assert cells["A1"]["rank"] == 4
    assert cells["A1"]["dps"] == 310000
    assert cells["A1"]["stacks"] == 12
    assert cells["A1"]["protected"] is True
    assert cells["A1"]["bossTarget"] is True
    assert cells["A2"]["unit"] == "dryad"
    assert cells["B3"]["unit"] == "harlequin"
    assert cells["C5"]["unit"] == "empty"

    assert len(snap["arrows"]) == 1
    assert snap["arrows"][0]["from"] == "A2"
    assert snap["arrows"][0]["to"] == "A1"
    assert snap["arrows"][0]["kind"] == "dryad"

    # Combat tuning command & snapshot sync
    bridge.dispatchCommand(
        "set_combat_tuning",
        json.dumps(
            {
                "autoUpgradeMaxLevel": 4,
                "upgradeManaReserve": 250,
                "upgradePriority": "even",
                "heroMinCooldownSec": 22,
                "heroTriggerMode": "danger_55",
                "spellThreatThreshold": 70,
                "eventBarrelCooldownSec": 6.5,
                "eventBarrelFullDelaySec": 2.5,
                "summonCooldownSec": 1.4,
                "minConfidencePct": 75,
            }
        ),
    )
    snap2 = bridge.build_snapshot(include_config=True)
    assert snap2["autoUpgradeMaxLevel"] == 4
    assert snap2["upgradeManaReserve"] == 250
    assert snap2["upgradePriority"] == "even"
    assert snap2["heroMinCooldownSec"] == 22.0
    assert snap2["heroTriggerMode"] == "danger_55"
    assert snap2["spellThreatThreshold"] == 70
    assert snap2["eventBarrelCooldownSec"] == 6.5
    assert snap2["eventBarrelFullDelaySec"] == 2.5
    assert snap2["summonCooldownSec"] == 1.4
    assert snap2["minConfidencePct"] == 75

    bridge.dispatchCommand(
        "set_combat_tuning",
        json.dumps({"upgradePriority": "selected_slots", "upgradeSlots": [0, 3]}),
    )
    snap3 = bridge.build_snapshot(include_config=True)
    assert snap3["upgradePriority"] == "selected_slots"
    assert snap3["upgradeSlots"] == [0, 3]


def test_bridge_set_farm_running_starts_even_when_checkbox_already_checked(tmp_path):
    mw = _make_stub_main_window(tmp_path)
    farm_calls = []

    class _FakeCheck:
        def __init__(self):
            self._checked = True
            self._blocked = False

        def isChecked(self):
            return self._checked

        def blockSignals(self, block):
            self._blocked = bool(block)

        def setChecked(self, val):
            changed = self._checked != bool(val)
            self._checked = bool(val)
            if changed and not self._blocked:
                mw._on_auto_farm_toggled(self._checked)

    def _on_farm(val):
        farm_calls.append(bool(val))
        mw.config.auto_farm_enabled = bool(val)
        mw.auto_farm.enabled = bool(val)

    mw.chk_auto_farm = _FakeCheck()
    mw._on_auto_farm_toggled = _on_farm
    bridge = HybridBridge(mw)  # type: ignore[arg-type]

    bridge.dispatchCommand("set_farm_running", '{"running": true}')
    assert farm_calls == [True]
    assert mw.auto_farm.enabled is True
    assert bridge.build_snapshot()["farmRunning"] is True


def test_bridge_set_session_state_pause_then_running_resumes_not_begin(tmp_path):
    mw = _make_stub_main_window(tmp_path)
    mw.recorder.is_running = True
    mw.recorder.is_paused = False
    bridge = HybridBridge(mw)  # type: ignore[arg-type]

    bridge.dispatchCommand("set_session_state", '{"sessionState": "paused"}')
    assert mw.recorder.is_paused is True
    assert bridge.build_snapshot()["sessionState"] == "paused"

    mw._calls.clear()
    bridge.dispatchCommand("set_session_state", '{"sessionState": "running"}')
    assert "resume" in mw._calls
    assert "begin" not in mw._calls
    assert mw.recorder.is_paused is False
    assert bridge.build_snapshot()["sessionState"] == "running"


def test_match_session_service_resume_clears_paused_even_on_state_drift():
    from game.match_session import MatchSessionService, MatchSessionState

    rec = SimpleNamespace(is_running=True, is_paused=True)
    rec.pause_recording = lambda: setattr(rec, "is_paused", True)
    rec.resume_recording = lambda: setattr(rec, "is_paused", False)

    svc = MatchSessionService(
        recorder=rec,  # type: ignore[arg-type]
        database=SimpleNamespace(),  # type: ignore[arg-type]
        learning_engine=SimpleNamespace(),  # type: ignore[arg-type]
    )
    svc.session_state = MatchSessionState.RECORDING  # simulated drift while recorder is paused
    svc.resume_match()
    assert rec.is_paused is False
    assert svc.session_state == MatchSessionState.RECORDING

    svc.pause_match()
    assert rec.is_paused is True
    assert svc.session_state == MatchSessionState.PAUSED


def test_main_window_auto_farm_toggled_resumes_paused_recorder(tmp_path):
    from ui.main_window import MainWindow

    calls = []
    rec = SimpleNamespace(is_running=True, is_paused=True)
    farm_starts = []
    mw = SimpleNamespace(
        config=SimpleNamespace(auto_farm_enabled=False, auto_farm_max_matches=0, save_on_close=False),
        recorder=rec,
        auto_controller=SimpleNamespace(clear_stop_latch=lambda: calls.append("clear_latch")),
        auto_farm=SimpleNamespace(start=lambda max_matches=0: farm_starts.append(max_matches), stop=lambda: None),
        farm_timer=SimpleNamespace(isActive=lambda: False, start=lambda: calls.append("timer_start"), stop=lambda: None),
        _resume_recording=lambda: (setattr(rec, "is_paused", False), calls.append("resume")),
        _start_recording=lambda: calls.append("start"),
    )
    MainWindow._on_auto_farm_toggled(mw, True)
    assert "clear_latch" in calls
    assert "resume" in calls
    assert "start" not in calls
    assert farm_starts == [0]
    assert rec.is_paused is False


def test_bridge_dedup_arrows_clock_dragon_labels_and_auto_deck_detection(tmp_path):
    mw = _make_stub_main_window(tmp_path)
    bridge = HybridBridge(mw)  # type: ignore[arg-type]

    board = Board()
    board.set_cell(10, "Witch", rank=2, confidence=0.98)       # C1
    board.set_cell(12, "Witch", rank=2, confidence=0.98)       # C3
    board.set_cell(11, "HeroDragon", rank=1, confidence=0.99)  # C2
    board.set_cell(13, "Clock", rank=3, confidence=0.99)       # C4

    gs = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        hand_units=["Cultist", "Dryad", "Harlequin", "Clock", "Witch"],
        mana=500,
        summon_cost=100,
        boss_armor_broken_pct=0.0,
    )
    mw.recorder.is_running = True
    mw.latest_game_state = gs
    # Symmetric duplicate recs C1->C3 and C3->C1
    mw._last_recommendations = [
        SimpleNamespace(from_cell="C1", to_cell="C3", reason="Слить C1 -> C3"),
        SimpleNamespace(from_cell="C3", to_cell="C1", reason="Слить C3 -> C1"),
    ]

    snap = bridge.build_snapshot(include_config=False)
    assert len(snap["arrows"]) == 1
    assert snap["arrows"][0]["from"] == "C1"
    assert snap["arrows"][0]["to"] == "C3"

    cells = {c["coord"]: c for c in snap["board"]}
    assert cells["C2"]["slug"] == "herodragon"
    assert cells["C2"]["name"] == "Дракончик"
    assert cells["C4"]["slug"] == "clock"
    assert cells["C4"]["name"] == "Часы Власти"

    assert [c["slug"] for c in snap["detectedDeck"]] == ["cultist", "dryad", "harlequin", "clock", "witch"]
    assert snap["detectedArchetype"] == "Культист"
    assert snap["bossArmorShred"] == 0

    bridge.dispatchCommand("auto_detect_deck", "{}")
    assert mw.config.deck_archetype == "AUTO"
    assert mw.config.deck_units == ["cultist", "dryad", "harlequin", "clock", "witch"]


def test_hybrid_notices_replace_legacy_qmessagebox(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    from ui.main_window import MainWindow

    mw = _make_stub_main_window(tmp_path)
    bridge = HybridBridge(mw)  # type: ignore[arg-type]
    mw.hybrid_shell = SimpleNamespace(bridge=bridge)
    mw._is_hybrid_ui_active = lambda: MainWindow._is_hybrid_ui_active(mw)
    mw._show_hybrid_notice = lambda **kw: MainWindow._show_hybrid_notice(mw, **kw)
    mw._shutdown_thread = None
    mw.isVisible = lambda: True

    received_notices: list[dict] = []
    received_toasts: list[str] = []
    bridge.noticeRequested.connect(lambda raw: received_notices.append(json.loads(raw)))
    bridge.toastMessage.connect(received_toasts.append)

    popups: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: popups.append("warning"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: popups.append("information"))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: popups.append("critical"))
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: popups.append("exec"))

    # 1. Unbound window on _start_recording emits CAPTURE_UNBOUND modal notice instead of QMessageBox
    mw.recorder.capture.get_diagnostics = lambda: {"target_process": "None"}
    MainWindow._start_recording(mw)
    assert popups == []
    assert len(received_notices) == 1
    assert received_notices[0]["code"] == "CAPTURE_UNBOUND"
    assert received_notices[0]["level"] == "warning"
    assert [a["id"] for a in received_notices[0]["actions"]] == [
        "open_window_capture",
        "auto_bind_and_start",
        "dismiss",
    ]
    snap = bridge.build_snapshot(include_config=False)
    assert snap["errorsCount"] == 1
    assert snap["lastNotice"]["code"] == "CAPTURE_UNBOUND"

    # 2. _show_recording_error emits RECORDING_ERROR notice with retry action
    MainWindow._show_recording_error(mw, "Match Start", "boom", "STOPPED")
    assert popups == []
    assert received_notices[-1]["code"] == "RECORDING_ERROR"
    assert received_notices[-1]["actions"][0]["id"] == "retry_start_recording"
    assert bridge.build_snapshot(include_config=False)["errorsCount"] == 2

    # 3. clear_errors resets errorsCount
    bridge.dispatchCommand("clear_errors", "{}")
    assert bridge.build_snapshot(include_config=False)["errorsCount"] == 0

    # 4. _on_stop_finished in hybrid mode emits toast + feed event (no QMessageBox)
    mw._stop_thread = None
    mw.latest_game_state = None
    mw.latest_raw_frame = None
    mw._last_recommendations = []
    mw.btn_start = SimpleNamespace(setEnabled=lambda *a: None)
    mw.btn_pause = SimpleNamespace(setEnabled=lambda *a: None, setText=lambda *a: None)
    mw.btn_stop = SimpleNamespace(setEnabled=lambda *a: None, setText=lambda *a: None)
    mw.btn_gv_pause = SimpleNamespace(setEnabled=lambda *a: None, setText=lambda *a: None)
    mw.btn_gv_stop = SimpleNamespace(setEnabled=lambda *a: None, setText=lambda *a: None)
    mw.preview_widget = SimpleNamespace(
        set_active_recommendation=lambda *a: None,
        clear_frame=lambda: None,
        set_recording_status=lambda **kw: None,
    )
    mw._update_real_game_pipeline_state = lambda: None
    mw._sync_preview_timer = lambda: None
    mw.video_bg = None
    MainWindow._on_stop_finished(mw, True, {"actions": 12, "duration": "01:23", "states": 45}, None)
    assert popups == []
    assert any("Запись завершена: 12 действ., 01:23" in t for t in received_toasts)


