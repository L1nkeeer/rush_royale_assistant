"""
ONNX Runtime Unit Classifier for Rush Royale board cells.
Provides sub-millisecond neural network inference on CPU/GPU.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

try:
    import onnxruntime as ort
    HAS_ORT = True
except ImportError:
    HAS_ORT = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("UnitClassifierONNX")


class UnitClassifierONNX:
    """Fast ONNX-based classifier for Rush Royale pawn recognition."""

    MODEL_PRESETS = {
        "unitcnn": ("models/unit_classifier.onnx", "models/unit_classes.json"),
        "mobilenet": ("models/unit_classifier_mobilenet.onnx", "models/unit_classes_mobilenet.json"),
    }

    def __init__(
        self,
        model_name: str = "unitcnn",
        model_path: Optional[str] = None,
        classes_path: Optional[str] = None,
    ):
        requested_name = (model_name or "unitcnn").strip().lower()
        if model_path is None or classes_path is None:
            preset = self.MODEL_PRESETS.get(requested_name)
            if preset is None:
                logger.warning("Unknown classifier_model '%s'; falling back to unitcnn", model_name)
                requested_name = "unitcnn"
                preset = self.MODEL_PRESETS[requested_name]
            model_path, classes_path = preset
        self.model_name = requested_name
        self.model_path = PROJECT_ROOT / model_path
        self.classes_path = PROJECT_ROOT / classes_path
        if (
            self.model_name != "unitcnn"
            and (not self.model_path.exists() or not self.classes_path.exists())
        ):
            logger.warning(
                "Selected %s model is unavailable; falling back to unitcnn",
                self.model_name,
            )
            self.model_name = "unitcnn"
            fallback_model, fallback_classes = self.MODEL_PRESETS["unitcnn"]
            self.model_path = PROJECT_ROOT / fallback_model
            self.classes_path = PROJECT_ROOT / fallback_classes
        self.session: Optional[ort.InferenceSession] = None
        self.classes: List[str] = []
        self.class_to_idx: Dict[str, int] = {}
        self.normalization = "unit"
        self.is_available = False

        self._load_model()

    def _load_model(self) -> bool:
        if not HAS_ORT:
            logger.warning("onnxruntime is not installed. ONNX classifier disabled.")
            return False

        if not self.model_path.exists() or not self.classes_path.exists():
            logger.debug(f"Model or classes file not found at {self.model_path}")
            return False

        try:
            with open(self.classes_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.classes = data.get("classes", [])
            self.class_to_idx = data.get("class_to_idx", {})
            self.normalization = data.get(
                "normalization",
                "imagenet" if "mobilenet" in self.model_path.stem.lower() else "unit",
            )

            # Configure high-performance CPU inference
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            self.session = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self.is_available = True
            logger.info(
                "Loaded %s classifier (%d classes, %s normalization) from %s",
                self.model_name,
                len(self.classes),
                self.normalization,
                self.model_path,
            )
            return True
        except Exception as e:
            logger.error(f"Failed to load ONNX model: {e}", exc_info=True)
            self.is_available = False
            return False

    def _preprocess(self, cell_bgr: np.ndarray) -> np.ndarray:
        """Preprocesses single BGR crop to (3, 64, 64) normalized float32 tensor."""
        if cell_bgr is None or cell_bgr.size == 0:
            return np.zeros((3, 64, 64), dtype=np.float32)

        resized = cv2.resize(cell_bgr, (64, 64))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        tensor = rgb.astype(np.float32) / 255.0
        if self.normalization == "imagenet":
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            tensor = (tensor - mean.reshape(1, 1, 3)) / std.reshape(1, 1, 3)
        else:
            tensor = tensor * 2.0 - 1.0
        return np.transpose(tensor, (2, 0, 1))

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        exp = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
        return exp / np.sum(exp, axis=-1, keepdims=True)

    def classify_cells_batch(
        self, cells_bgr: List[np.ndarray]
    ) -> List[Tuple[str, float, List[Dict[str, Any]]]]:
        """
        Classifies multiple board cells in a single batch (e.g. all 15 board cells).
        Returns: list of (predicted_class, confidence, top_5)
        """
        if not self.is_available or self.session is None or not cells_bgr:
            return [("UNKNOWN", 0.0, []) for _ in cells_bgr]

        tensors = [self._preprocess(c) for c in cells_bgr]
        batch = np.stack(tensors, axis=0)  # Shape: (B, 3, 64, 64)

        try:
            inputs = {self.session.get_inputs()[0].name: batch}
            logits = self.session.run(None, inputs)[0]
            probs = self._softmax(logits)

            results = []
            for i in range(len(cells_bgr)):
                p = probs[i]
                sorted_indices = np.argsort(p)[::-1]

                best_idx = sorted_indices[0]
                best_class = self.classes[best_idx]
                best_conf = float(p[best_idx])

                top_5 = []
                for idx in sorted_indices[:5]:
                    top_5.append({
                        "unit": self.classes[idx],
                        "confidence": round(float(p[idx]), 3),
                    })

                results.append((best_class, best_conf, top_5))

            return results
        except Exception as e:
            logger.error(f"Error during ONNX batch inference: {e}")
            return [("UNKNOWN", 0.0, []) for _ in cells_bgr]

    def classify_cell(
        self, cell_bgr: np.ndarray
    ) -> Tuple[str, float, List[Dict[str, Any]]]:
        """Classifies a single cell crop."""
        res = self.classify_cells_batch([cell_bgr])
        return res[0]
