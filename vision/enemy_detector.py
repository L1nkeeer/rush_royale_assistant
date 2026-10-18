"""
Enemy detector and danger level estimator for Rush Royale.
Analyzes the monster path to count threats and evaluate gate proximity.
"""

from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np


class EnemyDetector:
    def __init__(self):
        pass

    def detect_enemies_and_danger(self, track_bgr: np.ndarray) -> Tuple[int, float]:
        """
        Analyzes the track area to find monsters and calculate danger level.
        Returns: (enemy_count: int, danger_level: float between 0.0 and 1.0).
        """
        if track_bgr is None or track_bgr.size == 0:
            return 0, 0.0

        h, w = track_bgr.shape[:2]
        hsv = cv2.cvtColor(track_bgr, cv2.COLOR_BGR2HSV)

        # In Rush Royale, monsters commonly have red or purple body accents and green/red HP bars
        # Red hue wrap-around mask
        lower_red1 = np.array([0, 100, 100])
        upper_red1 = np.array([10, 255, 255])
        lower_red2 = np.array([170, 100, 100])
        upper_red2 = np.array([180, 255, 255])

        mask1 = cv2.inRange(hsv, lower_red1, upper_red1)
        mask2 = cv2.inRange(hsv, lower_red2, upper_red2)
        red_mask = cv2.bitwise_or(mask1, mask2)

        contours, _ = cv2.findContours(red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        enemy_count = 0
        gate_proximity_scores = []

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area > 40:
                enemy_count += 1
                # Find center of mass of the enemy
                M = cv2.moments(cnt)
                if M["m00"] > 0:
                    cy = int(M["m01"] / M["m00"])
                    # On the player's vertical lane the gate is at the top.
                    # Lower image y therefore means greater danger.
                    proximity = min(1.0, max(0.0, 1.0 - cy / float(h)))
                    gate_proximity_scores.append(proximity)

        if not gate_proximity_scores:
            return 0, 0.0

        max_proximity = max(gate_proximity_scores)
        density_factor = min(1.0, enemy_count / 15.0)

        # Danger combines how close the closest enemy is + overall density
        danger = 0.65 * max_proximity + 0.35 * density_factor
        return enemy_count, round(min(1.0, max(0.0, danger)), 2)
