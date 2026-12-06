"""
Configuration module for Rush Royale Game Assistant.
Manages global settings, calibration coordinates, capture preferences, and persistence paths.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
from dataclasses import MISSING, asdict, dataclass, field, fields
from enum import Enum
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger("AssistantConfig")

_SOURCE_ROOT = Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    """Root containing bundled read-only application resources."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    return _SOURCE_ROOT


def application_root() -> Path:
    """Writable folder beside the EXE, or the source tree in Python mode."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _SOURCE_ROOT


def default_config_path() -> Path:
    return application_root() / "config.json"


_TRUE_WORDS = frozenset({"да", "1", "true", "on", "yes"})
_FALSE_WORDS = frozenset({"", "false", "off", "no", "нет", "0"})

DEFAULT_UI_HUE = 270
LEGACY_UI_HUE = 197


def parse_config_bool(raw_val: object, default: bool = False) -> bool:
    """Coerce a JSON-ish value to bool, falling back to *default* when unsure."""
    if isinstance(raw_val, bool):
        return raw_val
    if isinstance(raw_val, (int, float)):
        return bool(raw_val)
    if isinstance(raw_val, str):
        text = raw_val.strip().lower()
        if text in _TRUE_WORDS:
            return True
        if text in _FALSE_WORDS:
            return False
    logger.warning("Invalid boolean %r, using default %r", raw_val, default)
    return default


def ensure_runtime_dataset() -> Path:
    """Copies bundled templates to a writable EXE-side dataset on first run."""
    target = application_root() / "dataset"
    if getattr(sys, "frozen", False) and not target.exists():
        source = resource_root() / "dataset"
        if source.exists():
            shutil.copytree(source, target)
    return target


class AssistantMode(str, Enum):
    OBSERVE = "OBSERVE"
    SHADOW = "SHADOW"
    ANALYSIS = "ANALYSIS"
    COACH = "COACH"
    AUTO = "AUTO"


class CaptureSource(str, Enum):
    REAL_GAME = "REAL_GAME"
    MOCK_SIMULATOR = "MOCK_SIMULATOR"


class UIMode(str, Enum):
    FULL_DASHBOARD = "FULL_DASHBOARD"
    COMPACT = "COMPACT"
    GAME_VIEW = "GAME_VIEW"


class MergeMode(str, Enum):
    MANUAL = "MANUAL"
    SEMI_AUTO = "SEMI_AUTO"
    AUTO = "AUTO"


@dataclass
class BoardCalibration:
    """
    Normalized relative coordinates (0.0 to 1.0) within the game viewport.
    Allows resolution and aspect-ratio independent board localization.
    Rush Royale player board has 3 rows and 5 columns (15 cells).
    """

    board_top_left_x: float = 0.178
    board_top_left_y: float = 0.588
    board_width: float = 0.651
    board_height: float = 0.23
    rows: int = 3
    cols: int = 5
    mana_roi: Tuple[float, float, float, float] = (0.16, 0.825, 0.24, 0.06)
    summon_roi: Tuple[float, float, float, float] = (0.525, 0.852, 0.11, 0.04)
    wave_roi: Tuple[float, float, float, float] = (0.28, 0.515, 0.42, 0.058)
    hero_roi: Tuple[float, float, float, float] = (0.795, 0.908, 0.163, 0.083)
    battle_spell_roi: Tuple[float, float, float, float] = (0.712, 0.828, 0.13, 0.075)
    deck_cards_roi: Tuple[float, float, float, float] = (0.037, 0.897, 0.747, 0.095)
    enemy_track_roi: Tuple[float, float, float, float] = (0.005, 0.584, 0.166, 0.242)
    battle_button_roi: Tuple[float, float, float, float] = (0.35, 0.77, 0.34, 0.07)
    results_continue_roi: Tuple[float, float, float, float] = (0.37, 0.932, 0.17, 0.036)
    coop_tab_roi: Tuple[float, float, float, float] = (0.76, 0.76, 0.18, 0.07)
    coop_chapter6_roi: Tuple[float, float, float, float] = (0.2, 0.39, 0.6, 0.08)
    coop_endless_roi: Tuple[float, float, float, float] = (0.2, 0.5, 0.6, 0.08)
    coop_battle_roi: Tuple[float, float, float, float] = (0.38, 0.648, 0.24, 0.042)
    coop_random_partner_roi: Tuple[float, float, float, float] = (0.55, 0.378, 0.28, 0.044)
    results_popup_continue_roi: Tuple[float, float, float, float] = (0.55, 0.555, 0.22, 0.055)
    event_barrel_roi: Tuple[float, float, float, float] = (0.885, 0.675, 0.095, 0.068)

    def __post_init__(self) -> None:
        try:
            self.rows = max(1, min(10, int(self.rows)))
        except (TypeError, ValueError):
            self.rows = 3
        try:
            self.cols = max(1, min(10, int(self.cols)))
        except (TypeError, ValueError):
            self.cols = 5

        def _clamp_f(val: object, default: float, lo: float = 0.0, hi: float = 1.0) -> float:
            try:
                v = float(val)
                if v != v:  # NaN
                    return default
                return max(lo, min(hi, v))
            except (TypeError, ValueError):
                return default

        self.board_top_left_x = _clamp_f(self.board_top_left_x, 0.178, 0.0, 0.99)
        self.board_top_left_y = _clamp_f(self.board_top_left_y, 0.588, 0.0, 0.99)
        self.board_width = _clamp_f(self.board_width, 0.651, 0.01, 1.0)
        self.board_height = _clamp_f(self.board_height, 0.23, 0.01, 1.0)

        defaults = type(self).__dataclass_fields__
        for fname, fdef in defaults.items():
            if not fname.endswith("_roi"):
                continue
            raw = getattr(self, fname, None)
            def_tuple = fdef.default
            if isinstance(raw, (list, tuple)) and len(raw) >= 4:
                setattr(
                    self,
                    fname,
                    (
                        _clamp_f(raw[0], def_tuple[0], 0.0, 0.99),
                        _clamp_f(raw[1], def_tuple[1], 0.0, 0.99),
                        _clamp_f(raw[2], def_tuple[2], 0.01, 1.0),
                        _clamp_f(raw[3], def_tuple[3], 0.01, 1.0),
                    ),
                )
            else:
                setattr(self, fname, def_tuple)

    def to_dict(self) -> dict:
        """Serializes calibration fields as plain JSON-safe lists/primitives."""
        raw = asdict(self)
        out = {}
        for k, v in raw.items():
            out[k] = list(v) if isinstance(v, tuple) else v
        return out

    @classmethod
    def from_dict(cls, raw: Optional[dict]) -> BoardCalibration:
        """Builds a clamped BoardCalibration from a serialized mapping."""
        if not isinstance(raw, dict):
            return cls()
        valid = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in valid})


def calibration_profile_key(width: int, height: int) -> str:
    """Canonical WxH key for per-resolution calibration profiles."""
    try:
        w = int(width)
        h = int(height)
    except (TypeError, ValueError):
        return ""
    if w <= 0 or h <= 0:
        return ""
    return f"{w}x{h}"


def find_matching_calibration_profile(
    profiles: Optional[dict],
    width: int,
    height: int,
    aspect_tol: float = 0.035,
) -> Tuple[Optional[str], Optional[dict]]:
    """Finds exact WxH profile first, or closest aspect-ratio match within tolerance."""
    if not isinstance(profiles, dict) or not profiles:
        return None, None
    key = calibration_profile_key(width, height)
    if not key:
        return None, None
    exact = profiles.get(key)
    if isinstance(exact, dict):
        return key, exact

    target_aspect = float(width) / float(height)
    best_key: Optional[str] = None
    best_profile: Optional[dict] = None
    best_diff = aspect_tol

    for pkey, pdata in profiles.items():
        if not isinstance(pkey, str) or not isinstance(pdata, dict) or "x" not in pkey:
            continue
        parts = pkey.lower().split("x", 1)
        try:
            pw = int(parts[0].strip())
            ph = int(parts[1].strip())
        except (TypeError, ValueError):
            continue
        if pw <= 0 or ph <= 0:
            continue
        diff = abs((float(pw) / float(ph)) - target_aspect)
        if diff <= best_diff:
            best_diff = diff
            best_key = pkey
            best_profile = pdata

    return best_key, best_profile


@dataclass
class AssistantConfig:
    current_mode: AssistantMode = AssistantMode.OBSERVE
    capture_source: CaptureSource = CaptureSource.REAL_GAME
    deck_units: list[str] = field(default_factory=list)
    classifier_model: str = "unitcnn"
    auto_mode_enabled: bool = False
    auto_summon_enabled: bool = True
    auto_hero_ability_enabled: bool = True
    auto_battle_spell_enabled: bool = True
    auto_upgrade_enabled: bool = True
    auto_upgrade_max_level: int = 5
    upgrade_mana_reserve: int = 0
    upgrade_priority: str = "dps_only"
    upgrade_slots: list[int] = field(default_factory=list)
    auto_modifier_enabled: bool = True
    event_barrel_enabled: bool = True
    event_barrel_cooldown_sec: float = 4.0
    event_barrel_full_delay_sec: float = 1.5
    hero_min_cooldown_sec: float = 15.0
    hero_trigger_mode: str = "always"
    spell_threat_threshold_pct: int = 0
    merge_delay_sec: float = 0.6
    summon_cooldown_sec: float = 1.0
    min_confidence_pct: int = 60
    auto_farm_enabled: bool = False
    auto_farm_mode: str = "COOP_CHAPTER_6"
    auto_farm_delay_sec: float = 4.0
    auto_farm_max_matches: int = 0
    merge_mode: MergeMode = MergeMode.MANUAL
    deck_archetype: str = "AUTO"
    save_on_close: bool = field(default=True, repr=False, compare=False)
    target_window_title: str = "Rush Royale"
    target_process_names: list[str] = field(default_factory=lambda: ["winrr"])
    capture_backend: str = "AUTO"
    board_source: str = "MEMORY"
    display_debug_overlay: bool = True
    save_rolling_buffer: bool = True
    save_action_screenshots: bool = True
    rolling_buffer_seconds: float = 5.0
    replay_full_resolution: bool = False
    replay_frame_fps: int = 15
    replay_save_stride: int = 2
    replay_jpeg_quality: int = 85
    confidence_threshold: float = 0.7
    min_cell_contour_area: int = 400
    window_width: int = 1280
    window_height: int = 800
    window_x: int = -1
    window_y: int = -1
    window_maximized: bool = False
    ui_mode: UIMode = UIMode.FULL_DASHBOARD
    background_video: bool = False
    background_video_path: str = "assets/video/background_loop.mp4"
    background_video_dim: float = 0.55
    ui_hue: int = DEFAULT_UI_HUE
    ui_saturation: float = 1.0
    ui_brightness: float = 1.0
    ui_font_scale: float = 1.0
    ui_density: str = "normal"
    hidden_buttons: list[str] = field(default_factory=lambda: ["frame", "replay", "scan"])
    hotkey_auto_merge: str = "F9"
    hotkey_single_merge: str = "F8"
    hotkey_single_summon: str = "F7"
    hotkey_emergency_stop: str = "F10"
    hotkey_toggle_overlay: str = "F6"
    video_capture_disabled: bool = False
    in_game_overlay_enabled: bool = True
    in_game_overlay_animated_pulse: bool = True
    in_game_overlay_keystone_aura: bool = True
    in_game_overlay_rank_preview: bool = True
    in_game_overlay_dps_enabled: bool = True
    in_game_overlay_summon_counter: bool = True
    in_game_overlay_dodge_helper: bool = True
    in_game_overlay_stacks_enabled: bool = True
    in_game_overlay_armor_shred: bool = True
    in_game_overlay_boss_threat: bool = True
    in_game_overlay_ability_rings: bool = True
    in_game_overlay_dps_mvp: bool = True
    in_game_overlay_mana_progress: bool = True
    in_game_overlay_board_pressure: bool = True
    in_game_overlay_opponent_hud: bool = True
    in_game_overlay_synergy_links: bool = True
    in_game_overlay_line_width: int = 3
    in_game_overlay_opacity: float = 0.85
    capture_fps: int = 60
    preview_fps: int = 60
    vision_fps: int = 15
    ai_fps: int = 10
    memory_poll_hz: float = 10.0
    base_dir: Path = field(default_factory=application_root)
    data_dir: Path = field(default_factory=lambda: application_root() / "data")
    dataset_dir: Path = field(default_factory=lambda: resource_root() / "dataset")
    review_samples_dir: Path = field(
        default_factory=lambda: application_root() / "dataset" / "real_samples" / "review_candidates"
    )
    db_name: str = "assistant_history.sqlite3"
    screenshots_dirname: str = "screenshots"
    calibration: BoardCalibration = field(default_factory=BoardCalibration)
    calibration_profiles: dict = field(default_factory=dict)
    # Telegram Bot integration fields
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_proxy: str = ""
    telegram_notify_victories: bool = True
    telegram_alerts_enabled: bool = True
    # Mini HUD floating status bar
    mini_hud_enabled: bool = False
    mini_hud_x: int = -1
    mini_hud_y: int = -1
    # Hybrid WebEngine UI & DeadCode GUI customization settings
    use_hybrid_ui: bool = True
    gui_settings: dict = field(default_factory=dict)

    @property
    def is_mock(self) -> bool:
        return self.capture_source == CaptureSource.MOCK_SIMULATOR

    @property
    def db_path(self) -> Path:
        return self.data_dir / self.db_name

    @property
    def screenshots_dir(self) -> Path:
        p = self.data_dir / self.screenshots_dirname
        p.mkdir(parents=True, exist_ok=True)
        return p

    def save(self, config_path: Optional[Path] = None) -> None:
        requested_path = config_path
        if config_path is None:
            config_path = default_config_path()

        if requested_path is None:
            base_text = str(self.base_dir).lower()
            if "pytest-of-" in base_text or "\\temp\\" in base_text:
                return

        def _serialize_path(p: Path, root: Path) -> str:
            """Returns a portable relative string when *p* lives inside *root*."""
            try:
                rp = p.resolve()
                rr = root.resolve()
                if rp.is_relative_to(rr):
                    rel = rp.relative_to(rr)
                    return "." if str(rel) == "" else str(rel)
            except (ValueError, OSError):
                pass
            return str(p)

        data = asdict(self)
        data.pop("save_on_close", None)
        data["current_mode"] = self.current_mode.value
        data["capture_source"] = self.capture_source.value
        data["ui_mode"] = self.ui_mode.value
        data["merge_mode"] = self.merge_mode.value

        if not getattr(self, "save_on_close", True):
            try:
                on_disk = json.loads(config_path.read_text(encoding="utf-8"))
                persisted = on_disk.get("capture_source")
                if isinstance(persisted, str) and persisted.strip():
                    data["capture_source"] = persisted
            except Exception:
                data["capture_source"] = CaptureSource.REAL_GAME.value

        app_root = application_root()
        if self.base_dir.resolve() == app_root.resolve():
            data["base_dir"] = _serialize_path(self.base_dir, app_root)
            data["data_dir"] = _serialize_path(self.data_dir, app_root)
            data["dataset_dir"] = _serialize_path(self.dataset_dir, app_root)
            data["review_samples_dir"] = _serialize_path(self.review_samples_dir, app_root)
        else:
            data["base_dir"] = str(self.base_dir)
            data["data_dir"] = str(self.data_dir)
            data["dataset_dir"] = str(self.dataset_dir)
            data["review_samples_dir"] = str(self.review_samples_dir)

        local_path = config_path.with_name("config.local.json")
        telegram_keys = (
            "telegram_bot_token",
            "telegram_chat_id",
            "telegram_proxy",
            "telegram_notify_victories",
            "telegram_alerts_enabled",
        )
        if local_path.is_file():
            local_payload = {k: data.get(k) for k in telegram_keys if k in data}
            for k in ("telegram_bot_token", "telegram_chat_id"):
                data[k] = ""
            try:
                tmp_local = local_path.with_name(f"{local_path.name}.tmp")
                with open(tmp_local, "w", encoding="utf-8") as lf:
                    json.dump(local_payload, lf, indent=2, ensure_ascii=False)
                tmp_local.replace(local_path)
            except Exception as e:
                logger.warning("Failed to save local telegram overrides to %s: %s", local_path, e)

        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            if config_path.exists():
                bak_path = config_path.with_name(f"{config_path.name}.bak")
                primary_is_valid = False
                try:
                    with open(config_path, "r", encoding="utf-8") as f:
                        primary_is_valid = isinstance(json.load(f), dict)
                except Exception:
                    pass
                if primary_is_valid:
                    shutil.copy2(config_path, bak_path)
                else:
                    logger.warning("Existing config %s is not valid JSON; keeping the previous .bak", config_path)

            tmp_path = config_path.with_name(f"{config_path.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            tmp_path.replace(config_path)
        except Exception as e:
            logger.error("Failed to save config to %s: %s", config_path, e)

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> AssistantConfig:
        if config_path is None:
            config_path = default_config_path()

        if not config_path.exists():
            instance = cls()
            if getattr(sys, "frozen", False):
                instance.base_dir = application_root()
                instance.data_dir = application_root() / "data"
                instance.dataset_dir = ensure_runtime_dataset()
            try:
                instance.save(config_path)
            except Exception:
                pass
            return instance

        data = None
        for candidate_path in (config_path, config_path.with_name(f"{config_path.name}.bak")):
            if not candidate_path.exists():
                continue
            try:
                with open(candidate_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    break
            except Exception:
                pass

        if not isinstance(data, dict):
            logger.error("All config candidates unreadable for %s; returning default config", config_path)
            return cls()

        local_path = config_path.with_name("config.local.json")
        if local_path.is_file():
            try:
                with open(local_path, "r", encoding="utf-8") as lf:
                    local_data = json.load(lf)
                if isinstance(local_data, dict):
                    for lk, lv in local_data.items():
                        if lv is not None and (not isinstance(lv, str) or lv.strip() or not data.get(lk)):
                            data[lk] = lv
            except Exception as e:
                logger.warning("Failed to read local overrides from %s: %s", local_path, e)

        calib_data = data.pop("calibration", None)
        if isinstance(calib_data, dict):
            valid_calib_fields = {f.name for f in fields(BoardCalibration)}
            filtered_calib = {k: v for k, v in calib_data.items() if k in valid_calib_fields}
            calib = BoardCalibration(**filtered_calib)
        else:
            calib = BoardCalibration()

        def _parse_enum(enum_cls, raw_val, default):
            if isinstance(raw_val, str):
                clean = raw_val.strip().upper()
                for item in enum_cls:
                    if item.value.upper() == clean:
                        return item
            elif isinstance(raw_val, enum_cls):
                return raw_val
            logger.warning("Unknown value %r for %s, falling back to %r", raw_val, enum_cls.__name__, default)
            return default

        data["current_mode"] = _parse_enum(AssistantMode, data.get("current_mode"), AssistantMode.OBSERVE)
        data["capture_source"] = _parse_enum(CaptureSource, data.get("capture_source"), CaptureSource.REAL_GAME)
        data["ui_mode"] = _parse_enum(UIMode, data.get("ui_mode"), UIMode.FULL_DASHBOARD)
        data["merge_mode"] = _parse_enum(MergeMode, data.get("merge_mode"), MergeMode.MANUAL)

        backend_raw = str(data.get("capture_backend", "AUTO")).strip().upper()
        if backend_raw in ("AUTO", "DXGI", "PRINTWINDOW"):
            data["capture_backend"] = "PrintWindow" if backend_raw == "PRINTWINDOW" else backend_raw
        else:
            data["capture_backend"] = "AUTO"

        board_raw = str(data.get("board_source", "MEMORY")).strip().upper()
        if board_raw in ("CV", "MEMORY", "AUTO"):
            data["board_source"] = board_raw
        else:
            data["board_source"] = "MEMORY"

        for bool_field in fields(cls):
            if str(bool_field.type) == "bool" and bool_field.name in data:
                default = bool_field.default
                if default is MISSING:
                    default = bool(bool_field.default_factory())
                data[bool_field.name] = parse_config_bool(data.get(bool_field.name), default)

        def _clamped_float(key: str, default: float, low: float, high: float) -> float:
            try:
                val = float(data.get(key, default))
                if val != val:
                    val = default
            except (TypeError, ValueError):
                val = default
            return max(low, min(high, val))

        def _clamped_int(key: str, default: int, low: int, high: int) -> int:
            try:
                val = int(float(data.get(key, default)))
            except (TypeError, ValueError):
                val = default
            return max(low, min(high, val))

        try:
            hue = int(data.get("ui_hue", DEFAULT_UI_HUE)) % 360
        except (TypeError, ValueError):
            hue = DEFAULT_UI_HUE
        if hue == LEGACY_UI_HUE:
            hue = DEFAULT_UI_HUE
        data["ui_hue"] = hue

        data["ui_saturation"] = _clamped_float("ui_saturation", 1.0, 0.2, 1.6)
        data["ui_brightness"] = _clamped_float("ui_brightness", 1.0, 0.6, 1.6)
        data["ui_font_scale"] = _clamped_float("ui_font_scale", 1.0, 0.8, 1.4)

        density_raw = str(data.get("ui_density", "normal")).strip().lower()
        data["ui_density"] = "compact" if density_raw == "compact" else "normal"

        data["memory_poll_hz"] = _clamped_float("memory_poll_hz", 10.0, 1.0, 60.0)
        data["confidence_threshold"] = _clamped_float("confidence_threshold", 0.7, 0.05, 0.99)
        data["rolling_buffer_seconds"] = _clamped_float("rolling_buffer_seconds", 5.0, 0.5, 60.0)
        data["auto_farm_delay_sec"] = _clamped_float("auto_farm_delay_sec", 4.0, 0.5, 120.0)
        data["hero_min_cooldown_sec"] = _clamped_float("hero_min_cooldown_sec", 15.0, 3.0, 60.0)
        data["event_barrel_cooldown_sec"] = _clamped_float("event_barrel_cooldown_sec", 4.0, 1.5, 15.0)
        data["event_barrel_full_delay_sec"] = _clamped_float("event_barrel_full_delay_sec", 1.5, 0.5, 6.0)
        data["merge_delay_sec"] = _clamped_float("merge_delay_sec", 0.6, 0.1, 2.0)
        data["summon_cooldown_sec"] = _clamped_float("summon_cooldown_sec", 1.0, 0.3, 4.0)
        data["background_video_dim"] = _clamped_float("background_video_dim", 0.55, 0.0, 1.0)
        data["in_game_overlay_opacity"] = _clamped_float("in_game_overlay_opacity", 0.85, 0.1, 1.0)

        data["capture_fps"] = _clamped_int("capture_fps", 60, 1, 240)
        data["preview_fps"] = _clamped_int("preview_fps", 60, 1, 240)
        data["vision_fps"] = _clamped_int("vision_fps", 15, 1, 120)
        data["ai_fps"] = _clamped_int("ai_fps", 10, 1, 60)
        data["replay_frame_fps"] = _clamped_int("replay_frame_fps", 15, 1, 60)
        data["replay_save_stride"] = _clamped_int("replay_save_stride", 2, 1, 30)
        data["replay_jpeg_quality"] = _clamped_int("replay_jpeg_quality", 85, 10, 100)
        data["min_cell_contour_area"] = _clamped_int("min_cell_contour_area", 400, 10, 50000)
        data["auto_upgrade_max_level"] = _clamped_int("auto_upgrade_max_level", 5, 1, 5)
        data["upgrade_mana_reserve"] = _clamped_int("upgrade_mana_reserve", 0, 0, 2000)
        data["spell_threat_threshold_pct"] = _clamped_int("spell_threat_threshold_pct", 0, 0, 95)
        data["min_confidence_pct"] = _clamped_int("min_confidence_pct", 60, 35, 95)
        data["auto_farm_max_matches"] = _clamped_int("auto_farm_max_matches", 0, 0, 10000)
        data["in_game_overlay_line_width"] = _clamped_int("in_game_overlay_line_width", 3, 1, 12)
        data["window_width"] = _clamped_int("window_width", 1280, 400, 7680)
        data["window_height"] = _clamped_int("window_height", 800, 300, 4320)
        if "window_x" in data:
            data["window_x"] = _clamped_int("window_x", -1, -16000, 16000)
        if "window_y" in data:
            data["window_y"] = _clamped_int("window_y", -1, -16000, 16000)
        if "mini_hud_x" in data:
            data["mini_hud_x"] = _clamped_int("mini_hud_x", -1, -16000, 16000)
        if "mini_hud_y" in data:
            data["mini_hud_y"] = _clamped_int("mini_hud_y", -1, -16000, 16000)

        profiles_raw = data.get("calibration_profiles")
        clean_profiles: dict[str, dict] = {}
        if isinstance(profiles_raw, dict):
            for pkey, pval in profiles_raw.items():
                if isinstance(pkey, str) and pkey.strip() and isinstance(pval, dict):
                    clean_profiles[pkey.strip()] = BoardCalibration.from_dict(pval).to_dict()
        data["calibration_profiles"] = clean_profiles

        gui_raw = data.get("gui_settings")
        data["gui_settings"] = dict(gui_raw) if isinstance(gui_raw, dict) else {}

        deck_raw = data.get("deck_units", [])
        if isinstance(deck_raw, (list, tuple)):
            data["deck_units"] = [str(u).strip() for u in deck_raw if isinstance(u, str) and str(u).strip()]
        else:
            data["deck_units"] = []

        slots_raw = data.get("upgrade_slots", [])
        clean_slots: list[int] = []
        if isinstance(slots_raw, (list, tuple)):
            for item in slots_raw:
                try:
                    idx = int(item)
                    if 0 <= idx < 5 and idx not in clean_slots:
                        clean_slots.append(idx)
                except (TypeError, ValueError):
                    continue
        data["upgrade_slots"] = sorted(clean_slots)

        proc_raw = data.get("target_process_names", ["winrr"])
        if isinstance(proc_raw, (list, tuple)):
            cleaned_procs = [str(p).strip().lower() for p in proc_raw if isinstance(p, str) and str(p).strip()]
            data["target_process_names"] = cleaned_procs or ["winrr"]
        else:
            data["target_process_names"] = ["winrr"]

        for str_key, str_def in (
            ("classifier_model", "unitcnn"),
            ("auto_farm_mode", "COOP_CHAPTER_6"),
            ("deck_archetype", "AUTO"),
            ("hero_trigger_mode", "always"),
            ("upgrade_priority", "dps_only"),
            ("target_window_title", "Rush Royale"),
            ("background_video_path", "assets/video/background_loop.mp4"),
            ("hotkey_auto_merge", "F9"),
            ("hotkey_single_merge", "F8"),
            ("hotkey_single_summon", "F7"),
            ("hotkey_emergency_stop", "F10"),
            ("hotkey_toggle_overlay", "F6"),
            ("db_name", "assistant_history.sqlite3"),
            ("screenshots_dirname", "screenshots"),
            ("telegram_bot_token", ""),
            ("telegram_chat_id", ""),
            ("telegram_proxy", ""),
        ):
            if str_key in data and not isinstance(data[str_key], str):
                data[str_key] = str(data[str_key]) if data[str_key] is not None else str_def
            elif str_key in data and str_key.startswith("telegram_"):
                data[str_key] = data[str_key].strip()

        hidden_raw = data.get("hidden_buttons", ["frame", "replay", "scan"])
        if isinstance(hidden_raw, str):
            hidden_raw = [hidden_raw]
        elif not isinstance(hidden_raw, (list, tuple)):
            hidden_raw = []
        data["hidden_buttons"] = [str(item)[:64] for item in hidden_raw if isinstance(item, str)]

        base_raw = data.get("base_dir")
        if not base_raw or base_raw == ".":
            app_base = application_root()
        else:
            p = Path(base_raw)
            if p.is_absolute() and not p.exists():
                app_base = application_root()
            else:
                app_base = p if p.is_absolute() else (application_root() / p).resolve()
        data["base_dir"] = app_base

        data_raw = data.get("data_dir")
        if not data_raw or data_raw == "data":
            data["data_dir"] = app_base / "data"
        else:
            p = Path(data_raw)
            if p.is_absolute() and not p.parent.exists():
                data["data_dir"] = app_base / "data"
            else:
                data["data_dir"] = p if p.is_absolute() else (app_base / p).resolve()

        dataset_raw = data.get("dataset_dir")
        if not dataset_raw or dataset_raw == "dataset":
            data["dataset_dir"] = resource_root() / "dataset"
        else:
            p = Path(dataset_raw)
            if p.is_absolute() and not p.parent.exists():
                data["dataset_dir"] = resource_root() / "dataset"
            else:
                data["dataset_dir"] = p if p.is_absolute() else (app_base / p).resolve()

        review_raw = data.get("review_samples_dir")
        if not review_raw:
            data["review_samples_dir"] = data["dataset_dir"] / "real_samples" / "review_candidates"
        else:
            p = Path(review_raw)
            if p.is_absolute() and not p.parent.exists():
                data["review_samples_dir"] = data["dataset_dir"] / "real_samples" / "review_candidates"
            else:
                data["review_samples_dir"] = p if p.is_absolute() else (app_base / p).resolve()

        if getattr(sys, "frozen", False):
            data["base_dir"] = application_root()
            data["data_dir"] = application_root() / "data"
            data["dataset_dir"] = ensure_runtime_dataset()

        valid_fields = {f.name for f in fields(cls)}
        filtered_data = {k: v for k, v in data.items() if k in valid_fields}
        return cls(calibration=calib, **filtered_data)
