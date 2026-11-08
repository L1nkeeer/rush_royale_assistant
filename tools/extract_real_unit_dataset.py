"""
Real Unit Dataset Extraction & Manifest Tool.
Implements Section 6, 7, and 8 of the MASTER SPECIFICATION.

Extracts real-game unit crops from:
1. Verified player actions (merge, summon) with paired before/after full screenshots
2. Live match manifests (dataset/manifest_*.json)
3. Existing dataset/units crops

Stores samples under dataset/units/<unit_slug>/ and dataset/units/empty/
Saves dataset/real_samples/units_manifest.json with complete match provenance.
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

from vision.calibration import CalibrationSystem


class RealUnitDatasetExtractor:
    def __init__(
        self,
        actions_dir: str = "dataset/real_samples/actions",
        manifests_pattern: str = "dataset/manifest_*.json",
        units_dir: str = "dataset/units",
        output_manifest: str = "dataset/real_samples/units_manifest.json",
    ):
        self.actions_dir = PROJECT_ROOT / actions_dir
        self.manifests_pattern = str(PROJECT_ROOT / manifests_pattern)
        self.units_dir = PROJECT_ROOT / units_dir
        self.output_manifest = PROJECT_ROOT / output_manifest
        self.calib = CalibrationSystem()
        self.units_dir.mkdir(parents=True, exist_ok=True)

    def extract_all(self) -> Dict[str, Any]:
        """Harvests real unit crops across all actions and manifests."""
        samples: List[Dict[str, Any]] = []
        unit_counts: Dict[str, int] = collections.defaultdict(int)

        # 1. Harvest from action JSONs (merge & summon)
        action_files = sorted(glob.glob(str(self.actions_dir / "*/*.json")))
        print(f"Found {len(action_files)} action JSON records.")

        for af in action_files:
            try:
                with open(af, "r", encoding="utf-8") as f:
                    act_data = json.load(f)
            except Exception:
                continue

            match_id = act_data.get("match_id", "unknown_match")
            unit = act_data.get("unit_type")
            action_type = act_data.get("action")
            s_bef_path = act_data.get("screenshot_before")
            s_aft_path = act_data.get("screenshot_after")
            target_cell = act_data.get("target_cell")
            source_cell = act_data.get("source_cell")
            rank_bef = act_data.get("rank_before", 1)
            rank_aft = act_data.get("rank_after", 1)

            if not unit or unit in ("UNKNOWN", "None", ""):
                continue

            # Keep only characters that are safe on Windows.  The old slug
            # only stripped "_" and "-", so a corrupted/hand-edited label like
            # "../../foo" wrote PNGs outside dataset/units.
            unit_slug = "".join(ch for ch in unit.lower() if ch.isalnum())
            if not unit_slug:
                continue
            target_dir = (self.units_dir / unit_slug).resolve()
            if self.units_dir.resolve() not in target_dir.parents:
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            empty_dir = self.units_dir / "empty"
            empty_dir.mkdir(parents=True, exist_ok=True)
            safe_cell = "".join(ch for ch in str(target_cell or "") if ch.isalnum())
            safe_source = "".join(ch for ch in str(source_cell or "") if ch.isalnum())

            # Extract from after screenshot for target cell (where unit is confirmed present)
            if s_aft_path and os.path.exists(s_aft_path) and target_cell:
                frame = cv2.imread(s_aft_path)
                if frame is not None:
                    cell_crop = self._crop_cell(frame, target_cell)
                    if cell_crop is not None and cell_crop.size > 0:
                        stem = Path(s_aft_path).stem
                        fname = f"{match_id}_{stem}_{safe_cell}_{unit_slug}_R{rank_aft}.png"
                        out_p = target_dir / fname
                        cv2.imwrite(str(out_p), cell_crop)

                        samples.append({
                            "path": str(out_p.relative_to(PROJECT_ROOT)),
                            "filename": fname,
                            "unit": unit,
                            "unit_slug": unit_slug,
                            "cell": target_cell,
                            "rank": rank_aft,
                            "match_id": match_id,
                            "source": f"ACTION_{action_type}_AFTER",
                        })
                        unit_counts[unit_slug] += 1

            # Extract empty cell from before screenshot of summon target
            if action_type == "SUMMON" and s_bef_path and os.path.exists(s_bef_path) and target_cell:
                frame = cv2.imread(s_bef_path)
                if frame is not None:
                    cell_crop = self._crop_cell(frame, target_cell)
                    if cell_crop is not None and cell_crop.size > 0:
                        stem = Path(s_bef_path).stem
                        fname = f"{match_id}_{stem}_{safe_cell}_empty.png"
                        out_p = empty_dir / fname
                        cv2.imwrite(str(out_p), cell_crop)

                        samples.append({
                            "path": str(out_p.relative_to(PROJECT_ROOT)),
                            "filename": fname,
                            "unit": "EMPTY",
                            "unit_slug": "empty",
                            "cell": target_cell,
                            "rank": 0,
                            "match_id": match_id,
                            "source": "ACTION_SUMMON_BEFORE_EMPTY",
                        })
                        unit_counts["empty"] += 1

            # Extract unit from before screenshot of merge source
            if action_type == "MERGE" and s_bef_path and os.path.exists(s_bef_path) and source_cell:
                frame = cv2.imread(s_bef_path)
                if frame is not None:
                    cell_crop = self._crop_cell(frame, source_cell)
                    if cell_crop is not None and cell_crop.size > 0:
                        stem = Path(s_bef_path).stem
                        fname = f"{match_id}_{stem}_{safe_source}_{unit_slug}_R{rank_bef}.png"
                        out_p = target_dir / fname
                        cv2.imwrite(str(out_p), cell_crop)

                        samples.append({
                            "path": str(out_p.relative_to(PROJECT_ROOT)),
                            "filename": fname,
                            "unit": unit,
                            "unit_slug": unit_slug,
                            "cell": source_cell,
                            "rank": rank_bef,
                            "match_id": match_id,
                            "source": "ACTION_MERGE_BEFORE_SOURCE",
                        })
                        unit_counts[unit_slug] += 1

        # 2. Harvest from manifests (dataset/manifest_*.json)
        manifest_files = sorted(glob.glob(self.manifests_pattern))
        print(f"Found {len(manifest_files)} manifest JSON files.")

        for mf in manifest_files:
            try:
                with open(mf, "r", encoding="utf-8") as f:
                    cells_data = json.load(f)
            except Exception:
                continue

            mf_stem = Path(mf).stem
            match_id = f"manifest_{mf_stem.replace('manifest_', '')}"

            for c_entry in cells_data:
                unit = c_entry.get("unit_type")
                if not unit or unit == "UNKNOWN":
                    continue

                crop_rel = c_entry.get("crop_path")
                if not crop_rel:
                    continue

                crop_path = PROJECT_ROOT / "dataset" / crop_rel
                if not crop_path.exists():
                    continue

                unit_slug = unit.lower().replace("_", "").replace("-", "")
                cell_name = c_entry.get("cell", "XX")
                rank = c_entry.get("rank", 0)

                samples.append({
                    "path": str(crop_path.relative_to(PROJECT_ROOT)),
                    "filename": crop_path.name,
                    "unit": unit,
                    "unit_slug": unit_slug,
                    "cell": cell_name,
                    "rank": rank,
                    "match_id": match_id,
                    "source": "MANIFEST_CELL",
                })
                unit_counts[unit_slug] += 1

        # 3. Include existing files in dataset/units
        for udir in self.units_dir.iterdir():
            if not udir.is_dir():
                continue
            slug = udir.name.lower()
            if slug == "unknown":
                continue
            for img_p in udir.glob("*.png"):
                fname = img_p.name
                # Check if already added
                if any(s["filename"] == fname for s in samples):
                    continue
                match_id = "legacy_match"
                if fname.startswith("match_"):
                    parts = fname.split("_")
                    if len(parts) >= 4:
                        match_id = f"{parts[0]}_{parts[1]}_{parts[2]}_{parts[3]}"

                samples.append({
                    "path": str(img_p.relative_to(PROJECT_ROOT)),
                    "filename": fname,
                    "unit": slug.title(),
                    "unit_slug": slug,
                    "cell": "A1",
                    "rank": 1 if slug != "empty" else 0,
                    "match_id": match_id,
                    "source": "DATASET_UNITS_EXISTING",
                })
                unit_counts[slug] += 1

        # Save manifest
        with open(self.output_manifest, "w", encoding="utf-8") as f:
            json.dump({
                "extracted_at": time.time(),
                "total_samples": len(samples),
                "unit_counts": dict(unit_counts),
                "samples": samples,
            }, f, indent=2)

        print(f"Unit extraction completed: {len(samples)} total samples.")
        print("Sample counts per unit:")
        for u, count in sorted(unit_counts.items(), key=lambda x: -x[1]):
            print(f"  {u}: {count}")

        return {
            "total_samples": len(samples),
            "unit_counts": dict(unit_counts),
            "manifest_path": str(self.output_manifest),
        }

    def _crop_cell(self, frame: np.ndarray, cell_label: str) -> Optional[np.ndarray]:
        """Crops a specific board cell (e.g. A1, B3, C5) from a full frame."""
        if frame is None or len(cell_label) < 2:
            return None

        vx, vy, vw, vh = self.calib.detect_game_viewport(frame)
        viewport = frame[vy : vy + vh, vx : vx + vw]
        rois = self.calib.get_cell_rois(vw, vh)

        row_idx = ord(cell_label[0].upper()) - ord("A")
        try:
            col_idx = int(cell_label[1:]) - 1
        except ValueError:
            return None

        for r, c, cx, cy, cw, ch in rois:
            if r == row_idx and c == col_idx:
                crop = viewport[cy : cy + ch, cx : cx + cw]
                return crop
        return None


if __name__ == "__main__":
    extractor = RealUnitDatasetExtractor()
    res = extractor.extract_all()
    print("Result:", res)
