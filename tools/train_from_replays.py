"""
CLI utility to inspect recorded match trajectories and train imitation policies.
Usage:
    python tools/train_from_replays.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.imitation_learner import train_from_logs


def main() -> int:
    parser = argparse.ArgumentParser(description="Train Rush Royale AI policy from recorded match logs.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data", help="Path to data directory")
    parser.add_argument("--min-samples", type=int, default=5, help="Minimum samples per deck model")
    args = parser.parse_args()

    res = train_from_logs(args.data_dir, min_samples=args.min_samples)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
