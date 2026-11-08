"""
Unit Classifier Training and ONNX Exporter for Rush Royale.
Trains a lightweight, high-speed Convolutional Neural Network (CNN)
on the synthetic dataset and exports it directly to models/unit_classifier.onnx.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

PROJECT_ROOT = Path(__file__).resolve().parent.parent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("TrainUnitClassifier")


class UnitCNN(nn.Module):
    """Ultra-lightweight CNN for cell classification (inference < 1ms)."""

    def __init__(self, num_classes: int):
        super().__init__()
        self.features = nn.Sequential(
            # Block 1: 64x64 -> 32x32
            nn.Conv2d(3, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            # Block 2: 32x32 -> 16x16
            nn.Conv2d(32, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            # Block 3: 16x16 -> 8x8
            nn.Conv2d(64, 128, kernel_size=3, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            # Block 4: 8x8 -> 4x4
            nn.Conv2d(128, 128, kernel_size=3, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((2, 2)),
        )
        self.classifier = nn.Sequential(
            nn.Dropout(0.25),
            nn.Linear(128 * 2 * 2, 128),
            nn.ReLU(inplace=True),
            nn.Linear(128, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        feat = self.features(x)
        feat = feat.view(feat.size(0), -1)
        return self.classifier(feat)


class UnitDataset(Dataset):
    def __init__(self, samples: List[dict], class_to_idx: dict):
        self.samples = samples
        self.class_to_idx = class_to_idx

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int]:
        item = self.samples[idx]
        img_path = PROJECT_ROOT / item["path"]
        img = cv2.imread(str(img_path))
        if img is None:
            # Fallback black image
            img = np.zeros((64, 64, 3), dtype=np.uint8)
        else:
            img = cv2.resize(img, (64, 64))

        # Convert BGR -> RGB and normalize to [-1, 1]
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(img).permute(2, 0, 1).float() / 127.5 - 1.0

        label_idx = self.class_to_idx[item["class"]]
        return tensor, label_idx


def train_and_export(
    manifest_path: str = "dataset/synthetic_training/manifest.json",
    output_onnx: str = "models/unit_classifier.onnx",
    output_classes: str = "models/unit_classes.json",
    epochs: int = 6,
    batch_size: int = 64,
    lr: float = 0.001,
) -> None:
    manifest_file = PROJECT_ROOT / manifest_path
    if not manifest_file.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_file}")

    with open(manifest_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    classes = data["classes"]
    class_to_idx = {cls_name: i for i, cls_name in enumerate(classes)}
    num_classes = len(classes)

    train_data = UnitDataset(data["train_samples"], class_to_idx)
    val_data = UnitDataset(data["val_samples"], class_to_idx)

    train_loader = DataLoader(train_data, batch_size=batch_size, shuffle=True, drop_last=True)
    val_loader = DataLoader(val_data, batch_size=batch_size, shuffle=False)

    # drop_last=True means a set smaller than one batch yields zero batches.
    # The run used to train nothing and then crash with ZeroDivisionError while
    # logging, losing the model and the reason.
    if len(train_loader) == 0:
        raise ValueError(
            f"Training set has {len(train_data)} samples, but batch_size={batch_size} "
            "with drop_last=True produces no full batch. Add samples or lower --batch-size."
        )
    if len(val_loader) == 0:
        logger.warning(
            "Validation set has %d samples; accuracy will not be measured", len(val_data)
        )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    logger.info(f"Training on device: {device} | Classes: {num_classes}")

    model = UnitCNN(num_classes).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)

    best_val_acc = 0.0

    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        train_correct = 0
        total_train = 0

        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            outputs = model(images)
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()

            train_loss += loss.item() * images.size(0)
            preds = outputs.argmax(dim=1)
            train_correct += (preds == labels).sum().item()
            total_train += labels.size(0)

        train_acc = train_correct / max(1, total_train)

        # Validation
        model.eval()
        val_correct = 0
        total_val = 0
        with torch.no_grad():
            for images, labels in val_loader:
                images, labels = images.to(device), labels.to(device)
                outputs = model(images)
                preds = outputs.argmax(dim=1)
                val_correct += (preds == labels).sum().item()
                total_val += labels.size(0)

        val_acc = val_correct / max(1, total_val)
        logger.info(
            f"Epoch [{epoch:02d}/{epochs:02d}] "
            f"Train Loss: {train_loss / max(1, total_train):.4f} | "
            f"Train Acc: {train_acc * 100:.1f}% | "
            f"Val Acc: {val_acc * 100:.1f}%"
        )
        if val_acc > best_val_acc:
            best_val_acc = val_acc

    # Save models directory
    models_dir = PROJECT_ROOT / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    # Save PyTorch weights
    pt_path = models_dir / "unit_classifier.pt"
    torch.save(model.state_dict(), str(pt_path))
    logger.info(f"Saved PyTorch model weights to {pt_path}")

    # Export to ONNX
    model.eval()
    dummy_input = torch.randn(1, 3, 64, 64, device=device)
    onnx_path = PROJECT_ROOT / output_onnx

    torch.onnx.export(
        model,
        dummy_input,
        str(onnx_path),
        export_params=True,
        opset_version=14,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch_size"}, "logits": {0: "batch_size"}},
        dynamo=False,
    )
    logger.info(f"Exported ONNX model to {onnx_path} (Best Val Acc: {best_val_acc * 100:.1f}%)")

    # Save class mapping
    classes_path = PROJECT_ROOT / output_classes
    with open(classes_path, "w", encoding="utf-8") as f:
        json.dump({
            "classes": classes,
            "class_to_idx": class_to_idx,
            "best_val_acc": round(best_val_acc, 4),
        }, f, indent=2)
    logger.info(f"Saved class mappings to {classes_path}")


if __name__ == "__main__":
    hybrid_manifest = "dataset/hybrid_training/manifest.json"
    target_manifest = hybrid_manifest if (PROJECT_ROOT / hybrid_manifest).exists() else "dataset/synthetic_training/manifest.json"
    train_and_export(manifest_path=target_manifest, epochs=8)
