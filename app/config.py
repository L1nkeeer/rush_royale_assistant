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
from typing import Tuple

logger = logging.getLogger("AssistantConfig")


_SOURCE_ROOT = Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    """Root containing bundled read-only application resources."""
    bundled = getattr(sys, "_MEIPASS", None)
    return Path(bundled) if bundled else _SOURCE_ROOT


def application_root() -> Path:
    """Writable folder beside the EXE, or the source tree in Python mode."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _SOURCE_ROOT


def default_config_path() -> Path:
    return application_root() / "config.json"


# JSON has real booleans, but config.json is hand-edited and older builds wrote
# "true"/"false" strings.  `bool("false")` is True, so a string value used to
# silently turn a disabled feature on (AUTO summon, overlay, replay buffer).
_TRUE_WORDS = {"1", "true", "yes", "on", "да"}
_FALSE_WORDS = {"0", "false", "no", "off", "нет", ""}

# Accent hue of the shipped skin.  Kept in sync with `ui.theme.DEFAULT_HUE`
# (pinned by tests/test_ui_customization.py): app/config must not import the
# Qt theme module, because the data pipeline loads this file headless.
DEFAULT_UI_HUE = 270
# The stock hue before the violet skin (a cyan that no longer appears in it).
# `ui.theme.build_stylesheet` treated it as "do not retint", so for a saved
# config it still means "stock" and has to be migrated, not honoured.
LEGACY_UI_HUE = 197


def parse_config_bool(raw_val, default: bool) -> bool:
    """Coerce a JSON-ish value to bool, falling back to *default* when unsure."""
    if isinstance(raw_val, bool):
        return raw_val
    if isinstance(raw_val, (int, float)):
        # bool is a subclass of int, but it is handled above.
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
    MANUAL = "MANUAL"        # Only show recommendations/arrows; no mouse automation
    SEMI_AUTO = "SEMI_AUTO"  # Merge on user keypress/button (Space / F8)
    AUTO = "AUTO"            # Full automatic merging (F9)


@dataclass
class BoardCalibration:
    """
    Normalized relative coordinates (0.0 to 1.0) within the game viewport.
    Allows resolution and aspect-ratio independent board localization.
    Rush Royale player board has 3 rows and 5 columns (15 cells).
    """
    # Relative bounding box of the entire 3x5 player grid inside game viewport
    board_top_left_x: float = 0.178
    board_top_left_y: float = 0.588
    board_width: float = 0.651
    board_height: float = 0.230

    # Grid specifications
    rows: int = 3
    cols: int = 5

    # Other HUD elements relative coordinates
    # Mana flask area (bottom center-left)
    # Covers the mana text plus a small horizontal layout shift between
    # PrintWindow/DXGI captures (the text moves ~15–20 px at 590×1009).
    mana_roi: Tuple[float, float, float, float] = (0.16, 0.825, 0.24, 0.06)  # (x, y, w, h) tight pill bounds
    # Summon button (bottom center)
    summon_roi: Tuple[float, float, float, float] = (0.525, 0.852, 0.110, 0.040)
    # Wave / boss timer (top center)
    # Includes the timer, boss name, and portrait on the right edge.
    wave_roi: Tuple[float, float, float, float] = (0.28, 0.515, 0.42, 0.058)
    # Hero avatar & ability (bottom right)
    hero_roi: Tuple[float, float, float, float] = (0.795, 0.908, 0.163, 0.083)
    # Battle spell hexagon, just left of the hero ability button.  The hero
    # button has no Button component on this build, so both abilities are
    # pressed by ROI centre; this ROI must cover the hexagon, not the hero.
    battle_spell_roi: Tuple[float, float, float, float] = (0.712, 0.828, 0.130, 0.075)
    # Deck upgrade cards (5 cards along bottom edge)
    deck_cards_roi: Tuple[float, float, float, float] = (0.037, 0.897, 0.747, 0.095)
    # Enemy track (path between player gate and monster spawn)
    enemy_track_roi: Tuple[float, float, float, float] = (0.005, 0.584, 0.166, 0.242)
    # Auto-farm lobby battle button and results screen continue button
    battle_button_roi: Tuple[float, float, float, float] = (0.32, 0.78, 0.40, 0.09)
    results_continue_roi: Tuple[float, float, float, float] = (0.30, 0.86, 0.40, 0.08)
    # Co-op / Dungeons navigation ROIs
    coop_tab_roi: Tuple[float, float, float, float] = (0.75, 0.75, 0.20, 0.11)
    coop_chapter6_roi: Tuple[float, float, float, float] = (0.20, 0.39, 0.60, 0.08)
    coop_endless_roi: Tuple[float, float, float, float] = (0.20, 0.50, 0.60, 0.08)
    coop_battle_roi: Tuple[float, float, float, float] = (0.36, 0.66, 0.30, 0.06)
    coop_random_partner_roi: Tuple[float, float, float, float] = (0.52, 0.37, 0.36, 0.06)

    def __post_init__(self) -> None:
        # config.json is user-editable: rows/cols = 0 divides by zero in
        # get_cell_rois and builds a Board with no cells, which then crashes
        # every consumer.  Keep the grid within something readable.
        try:
            self.rows = max(1, min(10, int(self.rows)))
        except (TypeError, ValueError):
            self.rows = 3
        try:
            self.cols = max(1, min(10, int(self.cols)))
        except (TypeError, ValueError):
            self.cols = 5


@dataclass
class AssistantConfig:
    # Operating Mode
    current_mode: AssistantMode = AssistantMode.OBSERVE
    capture_source: CaptureSource = CaptureSource.REAL_GAME
    deck_units: list[str] = field(default_factory=list)
    # Selects the ONNX unit classifier without changing code: unitcnn or mobilenet.
    classifier_model: str = "unitcnn"
    auto_mode_enabled: bool = False  # Strictly disabled by default
    auto_summon_enabled: bool = True  # Automatically summon units in AUTO mode when mana is ready
    auto_hero_ability_enabled: bool = True  # Press the hero ability when its charge is full
    auto_battle_spell_enabled: bool = True  # Press the battle spell when it is ready
    auto_farm_enabled: bool = False  # Continuous auto match loop (lobby -> battle -> match -> results -> lobby)
    auto_farm_mode: str = "COOP_CHAPTER_6"  # "COOP_CHAPTER_6", "COOP_ENDLESS", "PVP"
    auto_farm_delay_sec: float = 4.0  # Delay in lobby before queuing next match
    auto_farm_max_matches: int = 0  # 0 = unlimited matches
    merge_mode: MergeMode = MergeMode.MANUAL  # MANUAL (tips only), SEMI_AUTO (on key/button), AUTO (full bot)
    # GUI tests and embedded callers can disable persistence explicitly.
    save_on_close: bool = field(default=True, repr=False, compare=False)

    # Capture Settings
    target_window_title: str = "Rush Royale"
    # Process names accepted as the game in REAL_GAME mode. Matched as
    # case-insensitive substrings, so "winrr" covers WinRR.exe. Add the wrapper
    # or emulator executable here when the game does not run as WinRR.exe.
    target_process_names: list[str] = field(default_factory=lambda: ["winrr"])
    capture_backend: str = "AUTO"  # "AUTO", "DXGI", "PrintWindow"
    # Where the board comes from: "MEMORY" (direct Unity client memory read),
    # "AUTO", or legacy "CV".
    board_source: str = "MEMORY"
    display_debug_overlay: bool = False  # Off by default to avoid screen obstruction
    save_rolling_buffer: bool = True
    save_action_screenshots: bool = True
    rolling_buffer_seconds: float = 5.0
    # Replay clips must stay at capture resolution: a 480 px clip gives ~32 px
    # cells, which the dataset refuses.  Sampling + a save stride keep the cost
    # of full resolution under control.
    replay_full_resolution: bool = True
    replay_frame_fps: float = 5.0
    replay_save_stride: int = 2
    replay_jpeg_quality: int = 85

    # Vision & Thresholds
    confidence_threshold: float = 0.70
    min_cell_contour_area: int = 400

    # Window Geometry & UI State (Persisted)
    window_width: int = 1280
    window_height: int = 800
    window_x: int = -1
    window_y: int = -1
    window_maximized: bool = False
    ui_mode: UIMode = UIMode.FULL_DASHBOARD

    # Optional decorative video background.  The user supplies the file (default
    # location assets/video/background.mp4); playback is skipped when it is missing.
    background_video: bool = True
    background_video_path: str = "assets/video/background_loop.mp4"
    background_video_dim: float = 0.55

    # Appearance & UI customization (Settings tab).  Colours are a hue plus
    # saturation/brightness factors applied to the built-in cool palette, so a
    # theme stays coherent instead of hand-picking every hex value.
    ui_hue: int = DEFAULT_UI_HUE  # accent hue, 0..359
    ui_saturation: float = 1.0  # 0.2..1.6
    ui_brightness: float = 1.0  # 0.6..1.6 (surfaces only)
    ui_font_scale: float = 1.0  # 0.8..1.4
    ui_density: str = "normal"  # "normal" | "compact"
    # Sidebar controls the user chose to hide; the actions stay reachable from
    # Settings -> Кнопки -> Инструменты.
    hidden_buttons: list[str] = field(default_factory=lambda: ["frame", "replay", "scan"])

    # Hotkeys customization
    hotkey_auto_merge: str = "F9"
    hotkey_single_merge: str = "F8"
    hotkey_single_summon: str = "F7"
    hotkey_emergency_stop: str = "F10"
    hotkey_toggle_overlay: str = "F6"
    video_capture_disabled: bool = False

    # In-Game Overlay (ESP) Settings
    in_game_overlay_enabled: bool = True
    in_game_overlay_animated_pulse: bool = True
    in_game_overlay_keystone_aura: bool = True
    in_game_overlay_rank_preview: bool = True
    in_game_overlay_dps_enabled: bool = True
    in_game_overlay_summon_counter: bool = True
    in_game_overlay_dodge_helper: bool = True
    in_game_overlay_stacks_enabled: bool = True
    in_game_overlay_armor_shred: bool = True
    in_game_overlay_line_width: int = 3
    in_game_overlay_opacity: float = 0.85

    # Multi-Threaded Pipeline Rates (FPS)
    capture_fps: int = 60
    preview_fps: int = 60
    vision_fps: int = 15
    ai_fps: int = 10
    # Memory board polling.  Every tick walks a few pointers, so 10 Hz is
    # enough for merge decisions; raising it competes with the heap sweeps.
    memory_poll_hz: float = 10.0

    # Paths
    base_dir: Path = field(default_factory=application_root)
    data_dir: Path = field(default_factory=lambda: application_root() / "data")
    dataset_dir: Path = field(default_factory=lambda: resource_root() / "dataset")
    # Review samples stay beside the project dataset, or custom review folder if configured.
    review_samples_dir: Path = field(
        default_factory=lambda: application_root() / "dataset" / "real_samples" / "review_candidates"
    )
    db_name: str = "assistant_history.sqlite3"
    screenshots_dirname: str = "screenshots"

    # Calibration
    calibration: BoardCalibration = field(default_factory=BoardCalibration)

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

    def save(self, config_path: Path | None = None) -> None:
        requested_path = config_path
        if config_path is None:
            config_path = default_config_path()

        # Never let a GUI test or another ephemeral caller overwrite the
        # user's persistent project config through MainWindow.closeEvent.
        # Explicit saves to a caller-provided path remain allowed.
        if requested_path is None:
            base_text = str(self.base_dir).lower()
            if "pytest-of-" in base_text or "\\temp\\" in base_text:
                return

        def _serialize_path(p: Path, root: Path) -> str:
            """Returns a portable relative string when *p* lives inside *root*."""
            try:
                rp = p.resolve()
                rr = root.resolve()
                if rp == rr:
                    return "."
                if rp.is_relative_to(rr):
                    return str(rp.relative_to(rr))
            except (ValueError, OSError):
                pass
            return str(p)

        data = asdict(self)
        data.pop("save_on_close", None)
        data["current_mode"] = self.current_mode.value
        data["capture_source"] = self.capture_source.value
        data["ui_mode"] = self.ui_mode.value
        data["merge_mode"] = self.merge_mode.value

        # `--mock` flips capture_source in memory only.  It also sets
        # save_on_close=False, but an explicit save from Settings/Calibration
        # still reached this method and wrote MOCK_SIMULATOR to disk, so the
        # next normal launch silently stopped attaching to the game.
        if not getattr(self, "save_on_close", True):
            try:
                on_disk = json.loads(config_path.read_text(encoding="utf-8"))
                persisted = on_disk.get("capture_source")
                if isinstance(persisted, str) and persisted.strip():
                    data["capture_source"] = persisted
            except Exception:
                data["capture_source"] = CaptureSource.REAL_GAME.value

        # Write portable relative paths when the project lives at the
        # standard application_root() location.  Tests using tmp_path have
        # a different base_dir and keep absolute paths to stay isolated.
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

        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            if config_path.exists():
                bak_path = config_path.with_name(f"{config_path.name}.bak")
                # Only refresh the backup from a file that actually parses.
                # A torn/hand-edited primary used to be copied over the last
                # known-good .bak, destroying the only recovery copy.
                primary_is_valid = False
                try:
                    with open(config_path, "r", encoding="utf-8") as f:
                        primary_is_valid = isinstance(json.load(f), dict)
                except Exception:
                    primary_is_valid = False
                if primary_is_valid:
                    try:
                        shutil.copy2(config_path, bak_path)
                    except Exception:
                        pass
                else:
                    logger.warning(
                        "Existing config %s is not valid JSON; keeping the previous .bak",
                        config_path,
                    )
            tmp_path = config_path.with_name(f"{config_path.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            tmp_path.replace(config_path)
        except Exception as e:
            logger.error(f"Failed to save config to {config_path}: {e}")

    @classmethod
    def load(cls, config_path: Path | None = None) -> AssistantConfig:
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
            except Exception as e:
                logger.warning(f"Failed to read json config from {candidate_path}: {e}")

        if not isinstance(data, dict):
            logger.error(f"All config candidates unreadable for {config_path}; returning default config")
            return cls()

        try:
            calib_data = data.pop("calibration", None)
            if isinstance(calib_data, dict):
                try:
                    valid_calib_fields = {f.name for f in fields(BoardCalibration)}
                    filtered_calib = {k: v for k, v in calib_data.items() if k in valid_calib_fields}
                    calib = BoardCalibration(**filtered_calib)
                except Exception as e:
                    logger.warning(f"Error restoring BoardCalibration: {e}. Falling back to default.")
                    calib = BoardCalibration()
            else:
                calib = BoardCalibration()

            def _parse_enum(enum_cls, raw_val, default):
                if raw_val is None:
                    return default
                if isinstance(raw_val, str):
                    clean = raw_val.strip().upper()
                    for item in enum_cls:
                        if item.value.upper() == clean:
                            return item
                try:
                    return enum_cls(raw_val)
                except Exception:
                    logger.warning(f"Unknown value {raw_val!r} for {enum_cls.__name__}, falling back to {default}")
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

            # A hand-edited "false" string reached dataclass construction and was
            # truthy, so settings like auto_summon_enabled looked ignored.  Every
            # bool field goes through the same parser and keeps its default when
            # the value makes no sense.
            for bool_field in fields(cls):
                if str(bool_field.type) != "bool" or bool_field.name not in data:
                    continue
                default = bool_field.default
                if default is MISSING:
                    try:
                        default = bool(bool_field.default_factory())
                    except Exception:
                        default = False
                data[bool_field.name] = parse_config_bool(data.get(bool_field.name), default)

            # Appearance: never let a hand-edited json push the skin into a
            # state the user cannot recover from (pure black text, 0 px fonts).
            def _clamped_float(key: str, default: float, low: float, high: float) -> float:
                try:
                    value = float(data.get(key, default))
                except (TypeError, ValueError):
                    return default
                if value != value:  # NaN
                    return default
                return max(low, min(high, value))

            try:
                hue = int(data.get("ui_hue", DEFAULT_UI_HUE)) % 360
            except (TypeError, ValueError):
                hue = DEFAULT_UI_HUE
            if hue == LEGACY_UI_HUE:
                # A saved 197 means "stock" (it used to disable retinting), and
                # stock is violet now: keeping 197 would repaint every existing
                # installation cyan on the first start after the change.
                hue = DEFAULT_UI_HUE
            data["ui_hue"] = hue
            data["ui_saturation"] = _clamped_float("ui_saturation", 1.0, 0.2, 1.6)
            data["ui_brightness"] = _clamped_float("ui_brightness", 1.0, 0.6, 1.6)
            data["ui_font_scale"] = _clamped_float("ui_font_scale", 1.0, 0.8, 1.4)
            data["ui_density"] = (
                "compact" if str(data.get("ui_density", "normal")).strip().lower() == "compact" else "normal"
            )
            data["memory_poll_hz"] = _clamped_float("memory_poll_hz", 10.0, 1.0, 60.0)
            hidden_raw = data.get("hidden_buttons", ["frame", "replay", "scan"])
            if isinstance(hidden_raw, str):
                hidden_raw = [hidden_raw]
            if not isinstance(hidden_raw, (list, tuple)):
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
        except Exception as e:
            logger.exception(f"Unexpected error constructing AssistantConfig: {e}. Returning default config.")
            return cls()
