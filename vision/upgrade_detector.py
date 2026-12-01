"""Recognition of the five upgrade labels in the deck strip.

The level is shown by the small ``L1`` … ``L5``/``MAX`` badge at the top-left
of each card.  The lower part of the card contains mana and character art and
must not be interpreted as upgrade pips.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import cv2
import numpy as np


class UpgradeDetector:
    def __init__(self, confidence_threshold: float = 0.70):
        self.confidence_threshold = confidence_threshold
        self._last_levels: Dict[int, int] = {}
        self._last_signatures: Dict[int, np.ndarray] = {}

    def reset(self) -> None:
        self._last_levels.clear()
        self._last_signatures.clear()

    @staticmethod
    def _badge_mask(card_bgr: np.ndarray) -> Optional[np.ndarray]:
        """Return a binary mask for the white level badge glyphs."""
        if card_bgr is None or card_bgr.size == 0:
            return None
        h, w = card_bgr.shape[:2]
        if h < 10 or w < 20:
            return None
        badge = card_bgr[: min(14, h), : min(38, w)]
        gray = cv2.cvtColor(badge, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(badge, cv2.COLOR_BGR2HSV)
        mask = ((gray >= 165) & (hsv[:, :, 1] <= 105)).astype(np.uint8) * 255
        # The light card frame touches the crop border; it is not the label.
        if mask.shape[0] > 2 and mask.shape[1] > 2:
            mask[0, :] = 0
            mask[:, 0] = 0
            mask[:, -1] = 0
        return mask

    @classmethod
    def _badge_signature(cls, card_bgr: np.ndarray) -> Optional[np.ndarray]:
        mask = cls._badge_mask(card_bgr)
        return cv2.resize(mask, (38, 14), interpolation=cv2.INTER_NEAREST) if mask is not None else None

    @classmethod
    def _read_badge(cls, card_bgr: np.ndarray) -> Tuple[Optional[int], float]:
        """Read an unambiguous L1 or MAX badge."""
        mask = cls._badge_mask(card_bgr)
        if mask is None:
            return None, 0.0
        n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        comps = []
        for idx in range(1, n):
            x, y, w, h, area = stats[idx]
            if h >= 5 and area >= 10:
                comps.append((int(x), int(y), int(w), int(h), int(area)))
        if not comps:
            return None, 0.0
        # Ignore thin white card-frame slivers touching the left crop edge (x <= 3, w <= 6)
        glyphs = [c for c in comps if not (c[0] <= 3 and c[2] <= 6)]
        if not glyphs:
            return None, 0.0
        total_x1 = min(c[0] for c in glyphs)
        total_x2 = max(c[0] + c[2] for c in glyphs)
        total_area = sum(c[4] for c in glyphs)
        # Check MAX first.  Its right-most letter can otherwise look like the
        # narrow digit 1 and incorrectly reset a maxed card to level one.
        if total_x2 - total_x1 >= 20 and total_area >= 95:
            return 5, 0.90
        digit = [c for c in glyphs if 12 <= c[0] <= 31 and c[2] <= 9 and c[3] >= 6]
        if digit:
            _, _, width, _, area = max(digit, key=lambda c: c[4])
            # Small resized previews may leave only 15–17 foreground pixels
            # in the antialiased digit.
            if width <= 9 and area >= 15:
                return 1, 0.92
        return None, 0.0

    def detect_upgrade_level(self, card_bgr: np.ndarray) -> Tuple[int, float]:
        """
        Determines the power-up level (1..5) of a unit card.
        Returns (level, confidence). If no evidence, returns (1, 0.0).
        """
        if card_bgr is None or card_bgr.size == 0:
            return 1, 0.0

        level, confidence = self._read_badge(card_bgr)
        return (level, confidence) if level is not None else (1, 0.0)

    def _detect_slot_level(self, card_bgr: np.ndarray, slot: int) -> Tuple[int, float]:
        level, confidence = self._read_badge(card_bgr)
        signature = self._badge_signature(card_bgr)
        if level is not None:
            self._last_levels[slot] = level
            if signature is not None:
                self._last_signatures[slot] = signature
            return level, confidence

        previous = self._last_levels.get(slot)
        old_signature = self._last_signatures.get(slot)
        if previous is not None and signature is not None and old_signature is not None:
            delta = float(np.mean(cv2.absdiff(signature, old_signature))) / 255.0
            if delta < 0.08:
                # Same badge glyph: keeping the cached level is safe.
                self._last_signatures[slot] = signature
                return previous, 0.72
        # The badge changed but could not be decoded (L2-L4 are not readable,
        # or this is a selection glow/compression change).  Inventing
        # `previous + 1` drifted deck levels upward with no real upgrade, so
        # report UNKNOWN instead: low confidence makes the caller omit the slot.
        return (previous if previous is not None else 1), 0.0

    def detect_all_upgrades(self, deck_roi_bgr: np.ndarray) -> Dict[str, int]:
        """
        Extracts upgrade levels for all 5 deck units.
        Returns empty dictionary if deck ROI is empty or invalid.
        """
        if deck_roi_bgr is None or deck_roi_bgr.size == 0:
            return {}

        h, w = deck_roi_bgr.shape[:2]
        if w < 250 or h < 20:
            return {}

        levels: Dict[str, int] = {}
        card_w = float(w) / 5.0
        for i in range(5):
            x1 = int(round(i * card_w))
            x2 = int(round((i + 1) * card_w))
            card = deck_roi_bgr[:, x1:x2]
            lvl, conf = self._detect_slot_level(card, i)
            if conf >= self.confidence_threshold and 1 <= lvl <= 5:
                levels[f"unit_{i + 1}"] = lvl

        return levels
