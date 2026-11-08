"""Import live review batches into the AUTOLABEL review queue.

``DatasetManager.capture_review_snapshot`` stages live board crops under
``dataset/real_samples/review_candidates/<timestamp>/`` with a
``review_manifest.json`` -- and nothing ever listed them, so the crops sat there
unreviewed.  This converts each pending batch into a run under
``dataset/autolabel/runs/imported_<batch>/`` that the AUTOLABEL window already
knows how to show, confirm and reject.

The importer never guesses a label: the detector's proposal is copied as the
pending value, and the batch's ``match_id`` is preserved so a confirmed crop
stays certifiable.  Batches captured before match ids were recorded import with
an empty ``match_id`` -- still useful for training, but they can never count
towards recognition certification, which needs independent capture provenance.

    python tools/import_review_batches.py --dry-run
    python tools/import_review_batches.py
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from game.units import unit_slug  # noqa: E402
from tools.batch_autolabel import (  # noqa: E402
    CROPS_DIRNAME,
    QUEUE_FILENAME,
    RUNS_DIRNAME,
    Candidate,
    RunSummary,
    save_queue,
)
from vision.dataset_manager import read_image_safe  # noqa: E402

REVIEW_DIRNAME = Path("dataset") / "real_samples" / "review_candidates"


@dataclass
class ImportResult:
    batch: str
    run_dir: Optional[Path]
    candidates: int
    imported: bool
    reason: str = ""


def _load_manifest(batch_dir: Path) -> Optional[Dict[str, Any]]:
    manifest_path = batch_dir / "review_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def import_batch(
    batch_dir: Path,
    run_root: Path,
    dry_run: bool = False,
) -> ImportResult:
    """Turns one review batch into an autolabel run; safe to call twice."""
    batch_dir = Path(batch_dir)
    run_dir = Path(run_root) / f"imported_{batch_dir.name}"

    if (run_dir / QUEUE_FILENAME).is_file():
        return ImportResult(batch_dir.name, run_dir, 0, False, "already imported")

    manifest = _load_manifest(batch_dir)
    if manifest is None:
        return ImportResult(batch_dir.name, None, 0, False, "no review_manifest.json")

    match_id = str(manifest.get("match_id") or "")
    frame_file = str(manifest.get("frame_file") or "")
    created = float(manifest.get("timestamp") or 0) / 1000.0

    candidates: List[Candidate] = []
    for record in manifest.get("cells", []):
        if record.get("reviewed"):
            continue
        image_file = str(record.get("image_file") or "")
        crop_path = batch_dir / image_file
        if not image_file or not crop_path.is_file():
            continue
        image = read_image_safe(crop_path)
        if image is None:
            continue
        height, width = image.shape[:2]

        candidates.append(
            Candidate(
                image=f"{CROPS_DIRNAME}/{image_file}",
                cell=str(record.get("cell") or ""),
                unit=unit_slug(record.get("proposed_unit") or "unknown"),
                rank=int(record.get("proposed_rank") or 0),
                confidence=float(record.get("confidence") or 0.0),
                rank_confidence=0.0,
                # Per-record id wins: a batch could in principle be assembled
                # from several captures.
                match_id=str(record.get("match_id") or match_id),
                clip="review",
                frame=frame_file,
                source_file=str(crop_path),
                # accept_candidate gates on the stored crop size, so measure it
                # instead of trusting the detector's tight bbox.
                bbox=[0, 0, width, height],
            )
        )

    if not candidates:
        return ImportResult(batch_dir.name, run_dir, 0, False, "no pending crops")

    if dry_run:
        return ImportResult(batch_dir.name, run_dir, len(candidates), True, "dry run")

    crops_dir = run_dir / CROPS_DIRNAME
    crops_dir.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        source = batch_dir / Path(candidate.image).name
        shutil.copy2(source, crops_dir / source.name)

    frame_path = batch_dir / frame_file if frame_file else None
    if frame_path is not None and frame_path.is_file():
        shutil.copy2(frame_path, run_dir / frame_path.name)

    summary = RunSummary(
        run_id=run_dir.name,
        created=created or 0.0,
        frames_scanned=1,
        cells_seen=len(candidates),
        staged=len(candidates),
    )
    save_queue(run_dir, summary, candidates)
    return ImportResult(batch_dir.name, run_dir, len(candidates), True, "imported")


def import_batches(
    source: Path = PROJECT_ROOT / REVIEW_DIRNAME,
    run_root: Path = PROJECT_ROOT / RUNS_DIRNAME,
    dry_run: bool = False,
) -> List[ImportResult]:
    source = Path(source)
    if not source.is_dir():
        return []
    results = []
    for batch_dir in sorted(p for p in source.iterdir() if p.is_dir()):
        results.append(import_batch(batch_dir, run_root, dry_run=dry_run))
    return results


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=str(PROJECT_ROOT / REVIEW_DIRNAME))
    parser.add_argument("--runs", default=str(PROJECT_ROOT / RUNS_DIRNAME))
    parser.add_argument("--dry-run", action="store_true", help="report without writing")
    args = parser.parse_args(list(argv) if argv is not None else None)

    results = import_batches(Path(args.source), Path(args.runs), dry_run=args.dry_run)
    imported = [r for r in results if r.imported]
    crops = sum(r.candidates for r in imported)
    for result in results:
        if result.imported:
            print(f"  {result.batch} -> {result.run_dir.name}: {result.candidates} crops")
        elif result.reason != "already imported":
            print(f"  {result.batch}: skipped ({result.reason})")

    prefix = "would import" if args.dry_run else "imported"
    print(f"{prefix} {crops} crops in {len(imported)} of {len(results)} batches")
    if imported and not args.dry_run:
        print("Open the AUTOLABEL window to review them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
