"""
Unit Detector for Rush Royale board cells.

Image pawn recognition is removed: pawn identity comes from memory,
not from the picture.  This detector only answers one question —
is the cell empty or occupied — and reports occupied cells as UNKNOWN
until the memory board replaces them.
"""

from __future__ import annotations

import collections
import logging
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("UnitDetector")

DEFAULT_LIBRARY_VERSION = "v1.1.0-real"


@dataclass
class UnitDetectionResult:
    """Complete diagnostic and classification record for a board cell."""
    cell: str = ""
    unit: str = "UNKNOWN"
    rank: int = 0
    upgrade: int = 1
    confidence: float = 0.0
    top_5: List[Dict[str, Any]] = field(default_factory=list)
    reference_asset: Optional[str] = None
    match_method: str = "none"
    match_source: str = "none"
    library_version: str = DEFAULT_LIBRARY_VERSION
    status: str = "UNKNOWN"
    conflict_logged: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cell": self.cell,
            "unit": self.unit,
            "rank": self.rank,
            "upgrade": self.upgrade,
            "confidence": round(self.confidence, 3),
            "top_5": self.top_5,
            "reference_asset": self.reference_asset,
            "match_method": self.match_method,
            "match_source": self.match_source,
            "library_version": self.library_version,
            "status": self.status,
            "conflict_logged": self.conflict_logged,
        }


class UnitDetector:
    def __init__(
        self,
        confidence_threshold: float = 0.70,
        assets_dir: str = "dataset/game_assets",
        real_samples_dir: str = "dataset/real_samples",
        load_training_samples: bool = True,
        deck_units: Optional[List[str]] = None,
        classifier_model: str = "unitcnn",
        preload: bool = False,
    ):
        self.confidence_threshold = confidence_threshold
        self.assets_dir = assets_dir
        self.real_samples_dir = real_samples_dir
        self.deck_units = [str(name) for name in (deck_units or [])]
        self.library_version = DEFAULT_LIBRARY_VERSION

        # Always empty: image recognition is removed, nothing is ever loaded.
        # The attributes stay so older callers and diagnostics do not break.
        self.verified_units: Dict[str, Dict[str, Any]] = {}
        self.reference_cache: Dict[str, Dict[str, np.ndarray]] = {}
        self.reference_vectors: Dict[str, Dict[str, np.ndarray]] = {}
        self.real_samples_cache: Dict[str, List[np.ndarray]] = {}
        self.real_sample_vectors: Dict[str, np.ndarray] = {}
        self.custom_templates: Dict[str, List[np.ndarray]] = {}
        self._library_loaded = False
        self._evaluation_run = 0

        # Temporal confirmation (3 frames buffer per cell)
        self.temporal_history: Dict[str, Deque[Tuple[str, float]]] = collections.defaultdict(
            lambda: collections.deque(maxlen=3)
        )

    def ensure_loaded(self) -> None:
        """No-op: image pawn recognition is removed, nothing is loaded."""
        return

    @property
    def is_loaded(self) -> bool:
        """Always False: no recognition library exists anymore."""
        return False

    def set_custom_templates(self, templates: Dict[str, List[np.ndarray]]) -> None:
        """No-op: image pawn recognition is removed; templates are not used."""
        self.custom_templates = {}
        return

    def reload_reference_library(self) -> None:
        """No-op: image pawn recognition is removed, no library to reload."""
        self.reference_cache.clear()
        self.reference_vectors.clear()
        self.verified_units.clear()
        return

    def is_cell_empty(self, cell_bgr: np.ndarray) -> Tuple[bool, float]:
        """
        Detects whether cell is an empty stone tile or occupied by a unit.
        Empty stone tiles in Rush Royale have lower central color variance, low saturation,
        and lack vibrant unit emblems.
        """
        if cell_bgr is None or cell_bgr.size == 0:
            # Unreadable crop: do not assert "empty" (that reported a
            # confidently free cell and raised overall confidence).
            return False, 0.0

        h, w = cell_bgr.shape[:2]
        center = cell_bgr[int(h * 0.20):int(h * 0.80), int(w * 0.20):int(w * 0.80)]
        if center.size == 0:
            return False, 0.0

        hsv = cv2.cvtColor(center, cv2.COLOR_BGR2HSV)
        val = hsv[:, :, 2]
        sat = hsv[:, :, 1]
        mean_val = float(np.mean(val))
        mean_sat = float(np.mean(sat))
        std_gray = float(np.std(cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)))
        # The empty player tile is often bright purple/blue, so its mean V/S
        # is not a reliable discriminator.  Its interior is nevertheless
        # nearly flat and has very few edges.  Keep this check before the
        # palette test to prevent empty tiles being counted as cards.
        gray_center = cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)
        edge_density = float(np.count_nonzero(cv2.Canny(gray_center, 60, 160))) / float(max(1, gray_center.size))
        if std_gray < 14.0 and edge_density < 0.025:
            return True, 0.90

        # A dark unit may have the same brightness as an empty tile.  Treat a
        # cell as empty here only when it is also desaturated and visually
        # flat; saturation/edges above already contain evidence of a pawn.
        if mean_sat < 35 and std_gray < 24:
            conf = min(0.99, 0.75 + max(0.0, 75.0 - mean_val) / 75.0 * 0.24)
            return True, conf

        # Check for empty Mana Booster / Mana Field modifier tile:
        # An empty mana tile has a bright cyan border and a central cyan potion flask icon.
        # It has high cyan saturation, but completely lacks unit features (e.g. Cold Mage's
        # golden hat brim, dark coat/shadows, or complex character facial edges).
        H = hsv[:, :, 0]
        cyan_mask = (H >= 80) & (H <= 118) & (sat >= 60) & (val >= 70)
        cyan_pct = float(np.mean(cyan_mask) * 100.0)
        yellow_mask = (H >= 18) & (H <= 38) & (sat >= 80) & (val >= 100)
        yellow_pct = float(np.mean(yellow_mask) * 100.0)
        dark_pct = float(np.mean(val < 70) * 100.0)
        if cyan_pct >= 35.0 and yellow_pct < 2.0 and dark_pct < 2.5:
            return True, 0.96

        # Otherwise, cell contains a unit
        conf = min(0.99, 0.70 + min(1.0, mean_sat / 100.0) * 0.29)
        return False, conf

    def detect_cell(
        self,
        cell_bgr: np.ndarray,
        cell_name: str = "A1",
        rank: int = 0,
        upgrade: int = 1,
    ) -> UnitDetectionResult:
        """
        Occupancy only: EMPTY for an empty tile, UNKNOWN for an occupied one.
        Pawn identity comes from memory, never from the picture.
        """
        # Step 0: A missing/zero-size crop is unreadable, not an empty tile.
        # Claiming EMPTY at confidence 1.0 made a mis-calibrated ROI look like
        # free board space and inflated overall_confidence.
        if cell_bgr is None or cell_bgr.size == 0:
            return UnitDetectionResult(
                cell=cell_name,
                unit="UNKNOWN",
                rank=rank,
                upgrade=upgrade,
                confidence=0.0,
                top_5=[],
                reference_asset=None,
                match_method="no_crop",
                match_source="NO_DATA",
                library_version=self.library_version,
                status="NO_CROP",
            )

        # Step 0: Check for unstructured noise / asset conflict
        if cell_bgr is not None and cell_bgr.size > 0:
            gray_check = cv2.cvtColor(cell_bgr, cv2.COLOR_BGR2GRAY) if len(cell_bgr.shape) == 3 else cell_bgr
            lap_var = float(cv2.Laplacian(gray_check, cv2.CV_64F).var())
            if lap_var > 25000.0:
                logger.warning(f"ASSET_CONFLICT: Cell '{cell_name}' contains unstructured noise / conflict (var={lap_var:.0f})")
                return UnitDetectionResult(
                    cell=cell_name,
                    unit="UNKNOWN",
                    rank=rank,
                    upgrade=upgrade,
                    confidence=0.40,
                    top_5=[],
                    reference_asset=None,
                    match_method="conflict_detector",
                    match_source="ASSET_CONFLICT",
                    library_version=self.library_version,
                    status="UNKNOWN",
                )

        # Step 1: Detect occupancy
        empty, empty_conf = self.is_cell_empty(cell_bgr)
        if empty:
            self.temporal_history[cell_name].append(("EMPTY", empty_conf))
            return UnitDetectionResult(
                cell=cell_name,
                unit="EMPTY",
                rank=0,
                upgrade=upgrade,
                confidence=round(empty_conf, 2),
                top_5=[],
                reference_asset=None,
                match_method="empty_tile",
                match_source="tile_classifier",
                library_version=self.library_version,
                status="EMPTY",
            )

        # Occupied tile: identity is not guessed from the image anymore —
        # it comes from memory.  Recognition as a separate mode is removed.
        self.temporal_history[cell_name].append(("UNKNOWN", 0.0))
        return UnitDetectionResult(
            cell=cell_name,
            unit="UNKNOWN",
            rank=rank,
            upgrade=upgrade,
            confidence=0.0,
            top_5=[],
            reference_asset=None,
            match_method="recognition_removed",
            match_source="DISABLED",
            library_version=self.library_version,
            status="UNKNOWN",
        )

    def format_top5_diagnostics(self, result: UnitDetectionResult) -> str:
        """Formats multi-cue top-5 candidate breakdown for live debugging."""
        lines = [f"Cell {result.cell} (Detected: {result.unit} {result.confidence:.2f}):"]
        for idx, item in enumerate(result.top_5, 1):
            lines.append(
                f"  {idx}. {item['unit']}: {item['confidence']:.2f} "
                f"[gray: {item.get('grayscale', 0.0):.2f}, "
                f"edge: {item.get('edge', 0.0):.2f}, "
                f"hsv: {item.get('hsv', 0.0):.2f}, "
                f"comb: {item.get('combined', item['confidence']):.2f}]"
            )
        return "\n".join(lines)

    def evaluate_metrics(
        self,
        samples: List[Tuple[np.ndarray, str]],  # (cell_crop, ground_truth_unit)
    ) -> Dict[str, float]:
        """
        Calculates official Quality Gate Metrics:
        Top-1 Precision, Recall, Unknown Rate, False Positive Rate, Top-5 Accuracy.
        """
        if not samples:
            return {
                "top_1_precision": 0.0,
                "recall": 0.0,
                "unknown_rate": 0.0,
                "false_positive_rate": 0.0,
                "misclassification_rate": 0.0,
                "top_1_accuracy": 0.0,
                "top_5_accuracy": 0.0,
                "total_samples": 0,
            }

        tp = 0
        fp = 0
        unknowns = 0
        top_5_hits = 0
        total = len(samples)

        self._evaluation_run += 1
        for index, (crop, gt) in enumerate(samples):
            # Offline samples must not share A1's live temporal history.
            res = self.detect_cell(crop, cell_name=f"evaluation_{self._evaluation_run}_{index}")
            pred = res.unit

            if pred == "UNKNOWN":
                unknowns += 1
            elif pred.lower() == gt.lower():
                tp += 1
            else:
                fp += 1

            # Check top-5
            t5_names = [item["unit"].lower() for item in res.top_5]
            if gt.lower() in t5_names:
                top_5_hits += 1

        precision = (tp / float(tp + fp)) if (tp + fp) > 0 else 0.0
        recall = tp / float(total) if total > 0 else 0.0
        unknown_rate = unknowns / float(total) if total > 0 else 0.0
        fpr = fp / float(total) if total > 0 else 0.0
        top_1_acc = tp / float(total) if total > 0 else 0.0
        top_5_acc = top_5_hits / float(total) if total > 0 else 0.0

        return {
            "top_1_precision": round(precision, 3),
            "recall": round(recall, 3),
            "unknown_rate": round(unknown_rate, 3),
            "false_positive_rate": round(fpr, 3),
            "misclassification_rate": round(fpr, 3),
            "top_1_accuracy": round(top_1_acc, 3),
            "top_5_accuracy": round(top_5_acc, 3),
            "total_samples": total,
        }

    def detect_unit_type(self, cell_bgr: np.ndarray) -> Tuple[str, float]:
        res = self.detect_cell(cell_bgr)
        return res.unit, res.confidence
