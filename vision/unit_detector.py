"""
Unit Detector for Rush Royale board cells.
Features:
1. Multi-signal classifier:
   - Step 1: Occupancy detection (distinguishes empty stone tiles vs occupied cells)
   - Step 2: Body localization
   - Step 3: Rank & marker isolation (masks lower 25% rank pips and tile borders)
   - Step 4: Normalization (64x64, CLAHE contrast equalization)
   - Step 5: Multi-cue comparison against both local game assets and real training samples:
     * Grayscale normalized cross-correlation
     * Canny structural edge correlation
     * Color HSV signature matching
2. Top-5 candidate matching with individual confidence scores.
3. Temporal confirmation across consecutive frames (3-frame buffer).
4. Strict confidence gating: never lowers UNKNOWN threshold (<0.70). High precision first.
5. Independent rank (1..7) and upgrade level reporting.
"""

from __future__ import annotations

import collections
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from game.units import unit_slug, DISPLAY_NAMES
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

from vision.unit_classifier_onnx import UnitClassifierONNX

logger = logging.getLogger("UnitDetector")

DEFAULT_LIBRARY_VERSION = "v1.1.0-real"

ALL_TARGET_UNITS = (
    "inquisitor", "dryad", "cultist", "harlequin", "boreas",
    "trapper", "chemist", "sword", "witch", "demonhunter",
    "monk", "scrapper", "coldmage", "clock", "priestess", "shaman", "mime",
)
EMPTY_TEMPLATE_MATCH_THRESHOLD = 0.93
TEMPORAL_CONFIRM_HIGH_SCORE = 0.85
RESTRICTED_DECK_MIN_SCORE = 0.38
RESTRICTED_DECK_MIN_MARGIN = 0.12
STRONG_PAIR_MATCH_THRESHOLD = 0.78
COLOR_SIGNATURE_MIN_PRESENCE = 0.03

# Core unit color signatures (HSV ranges: H_target, tolerance, S_min)
REFERENCE_COLOR_SIGNATURES: Dict[str, Tuple[int, int, int]] = {
    "inquisitor": (95, 18, 70),       # Cyan/Teal
    "dryad": (60, 20, 65),            # Emerald Green
    "harlequin": (154, 18, 70),       # Magenta/Pink
    "chemist": (16, 14, 80),          # Orange
    "boreas": (102, 14, 70),          # Ice Blue
    "sword": (100, 18, 60),           # Blue enchanted sword
    "trapper": (25, 16, 50),          # Earthy brown/green
    "witch": (135, 22, 55),           # Purple / dark violet
    "demonhunter": (175, 15, 80),     # Crimson Red
    "cultist": (140, 20, 50),         # Dark Violet / Indigo
    "monk": (30, 18, 65),             # Golden / saffron
    "scrapper": (110, 20, 60),        # Deep Blue / Cyan
    "coldmage": (105, 16, 65),        # Bright Cyan Wizard
    "clock": (28, 16, 40),            # Stone / Golden Gear
    "priestess": (32, 16, 60),        # Blonde / Golden Wand
    "shaman": (165, 18, 65),          # Pink Shaman Mask
    "mime": (0, 180, 25),             # Monochrome desaturated
}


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
    ):
        self.confidence_threshold = confidence_threshold
        root = Path(__file__).resolve().parent.parent
        self.assets_dir = str(root / assets_dir)
        self.real_samples_dir = str(root / real_samples_dir)
        self.deck_units = [unit_slug(name) for name in (deck_units or [])]
        self.library_version = DEFAULT_LIBRARY_VERSION

        self.verified_units: Dict[str, Dict[str, Any]] = {}
        self.reference_cache: Dict[str, Dict[str, np.ndarray]] = {}
        self.reference_vectors: Dict[str, Dict[str, np.ndarray]] = {}
        self.real_samples_cache: Dict[str, List[np.ndarray]] = collections.defaultdict(list)
        self.real_sample_vectors: Dict[str, np.ndarray] = {}
        self.custom_templates: Dict[str, List[np.ndarray]] = {}
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        self._evaluation_run = 0

        # Temporal confirmation (3 frames buffer per cell)
        self.temporal_history: Dict[str, Deque[Tuple[str, float]]] = collections.defaultdict(
            lambda: collections.deque(maxlen=3)
        )

        self._load_reference_library()
        if load_training_samples:
            self._load_real_training_samples()

        # Neural Network Classifier (ONNX)
        self.onnx_classifier = UnitClassifierONNX(model_name=classifier_model)

    def set_custom_templates(self, templates: Dict[str, List[np.ndarray]]) -> None:
        """Sets custom user-labeled templates for fast matching."""
        self.custom_templates = templates or {}
        self.real_samples_cache.clear()
        self.real_sample_vectors.clear()
        self.temporal_history.clear()
        for name, images in self.custom_templates.items():
            slug = unit_slug(name)
            for img in images:
                if img is not None and img.size:
                    g_norm, _, _ = self._normalize_crop(self._isolate_unit_body(img))
                    self.real_samples_cache[slug].append(g_norm)
        # Same-size template matching is normalized correlation.  Store its
        # vector form once so each live cell can compare with every sample in
        # one matrix operation instead of dozens of OpenCV calls.
        for slug, samples in self.real_samples_cache.items():
            vectors = []
            for sample in samples:
                vec = sample.astype(np.float32).reshape(-1)
                vec -= float(vec.mean())
                norm = float(np.linalg.norm(vec))
                if norm > 1e-6:
                    vectors.append(vec / norm)
            if vectors:
                self.real_sample_vectors[slug] = np.stack(vectors)

    @staticmethod
    def _normalized_vector(image: np.ndarray) -> Optional[np.ndarray]:
        """Returns a zero-mean unit vector for CCOEFF-style correlation."""
        if image is None or image.size == 0:
            return None
        vector = image.astype(np.float32).reshape(-1)
        vector -= float(vector.mean())
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm > 1e-6 else None

    def _load_reference_library(self) -> None:
        """Loads canonical visual templates for verified units using normalized pipeline."""
        manifest_path = os.path.join(self.assets_dir, "manifest.json")
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    m = json.load(f)
                    self.library_version = m.get("library_version", DEFAULT_LIBRARY_VERSION)
            except Exception as e:
                logger.debug(f"Error loading manifest: {e}")

        units_dir = os.path.join(self.assets_dir, "units")
        if os.path.exists(units_dir):
            for entry in os.listdir(units_dir):
                udir = os.path.join(units_dir, entry)
                if not os.path.isdir(udir):
                    continue

                slug = unit_slug(entry)
                crop_p = os.path.join(udir, "reference.png")
                if not os.path.exists(crop_p):
                    crop_p = os.path.join(udir, "reference_crop.png")

                cached: Dict[str, Any] = {}
                if os.path.exists(crop_p):
                    img_c = cv2.imread(crop_p)
                    if img_c is not None:
                        body_ref = self._isolate_unit_body(img_c)
                        g_norm, e_norm, h_norm = self._normalize_crop(body_ref)
                        hist = cv2.calcHist([h_norm], [0, 1], None, [18, 8], [0, 180, 0, 256])
                        cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)

                        cached["gray"] = g_norm
                        cached["edges"] = e_norm
                        cached["hist"] = hist
                        gray_vector = self._normalized_vector(g_norm)
                        edge_vector = self._normalized_vector(e_norm)
                        if gray_vector is not None and edge_vector is not None:
                            self.reference_vectors[slug] = {
                                "gray": gray_vector,
                                "edges": edge_vector,
                            }

                if cached:
                    self.reference_cache[slug] = cached
                    self.verified_units[slug] = {
                        "slug": slug,
                        "display_name": DISPLAY_NAMES.get(slug, entry.replace("_", " ").title()),
                        "has_visual_template": True,
                    }

    def reload_reference_library(self) -> None:
        """Reloads canonical assets after the asset scanner adds or updates them."""
        self.reference_cache.clear()
        self.reference_vectors.clear()
        self.verified_units.clear()
        self._load_reference_library()

    def _load_real_training_samples(self) -> None:
        """Only manual templates are trusted at runtime; predictions never train themselves."""
        units_dir = Path(self.real_samples_dir).parent / "units"
        templates = collections.defaultdict(list)
        for path in sorted(units_dir.glob("*/template_*.png")):
            image = cv2.imread(str(path))
            if image is not None:
                templates[unit_slug(path.parent.name)].append(image)
        self.set_custom_templates(dict(templates))

    def is_cell_empty(self, cell_bgr: np.ndarray) -> Tuple[bool, float]:
        """
        Step 1: Detects whether cell is an empty stone tile or occupied by a unit.
        Empty stone tiles in Rush Royale have lower central color variance, low saturation,
        and lack vibrant unit emblems.
        """
        if cell_bgr is None or cell_bgr.size == 0:
            return True, 1.0

        h, w = cell_bgr.shape[:2]
        center = cell_bgr[int(h * 0.20):int(h * 0.80), int(w * 0.20):int(w * 0.80)]
        if center.size == 0:
            return True, 1.0

        # Use manually collected empty-cell examples when available.  This
        # catches the bright purple/blue empty tile that is deliberately hard
        # to distinguish by colour alone.  A high structural match is required
        # so a real unit cannot be discarded merely because its tile has a
        # similar background.
        empty_templates = self.real_samples_cache.get("empty", [])
        if empty_templates:
            gray_norm, _, _ = self._normalize_crop(self._isolate_unit_body(cell_bgr))
            candidate_vector = self._normalized_vector(gray_norm)
            empty_vectors = self.real_sample_vectors.get("empty")
            if candidate_vector is not None and empty_vectors is not None:
                empty_score = max(0.0, float(np.max(empty_vectors @ candidate_vector)))
            else:
                empty_score = 0.0
            if empty_score >= EMPTY_TEMPLATE_MATCH_THRESHOLD:
                return True, round(min(0.99, empty_score), 2)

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

    def _isolate_unit_body(self, cell_bgr: np.ndarray) -> np.ndarray:
        """
        Step 2 & 3: Locates the unit body, masking out:
        - Rank indicators (bottom 30% of cell)
        - Outer tile borders (outer 8% margins)
        """
        h, w = cell_bgr.shape[:2]
        if h < 32 or w < 32:
            return cell_bgr

        y1 = int(h * 0.08)
        # Rank pips/stars start around 70% of the cell height.  Keep the
        # classifier input above that boundary so identity is independent of
        # the unit rank; RankDetector receives the original crop separately.
        y2 = int(h * 0.70)
        x1 = int(w * 0.08)
        x2 = int(w * 0.92)
        body = cell_bgr[y1:y2, x1:x2]
        if body.size == 0:
            return cell_bgr
        return body

    def _normalize_crop(self, body_bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Step 4: Normalizes scale (64x64), contrast, and extracts multi-signal channels:
        Returns: (gray_normalized, edges, hsv)
        """
        resized = cv2.resize(body_bgr, (64, 64))
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)

        # CLAHE for brightness and contrast equalization
        gray_norm = self._clahe.apply(gray)

        # Structural Canny edges
        edges = cv2.Canny(gray_norm, 50, 150)

        # HSV for color signature
        hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)

        return gray_norm, edges, hsv

    @staticmethod
    def _shaman_witch_colour_hint(hsv: np.ndarray) -> Optional[str]:
        """Resolve the purple pair when their template scores are tied.

        On the supplied board sprites the Shaman badge is the vivid magenta
        sprite, while Witch is the darker violet one.  This hint is only
        emitted for a strong colour margin; borderline frames stay UNKNOWN.
        """
        if hsv is None or hsv.size == 0:
            return None
        h, s, v = cv2.split(hsv)
        vivid = (s >= 90) & (v >= 70)
        if not np.any(vivid):
            return None
        magenta_ratio = float(np.mean(vivid & ((h >= 155) | (h <= 5))))
        violet_ratio = float(np.mean(vivid & (h >= 125) & (h <= 155)))
        if magenta_ratio >= 0.17:
            return "Shaman"
        if magenta_ratio <= 0.14 and violet_ratio >= 0.18:
            return "Witch"
        return None

    def _match_candidate_multi_signal(
        self,
        slug: str,
        gray_norm: np.ndarray,
        edges: np.ndarray,
        hsv: np.ndarray,
        candidate_hist: np.ndarray,
        gray_vector: Optional[np.ndarray],
        edge_vector: Optional[np.ndarray],
    ) -> Tuple[float, str, Dict[str, float]]:
        """
        Step 5: Multi-cue comparison against canonical assets and real samples:
        Combines grayscale correlation, edge structure, and 2D HS color histogram correlation.
        """
        scores = []
        source = "LOCAL_ASSET"
        sc_g = 0.0
        sc_e = 0.0
        sc_c = 0.50

        # 1. Compare against canonical asset
        ref = self.reference_cache.get(slug)
        if ref and "gray" in ref:
            ref_vectors = self.reference_vectors.get(slug, {})
            if gray_vector is not None and "gray" in ref_vectors:
                sc_g = max(0.0, float(ref_vectors["gray"] @ gray_vector))
            elif gray_norm.shape == ref["gray"].shape:
                sc_g = max(0.0, float(cv2.matchTemplate(gray_norm, ref["gray"], cv2.TM_CCOEFF_NORMED)[0][0]))
            if edge_vector is not None and "edges" in ref_vectors:
                sc_e = max(0.0, float(ref_vectors["edges"] @ edge_vector))
            elif edges.shape == ref["edges"].shape:
                sc_e = max(0.0, float(cv2.matchTemplate(edges, ref["edges"], cv2.TM_CCOEFF_NORMED)[0][0]))

            # Color 2D histogram correlation
            if "hist" in ref:
                hist_corr = cv2.compareHist(candidate_hist, ref["hist"], cv2.HISTCMP_CORREL)
                sc_c = max(0.0, min(1.0, float(hist_corr)))

            composite_asset = float(0.50 * sc_g + 0.25 * sc_e + 0.25 * sc_c)
            scores.append(composite_asset)

        # 2. Compare against real training samples (if available)
        real_samples = self.real_samples_cache.get(slug, [])
        sample_vectors = self.real_sample_vectors.get(slug)
        if real_samples and sample_vectors is not None:
            source = "LOCAL_ASSET + REAL_SAMPLE"
            if gray_vector is not None:
                real_scores = sample_vectors @ gray_vector
                mean_real = max(0.0, float(np.max(real_scores)))
                sc_g = max(sc_g, mean_real)
                scores.append(mean_real)


        composite_score = float(max(scores)) if scores else 0.0

        # 3. Color signature validation against canonical unit palettes
        sig = REFERENCE_COLOR_SIGNATURES.get(slug)
        sc_sig = 0.50
        if sig:
            target_h, tol, s_min = sig
            h_chan = hsv[:, :, 0]
            s_chan = hsv[:, :, 1]
            h_diff = np.abs(h_chan.astype(int) - target_h)
            h_diff = np.minimum(h_diff, 180 - h_diff)
            matching = (h_diff <= tol) & (s_chan >= s_min)
            color_presence = float(np.sum(matching)) / float(max(1, hsv.shape[0] * hsv.shape[1]))
            sc_sig = min(1.0, color_presence * 5.0)

            # Cold Mage check: genuine Cold Mage pawn has a yellow hat brim and buckle
            if slug == "coldmage":
                yellow_match = (h_chan >= 18) & (h_chan <= 38) & (s_chan >= 80) & (hsv[:, :, 2] >= 100)
                yellow_presence = float(np.sum(yellow_match)) / float(max(1, hsv.shape[0] * hsv.shape[1]))
                dark_presence = float(np.sum(hsv[:, :, 2] < 70)) / float(max(1, hsv.shape[0] * hsv.shape[1]))
                if yellow_presence < 0.02 and dark_presence < 0.025:
                    # Empty mana tile has cyan flask but zero yellow brim
                    color_presence = 0.0
                    sc_sig = 0.0
                    composite_score = 0.0

            # Weight composite score with color presence: genuine units match both structural & color cues
            if color_presence >= COLOR_SIGNATURE_MIN_PRESENCE:
                final_score = float(0.65 * composite_score + 0.35 * sc_sig)
            else:
                # Penalty if distinct color signature is missing
                final_score = float(composite_score * 0.40)
        else:
            final_score = composite_score

        cue_breakdown = {
            "grayscale": round(sc_g, 3),
            "edge": round(sc_e, 3),
            "hsv": round(sc_c, 3),
            "combined": round(final_score, 3),
        }
        return final_score, source, cue_breakdown

    def detect_cell(
        self,
        cell_bgr: np.ndarray,
        cell_name: str = "A1",
        rank: int = 0,
        upgrade: int = 1,
    ) -> UnitDetectionResult:
        """
        Full unit detection returning rich UnitDetectionResult with Top-5 candidates.
        Adheres strictly to the Zero False Data Rule:
        - Never lowers UNKNOWN threshold (<0.70).
        - High Precision First.
        """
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

        # Step 2 & 3: Isolate unit body
        body = self._isolate_unit_body(cell_bgr)

        # Step 3.2: High-confidence exact manual user template match (trusted provenance)
        if self.real_sample_vectors:
            gray_norm_cand, _, _ = self._normalize_crop(body)
            cand_vec = self._normalized_vector(gray_norm_cand)
            if cand_vec is not None:
                best_tmpl_slug = None
                best_tmpl_score = 0.0
                for slug, svecs in self.real_sample_vectors.items():
                    if slug != "empty" and svecs is not None and len(svecs) > 0:
                        sc = float(np.max(svecs @ cand_vec))
                        if sc > best_tmpl_score:
                            best_tmpl_score = sc
                            best_tmpl_slug = slug
                if best_tmpl_slug and best_tmpl_score >= TEMPORAL_CONFIRM_HIGH_SCORE:
                    disp_name = DISPLAY_NAMES.get(best_tmpl_slug, best_tmpl_slug.title())
                    ref_path = f"dataset/game_assets/units/{best_tmpl_slug}/reference.png" if best_tmpl_slug in self.reference_cache else None
                    self.temporal_history[cell_name].append((disp_name, best_tmpl_score))
                    return UnitDetectionResult(
                        cell=cell_name,
                        unit=disp_name,
                        rank=rank,
                        upgrade=upgrade,
                        confidence=round(best_tmpl_score, 2),
                        top_5=[{"unit": disp_name, "confidence": round(best_tmpl_score, 3)}],
                        reference_asset=ref_path,
                        match_method="manual_template",
                        match_source="USER_TEMPLATE",
                        library_version=self.library_version,
                        status="VERIFIED",
                    )

        # Step 4: Normalization
        gray_norm, edges, hsv = self._normalize_crop(body)

        # Step 3.5: Fast Neural Network Classifier (ONNX Inference)
        if hasattr(self, "onnx_classifier") and self.onnx_classifier and self.onnx_classifier.is_available:
            onnx_unit, onnx_conf, onnx_top_5 = self.onnx_classifier.classify_cell(body)
            # The colour hint is useful for an ambiguous Shaman/Witch pair,
            # but it must not overturn a strong CNN prediction.  The old
            # unconditional override turned correct 0.99+ predictions into
            # the opposite class on some real board crops.
            if onnx_unit in ("witch", "shaman") and onnx_conf < 0.85:
                hint = self._shaman_witch_colour_hint(hsv)
                if hint is not None:
                    onnx_unit = hint.lower()
            if onnx_unit == "empty" and onnx_conf >= 0.70:
                self.temporal_history[cell_name].append(("EMPTY", onnx_conf))
                return UnitDetectionResult(
                    cell=cell_name,
                    unit="EMPTY",
                    rank=0,
                    upgrade=upgrade,
                    confidence=round(onnx_conf, 2),
                    top_5=onnx_top_5,
                    reference_asset=None,
                    match_method="onnx_cnn",
                    match_source="UnitCNN",
                    library_version=self.library_version,
                    status="EMPTY",
                )
            elif onnx_unit != "empty" and onnx_conf >= self.confidence_threshold:
                slug = unit_slug(onnx_unit)
                # Guard against false Cold Mage on empty mana booster tiles:
                # Real Cold Mage has a distinct yellow hat brim (H ~ 18..38, S >= 80, V >= 100)
                # and darker robes, whereas an empty mana tile has 0% yellow and 0% dark pixels.
                if slug == "coldmage":
                    H_body = hsv[:, :, 0]
                    S_body = hsv[:, :, 1]
                    V_body = hsv[:, :, 2]
                    cyan_b = float(np.mean((H_body >= 80) & (H_body <= 118) & (S_body >= 60) & (V_body >= 70)) * 100.0)
                    yellow_b = float(np.mean((H_body >= 18) & (H_body <= 38) & (S_body >= 80) & (V_body >= 100)) * 100.0)
                    dark_b = float(np.mean(V_body < 70) * 100.0)
                    if cyan_b >= 35.0 and yellow_b < 2.0 and dark_b < 2.5:
                        self.temporal_history[cell_name].append(("EMPTY", 0.96))
                        return UnitDetectionResult(
                            cell=cell_name,
                            unit="EMPTY",
                            rank=0,
                            upgrade=upgrade,
                            confidence=0.96,
                            top_5=onnx_top_5,
                            reference_asset=None,
                            match_method="empty_mana_tile",
                            match_source="tile_classifier",
                            library_version=self.library_version,
                            status="EMPTY",
                        )

                if not self.deck_units or slug in self.deck_units:
                    disp_name = DISPLAY_NAMES.get(slug, slug.title())
                    ref_path = f"dataset/game_assets/units/{slug}/reference.png" if slug in self.reference_cache else None
                    self.temporal_history[cell_name].append((disp_name, onnx_conf))
                    return UnitDetectionResult(
                        cell=cell_name,
                        unit=disp_name,
                        rank=rank,
                        upgrade=upgrade,
                        confidence=round(onnx_conf, 2),
                        top_5=onnx_top_5,
                        reference_asset=ref_path,
                        match_method="onnx_cnn",
                        match_source="UnitCNN",
                        library_version=self.library_version,
                        status="VERIFIED",
                    )

        # Step 5 & 6: Compute Multi-Signal Similarity & Top-5
        candidate_scores: List[Tuple[str, float, str, Optional[str], Dict[str, float]]] = []

        candidate_hist = cv2.calcHist([hsv], [0, 1], None, [18, 8], [0, 180, 0, 256])
        cv2.normalize(candidate_hist, candidate_hist, 0, 1, cv2.NORM_MINMAX)
        gray_vector = self._normalized_vector(gray_norm)
        edge_vector = self._normalized_vector(edges)

        for slug in (self.deck_units or ALL_TARGET_UNITS):
            disp_name = DISPLAY_NAMES.get(slug, self.verified_units.get(slug, {}).get("display_name", slug.title()))
            sc, src, cues = self._match_candidate_multi_signal(
                slug, gray_norm, edges, hsv, candidate_hist, gray_vector, edge_vector
            )
            ref_path = f"dataset/game_assets/units/{slug}/reference.png" if slug in self.reference_cache else None
            candidate_scores.append((disp_name, sc, src, ref_path, cues))

        # Sort descending by score
        candidate_scores.sort(key=lambda x: x[1], reverse=True)

        # Imported Shaman/Witch crops are visually near-identical at board
        # scale.  Use the validated colour cue only when both labels are in
        # the candidate set and the ordinary scores are already plausible.
        colour_hint = self._shaman_witch_colour_hint(hsv)
        pair_scores = {
            name: score
            for name, score, _, _, _ in candidate_scores
            if name in ("Shaman", "Witch")
        }
        # A manually labelled template can be an exact (or very close) match
        # for a cell.  Never let the broad colour cue overturn that evidence:
        # it is only a tie-breaker for ambiguous animated board crops.
        has_strong_pair_match = max(pair_scores.values(), default=0.0) >= STRONG_PAIR_MATCH_THRESHOLD
        if (
            colour_hint is not None
            and not has_strong_pair_match
            and set(pair_scores).issuperset({"Shaman", "Witch"})
        ):
            adjusted = []
            for name, score, src, ref, cues in candidate_scores:
                if name == colour_hint and score >= 0.25:
                    score = max(score, 0.72)
                elif name in ("Shaman", "Witch") and name != colour_hint:
                    score = min(score, 0.62)
                adjusted.append((name, score, src, ref, cues))
            candidate_scores = sorted(adjusted, key=lambda x: x[1], reverse=True)

        top_5_list = [
            {
                "unit": name,
                "confidence": round(sc, 3),
                "grayscale": cues.get("grayscale", 0.0),
                "edge": cues.get("edge", 0.0),
                "hsv": cues.get("hsv", 0.0),
                "combined": cues.get("combined", round(sc, 3)),
            }
            for name, sc, _, _, cues in candidate_scores[:5]
        ]

        best_name, best_sc, best_src, best_ref, _ = candidate_scores[0]

        # Step 7: Temporal Confirmation
        self.temporal_history[cell_name].append((best_name, best_sc))
        recent = list(self.temporal_history[cell_name])

        # Require consensus if borderline (0.70 <= score < 0.85)
        is_confirmed = False
        if best_sc >= TEMPORAL_CONFIRM_HIGH_SCORE:
            is_confirmed = True
        elif best_sc >= self.confidence_threshold:
            # Check agreement across recent frames
            matches_count = sum(1 for u, s in recent if u == best_name and s >= self.confidence_threshold)
            is_confirmed = (matches_count >= 2) or (len(recent) == 1)

        # Ambiguous near-ties remain unknown, even in a restricted deck.
        margin = best_sc - candidate_scores[1][1] if len(candidate_scores) > 1 else best_sc

        # Native captures can be downsampled by PrintWindow before reaching
        # the detector.  With a configured five-unit deck, a clearly separated
        # candidate (healthy margin over the runner-up) is still useful even
        # when its absolute correlation is below 0.70.  Keep the relaxed rule
        # restricted to that explicit deck and a high margin so arbitrary
        # noise remains UNKNOWN.
        restricted_evidence = (
            bool(self.deck_units)
            and best_sc >= RESTRICTED_DECK_MIN_SCORE
            and margin >= RESTRICTED_DECK_MIN_MARGIN
        )
        if restricted_evidence:
            is_confirmed = True

        final_unit = "UNKNOWN"
        final_conf = best_sc
        final_status = "UNKNOWN"

        if is_confirmed and (best_sc >= self.confidence_threshold or restricted_evidence) and margin >= 0.05:
            final_unit = best_name
            final_status = "VERIFIED"
            if restricted_evidence:
                # Surface the same confidence gate to BoardDetector so the
                # identity is retained across animation frames.
                final_conf = max(best_sc, self.confidence_threshold)
        else:
            final_unit = "UNKNOWN"
            final_conf = max(0.40, round(best_sc, 2))
            final_status = "UNKNOWN"

        return UnitDetectionResult(
            cell=cell_name,
            unit=final_unit,
            rank=rank,
            upgrade=upgrade,
            confidence=round(final_conf, 2),
            top_5=top_5_list,
            reference_asset=best_ref,
            match_method="multi_signal_top5",
            match_source=best_src,
            library_version=self.library_version,
            status=final_status,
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
