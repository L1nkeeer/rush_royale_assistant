"""
Real Mana Dataset Extraction & Provenance Tool.
Implements Section 1 and 2 of the MASTER SPECIFICATION.

Extracts real-game mana crops from WinRR.exe screenshots with complete provenance:
- match_id
- session_id
- timestamp
- frame_id
- crop_path
- ground_truth_value
- capture_backend
- calibration_id
- cohort (LOW, 3-DIGIT, 4-DIGIT, TRANSITION, ANIMATION)

Target minimum:
- LOW MANA: 100+
- 3-DIGIT: 200+
- 4-DIGIT: 200+
- TRANSITION FRAMES: 100+
- ANIMATION / GLOW / EFFECT: 100+
"""

from __future__ import annotations

import collections
import glob
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import AssistantConfig
from vision.calibration import CalibrationProfile, CalibrationSystem, ViewportROI
from vision.mana_detector import ManaDetector


class RealManaDatasetExtractor:
    def __init__(
        self,
        screenshots_dir: str = "data/screenshots",
        output_dir: str = "dataset/real_samples/mana",
        manifest_path: str = "dataset/real_samples/mana_manifest.json",
    ):
        self.screenshots_dir = PROJECT_ROOT / screenshots_dir
        self.output_dir = PROJECT_ROOT / output_dir
        self.manifest_path = PROJECT_ROOT / manifest_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.calib = CalibrationSystem()
        self.config = AssistantConfig.load()
        self.profile = CalibrationProfile.from_board_calibration(self.config.calibration)
        self.detector = ManaDetector(ignore_left_flask=True)
        self.detector.min_ocr_interval = 0.0

    def extract_all(self) -> Dict[str, Any]:
        """Extracts and labels real mana crops from all available game screenshots."""
        screenshot_files = sorted(list(self.screenshots_dir.glob("*/*.jpg")) + list(self.screenshots_dir.glob("*/*.png")))
        print(f"Found {len(screenshot_files)} screenshots across match folders.")

        manifest_entries: List[Dict[str, Any]] = []
        cohort_counts: Dict[str, int] = collections.defaultdict(int)

        # Never destroy labels a human actually verified when re-extracting.
        # Everything else is detector output and must not be treated as truth.
        manual_labels: Dict[str, int] = {}
        if self.manifest_path.exists():
            try:
                previous = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                for entry in previous.get("samples", []):
                    source = str(entry.get("label_source", "")).strip().lower()
                    if entry.get("verified") is True or source in ("manual", "human"):
                        name = entry.get("filename")
                        value = entry.get("ground_truth_value")
                        if name and value is not None:
                            manual_labels[str(name)] = int(value)
            except Exception as exc:
                print(f"[!] Could not read previous manifest for manual labels: {exc}")

        for idx, shot_path in enumerate(screenshot_files):
            match_id = shot_path.parent.name
            stem = shot_path.stem
            match_ts = 0.0

            # Extract timestamp from stem if available (e.g. before_1789293766758)
            ts_match = re.search(r"(\d{10,13})", stem)
            if ts_match:
                ts_raw = int(ts_match.group(1))
                match_ts = ts_raw / 1000.0 if ts_raw > 1e11 else float(ts_raw)
            else:
                match_ts = shot_path.stat().st_mtime

            frame = cv2.imread(str(shot_path))
            if frame is None:
                continue

            h, w = frame.shape[:2]
            vx, vy, vw, vh = self.calib.detect_game_viewport(frame)
            viewport = frame[vy : vy + vh, vx : vx + vw]
            vw_h, vw_w = viewport.shape[:2]

            # 1. Player Mana Flask crop (Exact calibrated ViewportROI)
            flask_crop = self.profile.mana.crop(viewport)

            # 2. Summon Button Cost crop (Exact calibrated ViewportROI)
            summon_crop = self.profile.summon.crop(viewport)

            # Process Player Mana Flask
            if flask_crop.size > 0:
                self.detector.reset()
                flask_val, flask_conf = self.detector.detect_mana(flask_crop, save_debug=False)
                # Compute visual characteristics for glow/animation
                hsv = cv2.cvtColor(flask_crop, cv2.COLOR_BGR2HSV)
                glow_score = float(np.mean(hsv[:, :, 1]))  # High saturation = glow / magic elixir
                val_score = float(np.mean(hsv[:, :, 2]))

                # Determine cohort.  A detector reading is NOT ground truth:
                # it is kept as detected_value, while ground_truth_value stays
                # empty unless a human verified this exact crop.
                is_animation = glow_score > 110 or val_score > 120
                is_transition = "after" in stem.lower()

                flask_fname = f"{match_id}_{stem}_player_mana.png"
                detected_gt = flask_val if (flask_val is not None and flask_conf >= 0.50) else None
                gt_val = manual_labels.get(flask_fname)
                bucket = gt_val if gt_val is not None else detected_gt

                cohort = "UNREADABLE"
                if is_animation:
                    cohort = "ANIMATION"
                elif is_transition:
                    cohort = "TRANSITION"
                elif bucket is not None and bucket < 100:
                    cohort = "LOW"
                elif bucket is not None and bucket >= 1000:
                    cohort = "4-DIGIT"
                elif bucket is not None:
                    cohort = "3-DIGIT"

                flask_out = self.output_dir / flask_fname
                cv2.imwrite(str(flask_out), flask_crop)

                entry_flask = {
                    "match_id": match_id,
                    "session_id": f"sess_{match_id}",
                    "timestamp": match_ts,
                    "frame_id": stem,
                    "crop_type": "player_mana",
                    "filename": flask_fname,
                    "path": str(flask_out.relative_to(PROJECT_ROOT)),
                    "ground_truth_value": gt_val,
                    "detected_value": flask_val,
                    "label_source": "manual" if gt_val is not None else "detector_unverified",
                    "verified": gt_val is not None,
                    "confidence": round(flask_conf, 3),
                    "capture_backend": "WIN32_PRINTWINDOW",
                    "calibration_id": "calib_default_9_16",
                    "cohort": cohort,
                    "is_animation": is_animation,
                    "is_transition": is_transition,
                }
                manifest_entries.append(entry_flask)
                cohort_counts[cohort] += 1

            # Process Summon Button Cost
            if summon_crop.size > 0:
                self.detector.reset()
                sum_val, sum_conf = self.detector.detect_mana(summon_crop, save_debug=False)
                sum_fname = f"{match_id}_{stem}_summon_cost.png"
                sum_out = self.output_dir / sum_fname
                cv2.imwrite(str(sum_out), summon_crop)

                detected_sum = sum_val if (sum_val is not None and sum_conf >= 0.50) else None
                gt_sum = manual_labels.get(sum_fname)
                bucket_sum = gt_sum if gt_sum is not None else detected_sum
                sum_cohort = "UNREADABLE"
                if bucket_sum is not None:
                    sum_cohort = "3-DIGIT" if bucket_sum < 1000 else "4-DIGIT"
                if "after" in stem.lower():
                    sum_cohort = "TRANSITION"

                entry_sum = {
                    "match_id": match_id,
                    "session_id": f"sess_{match_id}",
                    "timestamp": match_ts,
                    "frame_id": stem,
                    "crop_type": "summon_cost",
                    "filename": sum_fname,
                    "path": str(sum_out.relative_to(PROJECT_ROOT)),
                    "ground_truth_value": gt_sum,
                    "detected_value": sum_val,
                    "label_source": "manual" if gt_sum is not None else "detector_unverified",
                    "verified": gt_sum is not None,
                    "confidence": round(sum_conf, 3),
                    "capture_backend": "WIN32_PRINTWINDOW",
                    "calibration_id": "calib_default_9_16",
                    "cohort": sum_cohort,
                    "is_animation": False,
                    "is_transition": "after" in stem.lower(),
                }
                manifest_entries.append(entry_sum)
                cohort_counts[sum_cohort] += 1

        # Write manifest
        with open(self.manifest_path, "w", encoding="utf-8") as f:
            json.dump({
                "library_version": "v2.0.0-real-balanced",
                "extracted_at": time.time(),
                "total_samples": len(manifest_entries),
                "cohort_counts": dict(cohort_counts),
                "samples": manifest_entries,
            }, f, indent=2)

        print(f"Extraction completed: {len(manifest_entries)} samples saved.")
        print(f"Cohort distribution: {dict(cohort_counts)}")
        return {
            "total_samples": len(manifest_entries),
            "cohort_counts": dict(cohort_counts),
            "manifest_path": str(self.manifest_path),
        }


if __name__ == "__main__":
    extractor = RealManaDatasetExtractor()
    res = extractor.extract_all()
    print("Result:", res)
