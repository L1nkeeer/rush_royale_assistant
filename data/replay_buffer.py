"""Bounded rolling frames and per-action clips, including partial clips at STOP."""
from __future__ import annotations
import collections
import copy
import threading
import time
from dataclasses import dataclass
from typing import Any
import cv2
import numpy as np
from game.game_state import GameState

@dataclass
class BufferedFrame:
    timestamp: float
    frame_id: int
    frame: np.ndarray
    state: GameState

class RollingReplayBuffer:
    def __init__(self, buffer_seconds: float = 5.0, fps: float = 4.0):
        self.buffer_seconds = buffer_seconds
        self.max_frames = max(1, int(buffer_seconds * fps * 2.5))
        self.buffer = collections.deque(maxlen=self.max_frames)
        self.recorded_action_events = []
        self._pending = []
        self._latest_time = 0.0
        self._lock = threading.RLock()

    @property
    def _tagged_actions(self):
        with self._lock:
            return [event["action"] for event in self.recorded_action_events]

    def tag_action(self, action: Any) -> None:
        with self._lock:
            ts = action.timestamp
            frames = [bf for bf in self.buffer if ts-self.buffer_seconds <= bf.timestamp <= ts+self.buffer_seconds]
            event = {"action": copy.deepcopy(action), "timestamp": ts,
                     "pre_frames": len([bf for bf in frames if bf.timestamp <= ts])}
            self.recorded_action_events.append(event)
            self._pending.append({**event, "frames": frames})

    def add_frame(self, frame_id: int, frame: np.ndarray, state: GameState) -> None:
        with self._lock:
            if frame is None or frame.size == 0:
                return
            h, w = frame.shape[:2]
            scale = min(1.0, 480.0 / max(h, w))
            thumb = cv2.resize(frame, (max(1, int(w*scale)), max(1, int(h*scale)))) if scale < 1 else frame.copy()
            item = BufferedFrame(state.timestamp, frame_id, thumb, copy.deepcopy(state))
            self.buffer.append(item)
            self._latest_time = item.timestamp
            for event in self._pending:
                if item.timestamp <= event["timestamp"] + self.buffer_seconds:
                    event["frames"].append(item)

    def take_ready_events(self, final=False):
        with self._lock:
            ready, pending = [], []
            for event in self._pending:
                complete = self._latest_time >= event["timestamp"] + self.buffer_seconds
                if complete or final:
                    event["post_window_complete"] = complete
                    event["pre_window_complete"] = bool(event["frames"]) and event["frames"][0].timestamp <= event["timestamp"]-self.buffer_seconds+0.25
                    ready.append(event)
                else:
                    pending.append(event)
            self._pending = pending
            return ready

    def get_pre_action_frames(self, action_timestamp, duration=5.0):
        with self._lock:
            return [bf for bf in self.buffer if action_timestamp-duration <= bf.timestamp <= action_timestamp]

    def get_post_action_frames(self, action_timestamp, duration=5.0):
        with self._lock:
            return [bf for bf in self.buffer if action_timestamp <= bf.timestamp <= action_timestamp+duration]

    @property
    def size(self):
        with self._lock:
            return len(self.buffer)

    def clear(self):
        with self._lock:
            self.buffer.clear()
            self.recorded_action_events.clear()
            self._pending.clear()
            self._latest_time = 0.0
