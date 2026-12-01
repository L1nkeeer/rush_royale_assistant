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
from typing import Any, List, Optional, Tuple, Union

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
        frame_w = max(0, int(frame_w))
        frame_h = max(0, int(frame_h))
        if frame_w == 0 or frame_h == 0:
            return 0, 0, 0, 0
        px = max(0, min(int(self.x * frame_w), frame_w - 1))
        py = max(0, min(int(self.y * frame_h), frame_h - 1))
        pw = max(1, min(int(self.w * frame_w), frame_w - px))
        ph = max(1, min(int(self.h * frame_h), frame_h - py))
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
    board: ViewportROI = field(default_factory=lambda: ViewportROI(0.178, 0.588, 0.651, 0.23))
    mana: ViewportROI = field(default_factory=lambda: ViewportROI(0.16, 0.825, 0.24, 0.06))
    wave: ViewportROI = field(default_factory=lambda: ViewportROI(0.28, 0.515, 0.42, 0.058))
    hero: ViewportROI = field(default_factory=lambda: ViewportROI(0.795, 0.908, 0.163, 0.083))
    # Legacy alias kept for callers that still say "ability".  It now points at
    # the battle spell, not at the hero portrait: the two are separate buttons.
    ability: ViewportROI = field(default_factory=lambda: ViewportROI(0.712, 0.828, 0.130, 0.075))
    battle_spell: ViewportROI = field(default_factory=lambda: ViewportROI(0.712, 0.828, 0.130, 0.075))
    deck: ViewportROI = field(default_factory=lambda: ViewportROI(0.037, 0.897, 0.747, 0.095))
    track: ViewportROI = field(default_factory=lambda: ViewportROI(0.005, 0.584, 0.166, 0.242))
    summon: ViewportROI = field(default_factory=lambda: ViewportROI(0.525, 0.852, 0.11, 0.04))
    battle_button: ViewportROI = field(default_factory=lambda: ViewportROI(0.35, 0.77, 0.34, 0.07))
    results_continue: ViewportROI = field(default_factory=lambda: ViewportROI(0.37, 0.932, 0.17, 0.036))
    coop_tab: ViewportROI = field(default_factory=lambda: ViewportROI(0.76, 0.76, 0.18, 0.07))
    coop_chapter6: ViewportROI = field(default_factory=lambda: ViewportROI(0.20, 0.39, 0.60, 0.08))
    coop_endless: ViewportROI = field(default_factory=lambda: ViewportROI(0.20, 0.50, 0.60, 0.08))
    coop_battle: ViewportROI = field(default_factory=lambda: ViewportROI(0.38, 0.648, 0.24, 0.042))
    coop_random_partner: ViewportROI = field(default_factory=lambda: ViewportROI(0.55, 0.378, 0.28, 0.044))
    results_popup_continue: ViewportROI = field(default_factory=lambda: ViewportROI(0.55, 0.555, 0.22, 0.055))
    event_barrel: ViewportROI = field(default_factory=lambda: ViewportROI(0.885, 0.675, 0.095, 0.068))
    rows: int = 3
    cols: int = 5

    @classmethod
    def from_board_calibration(cls, calib: Any) -> CalibrationProfile:
        """Converts BoardCalibration from app.config into canonical CalibrationProfile."""
        if isinstance(calib, CalibrationProfile):
            return calib

        board = ViewportROI(
            getattr(calib, "board_top_left_x", 0.178),
            getattr(calib, "board_top_left_y", 0.588),
            getattr(calib, "board_width", 0.651),
            getattr(calib, "board_height", 0.23),
        )

        def to_roi(val: Any, default: Tuple[float, float, float, float]) -> ViewportROI:
            if isinstance(val, ViewportROI):
                return val
            if isinstance(val, (list, tuple)) and len(val) >= 4:
                return ViewportROI(val[0], val[1], val[2], val[3])
            return ViewportROI(*default)

        mana = to_roi(getattr(calib, "mana_roi", None), (0.16, 0.825, 0.24, 0.06))
        wave = to_roi(getattr(calib, "wave_roi", None), (0.28, 0.515, 0.42, 0.058))
        hero = to_roi(getattr(calib, "hero_roi", None), (0.795, 0.908, 0.163, 0.083))
        battle_spell = to_roi(
            getattr(calib, "battle_spell_roi", None), (0.712, 0.828, 0.130, 0.075)
        )
        deck = to_roi(getattr(calib, "deck_cards_roi", None), (0.037, 0.897, 0.747, 0.095))
        track = to_roi(getattr(calib, "enemy_track_roi", None), (0.005, 0.584, 0.166, 0.242))
        battle_button = to_roi(
            getattr(calib, "battle_button_roi", None), (0.35, 0.77, 0.34, 0.07)
        )
        results_continue = to_roi(
            getattr(calib, "results_continue_roi", None), (0.37, 0.932, 0.17, 0.036)
        )
        coop_tab = to_roi(
            getattr(calib, "coop_tab_roi", None), (0.76, 0.76, 0.18, 0.07)
        )
        coop_chapter6 = to_roi(
            getattr(calib, "coop_chapter6_roi", None), (0.20, 0.39, 0.60, 0.08)
        )
        coop_endless = to_roi(
            getattr(calib, "coop_endless_roi", None), (0.20, 0.50, 0.60, 0.08)
        )
        coop_battle = to_roi(
            getattr(calib, "coop_battle_roi", None), (0.38, 0.648, 0.24, 0.042)
        )
        coop_random_partner = to_roi(
            getattr(calib, "coop_random_partner_roi", None), (0.55, 0.378, 0.28, 0.044)
        )
        results_popup_continue = to_roi(
            getattr(calib, "results_popup_continue_roi", None), (0.55, 0.555, 0.22, 0.055)
        )
        event_barrel = to_roi(
            getattr(calib, "event_barrel_roi", None), (0.885, 0.675, 0.095, 0.068)
        )

        return cls(
            board=board,
            summon=to_roi(getattr(calib, "summon_roi", None), (0.525, 0.852, 0.11, 0.04)),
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
            event_barrel=event_barrel,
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
        viewport_w = max(0, int(viewport_w))
        viewport_h = max(0, int(viewport_h))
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
                if viewport_w > 0 and viewport_h > 0:
                    cx = max(0, min(cx, viewport_w - 1))
                    cy = max(0, min(cy, viewport_h - 1))
                    cw = max(1, min(cw, viewport_w - cx))
                    ch = max(1, min(ch, viewport_h - cy))
                else:
                    cx = max(0, cx)
                    cy = max(0, cy)
                    cw = max(1, cw)
                    ch = max(1, ch)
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
        defaults = CalibrationProfile()

        def _load_roi(key: str, fallback: ViewportROI) -> ViewportROI:
            raw = data.get(key)
            if isinstance(raw, dict):
                return ViewportROI(**raw)
            if isinstance(raw, (list, tuple)) and len(raw) >= 4:
                return ViewportROI(raw[0], raw[1], raw[2], raw[3])
            return ViewportROI(fallback.x, fallback.y, fallback.w, fallback.h)

        battle_spell = _load_roi("battle_spell", _load_roi("ability", defaults.battle_spell))
        profile = CalibrationProfile(
            viewport=_load_roi("viewport", defaults.viewport),
            board=_load_roi("board", defaults.board),
            summon=_load_roi("summon", defaults.summon),
            mana=_load_roi("mana", defaults.mana),
            wave=_load_roi("wave", defaults.wave),
            hero=_load_roi("hero", defaults.hero),
            ability=_load_roi("ability", battle_spell),
            battle_spell=battle_spell,
            deck=_load_roi("deck", defaults.deck),
            track=_load_roi("track", defaults.track),
            battle_button=_load_roi("battle_button", defaults.battle_button),
            results_continue=_load_roi("results_continue", defaults.results_continue),
            coop_tab=_load_roi("coop_tab", defaults.coop_tab),
            coop_chapter6=_load_roi("coop_chapter6", defaults.coop_chapter6),
            coop_endless=_load_roi("coop_endless", defaults.coop_endless),
            coop_battle=_load_roi("coop_battle", defaults.coop_battle),
            coop_random_partner=_load_roi("coop_random_partner", defaults.coop_random_partner),
            results_popup_continue=_load_roi("results_popup_continue", defaults.results_popup_continue),
            event_barrel=_load_roi("event_barrel", defaults.event_barrel),
            rows=_grid_size(data.get("rows", 3), 3),
            cols=_grid_size(data.get("cols", 5), 5),
        )
        return cls(board_roi=profile)
