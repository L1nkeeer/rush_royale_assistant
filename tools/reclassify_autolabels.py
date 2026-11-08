"""
Marks autolabel crops that were accepted by the confidence gate as unverified.

Why this exists: ``tools/batch_autolabel.py accept --min-conf 0.95`` used to write
``verified: true`` for machine-accepted crops.  ``verified`` is what
``tools/evaluate_unit_dataset.py`` and ``tools/audit_deck.py`` treat as "a human
confirmed this label", so a confidence threshold could certify its own guesses.
The writer is fixed; this tool repairs the sidecars written before that fix.

Crops are not deleted: they keep their capture id and stay in the training pool,
they simply stop counting as certification evidence until someone reviews them.

    python tools/reclassify_autolabels.py            # dry run, prints counts
    python tools/reclassify_autolabels.py --apply    # rewrites the sidecars
"""

import argparse
import collections
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SKIP_NAMES = {"meta.json", "units_manifest.json", "queue.json"}


def _sidecars(units_dir: Path) -> List[Path]:
    return sorted(
        p
        for p in units_dir.rglob("*.json")
        if p.is_file() and p.name not in SKIP_NAMES
    )


def reclassify(units_dir: Path, apply: bool = False) -> Dict[str, Any]:
    """Rewrites threshold-accepted sidecars so they no longer claim verification."""
    changed: List[Dict[str, Any]] = []
    already_ok = 0
    per_unit: collections.Counter = collections.Counter()

    for sidecar_path in _sidecars(units_dir):
        try:
            loaded = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(loaded, dict):
            continue
        data = loaded

        confirmed_by = str(data.get("confirmed_by") or "").strip().lower()
        if confirmed_by != "threshold":
            continue
        if data.get("verified") is not True and data.get("label_source") == "auto_threshold":
            already_ok += 1
            continue

        before = {
            "label_source": data.get("label_source"),
            "verified": data.get("verified"),
        }
        data["verified"] = False
        data["label_source"] = "auto_threshold"
        data["reclassified_at"] = time.time()
        data["reclassified_reason"] = (
            "autolabel confidence gate is not human verification"
        )
        per_unit[str(data.get("label") or sidecar_path.parent.name)] += 1
        changed.append(
            {
                "sidecar": str(sidecar_path.relative_to(ROOT)) if sidecar_path.is_relative_to(ROOT) else str(sidecar_path),
                "label": data.get("label"),
                "before": before,
                "after": {"label_source": data["label_source"], "verified": data["verified"]},
            }
        )
        if apply:
            sidecar_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    return {
        "applied": bool(apply),
        "reclassified": len(changed),
        "already_correct": already_ok,
        "per_unit": dict(sorted(per_unit.items())),
        "samples": changed[:10],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Downgrade confidence-accepted autolabels to unverified"
    )
    parser.add_argument("--units-dir", default=str(ROOT / "dataset" / "units"))
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the changes; without it the tool only reports what it would do",
    )
    args = parser.parse_args(argv)

    result = reclassify(Path(args.units_dir), apply=args.apply)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    if not args.apply and result["reclassified"]:
        print("\nDry run: re-run with --apply to rewrite the sidecars.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
