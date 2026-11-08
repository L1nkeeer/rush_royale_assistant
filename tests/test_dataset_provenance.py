"""
Tests for capture provenance resolution and leakage-safe evaluation splits.

Regression target: ``units_manifest.json`` labels 282 of 286 crops as one
``legacy_match`` bucket, so the old evaluator scored crops whose own frame was
also in the training templates.  Provenance must be rebuilt from sidecars and
capture batches, and no capture may straddle the split boundary.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from vision.dataset_provenance import (
    Provenance,
    ProvenanceResolver,
    dhash,
    hamming,
    read_sidecar,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _write_unit_crop(path: Path, seed: int) -> Path:
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 255, (80, 80, 3), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)
    return path


def _write_sidecar(image_path: Path, **fields) -> None:
    image_path.with_suffix(".json").write_text(json.dumps(fields), encoding="utf-8")


# --------------------------------------------------------------------- hashing


def test_dhash_is_stable_and_discriminating(tmp_path):
    image = np.random.default_rng(1).integers(0, 255, (80, 80, 3), dtype=np.uint8)
    assert dhash(image) == dhash(image.copy())
    assert hamming(dhash(image), dhash(image)) == 0

    noisy = image.copy()
    noisy[0, 0] = 255 - noisy[0, 0]
    assert hamming(dhash(image), dhash(noisy)) <= 2

    other = np.random.default_rng(2).integers(0, 255, (80, 80, 3), dtype=np.uint8)
    assert hamming(dhash(image), dhash(other)) > 3


def test_dhash_handles_empty_input():
    assert dhash(None) is None
    assert dhash(np.zeros((0, 0, 3), dtype=np.uint8)) is None


# ------------------------------------------------------------------- resolving


def test_real_match_id_is_certifiable(tmp_path):
    crop = _write_unit_crop(tmp_path / "units" / "witch" / "template_a.png", 1)
    _write_sidecar(crop, match_id="match_20261019_172555_e22c8c", label_source="manual", verified=True)

    provenance = ProvenanceResolver().resolve(crop)
    assert provenance.kind == "match"
    assert provenance.group_id == "match_20261019_172555_e22c8c"
    assert provenance.certifiable


def test_live_session_id_is_certifiable(tmp_path):
    crop = _write_unit_crop(tmp_path / "units" / "clock" / "template_b.png", 2)
    _write_sidecar(crop, match_id="manifest_1789424012495")

    provenance = ProvenanceResolver().resolve(crop)
    assert provenance.kind == "session"
    assert provenance.certifiable


def test_hand_sorted_photo_folder_is_pool(tmp_path):
    crop = _write_unit_crop(tmp_path / "units" / "shaman" / "template_imported.png", 3)
    _write_sidecar(
        crop,
        match_id="desktop_import",
        source_file=str(tmp_path / "board" / "shaman" / "r3_01.png"),
    )

    provenance = ProvenanceResolver().resolve(crop)
    assert provenance.kind == "pool"
    assert not provenance.certifiable


def test_missing_sidecar_is_pool(tmp_path):
    crop = _write_unit_crop(tmp_path / "units" / "empty" / "template_game_01.png", 4)
    assert ProvenanceResolver().resolve(crop).kind == "pool"


def test_frame_is_recovered_from_capture_batch_by_content(tmp_path):
    """A reviewed crop is exported to a per-unit folder, losing its batch folder."""
    review = tmp_path / "RushRoyale_AI_Photos" / "Review"
    serial = "1789589825554"
    source_crop = _write_unit_crop(review / serial / "A1__candidate-unknown__rank-1__conf-40.png", 7)
    _write_unit_crop(review / serial / "B2__candidate-unknown__rank-2__conf-90.png", 8)

    crop = _write_unit_crop(tmp_path / "units" / "witch" / "template_review_a1b2c3.png", 7)
    # Export wrote the crop to the per-unit folder, not to the batch folder.
    _write_sidecar(
        crop,
        match_id="review_import",
        source_file=str(review / "witch" / "A1__candidate-unknown__rank-1__conf-40.png"),
    )

    provenance = ProvenanceResolver().resolve(crop)
    assert provenance.kind == "frame"
    assert provenance.group_id == f"frame_{serial}"
    assert provenance.certifiable


# ----------------------------------------------------------------------- split


@pytest.fixture(scope="module")
def evaluator(tmp_path_factory):
    from tools.evaluate_unit_dataset import UnitDatasetEvaluator

    return UnitDatasetEvaluator(output_path=str(tmp_path_factory.mktemp("reports") / "unit_evaluation.json"))


def _sample(tmp_path: Path, index: int, group: str, kind: str) -> "Sample":
    from tools.evaluate_unit_dataset import Sample

    path = _write_unit_crop(tmp_path / f"crop_{index}.png", index)
    return Sample(path=path, label="witch", rank=1, provenance=Provenance(group, kind))


def test_unprovenanced_samples_never_reach_the_test_split(evaluator, tmp_path):
    samples = [_sample(tmp_path, i, f"match_2026010{i}_120000_abcdef", "match") for i in range(6)]
    samples += [_sample(tmp_path, 100 + i, "pool", "pool") for i in range(20)]

    splits = evaluator._split(samples)
    assert all(s.provenance.kind != "pool" for s in splits["test"])
    assert all(s.provenance.kind == "pool" for s in splits["train"] if s.provenance.kind == "pool")
    assert len(splits["test"]) > 0


def test_a_capture_never_straddles_the_split(evaluator, tmp_path):
    samples = []
    for group in range(6):
        for cell in range(4):
            samples.append(_sample(tmp_path, group * 10 + cell, f"match_2026010{group}_120000_abcdef", "match"))

    splits = evaluator._split(samples)
    seen = {}
    for name, items in splits.items():
        for item in items:
            key = item.group_id
            assert seen.setdefault(key, name) == name


def test_holdout_duplicates_are_purged_from_training(evaluator, tmp_path):
    shared = _write_unit_crop(tmp_path / "shared.png", 42)
    from tools.evaluate_unit_dataset import Sample

    duplicate = Sample(
        path=shared,
        label="witch",
        rank=1,
        provenance=Provenance("pool", "pool"),
    )
    holdout = Sample(
        path=shared,
        label="witch",
        rank=1,
        provenance=Provenance("match_20260101_120000_abcdef", "match"),
    )
    other = _sample(tmp_path, 77, "pool", "pool")

    kept, stats = evaluator._purge_holdout_duplicates([duplicate, other], [holdout])
    assert stats["byte_identical"] == 1
    assert duplicate not in kept
    assert other in kept
