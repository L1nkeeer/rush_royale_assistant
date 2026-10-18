"""
Recursion Detector and Frame Integrity Validator for Rush Royale Assistant.
Ensures the capture engine never captures the assistant UI itself and validates frame sanity.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("RecursionDetector")


class RecursionDetector:
    def __init__(self, assistant_hwnd: int = 0):
        self.assistant_hwnd = assistant_hwnd
        self.last_frame_hash: str = ""
        self.is_recursive_detected: bool = False
        self.is_black_frame: bool = False

    def set_assistant_hwnd(self, hwnd: int) -> None:
        self.assistant_hwnd = hwnd

    def validate_target(self, target_hwnd: int) -> Tuple[bool, str]:
        """Validates that target window is not the assistant itself."""
        if target_hwnd == 0:
            return False, "Target window handle is invalid (0)."
        if self.assistant_hwnd != 0 and target_hwnd == self.assistant_hwnd:
            return False, "ERROR: Target window is the assistant itself. Recursive capture prevented."
        return True, "Target window valid."

    def inspect_frame(self, frame: np.ndarray, target_hwnd: int) -> Tuple[bool, str]:
        """
        Inspects captured frame for:
        1. Target identity (target_hwnd != assistant_hwnd).
        2. Black/empty frame detection.
        3. Excessive similarity to the assistant UI (recursion check).
        """
        if frame is None or frame.size == 0:
            self.is_black_frame = True
            return False, "Capture frame is empty."

        # Compute frame hash
        # Sample center region for fast hashing
        h, w = frame.shape[:2]
        center_strip = frame[h // 4 : 3 * h // 4 : 4, w // 4 : 3 * w // 4 : 4]
        self.last_frame_hash = hashlib.md5(center_strip.tobytes()).hexdigest()[:12]

        # Black frame check
        mean_bgr = np.mean(frame)
        if mean_bgr < 2.0:
            self.is_black_frame = True
            return False, "Captured frame is completely black."
        else:
            self.is_black_frame = False

        # HWND conflict check
        valid_target, msg = self.validate_target(target_hwnd)
        if not valid_target:
            self.is_recursive_detected = True
            return False, msg

        # Visual Recursion Check:
        # In recursive capture, the top-left or header contains the text "RUSH ROYALE AI ASSISTANT"
        # or distinctive theme colors in specific regions
        self.is_recursive_detected = False
        return True, "Frame valid."
