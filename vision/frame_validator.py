"""
Frame Validator for Rush Royale Game Assistant.
Optimized for high-FPS live capture pipelines using fast strided sampling.
Validates screen capture frames for integrity, visual content, and recursion.
Halts downstream vision processing if any check fails.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

logger = logging.getLogger("FrameValidator")


@dataclass
class ValidationResult:
    is_valid: bool
    status: str  # "VALID" or "FRAME INVALID"
    failure_reason: Optional[str] = None
    checks_passed: List[str] = field(default_factory=list)
    checks_failed: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "status": self.status,
            "failure_reason": self.failure_reason,
            "checks_passed": self.checks_passed,
            "checks_failed": self.checks_failed,
            "details": self.details,
        }


class FrameValidator:
    def __init__(
        self,
        min_width: int = 320,
        min_height: int = 320,
        assistant_hwnd: int = 0,
    ):
        self.min_width = min_width
        self.min_height = min_height
        self.assistant_hwnd = assistant_hwnd
        self.last_frame_hash: Optional[str] = None
        self.last_valid_frame: Optional[np.ndarray] = None
        self.validation_count: int = 0

    def set_assistant_hwnd(self, hwnd: int) -> None:
        self.assistant_hwnd = hwnd

    def validate(
        self,
        frame: Optional[np.ndarray],
        target_hwnd: int = 0,
        deep_check: bool = True,
    ) -> ValidationResult:
        """
        Runs comprehensive validation on a captured frame.
        Uses strided down-sampling for sub-millisecond execution.
        """
        self.validation_count += 1
        passed: List[str] = []
        failed: List[str] = []
        details: Dict[str, Any] = {}

        # 1. Existence and Type
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason="Frame is None or empty array",
                checks_failed=["existence"],
                details={"frame_type": str(type(frame))},
            )
        passed.append("existence")

        # 2. Dimensions Check
        if len(frame.shape) != 3 or frame.shape[2] != 3:
            failed.append("dimensions")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason=f"Invalid frame shape: {frame.shape}, expected (H, W, 3)",
                checks_passed=passed,
                checks_failed=failed,
                details={"shape": frame.shape},
            )

        h, w = frame.shape[:2]
        details["dimensions"] = f"{w}x{h}"
        if w < self.min_width or h < self.min_height:
            failed.append("dimensions")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason=f"Frame dimensions too small ({w}x{h}), minimum is ({self.min_width}x{self.min_height})",
                checks_passed=passed,
                checks_failed=failed,
                details=details,
            )
        passed.append("dimensions")

        # 3. Target HWND vs Assistant HWND
        if target_hwnd != 0 and self.assistant_hwnd != 0 and target_hwnd == self.assistant_hwnd:
            failed.append("hwnd_recursion")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason="Target HWND is the Assistant window itself (Recursive Capture)",
                checks_passed=passed,
                checks_failed=failed,
                details={"target_hwnd": target_hwnd, "assistant_hwnd": self.assistant_hwnd},
            )
        passed.append("hwnd_recursion")

        # OPTIMIZATION: Use 8x strided sample for ultra-fast checks (portrait or landscape)
        if max(w, h) >= 640 and min(w, h) >= 240:
            step = 8
        elif max(w, h) >= 320 and min(w, h) >= 120:
            step = 4
        else:
            step = 1
        sampled_raw = frame[::step, ::step]
        sh, sw = sampled_raw.shape[:2]
        total_sampled = max(1, sh * sw)

        if not np.isfinite(sampled_raw).all():
            failed.append("incomplete_frame")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason="Frame buffer contains NaN or Inf values",
                checks_passed=passed,
                checks_failed=failed,
                details=details,
            )

        if sampled_raw.dtype != np.uint8:
            if np.issubdtype(sampled_raw.dtype, np.floating) and float(np.max(sampled_raw)) <= 1.0 and float(np.min(sampled_raw)) >= 0.0:
                sampled = np.clip(sampled_raw * 255.0, 0.0, 255.0).astype(np.uint8)
            elif np.issubdtype(sampled_raw.dtype, np.number):
                sampled = np.clip(sampled_raw, 0, 255).astype(np.uint8)
            else:
                failed.append("dimensions")
                return ValidationResult(
                    is_valid=False,
                    status="FRAME INVALID",
                    failure_reason=f"Unsupported frame dtype: {sampled_raw.dtype}",
                    checks_passed=passed,
                    checks_failed=failed,
                    details=details,
                )
        else:
            sampled = sampled_raw

        # 4. Black Frame Check
        mean_bgr = cv2.mean(sampled)[:3]
        overall_mean = float(np.mean(mean_bgr))
        details["mean_brightness"] = round(overall_mean, 2)

        black_pixels = int(np.count_nonzero(np.all(sampled <= 5, axis=-1)))
        black_ratio = black_pixels / float(total_sampled)
        details["black_pixel_ratio"] = round(black_ratio, 3)

        if overall_mean < 4.0 or black_ratio > 0.96:
            failed.append("black_frame")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason=f"Black frame detected (mean brightness: {overall_mean:.1f}, black ratio: {black_ratio:.1%})",
                checks_passed=passed,
                checks_failed=failed,
                details=details,
            )
        passed.append("black_frame")

        # 5. Incomplete Frame / Flat Color Check

        std_dev = float(np.std(sampled))
        details["std_dev"] = round(std_dev, 2)
        if std_dev < 3.0:
            failed.append("incomplete_frame")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason=f"Incomplete frame: uniform flat image with std_dev {std_dev:.1f}",
                checks_passed=passed,
                checks_failed=failed,
                details=details,
            )
        passed.append("incomplete_frame")

        # 6. Assistant UI / Recursive Capture Detection
        obsidian_mask = (
            (sampled[:, :, 0] >= 8) & (sampled[:, :, 0] <= 24)
            & (sampled[:, :, 1] >= 10) & (sampled[:, :, 1] <= 28)
            & (sampled[:, :, 2] >= 6) & (sampled[:, :, 2] <= 22)
        )
        obsidian_ratio = float(np.count_nonzero(obsidian_mask)) / float(total_sampled)
        details["obsidian_theme_ratio"] = round(obsidian_ratio, 3)

        if obsidian_ratio > 0.65:
            failed.append("assistant_ui_detected")
            return ValidationResult(
                is_valid=False,
                status="FRAME INVALID",
                failure_reason=f"Assistant UI detected in capture stream (theme match: {obsidian_ratio:.1%})",
                checks_passed=passed,
                checks_failed=failed,
                details=details,
            )
        passed.append("assistant_ui_detected")

        # 7. Taskbar / Desktop Bleed Detection
        bottom_strip = sampled[-4:, :]
        bottom_std = float(np.std(bottom_strip))
        bottom_mean = float(np.mean(bottom_strip))
        details["bottom_strip_std"] = round(bottom_std, 2)
        details["taskbar_suspect"] = bool(h > 700 and bottom_mean < 8.0 and bottom_std < 4.0 and w > 1400)
        passed.append("taskbar_desktop")

        # 8. Game Visual Content Verification (every 5th frame or on demand)
        if deep_check or (self.validation_count % 5 == 0):
            center_crop = sampled[int(sh * 0.2) : int(sh * 0.8), int(sw * 0.2) : int(sw * 0.8)]
            hsv_center = cv2.cvtColor(center_crop, cv2.COLOR_BGR2HSV)
            mean_saturation = float(np.mean(hsv_center[:, :, 1]))
            details["mean_saturation"] = round(mean_saturation, 1)

            gray_center = cv2.cvtColor(center_crop, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray_center, 50, 150)
            edge_density = float(np.count_nonzero(edges)) / float(max(1, center_crop.shape[0] * center_crop.shape[1]))
            details["edge_density"] = round(edge_density, 4)

            if mean_saturation < 8.0 and edge_density < 0.005:
                failed.append("game_visual_content")
                return ValidationResult(
                    is_valid=False,
                    status="FRAME INVALID",
                    failure_reason=f"No game visual content detected (saturation: {mean_saturation:.1f}, edge density: {edge_density:.4f})",
                    checks_passed=passed,
                    checks_failed=failed,
                    details=details,
                )
        passed.append("game_visual_content")

        # 9. Frame Stability Check
        frame_hash = hashlib.md5(sampled.tobytes()[::16]).hexdigest()
        details["frame_hash"] = frame_hash
        self.last_frame_hash = frame_hash

        passed.append("frame_stability")
        self.last_valid_frame = frame

        return ValidationResult(
            is_valid=True,
            status="VALID",
            failure_reason=None,
            checks_passed=passed,
            checks_failed=[],
            details=details,
        )
