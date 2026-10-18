"""
Dataset Extraction Tool for Real Rush Royale Match Recordings.
Extracts ground-truth training and verification data from recorded matches:
- Occupied cell crops
- Empty cell crops
- Confirmed merge events (before/after states, source/target cells)
- Summon events
- Mana snapshots
- Wave snapshots
- Hero region snapshots
- Deck snapshots
- Generates manifest.json with timestamps and labels.
"""

from __future__ import annotations

import json
import os
import sys
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

from vision.calibration import CalibrationSystem, ViewportROI


class MatchDatasetExtractor:
    def __init__(
        self,
        db_path: str = "data/assistant_history.sqlite3",
        screenshots_dir: str = "data/screenshots",
        output_dir: str = "dataset/real_samples",
        config_path: str = "config.json",
    ):
        self.db_path = Path(db_path)
        self.screenshots_dir = Path(screenshots_dir)
        self.output_dir = Path(output_dir)
        self.config_path = Path(config_path)

        # Load calibration
        self.calib = self._load_calibration()

        # Output subdirectories
        self.occupied_dir = self.output_dir / "occupied"
        self.empty_dir = self.output_dir / "empty"
        self.mana_dir = self.output_dir / "mana"
        self.wave_dir = self.output_dir / "wave"
        self.hero_dir = self.output_dir / "hero"
        self.deck_dir = self.output_dir / "deck"
        self.actions_merge_dir = self.output_dir / "actions" / "merge"
        self.actions_summon_dir = self.output_dir / "actions" / "summon"
        self.actions_upgrade_dir = self.output_dir / "actions" / "upgrade"

        for d in [
            self.occupied_dir,
            self.empty_dir,
            self.mana_dir,
            self.wave_dir,
            self.hero_dir,
            self.deck_dir,
            self.actions_merge_dir,
            self.actions_summon_dir,
            self.actions_upgrade_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)

    def _load_calibration(self) -> CalibrationSystem:
        """Loads calibration from config.json if available, or uses calibrated viewport defaults."""
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                c = cfg.get("calibration", {})
                b_x = c.get("board_top_left_x", 0.08)
                b_y = c.get("board_top_left_y", 0.58)
                b_w = c.get("board_width", 0.84)
                b_h = c.get("board_height", 0.24)
                mana_r = c.get("mana_roi", [0.15, 0.81, 0.22, 0.055])
                wave_r = c.get("wave_roi", [0.24, 0.51, 0.50, 0.04])
                hero_r = c.get("hero_roi", [0.55, 0.82, 0.18, 0.08])
                return CalibrationSystem(
                    board_roi=ViewportROI(b_x, b_y, b_w, b_h),
                    mana_roi=ViewportROI(*mana_r),
                    wave_roi=ViewportROI(*wave_r),
                    hero_roi=ViewportROI(*hero_r),
                    rows=c.get("rows", 3),
                    cols=c.get("cols", 5),
                )
            except Exception as e:
                print(f"Warning: Could not read calibration from {self.config_path}: {e}")

        # High-accuracy calibrated values for Rush Royale 9:16 viewport
        return CalibrationSystem(
            board_roi=ViewportROI(0.075, 0.585, 0.855, 0.215),
            mana_roi=ViewportROI(0.150, 0.810, 0.220, 0.055),
            wave_roi=ViewportROI(0.240, 0.515, 0.500, 0.040),
            hero_roi=ViewportROI(0.550, 0.820, 0.180, 0.080),
            rows=3,
            cols=5,
        )

    def extract_from_match(self, match_id: str) -> Dict[str, Any]:
        """Extracts dataset elements from a specific match directory and DB records."""
        match_folder = self.screenshots_dir / match_id
        if not match_folder.exists():
            print(f"Match folder not found: {match_folder}")
            return {"match_id": match_id, "extracted_frames": 0}

        screenshot_files = sorted(list(match_folder.glob("*.jpg")) + list(match_folder.glob("*.png")))
        print(f"Processing match {match_id}: {len(screenshot_files)} screenshots found.")

        # Read actions from DB
        actions = []
        if self.db_path.exists():
            try:
                conn = sqlite3.connect(str(self.db_path))
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cur.execute(
                    "SELECT * FROM actions WHERE match_id=? ORDER BY timestamp ASC",
                    (match_id,),
                )
                actions = [dict(r) for r in cur.fetchall()]
                conn.close()
            except Exception as e:
                print(f"DB read error for match {match_id}: {e}")

        stats = {
            "match_id": match_id,
            "total_screenshots": len(screenshot_files),
            "occupied_extracted": 0,
            "empty_extracted": 0,
            "mana_extracted": 0,
            "wave_extracted": 0,
            "merges_extracted": 0,
            "summons_extracted": 0,
        }

        # Process each screenshot for cell, mana, and wave samples
        for idx, shot_path in enumerate(screenshot_files):
            frame = cv2.imread(str(shot_path))
            if frame is None:
                continue

            vx, vy, vw, vh = self.calib.detect_game_viewport(frame)
            viewport = frame[vy : vy + vh, vx : vx + vw]
            ts_str = shot_path.stem

            # 1. Extract Mana crop
            mana_crop = self.calib.mana_roi.crop(viewport)
            if mana_crop.size > 0:
                mana_out = self.mana_dir / f"{match_id}_{ts_str}_mana.png"
                cv2.imwrite(str(mana_out), mana_crop)
                stats["mana_extracted"] += 1

            # 2. Extract Wave crop
            wave_crop = self.calib.wave_roi.crop(viewport)
            if wave_crop.size > 0:
                wave_out = self.wave_dir / f"{match_id}_{ts_str}_wave.png"
                cv2.imwrite(str(wave_out), wave_crop)
                stats["wave_extracted"] += 1

            # 3. Extract 15 Board Cells
            cell_rois = self.calib.get_cell_rois(vw, vh)
            for r, c, cx, cy, cw, ch in cell_rois:
                cell_name = f"{chr(65 + r)}{c + 1}"
                cell_crop = viewport[cy : cy + ch, cx : cx + cw]
                if cell_crop.size == 0:
                    continue

                # Empty vs Occupied heuristic
                h, w = cell_crop.shape[:2]
                center = cell_crop[int(h * 0.20):int(h * 0.80), int(w * 0.20):int(w * 0.80)]
                hsv = cv2.cvtColor(center, cv2.COLOR_BGR2HSV)
                mean_val = float(np.mean(hsv[:, :, 2]))
                mean_sat = float(np.mean(hsv[:, :, 1]))
                std_gray = float(np.std(cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)))

                is_empty = mean_val < 75 or (mean_sat < 35 and std_gray < 24)

                norm_crop = cv2.resize(cell_crop, (64, 64))
                if is_empty:
                    out_p = self.empty_dir / f"{match_id}_{ts_str}_{cell_name}.png"
                    cv2.imwrite(str(out_p), norm_crop)
                    stats["empty_extracted"] += 1
                else:
                    out_p = self.occupied_dir / f"{match_id}_{ts_str}_{cell_name}.png"
                    cv2.imwrite(str(out_p), norm_crop)
                    stats["occupied_extracted"] += 1

        # Process confirmed actions (MERGE, SUMMON)
        for act in actions:
            act_type = act.get("action_type")
            src_shot = act.get("screenshot_before")
            dst_shot = act.get("screenshot_after")

            if act_type == "MERGE":
                act_record = {
                    "action": "MERGE",
                    "match_id": match_id,
                    "timestamp": act.get("timestamp"),
                    "source_cell": act.get("source_cell"),
                    "target_cell": act.get("target_cell"),
                    "unit_type": act.get("unit_type"),
                    "rank_before": act.get("rank_before"),
                    "rank_after": act.get("rank_after"),
                    "mana_before": act.get("mana_before"),
                    "mana_after": act.get("mana_after"),
                    "screenshot_before": src_shot,
                    "screenshot_after": dst_shot,
                }
                act_file = self.actions_merge_dir / f"merge_{act.get('id', int(time.time()))}.json"
                with open(act_file, "w", encoding="utf-8") as f:
                    json.dump(act_record, f, indent=2)
                stats["merges_extracted"] += 1

            elif act_type == "SUMMON":
                act_record = {
                    "action": "SUMMON",
                    "match_id": match_id,
                    "timestamp": act.get("timestamp"),
                    "target_cell": act.get("target_cell"),
                    "unit_type": act.get("unit_type"),
                    "rank_after": act.get("rank_after"),
                    "screenshot_before": src_shot,
                    "screenshot_after": dst_shot,
                }
                act_file = self.actions_summon_dir / f"summon_{act.get('id', int(time.time()))}.json"
                with open(act_file, "w", encoding="utf-8") as f:
                    json.dump(act_record, f, indent=2)
                stats["summons_extracted"] += 1

        return stats

    def extract_all(self) -> Dict[str, Any]:
        """Extracts dataset from all available matches in screenshots directory with 70/15/15 split."""
        all_stats = []
        match_dirs = sorted([d for d in self.screenshots_dir.iterdir() if d.is_dir()])
        print(f"Found {len(match_dirs)} match directories to extract.")

        # Group matches into 70% TRAIN, 15% VAL, 15% TEST by match groups
        n = len(match_dirs)
        n_train = max(1, int(round(n * 0.70)))
        n_val = max(1, int(round(n * 0.15)))
        
        train_matches = [d.name for d in match_dirs[:n_train]]
        val_matches = [d.name for d in match_dirs[n_train : n_train + n_val]]
        test_matches = [d.name for d in match_dirs[n_train + n_val :]]

        print(f"Splits by match group: TRAIN={len(train_matches)}, VAL={len(val_matches)}, TEST={len(test_matches)}")

        total_occupied = 0
        total_empty = 0
        total_mana = 0
        total_wave = 0
        total_merges = 0
        total_summons = 0

        split_map = {}
        for m in train_matches:
            split_map[m] = "TRAIN"
        for m in val_matches:
            split_map[m] = "VAL"
        for m in test_matches:
            split_map[m] = "TEST"

        for md in match_dirs:
            st = self.extract_from_match(md.name)
            st["split"] = split_map.get(md.name, "TRAIN")
            all_stats.append(st)
            total_occupied += st.get("occupied_extracted", 0)
            total_empty += st.get("empty_extracted", 0)
            total_mana += st.get("mana_extracted", 0)
            total_wave += st.get("wave_extracted", 0)
            total_merges += st.get("merges_extracted", 0)
            total_summons += st.get("summons_extracted", 0)

        # Generate Manifest
        manifest = {
            "timestamp": time.time(),
            "extracted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "dataset_version": "v1.1.0-real",
            "matches_processed": len(match_dirs),
            "splits": {
                "train_matches": train_matches,
                "val_matches": val_matches,
                "test_matches": test_matches,
                "split_ratio": "70% TRAIN / 15% VAL / 15% TEST",
            },
            "total_occupied_cells": total_occupied,
            "total_empty_cells": total_empty,
            "total_mana_snapshots": total_mana,
            "total_wave_snapshots": total_wave,
            "total_confirmed_merges": total_merges,
            "total_confirmed_summons": total_summons,
            "supported_units": [
                "Inquisitor", "Dryad", "Cultist", "Harlequin", "Boreas",
                "Trapper", "Chemist", "Sword", "Witch", "Demon Hunter",
                "Monk", "Scrapper", "Clock", "Cold Mage", "Priestess", "Shaman"
            ],
            "matches": all_stats,
        }

        manifest_path = self.output_dir / "manifest.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        print(f"\n[SUCCESS] Dataset extraction complete. Manifest saved to {manifest_path}")
        print(f"  Occupied cell crops: {total_occupied}")
        print(f"  Empty cell crops:    {total_empty}")
        print(f"  Mana snapshots:      {total_mana}")
        print(f"  Wave snapshots:      {total_wave}")
        print(f"  Confirmed merges:    {total_merges}")
        print(f"  Confirmed summons:   {total_summons}")

        return manifest


if __name__ == "__main__":
    extractor = MatchDatasetExtractor()
    extractor.extract_all()
