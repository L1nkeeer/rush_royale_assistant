"""
Capture provenance for unit dataset crops.

The evaluator can only be honest if it knows which capture a crop came from.
``units_manifest.json`` collapses almost everything into a single ``legacy_match``
bucket, which let crops from one captured frame land in both halves of the split.
This module rebuilds the grouping from the data that actually survived:

1. sidecar ``<template>.json`` next to each crop (``match_id``, ``source_file``),
2. the epoch-millisecond folder name of the review batch a crop was exported from,
3. failing both, perceptual-hash recovery against the review batches still on disk.

Groups are classified so the report can state what was really measured:

- ``match``   — real live match id (``match_20261019_172555_e22c8c``)
- ``session`` — a live capture session (``manifest_1789424012495``)
- ``frame``   — one captured frame exported as a cell batch (numeric review folder)
- ``pool``    — provenance unknown (hand-sorted photo folders, legacy templates).
  Pool crops are training material only and are never scored.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

logger = logging.getLogger("DatasetProvenance")

# Real match ids written by the recorder, and live manifest session ids.
MATCH_ID_RE = re.compile(r"^match_\d{8}_\d{6}_[0-9a-f]+$")
SESSION_ID_RE = re.compile(r"^(?:manifest|session)_\d{10,}$")
# Review batches are exported into folders named after their capture moment.
FRAME_DIR_RE = re.compile(r"^\d{10,}$")

# Crops of one frame are near-identical after export; a small Hamming radius
# catches re-encoded duplicates without merging different cells of a frame.
DEFAULT_MAX_HASH_DISTANCE = 3


def _imread_unicode(path: Path | str) -> Optional[np.ndarray]:
    """Reads an image safely on Windows even when the path contains non-ASCII/Cyrillic characters."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        buf = np.fromfile(str(p), dtype=np.uint8)
        if buf.size == 0:
            return None
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        return None


def dhash(image: Optional[np.ndarray], hash_size: int = 8) -> Optional[int]:
    """Difference hash of an image, as a bit-packed int. None for empty input."""
    if image is None or getattr(image, "size", 0) == 0:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    bits = resized[:, 1:] > resized[:, :-1]
    value = 0
    for bit in bits.flatten():
        value = (value << 1) | int(bit)
    return value


def hamming(a: int, b: int) -> int:
    """Bit distance between two hashes."""
    return int((a ^ b).bit_count())


def read_sidecar(image_path: Path) -> Optional[Dict[str, Any]]:
    """Reads the ``<name>.json`` provenance record beside a crop, if present."""
    sidecar = image_path.with_suffix(".json")
    if not sidecar.is_file():
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except Exception as e:
        logger.debug(f"Unreadable sidecar {sidecar.name}: {e}")
        return None
    return data if isinstance(data, dict) else None


@dataclass(frozen=True)
class Provenance:
    group_id: str
    kind: str  # "match" | "session" | "frame" | "pool"
    detail: str = ""

    @property
    def certifiable(self) -> bool:
        """Pool crops carry no capture identity and may only ever train."""
        return self.kind != "pool"


class ProvenanceResolver:
    """
    Resolves a crop to the capture it came from.

    ``review_roots`` are the folders holding epoch-named capture batches; they are
    discovered from the sidecars themselves unless passed explicitly.
    """

    def __init__(
        self,
        review_roots: Optional[Sequence[Path]] = None,
        max_hash_distance: int = DEFAULT_MAX_HASH_DISTANCE,
    ):
        self.max_hash_distance = max_hash_distance
        self._explicit_roots = [Path(p) for p in (review_roots or [])]
        self._frame_index: Optional[List[Tuple[str, int]]] = None
        self._hash_cache: Dict[str, Optional[int]] = {}
        self._source_parents: set[Path] = set()

    # ------------------------------------------------------------------ index

    def note_sidecar(self, sidecar: Dict[str, Any]) -> None:
        """
        Records where a sample was exported from so the frame index can be built
        without hardcoding the user's desktop layout.
        """
        source_file = sidecar.get("source_file")
        if not source_file:
            return
        parent = Path(str(source_file)).parent
        # Exported crops live either in the capture batch itself or in a
        # per-unit folder beside it, so both levels are candidate roots.
        before = len(self._source_parents)
        for candidate in (parent, parent.parent):
            if candidate.is_dir() and not FRAME_DIR_RE.match(candidate.name):
                self._source_parents.add(candidate)
        if len(self._source_parents) != before:
            self._frame_index = None

    def _roots(self) -> List[Path]:
        roots = list(self._explicit_roots)
        for parent in sorted(self._source_parents):
            if parent not in roots:
                roots.append(parent)
        return roots

    def _ensure_frame_index(self) -> List[Tuple[str, int]]:
        if self._frame_index is not None:
            return self._frame_index

        index: List[Tuple[str, int]] = []
        seen_dirs: set[Path] = set()
        for root in self._roots():
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or not FRAME_DIR_RE.match(entry.name):
                    continue
                if entry in seen_dirs:
                    continue
                seen_dirs.add(entry)
                for image_path in sorted(entry.rglob("*")):
                    if image_path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                        continue
                    image = _imread_unicode(image_path)
                    hashed = dhash(image)
                    if hashed is not None:
                        index.append((entry.name, hashed))

        self._frame_index = index
        logger.info(f"Frame index: {len(index)} crops across {len(seen_dirs)} capture batches")
        return index

    def _recover_frame(self, image_path: Path) -> Optional[str]:
        """Finds which capture batch a crop was exported from by pixel content."""
        index = self._ensure_frame_index()
        if not index:
            return None

        key = str(image_path)
        if key not in self._hash_cache:
            self._hash_cache[key] = dhash(_imread_unicode(image_path))
        target = self._hash_cache[key]
        if target is None:
            return None

        best_serial: Optional[str] = None
        best_distance = self.max_hash_distance + 1
        for serial, hashed in index:
            distance = hamming(target, hashed)
            if distance < best_distance or (distance == best_distance and best_serial and serial < best_serial):
                best_distance = distance
                best_serial = serial

        return best_serial if best_distance <= self.max_hash_distance else None

    # ---------------------------------------------------------------- resolve

    def resolve(self, image_path: Path) -> Provenance:
        sidecar = read_sidecar(image_path)
        if sidecar:
            self.note_sidecar(sidecar)

            match_id = str(sidecar.get("match_id") or "").strip()
            if MATCH_ID_RE.match(match_id):
                return Provenance(match_id, "match", "sidecar match_id")
            if SESSION_ID_RE.match(match_id):
                return Provenance(match_id, "session", "sidecar session id")

            source_file = str(sidecar.get("source_file") or "")
            if source_file:
                parent = Path(source_file).parent
                if FRAME_DIR_RE.match(parent.name):
                    return Provenance(f"frame_{parent.name}", "frame", "sidecar frame folder")

        frame = self._recover_frame(Path(image_path))
        if frame:
            return Provenance(f"frame_{frame}", "frame", "recovered by perceptual hash")

        sidecar_label = str((sidecar or {}).get("match_id") or "no sidecar")
        return Provenance("pool", "pool", f"unprovenanced ({sidecar_label})")

    def resolve_all(self, image_paths: Iterable[Path]) -> Dict[str, Provenance]:
        paths = [Path(p) for p in image_paths]
        for p in paths:
            sc = read_sidecar(p)
            if sc:
                self.note_sidecar(sc)
        return {str(p): self.resolve(p) for p in paths}
