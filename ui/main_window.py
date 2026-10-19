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
6. Zero Automation: passive observation only.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Optional
import cv2
import numpy as np
from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPixmap,
    QResizeEvent,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ai.recommendation_engine import AIConfidenceState
from ai.shadow_ai import ShadowComparison, ShadowExplanation
from app.config import AssistantConfig, AssistantMode, CaptureSource, MergeMode, UIMode
from data.database import Database
from data.recorder import MatchRecorder
from data.storage import ScreenshotStorage
from game.action import ActionRecord, PlayerActionType
from game.auto_controller import AutoMergeController
from game.game_state import GameState
from game.match_session import MatchSessionService
from game.units import RUSSIAN_NAMES, unit_slug
from ui.asset_scanner_dialog import AssetScannerDialog
from ui.calibration_dialog import CalibrationDialogManager
from ui.game_preview_widget import DebugLevel, GamePreviewWidget
from ui.icons import apply_icon
from ui.replay_view import ReplayDialog, ReplayWindowManager
from ui.theme import DARK_STYLESHEET
from ui.toggle_switch import ToggleSwitch
from ui.video_background import VideoBackground
from ui.window_controls import WindowControlButton
from ui.labeling_dialog import LabelingDialog
from ui.window_picker_dialog import WindowPickerDialog
from vision.dataset_manager import DatasetManager

logger = logging.getLogger("MainWindow")


class MainWindow(QMainWindow):
    # Thread-safe Qt Signals
    frame_received = pyqtSignal(object, object, float)  # (GameState, np.ndarray, float)
    action_received = pyqtSignal(object)  # (ActionRecord,)
    shadow_received = pyqtSignal(object)  # (ShadowComparison,)
    shadow_state_received = pyqtSignal(object, str)  # (ShadowExplanation | None, status)
    auto_merge_status_changed = pyqtSignal(str, bool)  # (status_text, is_active)
    auto_merge_event_received = pyqtSignal(str)  # (event_description,)

    def __init__(self, config: AssistantConfig):
        super().__init__()
        self.config = config
        self.setWindowTitle("Rush Royale AI Game Assistant")
        # Custom chrome: the native title bar is replaced by the top glass bar.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        )
        self._dwm_rounded = False
        self._header_compact: Optional[bool] = None
        self._last_preview_frame_id: int = -1
        self._last_inspect_frame_id: int = -1
        self._last_explanation: Optional[ShadowExplanation] = None
        self._last_shadow_status: str = "WAITING FOR VALID STATE"
        self._shadow_compared_count: int = 0
        self._shadow_agreement_count: int = 0
        self._calibration_open: bool = False
        self.video_bg: Optional[VideoBackground] = None
        self._drag_pending = False
        self._drag_start_global = None

        # Responsive window geometry limits
        self.setMinimumSize(1000, 650)
        self._restore_window_geometry()

        # Database, Storage, and Recorder
        try:
            self.db = Database(self.config.db_path)
        except Exception as e:
            logger.exception(f"Fatal error initializing database at {self.config.db_path}: {e}")
            self.db = Database(":memory:")
        self.storage = ScreenshotStorage(self.config.screenshots_dir)
        self.dataset_manager = DatasetManager(
            self.config.dataset_dir,
            review_dir=self.config.review_samples_dir,
        )
        self.recorder = MatchRecorder(self.config, self.db, self.storage)
        self.session_service = MatchSessionService(self.recorder, self.db)

        # Set assistant HWND to prevent self-capture
        self.recorder.capture.set_assistant_hwnd(int(self.winId()))

        # Connect custom templates to detector
        self.recorder.detector.unit_detector.set_custom_templates(
            self.dataset_manager.labeled_templates
        )

        # Connect worker callbacks
        self.recorder.on_frame_processed = self._on_recorder_frame
        self.recorder.on_action_recorded = self._on_recorder_action
        self.recorder.on_shadow_comparison = self._on_recorder_shadow
        self.recorder.on_shadow_state = self._on_recorder_shadow_state
        self.frame_received.connect(self._handle_frame)
        self.action_received.connect(self._handle_action)
        self.shadow_received.connect(self._handle_shadow)
        self.shadow_state_received.connect(self._handle_shadow_state)

        # State tracking
        self.latest_raw_frame: Optional[np.ndarray] = None
        self.latest_game_state: Optional[GameState] = None
        self.feed_paused: bool = False
        self.match_start_time: Optional[float] = None
        self.snapshots_captured_count: int = 0
        self.last_event_text: str = "Awaiting match events"

        # Preview FPS Tracking
        self.preview_fps: float = 0.0
        self._preview_frames_count: int = 0
        self._preview_fps_timer: float = time.time()

        # Build UI
        self._init_ui()
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(14, 14)
        self.size_grip.setStyleSheet("background: transparent;")
        self.size_grip.raise_()
        self._apply_mode(self.config.current_mode)
        self._apply_ui_mode(self.config.ui_mode)
        self._update_real_game_pipeline_state()
        self._refresh_observation_statistics()

        # Auto-Merge Automation Controller
        self.auto_controller = AutoMergeController(
            cooldown_seconds=1.2,
            min_confidence_pct=65,
        )
        self.auto_merge_status_changed.connect(self._update_auto_merge_ui)
        self.auto_merge_event_received.connect(self._on_auto_merge_event)

        self.auto_controller.on_merge_started = lambda src, tgt: self.auto_merge_event_received.emit(f"Merging {src}->{tgt}")
        self.auto_controller.on_merge_completed = lambda src, tgt, ok: self.auto_merge_event_received.emit(
            f"Merged {src}->{tgt}" if ok else f"Merge {src}->{tgt} aborted"
        )
        self.auto_controller.on_summon_started = lambda: self.auto_merge_event_received.emit("Summoning unit...")
        self.auto_controller.on_summon_completed = lambda ok: self.auto_merge_event_received.emit(
            "Summoned unit" if ok else "Summon aborted"
        )
        self.auto_controller.on_panic_stopped = lambda: self.auto_merge_status_changed.emit("AUTO-MERGE: OFF [F9]", False)

        # Hotkeys
        self.shortcut_auto_merge = QShortcut(QKeySequence(Qt.Key.Key_F9), self)
        self.shortcut_auto_merge.activated.connect(self._toggle_auto_merge)

        self.shortcut_single_merge_f8 = QShortcut(QKeySequence(Qt.Key.Key_F8), self)
        self.shortcut_single_merge_f8.activated.connect(self._execute_single_merge_now)

        self.shortcut_single_merge_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self.shortcut_single_merge_space.activated.connect(self._execute_single_merge_now)

        self.shortcut_single_summon_f7 = QShortcut(QKeySequence(Qt.Key.Key_F7), self)
        self.shortcut_single_summon_f7.activated.connect(self._execute_single_summon_now)

        self.shortcut_emergency_stop = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.shortcut_emergency_stop.activated.connect(self._emergency_stop_auto_merge)

        self.shortcut_emergency_f10 = QShortcut(QKeySequence(Qt.Key.Key_F10), self)
        self.shortcut_emergency_f10.activated.connect(self._emergency_stop_auto_merge)

        # Apply initial merge mode: Always start in MANUAL mode for safety (session-only auto mode)
        self._apply_merge_mode(MergeMode.MANUAL)

        # 60 FPS Decoupled Preview Timer (smooth repeat from FastFrameBuffer)
        self.preview_timer = QTimer(self)
        self.preview_timer.setInterval(16)
        self.preview_timer.timeout.connect(self._on_preview_tick)
        self.preview_timer.start()

        # Periodic Diagnostics & Statistics Timer (1.0s)
        self.stats_timer = QTimer(self)
        self.stats_timer.setInterval(1000)
        self.stats_timer.timeout.connect(self._on_stats_tick)
        self.stats_timer.start()

    def _restore_window_geometry(self) -> None:
        """Restores window size, position, and maximized state from config."""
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
        if self.config.window_maximized:
            self.showMaximized()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        grip = getattr(self, "size_grip", None)
        if grip is not None:
            grip.move(self.width() - 16, self.height() - 16)
            grip.raise_()
        if getattr(self, "video_bg", None) is not None and self.centralWidget() is not None:
            self.video_bg.setGeometry(self.centralWidget().rect())
            self.video_bg.lower()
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

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if getattr(self, "_dwm_rounded", True):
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
        if obj is getattr(self, "top_bar", None) or obj is getattr(self, "pill_bar", None):
            if (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                handle = self.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                    return True
            if event.type() == QEvent.Type.MouseButtonDblClick and obj is getattr(self, "top_bar", None):
                self._toggle_maximize()
                return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Saves window geometry and stops recorder safely on application exit."""
        # 1. Emergency stop automation first
        try:
            if hasattr(self, "auto_controller"):
                self.auto_controller.emergency_stop()
        except Exception as e:
            logger.exception(f"Error stopping auto_controller on close: {e}")

        # 2. Stop recording before saving config to guarantee data flush
        try:
            if hasattr(self, "recorder"):
                self.recorder.stop_recording()
        except Exception as e:
            logger.exception(f"Error stopping recorder on close: {e}")

        # 3. Save config with safe geometry and ensure merge_mode is MANUAL
        try:
            self.config.window_width = self.width()
            self.config.window_height = self.height()
            self.config.window_x = self.x()
            self.config.window_y = self.y()
            self.config.window_maximized = self.isMaximized()
            self.config.merge_mode = MergeMode.MANUAL
            if getattr(self.config, "save_on_close", True):
                self.config.save()
        except Exception as e:
            logger.exception(f"Error saving config on close: {e}")

        # 4. Explicitly close capture resources
        try:
            if hasattr(self, "recorder") and hasattr(self.recorder, "capture"):
                self.recorder.capture.close()
        except Exception as e:
            logger.exception(f"Error closing capture engine on close: {e}")

        # 5. Release the optional video background decoder
        try:
            if getattr(self, "video_bg", None) is not None:
                self.video_bg.stop()
        except Exception as e:
            logger.exception(f"Error stopping video background on close: {e}")

        super().closeEvent(event)

    # ----------------------------------------------------
    # UI CONSTRUCTION
    # ----------------------------------------------------
    def _init_ui(self) -> None:
        self.setStyleSheet(DARK_STYLESHEET)
        main_widget = QWidget()
        main_widget.setObjectName("central_widget")
        self.root_layout = QVBoxLayout(main_widget)
        self.root_layout.setContentsMargins(6, 6, 6, 6)
        self.root_layout.setSpacing(6)
        self.setCentralWidget(main_widget)

        # 1. TOP HEADER BAR
        self._build_top_header()

        # 2. MAIN 3-ZONE SPLITTER (Sidebar | Game Preview | Collapsible Panels)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setHandleWidth(4)

        # ZONE A: Left Sidebar (280-340px)
        self._build_left_sidebar()

        # ZONE B: Center Game Area
        self._build_center_game_area()

        # ZONE C: Right Collapsible Panels (Shadow AI, Match, Debug)
        self._build_right_panels()

        self.root_layout.addWidget(self.main_splitter, 1)

        # Optional user-supplied video background, kept behind every panel.
        self._init_video_background(main_widget)
        self._apply_ui_icons()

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
        }
        applied = 0
        for attribute, icon_name in mapping.items():
            button = getattr(self, attribute, None)
            if button is not None and apply_icon(button, icon_name, 13):
                applied += 1
        if applied:
            logger.info("Applied %d generated UI icons", applied)
        self._apply_button_glow()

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
            "btn_ui_dashboard", "btn_ui_compact", "btn_ui_gameview",
            "btn_dbg_off", "btn_dbg_compact", "btn_dbg_full",
        ]
        for attribute in attributes:
            button = getattr(self, attribute, None)
            if button is None:
                continue
            color = QColor(accents.get(attribute, "#2E9CC9"))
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
            path = Path(self.config.base_dir) / path
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.is_file():
            logger.info("Video background file not found: %s", path)
            return None
        return path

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
            poster = Path(self.config.base_dir) / "assets" / "ui" / "background_poster.jpg"
            self.video_bg = VideoBackground(
                path,
                parent=parent,
                dim=float(getattr(self.config, "background_video_dim", 0.55)),
                poster_path=poster if poster.is_file() else None,
            )
        except Exception:
            logger.exception("Could not create the video background widget")
            self.video_bg = None
            return
        self.video_bg.setGeometry(parent.rect())
        self.video_bg.lower()
        self.video_bg.show()
        if hasattr(self, "preview_widget"):
            # While no game frame is available the preview becomes transparent,
            # so the video is visible through the largest area of the window.
            self.preview_widget.set_external_background(True)
        logger.info("Video background enabled: %s", path)

    def _toggle_video_background(self, enabled: bool) -> None:
        """Turns the video background on/off and persists the preference."""
        self.config.background_video = bool(enabled)
        if enabled:
            if self.video_bg is None and self.centralWidget() is not None:
                self._init_video_background(self.centralWidget())
            if self.video_bg is not None:
                self.video_bg.show()
                self.video_bg.set_active(True)
                if hasattr(self, "preview_widget"):
                    self.preview_widget.set_external_background(True)
        else:
            if self.video_bg is not None:
                self.video_bg.set_active(False)
                self.video_bg.hide()
            if hasattr(self, "preview_widget"):
                self.preview_widget.set_external_background(False)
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
        logo_path = Path(self.config.base_dir) / "assets" / "ui" / "logo_mark.svg"
        if logo_path.is_file():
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
        self.left_sidebar.setMinimumWidth(250)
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

        deck_names = [RUSSIAN_NAMES.get(unit_slug(unit), str(unit)) for unit in self.config.deck_units]
        deck_label = QLabel("Колода: " + ", ".join(deck_names))
        deck_label.setWordWrap(True)
        side_layout.addWidget(deck_label)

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

        side_layout.addWidget(grp_status)

        # SECTION 3: OBSERVATION STATS
        grp_obs = self._create_section_frame("OBSERVATION")
        obs_layout = QVBoxLayout(grp_obs)
        obs_layout.setContentsMargins(6, 6, 6, 6)
        obs_layout.setSpacing(3)

        self.lbl_obs_mode = self._add_info_row(obs_layout, "Mode:", "OBSERVE")
        self.lbl_obs_state = self._add_info_row(obs_layout, "Game State:", "IN_MATCH")
        self.lbl_obs_area = self._add_info_row(obs_layout, "Area:", "1920x1080")
        self.lbl_obs_grid = self._add_info_row(obs_layout, "Grid:", "3x5")
        self.lbl_obs_frames = self._add_info_row(obs_layout, "Frames:", "0")
        self.lbl_obs_snapshots = self._add_info_row(obs_layout, "Snapshots:", "0")
        self.lbl_obs_merges = self._add_info_row(obs_layout, "Merges:", "0")
        self.lbl_obs_upgrades = self._add_info_row(obs_layout, "Upgrades:", "0")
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
        r2 = QHBoxLayout()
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
        ctrl_layout.addLayout(r2)

        # Row 3: RAW FRAME, REPLAY, SCAN ASSETS
        r3 = QHBoxLayout()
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
        ctrl_layout.addLayout(r3)

        # Row 4: DEBUG HUD LEVEL (OFF, COMPACT, FULL)
        r4 = QHBoxLayout()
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

        self.chk_video_bg = ToggleSwitch("VIDEO BG")
        self.chk_video_bg.setToolTip(
            "Видео-фон. Положи файл в assets/video/background_loop.mp4 "
            "или укажи путь в background_video_path."
        )
        self.chk_video_bg.blockSignals(True)
        self.chk_video_bg.setChecked(bool(getattr(self.config, "background_video", True)))
        self.chk_video_bg.blockSignals(False)
        self.chk_video_bg.toggled.connect(self._toggle_video_background)
        ctrl_layout.addWidget(self.chk_video_bg)

        self.btn_dbg_off.clicked.connect(lambda: self._set_debug_level(DebugLevel.OFF))
        self.btn_dbg_compact.clicked.connect(lambda: self._set_debug_level(DebugLevel.COMPACT))
        self.btn_dbg_full.clicked.connect(lambda: self._set_debug_level(DebugLevel.FULL))
        ctrl_layout.addLayout(r4)

        # Backward-compatibility alias for automated tests
        self.chk_debug_overlay = QCheckBox("DEBUG OVERLAY")
        self.chk_debug_overlay.setVisible(False)
        self.chk_debug_overlay.toggled.connect(self._toggle_debug_overlay)
        ctrl_layout.addWidget(self.chk_debug_overlay)

        # Row 5: MERGE CONTROL MODE SELECTOR
        lbl_merge = QLabel("УПРАВЛЕНИЕ СЛИЯНИЕМ:")
        lbl_merge.setStyleSheet("font-size: 10px; font-weight: 700; color: #8F98A6; margin-top: 4px;")
        ctrl_layout.addWidget(lbl_merge)

        self.combo_merge_mode = QComboBox()
        self.combo_merge_mode.setObjectName("combo_merge_mode")
        self.combo_merge_mode.addItem("Ручной (только подсказки)", MergeMode.MANUAL)
        self.combo_merge_mode.addItem("По кнопке [F8 / Space]", MergeMode.SEMI_AUTO)
        self.combo_merge_mode.addItem("Авто-пилот [F9]", MergeMode.AUTO)
        self.combo_merge_mode.currentIndexChanged.connect(self._on_merge_mode_combo_changed)
        ctrl_layout.addWidget(self.combo_merge_mode)

        # Row 6: ACTION BUTTONS (Single Merge + Auto Toggle)
        r_merge_btns = QHBoxLayout()
        r_merge_btns.setSpacing(4)

        self.btn_single_merge = QPushButton("СЛИТЬ [F8]")
        self.btn_single_merge.setObjectName("btn_single_merge")
        self.btn_single_merge.setToolTip("Выполнить одно рекомендованное слияние пешек прямо сейчас (F8 или Пробел)")
        self.btn_single_merge.setStyleSheet(
            "QPushButton { background: #22354A; color: #76B4FF; font-weight: 700; border: 1px solid #355375; border-radius: 4px; padding: 5px; } "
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
            "QPushButton { background: #1E232E; color: #9EABB8; font-weight: 700; border: 1px solid #333C4D; border-radius: 4px; padding: 5px; } "
            "QPushButton:hover { background: #2A3241; color: #FFFFFF; }"
        )
        self.btn_auto_merge.clicked.connect(self._toggle_auto_merge)
        ctrl_layout.addLayout(r_merge_btns)

        # Row 7: SUMMON CONTROLS (Single Summon + Auto Toggle)
        r_summon_btns = QHBoxLayout()
        r_summon_btns.setSpacing(4)

        self.btn_single_summon = QPushButton("ПРИЗВАТЬ [F7]")
        self.btn_single_summon.setObjectName("btn_single_summon")
        self.btn_single_summon.setToolTip("Призвать случайную пешку за ману прямо сейчас (F7)")
        self.btn_single_summon.setStyleSheet(
            "QPushButton { background: #223526; color: #8BE68B; font-weight: 700; border: 1px solid #35533A; border-radius: 4px; padding: 5px; } "
            "QPushButton:hover { background: #2D4733; color: #FFFFFF; }"
        )
        self.btn_single_summon.clicked.connect(self._execute_single_summon_now)
        r_summon_btns.addWidget(self.btn_single_summon)

        self.chk_auto_summon = ToggleSwitch("Авто-призыв")
        self.chk_auto_summon.setObjectName("chk_auto_summon")
        self.chk_auto_summon.setChecked(getattr(self.config, "auto_summon_enabled", True))
        self.chk_auto_summon.setToolTip("Автоматически призывать пешки в режиме Авто-пилот при наличии достаточной маны")
        self.chk_auto_summon.toggled.connect(self._on_auto_summon_toggled)
        r_summon_btns.addWidget(self.chk_auto_summon)

        ctrl_layout.addLayout(r_summon_btns)

        side_layout.addWidget(grp_ctrl)
        side_layout.addStretch()

        # Bottom Security Lock Badge
        self.lbl_locked = QLabel("[LOCKED] Passive observation")
        self.lbl_locked.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_locked.setProperty("class", "glass-footer")
        side_layout.addWidget(self.lbl_locked)

        sidebar_scroll.setWidget(sidebar_content)
        sidebar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer_layout = QVBoxLayout(self.left_sidebar)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(sidebar_scroll)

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

        lbl_tl = QLabel("RECENT ACTIONS")
        lbl_tl.setStyleSheet("font-size: 10px; font-weight: 700; color: #8F98A6;")
        t2_layout.addWidget(lbl_tl)

        self.list_actions = QListWidget()
        t2_layout.addWidget(self.list_actions, 1)

        self.right_tabs.addTab(tab_match, "MATCH")

        # TAB 3: DEBUG (Including CAPTURE SOURCE Diagnostic Table)
        tab_debug = QWidget()
        t3_layout = QVBoxLayout(tab_debug)
        t3_layout.setContentsMargins(6, 6, 6, 6)
        t3_layout.setSpacing(6)

        # Performance Metrics
        grp_perf = self._create_section_frame("PERFORMANCE FPS")
        gp_layout = QVBoxLayout(grp_perf)
        gp_layout.setSpacing(2)
        self.lbl_fps_capture = self._add_info_row(gp_layout, "Capture FPS:", "0.0")
        self.lbl_fps_preview = self._add_info_row(gp_layout, "Preview FPS:", "0.0")
        self.lbl_fps_vision = self._add_info_row(gp_layout, "Vision FPS:", "0.0")
        self.lbl_fps_ai = self._add_info_row(gp_layout, "AI FPS:", "0.0")
        self.lbl_fps_db = self._add_info_row(gp_layout, "Database FPS:", "0.0")
        self.lbl_perf_latency = self._add_info_row(gp_layout, "Latency:", "0.0 ms")
        self.lbl_perf_drops = self._add_info_row(gp_layout, "Frame Drops:", "0")
        self.lbl_perf_backlog = self._add_info_row(gp_layout, "Backlog:", "0")
        t3_layout.addWidget(grp_perf)

        # CAPTURE SOURCE Section
        grp_cs = self._create_section_frame("CAPTURE SOURCE")
        gcs_layout = QVBoxLayout(grp_cs)
        gcs_layout.setSpacing(2)
        self.lbl_cs_mode = self._add_info_row(gcs_layout, "Mode:", "REAL GAME")
        self.lbl_cs_target = self._add_info_row(gcs_layout, "Target:", "Rush Royale")
        self.lbl_cs_process = self._add_info_row(gcs_layout, "Process:", "WinRR.exe")
        self.lbl_cs_thwnd = self._add_info_row(gcs_layout, "Target HWND:", "0")
        self.lbl_cs_tpid = self._add_info_row(gcs_layout, "Target PID:", "0")
        self.lbl_cs_ahwnd = self._add_info_row(gcs_layout, "Assistant HWND:", "0")
        self.lbl_cs_valid = self._add_info_row(gcs_layout, "Target Valid:", "YES")
        self.lbl_cs_backend = self._add_info_row(gcs_layout, "Backend:", "DXGI")

        # Interactive Backend Selection
        row_backend_select = QWidget()
        rbs_layout = QHBoxLayout(row_backend_select)
        rbs_layout.setContentsMargins(2, 1, 2, 1)
        lbl_bs = QLabel("Режим захвата:")
        lbl_bs.setStyleSheet("font-size: 11px; color: #9FA7B3;")
        rbs_layout.addWidget(lbl_bs)
        rbs_layout.addStretch()
        self.combo_capture_backend = QComboBox()
        self.combo_capture_backend.addItem("AUTO (Рекомендуется)", "AUTO")
        self.combo_capture_backend.addItem("DXGI (Ультра FPS 70+)", "DXGI")
        self.combo_capture_backend.addItem("PrintWindow (Изоляция/Стрим)", "PrintWindow")
        self.combo_capture_backend.setStyleSheet("font-size: 11px; padding: 1px 4px;")
        cur_backend = getattr(self.config, "capture_backend", "AUTO")
        for idx in range(self.combo_capture_backend.count()):
            if self.combo_capture_backend.itemData(idx) == cur_backend:
                self.combo_capture_backend.setCurrentIndex(idx)
                break
        self.combo_capture_backend.currentIndexChanged.connect(self._on_capture_backend_changed)
        rbs_layout.addWidget(self.combo_capture_backend)
        gcs_layout.addWidget(row_backend_select)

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
        for column in range(5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column in range(5, 8):
            self.table_unit_inspect.setColumnHidden(column, True)
        for column, width in enumerate((36, 78, 36, 40, 46)):
            self.table_unit_inspect.setColumnWidth(column, width)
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
            "WAVE": "Распознанный босс/волна и таймер.",
            "MANA": "Текущее значение маны из OCR HUD.",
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
                QMessageBox.warning(
                    self,
                    "RECORDING START FAILED",
                    "No WinRR.exe window is bound. Select the game window first.",
                )
                return

            # Pre-flight check 2: Verify valid frame from buffer or live engine
            frame, _, _ = self.recorder.frame_buffer.get_latest_preview_frame()
            if frame is None and self.latest_raw_frame is None:
                frame, _ = self.recorder.capture.capture_frame()
                if frame is None or frame.size == 0:
                    QMessageBox.warning(
                        self,
                        "RECORDING START FAILED",
                        "RECORDING START FAILED\n\nReason:\nNo valid game frame captured from WinRR.exe.\nPlease ensure Rush Royale is running and not minimized.",
                    )
                    return

            # Pre-flight check 3: Verify SQLite database connectivity
            try:
                self.db._get_connection()
            except Exception as db_err:
                QMessageBox.critical(
                    self,
                    "RECORDING START FAILED",
                    f"RECORDING START FAILED\n\nReason:\nSQLite Database Error: {db_err}",
                )
                return

            mid = self.session_service.start_match()
            self.match_start_time = time.time()
            self.btn_start.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_stop.setEnabled(True)
            self.btn_gv_pause.setEnabled(True)
            self.btn_gv_stop.setEnabled(True)
            self._update_real_game_pipeline_state()
            logger.info(f"Match recording successfully initiated: {mid}")
            if self.video_bg is not None:
                # The live game frame covers the preview; pause decoding to keep
                # CPU for the vision pipeline.
                self.video_bg.set_active(False)
        except Exception as e:
            logger.error(f"Failed to start recording: {e}", exc_info=True)
            self._show_recording_error("Match Start", str(e), "STOPPED")

    def _pause_recording(self) -> None:
        try:
            if self.recorder.is_paused:
                self.session_service.resume_match()
                self.btn_pause.setText("PAUSE")
                self.btn_gv_pause.setText("PAUSE")
            else:
                self.session_service.pause_match()
                self.btn_pause.setText("RESUME")
                self.btn_gv_pause.setText("RESUME")
            self._update_real_game_pipeline_state()
        except Exception as e:
            logger.error(f"Error toggling recording pause: {e}", exc_info=True)
            self._show_recording_error("Pause/Resume", str(e), "CONTINUES")

    def _stop_recording(self) -> None:
        try:
            summary = self.session_service.finish_match(result="UNKNOWN") or {}
            self.btn_start.setEnabled(True)
            self.btn_pause.setEnabled(False)
            self.btn_stop.setEnabled(False)
            self.btn_gv_pause.setEnabled(False)
            self.btn_gv_stop.setEnabled(False)
            self.btn_pause.setText("PAUSE")
            self.btn_gv_pause.setText("PAUSE")
            self._update_real_game_pipeline_state()

            # Update preview badge
            self.preview_widget.set_recording_status(active=False)
            if self.video_bg is not None and bool(getattr(self.config, "background_video", True)):
                self.video_bg.set_active(True)

            # Requirement 17: Show RECORDING COMPLETE dialog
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
        except Exception as e:
            logger.error(f"Failed to stop recording: {e}", exc_info=True)
            self._show_recording_error("Match Stop", str(e), "STOPPED")

    def _show_recording_error(self, component: str, error_msg: str, recording_state: str) -> None:
        """Displays non-fatal RECORDING ERROR dialog."""
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle("RECORDING ERROR")
        msg_box.setText("RECORDING ERROR")
        msg_box.setInformativeText(
            f"Component:\n{component}\n\n"
            f"Error:\n{error_msg}\n\n"
            f"Recording state:\n{recording_state}"
        )
        btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
        btn_ok = msg_box.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
        msg_box.exec()
        if msg_box.clickedButton() == btn_retry:
            if component == "Match Start":
                self._start_recording()
            elif component == "Match Stop":
                self._stop_recording()

    def _open_calibration(self) -> None:
        """Opens CalibrationDialog safely without crashing or duplicate windows."""
        if self._calibration_open:
            return
        self._calibration_open = True
        def _on_calib_saved():
            if hasattr(self.recorder, "detector") and hasattr(self.recorder.detector, "update_calibration"):
                self.recorder.detector.update_calibration(self.config.calibration)
            self.preview_widget.set_calibration(self.config.calibration)

        try:
            CalibrationDialogManager.open_calibration(
                self.config,
                current_frame=self.latest_raw_frame,
                parent=self,
                on_saved=_on_calib_saved,
            )
        finally:
            self._calibration_open = False

    def _label_board_cell(self, row, column):
        if self.latest_game_state is None or self.latest_raw_frame is None:
            return
        cell = self.latest_game_state.board.cells[row]
        if cell.bbox is None:
            return
        x, y, w, h = cell.bbox
        crop = self.latest_raw_frame[max(0,y):max(0,y)+h, max(0,x):max(0,x)+w].copy()
        if crop.size == 0:
            return
        dlg = LabelingDialog(crop, self.dataset_manager, cell.label, self)
        dlg.provenance = {"match_id": self.recorder.current_match_id or "manual_session",
                          "cell": cell.label, "frame_id": self.latest_game_state.frame_id}
        if dlg.exec():
            with self.recorder._state_lock:
                self.recorder.detector.unit_detector.set_custom_templates(self.dataset_manager.labeled_templates)
                self.recorder.detector.reset_cache()

    def _capture_dataset_snapshot(self) -> None:
        if self.latest_raw_frame is None or self.latest_game_state is None:
            QMessageBox.warning(self, "Dataset", "No live frame available.")
            return
        try:
            res = self.dataset_manager.capture_review_snapshot(self.latest_raw_frame, self.latest_game_state)
        except Exception as exc:
            logger.exception("Dataset capture failed")
            QMessageBox.critical(self, "Dataset Capture Failed", str(exc))
            return
        self.snapshots_captured_count += res.get("cells_saved", 0)
        self.lbl_obs_snapshots.setText(str(self.snapshots_captured_count))
        QMessageBox.information(
            self, "Samples staged for review",
            f"Saved {res.get('cells_saved', 0)} cell crops for review. "
            "Nothing was added to the training templates."
        )

    def _save_raw_frame(self) -> None:
        """Saves untouched raw frame from capture backend before any scaling or overlays."""
        os.makedirs(os.path.join(self.config.base_dir, "debug"), exist_ok=True)
        target_path = os.path.join(self.config.base_dir, "debug", "raw_capture.png")
        saved = self.recorder.capture.save_raw_frame(target_path)
        if saved:
            QMessageBox.information(
                self, "Raw Frame Saved",
                f"Saved untouched backend frame to:\n{target_path}\n\n"
                f"Target HWND: {self.recorder.capture.target_hwnd}\n"
                f"Process: {self.recorder.capture.target_process_name}\n"
                f"Backend: {self.recorder.capture.capture_backend}"
            )
        else:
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
        dlg = WindowPickerDialog(self.recorder.capture, self)
        if dlg.exec():
            if dlg.selected_hwnd:
                self.recorder.capture.bind_window_by_hwnd(dlg.selected_hwnd)
                self._update_real_game_pipeline_state()

    def _open_replay(self) -> None:
        ReplayWindowManager.open_replay(self.db, parent=self)

    def _open_asset_scanner(self) -> None:
        dlg = AssetScannerDialog(parent=self)
        dlg.scan_completed.connect(self._on_asset_scan_completed)
        dlg.exec()

    def _on_asset_scan_completed(self, summary: dict) -> None:
        try:
            if hasattr(self.recorder, "detector") and hasattr(self.recorder.detector, "unit_detector"):
                self.recorder.detector.unit_detector.reload_reference_library()
        except Exception as e:
            logger.debug(f"Error reloading reference library: {e}")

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
    # 30 FPS DECOUPLED PREVIEW TICK
    # ----------------------------------------------------
    def _on_preview_tick(self) -> None:
        if self.feed_paused:
            return

        frame, frame_id, _ = self.recorder.frame_buffer.get_latest_preview_frame()
        if frame is None or frame.size == 0:
            return
        if frame_id == self._last_preview_frame_id:
            return
        self._last_preview_frame_id = frame_id

        self.latest_raw_frame = frame.copy()
        self._preview_frames_count += 1

        now = time.time()
        if now - self._preview_fps_timer >= 1.0:
            self.preview_fps = round(self._preview_frames_count / (now - self._preview_fps_timer), 1)
            self._preview_frames_count = 0
            self._preview_fps_timer = now

        # Send frame to GamePreviewWidget for smooth rendering
        backend = self.recorder.capture.capture_backend
        screen_state = self.latest_game_state.game_screen_state if self.latest_game_state else "IN_MATCH"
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

    # ----------------------------------------------------
    # PERIODIC STATS & DIAGNOSTICS TICK (1.0s)
    # ----------------------------------------------------
    def _on_stats_tick(self) -> None:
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
        self.lbl_fps_db.setText(f"{perf.get('db_fps', 0.0):.1f}")
        cap_ms = perf.get("capture_latency_ms", 0.0)
        ai_ms = perf.get("vision_latency_ms", 0.0) + perf.get("ai_latency_ms", 0.0)
        self.lbl_perf_latency.setText(f"{ai_ms:.1f} ms (Cap: {cap_ms:.1f} ms)")
        self.lbl_perf_drops.setText(f"{perf.get('frame_drops', 0)} (Vision skip)")
        self.lbl_perf_backlog.setText(str(perf.get("frame_backlog", 0)))

        # Update Capture Source Table
        cs = self.recorder.capture.get_capture_source_info()
        self.lbl_cs_mode.setText(cs.get("mode", "REAL GAME"))
        self.lbl_cs_target.setText(cs.get("target_title", "Rush Royale"))
        self.lbl_cs_process.setText(cs.get("target_process", "WinRR.exe"))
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

    def _update_real_game_pipeline_state(self) -> None:
        diag = self.recorder.capture.get_diagnostics()
        target_bound = diag.get("target_hwnd", 0) != 0 and diag.get("target_process", "") != "None"
        capture_running = self.recorder.is_running and not self.feed_paused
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
            events = self.recorder.actions_recorded_count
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
        self.frame_received.emit(state, frame, fps)

    def _on_recorder_action(self, action: ActionRecord) -> None:
        self.action_received.emit(action)

    def _on_recorder_shadow(self, comp: ShadowComparison) -> None:
        self.shadow_received.emit(comp)

    def _on_recorder_shadow_state(self, explanation: Optional[ShadowExplanation], status: str) -> None:
        self.shadow_state_received.emit(explanation, status)

    @pyqtSlot(object, object, float)
    def _handle_frame(self, state: GameState, frame: np.ndarray, fps: float) -> None:
        """Apply a captured frame without letting one bad UI update kill Qt."""
        try:
            self._handle_frame_impl(state, frame, fps)
        except Exception:
            logger.exception("Frame UI update failed; continuing with the next frame")

    def _handle_frame_impl(self, state: GameState, frame: np.ndarray, fps: float) -> None:
        self.latest_game_state = state

        # STRICT ZERO FALSE DATA RULE
        if state.wave is not None:
            wave_text = str(int(state.wave)) if isinstance(state.wave, float) and state.wave.is_integer() else str(state.wave)
            self.lbl_wave.setText(wave_text)
            self.lbl_wave.setProperty("class", "metric-value")
        else:
            self.lbl_wave.setText("UNKNOWN")
            self.lbl_wave.setProperty("class", "metric-unknown")

        if state.mana is not None:
            self.lbl_mana.setText(str(state.mana))
            self.lbl_mana.setProperty("class", "metric-value")
        else:
            self.lbl_mana.setText("UNKNOWN")
            self.lbl_mana.setProperty("class", "metric-unknown")

        self.lbl_board.setText(f"{state.occupied_cells_count} / 15")
        danger = state.danger_level if state.danger_level is not None else 0.0
        self.lbl_danger.setText(f"{int(danger * 100)}%")

        if state.hero is not None and state.hero != "UNKNOWN":
            self.lbl_hero.setText(state.hero)
            self.lbl_hero.setProperty("class", "metric-value")
        else:
            self.lbl_hero.setText("UNKNOWN")
            self.lbl_hero.setProperty("class", "metric-unknown")

        if state.overall_confidence > 0:
            self.lbl_conf.setText(f"{int(state.overall_confidence * 100)}%")
            self.lbl_conf.setProperty("class", "metric-value")
        else:
            self.lbl_conf.setText("UNKNOWN")
            self.lbl_conf.setProperty("class", "metric-unknown")

        for lbl in (self.lbl_wave, self.lbl_mana, self.lbl_hero, self.lbl_conf):
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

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
            state.unit_detections
            and hasattr(self, "table_unit_inspect")
            and state.frame_id != self._last_inspect_frame_id
        ):
            self._last_inspect_frame_id = state.frame_id
            for i, det in enumerate(state.unit_detections[:15]):
                self.table_unit_inspect.setItem(i, 0, QTableWidgetItem(det.cell or "?"))
                self.table_unit_inspect.setItem(i, 1, QTableWidgetItem(det.unit))
                self.table_unit_inspect.setItem(i, 2, QTableWidgetItem(f"★{det.rank}" if det.rank > 0 else "-"))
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

    @pyqtSlot(object)
    def _handle_action(self, action: ActionRecord) -> None:
        """Render an action event without allowing a malformed event to kill Qt."""
        try:
            self._handle_action_impl(action)
        except Exception:
            logger.exception("Action UI update failed; continuing with the next event")

    def _handle_action_impl(self, action: ActionRecord) -> None:
        item_text = f"[{time.strftime('%H:%M:%S', time.localtime(action.timestamp))}] {action.action.value}"
        if action.source_cell and action.target_cell:
            item_text += f" {action.source_cell} -> {action.target_cell}"
        if action.unit_type:
            item_text += f" ({action.unit_type})"

        item = QListWidgetItem(item_text)
        self.list_actions.insertItem(0, item)
        if self.list_actions.count() > 100:
            self.list_actions.takeItem(self.list_actions.count() - 1)
        self.last_event_text = item_text
        self.lbl_obs_last_event.setText(item_text[:24])
        self._refresh_observation_statistics()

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

    @pyqtSlot(object, str)
    def _handle_shadow_state(self, explanation: Optional[ShadowExplanation], status: str) -> None:
        """Receives a complete Shadow AI snapshot on the UI thread."""
        try:
            self._handle_shadow_state_impl(explanation, status)
        except Exception as e:
            logger.exception("Shadow state UI update failed: %s", e)

    def _handle_shadow_state_impl(self, explanation: Optional[ShadowExplanation], status: str) -> None:
        self._last_explanation = explanation
        self._last_shadow_status = status or "WAITING FOR VALID STATE"
        recommendations = getattr(self.recorder.shadow_ai, "last_recommendations", [])
        top_rec = recommendations[0] if recommendations else None
        self.preview_widget.set_active_recommendation(top_rec)

        # Automated Action Execution (when enabled by user in AUTO mode)
        if (
            hasattr(self, "auto_controller")
            and self.auto_controller.enabled
            and getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO
            and self.latest_game_state is not None
        ):
            target_hwnd = getattr(self.recorder.capture, "target_hwnd", 0)
            calib = getattr(self.recorder.detector, "calib", None) or getattr(self.config, "calibration", None)
            viewport_offset = getattr(self.recorder.detector, "last_viewport", None)

            # Robust action type parsing (matches Enum or string)
            rec_act = getattr(top_rec, "action_type", None)
            rec_act_val = getattr(rec_act, "value", str(rec_act) if rec_act else "")

            # Check Auto-Summon:
            # Executes if AI recommends SUMMON or if user checked chk_auto_summon and can_summon succeeds
            auto_summon_checked = getattr(self, "chk_auto_summon", None) and self.chk_auto_summon.isChecked()
            is_rec_summon = top_rec is not None and (
                rec_act == PlayerActionType.SUMMON or rec_act_val.upper() == "SUMMON"
            )

            occupied_count = getattr(self.latest_game_state, "occupied_cells_count", 0)
            if occupied_count == 0 and hasattr(self.latest_game_state, "board") and self.latest_game_state.board:
                occupied_count = sum(1 for c in self.latest_game_state.board.cells if getattr(c, "occupied", False))

            # Tactical check: Shaman pairs are high-priority boost merges
            top_rec_unit = getattr(top_rec, "unit_type", "") if top_rec else ""
            is_rec_merge = top_rec is not None and (
                rec_act == PlayerActionType.MERGE or rec_act_val.upper() == "MERGE"
            )
            is_shaman_boost = is_rec_merge and (top_rec_unit or "").lower() == "shaman"

            action_executed = False

            # Priority 1: Shaman boost merge is executed immediately
            if is_shaman_boost:
                can_exec, reason = self.auto_controller.can_merge(
                    state=self.latest_game_state,
                    recommendation=top_rec,
                    target_hwnd=target_hwnd,
                )
                if can_exec and top_rec.source_cell and top_rec.target_cell:
                    logger.info(
                        f"Auto-Merge executing Shaman boost: {top_rec.source_cell} -> {top_rec.target_cell}"
                    )
                    self.auto_controller.execute_merge_async(
                        source_cell=top_rec.source_cell,
                        target_cell=top_rec.target_cell,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    action_executed = True

            # Priority 2: Board filling (< 11 pawns) -> prioritize summoning to maintain DPS
            if not action_executed and occupied_count < 11:
                if auto_summon_checked or is_rec_summon:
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
                        )
                        if summoned:
                            self.last_event_text = "Призыв пешки..."
                            self.lbl_obs_last_event.setText("Призыв...")
                            action_executed = True

            # Priority 3: When board is well populated (>= 11 pawns), prioritize merging
            if not action_executed and is_rec_merge:
                can_exec, reason = self.auto_controller.can_merge(
                    state=self.latest_game_state,
                    recommendation=top_rec,
                    target_hwnd=target_hwnd,
                )
                if can_exec and top_rec.source_cell and top_rec.target_cell:
                    logger.info(
                        f"Auto-Merge executing recommendation: {top_rec.source_cell} -> {top_rec.target_cell} "
                        f"({top_rec.confidence_pct}%)"
                    )
                    self.auto_controller.execute_merge_async(
                        source_cell=top_rec.source_cell,
                        target_cell=top_rec.target_cell,
                        target_hwnd=target_hwnd,
                        calib=calib,
                        viewport_offset=viewport_offset,
                    )
                    action_executed = True

            # Priority 4: Late summon when board >= 11 pawns and no merge was executed
            if not action_executed and (auto_summon_checked or is_rec_summon):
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
                    )
                    if summoned:
                        self.last_event_text = "Призыв пешки..."
                        self.lbl_obs_last_event.setText("Призыв...")
                        action_executed = True

    # ----------------------------------------------------
    # AUTO-MERGE CONTROLLER SLOTS
    # ----------------------------------------------------
    @pyqtSlot(bool)
    def _on_auto_summon_toggled(self, checked: bool) -> None:
        """Saves auto-summon preference to configuration."""
        self.config.auto_summon_enabled = checked
        if getattr(self.config, "save_on_close", True):
            try:
                self.config.save()
            except Exception:
                pass

    def _on_capture_backend_changed(self, index: int) -> None:
        """Handles manual user selection of capture backend from UI."""
        if not hasattr(self, "combo_capture_backend"):
            return
        backend = self.combo_capture_backend.itemData(index)
        if backend:
            self.config.capture_backend = backend
            if hasattr(self, "recorder") and hasattr(self.recorder, "capture"):
                self.recorder.capture.set_preferred_backend(backend)
            if getattr(self.config, "save_on_close", True):
                try:
                    self.config.save()
                except Exception:
                    pass
            logger.info(f"Switched capture backend to: {backend}")

    def _on_merge_mode_combo_changed(self, index: int) -> None:
        if not hasattr(self, "combo_merge_mode"):
            return
        mode = self.combo_merge_mode.itemData(index)
        if mode:
            self.config.merge_mode = mode
            self._apply_merge_mode(mode)

    def _apply_merge_mode(self, mode: MergeMode) -> None:
        """Applies MergeMode to controller, combo, buttons, and status labels."""
        if hasattr(self, "combo_merge_mode"):
            self.combo_merge_mode.blockSignals(True)
            for idx in range(self.combo_merge_mode.count()):
                if self.combo_merge_mode.itemData(idx) == mode:
                    self.combo_merge_mode.setCurrentIndex(idx)
                    break
            self.combo_merge_mode.blockSignals(False)

        if mode == MergeMode.AUTO:
            if hasattr(self, "auto_controller"):
                self.auto_controller.enable()
            self._update_auto_merge_ui("АВТО: ВКЛ [F9]", True)
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(False)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText("[ACTIVE] Auto-Merge Emulation (ESC to stop)")
                self.lbl_locked.setStyleSheet("color: #FF7B60; font-weight: 700;")
        elif mode == MergeMode.SEMI_AUTO:
            if hasattr(self, "auto_controller"):
                self.auto_controller.disable()
            self._update_auto_merge_ui("АВТО: ВЫКЛ [F9]", False)
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(True)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText("[SEMI-AUTO] F8 / Space to merge")
                self.lbl_locked.setStyleSheet("color: #76B4FF; font-weight: 700;")
        else:  # MANUAL
            if hasattr(self, "auto_controller"):
                self.auto_controller.disable()
            self._update_auto_merge_ui("АВТО: ВЫКЛ [F9]", False)
            if hasattr(self, "btn_single_merge"):
                self.btn_single_merge.setEnabled(True)
            if hasattr(self, "lbl_locked"):
                self.lbl_locked.setText("[MANUAL] Tips only (F8/Space to merge)")
                self.lbl_locked.setStyleSheet("")

    @pyqtSlot()
    def _execute_single_merge_now(self) -> None:
        """Executes a single recommended merge on-demand (Semi-Auto / Hotkey)."""
        if not hasattr(self, "auto_controller"):
            return
        recommendations = getattr(self.recorder.shadow_ai, "last_recommendations", [])
        top_rec = recommendations[0] if recommendations else None
        if not top_rec or not self.latest_game_state:
            self.last_event_text = "Нет ходов для слияния"
            self.lbl_obs_last_event.setText("Нет ходов для слияния")
            return

        target_hwnd = getattr(self.recorder.capture, "target_hwnd", 0)
        calib = getattr(self.recorder.detector, "calib", None)
        viewport_offset = getattr(self.recorder.detector, "last_viewport", None)

        can_exec, reason = self.auto_controller.can_merge(
            state=self.latest_game_state,
            recommendation=top_rec,
            target_hwnd=target_hwnd,
            ignore_enabled=True,
        )
        if not can_exec:
            logger.info(f"Cannot merge on-demand: {reason}")
            self.last_event_text = f"Блок: {reason}"
            self.lbl_obs_last_event.setText(f"Блок: {reason[:16]}")
            return

        logger.info(f"Executing single merge: {top_rec.source_cell} -> {top_rec.target_cell}")
        self.auto_controller.execute_merge_async(
            source_cell=top_rec.source_cell,
            target_cell=top_rec.target_cell,
            target_hwnd=target_hwnd,
            calib=calib,
            viewport_offset=viewport_offset,
        )

    @pyqtSlot()
    def _execute_single_summon_now(self) -> None:
        """Executes a single unit summon on-demand (Hotkey F7)."""
        if not hasattr(self, "auto_controller"):
            return
        if not self.latest_game_state:
            self.last_event_text = "Нет состояния игры"
            self.lbl_obs_last_event.setText("Нет состояния")
            return

        target_hwnd = getattr(self.recorder.capture, "target_hwnd", 0)
        calib = getattr(self.recorder.detector, "calib", None)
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
        self.auto_controller.execute_summon_async(
            target_hwnd=target_hwnd,
            calib=calib,
            viewport_offset=viewport_offset,
        )

    @pyqtSlot()
    def _toggle_auto_merge(self) -> None:
        """Toggles automated pawn merging via F9 or button click."""
        if not hasattr(self, "auto_controller"):
            return
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO:
            new_mode = MergeMode.MANUAL
        else:
            new_mode = MergeMode.AUTO
        self.config.merge_mode = new_mode
        self._apply_merge_mode(new_mode)
        log_msg = "Auto-Merge enabled" if new_mode == MergeMode.AUTO else "Auto-Merge disabled"
        self.last_event_text = log_msg
        self.lbl_obs_last_event.setText(log_msg)

    @pyqtSlot()
    def _emergency_stop_auto_merge(self) -> None:
        """Instantly aborts auto-merge, releases mouse, and sets mode to MANUAL."""
        if not hasattr(self, "auto_controller"):
            return
        self.auto_controller.emergency_stop()
        self.config.merge_mode = MergeMode.MANUAL
        self._apply_merge_mode(MergeMode.MANUAL)
        self.last_event_text = "EMERGENCY STOP (ESC)"
        self.lbl_obs_last_event.setText("EMERGENCY STOP (ESC)")

    @pyqtSlot(str, bool)
    def _update_auto_merge_ui(self, status_text: str, is_active: bool) -> None:
        """Updates UI elements when auto-merge state changes."""
        if hasattr(self, "btn_auto_merge"):
            self.btn_auto_merge.setText(status_text)
            self.btn_auto_merge.setChecked(is_active)
            if is_active:
                self.btn_auto_merge.setStyleSheet(
                    "QPushButton { background: #B83226; color: #FFFFFF; font-weight: 800; border: 1px solid #FF5E4D; border-radius: 4px; padding: 5px; } "
                    "QPushButton:hover { background: #D93B2B; }"
                )
            else:
                self.btn_auto_merge.setStyleSheet(
                    "QPushButton { background: #1E232E; color: #9EABB8; font-weight: 700; border: 1px solid #333C4D; border-radius: 4px; padding: 5px; } "
                    "QPushButton:hover { background: #2A3241; color: #FFFFFF; }"
                )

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
        except Exception as e:
            logger.debug(f"Error handling auto-merge event: {e}")
