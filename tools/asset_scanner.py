"""
Read-Only Game Asset Scanner & Reference Library Builder for Rush Royale.

Strict Safety Guarantees:
1. READ-ONLY: Never modifies, patches, injects into, or alters any game files.
2. FAULT-TOLERANT: One corrupt or unsupported file never aborts the scan.
3. THREAD-SAFE: Runs in a QThread worker without blocking the Qt GUI.
4. CANCELABLE: Supports safe user cancellation at any point.
5. REAL ASSETS: Extracts reference sprites, normalizes them (resize, gray, edges),
   and categorizes units into VERIFIED, AMBIGUOUS, and NOT_FOUND.
"""

from __future__ import annotations

import json
import logging
import os
import re
import struct
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
from PIL import Image
from PyQt6.QtCore import QObject, QThread, pyqtSignal

logger = logging.getLogger("AssetScanner")


def find_default_game_path() -> str:
    """Detect game installation path dynamically across common locations."""
    env = os.environ.get("RUSH_ROYALE_GAME_PATH")
    if env and Path(env).is_dir():
        return env
    sub = Path("MY.GAMES") / "Rush Royale PC"
    for drive in ("C", "D", "E", "F"):
        candidate = Path(f"{drive}:\\") / sub
        if candidate.is_dir():
            return str(candidate)
    sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/")
    return str(Path(f"{sys_drive}\\") / sub)


DEFAULT_GAME_PATH = find_default_game_path()
LIBRARY_VERSION = "v1.0.0-RR"

# Canonical core units expected in Rush Royale
KNOWN_CORE_UNITS = [
    "inquisitor", "cultist", "dryad", "harlequin", "boreas", "scrapper",
    "trapper", "chemist", "monk", "sword", "banshee", "corsair", "blade_dancer",
    "demon_hunter", "witch", "zealot", "crystalmancer", "priestess", "engineer",
    "sharpshooter", "alchemist", "bombardier", "executioner", "hunter", "reaper",
    "stasis", "summoner", "tesla", "robot", "minotaur", "meteor", "frost", "vampire",
    "mime", "pyrotechnist", "earthquake", "bruiser", "riding_hood", "bard",
    "spirit_master", "gargoyle", "portal_keeper", "knight_statue", "clock_of_power",
    "clock", "shaman", "hex", "cauldron", "rogue", "thunderer", "cold_mage",
    "fire_mage", "lightning_mage", "plague_doctor", "wind_archer", "ivy",
    "catapult", "portal_mage"
]

# Non-unit keywords that should never be mapped to verified playable units
NON_UNIT_KEYWORDS = {
    "about", "achieve", "additional", "aggro", "anim", "art", "ascend", "ask", "asset",
    "banned", "banner", "basic", "bg", "bonus", "bootcamp", "card", "cardinfo", "cards",
    "career", "change", "chest", "choice", "clan", "collection", "copy", "counter",
    "custom", "daily", "damage", "dd", "deck", "desc", "dmg", "dungeon", "effect", "enemies",
    "error", "event", "events", "exalt", "experiment", "fair", "fraction", "glory", "glow",
    "googleachievment", "has", "have", "hny2024", "icon", "info", "infoicon", "lbbanner",
    "lore", "merge", "name", "number", "param", "place", "plate", "projectile", "rebirth",
    "rebirthanimation", "rerbith", "rewards", "roll", "s", "sicon", "ssummon", "stat", "stats",
    "stroke", "summon", "tab", "talent", "teleport", "ui", "withoutback",
    "1", "2", "3", "4", "5", "8"
}


@dataclass
class AssetScanProgress:
    files_scanned: int = 0
    total_files: int = 0
    assets_extracted: int = 0
    units_mapped: int = 0
    heroes_mapped: int = 0
    errors: int = 0
    current_file: str = ""
    is_cancelled: bool = False
    status_text: str = "Ready"


class GameAssetScanner(QThread):
    """Worker thread that executes a read-only scan of installed Rush Royale files."""

    progress_updated = pyqtSignal(object)  # AssetScanProgress snapshot
    scan_finished = pyqtSignal(dict)       # summary dict
    scan_error = pyqtSignal(str)           # error message

    def __init__(
        self,
        game_path: str = DEFAULT_GAME_PATH,
        output_dir: str = "dataset/game_assets",
        debug_dir: str = "debug",
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.game_path = os.path.abspath(game_path)
        self.output_dir = os.path.abspath(output_dir)
        self.debug_dir = os.path.abspath(debug_dir)
        self._is_cancelled = False
        self.progress = AssetScanProgress()

    def cancel(self) -> None:
        """Flags the scanner to abort cleanly."""
        self._is_cancelled = True
        self.progress.is_cancelled = True
        logger.info("Asset scanning cancellation requested.")

    def _emit_progress(self) -> None:
        """Emits a thread-safe snapshot copy of the current progress."""
        self.progress_updated.emit(replace(self.progress))

    def _update_status(self, text: str) -> None:
        self.progress.status_text = text
        self._emit_progress()

    def run(self) -> None:
        try:
            summary = self.execute_scan()
            if not self._is_cancelled:
                self.scan_finished.emit(summary)
        except Exception as e:
            logger.exception(f"Fatal error during asset scan: {e}")
            self.scan_error.emit(str(e))

    def execute_scan(self) -> Dict[str, Any]:
        """Main synchronous execution method for asset scanning."""
        logger.info(f"Starting read-only asset scan on: {self.game_path}")
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.debug_dir, exist_ok=True)
        os.makedirs(os.path.join(self.output_dir, "units"), exist_ok=True)
        os.makedirs(os.path.join(self.output_dir, "heroes"), exist_ok=True)

        self._update_status("Scanning directory file tree...")

        # ----------------------------------------------------
        # 1. File Inventory
        # ----------------------------------------------------
        inventory, total_files = self._scan_file_inventory()
        if self._is_cancelled:
            return {"cancelled": True}

        # ----------------------------------------------------
        # 2. Detect Game Version
        # ----------------------------------------------------
        game_version = self._detect_game_version()

        # ----------------------------------------------------
        # 3. Parse Metadata & Localization
        # ----------------------------------------------------
        self._update_status("Parsing game localization and metadata...")
        loc_strings, pawn_keys, hero_keys = self._parse_localization()
        if self._is_cancelled:
            return {"cancelled": True}

        # ----------------------------------------------------
        # 4. Parse Path Mappings from assets.bin
        # ----------------------------------------------------
        self._update_status("Decoding asset path index...")
        id_to_path = self._parse_assets_bin()
        if self._is_cancelled:
            return {"cancelled": True}

        # ----------------------------------------------------
        # 5. Extract & Normalize Visual Templates via UnityPy
        # ----------------------------------------------------
        self._update_status("Extracting unit and hero visual reference assets...")
        extracted_units = self._extract_visual_references(id_to_path)
        if self._is_cancelled:
            return {"cancelled": True}

        # ----------------------------------------------------
        # 6. Build Reference Library Metadata (units, heroes, etc.)
        # ----------------------------------------------------
        self._update_status("Compiling reference library metadata...")
        units_lib, verified_cnt, ambig_cnt, not_found_cnt = self._build_units_library(
            pawn_keys, loc_strings, extracted_units
        )
        heroes_lib = self._build_heroes_library(hero_keys, loc_strings)
        abilities_lib = self._build_abilities_library(loc_strings)
        ranks_lib = self._build_ranks_library()
        upgrades_lib = self._build_upgrades_library()

        # Save JSON files
        with open(os.path.join(self.output_dir, "units.json"), "w", encoding="utf-8") as f:
            json.dump(units_lib, f, indent=2, ensure_ascii=False)
        with open(os.path.join(self.output_dir, "heroes.json"), "w", encoding="utf-8") as f:
            json.dump(heroes_lib, f, indent=2, ensure_ascii=False)
        with open(os.path.join(self.output_dir, "abilities.json"), "w", encoding="utf-8") as f:
            json.dump(abilities_lib, f, indent=2, ensure_ascii=False)
        with open(os.path.join(self.output_dir, "ranks.json"), "w", encoding="utf-8") as f:
            json.dump(ranks_lib, f, indent=2, ensure_ascii=False)
        with open(os.path.join(self.output_dir, "upgrades.json"), "w", encoding="utf-8") as f:
            json.dump(upgrades_lib, f, indent=2, ensure_ascii=False)

        # ----------------------------------------------------
        # 7. Generate Manifest & Report
        # ----------------------------------------------------
        manifest = {
            "library_version": LIBRARY_VERSION,
            "scan_timestamp": time.time(),
            "scan_date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "game_install_path": self.game_path,
            "detected_game_version": game_version,
            "files_scanned": total_files,
            "assets_extracted": self.progress.assets_extracted,
            "mappings_verified": verified_cnt,
            "mappings_ambiguous": ambig_cnt,
            "mappings_unresolved": not_found_cnt,
            "total_units": len(units_lib),
            "total_heroes": len(heroes_lib),
        }
        with open(os.path.join(self.output_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        report_path = os.path.join(self.debug_dir, "game_assets_report.md")
        self._generate_markdown_report(report_path, manifest, units_lib, heroes_lib)

        self._update_status(
            f"Scan complete: {verified_cnt} verified units, {self.progress.assets_extracted} visual assets."
        )
        return manifest

    def _scan_file_inventory(self) -> Tuple[List[Dict[str, Any]], int]:
        inventory: List[Dict[str, Any]] = []
        if not os.path.exists(self.game_path):
            logger.warning(f"Game path does not exist: {self.game_path}")
            return inventory, 0

        all_files: List[str] = []
        for root, _, files in os.walk(self.game_path):
            for f in files:
                all_files.append(os.path.join(root, f))

        self.progress.total_files = len(all_files)

        for i, fpath in enumerate(all_files):
            if self._is_cancelled:
                break
            try:
                st = os.stat(fpath)
                ext = os.path.splitext(fpath)[1].lower()
                rel = os.path.relpath(fpath, self.game_path)

                cat = "other"
                if ext == ".exe":
                    cat = "executable"
                elif ext == ".dll":
                    cat = "dynamic_library"
                elif ext in (".bin", ".assets", ".ress"):
                    cat = "asset_bundle" if ("bundles" in rel.lower() or "data" in rel.lower()) else "binary_data"
                elif ext in (".json", ".xml", ".yaml", ".csv"):
                    cat = "metadata"
                elif ext in (".txt", ".info", ".cmd"):
                    cat = "documentation"
                elif ext in (".png", ".jpg", ".jpeg", ".tga", ".dds"):
                    cat = "image"

                inventory.append({
                    "path": rel,
                    "file_type": ext or "none",
                    "size": st.st_size,
                    "modified_time": st.st_mtime,
                    "category": cat,
                })
            except Exception as e:
                self.progress.errors += 1
                logger.debug(f"Error inspecting file {fpath}: {e}")

            if i % 10 == 0:
                self.progress.files_scanned = i + 1
                self.progress.current_file = os.path.basename(fpath)
                self._emit_progress()

        self.progress.files_scanned = len(inventory)
        self._emit_progress()

        inv_path = os.path.join(self.debug_dir, "game_asset_inventory.json")
        try:
            with open(inv_path, "w", encoding="utf-8") as f:
                json.dump(inventory, f, indent=2)
            logger.info(f"Inventory saved: {len(inventory)} files to {inv_path}")
        except Exception as e:
            logger.error(f"Error saving inventory JSON: {e}")

        return inventory, len(inventory)

    def _detect_game_version(self) -> str:
        user_home = Path.home()
        locallow = user_home / "AppData" / "LocalLow" / "My_Games" / "Rush Royale" / "Configs"
        if locallow.exists():
            versions = [
                child.name
                for child in locallow.iterdir()
                if child.is_dir() and re.match(r"^\d+\.\d+\.\d+", child.name)
            ]
            if versions:
                versions.sort(key=lambda v: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", v)])
                return versions[-1]

        app_info = os.path.join(self.game_path, "WinRR_Data", "app.info")
        if os.path.exists(app_info):
            try:
                with open(app_info, "r", encoding="utf-8") as f:
                    return f.read().strip().replace("\n", " - ")
            except Exception:
                pass
        return "Unknown"

    @staticmethod
    def _read_7bit_int(data: bytes, idx: int) -> Tuple[int, int]:
        """Reads a 7-bit encoded integer (LEB128) and returns (value, new_idx)."""
        result = 0
        shift = 0
        while idx < len(data) and shift < 28:
            byte = data[idx]
            idx += 1
            result |= (byte & 0x7F) << shift
            if (byte & 0x80) == 0:
                break
            shift += 7
        return result, idx

    def _parse_localization(self) -> Tuple[Dict[str, str], Set[str], Set[str]]:
        loc_strings: Dict[str, str] = {}
        pawn_keys: Set[str] = set()
        hero_keys: Set[str] = set()

        loc_dir = os.path.join(self.game_path, "WinRR_Data", "StreamingAssets", "Localization")
        kg_path = os.path.join(loc_dir, "KeyGroupData.json")

        # 1. Read KeyGroupData.json
        if os.path.exists(kg_path):
            try:
                with open(kg_path, "r", encoding="utf-8") as f:
                    kg_data = json.load(f)
                for k in kg_data.keys():
                    kl = k.lower()
                    if "pawn" in kl:
                        pawn_keys.add(k)
                    elif "hero" in kl:
                        hero_keys.add(k)
            except Exception as e:
                logger.warning(f"Error reading KeyGroupData.json: {e}")

        # 2. Read LocalizationDataEnglish.bin using fault-tolerant string parser
        en_bin = os.path.join(loc_dir, "LocalizationDataEnglish.bin")
        if os.path.exists(en_bin):
            try:
                with open(en_bin, "rb") as f:
                    data = f.read()

                idx = 0
                data_len = len(data)
                while idx < data_len - 4:
                    try:
                        k_len, next_idx = self._read_7bit_int(data, idx)
                        if k_len <= 0 or k_len > 4096 or next_idx + k_len > data_len:
                            idx += 1
                            continue
                        idx = next_idx
                        k_bytes = data[idx : idx + k_len]
                        idx += k_len
                        if idx < data_len and data[idx] == 0:
                            idx += 1
                        if idx >= data_len:
                            break

                        v_len, next_idx = self._read_7bit_int(data, idx)
                        if v_len < 0 or v_len > 65536 or next_idx + v_len > data_len:
                            idx += 1
                            continue
                        idx = next_idx
                        v_bytes = data[idx : idx + v_len]
                        idx += v_len
                        if idx < data_len and data[idx] == 0:
                            idx += 1

                        key = k_bytes.decode("utf-8", errors="ignore")
                        val = v_bytes.decode("utf-8", errors="ignore")
                        if key:
                            loc_strings[key] = val
                    except Exception:
                        idx += 1
            except Exception as e:
                logger.warning(f"Error reading LocalizationDataEnglish.bin: {e}")

        logger.info(
            f"Localization parsed: {len(loc_strings)} strings, "
            f"{len(pawn_keys)} pawn keys, {len(hero_keys)} hero keys."
        )
        return loc_strings, pawn_keys, hero_keys

    def _parse_assets_bin(self) -> Dict[str, str]:
        id_to_path: Dict[str, str] = {}
        assets_bin = os.path.join(self.game_path, "WinRR_Data", "StreamingAssets", "Configs", "assets.bin")
        if not os.path.exists(assets_bin):
            return id_to_path

        try:
            with open(assets_bin, "rb") as f:
                data = f.read()

            pos = 0
            while pos < len(data) - 10:
                idx = data.find(b"\x01\x04", pos)
                if idx == -1:
                    break
                raw_id = struct.unpack("<I", data[idx + 2 : idx + 6])[0]
                p = idx + 6
                if p >= len(data):
                    break
                b_len = data[p]
                p += 1
                if b_len >= 0x80:
                    l = b_len - 0x80
                    path_bytes = data[p : p + l]
                    if path_bytes.startswith(b"Assets/"):
                        id_to_path[str(raw_id)] = path_bytes.decode("utf-8", errors="ignore")
                        pos = p + l
                        continue
                pos = idx + 2
        except Exception as e:
            logger.warning(f"Error parsing assets.bin: {e}")

        logger.info(f"assets.bin decoded: {len(id_to_path)} paths mapped.")
        return id_to_path

    @staticmethod
    def _candidate_score(asset_path: str, width: int, height: int) -> Tuple[int, int]:
        """Scores candidate sprites so primary unit icons/cards win over secondary textures."""
        compact = re.sub(r"[^a-z0-9]+", "", asset_path.lower())
        priority = 1
        if "cardopenedpawn" in compact or "universalcardopenedpawns" in compact:
            priority = 3
        elif "iconpawn" in compact or "pawn" in compact:
            priority = 2
        return (priority, width * height)

    def _extract_visual_references(self, id_to_path: Dict[str, str]) -> Dict[str, List[str]]:
        """Extracts and normalizes unit templates using UnityPy."""
        extracted: Dict[str, List[str]] = {}
        best_scores: Dict[str, Tuple[int, int]] = {}
        try:
            import UnityPy
        except ImportError:
            logger.warning("UnityPy not available. Skipping texture extraction.")
            return extracted

        bundles_dir = os.path.join(self.game_path, "WinRR_Data", "StreamingAssets", "Bundles")
        target_bundles = [
            "sprites.bin",
            "sprites1.bin",
            "sprites2.bin",
            "sprites3.bin",
            "pawns_bundle.bin",
        ]

        for bname in target_bundles:
            if self._is_cancelled:
                break
            bpath = os.path.join(bundles_dir, bname)
            if not os.path.exists(bpath):
                continue

            self._update_status(f"Inspecting bundle {bname} for unit sprites...")
            try:
                env = UnityPy.load(bpath)
                container_map: Dict[int, str] = {}

                for obj in env.objects:
                    if obj.type.name == "AssetBundle":
                        d = obj.read()
                        for k, info in d.m_Container:
                            p = id_to_path.get(k, "")
                            if p and any(w in p.lower() for w in ["pawn", "card", "avatar", "icon"]):
                                container_map[info.asset.path_id] = p
                        break

                for obj in env.objects:
                    if self._is_cancelled:
                        break
                    if obj.type.name not in ("Sprite", "Texture2D"):
                        continue
                    try:
                        data = obj.read()
                        object_name = str(getattr(data, "m_Name", "") or "")
                    except Exception as obj_err:
                        self.progress.errors += 1
                        logger.debug(f"Error reading asset name {obj.path_id}: {obj_err}")
                        continue

                    asset_path = container_map.get(obj.path_id) or object_name
                    if not asset_path or not self._is_unit_visual_candidate(asset_path):
                        continue
                    unit_slug = self._infer_unit_slug(asset_path)
                    if not unit_slug:
                        continue
                    try:
                        img = data.image
                        if img and img.width > 20 and img.height > 20:
                            score = self._candidate_score(asset_path, img.width, img.height)
                            prev_score = best_scores.get(unit_slug)
                            if prev_score is not None and score < prev_score:
                                continue

                            saved_paths = self._save_normalized_reference(unit_slug, img, asset_path)
                            if saved_paths:
                                best_scores[unit_slug] = score
                                extracted[unit_slug] = list(dict.fromkeys(saved_paths))
                                self.progress.assets_extracted += 1
                                self._emit_progress()
                    except Exception as obj_err:
                        self.progress.errors += 1
                        logger.debug(f"Error extracting asset {obj.path_id}: {obj_err}")
            except Exception as b_err:
                self.progress.errors += 1
                logger.warning(f"Error processing bundle {bname}: {b_err}")

        return extracted

    def _infer_unit_slug(self, path: str) -> Optional[str]:
        """Matches path against known unit patterns and canonical units."""
        p_low = path.lower()
        compact = re.sub(r"[^a-z0-9]+", "", p_low)

        # 1. Reject non-unit witch/effect assets before checking aliases
        if any(bad in compact for bad in ("witchstories", "witchmagic", "projectilewitch")):
            return None

        # 2. Names used by the current game build that differ from config slugs.
        # The witch-doctor pair was verified against the client itself: a board
        # cell whose prefab is `PawnWitchDoctor` renders the unit we call
        # "shaman" (the voodoo skeleton), while `Witch` renders "witch".
        aliases = (
            ("pawnmagecold", "coldmage"),
            ("magecold", "coldmage"),
            ("coldmage", "coldmage"),
            ("pawnmasterdial", "clock"),
            ("masterdial", "clock"),
            ("clockofpower", "clock"),
            ("pawnwitchdoctor", "shaman"),
            ("pawnshaman", "shaman"),
            ("shaman", "shaman"),
            ("pawnwitch", "witch"),
            ("witch", "witch"),
            ("pawnpriestess", "priestess"),
            ("priestess", "priestess"),
        )
        for token, slug in aliases:
            if token in compact:
                return slug

        # 3. Direct pattern match: Icon_Pawn<Name> or Pawn<Name>
        m = re.search(r"pawn_?([a-z0-9]+)", p_low)
        if m:
            slug = m.group(1)
            if slug not in NON_UNIT_KEYWORDS and not slug.isdigit() and len(slug) >= 3:
                return slug

        # 4. Token-aware canonical matching (splits CamelCase and underscores)
        snake_path = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", path).lower()
        tokens = set(re.findall(r"[a-z0-9]+", snake_path))

        for u in KNOWN_CORE_UNITS:
            clean_u = u.replace("_", "")
            if clean_u in NON_UNIT_KEYWORDS:
                continue
            if len(clean_u) <= 4:
                if clean_u in tokens or f"pawn{clean_u}" in compact:
                    return "clock" if clean_u == "clockofpower" else clean_u
            else:
                if clean_u in p_low or u in snake_path:
                    return "clock" if clean_u == "clockofpower" else clean_u
        return None

    @staticmethod
    def _is_unit_visual_candidate(path: str) -> bool:
        """Reject effects/UI art while retaining direct unit/card sprite names."""
        compact = re.sub(r"[^a-z0-9]+", "", path.lower())
        if any(bad in compact for bad in ("projectile", "talent", "stories", "emoji", "effect", "fx")):
            return False
        return (
            "icon" in compact
            or "cardopenedpawn" in compact
            or "universalcardopenedpawns" in compact
            or compact in {"shamanmask", "shaman", "pawnshaman", "witch", "pawnwitch"}
        )

    @staticmethod
    def _imwrite_unicode(filepath: str, img: np.ndarray) -> bool:
        """Writes an OpenCV image safely on Windows paths containing non-ASCII characters."""
        ok, encoded = cv2.imencode(".png", img)
        if not ok:
            return False
        encoded.tofile(filepath)
        return True

    def _save_normalized_reference(self, unit_slug: str, pil_img: Image.Image, original_path: str) -> List[str]:
        """Normalizes extracted sprite into standard multi-representation assets."""
        unit_dir = os.path.join(self.output_dir, "units", unit_slug)
        os.makedirs(unit_dir, exist_ok=True)

        saved_files: List[str] = []
        try:
            # 1. Standard RGBA Resize (128x128)
            rgba_img = pil_img.convert("RGBA")
            resized = rgba_img.resize((128, 128), Image.Resampling.LANCZOS)
            ref_path = os.path.join(unit_dir, "reference.png")
            resized.save(ref_path, format="PNG")
            saved_files.append(ref_path)

            # 2. Convert directly in memory from RGBA PIL to BGRA OpenCV
            cv_img = cv2.cvtColor(np.asarray(resized), cv2.COLOR_RGBA2BGRA)
            alpha = cv_img[:, :, 3]

            # Copy BGR buffer so alpha blending does not mutate cv_img for nobg/crop
            bgr = cv_img[:, :, :3].copy()
            norm_alpha = (alpha.astype(np.float32) / 255.0)[..., None]
            bgr = (bgr.astype(np.float32) * norm_alpha).astype(np.uint8)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

            # 2b. Background Removal (reference_nobg.png)
            nobg = cv_img.copy()
            nobg[alpha < 40] = [0, 0, 0, 0]
            nobg_path = os.path.join(unit_dir, "reference_nobg.png")
            if self._imwrite_unicode(nobg_path, nobg):
                saved_files.append(nobg_path)

            # 2c. Bounding Box Crop (reference_crop.png)
            crop_path = os.path.join(unit_dir, "reference_crop.png")
            crop_saved = False
            pts = np.argwhere(alpha > 30)
            if pts.size > 0:
                y_min, x_min = pts.min(axis=0)
                y_max, x_max = pts.max(axis=0)
                if (y_max - y_min > 10) and (x_max - x_min > 10):
                    crop_img = cv_img[y_min : y_max + 1, x_min : x_max + 1]
                    crop_resized = cv2.resize(crop_img, (96, 96), interpolation=cv2.INTER_AREA)
                    if self._imwrite_unicode(crop_path, crop_resized):
                        saved_files.append(crop_path)
                        crop_saved = True

            if not crop_saved:
                fallback = rgba_img.resize((96, 96), Image.Resampling.LANCZOS)
                fallback.save(crop_path, format="PNG")
                saved_files.append(crop_path)

            # 2d. Save Grayscale Normalized
            gray_path = os.path.join(unit_dir, "reference_gray.png")
            if self._imwrite_unicode(gray_path, gray):
                saved_files.append(gray_path)

            # 3. Edge Representation (Canny)
            edges = cv2.Canny(gray, 50, 150)
            edge_path = os.path.join(unit_dir, "reference_edges.png")
            if self._imwrite_unicode(edge_path, edges):
                saved_files.append(edge_path)

            # 4. Metadata tag file
            meta_path = os.path.join(unit_dir, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({
                    "unit": unit_slug,
                    "library_version": LIBRARY_VERSION,
                    "source_asset": original_path,
                    "representations": [os.path.basename(p) for p in saved_files],
                    "timestamp": time.time(),
                }, f, indent=2)

        except Exception as e:
            logger.debug(f"Normalization error for {unit_slug}: {e}")

        return saved_files

    def _build_units_library(
        self,
        pawn_keys: Set[str],
        loc_strings: Dict[str, str],
        extracted_units: Dict[str, List[str]],
    ) -> Tuple[Dict[str, Any], int, int, int]:
        units: Dict[str, Any] = {}
        verified_cnt = 0
        ambig_cnt = 0
        not_found_cnt = 0

        # Canonical units set (unify clock_of_power -> clock to match _infer_unit_slug)
        canonical_clean: Dict[str, str] = {}
        for u in KNOWN_CORE_UNITS:
            clean = u.replace("_", "").lower()
            if clean == "clockofpower":
                canonical_clean["clock"] = "clock_of_power"
            else:
                canonical_clean[clean] = u

        candidate_slugs: Set[str] = set()
        for k in pawn_keys:
            parts = k.split("_")
            if len(parts) >= 2:
                slug = parts[1].lower()
                if slug == "clockofpower":
                    slug = "clock"
                if len(slug) > 2 and slug not in NON_UNIT_KEYWORDS and not slug.isdigit():
                    candidate_slugs.add(slug)

        for u_clean in canonical_clean.keys():
            candidate_slugs.add(u_clean)

        for extracted_slug in extracted_units.keys():
            if extracted_slug not in NON_UNIT_KEYWORDS and not extracted_slug.isdigit():
                candidate_slugs.add(extracted_slug)

        for slug in sorted(candidate_slugs):
            disp_name = (
                loc_strings.get(f"pawn_{slug}_name")
                or loc_strings.get(f"Pawn_{slug}_name")
                or (canonical_clean.get(slug, slug).replace("_", " ").title())
            )
            has_visual = slug in extracted_units and len(extracted_units[slug]) > 0
            is_canonical = (
                (slug in canonical_clean)
                or (f"pawn_{slug}_name" in loc_strings)
                or (f"Pawn_{slug}_name" in loc_strings)
            )
            is_junk = slug in NON_UNIT_KEYWORDS or slug.isdigit()

            if is_junk:
                continue

            if is_canonical and has_visual:
                status = "VERIFIED"
                verified_cnt += 1
            elif is_canonical and not has_visual:
                status = "NOT_FOUND"
                not_found_cnt += 1
            else:
                status = "AMBIGUOUS"
                ambig_cnt += 1

            units[slug] = {
                "internal_name": slug,
                "display_name": disp_name,
                "status": status,
                "reference_assets": extracted_units.get(slug, []),
                "has_visual_template": has_visual,
                "category": "Pawn",
                "library_version": LIBRARY_VERSION,
            }

        self.progress.units_mapped = len(units)
        self._emit_progress()
        return units, verified_cnt, ambig_cnt, not_found_cnt

    def _build_heroes_library(self, hero_keys: Set[str], loc_strings: Dict[str, str]) -> Dict[str, Any]:
        heroes: Dict[str, Any] = {}
        known_heroes = {
            "trainer", "bestie", "brother", "dragon", "elementalist", "gadget",
            "gambler", "majorgrom", "mary", "mermaid", "necromancer", "snowflake", "zeus",
        }

        candidate_heroes = set(known_heroes)
        for k in hero_keys:
            parts = k.split("_")
            if len(parts) >= 2:
                h_slug = parts[1].lower()
                if len(h_slug) > 2 and h_slug not in NON_UNIT_KEYWORDS and not h_slug.isdigit():
                    candidate_heroes.add(h_slug)

        for h in sorted(candidate_heroes):
            name = (
                loc_strings.get(f"hero_{h}_name")
                or loc_strings.get(f"Hero_{h}_name")
                or h.title()
            )
            is_verified = h in known_heroes or f"hero_{h}_name" in loc_strings or f"Hero_{h}_name" in loc_strings
            heroes[h] = {
                "internal_name": h,
                "display_name": name,
                "status": "VERIFIED" if is_verified else "AMBIGUOUS",
                "category": "Hero",
            }
        self.progress.heroes_mapped = len(heroes)
        self._emit_progress()
        return heroes

    def _build_abilities_library(self, loc_strings: Dict[str, str]) -> Dict[str, Any]:
        abilities: Dict[str, Any] = {}
        for k, v in loc_strings.items():
            if "ability" in k.lower() and len(v) < 40 and not k.endswith("_desc"):
                abilities[k] = {"name": v, "key": k}
                if len(abilities) >= 50:
                    break
        return abilities

    def _build_ranks_library(self) -> Dict[str, Any]:
        """Defines Merge Ranks 1 to 7 strictly separated from Mana Upgrades."""
        return {
            str(r): {
                "rank": r,
                "label": f"Rank {r}",
                "symbol": f"★{r}",
                "can_merge": (r < 7),
                "is_max_rank": (r == 7),
            }
            for r in range(1, 8)
        }

    def _build_upgrades_library(self) -> Dict[str, Any]:
        """Defines Mana Power-Up Levels 1 to 5 strictly separated from Merge Ranks."""
        return {
            str(lvl): {
                "level": lvl,
                "label": f"Power-up {lvl}",
                "symbol": f"U{lvl}",
                "mana_cost_tier": lvl * 100,
            }
            for lvl in range(1, 6)
        }

    def _generate_markdown_report(
        self,
        filepath: str,
        manifest: Dict[str, Any],
        units: Dict[str, Any],
        heroes: Dict[str, Any],
    ) -> None:
        """Generates comprehensive markdown report debug/game_assets_report.md."""
        md = f"""# Rush Royale Game Asset Inventory & Reference Library Report

**Generated:** {manifest.get('scan_date')}  
**Library Version:** `{manifest.get('library_version')}`  
**Game Version:** `{manifest.get('detected_game_version')}`  
**Install Directory:** `{manifest.get('game_install_path')}`  

---

## 1. Asset Scan Summary
- **Total Local Files Scanned:** {manifest.get('files_scanned')}
- **Visual Assets Extracted:** {manifest.get('assets_extracted')}
- **Verified Unit Mappings:** {manifest.get('mappings_verified')}
- **Ambiguous Unit Mappings:** {manifest.get('mappings_ambiguous')}
- **Unresolved / Missing:** {manifest.get('mappings_unresolved')}
- **Heroes Cataloged:** {len(heroes)}

---

## 2. Unit Reference Catalog

| Internal Slug | Display Name | Status | Visual Template | Asset Path |
| :--- | :--- | :--- | :--- | :--- |
"""
        for slug, u in sorted(units.items()):
            has_tmpl = "YES" if u.get("has_visual_template") else "NO"
            assets = u.get("reference_assets", [])
            asset_rel = os.path.basename(assets[0]) if assets else "None"
            status = u.get("status", "UNKNOWN")
            md += f"| `{slug}` | **{u.get('display_name')}** | `{status}` | {has_tmpl} | `{asset_rel}` |\n"

        md += """
---

## 3. Hero Reference Catalog

| Hero ID | Display Name | Category | Status |
| :--- | :--- | :--- | :--- |
"""
        for hid, h in sorted(heroes.items()):
            md += f"| `{hid}` | **{h.get('display_name')}** | {h.get('category')} | `{h.get('status')}` |\n"

        md += """
---

## 4. Rank and Upgrade Decoupling Guarantee
- **Merge Ranks:** Strictly defined as discrete levels $\\text{Rank } 1 \\dots 7$ (Symbol $\\text{★1} \\dots \\text{★7}$).
- **Mana Upgrades:** Strictly defined as deck-wide resource tiers $\\text{Level } 1 \\dots 5$ (Symbol $\\text{U1} \\dots \\text{U5}$).
- Zero collision or mixing between board merge rank and mana power-up level.

---

## 5. Security & Read-Only Certification
- All files scanned in read-only mode via Python filesystem streams and `UnityPy`.
- Zero files modified, injected, patched, or altered in the Rush Royale installation.
"""
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(md)
            logger.info(f"Report written to: {filepath}")
        except Exception as e:
            logger.error(f"Failed writing markdown report: {e}")