"""
Synthetic Rush Royale frame generator and mock match simulator.
Enables offline development, testing, and UI demonstration without an active game client.
"""

from __future__ import annotations

import random
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from game.board import Board
from game.cell import Cell
from game.game_state import GameState
from vision.calibration import CalibrationSystem, ViewportROI

UNIT_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "DemonHunter": (40, 30, 180),    # Deep Red/Crimson (BGR)
    "Inquisitor": (220, 190, 40),    # Bright Cyan/Gold
    "Dryad": (50, 180, 50),          # Emerald Green
    "Harlequin": (180, 50, 200),     # Magenta/Purple
    "Chemist": (30, 130, 220),       # Orange
    "Boreas": (210, 150, 60),        # Ice Blue
    "Mime": (140, 140, 140),         # Silver Gray
    "Clock": (20, 180, 240),         # Gold/Amber
    "ColdMage": (240, 200, 60),      # Frost Cyan/Sky Blue
    "Priestess": (220, 220, 220),    # Silver/Holy White
    "Shaman": (50, 210, 80),         # Toxic Emerald Green
    "Witch": (180, 40, 160),         # Curse Violet/Purple
    "Cultist": (80, 50, 140),        # Dark Cultist Violet
    "Monk": (50, 160, 220),          # Solar Gold
    "BladeDancer": (220, 110, 190),  # Rose Pink
}


class MockFrameGenerator:
    """Generates synthetic Rush Royale gameplay frames with 3x5 grid and HUD."""

    def __init__(self, width: int = 540, height: int = 960, calibration: Optional[CalibrationSystem] = None):
        self.width = width
        self.height = height
        self.calib = calibration or CalibrationSystem()

    def generate_frame(self, state: GameState) -> np.ndarray:
        # Base background - deep mystic purple/slate arena
        img = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        # Create subtle gradient
        for y in range(self.height):
            ratio = y / self.height
            b = int(22 + ratio * 20)
            g = int(18 + ratio * 15)
            r = int(35 + ratio * 25)
            img[y, :] = (b, g, r)

        # 1. Draw Top Bar (Wave & Boss info)
        cv2.rectangle(img, (0, 0), (self.width, 60), (30, 25, 45), -1)
        cv2.line(img, (0, 60), (self.width, 60), (70, 60, 90), 2)
        wave_text = f"WAVE {state.wave}"
        cv2.putText(img, wave_text, (self.width // 2 - 60, 42), cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2)

        # 2. Draw Enemy Track (Upper area)
        track_y_start, track_y_end = 80, 400
        cv2.rectangle(img, (20, track_y_start), (self.width - 20, track_y_end), (25, 22, 38), -1)
        cv2.rectangle(img, (20, track_y_start), (self.width - 20, track_y_end), (60, 50, 80), 2)

        # Draw monsters on track
        monster_count = state.enemies
        for i in range(monster_count):
            mx = int(50 + (i % 6) * 75)
            my = int(track_y_start + 40 + (i // 6) * 60)
            cv2.circle(img, (mx, my), 18, (45, 45, 220), -1)
            cv2.circle(img, (mx, my), 18, (120, 120, 255), 2)
            # Health bar
            cv2.rectangle(img, (mx - 15, my - 26), (mx + 15, my - 22), (0, 0, 180), -1)
            cv2.rectangle(img, (mx - 15, my - 26), (mx + 5, my - 22), (0, 220, 0), -1)

        # 3. Draw Board Area (3x5 Grid)
        cell_rois = self.calib.get_cell_rois(self.width, self.height)
        for row, col, cx, cy, cw, ch in cell_rois:
            # Draw stone tile border
            cv2.rectangle(img, (cx, cy), (cx + cw, cy + ch), (50, 42, 65), -1)
            cv2.rectangle(img, (cx, cy), (cx + cw, cy + ch), (85, 75, 110), 2)

            cell = state.board.get_cell(row, col)
            if cell and not cell.is_empty:
                color = UNIT_PALETTE.get(cell.unit_type, (160, 160, 160))
                center_x = cx + cw // 2
                center_y = cy + ch // 2 - 4
                radius = min(cw, ch) // 2 - 6

                # Unit circular badge
                cv2.circle(img, (center_x, center_y), radius, color, -1)
                cv2.circle(img, (center_x, center_y), radius, (255, 255, 255), 2)

                # Unit initial letters
                short_name = cell.unit_type[:2].upper()
                cv2.putText(
                    img, short_name, (center_x - 14, center_y + 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2
                )

                # Rank pips (dots/stars) at the bottom of unit badge
                rank = min(7, max(1, cell.rank))
                dot_y = center_y + radius - 10
                if rank == 7:
                    # Draw Rank 7 Star
                    cv2.circle(img, (center_x, dot_y), 5, (50, 230, 255), -1)
                else:
                    dot_spacing = 9
                    start_x = center_x - ((rank - 1) * dot_spacing) // 2
                    for d in range(rank):
                        dot_x = start_x + d * dot_spacing
                        cv2.circle(img, (dot_x, dot_y), 3, (255, 255, 255), -1)

        # 4. Draw Mana Display & Summon Button (Bottom Area)
        mana_x, mana_y, mana_w, mana_h = self.calib.mana_roi.to_pixels(self.width, self.height)
        cv2.rectangle(img, (mana_x, mana_y), (mana_x + mana_w, mana_y + mana_h), (40, 20, 70), -1)
        cv2.rectangle(img, (mana_x, mana_y), (mana_x + mana_w, mana_y + mana_h), (180, 80, 220), 2)
        mana_text = f"MANA: {state.mana}"
        cv2.putText(img, mana_text, (mana_x + 10, mana_y + mana_h - 10), cv2.FONT_HERSHEY_DUPLEX, 0.55, (230, 180, 255), 1)

        # Summon Button
        summon_cx, summon_cy = self.width // 2, self.height - 50
        cv2.circle(img, (summon_cx, summon_cy), 32, (150, 40, 180), -1)
        cv2.circle(img, (summon_cx, summon_cy), 32, (230, 100, 255), 2)
        cost_val = state.summon_cost if state.summon_cost is not None else 100
        cost_str = str(cost_val)
        cv2.putText(img, "SPAWN", (summon_cx - 24, summon_cy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 255), 1)
        tw = len(cost_str) * 9
        cv2.putText(img, cost_str, (summon_cx - tw // 2, summon_cy + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)

        # Hero Ability Button (Bottom Left)
        hx, hy, hw, hh = self.calib.hero_roi.to_pixels(self.width, self.height)
        hero_color = (60, 180, 60) if state.hero_ability == "READY" else (100, 100, 100)
        cv2.rectangle(img, (hx, hy), (hx + hw, hy + hh), (35, 30, 45), -1)
        cv2.rectangle(img, (hx, hy), (hx + hw, hy + hh), hero_color, 2)
        cv2.putText(img, "HERO", (hx + 10, hy + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        cv2.putText(img, state.hero_ability, (hx + 4, hy + hh - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.4, hero_color, 1)

        return img


class MockMatchSimulator:
    """Simulates a live Rush Royale match progression with periodic player actions."""

    def __init__(self, width: int = 540, height: int = 960, deck: Optional[List[str]] = None):
        self.calib = CalibrationSystem()
        self.generator = MockFrameGenerator(width, height, self.calib)
        self.state = GameState()
        self.deck = deck or ["Clock", "ColdMage", "Priestess", "Shaman", "Witch"]
        self._initialize_starting_board()
        self.step_counter = 0
        self.boss_cycle = ["Tribunal", "Bedlam", "Warlock", "Puppeteer"]

    def _initialize_starting_board(self) -> None:
        unit_pool = self.deck
        # Seed 9 occupied cells out of 15
        slots = [(r, c) for r in range(3) for c in range(5)]
        random.seed(42)  # Deterministic start
        chosen = random.sample(slots, 10)

        for r, c in chosen:
            unit = random.choice(unit_pool)
            rank = random.choice([1, 1, 1, 2, 2, 3])
            cell = self.state.board.get_cell(r, c)
            if cell:
                cell.occupied = True
                cell.unit_type = unit
                cell.rank = rank
                cell.confidence = 0.96

        self.summon_count = 0
        self.state.summon_cost = 100
        self.state.mana = 1168
        self.state.wave = 1
        self.state.upcoming_boss = "Tribunal"
        self.state.boss_timer_sec = 25.0
        self.state.enemies = 5
        self.state.danger_level = 0.37
        self.state.hero_ability = "READY"

    def tick(self) -> Tuple[np.ndarray, GameState]:
        """Advances simulation by one frame and occasionally simulates player moves."""
        self.step_counter += 1
        self.state.timestamp = time.time()
        self.state.frame_id = self.step_counter

        # Boss timer countdown
        if self.state.boss_timer_sec is not None:
            self.state.boss_timer_sec = max(0.0, self.state.boss_timer_sec - 0.25)
            if self.state.boss_timer_sec <= 0.0:
                self.state.wave += 1
                boss_idx = (self.state.wave - 1) % len(self.boss_cycle)
                self.state.upcoming_boss = self.boss_cycle[boss_idx]
                self.state.boss_timer_sec = 30.0

        # Every 30 steps (~1-2 seconds), simulate an action (e.g., merge or summon)
        if self.step_counter >= 30 and self.step_counter % 30 == 0:
            merges = self.state.board.find_available_merges()
            if merges and random.random() < 0.7:
                # Player performs a MERGE
                c1, c2 = merges[0]
                target_rank = min(7, c1.rank + 1)
                new_unit = random.choice(self.deck)
                c2.unit_type = new_unit
                c2.rank = target_rank
                c1.occupied = False
                c1.unit_type = "EMPTY"
                c1.rank = 0
            elif self.state.free_cells_count > 0:
                current_cost = 100 + self.summon_count * 10
                self.state.summon_cost = current_cost
                if self.state.mana >= current_cost:
                    # Player SUMMONS a unit
                    free_cell = self.state.board.free_cells[0]
                    free_cell.occupied = True
                    free_cell.unit_type = random.choice(self.deck)
                    free_cell.rank = 1
                    free_cell.confidence = 0.95
                    self.state.mana = max(0, self.state.mana - current_cost)
                    self.summon_count += 1
                    self.state.summon_cost = 100 + self.summon_count * 10

        # Gradual mana regen and enemy shifts
        if self.step_counter % 3 == 0:
            self.state.mana += random.randint(5, 15)
            self.state.enemies = max(1, (self.state.enemies + random.randint(-1, 1)) % 12)
            self.state.danger_level = min(1.0, max(0.1, self.state.enemies / 12.0))

        frame = self.generator.generate_frame(self.state)
        return frame, self.state
