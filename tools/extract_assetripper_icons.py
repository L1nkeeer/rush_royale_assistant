"""Extract clean unit, hero, boss, and target-reticle PNGs from an AssetRipper export.

Reads Unity Sprite `.asset` YAML metadata (`m_RD.texture.guid`, `textureRect`, `settingsRaw`),
maps back to the source atlas PNG via `.png.meta` GUIDs, converts Unity bottom-left Y coordinates
to image top-left coordinates, handles flip/rotation bits, trims transparent borders cleanly,
and exports crisp square PNG icons without touching `dataset/` ML training files.
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import cv2
import numpy as np

DEFAULT_EXPORT_ASSETS = Path(
    os.environ.get(
        "ASSET_RIPPER_ASSETS_DIR",
        str(Path.home() / "Downloads" / "AssetRipper_export" / "ExportedProject" / "Assets"),
    )
)
REPO_ROOT = Path(__file__).resolve().parent.parent

_GUID_RE = re.compile(r"guid:\s*([0-9a-fA-F]{32})")
_TEX_GUID_RE = re.compile(r"texture:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})")
_TEX_RECT_RE = re.compile(
    r"textureRect:\s*\r?\n\s*serializedVersion:\s*\d+\s*\r?\n"
    r"\s*x:\s*([\d.-]+)\s*\r?\n\s*y:\s*([\d.-]+)\s*\r?\n"
    r"\s*width:\s*([\d.-]+)\s*\r?\n\s*height:\s*([\d.-]+)"
)
_RECT_RE = re.compile(
    r"m_Rect:\s*\r?\n\s*serializedVersion:\s*\d+\s*\r?\n"
    r"\s*x:\s*([\d.-]+)\s*\r?\n\s*y:\s*([\d.-]+)\s*\r?\n"
    r"\s*width:\s*([\d.-]+)\s*\r?\n\s*height:\s*([\d.-]+)"
)
_SETTINGS_RE = re.compile(r"settingsRaw:\s*(\d+)")

# Unit slug -> ordered list of candidate AssetRipper Sprite `.asset` names (clean board Pawn* first, then Icon_Palantir*, then Card_Opened*)
UNIT_SPRITE_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "alchemist": ("PawnAlchemist", "Icon_Palantir_Alchemist", "Card_Opened_Pawn_Alchemist"),
    "archmage": ("Icon_PalantirArchemage", "PawnArchmage"),
    "archer": ("PawnArcher",),
    "banshee": ("PawnBanshee", "Icon_PalantirBanshee", "Card_Opened_Pawns_Banshee"),
    "bard": ("Icon_PalantirBard", "UniversalCard_Opened_Pawns_Bard"),
    "berserk": ("PawnBerserk", "Icon_PalantirBerserk", "Card_Opened_ChinaNY_Pawn_Berserk"),
    "bladedancer": ("Icon_PalantirBladeDancer", "PawnBladeDancer"),
    "blazey": ("Icon_PalantirBlaze", "Card_Opened_Universal2026_Pawn_Blazey"),
    "bombardier": ("PawnBombardier", "UniversalCard_Opened_Pawns_Bombardire"),
    "boreas": ("PawnBoreas", "Icon_PalantirBoreas"),
    "bruiser": ("PawnDrunkMaster", "Icon_PalantirDrunkMaster"),
    "catapult": ("PawnCatapult",),
    "cauldron": ("PawnCauldron",),
    "chemist": ("PawnCorrosionChemist", "Icon_PalantirChemist"),
    "clock": ("Icon_PalantirMasterDial", "MasterDial_ClockFace", "MasterDial", "PawnMasterDial"),
    "coldmage": ("PawnMageCold", "NY_Card_Opened_Pawn_ColdMage"),
    "corsair": ("PawnCorsair", "Icon_PalantirCorsair"),
    "crystalmancer": ("PawnCrystalmancer",),
    "cultist": ("PawnCultist_V2", "PawnCultist_V3", "Icon_PalantirCultist"),
    "darkmoloch": ("Icon_PalantirDarkMoloch", "Card_Opened_Universal2026_Pawn_DarkMoloch_02"),
    "demonhunter": ("Icon_PalantirDemonHunter", "PawnDemonHunter"),
    "demonologist": ("PawnDemonologist", "Icon_PalantirDemonologist", "Card_Opened_Pawn_Demonologist"),
    "dryad": ("PawnDryad", "Icon_PalantirDryad", "Card_Opened_Pawn_Dryad"),
    "engineer": ("PawnEngineer",),
    "executioner": ("PawnHeadsman",),
    "frankie": ("Icon_PalantirFrankyStein", "Card_Opened_Universal2025_Pawn_Frankie_Stein"),
    "frost": ("PawnFrostbite", "Icon_PalantirFrostbite", "NY_Card_Opened_Pawn_Frost"),
    "gargoyle": ("PawnGargoyle",),
    "gin": ("Icon_PalantirGenie", "NY_Card_Opened_Pawn_Gin"),
    "goblin": ("Card_Opened_Pawn_Goblin",),
    "gunslinger": ("Icon_Palantir_Gunslinger", "PawnSlinger"),
    "harlequin": ("PawnHarlequin", "Icon_PalantirHarlequin"),
    "herodragon": ("Heroes_CardArt_Dragon", "HeroDragon_IconsIngame_Portrait", "Card_Opened_Heroes_Dragon"),
    "hex": ("PawnJinx_stand", "Icon_PalantirJinx"),
    "hunter": ("PawnHunter",),
    "inquisitor": ("PawnInquisitor", "Icon_PalantirInquisitor"),
    "knightstatue": ("Icon_PalantirKnightStatue", "PawnKnightStatue"),
    "kobold": ("Icon_Palantir_Kobold",),
    "meteor": ("PawnMeteor", "Icon_PalantirMeteor"),
    "mime": ("PawnDoppelganger",),
    "minotaur": ("PawnMinotaur",),
    "monk": ("PawnMonk", "Icon_PalantirMonk"),
    "mushroom": ("Icon_PalantirMushroom", "Card_Opened_Universal2025_Pawn_Mushroom"),
    "phoenix": ("Icon_PalantirPhoenix", "PawnPhoenix_Egg_01"),
    "pirate": ("Icon_PalantirTreasureHunter",),
    "plaguedoctor": ("PawnPlagueDoctor",),
    "poisonivy": ("PawnPoisonIvy", "Card_Opened_Pawn_Ivy"),
    "portalkeeper": ("PawnPortalKeeper",),
    "priestess": ("PawnPriestess", "UniversalCard_Opened_Pawns_Priestess"),
    "pyrotechnic": ("PawnMageFire", "NY_Card_Opened_Pawn_Pyrotechnic"),
    "reaper": ("PawnReaper",),
    "redhood": ("Icon_PalantirRedHood", "Card_Opened_Pawn_RedHood"),
    "robot": ("Icon_PalantirRobot", "PawnRobot_1"),
    "rogue": ("PawnRogue",),
    "scrapper": ("Icon_PalantirScrapper", "Card_Opened_Pawns_Scrapper"),
    "sentry": ("PawnSentry",),
    "shaman": ("Icon_PalantirWitchDoctor", "Card_Opened_Pawn_Shaman", "UniversalCard_Opened_Pawns_Shaman"),
    "sharpshooter": ("PawnSharpshooter", "PawnPoisonDart"),
    "stasis": ("PawnStasis", "Icon_PalantirStasis", "PawnStasis_icon"),
    "summoner": ("PawnSummoner", "Icon_PalantirSummoner", "Card_Opened_ChinaNY_Pawn_Summoner"),
    "sword": ("Icon_PalantirMysticalSword", "NY_Card_Opened_Pawn_Sword"),
    "tesla": ("Icon_PalantirTesla",),
    "trapper": ("Icon_PalantirTrapper", "Card_Opened_ChinaNY_Pawn_Trapper"),
    "treant": ("Icon_PalantirTreant", "UniversalCard_Opened_Pawns_Treant"),
    "twins": ("PawnTwins", "Icon_PalantirTwins"),
    "valkyrie": ("Icon_PalantirValkyrie", "Card_Opened_Pawn_Valkyrie"),
    "vampire": ("PawnVampire", "Card_Opened_Pawn_Vampire"),
    "windarcher": ("PawnMagicArcher", "Card_Opened_Pawn_Magic_Archer"),
    "witch": ("PawnWitch", "Icon_PalantirWitch", "Card_Opened_Pawn_Witch"),
    "wukong": ("Icon_PalantirWukong", "UniversalCard_Opened_Pawns_Wukong"),
    "zealot": ("PawnZealot",),
}

UNIT_ALIASES: Dict[str, str] = {
    "blade_dancer": "bladedancer",
    "cold_mage": "coldmage",
    "demon_hunter": "demonhunter",
    "dragon": "herodragon",
    "enchantedsword": "sword",
    "genie": "gin",
    "ice_mage": "coldmage",
    "icemage": "coldmage",
    "ivy": "poisonivy",
    "knight_statue": "knightstatue",
    "mysticalsword": "sword",
    "pawnherodragon": "herodragon",
    "plague_doctor": "plaguedoctor",
    "portal_keeper": "portalkeeper",
    "portalmage": "portalkeeper",
    "ridinghood": "redhood",
    "wind_archer": "windarcher",
}

BOSS_SPRITES: Dict[str, Tuple[str, ...]] = {
    "warlock": ("BossSorcerer_Icon", "MiniBoss_Sorcerer_Icon", "boss_sorcerer_ico"),
    "assassin": ("BossAssassin_Icon",),
    "tribunal": ("BossTribunal_Icon",),
    "bedlam": ("BossBedlam_Icon",),
    "puppeteer": ("BossPuppeteer_Icon",),
    "darkpriest": ("BossDarkPriest_Icon", "BossGrandmaster_Icon"),
    "grandmaster": ("BossGrandmaster_Icon",),
    "virus": ("BossVirus_Icon",),
    "gorgon": ("BossGorgon_Icon",),
    "pudding": ("Boss_Pudding_Icon",),
}

DODGE_TEMPLATES: Dict[str, Tuple[str, ...]] = {
    "boss_target_ring": ("Boss_Target_2",),
    "witch_target_ring": ("PawnWitchDoctor_target", "ClanDange_target4"),
    "darkpriest_target": ("BossDarkPriest_target",),
    "assassin_hit_fx": ("BossAssassin_Hit_FX",),
}


def build_guid_index(assets_root: Path) -> Dict[str, Path]:
    """Maps 32-char lowercase hex GUIDs from `.png.meta` files to their `.png` paths."""
    index: Dict[str, Path] = {}
    for folder in (assets_root, assets_root / "Texture2D"):
        if not folder.is_dir():
            continue
        for meta_path in folder.glob("*.png.meta"):
            if meta_path.name.endswith("_0.png.meta"):
                continue
            png_path = meta_path.with_suffix("")  # strips .meta
            if not png_path.is_file():
                continue
            txt = meta_path.read_text(encoding="utf-8", errors="ignore")
            m = _GUID_RE.search(txt)
            if m:
                index[m.group(1).lower()] = png_path
    return index


def _square_trim_and_resize(rgba: np.ndarray, size: Optional[int]) -> np.ndarray:
    """Trims empty alpha border cleanly, pads to centered square, and optionally resizes."""
    if rgba.ndim != 3:
        return rgba
    if rgba.shape[2] == 3:
        rgba = cv2.cvtColor(rgba, cv2.COLOR_BGR2BGRA)
    alpha = rgba[:, :, 3]
    ys, xs = np.where(alpha > 12)
    if len(xs) > 0 and len(ys) > 0:
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        y1, y2 = int(ys.min()), int(ys.max()) + 1
        rgba = rgba[y1:y2, x1:x2]

    h, w = rgba.shape[:2]
    side = max(h, w)
    if side <= 0:
        return rgba
    pad = max(2, int(round(side * 0.04))) if size is not None else 0
    canvas_side = side + pad * 2
    canvas = np.zeros((canvas_side, canvas_side, 4), dtype=np.uint8)
    ox = (canvas_side - w) // 2
    oy = (canvas_side - h) // 2
    canvas[oy : oy + h, ox : ox + w] = rgba

    if size is not None and size > 0:
        interp = cv2.INTER_AREA if canvas_side >= size else cv2.INTER_CUBIC
        return cv2.resize(canvas, (size, size), interpolation=interp)
    return canvas


def extract_sprite_rgba(
    sprite_name: str,
    assets_root: Path,
    guid_index: Dict[str, Path],
    tex_cache: Dict[Path, np.ndarray],
) -> Optional[np.ndarray]:
    """Extracts a single Unity Sprite `.asset` (or direct `.png` if standalone) as BGRA."""
    asset_path = assets_root / f"{sprite_name}.asset"
    if asset_path.is_file():
        txt = asset_path.read_text(encoding="utf-8", errors="ignore")
        m_guid = _TEX_GUID_RE.search(txt)
        m_rect = _TEX_RECT_RE.search(txt) or _RECT_RE.search(txt)
        if m_guid and m_rect:
            tex_path = guid_index.get(m_guid.group(1).lower())
            if tex_path is not None:
                tex = tex_cache.get(tex_path)
                if tex is None:
                    tex = cv2.imread(str(tex_path), cv2.IMREAD_UNCHANGED)
                    if tex is None:
                        return None
                    tex_cache[tex_path] = tex

                th, tw = tex.shape[:2]
                rx = int(round(float(m_rect.group(1))))
                ry = int(round(float(m_rect.group(2))))
                rw = max(1, int(round(float(m_rect.group(3)))))
                rh = max(1, int(round(float(m_rect.group(4)))))

                # Unity textureRect uses bottom-left Y origin
                y_top = max(0, th - (ry + rh))
                x_left = max(0, rx)
                x_right = min(tw, x_left + rw)
                y_bot = min(th, y_top + rh)
                if x_right > x_left and y_bot > y_top:
                    crop = tex[y_top:y_bot, x_left:x_right].copy()
                    m_set = _SETTINGS_RE.search(txt)
                    settings_raw = int(m_set.group(1)) if m_set else 0
                    rot = (settings_raw >> 2) & 0xF
                    if rot == 1:
                        crop = cv2.flip(crop, 1)
                    elif rot == 2:
                        crop = cv2.flip(crop, 0)
                    elif rot == 3:
                        crop = cv2.rotate(crop, cv2.ROTATE_180)
                    elif rot == 4:
                        crop = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
                    return crop

    # Fallback: standalone PNG matching sprite_name
    for cand in (assets_root / f"{sprite_name}.png", assets_root / "Texture2D" / f"{sprite_name}.png"):
        if cand.is_file():
            img = cv2.imread(str(cand), cv2.IMREAD_UNCHANGED)
            if img is not None:
                return img
    return None


def extract_first_match(
    candidates: Iterable[str],
    assets_root: Path,
    guid_index: Dict[str, Path],
    tex_cache: Dict[Path, np.ndarray],
) -> Optional[Tuple[str, np.ndarray]]:
    for name in candidates:
        img = extract_sprite_rgba(name, assets_root, guid_index, tex_cache)
        if img is not None and img.size > 0:
            return name, img
    return None


def run_preview(assets_root: Path, preview_dir: Path) -> None:
    preview_dir.mkdir(parents=True, exist_ok=True)
    guid_index = build_guid_index(assets_root)
    tex_cache: Dict[Path, np.ndarray] = {}
    samples = [
        "PawnDryad",
        "Icon_PalantirDryad",
        "PawnCultist_V2",
        "Icon_PalantirCultist",
        "PawnDemonologist",
        "Icon_PalantirDemonologist",
        "Heroes_CardArt_Dragon",
        "Heroes_DeckArt_Dragon",
        "BossSorcerer_Icon",
        "BossAssassin_Icon",
        "Boss_Target_2",
        "PawnWitchDoctor_target",
        "BossAssassin_Hit_FX",
    ]
    for name in samples:
        img = extract_sprite_rgba(name, assets_root, guid_index, tex_cache)
        if img is None:
            print(f"MISSING preview: {name}")
            continue
        out_img = _square_trim_and_resize(img, 96)
        cv2.imwrite(str(preview_dir / f"{name}.png"), out_img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        print(f"SAVED preview: {name} ({img.shape[1]}x{img.shape[0]})")


def run_export(assets_root: Path) -> None:
    guid_index = build_guid_index(assets_root)
    tex_cache: Dict[Path, np.ndarray] = {}

    unit_out = REPO_ROOT / "ui_prototype" / "public" / "unit_icons"
    boss_out = REPO_ROOT / "ui_prototype" / "public" / "boss_icons"
    tmpl_out = REPO_ROOT / "assets" / "ui" / "dodge_templates"
    unit_out.mkdir(parents=True, exist_ok=True)
    boss_out.mkdir(parents=True, exist_ok=True)
    tmpl_out.mkdir(parents=True, exist_ok=True)

    units_ok = 0
    for slug, cands in UNIT_SPRITE_CANDIDATES.items():
        res = extract_first_match(cands, assets_root, guid_index, tex_cache)
        if res is None:
            print(f"WARN: no sprite matched for unit '{slug}' ({cands})")
            continue
        src_name, img = res
        final_img = _square_trim_and_resize(img, 96)
        cv2.imwrite(str(unit_out / f"{slug}.png"), final_img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        units_ok += 1

    # Sync alias PNGs to match primary extracted sprites
    for alias, target in UNIT_ALIASES.items():
        src_p = unit_out / f"{target}.png"
        dst_p = unit_out / f"{alias}.png"
        if src_p.is_file():
            dst_p.write_bytes(src_p.read_bytes())

    bosses_ok = 0
    for boss, cands in BOSS_SPRITES.items():
        res = extract_first_match(cands, assets_root, guid_index, tex_cache)
        if res is None:
            print(f"WARN: no sprite matched for boss '{boss}'")
            continue
        _, img = res
        final_img = _square_trim_and_resize(img, 48)
        cv2.imwrite(str(boss_out / f"{boss}.png"), final_img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        bosses_ok += 1

    tmpls_ok = 0
    for tname, cands in DODGE_TEMPLATES.items():
        res = extract_first_match(cands, assets_root, guid_index, tex_cache)
        if res is None:
            print(f"WARN: no template matched for '{tname}'")
            continue
        _, img = res
        final_img = _square_trim_and_resize(img, None)
        cv2.imwrite(str(tmpl_out / f"{tname}.png"), final_img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        tmpls_ok += 1

    print(f"EXTRACTED: units={units_ok}, aliases={len(UNIT_ALIASES)}, bosses={bosses_ok}, templates={tmpls_ok}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", type=Path, default=DEFAULT_EXPORT_ASSETS)
    parser.add_argument("--preview", type=Path, default=None)
    args = parser.parse_args()
    if args.preview is not None:
        run_preview(args.assets, args.preview)
    else:
        run_export(args.assets)


if __name__ == "__main__":
    main()
