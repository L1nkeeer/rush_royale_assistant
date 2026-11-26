"""
Reports whether a deck has references and independently verified gameplay crops.

Independence uses the same capture-provenance rules as
``tools/evaluate_unit_dataset.py``: a crop counts only when it can be traced to a
real match, a live session, or a captured frame.  Hand-sorted photo folders carry
no capture identity, so they are training material and never certification.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import AssistantConfig
from game.units import RUSSIAN_NAMES, unit_slug
from vision.dataset_provenance import ProvenanceResolver, read_sidecar

MIN_HELDOUT_PER_UNIT = 50


def _is_human_verified(image: Path) -> bool:
    """True when a person confirmed the label of this crop.

    Capture identity alone is not enough: an autolabel crop carries a match id,
    but its label came from a confidence threshold.  Such crops train the
    detector and wait in the review queue; they never certify a rate.
    """
    sidecar = read_sidecar(image)
    if not sidecar:
        return False
    confirmed_by = str(sidecar.get("confirmed_by") or "user").strip().lower()
    return bool(sidecar.get("verified")) and confirmed_by != "threshold"


def audit(config=None):
    config = config or AssistantConfig.load()
    units_dir = config.dataset_dir / "units"
    manifest = config.dataset_dir / "real_samples" / "units_manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    samples = data.get("samples", [])
    manifest_matches = {}
    for entry in samples:
        slug = unit_slug(entry.get("unit_slug", entry.get("unit", "")))
        manifest_matches.setdefault(slug, set()).add(str(entry.get("match_id") or ""))

    resolver = ProvenanceResolver()
    # Sidecars are scanned first so capture batches are discovered before resolution.
    for unit_dir in sorted(p for p in units_dir.glob("*") if p.is_dir()):
        for image in sorted(unit_dir.glob("*.png")):
            sidecar = read_sidecar(image)
            if sidecar:
                resolver.note_sidecar(sidecar)

    rows = []
    for name in config.deck_units:
        slug = unit_slug(name)
        manual_files = sorted((units_dir / slug).glob("template_*.png"))
        # Two independent requirements: the crop is traceable to a capture, and a
        # human confirmed its label.  Autolabel crops with a match id are
        # provable but unreviewed, so they land in the review bucket instead of
        # the certified count.
        manual_verified = sorted(
            p
            for p in manual_files
            if (read_sidecar(p) or {}).get("verified")
            and (read_sidecar(p) or {}).get("label_source") == "manual"
        )
        audited = sorted(p for p in manual_files if _is_human_verified(p))
        needs_review = sorted(p for p in manual_files if not _is_human_verified(p))

        kinds = {"match": 0, "session": 0, "frame": 0, "pool": 0}
        groups = set()
        for path in audited:
            provenance = resolver.resolve(path)
            kinds[provenance.kind] += 1
            if provenance.certifiable:
                groups.add(provenance.group_id)

        refs = config.dataset_dir / "game_assets" / "units" / slug
        rows.append({
            "unit": slug,
            "name": RUSSIAN_NAMES.get(slug, name),
            "reference_available": any((refs / f).exists() for f in ("reference.png", "reference_crop.png")),
            "manual_templates": len(manual_verified),
            "certifiable_crops": kinds["match"] + kinds["session"] + kinds["frame"],
            "unprovenanced_templates": kinds["pool"],
            "needs_review_crops": len(needs_review),
            "independent_captures": len(groups),
            "required_crops_per_unit": MIN_HELDOUT_PER_UNIT,
        })

    ready = bool(rows) and all(row["independent_captures"] >= 1 for row in rows) and all(
        row["certifiable_crops"] >= MIN_HELDOUT_PER_UNIT for row in rows
    )
    status = "EMPTY_DECK" if not rows else ("READY" if ready else "NEEDS_CAPTURE_PROVENANCE")
    return {
        "deck": rows,
        "status": status,
        "acceptance": (
            f"At least {MIN_HELDOUT_PER_UNIT} capture-verified held-out crops per unit from independent "
            "matches, and >=90% precision. Unprovenanced photo folders cannot satisfy this."
        ),
        "next_step": (
            "While recording a live match, open DEBUG > Unit Inspect, double-click a cell and save its true unit. "
            "The recorder stamps each crop with the live match id, which is what makes it certifiable."
        ),
    }


if __name__ == "__main__":
    report = audit()
    output = ROOT / "reports" / "deck_readiness.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
