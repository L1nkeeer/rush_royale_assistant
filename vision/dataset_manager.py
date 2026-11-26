"""
Dataset Manager for Rush Royale.
Collects and structures training datasets from live matches (crops of units,
ranks, upgrades, hero, buttons) and loads reference templates for CV classification.
"""

from __future__ import annotations

import collections
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from game.game_state import GameState
from game.units import unit_slug

logger = logging.getLogger("DatasetManager")


def read_image_safe(path: Path | str, flags: int = cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    """Robust image reader supporting non-ASCII/Cyrillic file paths on Windows."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        buf = np.fromfile(str(p), dtype=np.uint8)
        if buf.size == 0:
            return None
        return cv2.imdecode(buf, flags)
    except Exception:
        return None


def write_image_safe(path: Path | str, image: np.ndarray, params: Optional[List[int]] = None) -> bool:
    """Robust image writer supporting non-ASCII/Cyrillic file paths on Windows."""
    try:
        if image is None or image.size == 0:
            return False
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        ext = p.suffix if p.suffix else ".png"
        success, buf = cv2.imencode(ext, image, params or [])
        if not success:
            return False
        buf.tofile(str(p))
        return True
    except Exception:
        return False


def _safe_segment(raw: Any, fallback: str = "unknown") -> str:
    """Sanitizes a single path/filename component so untrusted strings cannot traverse directories."""
    cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(raw or "").strip()).strip("._")
    return cleaned or fallback


def _unique_path(path: Path) -> Path:
    """Returns *path* if unused, otherwise appends a numeric suffix to avoid overwriting within the same ms."""
    if not path.exists():
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    idx = 1
    while True:
        cand = parent / f"{stem}_{idx}{suffix}"
        if not cand.exists():
            return cand
        idx += 1


class DatasetManager:
    def __init__(self, base_dir: Path | str, review_dir: Optional[Path | str] = None):
        self.base_dir = Path(base_dir)
        self.dirs = {
            "units": self.base_dir / "units",
            "ranks": self.base_dir / "ranks",
            "upgrades": self.base_dir / "upgrades",
            "abilities": self.base_dir / "abilities",
            "hero": self.base_dir / "hero",
            "buttons": self.base_dir / "buttons",
            "full_frames": self.base_dir / "full_frames",
        }
        # Phase 17 / Section 9 real_samples canonical structure
        self.real_samples_dir = self.base_dir / "real_samples"
        self.real_dirs = {
            "occupied_cells": self.real_samples_dir / "occupied_cells",
            "empty_cells": self.real_samples_dir / "empty_cells",
            "labeled_cells": self.real_samples_dir / "labeled_cells",
            "actions": self.real_samples_dir / "actions",
            "mana": self.real_samples_dir / "mana",
            "wave": self.real_samples_dir / "wave",
            "board_states": self.real_samples_dir / "board_states",
            # Live crops always enter review first.  A detector prediction is
            # useful metadata, but it must never silently become a template.
            "review_candidates": Path(review_dir) if review_dir else self.real_samples_dir / "review_candidates",
        }
        self._ensure_dirs()
        self.labeled_templates: Dict[str, List[np.ndarray]] = self._load_unit_templates()

    def _ensure_dirs(self) -> None:
        for d in self.dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        for d in self.real_dirs.values():
            d.mkdir(parents=True, exist_ok=True)

    def capture_dataset_snapshot(
        self,
        full_frame: np.ndarray,
        state: GameState,
    ) -> Dict[str, int]:
        """
        Saves full screenshot and individual cell crops with metadata for learning.
        Returns dictionary of saved item counts.
        """
        if full_frame is None or full_frame.size == 0:
            return {"cells_saved": 0}

        ts = int(time.time() * 1000)
        # 1. Save Full Frame
        full_path = self.dirs["full_frames"] / f"frame_{ts}.jpg"
        write_image_safe(full_path, full_frame, [cv2.IMWRITE_JPEG_QUALITY, 90])

        saved_count = 0
        meta_records = []

        # 2. Save each of the 15 cells
        for cell in state.board.cells:
            bx, by, bw, bh = cell.bbox
            if bw <= 0 or bh <= 0:
                continue

            h, w = full_frame.shape[:2]
            px = max(0, min(bx, w - 1))
            py = max(0, min(by, h - 1))
            pw = max(1, min(bw, w - px))
            ph = max(1, min(bh, h - py))

            cell_crop = full_frame[py : py + ph, px : px + pw]
            if cell_crop.size == 0:
                continue

            # Sub-folder by unit type (or "unknown" / "empty")
            cat = unit_slug(cell.unit_type) if cell.is_known else ("empty" if cell.is_empty else "unknown")
            target_folder = self.dirs["units"] / _safe_segment(cat.lower(), "unknown")
            target_folder.mkdir(parents=True, exist_ok=True)

            safe_lbl = _safe_segment(cell.label, "cell")
            crop_path = _unique_path(target_folder / f"{safe_lbl}_{ts}.png")
            if not write_image_safe(crop_path, cell_crop):
                raise IOError(f"Could not write dataset crop: {crop_path}")

            # Metadata entry
            meta_records.append({
                "timestamp": ts,
                "cell": cell.label,
                "row": cell.row,
                "col": cell.column,
                "unit_type": cell.unit_type,
                "rank": cell.rank,
                "upgrade_level": cell.upgrade_level,
                "confidence": cell.confidence,
                "crop_path": str(crop_path.relative_to(self.base_dir)),
                "full_frame_path": str(full_path.relative_to(self.base_dir)),
            })
            saved_count += 1

        # 3. Save JSON metadata manifest
        manifest_file = self.base_dir / f"manifest_{ts}.json"
        with open(manifest_file, "w", encoding="utf-8") as f:
            json.dump(meta_records, f, indent=2)

        logger.info(f"Dataset captured: 1 full frame and {saved_count} cell crops to {self.base_dir}")
        return {"cells_saved": saved_count, "manifest": str(manifest_file)}

    def capture_review_snapshot(
        self,
        full_frame: np.ndarray,
        state: GameState,
        match_id: str = "",
    ) -> Dict[str, Any]:
        """Stage live board crops for manual review without training on them.

        Each crop retains the detector's proposed unit and rank in its sidecar
        JSON.  It is intentionally saved outside ``dataset/units`` so an
        incorrect live prediction can never contaminate the template library.

        ``match_id`` is what makes a confirmed crop certifiable: without it the
        crop can train the matcher but can never appear in the recognition
        certification, which requires independent capture provenance.
        """
        if full_frame is None or full_frame.size == 0:
            return {"cells_saved": 0, "manifest": None}

        timestamp = int(time.time() * 1000)
        review_dir = self.real_dirs["review_candidates"] / str(timestamp)
        review_dir.mkdir(parents=True, exist_ok=True)
        frame_path = review_dir / "frame.png"
        write_image_safe(frame_path, full_frame, [cv2.IMWRITE_PNG_COMPRESSION, 3])

        records: List[Dict[str, Any]] = []
        frame_h, frame_w = full_frame.shape[:2]
        for cell in state.board.cells:
            # Review batches are for unit templates.  Empty cells are useful
            # for board-occupancy diagnostics, but they only clutter the
            # manual unit-review folder.
            if not cell.occupied or cell.is_empty:
                continue
            bx, by, bw, bh = cell.bbox
            if bw <= 0 or bh <= 0:
                continue
            # Detection bboxes intentionally cover only the inner grid cell.
            # Review samples need the whole pawn, its border, and rank marker;
            # use a small symmetric margin like the manually curated board
            # samples instead of clipping to the detector's tight box.
            padding = max(4, round(min(bw, bh) * 0.09))
            x0 = max(0, min(bx - padding, frame_w - 1))
            y0 = max(0, min(by - padding, frame_h - 1))
            x1 = max(x0 + 1, min(bx + bw + padding, frame_w))
            y1 = max(y0 + 1, min(by + bh + padding, frame_h))
            crop = full_frame[y0:y1, x0:x1]
            if crop.size == 0:
                continue

            proposed_unit = unit_slug(cell.unit_type) if cell.unit_type else "unknown"
            confidence_pct = round(float(cell.confidence) * 100)
            image_file = (
                f"{cell.label}__candidate-{proposed_unit}"
                f"__rank-{cell.rank}__conf-{confidence_pct}.png"
            )
            write_image_safe(review_dir / image_file, crop)
            records.append({
                "cell": cell.label,
                "occupied": cell.occupied,
                "proposed_unit": cell.unit_type,
                "proposed_rank": cell.rank,
                "confidence": round(float(cell.confidence), 4),
                "image_file": image_file,
                "source_bbox": [bx, by, bw, bh],
                "crop_bbox": [x0, y0, x1 - x0, y1 - y0],
                "match_id": str(match_id or ""),
                "reviewed": False,
            })

        manifest_path = review_dir / "review_manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "timestamp": timestamp,
                    "frame_file": frame_path.name,
                    "frame_id": int(getattr(state, "frame_id", 0) or 0),
                    "match_id": str(match_id or ""),
                    "status": "PENDING_MANUAL_REVIEW",
                    "cells": records,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info("Staged %s live board crops for review in %s", len(records), review_dir)
        return {"cells_saved": len(records), "manifest": str(manifest_path)}

    def reload_unit_templates(self) -> Dict[str, List[np.ndarray]]:
        """Re-reads ``template_*`` crops after an offline labeling batch."""
        self.labeled_templates = self._load_unit_templates()
        return self.labeled_templates

    def label_unit_crop(self, crop_image: np.ndarray, unit_name: str, provenance: Optional[dict] = None) -> Path:
        """Saves a labeled template crop to enhance unit detection."""
        slug = _safe_segment(unit_slug(unit_name), "unknown")
        target_folder = self.dirs["units"] / slug
        target_folder.mkdir(parents=True, exist_ok=True)
        ts = int(time.time() * 1000)
        path = _unique_path(target_folder / f"template_{ts}.png")
        if not write_image_safe(path, crop_image):
            raise IOError(f"Could not save template: {path}")
        sidecar = path.with_suffix(".json")
        try:
            sidecar.write_text(json.dumps({**(provenance or {}), "label": slug,
                "label_source": "manual", "verified": True, "timestamp": time.time()}, ensure_ascii=False), encoding="utf-8")
        except Exception:
            # A template without its provenance sidecar would still be picked up
            # by training, so remove the image instead of leaving unprovenanced art.
            for leftover in (sidecar, path):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not roll back unprovenanced template %s", leftover)
            raise

        # Update in-memory templates keyed consistently by canonical unit_slug
        if slug not in self.labeled_templates:
            self.labeled_templates[slug] = []
        self.labeled_templates[slug].append(crop_image)

        logger.info(f"Added custom unit template for '{slug}' -> {path}")
        return path

    def save_real_sample(
        self,
        category: str,
        image: np.ndarray,
        provenance: Dict[str, Any],
    ) -> Path:
        """
        Saves real game sample into dataset/real_samples/<category>/ with provenance metadata.
        Categories: occupied_cells, empty_cells, labeled_cells, actions, mana, wave, board_states
        """
        safe_cat = _safe_segment(category, "misc")
        target_dir = self.real_dirs.get(category, self.real_samples_dir / safe_cat)
        target_dir.mkdir(parents=True, exist_ok=True)
        ts = int(provenance.get("timestamp", time.time() * 1000))
        safe_cell = _safe_segment(provenance.get("cell", "c"), "c")
        img_path = _unique_path(target_dir / f"sample_{ts}_{safe_cell}.png")
        if not write_image_safe(img_path, image):
            raise IOError(f"Could not save real sample: {img_path}")

        # Save metadata provenance sidecar
        meta_path = img_path.with_suffix(".json")
        provenance_record = dict(provenance)
        provenance_record["image_file"] = img_path.name
        provenance_record["saved_at"] = time.time()
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(provenance_record, f, indent=2)

        return img_path

    def split_real_dataset(
        self,
        samples: List[Dict[str, Any]],
        train_ratio: float = 0.70,
        val_ratio: float = 0.15,
        test_ratio: float = 0.15,
        group_key: str = "match_id",
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Splits real dataset into 70% train, 15% val, 15% test.
        Grouped by match_id / session / event to strictly prevent temporal leakage across adjacent frames (Phase 17).
        """
        import random
        groups: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
        for s in samples:
            grp = str(s.get(group_key) or s.get("session_id") or "default_group")
            groups[grp].append(s)

        sorted_groups = sorted(groups.keys())
        rng = random.Random(42)
        rng.shuffle(sorted_groups)

        total_samples = len(samples)
        train_target = int(total_samples * train_ratio)
        val_target = int(total_samples * val_ratio)

        train_split: List[Dict[str, Any]] = []
        val_split: List[Dict[str, Any]] = []
        test_split: List[Dict[str, Any]] = []

        curr_train = 0
        curr_val = 0

        for grp in sorted_groups:
            grp_items = groups[grp]
            if curr_train + len(grp_items) <= train_target or (not train_split and curr_train == 0):
                train_split.extend(grp_items)
                curr_train += len(grp_items)
            elif curr_val + len(grp_items) <= val_target or (not val_split and curr_val == 0):
                val_split.extend(grp_items)
                curr_val += len(grp_items)
            else:
                test_split.extend(grp_items)

        if not test_split and len(train_split) > 2:
            test_split.append(train_split.pop())
        if not val_split and len(train_split) > 2:
            val_split.append(train_split.pop())

        return {
            "train": train_split,
            "val": val_split,
            "test": test_split,
        }

    def _load_unit_templates(self) -> Dict[str, List[np.ndarray]]:
        """Loads all labeled templates from dataset/units/*/."""
        templates: Dict[str, List[np.ndarray]] = {}
        units_dir = self.dirs["units"]
        if not units_dir.exists():
            return templates

        user_photos_board = Path.home() / "OneDrive" / "Desktop" / "RushRoyale_AI_Photos" / "board"

        for sub in units_dir.iterdir():
            if sub.is_dir() and sub.name.lower() not in ("empty", "unknown"):
                unit_key = unit_slug(sub.name)
                templates.setdefault(unit_key, [])

                # 1. Load from dataset/units/<unit>/
                for img_file in sub.iterdir():
                    if (
                        img_file.is_file()
                        and img_file.name.startswith("template_")
                        and img_file.suffix.lower() in (".png", ".jpg", ".jpeg")
                        and not img_file.name.endswith(".json")
                    ):
                        img = read_image_safe(img_file)
                        if img is not None and img.size > 0:
                            templates[unit_key].append(img)

                # 2. Also load from user's live photos folder if present
                if user_photos_board and user_photos_board.resolve() != units_dir.resolve():
                    u_live = user_photos_board / sub.name.lower()
                    if u_live.exists():
                        # User collections may be grouped by capture session (for
                        # example board/clock/captures).  Include all nested board
                        # crops, but never read sidecar metadata as an image.
                        for img_file in u_live.rglob("*"):
                            if img_file.is_file() and img_file.suffix.lower() in (".png", ".jpg", ".jpeg"):
                                img = read_image_safe(img_file)
                                if img is not None and img.size > 0:
                                    templates[unit_key].append(img)

        return templates
