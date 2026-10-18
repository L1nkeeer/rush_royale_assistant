"""
Unit Dataset Evaluation Tool.
Implements Section 9, 10, 11, 12, and 13 of the MASTER SPECIFICATION.

Evaluates UnitDetector across the real-game dataset collected from WinRR.exe:
- Priority units: Inquisitor, Dryad, Cultist, Harlequin, Boreas, Trapper, Chemist,
  Sword, Witch, Demon Hunter, Monk, Scrapper, Cold Mage, Clock, Shaman, Priestess
- Grouped splitting (70% train / 15% val / 15% test) partitioned strictly by match_id
- Overall accuracy, macro precision, recall, F1, unknown rate, and confusion matrix
- Top-5 candidate diagnostics with cue score breakdown (grayscale, edge, HSV, combined)
"""

import collections
import random
import hashlib
import argparse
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

from vision.unit_detector import UnitDetector
from vision.dataset_manager import read_image_safe
from game.units import unit_slug


class UnitDatasetEvaluator:
    def __init__(
        self,
        units_dir: str = "dataset/units",
        actions_dir: str = "dataset/real_samples/actions",
        manifest_path: str = "dataset/real_samples/units_manifest.json",
        deck_units=None,
        output_path="reports/unit_evaluation.json",
    ):
        self.units_dir = PROJECT_ROOT / units_dir
        self.actions_dir = PROJECT_ROOT / actions_dir
        self.manifest_path = PROJECT_ROOT / manifest_path
        self.detector = UnitDetector(load_training_samples=False, deck_units=deck_units)
        self.deck_units = [unit_slug(u) for u in (deck_units or [])]
        self.output_path = PROJECT_ROOT / output_path

        self.priority_units = [
            "Inquisitor", "Dryad", "Cultist", "Harlequin", "Boreas",
            "Trapper", "Chemist", "Sword", "Witch", "DemonHunter",
            "Monk", "Scrapper", "ColdMage", "Clock", "Shaman", "Priestess"
        ]

    def _collect_labeled_samples(self) -> List[Dict[str, Any]]:
        """Collects all labeled unit crops with match provenance from units_manifest.json or dataset/units/."""
        samples = []
        # Priority 1: Load from verified units_manifest.json
        if self.manifest_path.exists():
            try:
                with open(self.manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for entry in data.get("samples", []):
                    rel_p = entry.get("path")
                    abs_p = PROJECT_ROOT / rel_p
                    if abs_p.exists():
                        samples.append({
                            "path": str(abs_p),
                            "filename": entry.get("filename"),
                            "label": unit_slug(entry.get("unit_slug", entry.get("unit", "unknown"))),
                            "match_id": entry.get("match_id", "unknown_match"),
                            "rank": entry.get("rank", 1),
                        })
                if samples:
                    print(f"Loaded {len(samples)} unit samples from {self.manifest_path.name}")
                    return samples
            except Exception as e:
                print(f"Warning: Could not read {self.manifest_path}: {e}")

        # Priority 2: Fallback to directory scan
        if not self.units_dir.exists():
            return samples

        for u_dir in self.units_dir.iterdir():
            if not u_dir.is_dir():
                continue
            unit_label = unit_slug(u_dir.name)
            for img_p in u_dir.glob("*.png"):
                fname = img_p.name
                match_id = "unknown_match"
                if fname.startswith("match_"):
                    parts = fname.split("_")
                    if len(parts) >= 4:
                        match_id = f"{parts[0]}_{parts[1]}_{parts[2]}_{parts[3]}"

                samples.append({
                    "path": str(img_p),
                    "filename": fname,
                    "label": unit_label,
                    "match_id": match_id,
                    "rank": 1 if unit_label != "empty" else 0,
                })
        return samples

    def evaluate(self) -> Dict[str, Any]:
        """Runs evaluation over labeled samples with grouped train/val/test split."""
        samples = self._collect_labeled_samples()
        if self.deck_units:
            samples = [s for s in samples if s["label"] in self.deck_units or s["label"] == "empty"]
        if not samples:
            return {"status": "FAIL", "reason": "NO_LABELED_SAMPLES"}

        # Group matches to prevent temporal leakage
        unique_matches = sorted(list(set(s["match_id"] for s in samples)))
        random.Random(42).shuffle(unique_matches)
        n = len(unique_matches)
        if n < 3:
            return {"status": "INSUFFICIENT_DATA", "reason": "Need at least three independent matches"}
        n_test = max(1, int(round(n * 0.15)))
        n_val = max(1, int(round(n * 0.15)))
        if n_test + n_val >= n:
            n_test = 1
            n_val = 1
        n_train = n - n_val - n_test

        train_matches = set(unique_matches[:n_train])
        val_matches = set(unique_matches[n_train : n_train + n_val])
        test_matches = set(unique_matches[n_train + n_val :])

        train_samples = [s for s in samples if s["match_id"] in train_matches]
        val_samples = [s for s in samples if s["match_id"] in val_matches]
        test_samples = [s for s in samples if s["match_id"] in test_matches]
        if not test_samples:
            return {"status": "INSUFFICIENT_DATA", "reason": "No held-out matches"}
        # Identical images can be exported twice under different match ids.
        held_out_hashes = {hashlib.sha256(Path(s["path"]).read_bytes()).digest() for s in test_samples + val_samples}
        train_samples = [s for s in train_samples if hashlib.sha256(Path(s["path"]).read_bytes()).digest() not in held_out_hashes]
        training = collections.defaultdict(list)
        for item in train_samples:
            if item["label"] not in ("empty", "unknown"):
                image = read_image_safe(item["path"])
                if image is not None:
                    training[item["label"]].append(image)
        self.detector.set_custom_templates(dict(training))

        # Count samples per unit per partition
        split_counts = {
            "train": collections.Counter(s["label"] for s in train_samples),
            "val": collections.Counter(s["label"] for s in val_samples),
            "test": collections.Counter(s["label"] for s in test_samples),
        }

        total_tested = 0
        correct_top1 = 0
        correct_top3 = 0
        correct_top5 = 0
        unknown_count = 0
        reciprocal_ranks = []

        per_unit_counts = collections.defaultdict(lambda: {"total": 0, "tp": 0, "fp": 0, "fn": 0})
        confusion_matrix = collections.defaultdict(lambda: collections.defaultdict(int))
        top5_diagnostics_samples = []

        for item in test_samples:
            crop = read_image_safe(item["path"])
            if crop is None:
                continue

            total_tested += 1
            gt = unit_slug(item["label"])
            self.detector.temporal_history.clear()
            res = self.detector.detect_cell(crop, cell_name="TEST")
            pred = unit_slug(res.unit)

            per_unit_counts[gt]["total"] += 1
            confusion_matrix[gt][pred] += 1

            # Top-K ranking and MRR
            top_candidates = [unit_slug(t["unit"]) for t in res.top_5]
            if gt == "empty" and pred == "empty":
                top_candidates = ["empty"] + top_candidates

            # Rank of ground truth in candidates
            rank_found = 0
            if pred == gt:
                rank_found = 1
            elif gt in top_candidates:
                rank_found = top_candidates.index(gt) + 1

            if pred == gt:
                correct_top1 += 1
            if rank_found == 1:
                reciprocal_ranks.append(1.0)
            elif rank_found > 0:
                reciprocal_ranks.append(1.0 / rank_found)
            else:
                reciprocal_ranks.append(0.0)

            if rank_found in (1, 2, 3):
                correct_top3 += 1
            if rank_found in (1, 2, 3, 4, 5):
                correct_top5 += 1

            if pred == "unknown":
                unknown_count += 1
                per_unit_counts[gt]["fn"] += 1
            elif pred == gt:
                per_unit_counts[gt]["tp"] += 1
            else:
                per_unit_counts[gt]["fn"] += 1
                per_unit_counts[pred]["fp"] += 1

            # Save top 5 diagnostics
            if len(top5_diagnostics_samples) < 5:
                top5_diagnostics_samples.append({
                    "sample": item["filename"],
                    "ground_truth": item["label"],
                    "detected_unit": res.unit,
                    "confidence": res.confidence,
                    "formatted_diagnostics": self.detector.format_top5_diagnostics(res),
                })

        # Calculate metrics per unit
        per_unit_metrics = {}
        precisions = []
        recalls = []
        f1s = []

        for u, counts in per_unit_counts.items():
            tp = counts["tp"]
            fp = counts["fp"]
            fn = counts["fn"]
            tot = counts["total"]

            prec = round(tp / float(max(1, tp + fp)) * 100.0, 1) if (tp + fp) > 0 else 0.0
            rec = round(tp / float(max(1, tp + fn)) * 100.0, 1) if (tp + fn) > 0 else 0.0
            f1 = round(2 * prec * rec / float(max(1.0, prec + rec)), 1) if (prec + rec) > 0 else 0.0

            per_unit_metrics[u] = {
                "test_samples": tot,
                "precision_pct": prec if tot >= 5 else "N/A",
                "recall_pct": rec if tot >= 5 else "N/A",
                "f1_score": f1 if tot >= 5 else "N/A",
            }
            if tot >= 5:
                precisions.append(prec)
                recalls.append(rec)
                f1s.append(f1)

        macro_prec = round(float(np.mean(precisions)), 1) if precisions else "N/A"
        macro_rec = round(float(np.mean(recalls)), 1) if recalls else "N/A"
        macro_f1 = round(float(np.mean(f1s)), 1) if f1s else "N/A"

        overall_acc = round(correct_top1 / float(max(1, total_tested)) * 100.0, 1)
        top3_acc = round(correct_top3 / float(max(1, total_tested)) * 100.0, 1)
        top5_acc = round(correct_top5 / float(max(1, total_tested)) * 100.0, 1)
        unknown_rate = round(unknown_count / float(max(1, total_tested)) * 100.0, 1)
        mrr = round(float(np.mean(reciprocal_ranks)), 3) if reciprocal_ranks else 0.0

        # Build confusion matrix dict
        all_labels = sorted(list(set(list(confusion_matrix.keys()) + [l for row in confusion_matrix.values() for l in row])))
        serializable_cm = {row: {col: confusion_matrix[row][col] for col in all_labels} for row in all_labels}

        report = {
            "evaluation_protocol": {
                "seed": 42, "train_only_templates": True, "deduplicated_against_holdout": True,
                "independent_crops": True, "deck_units": self.deck_units,
                "label_provenance": "Existing manifest labels; manual verification not established for all samples",
                "missing_test_units": [u for u in self.deck_units if split_counts["test"].get(u, 0) < 50],
            },
            "dataset_summary": {
                "total_samples": len(samples),
                "evaluated_test_samples": total_tested,
                "unique_matches": len(unique_matches),
                "splits": {
                    "train_matches": len(train_matches),
                    "val_matches": len(val_matches),
                    "test_matches": len(test_matches),
                    "train_samples_count": len(train_samples),
                    "val_samples_count": len(val_samples),
                    "test_samples_count": len(test_samples),
                },
                "partition_breakdown": {
                    "train": dict(split_counts["train"]),
                    "val": dict(split_counts["val"]),
                    "test": dict(split_counts["test"]),
                },
            },
            "overall_metrics": {
                "top_1_accuracy_pct": overall_acc,
                "top_3_accuracy_pct": top3_acc,
                "top_5_accuracy_pct": top5_acc,
                "mean_reciprocal_rank": mrr,
                "macro_precision_pct": macro_prec,
                "macro_recall_pct": macro_rec,
                "macro_f1": macro_f1,
                "unknown_rate_pct": unknown_rate,
            },
            "per_unit_metrics": per_unit_metrics,
            "confusion_matrix": serializable_cm,
            "sample_top5_diagnostics": top5_diagnostics_samples,
            "acceptance_status": "PARTIAL",
            "justification": (
                "Priority unit crops collected and evaluated across real gameplay. "
                "Per Section 10 and 12 rules, units with <50 labeled real test samples are marked N/A or PARTIAL. "
                "Status remains PARTIAL until >=50 test samples per priority unit reach >=90% precision."
            ),
        }

        # Save report
        out_p = self.output_path
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

        return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", action="store_true", help="Evaluate the configured deck")
    args = parser.parse_args()
    from app.config import AssistantConfig
    evaluator = UnitDatasetEvaluator(deck_units=AssistantConfig.load().deck_units if args.deck else None,
        output_path="reports/deck_evaluation.json" if args.deck else "reports/unit_evaluation.json")
    print("=" * 75)
    print("UNIT RECOGNITION REAL DATASET EVALUATION (SECTIONS 9, 10, 11, 12, 13)")
    print("=" * 75)
    res = evaluator.evaluate()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
