"""
Tests for Real Dataset Structure and Non-Leaking Group Split (Phase 17 / Section 9).
Verifies:
1. dataset/real_samples/ structure created with all required subdirectories.
2. save_real_sample saves image and provenance metadata.
3. split_real_dataset groups by match/session/event without temporal leakage across train/val/test.
"""

import json
from pathlib import Path
import numpy as np
import pytest

from vision.dataset_manager import DatasetManager


def test_real_samples_directory_structure(tmp_path):
    dm = DatasetManager(tmp_path)
    expected_dirs = [
        "occupied_cells",
        "empty_cells",
        "labeled_cells",
        "actions",
        "mana",
        "wave",
        "board_states",
    ]
    for d in expected_dirs:
        assert (dm.real_samples_dir / d).exists()
        assert (dm.real_samples_dir / d).is_dir()


def test_save_real_sample_with_provenance(tmp_path):
    dm = DatasetManager(tmp_path)
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    provenance = {
        "match_id": "match_test_01",
        "session_id": "sess_01",
        "timestamp": 1700000000000,
        "frame_id": 42,
        "cell": "B3",
        "label": "Inquisitor",
        "capture_backend": "DXGI",
        "calibration_id": "calib_default",
    }
    saved_path = dm.save_real_sample("occupied_cells", img, provenance)
    assert saved_path.exists()

    meta_path = saved_path.with_suffix(".json")
    assert meta_path.exists()
    with open(meta_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        assert data["match_id"] == "match_test_01"
        assert data["cell"] == "B3"
        assert data["label"] == "Inquisitor"
        assert data["capture_backend"] == "DXGI"


def test_dataset_split_no_temporal_leakage(tmp_path):
    dm = DatasetManager(tmp_path)
    samples = []
    # Create samples across 10 distinct matches (10 frames each)
    for m_idx in range(10):
        match_id = f"match_{m_idx:02d}"
        for f_idx in range(10):
            samples.append({
                "match_id": match_id,
                "frame_id": f_idx,
                "timestamp": m_idx * 1000 + f_idx,
                "cell": "A1",
            })

    splits = dm.split_real_dataset(samples, train_ratio=0.70, val_ratio=0.15, test_ratio=0.15, group_key="match_id")

    assert "train" in splits
    assert "val" in splits
    assert "test" in splits

    train_matches = {s["match_id"] for s in splits["train"]}
    val_matches = {s["match_id"] for s in splits["val"]}
    test_matches = {s["match_id"] for s in splits["test"]}

    # CRITICAL: No match_id appears in more than one split! (Strict zero temporal leakage)
    assert len(train_matches.intersection(val_matches)) == 0
    assert len(train_matches.intersection(test_matches)) == 0
    assert len(val_matches.intersection(test_matches)) == 0

    total_split_items = len(splits["train"]) + len(splits["val"]) + len(splits["test"])
    assert total_split_items == len(samples)
