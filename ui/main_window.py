"""
Clean Dark Technical Gaming Main Window for Rush Royale AI Assistant.
Implements:
1. 3-Zone Layout:
   - Compact Top Header (Brand, Pipeline Pills, Real Game Target Chip, UI Modes).
   - Left Sidebar (280-340px) with Mode, Game Status grid, Observation stats, and Controls.
   - Center Game Area (70-80% width) with aspect-ratio-preserving GamePreviewWidget.
   - Collapsible Right Panel with compact Shadow AI, Match history, and Debug section.
2. In-Preview Debug HUD:
   - Direct canvas painting of A1..C5 bounding boxes, labels, ranks, and confidences.
   - 100% crash-safe with no external top-level transparent windows.
3. 3 Interface Modes:
   - FULL DASHBOARD: Sidebar + Game Preview + Right Panel.
   - COMPACT: Sidebar + Expanded Game Preview (Right Panel hidden).
   - GAME VIEW: 100% Maximized Game Preview with minimal floating controls & quick restore.
4. Hard Self-Capture Prevention:
   - Target HWND/PID validation, overlap avoidance, and [SAVE RAW FRAME] diagnostic export.
5. Zero False Data: strict UNKNOWN for unverified metrics.
6. Opt-in automation: MANUAL is tips-only, SEMI_AUTO merges on demand (F8 /
   Space), AUTO drives merges and summons until ESC / F10 latches a stop.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, List, Optional
import numpy as np

IS_WINDOWS = os.name == "nt"
from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QGuiApplication,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPixmap,
    QResizeEvent,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ai.shadow_ai import ShadowComparison, ShadowExplanation
from app.config import (
    AssistantConfig,
    AssistantMode,
    BoardCalibration,
    CaptureSource,
    MergeMode,
    UIMode,
    find_matching_calibration_profile,
    resource_root,
)
from data.database import Database
from data.recorder import MatchRecorder
from data.storage import ScreenshotStorage
from game.action import ActionRecord, PlayerActionType
from game.auto_controller import AutoMergeController
from game.auto_farm import AutoFarmController, FarmMode, FarmState
from game.game_state import GameState
from game.match_session import MatchSessionService
from game.units import unit_slug
from ui.asset_scanner_dialog import AssetScannerDialog
from ui.backdrop import StaticBackdrop
from ui.calibration_dialog import CalibrationDialogManager
from ui.game_preview_widget import DebugLevel, GamePreviewWidget
from ui.in_game_overlay import InGameTacticalOverlay
from ui.icons import apply_icon
from ui.mini_hud_widget import MiniHudWidget
from ui.replay_view import ReplayWindowManager
from ui.settings_dialog import TAB_APPEARANCE, TAB_SOURCE, SettingsDialog
from ui.theme import (
    DARK_STYLESHEET,
    DEFAULT_HUE,
    Theme,
    apply_theme,
    build_stylesheet,
)
from ui.toggle_switch import ToggleSwitch
from ui.video_background import VideoBackground
from ui.window_controls import WindowControlButton
from ui.labeling_dialog import LabelingDialog
from ui.window_picker_dialog import WindowPickerDialog
from vision.dataset_manager import DatasetManager

logger = logging.getLogger("MainWindow")

# The poster is dimmed harder when it sits behind an animated video (the video
# widget dims itself by ``background_video_dim``); with the video off the same
# artwork is the whole wallpaper, so it can stay brighter.
POSTER_ONLY_DIM = 0.30

# The preview tick exists to pull fresh capture frames, so it only has to run at
# display rate while capture is live (30 FPS is smooth and cuts CPU/RAM load by 50%).
PREVIEW_INTERVAL_ACTIVE_MS = 33
PREVIEW_INTERVAL_IDLE_MS = 150


def preview_interval(recording: bool) -> int:
    """Timer period for the preview tick, given whether capture is running."""
    return PREVIEW_INTERVAL_ACTIVE_MS if recording else PREVIEW_INTERVAL_IDLE_MS


class _SeamlessSplitterHandle(QSplitterHandle):
    """Transparent handle that never paints a visible stripe over the background."""

    def paintEvent(self, event) -> None:
        pass


class _SeamlessSplitter(QSplitter):
    def createHandle(self) -> QSplitterHandle:
        handle = _SeamlessSplitterHandle(self.orientation(), self)
        handle.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        return handle


# Win32 non-client hit testing constants for frameless 8-direction resize
_WM_NCHITTEST = 0x0084
_HTCLIENT = 1
_HTLEFT = 10
_HTRIGHT = 11
_HTTOP = 12
_HTTOPLEFT = 13
_HTTOPRIGHT = 14
_HTBOTTOM = 15
_HTBOTTOMLEFT = 16
_HTBOTTOMRIGHT = 17
_RESIZE_BORDER_WIDTH = 8


class MainWindow(QMainWindow):
    # Thread-safe Qt Signals
    frame_ready = pyqtSignal()
    action_received = pyqtSignal(object)  # (ActionRecord,)
    shadow_received = pyqtSignal(object)  # (ShadowComparison,)
    # (ShadowExplanation | None, status, recommendations) from ONE snapshot.
    shadow_state_received = pyqtSignal(object, str, object)
    auto_merge_status_changed = pyqtSignal(str, bool)  # (status_text, is_active)
    auto_merge_event_received = pyqtSignal(str)  # (event_description,)
    # The controller latches a panic stop from a worker thread; the mode change
    # itself has to happen on the GUI thread (see `_apply_merge_mode`).
    panic_stopped = pyqtSignal()
    # (ok, summary, error) from the bounded stop worker: the recorder can need
    # ~25 s to drain, and doing that on the GUI thread froze the window.
    stop_finished = pyqtSignal(bool, object, object)
    # Emitted after the shutdown worker has drained the recorder on close.
    shutdown_finished = pyqtSignal()
    # (frame, error) from the START pre-flight capture thread.
    start_preflight_done = pyqtSignal(object, str)
    # (farm_state, message) from the auto-farm controller
    farm_status_changed = pyqtSignal(str, str)
    # Cross-thread command dispatch from TelegramBotWorker -> Qt GUI thread
    telegram_action_requested = pyqtSignal(str, object)
    # Cross-thread completion signal from background imitation training worker
    imitation_training_done = pyqtSignal(object)

    def __init__(self, config: AssistantConfig):
        super().__init__()
        self.config = config
        self.setWindowTitle("Rush Royale AI Game Assistant")
        self._init_window_icon()
        # Custom chrome: the native title bar is replaced by the top glass bar.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        )
        self._dwm_rounded = False
        self._header_compact: Optional[bool] = None
        self._last_preview_frame_id: int = -1
        # Used to surface a stalled/failed capture in the preview instead of
        # leaving the last good frame on screen as if the feed were alive.
        self._last_preview_frame_time: float = 0.0
        self._last_inspect_frame_id: int = -1
        self._last_inspect_count: int = 0
        self._last_explanation: Optional[ShadowExplanation] = None
        # Newest Shadow AI rows, delivered with the snapshot (never read from
        # the AI worker's own list from the GUI thread).
        self._last_recommendations: List[Any] = []
        self._last_shadow_status: str = "WAITING FOR VALID STATE"
        self._shadow_compared_count: int = 0
        self._shadow_agreement_count: int = 0
        self._calibration_open: bool = False
        self._settings_dialog: Optional[SettingsDialog] = None
        self.video_bg: Optional[VideoBackground] = None
        # Background shutdown/stop bookkeeping (see _stop_recording/closeEvent).
        self._stop_thread: Optional[threading.Thread] = None
        self._shutdown_thread: Optional[threading.Thread] = None
        self._preflight_thread: Optional[threading.Thread] = None
        self._training_thread: Optional[threading.Thread] = None
        self._drain_done = False
        self._closing = False
        self._shutdown_splash = None
        self._drag_pos = None
        # Newest frame waiting for the GUI thread and whether a delivery is
        # already queued (see `_on_recorder_frame`).
        self._frame_lock = threading.Lock()
        self._pending_frame: Optional[tuple] = None
        self._frame_delivery_scheduled = False
        # showMaximized() inside __init__ pops an empty window before the UI is
        # built; the flag is applied from the first showEvent instead.
        self._pending_maximize = bool(getattr(config, "window_maximized", False))

        # Responsive window geometry limits
        self.setMinimumSize(1000, 650)
        self._restore_window_geometry()

        # Database, Storage, and Recorder
        self._pending_hybrid_notices: list[dict] = []
        try:
            self.db = Database(self.config.db_path)
        except Exception as e:
            logger.critical(f"Fatal error initializing database at {self.config.db_path}: {e}")
            logger.warning("Falling back to in-memory SQLite database! Data will not persist across sessions.")
            self.db = Database(":memory:")
            if self._should_use_hybrid_ui():
                self._pending_hybrid_notices.append(
                    {
                        "code": "DB_WARNING",
                        "level": "warning",
                        "titleRu": "Предупреждение базы данных",
                        "titleEn": "Database Warning",
                        "messageRu": "Не удалось открыть файл базы данных. Включена временная БД в памяти — данные сессии не сохранятся.",
                        "messageEn": "Failed to open database file. Using temporary in-memory database — session data will not be saved.",
                        "detail": f"db_path: {self.config.db_path}\nerror: {e}",
                        "actions": [{"id": "dismiss", "labelRu": "Понятно", "labelEn": "OK", "variant": "primary"}],
                    }
                )
            else:
                QMessageBox.warning(
                    self,
                    "Database Warning",
                    f"Failed to open database at {self.config.db_path}.\nUsing temporary in-memory database. Data will not be saved!",
                )
        self.storage = ScreenshotStorage(self.config.screenshots_dir)
        self.dataset_manager = DatasetManager(
            self.config.dataset_dir,
            review_dir=self.config.review_samples_dir,
        )
        self.recorder = MatchRecorder(self.config, self.db, self.storage)
        self.session_service = MatchSessionService(self.recorder, self.db)

        # Set assistant HWND to prevent self-capture
        self.recorder.capture.set_assistant_hwnd(int(self.winId()))

        # Image pawn recognition is removed: labeled templates are no longer
        # connected to the live detector; pawn identity comes from memory.

        # Connect worker callbacks
        self.recorder.on_frame_processed = self._on_recorder_frame
        self.recorder.on_action_recorded = self._on_recorder_action
        self.recorder.on_shadow_comparison = self._on_recorder_shadow
        self.recorder.on_shadow_state = self._on_recorder_shadow_state
        self.frame_ready.connect(self._handle_frame_ready)
        self.action_received.connect(self._handle_action)
        self.shadow_received.connect(self._handle_shadow)
        self.shadow_state_received.connect(self._handle_shadow_state)
        self.stop_finished.connect(self._on_stop_finished)
        self.imitation_training_done.connect(self._on_imitation_training_done)
        self.shutdown_finished.connect(self._on_shutdown_finished)
        self.start_preflight_done.connect(self._on_start_preflight_done)
        self.telegram_action_requested.connect(self._handle_telegram_action)

        # State tracking
        self.latest_raw_frame: Optional[np.ndarray] = None
        self.latest_game_state: Optional[GameState] = None
        self.match_start_time: Optional[float] = None
        self.snapshots_captured_count: int = 0
        self.last_event_text: str = "Awaiting match events"

        # Preview FPS Tracking
        self.preview_fps: float = 0.0
        self._preview_frames_count: int = 0
        self._preview_fps_timer: float = time.time()

        # Build UI
        self._init_ui()
        # Appearance and the sidebar button set come from the user's config.
        self._apply_customization()
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(14, 14)
        self.size_grip.setStyleSheet("background: transparent;")
        if getattr(self, "hybrid_shell", None) is not None:
            self.size_grip.hide()
        else:
            self.size_grip.raise_()
        self._apply_mode(self.config.current_mode)
        self._apply_ui_mode(self.config.ui_mode)
        self._update_real_game_pipeline_state()
        self._refresh_observation_statistics()

        # Auto-Merge Automation Controller
        # 0.6 s instead of 1.2 s: the memory board refreshes at 20 Hz and every
        # recommendation is re-validated against the live board, so the long
        # pause only made each merge feel sluggish.
        self.auto_controller = AutoMergeController(
            cooldown_seconds=float(getattr(self.config, "merge_delay_sec", 0.6) or 0.6),
            min_confidence_pct=int(getattr(self.config, "min_confidence_pct", 60) or 60),
        )
        self.auto_controller.hero_ability_cooldown_seconds = float(
            getattr(self.config, "hero_min_cooldown_sec", 15.0) or 15.0
        )
        self.auto_controller.summon_cooldown_seconds = float(
            getattr(self.config, "summon_cooldown_sec", 1.0) or 1.0
        )
        try:
            from game.combat_helpers import DeckUpgradeTracker, HeroCooldownTracker

            self._upgrade_tracker = DeckUpgradeTracker()
            self._hero_tracker = HeroCooldownTracker()
        except Exception:
            self._upgrade_tracker = None
            self._hero_tracker = None

        # Transparent In-Game Tactical Overlay directly over WinRR.exe
        self.in_game_overlay = InGameTacticalOverlay(config=self.config)
        if hasattr(self, "recorder") and hasattr(self.recorder, "capture"):
            thwnd = getattr(self.recorder.capture, "target_hwnd", 0)
            if thwnd:
                self.in_game_overlay.set_target_hwnd(thwnd)

        # Smart Telegram alert & Calibration auto-switch state
        self._tg_alert_last_sent: Dict[str, float] = {}
        self._tg_unbound_since: float = 0.0
        self._tg_was_bound: bool = False
        self._tg_low_fps_since: float = 0.0
        self._last_calib_frame_dims: Tuple[int, int] = (0, 0)
        self._active_calib_profile_key: str = ""

        # Compact Always-On-Top Floating Mini HUD Bar
        self.mini_hud = MiniHudWidget()
        gui_accent = str((getattr(self.config, "gui_settings", {}) or {}).get("themeAccent") or "#8FE8CC")
        self.mini_hud.set_accent_color(gui_accent)
        self.mini_hud.toggle_farm_requested.connect(self._on_mini_hud_toggle_farm)
        self.mini_hud.show_main_requested.connect(self._on_mini_hud_show_main)
        self.mini_hud.closed_by_user.connect(self._on_mini_hud_closed)
        self.mini_hud.position_changed.connect(self._on_mini_hud_moved)
        mx = int(getattr(self.config, "mini_hud_x", -1))
        my = int(getattr(self.config, "mini_hud_y", -1))
        if mx >= 0 and my >= 0:
            visible_pos = any(
                scr.availableGeometry().adjusted(-80, -40, 80, 40).contains(mx, my)
                for scr in QGuiApplication.screens()
            )
            if visible_pos:
                self.mini_hud.move(mx, my)
        if bool(getattr(self.config, "mini_hud_enabled", False)):
            if hasattr(self, "btn_mini_hud"):
                self.btn_mini_hud.blockSignals(True)
                self.btn_mini_hud.setChecked(True)
                self.btn_mini_hud.blockSignals(False)
            self.mini_hud.show()
        # The checkbox persisted this flag in config but the controller kept its
        # own default, so unchecking "Авто-призыв" never stopped a summon.
        self.auto_controller.auto_summon_enabled = bool(
            getattr(self.config, "auto_summon_enabled", True)
        )
        self.auto_controller.auto_hero_ability_enabled = bool(
            getattr(self.config, "auto_hero_ability_enabled", True)
        )
        self.auto_controller.auto_battle_spell_enabled = bool(
            getattr(self.config, "auto_battle_spell_enabled", True)
        )
        self.auto_merge_status_changed.connect(self._update_auto_merge_ui)
        self.auto_merge_event_received.connect(self._on_auto_merge_event)
        # A panic stop must move the mode, the combo and the controller together
        # (`_apply_merge_mode` is the only owner).  Emitting the status signal
        # alone left config/combo on AUTO, so the next F9 flipped AUTO->MANUAL
        # while the button text was the only thing telling the truth.
        self.panic_stopped.connect(lambda: self._apply_merge_mode(MergeMode.MANUAL))

        self.auto_controller.on_merge_started = lambda src, tgt: self.auto_merge_event_received.emit(f"Merging {src}->{tgt}")
        self.auto_controller.on_merge_completed = lambda src, tgt, ok: self.auto_merge_event_received.emit(
            f"Merged {src}->{tgt}" if ok else f"Merge {src}->{tgt} aborted"
        )
        self.auto_controller.on_summon_started = lambda: self.auto_merge_event_received.emit("Summoning unit...")
        self.auto_controller.on_summon_completed = lambda ok: self.auto_merge_event_received.emit(
            "Summoned unit" if ok else "Summon aborted"
        )
        self.auto_controller.on_ability_started = lambda ab: self.auto_merge_event_received.emit(f"Using ability {ab}...")
        self.auto_controller.on_ability_completed = lambda ab, ok: self.auto_merge_event_received.emit(
            f"Ability {ab} used" if ok else f"Ability {ab} aborted"
        )
        self.auto_controller.on_panic_stopped = self.panic_stopped.emit

        # Continuous Auto-Farm Controller
        self.auto_farm = AutoFarmController(
            self.auto_controller,
            config=self.config,
            on_state_changed=lambda st, msg: self.farm_status_changed.emit(st.value, msg),
            on_match_started=self._on_farm_match_started,
            on_match_finished=self._on_farm_match_finished,
        )
        self.farm_status_changed.connect(self._on_farm_status_updated)
        self.panic_stopped.connect(self._on_panic_stop_farm)

        # Hotkeys
        auto_k = getattr(self.config, "hotkey_auto_merge", "F9") or "F9"
        merge_k = getattr(self.config, "hotkey_single_merge", "F8") or "F8"
        summon_k = getattr(self.config, "hotkey_single_summon", "F7") or "F7"
        emg_k = getattr(self.config, "hotkey_emergency_stop", "F10") or "F10"
        overlay_k = getattr(self.config, "hotkey_toggle_overlay", "F6") or "F6"

        self.shortcut_auto_merge = QShortcut(QKeySequence(auto_k), self)
        self.shortcut_auto_merge.setAutoRepeat(False)
        self.shortcut_auto_merge.activated.connect(self._toggle_auto_merge)

        self.shortcut_single_merge_f8 = QShortcut(QKeySequence(merge_k), self)
        self.shortcut_single_merge_f8.setAutoRepeat(False)
        self.shortcut_single_merge_f8.activated.connect(self._execute_single_merge_now)

        self.shortcut_single_merge_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self.shortcut_single_merge_space.setAutoRepeat(False)
        self.shortcut_single_merge_space.activated.connect(self._on_space_shortcut)

        self.shortcut_single_summon_f7 = QShortcut(QKeySequence(summon_k), self)
        self.shortcut_single_summon_f7.setAutoRepeat(False)
        self.shortcut_single_summon_f7.activated.connect(self._execute_single_summon_now)

        self.shortcut_emergency_stop = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.shortcut_emergency_stop.setAutoRepeat(False)
        self.shortcut_emergency_stop.activated.connect(self._emergency_stop_auto_merge)

        self.shortcut_emergency_f10 = QShortcut(QKeySequence(emg_k), self)
        self.shortcut_emergency_f10.setAutoRepeat(False)
        self.shortcut_emergency_f10.activated.connect(self._emergency_stop_auto_merge)

        self.shortcut_toggle_overlay = QShortcut(QKeySequence(overlay_k), self)
        self.shortcut_toggle_overlay.setAutoRepeat(False)
        self.shortcut_toggle_overlay.activated.connect(self._toggle_in_game_overlay)

        self.shortcut_settings = QShortcut(QKeySequence("Ctrl+,"), self)
        self.shortcut_settings.activated.connect(self._open_settings)

        # Application-wide so the emergency stop still works while Settings,
        # Calibration or Replay (separate windows) has focus.
        for _shortcut in (
            self.shortcut_auto_merge,
            self.shortcut_single_merge_f8,
            self.shortcut_single_summon_f7,
            self.shortcut_emergency_f10,
            self.shortcut_toggle_overlay,
            self.shortcut_settings,
        ):
            _shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)

        # Global hotkey poller in Windows (triggers even when game is foreground)
        self._prev_hotkey_auto_down = False
        self._prev_hotkey_merge_down = False
        self._prev_hotkey_summon_down = False
        self._prev_hotkey_emg_down = False
        self._prev_hotkey_overlay_down = False

        self.hotkey_poller_timer = QTimer(self)
        self.hotkey_poller_timer.setInterval(60)
        self.hotkey_poller_timer.timeout.connect(self._poll_global_hotkeys)
        self.hotkey_poller_timer.start()

        # Apply initial merge mode: Always start in MANUAL mode for safety (session-only auto mode)
        self._apply_merge_mode(MergeMode.MANUAL)

        # Decoupled preview timer.  `_sync_preview_timer` owns both the period
        # and the timer type; starting at a hard-coded 16 ms and immediately
        # re-syncing to 100 ms only restarted the timer once for nothing.
        self.preview_timer = QTimer(self)
        self.preview_timer.timeout.connect(self._on_preview_tick)
        self._sync_preview_timer()
        self.preview_timer.start()

        # Periodic Diagnostics & Statistics Timer (1.0s)
        self.stats_timer = QTimer(self)
        self.stats_timer.setInterval(1000)
        self.stats_timer.timeout.connect(self._on_stats_tick)
        self.stats_timer.start()

        # Auto-farm loop poller (runs only when auto-farm is enabled)
        self.farm_timer = QTimer(self)
        self.farm_timer.setInterval(250)
        self.farm_timer.timeout.connect(self._on_farm_tick)
        if hasattr(self, "auto_farm") and getattr(self.auto_farm, "enabled", False):
            self.farm_timer.start()

        self.update_hotkeys()
        self._init_telegram_service()

    def _init_telegram_service(self) -> None:
        """Initializes optional Telegram remote bot service."""
        token = getattr(self.config, "telegram_bot_token", "")
        chat_id = getattr(self.config, "telegram_chat_id", "")
        from app.telegram_bot import TelegramBotService

        def _dispatch_sync(cmd: str, arg: object = None, timeout: float = 10.0):
            if getattr(self, "_closing", False):
                return None
            if threading.current_thread() is threading.main_thread():
                return self._execute_telegram_sync(cmd, arg)
            ev = threading.Event()
            box = {"event": ev, "arg": arg, "result": None, "error": None}
            self.telegram_action_requested.emit(cmd, box)
            if not ev.wait(timeout=timeout):
                raise TimeoutError("Таймаут ожидания ответа от главного окна")
            if box["error"] is not None:
                raise box["error"]
            return box["result"]

        self.telegram_bot = TelegramBotService(
            bot_token=token,
            chat_id=chat_id,
            get_status_callback=lambda: _dispatch_sync("get_status", timeout=8.0),
            get_screenshot_callback=lambda: _dispatch_sync("get_screenshot", timeout=12.0),
            stop_farm_callback=lambda: _dispatch_sync("stop_farm", timeout=12.0),
            start_farm_callback=lambda: _dispatch_sync("start_farm", timeout=12.0),
            single_merge_callback=lambda: _dispatch_sync("single_merge", timeout=10.0),
            single_summon_callback=lambda: _dispatch_sync("single_summon", timeout=10.0),
            set_deck_archetype_callback=lambda arch: _dispatch_sync("set_deck", arch, timeout=8.0),
            get_report_callback=lambda: _dispatch_sync("get_report", timeout=8.0),
            set_farm_mode_callback=lambda mode: _dispatch_sync("set_farm_mode", mode, timeout=8.0),
            on_chat_id_bound=lambda cid: self.telegram_action_requested.emit("bind_chat_id", cid),
            proxy_url=getattr(self.config, "telegram_proxy", ""),
        )
        if self.telegram_bot.is_configured:
            self.telegram_bot.start()

    def _execute_telegram_sync(self, cmd: str, arg: object = None) -> object:
        """Executes a Telegram bot command on the Qt GUI thread and returns its result."""
        if getattr(self, "_closing", False):
            return None

        if cmd == "bind_chat_id":
            cid = str(arg or "").strip()
            if cid:
                self.config.telegram_chat_id = cid
                self.persist_settings()
                dlg = getattr(self, "_settings_dialog", None)
                if dlg is not None and hasattr(dlg, "_refresh_telegram_status"):
                    dlg._refresh_telegram_status()
            return cid

        if cmd == "get_status":
            st = self.latest_game_state
            merge_mode = getattr(self.config, "merge_mode", MergeMode.MANUAL)
            mode_names = {
                MergeMode.AUTO: "АВТО",
                MergeMode.SEMI_AUTO: "ПОЛУ-АВТО (F8)",
                MergeMode.MANUAL: "РУЧНОЙ",
            }
            mode_str = mode_names.get(merge_mode, str(getattr(merge_mode, "value", merge_mode)))
            rec_on = bool(getattr(getattr(self, "recorder", None), "is_running", False))
            farm = getattr(self, "auto_farm", None)
            if farm and getattr(farm, "enabled", False):
                f_state = getattr(getattr(farm, "state", None), "value", "ACTIVE")
                f_done = int(getattr(farm, "matches_completed", 0))
                farm_str = f"ВКЛ ({f_state}, матчей: {f_done})"
            else:
                farm_str = "ВЫКЛ"
            arch = getattr(self.config, "deck_archetype", "AUTO") or "AUTO"
            lines = [
                f"Режим слияния: {mode_str}",
                f"Авто-фарм: {farm_str}",
                f"Запись: {'АКТИВНА' if rec_on else 'ОСТАНОВЛЕНА'}",
                f"Колода: {arch}",
            ]
            if not st:
                lines.append("Матч: ожидание игры.")
            else:
                wave = f"Волна: {st.wave}/{st.wave_total or '?'}" if st.wave else "Вне боя"
                mana = f"Мана: {st.mana}" if st.mana is not None else "Мана: —"
                cap_cells = getattr(getattr(st, "board", None), "total_cells", 15) or 15
                lines.extend([wave, mana, f"Пешек: {st.occupied_cells_count}/{cap_cells}"])
            return "\n".join(lines)

        if cmd == "get_screenshot":
            rec = getattr(self, "recorder", None)
            frame = getattr(self, "latest_raw_frame", None)
            if frame is None and rec is not None:
                frame = getattr(rec, "last_frame", None)
            if (
                frame is None
                and rec is not None
                and getattr(rec, "capture", None) is not None
                and not getattr(self.config, "video_capture_disabled", False)
            ):
                try:
                    if hasattr(rec.capture, "auto_bind_game_window") and not getattr(rec.capture, "target_hwnd", 0):
                        rec.capture.auto_bind_game_window()
                    cap_frame, _ = rec.capture.capture_frame()
                    frame = cap_frame
                except Exception:
                    frame = None
            if frame is not None:
                import cv2

                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    return buf.tobytes()
            return None

        if cmd == "stop_farm":
            if hasattr(self, "auto_farm") and self.auto_farm.enabled:
                self._on_auto_farm_toggled(False)
            if hasattr(self, "chk_auto_farm") and self.chk_auto_farm.isChecked():
                self.chk_auto_farm.blockSignals(True)
                self.chk_auto_farm.setChecked(False)
                self.chk_auto_farm.blockSignals(False)
            if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.MANUAL:
                self._apply_merge_mode(MergeMode.MANUAL)
            return "[ОСТАНОВКА] Авто-фарм и авто-слияния остановлены."

        if cmd == "start_farm":
            self._suppress_recording_dialogs = True
            try:
                if hasattr(self, "chk_auto_farm") and not self.chk_auto_farm.isChecked():
                    self.chk_auto_farm.blockSignals(True)
                    self.chk_auto_farm.setChecked(True)
                    self.chk_auto_farm.blockSignals(False)
                if hasattr(self, "auto_farm") and not self.auto_farm.enabled:
                    self._on_auto_farm_toggled(True)
                if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.AUTO:
                    self._apply_merge_mode(MergeMode.AUTO)
            finally:
                self._suppress_recording_dialogs = False
            rec_running = bool(getattr(getattr(self, "recorder", None), "is_running", False))
            if not rec_running and getattr(self.config, "capture_source", CaptureSource.REAL_GAME) == CaptureSource.REAL_GAME:
                return "[СТАРТ] Авто-фарм и авто-слияния включены (ожидание окна игры WinRR.exe)."
            return "[СТАРТ] Авто-фарм и авто-слияния запущены."

        if cmd == "single_merge":
            prev_event = getattr(self, "last_event_text", "")
            self.last_event_text = ""
            self._execute_single_merge_now()
            msg = getattr(self, "last_event_text", "")
            if msg:
                return f"[ИНФО] {msg}"
            self.last_event_text = prev_event
            return "[ДЕЙСТВИЕ] Выполнено одиночное слияние."

        if cmd == "single_summon":
            prev_event = getattr(self, "last_event_text", "")
            self.last_event_text = ""
            self._execute_single_summon_now()
            msg = getattr(self, "last_event_text", "")
            if msg:
                return f"[ИНФО] {msg}"
            self.last_event_text = prev_event
            return "[ДЕЙСТВИЕ] Выполнен одиночный призыв."

        if cmd == "set_deck" and arg is not None:
            self.update_deck_archetype(str(arg))
            self.persist_settings()
            return f"[КОЛОДА] Установлен архетип: {arg}"

        if cmd == "set_farm_mode" and arg is not None:
            mode_val = str(arg).strip().upper()
            if hasattr(self, "auto_farm"):
                self.auto_farm.set_mode(mode_val)
            if hasattr(self, "config"):
                self.config.auto_farm_mode = mode_val
            if hasattr(self, "combo_farm_mode"):
                idx = self.combo_farm_mode.findData(mode_val)
                if idx >= 0:
                    self.combo_farm_mode.blockSignals(True)
                    self.combo_farm_mode.setCurrentIndex(idx)
                    self.combo_farm_mode.blockSignals(False)
            self.persist_settings()
            labels = {
                "COOP_CHAPTER_6": "Кооп: Глава 6",
                "COOP_ENDLESS": "Кооп: Бесконечный",
                "PVP": "PvP: Обычный бой",
            }
            return f"[ФАРМ] Режим установлен: {labels.get(mode_val, mode_val)}"

        if cmd == "get_report":
            farm = getattr(self, "auto_farm", None)
            started = int(getattr(farm, "matches_started", 0)) if farm else 0
            completed = int(getattr(farm, "matches_completed", 0)) if farm else 0
            elapsed = float(getattr(farm, "elapsed_farm_time_sec", 0.0)) if farm else 0.0
            mode_obj = getattr(farm, "farm_mode", None)
            mode_name = getattr(mode_obj, "value", getattr(self.config, "auto_farm_mode", "COOP_CHAPTER_6"))
            eh = int(elapsed // 3600)
            em = int((elapsed % 3600) // 60)
            es = int(elapsed % 60)
            elapsed_str = f"{eh}ч {em:02d}м" if eh else f"{em}м {es:02d}с"

            st = getattr(self, "latest_game_state", None)
            cur_dps = float(getattr(st, "damage_rate", 0.0) or 0.0) if st else 0.0

            db_stats = {}
            if hasattr(self, "db") and hasattr(self.db, "get_observation_statistics"):
                try:
                    db_stats = self.db.get_observation_statistics() or {}
                except Exception:
                    db_stats = {}

            total_matches = int(db_stats.get("matches_recorded", 0) or 0)
            total_merges = int(db_stats.get("merges", 0) or 0)
            total_summons = int(db_stats.get("summons", 0) or 0)
            avg_dps = float(db_stats.get("avg_damage_rate", 0.0) or 0.0)

            def _fmt_dps(v: float) -> str:
                if v >= 1_000_000:
                    return f"{v / 1_000_000:.1f}M/s"
                if v >= 1_000:
                    return f"{v / 1_000:.1f}K/s"
                return f"{int(v)}/s"

            return (
                "[ОТЧЁТ ФАРМА]\n"
                f"Режим фарма: {mode_name}\n"
                f"Сессия: начато {started}, завершено {completed} ({elapsed_str})\n"
                f"Текущий DPS: {_fmt_dps(cur_dps)}\n"
                f"Всего в базе: матчей {total_matches}, слияний {total_merges}, призывов {total_summons}\n"
                f"Средний DPS (база): {_fmt_dps(avg_dps)}"
            )

        return None

    @pyqtSlot(str, object)
    def _handle_telegram_action(self, cmd: str, arg: object) -> None:
        """Executes Telegram remote commands safely on the Qt GUI thread."""
        if isinstance(arg, dict) and "event" in arg:
            try:
                arg["result"] = self._execute_telegram_sync(cmd, arg.get("arg"))
            except Exception as exc:
                arg["error"] = exc
            finally:
                arg["event"].set()
            return
        self._execute_telegram_sync(cmd, arg)

    def _shadow_evaluators(self) -> List[Any]:
        """Returns unique active MoveEvaluator instances owned by ShadowAI."""
        sa = getattr(getattr(self, "recorder", None), "shadow_ai", None)
        if sa is None:
            return []
        out: List[Any] = []
        seen: set[int] = set()
        for ev in (
            getattr(sa, "move_evaluator", None),
            getattr(getattr(sa, "recommendation_engine", None), "evaluator", None),
        ):
            if ev is not None and id(ev) not in seen:
                seen.add(id(ev))
                out.append(ev)
        return out

    def _restore_window_geometry(self) -> None:
        """Restores the normal (un-maximized) size and position from config.

        `showMaximized()` is NOT called here: this runs inside `__init__` before
        any widget exists, so it popped an empty window.  The maximized state is
        applied from the first `showEvent` instead (`_pending_maximize`).
        """
        w = max(1000, self.config.window_width)
        h = max(650, self.config.window_height)
        self.resize(w, h)
        if self.config.window_x >= 0 and self.config.window_y >= 0:
            saved = self.config.window_x, self.config.window_y
            visible = any(
                screen.availableGeometry().adjusted(-100, -100, 100, 100).contains(*saved)
                for screen in QGuiApplication.screens()
            )
            if visible:
                self.move(*saved)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        grip = getattr(self, "size_grip", None)
        if grip is not None:
            grip.move(self.width() - 16, self.height() - 16)
            grip.raise_()
        self._sync_background_layout()
        if not hasattr(self, "pill_connected"):
            return
        w = event.size().width()
        compact = w < 1180
        if compact == self._header_compact:
            return
        self._header_compact = compact
        if compact:
            self.pill_connected.setText("CONN")
            self.pill_capture.setText("CAPT")
            self.pill_calibrated.setText("CAL")
            self.pill_observing.setText("OBS")
            self.pill_learning.setText("LRN")
            self.pill_shadow.setText("SHD")
            self.btn_select_window.setText("SELECT")
            self.btn_ui_dashboard.setText("DASH")
            self.btn_ui_gameview.setText("GAME")
            if hasattr(self, "btn_mini_hud"):
                self.btn_mini_hud.setText("HUD")
        else:
            self.pill_connected.setText("CONNECTED")
            self.pill_capture.setText("CAPTURING")
            self.pill_calibrated.setText("CALIBRATED")
            self.pill_observing.setText("OBSERVING")
            self.pill_learning.setText("LEARNING")
            self.pill_shadow.setText("SHADOW")
            self.btn_select_window.setText("SELECT WINDOW")
            self.btn_ui_dashboard.setText("DASHBOARD")
            self.btn_ui_gameview.setText("GAME VIEW")
            if hasattr(self, "btn_mini_hud"):
                self.btn_mini_hud.setText("MINI HUD")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_win32_window_icon()
        if self._pending_maximize:
            # Applied once, after the UI is built: restoring the maximized flag
            # in __init__ flashed an empty frameless window.
            self._pending_maximize = False
            self.showMaximized()
            return
        # The layout is only final once the window is on screen, so the video
        # mask has to be recomputed now (and once more after the event loop has
        # processed the pending resizes).
        self._sync_background_layout()
        QTimer.singleShot(0, self._sync_background_layout)
        if getattr(self, "_dwm_rounded", False):
            return
        self._dwm_rounded = True
        # Windows 11: round the frameless window like the glass panels.
        try:
            import ctypes

            value = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                int(self.winId()), 33, ctypes.byref(value), ctypes.sizeof(value)
            )
        except Exception:
            pass

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def eventFilter(self, obj, event) -> bool:
        """Drag the frameless window by the top bar / status strip."""
        if obj is getattr(self, "preview_widget", None) and event.type() == QEvent.Type.Resize:
            # The video mask is cut to the preview, so it has to follow the
            # splitter and the UI mode changes.
            self._sync_background_layout()
        if obj is getattr(self, "top_bar", None) or obj is getattr(self, "pill_bar", None):
            if (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                if not self.isMaximized():
                    self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                    handle = self.windowHandle()
                    if handle is not None and hasattr(handle, "startSystemMove"):
                        handle.startSystemMove()
                    return True
            elif event.type() == QEvent.Type.MouseMove and (event.buttons() & Qt.MouseButton.LeftButton):
                if getattr(self, "_drag_pos", None) is not None and not self.isMaximized():
                    self.move(event.globalPosition().toPoint() - self._drag_pos)
                    return True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_pos = None
            elif event.type() == QEvent.Type.MouseButtonDblClick and obj is getattr(self, "top_bar", None):
                self._toggle_maximize()
                return True
        return super().eventFilter(obj, event)

    def nativeEvent(self, event_type, message):
        if IS_WINDOWS and event_type == b"windows_generic_MSG" and not self.isMaximized():
            try:
                import ctypes
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == _WM_NCHITTEST:
                    screen_x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    screen_y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value

                    pt = wintypes.POINT(screen_x, screen_y)
                    ctypes.windll.user32.ScreenToClient(int(self.winId()), ctypes.byref(pt))
                    dpr = self.devicePixelRatio()
                    lx = pt.x / dpr
                    ly = pt.y / dpr

                    # Protect interactive buttons, inputs, combos from being grabbed as resize borders
                    child = self.childAt(QPoint(int(lx), int(ly)))
                    if isinstance(child, (QAbstractButton, QComboBox, QLineEdit)):
                        return True, _HTCLIENT

                    w = self.width()
                    h = self.height()
                    bw = _RESIZE_BORDER_WIDTH

                    left = lx < bw
                    right = lx >= w - bw
                    top = ly < bw
                    bottom = ly >= h - bw

                    if top and left:
                        return True, _HTTOPLEFT
                    if top and right:
                        return True, _HTTOPRIGHT
                    if bottom and left:
                        return True, _HTBOTTOMLEFT
                    if bottom and right:
                        return True, _HTBOTTOMRIGHT
                    if left:
                        return True, _HTLEFT
                    if right:
                        return True, _HTRIGHT
                    if top:
                        return True, _HTTOP
                    if bottom:
                        return True, _HTBOTTOM
            except Exception:
                pass
        ret, _ = super().nativeEvent(event_type, message)
        return ret, 0

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.isMaximized():
            pos = event.position()
            lx, ly = pos.x(), pos.y()
            w, h = self.width(), self.height()
            bw = _RESIZE_BORDER_WIDTH

            child = self.childAt(QPoint(int(lx), int(ly)))
            if not isinstance(child, (QAbstractButton, QComboBox, QLineEdit)):
                edge = None
                if lx < bw and ly < bw:
                    edge = Qt.Edge.TopEdge | Qt.Edge.LeftEdge
                elif lx >= w - bw and ly < bw:
                    edge = Qt.Edge.TopEdge | Qt.Edge.RightEdge
                elif lx < bw and ly >= h - bw:
                    edge = Qt.Edge.BottomEdge | Qt.Edge.LeftEdge
                elif lx >= w - bw and ly >= h - bw:
                    edge = Qt.Edge.BottomEdge | Qt.Edge.RightEdge
                elif lx < bw:
                    edge = Qt.Edge.LeftEdge
                elif lx >= w - bw:
                    edge = Qt.Edge.RightEdge
                elif ly < bw:
                    edge = Qt.Edge.TopEdge
                elif ly >= h - bw:
                    edge = Qt.Edge.BottomEdge

                if edge is not None:
                    handle = self.windowHandle()
                    if handle is not None and hasattr(handle, "startSystemResize"):
                        handle.startSystemResize(edge)
                        event.accept()
                        return

            top_h = self.top_bar.height() if hasattr(self, "top_bar") and self.top_bar else 44
            if ly <= top_h + 10:
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                handle = self.windowHandle()
                if handle is not None and hasattr(handle, "startSystemMove"):
                    handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.MouseButton.LeftButton) and getattr(self, "_drag_pos", None) is not None:
            if not self.isMaximized():
                self.move(event.globalPosition().toPoint() - self._drag_pos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Saves window geometry and stops recorder safely on application exit."""
        self._closing = True
        bot = getattr(self, "telegram_bot", None)
        if bot is not None:
            try:
                bot.stop()
            except Exception:
                pass
        # 0. Stop all timers so no background GUI pollers fire during shutdown
        for timer_name in ("preview_timer", "stats_timer", "farm_timer", "hotkey_poller_timer"):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                try:
                    timer.stop()
                except Exception:
                    pass

        if hasattr(self, "in_game_overlay"):
            try:
                self.in_game_overlay.close()
            except Exception:
                pass
        if hasattr(self, "mini_hud"):
            try:
                self.mini_hud.close()
            except Exception:
                pass

        # 1. Stop auto-farm and auto-controller
        self._on_panic_stop_farm()
        try:
            if hasattr(self, "auto_controller"):
                self.auto_controller.emergency_stop()
                if hasattr(self.auto_controller, "shutdown"):
                    self.auto_controller.shutdown()
        except Exception as e:
            logger.exception(f"Error stopping auto_controller on close: {e}")

        shell = getattr(self, "hybrid_shell", None)
        if shell is not None:
            try:
                shell.shutdown()
            except Exception:
                pass

        if self.video_bg is not None:
            try:
                self.video_bg.stop()
            except Exception:
                pass

        # 2. A real flush can take ~25 s (worker joins + DB drain).  Doing it
        # in closeEvent froze the window while the user waited with no sign of
        # life, so a live match is drained on a worker thread instead.
        if not self._drain_done and self._needs_recorder_drain():
            event.ignore()
            self._begin_shutdown()
            return

        self._finalize_close(event)

    def _needs_recorder_drain(self) -> bool:
        try:
            state = getattr(self.recorder, "recording_state", None)
            value = getattr(state, "value", state)
            return value not in ("NOT RECORDING", "COMPLETED")
        except Exception:
            return False

    def _begin_shutdown(self) -> None:
        """Hides the UI, shows a small splash and drains the recorder off-thread."""
        if self._shutdown_thread is not None and self._shutdown_thread.is_alive():
            return
        self.setEnabled(False)
        self.hide()
        splash = self._shutdown_splash
        if splash is None:
            splash = QLabel("Сохранение матча…\nне закрывайте приложение")
            splash.setWindowFlags(
                Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint
            )
            splash.setAlignment(Qt.AlignmentFlag.AlignCenter)
            splash.setStyleSheet(
                "background-color: #0C1621; color: #C9D6E4;"
                "border: 1px solid #2E5A78; padding: 24px; font-size: 13px;"
            )
            splash.adjustSize()
            self._shutdown_splash = splash
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            center = screen.availableGeometry().center()
            splash.move(center - splash.rect().center())
        splash.show()
        thread = threading.Thread(target=self._shutdown_worker, name="Shutdown", daemon=True)
        self._shutdown_thread = thread
        thread.start()

    def _shutdown_worker(self) -> None:
        """Worker half of close: no Qt widget is touched from here."""
        # A STOP started from the button may still be draining.  Calling
        # stop_recording() twice in parallel would split the finalization, so
        # wait for that one first (bounded: it is already bounded itself).
        stop_thread = self._stop_thread
        if stop_thread is not None and stop_thread.is_alive():
            stop_thread.join(timeout=30.0)
        try:
            self.recorder.stop_recording()
        except Exception as e:
            logger.exception(f"Error stopping recorder on close: {e}")
        try:
            self.recorder.shutdown_board_source()
        except Exception as e:
            logger.exception(f"Error stopping memory board source on close: {e}")
        try:
            self.shutdown_finished.emit()
        except RuntimeError:
            pass

    @pyqtSlot()
    def _on_shutdown_finished(self) -> None:
        self._shutdown_thread = None
        # The drain already ran (successfully or not): retrying it in
        # _finalize_close would block the close for another 20 s.
        self._drain_done = True
        splash = self._shutdown_splash
        self._shutdown_splash = None
        if splash is not None:
            splash.close()
            splash.deleteLater()
        self.close()

    def _finalize_close(self, event: QCloseEvent) -> None:
        # A STOP clicked just before closing may still be finalizing in
        # MatchStop.  If shutdown worker already ran (_drain_done), do not
        # wait again on the GUI thread.
        stop_thread = self._stop_thread
        stop_thread_alive = stop_thread is not None and stop_thread.is_alive()
        if not self._drain_done and stop_thread_alive:
            stop_thread.join(timeout=30.0)
            stop_thread_alive = stop_thread.is_alive()
            if stop_thread_alive:
                logger.warning("STOP worker still running after 30 s; closing anyway")

        # 2. Stop recording before saving config to guarantee data flush
        if not self._drain_done and not stop_thread_alive:
            try:
                if hasattr(self, "recorder"):
                    self.recorder.stop_recording()
            except Exception as e:
                logger.exception(f"Error stopping recorder on close: {e}")

        # 2b. Stop the optional memory reader thread (read-only, daemon)
        if not self._drain_done:
            try:
                if hasattr(self, "recorder") and hasattr(self.recorder, "shutdown_board_source"):
                    self.recorder.shutdown_board_source()
            except Exception as e:
                logger.exception(f"Error stopping memory board source on close: {e}")

        # 2c. Flush the settings window (it persists pending appearance edits)
        try:
            if getattr(self, "_settings_dialog", None) is not None:
                self._settings_dialog.close()
                self._settings_dialog = None
        except Exception as e:
            logger.exception(f"Error closing settings window: {e}")

        # 3. Save config with safe geometry and ensure merge_mode is MANUAL
        try:
            # width()/height()/x()/y() report the MAXIMIZED geometry, so saving
            # them and then restoring + maximizing gave the user a window that
            # could never come back at the size they actually left it at.
            geometry = self.geometry()
            if self.isMaximized():
                normal = self.normalGeometry()
                if normal.isValid() and normal.width() > 0 and normal.height() > 0:
                    geometry = normal
            self.config.window_width = geometry.width()
            self.config.window_height = geometry.height()
            self.config.window_x = geometry.x()
            self.config.window_y = geometry.y()
            self.config.window_maximized = self.isMaximized()
            self.config.merge_mode = MergeMode.MANUAL
            if getattr(self.config, "save_on_close", True):
                self.config.save()
        except Exception as e:
            logger.exception(f"Error saving config on close: {e}")

        # 2d. Join preflight thread if active
        preflight = getattr(self, "_preflight_thread", None)
        if preflight is not None and preflight.is_alive():
            try:
                preflight.join(timeout=2.0)
            except Exception:
                pass

        # 4. Explicitly close capture resources (skip if threads are still alive)
        try:
            threads_alive = False
            if hasattr(self, "recorder"):
                for t in (
                    getattr(self.recorder, "_capture_thread", None),
                    getattr(self.recorder, "_vision_thread", None),
                    getattr(self.recorder, "_ai_thread", None),
                    getattr(self.recorder, "_db_thread", None),
                    getattr(self, "_stop_thread", None),
                    getattr(self, "_preflight_thread", None),
                ):
                    if t is not None and t.is_alive():
                        threads_alive = True
                        break
            if not threads_alive:
                if hasattr(self, "recorder") and hasattr(self.recorder, "capture"):
                    self.recorder.capture.close()
            else:
                logger.warning("Capture engine close skipped as worker threads are still alive")
        except Exception as e:
            logger.exception(f"Error closing capture engine on close: {e}")

        # 5. Release the optional video background decoder
        try:
            if getattr(self, "video_bg", None) is not None:
                self.video_bg.stop()
        except Exception as e:
            logger.exception(f"Error stopping video background on close: {e}")

        super().closeEvent(event)

    def _init_window_icon(self) -> None:
        """Sets the application window icon on the main window."""
        candidates = (
            Path(self.config.base_dir) / "assets" / "ui" / "app_icon.ico",
            Path(__file__).resolve().parent.parent / "assets" / "ui" / "app_icon.ico",
            Path(self.config.base_dir) / "assets" / "ui" / "app_icon.png",
            Path(__file__).resolve().parent.parent / "assets" / "ui" / "app_icon.png",
            Path(self.config.base_dir) / "assets" / "ui" / "logo_mark.svg",
            Path(__file__).resolve().parent.parent / "assets" / "ui" / "logo_mark.svg",
        )
        for cand in candidates:
            if cand.is_file():
                icon = QIcon(str(cand))
                if not icon.isNull():
                    self.setWindowIcon(icon)
                    break

    def _apply_win32_window_icon(self) -> None:
        """Forces the native Win32 window handle and taskbar to display app_icon.ico."""
        if not IS_WINDOWS:
            return
        try:
            import ctypes
            from pathlib import Path

            candidates = (
                Path(self.config.base_dir) / "assets" / "ui" / "app_icon.ico",
                Path(__file__).resolve().parent.parent / "assets" / "ui" / "app_icon.ico",
            )
            ico_file = None
            for cand in candidates:
                if cand.is_file():
                    ico_file = str(cand)
                    break
            if not ico_file:
                return

            hwnd = int(self.winId())

            # Add WS_EX_APPWINDOW so the frameless window is registered
            # as a primary application window on the taskbar with its icon
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if not (ex & WS_EX_APPWINDOW):
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_APPWINDOW)
                ctypes.windll.user32.SetWindowPos(
                    hwnd, 0, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
                )

            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1

            SM_CXICON = 11
            SM_CYICON = 12
            SM_CXSMICON = 49
            SM_CYSMICON = 50
            cx_sm = ctypes.windll.user32.GetSystemMetrics(SM_CXSMICON) or 16
            cy_sm = ctypes.windll.user32.GetSystemMetrics(SM_CYSMICON) or 16
            cx_bg = ctypes.windll.user32.GetSystemMetrics(SM_CXICON) or 32
            cy_bg = ctypes.windll.user32.GetSystemMetrics(SM_CYICON) or 32

            h_big = ctypes.windll.user32.LoadImageW(0, ico_file, IMAGE_ICON, cx_bg, cy_bg, LR_LOADFROMFILE)
            h_small = ctypes.windll.user32.LoadImageW(0, ico_file, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)

            SetClassLongPtr = getattr(ctypes.windll.user32, "SetClassLongPtrW", ctypes.windll.user32.SetClassLongA)
            if h_big:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
                SetClassLongPtr(hwnd, -14, h_big)  # GCLP_HICON
            if h_small:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
                SetClassLongPtr(hwnd, -34, h_small)  # GCLP_HICONSM
        except Exception:
            pass

    # ----------------------------------------------------
    # UI CONSTRUCTION
    # ----------------------------------------------------
    def _is_hybrid_ui_active(self) -> bool:
        """Returns True when the modern RUSHCODE WebEngine shell & bridge are active."""
        shell = getattr(self, "hybrid_shell", None)
        return shell is not None and hasattr(shell, "bridge")

    def _show_hybrid_notice(
        self,
        *,
        code: str,
        level: str,
        title_ru: str,
        title_en: str,
        message_ru: str,
        message_en: str,
        detail: str = "",
        actions: Optional[list[dict]] = None,
        feed_title: str = "",
        include_config: bool = False,
    ) -> bool:
        """Dispatches a styled modal notice to the RUSHCODE UI when Hybrid UI is active."""
        if not self._is_hybrid_ui_active():
            return False
        bridge = self.hybrid_shell.bridge
        bridge.emit_notice(
            {
                "code": code,
                "level": level,
                "titleRu": title_ru,
                "titleEn": title_en,
                "messageRu": message_ru,
                "messageEn": message_en,
                "detail": detail,
                "actions": actions
                or [{"id": "dismiss", "labelRu": "Закрыть", "labelEn": "Close", "variant": "primary"}],
                "feedTitle": feed_title or title_ru,
            }
        )
        bridge.emit_snapshot(include_config=include_config)
        return True

    def _should_use_hybrid_ui(self) -> bool:
        """Returns True when the PyQt6 WebEngine hybrid DeadCode UI should load."""
        if not bool(getattr(self.config, "use_hybrid_ui", True)):
            return False
        force_hybrid = os.environ.get("RR_FORCE_HYBRID_UI", "").strip() == "1"
        if not force_hybrid and (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
        ):
            return False
        dist_index = resource_root() / "ui" / "web_dist" / "index.html"
        if not dist_index.is_file():
            return False
        try:
            import PyQt6.QtWebEngineWidgets  # noqa: F401
        except Exception as exc:
            logger.warning("PyQt6-WebEngine unavailable; falling back to legacy UI: %s", exc)
            return False
        return True

    def _sync_hybrid_outer_margins(self) -> None:
        container = getattr(self, "_hybrid_container_layout", None)
        if container is None:
            return
        if self.isMaximized():
            container.setContentsMargins(0, 0, 0, 0)
        else:
            container.setContentsMargins(3, 3, 3, 3)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_hybrid_outer_margins()
            shell = getattr(self, "hybrid_shell", None)
            if shell is not None and hasattr(shell, "bridge"):
                shell.bridge.notify_window_state()

    def _init_ui(self) -> None:
        self.setStyleSheet(DARK_STYLESHEET)
        self.hybrid_shell = None
        self._hybrid_container_layout = None
        self._ui_stack = QStackedWidget()
        self._ui_stack.setStyleSheet("background-color: #050808;")
        main_widget = QWidget()
        main_widget.setObjectName("central_widget")
        self.root_layout = QVBoxLayout(main_widget)
        self.root_layout.setContentsMargins(6, 6, 6, 6)
        self.root_layout.setSpacing(6)
        self._ui_stack.addWidget(main_widget)
        self.setCentralWidget(self._ui_stack)

        # Static artwork behind every panel (see ui/backdrop.py): the animated
        # background is clipped to the preview, so the rest of the window must
        # not depend on it to look right.
        self.backdrop_widget = StaticBackdrop(
            main_widget,
            self._resolve_background_poster_path(),
            dim=self._backdrop_dim(),
        )
        self.backdrop_widget.setGeometry(main_widget.rect())
        self.backdrop_widget.lower()
        self.backdrop_widget.show()

        # 1. TOP HEADER BAR
        self._build_top_header()

        # 2. MAIN 3-ZONE SPLITTER (Sidebar | Game Preview | Collapsible Panels)
        self.main_splitter = _SeamlessSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setHandleWidth(0)
        self.main_splitter.setChildrenCollapsible(False)

        # ZONE A: Left Sidebar (280-340px)
        self._build_left_sidebar()

        # ZONE B: Center Game Area
        self._build_center_game_area()

        # ZONE C: Right Collapsible Panels (Shadow AI, Match, Debug)
        self._build_right_panels()

        self.root_layout.addWidget(self.main_splitter, 1)

        # Optional user-supplied video background, kept behind every panel.
        self._init_video_background(main_widget)
        self.main_splitter.splitterMoved.connect(self._on_splitter_moved)
        self.preview_widget.installEventFilter(self)
        if getattr(self, "backdrop_widget", None) is not None and self.backdrop_widget.has_image:
            # The poster is the wallpaper behind the panels; with it in place the
            # preview stays transparent and only draws live game frames (and the
            # "waiting for game" hint).
            self.preview_widget.set_external_background(True)
        self._apply_ui_icons()

        if self._should_use_hybrid_ui():
            try:
                from ui.hybrid_shell import HybridWebShell, register_hybrid_scheme

                register_hybrid_scheme()
                dist_dir = resource_root() / "ui" / "web_dist"
                container = QWidget()
                container.setStyleSheet("background-color: #050808;")
                container_layout = QVBoxLayout(container)
                container_layout.setSpacing(0)
                self._hybrid_container_layout = container_layout
                self._sync_hybrid_outer_margins()

                self.hybrid_shell = HybridWebShell(self, dist_root=dist_dir)
                container_layout.addWidget(self.hybrid_shell)
                self._ui_stack.addWidget(container)
                self._ui_stack.setCurrentWidget(container)
                if self.video_bg is not None:
                    self.video_bg.stop()
                logger.info("Hybrid DeadCode WebEngine UI activated.")
            except Exception as exc:
                logger.exception("Failed to initialize Hybrid WebEngine UI, keeping legacy UI: %s", exc)
                self.hybrid_shell = None
                self._ui_stack.setCurrentWidget(main_widget)
                for pending in getattr(self, "_pending_hybrid_notices", []):
                    QMessageBox.warning(
                        self,
                        str(pending.get("titleEn") or "Warning"),
                        f"{pending.get('messageEn', '')}\n\n{pending.get('detail', '')}".strip(),
                    )
                self._pending_hybrid_notices.clear()

    def _apply_ui_icons(self) -> None:
        """Adds the generated line icons to the dashboard buttons.

        Missing files are ignored, so the UI still works with a plain checkout.
        """
        mapping = {
            "btn_start": "play",
            "btn_pause": "pause",
            "btn_stop": "stop",
            "btn_gv_pause": "pause",
            "btn_gv_stop": "stop",
            "btn_single_merge": "merge",
            "btn_single_summon": "summon",
            "btn_auto_merge": "loop",
            "btn_calibration": "target",
            "btn_select_window": "scan",
            "btn_dataset": "map",
            "btn_save_raw": "record",
            "btn_open_replay_ctrl": "forward",
            "btn_scan_assets": "network",
            "btn_settings": "settings",
            "btn_debug_settings": "settings",
        }
        applied = 0
        for attribute, icon_name in mapping.items():
            button = getattr(self, attribute, None)
            if button is not None and apply_icon(button, icon_name, 13):
                applied += 1
        if applied:
            logger.debug("Applied %d generated UI icons", applied)
        self._apply_button_glow()

    def _apply_accent_styles(self) -> None:
        """Paints the three action buttons with the current palette.

        They used to carry hardcoded inline colours, which stayed blue after a
        theme change.  Semantic states (summon green, auto-merge red) are kept
        on purpose; only chrome follows the accent.
        """
        if not hasattr(self, "btn_single_merge"):
            return
        panel = QColor(Theme.PANEL_SECONDARY)
        hover = panel.lighter(155).name()
        accent = QColor(Theme.ACCENT).lighter(125).name()
        border = QColor(Theme.BORDER).lighter(120).name()
        self.btn_single_merge.setStyleSheet(
            "QPushButton { background: %s; color: %s; font-weight: 700; font-size: 11px; "
            "border: 1px solid %s; border-radius: 4px; padding: 5px 2px; } "
            "QPushButton:hover { background: %s; color: #FFFFFF; }"
            % (panel.name(), accent, border, hover)
        )
        if hasattr(self, "btn_auto_merge"):
            self.btn_auto_merge.setStyleSheet(
                self._auto_merge_stylesheet(bool(self.btn_auto_merge.isChecked()))
            )

    @staticmethod
    def _auto_merge_stylesheet(active: bool) -> str:
        if active:
            return (
                "QPushButton { background: #B83226; color: #FFFFFF; font-weight: 800; "
                "border: 1px solid #FF5E4D; border-radius: 4px; padding: 5px; } "
                "QPushButton:hover { background: #D93B2B; }"
            )
        panel = QColor(Theme.PANEL_SECONDARY)
        return (
            "QPushButton { background: %s; color: %s; font-weight: 700; font-size: 11px; "
            "border: 1px solid %s; border-radius: 4px; padding: 5px 2px; } "
            "QPushButton:hover { background: %s; color: #FFFFFF; }"
            % (
                panel.name(),
                Theme.DARK_GRAY,
                QColor(Theme.BORDER).lighter(120).name(),
                panel.lighter(155).name(),
            )
        )

    def _apply_button_glow(self) -> None:
        """Adds a soft neon halo to every dashboard button."""
        accents = {
            "btn_start": "#43A96F",
            "btn_pause": "#D3A832",
            "btn_stop": "#C9566B",
            "btn_auto_merge": "#D3A832",
        }
        attributes = [
            "btn_start", "btn_pause", "btn_stop",
            "btn_calibration", "btn_dataset", "btn_save_raw",
            "btn_open_replay_ctrl", "btn_scan_assets",
            "btn_single_merge", "btn_single_summon", "btn_auto_merge",
            "btn_select_window", "btn_gv_pause", "btn_gv_stop",
            "btn_ui_dashboard", "btn_ui_compact", "btn_ui_gameview", "btn_mini_hud",
            "btn_dbg_off", "btn_dbg_compact", "btn_dbg_full",
            "btn_settings", "btn_debug_settings",
        ]
        for attribute in attributes:
            button = getattr(self, attribute, None)
            if button is None:
                continue
            color = QColor(accents.get(attribute, Theme.ACCENT))
            color.setAlpha(110)
            effect = QGraphicsDropShadowEffect(button)
            effect.setBlurRadius(12.0)
            effect.setOffset(0.0, 0.0)
            effect.setColor(color)
            button.setGraphicsEffect(effect)

    # ----------------------------------------------------
    # OPTIONAL VIDEO BACKGROUND
    # ----------------------------------------------------
    def _resolve_background_video_path(self) -> Optional[Path]:
        """Returns the configured video file, or None when it is not present."""
        env_path = os.environ.get("RR_BACKGROUND_VIDEO", "").strip()
        raw = env_path or str(getattr(self.config, "background_video_path", "") or "").strip()
        if not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            candidates = []
            base = getattr(self.config, "base_dir", None)
            if base:
                candidates.append(Path(base) / path)
            candidates.append(Path(__file__).resolve().parent.parent / path)
            candidates.append(Path(raw))
            for cand in candidates:
                if cand.is_file():
                    path = cand
                    break
            else:
                path = candidates[0]
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.is_file():
            logger.info("Video background file not found: %s", path)
            return None
        return path

    def _resolve_background_poster_path(self) -> Optional[str]:
        """Returns the still artwork used by the idle canvas and the poster."""
        candidates = [
            Path(self.config.base_dir) / "assets" / "ui" / "background_poster.jpg",
            Path(__file__).resolve().parent.parent / "assets" / "ui" / "background_poster.jpg",
        ]
        for poster in candidates:
            if poster.is_file():
                return str(poster)
        return None

    def _backdrop_dim(self, video_enabled: Optional[bool] = None) -> float:
        """Dim shared by the poster and the video that is composited into it."""
        enabled = (
            bool(getattr(self.config, "background_video", True))
            if video_enabled is None
            else bool(video_enabled)
        )
        if enabled:
            return float(getattr(self.config, "background_video_dim", 0.55))
        return POSTER_ONLY_DIM

    def _on_splitter_moved(self, *_args) -> None:
        self._sync_background_layout()

    def _sync_background_layout(self) -> None:
        """Aligns the poster and video background with the window layout."""
        central = self.centralWidget()
        if central is None:
            return

        backdrop = getattr(self, "backdrop_widget", None)
        video = getattr(self, "video_bg", None)

        if backdrop is not None:
            backdrop.setGeometry(central.rect())
            backdrop.lower()

        if video is not None:
            video.setGeometry(central.rect())
            video.lower()
            if backdrop is not None:
                backdrop.lower()

        # Keep UI elements above the background widgets
        top_bar = getattr(self, "top_bar", None)
        if top_bar is not None:
            top_bar.raise_()
        pill_bar = getattr(self, "pill_bar", None)
        if pill_bar is not None:
            pill_bar.raise_()
        main_splitter = getattr(self, "main_splitter", None)
        if main_splitter is not None:
            main_splitter.raise_()

        grip = getattr(self, "size_grip", None)
        if grip is not None:
            grip.raise_()

        if video is None or not video.isVisible():
            if backdrop is not None:
                backdrop.show()
            return

        # When video background is active, hide the static poster and render
        # video seamlessly across the entire window without clipping to the preview.
        if backdrop is not None:
            backdrop.hide()
        video.set_visible_rect(None)

    def _init_video_background(self, parent: QWidget) -> None:
        """Creates the background widget when a usable video file exists."""
        if self.video_bg is not None:
            return
        if not bool(getattr(self.config, "background_video", True)):
            return
        path = self._resolve_background_video_path()
        if path is None:
            return
        try:
            poster = self._resolve_background_poster_path()
            self.video_bg = VideoBackground(
                path,
                parent=parent,
                dim=float(getattr(self.config, "background_video_dim", 0.55)),
                poster_path=Path(poster) if poster else None,
            )

        except Exception:
            logger.exception("Could not create the video background widget")
            self.video_bg = None
            return
        self.video_bg.setGeometry(parent.rect())
        self.video_bg.show()
        self._sync_background_layout()
        logger.info("Video background enabled: %s", path)

    def _reload_video_background(self) -> None:
        """Rebuilds the background decoder (used after picking a new file)."""
        if self.video_bg is not None:
            try:
                self.video_bg.stop()
            except Exception:
                pass
            try:
                self.video_bg.setParent(None)
                self.video_bg.deleteLater()
            except Exception:
                pass
            self.video_bg = None
        if bool(getattr(self.config, "background_video", True)) and self.centralWidget() is not None:
            self._init_video_background(self.centralWidget())
            self._sync_background_layout()

    def _toggle_video_background(self, enabled: bool) -> None:
        """Turns the video background on/off and persists the preference."""
        self.config.background_video = bool(enabled)
        if enabled:
            if self.video_bg is None and self.centralWidget() is not None:
                self._init_video_background(self.centralWidget())
            if self.video_bg is not None:
                self.video_bg.show()
                is_recording = hasattr(self, "recorder") and getattr(self.recorder, "is_running", False)
                self.video_bg.set_active(not is_recording)
                self._sync_background_layout()
        else:
            if self.video_bg is not None:
                self.video_bg.set_active(False)
                self.video_bg.hide()
            self._sync_background_layout()
        backdrop = getattr(self, "backdrop_widget", None)
        if backdrop is not None:
            backdrop.set_dim(self._backdrop_dim(enabled))
            # The poster stays the wallpaper either way; only its dim changes,
            # because it has to match the video across the masked boundary.
            if hasattr(self, "preview_widget") and backdrop.has_image:
                self.preview_widget.set_external_background(True)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                logger.exception("Could not persist the video background preference")

    # ----------------------------------------------------
    # TOP HEADER
    # ----------------------------------------------------
    def _build_top_header(self) -> None:
        self.top_bar = QFrame()
        self.top_bar.setProperty("class", "glass-bar")
        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(2, 2, 2, 2)
        top_layout.setSpacing(5)

        # App Title & Subtitle (with the generated diamond mark)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        from app.config import resource_root
        logo_candidates = (
            Path(self.config.base_dir) / "assets" / "ui" / "logo_mark.svg",
            resource_root() / "assets" / "ui" / "logo_mark.svg",
        )
        logo_path = next((p for p in logo_candidates if p.is_file()), None)
        if logo_path is not None:
            logo_pix = QPixmap(str(logo_path))
            if not logo_pix.isNull():
                logo_label = QLabel()
                logo_label.setPixmap(
                    logo_pix.scaled(
                        24,
                        24,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                logo_label.setFixedSize(24, 24)
                logo_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                brand_row.addWidget(logo_label)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        lbl_title = QLabel("RUSH ROYALE AI")
        lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lbl_title.setStyleSheet("font-size: 12px; font-weight: 800; color: #DCE9F4; letter-spacing: 0.3px;")
        self.lbl_sub = QLabel("PASSIVE / OBSERVE")
        self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lbl_sub.setStyleSheet("font-size: 9px; font-weight: 700; color: #7E93A8; letter-spacing: 0.3px;")
        brand_box.addWidget(lbl_title)
        brand_box.addWidget(self.lbl_sub)
        brand_row.addLayout(brand_box)
        top_layout.addLayout(brand_row)

        top_layout.addSpacing(4)

        # Pipeline Status Pills
        self.pill_connected = QLabel("CONNECTED")
        self.pill_connected.setProperty("class", "state-pill-inactive")

        self.pill_capture = QLabel("CAPTURING")
        self.pill_capture.setProperty("class", "state-pill-inactive")

        self.pill_calibrated = QLabel("CALIBRATED")
        self.pill_calibrated.setProperty("class", "state-pill-inactive")

        self.pill_observing = QLabel("OBSERVING")
        self.pill_observing.setProperty("class", "state-pill-inactive")

        self.pill_learning = QLabel("LEARNING")
        self.pill_learning.setProperty("class", "state-pill-inactive")

        self.pill_shadow = QLabel("SHADOW")
        self.pill_shadow.setProperty("class", "state-pill-inactive")

        # Status strip lives on its own slim glass row so the header stays clean.
        self.pill_bar = QFrame()
        self.pill_bar.setObjectName("pill_bar")
        self.pill_bar.setVisible(False)
        pill_layout = QHBoxLayout(self.pill_bar)
        pill_layout.setContentsMargins(8, 2, 8, 2)
        pill_layout.setSpacing(6)
        for pill in (
            self.pill_connected,
            self.pill_capture,
            self.pill_calibrated,
            self.pill_observing,
            self.pill_learning,
            self.pill_shadow,
        ):
            pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            pill_layout.addWidget(pill)
        pill_layout.addStretch()

        top_layout.addStretch()

        # Target Window Chip
        self.lbl_target_chip = QLabel("REAL • OBSERVE")
        self.lbl_target_chip.setVisible(False)
        # Keep the header status as a small mode badge; duration and event
        # counters live in MATCH/DEBUG where they remain readable.
        self.lbl_target_chip.setMaximumWidth(140)
        self.lbl_target_chip.setMinimumWidth(92)
        self.lbl_target_chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_target_chip.setProperty("class", "target-chip")
        top_layout.addWidget(self.lbl_target_chip)

        self.btn_select_window = QPushButton("SELECT WINDOW")
        self.btn_select_window.setObjectName("btn_select_window")
        self.btn_select_window.clicked.connect(self._open_window_picker)
        top_layout.addWidget(self.btn_select_window)

        top_layout.addSpacing(8)

        # Interface Mode Switcher
        self.btn_ui_dashboard = QPushButton("DASHBOARD")
        self.btn_ui_dashboard.setToolTip("Полный дашборд: сайдбар + превью + панели")
        self.btn_ui_dashboard.setCheckable(True)
        self.btn_ui_dashboard.clicked.connect(lambda: self._apply_ui_mode(UIMode.FULL_DASHBOARD))
        top_layout.addWidget(self.btn_ui_dashboard)

        self.btn_ui_compact = QPushButton("COMPACT")
        self.btn_ui_compact.setToolTip("Компактный режим")
        self.btn_ui_compact.setCheckable(True)
        self.btn_ui_compact.clicked.connect(lambda: self._apply_ui_mode(UIMode.COMPACT))
        top_layout.addWidget(self.btn_ui_compact)

        self.btn_ui_gameview = QPushButton("GAME VIEW")
        self.btn_ui_gameview.setToolTip("Только игровое окно")
        self.btn_ui_gameview.setCheckable(True)
        self.btn_ui_gameview.clicked.connect(lambda: self._apply_ui_mode(UIMode.GAME_VIEW))
        top_layout.addWidget(self.btn_ui_gameview)

        self.btn_mini_hud = QPushButton("MINI HUD")
        self.btn_mini_hud.setToolTip("Компактная плавающая HUD-панель поверх экрана")
        self.btn_mini_hud.setCheckable(True)
        self.btn_mini_hud.toggled.connect(self._toggle_mini_hud)
        top_layout.addWidget(self.btn_mini_hud)

        # Custom window controls (the native title bar is disabled).
        top_layout.addSpacing(6)
        self.btn_win_min = WindowControlButton("min")
        self.btn_win_min.setToolTip("Свернуть")
        self.btn_win_min.clicked.connect(self.showMinimized)
        self.btn_win_max = WindowControlButton("max")
        self.btn_win_max.setToolTip("Развернуть / восстановить")
        self.btn_win_max.clicked.connect(self._toggle_maximize)
        self.btn_win_close = WindowControlButton("close")
        self.btn_win_close.setToolTip("Закрыть")
        self.btn_win_close.clicked.connect(self.close)
        for button in (self.btn_win_min, self.btn_win_max, self.btn_win_close):
            top_layout.addWidget(button)

        self.top_bar.installEventFilter(self)
        self.pill_bar.installEventFilter(self)

        self.root_layout.addWidget(self.top_bar)
        self.root_layout.addWidget(self.pill_bar)

    # ----------------------------------------------------
    # LEFT SIDEBAR
    # ----------------------------------------------------
    def _build_left_sidebar(self) -> None:
        self.left_sidebar = QWidget()
        # The controls need ~270 px; anything narrower clipped them, so the
        # splitter is no longer allowed to starve the column.
        self.left_sidebar.setMinimumWidth(290)
        self.left_sidebar.setMaximumWidth(300)

        sidebar_scroll = QScrollArea(self.left_sidebar)
        sidebar_scroll.setWidgetResizable(True)
        sidebar_content = QWidget()
        side_layout = QVBoxLayout(sidebar_content)
        side_layout.setContentsMargins(4, 4, 4, 4)
        side_layout.setSpacing(4)

        # SECTION 1: MODE
        # The selector was removed from the sidebar: the mode comes from the
        # config and is shown in the header ("PASSIVE / SHADOW").  The buttons
        # stay as hidden state holders for the existing mode logic.
        self.mode_group = QButtonGroup(self)
        self.btn_mode_observe = QPushButton("OBSERVE")
        self.btn_mode_shadow = QPushButton("SHADOW")
        self.btn_mode_analysis = QPushButton("ANALYSIS")
        self.btn_mode_coach = QPushButton("COACH")
        for btn, m in [
            (self.btn_mode_observe, AssistantMode.OBSERVE),
            (self.btn_mode_shadow, AssistantMode.SHADOW),
            (self.btn_mode_analysis, AssistantMode.ANALYSIS),
            (self.btn_mode_coach, AssistantMode.COACH),
        ]:
            self.mode_group.addButton(btn)
            btn.clicked.connect(lambda checked, mode=m: self._on_mode_selected(mode))

        # SECTION 2: GAME STATUS (Compact Grid)
        grp_status = self._create_section_frame("GAME STATUS")
        status_grid = QGridLayout(grp_status)
        status_grid.setContentsMargins(6, 6, 6, 6)
        status_grid.setSpacing(4)

        self.lbl_wave = self._add_metric_tile(status_grid, 0, 0, "WAVE", "UNKNOWN")
        self.lbl_mana = self._add_metric_tile(status_grid, 0, 1, "MANA", "UNKNOWN")
        self.lbl_board = self._add_metric_tile(status_grid, 1, 0, "BOARD", "0 / 15")
        self.lbl_danger = self._add_metric_tile(status_grid, 1, 1, "DANGER", "0%")
        self.lbl_hero = self._add_metric_tile(status_grid, 2, 0, "HERO", "UNKNOWN")
        self.lbl_conf = self._add_metric_tile(status_grid, 2, 1, "CONFIDENCE", "UNKNOWN")
        # Endless/PVE runs have no wave counter - the clock is the only number
        # the client exposes, so it gets its own tile instead of masquerading
        # as a wave.
        self.lbl_timer = self._add_metric_tile(status_grid, 3, 0, "TIMER", "UNKNOWN")
        self.lbl_dps = self._add_metric_tile(status_grid, 3, 1, "DPS", "UNKNOWN")
        self.lbl_opp_mana = self._add_metric_tile(status_grid, 4, 0, "OPP MANA", "—")
        self.lbl_opp_hero = self._add_metric_tile(status_grid, 4, 1, "OPP HERO", "—")

        side_layout.addWidget(grp_status)

        # SECTION 3: OBSERVATION STATS
        grp_obs = self._create_section_frame("OBSERVATION")
        obs_layout = QVBoxLayout(grp_obs)
        obs_layout.setContentsMargins(6, 6, 6, 6)
        obs_layout.setSpacing(3)

        self.lbl_obs_mode = self._add_info_row(obs_layout, "Mode:", "OBSERVE")
        self.lbl_obs_state = self._add_info_row(obs_layout, "Game State:", "IDLE")
        self.lbl_obs_area = self._add_info_row(obs_layout, "Area:", "1920x1080")
        self.lbl_obs_grid = self._add_info_row(obs_layout, "Grid:", "3x5")
        self.lbl_obs_frames = self._add_info_row(obs_layout, "Frames:", "0")
        self.lbl_obs_snapshots = self._add_info_row(obs_layout, "Snapshots:", "0")
        self.lbl_obs_merges = self._add_info_row(obs_layout, "Merges:", "0")
        self.lbl_obs_upgrades = self._add_info_row(obs_layout, "Upgrades:", "0")
        self.lbl_obs_dps = self._add_info_row(obs_layout, "Урон/с (доска):", "—")
        self.lbl_obs_enemy_hp = self._add_info_row(obs_layout, "HP врагов:", "—")
        self.lbl_obs_last_event = self._add_info_row(obs_layout, "Last Event:", "None")

        # These static technical rows remain in the Debug tab.  The live
        # sidebar keeps only the values useful during a match.
        for value_label in (self.lbl_obs_area, self.lbl_obs_grid, self.lbl_obs_frames, self.lbl_obs_snapshots):
            value_label._row_widget.setVisible(False)

        side_layout.addWidget(grp_obs)

        # SECTION 4: CONTROLS
        grp_ctrl = self._create_section_frame("CONTROLS")
        ctrl_layout = QVBoxLayout(grp_ctrl)
        ctrl_layout.setContentsMargins(6, 6, 6, 6)
        ctrl_layout.setSpacing(4)

        # Row 1: START, PAUSE, STOP
        r1 = QHBoxLayout()
        r1.setSpacing(4)
        self.btn_start = QPushButton("START")
        self.btn_start.setObjectName("btn_start")
        self.btn_start.clicked.connect(self._start_recording)
        r1.addWidget(self.btn_start)

        self.btn_pause = QPushButton("PAUSE")
        self.btn_pause.setObjectName("btn_pause")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._pause_recording)
        r1.addWidget(self.btn_pause)

        self.btn_stop = QPushButton("STOP")
        self.btn_stop.setObjectName("btn_stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_recording)
        r1.addWidget(self.btn_stop)
        ctrl_layout.addLayout(r1)

        # Row 2: CALIBRATION & DATASET
        self.row_dataset_calib = QWidget()
        r2 = QHBoxLayout(self.row_dataset_calib)
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(4)
        self.btn_calibration = QPushButton("CALIBRATION")
        self.btn_calibration.setObjectName("btn_calibration")
        self.btn_calibration.clicked.connect(self._open_calibration)
        r2.addWidget(self.btn_calibration)

        self.btn_dataset = QPushButton("DATASET")
        self.btn_dataset.setObjectName("btn_dataset")
        self.btn_dataset.setToolTip("Снимок текущего кадра и клеток в датасет")
        self.btn_dataset.clicked.connect(self._capture_dataset_snapshot)
        r2.addWidget(self.btn_dataset)
        ctrl_layout.addWidget(self.row_dataset_calib)

        # Row 3: RAW FRAME, REPLAY, SCAN ASSETS.
        # Hidden by default: these are rare, and their actions live in
        # Settings -> Кнопки -> Инструменты.
        self.row_tools = QWidget()
        r3 = QHBoxLayout(self.row_tools)
        r3.setContentsMargins(0, 0, 0, 0)
        r3.setSpacing(4)
        self.btn_save_raw = QPushButton("FRAME")
        self.btn_save_raw.setObjectName("btn_raw")
        self.btn_save_raw.setToolTip("Сохранить сырой кадр в debug/raw_capture.png")
        self.btn_save_raw.clicked.connect(self._save_raw_frame)
        r3.addWidget(self.btn_save_raw)

        self.btn_open_replay_ctrl = QPushButton("REPLAY")
        self.btn_open_replay_ctrl.setObjectName("btn_replay")
        self.btn_open_replay_ctrl.clicked.connect(self._open_replay)
        r3.addWidget(self.btn_open_replay_ctrl)

        self.btn_scan_assets = QPushButton("SCAN")
        self.btn_scan_assets.setObjectName("btn_scan")
        self.btn_scan_assets.setToolTip("Сканировать ассеты установленной игры")
        self.btn_scan_assets.clicked.connect(self._open_asset_scanner)
        r3.addWidget(self.btn_scan_assets)
        ctrl_layout.addWidget(self.row_tools)

        # Row 4: DEBUG HUD LEVEL (OFF, COMPACT, FULL)
        self.row_hud = QWidget()
        r4 = QHBoxLayout(self.row_hud)
        r4.setContentsMargins(0, 0, 0, 0)
        r4.setSpacing(4)
        lbl_hud = QLabel("DEBUG:")
        lbl_hud.setStyleSheet("font-size: 10px; font-weight: 700; color: #8F98A6;")
        r4.addWidget(lbl_hud)

        self.dbg_group = QButtonGroup(self)
        self.btn_dbg_off = QPushButton("OFF")
        self.btn_dbg_off.setObjectName("btn_dbg_off")
        self.btn_dbg_off.setCheckable(True)
        self.btn_dbg_off.setChecked(True)
        self.btn_dbg_off.setToolTip("Чистый кадр игры без разметки")
        self.btn_dbg_compact = QPushButton("COMPACT")
        self.btn_dbg_compact.setObjectName("btn_dbg_compact")
        self.btn_dbg_compact.setCheckable(True)
        self.btn_dbg_compact.setToolTip("Только границы клеток и краткая уверенность")
        self.btn_dbg_full = QPushButton("FULL")
        self.btn_dbg_full.setObjectName("btn_dbg_full")
        self.btn_dbg_full.setCheckable(True)
        self.btn_dbg_full.setToolTip("Полная диагностика клеток; может закрывать часть поля")

        for b in (self.btn_dbg_off, self.btn_dbg_compact, self.btn_dbg_full):
            self.dbg_group.addButton(b)
            r4.addWidget(b)

        self.btn_dbg_off.clicked.connect(lambda: self._set_debug_level(DebugLevel.OFF))
        self.btn_dbg_compact.clicked.connect(lambda: self._set_debug_level(DebugLevel.COMPACT))
        self.btn_dbg_full.clicked.connect(lambda: self._set_debug_level(DebugLevel.FULL))
        ctrl_layout.addWidget(self.row_hud)

        # Backward-compatibility alias for automated tests
        self.chk_debug_overlay = QCheckBox("DEBUG OVERLAY")
        self.chk_debug_overlay.setVisible(False)
        self.chk_debug_overlay.toggled.connect(self._toggle_debug_overlay)
        ctrl_layout.addWidget(self.chk_debug_overlay)

        # Row 5: MERGE CONTROL MODE SELECTOR
        self.row_merge_mode = QWidget()
        rm_layout = QVBoxLayout(self.row_merge_mode)
        rm_layout.setContentsMargins(0, 0, 0, 0)
        rm_layout.setSpacing(3)
        lbl_merge = QLabel("УПРАВЛЕНИЕ СЛИЯНИЕМ:")
        lbl_merge.setStyleSheet("font-size: 10px; font-weight: 700; color: #8F98A6; margin-top: 4px;")
        rm_layout.addWidget(lbl_merge)

        self.combo_merge_mode = QComboBox()
        self.combo_merge_mode.setObjectName("combo_merge_mode")
        # Without this the combo demands the width of its longest entry
        # ("Ручной (только подсказки)") and blows the 300 px sidebar open.
        self.combo_merge_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo_merge_mode.setMinimumContentsLength(12)
        self.combo_merge_mode.addItem("Ручной (только подсказки)", MergeMode.MANUAL)

        self.combo_merge_mode.addItem("По кнопке [F8 / Space]", MergeMode.SEMI_AUTO)
        self.combo_merge_mode.addItem("Авто-пилот [F9]", MergeMode.AUTO)
        self.combo_merge_mode.currentIndexChanged.connect(self._on_merge_mode_combo_changed)
        rm_layout.addWidget(self.combo_merge_mode)

        # Deck Archetype Strategy Preset Selector
        self.row_deck_preset = QWidget()
        rd_layout = QHBoxLayout(self.row_deck_preset)
        rd_layout.setContentsMargins(0, 4, 0, 0)
        rd_layout.setSpacing(4)
        lbl_deck_arch = QLabel("КОЛОДА:")
        lbl_deck_arch.setStyleSheet("font-size: 9px; font-weight: 700; color: #8F98A6;")
        rd_layout.addWidget(lbl_deck_arch)

        self.combo_deck_archetype = QComboBox()
        self.combo_deck_archetype.setObjectName("combo_deck_archetype")
        self.combo_deck_archetype.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_deck_archetype.addItem("Авто-определение", "AUTO")
        self.combo_deck_archetype.addItem("Культист (Кресты)", "CULTIST")
        self.combo_deck_archetype.addItem("Танцовщица (Сетка)", "BLADE_DANCER")
        self.combo_deck_archetype.addItem("Инквизитор (1/4/7/9)", "INQUISITOR")
        self.combo_deck_archetype.addItem("Монах (Линии)", "MONK")
        self.combo_deck_archetype.addItem("ДХ (Сумма 40)", "DEMON_HUNTER")
        self.combo_deck_archetype.addItem("Универсал", "GENERAL")

        cur_arch = getattr(self.config, "deck_archetype", "AUTO") or "AUTO"
        arch_idx = self.combo_deck_archetype.findData(cur_arch)
        if arch_idx >= 0:
            self.combo_deck_archetype.setCurrentIndex(arch_idx)
        self.combo_deck_archetype.currentIndexChanged.connect(self._on_deck_archetype_changed)
        rd_layout.addWidget(self.combo_deck_archetype)
        rm_layout.addWidget(self.row_deck_preset)

        ctrl_layout.addWidget(self.row_merge_mode)

        # Row 6: ACTION BUTTONS (Single Merge + Auto Toggle)
        self.row_merge = QWidget()
        r_merge_btns = QHBoxLayout(self.row_merge)
        r_merge_btns.setContentsMargins(0, 0, 0, 0)
        r_merge_btns.setSpacing(4)

        self.btn_single_merge = QPushButton("СЛИТЬ [F8]")
        self.btn_single_merge.setObjectName("btn_single_merge")
        self.btn_single_merge.setToolTip(
            "Одно слияние прямо сейчас (F8 / Пробел). Доступно в режиме "
            "«По кнопке [F8 / Space]»; в ручном режиме ассистент только подсказывает."
        )
        self.btn_single_merge.setStyleSheet(
            "QPushButton { background: #22354A; color: #76B4FF; font-weight: 700; font-size: 11px; border: 1px solid #355375; border-radius: 4px; padding: 5px 2px; } "
            "QPushButton:hover { background: #2B4562; color: #FFFFFF; }"
        )
        self.btn_single_merge.clicked.connect(self._execute_single_merge_now)
        r_merge_btns.addWidget(self.btn_single_merge)

        self.btn_auto_merge = QPushButton("АВТО: ВЫКЛ [F9]")
        self.btn_auto_merge.setObjectName("btn_auto_merge")
        self.btn_auto_merge.setCheckable(True)
        self.btn_auto_merge.setChecked(False)
        self.btn_auto_merge.setToolTip(
            "Автоматическое объединение пешек мышкой по рекомендациям Shadow AI.\n"
            "Горячая клавиша: F9 (Вкл/Выкл).\n"
            "Аварийная остановка: ESC или F10."
        )
        self.btn_auto_merge.setStyleSheet(
            "QPushButton { background: #1E232E; color: #9EABB8; font-weight: 700; font-size: 11px; border: 1px solid #333C4D; border-radius: 4px; padding: 5px 2px; } "
            "QPushButton:hover { background: #2A3241; color: #FFFFFF; }"
        )
        self.btn_auto_merge.clicked.connect(self._toggle_auto_merge)
        r_merge_btns.addWidget(self.btn_auto_merge)
        ctrl_layout.addWidget(self.row_merge)

        # Row 7: SUMMON CONTROLS (single summon above, auto-summon below).
        # Side by side they needed 365 px inside a 300 px sidebar, which clipped
        # both controls; stacking them keeps the labels readable.
        self.row_summon = QWidget()
        r_summon_btns = QVBoxLayout(self.row_summon)
        r_summon_btns.setContentsMargins(0, 0, 0, 0)
        r_summon_btns.setSpacing(3)

        self.btn_single_summon = QPushButton("ПРИЗВАТЬ [F7]")
        self.btn_single_summon.setObjectName("btn_single_summon")
        self.btn_single_summon.setToolTip("Призвать случайную пешку за ману прямо сейчас (F7)")
        self.btn_single_summon.setStyleSheet(
            "QPushButton { background: #223526; color: #8BE68B; font-weight: 700; font-size: 11px; border: 1px solid #35533A; border-radius: 4px; padding: 5px 2px; } "
            "QPushButton:hover { background: #2D4733; color: #FFFFFF; }"
        )
        self.btn_single_summon.clicked.connect(self._execute_single_summon_now)
        r_summon_btns.addWidget(self.btn_single_summon)

        self.chk_auto_summon = ToggleSwitch("Авто-призыв")
        self.chk_auto_summon.setObjectName("chk_auto_summon")
        self.chk_auto_summon.setChecked(getattr(self.config, "auto_summon_enabled", True))
        self.chk_auto_summon.setToolTip("Автоматически призывать пешки в режиме Авто-пилот при наличии достаточной маны")
        self.chk_auto_summon.toggled.connect(self._on_auto_summon_toggled)
        r_summon_btns.addWidget(self.chk_auto_summon, 0, Qt.AlignmentFlag.AlignLeft)
        ctrl_layout.addWidget(self.row_summon)

        # Row 8: ABILITY CONTROLS.  Both are AUTO-mode only; the toggles let the
        # user keep merging/summoning while holding an ability for a boss.
        self.row_abilities = QWidget()
        r_ability_btns = QVBoxLayout(self.row_abilities)
        r_ability_btns.setContentsMargins(0, 0, 0, 0)
        r_ability_btns.setSpacing(3)

        self.chk_auto_hero_ability = ToggleSwitch("Авто-способность героя")
        self.chk_auto_hero_ability.setObjectName("chk_auto_hero_ability")
        self.chk_auto_hero_ability.setChecked(
            getattr(self.config, "auto_hero_ability_enabled", True)
        )
        self.chk_auto_hero_ability.setToolTip(
            "Автоматически нажимать способность героя (круглая кнопка справа внизу), "
            "когда заряд доходит до 100%"
        )
        self.chk_auto_hero_ability.toggled.connect(self._on_auto_hero_ability_toggled)
        r_ability_btns.addWidget(self.chk_auto_hero_ability, 0, Qt.AlignmentFlag.AlignLeft)

        self.chk_auto_battle_spell = ToggleSwitch("Авто-заклинание")
        self.chk_auto_battle_spell.setObjectName("chk_auto_battle_spell")
        self.chk_auto_battle_spell.setChecked(
            getattr(self.config, "auto_battle_spell_enabled", True)
        )
        self.chk_auto_battle_spell.setToolTip(
            "Автоматически нажимать боевое заклинание (шестиугольник слева от "
            "способности героя), когда оно готово"
        )
        self.chk_auto_battle_spell.toggled.connect(self._on_auto_battle_spell_toggled)
        r_ability_btns.addWidget(self.chk_auto_battle_spell, 0, Qt.AlignmentFlag.AlignLeft)
        ctrl_layout.addWidget(self.row_abilities)

        # Row 9: CONTINUOUS AUTO-FARM
        self.row_autofarm = QWidget()
        r_autofarm_btns = QVBoxLayout(self.row_autofarm)
        r_autofarm_btns.setContentsMargins(0, 0, 0, 0)
        r_autofarm_btns.setSpacing(3)

        self.chk_auto_farm = ToggleSwitch("Авто-вход в бой (фарм)")
        self.chk_auto_farm.setObjectName("chk_auto_farm")
        self.chk_auto_farm.setChecked(False)
        self.chk_auto_farm.setToolTip(
            "Автоматический цикл боёв: в лобби нажимает «В бой», проводит матч и выходит из экрана наград"
        )
        self.chk_auto_farm.toggled.connect(self._on_auto_farm_toggled)
        r_autofarm_btns.addWidget(self.chk_auto_farm, 0, Qt.AlignmentFlag.AlignLeft)

        self.combo_farm_mode = QComboBox()
        self.combo_farm_mode.setObjectName("combo_farm_mode")
        self.combo_farm_mode.addItem("Кооп: Глава 6", FarmMode.COOP_CHAPTER_6.value)
        self.combo_farm_mode.addItem("Кооп: Бесконечный", FarmMode.COOP_ENDLESS.value)
        self.combo_farm_mode.addItem("PvP: Обычный бой", FarmMode.PVP.value)
        current_farm_mode = getattr(self.config, "auto_farm_mode", FarmMode.COOP_CHAPTER_6.value)
        farm_idx = self.combo_farm_mode.findData(current_farm_mode)
        if farm_idx >= 0:
            self.combo_farm_mode.setCurrentIndex(farm_idx)
        if hasattr(self, "auto_farm"):
            self.auto_farm.set_mode(self.combo_farm_mode.currentData())
        self.combo_farm_mode.currentIndexChanged.connect(self._on_farm_mode_changed)
        r_autofarm_btns.addWidget(self.combo_farm_mode)

        row_limit = QHBoxLayout()
        row_limit.setContentsMargins(0, 0, 0, 0)
        lbl_limit = QLabel("Лимит боёв:")
        lbl_limit.setStyleSheet("color: #9EABB8; font-size: 11px;")
        self.spin_farm_max_matches = QSpinBox()
        self.spin_farm_max_matches.setObjectName("spin_farm_max_matches")
        self.spin_farm_max_matches.setRange(0, 999)
        self.spin_farm_max_matches.setSpecialValueText("∞ (без лимита)")
        self.spin_farm_max_matches.setValue(int(getattr(self.config, "auto_farm_max_matches", 0) or 0))
        self.spin_farm_max_matches.valueChanged.connect(self._on_farm_max_matches_changed)
        row_limit.addWidget(lbl_limit)
        row_limit.addWidget(self.spin_farm_max_matches)
        r_autofarm_btns.addLayout(row_limit)

        self.lbl_farm_status = QLabel("Фарм: выключен")
        self.lbl_farm_status.setStyleSheet("color: #888888; font-size: 10px; margin-left: 4px;")
        r_autofarm_btns.addWidget(self.lbl_farm_status, 0, Qt.AlignmentFlag.AlignLeft)
        ctrl_layout.addWidget(self.row_autofarm)

        side_layout.addWidget(grp_ctrl)
        side_layout.addStretch()

        # Settings entry point.  Secondary buttons were moved here to keep the
        # match controls visible without scrolling.
        self.btn_settings = QPushButton("НАСТРОЙКИ")
        self.btn_settings.setObjectName("btn_settings")
        self.btn_settings.setToolTip("Оформление, набор кнопок, захват и источник доски (Ctrl+,)")
        self.btn_settings.clicked.connect(lambda: self._open_settings(TAB_APPEARANCE))
        side_layout.addWidget(self.btn_settings)

        # Bottom Security Lock Badge
        self.lbl_locked = QLabel("[LOCKED] Passive observation")
        self.lbl_locked.setVisible(False)

        sidebar_scroll.setWidget(sidebar_content)
        sidebar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer_layout = QVBoxLayout(self.left_sidebar)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(sidebar_scroll)

        # Everything below can be hidden from Settings -> Кнопки.
        self._toggle_widgets = {
            "merge_mode": self.row_merge_mode,
            "calibration": self.btn_calibration,
            "dataset": self.btn_dataset,
            "frame": self.btn_save_raw,
            "replay": self.btn_open_replay_ctrl,
            "scan": self.btn_scan_assets,
            "hud": self.row_hud,
            "merge": self.row_merge,
            "summon": self.row_summon,
            "abilities": self.row_abilities,
            "autofarm": self.row_autofarm,
        }
        # Rows collapse only when all of their members are hidden.
        self._toggle_rows = {
            "dataset_row": (self.row_dataset_calib, ("calibration", "dataset")),
            "tools_row": (self.row_tools, ("frame", "replay", "scan")),
        }

        self.main_splitter.addWidget(self.left_sidebar)

    # ----------------------------------------------------
    # CENTER: GAME PREVIEW AREA (70-80% Width)
    # ----------------------------------------------------
    def _build_center_game_area(self) -> None:
        self.center_container = QWidget()
        center_layout = QVBoxLayout(self.center_container)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(0)

        # Game Preview Widget with aspect ratio preservation
        self.preview_widget = GamePreviewWidget(self.center_container)
        self.preview_widget.set_external_recommendation_source(True)
        self.preview_widget.set_calibration(self.config.calibration)
        self.preview_widget.set_tactical_overlay_enabled(True)
        # One artwork for both the idle canvas and the video poster, so the two
        # states never disagree.
        self.preview_widget.set_backdrop(self._resolve_background_poster_path())
        center_layout.addWidget(self.preview_widget, 1)


        # Minimal Floating Controls Bar for GAME VIEW mode
        self.floating_game_view_bar = QFrame(self.center_container)
        self.floating_game_view_bar.setProperty("class", "glass-bar")
        f_layout = QHBoxLayout(self.floating_game_view_bar)
        f_layout.setContentsMargins(6, 2, 6, 2)
        f_layout.setSpacing(6)

        self.btn_gv_observe = QPushButton("OBSERVE")
        self.btn_gv_observe.setCheckable(True)
        self.btn_gv_observe.clicked.connect(lambda: self._on_mode_selected(AssistantMode.OBSERVE))
        f_layout.addWidget(self.btn_gv_observe)

        self.btn_gv_shadow = QPushButton("SHADOW")
        self.btn_gv_shadow.setCheckable(True)
        self.btn_gv_shadow.clicked.connect(lambda: self._on_mode_selected(AssistantMode.SHADOW))
        f_layout.addWidget(self.btn_gv_shadow)

        self.btn_gv_pause = QPushButton("PAUSE")
        self.btn_gv_pause.setObjectName("btn_pause")
        self.btn_gv_pause.setEnabled(False)
        self.btn_gv_pause.clicked.connect(self._pause_recording)
        f_layout.addWidget(self.btn_gv_pause)

        self.btn_gv_stop = QPushButton("STOP")
        self.btn_gv_stop.setObjectName("btn_stop")
        self.btn_gv_stop.setEnabled(False)
        self.btn_gv_stop.clicked.connect(self._stop_recording)
        f_layout.addWidget(self.btn_gv_stop)

        f_layout.addSpacing(10)

        btn_restore = QPushButton("RESTORE DASHBOARD")
        btn_restore.clicked.connect(lambda: self._apply_ui_mode(UIMode.FULL_DASHBOARD))
        f_layout.addWidget(btn_restore)

        center_layout.addWidget(self.floating_game_view_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        self.floating_game_view_bar.setVisible(False)

        self.main_splitter.addWidget(self.center_container)

    # ----------------------------------------------------
    # RIGHT COLLAPSIBLE PANELS (Shadow AI, Match, Debug)
    # ----------------------------------------------------
    def _build_right_panels(self) -> None:
        self.right_panel = QWidget()
        # The diagnostic table contains real text (unit names and confidence),
        # so keep enough width for it to be readable at the default window size.
        self.right_panel.setMinimumWidth(210)
        self.right_panel.setMaximumWidth(245)
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        self.right_tabs = QTabWidget(self.right_panel)
        self.right_tabs.tabBar().setUsesScrollButtons(False)

        # TAB 1: SHADOW AI
        tab_shadow = QWidget()
        t1_layout = QVBoxLayout(tab_shadow)
        t1_layout.setContentsMargins(6, 6, 6, 6)
        t1_layout.setSpacing(6)

        # Best Move Card
        self.card_best_move = QFrame()
        self.card_best_move.setProperty("class", "card-highlight")
        c1 = QVBoxLayout(self.card_best_move)
        c1.setSpacing(3)
        lbl_bm_t = QLabel("AI BEST MOVE RECOMMENDATION")
        lbl_bm_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #D7D0DB;")
        c1.addWidget(lbl_bm_t)

        self.lbl_rec_action = QLabel("BEST MOVE:\n  Analyzing board...")
        self.lbl_rec_action.setStyleSheet("font-size: 13px; font-weight: 700; color: #D7D0DB;")
        c1.addWidget(self.lbl_rec_action)

        self.lbl_rec_conf = QLabel("Confidence: Bounded (INSUFFICIENT_DATA)")
        self.lbl_rec_conf.setStyleSheet("font-size: 11px; font-weight: 700; color: #8390AA;")
        c1.addWidget(self.lbl_rec_conf)

        self.lbl_rec_why = QLabel("Why:\n  + Gathering real gameplay dataset")
        self.lbl_rec_why.setStyleSheet("font-size: 11px; color: #C8C8C8;")
        c1.addWidget(self.lbl_rec_why)

        self.lbl_rec_alts = QLabel("Alternatives:\n  - None evaluated yet")
        self.lbl_rec_alts.setStyleSheet("font-size: 11px; color: #A0A0A0;")
        c1.addWidget(self.lbl_rec_alts)

        t1_layout.addWidget(self.card_best_move)

        # Player Concordance Card
        card_conc = QFrame()
        card_conc.setProperty("class", "card")
        c2 = QVBoxLayout(card_conc)
        c2.setSpacing(3)
        lbl_cc_t = QLabel("PLAYER MOVE EVALUATION")
        lbl_cc_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #D4D8DE;")
        c2.addWidget(lbl_cc_t)

        self.lbl_player_move = QLabel("Player: Waiting for move...")
        self.lbl_player_move.setStyleSheet("font-size: 11px; color: #D7D0DB;")
        c2.addWidget(self.lbl_player_move)

        self.lbl_ai_match = QLabel("AI Match: N/A")
        self.lbl_ai_match.setStyleSheet("font-size: 11px; font-weight: 700; color: #A0A0A0;")
        c2.addWidget(self.lbl_ai_match)

        self.lbl_power_diff = QLabel("Heuristic score difference: 0.0")
        self.lbl_power_diff.setStyleSheet("font-size: 11px; color: #A0A0A0;")
        c2.addWidget(self.lbl_power_diff)

        t1_layout.addWidget(card_conc)
        t1_layout.addStretch()
        self.right_tabs.addTab(tab_shadow, "AI")

        # TAB 2: MATCH
        tab_match = QWidget()
        t2_layout = QVBoxLayout(tab_match)
        t2_layout.setContentsMargins(6, 6, 6, 6)
        t2_layout.setSpacing(6)

        # 1. RECORDING PANEL (Card with Status and Metrics)
        grp_rec = self._create_section_frame("RECORDING")
        grec_layout = QVBoxLayout(grp_rec)
        grec_layout.setSpacing(3)

        rec_head = QHBoxLayout()
        lbl_rh_title = QLabel("RECORDING")
        lbl_rh_title.setStyleSheet("font-size: 10px; font-weight: 800; color: #D7D0DB;")
        rec_head.addWidget(lbl_rh_title)
        rec_head.addStretch()
        self.lbl_rec_status = QLabel("IDLE")
        self.lbl_rec_status.setStyleSheet("font-size: 10px; font-weight: 800; color: #8F98A6;")
        rec_head.addWidget(self.lbl_rec_status)
        grec_layout.addLayout(rec_head)

        self.lbl_rec_dur = self._add_info_row(grec_layout, "Duration:", "00:00")
        self.lbl_rec_states = self._add_info_row(grec_layout, "States:", "0")
        self.lbl_rec_actions = self._add_info_row(grec_layout, "Actions:", "0")
        self.lbl_rec_shots = self._add_info_row(grec_layout, "Screenshots:", "0")
        self.lbl_rec_replay = self._add_info_row(grec_layout, "Replay Buffer:", f"{self.config.rolling_buffer_seconds:.0f} sec")
        self.lbl_rec_dbq = self._add_info_row(grec_layout, "DB Queue:", "0")
        self.lbl_rec_errors = self._add_info_row(grec_layout, "Recording Errors:", "0")
        t2_layout.addWidget(grp_rec)

        grp_m = self._create_section_frame("MATCH OVERVIEW")
        gm_layout = QVBoxLayout(grp_m)
        gm_layout.setSpacing(3)
        self.lbl_m_duration = self._add_info_row(gm_layout, "Duration:", "00:00")
        self.lbl_m_actions = self._add_info_row(gm_layout, "Actions:", "0")
        self.lbl_m_merges = self._add_info_row(gm_layout, "Merges:", "0")
        self.lbl_m_upgrades = self._add_info_row(gm_layout, "Upgrades:", "0")
        self.lbl_m_abilities = self._add_info_row(gm_layout, "Abilities:", "0")
        self.lbl_m_agreement = self._add_info_row(gm_layout, "AI Agreement:", "0.0%")
        t2_layout.addWidget(grp_m)

        btn_open_replay = QPushButton("OPEN REPLAY")
        btn_open_replay.clicked.connect(self._open_replay)
        t2_layout.addWidget(btn_open_replay)

        self.btn_train_ai = QPushButton("ОБУЧИТЬ ИИ ПО МАТЧАМ")
        self.btn_train_ai.setToolTip("Обучить политику ИИ по записанным играм (ходы, мана, тайминг, заполнение поля)")
        self.btn_train_ai.clicked.connect(self._train_ai_from_replays)
        t2_layout.addWidget(self.btn_train_ai)

        self.lbl_imitation_status = QLabel("ИИ-модель: не обучена")
        self.lbl_imitation_status.setStyleSheet("font-size: 10px; color: #8F98A6;")
        t2_layout.addWidget(self.lbl_imitation_status)

        lbl_tl = QLabel("RECENT ACTIONS")
        lbl_tl.setStyleSheet("font-size: 10px; font-weight: 700; color: #8F98A6;")
        t2_layout.addWidget(lbl_tl)

        self.list_actions = QListWidget()
        t2_layout.addWidget(self.list_actions, 1)

        self.right_tabs.addTab(tab_match, "MATCH")

        # Tab 3: DEBUG (Including CAPTURE SOURCE Diagnostic Table)
        tab_debug = QWidget()
        t3_layout = QVBoxLayout(tab_debug)
        t3_layout.setContentsMargins(6, 6, 6, 6)
        t3_layout.setSpacing(6)

        # All interactive knobs live in Settings now; DEBUG stays diagnostic.
        self.btn_debug_settings = QPushButton("НАСТРОЙКИ")
        self.btn_debug_settings.setToolTip(
            "Оформление, набор кнопок, режим захвата и источник доски (Ctrl+,)"
        )
        self.btn_debug_settings.clicked.connect(lambda: self._open_settings(TAB_SOURCE))
        t3_layout.addWidget(self.btn_debug_settings)

        # Performance Metrics
        grp_perf = self._create_section_frame("PERFORMANCE FPS")
        gp_layout = QVBoxLayout(grp_perf)
        gp_layout.setSpacing(2)
        self.lbl_fps_capture = self._add_info_row(gp_layout, "Capture FPS:", "0.0")
        self.lbl_fps_preview = self._add_info_row(gp_layout, "Preview FPS:", "0.0")
        self.lbl_fps_vision = self._add_info_row(gp_layout, "Vision FPS:", "0.0")
        self.lbl_fps_ai = self._add_info_row(gp_layout, "AI FPS:", "0.0")
        self.lbl_fps_db = self._add_info_row(gp_layout, "DB Recorder:", "0.0 rec/s")
        self.lbl_perf_latency = self._add_info_row(gp_layout, "Latency:", "0.0 ms")
        self.lbl_perf_drops = self._add_info_row(gp_layout, "Frame Drops:", "0")
        self.lbl_perf_backlog = self._add_info_row(gp_layout, "DB Backlog:", "0 (OK)")
        t3_layout.addWidget(grp_perf)

        # CAPTURE SOURCE Section
        grp_cs = self._create_section_frame("CAPTURE SOURCE")
        gcs_layout = QVBoxLayout(grp_cs)
        gcs_layout.setSpacing(2)
        self.lbl_cs_mode = self._add_info_row(gcs_layout, "Mode:", "REAL GAME")
        self.lbl_cs_target = self._add_info_row(gcs_layout, "Target:", "Rush Royale")
        self.lbl_cs_process = self._add_info_row(gcs_layout, "Process:", "None")
        self.lbl_cs_thwnd = self._add_info_row(gcs_layout, "Target HWND:", "0")
        self.lbl_cs_tpid = self._add_info_row(gcs_layout, "Target PID:", "0")
        self.lbl_cs_ahwnd = self._add_info_row(gcs_layout, "Assistant HWND:", "0")
        self.lbl_cs_valid = self._add_info_row(gcs_layout, "Target Valid:", "YES")
        self.lbl_cs_backend = self._add_info_row(gcs_layout, "Backend:", "DXGI")

        self.lbl_cs_recursive = self._add_info_row(gcs_layout, "Recursive:", "NO")
        self.lbl_cs_desktop = self._add_info_row(gcs_layout, "Desktop Capture:", "NO")
        self.lbl_cs_dims = self._add_info_row(gcs_layout, "Frame Size:", "1920x1080")
        # Keep the high value source fields visible in the compact inspector;
        # raw handles are still available in the capture diagnostics API.
        for value_label in (
            self.lbl_cs_thwnd,
            self.lbl_cs_tpid,
            self.lbl_cs_ahwnd,
            self.lbl_cs_recursive,
            self.lbl_cs_desktop,
        ):
            row_widget = getattr(value_label, "_row_widget", None)
            if row_widget is not None:
                row_widget.setVisible(False)
        t3_layout.addWidget(grp_cs)

        # UNIT DETECTOR INSPECT Section
        grp_udi = self._create_section_frame("UNIT DETECTOR INSPECT")
        gudi_layout = QVBoxLayout(grp_udi)
        gudi_layout.setSpacing(4)

        # Board source status (direct Unity memory reader).
        self.lbl_board_source = self._add_info_row(gudi_layout, "Источник:", "Память (Direct Memory)")

        self.table_unit_inspect = QTableWidget(15, 8)
        self.table_unit_inspect.cellDoubleClicked.connect(self._label_board_cell)
        self.table_unit_inspect.setToolTip("Double-click a cell to label its unit")
        self.table_unit_inspect.setHorizontalHeaderLabels([
            "Cell", "Unit", "Rank", "Upgr", "Conf", "Asset", "Method", "Lib"
        ])
        self.table_unit_inspect.verticalHeader().setVisible(False)
        # Keep the primary diagnostic fields visible.  Asset/matching metadata
        # remains available in the row tooltip, while squeezing all eight
        # columns into the panel made the table unreadable.
        header = self.table_unit_inspect.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table_unit_inspect.setColumnWidth(0, 36)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table_unit_inspect.setColumnWidth(2, 40)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table_unit_inspect.setColumnWidth(3, 38)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table_unit_inspect.setColumnWidth(4, 46)
        for column in range(5, 8):
            self.table_unit_inspect.setColumnHidden(column, True)
        self.table_unit_inspect.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table_unit_inspect.verticalHeader().setDefaultSectionSize(24)
        self.table_unit_inspect.setMinimumHeight(300)
        self.table_unit_inspect.setMaximumHeight(380)
        gudi_layout.addWidget(self.table_unit_inspect)
        t3_layout.addWidget(grp_udi)

        t3_layout.addStretch()
        self.right_tabs.addTab(tab_debug, "DEBUG")

        right_layout.addWidget(self.right_tabs)
        self.main_splitter.addWidget(self.right_panel)

    # ----------------------------------------------------
    # HELPER WIDGET BUILDERS
    # ----------------------------------------------------
    def _create_section_frame(self, title: str) -> QFrame:
        frame = QFrame()
        frame.setProperty("class", "glass-panel")
        return frame

    def _add_metric_tile(self, grid: QGridLayout, r: int, c: int, title: str, default_val: str) -> QLabel:
        box = QFrame()
        box.setProperty("class", "glass-tile")
        metric_help = {
            "CONFIDENCE": "Надёжность распознавания текущих данных (0–100%), а не шанс победы.",
            "DANGER": "Оценка угрозы по числу, плотности и близости врагов на дорожке (0–100%).",
            "BOARD": "Занятые клетки поля из 15.",
            "WAVE": "Номер волны из памяти клиента (N / всего).",
            "MANA": "Текущее значение маны (память клиента, иначе OCR HUD).",
            "TIMER": "Таймер раунда из памяти клиента (бесконечный режим / PVE).",
            "DPS": "Текущий суммарный урон в секунду по доске (из памяти всплывающих цифр урона).",
            "HERO": "Распознанный герой.",
        }
        if title in metric_help:
            box.setToolTip(metric_help[title])
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(1)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 10px; font-weight: 700; color: #8291AE; letter-spacing: 0.4px;")
        layout.addWidget(lbl_t)

        lbl_v = QLabel(default_val)
        lbl_v.setProperty("class", "metric-value" if default_val != "UNKNOWN" else "metric-unknown")
        layout.addWidget(lbl_v)

        grid.addWidget(box, r, c)
        return lbl_v

    def _add_info_row(self, layout: QVBoxLayout, label: str, val: str) -> QLabel:
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(2, 1, 2, 1)
        lbl_n = QLabel(label)
        lbl_n.setStyleSheet("font-size: 11px; color: #9FA7B3;")
        row.addWidget(lbl_n)
        row.addStretch()
        lbl_v = QLabel(val)
        lbl_v.setStyleSheet("font-size: 11px; font-weight: 700; color: #E7EAEE;")
        row.addWidget(lbl_v)
        layout.addWidget(row_widget)
        # Callers keep receiving the value QLabel, while this back-reference
        # lets compact panels hide a whole label/value row cleanly.
        lbl_v._row_widget = row_widget
        return lbl_v

    # ----------------------------------------------------
    # INTERFACE MODES (FULL DASHBOARD, COMPACT, GAME VIEW)
    # ----------------------------------------------------
    def _apply_ui_mode(self, mode: UIMode) -> None:
        self.config.ui_mode = mode
        self.btn_ui_dashboard.setChecked(mode == UIMode.FULL_DASHBOARD)
        self.btn_ui_compact.setChecked(mode == UIMode.COMPACT)
        self.btn_ui_gameview.setChecked(mode == UIMode.GAME_VIEW)

        if mode == UIMode.GAME_VIEW:
            self.left_sidebar.setVisible(False)
            self.right_panel.setVisible(False)
            self.floating_game_view_bar.setVisible(True)
        elif mode == UIMode.COMPACT:
            self.left_sidebar.setVisible(True)
            self.right_panel.setVisible(False)
            self.floating_game_view_bar.setVisible(False)
            total = max(1, self.main_splitter.width())
            self.main_splitter.setSizes([int(total * 0.25), int(total * 0.75), 0])
        else:  # FULL_DASHBOARD
            self.left_sidebar.setVisible(True)
            self.right_panel.setVisible(True)
            self.floating_game_view_bar.setVisible(False)
            total = max(1, self.main_splitter.width())
            self.main_splitter.setSizes([int(total * 0.25), int(total * 0.55), int(total * 0.20)])
        self._sync_background_layout()

    def _on_mode_selected(self, mode: AssistantMode) -> None:
        self.config.current_mode = mode
        self._apply_mode(mode)
        self._update_real_game_pipeline_state()

    def _apply_mode(self, mode: AssistantMode) -> None:
        self.btn_mode_observe.setChecked(mode == AssistantMode.OBSERVE)
        self.btn_mode_shadow.setChecked(mode == AssistantMode.SHADOW)
        self.btn_mode_analysis.setChecked(mode == AssistantMode.ANALYSIS)
        self.btn_mode_coach.setChecked(mode == AssistantMode.COACH)
        self.btn_gv_observe.setChecked(mode == AssistantMode.OBSERVE)
        self.btn_gv_shadow.setChecked(mode == AssistantMode.SHADOW)
        self.lbl_sub.setText("PASSIVE / OBSERVE" if mode == AssistantMode.OBSERVE else "PASSIVE / SHADOW")
        if mode == AssistantMode.SHADOW:
            self.right_tabs.setCurrentIndex(0)
        elif mode == AssistantMode.COACH:
            self.right_tabs.setCurrentIndex(0)
        elif mode == AssistantMode.ANALYSIS:
            self.right_tabs.setCurrentIndex(1)
        elif mode == AssistantMode.OBSERVE:
            self.right_tabs.setCurrentIndex(1)

    # ----------------------------------------------------
    # RECORDING & CONTROLS
    # ----------------------------------------------------
    def _start_recording(self) -> None:
        try:
            # Pre-flight check 1: Verify target WinRR binding
            diag = self.recorder.capture.get_diagnostics()
            if self.config.capture_source == CaptureSource.REAL_GAME and diag.get("target_process") == "None":
                if getattr(self, "_suppress_recording_dialogs", False):
                    logger.warning("Remote start requested while game window is unbound; staying in lobby wait.")
                    self.last_event_text = "Ожидание окна игры WinRR.exe"
                    if hasattr(self, "lbl_obs_last_event"):
                        self.lbl_obs_last_event.setText("Ждёт: окно WinRR.exe")
                else:
                    accepted = ", ".join(getattr(self.config, "target_process_names", ["winrr"]))
                    if not self._show_hybrid_notice(
                        code="CAPTURE_UNBOUND",
                        level="warning",
                        title_ru="Захват не запущен",
                        title_en="Recording Start Failed",
                        message_ru="Окно игры не привязано. Запустите Rush Royale или выберите окно вручную.",
                        message_en="No game window is bound. Launch Rush Royale or select the game window first.",
                        detail=f"// accepted_processes: {accepted}",
                        actions=[
                            {
                                "id": "open_window_capture",
                                "labelRu": "Выбрать окно",
                                "labelEn": "Select Window",
                                "variant": "primary",
                            },
                            {
                                "id": "auto_bind_and_start",
                                "labelRu": "Автопоиск WinRR.exe",
                                "labelEn": "Auto-Find WinRR.exe",
                                "variant": "secondary",
                            },
                            {
                                "id": "dismiss",
                                "labelRu": "Закрыть",
                                "labelEn": "Close",
                                "variant": "ghost",
                            },
                        ],
                        include_config=True,
                    ):
                        QMessageBox.warning(
                            self,
                            "RECORDING START FAILED",
                            "No game window is bound. Select the game window first "
                            f"(accepted processes: {accepted}).",
                        )
                return

            # Pre-flight check 2: Verify valid frame from buffer or live engine.
            # The live capture is a blocking OS call, so it runs on a worker:
            # doing it here froze the whole window (no repaint, no emergency
            # buttons) whenever DXGI/PrintWindow was slow.
            frame, _, _ = self.recorder.frame_buffer.get_latest_preview_frame()
            if frame is None:
                self._begin_start_preflight()
                return

            self._begin_recording()
        except Exception as e:
            logger.error(f"Failed to start recording: {e}", exc_info=True)
            self._show_recording_error("Match Start", str(e), "STOPPED")

    def _begin_start_preflight(self) -> None:
        """Runs the first-frame capture off the GUI thread."""
        if self._preflight_thread is not None and self._preflight_thread.is_alive():
            return
        self.btn_start.setEnabled(False)
        self.btn_start.setText("ПРОВЕРКА…")
        self._preflight_thread = threading.Thread(
            target=self._run_start_preflight, name="StartPreflight", daemon=True
        )
        self._preflight_thread.start()

    def _run_start_preflight(self) -> None:
        frame = None
        error = ""
        try:
            frame, _ = self.recorder.capture.capture_frame()
        except Exception as exc:
            error = str(exc)
            logger.error("Start pre-flight capture failed: %s", exc, exc_info=True)
        self.start_preflight_done.emit(frame, error)

    @pyqtSlot(object, str)
    def _on_start_preflight_done(self, frame, error: str) -> None:
        self._preflight_thread = None
        self.btn_start.setText("START")
        self.btn_start.setEnabled(True)
        # A STOP retry may still be draining after a failed finalization; do
        # not start a second match on top of it.
        if (
            self._shutdown_thread is not None
            or self._stop_thread is not None
            or not self.isVisible()
        ):
            return
        if frame is None or getattr(frame, "size", 0) == 0:
            if getattr(self, "_suppress_recording_dialogs", False) or (
                hasattr(self, "auto_farm") and getattr(self.auto_farm, "enabled", False)
            ):
                logger.warning("Preflight capture failed (%s); skipping blocking popup while auto-farm/remote active.", error)
                self.last_event_text = "Ожидание кадра игры"
            else:
                detail = f"\n\nBackend error:\n{error}" if error else ""
                if not self._show_hybrid_notice(
                    code="CAPTURE_NO_FRAME",
                    level="warning",
                    title_ru="Не удалось захватить кадр",
                    title_en="No Valid Game Frame",
                    message_ru="Окно игры не отдаёт изображение. Убедитесь, что Rush Royale запущен и не свёрнут.",
                    message_en="No valid game frame captured from the game window. Ensure Rush Royale is running and not minimized.",
                    detail=f"// backend_error: {error}" if error else "// capture_backend: пустой кадр (при необходимости отключите DXGI)",
                    actions=[
                        {
                            "id": "retry_start_recording",
                            "labelRu": "Повторить старт",
                            "labelEn": "Retry Start",
                            "variant": "primary",
                        },
                        {
                            "id": "open_window_capture",
                            "labelRu": "Настройки захвата",
                            "labelEn": "Capture Settings",
                            "variant": "secondary",
                        },
                        {
                            "id": "dismiss",
                            "labelRu": "Закрыть",
                            "labelEn": "Close",
                            "variant": "ghost",
                        },
                    ],
                ):
                    QMessageBox.warning(
                        self,
                        "RECORDING START FAILED",
                        "RECORDING START FAILED\n\nReason:\n"
                        "No valid game frame captured from the game window.\n"
                        "Please ensure Rush Royale is running and not minimized." + detail,
                    )
            return
        self._begin_recording()

    def _begin_recording(self) -> None:
        """Completes START once a frame is known to exist."""
        try:
            # Pre-flight check 3: Verify SQLite database connectivity
            try:
                # Closing explicitly matters: the connection used to be left to
                # refcount GC, holding a WAL handle while the match started.
                probe = self.db._get_connection()
                probe.close()
            except Exception as db_err:
                if not self._show_hybrid_notice(
                    code="DB_ERROR",
                    level="error",
                    title_ru="Ошибка базы данных SQLite",
                    title_en="SQLite Database Error",
                    message_ru="Не удалось открыть соединение с базой данных перед стартом записи.",
                    message_en="Failed to open SQLite database connection before starting recording.",
                    detail=f"SQLite Database Error: {db_err}",
                ):
                    QMessageBox.critical(
                        self,
                        "RECORDING START FAILED",
                        f"RECORDING START FAILED\n\nReason:\nSQLite Database Error: {db_err}",
                    )
                return

            mid = self.session_service.start_match()
            self.match_start_time = time.time()
            self._reset_match_view()
            self.btn_start.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_stop.setEnabled(True)
            self.btn_gv_pause.setEnabled(True)
            self.btn_gv_stop.setEnabled(True)
            self._update_real_game_pipeline_state()
            if hasattr(self, "in_game_overlay"):
                self.in_game_overlay.set_session_active(True)
            # Capture just went live: without this the first second of the
            # match was painted at the 10 FPS idle cadence.
            self._sync_preview_timer()
            logger.info(f"Match recording successfully initiated: {mid}")
            if self.video_bg is not None:
                # The live game frame covers the preview; pause decoding to keep
                # CPU for the vision pipeline.
                self.video_bg.set_active(False)
        except Exception as e:
            logger.error(f"Failed to start recording: {e}", exc_info=True)
            self._show_recording_error("Match Start", str(e), "STOPPED")

    def _reset_match_view(self) -> None:
        """Clears per-match panels so a new match never shows the old one.

        The recommendation card, AI-agreement counters and the action list were
        only ever written, never reset, so match B opened with match A's BEST
        MOVE, its agreement percentage and its merge history.
        """
        self._last_preview_frame_time = 0.0
        self._shadow_compared_count = 0
        self._shadow_agreement_count = 0
        self._last_explanation = None
        self._last_recommendations = []
        self._last_shadow_status = "WAITING FOR VALID STATE"
        self.lbl_rec_action.setText("SHADOW AI:\n  Waiting for a stable game state")
        self.lbl_rec_conf.setText("Status: WAITING FOR VALID STATE")
        self.lbl_rec_why.setText("Why:\n  The panel will update when the board and HUD are stable.")
        self.lbl_rec_alts.setText("Alternatives:\n  - Waiting for verified data")
        self.lbl_player_move.setText("Player: Waiting for move...")
        self.lbl_ai_match.setText("AI Match: N/A")
        self.lbl_power_diff.setText("Heuristic score difference: N/A")
        if hasattr(self, "list_actions"):
            self.list_actions.clear()
        if hasattr(self, "preview_widget"):
            self.preview_widget.set_active_recommendation(None)
            self.preview_widget.clear_frame()
        self._refresh_observation_statistics()

    def _resume_recording(self) -> None:
        """Resumes a paused recording session and restores live overlay visibility."""
        try:
            self.session_service.resume_match()
            self.btn_pause.setText("PAUSE")
            self.btn_gv_pause.setText("PAUSE")
            self._update_real_game_pipeline_state()
            if hasattr(self, "in_game_overlay"):
                self.in_game_overlay.set_session_active(True)
                self.update_in_game_overlay()
            self._sync_preview_timer()
        except Exception as e:
            logger.error(f"Error resuming recording: {e}", exc_info=True)
            self._show_recording_error("Resume", str(e), "CONTINUES")

    def _pause_recording(self) -> None:
        try:
            if self.recorder.is_paused:
                self._resume_recording()
                return
            self.session_service.pause_match()
            self.btn_pause.setText("RESUME")
            self.btn_gv_pause.setText("RESUME")
            if hasattr(self, "in_game_overlay"):
                self.in_game_overlay.set_session_active(False)
            self._update_real_game_pipeline_state()
        except Exception as e:
            logger.error(f"Error toggling recording pause: {e}", exc_info=True)
            self._show_recording_error("Pause/Resume", str(e), "CONTINUES")

    def _stop_recording(self) -> None:
        """Runs the bounded stop on a worker thread.

        `finish_match()` joins the capture/vision/AI workers (5 s) and waits up
        to 20 s for the SQLite queue, so on the GUI thread STOP froze the whole
        window - including the emergency buttons - with no feedback.  The
        buttons now switch to STOPPING immediately and the result arrives as a
        signal.
        """
        if hasattr(self, "_apply_merge_mode"):
            self._apply_merge_mode(MergeMode.MANUAL)
        if self._stop_thread is not None and self._stop_thread.is_alive():
            return
        self._stop_thread = None
        self.btn_start.setEnabled(False)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_gv_pause.setEnabled(False)
        self.btn_gv_stop.setEnabled(False)
        self.btn_stop.setText("STOPPING…")
        self.btn_gv_stop.setText("STOPPING…")
        self.preview_widget.set_recording_status(active=False)
        if hasattr(self, "in_game_overlay"):
            self.in_game_overlay.set_session_active(False)
        thread = threading.Thread(target=self._finish_match_worker, name="MatchStop", daemon=True)
        self._stop_thread = thread
        thread.start()

    def _finish_match_worker(self) -> None:
        """Worker half of STOP; never touches Qt widgets directly."""
        summary = None
        error = None
        try:
            summary = self.session_service.finish_match(result="UNKNOWN") or {}
        except Exception as exc:
            error = exc
            logger.error(f"Failed to stop recording: {exc}", exc_info=True)
        self.stop_finished.emit(error is None, summary, error)

    @pyqtSlot(bool, object, object)
    def _on_stop_finished(self, ok: bool, summary, error) -> None:
        self._stop_thread = None
        self.latest_game_state = None
        self.latest_raw_frame = None
        self._last_recommendations = []
        if hasattr(self, "preview_widget"):
            self.preview_widget.set_active_recommendation(None)
            self.preview_widget.clear_frame()
        self.btn_stop.setText("STOP")
        self.btn_gv_stop.setText("STOP")
        if ok:
            summary = summary or {}
            self.btn_start.setEnabled(True)
            self.btn_pause.setEnabled(False)
            self.btn_stop.setEnabled(False)
            self.btn_gv_pause.setEnabled(False)
            self.btn_gv_stop.setEnabled(False)
            self.btn_pause.setText("PAUSE")
            self.btn_gv_pause.setText("PAUSE")
            self._update_real_game_pipeline_state()
            # Back to the idle cadence immediately, not on the next 1 s tick.
            self._sync_preview_timer()
            self.preview_widget.set_recording_status(active=False)
            if self.video_bg is not None and bool(getattr(self.config, "background_video", True)):
                self.video_bg.set_active(True)

            # Requirement 17: Show RECORDING COMPLETE dialog only in legacy non-hybrid mode.
            # In Hybrid UI, push a non-blocking toast + feed entry so it never interrupts play.
            if self._is_hybrid_ui_active():
                bridge = self.hybrid_shell.bridge
                actions_n = int(summary.get("actions", 0) or 0)
                dur_txt = str(summary.get("duration", "00:00"))
                states_n = int(summary.get("states", 0) or 0)
                try:
                    bridge.push_feed_event(
                        f"Матч сохранён ({dur_txt})",
                        f"Действий: {actions_n}, состояний: {states_n}",
                        "system",
                    )
                    bridge.toastMessage.emit(f"Запись завершена: {actions_n} действ., {dur_txt}")
                    bridge.emit_snapshot(include_config=False)
                except Exception:
                    pass
            elif self._shutdown_thread is None and self.isVisible():
                QMessageBox.information(
                    self,
                    "RECORDING COMPLETE",
                    f"RECORDING COMPLETE\n\n"
                    f"Actions: {summary.get('actions', 0)}\n"
                    f"Duration: {summary.get('duration', '00:00')}\n"
                    f"States: {summary.get('states', 0)}\n"
                    f"Screenshots: {summary.get('screenshots', 0)}\n"
                    f"Replay: {summary.get('replay_status', 'READY')}\n\n"
                    f"Match recording persisted to SQLite database.",
                )
            return

        # A failed flush is not a live match.  Do not leave the panel
        # looking like recording continues: disable PAUSE, keep STOP for a
        # retry, and leave START disabled until the retry succeeds.
        try:
            self.btn_pause.setEnabled(False)
            self.btn_gv_pause.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self.btn_gv_stop.setEnabled(True)
            self.btn_pause.setText("PAUSE")
            self.btn_gv_pause.setText("PAUSE")
            self.preview_widget.set_recording_status(active=False)
            self._update_real_game_pipeline_state()
        except Exception:
            logger.debug("Could not reset the stop buttons after a failed stop", exc_info=True)
        # During a close the window is already hidden behind the shutdown
        # splash: a modal "RECORDING ERROR" covered it and, worse, its RETRY
        # could start a second stop_recording() while the shutdown worker was
        # draining the same match.
        if self._shutdown_thread is None and self.isVisible():
            self._show_recording_error("Match Stop", str(error), "STOPPED")
        else:
            logger.error(f"Match stop failed during shutdown: {error}")

    def _show_recording_error(self, component: str, error_msg: str, recording_state: str) -> None:
        """Displays non-fatal RECORDING ERROR dialog."""
        can_retry = self._shutdown_thread is None and self.isVisible()
        if self._is_hybrid_ui_active():
            actions: list[dict] = []
            if can_retry and component == "Match Start":
                actions.append(
                    {
                        "id": "retry_start_recording",
                        "labelRu": "Повторить",
                        "labelEn": "Retry",
                        "variant": "primary",
                    }
                )
            elif can_retry and component == "Match Stop":
                actions.append(
                    {
                        "id": "retry_stop_recording",
                        "labelRu": "Повторить",
                        "labelEn": "Retry",
                        "variant": "primary",
                    }
                )
            actions.append(
                {
                    "id": "dismiss",
                    "labelRu": "Закрыть",
                    "labelEn": "Close",
                    "variant": "secondary" if actions else "primary",
                }
            )
            self._show_hybrid_notice(
                code="RECORDING_ERROR",
                level="error",
                title_ru="Ошибка записи матча",
                title_en="Recording Error",
                message_ru=f"Сбой в компоненте «{component}». Состояние: {recording_state}.",
                message_en=f"Failure in component «{component}». Recording state: {recording_state}.",
                detail=str(error_msg),
                actions=actions,
            )
            return

        msg_box = QMessageBox(self)
        install_dark_titlebar(msg_box)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle("RECORDING ERROR")
        msg_box.setText("RECORDING ERROR")
        msg_box.setInformativeText(
            f"Component:\n{component}\n\n"
            f"Error:\n{error_msg}\n\n"
            f"Recording state:\n{recording_state}"
        )
        btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
        if not can_retry:
            # Closing: a retry here would race the shutdown drain.
            btn_retry.setEnabled(False)
        msg_box.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
        msg_box.exec()
        if msg_box.clickedButton() is btn_retry and btn_retry.isEnabled():
            if component == "Match Start":
                self._start_recording()
            elif component == "Match Stop":
                self._stop_recording()

    def _open_calibration(self) -> None:
        """Opens CalibrationDialog safely without crashing or duplicate windows."""
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.MANUAL:
            self._apply_merge_mode(MergeMode.MANUAL)
        if CalibrationDialogManager.is_open():
            return
        def _on_calib_saved():
            if hasattr(self.recorder, "detector") and hasattr(self.recorder.detector, "update_calibration"):
                self.recorder.detector.update_calibration(self.config.calibration)
            self.preview_widget.set_calibration(self.config.calibration)

        CalibrationDialogManager.open_calibration(
            self.config,
            current_frame=self.latest_raw_frame,
            parent=self,
            on_saved=_on_calib_saved,
        )

    def _open_autolabel(self) -> None:
        """Offline labeling over already recorded frames, then live templates reload."""
        from ui.autolabel_dialog import AutoLabelDialog

        dlg = AutoLabelDialog(self.config, self)
        dlg.exec()
        try:
            self.dataset_manager.reload_unit_templates()
            with self.recorder._state_lock:
                self.recorder.detector.reset_cache()
        except Exception:
            logger.exception("Could not refresh unit templates after autolabel")

    def _label_board_cell(self, row, column):
        """Label the unit shown in table `row` (double-click), not board index `row`."""
        if self.latest_game_state is None or self.latest_raw_frame is None:
            return
        # The table lists DETECTIONS, so row 3 is not board cell index 3
        # (which is A4).  Mapping through the detection keeps the crop and the
        # saved label on the unit the user actually double-clicked.
        detections = list(self.latest_game_state.unit_detections or [])
        if not (0 <= row < len(detections)):
            return
        label = getattr(detections[row], "cell", "") or ""
        board = getattr(self.latest_game_state, "board", None)
        cell = board.get_cell_by_label(label) if (board is not None and label) else None
        if cell is None or cell.bbox is None:
            return
        x, y, w, h = cell.bbox
        # `max(0, x) + w` shifted the right/bottom edge inward when the cell
        # started off-frame, cropping the wrong part of the board.
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = max(0, int(x) + int(w)), max(0, int(y) + int(h))
        crop = self.latest_raw_frame[y0:y1, x0:x1].copy()
        if crop.size == 0:
            return
        dlg = LabelingDialog(crop, self.dataset_manager, cell.label, self)
        dlg.provenance = {"match_id": self.recorder.current_match_id or "manual_session",
                          "cell": cell.label, "frame_id": self.latest_game_state.frame_id}
        if dlg.exec():
            with self.recorder._state_lock:
                self.recorder.detector.reset_cache()

    def _capture_dataset_snapshot(self) -> None:
        if self.latest_raw_frame is None or self.latest_game_state is None:
            if not self._show_hybrid_notice(
                code="DATASET_NO_FRAME",
                level="warning",
                title_ru="Нет активного кадра",
                title_en="No Live Frame",
                message_ru="Запустите захват окна игры, чтобы сохранить снимок клеток поля 3×5 в датасет.",
                message_en="Start game capture first to save a 3×5 board snapshot to the dataset.",
                actions=[
                    {
                        "id": "start_recording",
                        "labelRu": "Запустить захват",
                        "labelEn": "Start Capture",
                        "variant": "primary",
                    },
                    {
                        "id": "dismiss",
                        "labelRu": "Закрыть",
                        "labelEn": "Close",
                        "variant": "ghost",
                    },
                ],
            ):
                QMessageBox.warning(self, "Dataset", "No live frame available.")
            return
        try:
            res = self.dataset_manager.capture_review_snapshot(
                self.latest_raw_frame,
                self.latest_game_state,
                match_id=self.recorder.current_match_id or "",
            )
        except Exception as exc:
            logger.exception("Dataset capture failed")
            if not self._show_hybrid_notice(
                code="DATASET_CAPTURE_FAILED",
                level="error",
                title_ru="Ошибка захвата датасета",
                title_en="Dataset Capture Failed",
                message_ru="Не удалось сохранить кропы клеток поля для проверки.",
                message_en="Failed to save board cell crops for review.",
                detail=str(exc),
            ):
                QMessageBox.critical(self, "Dataset Capture Failed", str(exc))
            return
        self.snapshots_captured_count += res.get("cells_saved", 0)
        self.lbl_obs_snapshots.setText(str(self.snapshots_captured_count))
        cells_n = res.get("cells_saved", 0)
        if self._is_hybrid_ui_active():
            bridge = self.hybrid_shell.bridge
            bridge.push_feed_event(
                f"Снимок датасета: {cells_n} клеток",
                "Отправлено на проверку (шаблоны обучения не изменены)",
                "system",
            )
            bridge.toastMessage.emit(f"Сохранено клеток на проверку: {cells_n}")
            bridge.emit_snapshot(include_config=False)
        else:
            QMessageBox.information(
                self, "Samples staged for review",
                f"Saved {cells_n} cell crops for review. "
                "Nothing was added to the training templates."
            )

    def _save_raw_frame(self) -> None:
        """Saves untouched raw frame from capture backend before any scaling or overlays."""
        os.makedirs(os.path.join(self.config.base_dir, "debug"), exist_ok=True)
        target_path = os.path.join(self.config.base_dir, "debug", "raw_capture.png")
        saved = self.recorder.capture.save_raw_frame(target_path)
        if saved:
            detail_text = (
                f"path: {target_path}\n"
                f"hwnd: {self.recorder.capture.target_hwnd} · "
                f"process: {self.recorder.capture.target_process_name} · "
                f"backend: {self.recorder.capture.capture_backend}"
            )
            if not self._show_hybrid_notice(
                code="RAW_FRAME_SAVED",
                level="success",
                title_ru="Сырой кадр сохранён",
                title_en="Raw Frame Saved",
                message_ru="Нетронутый кадр бэкенда захвата успешно сохранён в PNG.",
                message_en="Untouched capture backend frame saved successfully.",
                detail=detail_text,
                actions=[{"id": "dismiss", "labelRu": "Отлично", "labelEn": "OK", "variant": "primary"}],
            ):
                QMessageBox.information(
                    self, "Raw Frame Saved",
                    f"Saved untouched backend frame to:\n{target_path}\n\n"
                    f"Target HWND: {self.recorder.capture.target_hwnd}\n"
                    f"Process: {self.recorder.capture.target_process_name}\n"
                    f"Backend: {self.recorder.capture.capture_backend}"
                )
        else:
            if not self._show_hybrid_notice(
                code="RAW_FRAME_EMPTY",
                level="warning",
                title_ru="Нет захваченного кадра",
                title_en="No Captured Frame",
                message_ru="Сначала запустите захват окна игры, чтобы экспортировать сырой кадр.",
                message_en="No captured frame available to save. Start game capture first.",
                actions=[
                    {
                        "id": "start_recording",
                        "labelRu": "Запустить захват",
                        "labelEn": "Start Capture",
                        "variant": "primary",
                    },
                    {
                        "id": "dismiss",
                        "labelRu": "Закрыть",
                        "labelEn": "Close",
                        "variant": "ghost",
                    },
                ],
            ):
                QMessageBox.warning(self, "Save Raw Frame", "No captured frame available to save.")

    def _toggle_debug_overlay(self, checked: bool) -> None:
        """Toggles in-preview debug painter directly on GamePreviewWidget."""
        try:
            lvl = DebugLevel.COMPACT if checked else DebugLevel.OFF
            if checked:
                self.btn_dbg_compact.setChecked(True)
            else:
                self.btn_dbg_off.setChecked(True)
            self.preview_widget.set_debug_level(lvl)
        except Exception as e:
            logger.error(f"Error toggling debug overlay: {e}", exc_info=True)

    def _open_window_picker(self) -> None:
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.MANUAL:
            self._apply_merge_mode(MergeMode.MANUAL)
        dlg = WindowPickerDialog(self.recorder.capture, self)
        if dlg.exec():
            if dlg.selected_hwnd:
                self.recorder.capture.bind_window_by_hwnd(dlg.selected_hwnd)
                self._update_real_game_pipeline_state()

    def _train_ai_from_replays(self) -> None:
        """Trains the imitation policy model on a background worker thread so the GUI never freezes."""
        if getattr(self, "_training_thread", None) is not None and self._training_thread.is_alive():
            return
        if hasattr(self, "lbl_imitation_status"):
            self.lbl_imitation_status.setText("ИИ-модель: обучение…")
        data_dir = self.config.data_dir

        def _worker() -> None:
            try:
                from ai.imitation_learner import train_from_logs
                res = train_from_logs(data_dir, min_samples=5)
            except Exception as exc:
                logger.error(f"Failed to train imitation model: {exc}", exc_info=True)
                res = {"ok": False, "_exception": str(exc)}
            try:
                self.imitation_training_done.emit(res)
            except RuntimeError:
                pass

        t = threading.Thread(target=_worker, name="ImitationTrainWorker", daemon=True)
        self._training_thread = t
        t.start()

    @pyqtSlot(object)
    def _on_imitation_training_done(self, res: object) -> None:
        self._training_thread = None
        if getattr(self, "_closing", False):
            return
        res_dict = res if isinstance(res, dict) else {}
        if "_exception" in res_dict:
            if hasattr(self, "lbl_imitation_status"):
                self.lbl_imitation_status.setText(f"Ошибка обучения: {res_dict['_exception']}")
            self._show_hybrid_notice(
                code="TRAIN_AI_ERROR",
                level="error",
                title_ru="Ошибка обучения ShadowAI",
                title_en="ShadowAI Training Failed",
                message_ru="Не удалось завершить обучение модели на реплеях.",
                message_en="Failed to complete ShadowAI training from replays.",
                detail=str(res_dict["_exception"]),
            )
            return
        if not res_dict.get("ok"):
            msg = res_dict.get("reason") or f"Недостаточно ходов ({res_dict.get('total_samples', 0)}/5)"
            if hasattr(self, "lbl_imitation_status"):
                self.lbl_imitation_status.setText(f"ИИ-модель: {msg}")
            if self._is_hybrid_ui_active():
                self.hybrid_shell.bridge.toastMessage.emit(f"Обучение отложено: {msg}")
            return

        for me in self._shadow_evaluators():
            if getattr(me, "imitation_policy", None) is not None:
                me.imitation_policy.reload()

        g_meta = (res_dict.get("models") or {}).get("global") or {}
        acc = g_meta.get("top1_acc", 0.0) * 100.0
        n_m = res_dict.get("total_matches", 0)
        n_s = res_dict.get("total_samples", 0)
        if hasattr(self, "lbl_imitation_status"):
            self.lbl_imitation_status.setText(
                f"ИИ-модель: {n_m} матчей / {n_s} ходов (Top1: {acc:.0f}%)"
            )
        if self._is_hybrid_ui_active():
            bridge = self.hybrid_shell.bridge
            bridge.push_feed_event(
                f"ShadowAI обучена (Top1: {acc:.0f}%)",
                f"Матчей: {n_m}, ходов: {n_s}",
                "system",
            )
            bridge.toastMessage.emit(f"ShadowAI обучена: {n_m} матчей · Top1 {acc:.0f}%")
            bridge.emit_snapshot(include_config=True)

    def _open_replay(self) -> None:
        ReplayWindowManager.open_replay(self.db, parent=self)

    def _open_asset_scanner(self) -> None:
        dlg = AssetScannerDialog(parent=self)
        dlg.exec()

    def _set_debug_level(self, level: DebugLevel) -> None:
        self.preview_widget.set_debug_level(level)
        # Keep the three-state control truthful after programmatic changes too.
        buttons = {
            DebugLevel.OFF: self.btn_dbg_off,
            DebugLevel.COMPACT: self.btn_dbg_compact,
            DebugLevel.FULL: self.btn_dbg_full,
        }
        for button in buttons.values():
            button.blockSignals(True)
            button.setChecked(button is buttons.get(level))
            button.blockSignals(False)

    # ----------------------------------------------------
    # DECOUPLED PREVIEW TICK
    # ----------------------------------------------------
    def _sync_preview_timer(self) -> None:
        """Matches the preview timer to whether capture can produce frames."""
        timer = getattr(self, "preview_timer", None)
        if timer is None:
            return
        recorder = getattr(self, "recorder", None)
        recording = bool(getattr(recorder, "is_running", False))
        interval = preview_interval(recording)
        # A coarse timer lets the OS batch wakeups; only live capture needs the
        # precise 16 ms cadence.
        timer_type = Qt.TimerType.PreciseTimer if recording else Qt.TimerType.CoarseTimer
        # Order matters: `setInterval()` restarts a running timer immediately,
        # so setting it first re-armed the timer with the OLD type and only the
        # NEXT start picked up the new one - capture ran coarse and idle ran
        # precise, exactly backwards.  Type first, then the period.
        if timer.timerType() != timer_type:
            timer.setTimerType(timer_type)
        if timer.interval() != interval:
            timer.setInterval(interval)

    def _on_preview_tick(self) -> None:
        """Pull the newest captured frame and paint it.

        Wrapped like the recorder slots: PyQt6 terminates the process on an
        unhandled exception in a timer slot, and one bad frame must not close
        the app mid-match.
        """
        try:
            self._on_preview_tick_impl()
        except Exception:
            logger.exception("Preview tick failed; continuing with the next frame")

    def _on_preview_tick_impl(self) -> None:
        if hasattr(self, "recorder") and self.recorder.is_paused:
            return

        frame, frame_id, _ = self.recorder.frame_buffer.get_latest_preview_frame()
        if frame is None or frame.size == 0:
            return
        if frame_id == self._last_preview_frame_id:
            return
        self._last_preview_frame_id = frame_id
        self._last_preview_frame_time = time.time()

        # The buffer stores the latest capture and never mutates it; set_frame()
        # owns its own copy (bgr_to_qimage -> QImage.copy), so keeping the
        # buffer reference here avoids a full-width 1080p copy every frame on
        # the GUI thread -- a ~0.3-0.5 ms per-frame saving at 60 FPS.
        self.latest_raw_frame = frame
        self._preview_frames_count += 1

        now = time.time()
        if now - self._preview_fps_timer >= 1.0:
            self.preview_fps = round(self._preview_frames_count / (now - self._preview_fps_timer), 1)
            self._preview_frames_count = 0
            self._preview_fps_timer = now

        # Send frame to GamePreviewWidget for smooth rendering
        backend = self.recorder.capture.capture_backend
        screen_state = self.latest_game_state.game_screen_state if self.latest_game_state else "IDLE"
        display_fps = (
            self.recorder.capture_fps
            if (hasattr(self, "recorder") and getattr(self.recorder, "capture_fps", 0.0) > 0.0)
            else self.preview_fps
        )
        self.preview_widget.set_frame(
            frame=frame,
            state=self.latest_game_state,
            fps=display_fps,
            backend=backend,
            screen_state=screen_state,
        )

    def _refresh_capture_error_banner(self) -> None:
        """
        Pushes the capture engine's failure state into the preview.

        A missing feed must never look like a live one.  While recording, two
        seconds without a new frame surfaces the engine's own error text (or a
        stall notice) on the preview canvas.
        """
        capture = getattr(self.recorder, "capture", None)
        if capture is None or not getattr(self.recorder, "is_running", False):
            self.preview_widget.set_capture_error(None)
            return

        if hasattr(self.recorder, "is_video_capture_dormant") and self.recorder.is_video_capture_dormant():
            self.preview_widget.set_capture_error(None)
            return

        now = time.time()
        last_frame = self._last_preview_frame_time or self.match_start_time or now
        stalled_seconds = now - last_frame
        if stalled_seconds <= 2.0:
            self.preview_widget.set_capture_error(None)
            return

        error = str(getattr(capture, "last_error_message", "") or "").strip()
        backend = str(getattr(capture, "capture_backend", "") or "unknown backend")
        self.preview_widget.set_capture_error(
            error or f"No frames captured for {int(stalled_seconds)}s ({backend})."
        )

    # ----------------------------------------------------
    # PERIODIC STATS & DIAGNOSTICS TICK (1.0s)
    # ----------------------------------------------------
    def _on_stats_tick(self) -> None:
        """Refresh the 1 Hz diagnostics panels.

        Same rule as the preview tick: a timer slot that raises takes the whole
        process down, and this one touches a dozen recorder fields every second.
        """
        try:
            self._on_stats_tick_impl()
        except Exception:
            logger.exception("Stats tick failed; keeping the previous values")

    def _on_stats_tick_impl(self) -> None:
        self._sync_preview_timer()
        self._refresh_capture_error_banner()
        self._update_real_game_pipeline_state()
        self._refresh_observation_statistics()

        # Update Match Duration
        if self.match_start_time and self.recorder.is_running:
            dur = int(time.time() - self.match_start_time)
            mins, secs = divmod(dur, 60)
            self.lbl_m_duration.setText(f"{mins:02d}:{secs:02d}")

        # Update Debug Performance Metrics
        perf = self.recorder.get_performance_metrics()
        self.lbl_fps_capture.setText(f"{perf.get('capture_fps', 0.0):.1f}")
        self.lbl_fps_preview.setText(f"{self.preview_fps:.1f}")
        self.lbl_fps_vision.setText(f"{perf.get('vision_fps', 0.0):.1f}")
        self.lbl_fps_ai.setText(f"{perf.get('ai_fps', 0.0):.1f}")
        self.lbl_fps_db.setText(f"{perf.get('db_fps', 0.0):.1f} rec/s")
        cap_ms = perf.get("capture_latency_ms", 0.0)
        ai_ms = perf.get("vision_latency_ms", 0.0) + perf.get("ai_latency_ms", 0.0)
        self.lbl_perf_latency.setText(f"{ai_ms:.1f} ms (Cap: {cap_ms:.1f} ms)")
        self.lbl_perf_drops.setText(f"{perf.get('frame_drops', 0)} (Vision skip)")
        backlog = perf.get("frame_backlog", 0)
        self.lbl_perf_backlog.setText(f"{backlog} (OK)" if backlog <= 2 else f"{backlog} (Queue)")

        # Memory board source: connection state, read cost, units seen.
        if hasattr(self, "lbl_board_source") and hasattr(self.recorder, "board_source"):
            try:
                self.lbl_board_source.setText(self.recorder.board_source.status_text())
            except Exception:
                self.lbl_board_source.setText("ошибка статуса")


        # Update Capture Source Table
        cs = self.recorder.capture.get_capture_source_info()
        self.lbl_cs_mode.setText(cs.get("mode", "REAL GAME"))
        self.lbl_cs_target.setText(cs.get("target_title", "Rush Royale"))
        self.lbl_cs_process.setText(cs.get("target_process", "None"))
        self.lbl_cs_thwnd.setText(str(cs.get("target_hwnd", 0)))
        self.lbl_cs_tpid.setText(str(cs.get("target_pid", 0)))
        self.lbl_cs_ahwnd.setText(str(cs.get("assistant_hwnd", 0)))
        self.lbl_cs_valid.setText(cs.get("target_valid", "YES"))
        backend_name = cs.get("backend", "DXGI")
        if cs.get("screen_share_blocked") == "YES":
            backend_name += " (Стрим: DXGI заблокирован)"
        self.lbl_cs_backend.setText(backend_name)
        self.lbl_cs_recursive.setText(cs.get("recursive", "NO"))
        self.lbl_cs_desktop.setText(cs.get("desktop_capture", "NO"))
        self.lbl_cs_dims.setText(cs.get("frame_dimensions", "1920x1080"))

        # Update Observation Section
        self.lbl_obs_frames.setText(str(self.recorder.frame_count))
        if self.lbl_obs_area._row_widget.isVisible():
            self.lbl_obs_area.setText(cs.get("frame_dimensions", "1920x1080"))

        target_bound = cs.get("target_hwnd", 0) not in (0, "0", None) and cs.get("target_process", "None") != "None"
        self._check_telegram_alerts(perf, target_bound)
        self._update_mini_hud()
        self._maybe_autoswitch_calibration_profile()

    def _toggle_mini_hud(self, checked: bool) -> None:
        self.config.mini_hud_enabled = bool(checked)
        if hasattr(self, "mini_hud"):
            if checked:
                self._update_mini_hud()
                self.mini_hud.show()
                self.mini_hud.raise_()
            else:
                self.mini_hud.hide()
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _on_mini_hud_toggle_farm(self) -> None:
        if hasattr(self, "chk_auto_farm"):
            self.chk_auto_farm.setChecked(not self.chk_auto_farm.isChecked())
        elif hasattr(self, "auto_farm"):
            self._on_auto_farm_toggled(not self.auto_farm.enabled)
        self._update_mini_hud()

    def _on_mini_hud_show_main(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_mini_hud_closed(self) -> None:
        self.config.mini_hud_enabled = False
        if hasattr(self, "btn_mini_hud"):
            self.btn_mini_hud.blockSignals(True)
            self.btn_mini_hud.setChecked(False)
            self.btn_mini_hud.blockSignals(False)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _on_mini_hud_moved(self, x: int, y: int) -> None:
        self.config.mini_hud_x = int(x)
        self.config.mini_hud_y = int(y)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _update_mini_hud(self) -> None:
        hud = getattr(self, "mini_hud", None)
        if hud is None or not (hud.isVisible() or getattr(self.config, "mini_hud_enabled", False)):
            return
        st = getattr(self, "latest_game_state", None)
        if st is not None:
            wave_txt = f"{st.wave}/{st.wave_total or '?'}" if getattr(st, "wave", None) else "—"
            danger_pct = float(getattr(st, "danger_level", 0.0) or 0.0) * 100.0
            dps_val = float(getattr(st, "damage_rate", 0.0) or 0.0)
            if dps_val >= 1_000_000:
                dps_txt = f"{dps_val / 1_000_000:.1f}M/s"
            elif dps_val >= 1_000:
                dps_txt = f"{dps_val / 1_000:.1f}K/s"
            elif dps_val > 0:
                dps_txt = f"{int(dps_val)}/s"
            else:
                dps_txt = "—"
        else:
            wave_txt = "—"
            danger_pct = 0.0
            dps_txt = "—"

        recs = getattr(self, "_last_recommendations", None) or []
        rec_txt = "—"
        if recs:
            top = recs[0]
            rec_txt = str(getattr(top, "action_label", None) or getattr(top, "summary", None) or str(top))
        farm = getattr(self, "auto_farm", None)
        farm_active = bool(getattr(farm, "enabled", False)) if farm else False
        mode_map = {"COOP_CHAPTER_6": "Гл.6", "COOP_ENDLESS": "Беск", "PVP": "PvP"}
        mode_val = getattr(getattr(farm, "farm_mode", None), "value", "") if farm else ""
        hud.update_hud(wave_txt, danger_pct, dps_txt, rec_txt, farm_active, mode_map.get(mode_val, ""))

    def _send_tg_alert(self, key: str, message: str, cooldown_sec: float = 300.0) -> None:
        now = time.monotonic()
        last = float(self._tg_alert_last_sent.get(key, 0.0))
        if last > 0.0 and (now - last) < cooldown_sec:
            return
        bot = getattr(self, "telegram_bot", None)
        if bot is None or not getattr(bot, "is_configured", False) or not getattr(bot, "chat_id", ""):
            return
        self._tg_alert_last_sent[key] = now
        bot.send_message_async(message)

    def _check_telegram_alerts(self, perf: dict, target_bound: bool) -> None:
        if not bool(getattr(self.config, "telegram_alerts_enabled", True)):
            return
        bot = getattr(self, "telegram_bot", None)
        if bot is None or not getattr(bot, "is_configured", False) or not getattr(bot, "chat_id", ""):
            return

        now = time.monotonic()
        farm = getattr(self, "auto_farm", None)
        farm_enabled = bool(getattr(farm, "enabled", False)) if farm else False

        # 1. Farm stuck outside active match >= 120s
        if farm is not None and farm_enabled:
            st = getattr(farm, "state", None)
            if st not in (FarmState.STOPPED, FarmState.IDLE, FarmState.IN_MATCH):
                entered = float(getattr(farm, "_state_entered_time", now))
                if (now - entered) >= 120.0:
                    st_val = getattr(st, "value", str(st))
                    self._send_tg_alert(
                        "farm_stuck",
                        f"[АЛЕРТ] Авто-фарм застрял на этапе '{st_val}' более 2 минут.",
                    )

        # 2. Target game window disappeared >= 15s while farm/recording active
        if target_bound:
            self._tg_was_bound = True
            self._tg_unbound_since = 0.0
        else:
            active_run = farm_enabled or getattr(self.recorder, "is_running", False)
            if (
                self.config.capture_source == CaptureSource.REAL_GAME
                and active_run
                and self._tg_was_bound
            ):
                if self._tg_unbound_since <= 0.0:
                    self._tg_unbound_since = now
                elif (now - self._tg_unbound_since) >= 15.0:
                    self._send_tg_alert(
                        "game_lost",
                        "[АЛЕРТ] Окно игры Rush Royale (WinRR.exe) потеряно или закрылось.",
                    )
            else:
                self._tg_unbound_since = 0.0

        # 3. Capture FPS dropped below 2.0 for >= 20s while active
        cap_fps = float(perf.get("capture_fps", 0.0) or 0.0)
        if (
            getattr(self.recorder, "is_running", False)
            and not getattr(self.recorder, "is_paused", False)
            and not bool(getattr(self.config, "video_capture_disabled", False))
            and target_bound
            and cap_fps < 2.0
        ):
            if self._tg_low_fps_since <= 0.0:
                self._tg_low_fps_since = now
            elif (now - self._tg_low_fps_since) >= 20.0:
                self._send_tg_alert(
                    "low_fps",
                    f"[АЛЕРТ] Захват видео просел ({cap_fps:.1f} FPS).",
                )
        else:
            self._tg_low_fps_since = 0.0

    def _maybe_autoswitch_calibration_profile(self) -> None:
        frame = getattr(self, "latest_raw_frame", None)
        if frame is None or getattr(frame, "size", 0) == 0:
            return
        fh, fw = frame.shape[:2]
        prev_w, prev_h = self._last_calib_frame_dims
        if abs(fw - prev_w) <= 8 and abs(fh - prev_h) <= 8:
            return
        self._last_calib_frame_dims = (fw, fh)
        profiles = getattr(self.config, "calibration_profiles", None)
        matched_key, prof_data = find_matching_calibration_profile(profiles, fw, fh)
        if not matched_key or not isinstance(prof_data, dict):
            return
        if matched_key == self._active_calib_profile_key:
            return
        self._active_calib_profile_key = matched_key
        new_calib = BoardCalibration.from_dict(prof_data)
        self.config.calibration = new_calib
        if hasattr(self.recorder, "detector") and hasattr(self.recorder.detector, "update_calibration"):
            self.recorder.detector.update_calibration(new_calib)
        if hasattr(self, "preview_widget"):
            self.preview_widget.set_calibration(new_calib)
        logger.info("Auto-switched calibration profile to %s for frame %dx%d", matched_key, fw, fh)

    def _update_real_game_pipeline_state(self) -> None:
        """Refresh the pipeline pills and recording panel defensively."""
        try:
            self._update_real_game_pipeline_state_impl()
        except Exception:
            logger.exception("Pipeline state refresh failed; keeping the previous values")

    def _update_real_game_pipeline_state_impl(self) -> None:
        diag = self.recorder.capture.get_diagnostics()
        target_bound = diag.get("target_hwnd", 0) != 0 and diag.get("target_process", "") != "None"
        capture_running = self.recorder.is_running and not self.recorder.is_paused
        calibrated = bool(getattr(self.config, "calibration", None) and getattr(self.config.calibration, "mana_roi", None))
        observing = self.recorder.is_running
        learning = observing and diag.get("fps", 0) > 0
        shadow_active = self.config.current_mode == AssistantMode.SHADOW

        self._set_pill_active(self.pill_connected, target_bound)
        self._set_pill_active(self.pill_capture, capture_running)
        self._set_pill_active(self.pill_calibrated, calibrated)
        self._set_pill_active(self.pill_observing, observing)
        self._set_pill_active(self.pill_learning, learning)
        self._set_pill_active(self.pill_shadow, shadow_active)

        # Target badge chip & Top Bar status (Requirement 11 & 12)
        dur_str = "00:00"
        if self.match_start_time and self.recorder.is_running:
            dur = int(time.time() - self.match_start_time)
            mins, secs = divmod(dur, 60)
            dur_str = f"{mins:02d}:{secs:02d}"

        if self.recorder.is_running:
            if self.recorder.is_paused:
                self.lbl_target_chip.setText("REAL • PAUSED")
                self.lbl_target_chip.setStyleSheet(
                    "font-size: 11px; font-weight: 700; color: #D2A95C; "
                    "background-color: #191D25; border: 1px solid #D2A95C; border-radius: 4px; padding: 3px 8px;"
                )
            else:
                self.lbl_target_chip.setText("REAL • REC")
                self.lbl_target_chip.setStyleSheet(
                    "font-size: 11px; font-weight: 700; color: #D26F6F; "
                    "background-color: #191D25; border: 1px solid #D26F6F; border-radius: 4px; padding: 3px 8px;"
                )
        else:
            self.lbl_target_chip.setText("REAL • OBSERVE")
            self.lbl_target_chip.setStyleSheet(
                "font-size: 11px; font-weight: 700; color: #9FA7B3; "
                "background-color: #191D25; border: 1px solid #252A33; border-radius: 4px; padding: 3px 8px;"
            )

        # In-preview recording badge (Requirement 13)
        self.preview_widget.set_recording_status(
            active=self.recorder.is_running,
            duration_str=dur_str,
            paused=self.recorder.is_paused,
        )

        # Update MATCH tab Recording Panel (Requirement 14 & 15)
        if hasattr(self, "lbl_rec_status"):
            if self.recorder.is_running:
                if self.recorder.is_paused:
                    self.lbl_rec_status.setText("PAUSED")
                    self.lbl_rec_status.setStyleSheet("font-size: 10px; font-weight: 800; color: #D2A95C;")
                else:
                    self.lbl_rec_status.setText("ACTIVE")
                    self.lbl_rec_status.setStyleSheet("font-size: 10px; font-weight: 800; color: #D26F6F;")
            else:
                self.lbl_rec_status.setText("IDLE")
                self.lbl_rec_status.setStyleSheet("font-size: 10px; font-weight: 800; color: #8F98A6;")

            self.lbl_rec_dur.setText(dur_str)
            self.lbl_rec_states.setText(str(self.recorder.states_recorded_count))
            self.lbl_rec_actions.setText(str(self.recorder.actions_recorded_count))
            self.lbl_rec_shots.setText(str(self.recorder.screenshots_saved_count))
            self.lbl_rec_replay.setText(f"{self.config.rolling_buffer_seconds:.0f} sec")
            self.lbl_rec_dbq.setText(str(self.recorder.db_queue_size))
            self.lbl_rec_errors.setText(str(self.recorder.recording_error_count))

            if self.recorder.recording_error_count > 0:
                self.lbl_rec_errors.setStyleSheet("font-size: 11px; font-weight: 800; color: #D2A95C;")  # amber warning
            else:
                self.lbl_rec_errors.setStyleSheet("font-size: 11px; font-weight: 700; color: #E7EAEE;")

    def _set_pill_active(self, label: QLabel, is_active: bool) -> None:
        cls_name = "state-pill-active" if is_active else "state-pill-inactive"
        # unpolish/polish rebuild the whole style of the widget; doing it on
        # every refresh even when nothing changed cost ~1 ms per pill.
        if label.property("class") != cls_name:
            label.setProperty("class", cls_name)
            label.style().unpolish(label)
            label.style().polish(label)
        # Soft neon halo, matching the generated status-pill reference sheet.
        effect = label.graphicsEffect()
        if not isinstance(effect, QGraphicsDropShadowEffect):
            effect = QGraphicsDropShadowEffect(label)
            effect.setOffset(0.0, 0.0)
            effect.setBlurRadius(12.0)
            label.setGraphicsEffect(effect)
        effect.setColor(QColor(63, 189, 123, 190) if is_active else QColor(0, 0, 0, 0))

    def _refresh_observation_statistics(self) -> None:
        try:
            # The dashboard is a live-session view. Reading the database-wide
            # totals here made a fresh, idle window display merges and upgrades
            # from old recordings before the user pressed START.
            if self.recorder.is_running:
                stats = self.recorder.get_live_match_stats()
                actions_recorded = stats.get("actions", 0)
                merges = stats.get("merges", 0)
                upgrades = stats.get("upgrades", 0)
                abilities = stats.get("abilities", 0)
                compared = self.__dict__.get("_shadow_compared_count", 0)
                agreement = self.__dict__.get("_shadow_agreement_count", 0) / compared * 100.0 if compared else 0.0
            else:
                actions_recorded = merges = upgrades = abilities = 0
                agreement = 0.0

            self.lbl_obs_merges.setText(str(merges))
            self.lbl_obs_upgrades.setText(str(upgrades))
            self.lbl_m_actions.setText(str(actions_recorded))
            self.lbl_m_merges.setText(str(merges))
            self.lbl_m_upgrades.setText(str(upgrades))
            self.lbl_m_abilities.setText(str(abilities))
            self.lbl_m_agreement.setText(f"{agreement:.1f}%")
        except Exception as e:
            logger.debug(f"Error refreshing statistics: {e}")

    # ----------------------------------------------------
    # RECORDER THREAD WORKER CALLBACKS -> SLOTS
    # ----------------------------------------------------
    def _on_recorder_frame(self, state: GameState, frame: np.ndarray, fps: float) -> None:
        """Hand the newest frame to the GUI thread without queueing a backlog.

        One signal per captured frame meant that a slow GUI thread (1080p paint
        plus table updates) accumulated every 1080p frame in Qt's queue - tens
        of MB per second and an ever-growing delay between capture and display.
        Only the newest frame is worth painting, so it is stored and a single
        `frame_ready` token is queued.
        """
        with self._frame_lock:
            self._pending_frame = (state, frame, fps)
            if self._frame_delivery_scheduled:
                return
            self._frame_delivery_scheduled = True
        self.frame_ready.emit()

    @pyqtSlot()
    def _handle_frame_ready(self) -> None:
        with self._frame_lock:
            self._frame_delivery_scheduled = False
            pending = self._pending_frame
            self._pending_frame = None
        if pending is None:
            return
        state, frame, fps = pending
        self._handle_frame(state, frame, fps)

    def _on_recorder_action(self, action: ActionRecord) -> None:
        self.action_received.emit(action)

    def _on_recorder_shadow(self, comp: ShadowComparison) -> None:
        self.shadow_received.emit(comp)

    def _on_recorder_shadow_state(
        self,
        explanation: Optional[ShadowExplanation],
        status: str,
        recommendations: Optional[List[Any]] = None,
    ) -> None:
        self.shadow_state_received.emit(explanation, status, list(recommendations or []))

    @pyqtSlot(object, object, float)
    def _handle_frame(self, state: GameState, frame: np.ndarray, fps: float) -> None:
        """Apply a captured frame without letting one bad UI update kill Qt."""
        try:
            self._handle_frame_impl(state, frame, fps)
        except Exception:
            logger.exception("Frame UI update failed; continuing with the next frame")

    @staticmethod
    def _set_metric(label: QLabel, text: str, *, known: bool) -> None:
        """Write a metric label, re-polishing only when its class changes.

        The six HUD metrics used to call unpolish/polish on EVERY vision frame,
        which rebuilds each label's style even when nothing about it changed.
        """
        cls_name = "metric-value" if known else "metric-unknown"
        if label.text() != text:
            label.setText(text)
        if label.property("class") != cls_name:
            label.setProperty("class", cls_name)
            label.style().unpolish(label)
            label.style().polish(label)

    def _handle_frame_impl(self, state: GameState, frame: np.ndarray, fps: float) -> None:
        self.latest_game_state = state

        # Observe hero cooldown & deck upgrade progression before HUD/AI consumption
        try:
            hero_cd_min = float(getattr(self.config, "hero_min_cooldown_sec", 15.0) or 15.0)
            if getattr(self, "_hero_tracker", None) is not None:
                self._hero_tracker.observe(state, min_cooldown_sec=hero_cd_min)
            if getattr(self, "_upgrade_tracker", None) is not None:
                det = getattr(getattr(self, "recorder", None), "detector", None)
                calib = getattr(det, "calib", None) or getattr(self.config, "calibration", None)
                vp = getattr(det, "last_viewport", None)
                self._upgrade_tracker.observe(state, frame=frame, viewport_offset=vp, calib=calib)
        except Exception:
            logger.debug("Combat tracker observe failed", exc_info=True)

        # STRICT ZERO FALSE DATA RULE
        wave_is_clock = isinstance(state.wave, str) and ":" in state.wave
        if state.wave is not None and not wave_is_clock:
            wave_text = str(int(state.wave)) if isinstance(state.wave, float) and state.wave.is_integer() else str(state.wave)
            total = getattr(state, "wave_total", None)
            if total:
                wave_text = f"{wave_text} / {int(total)}"
            self._set_metric(self.lbl_wave, wave_text, known=True)
        else:
            self._set_metric(self.lbl_wave, "UNKNOWN", known=False)

        if state.mana is not None:
            self._set_metric(self.lbl_mana, str(state.mana), known=True)
        else:
            self._set_metric(self.lbl_mana, "UNKNOWN", known=False)

        timer_text = str(getattr(state, "time_left", "") or "").lstrip(".").strip()
        if timer_text:
            self._set_metric(self.lbl_timer, timer_text, known=True)
        else:
            self._set_metric(self.lbl_timer, "UNKNOWN", known=False)

        if getattr(state, "damage_rate", None) is not None:
            dr = float(state.damage_rate)
            if dr >= 1_000_000:
                dps_str = f"{dr / 1_000_000:.1f}M"
            elif dr >= 1_000:
                dps_str = f"{dr / 1_000:.0f}K"
            else:
                dps_str = f"{dr:.0f}"
            self._set_metric(self.lbl_dps, dps_str, known=True)
        elif getattr(state, "pawn_damage", None):
            tot = sum(float(v) for v in state.pawn_damage.values())
            if tot > 0:
                if tot >= 1_000_000:
                    dps_str = f"{tot / 1_000_000:.1f}M"
                elif tot >= 1_000:
                    dps_str = f"{tot / 1_000:.0f}K"
                else:
                    dps_str = f"{tot:.0f}"
                self._set_metric(self.lbl_dps, dps_str, known=True)
            else:
                self._set_metric(self.lbl_dps, "0", known=True)
        else:
            self._set_metric(self.lbl_dps, "UNKNOWN", known=False)

        if hasattr(self, "lbl_obs_dps"):
            if getattr(state, "damage_rate", None) is not None:
                hits = int(getattr(state, "damage_rate_hits", 0) or 0)
                self.lbl_obs_dps.setText(f"{state.damage_rate:,.0f} / с ({hits} хитов)")
            else:
                self.lbl_obs_dps.setText("—")

        if hasattr(self, "lbl_obs_enemy_hp"):
            if getattr(state, "enemy_hp_total", None) is not None:
                vis = int(getattr(state, "enemy_hp_visible", 0) or 0)
                dmg = float(getattr(state, "enemy_hp_damage", 0.0) or 0.0)
                self.lbl_obs_enemy_hp.setText(f"{state.enemy_hp_total:,.0f} ({vis} на поле, урон: {dmg:,.0f})")
            else:
                self.lbl_obs_enemy_hp.setText("—")

        # The memory source can report a board with a different grid from the
        # 3x5 default; showing a hard-coded "/ 15" then lied about the capacity.
        total_cells = int(getattr(state.board, "total_cells", 15) or 15)
        self.lbl_board.setText(f"{state.occupied_cells_count} / {total_cells}")
        if bool(getattr(state, "danger_known", False)):
            danger = state.danger_level if state.danger_level is not None else 0.0
            self._set_metric(self.lbl_danger, f"{int(danger * 100)}%", known=True)
        else:
            # The enemy track was never evaluated: 0 % would claim "no danger"
            # for a value nobody measured.
            self._set_metric(self.lbl_danger, "UNKNOWN", known=False)

        hero_name = state.hero if (state.hero and state.hero != "UNKNOWN") else ""
        if getattr(state, "hero_ability_ready", None) is True:
            hero_str = f"{hero_name} READY" if hero_name else "READY"
            self._set_metric(self.lbl_hero, hero_str, known=True)
        elif getattr(state, "my_hero_cooldown_sec", None) is not None:
            cd = int(state.my_hero_cooldown_sec)
            hero_str = f"{hero_name} {cd}s".strip()
            self._set_metric(self.lbl_hero, hero_str, known=True)
        elif hero_name:
            self._set_metric(self.lbl_hero, hero_name, known=True)
        else:
            self._set_metric(self.lbl_hero, "UNKNOWN", known=False)

        if hasattr(self, "lbl_opp_mana"):
            opp_m = getattr(state, "opponent_mana", None)
            if opp_m is not None:
                self._set_metric(self.lbl_opp_mana, str(opp_m), known=True)
            else:
                self._set_metric(self.lbl_opp_mana, "—", known=False)

        if hasattr(self, "lbl_opp_hero"):
            opp_ready = getattr(state, "opponent_hero_ready", None)
            opp_cd = getattr(state, "opponent_hero_cooldown_sec", None)
            if opp_ready is True:
                self._set_metric(self.lbl_opp_hero, "READY", known=True)
            elif opp_cd is not None:
                self._set_metric(self.lbl_opp_hero, f"{int(opp_cd)}s", known=True)
            else:
                self._set_metric(self.lbl_opp_hero, "—", known=False)

        if state.overall_confidence > 0:
            self._set_metric(
                self.lbl_conf, f"{int(state.overall_confidence * 100)}%", known=True
            )
        else:
            self._set_metric(self.lbl_conf, "UNKNOWN", known=False)

        # Shadow AI recommendations card
        exp = self._last_explanation
        if exp:
            self.lbl_rec_action.setText(f"BEST MOVE:\n  {exp.best_action or 'N/A'}")
            confidence_state = exp.confidence_state.value if exp.confidence_state else "UNKNOWN"
            self.lbl_rec_conf.setText(f"Confidence: {exp.confidence_pct}% ({confidence_state})")
            if exp.why_points:
                self.lbl_rec_why.setText("Why:\n" + "\n".join(f"  {pt}" for pt in exp.why_points))
            else:
                self.lbl_rec_why.setText("Why:\n  + Tactical standard move")
            if exp.alternatives:
                self.lbl_rec_alts.setText(
                    "Alternatives:\n" + "\n".join(f"  - {a['action']} ({a['score']})" for a in exp.alternatives)
                )
            else:
                self.lbl_rec_alts.setText("Alternatives:\n  - None evaluated")
        else:
            known_units = sum(cell.occupied and cell.is_known for cell in state.board.cells)
            occupied_units = sum(cell.occupied for cell in state.board.cells)
            ai_status = self._last_shadow_status
            if ai_status == "WAITING FOR VERIFIED UNITS":
                status_text = f"Recognizing units: {known_units}/{occupied_units} verified"
                reason_text = "Need at least half of occupied cells recognized before advice."
            elif ai_status == "WAITING FOR VALID STATE":
                status_text = "Waiting for a stable game state"
                reason_text = "The panel will update when the board and HUD are stable."
            else:
                status_text = "No safe move is available"
                reason_text = "The assistant did not invent a recommendation."
            self.lbl_rec_action.setText(f"SHADOW AI:\n  {status_text}")
            self.lbl_rec_conf.setText(f"Status: {ai_status}")
            self.lbl_rec_why.setText(f"Why:\n  {reason_text}")
            self.lbl_rec_alts.setText("Alternatives:\n  - Waiting for verified data")

        # Update Unit Detector Inspect Table
        if (
            hasattr(self, "table_unit_inspect")
            and state.frame_id != self._last_inspect_frame_id
        ):
            self._last_inspect_frame_id = state.frame_id
            detections = list(state.unit_detections or [])
            for i, det in enumerate(detections[: self.table_unit_inspect.rowCount()]):
                self.table_unit_inspect.setItem(i, 0, QTableWidgetItem(det.cell or "?"))
                self.table_unit_inspect.setItem(i, 1, QTableWidgetItem(det.unit))
                self.table_unit_inspect.setItem(i, 2, QTableWidgetItem(f"R{det.rank}" if det.rank > 0 else "-"))
                self.table_unit_inspect.setItem(i, 3, QTableWidgetItem(f"U{det.upgrade}"))
                self.table_unit_inspect.setItem(i, 4, QTableWidgetItem(f"{int(det.confidence * 100)}%"))
                asset_short = os.path.basename(det.reference_asset) if det.reference_asset else "None"
                self.table_unit_inspect.setItem(i, 5, QTableWidgetItem(asset_short))
                self.table_unit_inspect.setItem(i, 6, QTableWidgetItem(det.match_method))
                self.table_unit_inspect.setItem(i, 7, QTableWidgetItem(det.library_version))
                # The compact table shows the five useful fields; retain the
                # hidden matcher details in a readable tooltip for inspection.
                self.table_unit_inspect.item(i, 0).setToolTip(
                    f"Asset: {asset_short}\nMethod: {det.match_method}\nLibrary: {det.library_version}"
                )
            # Rows left over from the previous frame kept showing units that
            # were no longer on the board (fewer detections, memory source
            # disconnected, empty CV result).
            for i in range(len(detections), self._last_inspect_count):
                for column in range(self.table_unit_inspect.columnCount()):
                    self.table_unit_inspect.setItem(i, column, QTableWidgetItem(""))
            self._last_inspect_count = min(
                len(detections), self.table_unit_inspect.rowCount()
            )

        # Update in-game overlay with fresh live state on every frame
        if hasattr(self, "in_game_overlay"):
            target_hwnd = self._get_target_hwnd()
            calib = getattr(getattr(self, "recorder", None), "detector", None)
            calib = getattr(calib, "calib", None) or getattr(self.config, "calibration", None)
            viewport = getattr(getattr(getattr(self, "recorder", None), "detector", None), "last_viewport", None)
            top_rec = self._last_recommendations[0] if getattr(self, "_last_recommendations", None) else None
            self.in_game_overlay.update_tactical(
                recommendation=top_rec,
                state=state,
                calib=calib,
                target_hwnd=target_hwnd,
                viewport_offset=viewport,
                recommendations=getattr(self, "_last_recommendations", None),
            )

    @pyqtSlot(object)
    def _handle_action(self, action: ActionRecord) -> None:
        """Render an action event without allowing a malformed event to kill Qt."""
        try:
            self._handle_action_impl(action)
        except Exception:
            logger.exception("Action UI update failed; continuing with the next event")

    def _handle_action_impl(self, action: ActionRecord) -> None:
        m_timer = getattr(action, "match_minute_str", "") or ""
        if not m_timer:
            m_timer = time.strftime("%H:%M:%S", time.localtime(action.timestamp))
        item_text = f"[{m_timer}] {action.action.value}"
        if action.source_cell and action.target_cell:
            item_text += f" {action.source_cell} -> {action.target_cell}"
        elif action.target_cell:
            item_text += f" {action.target_cell}"
        if action.unit_type:
            item_text += f" ({action.unit_type})"
        mana_val = getattr(action, "mana_before", None)
        occ = getattr(action, "board_occupied_before", 0)
        tot = getattr(action, "board_total_cells", 15) or 15
        pct = getattr(action, "board_occupancy_pct", 0.0)
        if mana_val is not None:
            item_text += f" | M:{mana_val}"
        if occ or pct:
            item_text += f" | {occ}/{tot} ({pct:.0f}%)"

        item = QListWidgetItem(item_text)
        self.list_actions.insertItem(0, item)
        if self.list_actions.count() > 100:
            self.list_actions.takeItem(self.list_actions.count() - 1)
        self.last_event_text = item_text
        self.lbl_obs_last_event.setText(item_text[:24])
        self._refresh_observation_statistics()
        shell = getattr(self, "hybrid_shell", None)
        if shell is not None and hasattr(shell, "bridge"):
            ev_kind = "summon" if "summon" in action.action.value.lower() else "merge"
            shell.bridge.push_feed_event(item_text, "", ev_kind, "Игрок")

    @pyqtSlot(object)
    def _handle_shadow(self, comp: ShadowComparison) -> None:
        """Render Shadow AI comparison defensively."""
        try:
            self._handle_shadow_impl(comp)
        except Exception:
            logger.exception("Shadow UI update failed; continuing with the next event")

    def _handle_shadow_impl(self, comp: ShadowComparison) -> None:
        if comp.explanation is not None:
            self._last_explanation = comp.explanation
        self._shadow_compared_count += 1
        if comp.concordance:
            self._shadow_agreement_count += 1
        self.lbl_player_move.setText(f"Player: {comp.player_action_detail or 'Unknown'}")
        agreed_str = "YES" if comp.concordance else "NO"
        self.lbl_ai_match.setText(f"AI Match: {agreed_str}")
        self.lbl_ai_match.setStyleSheet("color: #D7D0DB; font-weight: 700;" if comp.concordance else "color: #8C858F; font-weight: 700;")
        if comp.power_difference is None:
            self.lbl_power_diff.setText("Heuristic score difference: N/A")
        else:
            diff_sign = "+" if comp.power_difference >= 0 else ""
            self.lbl_power_diff.setText(f"Heuristic score difference: {diff_sign}{comp.power_difference:.1f}")
        self._refresh_observation_statistics()

    @pyqtSlot(object, str, object)
    def _handle_shadow_state(
        self,
        explanation: Optional[ShadowExplanation],
        status: str,
        recommendations: Optional[List[Any]] = None,
    ) -> None:
        """Receives a complete Shadow AI snapshot on the UI thread."""
        try:
            self._handle_shadow_state_impl(explanation, status, recommendations)
        except Exception as e:
            logger.exception("Shadow state UI update failed: %s", e)

    def _handle_shadow_state_impl(
        self,
        explanation: Optional[ShadowExplanation],
        status: str,
        recommendations: Optional[List[Any]] = None,
    ) -> None:
        self._last_explanation = explanation
        self._last_shadow_status = status or "WAITING FOR VALID STATE"
        # The rows arrive WITH the snapshot.  Reading
        # `recorder.shadow_ai.last_recommendations` here described a different
        # AI cycle than `explanation` (and the worker could replace the list
        # mid-read): the card and the executed move disagreed.
        recs = list(recommendations or [])
        # Do not suggest Scrapper/Dragon eat moves when the board still has free space.
        if recs and self.latest_game_state and getattr(self.latest_game_state, "board", None):
            b_cells = getattr(self.latest_game_state.board, "cells", []) or []
            occ = sum(1 for c in b_cells if not getattr(c, "is_empty", True))
            free = getattr(self.latest_game_state, "free_cells_count", 15 - occ)
            if occ < 15 or free > 0:
                recs = [r for r in recs if not self._is_scrapper_consume_rec(r)]
        if not recs and self.latest_game_state and getattr(self.latest_game_state, "board", None):
            try:
                board_rec, _ = self._find_standard_board_merge(
                    self.latest_game_state, self._get_target_hwnd()
                )
                if board_rec:
                    recs = [board_rec]
            except Exception:
                pass
        self._last_recommendations = recs
        top_rec = recs[0] if recs else None
        self.preview_widget.set_active_recommendation(top_rec)

        # Update in-game transparent HUD overlay directly over the game window
        if hasattr(self, "in_game_overlay"):
            target_hwnd = self._get_target_hwnd()
            calib = getattr(getattr(self, "recorder", None), "detector", None)
            calib = getattr(calib, "calib", None) or getattr(self.config, "calibration", None)
            viewport = getattr(getattr(getattr(self, "recorder", None), "detector", None), "last_viewport", None)
            self.in_game_overlay.update_tactical(
                recommendation=top_rec,
                state=self.latest_game_state,
                calib=calib,
                target_hwnd=target_hwnd,
                viewport_offset=viewport,
                recommendations=recs,
            )

        # Automated Action Execution (when enabled by user in AUTO mode)
        if (
            hasattr(self, "auto_controller")
            and self.auto_controller.enabled
            and getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO
            and self.latest_game_state is not None
            and hasattr(self, "recorder")
            and self.recorder.is_running
            and not self.recorder.is_paused
            and getattr(self, "_stop_thread", None) is None
        ):
            target_hwnd = self._get_target_hwnd()
            calib = getattr(self.recorder.detector, "calib", None) or getattr(self.config, "calibration", None)
            viewport_offset = getattr(self.recorder.detector, "last_viewport", None)

            # Check Auto-Summon: the checkbox is the switch.  `is_rec_summon`
            # used to override it, so an explicit SUMMON row kept clicking the
            # spawn button after the user had turned auto-summon OFF.
            auto_summon_checked = bool(
                getattr(self, "chk_auto_summon", None) is not None
                and self.chk_auto_summon.isChecked()
            )

            occupied_count = getattr(self.latest_game_state, "occupied_cells_count", 0)
            if occupied_count == 0 and hasattr(self.latest_game_state, "board") and self.latest_game_state.board:
                occupied_count = sum(1 for c in self.latest_game_state.board.cells if getattr(c, "occupied", False))

            recommendations = recs

            action_executed = False
            live_frame = getattr(self, "latest_raw_frame", None)
            now_mono_pre = time.monotonic()

            # Priority -1: Match Modifier Selection ('Выберите модификатор:')
            if (
                getattr(self.config, "auto_modifier_enabled", True)
                and live_frame is not None
                and (now_mono_pre - float(getattr(self, "_last_modifier_pick_time", 0.0) or 0.0)) >= 2.0
            ):
                try:
                    from ai.modifier_advisor import choose_best_modifier

                    mod_res = choose_best_modifier(live_frame, viewport_offset=viewport_offset)
                    if mod_res.detected:
                        picked = self.auto_controller.execute_roi_click_async(
                            mod_res.roi,
                            target_hwnd,
                            action_name=f"pick_modifier_{mod_res.best_side}",
                            viewport_offset=viewport_offset,
                        )
                        if picked:
                            self._last_modifier_pick_time = now_mono_pre
                            self.last_event_text = f"Баф ({mod_res.best_side})..."
                            self.lbl_obs_last_event.setText("Баф...")
                            return
                except Exception:
                    logger.debug("Modifier advisor failed", exc_info=True)

            # Priority -0.5: Emergency Boss-Strike Dodge (Warlock meteor / Assassin strike / Curse)
            if (
                not action_executed
                and bool(getattr(self.config, "in_game_overlay_dodge_helper", True))
                and getattr(self.latest_game_state, "targeted_cells", None)
            ):
                try:
                    from game.combat_tracker import find_emergency_dodge_move
                    from ai.recommendation_engine import ActionRecommendation

                    dodge = find_emergency_dodge_move(self.latest_game_state)
                    if dodge:
                        d_src, d_tgt, d_kind, d_reason = dodge
                        c_src = (
                            self.latest_game_state.board.get_cell_by_label(d_src)
                            if getattr(self.latest_game_state, "board", None)
                            else None
                        )
                        dodge_rec = ActionRecommendation(
                            rank_order=0,
                            action_type=PlayerActionType.MERGE,
                            unit_type=str(getattr(c_src, "unit_type", "") or ""),
                            source_cell=d_src,
                            target_cell=d_tgt,
                            rank=int(getattr(c_src, "rank", 1) or 1),
                            reason=d_reason,
                            why_points=[d_reason],
                            confidence_pct=99,
                            confidence_state=None,
                            merge_kind=d_kind,
                        )
                        ok_dodge, _why_dodge = self.auto_controller.can_merge(
                            state=self.latest_game_state,
                            recommendation=dodge_rec,
                            target_hwnd=target_hwnd,
                            ignore_cooldown=True,
                            ignore_stability=True,
                        )
                        if ok_dodge:
                            if hasattr(self, "in_game_overlay"):
                                self.in_game_overlay.update_tactical(
                                    recommendation=dodge_rec,
                                    state=self.latest_game_state,
                                    calib=calib,
                                    target_hwnd=target_hwnd,
                                    viewport_offset=viewport_offset,
                                )
                            if hasattr(self, "preview_widget"):
                                self.preview_widget.set_active_recommendation(dodge_rec)
                            merged = self.auto_controller.execute_merge_async(
                                source_cell=d_src,
                                target_cell=d_tgt,
                                target_hwnd=target_hwnd,
                                calib=calib,
                                viewport_offset=viewport_offset,
                            )
                            if merged:
                                logger.info("Auto-Controller executing EMERGENCY DODGE: %s -> %s (%s)", d_src, d_tgt, d_reason)
                                self.last_event_text = f"Уворот {d_src} -> {d_tgt}!"
                                self.lbl_obs_last_event.setText(f"Уворот {d_src}->{d_tgt}")
                                return
                except Exception:
                    logger.debug("Emergency dodge step failed", exc_info=True)

            # Priority 0: abilities.  They are independent of merging, so a
            # ready hero/spell fires even while the board is being merged.  One
            # click per tick because `is_executing` is shared with merge and
            # summon; the next AI tick (100 ms) presses the other one.  A `None`
            # readiness is "not measured" and never becomes a blind click.
            auto_hero_checked = bool(
                getattr(self, "chk_auto_hero_ability", None) is not None
                and self.chk_auto_hero_ability.isChecked()
            )
            auto_spell_checked = bool(
                getattr(self, "chk_auto_battle_spell", None) is not None
                and self.chk_auto_battle_spell.isChecked()
            )
            if (
                auto_hero_checked
                and getattr(self.latest_game_state, "hero_ability_ready", None) is True
            ):
                hero_cd_min = float(getattr(self.config, "hero_min_cooldown_sec", 15.0) or 15.0)
                hero_mode = str(getattr(self.config, "hero_trigger_mode", "always") or "always")
                self.auto_controller.hero_ability_cooldown_seconds = hero_cd_min
                tracker_ok = True
                if getattr(self, "_hero_tracker", None) is not None:
                    tracker_ok, _ = self._hero_tracker.can_trigger(
                        self.latest_game_state,
                        trigger_mode=hero_mode,
                        now=now_mono_pre,
                        min_cooldown_sec=hero_cd_min,
                    )
                ok, _why = (
                    self.auto_controller.can_press_hero_ability(
                        self.latest_game_state, target_hwnd
                    )
                    if tracker_ok
                    else (False, "tracker guard")
                )
                if ok and self.auto_controller.execute_hero_ability_async(
                    target_hwnd=target_hwnd,
                    calib=calib,
                    viewport_offset=viewport_offset,
                ):
                    if getattr(self, "_hero_tracker", None) is not None:
                        self._hero_tracker.record_press(now=now_mono_pre, min_cooldown_sec=hero_cd_min)
                    self.last_event_text = "Способность героя..."
                    self.lbl_obs_last_event.setText("Герой...")
                    return
            if (
                auto_spell_checked
                and getattr(self.latest_game_state, "battle_spell_ready", None) is True
            ):
                spell_thresh = int(getattr(self.config, "spell_threat_threshold_pct", 0) or 0)
                danger_known = bool(getattr(self.latest_game_state, "danger_known", False))
                danger_pct_val = float(getattr(self.latest_game_state, "danger_level", 0.0) or 0.0) * 100.0
                boss_sec = getattr(self.latest_game_state, "boss_timer_sec", None)
                spell_allowed = (
                    spell_thresh <= 0
                    or not danger_known
                    or danger_pct_val >= float(spell_thresh)
                    or (boss_sec is not None and float(boss_sec) <= 5.0)
                )
                ok, _why = (
                    self.auto_controller.can_press_battle_spell(
                        self.latest_game_state, target_hwnd
                    )
                    if spell_allowed
                    else (False, "threat below threshold")
                )
                if ok and self.auto_controller.execute_battle_spell_async(
                    target_hwnd=target_hwnd,
                    calib=calib,
                    viewport_offset=viewport_offset,
                ):
                    self.last_event_text = "Боевое заклинание..."
                    self.lbl_obs_last_event.setText("Заклинание...")
                    return

            # Priority 1: Shaman boost merge across all recommendations.
            # Shaman upgrades partner rank in Co-op or downgrades opponent in PvP.
            # We scan all recommendations for Shaman pairs to execute immediately.
            shaman_candidates = [
                r
                for r in recommendations
                if (getattr(r, "unit_type", "") or "").lower() == "shaman"
                and self._is_merge_rec(r)
                and not self._is_scrapper_consume_rec(r)
            ]
            if shaman_candidates:
                shaman_rec, shaman_reason = self._first_legal_merge(
                    shaman_candidates,
                    target_hwnd,
                )
                if shaman_rec:
                    logger.info(
                        f"Auto-Merge executing Shaman boost: "
                        f"{shaman_rec.source_cell} -> {shaman_rec.target_cell}"
                    )
                    merged = self.auto_controller.execute_merge_async(
                        source_cell=shaman_rec.source_cell,
                        target_cell=shaman_rec.target_cell,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    if merged:
                        action_executed = True
                elif shaman_reason:
                    # Silent rejections made "why is it so slow?" impossible to
                    # answer from the log: only successes were ever written.
                    self._log_merge_rejection(shaman_reason)

            # Priority 1.5: Emergency Economy (Priestess).
            # When starved for mana or summoning is blocked on a sparse board,
            # merge Priestess to generate immediate +150/+300 burst mana.
            if not action_executed:
                priestess_candidates = [
                    r
                    for r in recommendations
                    if (getattr(r, "unit_type", "") or "").lower() == "priestess"
                    and self._is_merge_rec(r)
                    and not self._is_scrapper_consume_rec(r)
                ]
                if priestess_candidates:
                    mana = getattr(self.latest_game_state, "mana", None)
                    cost = getattr(self.latest_game_state, "summon_cost", None) or 100
                    can_s_check = True
                    if auto_summon_checked:
                        can_s_check, _ = self.auto_controller.can_summon(
                            state=self.latest_game_state,
                            target_hwnd=target_hwnd,
                        )
                    if (mana is not None and mana < cost) or (occupied_count < 11 and not can_s_check):
                        p_rec, p_reason = self._first_legal_merge(
                            priestess_candidates,
                            target_hwnd,
                        )
                        if p_rec:
                            logger.info(
                                f"Auto-Merge executing Priestess economy recovery: "
                                f"{p_rec.source_cell} -> {p_rec.target_cell}"
                            )
                            merged = self.auto_controller.execute_merge_async(
                                source_cell=p_rec.source_cell,
                                target_cell=p_rec.target_cell,
                                target_hwnd=target_hwnd,
                                calib=calib,
                                viewport_offset=viewport_offset,
                            )
                            if merged:
                                action_executed = True
                        elif p_reason:
                            self._log_merge_rejection(p_reason)

            # Priority 2: Board filling (< 11 pawns) -> prioritize summoning to maintain DPS
            if not action_executed and occupied_count < 11:
                if auto_summon_checked:
                    can_s, s_reason = self.auto_controller.can_summon(
                        state=self.latest_game_state,
                        target_hwnd=target_hwnd,
                    )
                    if can_s:
                        logger.info(
                            f"Auto-controller prioritizing board filling summon (occupied={occupied_count}, mana={self.latest_game_state.mana})"
                        )
                        summoned = self.auto_controller.execute_summon_async(
                            target_hwnd=target_hwnd,
                            calib=calib,
                            viewport_offset=viewport_offset,
                            mana=self.latest_game_state.mana,
                        )
                        if summoned:
                            self.last_event_text = "Призыв пешки..."
                            self.lbl_obs_last_event.setText("Призыв...")
                            action_executed = True

            # Priority 3: When board is well populated (>= 11 pawns) OR summon was unviable, execute legal merges
            merge_candidates = [
                r for r in recommendations
                if self._is_merge_rec(r) and not self._is_scrapper_consume_rec(r) and not self._involves_scrapper(r)
            ]
            if not action_executed and merge_candidates:
                merge_rec, merge_reason = self._first_legal_merge(
                    merge_candidates,
                    target_hwnd,
                )
                if merge_rec:
                    logger.info(
                        f"Auto-Merge executing recommendation: {merge_rec.source_cell} -> "
                        f"{merge_rec.target_cell} ({merge_rec.confidence_pct}%)"
                    )
                    merged = self.auto_controller.execute_merge_async(
                        source_cell=merge_rec.source_cell,
                        target_cell=merge_rec.target_cell,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    if merged:
                        action_executed = True
                elif merge_reason:
                    self._log_merge_rejection(merge_reason)

            # Fallback for Priority 3: if top recommendations didn't yield an executable standard merge,
            # dynamically scan the board for any legal standard merge to ensure pawns can be merged
            # and prevent candidate starvation by other actions.
            if not action_executed:
                board_rec, board_reason = self._find_standard_board_merge(
                    self.latest_game_state,
                    target_hwnd,
                )
                if board_rec:
                    logger.info(
                        f"Auto-Merge executing board scan merge: {board_rec.source_cell} -> "
                        f"{board_rec.target_cell} ({board_rec.reason})"
                    )
                    if hasattr(self, "in_game_overlay"):
                        self.in_game_overlay.update_tactical(
                            recommendation=board_rec,
                            state=self.latest_game_state,
                            calib=calib,
                            target_hwnd=target_hwnd,
                            viewport_offset=viewport_offset,
                        )
                    if hasattr(self, "preview_widget"):
                        self.preview_widget.set_active_recommendation(board_rec)
                    merged = self.auto_controller.execute_merge_async(
                        source_cell=board_rec.source_cell,
                        target_cell=board_rec.target_cell,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    if merged:
                        action_executed = True
                elif board_reason and not merge_candidates:
                    self._log_merge_rejection(board_reason)

            # Priority 3.4: Dragon (Flicker) corner swap: if a strong Genie (R>=2) is in a corner
            # while the dragon is in the center, swap them so Genie joins the combat center.
            now_mono = time.monotonic()
            last_swap_time = getattr(self, "_last_dragon_swap_time", 0.0)
            if not action_executed and (now_mono - last_swap_time) >= 3.5:
                swap_move = self._find_dragon_corner_swap(self.latest_game_state)
                if swap_move:
                    src_lbl, tgt_lbl, desc = swap_move
                    logger.info(f"Auto-Merge executing dragon corner swap: {src_lbl} -> {tgt_lbl} ({desc})")
                    swapped = self.auto_controller.execute_merge_async(
                        source_cell=src_lbl,
                        target_cell=tgt_lbl,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    if swapped:
                        self._last_dragon_swap_time = now_mono
                        self._last_dragon_swap_pair = (src_lbl, tgt_lbl)
                        self.last_event_text = "Дракончик: перемещение Джинна..."
                        self.lbl_obs_last_event.setText("Свап...")
                        action_executed = True

            # Priority 3.5: Emergency Scrapper / Dragon ("дракончик" / "утильщик") deadlock board clearance.
            # Triggers when the board is completely FULL (15/15 occupied, 0 free cells)
            # sustained for at least 3.0s, with a 10.0s global cooldown between consume actions.
            now_mono = time.monotonic()
            free_cells = getattr(self.latest_game_state, "free_cells_count", 15 - occupied_count)
            board = getattr(self.latest_game_state, "board", None)
            cells = getattr(board, "cells", []) if board else []
            known_occupied = sum(
                1 for c in cells
                if not getattr(c, "is_empty", True) and str(getattr(c, "unit_type", "")).upper() not in ("", "EMPTY", "NONE", "UNKNOWN", "?")
            )
            is_full_board = (occupied_count >= 15) and (free_cells <= 0) and (known_occupied >= 14)

            if is_full_board:
                if getattr(self, "_board_full_since", None) is None:
                    self._board_full_since = now_mono
            else:
                self._board_full_since = None

            last_deadlock_time = getattr(self, "_last_deadlock_time", 0.0)
            deadlock_cooldown_ok = (now_mono - last_deadlock_time) >= 10.0
            board_stuck_long_enough = (
                self._board_full_since is not None
                and (now_mono - self._board_full_since) >= 3.0
            )
            ENABLE_SCRAPPER_DEADLOCK = deadlock_cooldown_ok and board_stuck_long_enough

            if ENABLE_SCRAPPER_DEADLOCK and not action_executed and is_full_board:
                # 1. First check if any recommendation was a scrapper consume
                scrapper_recs = [
                    r
                    for r in recommendations
                    if self._is_merge_rec(r) and self._is_scrapper_consume_rec(r)
                ]
                if scrapper_recs:
                    s_rec, s_reason = self._first_legal_merge(scrapper_recs, target_hwnd)
                    if s_rec:
                        src_c = s_rec.source_cell
                        tgt_c = s_rec.target_cell
                        u_src = unit_slug(self._get_unit_at_cell(src_c))
                        u_tgt = unit_slug(self._get_unit_at_cell(tgt_c))
                        # For clearance, pawns are fed INTO scrapper/dragon (drag food -> scrapper)
                        if u_src in ("scrapper", "herodragon", "dragon", "pawnherodragon") and u_tgt not in ("scrapper", "herodragon", "dragon", "pawnherodragon"):
                            src_c, tgt_c = tgt_c, src_c
                        logger.info(
                            f"Auto-Merge executing Scrapper deadlock clearance (rec): "
                            f"{src_c} -> {tgt_c}"
                        )
                        # Immediately update overlay so arrow points from food into scrapper/dragon
                        if hasattr(self, "in_game_overlay"):
                            from ai.recommendation_engine import ActionRecommendation
                            s_overlay_rec = ActionRecommendation(
                                rank_order=s_rec.rank_order,
                                action_type=s_rec.action_type,
                                unit_type=s_rec.unit_type,
                                source_cell=src_c,
                                target_cell=tgt_c,
                                rank=s_rec.rank,
                                reason=s_rec.reason,
                                why_points=s_rec.why_points,
                                confidence_pct=s_rec.confidence_pct,
                                confidence_state=s_rec.confidence_state,
                                merge_kind=getattr(s_rec, "merge_kind", "scrapper_consume"),
                            )
                            self.in_game_overlay.update_tactical(
                                recommendation=s_overlay_rec,
                                state=self.latest_game_state,
                                calib=calib,
                                target_hwnd=target_hwnd,
                                viewport_offset=viewport_offset,
                            )
                        if hasattr(self, "preview_widget"):
                            self.preview_widget.set_active_recommendation(s_rec)
                        merged = self.auto_controller.execute_merge_async(
                            source_cell=src_c,
                            target_cell=tgt_c,
                            target_hwnd=target_hwnd,
                            calib=calib,
                            viewport_offset=viewport_offset,
                        )
                        if merged:
                            self._last_deadlock_pair = (src_c, tgt_c)
                            self._last_deadlock_time = time.monotonic()
                            self.last_event_text = "Очистка поля (Утильщик)..."
                            self.lbl_obs_last_event.setText("Утильщик...")
                            action_executed = True
                    elif s_reason:
                        self._log_merge_rejection(s_reason)

                # 2. If no scrapper recommendation could execute, dynamically search for a deadlock move
                if not action_executed:
                    deadlock_move = self._find_scrapper_deadlock_move(self.latest_game_state)
                    if deadlock_move:
                        src_lbl, tgt_lbl, desc = deadlock_move
                        from ai.recommendation_engine import ActionRecommendation
                        rec = ActionRecommendation(
                            rank_order=1,
                            action_type=PlayerActionType.MERGE,
                            unit_type="scrapper",
                            source_cell=src_lbl,
                            target_cell=tgt_lbl,
                            rank=1,
                            reason=desc,
                            why_points=["Emergency Scrapper board clearance"],
                            confidence_pct=max(80, self.auto_controller.min_confidence_pct),
                            confidence_state=None,
                            merge_kind="dragon_consume" if "Dragon consume" in desc else "scrapper_consume",
                        )
                        # Immediately update tactical overlay and preview so arrow shows food -> dragon
                        if hasattr(self, "in_game_overlay"):
                            self.in_game_overlay.update_tactical(
                                recommendation=rec,
                                state=self.latest_game_state,
                                calib=calib,
                                target_hwnd=target_hwnd,
                                viewport_offset=viewport_offset,
                            )
                        if hasattr(self, "preview_widget"):
                            self.preview_widget.set_active_recommendation(rec)

                        ok, why = self.auto_controller.can_merge(
                            state=self.latest_game_state,
                            recommendation=rec,
                            target_hwnd=target_hwnd,
                        )
                        if ok:
                            logger.info(
                                f"Auto-Merge executing Scrapper deadlock unlock: {src_lbl} -> {tgt_lbl} ({desc})"
                            )
                            merged = self.auto_controller.execute_merge_async(
                                source_cell=src_lbl,
                                target_cell=tgt_lbl,
                                target_hwnd=target_hwnd,
                                calib=calib,
                                viewport_offset=viewport_offset,
                            )
                            if merged:
                                self._last_deadlock_pair = (src_lbl, tgt_lbl)
                                self._last_deadlock_time = time.monotonic()
                                self.last_event_text = "Очистка поля (Утильщик)..."
                                self.lbl_obs_last_event.setText("Утильщик...")
                                action_executed = True
                        elif why:
                            self._log_merge_rejection(why)

            # Priority 3.6: Event Barrel sacrifice when board is 15/15 full & barrel visible
            barrel_delay = float(getattr(self.config, "event_barrel_full_delay_sec", 1.5) or 1.5)
            barrel_cd = float(getattr(self.config, "event_barrel_cooldown_sec", 4.0) or 4.0)
            if (
                not action_executed
                and getattr(self.config, "event_barrel_enabled", True)
                and is_full_board
                and self._board_full_since is not None
                and (now_mono - self._board_full_since) >= barrel_delay
                and (now_mono - float(getattr(self, "_last_barrel_feed_time", 0.0) or 0.0)) >= barrel_cd
            ):
                try:
                    from game.combat_helpers import is_event_barrel_visible, select_barrel_sacrifice_cell

                    barrel_roi = (0.885, 0.675, 0.095, 0.068)
                    if calib is not None:
                        b_prof = getattr(getattr(calib, "profile", None), "event_barrel", None) or getattr(calib, "event_barrel_roi", None)
                        if b_prof is not None and all(hasattr(b_prof, a) for a in ("x", "y", "w", "h")):
                            barrel_roi = (float(b_prof.x), float(b_prof.y), float(b_prof.w), float(b_prof.h))
                        elif isinstance(b_prof, (list, tuple)) and len(b_prof) >= 4:
                            barrel_roi = (float(b_prof[0]), float(b_prof[1]), float(b_prof[2]), float(b_prof[3]))

                    if live_frame is None or is_event_barrel_visible(live_frame, barrel_roi=barrel_roi, viewport_offset=viewport_offset):
                        barrel_recent = getattr(self, "_barrel_cell_cooldowns", None)
                        if not isinstance(barrel_recent, dict):
                            barrel_recent = {}
                            self._barrel_cell_cooldowns = barrel_recent
                        sac = select_barrel_sacrifice_cell(
                            self.latest_game_state,
                            config=self.config,
                            recent_cells=barrel_recent,
                            now=now_mono,
                        )
                        if sac:
                            sac_cell, sac_reason = sac
                            fed = self.auto_controller.execute_cell_to_roi_drag_async(
                                source_cell=sac_cell,
                                target_roi=barrel_roi,
                                target_hwnd=target_hwnd,
                                calib=calib,
                                action_name="event_barrel_feed",
                                viewport_offset=viewport_offset,
                            )
                            if fed:
                                barrel_recent[sac_cell] = now_mono
                                self._last_barrel_feed_time = now_mono
                                self.last_event_text = f"Бочка ивента: {sac_cell}..."
                                self.lbl_obs_last_event.setText(f"Бочка {sac_cell}...")
                                logger.info("Auto-controller feeding Event Barrel: %s (%s)", sac_cell, sac_reason)
                                action_executed = True
                except Exception:
                    logger.debug("Event barrel feed failed", exc_info=True)

            # Priority 4A: Auto-Upgrade deck unit cards (L1..L5) with surplus mana
            if not action_executed and getattr(self.config, "auto_upgrade_enabled", True):
                try:
                    from game.combat_helpers import choose_deck_upgrade_slot

                    tracker = getattr(self, "_upgrade_tracker", None)
                    if tracker is not None:
                        tracker.observe(
                            self.latest_game_state,
                            frame=live_frame,
                            viewport_offset=viewport_offset,
                            calib=calib,
                            now=now_mono,
                        )
                        upg_cds = tracker.slot_cooldowns
                        known_lvls = tracker.slot_levels
                        locked_map = tracker.locked_until
                    else:
                        upg_cds = getattr(self, "_upgrade_slot_cooldowns", None)
                        if not isinstance(upg_cds, dict):
                            upg_cds = {}
                            self._upgrade_slot_cooldowns = upg_cds
                        known_lvls = None
                        locked_map = None

                    upg_pick = choose_deck_upgrade_slot(
                        self.latest_game_state,
                        fallback_deck_units=getattr(self.config, "deck_units", None),
                        frame=live_frame,
                        viewport_offset=viewport_offset,
                        calib=calib,
                        slot_cooldowns=upg_cds,
                        now=now_mono,
                        known_levels=known_lvls,
                        locked_until=locked_map,
                        max_level=int(getattr(self.config, "auto_upgrade_max_level", 5) or 5),
                        mana_reserve=int(getattr(self.config, "upgrade_mana_reserve", 0) or 0),
                        priority=str(getattr(self.config, "upgrade_priority", "dps_only") or "dps_only"),
                        allowed_slots=getattr(self.config, "upgrade_slots", None),
                    )
                    if upg_pick is not None:
                        slot_idx, slot_slug, slot_cost = upg_pick
                        cur_mana = int(getattr(self.latest_game_state, "mana", 0) or 0)
                        cur_scost = int(getattr(self.latest_game_state, "summon_cost", None) or 100)
                        reserve_m = int(getattr(self.config, "upgrade_mana_reserve", 0) or 0)
                        # Upgrade before late summon when board is well-populated or mana covers both
                        if free_cells <= 0 or occupied_count >= 11 or cur_mana >= (slot_cost + cur_scost + reserve_m):
                            upgraded = self.auto_controller.execute_deck_upgrade_async(
                                slot_index=slot_idx,
                                target_hwnd=target_hwnd,
                                calib=calib,
                                viewport_offset=viewport_offset,
                            )
                            if upgraded:
                                if tracker is not None:
                                    tracker.record_click(slot_idx, cur_mana, slot_cost, now=now_mono)
                                else:
                                    upg_cds[slot_idx] = now_mono
                                if hasattr(self, "recorder"):
                                    self.recorder.match_upgrades_count = int(getattr(self.recorder, "match_upgrades_count", 0) or 0) + 1
                                self.last_event_text = f"Прокачка {slot_slug} ({slot_cost})..."
                                self.lbl_obs_last_event.setText(f"Ап {slot_idx + 1}...")
                                logger.info("Auto-controller upgrading slot #%d (%s, cost=%d)", slot_idx + 1, slot_slug, slot_cost)
                                action_executed = True
                except Exception:
                    logger.debug("Auto-upgrade check failed", exc_info=True)

            # Priority 4B: Late summon when board >= 11 pawns and no merge was executed.
            # Allowed only when there is free space (free_cells > 0).
            if not action_executed and auto_summon_checked and free_cells > 0:
                can_s, s_reason = self.auto_controller.can_summon(
                    state=self.latest_game_state,
                    target_hwnd=target_hwnd,
                )
                if can_s:
                    logger.info(
                        f"Auto-controller summon click (occupied={occupied_count}, mana={self.latest_game_state.mana})"
                    )
                    summoned = self.auto_controller.execute_summon_async(
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                        mana=self.latest_game_state.mana,
                    )
                    if summoned:
                        self.last_event_text = "Призыв пешки..."
                        self.lbl_obs_last_event.setText("Призыв...")
                        action_executed = True
            elif not action_executed and auto_summon_checked and free_cells <= 0:
                logger.debug(
                    f"Auto-controller late summon suppressed due to board congestion "
                    f"(occupied={occupied_count}, free_cells={free_cells})"
                )

    @staticmethod
    def _is_merge_rec(rec: Any) -> bool:
        """True when the row asks for a merge, whether enum or string."""
        action = getattr(rec, "action_type", None)
        value = getattr(action, "value", str(action) if action else "")
        return value.upper() == "MERGE"

    @staticmethod
    def _is_scrapper_consume_rec(rec: Any) -> bool:
        """True when the recommendation feeds a pawn into Scrapper or Dragon (destructive consume)."""
        if getattr(rec, "merge_kind", "") in ("scrapper_consume", "dragon_consume"):
            return True
        reason = str(getattr(rec, "reason", "") or "").lower()
        return "scrapper consume" in reason or "dragon consume" in reason or "утильщик" in reason or "дракон" in reason

    def _involves_scrapper(self, rec: Any) -> bool:
        """True when the recommendation touches Scrapper (consume, merge, source or target).
        Per user instruction ('пока утильщика не трогай'), Scrapper actions are completely bypassed.
        """
        is_consume = getattr(self, "_is_scrapper_consume_rec", MainWindow._is_scrapper_consume_rec)
        if is_consume(rec):
            return True
        unit = (getattr(rec, "unit_type", "") or "")
        if unit_slug(unit) == "scrapper":
            return True
        reason = str(getattr(rec, "reason", "") or "").lower()
        if any(w in reason for w in ("scrapper", "утильщик", "скраппер", "dragon", "дракон")):
            return True
        get_unit = getattr(self, "_get_unit_at_cell", lambda lbl: MainWindow._get_unit_at_cell(self, lbl))
        src_lbl = getattr(rec, "source_cell", None)
        tgt_lbl = getattr(rec, "target_cell", None)
        if src_lbl:
            u_src = unit_slug(get_unit(src_lbl))
            if u_src == "scrapper":
                return True
        if tgt_lbl:
            u_tgt = unit_slug(get_unit(tgt_lbl))
            if u_tgt == "scrapper":
                return True
        return False

    def _first_legal_merge(
        self, candidates: List[Any], target_hwnd: int, ignore_enabled: bool = False
    ):
        """First merge in `candidates` that is legal on the CURRENT board.

        AUTO used to validate only `recommendations[0]`.  A single stale row —
        the source pawn was merged away one frame ago — therefore skipped the
        whole tick, even though the second and third rows were still legal.
        That is the "very slowly thinks and merges" report: the bot was not
        slow, it was idle while re-deriving the same Top-3.

        Returns `(recommendation, "")` on success and `(None, reason)` when
        nothing was legal, so the caller can still log why.
        """
        reason = ""
        involves_fn = getattr(self, "_involves_scrapper", lambda r: MainWindow._involves_scrapper(self, r))
        for rec in candidates or []:
            if not getattr(rec, "source_cell", None) or not getattr(rec, "target_cell", None):
                continue
            if involves_fn(rec):
                continue
            ok, why = self.auto_controller.can_merge(
                state=getattr(self, "latest_game_state", None),
                recommendation=rec,
                target_hwnd=target_hwnd,
                ignore_enabled=ignore_enabled,
            )
            if ok:
                return rec, ""
            if not reason:
                reason = why
        return None, reason

    def _log_merge_rejection(self, reason: str) -> None:
        """Surface *why* AUTO declined a merge, throttled per reason.

        Without this the log only contained successful drags, so a stuck or
        sluggish bot looked like it was simply "thinking slowly" while it was
        actually being rejected every tick.
        """
        text = str(reason or "unknown")
        now = time.monotonic()
        last = getattr(self, "_merge_reject_log", None)
        if last and last[0] == text and (now - last[1]) < 5.0:
            return
        self._merge_reject_log = (text, now)
        logger.info(f"Auto-Merge declined: {text}")
        # Display-only: the status signal also re-styles and unchecks the AUTO
        # button, which must keep reflecting the real mode, not a rejection.
        self.auto_merge_event_received.emit(f"Ждёт: {text}")

    def _get_unit_at_cell(self, label: str) -> str:
        """Returns the unit_type string for the given board cell label, or empty string."""
        state = getattr(self, "latest_game_state", None)
        board = getattr(state, "board", None) if state else None
        if not label or not board or not hasattr(board, "get_cell_by_label"):
            return ""
        cell = board.get_cell_by_label(str(label).strip().upper())
        return getattr(cell, "unit_type", "") if cell else ""

    def _find_dragon_corner_swap(self, state: Any) -> Optional[Tuple[str, str, str]]:
        """If a high-rank Genie is stranded in a corner (A1, A5, C1, C5) while the dragon
        is in the central combat area (A2-A4, B2-B4, C2-C4), swap them so the Genie
        moves inside to attack and the dragon cleans the corner.
        """
        board = getattr(state, "board", None)
        if board is None or not getattr(board, "cells", None):
            return None

        corners = {"A1", "A5", "C1", "C5"}
        center_labels = {"A2", "A3", "A4", "B2", "B3", "B4", "C2", "C3", "C4"}

        # Find dragon on board
        dragon_cells = [
            c for c in board.cells
            if not c.is_empty and unit_slug(c.unit_type) in ("scrapper", "herodragon", "dragon", "pawnherodragon")
        ]
        if not dragon_cells:
            return None
        dragon = dragon_cells[0]

        # Only swap if dragon is in center and a strong Genie is in a corner
        if dragon.label not in center_labels:
            return None

        corner_genies = [
            c for c in board.cells
            if c.label in corners and not c.is_empty and unit_slug(c.unit_type) == "genie" and c.rank >= 2
        ]
        if not corner_genies:
            return None

        corner_genies.sort(key=lambda c: c.rank, reverse=True)
        target_genie = corner_genies[0]

        # Prevent repeat ping-pong: do not swap the same pair within 15 seconds
        last_pair = getattr(self, "_last_dragon_swap_pair", None)
        last_time = getattr(self, "_last_dragon_swap_time", 0.0)
        now = time.monotonic()
        if last_pair and set(last_pair) == {dragon.label, target_genie.label} and (now - last_time) < 15.0:
            return None

        desc = f"Flicker dragon corner swap: move Genie R{target_genie.rank} from {target_genie.label} to {dragon.label}"
        return dragon.label, target_genie.label, desc

    def _find_scrapper_deadlock_move(self, state: Any) -> Optional[Tuple[str, str, str]]:
        """Finds the best pawn to feed to Scrapper when the board is congested or deadlocked.

        Returns (source_cell, target_cell, description) where source_cell is the sacrificial food pawn
        and target_cell is Scrapper/dragon.
        """
        board = getattr(state, "board", None)
        if board is None or not getattr(board, "cells", None):
            return None

        last_deadlock_time = getattr(self, "_last_deadlock_time", 0.0)
        now = time.monotonic()
        if (now - last_deadlock_time) < 10.0:
            return None

        from ai import merge_policy

        def _is_valid_cell_unit(c) -> bool:
            if c.is_empty or c.unit_type in ("UNKNOWN", "?", "EMPTY", "NONE", ""):
                return False
            # Valid if is_known (confidence >= 0.70) or recognized with memory fallback (confidence >= 0.50)
            return c.is_known or c.confidence >= 0.50

        scrappers = [
            c for c in board.cells
            if _is_valid_cell_unit(c) and 1 <= c.rank < 7 and unit_slug(c.unit_type) in ("scrapper", "herodragon", "dragon", "pawnherodragon")
        ]
        if not scrappers:
            return None

        view = merge_policy.damage_view_from_state(state)
        danger = float(getattr(state, "danger_level", 0.0) or 0.0)

        candidates = []
        for scrapper in scrappers:
            s_rank = scrapper.rank
            for food in board.cells:
                if food.label == scrapper.label:
                    continue
                if not _is_valid_cell_unit(food) or food.rank > s_rank:
                    continue

                f_u = unit_slug(food.unit_type)
                if f_u == "scrapper" and food.rank >= s_rank:
                    continue
                # Hero summons and obstacles cannot be merged/eaten
                if (f_u.startswith("hero") and f_u not in ("scrapper", "herodragon", "dragon", "pawnherodragon")) or f_u in ("strawdummy", "dummy", "anvil"):
                    continue

                # Dryad and Harlequin wildcards must never be fed to Scrapper
                if f_u in ("dryad", "harlequin"):
                    continue

                # Scrapper eating scrapper: only lower rank into higher rank
                if f_u in ("scrapper", "herodragon", "dragon", "pawnherodragon"):
                    if food.rank >= s_rank:
                        continue
                else:
                    # Normal food: food_rank <= scrapper_rank
                    if food.rank > s_rank:
                        continue

                # Check policy vetoes (attacker guard rank, damage share >= 50%)
                # In Rush Royale, consumer (Scrapper) is dragged onto sacrificial food pawn
                verdict = merge_policy.check_merge(
                    board, scrapper.label, food.label, "scrapper_consume", view, danger=danger
                )
                if not verdict.allowed:
                    continue

                # Food preference score (lower = better to sacrifice):
                food_policy = merge_policy.get_policy(f_u)
                if food_policy.role == merge_policy.Role.DPS:
                    role_score = 100
                elif f_u in ("priestess", "coldmage", "mime", "summoner"):
                    role_score = 5
                elif food_policy.role in (
                    merge_policy.Role.ECONOMY,
                    merge_policy.Role.SUPPORT,
                    merge_policy.Role.CONTROL,
                ):
                    role_score = 15
                else:
                    role_score = 30

                # Priority: corner cells (A1, A5, C1, C5) are dedicated recycling slots
                corner_bonus = -8 if food.label in ("A1", "A5", "C1", "C5") else 0
                rank_score = food.rank * 10
                total_score = rank_score + role_score + corner_bonus

                # In Rush Royale, sacrificial food pawns are fed INTO the dragon / Scrapper
                # (drag food -> scrapper/dragon), so the scrapper is not moved/swapped across the board.
                src_cell_lbl = food.label
                tgt_cell_lbl = scrapper.label
                is_dragon_flicker = any(
                    unit_slug(c.unit_type) == "genie" for c in board.cells if not c.is_empty
                )
                if is_dragon_flicker:
                    desc = (
                        f"Dragon consume: drag {food.label} ({food.unit_type} R{food.rank}) "
                        f"into {scrapper.label} (Flicker dragon) to clear board deadlock"
                    )
                else:
                    desc = (
                        f"Scrapper consume: drag {food.label} ({food.unit_type} R{food.rank}) "
                        f"into {scrapper.label} (Scrapper R{s_rank}) to clear board deadlock"
                    )
                candidates.append((total_score, src_cell_lbl, tgt_cell_lbl, desc))

        # Debounce: do not target the same deadlock pair within 15 seconds to prevent ping-pong
        last_deadlock = getattr(self, "_last_deadlock_pair", None)
        last_deadlock_time = getattr(self, "_last_deadlock_time", 0.0)
        now = time.monotonic()
        if last_deadlock and (now - last_deadlock_time) < 15.0:
            candidates = [c for c in candidates if set(last_deadlock) != {c[1], c[2]}]

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0])
        return candidates[0][1], candidates[0][2], candidates[0][3]

    def _find_standard_board_merge(self, state: Any, target_hwnd: int) -> Tuple[Any, str]:
        """Finds any legal standard merge on the current board when recommendations don't have one.

        Prevents candidate starvation and guarantees that available merges on the board
        can always be executed without getting blocked by recommendation truncation.
        """
        board = getattr(state, "board", None)
        if board is None or not getattr(board, "cells", None):
            return None, ""

        from ai import merge_policy
        from ai.move_generator import MoveGenerator
        from ai.recommendation_engine import ActionRecommendation
        from game.action import PlayerActionType

        view = merge_policy.damage_view_from_state(state)
        danger = float(getattr(state, "danger_level", 0.0) or 0.0)
        gen = MoveGenerator()

        merges = board.find_available_merges()
        candidates = []
        for c1, c2 in merges:
            for src, tgt in ((c1, c2), (c2, c1)):
                meta = gen._determine_merge_meta(src, tgt)
                if meta is None:
                    continue
                kind, desc = meta
                if kind == "scrapper_consume":
                    continue
                if unit_slug(src.unit_type) == "scrapper" or unit_slug(tgt.unit_type) == "scrapper":
                    continue
                if not merge_policy.check_merge(board, src.label, tgt.label, kind, view, danger=danger).allowed:
                    continue

                # Preference: lower ranks first, support/economy before main DPS
                src_u = merge_policy.norm_unit(src.unit_type)
                policy = merge_policy.get_policy(src_u)
                role_priority = 0 if policy.role in (merge_policy.Role.ECONOMY, merge_policy.Role.SUPPORT) else 10
                priority = src.rank * 10 + role_priority

                rec = ActionRecommendation(
                    rank_order=1,
                    action_type=PlayerActionType.MERGE,
                    unit_type=src.unit_type,
                    source_cell=src.label,
                    target_cell=tgt.label,
                    rank=src.rank,
                    reason=desc,
                    why_points=["Standard board merge fallback"],
                    confidence_pct=max(75, self.auto_controller.min_confidence_pct),
                    confidence_state=None,
                    merge_kind=kind,
                )
                candidates.append((priority, rec))

        if not candidates:
            return None, ""

        candidates.sort(key=lambda x: x[0])
        sorted_recs = [c[1] for c in candidates]
        return self._first_legal_merge(sorted_recs, target_hwnd)

    # ----------------------------------------------------
    # AUTO-MERGE CONTROLLER SLOTS
    # ----------------------------------------------------
    @pyqtSlot(bool)
    def _on_auto_summon_toggled(self, checked: bool) -> None:
        """Saves auto-summon preference and applies it to the controller."""
        self.config.auto_summon_enabled = bool(checked)
        if hasattr(self, "auto_controller"):
            self.auto_controller.auto_summon_enabled = bool(checked)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    @pyqtSlot(bool)
    def _on_auto_hero_ability_toggled(self, checked: bool) -> None:
        """Saves the hero-ability preference and mirrors it into the controller."""
        self.config.auto_hero_ability_enabled = bool(checked)
        if hasattr(self, "auto_controller"):
            self.auto_controller.auto_hero_ability_enabled = bool(checked)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    @pyqtSlot(bool)
    def _on_auto_battle_spell_toggled(self, checked: bool) -> None:
        """Saves the battle-spell preference and mirrors it into the controller."""
        self.config.auto_battle_spell_enabled = bool(checked)
        if hasattr(self, "auto_controller"):
            self.auto_controller.auto_battle_spell_enabled = bool(checked)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    @pyqtSlot(int)
    def _on_farm_mode_changed(self, index: int) -> None:
        """Updates the active farm target (Co-op Chapter 6, Co-op Endless, or PvP)."""
        if not hasattr(self, "combo_farm_mode"):
            return
        mode_val = self.combo_farm_mode.itemData(index)
        if hasattr(self, "auto_farm"):
            self.auto_farm.set_mode(mode_val)
        if hasattr(self, "config"):
            self.config.auto_farm_mode = mode_val
            if getattr(self.config, "save_on_close", True):
                try:
                    self.config.save()
                except Exception:
                    pass

    @pyqtSlot(int)
    def _on_farm_max_matches_changed(self, val: int) -> None:
        """Updates the maximum matches limit for auto-farm (0 = unlimited)."""
        self.config.auto_farm_max_matches = int(val)
        if hasattr(self, "auto_farm"):
            self.auto_farm.max_matches = int(val)
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    @pyqtSlot(bool)
    def _on_auto_farm_toggled(self, checked: bool) -> None:
        """Toggles continuous auto-farm cycle (lobby -> battle -> match -> results -> lobby)."""
        self.config.auto_farm_enabled = bool(checked)
        if hasattr(self, "auto_farm"):
            if checked:
                if hasattr(self, "auto_controller"):
                    self.auto_controller.clear_stop_latch()
                max_matches = getattr(self.config, "auto_farm_max_matches", 0)
                if hasattr(self, "spin_farm_max_matches"):
                    max_matches = self.spin_farm_max_matches.value()
                self.auto_farm.start(max_matches=max_matches)
                if hasattr(self, "farm_timer") and not self.farm_timer.isActive():
                    self.farm_timer.start()
                # Ensure the recorder and vision pipeline are running so AutoFarm sees the screen
                if hasattr(self, "recorder"):
                    if self.recorder.is_paused:
                        self._resume_recording()
                    elif not self.recorder.is_running:
                        cap = getattr(self.recorder, "capture", None)
                        if (
                            not getattr(self.config, "is_mock", False)
                            and cap is not None
                            and not getattr(cap, "target_hwnd", 0)
                            and hasattr(cap, "auto_bind_game_window")
                        ):
                            cap.auto_bind_game_window()
                        self._start_recording()
            else:
                self.auto_farm.stop()
                if hasattr(self, "farm_timer") and self.farm_timer.isActive():
                    self.farm_timer.stop()
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _on_farm_match_started(self, match_num: int) -> None:
        """Ensures the match is played in full AUTO merge mode."""
        logger.info(f"AutoFarm match #{match_num} started - activating AUTO merge mode")
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.AUTO:
            self._apply_merge_mode(MergeMode.AUTO)

    def _on_farm_match_finished(self, match_num: int, duration_sec: float) -> None:
        mins = int(duration_sec // 60)
        secs = int(duration_sec % 60)
        logger.info(f"AutoFarm match #{match_num} completed in {mins}m {secs}s")
        if hasattr(self, "telegram_bot") and getattr(self.telegram_bot, "is_configured", False):
            if bool(getattr(self.config, "telegram_notify_victories", True)):
                self.telegram_bot.send_message_async(
                    f"<b>Матч #{match_num} завершён!</b>\n"
                    f"Длительность: {mins}м {secs}с\n"
                    f"Режим: {getattr(self.config, 'auto_farm_mode', 'DUNGEON')}"
                )

    @pyqtSlot(str, str)
    def _on_farm_status_updated(self, state_val: str, msg: str) -> None:
        if hasattr(self, "lbl_farm_status"):
            self.lbl_farm_status.setText(msg)
        if state_val == FarmState.STOPPED.value:
            if hasattr(self, "chk_auto_farm") and self.chk_auto_farm.isChecked():
                self.chk_auto_farm.blockSignals(True)
                self.chk_auto_farm.setChecked(False)
                self.chk_auto_farm.blockSignals(False)

    def _on_panic_stop_farm(self) -> None:
        if hasattr(self, "auto_farm"):
            self.auto_farm.stop("Аварийная остановка (F10/ESC)")
        if hasattr(self, "chk_auto_farm"):
            self.chk_auto_farm.blockSignals(True)
            self.chk_auto_farm.setChecked(False)
            self.chk_auto_farm.blockSignals(False)

    def _on_farm_tick(self) -> None:
        if not hasattr(self, "auto_farm") or not self.auto_farm.enabled:
            return
        try:
            target_hwnd = self._get_target_hwnd()
            calib = getattr(self.recorder.detector, "calib", None) or getattr(self.config, "calibration", None)
            viewport_offset = getattr(self.recorder.detector, "last_viewport", None)
            state = self.latest_game_state if (
                hasattr(self, "recorder")
                and self.recorder.is_running
                and not self.recorder.is_paused
                and getattr(self, "_stop_thread", None) is None
            ) else None
            board_source = getattr(self.recorder, "board_source", None) if hasattr(self, "recorder") else None
            frame = getattr(self, "latest_raw_frame", None)
            if frame is None and hasattr(self, "recorder") and hasattr(self.recorder, "frame_buffer"):
                try:
                    frame, _, _ = self.recorder.frame_buffer.get_latest_preview_frame()
                except Exception:
                    frame = None
            self.auto_farm.tick(
                state,
                target_hwnd,
                calib,
                viewport_offset,
                board_source=board_source,
                frame=frame,
            )
        except Exception:
            logger.debug("auto_farm tick failed", exc_info=True)

    def set_capture_backend(self, backend: str) -> None:
        """Applies a capture backend chosen in Settings."""
        backend = str(backend or "AUTO")
        self.config.capture_backend = backend
        if hasattr(self, "recorder") and hasattr(self.recorder, "capture"):
            self.recorder.capture.set_preferred_backend(backend)
        self.persist_settings()
        logger.info(f"Switched capture backend to: {backend}")

    def set_board_source(self, mode: str) -> None:
        """Applies a board source (CV / memory / auto) chosen in Settings."""
        mode = str(mode or "CV").strip().upper()
        if mode not in ("CV", "MEMORY", "AUTO"):
            mode = "CV"
        self.config.board_source = mode
        if hasattr(self, "recorder") and hasattr(self.recorder, "set_board_source_mode"):
            self.recorder.set_board_source_mode(mode)
        self.persist_settings()
        logger.info(f"Switched board source to: {mode}")

    def persist_settings(self) -> None:
        """Writes the live config to disk (disabled by save_on_close=False)."""
        if not getattr(self.config, "save_on_close", True):
            return
        try:
            self.config.save()
        except Exception:
            logger.exception("Could not save config")

    # ----------------------------------------------------
    # SETTINGS & CUSTOMIZATION
    # ----------------------------------------------------
    def _open_settings(self, tab: int = 0) -> None:
        """Opens the settings window, optionally on a specific tab."""
        try:
            if getattr(self, "_settings_dialog", None) is None:
                self._settings_dialog = SettingsDialog(self, self)
            self._settings_dialog.open_tab(int(tab))
            self._settings_dialog.show()
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
        except Exception:
            logger.exception("Could not open the settings window")

    def apply_appearance(self, force: bool = False) -> None:
        """Rebuilds the skin from the user's colour/size settings.

        Every setStyleSheet() re-polishes the whole widget tree (~0.4 s on the
        full dashboard), and the settings dialog calls this on each colour
        change.  An appearance identical to the one already applied is a no-op;
        pass force=True after Theme was reset behind this window's back.
        """
        cfg = self.config
        appearance = (
            int(getattr(cfg, "ui_hue", DEFAULT_HUE)),
            round(float(getattr(cfg, "ui_saturation", 1.0)), 3),
            round(float(getattr(cfg, "ui_brightness", 1.0)), 3),
            round(float(getattr(cfg, "ui_font_scale", 1.0)), 3),
            str(getattr(cfg, "ui_density", "normal")).lower(),
        )
        if not force and appearance == getattr(self, "_applied_appearance", None):
            return
        try:
            sheet = build_stylesheet(
                hue=int(getattr(cfg, "ui_hue", DEFAULT_HUE)),
                saturation=float(getattr(cfg, "ui_saturation", 1.0)),
                brightness=float(getattr(cfg, "ui_brightness", 1.0)),
                font_scale=float(getattr(cfg, "ui_font_scale", 1.0)),
                density=str(getattr(cfg, "ui_density", "normal")),
            )
            self.setStyleSheet(sheet)
            # Dialogs opened without a parent (replay, asset scanner) read the
            # application sheet, so keep both in sync.
            app = QApplication.instance()
            if app is not None:
                app.setStyleSheet(sheet)
            # Custom painters (preview HUD, overlays, replay) read Theme.*.
            apply_theme(
                hue=int(getattr(cfg, "ui_hue", DEFAULT_HUE)),
                saturation=float(getattr(cfg, "ui_saturation", 1.0)),
                brightness=float(getattr(cfg, "ui_brightness", 1.0)),
            )
            self._apply_button_glow()
            self._apply_accent_styles()
        except Exception:
            logger.exception("Could not apply the custom appearance")
            return

        # Only remember the skin once Qt actually accepted it: a failed apply
        # must be retried next time instead of being cached as done.
        self._applied_appearance = appearance
        compact = str(getattr(cfg, "ui_density", "normal")).lower() == "compact"
        if hasattr(self, "table_unit_inspect"):
            self.table_unit_inspect.verticalHeader().setDefaultSectionSize(20 if compact else 24)
        for widget_name in ("preview_widget",):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.update()

    def apply_button_visibility(self) -> None:
        """Shows/hides sidebar controls according to config.hidden_buttons."""
        hidden = set(getattr(self.config, "hidden_buttons", []) or [])
        widgets = getattr(self, "_toggle_widgets", {})
        for key, widget in widgets.items():
            widget.setVisible(key not in hidden)
        for row, members in getattr(self, "_toggle_rows", {}).values():
            row.setVisible(any(member not in hidden for member in members))
        if hasattr(self, "lbl_locked"):
            self.lbl_locked.setVisible(False)
        if hasattr(self, "btn_settings"):
            self.btn_settings.setVisible(True)

    def _apply_customization(self) -> None:
        self.apply_appearance()
        self.apply_button_visibility()

    def _on_deck_archetype_changed(self, index: int) -> None:
        if not hasattr(self, "combo_deck_archetype"):
            return
        arch_val = str(self.combo_deck_archetype.itemData(index) or "AUTO")
        self.config.deck_archetype = arch_val
        for ev in self._shadow_evaluators():
            ev.config = self.config
        logger.info(f"Deck archetype strategy set to: {arch_val}")
        self.last_event_text = f"Колода: {arch_val}"
        self.lbl_obs_last_event.setText(f"Колода: {arch_val[:10]}")
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _on_merge_mode_combo_changed(self, index: int) -> None:
        if not hasattr(self, "combo_merge_mode"):
            return
        mode = self.combo_merge_mode.itemData(index)
        if mode is not None:
            self._apply_merge_mode(mode)

    def _apply_merge_mode(self, mode: MergeMode) -> None:
        """Single owner of `config.merge_mode`, the controller and the widgets.

        Every caller (combo, F9 toggle, ESC, startup) goes through here; writing
        `config.merge_mode` in three places let the combo and the controller
        disagree after an emergency stop.
        """
        self.config.merge_mode = mode
        if hasattr(self, "combo_merge_mode"):
            self.combo_merge_mode.blockSignals(True)
            for idx in range(self.combo_merge_mode.count()):
                if self.combo_merge_mode.itemData(idx) == mode:
                    self.combo_merge_mode.setCurrentIndex(idx)
                    break
            self.combo_merge_mode.blockSignals(False)

        auto_key = getattr(self.config, "hotkey_auto_merge", "F9") or "F9"
        emg_key = getattr(self.config, "hotkey_emergency_stop", "F10") or "F10"
        merge_key = getattr(self.config, "hotkey_single_merge", "F8") or "F8"

        if mode == MergeMode.AUTO:
            if hasattr(self, "auto_controller"):
                self.auto_controller.clear_stop_latch()
                self.auto_controller.enable()
            if hasattr(self, "preview_widget"):
                self.preview_widget.set_auto_mode_active(True)
            self._update_auto_merge_ui(f"АВТО: ВКЛ [{auto_key}]", True)
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(False)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText(f"[ACTIVE] Auto-Merge Emulation (ESC / {emg_key} to stop)")
                self.lbl_locked.setStyleSheet("color: #FF7B60; font-weight: 700;")

            # Automatically start or resume recorder pipeline so AUTO mode has live board data
            if hasattr(self, "recorder"):
                try:
                    if self.recorder.is_paused:
                        self._resume_recording()
                    elif not self.recorder.is_running:
                        if hasattr(self.recorder.capture, "auto_bind_game_window") and not getattr(self.recorder.capture, "target_hwnd", 0):
                            self.recorder.capture.auto_bind_game_window()
                        self._start_recording()
                except Exception as exc:
                    logger.warning(f"Could not auto-start recorder on AUTO mode toggle: {exc}")
        elif mode == MergeMode.SEMI_AUTO:
            if hasattr(self, "preview_widget"):
                self.preview_widget.set_auto_mode_active(False)
            if hasattr(self, "auto_controller"):
                if self.auto_controller.enabled:
                    self.auto_controller.disable()
                self.auto_controller.clear_stop_latch()
            self._update_auto_merge_ui(f"АВТО: ВЫКЛ [{auto_key}]", False)
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(True)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText(f"[SEMI-AUTO] {merge_key} / Space to merge")
                self.lbl_locked.setStyleSheet("color: #76B4FF; font-weight: 700;")
        else:  # MANUAL
            if hasattr(self, "preview_widget"):
                self.preview_widget.set_auto_mode_active(False)
            if hasattr(self, "auto_controller") and self.auto_controller.enabled:
                self.auto_controller.disable()
            if hasattr(self, "auto_farm") and getattr(self.auto_farm, "is_running", False):
                self._on_panic_stop_farm()
            self._update_auto_merge_ui(f"АВТО: ВЫКЛ [{auto_key}]", False)
            # MANUAL is advertised as "tips only": keeping the single-merge
            # button/hotkey live here sent real drags while the user believed
            # the assistant was only drawing arrows.
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(False)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText(f"[MANUAL] Только подсказки — для слияния включите {merge_key}")
                self.lbl_locked.setStyleSheet("")

    @pyqtSlot()
    def _on_space_shortcut(self) -> None:
        """Space = single merge, unless the focused widget needs Space itself.

        The shortcut is window-scoped, so inside the main window it still fired
        while a checkbox, a button or the unit table had focus, swallowing the
        key that those widgets use to toggle/activate.  Forward it instead.
        """
        focus = QApplication.focusWidget()
        if focus is not None and focus is not self and isinstance(
            focus, (QAbstractButton, QComboBox, QLineEdit, QAbstractItemView, QTextEdit)
        ):
            QApplication.sendEvent(
                focus,
                QKeyEvent(
                    QEvent.Type.KeyPress,
                    Qt.Key.Key_Space,
                    Qt.KeyboardModifier.NoModifier,
                    " ",
                ),
            )
            return
        self._execute_single_merge_now()

    @pyqtSlot()
    def _execute_single_merge_now(self) -> None:
        """Executes a single recommended merge on-demand (Semi-Auto / Hotkey)."""
        if not hasattr(self, "auto_controller"):
            return
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.SEMI_AUTO:
            # MANUAL promises "tips only" and AUTO is already merging; a stray
            # F8/Space must not start a real drag in either of them.
            self.last_event_text = "Слияние вручную: включите режим F8"
            self.lbl_obs_last_event.setText("Режим: только подсказки")
            return
        if not self._require_live_match():
            return
        recommendations = list(getattr(self, "_last_recommendations", None) or [])
        if not recommendations or not self.latest_game_state:
            self.last_event_text = "Нет ходов для слияния"
            self.lbl_obs_last_event.setText("Нет ходов для слияния")
            return

        target_hwnd = self._get_target_hwnd()
        calib = self._action_calibration()
        viewport_offset = getattr(self.recorder.detector, "last_viewport", None)

        # `recommendations[0]` alone is the stale-row trap AUTO already fixed:
        # if the top row was merged away one frame ago, F8 did nothing even
        # though rows 2-3 were still legal.
        merge_rec, reason = self._first_legal_merge(
            [r for r in recommendations if self._is_merge_rec(r)],
            target_hwnd,
            ignore_enabled=True,
        )
        if merge_rec is None:
            reason = reason or "no legal merge in the current recommendations"
            logger.info(f"Cannot merge on-demand: {reason}")
            self.last_event_text = f"Блок: {reason}"
            self.lbl_obs_last_event.setText(f"Блок: {reason[:16]}")
            return

        logger.info(
            f"Executing single merge: {merge_rec.source_cell} -> {merge_rec.target_cell}"
        )
        ok = self.auto_controller.execute_merge_async(
            source_cell=merge_rec.source_cell,
            target_cell=merge_rec.target_cell,
            target_hwnd=target_hwnd,
            calib=calib,
            viewport_offset=viewport_offset,
        )
        if not ok:
            status = getattr(self.auto_controller, "last_status", "FAILED")
            self.last_event_text = f"Слияние: {status}"
            self.lbl_obs_last_event.setText(f"{status[:16]}")

    def _action_calibration(self):
        """Calibration for a single action, with the same fallback AUTO uses.

        F7/F8 read only `detector.calib`, which is None until the detector has
        measured a board, so an on-demand click could do nothing while AUTO
        (which falls back to `config.calibration`) worked fine.
        """
        calib = getattr(self.recorder.detector, "calib", None)
        if calib is None:
            calib = getattr(self.config, "calibration", None)
        return calib

    def _require_live_match(self) -> bool:
        """False when there is no recording session to act on.

        `latest_game_state` and the recommendation list survive STOP, so F7/F8
        kept clicking at the last frame of a finished match.
        """
        if getattr(self.recorder, "is_running", False):
            return True
        self.last_event_text = "Нет активного матча"
        self.lbl_obs_last_event.setText("Нет матча")
        return False

    @pyqtSlot()
    def _execute_single_summon_now(self) -> None:
        """Executes a single unit summon on-demand (Hotkey F7)."""
        if not hasattr(self, "auto_controller"):
            return
        # F7 is an application-wide shortcut, so it used to click the game even
        # from Settings - and in MANUAL, which advertises "tips only".
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) not in (
            MergeMode.SEMI_AUTO,
            MergeMode.AUTO,
        ):
            self.last_event_text = "Призыв вручную: включите режим F8"
            self.lbl_obs_last_event.setText("Режим: только подсказки")
            return
        if not self._require_live_match():
            return
        if not self.latest_game_state:
            self.last_event_text = "Нет состояния игры"
            self.lbl_obs_last_event.setText("Нет состояния")
            return

        target_hwnd = self._get_target_hwnd()
        calib = self._action_calibration()
        viewport_offset = getattr(self.recorder.detector, "last_viewport", None)

        can_exec, reason = self.auto_controller.can_summon(
            state=self.latest_game_state,
            target_hwnd=target_hwnd,
            ignore_enabled=True,
        )
        if not can_exec:
            logger.info(f"Cannot summon on-demand: {reason}")
            self.last_event_text = f"Блок: {reason}"
            self.lbl_obs_last_event.setText(f"Блок: {reason[:16]}")
            return

        logger.info("Executing single summon on-demand")
        ok = self.auto_controller.execute_summon_async(
            target_hwnd=target_hwnd,
            calib=calib,
            viewport_offset=viewport_offset,
            mana=self.latest_game_state.mana,
        )
        if not ok:
            status = getattr(self.auto_controller, "last_status", "FAILED")
            self.last_event_text = f"Призыв: {status}"
            self.lbl_obs_last_event.setText(f"{status[:16]}")

    @pyqtSlot()
    def _toggle_auto_merge(self) -> None:
        """Toggles automated pawn merging via F9 or button click."""
        if not hasattr(self, "auto_controller"):
            return
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO:
            new_mode = MergeMode.MANUAL
        else:
            new_mode = MergeMode.AUTO
        self._apply_merge_mode(new_mode)
        log_msg = "Auto-Merge enabled" if new_mode == MergeMode.AUTO else "Auto-Merge disabled"
        self.last_event_text = log_msg
        self.lbl_obs_last_event.setText(log_msg)

    @pyqtSlot()
    def _emergency_stop_auto_merge(self) -> None:
        """Instantly aborts auto-merge, releases mouse, and sets mode to MANUAL."""
        logger.warning("Emergency stop triggered via UI/hotkey")
        if hasattr(self, "auto_farm"):
            self._on_panic_stop_farm()
        if hasattr(self, "auto_controller"):
            self.auto_controller.emergency_stop()
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) != MergeMode.MANUAL:
            self._apply_merge_mode(MergeMode.MANUAL)
        self.last_event_text = "EMERGENCY STOP (ESC)"
        self.lbl_obs_last_event.setText("EMERGENCY STOP (ESC)")

    @pyqtSlot(str, bool)
    def _update_auto_merge_ui(self, status_text: str, is_active: bool) -> None:
        """Updates UI elements when auto-merge state changes."""
        if hasattr(self, "btn_auto_merge"):
            self.btn_auto_merge.setText(status_text)
            self.btn_auto_merge.setChecked(is_active)
            self.btn_auto_merge.setStyleSheet(self._auto_merge_stylesheet(bool(is_active)))

    @pyqtSlot(str)
    def _on_auto_merge_event(self, text: str) -> None:
        """Handles merge events emitted from worker thread."""
        try:
            self.last_event_text = text
            self.lbl_obs_last_event.setText(text[:24])
            if hasattr(self, "auto_controller") and hasattr(self, "lbl_obs_merges"):
                m = self.auto_controller.total_merges_executed
                s = self.auto_controller.total_summons_executed
                self.lbl_obs_merges.setText(f"{m} (П:{s})" if s > 0 else str(m))
            shell = getattr(self, "hybrid_shell", None)
            if shell is not None and hasattr(shell, "bridge"):
                shell.bridge.push_feed_event(text, "", "merge", "ИИ-пилот")
        except Exception as e:
            logger.debug(f"Error handling auto-merge event: {e}")

    def update_hotkeys(self) -> None:
        """Applies configured hotkeys to QShortcuts and updates UI button labels."""
        auto_key = getattr(self.config, "hotkey_auto_merge", "F9") or "F9"
        single_merge_key = getattr(self.config, "hotkey_single_merge", "F8") or "F8"
        single_summon_key = getattr(self.config, "hotkey_single_summon", "F7") or "F7"
        emergency_key = getattr(self.config, "hotkey_emergency_stop", "F10") or "F10"
        overlay_key = getattr(self.config, "hotkey_toggle_overlay", "F6") or "F6"

        if hasattr(self, "shortcut_auto_merge"):
            self.shortcut_auto_merge.setKey(QKeySequence(auto_key))
        if hasattr(self, "shortcut_single_merge_f8"):
            self.shortcut_single_merge_f8.setKey(QKeySequence(single_merge_key))
        if hasattr(self, "shortcut_single_summon_f7"):
            self.shortcut_single_summon_f7.setKey(QKeySequence(single_summon_key))
        if hasattr(self, "shortcut_emergency_f10"):
            self.shortcut_emergency_f10.setKey(QKeySequence(emergency_key))
        if hasattr(self, "shortcut_toggle_overlay"):
            self.shortcut_toggle_overlay.setKey(QKeySequence(overlay_key))

        # Update button labels
        is_auto = getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO
        if hasattr(self, "btn_auto_merge"):
            self.btn_auto_merge.setText(f"АВТО: ВКЛ [{auto_key}]" if is_auto else f"АВТО: ВЫКЛ [{auto_key}]")
        if hasattr(self, "btn_single_merge"):
            self.btn_single_merge.setText(f"СЛИТЬ [{single_merge_key}]")
        if hasattr(self, "btn_single_summon"):
            self.btn_single_summon.setText(f"ПРИЗВАТЬ [{single_summon_key}]")
        if hasattr(self, "combo_merge_mode"):
            for idx in range(self.combo_merge_mode.count()):
                if self.combo_merge_mode.itemData(idx) == MergeMode.AUTO:
                    self.combo_merge_mode.setItemText(idx, f"Авто-пилот [{auto_key}]")
                    break

        if hasattr(self, "auto_controller") and hasattr(self.auto_controller, "set_panic_key"):
            self.auto_controller.set_panic_key(emergency_key)

    def update_deck_archetype(self, archetype_val: str) -> None:
        """Synchronizes deck archetype selector across MainWindow, Settings and AI Engine."""
        self.config.deck_archetype = archetype_val
        if hasattr(self, "combo_deck_archetype"):
            self.combo_deck_archetype.blockSignals(True)
            idx = self.combo_deck_archetype.findData(archetype_val)
            if idx >= 0:
                self.combo_deck_archetype.setCurrentIndex(idx)
            self.combo_deck_archetype.blockSignals(False)
        for ev in self._shadow_evaluators():
            ev.config = self.config
        if hasattr(self, "in_game_overlay") and self.in_game_overlay.isVisible():
            self.in_game_overlay.update()

    def _get_target_hwnd(self) -> int:
        """Returns the target game HWND, trying capture engine first, then overlay, then auto-finding."""
        capture = getattr(getattr(self, "recorder", None), "capture", None)
        if capture and hasattr(capture, "auto_bind_game_window"):
            try:
                hwnd = getattr(capture, "target_hwnd", 0) or 0
                if not hwnd or not _user32.IsWindow(hwnd):
                    if capture.auto_bind_game_window():
                        hwnd = getattr(capture, "target_hwnd", 0) or 0
                if hwnd and IS_WINDOWS and _user32.IsWindow(hwnd):
                    return hwnd
            except Exception:
                pass

        if hasattr(self, "in_game_overlay"):
            o_hwnd = getattr(self.in_game_overlay, "_target_hwnd", 0) or 0
            if o_hwnd and IS_WINDOWS:
                try:
                    if _user32.IsWindow(o_hwnd):
                        return o_hwnd
                except Exception:
                    pass
            # Try overlay's own finder
            try:
                found = self.in_game_overlay._find_target_hwnd()
                if found:
                    self.in_game_overlay.set_target_hwnd(found)
                    if capture and not getattr(capture, "target_hwnd", 0):
                        capture.target_hwnd = found
                    return found
            except Exception:
                pass
        return 0

    def update_in_game_overlay(self) -> None:
        """Immediately updates in-game overlay state from live configuration."""
        if hasattr(self, "in_game_overlay"):
            if not bool(getattr(self.config, "in_game_overlay_enabled", True)):
                self.in_game_overlay.hide()
            else:
                target_hwnd = self._get_target_hwnd()
                if target_hwnd:
                    self.in_game_overlay.set_target_hwnd(target_hwnd)
                if (
                    hasattr(self, "recorder")
                    and self.recorder.is_running
                    and not self.recorder.is_paused
                ):
                    self.in_game_overlay.set_session_active(True)
                self.in_game_overlay._sync_geometry()

    @pyqtSlot()
    def _toggle_in_game_overlay(self) -> None:
        """Toggles the in-game transparent HUD overlay on or off."""
        self.config.in_game_overlay_enabled = not bool(getattr(self.config, "in_game_overlay_enabled", True))
        status = "ВКЛ" if self.config.in_game_overlay_enabled else "ВЫКЛ"
        self.last_event_text = f"Оверлей (ESP): {status}"
        self.lbl_obs_last_event.setText(f"ESP: {status}")
        if hasattr(self, "in_game_overlay"):
            if not self.config.in_game_overlay_enabled:
                self.in_game_overlay.hide()
            else:
                self.in_game_overlay._sync_geometry()
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass
        if getattr(self, "_settings_dialog", None) is not None and self._settings_dialog.isVisible():
            self._settings_dialog._sync_from_config()

    def _poll_global_hotkeys(self) -> None:
        """Polls global hotkeys when Rush Royale or Assistant is foreground in Windows."""
        if not IS_WINDOWS:
            return
        try:
            import win32api
            import win32con
            import win32gui
            from game.auto_controller import key_name_to_vk

            fg = win32gui.GetForegroundWindow()
            if not fg:
                return
            capture = getattr(getattr(self, "recorder", None), "capture", None)
            target_hwnd = self._get_target_hwnd()
            ast_hwnd = int(self.winId()) if hasattr(self, "winId") else 0

            # Match foreground window against assistant or game
            is_game_or_ast = False
            if fg == ast_hwnd or (target_hwnd and fg == target_hwnd):
                is_game_or_ast = True
            elif target_hwnd:
                root_fg = win32gui.GetAncestor(fg, win32con.GA_ROOT)
                root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT)
                if root_fg == root_target:
                    is_game_or_ast = True

            if not is_game_or_ast:
                try:
                    import psutil
                    import ctypes
                    from ctypes import wintypes
                    pid = wintypes.DWORD()
                    ctypes.windll.user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                    pname = psutil.Process(pid.value).name().lower()
                    target_proc_names = getattr(self.config, "target_process_names", ["winrr"]) or ["winrr"]
                    if any(tp in pname for tp in target_proc_names) or "rush royale" in win32gui.GetWindowText(fg).lower():
                        is_game_or_ast = True
                        if capture and not getattr(capture, "target_hwnd", 0):
                            capture.target_hwnd = fg
                            capture.target_pid = pid.value
                        if hasattr(self, "in_game_overlay") and not getattr(self.in_game_overlay, "_target_hwnd", 0):
                            self.in_game_overlay.set_target_hwnd(fg)
                except Exception:
                    pass

            if not is_game_or_ast:
                return

            # Auto merge toggle
            auto_vk = key_name_to_vk(getattr(self.config, "hotkey_auto_merge", "F9"))
            if auto_vk:
                down = bool(win32api.GetAsyncKeyState(auto_vk) & 0x8000)
                if down and not self._prev_hotkey_auto_down:
                    self._prev_hotkey_auto_down = True
                    self._toggle_auto_merge()
                elif not down:
                    self._prev_hotkey_auto_down = False

            # Single merge
            merge_vk = key_name_to_vk(getattr(self.config, "hotkey_single_merge", "F8"))
            if merge_vk:
                down = bool(win32api.GetAsyncKeyState(merge_vk) & 0x8000)
                if down and not self._prev_hotkey_merge_down:
                    self._prev_hotkey_merge_down = True
                    self._execute_single_merge_now()
                elif not down:
                    self._prev_hotkey_merge_down = False

            # Single summon
            summon_vk = key_name_to_vk(getattr(self.config, "hotkey_single_summon", "F7"))
            if summon_vk:
                down = bool(win32api.GetAsyncKeyState(summon_vk) & 0x8000)
                if down and not self._prev_hotkey_summon_down:
                    self._prev_hotkey_summon_down = True
                    self._execute_single_summon_now()
                elif not down:
                    self._prev_hotkey_summon_down = False

            # Emergency stop
            emg_vk = key_name_to_vk(getattr(self.config, "hotkey_emergency_stop", "F10"))
            if emg_vk:
                down = bool(win32api.GetAsyncKeyState(emg_vk) & 0x8000)
                if down and not self._prev_hotkey_emg_down:
                    self._prev_hotkey_emg_down = True
                    self._emergency_stop_auto_merge()
                elif not down:
                    self._prev_hotkey_emg_down = False

            # In-game overlay (ESP) toggle
            overlay_vk = key_name_to_vk(getattr(self.config, "hotkey_toggle_overlay", "F6"))
            if overlay_vk:
                down = bool(win32api.GetAsyncKeyState(overlay_vk) & 0x8000)
                if down and not self._prev_hotkey_overlay_down:
                    self._prev_hotkey_overlay_down = True
                    self._toggle_in_game_overlay()
                elif not down:
                    self._prev_hotkey_overlay_down = False
        except Exception:
            pass
