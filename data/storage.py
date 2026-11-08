"""
Media storage manager: persists and retrieves screenshots organized by match.
"""

from __future__ import annotations

import logging
import json
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("ScreenshotStorage")


class ScreenshotStorage:
    def __init__(self, base_dir: Path | str):
        self.base_dir = Path(base_dir)
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.error(f"Failed to create screenshot base directory {self.base_dir}: {e}")

    def get_match_dir(self, match_id: str) -> Path:
        p = self.base_dir / match_id
        try:
            p.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.error(f"Failed to create match directory {p}: {e}")
        return p

    def save_screenshot(
        self,
        match_id: str,
        frame: np.ndarray,
        tag: str = "frame",
        timestamp: Optional[float] = None,
    ) -> Optional[str]:
        """
        Saves a frame as a JPEG image and returns the file path.
        Never throws unhandled exceptions; returns None on failure.
        """
        if frame is None or frame.size == 0:
            return None

        try:
            ts = timestamp or time.time()
            folder = self.get_match_dir(match_id)
            filename = f"{tag}_{int(ts * 1000)}.jpg"
            filepath = folder / filename

            # JPEG quality 85 for good visual fidelity and small storage footprint
            success, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if success:
                filepath.write_bytes(encoded.tobytes())
            if success:
                return str(filepath)
            logger.warning(f"cv2.imwrite returned False for {filepath}")
            return None
        except Exception as e:
            logger.error(f"Failed to save screenshot for match {match_id}: {e}")
            return None

    def save_replay(
        self,
        match_id: str,
        event: dict,
        stride: int = 1,
        quality: int = 85,
    ) -> str:
        """Persist a clip as individual JPEGs plus an index; errors reach the DB worker.

        Frames arrive at capture resolution now.  ``stride`` keeps the on-disk
        cost sane: a board changes on actions, not on every frame, and the
        AUTOLABEL scanner skips identical-board frames anyway.
        """
        action = event["action"]
        folder = self.get_match_dir(match_id) / "replays" / action.action_id
        folder.mkdir(parents=True, exist_ok=True)
        stride = max(1, int(stride))
        # Never thin out a short clip: the pre/post window may only hold a few
        # frames, and half of them is not a clip anymore.
        if len(event["frames"]) <= 10:
            stride = 1
        frames = []
        saved = 0
        for idx, bf in enumerate(event["frames"]):
            if stride > 1 and idx % stride:
                continue
            filename = f"{idx:05d}.jpg"
            path = folder / filename
            ok, encoded = cv2.imencode(".jpg", bf.frame, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
            if not ok:
                raise IOError(f"Could not encode replay frame {path}")
            path.write_bytes(encoded.tobytes())
            saved += 1
            frames.append({"file": filename, "timestamp": bf.timestamp, "state": bf.state.to_dict()})
        if not saved:
            raise IOError(f"Replay clip {action.action_id} had no frames to write")
        index = {"action_id": action.action_id, "timestamp": event["timestamp"],
                 "pre_window_complete": event["pre_window_complete"],
                 "post_window_complete": event["post_window_complete"], "frames": frames}
        path = folder / "index.json"
        temp = folder / "index.tmp"
        temp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
        return str(path)
