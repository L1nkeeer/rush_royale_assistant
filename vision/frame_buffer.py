"""
Fast Thread-Safe Frame Buffer for Decoupled Pipeline.
Maintains strictly the latest captured frame without queuing or latency accumulation.
Drops unconsumed frames automatically to maintain 0 frame backlog.
"""

from __future__ import annotations

import threading
import time
from typing import Optional, Tuple
import numpy as np


class FastFrameBuffer:
    def __init__(self):
        self._lock = threading.Lock()
        self._new_frame_event = threading.Event()

        self._latest_frame: Optional[np.ndarray] = None
        self._frame_id: int = 0
        self._timestamp: float = 0.0

        # Performance & Diagnostics
        self.total_captured: int = 0
        self.total_dropped: int = 0
        self._last_consumed_vision_id: int = 0

    def put_frame(self, frame: np.ndarray) -> int:
        """
        Puts a newly captured frame into the buffer.
        Replaces previous frame immediately. If previous frame was not consumed by vision,
        increments dropped frame counter.
        Returns the new frame_id.
        """
        with self._lock:
            # Each incoming frame can replace at most one currently pending
            # frame.  Counting the full id distance here repeatedly counted
            # the same old frames and made the diagnostics report fake drops.
            if self._frame_id > self._last_consumed_vision_id:
                self.total_dropped += 1

            self.total_captured += 1
            self._frame_id += 1
            self._latest_frame = frame
            self._timestamp = time.time()
            self._new_frame_event.set()
            return self._frame_id

    def get_latest_preview_frame(self) -> Tuple[Optional[np.ndarray], int, float]:
        """Non-blocking: returns the latest frame for preview rendering."""
        with self._lock:
            if self._latest_frame is None:
                return None, 0, 0.0
            return self._latest_frame, self._frame_id, self._timestamp

    def get_latest_vision_frame(self, last_processed_id: int, timeout: float = 0.05) -> Tuple[Optional[np.ndarray], int, float]:
        """
        Waits up to timeout for a new frame.
        If a newer frame is available (frame_id > last_processed_id), returns it.
        Otherwise returns (None, last_processed_id, 0.0).
        """
        # Wait if event not set
        if not self._new_frame_event.is_set():
            self._new_frame_event.wait(timeout=timeout)

        with self._lock:
            self._new_frame_event.clear()
            if self._latest_frame is not None and self._frame_id > last_processed_id:
                self._last_consumed_vision_id = self._frame_id
                return self._latest_frame, self._frame_id, self._timestamp
            return None, last_processed_id, 0.0

    @property
    def current_backlog(self) -> int:
        """Always 0 or 1 because only the latest frame is retained."""
        with self._lock:
            return 1 if (self._frame_id > self._last_consumed_vision_id) else 0

    def reset(self) -> None:
        with self._lock:
            self._latest_frame = None
            self._frame_id = 0
            self._timestamp = 0.0
            self.total_captured = 0
            self.total_dropped = 0
            self._last_consumed_vision_id = 0
            self._new_frame_event.clear()
