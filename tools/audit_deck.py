"""Report whether a deck has references and independently verified gameplay examples."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import AssistantConfig
from game.units import unit_slug, RUSSIAN_NAMES

def audit(config=None):
    config = config or AssistantConfig.load()
    units_dir = config.dataset_dir / "units"
    manifest = config.dataset_dir / "real_samples" / "units_manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    samples = data.get("samples", [])
    rows = []
    for name in config.deck_units:
        slug = unit_slug(name)
        manual = list((units_dir/slug).glob("template_*.json"))
        verified = [json.loads(p.read_text(encoding="utf-8")) for p in manual]
        verified = [s for s in verified if s.get("verified") and s.get("label_source") == "manual"]
        labeled = [s for s in samples if unit_slug(s.get("unit_slug", s.get("unit", ""))) == slug]
        refs = config.dataset_dir / "game_assets" / "units" / slug
        rows.append({"unit": slug, "name": RUSSIAN_NAMES.get(slug,name),
                     "reference_available": any((refs/f).exists() for f in ("reference.png", "reference_crop.png")),
                     "manual_templates": len(verified), "manifest_samples": len(labeled),
                     "independent_manual_matches": len({s.get("match_id") for s in verified if s.get("match_id") not in (None,"manual_session")})})
    return {"deck": rows, "status": "NEEDS_VERIFIED_GAMEPLAY",
            "acceptance": "At least 50 manually verified held-out crops per unit from independent matches, and >=90% precision; not yet established.",
            "next_step": "During a match, double-click a cell in DEBUG > Unit Inspect, select its true unit and save. Collect multiple poses/ranks across separate matches."}

if __name__ == "__main__":
    report = audit()
    output = ROOT / "reports" / "deck_readiness.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
