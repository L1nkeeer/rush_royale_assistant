"""
Board Detector: assembles the 15 cells of the Rush Royale field,
classifies units and ranks, extracts HUD data, and constructs a GameState.
Optimized with Fast Cell Change Detection: only changed cells undergo template matching.
Strictly adheres to the Zero False Data Rule.
"""

from __future__ import annotations

import collections
import copy
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np

from game.board import Board
from game.game_state import GameState
from game.state_quality import StateQualityEvaluator
from vision.calibration import CalibrationProfile, CalibrationSystem
from vision.enemy_detector import EnemyDetector
from vision.mana_detector import ManaDetector
from vision.rank_detector import RankDetector, RankVoter
from vision.unit_detector import UnitDetector
from vision.upgrade_detector import UpgradeDetector
from vision.wave_detector import WaveDetectionResult, WaveDetector

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False


class BoardDetector:
    CELL_CHANGE_DIFF_THRESHOLD = 8.0
    CELL_THUMBNAIL_SIZE = 16
    VERIFIED_CACHE_FRAMES = 15
    UNKNOWN_REFRESH_INTERVAL = 30
    # Re-run the (relatively expensive) pip detector on a cached tile at most
    # every N frames; a real merge still forces an immediate check through the
    # thumbnail difference and the verified rank cache.
    RANK_CHECK_INTERVAL = 3
    # A cached occupied identity is re-classified every ~8 s.  Rank changes are
    # not the only way a unit can change in place (Bedlam rerolls, Harlequin
    # targets, one-off misclassification); without this the wrong unit stayed
    # on the board for the rest of the match.
    IDENTITY_REFRESH_INTERVAL = 120
    MANA_CACHE_SECONDS = 2.0
    MANA_MIN_CONFIDENCE = 0.45
    SUMMON_MIN_CONFIDENCE = 0.70
    HERO_READY_GREEN_RATIO = 0.08
    HERO_READY_GOLD_RATIO = 0.05
    HERO_TEMPLATE_SIZE = 64
    HERO_MASK_RADIUS = 27
    HERO_MIN_CONFIDENCE = 0.07
    _hero_mask: Optional[np.ndarray] = None

    def __init__(
        self,
        calibration: Optional[Union[CalibrationSystem, CalibrationProfile, Any]] = None,
        confidence_threshold: float = 0.70,
        deck_units: Optional[list[str]] = None,
        classifier_model: str = "unitcnn",
    ):
        if calibration is not None and hasattr(calibration, "calibration"):
            calibration = calibration.calibration
        if isinstance(calibration, CalibrationSystem):
            self.calib = calibration
        elif calibration is not None:
            self.calib = CalibrationSystem(board_roi=calibration)
        else:
            self.calib = CalibrationSystem()

        self.confidence_threshold = confidence_threshold
        self.deck_units = list(deck_units or [])
        self.unit_detector = UnitDetector(
            confidence_threshold,
            deck_units=self.deck_units,
            classifier_model=classifier_model,
        )
        self.rank_detector = RankDetector(confidence_threshold)
        self.rank_voter = RankVoter(window=3, min_votes=2, threshold=confidence_threshold)
        self.upgrade_detector = UpgradeDetector(confidence_threshold)
        self.enemy_detector = EnemyDetector()
        # Keep the two numeric ROIs separate.  Sharing ManaDetector's debug
        # filename used to let summon-cost crops overwrite the mana crop,
        # making calibration look correct while OCR was debugging the wrong
        # region.
        self.mana_detector = ManaDetector(
            max_ocr_fps=5.0,
            debug_dir="debug/mana",
            ignore_left_flask=True,
            require_consensus=True,
        )
        self.summon_detector = ManaDetector(
            max_ocr_fps=5.0,
            debug_dir="debug/summon",
            require_consensus=True,
        )
        self.wave_detector = WaveDetector()
        self.quality_evaluator = StateQualityEvaluator()
        self.hero_templates = self._load_hero_templates()
        self._lock = threading.RLock()

        # Fast Cell Change Detection Cache
        self.previous_cell_crops: Dict[str, np.ndarray] = {}
        self.previous_cell_results: Dict[str, Tuple[str, int, float, bool]] = {}
        self.occupancy_history: Dict[str, collections.deque[bool]] = {}
        # Keep the last verified identity for a short period.  Boss effects and
        # attack flashes can desaturate a unit for a few frames; throwing the
        # identity away in that window makes an otherwise visible merge look
        # like an UNKNOWN -> UNKNOWN board change.
        self.verified_identity_cache: Dict[str, Tuple[str, float, int]] = {}
        self.verified_rank_cache: Dict[str, Tuple[int, int]] = {}
        self.cached_states_count: int = 0
        self._process_sequence: int = 0
        self.last_unknown_refresh: Dict[str, int] = {}
        self._rank_last_frame: Dict[str, int] = {}
        self._identity_last_frame: Dict[str, int] = {}

    def update_calibration(self, profile: Union[CalibrationProfile, Any]) -> None:
        """
        Updates live calibration profile, clears vision caches, resets ROI-derived caches,
        and forces fresh GameState detection on the next frame (Phase 11).
        """
        with self._lock:
            self.calib.update_profile(profile)
            self.reset_cache()

    @classmethod
    def _cell_thumbnail(cls, cell_crop: np.ndarray) -> Optional[np.ndarray]:
        """Returns a normalized central 16px grayscale fingerprint of a cell."""
        if cell_crop is None or cell_crop.size == 0:
            return None
        height, width = cell_crop.shape[:2]
        margin_y = max(2, int(height * 0.10))
        margin_x = max(2, int(width * 0.10))
        core = cell_crop[margin_y:-margin_y, margin_x:-margin_x]
        if core.size == 0:
            core = cell_crop
        thumbnail = cv2.resize(
            cv2.cvtColor(core, cv2.COLOR_BGR2GRAY),
            (cls.CELL_THUMBNAIL_SIZE, cls.CELL_THUMBNAIL_SIZE),
            interpolation=cv2.INTER_AREA,
        )
        return cv2.normalize(thumbnail, None, 0, 255, cv2.NORM_MINMAX)

    @staticmethod
    def _crop_roi(viewport: np.ndarray, roi: Any) -> Optional[np.ndarray]:
        """Safely crops an optional calibrated HUD region."""
        if viewport is None or viewport.size == 0 or roi is None or not hasattr(roi, "crop"):
            return None
        try:
            crop = roi.crop(viewport)
        except Exception:
            return None
        return crop if crop is not None and crop.size else None

    def process_frame(
        self, frame: np.ndarray, frame_id: int = 0, skip_cells: bool = False
    ) -> Tuple[GameState, np.ndarray]:
        """Thread-safe public entrypoint for one captured game frame."""
        with self._lock:
            return self._process_frame_locked(frame, frame_id, skip_cells=skip_cells)

    def _process_frame_locked(
        self, frame: np.ndarray, frame_id: int = 0, skip_cells: bool = False
    ) -> Tuple[GameState, np.ndarray]:
        """
        Processes a single video frame:
        1. Crops to calibrated game viewport.
        2. Fast change detection for all 15 cells (reuses unchanged classifications).
        3. Rate-limited and cached Mana OCR.
        4. Deck upgrades and Wave detection.
        5. Returns reconstructed GameState and annotated preview.
        """
        self.cached_states_count += 1
        self._process_sequence += 1
        if frame is None or frame.size == 0:
            return GameState(game_screen_state="UNKNOWN"), np.zeros((100, 100, 3), dtype=np.uint8)

        cache_frame_idx = frame_id if frame_id > 0 else self._process_sequence

        # 1. Viewport detection
        vx, vy, vw, vh = self.calib.detect_game_viewport(frame)
        self.last_viewport = (vx, vy, vw, vh)
        viewport = frame[vy : vy + vh, vx : vx + vw]

        if skip_cells:
            # Memory source is active: skip heavy cell crops/templates, while checking
            # lightweight HUD visibility so 0-unit match starts trigger auto-summon and
            # early-match mana/hero readiness before memory heap discovery completes.
            track_crop = self._crop_roi(viewport, getattr(self.calib.profile, "track", None))
            enemy_count, danger = (
                self.enemy_detector.detect_enemies_and_danger(track_crop) if track_crop is not None else (0, 0.0)
            )
            in_match_hud = self._is_in_match_hud(viewport)
            detected_mana = None
            summon_cost = None
            hero_ability = None
            hero_ready_val: Optional[bool] = None
            upgrade_levels: Dict[str, int] = {}
            if in_match_hud:
                mana_crop = self._crop_roi(viewport, getattr(self.calib, "mana_roi", None))
                if mana_crop is not None:
                    detected_mana, mana_conf = self.mana_detector.detect_mana(mana_crop, save_debug=False)
                    if mana_conf < self.MANA_MIN_CONFIDENCE:
                        detected_mana = None
                summon_crop = self._crop_roi(viewport, getattr(self.calib.profile, "summon", None))
                if summon_crop is not None:
                    summon_cost, s_conf = self.summon_detector.detect_mana(summon_crop, save_debug=False)
                    if s_conf < self.SUMMON_MIN_CONFIDENCE or summon_cost is None or summon_cost <= 0:
                        summon_cost = None
                deck_crop = self._crop_roi(viewport, getattr(self.calib.profile, "deck", None))
                if deck_crop is not None:
                    try:
                        upgrade_levels = self.upgrade_detector.detect_all_upgrades(deck_crop)
                    except Exception:
                        upgrade_levels = {}
                hero_crop = self._crop_roi(viewport, getattr(self.calib, "hero_roi", None))
                if hero_crop is not None:
                    hero_ability = self._detect_hero_ability(hero_crop)
                    if hero_ability == "READY":
                        hero_ready_val = True
                    elif hero_ability == "COOLDOWN":
                        hero_ready_val = False

            state = GameState(
                game_screen_state="IN_MATCH" if in_match_hud else "UNKNOWN",
                timestamp=time.time(),
                frame_id=frame_id,
                board=Board(rows=self.calib.rows, cols=self.calib.cols),
                mana=detected_mana,
                summon_cost=summon_cost,
                wave=None,
                hero="UNKNOWN",
                hero_ability=hero_ability,
                hero_ability_ready=hero_ready_val,
                upgrade_levels=upgrade_levels,
                enemies=enemy_count,
                danger_level=danger,
                danger_known=track_crop is not None,
                overall_confidence=1.0,
                is_stable=True,
            )
            return state, frame

        debug_frame = frame.copy()

        # Draw viewport boundary if letterboxed
        if (vx, vy, vw, vh) != (0, 0, frame.shape[1], frame.shape[0]):
            cv2.rectangle(debug_frame, (vx, vy), (vx + vw, vy + vh), (0, 230, 255), 2)

        # 2. Extract cell ROIs inside viewport
        cell_rois = self.calib.get_cell_rois(vw, vh)
        board = Board(rows=self.calib.rows, cols=self.calib.cols)
        confidences = []

        unit_detections = []
        for row, col, cx, cy, cw, ch in cell_rois:
            if vw > 0 and vh > 0:
                cx = max(0, min(cx, vw - 1))
                cy = max(0, min(cy, vh - 1))
                cw = max(1, min(cw, vw - cx))
                ch = max(1, min(ch, vh - cy))
            abs_x = vx + cx
            abs_y = vy + cy
            cell_crop = viewport[cy : cy + ch, cx : cx + cw]
            cell = board.get_cell(row, col)
            label = cell.label if cell else f"{row}_{col}"

            # FAST CELL CHANGE DETECTION:
            # Check perceptual difference with cached cell crop
            prev_crop = self.previous_cell_crops.get(label)
            current_thumbnail = self._cell_thumbnail(cell_crop)
            is_changed = True
            force_identity_refresh = False
            reuse_cached = False

            # Cache every settled cell, including UNKNOWN classifications.
            # An unknown cell still has reliable occupancy/rank evidence; forcing
            # a full template search on every animated frame was the main reason
            # live Vision FPS collapsed to 3–4 when the deck was not yet fully
            # recognised.  Unknown cells are periodically refreshed below so a
            # later high quality frame can still promote their identity.
            prev_det = self.previous_cell_results[label][0] if label in self.previous_cell_results else None
            prev_status = getattr(prev_det, "status", "") if prev_det is not None else ""
            is_prev_unknown = prev_det is not None and (
                prev_status == "UNKNOWN"
                or getattr(prev_det, "unit", "") == "UNKNOWN"
            )
            if is_prev_unknown:
                self.last_unknown_refresh.setdefault(label, self._process_sequence)
            refresh_unknown = (
                prev_status == "OCCUPIED_BY_HISTORY"
                or (
                    is_prev_unknown
                    and self._process_sequence - self.last_unknown_refresh.get(label, self._process_sequence) >= self.UNKNOWN_REFRESH_INTERVAL
                )
            )
            if refresh_unknown:
                self.last_unknown_refresh[label] = self._process_sequence
            # Periodic identity refresh for occupied cells (see
            # IDENTITY_REFRESH_INTERVAL).  Staggered per cell so a 15-cell board
            # never pays for all full classifications on the same frame.
            self._identity_last_frame.setdefault(label, cache_frame_idx)
            refresh_identity = (
                label in self.previous_cell_results
                and bool(self.previous_cell_results[label][3])
                and cache_frame_idx - self._identity_last_frame[label]
                >= self.IDENTITY_REFRESH_INTERVAL + row * 6 + col * 2
            )
            if refresh_identity:
                self._identity_last_frame[label] = cache_frame_idx
            if prev_crop is not None and current_thumbnail is not None and prev_crop.shape == current_thumbnail.shape and label in self.previous_cell_results and not refresh_unknown and not refresh_identity:
                # Compare a blurred, central grayscale thumbnail.  Tile glows,
                # borders, and damage numbers change colour every frame but do
                # not change the unit.  Ignoring those pixels prevents an
                # expensive full template search on every animation frame.
                if _HAVE_RR_CORE:
                    diff = float(rr_core.fast_thumbnail_l1_diff(bytes(prev_crop.data), bytes(current_thumbnail.data)))
                else:
                    diff = float(np.mean(cv2.absdiff(current_thumbnail, prev_crop)))
                # If only the occupied tile's animation changed, the cheap
                # occupancy pass is enough to decide that the same unit is
                # still present.  Full multi-template matching is reserved for
                # a real empty/occupied transition (merge or summon).
                same_occupied_tile = False
                previous_was_occupied = bool(self.previous_cell_results[label][3])
                if diff >= self.CELL_CHANGE_DIFF_THRESHOLD:
                    # A cached occupied cell normally only changes because of
                    # animation.  A cached EMPTY cell must be checked again:
                    # otherwise a newly summoned unit remains EMPTY forever.
                    empty_guess, _ = self.unit_detector.is_cell_empty(cell_crop)
                    if empty_guess and not previous_was_occupied and diff < 30.0:
                        # Still an empty tile: only the glow/animation changed.
                        # Reuse the cached EMPTY result and refresh the thumbnail
                        # so the next frame becomes a cheap no-op.  Running a full
                        # template search here for all 15 tiles was the main
                        # reason Vision FPS stayed around 9-10.
                        if current_thumbnail is not None:
                            self.previous_cell_crops[label] = current_thumbnail
                        reuse_cached = True
                    else:
                        # A merge keeps the tile occupied, so occupancy alone is
                        # not enough to invalidate the cached identity.  A
                        # confirmed rank transition is the reliable signal that
                        # the unit on this cell has changed and must be classified
                        # again.
                        previous_rank = int(self.previous_cell_results[label][1] or 0)
                        current_rank, current_rank_conf = self.rank_detector.detect_rank(
                            cell_crop, previous_was_occupied and not empty_guess
                        )
                        rank_changed = (
                            previous_was_occupied
                            and not empty_guess
                            and current_rank_conf >= self.confidence_threshold
                            and current_rank != previous_rank
                        )
                        force_identity_refresh = rank_changed
                        same_occupied_tile = previous_was_occupied and not empty_guess and not rank_changed
                if diff < self.CELL_CHANGE_DIFF_THRESHOLD or same_occupied_tile or reuse_cached:
                    is_changed = False
                    det_res, rank, cell_conf, is_occupied = self.previous_cell_results[label]
                    # Rank pips are deliberately kept in the lower edge.  Run
                    # the rank pass only when the tile actually changed, when a
                    # merge is being confirmed, or every few frames; running it
                    # for all 15 tiles on every frame cost ~18 ms per frame.
                    last_rank_frame = self._rank_last_frame.get(label, -10**9)
                    run_rank = is_occupied and (
                        force_identity_refresh
                        or diff >= self.CELL_CHANGE_DIFF_THRESHOLD * 2.0
                        or cache_frame_idx - last_rank_frame >= self.RANK_CHECK_INTERVAL
                    )
                    if run_rank:
                        current_rank, rank_conf = self.rank_detector.detect_rank(cell_crop, is_occupied)
                        self._rank_last_frame[label] = cache_frame_idx
                        voted_rank, voted_conf = self.rank_voter.update(label, current_rank, rank_conf)
                        if is_occupied and voted_rank > 0:
                            rank = voted_rank
                            self.verified_rank_cache[label] = (rank, cache_frame_idx)
                        elif is_occupied and rank == 0 and label in self.verified_rank_cache:
                            cached_rank, cached_frame = self.verified_rank_cache[label]
                            if cache_frame_idx - cached_frame <= self.VERIFIED_CACHE_FRAMES:
                                rank = cached_rank
                    det_res = copy.copy(det_res)
                    det_res.rank = rank if is_occupied else 0
                    self.previous_cell_results[label] = (det_res, rank, cell_conf, is_occupied)

            if is_changed:
                det_res = self.unit_detector.detect_cell(cell_crop, cell_name=label, rank=0, upgrade=1)
                is_occupied = det_res.unit not in ("EMPTY", "NONE", "")
                history = self.occupancy_history.setdefault(label, collections.deque(maxlen=3))
                history.append(is_occupied)
                # Glows and attack effects can briefly make an empty tile look
                # textured (or hide a card). Count occupancy from a short
                # majority window so the 13/15 counter does not flicker.
                if len(history) >= 3:
                    is_occupied = sum(history) >= 2
                if is_occupied and det_res.unit in ("EMPTY", "NONE", ""):
                    det_res.unit = "UNKNOWN"
                    det_res.status = "OCCUPIED_BY_HISTORY"
                    det_res.confidence = 0.0
                if det_res.status == "OCCUPIED_BY_HISTORY":
                    raw_rank, raw_rank_conf = 0, 0.0
                    voted_rank, voted_conf = 0, 0.0
                else:
                    raw_rank, raw_rank_conf = self.rank_detector.detect_rank(cell_crop, is_occupied)
                    if is_occupied:
                        voted_rank, voted_conf = self.rank_voter.update(label, raw_rank, raw_rank_conf)
                    else:
                        self.rank_voter.clear(label)
                        voted_rank, voted_conf = 0, 1.0

                rank = voted_rank if (is_occupied and voted_conf >= self.confidence_threshold) else 0

                # Rank pips are easily hidden by attack particles. Preserve a
                # recent confirmed rank while the tile remains occupied so a
                # merge is not lost just because one sampled frame has no pips.
                cached_rank = self.verified_rank_cache.get(label)
                if (
                    is_occupied
                    and det_res.status != "OCCUPIED_BY_HISTORY"
                    and rank == 0
                    and cached_rank is not None
                    and cache_frame_idx - cached_rank[1] <= self.VERIFIED_CACHE_FRAMES
                ):
                    rank = cached_rank[0]
                if is_occupied and rank > 0:
                    self.verified_rank_cache[label] = (rank, cache_frame_idx)
                det_res.rank = rank if is_occupied else 0
                cell_conf = det_res.confidence
                det_res.confidence = round(cell_conf, 2)
                if det_res.confidence < self.confidence_threshold and det_res.unit != "EMPTY":
                    det_res.unit = "UNKNOWN"
                    if det_res.status != "OCCUPIED_BY_HISTORY":
                        det_res.status = "UNKNOWN"

                # Reuse a recent verified label only while the tile is still
                # occupied.  This is temporal smoothing, not a new prediction:
                # a newly summoned unit has no cached label and remains UNKNOWN
                # until it is recognised normally.
                cached_identity = self.verified_identity_cache.get(label)
                if (
                    is_occupied
                    and det_res.unit == "UNKNOWN"
                    and det_res.status != "OCCUPIED_BY_HISTORY"
                    and not force_identity_refresh
                    and cached_identity is not None
                    and cache_frame_idx - cached_identity[2] <= self.VERIFIED_CACHE_FRAMES
                ):
                    cached_unit, cached_conf, _ = cached_identity
                    det_res.unit = cached_unit
                    det_res.confidence = round(max(det_res.confidence, cached_conf), 2)
                    det_res.status = "TEMPORAL_HOLD"
                    det_res.match_method = "temporal_hold"
                    cell_conf = det_res.confidence

                # An empty slot may receive a completely different summon;
                # never carry the previous occupant across that transition.
                if not is_occupied:
                    self.verified_identity_cache.pop(label, None)
                    self.verified_rank_cache.pop(label, None)
                    self.rank_voter.clear(label)

                if is_occupied and det_res.unit not in ("UNKNOWN", "EMPTY", "NONE", "") and det_res.confidence >= self.confidence_threshold:
                    self.verified_identity_cache[label] = (det_res.unit, det_res.confidence, cache_frame_idx)
                    self.last_unknown_refresh.pop(label, None)
                elif is_occupied and (det_res.unit == "UNKNOWN" or det_res.status == "UNKNOWN"):
                    self.last_unknown_refresh.setdefault(label, self._process_sequence)
                else:
                    self.last_unknown_refresh.pop(label, None)

                # Cache result (do not lock an empty tile's thumbnail as OCCUPIED_BY_HISTORY)
                if current_thumbnail is not None and det_res.status != "OCCUPIED_BY_HISTORY":
                    self.previous_cell_crops[label] = current_thumbnail
                self.previous_cell_results[label] = (det_res, rank, cell_conf, is_occupied)

            unit_detections.append(det_res)
            confidences.append(cell_conf)

            # Assign to cell model
            if cell:
                cell.occupied = is_occupied
                cell.unit_type = det_res.unit if cell_conf >= self.confidence_threshold else "UNKNOWN"
                cell.rank = rank if is_occupied else 0
                cell.confidence = cell_conf
                cell.bbox = (abs_x, abs_y, cw, ch)
                cell.reference_asset = det_res.reference_asset
                cell.match_method = det_res.match_method
                cell.library_version = det_res.library_version

            # Draw visual debug rectangle & annotation
            color = (0, 255, 0) if is_occupied and cell and cell.is_known else (120, 120, 120)
            if cell and not cell.is_known and is_occupied:
                color = (0, 0, 255)  # Red for UNKNOWN

            cv2.rectangle(debug_frame, (abs_x, abs_y), (abs_x + cw, abs_y + ch), color, 1)
            unit_name_str = det_res.unit if is_occupied else "  "
            cell_label = f"{cell.label if cell else ''}:{unit_name_str[:3]}"
            cv2.putText(
                debug_frame, cell_label, (abs_x + 4, abs_y + 14),
                cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1, cv2.LINE_AA
            )
            if is_occupied and cell and cell.rank > 0:
                rank_str = f"R{rank}"
                cv2.putText(
                    debug_frame, rank_str, (abs_x + 4, abs_y + ch - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, (50, 255, 255), 1, cv2.LINE_AA
                )

        # 3. Canonical Mana Detection from Mana ROI (Phase 13)
        mana_crop = self._crop_roi(viewport, getattr(self.calib, "mana_roi", None))
        detected_mana, mana_conf = (
            self.mana_detector.detect_mana(mana_crop, save_debug=False) if mana_crop is not None else (None, 0.0)
        )
        # Keep the last confirmed value through a short OCR miss (glow, number
        # animation, or a dropped capture frame). This prevents the dashboard
        # from flashing UNKNOWN/5 while the next rate-limited OCR pass runs.
        if (
            detected_mana is None
            and getattr(self.mana_detector, "last_confirmed_mana", None) is not None
            and time.monotonic() - getattr(self.mana_detector, "last_confirmed_time", 0.0) <= self.MANA_CACHE_SECONDS
        ):
            detected_mana = self.mana_detector.last_confirmed_mana
            mana_conf = max(mana_conf, 0.55)
        if mana_conf < self.MANA_MIN_CONFIDENCE:
            detected_mana = None

        summon_crop = self._crop_roi(viewport, getattr(self.calib.profile, "summon", None))
        summon_cost, summon_conf = (
            self.summon_detector.detect_mana(summon_crop, save_debug=False) if summon_crop is not None else (None, 0.0)
        )
        if summon_conf < self.SUMMON_MIN_CONFIDENCE or summon_cost is None or summon_cost <= 0:
            summon_cost = None

        last_summon_cost = getattr(self.summon_detector, "last_confirmed_mana", None)
        if (
            summon_cost is None
            and last_summon_cost is not None
            and last_summon_cost > 0
            and time.monotonic() - getattr(self.summon_detector, "last_confirmed_time", 0.0) <= self.MANA_CACHE_SECONDS
        ):
            summon_cost = last_summon_cost

        # 4. Canonical Wave & Boss Detection from Wave ROI (Phase 14)
        wave_crop = self._crop_roi(viewport, getattr(self.calib, "wave_roi", None))
        wave_res = self.wave_detector.detect_wave(wave_crop) if wave_crop is not None else WaveDetectionResult()
        detected_wave = (
            wave_res.wave_number
            if wave_res.wave_number is not None
            else (wave_res.display_str if wave_res.status == "OK" else None)
        )

        upcoming_boss = wave_res.boss_name if wave_res.boss_name else "UNKNOWN"
        boss_timer_sec = 30.0
        if wave_res.timer and ":" in wave_res.timer:
            try:
                mm, ss = wave_res.timer.split(":", 1)
                boss_timer_sec = float(int(mm) * 60 + int(ss))
            except ValueError:
                boss_timer_sec = 30.0

        # 5. Real Deck Upgrades Detection from Deck ROI (Phase 12)
        deck_crop = self._crop_roi(viewport, getattr(self.calib, "deck_roi", None))
        detected_upgrades = self.upgrade_detector.detect_all_upgrades(deck_crop) if deck_crop is not None else {}
        if self.deck_units:
            detected_upgrades = {
                self.deck_units[int(key.rsplit("_", 1)[1]) - 1]: level
                for key, level in detected_upgrades.items()
                if key.startswith("unit_")
                and key.rsplit("_", 1)[1].isdigit()
                and 1 <= int(key.rsplit("_", 1)[1]) <= len(self.deck_units)
            }

        # 6. Real Hero Ability Detection from Hero ROI (Phase 12)
        hero_crop = self._crop_roi(viewport, getattr(self.calib, "hero_roi", None))
        hero_name, hero_conf = self._detect_hero(hero_crop)
        if hero_conf < self.HERO_MIN_CONFIDENCE:
            hero_name = "UNKNOWN"
        hero_ability = self._detect_hero_ability(hero_crop)

        # 7. Enemies & Danger analysis
        track_crop = self._crop_roi(viewport, getattr(self.calib.profile, "track", None))
        enemy_count, danger = (
            self.enemy_detector.detect_enemies_and_danger(track_crop) if track_crop is not None else (0, 0.0)
        )

        overall_conf = float(np.mean(confidences)) if confidences else 0.0

        # Require board evidence together with a recognizable HUD before tracking moves.
        known_units = sum(c.occupied and c.is_known for c in board.cells)
        confirmed_occupied = sum(
            1
            for c, d in zip(board.cells, unit_detections)
            if c.occupied and getattr(d, "status", "") != "OCCUPIED_BY_HISTORY"
        )
        hud_signals = sum((detected_mana is not None, detected_wave is not None, hero_ability in ("READY", "ACTIVE")))
        board_present = confirmed_occupied > 0
        if not board_present:
            if hasattr(self.mana_detector, "reset"):
                self.mana_detector.reset()
            if hasattr(self.summon_detector, "reset"):
                self.summon_detector.reset()
        # Unit identity confidence must not decide whether a match is open. With a
        # new deck, occupied cells are deliberately UNKNOWN until the user labels
        # templates, while the board and multiple HUD fields are still reliable
        # evidence of live gameplay.
        screen_state = (
            "IN_MATCH"
            if board_present
            and (
                hud_signals >= 2
                or (known_units > 0 and hud_signals >= 1)
                or (overall_conf >= 0.50 and detected_mana is not None)
            )
            else "UNKNOWN"
        )

        # 8. Evaluate State Quality
        quality = self.quality_evaluator.evaluate(
            game_screen_state=screen_state,
            board=board,
            unit_detections={d.cell: d for d in unit_detections},
            mana=detected_mana,
            wave=detected_wave,
            hero_ability=hero_ability,
            upgrade_levels=detected_upgrades,
        )

        state = GameState(
            game_screen_state=screen_state,
            timestamp=time.time(),
            frame_id=frame_id,
            board=board,
            mana=detected_mana,
            summon_cost=summon_cost,
            wave=detected_wave,
            wave_detection=wave_res,
            time_left=wave_res.timer if wave_res.timer else "",
            state_quality=quality,
            enemies=enemy_count,
            danger_level=danger,
            danger_known=track_crop is not None,
            upcoming_boss=upcoming_boss,
            boss_timer_sec=boss_timer_sec,
            hero=hero_name,
            deck_units=self.deck_units,
            hero_ability=hero_ability,
            upgrade_levels=detected_upgrades,
            overall_confidence=overall_conf,
            unit_detections=unit_detections,
        )

        return state, debug_frame

    @staticmethod
    def _is_in_match_hud(viewport: Optional[np.ndarray]) -> bool:
        """Fast HSV check for the yellow in-match summon button (0-unit start safe)."""
        if viewport is None or getattr(viewport, "size", 0) == 0:
            return False
        h, w = viewport.shape[:2]
        if h < 120 or w < 80:
            return False
        # Avoid allocating full-frame HSV: inspect only the bottom summon strip & right coop corner
        y1, y2 = max(0, int(0.84 * h)), min(h, int(0.895 * h))
        x1, x2 = max(0, int(0.41 * w)), min(w, int(0.59 * w))
        if y2 <= y1 or x2 <= x1:
            return False
        summon_roi = viewport[y1:y2, x1:x2]
        hsv_s = cv2.cvtColor(summon_roi, cv2.COLOR_BGR2HSV)
        yel = float(np.mean((hsv_s[:, :, 0] >= 15) & (hsv_s[:, :, 0] <= 34) & (hsv_s[:, :, 1] >= 120) & (hsv_s[:, :, 2] >= 130)))
        if yel < 0.25:
            return False
        # Ensure we're not on main lobby (which has Co-Op blue tab at bottom-right)
        cy1, cy2 = max(0, int(0.76 * h)), min(h, int(0.83 * h))
        cx1, cx2 = max(0, int(0.76 * w)), min(w, int(0.94 * w))
        if cy2 > cy1 and cx2 > cx1:
            coop_hsv = cv2.cvtColor(viewport[cy1:cy2, cx1:cx2], cv2.COLOR_BGR2HSV)
            coop_blue = float(np.mean((coop_hsv[:, :, 0] >= 94) & (coop_hsv[:, :, 0] <= 122) & (coop_hsv[:, :, 1] >= 100) & (coop_hsv[:, :, 2] >= 100)))
            if coop_blue >= 0.30:
                return False
        return True

    def _detect_hero_ability(self, hero_crop: np.ndarray) -> str:
        """
        Extracts hero ability state: READY, COOLDOWN, or UNKNOWN.
        Checks radial perimeter sectors so a partial yellow charge arc + blue uncharged
        arc on cooldown is never mistaken for READY.
        """
        if hero_crop is None or hero_crop.size == 0:
            return "UNKNOWN"

        h, w = hero_crop.shape[:2]
        if h < 12 or w < 12:
            return "UNKNOWN"

        hsv = cv2.cvtColor(hero_crop, cv2.COLOR_BGR2HSV)
        val = hsv[:, :, 2]
        sat = hsv[:, :, 1]
        hue = hsv[:, :, 0]

        total_px = float(max(1, h * w))
        green_mask = (hue >= 35) & (hue <= 85) & (sat > 80) & (val > 150)
        green_ratio = float(np.count_nonzero(green_mask)) / total_px

        bright_gold = (hue <= 32) & (sat > 105) & (val > 190)
        gold_ratio = float(np.count_nonzero(bright_gold)) / total_px

        # Inspect outer portrait ring across 8 angular sectors to distinguish a partial
        # cooldown charge arc (gold + blue rim) from a full 360° READY glow.
        cy, cx = h * 0.5, w * 0.5
        s = float(min(h, w))
        r_in, r_out = (0.31 * s) ** 2, (0.49 * s) ** 2
        yy, xx = np.ogrid[:h, :w]
        dist2 = (yy - cy) ** 2 + (xx - cx) ** 2
        ring_mask = (dist2 >= r_in) & (dist2 <= r_out)

        lit_sectors = 0
        blue_sectors = 0
        if np.count_nonzero(ring_mask) >= 16:
            angles = np.arctan2(yy - cy, xx - cx)
            sector_idx = np.floor((angles + np.pi) / (np.pi / 4.0)).astype(np.int32) % 8
            charge_px = bright_gold | green_mask
            blue_uncharged = (hue >= 90) & (hue <= 132) & (sat >= 75) & (val >= 90)
            for sec in range(8):
                sec_mask = ring_mask & (sector_idx == sec)
                n_sec = int(np.count_nonzero(sec_mask))
                if n_sec <= 0:
                    continue
                if float(np.count_nonzero(charge_px & sec_mask)) / n_sec >= 0.08:
                    lit_sectors += 1
                if float(np.count_nonzero(blue_uncharged & sec_mask)) / n_sec >= 0.12:
                    blue_sectors += 1

        if blue_sectors >= 1 and lit_sectors < 7:
            return "COOLDOWN"
        if green_ratio > self.HERO_READY_GREEN_RATIO and blue_sectors == 0:
            return "READY"
        if lit_sectors >= 7 and blue_sectors == 0 and gold_ratio > self.HERO_READY_GOLD_RATIO:
            return "READY"
        if gold_ratio > 0.03 and lit_sectors < 6:
            return "COOLDOWN"

        mean_val = float(np.mean(val))
        mean_sat = float(np.mean(sat))
        if mean_val > 40 and mean_sat < 55:
            return "COOLDOWN"

        return "UNKNOWN"

    def _load_hero_templates(self) -> Dict[str, Dict[str, np.ndarray]]:
        """Load verified hero portraits extracted from the installed game.

        Hero portraits are kept separate from unit templates because the
        bottom-right button includes a changing ring and ability overlay.
        Missing portraits simply leave the identity UNKNOWN.
        """
        root = Path(__file__).resolve().parent.parent
        directory = root / "dataset" / "game_assets" / "heroes"
        templates: Dict[str, Dict[str, np.ndarray]] = {}
        for path in sorted(directory.glob("*.png")):
            image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if image is None or image.size == 0:
                continue
            if image.ndim == 3 and image.shape[2] == 4:
                alpha = image[:, :, 3:4].astype(np.float32) / 255.0
                image = (image[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
            elif image.ndim != 3:
                image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            gray, hsv, mask = self._hero_feature(image)
            target = gray[mask]
            target = (target - target.mean()) / (target.std() + 1e-6)
            histogram = cv2.calcHist([hsv], [0, 1], mask.astype(np.uint8), [18, 8], [0, 180, 0, 256])
            cv2.normalize(histogram, histogram, 0, 1, cv2.NORM_MINMAX)
            templates[path.stem.lower()] = {
                "gray_vector": target,
                "histogram": histogram,
            }
        return templates

    @classmethod
    def _get_hero_mask(cls) -> np.ndarray:
        if cls._hero_mask is None:
            mask = np.zeros((cls.HERO_TEMPLATE_SIZE, cls.HERO_TEMPLATE_SIZE), dtype=np.uint8)
            center = cls.HERO_TEMPLATE_SIZE // 2
            cv2.circle(mask, (center, center), cls.HERO_MASK_RADIUS, 1, -1)
            cls._hero_mask = mask.astype(bool)
        return cls._hero_mask

    @classmethod
    def _hero_feature(cls, image: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return masked grayscale, HSV and mask for a square hero portrait."""
        h, w = image.shape[:2]
        side = max(1, min(h, w))
        x0 = max(0, (w - side) // 2)
        y0 = max(0, (h - side) // 2)
        square = image[y0 : y0 + side, x0 : x0 + side]
        square = cv2.resize(square, (cls.HERO_TEMPLATE_SIZE, cls.HERO_TEMPLATE_SIZE), interpolation=cv2.INTER_AREA)
        mask = cls._get_hero_mask()
        gray = cv2.cvtColor(square, cv2.COLOR_BGR2GRAY).astype(np.float32)
        hsv = cv2.cvtColor(square, cv2.COLOR_BGR2HSV)
        return gray, hsv, mask

    def _detect_hero(self, hero_crop: np.ndarray) -> Tuple[str, float]:
        if hero_crop is None or hero_crop.size == 0 or not self.hero_templates:
            return "UNKNOWN", 0.0
        gray, hsv, mask = self._hero_feature(hero_crop)
        current = gray[mask]
        current = (current - current.mean()) / (current.std() + 1e-6)
        current_hist = cv2.calcHist([hsv], [0, 1], mask.astype(np.uint8), [18, 8], [0, 180, 0, 256])
        cv2.normalize(current_hist, current_hist, 0, 1, cv2.NORM_MINMAX)
        ranked: List[Tuple[float, str]] = []
        for slug, template_features in self.hero_templates.items():
            target = template_features["gray_vector"]
            structural = float(np.mean(current * target))
            target_hist = template_features["histogram"]
            color = max(-1.0, min(1.0, float(cv2.compareHist(current_hist, target_hist, cv2.HISTCMP_CORREL))))
            score = 0.70 * max(0.0, structural) + 0.30 * max(0.0, color)
            ranked.append((score, slug))
        ranked.sort(reverse=True)
        best_score, best_slug = ranked[0]
        margin = best_score - ranked[1][0] if len(ranked) > 1 else best_score
        # Portraits can be dimmed by the ability ring; require both a useful
        # match and a margin over competing templates before naming the hero.
        # The in-game button may be dimmed, masked, or covered by the cooldown
        # ring.  Keep a separate colour floor so a flat/empty ROI cannot name a
        # hero, while allowing a dimmed but recognisable portrait.
        target_hist = self.hero_templates[best_slug]["histogram"]
        colour_match = max(0.0, float(cv2.compareHist(current_hist, target_hist, cv2.HISTCMP_CORREL)))
        structural_match = max(0.0, float(best_score - 0.30 * colour_match) / 0.70)
        if best_score < 0.07 or structural_match < 0.05 or margin < 0.04:
            return "UNKNOWN", round(best_score, 2)
        display = {"gadget": "Gadget"}.get(best_slug, best_slug.title())
        return display, round(best_score, 2)

    def reset_cache(self) -> None:
        with self._lock:
            self.summon_detector.reset()
            self.unit_detector.temporal_history.clear()
            self.previous_cell_crops.clear()
            self.previous_cell_results.clear()
            self.occupancy_history.clear()
            self.verified_identity_cache.clear()
            self.verified_rank_cache.clear()
            self.rank_voter.clear()
            self.last_unknown_refresh.clear()
            self._rank_last_frame.clear()
            self._identity_last_frame.clear()
            if hasattr(self, "upgrade_detector") and hasattr(self.upgrade_detector, "reset"):
                self.upgrade_detector.reset()
            if hasattr(self, "mana_detector") and hasattr(self.mana_detector, "reset"):
                self.mana_detector.reset()
            if hasattr(self, "wave_detector") and hasattr(self.wave_detector, "reset"):
                self.wave_detector.reset()
