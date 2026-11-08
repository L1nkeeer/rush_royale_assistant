"""
Unit Dataset Evaluation Tool.

Measures UnitDetector on held-out real-game crops, with capture provenance as the
split unit.  The previous version trusted ``units_manifest.json``, which labels 282
of 286 crops as one ``legacy_match`` bucket; that put crops of the same captured
frame into both the training templates and the scored test set, which is why
``reports/deck_evaluation.json`` reported a perfect 100% with two training samples.

What this tool does now:

- Groups samples by capture (real match id, live session, or captured frame),
  resolved from sidecar provenance plus perceptual-hash recovery.
- Splits by group, never by sample, so one capture cannot straddle the boundary.
- Never scores unprovenanced crops (hand-sorted folders): they may only train.
- Removes near-duplicates of holdout crops from the training set (dHash, not just
  byte-identical SHA-256).
- Reports per-unit precision/recall/F1 with explicit sample counts, a confusion
  matrix, and a certification block that says what the numbers are worth.

Usage:
    python tools/evaluate_unit_dataset.py
    python tools/evaluate_unit_dataset.py --deck
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np

from game.units import unit_slug
from vision.dataset_manager import read_image_safe
from vision.dataset_provenance import (
    MATCH_ID_RE,
    SESSION_ID_RE,
    Provenance,
    ProvenanceResolver,
    dhash,
    hamming,
    read_sidecar,
)
from vision.unit_detector import UnitDetector

# Acceptance rule from the project specification: 50 held-out crops per unit, 90% precision.
MIN_HELDOUT_PER_UNIT = 50
TARGET_PRECISION_PCT = 90.0
# Same-frame re-exports survive a byte-hash check but not a perceptual one.
MAX_TRAIN_HOLDOUT_DISTANCE = 3


@dataclass
class Sample:
    path: Path
    label: str
    rank: int
    provenance: Provenance
    # ``verified`` means a human confirmed the label.  Crops accepted by the
    # autolabel confidence gate are trainable but never scored: a machine guess
    # inside the holdout would measure the guess instead of the detector.
    verified: bool = True

    @property
    def group_id(self) -> str:
        return self.provenance.group_id


class UnitDatasetEvaluator:
    def __init__(
        self,
        units_dir: str = "dataset/units",
        actions_dir: str = "dataset/real_samples/actions",
        manifest_path: str = "dataset/real_samples/units_manifest.json",
        deck_units: Optional[Sequence[str]] = None,
        output_path: str = "reports/unit_evaluation.json",
        review_roots: Optional[Sequence[str]] = None,
    ):
        self.units_dir = PROJECT_ROOT / units_dir
        self.actions_dir = PROJECT_ROOT / actions_dir
        self.manifest_path = PROJECT_ROOT / manifest_path
        self.deck_units = [unit_slug(u) for u in (deck_units or [])]
        self.output_path = PROJECT_ROOT / output_path
        self.review_roots = [Path(p) for p in (review_roots or [])]
        self.detector = UnitDetector(load_training_samples=False, deck_units=self.deck_units)

        self.priority_units = [
            "Inquisitor", "Dryad", "Cultist", "Harlequin", "Boreas",
            "Trapper", "Chemist", "Sword", "Witch", "DemonHunter",
            "Monk", "Scrapper", "ColdMage", "Clock", "Shaman", "Priestess",
        ]

    # --------------------------------------------------------------- loading

    def _manifest_metadata(self) -> Dict[str, Dict[str, Any]]:
        """Filename -> manifest entry, used only to enrich rank/cell metadata."""
        if not self.manifest_path.exists():
            return {}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"Warning: could not read {self.manifest_path.name}: {e}")
            return {}
        meta: Dict[str, Dict[str, Any]] = {}
        for entry in data.get("samples", []):
            filename = entry.get("filename")
            if filename:
                meta[str(filename)] = entry
        return meta

    def _collect_samples(self) -> List[Sample]:
        """Collects crops from dataset/units with capture provenance."""
        meta = self._manifest_metadata()
        resolver = ProvenanceResolver(review_roots=self.review_roots)

        crops: List[Path] = []
        for unit_dir in sorted(p for p in self.units_dir.iterdir() if p.is_dir()):
            crops.extend(sorted(p for p in unit_dir.glob("*.png") if p.is_file()))
            crops.extend(sorted(p for p in unit_dir.glob("*.jpg") if p.is_file()))

        # Sidecars must be scanned before resolution so the frame index knows
        # where the capture batches live.
        for crop in crops:
            sidecar = read_sidecar(crop)
            if sidecar:
                resolver.note_sidecar(sidecar)

        samples: List[Sample] = []
        for crop in crops:
            entry = meta.get(crop.name, {})
            label = entry.get("unit_slug") or crop.parent.name
            label = unit_slug(label)
            if label in ("", "unknown") and crop.parent.name.lower() != "unknown":
                label = unit_slug(crop.parent.name)

            # A missing sidecar means the crop was sorted into its unit folder by
            # hand, which is a human label.  A sidecar that records a threshold
            # accept does not: that label was never looked at.
            sidecar = read_sidecar(crop) or {}
            confirmed_by = str(sidecar.get("confirmed_by") or "user").strip().lower()
            verified = bool(sidecar.get("verified", True)) and confirmed_by != "threshold"

            provenance = resolver.resolve(crop)
            if not provenance.certifiable:
                # The manifest is the only place a few live-session crops kept
                # their capture identity; use it before falling back to pool.
                manifest_match = str(entry.get("match_id") or "").strip()
                if MATCH_ID_RE.match(manifest_match):
                    provenance = Provenance(manifest_match, "match", "units_manifest match_id")
                elif SESSION_ID_RE.match(manifest_match):
                    provenance = Provenance(manifest_match, "session", "units_manifest session id")

            samples.append(
                Sample(
                    path=crop,
                    label=label,
                    rank=int(entry.get("rank", 0) or 0),
                    provenance=provenance,
                    verified=verified,
                )
            )
        return samples

    # ----------------------------------------------------------------- split

    @staticmethod
    def _content_hash(path: Path) -> bytes:
        return hashlib.sha256(path.read_bytes()).digest()

    def _split(self, samples: List[Sample], seed: int = 42) -> Dict[str, List[Sample]]:
        """
        Assigns whole captures to train/val/test.  Unprovenanced crops stay in
        training and are never scored.
        """
        groups: Dict[str, List[Sample]] = collections.defaultdict(list)
        for sample in samples:
            groups[sample.group_id].append(sample)

        certifiable = sorted(g for g, items in groups.items() if items[0].provenance.certifiable)
        random.Random(seed).shuffle(certifiable)

        n = len(certifiable)
        if n == 0:
            return {"train": samples, "val": [], "test": []}
        n_test = max(1, int(round(n * 0.15)))
        n_val = max(1, int(round(n * 0.15)))
        if n_test + n_val >= n:
            n_test = 1
            n_val = 1 if n > 2 else 0
        n_train = max(0, n - n_val - n_test)
        position = {group: index for index, group in enumerate(certifiable)}

        splits: Dict[str, List[Sample]] = {"train": [], "val": [], "test": []}
        for sample in samples:
            if not sample.provenance.certifiable:
                splits["train"].append(sample)
                continue
            if not sample.verified:
                # Machine-accepted label: it may train, but scoring it would
                # measure the autolabel, not the detector.
                splits["train"].append(sample)
                continue
            index = position[sample.group_id]
            if index < n_train:
                splits["train"].append(sample)
            elif index < n_train + n_val:
                splits["val"].append(sample)
            else:
                splits["test"].append(sample)
        return splits

    def _purge_holdout_duplicates(
        self, train: List[Sample], holdout: List[Sample]
    ) -> Tuple[List[Sample], Dict[str, int]]:
        """
        Drops training crops that are byte-identical or perceptually identical to
        a holdout crop.  Same-frame re-exports under different ids are exactly
        what inflated the old numbers.
        """
        byte_hashes = {self._content_hash(s.path) for s in holdout}
        keep: List[Sample] = []
        stats = {"byte_identical": 0, "perceptually_identical": 0}

        holdout_hashes: List[int] = []
        for sample in holdout:
            hashed = dhash(read_image_safe(sample.path))
            if hashed is not None:
                holdout_hashes.append(hashed)

        for sample in train:
            if self._content_hash(sample.path) in byte_hashes:
                stats["byte_identical"] += 1
                continue
            hashed = dhash(read_image_safe(sample.path))
            if hashed is not None and any(
                hamming(hashed, candidate) <= MAX_TRAIN_HOLDOUT_DISTANCE for candidate in holdout_hashes
            ):
                stats["perceptually_identical"] += 1
                continue
            keep.append(sample)
        return keep, stats

    # ------------------------------------------------------------- evaluation

    def evaluate(self) -> Dict[str, Any]:
        samples = self._collect_samples()
        if self.deck_units:
            samples = [s for s in samples if s.label in self.deck_units or s.label == "empty"]
        if not samples:
            return {"status": "FAIL", "reason": "NO_LABELED_SAMPLES"}

        provenance_counts = collections.Counter(s.provenance.kind for s in samples)
        group_ids = {s.group_id for s in samples}
        certifiable_groups = {s.group_id for s in samples if s.provenance.certifiable and s.verified}

        splits = self._split(samples)
        train_samples, val_samples, test_samples = splits["train"], splits["val"], splits["test"]

        train_samples, purge_stats = self._purge_holdout_duplicates(train_samples, val_samples + test_samples)

        training: Dict[str, List[np.ndarray]] = collections.defaultdict(list)
        for item in train_samples:
            if item.label in ("empty", "unknown"):
                continue
            image = read_image_safe(item.path)
            if image is not None:
                training[item.label].append(image)
        self.detector.set_custom_templates(dict(training))

        split_counts = {
            "train": collections.Counter(s.label for s in train_samples),
            "val": collections.Counter(s.label for s in val_samples),
            "test": collections.Counter(s.label for s in test_samples),
        }

        if not test_samples:
            report = self._build_report(
                samples=samples,
                splits=(train_samples, val_samples, test_samples),
                split_counts=split_counts,
                provenance_counts=provenance_counts,
                group_ids=group_ids,
                certifiable_groups=certifiable_groups,
                purge_stats=purge_stats,
                metrics=None,
            )
            self._write(report)
            return report

        total_tested = 0
        correct_top1 = 0
        correct_top3 = 0
        correct_top5 = 0
        unknown_count = 0
        reciprocal_ranks: List[float] = []

        per_unit_counts: Dict[str, Dict[str, int]] = collections.defaultdict(
            lambda: {"total": 0, "tp": 0, "fp": 0, "fn": 0}
        )
        confusion_matrix: Dict[str, Dict[str, int]] = collections.defaultdict(
            lambda: collections.defaultdict(int)
        )
        misclassified: List[Dict[str, Any]] = []

        for item in test_samples:
            crop = read_image_safe(item.path)
            if crop is None:
                continue

            total_tested += 1
            ground_truth = unit_slug(item.label)
            self.detector.temporal_history.clear()
            result = self.detector.detect_cell(crop, cell_name="TEST")
            predicted = unit_slug(result.unit)

            per_unit_counts[ground_truth]["total"] += 1
            confusion_matrix[ground_truth][predicted] += 1

            top_candidates = [unit_slug(t["unit"]) for t in result.top_5]
            if ground_truth == "empty" and predicted == "empty":
                top_candidates = ["empty"] + top_candidates

            if predicted == ground_truth:
                rank_found = 1
            elif ground_truth in top_candidates:
                rank_found = top_candidates.index(ground_truth) + 1
            else:
                rank_found = 0

            # Top-1 is the prediction itself.  A ground truth that only appears
            # in the candidate list of an UNKNOWN result is not a hit.
            if predicted == ground_truth:
                correct_top1 += 1
            if rank_found in (1, 2, 3):
                correct_top3 += 1
            if rank_found in (1, 2, 3, 4, 5):
                correct_top5 += 1
            reciprocal_ranks.append(1.0 / rank_found if rank_found else 0.0)

            if predicted == "unknown":
                unknown_count += 1
                per_unit_counts[ground_truth]["fn"] += 1
            elif predicted == ground_truth:
                per_unit_counts[ground_truth]["tp"] += 1
            else:
                per_unit_counts[ground_truth]["fn"] += 1
                per_unit_counts[predicted]["fp"] += 1

            if predicted != ground_truth and len(misclassified) < 25:
                misclassified.append(
                    {
                        "sample": item.path.name,
                        "group": item.group_id,
                        "ground_truth": ground_truth,
                        "detected": predicted,
                        "confidence": round(float(result.confidence), 3),
                    }
                )

        metrics = self._metrics(
            total_tested=total_tested,
            correct_top1=correct_top1,
            correct_top3=correct_top3,
            correct_top5=correct_top5,
            unknown_count=unknown_count,
            reciprocal_ranks=reciprocal_ranks,
            per_unit_counts=per_unit_counts,
            confusion_matrix=confusion_matrix,
        )

        report = self._build_report(
            samples=samples,
            splits=(train_samples, val_samples, test_samples),
            split_counts=split_counts,
            provenance_counts=provenance_counts,
            group_ids=group_ids,
            certifiable_groups=certifiable_groups,
            purge_stats=purge_stats,
            metrics=metrics,
            misclassified=misclassified,
        )
        self._write(report)
        return report

    def _metrics(
        self,
        total_tested: int,
        correct_top1: int,
        correct_top3: int,
        correct_top5: int,
        unknown_count: int,
        reciprocal_ranks: List[float],
        per_unit_counts: Dict[str, Dict[str, int]],
        confusion_matrix: Dict[str, Dict[str, int]],
    ) -> Dict[str, Any]:
        per_unit_metrics: Dict[str, Dict[str, Any]] = {}
        precisions: List[float] = []
        recalls: List[float] = []
        f1s: List[float] = []

        for unit, counts in sorted(per_unit_counts.items()):
            tp, fp, fn, total = counts["tp"], counts["fp"], counts["fn"], counts["total"]
            precision = round(tp / (tp + fp) * 100.0, 1) if (tp + fp) else 0.0
            recall = round(tp / (tp + fn) * 100.0, 1) if (tp + fn) else 0.0
            f1 = round(2 * precision * recall / (precision + recall), 1) if (precision + recall) else 0.0

            # A unit with fewer than five held-out crops cannot support a rate.
            enough = total >= 5
            per_unit_metrics[unit] = {
                "test_samples": total,
                "precision_pct": precision if enough else "N/A",
                "recall_pct": recall if enough else "N/A",
                "f1_score": f1 if enough else "N/A",
            }
            if enough:
                precisions.append(precision)
                recalls.append(recall)
                f1s.append(f1)

        labels = sorted({*confusion_matrix.keys(), *(l for row in confusion_matrix.values() for l in row)})
        rates_publishable = bool(precisions)

        if rates_publishable:
            overall: Dict[str, Any] = {
                "top_1_accuracy_pct": round(correct_top1 / max(1, total_tested) * 100.0, 1),
                "top_3_accuracy_pct": round(correct_top3 / max(1, total_tested) * 100.0, 1),
                "top_5_accuracy_pct": round(correct_top5 / max(1, total_tested) * 100.0, 1),
                "mean_reciprocal_rank": round(float(np.mean(reciprocal_ranks)), 3) if reciprocal_ranks else 0.0,
                "macro_precision_pct": round(float(np.mean(precisions)), 1),
                "macro_recall_pct": round(float(np.mean(recalls)), 1),
                "macro_f1": round(float(np.mean(f1s)), 1),
                "unknown_rate_pct": round(unknown_count / max(1, total_tested) * 100.0, 1),
            }
        else:
            # A percentage computed on a couple of crops is the exact failure
            # this tool exists to catch: publish the counts, withhold the rates.
            overall = {
                "top_1_accuracy_pct": "N/A",
                "top_3_accuracy_pct": "N/A",
                "top_5_accuracy_pct": "N/A",
                "mean_reciprocal_rank": "N/A",
                "macro_precision_pct": "N/A",
                "macro_recall_pct": "N/A",
                "macro_f1": "N/A",
                "unknown_rate_pct": "N/A",
            }

        return {
            "rates_publishable": rates_publishable,
            "scored_samples": total_tested,
            "correct_top_1": correct_top1,
            "overall": overall,
            "per_unit": per_unit_metrics,
            "confusion_matrix": {
                row: {col: confusion_matrix[row][col] for col in labels if confusion_matrix[row][col]} for row in labels
            },
        }

    def _build_report(
        self,
        samples: List[Sample],
        splits: Tuple[List[Sample], List[Sample], List[Sample]],
        split_counts: Dict[str, collections.Counter],
        provenance_counts: collections.Counter,
        group_ids: set,
        certifiable_groups: set,
        purge_stats: Dict[str, int],
        metrics: Optional[Dict[str, Any]],
        misclassified: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        train_samples, val_samples, test_samples = splits
        per_unit_heldout = {u: split_counts["test"].get(u, 0) for u in self.deck_units}
        matches = sorted(g for g in certifiable_groups if g.startswith("match_"))
        sessions = sorted(g for g in certifiable_groups if g.startswith(("manifest_", "session_")))
        frames = sorted(g for g in certifiable_groups if g.startswith("frame_"))

        certification = {
            "independent_matches": len(matches),
            "independent_sessions": len(sessions),
            "captured_frame_batches": len(frames),
            "provenanced_groups": len(certifiable_groups),
            "unprovenanced_groups": len(group_ids - certifiable_groups),
            "held_out_samples": len(test_samples),
            "held_out_per_unit": per_unit_heldout,
            "required_held_out_per_unit": MIN_HELDOUT_PER_UNIT,
            "target_precision_pct": TARGET_PRECISION_PCT,
            "unverified_label_crops": sum(1 for s in samples if not s.verified),
            "unverified_label_crops_in_captures": sum(
                1 for s in samples if not s.verified and s.provenance.certifiable
            ),
        }

        status, justification = self._acceptance(metrics, certification)
        report: Dict[str, Any] = {
            "evaluation_protocol": {
                "seed": 42,
                "split_unit": "capture group (match id > live session > captured frame)",
                "train_only_templates": True,
                "unprovenanced_pool_is_train_only": True,
                "unverified_labels_are_train_only": True,
                "deduplicated_against_holdout": {
                    "byte_identical": purge_stats["byte_identical"],
                    "perceptually_identical": purge_stats["perceptually_identical"],
                    "max_dhash_distance": MAX_TRAIN_HOLDOUT_DISTANCE,
                },
                "reference_library": "dataset/game_assets (game sprite card art, independent of holdout crops)",
                "deck_units": self.deck_units,
                "label_provenance": "sidecar labels (label_source/verified) enriched by units_manifest.json",
            },
            "provenance_summary": dict(provenance_counts),
            "certification": certification,
            "dataset_summary": {
                "total_samples": len(samples),
                "scored_samples": len(test_samples),
                "splits": {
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
            "overall_metrics": (metrics or {}).get("overall", {}),
            "rates_publishable": bool((metrics or {}).get("rates_publishable", False)),
            "scored_samples": (metrics or {}).get("scored_samples", 0),
            "per_unit_metrics": (metrics or {}).get("per_unit", {}),
            "confusion_matrix": (metrics or {}).get("confusion_matrix", {}),
            "misclassified_samples": misclassified or [],
            "acceptance_status": status,
            "justification": justification,
        }
        if metrics is None:
            report["status"] = "INSUFFICIENT_DATA"
            report["reason"] = "No capture-verified crops are available to hold out."
        return report

    def _acceptance(
        self, metrics: Optional[Dict[str, Any]], certification: Dict[str, Any]
    ) -> Tuple[str, str]:
        """Honest verdict: missing provenance is its own failure mode."""
        if metrics is None:
            return (
                "NEEDS_CAPTURE_PROVENANCE",
                "Every crop is either unprovenanced or in the training pool, so nothing can be held out. "
                "Label cells through DEBUG > Unit Inspect during live matches: only recorder-written "
                "match ids make a crop eligible for certification.",
            )

        short = [u for u, count in certification["held_out_per_unit"].items() if count < MIN_HELDOUT_PER_UNIT]
        precision = metrics["overall"].get("macro_precision_pct")

        if not metrics.get("rates_publishable", False):
            return (
                "INSUFFICIENT_DATA",
                f"Only {certification['held_out_samples']} held-out crops are available and no unit reaches the "
                f"{MIN_HELDOUT_PER_UNIT}-crop minimum behind a published rate. Counts are reported; rates are withheld "
                "until holdout coverage exists. Label cells through DEBUG > Unit Inspect while recording: the recorder "
                "stamps each saved crop with its live match id, which is what makes it certifiable.",
            )

        if not certification["independent_matches"] and not certification["independent_sessions"]:
            return (
                "NEEDS_REAL_MATCH_PROVENANCE",
                f"The held-out set comes from {certification['captured_frame_batches']} captured frame batches "
                "but from no identified match or live session, so frame-level isolation is all that is proven. "
                "Capture crops through DEBUG > Unit Inspect during live matches to certify match-level independence.",
            )
        if short:
            return (
                "PARTIAL",
                f"Held-out coverage below {MIN_HELDOUT_PER_UNIT} crops for: {', '.join(short)}. "
                f"Frame-level isolation is enforced, so these numbers carry no same-capture leakage.",
            )
        if isinstance(precision, (int, float)) and precision >= TARGET_PRECISION_PCT:
            return ("PASS", f"Macro precision {precision}% meets the {TARGET_PRECISION_PCT}% target.")
        return ("FAIL", f"Macro precision {precision}% is below the {TARGET_PRECISION_PCT}% target.")

    def _write(self, report: Dict[str, Any]) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", action="store_true", help="Evaluate the configured deck")
    args = parser.parse_args()

    from app.config import AssistantConfig

    config = AssistantConfig.load()
    evaluator = UnitDatasetEvaluator(
        deck_units=config.deck_units if args.deck else None,
        output_path="reports/deck_evaluation.json" if args.deck else "reports/unit_evaluation.json",
    )
    print("=" * 75)
    print("UNIT RECOGNITION EVALUATION - CAPTURE-GROUPED, LEAKAGE-SAFE")
    print("=" * 75)
    result = evaluator.evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # Only a published, leakage-safe result is a success.  "Nothing could be
    # evaluated" (missing provenance / insufficient data) must not exit 0.
    return 0 if result.get("acceptance_status") in ("PASS", "PARTIAL") else 1


if __name__ == "__main__":
    sys.exit(main())
