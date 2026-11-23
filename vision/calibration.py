"""
Viewport and Board Calibration system.
Computes absolute pixel coordinates from normalized relative coordinates.
Supports window resizing, DPI scaling, and aspect-ratio adaptation.
Provides canonical CalibrationProfile structure matching Phase 11.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np


def _grid_size(value: Any, default: int) -> int:
    """Clamp a rows/cols value to a board that can actually be indexed."""
    try:
        return max(1, min(10, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class ViewportROI:
    """Represents a region of interest in normalized (0.0 - 1.0) coordinates."""
    x: float
    y: float
    w: float
    h: float

    def to_pixels(self, frame_w: int, frame_h: int) -> Tuple[int, int, int, int]:
        px = int(self.x * frame_w)
        py = int(self.y * frame_h)
        pw = int(self.w * frame_w)
        ph = int(self.h * frame_h)
        return px, py, pw, ph

    def crop(self, frame: np.ndarray) -> np.ndarray:
        h, w = frame.shape[:2]
        px, py, pw, ph = self.to_pixels(w, h)
        px = max(0, min(px, w - 1))
        py = max(0, min(py, h - 1))
        pw = max(1, min(pw, w - px))
        ph = max(1, min(ph, h - py))
        return frame[py : py + ph, px : px + pw]


@dataclass
class CalibrationProfile:
    """Canonical calibration structure containing all ROIs for Rush Royale."""
    viewport: ViewportROI = field(default_factory=lambda: ViewportROI(0.0, 0.0, 1.0, 1.0))
    board: ViewportROI = field(default_factory=lambda: ViewportROI(0.08, 0.58, 0.84, 0.24))
    mana: ViewportROI = field(default_factory=lambda: ViewportROI(0.32, 0.82, 0.18, 0.06))
    wave: ViewportROI = field(default_factory=lambda: ViewportROI(0.28, 0.515, 0.42, 0.058))
    hero: ViewportROI = field(default_factory=lambda: ViewportROI(0.55, 0.82, 0.18, 0.08))
    # Legacy alias kept for callers that still say "ability".  It now points at
    # the battle spell, not at the hero portrait: the two are separate buttons.
    ability: ViewportROI = field(default_factory=lambda: ViewportROI(0.712, 0.828, 0.130, 0.075))
    battle_spell: ViewportROI = field(default_factory=lambda: ViewportROI(0.712, 0.828, 0.130, 0.075))
    deck: ViewportROI = field(default_factory=lambda: ViewportROI(0.08, 0.90, 0.84, 0.09))
    track: ViewportROI = field(default_factory=lambda: ViewportROI(0.15, 0.38, 0.70, 0.15))
    summon: ViewportROI = field(default_factory=lambda: ViewportROI(0.46, 0.82, 0.16, 0.06))
    battle_button: ViewportROI = field(default_factory=lambda: ViewportROI(0.32, 0.78, 0.40, 0.09))
    results_continue: ViewportROI = field(default_factory=lambda: ViewportROI(0.35, 0.91, 0.30, 0.06))
    coop_tab: ViewportROI = field(default_factory=lambda: ViewportROI(0.60, 0.73, 0.28, 0.08))
    coop_chapter6: ViewportROI = field(default_factory=lambda: ViewportROI(0.20, 0.39, 0.60, 0.08))
    coop_endless: ViewportROI = field(default_factory=lambda: ViewportROI(0.35, 0.62, 0.30, 0.08))
    coop_battle: ViewportROI = field(default_factory=lambda: ViewportROI(0.35, 0.62, 0.30, 0.08))
    coop_random_partner: ViewportROI = field(default_factory=lambda: ViewportROI(0.55, 0.35, 0.25, 0.08))
    results_popup_continue: ViewportROI = field(default_factory=lambda: ViewportROI(0.55, 0.54, 0.22, 0.07))
    rows: int = 3
    cols: int = 5

    @classmethod
    def from_board_calibration(cls, calib: Any) -> CalibrationProfile:
        """Converts BoardCalibration from app.config into canonical CalibrationProfile."""
        if isinstance(calib, CalibrationProfile):
            return calib

        board = ViewportROI(
            getattr(calib, "board_top_left_x", 0.08),
            getattr(calib, "board_top_left_y", 0.58),
            getattr(calib, "board_width", 0.84),
            getattr(calib, "board_height", 0.24),
        )

        def to_roi(val: Any, default: Tuple[float, float, float, float]) -> ViewportROI:
            if isinstance(val, ViewportROI):
                return val
            if isinstance(val, (list, tuple)) and len(val) >= 4:
                return ViewportROI(val[0], val[1], val[2], val[3])
            return ViewportROI(*default)

        mana = to_roi(getattr(calib, "mana_roi", None), (0.32, 0.82, 0.18, 0.06))
        wave = to_roi(getattr(calib, "wave_roi", None), (0.28, 0.515, 0.42, 0.058))
        hero = to_roi(getattr(calib, "hero_roi", None), (0.55, 0.82, 0.18, 0.08))
        battle_spell = to_roi(
            getattr(calib, "battle_spell_roi", None), (0.712, 0.828, 0.130, 0.075)
        )
        deck = to_roi(getattr(calib, "deck_cards_roi", None), (0.08, 0.90, 0.84, 0.09))
        track = to_roi(getattr(calib, "enemy_track_roi", None), (0.15, 0.38, 0.70, 0.15))
        battle_button = to_roi(
            getattr(calib, "battle_button_roi", None), (0.32, 0.78, 0.40, 0.09)
        )
        results_continue = to_roi(
            getattr(calib, "results_continue_roi", None), (0.30, 0.86, 0.40, 0.08)
        )
        coop_tab = to_roi(
            getattr(calib, "coop_tab_roi", None), (0.60, 0.73, 0.28, 0.08)
        )
        coop_chapter6 = to_roi(
            getattr(calib, "coop_chapter6_roi", None), (0.20, 0.39, 0.60, 0.08)
        )
        coop_endless = to_roi(
            getattr(calib, "coop_endless_roi", None), (0.35, 0.62, 0.30, 0.08)
        )
        coop_battle = to_roi(
            getattr(calib, "coop_battle_roi", None), (0.35, 0.62, 0.30, 0.08)
        )
        coop_random_partner = to_roi(
            getattr(calib, "coop_random_partner_roi", None), (0.55, 0.35, 0.25, 0.08)
        )
        results_popup_continue = to_roi(
            getattr(calib, "results_popup_continue_roi", None), (0.55, 0.54, 0.22, 0.07)
        )

        return cls(
            board=board,
            summon=to_roi(getattr(calib, "summon_roi", None), (0.46, 0.82, 0.16, 0.06)),
            mana=mana,
            wave=wave,
            hero=hero,
            ability=battle_spell,
            battle_spell=battle_spell,
            deck=deck,
            track=track,
            battle_button=battle_button,
            results_continue=results_continue,
            coop_tab=coop_tab,
            coop_chapter6=coop_chapter6,
            coop_endless=coop_endless,
            coop_battle=coop_battle,
            coop_random_partner=coop_random_partner,
            results_popup_continue=results_popup_continue,
            rows=_grid_size(getattr(calib, "rows", 3), 3),
            cols=_grid_size(getattr(calib, "cols", 5), 5),
        )


class CalibrationSystem:
    def __init__(
        self,
        board_roi: Optional[Union[ViewportROI, Any]] = None,
        mana_roi: Optional[ViewportROI] = None,
        wave_roi: Optional[ViewportROI] = None,
        hero_roi: Optional[ViewportROI] = None,
        battle_spell_roi: Optional[ViewportROI] = None,
        rows: int = 3,
        cols: int = 5,
    ):
        if board_roi is not None and hasattr(board_roi, "board_top_left_x"):
            # BoardCalibration passed directly
            self.profile = CalibrationProfile.from_board_calibration(board_roi)
        elif isinstance(board_roi, CalibrationProfile):
            self.profile = board_roi
        else:
            self.profile = CalibrationProfile(
                board=board_roi or ViewportROI(0.08, 0.52, 0.84, 0.32),
                mana=mana_roi or ViewportROI(0.35, 0.88, 0.30, 0.05),
                wave=wave_roi or ViewportROI(0.38, 0.02, 0.24, 0.05),
                hero=hero_roi or ViewportROI(0.05, 0.84, 0.16, 0.10),
                ability=battle_spell_roi or ViewportROI(0.712, 0.828, 0.130, 0.075),
                battle_spell=battle_spell_roi or ViewportROI(0.712, 0.828, 0.130, 0.075),
                deck=ViewportROI(0.08, 0.90, 0.84, 0.09),
                track=ViewportROI(0.15, 0.38, 0.70, 0.15),
                rows=_grid_size(rows, 3),
                cols=_grid_size(cols, 5),
            )

    @property
    def board_roi(self) -> ViewportROI:
        return self.profile.board

    @board_roi.setter
    def board_roi(self, roi: ViewportROI) -> None:
        self.profile.board = roi

    @property
    def mana_roi(self) -> ViewportROI:
        return self.profile.mana

    @mana_roi.setter
    def mana_roi(self, roi: ViewportROI) -> None:
        self.profile.mana = roi

    @property
    def wave_roi(self) -> ViewportROI:
        return self.profile.wave

    @wave_roi.setter
    def wave_roi(self, roi: ViewportROI) -> None:
        self.profile.wave = roi

    @property
    def hero_roi(self) -> ViewportROI:
        return self.profile.hero

    @hero_roi.setter
    def hero_roi(self, roi: ViewportROI) -> None:
        self.profile.hero = roi

    @property
    def battle_spell_roi(self) -> ViewportROI:
        return self.profile.battle_spell

    @battle_spell_roi.setter
    def battle_spell_roi(self, roi: ViewportROI) -> None:
        self.profile.battle_spell = roi
        self.profile.ability = roi

    @property
    def deck_roi(self) -> ViewportROI:
        return self.profile.deck

    @property
    def track_roi(self) -> ViewportROI:
        return self.profile.track

    @property
    def rows(self) -> int:
        return self.profile.rows

    @rows.setter
    def rows(self, r: int) -> None:
        self.profile.rows = _grid_size(r, 3)

    @property
    def cols(self) -> int:
        return self.profile.cols

    @cols.setter
    def cols(self, c: int) -> None:
        self.profile.cols = _grid_size(c, 5)

    def update_profile(self, profile: Union[CalibrationProfile, Any]) -> None:
        """Updates the canonical calibration profile."""
        self.profile = CalibrationProfile.from_board_calibration(profile)

    def detect_game_viewport(self, frame: np.ndarray) -> Tuple[int, int, int, int]:
        if frame is None or frame.size == 0 or frame.shape[0] <= 0 or frame.shape[1] <= 0:
            return 0, 0, 0, 0
        h, w = frame.shape[:2]
        target_aspect = 9.0 / 16.0
        current_aspect = w / h
        if 0.50 <= current_aspect <= 0.62:
            return 0, 0, w, h
        game_w = int(h * target_aspect)
        if game_w <= w:
            game_x = (w - game_w) // 2
            return game_x, 0, game_w, h
        return 0, 0, w, h

    def get_cell_rois(self, viewport_w: int, viewport_h: int) -> List[Tuple[int, int, int, int, int, int]]:
        rows = _grid_size(self.rows, 3)
        cols = _grid_size(self.cols, 5)
        bx, by, bw, bh = self.board_roi.to_pixels(viewport_w, viewport_h)
        cell_w = bw / cols
        cell_h = bh / rows
        pad_x = int(cell_w * 0.06)
        pad_y = int(cell_h * 0.06)

        results = []
        for r in range(rows):
            for c in range(cols):
                cx = int(bx + c * cell_w + pad_x)
                cy = int(by + r * cell_h + pad_y)
                cw = int(cell_w - 2 * pad_x)
                ch = int(cell_h - 2 * pad_y)
                results.append((r, c, cx, cy, cw, ch))
        return results

    def save_to_file(self, file_path: Path | str) -> None:
        data = asdict(self.profile)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    @classmethod
    def load_from_file(cls, file_path: Path | str) -> CalibrationSystem:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        profile = CalibrationProfile(
            board=ViewportROI(**data["board"]),
            summon=ViewportROI(**data.get("summon", {"x": 0.46, "y": 0.82, "w": 0.16, "h": 0.06})),
            mana=ViewportROI(**data["mana"]),
            wave=ViewportROI(**data["wave"]),
            hero=ViewportROI(**data["hero"]),
            ability=ViewportROI(**data.get("ability", data.get("battle_spell", {"x": 0.712, "y": 0.828, "w": 0.130, "h": 0.075}))),
            battle_spell=ViewportROI(**data.get("battle_spell", data.get("ability", {"x": 0.712, "y": 0.828, "w": 0.130, "h": 0.075}))),
            deck=ViewportROI(**data.get("deck", {"x": 0.08, "y": 0.90, "w": 0.84, "h": 0.09})),
            track=ViewportROI(**data.get("track", {"x": 0.15, "y": 0.38, "w": 0.70, "h": 0.15})),
            rows=_grid_size(data.get("rows", 3), 3),
            cols=_grid_size(data.get("cols", 5), 5),
        )
        return cls(board_roi=profile)
