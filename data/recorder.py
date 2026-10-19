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
import queue
import threading
import time
import uuid
from enum import Enum
from typing import Any, Callable, Dict, Optional, Tuple

import cv2
import numpy as np
import psutil

from concurrent.futures import ThreadPoolExecutor

from ai.shadow_ai import ShadowAI, ShadowComparison, ShadowExplanation
from app.config import AssistantConfig, AssistantMode, CaptureSource
from data.database import Database
from data.replay_buffer import RollingReplayBuffer
from data.storage import ScreenshotStorage
from data.watchdog import WorkerWatchdog
from game.action import (
    ActionLifecycleState,
    ActionRecord,
    EventCategory,
    PlayerActionType,
)
from game.diff_tracker import DiffTracker
from game.game_state import GameState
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
        )
        self.detector = board_detector or BoardDetector(
            calibration=config.calibration,
            confidence_threshold=config.confidence_threshold,
            deck_units=config.deck_units,
            classifier_model=config.classifier_model,
        )
        self.diff_tracker = DiffTracker(stabilization_frames=2)
        self.replay_buffer = RollingReplayBuffer(buffer_seconds=config.rolling_buffer_seconds, fps=max(8, config.vision_fps))
        self.shadow_ai = ShadowAI(self.db)

        # Buffer & Watchdog
        self.frame_buffer = FastFrameBuffer()
        self.watchdog = WorkerWatchdog(timeout_sec=5.0)

        # Thread Control & Generation Tracking (Phase 19)
        self._running = False
        self._paused = False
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
        self.recording_state: RecordingSessionState = RecordingSessionState.NOT_RECORDING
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
        self.match_rejected_other_count: int = 0

        self.current_match_id: Optional[str] = None
        self.latest_state: Optional[GameState] = None
        self.previous_verified_state: Optional[GameState] = None
        self.last_frame: Optional[np.ndarray] = None
        self.frame_count: int = 0
        self._last_ai_state_hash: Optional[str] = None
        self._match_start_state_logged: bool = False
        self._last_logged_wave: int = 0

        # Callbacks for UI
        self.on_frame_processed: Optional[Callable[[GameState, np.ndarray, float], None]] = None
        self.on_action_recorded: Optional[Callable[[ActionRecord], None]] = None
        self.on_shadow_comparison: Optional[Callable[[ShadowComparison], None]] = None
        self.on_shadow_state: Optional[Callable[[Optional[ShadowExplanation], str], None]] = None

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
            self.match_rejected_other_count = 0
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
            self._db_queue.put(("create_match", (self.current_match_id, self.config.capture_source.value)))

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
            self.detector.reset_cache()
            self.frame_count = 0
            self._last_ai_state_hash = None
            self._match_start_state_logged = False
            self._last_logged_wave = 0
            self.diff_tracker.reset()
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

            self._capture_thread.start()
            self._vision_thread.start()
            self._ai_thread.start()
            self._db_thread.start()

            self.watchdog.start()
            self.recording_state = RecordingSessionState.RECORDING
            logger.info(f"Decoupled pipeline started for match: {self.current_match_id} (State: RECORDING)")
            return self.current_match_id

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

    def stop_recording(self, result: str = "UNKNOWN") -> Dict[str, Any]:
        """Stop producers before finalizing, with bounded waits and explicit failures."""
        if self.recording_state in (RecordingSessionState.NOT_RECORDING, RecordingSessionState.COMPLETED):
            return self.get_session_summary()
        with self._lock:
            self.recording_state = RecordingSessionState.STOPPING
            self._running = False
            self._paused = False
            for evt in (self._capture_stop, self._vision_stop, self._ai_stop):
                evt.set()
        self.watchdog.stop()
        deadline = time.monotonic() + 5.0
        for worker in (self._capture_thread, self._vision_thread, self._ai_thread):
            if worker and worker.is_alive():
                worker.join(max(0.0, deadline - time.monotonic()))
        if any(t and t.is_alive() for t in (self._capture_thread, self._vision_thread, self._ai_thread)):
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
            self._db_stop.set()
        if self._db_thread and self._db_thread.is_alive():
            self._db_thread.join(timeout=20.0)
        if (self._db_thread and self._db_thread.is_alive()) or self._db_queue.unfinished_tasks:
            self.recording_state = RecordingSessionState.ERROR
            raise RuntimeError("Database is still flushing. Data retained; retry STOP.")
        if self._media_executor is not None:
            # Wait for the last clips to be written before reporting COMPLETED.
            self._media_executor.shutdown(wait=True)
            self._media_executor = None
        self.recording_state = RecordingSessionState.COMPLETED
        return self.get_session_summary()

    def _save_replay_safe(self, match_id: str, event: dict) -> None:
        """Writes a replay clip on the media thread; never raises into SQLite."""
        try:
            self.storage.save_replay(match_id, event)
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
            for event in self.replay_buffer.take_ready_events(final=final):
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

            t_start = time.time()
            try:
                frame, is_mock = self.capture.capture_frame()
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
                sleep_time = target_interval - elapsed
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
                frame, frame_id, frame_time = self.frame_buffer.get_latest_vision_frame(
                    last_processed_id, timeout=0.05
                )

                if frame is None or frame_id == last_processed_id:
                    time.sleep(0.01)
                    continue

                last_processed_id = frame_id
                with self._state_lock:
                    self.frame_count += 1
                    current_frame_id = self.frame_count

                # Process Board on calibrated ROIs with Fast Cell Change Detection
                t_cv_start = time.time()
                state, debug_frame = self.detector.process_frame(frame, frame_id=current_frame_id)
                self.vision_latency_ms = round((time.time() - t_cv_start) * 1000.0, 1)

                if stop_evt.is_set() or gen != self._vision_gen:
                    break
                action = self.process_game_state(state, frame)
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

        self.latest_state = state
        if frame is not None:
            self.last_frame = frame
            if self.config.save_rolling_buffer:
                self.replay_buffer.add_frame(self.frame_count, frame, state)
                self._queue_ready_replays()

        if state.game_screen_state != "IN_MATCH":
            self.diff_tracker.reset()
            self._stable_frame = None
            self._candidate_frame = None
            self.shadow_ai.update_state(state)
            self._notify_shadow_state(self.shadow_ai.last_explanation, self.shadow_ai.status)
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
        old_candidate = self.diff_tracker.pending_candidate_state
        action = self.diff_tracker.process_state(state, frame_id=self.frame_count)
        candidate = self.diff_tracker.pending_candidate_state
        if candidate is not None and candidate is not old_candidate:
            self._candidate_frame = frame.copy() if frame is not None else None
        if action is None and candidate is None:
            self._stable_frame = frame.copy() if frame is not None else None
            self._candidate_frame = None
        if action is not None:
            if action.is_player_action:
                action.screenshot_before = self._save_frame(self._stable_frame, f"{action.action_id}_before")
                after_frame = self._candidate_frame if self._candidate_frame is not None else frame
                action.screenshot_after = self._save_frame(after_frame, f"{action.action_id}_after")
            self._stable_frame = frame.copy() if frame is not None else None
            self._candidate_frame = None

        if action is not None:
            # Enforce match_id and timestamp
            if self.current_match_id:
                action.match_id = self.current_match_id
            if not action.timestamp:
                action.timestamp = time.time()

            if action.is_player_action and self.shadow_ai and action.state_before:
                before_st = (
                    GameState.from_dict(action.state_before)
                    if isinstance(action.state_before, dict)
                    else action.state_before
                )
                action.score = self.shadow_ai.score_player_action(action, before_st)

            if not action.is_player_action:
                # Visual/animation transitions are intentionally rejected from
                # the action log. Persisting every OTHER event flooded SQLite
                # during effects and reduced Database FPS to ~2 while adding no
                # training signal.
                self.match_rejected_other_count += 1
                return action

            # Persist only confirmed player actions and their post-action state.
            if self.current_match_id:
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

            # Tag replay buffer with confirmed action
            if self.config.save_rolling_buffer:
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

    def _notify_shadow_state(self, explanation: Optional[ShadowExplanation], status: str) -> None:
        """Publishes a Shadow AI snapshot without exposing worker state to UI code."""
        if self.on_shadow_state:
            try:
                self.on_shadow_state(explanation, status)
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
                    if state is None:
                        stop_evt.wait(target_interval)
                        continue
                    recs = self.shadow_ai.update_state(state)
                    explanation = self.shadow_ai.last_explanation
                    shadow_status = self.shadow_ai.status
                if stop_evt.is_set() or gen != self._ai_gen:
                    break
                self._notify_shadow_state(explanation, shadow_status)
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
