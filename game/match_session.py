"""
Match Session Service for Rush Royale Assistant.
Lightweight coordinator orchestrating match lifecycle:
STARTING -> RECORDING -> PAUSED -> RECORDING -> STOPPING -> COMPLETED / ERROR.
Coordinates MatchRecorder, Database, ShadowAI, Replay, and LearningEngine.
"""

from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Any, Callable, Dict, Optional

from ai.learning_engine import LearningEngine
from app.config import AssistantConfig
from data.database import Database
from data.recorder import MatchRecorder, RecordingSessionState
from data.storage import ScreenshotStorage
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState

logger = logging.getLogger("MatchSessionService")


class MatchSessionState(str, Enum):
    IDLE = "IDLE"
    STARTING = "STARTING"
    RECORDING = "RECORDING"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


class MatchSessionService:
    def __init__(
        self,
        recorder: MatchRecorder,
        database: Database,
        learning_engine: Optional[LearningEngine] = None,
    ):
        self.recorder = recorder
        self.db = database
        self.learning_engine = learning_engine or LearningEngine(self.db)
        self.session_state = MatchSessionState.IDLE
        self.current_match_id: Optional[str] = None
        self.start_timestamp: Optional[float] = None

    @classmethod
    def create_default(cls, config: AssistantConfig) -> MatchSessionService:
        """Factory creating a fully configured MatchSessionService."""
        db = Database(config.db_path)
        storage = ScreenshotStorage(config.screenshots_dir)
        recorder = MatchRecorder(config, db, storage)
        learning = LearningEngine(db)
        return cls(recorder=recorder, database=db, learning_engine=learning)

    def start_match(self, match_id: Optional[str] = None) -> str:
        """Starts match session: resets per-match counters, starts recorder."""
        self.session_state = MatchSessionState.STARTING
        try:
            self.current_match_id = self.recorder.start_recording(match_id=match_id)
            self.start_timestamp = time.time()
            self.session_state = MatchSessionState.RECORDING
            logger.info(f"Match session started: {self.current_match_id} (State: RECORDING)")
            return self.current_match_id
        except Exception as e:
            self.session_state = MatchSessionState.ERROR
            logger.error(f"Failed to start match session: {e}", exc_info=True)
            raise

    def pause_match(self) -> None:
        if self.session_state == MatchSessionState.RECORDING:
            self.recorder.pause_recording()
            self.session_state = MatchSessionState.PAUSED
            logger.info(f"Match session paused: {self.current_match_id}")

    def resume_match(self) -> None:
        if self.session_state == MatchSessionState.PAUSED:
            self.recorder.resume_recording()
            self.session_state = MatchSessionState.RECORDING
            logger.info(f"Match session resumed: {self.current_match_id}")

    def finish_match(self, result: str = "UNKNOWN") -> Dict[str, Any]:
        """
        Finalizes match session (Phase 9 & 10):
        1. Flushes states, actions, recommendations, and comparisons to DB.
        2. Finalizes replay events.
        3. Stops workers gracefully.
        4. Runs LearningEngine match completion update.
        5. Updates and stores player profile.
        6. Returns complete match summary.
        """
        if self.session_state not in (MatchSessionState.RECORDING, MatchSessionState.PAUSED, MatchSessionState.ERROR):
            return self.recorder.get_session_summary()

        self.session_state = MatchSessionState.STOPPING
        mid = self.current_match_id or "UNKNOWN"

        # 1. Stop recorder and flush DB queue
        try:
            summary = self.recorder.stop_recording(result=result)
        except Exception:
            self.session_state = MatchSessionState.ERROR
            raise

        # 2. Run Learning Engine on recorded actions
        learning_result = {}
        try:
            learning_result = self.learning_engine.process_match_completion(mid, match_result=result)
            logger.info(f"LearningEngine completed for match {mid}: {learning_result}")
        except Exception as e:
            logger.error(f"LearningEngine failed during finish_match for {mid}: {e}", exc_info=True)

        self.session_state = MatchSessionState.COMPLETED
        logger.info(f"Match session completed: {mid} (State: COMPLETED)")

        # 3. Produce final match summary
        summary["learning_result"] = learning_result
        summary["result"] = result
        summary["live_stats"] = self.recorder.get_live_match_stats()
        return summary
