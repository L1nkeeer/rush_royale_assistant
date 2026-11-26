"""
Synthetic Dataset Generator for Rush Royale Unit Classifier.
Generates realistic 64x64 cell training crops by compositing transparent
unit sprites onto realistic empty-cell stone tiles with:
- Scale variations (80% - 105%)
- Spatial jitter / offset (-4 to +4 px)
- Brightness & contrast augmentations
- Synthetic rank pips (ranks 1 to 7) on the lower edge
- Pure 'empty' cell negatives
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("SyntheticGenerator")

# Standard targets
DEFAULT_TARGET_UNITS = [
    "inquisitor", "dryad", "cultist", "harlequin", "boreas",
    "trapper", "chemist", "sword", "witch", "demonhunter",
    "monk", "scrapper", "coldmage", "clock", "priestess",
    "shaman", "mime", "bladedancer", "banshee", "knightstatue"
]


def load_empty_tile_backgrounds() -> List[np.ndarray]:
    """Loads empty cell backgrounds from real samples or generates procedural stone tiles."""
    empty_tiles = []
    empty_dir = PROJECT_ROOT / "dataset" / "real_samples" / "empty_cells"
    if empty_dir.exists():
        for p in empty_dir.glob("*.png"):
            img = cv2.imread(str(p))
            if img is not None and img.size > 0:
                empty_tiles.append(cv2.resize(img, (64, 64)))

    # Fallback or additional procedural tile backgrounds (Rush Royale violet/blue stone tiles)
    base_tile = np.zeros((64, 64, 3), dtype=np.uint8)
    base_tile[:, :] = (35, 20, 25)  # dark slate violet BGR
    cv2.circle(base_tile, (32, 32), 28, (50, 30, 40), -1)
    empty_tiles.append(base_tile)

    # Lighter tile variant
    tile2 = np.zeros((64, 64, 3), dtype=np.uint8)
    tile2[:, :] = (45, 25, 30)
    cv2.circle(tile2, (32, 32), 28, (65, 35, 45), -1)
    empty_tiles.append(tile2)

    return empty_tiles


def load_unit_sprites(unit_slugs: List[str]) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    """
    Loads unit sprites (RGBA or BGR + Alpha mask) from game_assets.
    Returns: dict {slug: (bgr, alpha)}
    """
    sprites = {}
    assets_dir = PROJECT_ROOT / "dataset" / "game_assets" / "units"

    for slug in unit_slugs:
        unit_dir = assets_dir / slug
        if not unit_dir.exists():
            # Try alternate folder naming
            alt = slug.replace("_", "")
            unit_dir = assets_dir / alt
            if not unit_dir.exists():
                logger.warning(f"Sprite folder for {slug} not found in {assets_dir}")
                continue

        # Priority 1: reference_nobg.png (transparent RGBA)
        nobg_path = unit_dir / "reference_nobg.png"
        ref_path = unit_dir / "reference.png"
        crop_path = unit_dir / "reference_crop.png"

        sprite_rgba = None
        for cand_path in (nobg_path, crop_path, ref_path):
            if cand_path.exists():
                img = cv2.imread(str(cand_path), cv2.IMREAD_UNCHANGED)
                if img is not None:
                    sprite_rgba = img
                    break

        if sprite_rgba is None:
            continue

        if len(sprite_rgba.shape) == 3 and sprite_rgba.shape[2] == 4:
            bgr = sprite_rgba[:, :, :3]
            alpha = sprite_rgba[:, :, 3] / 255.0
        else:
            bgr = sprite_rgba if len(sprite_rgba.shape) == 3 else cv2.cvtColor(sprite_rgba, cv2.COLOR_GRAY2BGR)
            # Generate soft circular alpha mask
            h, w = bgr.shape[:2]
            alpha = np.zeros((h, w), dtype=np.float32)
            cv2.circle(alpha, (w // 2, h // 2), int(min(h, w) * 0.44), 1.0, -1)
            alpha = cv2.GaussianBlur(alpha, (7, 7), 2.0)

        sprites[slug] = (bgr, alpha)

    logger.info(f"Loaded {len(sprites)} unit sprite templates.")
    return sprites


def draw_synthetic_rank_pips(img: np.ndarray, rank: int) -> None:
    """Draws realistic rank indicator pips (white dots / gold star) in the bottom 25%."""
    if rank <= 0 or rank > 7:
        return
    h, w = img.shape[:2]
    y = int(h * 0.85)

    if rank == 7:
        # Gold star
        cv2.circle(img, (w // 2, y), 5, (20, 210, 255), -1)  # Yellow/gold BGR
        cv2.circle(img, (w // 2, y), 2, (255, 255, 255), -1)
        return

    # Ranks 1..6: white dots
    spacing = 5
    total_w = (rank - 1) * spacing
    start_x = (w - total_w) // 2
    for i in range(rank):
        px = start_x + i * spacing
        cv2.circle(img, (px, y), 2, (240, 240, 240), -1)


def composite_sample(
    bg: np.ndarray,
    bgr_sprite: np.ndarray,
    alpha_sprite: np.ndarray,
    rank: int = 1,
) -> np.ndarray:
    """Composites sprite onto background with realistic game augmentations."""
    out = bg.copy().astype(np.float32)

    # Random scale between 0.78 and 1.05
    scale = random.uniform(0.80, 1.02)
    new_w = max(16, int(54 * scale))
    new_h = max(16, int(54 * scale))

    res_bgr = cv2.resize(bgr_sprite, (new_w, new_h))
    res_alpha = cv2.resize(alpha_sprite, (new_w, new_h))

    # Brightness & contrast jitter
    alpha_mul = random.uniform(0.85, 1.15)
    beta_add = random.uniform(-15.0, 15.0)
    res_bgr = np.clip(res_bgr * alpha_mul + beta_add, 0, 255)

    # Small translation offset
    off_x = random.randint(-3, 3)
    off_y = random.randint(-4, 2)  # bias slightly upwards away from pips
    start_x = max(0, (64 - new_w) // 2 + off_x)
    start_y = max(0, (64 - new_h) // 2 + off_y)
    end_x = min(64, start_x + new_w)
    end_y = min(64, start_y + new_h)

    crop_w = end_x - start_x
    crop_h = end_y - start_y

    if crop_w > 0 and crop_h > 0:
        sp_bgr_crop = res_bgr[:crop_h, :crop_w]
        sp_a_crop = res_alpha[:crop_h, :crop_w, np.newaxis]

        bg_roi = out[start_y:end_y, start_x:end_x]
        blended = sp_bgr_crop * sp_a_crop + bg_roi * (1.0 - sp_a_crop)
        out[start_y:end_y, start_x:end_x] = blended

    out_img = np.clip(out, 0, 255).astype(np.uint8)

    # Light noise
    if random.random() < 0.4:
        noise = np.random.normal(0, 3.0, out_img.shape).astype(np.int16)
        out_img = np.clip(out_img.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    # Add synthetic rank pips
    draw_synthetic_rank_pips(out_img, rank)

    return out_img


def generate_dataset(
    output_dir: str = "dataset/synthetic_training",
    samples_per_unit: int = 150,
    empty_samples: int = 300,
    val_ratio: float = 0.2,
) -> Dict[str, Any]:
    out_path = PROJECT_ROOT / output_dir
    train_dir = out_path / "train"
    val_dir = out_path / "val"
    train_dir.mkdir(parents=True, exist_ok=True)
    val_dir.mkdir(parents=True, exist_ok=True)

    empty_backgrounds = load_empty_tile_backgrounds()
    sprites = load_unit_sprites(DEFAULT_TARGET_UNITS)

    classes = sorted(list(sprites.keys())) + ["empty"]
    manifest = {
        "classes": classes,
        "train_samples": [],
        "val_samples": [],
    }

    logger.info(f"Target classes ({len(classes)}): {classes}")

    # 1. Generate Unit Samples
    for slug, (bgr, alpha) in sprites.items():
        (train_dir / slug).mkdir(exist_ok=True)
        (val_dir / slug).mkdir(exist_ok=True)

        for i in range(samples_per_unit):
            bg = random.choice(empty_backgrounds)
            rank = random.randint(1, 7)
            img = composite_sample(bg, bgr, alpha, rank=rank)

            is_val = (i < int(samples_per_unit * val_ratio))
            target_sub = val_dir / slug if is_val else train_dir / slug
            fname = f"{slug}_{i:04d}_r{rank}.png"
            file_path = target_sub / fname
            cv2.imwrite(str(file_path), img)

            entry = {
                "path": str(file_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "class": slug,
                "rank": rank,
            }
            if is_val:
                manifest["val_samples"].append(entry)
            else:
                manifest["train_samples"].append(entry)

    # 2. Generate Empty Samples
    (train_dir / "empty").mkdir(exist_ok=True)
    (val_dir / "empty").mkdir(exist_ok=True)

    for i in range(empty_samples):
        bg = random.choice(empty_backgrounds).copy()
        # Variations in empty tile
        alpha_val = random.uniform(0.85, 1.15)
        beta_add = random.uniform(-10.0, 10.0)
        bg = np.clip(bg.astype(np.float32) * alpha_val + beta_add, 0, 255).astype(np.uint8)

        is_val = (i < int(empty_samples * val_ratio))
        target_sub = val_dir / "empty" if is_val else train_dir / "empty"
        fname = f"empty_{i:04d}.png"
        file_path = target_sub / fname
        cv2.imwrite(str(file_path), bg)

        entry = {
            "path": str(file_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "class": "empty",
            "rank": 0,
        }
        if is_val:
            manifest["val_samples"].append(entry)
        else:
            manifest["train_samples"].append(entry)

    manifest_path = out_path / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    total_train = len(manifest["train_samples"])
    total_val = len(manifest["val_samples"])
    logger.info(f"Dataset generated successfully! Train: {total_train}, Val: {total_val}")
    logger.info(f"Manifest written to {manifest_path}")

    return manifest


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate synthetic 64x64 cell crops for UnitCNN training.")
    parser.add_argument("--samples-per-unit", type=int, default=450, help="Synthetic crops per unit class (default: 450)")
    parser.add_argument("--empty-samples", type=int, default=600, help="Empty cell negative crops (default: 600)")
    parser.add_argument("--val-ratio", type=float, default=0.15, help="Validation split fraction (default: 0.15)")
    parser.add_argument("--out-dir", type=str, default=str(PROJECT_ROOT / "dataset" / "synthetic"), help="Output folder")
    return parser.parse_args(argv)


if __name__ == "__main__":
    cli_args = parse_args()
    generate_dataset(
        samples_per_unit=cli_args.samples_per_unit,
        empty_samples=cli_args.empty_samples,
        val_ratio=cli_args.val_ratio,
        output_dir=Path(cli_args.out_dir),
    )
