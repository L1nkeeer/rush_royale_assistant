"""
Offline autolabel for recorded Rush Royale frames.

Runs the existing vision stack over the frames the recorder already saved --
``data/screenshots/<match>/replays/<action>/00042.jpg`` and the stills beside
them -- and stages every confident ``cell -> unit -> rank`` reading as a
candidate crop.  Nothing live is touched: no process handle, no injection, no
frame capture.  The input is a folder of jpgs, the output is a queue a human
confirms in **DEBUG -> AUTOLABEL**.

Flow:

1. ``scan``   -- frames -> ``dataset/autolabel/runs/<run_id>/crops/*.png``
                 plus ``queue.json`` with ``status: pending`` entries.
2. ``stats``  -- counters per unit / rank / match.
3. ``accept`` -- pending -> ``dataset/units/<slug>/template_<ts>__al.png`` with
                 a provenance sidecar carrying the real ``match_id``, so
                 ``tools/audit_deck.py`` and ``tools/evaluate_unit_dataset.py``
                 count it as an independent capture.

The GUI (``ui/autolabel_dialog.py``) is a thin skin over ``accept_candidate`` /
``reject_candidate``; the CLI does the same thing headless.

Duplicates are filtered three ways: a per-run dHash index, a persisted index of
crops already inside ``dataset/units``, and a ``(unit, rank)`` change gate per
cell inside one clip.  A 5 second rolling buffer is ~150 near-identical frames;
without those three the queue would be 95% the same tile.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

from app.config import AssistantConfig
from game.units import unit_slug
from vision.calibration import CalibrationSystem
from vision.dataset_manager import read_image_safe, write_image_safe
from vision.dataset_provenance import hamming
from vision.rank_detector import RankDetector
from vision.unit_detector import UnitDetector

logger = logging.getLogger("BatchAutoLabel")

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")
EMPTY_LABELS = {"", "EMPTY", "UNKNOWN", "?", "NONE"}
RUNS_DIRNAME = Path("dataset") / "autolabel" / "runs"
QUEUE_FILENAME = "queue.json"
CROPS_DIRNAME = "crops"
# A crop this close to one already in the dataset adds nothing but a duplicate.
DEDUPE_HAMMING = 3
# Two cell thumbnails this close are the same tile; reuse the last reading.
GATE_HAMMING = 4
# Two downscaled viewports this close are the same board: skip detection entirely.
BOARD_SAME_HAMMING = 2
# The rolling replay buffer is written at 278x480, so clip cells are ~32px while
# stills give ~65-70px.  Anything under this is training poison, not data; 44
# leaves room for a slightly cropped still without letting clip cells through.
MIN_TEMPLATE_PX = 44


def _fast_dhash(image: Optional[np.ndarray], size: int = 8) -> Optional[int]:
    """Same bit layout as ``dataset_provenance.dhash`` without the Python loop.

    That function shifts one bit at a time; at 15 cells per frame it showed up in
    the profile.  ``np.packbits`` is MSB-first over the flattened row-major bits,
    so the integer it yields is identical -- hashes stay comparable with the
    dataset index.
    """
    if image is None or getattr(image, "size", 0) == 0:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = small[:, 1:] > small[:, :-1]
    return int.from_bytes(np.packbits(bits.reshape(-1)).tobytes(), "big")


# --------------------------------------------------------------------------- #
# queue model
# --------------------------------------------------------------------------- #


@dataclass
class Candidate:
    """One staged ``cell -> unit -> rank`` reading waiting for confirmation."""

    image: str  # path relative to the run directory
    cell: str
    unit: str  # canonical slug
    rank: int
    confidence: float
    rank_confidence: float
    match_id: str
    clip: str
    frame: str
    source_file: str
    bbox: List[int] = field(default_factory=list)  # cell box inside the frame
    low_res: bool = False  # crop smaller than MIN_TEMPLATE_PX, e.g. from a clip
    status: str = "pending"  # pending | accepted | rejected
    note: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "Candidate":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class RunSummary:
    run_id: str
    created: float
    frames_scanned: int = 0
    clips_scanned: int = 0
    cells_seen: int = 0
    staged: int = 0
    skipped_duplicate: int = 0
    skipped_low_confidence: int = 0
    skipped_no_rank: int = 0
    skipped_unstable: int = 0
    frames_skipped_identical: int = 0
    errors: List[str] = field(default_factory=list)
    thresholds: Dict[str, float] = field(default_factory=dict)


def default_run_root(config: Optional[AssistantConfig] = None) -> Path:
    base = Path(config.base_dir) if config is not None else PROJECT_ROOT
    return base / RUNS_DIRNAME


def latest_run(run_root: Optional[Path] = None) -> Optional[Path]:
    root = Path(run_root) if run_root else default_run_root()
    if not root.is_dir():
        return None
    runs = sorted((p for p in root.iterdir() if (p / QUEUE_FILENAME).is_file()), key=lambda p: p.name)
    return runs[-1] if runs else None


def load_queue(run_dir: Path) -> Tuple[RunSummary, List[Candidate]]:
    queue_path = Path(run_dir) / QUEUE_FILENAME
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    summary = RunSummary(**{k: v for k, v in data.get("summary", {}).items() if k in RunSummary.__dataclass_fields__})
    candidates = [Candidate.from_dict(c) for c in data.get("candidates", [])]
    return summary, candidates


def save_queue(run_dir: Path, summary: RunSummary, candidates: Sequence[Candidate]) -> Path:
    queue_path = Path(run_dir) / QUEUE_FILENAME
    payload = {
        "run_id": summary.run_id,
        "created": summary.created,
        "summary": asdict(summary),
        "candidates": [c.to_dict() for c in candidates],
    }
    queue_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return queue_path


# --------------------------------------------------------------------------- #
# de-duplication
# --------------------------------------------------------------------------- #


_POPCOUNT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


class HashIndex:
    """dHash index over crops we already own (dataset + current run)."""

    def __init__(self, max_distance: int = DEDUPE_HAMMING):
        self.max_distance = max_distance
        self._hashes: List[int] = []

    def _near(self, hashed: int) -> bool:
        if not self._hashes:
            return False
        # Vectorised popcount: thousands of hashes per crop would crawl in pure
        # Python, and a scan stages thousands of crops.
        packed = np.asarray(self._hashes, dtype=np.uint64)
        xor = packed ^ np.uint64(hashed)
        bytes_view = xor.view(np.uint8).reshape(-1, 8)
        return bool((_POPCOUNT[bytes_view].sum(axis=1) <= self.max_distance).any())

    def add(self, image: np.ndarray) -> bool:
        """Adds the image hash; returns False when a near-identical crop exists."""
        hashed = _fast_dhash(image)
        if hashed is None:
            return True
        if self._near(hashed):
            return False
        self._hashes.append(hashed)
        return True

    def seed_from_dataset(self, units_dir: Path) -> int:
        """Loads hashes of every confirmed template so re-scans stay cheap."""
        if not units_dir.is_dir():
            return 0
        loaded = 0
        for image_path in units_dir.rglob("*.png"):
            image = read_image_safe(image_path)
            hashed = _fast_dhash(image)
            if hashed is None:
                continue
            self._hashes.append(hashed)
            loaded += 1
        logger.info("Dedupe index seeded with %s dataset crops", loaded)
        return loaded


# --------------------------------------------------------------------------- #
# frame discovery
# --------------------------------------------------------------------------- #


def _match_directories(
    screenshots_dir: Path, matches: Optional[Sequence[str]], newest: int = 0
) -> List[Path]:
    if not screenshots_dir.is_dir():
        return []
    all_dirs = sorted(d for d in screenshots_dir.iterdir() if d.is_dir())
    wanted = {m.strip() for m in (matches or []) if m and m.strip() and m != "all"}
    if wanted:
        return [d for d in all_dirs if d.name in wanted]
    if newest and newest > 0:
        return all_dirs[-newest:]
    return all_dirs


def _clip_directories(match_dir: Path) -> List[Path]:
    replays = match_dir / "replays"
    if not replays.is_dir():
        return []
    return sorted(d for d in replays.iterdir() if d.is_dir())


def _frames(folder: Path) -> List[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #


def _build_detectors(config: AssistantConfig, confidence: float) -> Tuple[UnitDetector, RankDetector, CalibrationSystem]:
    calib = CalibrationSystem(board_roi=config.calibration)
    unit_detector = UnitDetector(
        confidence,
        deck_units=list(config.deck_units or []),
        classifier_model=getattr(config, "classifier_model", "unitcnn"),
    )
    # Custom templates the user already confirmed live should win over generic
    # references -- same load path the recorder uses at startup.
    custom: Dict[str, List[np.ndarray]] = {}
    units_dir = Path(config.dataset_dir) / "units"
    if units_dir.is_dir():
        for unit_dir in sorted(p for p in units_dir.iterdir() if p.is_dir()):
            samples = [img for img in (read_image_safe(p) for p in sorted(unit_dir.glob("*.png"))) if img is not None]
            if samples:
                custom[unit_dir.name] = samples
    if custom:
        unit_detector.set_custom_templates(custom)
    return unit_detector, RankDetector(confidence), calib


@dataclass
class _CellMemo:
    """Last unit reading for one cell, reused while the tile pixels stay put."""

    hashed: int
    unit: str
    confidence: float
    reason: str
    bbox: Tuple[int, int, int, int] = (0, 0, 0, 0)


def _scan_frame(
    frame: np.ndarray,
    calib: CalibrationSystem,
    unit_detector: UnitDetector,
    min_confidence: float,
    memo: Dict[str, _CellMemo],
) -> List[Tuple[str, np.ndarray, str, float, str, Tuple[int, int, int, int]]]:
    """Returns ``(cell, crop, slug, conf, skip_reason, bbox)`` per occupied cell.

    Rank is deliberately *not* read here.  ``RankDetector.features`` costs more
    than the unit classifier (Canny + colour stats), and it used to run on every
    occupied cell of every frame even though only the handful of cells that pass
    the stability vote ever become a staged crop.  ``consider`` calls it once, at
    stage time.

    A cell whose pixels barely moved since the last sampled frame also reuses
    the cached reading instead of running template matching + ONNX again.
    """
    vx, vy, vw, vh = calib.detect_game_viewport(frame)
    viewport = frame[vy : vy + vh, vx : vx + vw]
    if viewport.size == 0:
        return []

    rows: List[Tuple[str, np.ndarray, str, float, str, Tuple[int, int, int, int]]] = []
    for row, col, cx, cy, cw, ch in calib.get_cell_rois(vw, vh):
        crop = viewport[cy : cy + ch, cx : cx + cw]
        if crop.size == 0:
            continue

        cell_name = f"{chr(65 + row)}{col + 1}"
        bbox = (vx + cx, vy + cy, cw, ch)
        hashed = _fast_dhash(crop)
        cached = memo.get(cell_name)
        if cached is not None and hashed is not None and hamming(hashed, cached.hashed) <= GATE_HAMMING:
            if cached.unit:
                rows.append((cell_name, crop, cached.unit, cached.confidence, cached.reason, bbox))
            continue

        result = unit_detector.detect_cell(crop, cell_name=cell_name)
        unit = str(result.unit or "").strip()
        if unit.upper() in EMPTY_LABELS:
            memo[cell_name] = _CellMemo(hashed or 0, "", 0.0, "empty", bbox)
            continue

        slug = unit_slug(unit)
        confidence = float(result.confidence)
        reason = "" if confidence >= min_confidence else "low_unit_confidence"

        memo[cell_name] = _CellMemo(hashed or 0, slug, confidence, reason, bbox)
        rows.append((cell_name, crop, slug, confidence, reason, bbox))
    return rows


def scan(
    config: AssistantConfig,
    matches: Optional[Sequence[str]] = None,
    stride: int = 3,
    min_confidence: float = 0.70,
    min_rank_confidence: float = 0.55,
    max_per_cell: int = 20,
    min_votes: int = 2,
    newest: int = 0,
    limit_frames: int = 0,
    include_stills: bool = True,
    include_clips: bool = False,
    run_root: Optional[Path] = None,
    progress: Optional[Callable[[str, int, int], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Tuple[Path, RunSummary]:
    """Scans recorded frames and stages candidates. Returns ``(run_dir, summary)``."""
    stride = max(1, int(stride))
    min_votes = max(1, int(min_votes))
    screenshots_dir = Path(getattr(config, "screenshots_dir", Path(config.base_dir) / "data" / "screenshots"))
    match_dirs = _match_directories(screenshots_dir, matches, newest)
    if not match_dirs:
        raise FileNotFoundError(f"No match folders under {screenshots_dir}")

    root = Path(run_root) if run_root else default_run_root(config)
    run_id = time.strftime("al_%Y%m%d_%H%M%S")
    run_dir = root / run_id
    crops_dir = run_dir / CROPS_DIRNAME
    crops_dir.mkdir(parents=True, exist_ok=True)

    summary = RunSummary(
        run_id=run_id,
        created=time.time(),
        thresholds={
            "min_confidence": min_confidence,
            "min_rank_confidence": min_rank_confidence,
            "stride": stride,
            "max_per_cell": max_per_cell,
            "min_votes": min_votes,
        },
    )

    unit_detector, rank_detector, calib = _build_detectors(config, min_confidence)
    dedupe = HashIndex()
    dedupe.seed_from_dataset(Path(config.dataset_dir) / "units")

    candidates: List[Candidate] = []

    for match_dir in match_dirs:
        if should_stop and should_stop():
            break
        for clip_dir in _clip_and_still_dirs([match_dir], include_stills, include_clips):
            frames = _frames(clip_dir)
            if not frames:
                continue
            summary.clips_scanned += 1
            unit_detector.temporal_history.clear()
            memo: Dict[str, _CellMemo] = {}
            memo_crops: Dict[str, np.ndarray] = {}
            votes: Dict[str, Tuple[str, int]] = {}
            last_seen: Dict[str, Tuple[str, int]] = {}
            per_cell_count: Dict[str, int] = {}
            clip_key = clip_dir.name if clip_dir.name != match_dir.name else "stills"
            deck_slugs = {unit_slug(u) for u in (config.deck_units or [])}
            # Stills are one frame per action, not a video: there is no second
            # frame to vote with, and demanding one silently produced empty
            # queues.  The vote only makes sense inside a dense clip.
            is_stills = clip_dir == match_dir
            votes_required = 1 if is_stills else min_votes

            def consider(
                cell: str,
                crop: Optional[np.ndarray],
                slug: str,
                conf: float,
                reason: str,
                frame_path: Path,
                bbox: Tuple[int, int, int, int],
            ) -> None:
                summary.cells_seen += 1

                if reason:
                    summary.skipped_low_confidence += 1
                    return

                # One-frame flicker is what produced the 72% / 79% junk crops.
                # Inside a clip a reading must survive `min_votes` sampled frames.
                previous_sig, streak = votes.get(cell, ("", 0))
                streak = streak + 1 if previous_sig == slug else 1
                votes[cell] = (slug, streak)
                if streak < votes_required:
                    summary.skipped_unstable += 1
                    return

                if crop is None:
                    summary.skipped_duplicate += 1
                    return

                # Rank is read here and nowhere else: once per candidate, not
                # once per occupied cell per frame.
                rank, rank_conf = rank_detector.detect_rank(crop, is_occupied=True)
                if rank < 1:
                    summary.skipped_no_rank += 1
                    return
                if rank_conf < min_rank_confidence:
                    summary.skipped_low_confidence += 1
                    return

                signature = (slug, rank)
                if last_seen.get(cell) == signature:
                    return
                per_cell_count[cell] = per_cell_count.get(cell, 0) + 1
                if per_cell_count[cell] > max_per_cell:
                    return
                if not dedupe.add(crop):
                    summary.skipped_duplicate += 1
                    return

                last_seen[cell] = signature
                conf_pct = int(round(conf * 100))
                file_name = (
                    f"{match_dir.name}__{clip_key}__{frame_path.stem}__{cell}"
                    f"__{slug}__r{rank}__c{conf_pct}.png"
                )
                if not write_image_safe(crops_dir / file_name, crop):
                    summary.errors.append(f"write failed: {file_name}")
                    return

                candidates.append(
                    Candidate(
                        image=f"{CROPS_DIRNAME}/{file_name}",
                        cell=cell,
                        unit=slug,
                        rank=rank,
                        confidence=round(conf, 4),
                        rank_confidence=round(rank_conf, 4),
                        match_id=match_dir.name,
                        clip=clip_key,
                        frame=frame_path.name,
                        source_file=str(frame_path),
                        bbox=list(bbox),
                        low_res=min(int(bbox[2]), int(bbox[3])) < MIN_TEMPLATE_PX,
                        note="" if slug in deck_slugs else "off_deck",
                    )
                )
                summary.staged += 1
                if progress:
                    progress(
                        f"{match_dir.name}/{clip_key} {cell} -> {slug} r{rank}",
                        summary.staged,
                        summary.frames_scanned,
                    )

            previous_board: Optional[int] = None

            for index, frame_path in enumerate(frames):
                if should_stop and should_stop():
                    break
                if not is_stills and index % stride:
                    continue
                if limit_frames and summary.frames_scanned >= limit_frames:
                    break
                frame = read_image_safe(frame_path)
                if frame is None:
                    continue

                vx, vy, vw, vh = calib.detect_game_viewport(frame)
                viewport = frame[vy : vy + vh, vx : vx + vw]
                board_hash = _fast_dhash(viewport) if viewport.size else None

                # Same board as the previous sample: no detector call at all,
                # but the readings still gain a vote so a settled state confirms.
                if (
                    board_hash is not None
                    and previous_board is not None
                    and hamming(board_hash, previous_board) <= BOARD_SAME_HAMMING
                ):
                    summary.frames_skipped_identical += 1
                    for cell, cell_memo in memo.items():
                        if cell_memo.unit and not cell_memo.reason:
                            consider(
                                cell,
                                memo_crops.get(cell),
                                cell_memo.unit,
                                cell_memo.confidence,
                                "",
                                frame_path,
                                cell_memo.bbox,
                            )
                    continue

                previous_board = board_hash
                summary.frames_scanned += 1

                for cell, crop, slug, conf, reason, bbox in _scan_frame(
                    frame, calib, unit_detector, min_confidence, memo
                ):
                    memo_crops[cell] = crop
                    consider(cell, crop, slug, conf, reason, frame_path, bbox)

            if limit_frames and summary.frames_scanned >= limit_frames:
                break
        if limit_frames and summary.frames_scanned >= limit_frames:
            break

    save_queue(run_dir, summary, candidates)
    logger.info(
        "Autolabel run %s: %s staged, %s duplicates, %s low confidence, %s frames",
        run_id,
        summary.staged,
        summary.skipped_duplicate,
        summary.skipped_low_confidence,
        summary.frames_scanned,
    )
    return run_dir, summary


def _clip_and_still_dirs(
    match_dirs: Iterable[Path], include_stills: bool, include_clips: bool
) -> List[Path]:
    folders: List[Path] = []
    for match_dir in match_dirs:
        if include_clips:
            folders.extend(_clip_directories(match_dir))
        if include_stills:
            folders.append(match_dir)
    return folders


# --------------------------------------------------------------------------- #
# accept / reject
# --------------------------------------------------------------------------- #


def _next_template_path(units_dir: Path, slug: str) -> Path:
    folder = units_dir / slug
    folder.mkdir(parents=True, exist_ok=True)
    base = int(time.time() * 1000)
    candidate = folder / f"template_{base}__al.png"
    bump = 0
    while candidate.exists():
        bump += 1
        candidate = folder / f"template_{base + bump}__al.png"
    return candidate


def accept_candidate(
    run_dir: Path,
    candidate: Candidate,
    config: AssistantConfig,
    unit_override: Optional[str] = None,
    rank_override: Optional[int] = None,
    confirmed_by: str = "user",
    min_px: int = MIN_TEMPLATE_PX,
    force_low_res: bool = False,
) -> Optional[Path]:
    """Writes one candidate into ``dataset/units`` with a provenance sidecar.

    A crop smaller than ``min_px`` is refused: 32px clip cells smear the unit art
    and the detector would then match against the smear.
    """
    if candidate.bbox and min(int(candidate.bbox[2]), int(candidate.bbox[3])) < min_px and not force_low_res:
        logger.warning("Refused low-resolution crop for %s (%s px)", candidate.cell, candidate.bbox[2:])
        return None

    crop = read_image_safe(Path(run_dir) / candidate.image)
    if crop is None:
        logger.warning("Missing staged crop %s", candidate.image)
        return None

    slug = unit_slug(unit_override or candidate.unit)
    rank = int(rank_override if rank_override is not None else candidate.rank)
    units_dir = Path(config.dataset_dir) / "units"
    target = _next_template_path(units_dir, slug)
    if not write_image_safe(target, crop):
        logger.warning("Could not write %s", target)
        return None

    # ``verified`` means "a human looked at this crop".  The confidence gate used
    # to set it too, which let machine guesses into the certification report;
    # a threshold accept is now an explicitly unverified label.
    human_confirmed = confirmed_by == "user"
    sidecar = {
        "label": slug,
        "label_source": "autolabel_confirmed" if human_confirmed else "auto_threshold",
        "verified": human_confirmed,
        "confirmed_by": confirmed_by,
        "match_id": candidate.match_id,
        "source_file": candidate.source_file,
        "cell": candidate.cell,
        "rank": rank,
        "frame": candidate.frame,
        "clip": candidate.clip,
        "proposed_unit": candidate.unit,
        "proposed_rank": candidate.rank,
        "unit_confidence": candidate.confidence,
        "rank_confidence": candidate.rank_confidence,
        "crop_px": candidate.bbox[2:4] if candidate.bbox else [],
        "low_res": candidate.low_res,
        "timestamp": time.time(),
    }
    target.with_suffix(".json").write_text(json.dumps(sidecar, ensure_ascii=False, indent=2), encoding="utf-8")
    candidate.status = "accepted"
    candidate.unit = slug
    candidate.rank = rank
    return target


def reject_candidate(candidate: Candidate) -> None:
    candidate.status = "rejected"


def accept_threshold(
    run_dir: Path,
    config: AssistantConfig,
    min_confidence: float = 0.95,
    units: Optional[Sequence[str]] = None,
    include_off_deck: bool = False,
    include_low_res: bool = False,
    limit: int = 0,
) -> Dict[str, int]:
    """Headless accept for the obvious ones; everything else waits for review."""
    summary, candidates = load_queue(run_dir)
    wanted = {unit_slug(u) for u in units} if units else None
    accepted = 0
    for candidate in candidates:
        if candidate.status != "pending":
            continue
        if candidate.confidence < min_confidence:
            continue
        if candidate.low_res and not include_low_res:
            continue
        if not include_off_deck and candidate.note == "off_deck":
            continue
        if wanted is not None and unit_slug(candidate.unit) not in wanted:
            continue
        if limit and accepted >= limit:
            break
        if accept_candidate(
            run_dir, candidate, config, confirmed_by="threshold", force_low_res=include_low_res
        ):
            accepted += 1
    save_queue(run_dir, summary, candidates)
    return {"accepted": accepted, "pending": sum(c.status == "pending" for c in candidates)}


def queue_stats(run_dir: Path) -> Dict[str, object]:
    summary, candidates = load_queue(run_dir)
    per_unit: Dict[str, int] = {}
    per_rank: Dict[str, int] = {}
    per_status: Dict[str, int] = {}
    per_match: Dict[str, int] = {}
    for candidate in candidates:
        per_status[candidate.status] = per_status.get(candidate.status, 0) + 1
        if candidate.status != "pending":
            continue
        per_unit[candidate.unit] = per_unit.get(candidate.unit, 0) + 1
        per_rank[str(candidate.rank)] = per_rank.get(str(candidate.rank), 0) + 1
        per_match[candidate.match_id] = per_match.get(candidate.match_id, 0) + 1
    return {
        "run_id": summary.run_id,
        "frames_scanned": summary.frames_scanned,
        "frames_skipped_identical": summary.frames_skipped_identical,
        "staged": summary.staged,
        "skipped_duplicate": summary.skipped_duplicate,
        "skipped_low_confidence": summary.skipped_low_confidence,
        "skipped_no_rank": summary.skipped_no_rank,
        "skipped_unstable": summary.skipped_unstable,
        "per_status": per_status,
        "pending_per_unit": per_unit,
        "pending_per_rank": per_rank,
        "pending_per_match": per_match,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _print_stats(stats: Dict[str, object]) -> None:
    print(f"run: {stats['run_id']}")
    print(f"frames scanned: {stats['frames_scanned']}  staged: {stats['staged']}")
    print(f"frames skipped as identical: {stats['frames_skipped_identical']}")
    print(f"skipped: {stats['skipped_duplicate']} duplicate, "
          f"{stats['skipped_low_confidence']} low confidence, {stats['skipped_no_rank']} no rank, "
          f"{stats['skipped_unstable']} unstable")
    for key in ("per_status", "pending_per_unit", "pending_per_rank", "pending_per_match"):
        table = stats.get(key) or {}
        print(f"\n{key}:")
        for name, count in sorted(table.items(), key=lambda kv: (-int(kv[1]), str(kv[0]))):
            print(f"  {name:<32} {count}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Offline autolabel for recorded Rush Royale frames")
    parser.add_argument("--config", default=str(PROJECT_ROOT / "config.json"))
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="walk recorded frames and stage candidates")
    p_scan.add_argument("--matches", nargs="*", default=None, help="match folder names; omit for the newest N")
    p_scan.add_argument("--newest", type=int, default=0, help="limit to the N newest matches; 0 = all")
    p_scan.add_argument("--stride", type=int, default=3)
    p_scan.add_argument("--min-conf", type=float, default=0.70)
    p_scan.add_argument("--min-rank-conf", type=float, default=0.55)
    p_scan.add_argument("--min-votes", type=int, default=2, help="sampled frames a reading must survive")
    p_scan.add_argument("--max-per-cell", type=int, default=20)
    p_scan.add_argument("--limit-frames", type=int, default=0)
    p_scan.add_argument("--no-stills", action="store_true", help="skip the full-resolution before/after stills")
    p_scan.add_argument(
        "--clips",
        action="store_true",
        help="also scan rolling replay clips; they are 278x480, so their cells are ~32px",
    )

    p_stats = sub.add_parser("stats", help="show queue counters")
    p_stats.add_argument("--run", default="")

    p_accept = sub.add_parser("accept", help="accept pending candidates into dataset/units")
    p_accept.add_argument("--run", default="")
    p_accept.add_argument("--min-conf", type=float, default=0.95)
    p_accept.add_argument("--units", nargs="*", default=None)
    p_accept.add_argument("--include-off-deck", action="store_true")
    p_accept.add_argument("--include-low-res", action="store_true", help="also accept sub-44px clip crops")
    p_accept.add_argument("--limit", type=int, default=0)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = AssistantConfig.load(Path(args.config))

    run_dir: Optional[Path]
    if getattr(args, "run", ""):
        run_dir = Path(args.run)
    else:
        run_dir = latest_run(default_run_root(config))

    if args.command == "scan":
        run_dir, summary = scan(
            config,
            matches=args.matches,
            stride=args.stride,
            min_confidence=args.min_conf,
            min_rank_confidence=args.min_rank_conf,
            max_per_cell=args.max_per_cell,
            min_votes=args.min_votes,
            newest=args.newest,
            limit_frames=args.limit_frames,
            include_stills=not args.no_stills,
            include_clips=args.clips,
        )
        print(f"staged in {run_dir}")
        _print_stats(queue_stats(run_dir))
        return 0

    if run_dir is None or not (run_dir / QUEUE_FILENAME).is_file():
        print("No autolabel run found. Run: python tools/batch_autolabel.py scan")
        return 2

    if args.command == "stats":
        _print_stats(queue_stats(run_dir))
        return 0

    if args.command == "accept":
        result = accept_threshold(
            run_dir,
            config,
            min_confidence=args.min_conf,
            units=args.units,
            include_off_deck=args.include_off_deck,
            include_low_res=args.include_low_res,
            limit=args.limit,
        )
        print(f"accepted {result['accepted']}, still pending {result['pending']}")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
