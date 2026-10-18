"""Train an experimental MobileNetV3-Small unit classifier.

This script deliberately writes separate artifacts and never replaces the
working UnitCNN model.  It consumes the same cropped hybrid manifest used by
the current classifier so the comparison is meaningful.
"""

from __future__ import annotations

import csv
import json
import logging
import random
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

PROJECT_ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("TrainMobileNetClassifier")


def seed_everything(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


class HybridDataset(Dataset):
    def __init__(self, samples: List[dict], class_to_idx: Dict[str, int], train: bool):
        self.samples = samples
        self.class_to_idx = class_to_idx
        self.train = train

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, index: int) -> Tuple[torch.Tensor, int]:
        item = self.samples[index]
        path = PROJECT_ROOT / item["path"]
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            image = np.zeros((64, 64, 3), dtype=np.uint8)
        image = cv2.cvtColor(cv2.resize(image, (64, 64)), cv2.COLOR_BGR2RGB)

        if self.train:
            if random.random() < 0.5:
                image = cv2.flip(image, 1)
            angle = random.uniform(-8.0, 8.0)
            matrix = cv2.getRotationMatrix2D((32, 32), angle, random.uniform(0.96, 1.04))
            image = cv2.warpAffine(image, matrix, (64, 64), borderMode=cv2.BORDER_REFLECT_101)
            alpha = random.uniform(0.90, 1.10)
            beta = random.uniform(-12.0, 12.0)
            image = cv2.convertScaleAbs(image, alpha=alpha, beta=beta)
            if random.random() < 0.25:
                noise = np.random.normal(0.0, 2.5, image.shape).astype(np.float32)
                image = np.clip(image.astype(np.float32) + noise, 0, 255).astype(np.uint8)

        tensor = torch.from_numpy(image).permute(2, 0, 1).float() / 255.0
        tensor = (tensor - torch.tensor([0.485, 0.456, 0.406])[:, None, None]) / torch.tensor(
            [0.229, 0.224, 0.225]
        )[:, None, None]
        return tensor, self.class_to_idx[item["class"]]


def build_model(num_classes: int) -> tuple[nn.Module, bool]:
    pretrained = True
    try:
        model = mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.DEFAULT)
    except Exception as exc:
        logger.warning("Could not load ImageNet weights (%s); training from scratch.", exc)
        model = mobilenet_v3_small(weights=None)
        pretrained = False
    in_features = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_features, num_classes)
    return model, pretrained


def write_confusion_matrix(
    labels: List[int], predictions: List[int], classes: List[str], output_path: Path
) -> None:
    matrix = np.zeros((len(classes), len(classes)), dtype=np.int64)
    for truth, prediction in zip(labels, predictions):
        matrix[truth, prediction] += 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["true\\pred", *classes])
        for name, row in zip(classes, matrix):
            writer.writerow([name, *row.tolist()])
    with output_path.with_suffix(".json").open("w", encoding="utf-8") as handle:
        json.dump({"classes": classes, "matrix": matrix.tolist()}, handle, indent=2)


def train(epochs: int = 8, batch_size: int = 64) -> None:
    seed_everything()
    manifest_path = PROJECT_ROOT / "dataset/hybrid_training/manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    classes = data["classes"]
    class_to_idx = {name: index for index, name in enumerate(classes)}
    train_set = HybridDataset(data["train_samples"], class_to_idx, train=True)
    val_set = HybridDataset(data["val_samples"], class_to_idx, train=False)
    train_loader = DataLoader(train_set, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_set, batch_size=batch_size, shuffle=False, num_workers=0)

    model, pretrained = build_model(len(classes))
    device = torch.device("cpu")
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-4, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    criterion = nn.CrossEntropyLoss()
    best_acc = -1.0
    best_state = None
    best_predictions: List[int] = []
    best_labels: List[int] = []

    logger.info("Training MobileNetV3-Small on CPU: %d train / %d val, pretrained=%s", len(train_set), len(val_set), pretrained)
    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        train_correct = 0
        train_total = 0
        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad(set_to_none=True)
            logits = model(images)
            loss = criterion(logits, labels)
            loss.backward()
            optimizer.step()
            train_loss += float(loss.item()) * labels.size(0)
            train_correct += int((logits.argmax(1) == labels).sum())
            train_total += labels.size(0)

        model.eval()
        labels_seen: List[int] = []
        predictions: List[int] = []
        with torch.no_grad():
            for images, labels in val_loader:
                logits = model(images.to(device))
                labels_seen.extend(labels.tolist())
                predictions.extend(logits.argmax(1).tolist())
        val_acc = float(np.mean(np.asarray(labels_seen) == np.asarray(predictions)))
        scheduler.step()
        logger.info(
            "Epoch %02d/%02d | loss %.4f | train %.1f%% | val %.1f%%",
            epoch, epochs, train_loss / max(1, train_total),
            100.0 * train_correct / max(1, train_total), 100.0 * val_acc,
        )
        if val_acc > best_acc:
            best_acc = val_acc
            best_state = {key: value.cpu().clone() for key, value in model.state_dict().items()}
            best_labels, best_predictions = labels_seen, predictions

    if best_state is None:
        raise RuntimeError("Training did not produce a checkpoint")
    model.load_state_dict(best_state)
    models_dir = PROJECT_ROOT / "models"
    models_dir.mkdir(exist_ok=True)
    torch.save(model.state_dict(), models_dir / "unit_classifier_mobilenet.pt")

    onnx_path = models_dir / "unit_classifier_mobilenet.onnx"
    model.eval()
    torch.onnx.export(
        model,
        torch.randn(1, 3, 64, 64),
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch_size"}, "logits": {0: "batch_size"}},
        dynamo=False,
    )
    classes_path = models_dir / "unit_classes_mobilenet.json"
    classes_path.write_text(json.dumps({
        "classes": classes,
        "class_to_idx": class_to_idx,
        "best_val_acc": round(best_acc, 4),
        "input_size": 64,
        "pretrained": pretrained,
    }, indent=2), encoding="utf-8")
    write_confusion_matrix(best_labels, best_predictions, classes, PROJECT_ROOT / "reports/mobilenet_confusion_matrix.csv")
    logger.info("Saved experimental artifacts: %s (val %.1f%%)", onnx_path, 100.0 * best_acc)


if __name__ == "__main__":
    train()
