"""
Builds a hybrid training dataset for Rush Royale pawn classifier:
Combines real user battle photos (Clock, ColdMage, Priestess, Shaman, Witch, Empty)
with synthetic/clean assets for the rest of the game roster.
"""

from __future__ import annotations

import json
import logging
import os
import random
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_user_photos_dir() -> Path:
    env = os.environ.get("RUSH_ROYALE_PHOTOS_DIR")
    if env:
        p = Path(env) / "board" if (Path(env) / "board").exists() else Path(env)
        if p.exists():
            return p
    desktop_dirs = [Path.home() / "Desktop"]
    cloud_parent = os.environ.get("One" + "Drive") or os.environ.get("One" + "DriveConsumer")
    if cloud_parent:
        desktop_dirs.insert(0, Path(cloud_parent) / "Desktop")
    for d in desktop_dirs:
        candidate = d / "RushRoyale_AI_Photos" / "board"
        if candidate.exists():
            return candidate
    return PROJECT_ROOT / "dataset" / "units"


USER_PHOTOS_DIR = _resolve_user_photos_dir()
DATASET_UNITS_DIR = PROJECT_ROOT / "dataset" / "units"
SYNTHETIC_DIR = PROJECT_ROOT / "dataset" / "synthetic_training"
OUTPUT_DIR = PROJECT_ROOT / "dataset" / "hybrid_training"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("BuildHybridDataset")

CLASSES = [
    "banshee", "bladedancer", "boreas", "chemist", "clock", "coldmage",
    "cultist", "demonhunter", "dryad", "harlequin", "inquisitor",
    "knightstatue", "mime", "monk", "priestess", "scrapper", "shaman",
    "sword", "trapper", "witch", "empty"
]


def isolate_unit_body(image: np.ndarray) -> np.ndarray:
    """Match UnitDetector's identity crop by removing borders and rank markers."""
    h, w = image.shape[:2]
    if h < 32 or w < 32:
        return image
    y1, y2 = int(h * 0.08), int(h * 0.70)
    x1, x2 = int(w * 0.08), int(w * 0.92)
    body = image[y1:y2, x1:x2]
    return body if body.size else image


def read_image_safe(path: Path | str, flags: int = cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    """Robust image reader supporting non-ASCII/Cyrillic file paths on Windows."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        buf = np.fromfile(str(p), dtype=np.uint8)
        if buf.size == 0:
            return None
        return cv2.imdecode(buf, flags)
    except Exception:
        return None


def write_image_safe(path: Path | str, image: np.ndarray, params: Optional[List[int]] = None) -> bool:
    """Robust image writer supporting non-ASCII/Cyrillic file paths on Windows."""
    try:
        if image is None or image.size == 0:
            return False
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        ext = p.suffix if p.suffix else ".png"
        success, buf = cv2.imencode(ext, image, params or [])
        if not success:
            return False
        buf.tofile(str(p))
        return True
    except Exception:
        return False


def augment_real_image(image: np.ndarray, target_size: int = 64) -> np.ndarray:
    """Apply realistic data augmentations to real board crops."""
    h, w = image.shape[:2]

    # 1. Random scale (+/- 8%)
    scale = random.uniform(0.92, 1.08)
    new_w = max(16, int(w * scale))
    new_h = max(16, int(h * scale))
    resized = cv2.resize(image, (new_w, new_h))

    # 2. Pad / Crop to target_size
    out = np.zeros((target_size, target_size, 3), dtype=np.uint8)
    border_color = np.median(image, axis=(0, 1)).astype(np.uint8)
    out[:] = border_color

    start_x = (target_size - new_w) // 2 + random.randint(-3, 3)
    start_y = (target_size - new_h) // 2 + random.randint(-3, 3)

    # Source & dest clipping
    src_x0 = max(0, -start_x)
    src_y0 = max(0, -start_y)
    dst_x0 = max(0, start_x)
    dst_y0 = max(0, start_y)

    copy_w = min(new_w - src_x0, target_size - dst_x0)
    copy_h = min(new_h - src_y0, target_size - dst_y0)

    if copy_w > 0 and copy_h > 0:
        out[dst_y0 : dst_y0 + copy_h, dst_x0 : dst_x0 + copy_w] = resized[src_y0 : src_y0 + copy_h, src_x0 : src_x0 + copy_w]

    # 3. Brightness / Contrast jitter
    alpha = random.uniform(0.85, 1.15)  # contrast
    beta = random.uniform(-15, 15)       # brightness
    out = cv2.convertScaleAbs(out, alpha=alpha, beta=beta)

    # 4. 50% Horizontal flip
    if random.random() < 0.5:
        out = cv2.flip(out, 1)

    return out


def build_dataset():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    images_dir = OUTPUT_DIR / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    target_samples_per_class = 150
    train_samples = []
    val_samples = []

    # Collect source images
    for cls_name in CLASSES:
        cls_dir = images_dir / cls_name
        cls_dir.mkdir(parents=True, exist_ok=True)

        # Look for real photos
        real_sources = []
        user_p = USER_PHOTOS_DIR / cls_name
        if user_p.exists():
            real_sources.extend([f for f in user_p.glob("*.*") if f.suffix.lower() in (".png", ".jpg", ".jpeg")])

        proj_p = DATASET_UNITS_DIR / cls_name
        if proj_p.exists():
            real_sources.extend([f for f in proj_p.glob("*.*") if f.suffix.lower() in (".png", ".jpg", ".jpeg")])

        real_sources = [f for f in real_sources if f.suffix.lower() in (".png", ".jpg", ".jpeg")]

        # Crops below MIN_TEMPLATE_PX (44 px) are upscaled mush: they teach the
        # model "blurry blob" instead of a unit silhouette.  Old clips produced
        # 30-32 px cells that slipped into dataset/units before the AUTOLABEL
        # guard existed, so filter them here as well.
        min_side = 44
        usable_sources = []
        dropped = 0
        for src in real_sources:
            img = read_image_safe(src)
            if img is None:
                continue
            if min(img.shape[:2]) < min_side:
                dropped += 1
                continue
            usable_sources.append(src)
        if dropped:
            logger.warning(
                "Class '%s': skipped %d crop(s) below %d px", cls_name, dropped, min_side
            )
        real_sources = usable_sources

        if len(real_sources) >= 5:
            logger.info(f"Class '{cls_name}': Found {len(real_sources)} real photos! Building leakage-free augmented set...")
            # 1. Split real source images first to prevent data leakage between train and val
            shuffled_sources = list(real_sources)
            random.Random(42).shuffle(shuffled_sources)
            n_val_sources = max(1, int(len(shuffled_sources) * 0.15))
            val_sources = shuffled_sources[:n_val_sources]
            train_sources = shuffled_sources[n_val_sources:]

            idx = 0
            # Validation set: clean unaugmented held-out real images
            for r_file in val_sources:
                im = read_image_safe(r_file)
                if im is None or im.size == 0:
                    continue
                im_body = isolate_unit_body(im)
                im_64 = cv2.resize(im_body, (64, 64))
                out_path = cls_dir / f"val_{idx:04d}.png"
                write_image_safe(out_path, im_64)
                rel_path = f"dataset/hybrid_training/images/{cls_name}/{out_path.name}"
                val_samples.append({"path": rel_path, "class": cls_name, "is_real": True})
                idx += 1

            # Training set: clean originals from train_sources
            cls_train_count = 0
            for r_file in train_sources:
                im = read_image_safe(r_file)
                if im is None or im.size == 0:
                    continue
                im_body = isolate_unit_body(im)
                im_64 = cv2.resize(im_body, (64, 64))
                out_path = cls_dir / f"real_{idx:04d}.png"
                write_image_safe(out_path, im_64)
                rel_path = f"dataset/hybrid_training/images/{cls_name}/{out_path.name}"
                train_samples.append({"path": rel_path, "class": cls_name, "is_real": True})
                cls_train_count += 1
                idx += 1

            # Augment training set up to target count using ONLY train_sources
            target_train_count = max(target_samples_per_class - len(val_sources), 10)
            while cls_train_count < target_train_count:
                src_choice = random.choice(train_sources)
                im = read_image_safe(src_choice)
                if im is None:
                    continue
                aug = augment_real_image(isolate_unit_body(im), 64)
                out_path = cls_dir / f"aug_{idx:04d}.png"
                write_image_safe(out_path, aug)
                rel_path = f"dataset/hybrid_training/images/{cls_name}/{out_path.name}"
                train_samples.append({"path": rel_path, "class": cls_name, "is_real": True})
                cls_train_count += 1
                idx += 1
        else:
            # Synthetic class: split synthetic sources into train and val
            train_sub = SYNTHETIC_DIR / "train" / cls_name
            val_sub = SYNTHETIC_DIR / "val" / cls_name
            synth_files = []
            if train_sub.exists():
                synth_files.extend(list(train_sub.glob("*.png")))
            if val_sub.exists():
                synth_files.extend(list(val_sub.glob("*.png")))
            logger.info(f"Class '{cls_name}': Using {len(synth_files)} synthetic samples.")

            random.Random(42).shuffle(synth_files)
            n_val = max(5, int(len(synth_files) * 0.15))
            val_synth = synth_files[:n_val]
            train_synth = synth_files[n_val:target_samples_per_class]

            idx = 0
            for s_file in val_synth:
                im = read_image_safe(s_file)
                if im is None:
                    continue
                im = isolate_unit_body(im)
                out_path = cls_dir / f"synth_val_{idx:04d}.png"
                write_image_safe(out_path, im)
                rel_path = f"dataset/hybrid_training/images/{cls_name}/{out_path.name}"
                val_samples.append({"path": rel_path, "class": cls_name, "is_real": False})
                idx += 1

            for s_file in train_synth:
                im = read_image_safe(s_file)
                if im is None:
                    continue
                im = isolate_unit_body(im)
                out_path = cls_dir / f"synth_{idx:04d}.png"
                write_image_safe(out_path, im)
                rel_path = f"dataset/hybrid_training/images/{cls_name}/{out_path.name}"
                train_samples.append({"path": rel_path, "class": cls_name, "is_real": False})
                idx += 1

    random.Random(42).shuffle(train_samples)
    random.Random(42).shuffle(val_samples)
    total_samples = len(train_samples) + len(val_samples)

    empty_classes = sorted(
        {c for c in CLASSES if not any(s["class"] == c for s in train_samples)}
    )
    if empty_classes:
        logger.error(
            "No training samples for %d class(es): %s. Run "
            "`python tools/generate_synthetic_dataset.py` first, otherwise the "
            "model silently learns only part of the roster.",
            len(empty_classes),
            ", ".join(empty_classes),
        )

    manifest = {
        "classes": CLASSES,
        "class_to_idx": {c: i for i, c in enumerate(CLASSES)},
        "total_samples": total_samples,
        "train_count": len(train_samples),
        "val_count": len(val_samples),
        "train_samples": train_samples,
        "val_samples": val_samples,
    }

    manifest_path = OUTPUT_DIR / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    logger.info(f"Dataset generated! Total: {total_samples} | Train: {len(train_samples)} | Val: {len(val_samples)}")
    return manifest_path


if __name__ == "__main__":
    build_dataset()
