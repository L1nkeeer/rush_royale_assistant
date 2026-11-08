"""
Benchmark UnitCNN vs MobileNetV3-Small on all 367 unique real photos.
Tests raw vs cropped inputs, measures latency on CPU, and builds confusion matrices.
"""

from __future__ import annotations

import hashlib
import json
import time
import os
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
import onnxruntime as ort

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_board_dir() -> Path:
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
    return PROJECT_ROOT / "dataset" / "real_samples" / "board_states"


BOARD_DIR = _resolve_board_dir()
UNITS_DIR = PROJECT_ROOT / "dataset" / "units"

CLASSES_DECK = ["shaman", "witch", "clock", "coldmage", "priestess", "empty"]


def read_image_safe(path: Path) -> np.ndarray | None:
    """Read Windows paths with Cyrillic names as well as ordinary paths."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except Exception:
        return None


def collect_unique_images() -> Dict[str, List[Path]]:
    images_by_class = defaultdict(list)
    seen_hashes = set()

    def file_hash(p: Path) -> str:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    # 1. From board_dir
    for c in CLASSES_DECK:
        p = BOARD_DIR / c
        if p.exists():
            for f in p.rglob("*.*"):
                if f.suffix.lower() in (".png", ".jpg", ".jpeg"):
                    h = file_hash(f)
                    if h not in seen_hashes:
                        seen_hashes.add(h)
                        images_by_class[c].append(f)

    # 2. From dataset/units
    for c in CLASSES_DECK:
        p = UNITS_DIR / c
        if p.exists():
            for f in p.glob("*.png"):
                h = file_hash(f)
                if h not in seen_hashes:
                    seen_hashes.add(h)
                    images_by_class[c].append(f)

    return images_by_class


def crop_body(img: np.ndarray) -> np.ndarray:
    """Crops bottom 30% and outer 8% margins."""
    h, w = img.shape[:2]
    if h < 32 or w < 32:
        return img
    y1 = int(h * 0.08)
    y2 = int(h * 0.70)
    x1 = int(w * 0.08)
    x2 = int(w * 0.92)
    crop = img[y1:y2, x1:x2]
    return crop if crop.size > 0 else img


def preprocess_unitcnn(img_bgr: np.ndarray, crop: bool = False) -> np.ndarray:
    if crop:
        img_bgr = crop_body(img_bgr)
    resized = cv2.resize(img_bgr, (64, 64))
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
    tensor = (rgb.astype(np.float32) / 127.5) - 1.0
    return np.transpose(tensor, (2, 0, 1))


def preprocess_mobilenet(img_bgr: np.ndarray, crop: bool = False) -> np.ndarray:
    if crop:
        img_bgr = crop_body(img_bgr)
    resized = cv2.resize(img_bgr, (64, 64))
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
    tensor = rgb.astype(np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)
    tensor = (tensor - mean) / std
    return np.transpose(tensor, (2, 0, 1))


def benchmark_model(
    model_path: Path,
    classes_path: Path,
    preprocess_fn,
    dataset: Dict[str, List[Path]],
    crop: bool,
    model_name: str,
):
    with open(classes_path, "r", encoding="utf-8") as f:
        classes = json.load(f)["classes"]

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name

    results = []
    matrix = defaultdict(lambda: defaultdict(int))
    correct = 0
    total = 0

    # Measure latency on batches of 15
    dummy_batch = np.zeros((15, 3, 64, 64), dtype=np.float32)
    # Warmup
    for _ in range(10):
        session.run(None, {input_name: dummy_batch})

    times = []
    for _ in range(50):
        t0 = time.perf_counter()
        session.run(None, {input_name: dummy_batch})
        t1 = time.perf_counter()
        times.append((t1 - t0) * 1000)
    avg_latency_ms = float(np.mean(times))

    # Evaluate on full dataset
    for true_cls, files in dataset.items():
        for f in files:
            img = read_image_safe(f)
            if img is None:
                continue
            tensor = preprocess_fn(img, crop=crop)
            batch = np.expand_dims(tensor, axis=0)
            logits = session.run(None, {input_name: batch})[0]
            pred_idx = int(np.argmax(logits[0]))
            pred_cls = classes[pred_idx]

            matrix[true_cls][pred_cls] += 1
            if pred_cls == true_cls:
                correct += 1
            total += 1

    acc = (correct / total) * 100.0 if total > 0 else 0.0

    print(f"\n==========================================")
    print(f"MODEL: {model_name} (Crop: {crop})")
    print("SET:   training material (ceiling, not generalisation)")
    print(f"Batch-15 Latency (CPU): {avg_latency_ms:.2f} ms")
    print(f"Overall Accuracy: {correct}/{total} ({acc:.2f}%)  [training set]")
    print(f"------------------------------------------")
    print(f"{'Class':<12} | {'Correct':<8} | {'Total':<6} | {'Accuracy':<8}")
    print(f"------------------------------------------")
    for c in CLASSES_DECK:
        c_corr = matrix[c][c]
        c_tot = sum(matrix[c].values())
        c_acc = (c_corr / c_tot * 100.0) if c_tot > 0 else 0.0
        print(f"{c:<12} | {c_corr:<8} | {c_tot:<6} | {c_acc:.1f}%")

    print(f"------------------------------------------")
    print(f"Shaman vs Witch Confusion:")
    print(f"  - Shaman predicted as Witch: {matrix['shaman']['witch']} / {sum(matrix['shaman'].values())}")
    print(f"  - Witch predicted as Shaman: {matrix['witch']['shaman']} / {sum(matrix['witch'].values())}")
    print(f"==========================================\n")

    return {
        "model": model_name,
        "crop": crop,
        # These images are the model's own training material (models/*.onnx is
        # trained on dataset/units plus the user photo folder).  The number below
        # is a training-set ceiling, not a generalisation estimate; for a real
        # figure use tools/evaluate_unit_dataset.py, which holds out whole captures.
        "evaluation_set": "TRAIN_SET_CEILING (not a generalisation estimate)",
        "latency_ms": avg_latency_ms,
        "accuracy": acc,
        "correct": correct,
        "total": total,
        "matrix": {k: dict(v) for k, v in matrix.items()},
    }


def main():
    dataset = collect_unique_images()
    total_imgs = sum(len(v) for v in dataset.values())
    print(f"Loaded {total_imgs} unique real-world images for benchmarking across 6 deck classes.")

    # 1. Baseline UnitCNN (uncropped - current production state)
    res_unitcnn_raw = benchmark_model(
        PROJECT_ROOT / "models/unit_classifier.onnx",
        PROJECT_ROOT / "models/unit_classes.json",
        preprocess_unitcnn,
        dataset,
        crop=False,
        model_name="UnitCNN (Current Production, Raw Input)",
    )

    # 2. Baseline UnitCNN (with bottom 30% crop)
    res_unitcnn_cropped = benchmark_model(
        PROJECT_ROOT / "models/unit_classifier.onnx",
        PROJECT_ROOT / "models/unit_classes.json",
        preprocess_unitcnn,
        dataset,
        crop=True,
        model_name="UnitCNN (With 30% Rank-Dot Crop)",
    )

    # 3. Challenger MobileNetV3-Small (uncropped)
    res_mobilenet_raw = benchmark_model(
        PROJECT_ROOT / "models/unit_classifier_mobilenet.onnx",
        PROJECT_ROOT / "models/unit_classes_mobilenet.json",
        preprocess_mobilenet,
        dataset,
        crop=False,
        model_name="MobileNetV3-Small (Raw Input)",
    )

    # 4. Challenger MobileNetV3-Small (with bottom 30% crop)
    res_mobilenet_cropped = benchmark_model(
        PROJECT_ROOT / "models/unit_classifier_mobilenet.onnx",
        PROJECT_ROOT / "models/unit_classes_mobilenet.json",
        preprocess_mobilenet,
        dataset,
        crop=True,
        model_name="MobileNetV3-Small (With 30% Rank-Dot Crop)",
    )

    # Save results to reports
    out_file = PROJECT_ROOT / "reports/full_benchmark_comparison.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(
            [res_unitcnn_raw, res_unitcnn_cropped, res_mobilenet_raw, res_mobilenet_cropped],
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"Detailed benchmark saved to {out_file}")


if __name__ == "__main__":
    main()
