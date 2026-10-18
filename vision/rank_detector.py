"""
Rank detector for Rush Royale units (rank 1..7).

Why this rewrite
----------------
The old detector had problems that made it look "not working":
1. Fallback `return 1, 0.70` equals the 0.70 acceptance threshold, so every cell
   where pips were NOT found was reported as a *verified* rank 1.
2. Blob sizes were absolute pixels (2..60 px^2): they fit exactly one resolution.
3. Any bright, desaturated pixel group (sprite highlights, glows, tile border)
   counted as a pip.
4. No temporal filtering: a single frame with particles flipped the rank.

This version:
- rescales every cell to a fixed width, so all thresholds are resolution independent;
- finds small bright blobs with a top-hat filter (works on any background);
- keeps only the ROW of equal-sized, round, evenly spaced blobs centred under the unit;
- returns (0, 0.0) == "unknown" when there is no real evidence;
- exposes detect_rank_debug() to SEE what the detector sees;
- ships RankVoter for per-cell majority voting across frames.
"""

from __future__ import annotations

import collections
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

# ---- Geometry (fractions of the cell). VERIFY with detect_rank_debug(). -------
STRIP_Y0, STRIP_Y1 = 0.70, 0.98
STRIP_X0, STRIP_X1 = 0.12, 0.88          # keep symmetric: centre check assumes 0.5

# ---- Everything below is in "normalised pixels" (cell rescaled to NORM_WIDTH) --
NORM_WIDTH = 120
PIP_MIN_AREA, PIP_MAX_AREA = 5, 160
PIP_MIN_SIDE, PIP_MAX_SIDE = 2, 16
PIP_MIN_FILL = 0.45                      # blob area / bbox area (a circle ~0.78)
PIP_ASPECT = (0.5, 2.0)
ROW_TOLERANCE = 3.0                      # max |dy| between pips of one rank row
SIZE_RATIO = 2.5                         # pips in a row must have similar area
MAX_CENTER_OFFSET = 0.18                 # row centre vs strip centre (fraction of width)
MAX_SPACING_CV = 0.30                    # spacing irregularity for rows of >= 3 pips
TOPHAT_KERNEL = 17
TOPHAT_MIN = 35
MIN_PIP_GRAY = 150

# Rank 7 gold star
STAR_HSV_LO = (15, 100, 170)
STAR_HSV_HI = (40, 255, 255)
STAR_MIN_AREA, STAR_MAX_AREA = 20, 400
STAR_ASPECT = (0.70, 1.43)
STAR_CENTER_X = (0.35, 0.65)


class RankDetector:
    def __init__(self, confidence_threshold: float = 0.70):
        self.confidence_threshold = confidence_threshold

    # ------------------------------------------------------------------ public
    def detect_rank(self, cell_bgr: np.ndarray, is_occupied: bool) -> Tuple[int, float]:
        """
        Returns (rank, confidence).
        - empty cell            -> (0, 1.0)
        - no real pip evidence  -> (0, 0.0)   (UNKNOWN, never a fake rank 1)
        """
        if not is_occupied or cell_bgr is None or cell_bgr.size == 0:
            return 0, 1.0
        info = self._analyze(cell_bgr)
        return info["rank"], info["conf"]

    def detect_rank_debug(self, cell_bgr: np.ndarray) -> Tuple[int, float, np.ndarray]:
        """
        Returns (rank, conf, image). The image shows: the cell with the strip ROI
        (green), the strip with detected pips (red) / star (yellow), and the mask.
        Save it with cv2.imwrite and look at it - this is the fastest way to tune.
        """
        info = self._analyze(cell_bgr)
        if info["norm"] is None:
            return info["rank"], info["conf"], cell_bgr

        norm = info["norm"].copy()
        x0, y0, x1, y1 = info["box"]
        cv2.rectangle(norm, (x0, y0), (x1, y1), (0, 255, 0), 1)

        strip = info["strip"].copy()
        for b in info["row"]:
            x, y, bw, bh = b["box"]
            cv2.rectangle(strip, (x, y), (x + bw, y + bh), (0, 0, 255), 1)
        if info["star"] is not None:
            x, y, bw, bh = info["star"]["box"]
            cv2.rectangle(strip, (x, y), (x + bw, y + bh), (0, 255, 255), 1)

        mask = cv2.cvtColor(info["mask"], cv2.COLOR_GRAY2BGR)

        up = 4
        parts = [
            cv2.resize(p, None, fx=up, fy=up, interpolation=cv2.INTER_NEAREST)
            for p in (norm, strip, mask)
        ]
        width = max(p.shape[1] for p in parts)
        padded = [
            cv2.copyMakeBorder(p, 2, 2, 0, width - p.shape[1], cv2.BORDER_CONSTANT, value=(40, 40, 40))
            for p in parts
        ]
        header = np.zeros((28, width, 3), dtype=np.uint8)
        cv2.putText(
            header,
            f"rank={info['rank']} conf={info['conf']:.2f} {info['reason']}",
            (4, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA,
        )
        return info["rank"], info["conf"], np.vstack([header] + padded)

    # ---------------------------------------------------------------- internals
    def _analyze(self, cell_bgr: np.ndarray) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "rank": 0, "conf": 0.0, "reason": "",
            "norm": None, "box": None, "strip": None, "mask": None,
            "row": [], "star": None,
        }
        if cell_bgr is None or cell_bgr.size == 0:
            info["reason"] = "empty crop"
            return info
        if cell_bgr.ndim == 2:
            cell_bgr = cv2.cvtColor(cell_bgr, cv2.COLOR_GRAY2BGR)

        h, w = cell_bgr.shape[:2]
        if h < 20 or w < 20:
            info["reason"] = "cell too small"
            return info

        scale = NORM_WIDTH / float(w)
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
        norm = cv2.resize(cell_bgr, (NORM_WIDTH, max(1, int(round(h * scale)))), interpolation=interp)
        nh, nw = norm.shape[:2]

        x0, x1 = int(nw * STRIP_X0), int(nw * STRIP_X1)
        y0, y1 = int(nh * STRIP_Y0), int(nh * STRIP_Y1)
        strip = norm[y0:y1, x0:x1]
        info["norm"], info["box"], info["strip"] = norm, (x0, y0, x1, y1), strip
        if strip.size == 0 or strip.shape[0] < 6 or strip.shape[1] < 6:
            info["mask"] = np.zeros((1, 1), dtype=np.uint8)
            info["reason"] = "strip too small"
            return info

        gray = cv2.GaussianBlur(cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)

        # Small bright blobs on any background: top-hat + Otsu + absolute floors.
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (TOPHAT_KERNEL, TOPHAT_KERNEL))
        tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
        mask = np.zeros_like(gray)
        if int(tophat.max()) >= TOPHAT_MIN:
            otsu, _ = cv2.threshold(tophat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            thr = max(float(otsu), float(TOPHAT_MIN))
            mask = (((tophat >= thr) & (gray >= MIN_PIP_GRAY)).astype(np.uint8)) * 255
        info["mask"] = mask

        blobs = self._pip_blobs(mask)
        row, row_rank, row_conf, row_reason = self._best_row(blobs, strip.shape[1])
        info["row"] = row

        star = self._find_star(hsv)
        info["star"] = star

        # Decision. Several well-formed pips beat a star-coloured sprite part;
        # otherwise a centred gold star means rank 7.
        if star is not None and not (row_rank >= 2 and row_conf >= 0.85):
            info.update(rank=7, conf=0.92, reason="gold star")
        elif row_rank > 0:
            info.update(rank=row_rank, conf=row_conf, reason=row_reason)
        else:
            info.update(rank=0, conf=0.0, reason=row_reason or "no pips found")
        return info

    @staticmethod
    def _pip_blobs(mask: np.ndarray) -> List[Dict[str, Any]]:
        n, _, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        blobs: List[Dict[str, Any]] = []
        for i in range(1, n):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            if not (PIP_MIN_AREA <= area <= PIP_MAX_AREA):
                continue
            if not (PIP_MIN_SIDE <= bw <= PIP_MAX_SIDE and PIP_MIN_SIDE <= bh <= PIP_MAX_SIDE):
                continue
            if area / float(bw * bh) < PIP_MIN_FILL:
                continue
            if not (PIP_ASPECT[0] <= bw / float(bh) <= PIP_ASPECT[1]):
                continue
            blobs.append({"cx": float(cents[i][0]), "cy": float(cents[i][1]), "area": area, "box": (x, y, bw, bh)})
        return blobs

    @staticmethod
    def _best_row(blobs: List[Dict[str, Any]], strip_w: int):
        """Pick the horizontal row of similar blobs that looks most like rank pips."""
        if not blobs:
            return [], 0, 0.0, "no blobs"

        best: List[Dict[str, Any]] = []
        best_y = -1.0
        for anchor in blobs:
            row = [b for b in blobs if abs(b["cy"] - anchor["cy"]) <= ROW_TOLERANCE]
            med = float(np.median([b["area"] for b in row]))
            row = [b for b in row if med / SIZE_RATIO <= b["area"] <= med * SIZE_RATIO]
            mean_y = float(np.mean([b["cy"] for b in row])) if row else -1.0
            # more pips wins; on a tie the LOWER row wins (pips sit at the bottom)
            if len(row) > len(best) or (len(row) == len(best) and mean_y > best_y):
                best, best_y = row, mean_y

        best = sorted(best, key=lambda b: b["cx"])
        count = len(best)
        if count == 0:
            return [], 0, 0.0, "no row"
        if count > 6:
            return best, 0, 0.0, f"{count} blobs in row (noise)"

        offset = abs(float(np.mean([b["cx"] for b in best])) / float(strip_w) - 0.5)
        if offset > MAX_CENTER_OFFSET:
            return best, 0, 0.0, f"row off-centre ({offset:.2f})"

        if count == 1:
            conf, reason = 0.80, "1 pip"
        elif count == 2:
            conf, reason = 0.84, "2 pips"
        else:
            gaps = np.diff([b["cx"] for b in best])
            cv_gaps = float(np.std(gaps) / max(1e-6, float(np.mean(gaps))))
            if cv_gaps > MAX_SPACING_CV:
                return best, 0, 0.0, f"uneven spacing ({cv_gaps:.2f})"
            conf, reason = 0.93, f"{count} pips"
        return best, count, conf, reason

    @staticmethod
    def _find_star(hsv: np.ndarray) -> Optional[Dict[str, Any]]:
        gold = cv2.inRange(
            hsv, np.array(STAR_HSV_LO, dtype=np.uint8), np.array(STAR_HSV_HI, dtype=np.uint8)
        )
        gold = cv2.morphologyEx(gold, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, _, stats, cents = cv2.connectedComponentsWithStats(gold, connectivity=8)
        sw = float(hsv.shape[1])
        best: Optional[Dict[str, Any]] = None
        for i in range(1, n):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            if not (STAR_MIN_AREA <= area <= STAR_MAX_AREA):
                continue
            if not (STAR_ASPECT[0] <= bw / float(max(1, bh)) <= STAR_ASPECT[1]):
                continue
            if not (STAR_CENTER_X[0] <= float(cents[i][0]) / sw <= STAR_CENTER_X[1]):
                continue
            if best is None or area > best["area"]:
                best = {"area": area, "box": (x, y, bw, bh)}
        return best


class RankVoter:
    """
    Per-cell majority vote over the last `window` confident readings.
    A new rank must appear `min_votes` times before it replaces the stable one,
    so one frame of particles/glow can no longer fake a merge.
    """

    def __init__(self, window: int = 3, min_votes: int = 2, threshold: float = 0.70):
        self.window = window
        self.min_votes = min_votes
        self.threshold = threshold
        self._hist: Dict[str, Deque[int]] = collections.defaultdict(lambda: collections.deque(maxlen=self.window))
        self._stable: Dict[str, int] = {}

    def update(self, label: str, rank: int, conf: float) -> Tuple[int, float]:
        hist = self._hist[label]
        if rank > 0 and conf >= self.threshold:
            hist.append(rank)
        if hist:
            value, votes = collections.Counter(hist).most_common(1)[0]
            if votes >= self.min_votes:
                self._stable[label] = value
        stable = self._stable.get(label, 0)
        return stable, (0.90 if stable > 0 else 0.0)

    def clear(self, label: Optional[str] = None) -> None:
        if label is None:
            self._hist.clear()
            self._stable.clear()
        else:
            self._hist.pop(label, None)
            self._stable.pop(label, None)
