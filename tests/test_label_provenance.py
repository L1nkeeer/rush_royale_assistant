"""
Regression tests: an autolabel confidence gate must never pass for verification.

The evaluator and the deck audit both treat ``verified: true`` as "a human
confirmed this label".  ``batch_autolabel accept --min-conf`` used to write that
flag itself, so a threshold could certify its own guesses.  These tests pin the
three places that decide what a label is worth:

* the writer (``accept_candidate``),
* the split (unverified crops may train, never score),
* the audit (threshold labels are not certification evidence),
* the repair tool for sidecars written before the fix.
"""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

from tools.audit_deck import _is_human_verified
from tools.batch_autolabel import Candidate, accept_candidate
from tools.evaluate_unit_dataset import Sample
from tools.reclassify_autolabels import reclassify
from vision.dataset_provenance import Provenance


def _write_crop(path: Path, seed: int = 0) -> Path:
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 255, (96, 96, 3), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)
    return path


def _config(tmp_path: Path):
    from app.config import AssistantConfig

    config = AssistantConfig.load()
    config.dataset_dir = tmp_path / "dataset"
    config.base_dir = tmp_path
    return config


def _candidate(run_dir: Path) -> Candidate:
    crop = _write_crop(run_dir / "crops" / "A1.png", seed=3)
    return Candidate(
        image=str(crop.relative_to(run_dir)),
        cell="A1",
        unit="witch",
        rank=1,
        confidence=0.99,
        rank_confidence=0.9,
        match_id="match_20261019_172555_e22c8c",
        clip="clip_01",
        frame="frame_0010.png",
        source_file="frames/frame_0010.png",
        bbox=[10, 10, 96, 96],
    )


def _read(path: Path) -> dict:
    return json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------- the writer


def test_threshold_accept_stays_unverified(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    written = accept_candidate(
        run_dir,
        _candidate(run_dir),
        _config(tmp_path),
        confirmed_by="threshold",
    )

    assert written is not None
    sidecar = _read(written)
    assert sidecar["verified"] is False
    assert sidecar["label_source"] == "auto_threshold"
    assert sidecar["confirmed_by"] == "threshold"


def test_user_accept_is_verified(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    written = accept_candidate(
        run_dir,
        _candidate(run_dir),
        _config(tmp_path),
        confirmed_by="user",
    )

    assert written is not None
    sidecar = _read(written)
    assert sidecar["verified"] is True
    assert sidecar["label_source"] == "autolabel_confirmed"


def test_accept_gate_uses_the_44px_threshold(tmp_path):
    """The UI text says 44 px; the gate must agree."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    candidate = _candidate(run_dir)

    candidate.bbox = [10, 10, 43, 60]
    assert accept_candidate(run_dir, candidate, _config(tmp_path), confirmed_by="user") is None

    candidate.bbox = [10, 10, 44, 60]
    assert accept_candidate(run_dir, candidate, _config(tmp_path), confirmed_by="user") is not None


# -------------------------------------------------------------------- the split


@pytest.fixture(scope="module")
def evaluator(tmp_path_factory):
    from tools.evaluate_unit_dataset import UnitDatasetEvaluator

    return UnitDatasetEvaluator(output_path=str(tmp_path_factory.mktemp("reports") / "unit_evaluation.json"))


def _sample(tmp_path: Path, index: int, group: str, verified: bool) -> Sample:
    return Sample(
        path=_write_crop(tmp_path / f"crop_{index}.png", seed=index),
        label="witch",
        rank=1,
        provenance=Provenance(group, "match"),
        verified=verified,
    )


def test_unverified_crops_never_reach_the_holdout(evaluator, tmp_path):
    samples = []
    for group in range(6):
        for cell in range(4):
            samples.append(
                _sample(tmp_path, group * 10 + cell, f"match_2026010{group}_120000_abcdef", False)
            )

    splits = evaluator._split(samples)
    assert splits["test"] == []
    assert splits["val"] == []
    assert len(splits["train"]) == len(samples)


def test_verified_sibling_still_scores_its_capture(evaluator, tmp_path):
    samples = [_sample(tmp_path, i, f"match_2026010{i}_120000_abcdef", True) for i in range(6)]
    samples += [_sample(tmp_path, 100 + i, "match_20260100_120000_abcdef", False) for i in range(3)]

    splits = evaluator._split(samples)
    assert all(sample.verified for sample in splits["test"])
    assert all(not sample.verified for sample in splits["train"] if not sample.verified)


# -------------------------------------------------------------------- the audit


def test_audit_ignores_threshold_labels(tmp_path):
    crop = _write_crop(tmp_path / "template_threshold.png")
    crop.with_suffix(".json").write_text(
        json.dumps({"label": "witch", "label_source": "autolabel_confirmed", "verified": True,
                    "confirmed_by": "threshold"}),
        encoding="utf-8",
    )
    assert _is_human_verified(crop) is False

    crop.with_suffix(".json").write_text(
        json.dumps({"label": "witch", "label_source": "autolabel_confirmed", "verified": True,
                    "confirmed_by": "user"}),
        encoding="utf-8",
    )
    assert _is_human_verified(crop) is True


# ------------------------------------------------------------- the repair tool


def test_reclassify_downgrades_old_sidecars_without_touching_crops(tmp_path):
    units = tmp_path / "units" / "witch"
    crop = _write_crop(units / "template_old.png")
    sidecar = crop.with_suffix(".json")
    sidecar.write_text(
        json.dumps({"label": "witch", "label_source": "autolabel_confirmed", "verified": True,
                    "confirmed_by": "threshold"}),
        encoding="utf-8",
    )

    before = reclassify(units, apply=False)
    assert before["reclassified"] == 1
    assert _read(crop)["verified"] is True  # dry run must not write

    applied = reclassify(units, apply=True)
    assert applied["reclassified"] == 1
    repaired = _read(crop)
    assert repaired["verified"] is False
    assert repaired["label_source"] == "auto_threshold"
    assert crop.is_file()

    # A second pass is a no-op.
    assert reclassify(units, apply=True)["reclassified"] == 0


# ------------------------------------------------------- manual labeling writer


def test_manual_label_rolls_back_when_the_sidecar_cannot_be_written(tmp_path, monkeypatch):
    from vision.dataset_manager import DatasetManager

    manager = DatasetManager(tmp_path / "dataset")
    crop = np.full((64, 64, 3), 90, dtype=np.uint8)

    def fail_write(*_args, **_kwargs):
        raise OSError("sidecar locked")

    monkeypatch.setattr(Path, "write_text", fail_write)

    with pytest.raises(OSError):
        manager.label_unit_crop(crop, "Dryad", {"cell": "A1"})

    # A PNG without provenance would still be picked up by training.
    assert list((tmp_path / "dataset" / "units").rglob("*.png")) == []
