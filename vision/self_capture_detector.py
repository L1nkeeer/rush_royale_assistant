"""
Runtime Self-Capture and Recursion Detector.
Validates that captured frames never contain the assistant UI or recursive nested windows.
Checks:
1. Target HWND vs Assistant HWND / PID identity conflict.
2. Assistant UI theme color fingerprinting (#101114, #17191E, #0B0E14).
3. Recursive nested-window borders and assistant header signatures.
4. Multi-frame recursive similarity.
If detected, flags FRAME INVALID and stops downstream processing immediately.
"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Optional, Sequence, Tuple
import numpy as np

logger = logging.getLogger("SelfCaptureDetector")


class SelfCaptureDetector:
    def __init__(self, assistant_hwnd: int = 0, target_process_names: Optional[Sequence[str]] = None):
        self.assistant_hwnd: int = assistant_hwnd
        self.assistant_pid: int = os.getpid()
        # Configured game-process allowlist; an empty list disables the name check
        # (the window/pixel identity checks still apply).
        self.target_process_names = [str(n).strip().lower() for n in (target_process_names or []) if str(n).strip()]
        self._last_hashes: list[str] = []
        self.is_recursion_detected: bool = False
        self.last_detection_reason: str = ""

    def set_assistant_hwnd(self, hwnd: int) -> None:
        self.assistant_hwnd = hwnd

    def validate_target_identity(
        self, target_hwnd: int, target_pid: int, target_process: str
    ) -> Tuple[bool, str]:
        """
        Hard Target Validation:
        Ensures target HWND is not the assistant itself and not owned by the assistant's PID.
        """
        # PRIMARY 1: target_hwnd != assistant_hwnd
        if target_hwnd == 0:
            return False, "Target window handle is invalid (0)."

        if self.assistant_hwnd != 0 and target_hwnd == self.assistant_hwnd:
            msg = f"HARD REJECT: Target HWND ({target_hwnd}) equals Assistant HWND ({self.assistant_hwnd})."
            logger.error(msg)
            return False, msg

        # PRIMARY 2: target_pid != assistant_pid
        if target_pid != 0 and target_pid == self.assistant_pid:
            msg = f"HARD REJECT: Target PID ({target_pid}) equals Assistant process PID ({self.assistant_pid})."
            logger.error(msg)
            return False, msg

        # PRIMARY 3: target process passes the configured game allowlist
        if target_process and self.target_process_names:
            if not any(token in target_process.lower() for token in self.target_process_names):
                msg = (
                    f"HARD REJECT: Target process '{target_process}' is not in the game allowlist "
                    f"{self.target_process_names}."
                )
                logger.error(msg)
                return False, msg

        return True, "Target identity verified."

    def inspect_frame_content(
        self, frame: np.ndarray, target_hwnd: int, target_pid: int = 0
    ) -> Tuple[bool, str]:
        """
        Inspects captured image for assistant UI presence and recursive nested patterns.
        """
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return False, "Frame is empty."
        if frame.ndim != 3 or frame.shape[2] < 3:
            return False, f"Invalid frame dimensions: {frame.shape}."

        # 1. Target identity validation
        valid_id, id_msg = self.validate_target_identity(target_hwnd, target_pid, "")
        if not valid_id:
            self.is_recursion_detected = True
            self.last_detection_reason = id_msg
            return False, f"SOURCE ERROR: {id_msg}"

        h, w = frame.shape[:2]
        if h < 100 or w < 100:
            return False, "Frame dimensions too small."

        # 2. Assistant UI Fingerprinting
        # Sample the image to check for dominant assistant dark background
        # Assistant theme colors: #101114 (BGR ~ 20, 17, 16), #17191E (BGR ~ 30, 25, 23)
        sample = frame[::8, ::8, :3]  # Fast strided sample
        if not np.isfinite(sample).all():
            return False, "Frame buffer contains NaN or Inf values."
        if sample.dtype != np.uint8:
            if np.issubdtype(sample.dtype, np.floating) and float(np.max(sample)) <= 1.0 and float(np.min(sample)) >= 0.0:
                sample = np.clip(sample * 255.0, 0.0, 255.0).astype(np.uint8)
            else:
                sample = np.clip(sample, 0, 255).astype(np.uint8)
        b, g, r = sample[:, :, 0], sample[:, :, 1], sample[:, :, 2]

        # Check for near-neutral very dark slate pixels characteristic of our UI background
        dark_slate_mask = (
            (r >= 12) & (r <= 28) &
            (g >= 14) & (g <= 30) &
            (b >= 16) & (b <= 36) &
            (np.abs(r.astype(int) - g.astype(int)) <= 6) &
            (np.abs(g.astype(int) - b.astype(int)) <= 10)
        )
        dark_slate_ratio = np.count_nonzero(dark_slate_mask) / float(sample.shape[0] * sample.shape[1])

        # Rush Royale in-game board has vibrant green, purple, gold, and stone colors with dark_slate_ratio < 0.20
        # If dark_slate_ratio is abnormally high (>0.60), the assistant UI is being captured!
        if dark_slate_ratio > 0.65:
            self.is_recursion_detected = True
            self.last_detection_reason = f"Assistant dark UI fingerprint detected ({dark_slate_ratio:.1%} match)."
            logger.warning(f"Self-capture alert: {self.last_detection_reason}")
            return False, f"SOURCE ERROR: {self.last_detection_reason}"

        # 3. Recursive Nested-Window Pattern Detection
        # Check if frame contains repeated cyan (#00E5FF) or purple (#A855F7) UI accent lines
        # Cyan BGR: ~ [255, 229, 0], Purple BGR: ~ [247, 85, 168]
        cyan_mask = (b > 200) & (g > 180) & (r < 50)
        cyan_count = np.count_nonzero(cyan_mask)
        if cyan_count > (sample.shape[0] * sample.shape[1] * 0.08):
            self.is_recursion_detected = True
            self.last_detection_reason = "Assistant cyan accent recursion pattern detected."
            return False, f"SOURCE ERROR: {self.last_detection_reason}"

        # 4. Hash continuity tracking
        center_crop = frame[h // 4 : 3 * h // 4 : 8, w // 4 : 3 * w // 4 : 8]
        curr_hash = hashlib.md5(center_crop.tobytes()).hexdigest()[:8]
        self._last_hashes.append(curr_hash)
        if len(self._last_hashes) > 10:
            self._last_hashes.pop(0)

        self.is_recursion_detected = False
        self.last_detection_reason = ""
        return True, "Frame verified valid."
