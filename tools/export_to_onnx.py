"""
Exports saved unit_classifier.pt to unit_classifier.onnx with UTF-8 console encoding.
"""

import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import json
import torch

from tools.train_unit_classifier import UnitCNN

def export():
    manifest_path = PROJECT_ROOT / "dataset/synthetic_training/manifest.json"
    with open(manifest_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    classes = data["classes"]
    class_to_idx = {cls_name: i for i, cls_name in enumerate(classes)}
    num_classes = len(classes)

    model = UnitCNN(num_classes)
    weights_path = PROJECT_ROOT / "models/unit_classifier.pt"
    state_dict = torch.load(str(weights_path), map_location="cpu")
    model.load_state_dict(state_dict)
    model.eval()

    dummy_input = torch.randn(1, 3, 64, 64)
    onnx_path = PROJECT_ROOT / "models/unit_classifier.onnx"

    # Use legacy TorchScript-based exporter to avoid dynamo/onnxscript unicode print issues
    torch.onnx.export(
        model,
        dummy_input,
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch_size"}, "logits": {0: "batch_size"}},
        dynamo=False,
    )

    classes_path = PROJECT_ROOT / "models/unit_classes.json"
    with open(classes_path, "w", encoding="utf-8") as f:
        json.dump({
            "classes": classes,
            "class_to_idx": class_to_idx,
            # This script only converts weights; it never evaluates them.
            # Writing 1.0 here made every export look 100% accurate.
            "best_val_acc": None,
            "best_val_acc_note": "Not measured by export_to_onnx; use the training log",
        }, f, indent=2)

    print(f"SUCCESS: Exported ONNX to {onnx_path}")
    print(f"SUCCESS: Saved classes to {classes_path}")

if __name__ == "__main__":
    export()
