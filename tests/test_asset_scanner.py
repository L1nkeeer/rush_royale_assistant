from pathlib import Path

from PIL import Image

from tools.asset_scanner import GameAssetScanner


def test_asset_scanner_resolves_current_game_aliases():
    scanner = GameAssetScanner(game_path=".")
    cases = {
        "PawnMageCold_icon": "coldmage",
        "PawnMasterDial_icon": "clock",
        "PawnWitchDoctor": "shaman",
        "Shaman_Mask": "shaman",
        "Card_Opened_Pawn_Shaman": "shaman",
        "PawnPriestess_icon": "priestess",
    }
    for asset_name, expected in cases.items():
        assert scanner._infer_unit_slug(asset_name) == expected


def test_asset_scanner_always_writes_audit_reference_pair(tmp_path):
    scanner = GameAssetScanner(game_path=".", output_dir=str(tmp_path / "assets"))
    image = Image.new("RGBA", (32, 32), (80, 120, 220, 255))
    saved = scanner._save_normalized_reference("shaman", image, "PawnShaman_icon")
    unit_dir = Path(scanner.output_dir) / "units" / "shaman"
    assert (unit_dir / "reference.png").exists()
    assert (unit_dir / "reference_crop.png").exists()
    assert str(unit_dir / "reference.png") in saved
