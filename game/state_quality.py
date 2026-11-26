"""
State Quality Scorer for Rush Royale GameState.
Calculates granular component scores:
- screen: 1.0 if IN_MATCH, 0.0 otherwise
- board: valid occupancy and cell structure (0.0..1.0)
- units: average confidence of detected units
- rank: valid rank assignments (1..7 for occupied)
- upgrade: valid upgrade levels (1..5)
- mana: 1.0 if confirmed numeric mana, 0.0 if unknown
- wave: 1.0 if wave/timer/boss confirmed, 0.0 if unknown
- hero: valid hero status
Provides an overall quality score (0.0..1.0).
Shadow AI uses minimum state quality threshold before generating move recommendations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(init=False)
class StateQuality:
    screen: float = 0.0
    board: float = 0.0
    units: float = 0.0
    rank: float = 0.0
    upgrade: float = 0.0
    mana: float = 0.0
    wave: float = 0.0
    hero: float = 0.0
    overall: float = 0.0

    def __init__(
        self,
        screen: Optional[float] = None,
        board: Optional[float] = None,
        units: Optional[float] = None,
        rank: Optional[float] = None,
        upgrade: Optional[float] = None,
        mana: Optional[float] = None,
        wave: Optional[float] = None,
        hero: Optional[float] = None,
        overall: Optional[float] = None,
        *,
        screen_quality: Optional[float] = None,
        board_quality: Optional[float] = None,
        unit_quality: Optional[float] = None,
        units_quality: Optional[float] = None,
        rank_quality: Optional[float] = None,
        upgrade_quality: Optional[float] = None,
        mana_quality: Optional[float] = None,
        wave_quality: Optional[float] = None,
        hero_quality: Optional[float] = None,
        overall_quality: Optional[float] = None,
        quality_grade: Optional[str] = None,
        **_extra: Any,
    ) -> None:
        self.screen = float(screen if screen is not None else (screen_quality or 0.0))
        self.board = float(board if board is not None else (board_quality or 0.0))
        u_fb = unit_quality if unit_quality is not None else units_quality
        self.units = float(units if units is not None else (u_fb or 0.0))
        self.rank = float(rank if rank is not None else (rank_quality or 0.0))
        self.upgrade = float(upgrade if upgrade is not None else (upgrade_quality or 0.0))
        self.mana = float(mana if mana is not None else (mana_quality or 0.0))
        self.wave = float(wave if wave is not None else (wave_quality or 0.0))
        self.hero = float(hero if hero is not None else (hero_quality or 0.0))
        self.overall = float(overall if overall is not None else (overall_quality or 0.0))

    @property
    def screen_quality(self) -> float:
        return self.screen

    @screen_quality.setter
    def screen_quality(self, val: float) -> None:
        self.screen = float(val)

    @property
    def board_quality(self) -> float:
        return self.board

    @board_quality.setter
    def board_quality(self, val: float) -> None:
        self.board = float(val)

    @property
    def unit_quality(self) -> float:
        return self.units

    @unit_quality.setter
    def unit_quality(self, val: float) -> None:
        self.units = float(val)

    @property
    def rank_quality(self) -> float:
        return self.rank

    @rank_quality.setter
    def rank_quality(self, val: float) -> None:
        self.rank = float(val)

    @property
    def upgrade_quality(self) -> float:
        return self.upgrade

    @upgrade_quality.setter
    def upgrade_quality(self, val: float) -> None:
        self.upgrade = float(val)

    @property
    def mana_quality(self) -> float:
        return self.mana

    @mana_quality.setter
    def mana_quality(self, val: float) -> None:
        self.mana = float(val)

    @property
    def wave_quality(self) -> float:
        return self.wave

    @wave_quality.setter
    def wave_quality(self, val: float) -> None:
        self.wave = float(val)

    @property
    def hero_quality(self) -> float:
        return self.hero

    @hero_quality.setter
    def hero_quality(self, val: float) -> None:
        self.hero = float(val)

    @property
    def overall_quality(self) -> float:
        return self.overall

    @overall_quality.setter
    def overall_quality(self, val: float) -> None:
        self.overall = float(val)

    def compute_overall(self) -> float:
        self.overall = (
            self.screen * 0.25
            + self.board * 0.20
            + self.units * 0.20
            + self.rank * 0.10
            + self.upgrade * 0.05
            + self.mana * 0.10
            + self.wave * 0.05
            + self.hero * 0.05
        )
        return self.overall

    @property
    def quality_grade(self) -> str:
        # Field-sensitive hard gates
        if self.screen < 0.50:
            return "INVALID_SCREEN"
        if self.board < 0.50:
            return "INVALID_BOARD"
        if self.overall < 0.20:
            return "UNRELIABLE"
        if self.overall < 0.50:
            return "POOR"

        # Valid states: check if mana or wave is missing (degraded but valid)
        if self.mana == 0.0 or self.units < 0.50:
            return "DEGRADED"

        if self.overall >= 0.80:
            return "HIGH"
        return "ACCEPTABLE"

    @property
    def is_valid(self) -> bool:
        """
        Field-sensitive validity check:
        - Screen must be IN_MATCH (>= 0.50)
        - Board structure must be valid (>= 0.50)
        - Overall composite score must be >= 0.50
        - Mana being UNKNOWN (mana == 0.0) produces DEGRADED, not INVALID.
        """
        if self.screen < 0.50:
            return False
        if self.board < 0.50:
            return False
        return self.overall >= 0.50

    @property
    def is_valid_for_action(self) -> bool:
        """
        Stricter validity gate for confirming gameplay actions (SUMMON, MERGE, UPGRADE):
        Requires confirmed in-match screen, high board fidelity, consistent ranks,
        and composite score >= 0.60.
        """
        if not self.is_valid:
            return False
        if self.screen < 1.0:
            return False
        if self.board < 0.80:
            return False
        if self.units < 0.50:
            return False
        if self.rank < 0.60:
            return False
        return self.overall >= 0.60

    def to_dict(self) -> Dict[str, Any]:
        return {
            "screen_quality": round(self.screen, 2),
            "board_quality": round(self.board, 2),
            "unit_quality": round(self.units, 2),
            "rank_quality": round(self.rank, 2),
            "upgrade_quality": round(self.upgrade, 2),
            "mana_quality": round(self.mana, 2),
            "wave_quality": round(self.wave, 2),
            "hero_quality": round(self.hero, 2),
            "overall_quality": round(self.overall, 2),
            "screen": round(self.screen, 2),
            "board": round(self.board, 2),
            "units": round(self.units, 2),
            "rank": round(self.rank, 2),
            "upgrade": round(self.upgrade, 2),
            "mana": round(self.mana, 2),
            "wave": round(self.wave, 2),
            "hero": round(self.hero, 2),
            "overall": round(self.overall, 2),
            "quality_grade": self.quality_grade,
            "is_valid": self.is_valid,
            "is_valid_for_action": self.is_valid_for_action,
        }


# Canonical alias
StateQualityScores = StateQuality


class StateQualityEvaluator:
    def __init__(self, min_quality_for_recommendations: float = 0.55):
        self.min_quality_for_recommendations = min_quality_for_recommendations

    def evaluate(
        self,
        game_screen_state: str,
        board: Any,
        unit_detections: Optional[Dict[str, Any]] = None,
        mana: Optional[int] = None,
        wave: Optional[Any] = None,
        hero_ability: Optional[str] = None,
        upgrade_levels: Optional[Dict[str, int]] = None,
    ) -> StateQualityScores:
        """Evaluates component quality scores and composite quality score."""
        # 1. Screen state
        screen_score = 1.0 if game_screen_state in ("IN_MATCH", "PLAYING") else 0.0

        # 2. Board structure
        expected_cells = int(getattr(board, "total_cells", 15) or 15) if board else 15
        board_score = 1.0 if board and hasattr(board, "cells") and len(board.cells) == expected_cells and expected_cells >= 15 else 0.0

        # 3. Units detection quality.  No detections is *no evidence*, not a
        #    mediocre-but-passing 0.50: an empty/undetected board used to score
        #    0.835 overall ("HIGH") and pass the action gates.
        units_score = 0.0
        if unit_detections:
            scores = []
            for det in unit_detections.values():
                if hasattr(det, "confidence"):
                    scores.append(det.confidence)
                elif isinstance(det, dict) and "confidence" in det:
                    scores.append(det["confidence"])
            if scores:
                units_score = float(sum(scores) / len(scores))

        # 4. Rank validity, only over the cells that actually hold a unit.
        occupied = []
        if board and hasattr(board, "cells"):
            occupied = [c for c in board.cells if not getattr(c, "is_empty", True)]
        rank_score = 0.0
        if occupied:
            ranks_valid = sum(1 for c in occupied if 1 <= int(getattr(c, "rank", 0) or 0) <= 7)
            rank_score = ranks_valid / len(occupied)

        # 5. Upgrade validity.  The upgrade panel is not read at all in many
        #    states, and "nobody looked" must not score 0.80.
        upgrade_score = 0.0
        if upgrade_levels:
            valid_upgrades = sum(1 for v in upgrade_levels.values() if 1 <= v <= 5)
            upgrade_score = valid_upgrades / max(1, len(upgrade_levels))

        # 6. Mana score
        mana_score = 1.0 if (mana is not None and 0 <= mana <= 50000) else 0.0

        # 7. Wave score
        wave_score = 1.0 if (wave is not None and str(wave) not in ("UNKNOWN", "None", "")) else 0.0

        # 8. Hero score
        hero_score = 1.0 if (hero_ability and hero_ability != "UNKNOWN") else 0.50

        # Weighted composite score
        overall = (
            screen_score * 0.25
            + board_score * 0.20
            + units_score * 0.20
            + rank_score * 0.10
            + upgrade_score * 0.05
            + mana_score * 0.10
            + wave_score * 0.05
            + hero_score * 0.05
        )

        return StateQualityScores(
            screen=screen_score,
            board=board_score,
            units=units_score,
            rank=rank_score,
            upgrade=upgrade_score,
            mana=mana_score,
            wave=wave_score,
            hero=hero_score,
            overall=overall,
        )

    def is_state_reliable_for_ai(self, quality: StateQualityScores) -> bool:
        return quality.overall >= self.min_quality_for_recommendations
