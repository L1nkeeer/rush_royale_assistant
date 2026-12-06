"""
Decoupled Multi-Threaded Game Recorder and Worker Manager.
Separates:
1. Capture Thread (Hardware speed, >= 30 FPS preferred)
2. Fast Frame Buffer (Latest frame only, 0 backlog, drops old frames)
3. Vision Worker Thread (10-15 FPS on calibrated ROIs with fast cell change detection)
4. AI Worker Thread (4-6 FPS on state changes with state hashing)
5. Database Worker Thread (Asynchronous queue-based writes)
6. Worker Watchdog (Automatic isolated restarts for hanging threads with generation tracking)
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
import uuid
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import psutil

from concurrent.futures import ThreadPoolExecutor

from ai.move_evaluator import MoveEvaluator
from ai.shadow_ai import ShadowAI, ShadowComparison, ShadowExplanation
from app.config import AssistantConfig, MergeMode
from data.database import Database
from data.replay_buffer import RollingReplayBuffer
from data.storage import ScreenshotStorage
from data.training_logger import MatchTrainingLogger, ReadOnlyInputTracker
from data.watchdog import WorkerWatchdog
from game.action import ActionRecord, PlayerActionType
from game.combat_tracker import CombatTracker
from game.diff_tracker import DiffTracker
from game.game_state import Board, GameState
from memory.live_source import MemoryBoardSource
from vision.board_detector import BoardDetector
from vision.frame_buffer import FastFrameBuffer
from vision.screen_capture import ScreenCaptureEngine

logger = logging.getLogger("Recorder")


class RecordingSessionState(str, Enum):
    NOT_RECORDING = "NOT RECORDING"
    STARTING = "STARTING"
    RECORDING = "RECORDING"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


class MatchRecorder:
    def __init__(
        self,
        config: AssistantConfig,
        database: Database,
        storage: ScreenshotStorage,
        capture_engine: Optional[ScreenCaptureEngine] = None,
        board_detector: Optional[BoardDetector] = None,
    ):
        self.config = config
        self.db = database
        self.storage = storage

        # Core Engines
        self.capture = capture_engine or ScreenCaptureEngine(
            target_window_title=config.target_window_title,
            source=config.capture_source,
            preferred_backend=getattr(config, "capture_backend", "AUTO"),
            max_fps=getattr(config, "capture_fps", 60.0),
            # The pre-preview copy up to now made two 1080p copies per frame
            # (here + in the preview tick). The preview owns its own copy and
            # the raw-frame debug dump is off the hot path, so hand the capture
            # buffer straight through and save ~0.5 ms/frame.
            raw_frame_copy=False,
            target_process_names=getattr(config, "target_process_names", None),
        )
        self.detector = board_detector or BoardDetector(
            calibration=config.calibration,
            confidence_threshold=config.confidence_threshold,
            deck_units=config.deck_units,
            classifier_model=config.classifier_model,
        )
        self.diff_tracker = DiffTracker(stabilization_frames=2)
        self.replay_buffer = RollingReplayBuffer(
            buffer_seconds=config.rolling_buffer_seconds,
            fps=max(8, config.vision_fps),
            frame_fps=config.replay_frame_fps,
            full_resolution=config.replay_full_resolution,
        )
        self.shadow_ai = ShadowAI(self.db)
        shared_evaluator = MoveEvaluator(config=self.config)
        self.shadow_ai.move_evaluator = shared_evaluator
        rec_engine = getattr(self.shadow_ai, "recommendation_engine", None)
        if rec_engine is not None:
            rec_engine.evaluator = shared_evaluator
        self.combat_tracker = CombatTracker()

        # Optional memory board source.  The reader lives in its own thread: a
        # heap scan inside it can take seconds and must never stall vision.
        eff_board_mode = "CV" if getattr(config, "is_mock", False) else getattr(config, "board_source", "MEMORY")
        self.board_source = MemoryBoardSource(
            mode=eff_board_mode,
            poll_hz=float(getattr(config, "memory_poll_hz", 10.0) or 10.0),
        )

        # Buffer & Watchdog
        self.frame_buffer = FastFrameBuffer()
        self.watchdog = WorkerWatchdog(timeout_sec=5.0)

        # Thread Control & Generation Tracking (Phase 19)
        self._running = False
        self._paused = False
        # Without an initial state stop_recording()/closeEvent raised
        # AttributeError on a recorder that never started.
        self.recording_state: RecordingSessionState = RecordingSessionState.NOT_RECORDING
        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._stable_frame = None
        self._candidate_frame = None
        self._media_executor = None
        self.match_end_time = None

        self._capture_gen = 0
        self._vision_gen = 0
        self._ai_gen = 0
        self._db_gen = 0

        self._capture_stop = threading.Event()
        self._vision_stop = threading.Event()
        self._ai_stop = threading.Event()
        self._db_stop = threading.Event()
        self._restart_pending: set[str] = set()

        # Worker Threads
        self._capture_thread: Optional[threading.Thread] = None
        self._vision_thread: Optional[threading.Thread] = None
        self._ai_thread: Optional[threading.Thread] = None
        self._db_thread: Optional[threading.Thread] = None
        self._db_queue: queue.Queue = queue.Queue()

        # Performance & FPS Metrics
        self.capture_fps: float = 0.0
        self.vision_fps: float = 0.0
        self.ai_fps: float = 0.0
        self.db_fps: float = 0.0
        self.vision_latency_ms: float = 0.0
        self.ai_latency_ms: float = 0.0
        self.db_writes_count: int = 0

        # State management
        self.recording_error_count: int = 0
        self.screenshots_saved_count: int = 0
        self.states_recorded_count: int = 0
        self.actions_recorded_count: int = 0
        self.match_start_time: Optional[float] = None
        self.last_error_component: str = ""
        self.last_error_message: str = ""
        self._finalized: bool = False

        # Per-match live action counters (strictly reset per match)
        self.match_actions_count: int = 0
        self.match_merges_count: int = 0
        self.match_summons_count: int = 0
        self.match_upgrades_count: int = 0
        self.match_abilities_count: int = 0
        self.match_hero_abilities_count: int = 0
        self.match_swaps_count: int = 0
        self.match_consumes_count: int = 0
        self.match_rejected_other_count: int = 0
        self._match_seen_units: List[str] = []

        self.current_match_id: Optional[str] = None
        self.latest_state: Optional[GameState] = None
        self.previous_verified_state: Optional[GameState] = None
        self.last_frame: Optional[np.ndarray] = None
        self.frame_count: int = 0
        self._last_ai_state_hash: Optional[str] = None
        self._match_start_state_logged: bool = False
        self._last_logged_wave: int = 0
        self.training_logger = MatchTrainingLogger(self.config.data_dir)
        self.input_tracker = ReadOnlyInputTracker(
            calib=getattr(self.detector, "calib", None) or getattr(self.config, "calibration", None)
        )

        # Callbacks for UI
        self.on_frame_processed: Optional[Callable[[GameState, np.ndarray, float], None]] = None
        self.on_action_recorded: Optional[Callable[[ActionRecord], None]] = None
        self.on_shadow_comparison: Optional[Callable[[ShadowComparison], None]] = None
        self.on_shadow_state: Optional[Callable[[Optional[ShadowExplanation], str, List[Any]], None]] = None

        # Register workers with watchdog
        self.watchdog.register_worker("capture", self._restart_capture_worker)
        self.watchdog.register_worker("vision", self._restart_vision_worker)
        self.watchdog.register_worker("ai", self._restart_ai_worker)
        self.watchdog.register_worker("database", self._restart_db_worker)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def db_queue_size(self) -> int:
        try:
            return self._db_queue.qsize()
        except Exception:
            return 0

    def get_live_match_stats(self) -> Dict[str, Any]:
        """Returns live statistics strictly for the current ongoing match."""
        with self._state_lock:
            return {
                "duration_sec": time.time() - self.match_start_time if (self.match_start_time and self._running) else 0.0,
                "actions": self.match_actions_count,
                "merges": self.match_merges_count,
                "summons": self.match_summons_count,
                "upgrades": self.match_upgrades_count,
                "abilities": self.match_abilities_count,
                "hero_abilities": self.match_hero_abilities_count,
                "swaps": self.match_swaps_count,
                "consumes": self.match_consumes_count,
                "rejected_other": self.match_rejected_other_count,
                "states": self.states_recorded_count,
                "screenshots": self.screenshots_saved_count,
                "errors": self.recording_error_count,
            }

    def start_recording(self, match_id: Optional[str] = None) -> str:
        """Starts all decoupled worker threads with strict pre-flight validation."""
        with self._lock:
            if self._running:
                return self.current_match_id or ""

            if any(t and t.is_alive() for t in (self._capture_thread, self._vision_thread, self._ai_thread, self._db_thread)) or self._db_queue.unfinished_tasks:
                raise RuntimeError("Previous recording has not finished stopping; retry STOP first.")
            self.recording_state = RecordingSessionState.STARTING
            self.recording_error_count = 0
            self.screenshots_saved_count = 0
            self.states_recorded_count = 0
            self.actions_recorded_count = 0
            self.match_actions_count = 0
            self.match_merges_count = 0
            self.match_summons_count = 0
            self.match_upgrades_count = 0
            self.match_abilities_count = 0
            self.match_hero_abilities_count = 0
            self.match_swaps_count = 0
            self.match_consumes_count = 0
            self.match_rejected_other_count = 0
            self._match_seen_units = []
            self.last_error_component = ""
            self.last_error_message = ""
            self.match_start_time = time.time()

            # Pre-flight check: database connection
            try:
                self.db._get_connection().close()
            except Exception as db_err:
                self.recording_state = RecordingSessionState.ERROR
                self.last_error_component = "SQLite"
                self.last_error_message = f"Database inaccessible: {db_err}"
                logger.error(f"Recording start pre-flight failed (SQLite): {db_err}")
                raise RuntimeError(self.last_error_message)

            self.current_match_id = match_id or f"match_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

            try:
                self._running = True
                self._paused = False
                self._media_executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="MediaWriter"
                )
                self.last_frame = None
                self.latest_state = None
                self.previous_verified_state = None
                self._stable_frame = None
                self._candidate_frame = None
                self.match_end_time = None
                self.shadow_ai.reset()
                self.combat_tracker.reset()
                self.detector.reset_cache()
                self.frame_count = 0
                self._last_ai_state_hash = None
                self._match_start_state_logged = False
                self._last_logged_wave = 0
                self.diff_tracker.reset()
                self.diff_tracker.set_match_start_time(self.match_start_time)
                self.training_logger.start_match(self.current_match_id, self.match_start_time)
                if hasattr(self.capture, "target_hwnd"):
                    self.input_tracker.set_target_hwnd(getattr(self.capture, "target_hwnd", 0) or 0)
                self.input_tracker.start()
                self.replay_buffer.clear()
                self.frame_buffer.reset()
                self._finalized = False

                # Clear stop signals
                self._capture_stop = threading.Event()
                self._vision_stop = threading.Event()
                self._ai_stop = threading.Event()
                self._db_stop = threading.Event()

                # Start Workers with generation 1
                self._capture_gen += 1
                self._vision_gen += 1
                self._ai_gen += 1
                self._db_gen += 1

                self._capture_thread = threading.Thread(
                    target=self._capture_worker, args=(self._capture_gen, self._capture_stop),
                    daemon=True, name="CaptureThread"
                )
                self._vision_thread = threading.Thread(
                    target=self._vision_worker, args=(self._vision_gen, self._vision_stop),
                    daemon=True, name="VisionThread"
                )
                self._ai_thread = threading.Thread(
                    target=self._ai_worker, args=(self._ai_gen, self._ai_stop),
                    daemon=True, name="AIThread"
                )
                self._db_thread = threading.Thread(
                    target=self._db_worker, args=(self._db_gen, self._db_stop),
                    daemon=True, name="DatabaseThread"
                )

                self._db_queue.put(("create_match", (self.current_match_id, self.config.capture_source.value)))
                self._capture_thread.start()
                self._vision_thread.start()
                self._ai_thread.start()
                self._db_thread.start()

                self.watchdog.start()
            except Exception as start_err:
                self._running = False
                self.recording_state = RecordingSessionState.ERROR
                self.last_error_component = "Recorder"
                self.last_error_message = str(start_err)
                for stop_ev in (self._capture_stop, self._vision_stop, self._ai_stop, self._db_stop):
                    if stop_ev is not None:
                        stop_ev.set()
                try:
                    self.input_tracker.stop()
                except Exception:
                    pass
                if self._media_executor is not None:
                    try:
                        self._media_executor.shutdown(wait=False)
                    except Exception:
                        pass
                    self._media_executor = None
                while not self._db_queue.empty():
                    try:
                        self._db_queue.get_nowait()
                        self._db_queue.task_done()
                    except queue.Empty:
                        break
                raise
            self.recording_state = RecordingSessionState.RECORDING
            logger.info(f"Decoupled pipeline started for match: {self.current_match_id} (State: RECORDING)")
            self._boost_game_priority()
            return self.current_match_id

    def _boost_game_priority(self) -> None:
        """Raises the game (emulator) process priority to ABOVE_NORMAL.

        The assistant runs while the emulator renders at 100% CPU on integrated
        graphics; the Windows scheduler starves the game with a short quantum, which
        shows up as in-fight frame drops (8-2 FPS).  Giving the game a longer quantum
        returns several FPS in the heavy moments.  HIGH_PRIORITY_CLASS is deliberately
        avoided: it starves input/hardware services and can make the whole desktop
        unresponsive.
        """
        try:
            pid = getattr(self.capture, "target_pid", 0) or 0
            proc = psutil.Process(pid) if pid else None
            if pid and not psutil.pid_exists(pid):
                proc = None
        except Exception:
            proc = None

        if proc is None:
            # No PID bound yet; fall back to the process-name allowlist.
            try:
                names = [n.lower() for n in getattr(self.capture, "target_process_names", ()) or ()]
                for p in psutil.process_iter(attrs=["pid", "name"]):
                    try:
                        if (p.info.get("name") or "").lower() in names:
                            proc = p
                            break
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
            except Exception:
                proc = None

        if proc is None or proc.pid == os.getpid():
            return
        try:
            current = proc.nice()
            target = psutil.ABOVE_NORMAL_PRIORITY_CLASS
            if current == target:
                return  # already set; avoid churn
            proc.nice(target)
            logger.info(
                f"Boosted game process priority: {proc.name()} (PID {proc.pid}) "
                f"priority {current} -> {target}"
            )
        except Exception as e:
            # Non-fatal: capture/AI must keep running even if the priority tweak fails.
            logger.debug(f"Failed to boost game priority (PID {getattr(proc, 'pid', None)}): {e}")

    def pause_recording(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._paused = True
            self.recording_state = RecordingSessionState.PAUSED
            logger.info("Recorder paused (State: PAUSED).")

    def resume_recording(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._paused = False
            self.recording_state = RecordingSessionState.RECORDING
            logger.info("Recorder resumed (State: RECORDING).")

    def set_board_source_mode(self, mode: str) -> None:
        """Switch the board source at runtime (CV / memory / auto)."""
        self.config.board_source = str(mode or "CV").strip().upper()
        self.board_source.set_mode(self.config.board_source)
        logger.info(f"Board source switched to: {self.config.board_source}")

    def shutdown_board_source(self) -> None:
        try:
            self.board_source.stop()
        except Exception:
            logger.debug("memory board source stop failed", exc_info=True)

    def is_video_capture_dormant(self) -> bool:
        """Returns True if DXGI screen capture should sleep without grabbing frames.

        When in AUTO merge mode (or when video capture is disabled in settings),
        pawn reading is handled entirely by direct memory, so skipping desktop duplication
        saves 100% of GPU texture transfers and keeps the game's FPS high.
        """
        if getattr(self.config, "video_capture_disabled", False):
            return True
        if getattr(self.config, "merge_mode", MergeMode.MANUAL) == MergeMode.AUTO:
            if getattr(self.board_source, "mode", "CV") in ("MEMORY", "AUTO"):
                return True
        return False

    def detect_match_result(self) -> str:
        """Best-effort outcome from the memory source's game-over latch.

        UI STOP and window close cannot know the result; the memory reader
        latches the game's own game-over banner, so a labeled MATCH_OVER
        beats an UNKNOWN row in the training log.  No banner -> UNKNOWN.
        """
        getter = getattr(self.board_source, "status", None)
        if getter is None:
            return "UNKNOWN"
        try:
            status = getter() or {}
        except Exception:
            logger.debug("match result probe failed", exc_info=True)
            return "UNKNOWN"
        return "MATCH_OVER" if status.get("match_over") else "UNKNOWN"

    def stop_recording(self, result: str = "UNKNOWN") -> Dict[str, Any]:
        """Stop producers before finalizing, with bounded waits and explicit failures."""
        if result in ("", "UNKNOWN"):
            # Callers that cannot know the outcome (UI STOP, window close)
            # probe the memory source instead of writing a silent UNKNOWN.
            result = self.detect_match_result()
        if self.recording_state in (RecordingSessionState.NOT_RECORDING, RecordingSessionState.COMPLETED):
            return self.get_session_summary()
        with self._lock:
            self.recording_state = RecordingSessionState.STOPPING
            self._running = False
            self._paused = False
            for evt in (self._capture_stop, self._vision_stop, self._ai_stop):
                evt.set()
        self.watchdog.stop()
        self.input_tracker.stop()
        deadline = time.monotonic() + 8.0
        for worker in (self._capture_thread, self._vision_thread, self._ai_thread):
            if worker and worker.is_alive():
                worker.join(max(0.1, deadline - time.monotonic()))
        if any(t and t.is_alive() for t in (self._capture_thread, self._vision_thread, self._ai_thread)):
            # Release the writer now: a "STOPPING" thread that never returns
            # used to leave the ThreadPoolExecutor (a non-daemon thread) alive
            # until interpreter exit, which then hung the app.
            self._release_media_executor(wait=False)
            self.recording_state = RecordingSessionState.ERROR
            raise RuntimeError("Worker is still stopping. Recording retained; retry STOP after it returns.")

        if not self._finalized:
            self._finalized = True
            self.match_end_time = time.time()
            self._queue_ready_replays(final=True)
            if self.current_match_id:
                with self._state_lock:
                    last_frame = self.last_frame
                    latest_state = self.latest_state
                if last_frame is not None:
                    self._save_frame(last_frame, "match_end")
                if latest_state:
                    self._db_queue.put(("log_game_state", (self.current_match_id, latest_state)))
                    with self._state_lock:
                        self.states_recorded_count += 1
                self._db_queue.put(("finish_match", (self.current_match_id, result)))
                self.training_logger.finalize_match(result=result)
            self._db_stop.set()
        if self._db_thread and self._db_thread.is_alive():
            self._db_thread.join(timeout=20.0)
        if (self._db_thread and self._db_thread.is_alive()) or self._db_queue.unfinished_tasks:
            self._release_media_executor(wait=True)
            self.recording_state = RecordingSessionState.ERROR
            raise RuntimeError("Database is still flushing. Data retained; retry STOP.")
        # Wait for the last clips to be written before reporting COMPLETED.
        self._release_media_executor(wait=True)
        self.recording_state = RecordingSessionState.COMPLETED
        return self.get_session_summary()

    def _release_media_executor(self, *, wait: bool) -> None:
        """Shut the clip writer down exactly once, even on a failed stop."""
        executor, self._media_executor = self._media_executor, None
        if executor is None:
            return
        try:
            executor.shutdown(wait=wait, cancel_futures=not wait)
        except TypeError:  # Python < 3.9 has no cancel_futures
            executor.shutdown(wait=wait)
        except Exception:
            logger.debug("media executor shutdown failed", exc_info=True)

    def _save_replay_safe(self, match_id: str, event: dict) -> None:
        """Writes a replay clip on the media thread; never raises into SQLite."""
        frames = event.get("frames") if isinstance(event, dict) else getattr(event, "frames", None)
        if not frames:
            return
        try:
            self.storage.save_replay(
                match_id,
                event,
                stride=self.config.replay_save_stride,
                quality=self.config.replay_jpeg_quality,
            )
        except Exception as exc:
            with self._state_lock:
                self.recording_error_count += 1
                self.last_error_component = "ReplayStorage"
                self.last_error_message = str(exc)
            logger.error("Replay write failed: %s", exc)

    def _save_frame(self, frame, tag):
        if frame is None or not self.current_match_id:
            return None
        try:
            path = self.storage.save_screenshot(self.current_match_id, frame, tag=tag)
            if path:
                with self._state_lock:
                    self.screenshots_saved_count += 1
                return path
            raise IOError("Screenshot could not be written")
        except Exception as exc:
            with self._state_lock:
                self.recording_error_count += 1
                self.last_error_component = "ScreenshotStorage"
                self.last_error_message = str(exc)
            logger.error("Screenshot failure: %s", exc)
            return None

    def _queue_ready_replays(self, final=False):
        if self.current_match_id:
            video_disabled = bool(getattr(self.config, "video_capture_disabled", False))
            for event in self.replay_buffer.take_ready_events(final=final):
                frames = event.get("frames") if isinstance(event, dict) else getattr(event, "frames", None)
                if video_disabled or not frames:
                    continue
                self._db_queue.put(("save_replay", (self.current_match_id, event)))

    def get_session_summary(self) -> Dict[str, Any]:
        """Returns structured post-match or live summary."""
        with self._state_lock:
            duration_sec = int((self.match_end_time or time.time()) - self.match_start_time) if self.match_start_time else 0
            mins, secs = divmod(duration_sec, 60)
            return {
                "match_id": self.current_match_id or "N/A",
                "duration": f"{mins:02d}:{secs:02d}",
                "duration_sec": duration_sec,
                "actions": self.actions_recorded_count,
                "states": self.states_recorded_count,
                "screenshots": self.screenshots_saved_count,
                "errors": self.recording_error_count,
                "state": self.recording_state.value,
                "replay_status": "READY" if self.replay_buffer.size > 0 else "EMPTY",
            }

    # ----------------------------------------------------
    # WORKER 1: FAST CAPTURE THREAD
    # ----------------------------------------------------
    def _capture_worker(self, gen: int, stop_evt: threading.Event) -> None:
        """Captures frames at maximum hardware speed into FastFrameBuffer."""
        target_interval = 1.0 / max(10, getattr(self.config, "capture_fps", 60))
        frames_captured = 0
        fps_timer = time.time()

        while self._running and not stop_evt.is_set() and gen == self._capture_gen:
            self.watchdog.heartbeat("capture")

            if self._paused:
                time.sleep(0.05)
                continue

            eff_interval = target_interval
            if self.is_video_capture_dormant():
                if getattr(self.config, "video_capture_disabled", False):
                    time.sleep(0.05)
                    continue
                # When dormant due to AUTO mode with Memory source, pace preview to ~30 FPS
                # smoothly without stalling 80ms ahead of every frame grab.
                eff_interval = max(target_interval, 1.0 / 30.0)

            t_start = time.time()
            try:
                frame, _ = self.capture.capture_frame()
                if stop_evt.is_set() or gen != self._capture_gen:
                    break
                if frame is not None and frame.size > 0:
                    self.frame_buffer.put_frame(frame)
                    frames_captured += 1

                now = time.time()
                if now - fps_timer >= 1.0:
                    self.capture_fps = round(frames_captured / (now - fps_timer), 1)
                    frames_captured = 0
                    fps_timer = now

                elapsed = time.time() - t_start
                sleep_time = eff_interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

            except Exception as e:
                logger.error(f"Error in capture worker (Gen {gen}): {e}", exc_info=True)
                time.sleep(0.05)

    # ----------------------------------------------------
    # WORKER 2: ROI VISION THREAD
    # ----------------------------------------------------
    def _vision_worker(self, gen: int, stop_evt: threading.Event) -> None:
        """Consumes latest frame at 10-15 FPS, processes board, and forwards all states to DiffTracker."""
        target_interval = 1.0 / max(8, self.config.vision_fps)
        last_processed_id = 0
        frames_processed = 0
        fps_timer = time.time()

        while self._running and not stop_evt.is_set() and gen == self._vision_gen:
            self.watchdog.heartbeat("vision")

            if self._paused:
                time.sleep(0.05)
                continue

            t_start = time.time()
            try:
                frame, frame_id, _ = self.frame_buffer.get_latest_vision_frame(
                    last_processed_id, timeout=0.05
                )

                if frame is None or frame_id == last_processed_id:
                    if self.is_video_capture_dormant():
                        with self._state_lock:
                            self.frame_count += 1
                            current_frame_id = self.frame_count
                        calib_rows = getattr(getattr(self.detector, "calib", None), "rows", 3)
                        calib_cols = getattr(getattr(self.detector, "calib", None), "cols", 5)
                        state = GameState(
                            game_screen_state="IN_MATCH",
                            timestamp=time.time(),
                            frame_id=current_frame_id,
                            board=Board(rows=calib_rows, cols=calib_cols),
                        )
                        applied = False
                        try:
                            applied = self.board_source.apply_to(state)
                        except Exception as exc:
                            logger.debug(f"Memory board source error: {exc}")

                        if applied:
                            try:
                                with self._state_lock:
                                    state.is_stable = self.diff_tracker.pending_candidate_state is None
                            except Exception:
                                state.is_stable = True
                            self.vision_latency_ms = round((time.time() - t_start) * 1000.0, 1)

                            if stop_evt.is_set() or gen != self._vision_gen:
                                break
                            self.process_game_state(state, None)
                            frames_processed += 1

                            now = time.time()
                            if now - fps_timer >= 1.0:
                                self.vision_fps = round(frames_processed / (now - fps_timer), 1)
                                frames_processed = 0
                                fps_timer = now

                            if self.on_frame_processed:
                                try:
                                    self.on_frame_processed(state, None, self.vision_fps)
                                except Exception as e:
                                    logger.error(f"Frame processed callback error: {e}")

                            elapsed = time.time() - t_start
                            sleep_time = target_interval - elapsed
                            if sleep_time > 0:
                                time.sleep(sleep_time)
                            continue

                    time.sleep(0.01)
                    continue

                last_processed_id = frame_id
                with self._state_lock:
                    self.frame_count += 1
                    current_frame_id = self.frame_count

                # Process Board on calibrated ROIs with Fast Cell Change Detection
                t_cv_start = time.time()
                # Direct Memory is the sole source of truth for the board, units, ranks,
                # mana, and HUD.  Heavy CV cell classification, pip detection, and OCR
                # are completely disabled in the live capture loop to maximize FPS and CPU headroom.
                bs_mode = str(
                    getattr(
                        self.board_source,
                        "mode",
                        getattr(self.config, "board_source", "MEMORY"),
                    )
                    or "MEMORY"
                ).strip().upper()
                mem_active = bool(self.board_source and self.board_source.is_active())
                mem_ready = bool(
                    self.board_source
                    and getattr(self.board_source, "is_memory_ready", lambda: False)()
                )
                use_memory = (bs_mode != "CV") or mem_active or mem_ready
                try:
                    state, _ = self.detector.process_frame(
                        frame, frame_id=current_frame_id, skip_cells=use_memory
                    )
                except TypeError:
                    state, _ = self.detector.process_frame(
                        frame, frame_id=current_frame_id
                    )
                # Memory, when enabled and ready, replaces the board, mana, wave
                # and the timer (see memory/live_source.py:apply_to); the CV
                # pipeline still owns enemies, danger and screenshots.
                # A copy is handed over, so the reader thread can keep updating
                # its own snapshot.
                try:
                    if hasattr(self.board_source, "set_match_hint"):
                        self.board_source.set_match_hint(
                            getattr(state, "game_screen_state", "") == "IN_MATCH"
                        )
                    self.board_source.apply_to(state)
                except Exception as exc:
                    logger.debug(f"Memory board source error: {exc}")
                # `is_stable` used to be a constant True with no writer anywhere,
                # so the controller's "stabilizing" gate never fired.  The diff
                # tracker is the only component that actually knows.
                try:
                    with self._state_lock:
                        state.is_stable = self.diff_tracker.pending_candidate_state is None
                except Exception:
                    state.is_stable = True
                self.vision_latency_ms = round((time.time() - t_cv_start) * 1000.0, 1)

                if stop_evt.is_set() or gen != self._vision_gen:
                    break
                self.process_game_state(state, frame)
                frames_processed += 1

                now = time.time()
                if now - fps_timer >= 1.0:
                    self.vision_fps = round(frames_processed / (now - fps_timer), 1)
                    frames_processed = 0
                    fps_timer = now

                # Notify UI callback
                if self.on_frame_processed:
                    try:
                        # The preview owns its OFF/COMPACT/FULL overlay.  Passing
                        # BoardDetector's already-painted frame made cell
                        # contours and labels visible even when DEBUG was OFF.
                        self.on_frame_processed(state, frame, self.vision_fps)
                    except Exception as e:
                        logger.error(f"Frame processed callback error: {e}")

                elapsed = time.time() - t_start
                sleep_time = target_interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

            except Exception as e:
                logger.error(f"Error in vision worker (Gen {gen}): {e}", exc_info=True)
                time.sleep(0.05)

    def process_game_state(self, state: GameState, frame: Optional[np.ndarray] = None) -> Optional[ActionRecord]:
        with self._state_lock:
            return self._process_game_state(state, frame)

    def _process_game_state(self, state: GameState, frame: Optional[np.ndarray] = None) -> Optional[ActionRecord]:
        """Processes a newly extracted GameState through DiffTracker, selective persistence,
        replay tagging, and Shadow AI. Owned by Recorder so both live worker and tests can execute
        the real production pipeline."""
        if state is None:
            return None

        # Populate state.deck_units from configured deck or observed match units when empty
        seen = getattr(self, "_match_seen_units", None)
        if not isinstance(seen, list):
            seen = list(seen) if seen else []
            self._match_seen_units = seen
        if getattr(state, "board", None) is not None:
            from game.units import unit_slug
            for c in getattr(state.board, "cells", []):
                if getattr(c, "occupied", False) and getattr(c, "is_known", False):
                    u = unit_slug(c.unit_type)
                    if u and u not in ("empty", "unknown", "none", "herodragon", "dragon", "pawnherodragon") and u not in seen:
                        seen.append(u)
            for hu in getattr(state, "hand_units", []) or []:
                u = unit_slug(hu)
                if u and u not in ("empty", "unknown", "none") and u not in seen:
                    seen.append(u)
        if not state.deck_units:
            cfg_deck = list(getattr(self.config, "deck_units", []) or [])
            if cfg_deck:
                state.deck_units = cfg_deck[:5]
            elif seen:
                state.deck_units = list(seen[:5])

        self.latest_state = state
        if frame is not None:
            self.last_frame = frame
            if self.config.save_rolling_buffer and not getattr(self.config, "video_capture_disabled", False):
                self.replay_buffer.add_frame(self.frame_count, frame, state)
                self._queue_ready_replays()

        if state.game_screen_state != "IN_MATCH":
            self.diff_tracker.reset()
            self._stable_frame = None
            self._candidate_frame = None
            recs = self.shadow_ai.update_state(state)
            self._notify_shadow_state(
                self.shadow_ai.last_explanation, self.shadow_ai.status, recs
            )
            return None

        # Selective state persistence (match start, wave change)
        should_persist_state = False
        if self.current_match_id:
            curr_wave_int = 0
            if isinstance(state.wave, int):
                curr_wave_int = state.wave
            elif isinstance(state.wave, str) and state.wave.isdigit():
                curr_wave_int = int(state.wave)

            if not self._match_start_state_logged:
                self._match_start_state_logged = True
                self._last_logged_wave = curr_wave_int
                should_persist_state = True
            elif curr_wave_int > 0 and curr_wave_int != self._last_logged_wave:
                self._last_logged_wave = curr_wave_int
                should_persist_state = True

        if should_persist_state and self.current_match_id:
            self._db_queue.put(("log_game_state", (self.current_match_id, state)))
            self.states_recorded_count += 1

        # Feed to DiffTracker (stabilization ownership)
        action = self.diff_tracker.process_state(state, frame_id=self.frame_count)
        self.combat_tracker.update(
            state,
            action,
            frame=frame,
            calib=getattr(self.detector, "calib", None),
            viewport_offset=getattr(self.detector, "last_viewport", None),
        )
        candidate = self.diff_tracker.pending_candidate_state
        if action is None and candidate is None:
            self.training_logger.observe_stable_state(state)
        # Refresh on every frame while a candidate is pending only when saving action screenshots.
        if getattr(self.config, "save_action_screenshots", True):
            if candidate is not None:
                self._candidate_frame = frame.copy() if frame is not None else None
            if action is None and candidate is None:
                self._stable_frame = frame.copy() if frame is not None else None
        else:
            self._candidate_frame = None
            self._stable_frame = None

        if action is not None:
            if action.is_player_action and getattr(self.config, "save_action_screenshots", True):
                action.screenshot_before = self._save_frame(self._stable_frame, f"{action.action_id}_before")
                after_frame = self._candidate_frame if self._candidate_frame is not None else frame
                action.screenshot_after = self._save_frame(after_frame, f"{action.action_id}_after")
            self._stable_frame = None
            self._candidate_frame = None

        if action is not None:
            # Enforce match_id and timestamp
            if self.current_match_id:
                action.match_id = self.current_match_id
            if not action.timestamp:
                action.timestamp = time.time()

            if action.is_player_action and self.shadow_ai and action.state_before:
                try:
                    before_st = (
                        GameState.from_dict(action.state_before)
                        if isinstance(action.state_before, dict)
                        else action.state_before
                    )
                    action.score = self.shadow_ai.score_player_action(action, before_st)
                except Exception:
                    # Scoring must never cost us the action itself: the DB
                    # write and counters below are the authoritative record.
                    logger.exception("Shadow scoring failed for %s", action.action_id)

            if not action.is_player_action:
                # Visual/animation transitions are intentionally rejected from
                # the action log. Persisting every OTHER event flooded SQLite
                # during effects and reduced Database FPS to ~2 while adding no
                # training signal.
                self.match_rejected_other_count += 1
                return action

            # Persist only confirmed player actions and their post-action state.
            if self.current_match_id:
                raw_input = self.input_tracker.pop_recent_near(action.timestamp or time.time())
                if raw_input:
                    action.enemy_state = dict(action.enemy_state or {})
                    action.enemy_state["raw_input"] = raw_input
                before_obj = None
                if action.state_before:
                    before_obj = (
                        GameState.from_dict(action.state_before)
                        if isinstance(action.state_before, dict)
                        else action.state_before
                    )
                self.training_logger.log_player_action(
                    action,
                    state_before=before_obj,
                    state_after=state,
                    raw_input=raw_input,
                )
                self._db_queue.put(("log_action", (self.current_match_id, action)))
                self._db_queue.put(("log_game_state", (self.current_match_id, state)))
                self.states_recorded_count += 1

            self.actions_recorded_count += 1
            self.match_actions_count += 1

            if action.action_type == PlayerActionType.MERGE:
                self.match_merges_count += 1
            elif action.action_type == PlayerActionType.SUMMON:
                self.match_summons_count += 1
            elif action.action_type == PlayerActionType.UPGRADE:
                self.match_upgrades_count += 1
            elif action.action_type == PlayerActionType.ABILITY:
                self.match_abilities_count += 1
            elif action.action_type == PlayerActionType.HERO_ABILITY:
                self.match_hero_abilities_count += 1
            elif action.action_type == PlayerActionType.SWAP:
                self.match_swaps_count = getattr(self, "match_swaps_count", 0) + 1
            elif action.action_type == PlayerActionType.CONSUME:
                self.match_consumes_count = getattr(self, "match_consumes_count", 0) + 1

            # Tag replay buffer with confirmed action
            if (
                self.config.save_rolling_buffer
                and not getattr(self.config, "video_capture_disabled", False)
            ):
                self.replay_buffer.tag_action(action)

            # Shadow AI player action comparison (Phases 7 & 8)
            if self.shadow_ai:
                try:
                    comparison = self.shadow_ai.on_player_action(
                        action,
                        match_id=self.current_match_id or "unknown_match"
                    )
                    if comparison:
                        action_ident = comparison.action_id or getattr(action, "action_id", None) or getattr(action, "id", None) or comparison.comparison_id
                        rec_act = comparison.ai_action_detail if hasattr(comparison, "ai_action_detail") else (
                            comparison.ai_action.action_type.value if hasattr(comparison.ai_action, "action_type") else str(comparison.ai_action)
                        )
                        ply_act = comparison.player_action_detail if hasattr(comparison, "player_action_detail") else (
                            comparison.player_action.action_type.value if hasattr(comparison.player_action, "action_type") else str(comparison.player_action)
                        )
                        self._db_queue.put(("log_shadow_evaluation", {
                            "match_id": comparison.match_id or self.current_match_id or "unknown_match",
                            "action_id": action_ident,
                            "eval_id": comparison.comparison_id,
                            "state_id": comparison.state_id,
                            "state_hash": comparison.state_hash or "",
                            "recommendation_timestamp": comparison.recommendation_timestamp or comparison.timestamp,
                            "recommended_action": rec_act,
                            "ai_confidence": comparison.ai_confidence_pct,
                            "player_action": ply_act,
                            "predicted_score": comparison.ai_estimated_power,
                            "actual_outcome": None,
                            "outcome_score": comparison.player_outcome_power,
                            "difference": comparison.power_difference,
                            "rationale": comparison.rationale,
                            "concordance": comparison.concordance,
                            "matched": comparison.matched,
                            "learning_reward": 1.0 if comparison.matched else -0.5,
                        }))
                        if self.on_shadow_comparison:
                            try:
                                self.on_shadow_comparison(comparison)
                            except Exception as cb_err:
                                logger.error(f"Shadow comparison callback error: {cb_err}")
                except Exception as shadow_err:
                    logger.error(f"Shadow AI on_player_action failed: {shadow_err}")

            # Notify UI action recorded callback
            if self.on_action_recorded:
                try:
                    self.on_action_recorded(action)
                except Exception as e:
                    logger.error(f"Action recorded callback error: {e}")

        return action

    def _notify_shadow_state(
        self,
        explanation: Optional[ShadowExplanation],
        status: str,
        recommendations: Optional[List[Any]] = None,
    ) -> None:
        """Publishes a Shadow AI snapshot without exposing worker state to UI code.

        The recommendations travel WITH the explanation so the UI never has to
        read `shadow_ai.last_recommendations` on its own thread, where the AI
        worker can replace the list mid-read and hand the card a different
        cycle than the explanation it is rendered next to.
        """
        if self.on_shadow_state:
            try:
                if recommendations is not None:
                    recs = list(recommendations)
                else:
                    recs = list(getattr(self.shadow_ai, "last_recommendations", []) or [])
                self.on_shadow_state(explanation, status, recs)
            except Exception as exc:
                logger.error(f"Shadow state callback error: {exc}")

    # ----------------------------------------------------
    # WORKER 3: SHADOW AI THREAD
    # ----------------------------------------------------
    def _ai_worker(self, gen: int, stop_evt: threading.Event) -> None:
        """Runs Shadow AI at 4-6 FPS driven by GameState change events with state hashing."""
        target_interval = 1.0 / max(4, self.config.ai_fps)
        evaluations_count = 0
        fps_timer = time.time()

        while self._running and not stop_evt.is_set() and gen == self._ai_gen:
            self.watchdog.heartbeat("ai")

            if self._paused:
                time.sleep(0.1)
                continue

            t_start = time.time()
            try:
                # Use the confirmed baseline, never an unconfirmed post-action frame.
                t_eval_start = time.time()
                with self._state_lock:
                    state = self.diff_tracker.last_stable_state
                    if state is not None:
                        recs = self.shadow_ai.update_state(state)
                        explanation = self.shadow_ai.last_explanation
                        shadow_status = self.shadow_ai.status
                if state is None:
                    stop_evt.wait(target_interval)
                    continue
                if stop_evt.is_set() or gen != self._ai_gen:
                    break
                self._notify_shadow_state(explanation, shadow_status, recs)
                self.ai_latency_ms = round((time.time() - t_eval_start) * 1000.0, 1)
                evaluations_count += 1

                # Phase 8: Persist recommendation on state hash change
                if recs and self.current_match_id:
                    shash = state.compute_state_hash()
                    if shash != self._last_ai_state_hash:
                        self._last_ai_state_hash = shash
                        self._db_queue.put(("log_recommendation", (self.current_match_id, recs, shash)))

                now = time.time()
                if now - fps_timer >= 1.0:
                    self.ai_fps = round(evaluations_count / (now - fps_timer), 1)
                    evaluations_count = 0
                    fps_timer = now

                elapsed = time.time() - t_start
                sleep_time = target_interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)
                else:
                    time.sleep(0.05)

            except Exception as e:
                logger.error(f"Error in AI worker (Gen {gen}): {e}", exc_info=True)
                time.sleep(0.1)

    # ----------------------------------------------------
    # WORKER 4: ASYNCHRONOUS DATABASE WORKER
    # ----------------------------------------------------
    def _db_worker(self, gen: int, stop_evt: threading.Event) -> None:
        """Writes database operations asynchronously from a queue without blocking vision."""
        writes_count = 0
        fps_timer = time.time()

        while not stop_evt.is_set() or not self._db_queue.empty():
            self.watchdog.heartbeat("database")

            try:
                task = self._db_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            try:
                op, data = task
                if op == "create_match":
                    self.db.create_match(*data)
                elif op == "finish_match":
                    mid, result = data
                    self.db.finish_match(mid, result=result)
                    if self.shadow_ai:
                        self.shadow_ai.invalidate_db_cache()
                elif op == "save_replay":
                    mid, event = data
                    # JPEG clips are hundreds of files: never block SQLite writes
                    # behind them, otherwise DB FPS collapses to ~1 and actions
                    # are queued for seconds.
                    if self._media_executor is not None:
                        self._media_executor.submit(self._save_replay_safe, mid, event)
                    else:
                        self._save_replay_safe(mid, event)
                elif op == "log_action":
                    mid, action = data
                    self.db.log_action(mid, action)
                    if self.shadow_ai:
                        self.shadow_ai.invalidate_db_cache()
                elif op == "log_game_state":
                    mid, state = data
                    self.db.log_game_state(mid, state)
                elif op == "log_recommendation":
                    mid, recs, shash = data
                    self.db.log_recommendation(match_id=mid, rec=recs, state_hash=shash)
                elif op == "log_shadow_evaluation":
                    self.db.log_shadow_evaluation(**data)
                else:
                    raise ValueError(f"Unknown DB worker operation: {op}")

                writes_count += 1
                self.db_writes_count += 1

                now = time.time()
                if now - fps_timer >= 1.0:
                    self.db_fps = round(writes_count / (now - fps_timer), 1)
                    writes_count = 0
                    fps_timer = now

            except Exception as e:
                with self._state_lock:
                    self.recording_error_count += 1
                    self.last_error_component = "DatabaseWorker"
                    self.last_error_message = str(e)
                logger.error(f"Error in DB worker (Gen {gen}): {e}", exc_info=True)
            finally:
                try:
                    self._db_queue.task_done()
                except Exception:
                    pass

    # ----------------------------------------------------
    # WATCHDOG ISOLATED WORKER RESTARTS (Phase 19 Safe Lifecycle)
    # ----------------------------------------------------
    def _restart_worker(self, kind: str) -> None:
        """Never run two workers against the same engine/queue concurrently."""
        with self._lock:
            if not self._running:
                return
            event = getattr(self, f"_{kind}_stop")
            event.set()
            old = getattr(self, f"_{kind}_thread")
        if old and old.is_alive():
            old.join(timeout=0.5)
            if old.is_alive():
                logger.warning("%s worker still inside a call; restart deferred", kind)
                # The stop event stays set so the old worker exits the moment
                # its blocking call returns.  The retry below then replaces it:
                # previously nothing rescheduled the restart, so the worker was
                # stranded and the DB queue never drained.
                with self._lock:
                    if kind in self._restart_pending:
                        return
                    self._restart_pending.add(kind)
                retry = threading.Timer(1.0, self._retry_restart, args=(kind,))
                retry.daemon = True
                retry.start()
                return
        with self._lock:
            if not self._running or getattr(self, f"_{kind}_thread") is not old:
                return
            gen = getattr(self, f"_{kind}_gen") + 1
            event = threading.Event()
            setattr(self, f"_{kind}_gen", gen)
            setattr(self, f"_{kind}_stop", event)
            worker = threading.Thread(target=getattr(self, f"_{kind}_worker"), args=(gen, event),
                                      daemon=True, name=f"{kind.title()}Thread-Gen{gen}")
            setattr(self, f"_{kind}_thread", worker)
            worker.start()

    def _retry_restart(self, kind: str) -> None:
        """One deferred restart attempt after the stuck worker call returns."""
        with self._lock:
            self._restart_pending.discard(kind)
            running = self._running
        if running:
            self._restart_worker(kind)

    def _restart_capture_worker(self) -> None:
        self._restart_worker("capture")

    def _restart_vision_worker(self) -> None:
        self._restart_worker("vision")

    def _restart_ai_worker(self) -> None:
        self._restart_worker("ai")

    def _restart_db_worker(self) -> None:
        self._restart_worker("db")

    # ----------------------------------------------------
    # PERFORMANCE METRICS EXPORTER
    # ----------------------------------------------------
    def get_performance_metrics(self) -> Dict[str, Any]:
        """Returns comprehensive real-time performance diagnostics."""
        proc = psutil.Process()
        cpu = psutil.cpu_percent(interval=None)
        ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

        wd_stats = self.watchdog.get_stats()

        with self._state_lock:
            rec_state = self.recording_state.value
            rec_errors = self.recording_error_count
            sc_saved = self.screenshots_saved_count
            st_recorded = self.states_recorded_count
            act_recorded = self.actions_recorded_count

        return {
            "capture_fps": self.capture_fps,
            "vision_fps": self.vision_fps,
            "ai_fps": self.ai_fps,
            "db_fps": self.db_fps,
            "frame_drops": self.frame_buffer.total_dropped,
            "frame_backlog": self.frame_buffer.current_backlog,
            "capture_latency_ms": round(getattr(self.capture, "capture_ms", 0.0), 2),
            "vision_latency_ms": self.vision_latency_ms,
            "ai_latency_ms": self.ai_latency_ms,
            "cpu_percent": cpu,
            "ram_mb": ram_mb,
            "worker_restarts": wd_stats["total_restarts"],
            "capture_backend": self.capture.capture_backend,
            "backend_benchmarks": self.capture.backend_benchmarks,
            "recording_state": rec_state,
            "recording_errors": rec_errors,
            "screenshots_saved": sc_saved,
            "states_recorded": st_recorded,
            "actions_recorded": act_recorded,
            "db_queue_size": self.db_queue_size,
        }
