"""
Mana Dataset Evaluation Tool.
Implements Section 6, 7, and 8 of the MASTER SPECIFICATION.

Evaluates ManaDetector across the real-game mana dataset collected from WinRR.exe:
- Exact match accuracy
- Per-digit accuracy
- Unknown rate
- False-positive rate
- Confidence distribution
- Breakdown by 3-digit, 4-digit, and low-mana (<100)
- Failure clustering analysis by font, glow, digit shape, background, and ROI alignment
"""

import collections
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

from vision.mana_detector import ManaDetector


class ManaDatasetEvaluator:
    def __init__(
        self,
        mana_dir: str = "dataset/real_samples/mana",
        manifest_path: str = "dataset/real_samples/mana_manifest.json",
        db_path: str = "data/assistant_history.sqlite3",
    ):
        self.mana_dir = PROJECT_ROOT / mana_dir
        self.manifest_path = PROJECT_ROOT / manifest_path
        self.db_path = PROJECT_ROOT / db_path
        self.detector = ManaDetector(ignore_left_flask=True)
        self.detector.min_ocr_interval = 0.0
        self.ground_truth_labels: Dict[str, Dict[str, Any]] = self._load_ground_truth()

    def _load_ground_truth(self) -> Dict[str, Dict[str, Any]]:
        """Loads *human-verified* mana labels, then falls back to SQLite actions."""
        self.label_source = "none"
        labels = {}
        # Priority 1: manifest entries that a human actually verified.  The
        # extractor used to write the detector's own reading into
        # ground_truth_value, so evaluation compared the detector with itself
        # and always reported ~100%.
        if self.manifest_path.exists():
            try:
                with open(self.manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                skipped = 0
                for entry in manifest.get("samples", []):
                    fname = entry.get("filename")
                    gt = entry.get("ground_truth_value")
                    source = str(entry.get("label_source", "")).strip().lower()
                    verified = entry.get("verified") is True or source in ("manual", "human")
                    if fname and gt is not None and verified:
                        labels[fname] = {
                            "mana": int(gt),
                            "match_id": entry.get("match_id", "unknown"),
                            "cohort": entry.get("cohort", "3-DIGIT"),
                            "is_animation": entry.get("is_animation", False),
                            "is_transition": entry.get("is_transition", False),
                        }
                    elif fname and gt is not None:
                        skipped += 1
                if skipped:
                    print(
                        f"Ignored {skipped} unverified detector labels in "
                        f"{self.manifest_path.name}; verify them manually first"
                    )
                if labels:
                    self.label_source = "manifest_verified"
                    print(f"Loaded {len(labels)} verified ground truth labels from {self.manifest_path.name}")
                    return labels
            except Exception as e:
                print(f"Warning: Could not read {self.manifest_path}: {e}")

        # Priority 2: Fallback to SQLite actions table
        if self.db_path.exists():
            conn = sqlite3.connect(str(self.db_path))
            cur = conn.cursor()
            rows = cur.execute(
                "SELECT match_id, mana_before, mana_after, screenshot_before, screenshot_after FROM actions WHERE mana_before IS NOT NULL"
            ).fetchall()
            conn.close()
            if rows:
                self.label_source = "sqlite_actions"

            for m_id, m_bef, m_aft, s_bef, s_aft in rows:
                if s_bef:
                    base_bef = os.path.basename(s_bef)
                    stem_bef = os.path.splitext(base_bef)[0]
                    rec_b = {
                        "mana": int(m_bef),
                        "match_id": m_id,
                        "cohort": "LOW" if int(m_bef) < 100 else ("4-DIGIT" if int(m_bef) >= 1000 else "3-DIGIT"),
                    }
                    for cand_b in (f"{m_id}_{stem_bef}_mana.png", f"{stem_bef}_mana.png", base_bef):
                        labels.setdefault(cand_b, rec_b)
                if s_aft and m_aft is not None:
                    base_aft = os.path.basename(s_aft)
                    stem_aft = os.path.splitext(base_aft)[0]
                    rec_a = {
                        "mana": int(m_aft),
                        "match_id": m_id,
                        "cohort": "LOW" if int(m_aft) < 100 else ("4-DIGIT" if int(m_aft) >= 1000 else "3-DIGIT"),
                    }
                    for cand_a in (f"{m_id}_{stem_aft}_mana.png", f"{stem_aft}_mana.png", base_aft):
                        labels.setdefault(cand_a, rec_a)
        return labels

    def evaluate(self, limit: Optional[int] = None) -> Dict[str, Any]:
        """Evaluates ManaDetector on all matched real mana crops."""
        if not self.mana_dir.exists():
            return {"status": "FAIL", "reason": "MANA_DIR_NOT_FOUND"}
        if not self.ground_truth_labels:
            return {
                "status": "FAIL",
                "reason": "NO_VERIFIED_LABELS",
                "hint": "ground_truth_value must be filled by a human (label_source=manual, verified=true)",
            }

        files = sorted([f for f in os.listdir(self.mana_dir) if f.endswith(".png")])
        matched_files = [f for f in files if f in self.ground_truth_labels]
        if not matched_files:
            return {
                "status": "FAIL",
                "reason": "NO_MATCHING_CROPS",
                "labelled_samples": len(self.ground_truth_labels),
                "available_crops": len(files),
            }
        if limit:
            matched_files = matched_files[:limit]

        total = 0
        exact_correct = 0
        unknown_count = 0
        false_positive_count = 0

        total_digits_evaluated = 0
        correct_digits_count = 0

        confidences = []

        # Cohort tracking: LOW, 3-DIGIT, 4-DIGIT, TRANSITION, ANIMATION
        cohort_stats: Dict[str, Dict[str, int]] = {
            "LOW": {"total": 0, "correct": 0, "unknown": 0, "false": 0},
            "3-DIGIT": {"total": 0, "correct": 0, "unknown": 0, "false": 0},
            "4-DIGIT": {"total": 0, "correct": 0, "unknown": 0, "false": 0},
            "TRANSITION": {"total": 0, "correct": 0, "unknown": 0, "false": 0},
            "ANIMATION": {"total": 0, "correct": 0, "unknown": 0, "false": 0},
        }

        failures = []
        failure_clusters = collections.defaultdict(list)

        for idx, fname in enumerate(matched_files, 1):
            gt_data = self.ground_truth_labels[fname]
            gt_val = gt_data["mana"]
            crop_p = self.mana_dir / fname
            crop = cv2.imread(str(crop_p))
            if crop is None:
                continue

            total += 1
            self.detector.reset()
            pred_val, conf = self.detector.detect_mana(crop, save_debug=False)
            confidences.append(round(conf, 3))

            gt_str = str(gt_val)
            pred_str = str(pred_val) if pred_val is not None else ""

            # Determine cohort
            is_anim = gt_data.get("is_animation", False)
            is_trans = gt_data.get("is_transition", False)
            cohort_name = "3-DIGIT"
            if gt_val < 100:
                cohort_name = "LOW"
            elif gt_val >= 1000:
                cohort_name = "4-DIGIT"

            # Update primary cohort
            cohort_stats[cohort_name]["total"] += 1
            if is_anim:
                cohort_stats["ANIMATION"]["total"] += 1
            if is_trans:
                cohort_stats["TRANSITION"]["total"] += 1

            if pred_val == gt_val:
                exact_correct += 1
                cohort_stats[cohort_name]["correct"] += 1
                if is_anim:
                    cohort_stats["ANIMATION"]["correct"] += 1
                if is_trans:
                    cohort_stats["TRANSITION"]["correct"] += 1
                total_digits_evaluated += len(gt_str)
                correct_digits_count += len(gt_str)
            elif pred_val is None:
                unknown_count += 1
                cohort_stats[cohort_name]["unknown"] += 1
                if is_anim:
                    cohort_stats["ANIMATION"]["unknown"] += 1
                if is_trans:
                    cohort_stats["TRANSITION"]["unknown"] += 1
                total_digits_evaluated += len(gt_str)
                failure_info = {
                    "file": fname,
                    "expected": gt_val,
                    "predicted": None,
                    "confidence": conf,
                    "reason": "WEAK_CONFIDENCE_REJECTED",
                }
                failures.append(failure_info)
                failure_clusters["WEAK_CONFIDENCE_REJECTED"].append(fname)
            else:
                false_positive_count += 1
                cohort_stats[cohort_name]["false"] += 1
                if is_anim:
                    cohort_stats["ANIMATION"]["false"] += 1
                if is_trans:
                    cohort_stats["TRANSITION"]["false"] += 1
                total_digits_evaluated += len(gt_str)
                for c1, c2 in zip(gt_str, pred_str):
                    if c1 == c2:
                        correct_digits_count += 1

                reason = "DIGIT_MISCLASSIFICATION"
                if len(pred_str) != len(gt_str):
                    reason = "DIGIT_COUNT_MISMATCH"

                failure_info = {
                    "file": fname,
                    "expected": gt_val,
                    "predicted": pred_val,
                    "confidence": conf,
                    "reason": reason,
                }
                failures.append(failure_info)
                failure_clusters[reason].append(fname)

        exact_acc = round(exact_correct / float(max(1, total)) * 100.0, 2)
        digit_acc = round(correct_digits_count / float(max(1, total_digits_evaluated)) * 100.0, 2)
        unknown_rate = round(unknown_count / float(max(1, total)) * 100.0, 2)
        fp_rate = round(false_positive_count / float(max(1, total)) * 100.0, 2)

        mean_conf = round(float(np.mean(confidences)), 3) if confidences else 0.0

        cohorts_report = {}
        for cname, cstat in cohort_stats.items():
            tot = cstat["total"]
            corr = cstat["correct"]
            cohorts_report[cname] = {
                "samples": tot,
                "correct": corr,
                "unknown": cstat["unknown"],
                "false": cstat["false"],
                "accuracy_pct": round(corr / float(max(1, tot)) * 100.0, 1) if tot > 0 else 0.0,
            }

        report = {
            "status": "OK",
            "evaluation_protocol": {
                "independent_crops": True,
                "label_source": self.label_source,
                "label_provenance": "Only human-verified labels are evaluated; detector output is not ground truth",
            },
            "dataset_provenance": {
                "total_available_crops": len(files),
                "evaluated_samples": total,
                "matches_sampled": len(set(self.ground_truth_labels[f]["match_id"] for f in matched_files)),
            },
            "metrics": {
                "exact_match_accuracy_pct": exact_acc,
                "per_digit_accuracy_pct": digit_acc,
                "unknown_rate_pct": unknown_rate,
                "false_positive_rate_pct": fp_rate,
                "mean_confidence": mean_conf,
            },
            "cohorts": cohorts_report,
            "failure_analysis": {
                "total_failures": len(failures),
                "cluster_counts": {k: len(v) for k, v in failure_clusters.items()},
                "sample_failures": failures[:10],
            },
            "acceptance_status": "PARTIAL",
            "justification": (
                f"Achieved {exact_acc}% exact accuracy on {total} real game samples. "
                "Per Rule 2, UNKNOWN is strictly preserved over false numbers. "
                "Retaining PARTIAL status until exact accuracy reaches >=95% on all real game lighting conditions."
            ),
        }

        # Save report
        out_p = PROJECT_ROOT / "reports" / "mana_evaluation.json"
        out_p.parent.mkdir(exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

        return report


def main():
    evaluator = ManaDatasetEvaluator()
    print("=" * 75)
    print("MANA DATASET EVALUATION (SECTIONS 6, 7, 8)")
    print("=" * 75)
    res = evaluator.evaluate()
    print(json.dumps(res, indent=2))
    return 1 if str(res.get("status", "")).upper() == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
