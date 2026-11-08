"""
Mana & Numeric HUD Detector for Rush Royale.
Features:
1. Precise crop of mana flask numeric text.
2. Resilient digit segmentation and multi-scale template matching (0-9).
3. Multi-frame temporal consensus (3-frame buffer).
4. Delta validation (+passive generation or -summon/upgrade cost, flags wild drops as OCR_INVALID).
5. Detailed diagnostics reporting: expected, raw OCR, segmented digits, confidence, status.
6. Saves exact ROI image to debug/mana_crop.png.
7. Never defaults to 1 or 100 on weak confidence; returns None (UNKNOWN).
"""

from __future__ import annotations

import collections
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("ManaDetector")


@dataclass
class ManaDetectionResult:
    value: Optional[int] = None
    confidence: float = 0.0
    timestamp: float = field(default_factory=time.time)
    roi: Optional[Tuple[int, int, int, int]] = None
    source: str = "CANONICAL_MANA_DETECTOR"
    status: str = "UNKNOWN"  # "OK", "OCR_INVALID", "UNKNOWN", "EMPTY_CROP"


@dataclass
class ManaDiagnostic:
    detected_mana: Optional[int] = None
    expected_mana: Optional[int] = None
    raw_ocr_str: str = ""
    segmented_digits: List[Tuple[int, float]] = field(default_factory=list)  # (digit, score)
    confidence: float = 0.0
    status: str = "UNKNOWN"  # "OK", "OCR_INVALID", "UNKNOWN", "FALLBACK_REJECTED"


class ManaDetector:
    def __init__(
        self,
        max_ocr_fps: float = 5.0,
        consensus_frames: int = 3,
        debug_dir: str = "debug",
        ignore_left_flask: bool = False,
        require_consensus: bool = False,
    ):
        self.digit_templates: Dict[int, np.ndarray] = self._build_digit_templates()
        self._load_real_digit_templates()
        self.min_ocr_interval: float = 1.0 / max(1.0, max_ocr_fps)
        self.last_ocr_time: float = 0.0
        self._last_crop_signature: Optional[np.ndarray] = None
        self.debug_dir = Path(debug_dir)
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        self.ignore_left_flask = ignore_left_flask
        self.require_consensus = require_consensus

        # Multi-frame consensus
        self.consensus_frames = consensus_frames
        self.recent_readings: Deque[Tuple[int, float]] = collections.deque(maxlen=consensus_frames)

        # State tracking
        self.last_confirmed_mana: Optional[int] = None
        self.last_confirmed_time: float = 0.0
        self._low_drop_candidate: Optional[Tuple[int, float]] = None
        self.last_diagnostic: ManaDiagnostic = ManaDiagnostic()
        self.last_result: ManaDetectionResult = ManaDetectionResult()
        self.ocr_failures_count: int = 0

    def detect_mana_result(
        self,
        mana_crop_bgr: np.ndarray,
        expected_mana: Optional[int] = None,
        save_debug: bool = True,
    ) -> ManaDetectionResult:
        """Returns structured ManaDetectionResult containing value, confidence, timestamp, roi, source."""
        self.detect_mana(mana_crop_bgr, expected_mana=expected_mana, save_debug=save_debug)
        return self.last_result

    def _build_digit_templates(self) -> Dict[int, List[np.ndarray]]:
        """Generates crisp normalized digit templates for numerals 0-9 across multiple font styles and weights."""
        templates = collections.defaultdict(list)
        fonts = [cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_COMPLEX]
        for d in range(10):
            for font in fonts:
                for thickness in (1, 2):
                    canvas = np.zeros((60, 50), dtype=np.uint8)
                    cv2.putText(canvas, str(d), (10, 45), font, 1.2, 255, thickness)
                    cnts, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if cnts:
                        x, y, w, h = cv2.boundingRect(cnts[0])
                        crop = canvas[y : y + h, x : x + w]
                        templates[d].append(cv2.resize(crop, (16, 24)))
        return dict(templates)

    def _load_real_digit_templates(self) -> None:
        """Load optional glyphs cut from real game screenshots.

        The installed game font is not the same as OpenCV's Hershey fonts.
        Real glyphs therefore take priority during matching, while generated
        templates remain as a fallback for synthetic/test crops.
        """
        root = Path(__file__).resolve().parent.parent
        digits_dir = root / "dataset" / "game_assets" / "digits"
        if not digits_dir.exists():
            return
        for directory in sorted(digits_dir.iterdir()):
            if not directory.is_dir() or not directory.name.isdigit():
                continue
            digit = int(directory.name)
            if not 0 <= digit <= 9:
                continue
            for path in sorted(directory.glob("*.png"))[:8]:
                glyph = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
                if glyph is None or glyph.size == 0:
                    continue
                self.digit_templates.setdefault(digit, []).insert(
                    0, cv2.resize(glyph, (16, 24), interpolation=cv2.INTER_AREA)
                )

    def detect_mana(
        self,
        mana_crop_bgr: np.ndarray,
        expected_mana: Optional[int] = None,
        save_debug: bool = True,
    ) -> Tuple[Optional[int], float]:
        """
        Extracts numeric mana value from mana ROI with multi-frame consensus and delta validation.
        Saves debug/mana_crop.png. Never returns default 1 or 100 on weak confidence.
        """
        if mana_crop_bgr is None or mana_crop_bgr.size == 0:
            diag = ManaDiagnostic(status="EMPTY_CROP", confidence=0.0)
            self.last_diagnostic = diag
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            return None, 0.0

        h, w = mana_crop_bgr.shape[:2]
        if h < 12 or w < 24:
            diag = ManaDiagnostic(status="CROP_TOO_SMALL", confidence=0.0)
            self.last_diagnostic = diag
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            return None, 0.0

        # This timestamp drives OCR throttling and plausibility intervals, so
        # it must not be affected by wall-clock/NTP adjustments.
        now = time.monotonic()
        # A changed crop (for example a real summon spend) must bypass the
        # interval cache immediately; a small signature keeps this check cheap.
        gray_signature = cv2.resize(
            cv2.cvtColor(mana_crop_bgr, cv2.COLOR_BGR2GRAY), (8, 8), interpolation=cv2.INTER_AREA
        ).astype(np.float32)
        crop_changed = (
            self._last_crop_signature is not None
            and float(np.mean(cv2.absdiff(gray_signature, self._last_crop_signature))) > 10.0
        )
        # OCR is intentionally rate-limited.  Vision can run at 10–15 FPS, but
        # re-segmenting every digit on every animation frame only burns CPU and
        # makes the board appear to stop updating.  Reuse the most recent result
        # until the configured OCR interval has elapsed.
        if self.last_ocr_time and (now - self.last_ocr_time) < self.min_ocr_interval and not crop_changed:
            if self.last_result.status == "OK":
                return self.last_result.value, self.last_result.confidence
            return None, self.last_result.confidence
        self.last_ocr_time = now
        self._last_crop_signature = gray_signature

        if save_debug:
            try:
                debug_path = self.debug_dir / "mana_crop.png"
                cv2.imwrite(str(debug_path), mana_crop_bgr)
            except Exception:
                pass

        # Live mana ROIs include the glowing flask on the left.  Its highlights
        # can become convincing extra digit contours, so exclude that area for
        # the real-game detector.  Synthetic/unit tests keep the full crop.
        digits_area = mana_crop_bgr
        if self.ignore_left_flask and w >= 100:
            digits_area = mana_crop_bgr[:, int(w * 0.23) : int(w * 0.96)]
        hsv = cv2.cvtColor(digits_area, cv2.COLOR_BGR2HSV)

        # Dual-strategy mask:
        # 1. High-brightness mask for crisp white/cyan numerals
        hsv_mask = (hsv[:, :, 2] > 180) & (hsv[:, :, 1] < 150)

        # 2. CLAHE + Otsu adaptive thresholding for anti-aliased HUD text
        gray = cv2.cvtColor(digits_area, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4)).apply(gray)
        _, otsu = cv2.threshold(clahe, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        adaptive_mask = (otsu > 0) & (hsv[:, :, 2] > 135) & (hsv[:, :, 1] < 165)

        # The game uses a cyan/white outlined font for mana, but a yellow badge with dark text for summon cost.
        is_yellow_badge = float(np.mean((hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 45) & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 120))) > 0.20
        if is_yellow_badge:
            text_mask = (gray < 140) & (hsv[:, :, 2] < 160)
            text_mask[: max(1, int(gray.shape[0] * 0.08)), :] = False
            text_mask[int(gray.shape[0] * 0.92) :, :] = False
            text_mask[:, : max(1, int(gray.shape[1] * 0.05))] = False
            text_mask[:, int(gray.shape[1] * 0.95) :] = False
            text_mask_u8 = np.uint8(text_mask * 255)
        else:
            bright_gray_mask = gray > 165
            bright_gray_mask[: max(1, int(gray.shape[0] * 0.12))] = False
            bright_gray_mask[int(gray.shape[0] * 0.95) :] = False
            text_mask = hsv_mask | adaptive_mask | bright_gray_mask
            text_mask_u8 = np.uint8(text_mask * 255)

        # Clean small noise artifacts
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 2))
        text_mask_u8 = cv2.morphologyEx(text_mask_u8, cv2.MORPH_CLOSE, kernel)

        cnts, _ = cv2.findContours(text_mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        # Filter digit candidate bounding boxes
        digit_boxes = []
        dh, dw = digits_area.shape[:2]
        for c in cnts:
            x, y, cw, ch = cv2.boundingRect(c)
            # Ignore the flask/border touching the crop edge and large HUD
            # highlights.  Digits remain comfortably inside the calibrated ROI.
            # The last digit may touch a tightly calibrated right edge on a
            # smaller PrintWindow capture.  Only reject edge contours in the
            # flask/background part of the ROI; keep a right-side glyph.
            touches_right_background = x + cw >= dw - 1 and x < int(dw * 0.30)
            if x <= 1 or y <= 1 or touches_right_background or y + ch >= dh - 1:
                continue
            # A group of joined small HUD numerals can be wider than a single
            # glyph; retain it for the splitter below instead of rejecting it
            # as a banner fragment.
            if ch >= 8 and 3 <= cw <= int(dw * 0.35) and int(dh * 0.15) <= y <= int(dh * 0.78):
                aspect = ch / float(max(1, cw))
                if 0.30 <= aspect <= 3.5:
                    digit_boxes.append((x, y, cw, ch))

        if not digit_boxes:
            diag = ManaDiagnostic(
                status="NO_DIGITS_FOUND",
                expected_mana=expected_mana,
                confidence=0.0,
            )
            self.last_diagnostic = diag
            self.ocr_failures_count += 1
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            self._save_failure_artifact("NO_DIGITS_FOUND", None, 0.0, "")
            return None, 0.0

        # Sort left to right
        digit_boxes.sort(key=lambda b: b[0])

        # Remove overlapping horizontal bounding boxes (keep larger)
        cleaned_boxes = []
        for box in digit_boxes:
            if not cleaned_boxes:
                cleaned_boxes.append(box)
                continue
            prev_x, prev_y, prev_w, prev_h = cleaned_boxes[-1]
            curr_x, curr_y, curr_w, curr_h = box
            # If significant horizontal overlap (>50% of width)
            if curr_x < prev_x + prev_w * 0.5:
                if curr_w * curr_h > prev_w * prev_h:
                    cleaned_boxes[-1] = box
            else:
                cleaned_boxes.append(box)

        # Adjacent outlined glyphs can touch after resizing/compression. Split
        # an abnormally wide component at its weakest vertical column so a
        # value such as 14218 is not reduced to the two digits of its strongest
        # contours.
        split_boxes = []
        for x, y, cw, ch in cleaned_boxes:
            if cw <= ch * 1.05:
                split_boxes.append((x, y, cw, ch))
                continue
            component = text_mask_u8[y : y + ch, x : x + cw]
            projection = np.count_nonzero(component, axis=0)
            if cw <= ch * 1.8:
                lo = max(3, int(cw * 0.35))
                hi = min(cw - 3, int(cw * 0.65))
                cut = lo + int(np.argmin(projection[lo:hi])) if hi > lo else cw // 2
                if cut >= 3 and cw - cut >= 3:
                    split_boxes.extend(((x, y, cut, ch), (x + cut, y, cw - cut, ch)))
                else:
                    split_boxes.append((x, y, cw, ch))
                continue

            # A very wide component in the small live-game HUD can contain
            # three or more connected digits.  Split at several low-ink
            # columns, but keep the established two-way behaviour above for
            # ordinary font glyphs and synthetic test images.
            segment_count = int(np.ceil(cw / float(max(1, ch) * 0.82)))
            boundaries = [0]
            for index in range(1, segment_count):
                expected = int(round(cw * index / segment_count))
                radius = max(2, int(cw / segment_count * 0.30))
                lo = max(3, expected - radius)
                hi = min(cw - 3, expected + radius + 1)
                if hi <= lo:
                    continue
                boundaries.append(lo + int(np.argmin(projection[lo:hi])))
            boundaries.append(cw)
            if len(boundaries) != segment_count + 1:
                split_boxes.append((x, y, cw, ch))
                continue
            for left, right in zip(boundaries, boundaries[1:]):
                if right - left >= 3:
                    split_boxes.append((x + left, y, right - left, ch))
        cleaned_boxes = split_boxes

        # Match each segmented glyph against digit templates
        recognized_digits: List[Tuple[int, float]] = []
        raw_ocr_str = ""

        for x, y, cw, ch in cleaned_boxes:
            glyph = text_mask_u8[y : y + ch, x : x + cw]
            if glyph.size == 0:
                continue
            glyph_norm = cv2.resize(glyph, (16, 24))

            best_d = -1
            best_score = -1.0
            for d, tmpl_list in self.digit_templates.items():
                for tmpl in tmpl_list:
                    res = cv2.matchTemplate(glyph_norm, tmpl, cv2.TM_CCOEFF_NORMED)
                    score = float(res[0][0])
                    if score > best_score:
                        best_score = score
                        best_d = d

            if best_score >= 0.45:
                recognized_digits.append((best_d, best_score))
                raw_ocr_str += str(best_d)

        if not raw_ocr_str:
            diag = ManaDiagnostic(
                status="WEAK_DIGIT_MATCH",
                expected_mana=expected_mana,
                raw_ocr_str=raw_ocr_str,
                confidence=0.0,
            )
            self.last_diagnostic = diag
            self.ocr_failures_count += 1
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            self._save_failure_artifact("WEAK_DIGIT_MATCH", None, 0.0, raw_ocr_str)
            return None, 0.0

        try:
            raw_val = int(raw_ocr_str)
        except ValueError:
            diag = ManaDiagnostic(status="PARSE_ERROR", raw_ocr_str=raw_ocr_str)
            self.last_diagnostic = diag
            self.ocr_failures_count += 1
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            self._save_failure_artifact("PARSE_ERROR", None, 0.0, raw_ocr_str)
            return None, 0.0

        scores = [s for _, s in recognized_digits]
        avg_score = float(np.mean(scores)) if scores else 0.0

        # Delta validation against last confirmed mana
        # In Rush Royale, mana is between 0 and 50,000
        if raw_val < 0 or raw_val > 50000:
            diag = ManaDiagnostic(
                status="OCR_INVALID",
                detected_mana=raw_val,
                expected_mana=expected_mana,
                raw_ocr_str=raw_ocr_str,
                segmented_digits=recognized_digits,
                confidence=avg_score,
            )
            self.last_diagnostic = diag
            self.ocr_failures_count += 1
            self.last_result = ManaDetectionResult(
                value=None,
                confidence=diag.confidence,
                timestamp=time.monotonic(),
                status=diag.status,
            )
            self._save_failure_artifact("VALUE_OUT_OF_RANGE", raw_val, avg_score, raw_ocr_str)
            return None, 0.0

        # Sanity check: sudden drop from large value to 1 is a known OCR glitch
        if self.last_confirmed_mana is not None:
            delta = raw_val - self.last_confirmed_mana
            time_delta = max(0.1, now - self.last_confirmed_time)

            # If last was > 200 and now drops to <= 5 without a valid match reset:
            # A stray glyph ("1" from another HUD element) can look like a huge
            # drop, but a real "spent everything" stays low on the next capture.
            # Reject only the first low frame; accept the second consecutive
            # agreeing one, otherwise mana reads UNKNOWN for the whole window.
            if self.last_confirmed_mana > 200 and raw_val <= 5:
                previous_low = self._low_drop_candidate
                agreed = (
                    previous_low is not None
                    and abs(previous_low[0] - raw_val) <= 1
                    and (now - previous_low[1]) <= 2.0
                    and avg_score >= 0.50
                )
                self._low_drop_candidate = (raw_val, now)
                if not agreed:
                    diag = ManaDiagnostic(
                        status="OCR_INVALID",
                        detected_mana=raw_val,
                        expected_mana=self.last_confirmed_mana,
                        raw_ocr_str=raw_ocr_str,
                        segmented_digits=recognized_digits,
                        confidence=avg_score,
                    )
                    self.last_diagnostic = diag
                    self.ocr_failures_count += 1
                    self.last_result = ManaDetectionResult(
                        value=None,
                        confidence=diag.confidence,
                        timestamp=time.monotonic(),
                        status=diag.status,
                    )
                    self._save_failure_artifact("UNEXPLAINED_MANA_DROP", raw_val, avg_score, raw_ocr_str)
                    logger.warning(f"Mana drop {self.last_confirmed_mana} -> {raw_val} rejected as OCR_INVALID")
                    return None, 0.0
            else:
                self._low_drop_candidate = None

            # A single bad glyph can turn a two/three digit value into a much
            # larger number (for example 68 -> 2070).  Mana can rise quickly,
            # but not by thousands between adjacent captures.  Let a value
            # through only after it is observed twice, so a real transition is
            # recovered while a one-frame OCR jump is discarded.
            max_rise = max(500, int(time_delta * 300))
            if delta > max_rise:
                repeated = sum(1 for value, _ in self.recent_readings if value == raw_val)
                if repeated < 1:
                    diag = ManaDiagnostic(
                        status="OCR_INVALID",
                        detected_mana=raw_val,
                        expected_mana=self.last_confirmed_mana,
                        raw_ocr_str=raw_ocr_str,
                        segmented_digits=recognized_digits,
                        confidence=avg_score,
                    )
                    self.last_diagnostic = diag
                    self.ocr_failures_count += 1
                    self.recent_readings.append((raw_val, avg_score))
                    self.last_result = ManaDetectionResult(
                        value=None,
                        confidence=diag.confidence,
                        timestamp=time.monotonic(),
                        status=diag.status,
                    )
                    self._save_failure_artifact("UNEXPLAINED_MANA_JUMP", raw_val, avg_score, raw_ocr_str)
                    return None, 0.0

        # Multi-frame consensus buffer
        self.recent_readings.append((raw_val, avg_score))

        # Check consensus across recent frames
        recent_values = [value for value, _ in self.recent_readings]
        readings_agree = (
            len(recent_values) >= 2
            and sum(1 for value in recent_values if abs(value - raw_val) <= 50) >= 2
        )
        if len(self.recent_readings) >= 2 and (readings_agree or not self.require_consensus):
            vals = [v for v, _ in self.recent_readings]
            # If at least 2 readings agree within +/- 50 (passive generation range)
            consensus_val = raw_val
            consensus_conf = avg_score
            self.last_confirmed_mana = consensus_val
            self.last_confirmed_time = now

            diag = ManaDiagnostic(
                status="OK",
                detected_mana=consensus_val,
                expected_mana=expected_mana,
                raw_ocr_str=raw_ocr_str,
                segmented_digits=recognized_digits,
                confidence=round(consensus_conf, 2),
            )
            self.last_diagnostic = diag
            self.last_result = ManaDetectionResult(
                value=consensus_val,
                confidence=consensus_conf,
                timestamp=now,
                status="OK",
            )
            return consensus_val, consensus_conf
        else:
            # First reading or building consensus.  With require_consensus a
            # disagreeing reading must stay pending: accepting it here (and
            # overwriting last_confirmed_mana) defeated the consensus guard and
            # made the next correct value look like an impossible jump.  The
            # very first reading has nothing to disagree with, so it is used as
            # the anchor instead of leaving the HUD empty until a second frame.
            first_reading = len(self.recent_readings) == 1
            if avg_score >= 0.50 and (not self.require_consensus or first_reading):
                self.last_confirmed_mana = raw_val
                self.last_confirmed_time = now
                diag = ManaDiagnostic(
                    status="OK",
                    detected_mana=raw_val,
                    expected_mana=expected_mana,
                    raw_ocr_str=raw_ocr_str,
                    segmented_digits=recognized_digits,
                    confidence=round(avg_score, 2),
                )
                self.last_diagnostic = diag
                self.last_result = ManaDetectionResult(
                    value=raw_val,
                    confidence=avg_score,
                    timestamp=now,
                    status="OK",
                )
                return raw_val, avg_score
            else:
                diag = ManaDiagnostic(
                    status="CONSENSUS_PENDING",
                    detected_mana=raw_val,
                    expected_mana=expected_mana,
                    raw_ocr_str=raw_ocr_str,
                    confidence=round(avg_score, 2),
                )
                self.last_diagnostic = diag
                self.last_result = ManaDetectionResult(
                    value=None,
                    confidence=avg_score,
                    timestamp=now,
                    status="CONSENSUS_PENDING",
                )
                return None, avg_score

    def get_last_failure_report(self) -> Dict[str, Any]:
        """Returns structured diagnostic record of the latest OCR attempt."""
        return {
            "expected": self.last_diagnostic.expected_mana,
            "detected": self.last_diagnostic.detected_mana,
            "raw_ocr": self.last_diagnostic.raw_ocr_str,
            "segmented_digits": self.last_diagnostic.segmented_digits or [],
            "confidence": self.last_diagnostic.confidence,
            "status": self.last_diagnostic.status,
            "total_failures": self.ocr_failures_count,
        }

    def reset(self) -> None:
        self.recent_readings.clear()
        self.last_confirmed_mana = None
        self.last_confirmed_time = 0.0
        self._low_drop_candidate = None
        self._last_crop_signature = None
        self.last_diagnostic = ManaDiagnostic()
        self.last_result = ManaDetectionResult()

    def _save_failure_artifact(
        self,
        reason: str,
        current_candidate: Optional[int] = None,
        confidence: float = 0.0,
        raw_ocr: str = "",
        roi: Optional[Tuple[int, int, int, int]] = None,
    ) -> None:
        """Persists debug/mana_failure.json with full error diagnostics (Phase 14 & Section 6)."""
        try:
            record = {
                "timestamp": time.time(),
                "ROI": roi or (0, 0, 0, 0),
                "backend": "CANONICAL_MANA_DETECTOR",
                "recognized_candidates": raw_ocr,
                "confidence": round(confidence, 3),
                "previous_value": self.last_confirmed_mana,
                "current_candidate": current_candidate,
                "reason_for_rejection": reason,
            }
            fail_path = self.debug_dir / "mana_failure.json"
            with open(fail_path, "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2)
        except Exception as e:
            logger.debug(f"Could not save mana_failure.json: {e}")
