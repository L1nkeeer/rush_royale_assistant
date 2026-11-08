"""Dataset hygiene for ``dataset/units`` and ``dataset/real_samples``.

Two jobs:

* **report** (default) -- what is on disk versus what the JSON manifests claim:
  missing files, crops with no provenance sidecar, unverified autolabels and the
  pending review queue;
* **--fix** -- rewrite the two manifests that drifted from reality
  (``mana_manifest.json``, ``units_manifest.json``) using the files that
  actually exist, with a timestamped backup next to each one.

Crops are never deleted or moved here.  A crop is either training data or a
pending review item, and only the owner can decide which; the manifests are
derived data, so they can be regenerated without losing anything.

    python tools/audit_real_samples.py
    python tools/audit_real_samples.py --fix
"""

from __future__ import annotations

import argparse
import collections
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from game.units import DISPLAY_NAMES, unit_slug  # noqa: E402

UNITS_DIR = PROJECT_ROOT / "dataset" / "units"
REAL_SAMPLES = PROJECT_ROOT / "dataset" / "real_samples"
MANA_DIR = REAL_SAMPLES / "mana"
MANA_MANIFEST = REAL_SAMPLES / "mana_manifest.json"
UNITS_MANIFEST = REAL_SAMPLES / "units_manifest.json"


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:  # corrupt manifest must be reported, not guessed
        print(f"[!] {path.name}: unreadable ({exc})")
        return {}


def _sidecar(png: Path) -> Dict[str, Any]:
    return _read_json(png.with_suffix(".json"))


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.{stamp}.bak")
    shutil.copy2(path, target)
    return target


def _relative_path(path: Path) -> str:
    """Project-relative when possible, absolute for tmp fixtures."""
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------- report


def unit_crops(units_dir: Path = UNITS_DIR) -> List[Path]:
    if not units_dir.is_dir():
        return []
    return sorted(p for p in units_dir.rglob("*.png") if p.is_file())


def report() -> Dict[str, Any]:
    crops = unit_crops()
    provenance = collections.Counter()
    per_unit = collections.Counter()
    without_sidecar = collections.Counter()
    for crop in crops:
        slug = unit_slug(crop.parent.name)
        per_unit[slug] += 1
        sidecar = _sidecar(crop)
        if not sidecar:
            without_sidecar[slug] += 1
            provenance["no sidecar"] += 1
        else:
            provenance[str(sidecar.get("label_source") or "unknown")] += 1

    mana_files = sorted(p for p in MANA_DIR.glob("*.png")) if MANA_DIR.is_dir() else []
    mana_manifest = _read_json(MANA_MANIFEST)
    mana_entries = mana_manifest.get("samples", [])
    mana_missing = [
        entry
        for entry in mana_entries
        if not (MANA_DIR / str(entry.get("filename", ""))).is_file()
    ]

    units_manifest = _read_json(UNITS_MANIFEST)
    units_entries = units_manifest.get("samples", [])
    units_missing = [
        entry
        for entry in units_entries
        if not (PROJECT_ROOT / str(entry.get("path", ""))).is_file()
    ]

    review_root = REAL_SAMPLES / "review_candidates"
    batches = []
    if review_root.is_dir():
        for batch in sorted(p for p in review_root.iterdir() if p.is_dir()):
            images = list(batch.glob("*.png"))
            if images:
                newest = max(p.stat().st_mtime for p in images)
                batches.append((batch.name, len(images), newest))

    unverified = sum(
        1
        for crop in crops
        if (sidecar := _sidecar(crop)) and not sidecar.get("verified")
    )

    print("dataset/units")
    print(f"  crops              {len(crops)}")
    print(f"  per unit           {dict(sorted(per_unit.items(), key=lambda kv: -kv[1]))}")
    print(f"  provenance         {dict(provenance)}")
    print(f"  unverified         {unverified} (auto_threshold accepts, kept trainable)")
    print(f"  without sidecar    {sum(without_sidecar.values())} {dict(without_sidecar)}")
    print(f"  units_manifest     {len(units_entries)} entries, {len(units_missing)} point at missing files")
    print("dataset/real_samples/mana")
    print(f"  crops              {len(mana_files)}")
    print(f"  mana_manifest      {len(mana_entries)} entries, {len(mana_missing)} point at missing files")
    print("dataset/real_samples/review_candidates")
    if batches:
        total = sum(n for _, n, _ in batches)
        print(f"  pending            {total} crops in {len(batches)} batches")
        for name, count, newest in batches[-3:]:
            age = (time.time() - newest) / 86400.0
            print(f"    {name:16} {count:4} crops, newest {age:.0f} d old")
    else:
        print("  pending            0")

    return {
        "crops": len(crops),
        "unverified": unverified,
        "without_sidecar": sum(without_sidecar.values()),
        "mana_files": len(mana_files),
        "mana_missing": len(mana_missing),
        "units_missing": len(units_missing),
    }


# ---------------------------------------------------------------------- fix


def fix_mana_manifest(mana_dir: Path = MANA_DIR, manifest_path: Path = MANA_MANIFEST) -> str:
    """Drops manifest entries whose crop no longer exists."""
    data = _read_json(manifest_path)
    entries = data.get("samples", [])
    if not entries:
        return "mana_manifest.json: nothing to do"

    kept = [e for e in entries if (mana_dir / str(e.get("filename", ""))).is_file()]
    dropped = len(entries) - len(kept)
    if not dropped:
        return f"mana_manifest.json: consistent ({len(kept)} entries)"

    on_disk = {p.name for p in mana_dir.glob("*.png")}
    known = {str(e.get("filename", "")) for e in kept}
    orphans = sorted(on_disk - known)
    cohorts = collections.Counter(str(e.get("cohort") or "UNKNOWN") for e in kept)

    backup = _backup(manifest_path)
    data["samples"] = kept
    data["total_samples"] = len(kept)
    data["cohort_counts"] = dict(cohorts)
    data["rebuilt_at"] = time.time()
    data["rebuilt_note"] = (
        f"{dropped} entries dropped: their crops are no longer on disk. "
        "Provenance of the remaining entries is untouched."
    )
    _write_json(manifest_path, data)
    tail = f", {len(orphans)} crops on disk without an entry" if orphans else ""
    return (
        f"mana_manifest.json: {len(entries)} -> {len(kept)} entries"
        f"{tail}; backup {backup.name if backup else 'n/a'}"
    )


def fix_units_manifest(units_dir: Path = UNITS_DIR, manifest_path: Path = UNITS_MANIFEST) -> str:
    """Rebuilds the filename -> unit/rank/cell index from the crops on disk."""
    data = _read_json(manifest_path)
    old = {str(e.get("filename", "")): e for e in data.get("samples", [])}
    crops = unit_crops(units_dir)
    if not crops:
        return "units_manifest.json: no crops on disk"

    entries: List[Dict[str, Any]] = []
    unit_counts = collections.Counter()
    for crop in crops:
        slug = unit_slug(crop.parent.name)
        sidecar = _sidecar(crop)
        previous = old.get(crop.name, {})

        if sidecar:
            rank = int(sidecar.get("rank") or previous.get("rank") or 0)
            cell = str(sidecar.get("cell") or previous.get("cell") or "")
            match_id = str(sidecar.get("match_id") or previous.get("match_id") or "")
            source = str(sidecar.get("label_source") or "sidecar")
        else:
            # Legacy file sorted into its unit folder by hand; keep whatever the
            # previous manifest knew about it, but do not invent a match id.
            rank = int(previous.get("rank") or 0)
            cell = str(previous.get("cell") or "")
            match_id = str(previous.get("match_id") or "")
            source = str(previous.get("source") or "NO_SIDECAR")

        entries.append(
            {
                "path": _relative_path(crop),
                "filename": crop.name,
                "unit": DISPLAY_NAMES.get(slug, slug.title()),
                "unit_slug": slug,
                "cell": cell,
                "rank": rank,
                "match_id": match_id,
                "source": source,
            }
        )
        unit_counts[slug] += 1

    removed = sorted(set(old) - {crop.name for crop in crops})
    backup = _backup(manifest_path)
    data["samples"] = entries
    data["total_samples"] = len(entries)
    data["unit_counts"] = dict(unit_counts)
    data["rebuilt_at"] = time.time()
    data["rebuilt_note"] = (
        "Rebuilt from dataset/units and the per-crop sidecars. "
        f"{len(removed)} stale entries for files that no longer exist were dropped."
    )
    _write_json(manifest_path, data)
    return (
        f"units_manifest.json: {len(old)} -> {len(entries)} entries "
        f"({len(removed)} stale dropped); backup {backup.name if backup else 'n/a'}"
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--fix",
        action="store_true",
        help="rewrite mana_manifest.json and units_manifest.json from the files on disk",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    report()
    if args.fix:
        print("\nrewriting manifests")
        print(f"  {fix_mana_manifest()}")
        print(f"  {fix_units_manifest()}")
        print("\nafter")
        report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
