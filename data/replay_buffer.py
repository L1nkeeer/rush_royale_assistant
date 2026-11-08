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
    # Cells in a replay clip used to be ~32 px because every buffered frame was
    # downscaled to 480 px.  The dataset needs >=44 px, so clips are kept at
    # capture resolution now; RAM and disk are bounded by `frame_fps` sampling,
    # a byte budget and a save stride instead of by shrinking the picture.
    def __init__(
        self,
        buffer_seconds: float = 5.0,
        fps: float = 4.0,
        frame_fps: float = 0.0,
        max_bytes: int = 160 * 1024 * 1024,
        full_resolution: bool = True,
    ):
        self.buffer_seconds = buffer_seconds
        self.max_frames = max(1, int(buffer_seconds * fps * 2.5))
        self.buffer = collections.deque(maxlen=self.max_frames)
        self.recorded_action_events = []
        self._pending = []
        self._latest_time = 0.0
        self._lock = threading.RLock()
        self.frame_fps = max(0.0, float(frame_fps))
        # Sampling is count-based, not timestamp-based: vision timestamps can
        # repeat or jitter, and a dropped frame must not depend on wall clock.
        self.sample_step = (
            max(1, int(round(float(fps) / self.frame_fps))) if self.frame_fps > 0 else 1
        )
        self._ticks = 0
        self.max_bytes = max(0, int(max_bytes))
        self.full_resolution = bool(full_resolution)
        self._budget_applied = False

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
            # Keep the vision loop at full speed: the replay only needs every
            # `sample_step`-th frame, not all of them.
            self._ticks += 1
            if self.sample_step > 1 and (self._ticks - 1) % self.sample_step:
                return

            if self.full_resolution:
                if not self._budget_applied and self.max_bytes > 0:
                    per_frame = max(1, int(frame.nbytes))
                    budget_frames = max(8, self.max_bytes // per_frame)
                    if budget_frames < self.max_frames:
                        self.buffer = collections.deque(self.buffer, maxlen=budget_frames)
                    self._budget_applied = True
                stored = frame.copy()
            else:
                h, w = frame.shape[:2]
                scale = min(1.0, 480.0 / max(h, w))
                stored = (
                    cv2.resize(frame, (max(1, int(w * scale)), max(1, int(h * scale))))
                    if scale < 1
                    else frame.copy()
                )

            item = BufferedFrame(state.timestamp, frame_id, stored, copy.deepcopy(state))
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
