"""
GameState dataclass representing a full snapshot of the game at a specific moment.
Supports explicit UNKNOWN / None values to ensure real capture data is never faked.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, fields
from typing import Any, Dict, List, Optional, Tuple

from game.board import Board


@dataclass
class StateQuality:
    """Canonical GameState quality model assessing reliability of each detector component."""
    screen_quality: float = 0.0
    board_quality: float = 0.0
    unit_quality: float = 0.0
    rank_quality: float = 0.0
    upgrade_quality: float = 0.0
    mana_quality: float = 0.0
    wave_quality: float = 0.0
    hero_quality: float = 0.0
    overall_quality: float = 0.0
    quality_grade: str = "UNKNOWN"

    def compute_overall(self) -> float:
        """Calculates weighted overall state quality score (0.0 to 1.0)."""
        weights = {
            "screen": 0.20,
            "board": 0.25,
            "unit": 0.20,
            "rank": 0.10,
            "mana": 0.10,
            "wave": 0.05,
            "hero": 0.05,
            "upgrade": 0.05,
        }
        total = (
            self.screen_quality * weights["screen"]
            + self.board_quality * weights["board"]
            + self.unit_quality * weights["unit"]
            + self.rank_quality * weights["rank"]
            + self.mana_quality * weights["mana"]
            + self.wave_quality * weights["wave"]
            + self.hero_quality * weights["hero"]
            + self.upgrade_quality * weights["upgrade"]
        )
        self.overall_quality = round(total, 3)
        if self.overall_quality >= 0.80:
            self.quality_grade = "HIGH"
        elif self.overall_quality >= 0.50:
            self.quality_grade = "ACCEPTABLE"
        elif self.overall_quality >= 0.20:
            self.quality_grade = "POOR"
        else:
            self.quality_grade = "UNRELIABLE"
        return self.overall_quality

    @property
    def screen(self) -> float: return self.screen_quality
    @property
    def board(self) -> float: return self.board_quality
    @property
    def units(self) -> float: return self.unit_quality
    @property
    def rank(self) -> float: return self.rank_quality
    @property
    def upgrade(self) -> float: return self.upgrade_quality
    @property
    def mana(self) -> float: return self.mana_quality
    @property
    def wave(self) -> float: return self.wave_quality
    @property
    def hero(self) -> float: return self.hero_quality
    @property
    def overall(self) -> float: return self.overall_quality

    @property
    def is_valid(self) -> bool:
        if self.screen_quality < 0.50 or self.board_quality < 0.50:
            return False
        return self.overall_quality >= 0.50

    @property
    def is_valid_for_action(self) -> bool:
        if not self.is_valid:
            return False
        if self.screen_quality < 1.0 or self.board_quality < 0.80:
            return False
        if self.unit_quality < 0.50 or self.rank_quality < 0.60:
            return False
        return self.overall_quality >= 0.60

    def to_dict(self) -> Dict[str, Any]:
        return {
            "screen_quality": self.screen_quality,
            "board_quality": self.board_quality,
            "unit_quality": self.unit_quality,
            "rank_quality": self.rank_quality,
            "upgrade_quality": self.upgrade_quality,
            "mana_quality": self.mana_quality,
            "wave_quality": self.wave_quality,
            "hero_quality": self.hero_quality,
            "overall_quality": self.overall_quality,
            "quality_grade": self.quality_grade,
            "is_valid": self.is_valid,
            "is_valid_for_action": self.is_valid_for_action,
        }


@dataclass
class GameState:
    timestamp: float = field(default_factory=time.time)
    frame_id: int = 0

    # Board layout
    board: Board = field(default_factory=Board)

    # Core resources (None indicates not yet detected or unknown)
    mana: Optional[int] = None
    wave: Optional[Any] = None
    wave_detection: Optional[Any] = None
    summon_cost: Optional[int] = None
    deck_units: List[str] = field(default_factory=list)
    state_quality: StateQuality = field(default_factory=StateQuality)
    is_stable: bool = True

    # Monsters & Threat
    enemies: int = 0
    enemy_health: float = 0.0
    danger_level: float = 0.0  # 0.0 to 1.0
    upcoming_boss: str = "UNKNOWN"
    boss_timer_sec: float = 30.0

    # Hero & Deck powers
    hero: str = "UNKNOWN"
    hero_ability: str = "UNKNOWN"  # "READY", "ACTIVE", "COOLDOWN", "UNKNOWN"
    abilities: Dict[str, str] = field(default_factory=dict)
    cooldowns: Dict[str, float] = field(default_factory=dict)
    upgrade_levels: Dict[str, int] = field(default_factory=dict)
    game_screen_state: str = "IN_MATCH"

    # Computed state metrics
    overall_confidence: float = 0.0
    unit_detections: List[Any] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.state_quality is not None and not isinstance(self.state_quality, StateQuality):
            self.state_quality = StateQuality(**{f.name: getattr(self.state_quality, f.name, f.default) for f in fields(StateQuality)})
        if self.state_quality is None:
            self.state_quality = StateQuality()
        if self.state_quality is not None:
            if self.state_quality.overall_quality == 0.0:
                if self.overall_confidence > 0.0:
                    self.state_quality.overall_quality = self.overall_confidence
                elif self.state_quality.screen_quality > 0.0 or self.state_quality.board_quality > 0.0:
                    self.state_quality.compute_overall()
            if self.overall_confidence == 0.0 and self.state_quality.overall_quality > 0.0:
                self.overall_confidence = self.state_quality.overall_quality

    def compute_state_hash(self) -> str:
        """
        Expanded GameState hash including:
        board (15 cells with unit_type, rank, upgrade_level), mana, wave,
        hero, hero_ability, enemy_summary, danger, game_screen_state.
        """
        cells_sig = "_".join(
            f"{c.label}:{c.unit_type}:{c.rank}:{c.upgrade_level}"
            for c in self.board.cells
            if c.occupied
        )
        enemy_summary = f"{self.enemies}_{round(self.danger_level, 2)}"
        return (
            f"B[{cells_sig}]|M:{self.mana}|W:{self.wave}|H:{self.hero}:"
            f"{self.hero_ability}|E:{enemy_summary}|D:{round(self.danger_level, 2)}|S:{self.game_screen_state}"
            f"|U:{sorted(self.upgrade_levels.items())}|C:{self.summon_cost}|Deck:{sorted(self.deck_units)}"
        )

    def compute_board_hash(self) -> str:
        """
        Hash covering confirmed core gameplay elements:
        board (occupied cells with unit, rank, upgrade), mana, wave, summon cost, and upgrade levels.
        Excludes transient visual/animation fluctuations (monsters on track, danger level shifts).
        """
        cells_sig = "_".join(
            f"{c.label}:{c.unit_type}:{c.rank}:{c.upgrade_level}"
            for c in self.board.cells
            if c.occupied
        )
        return (
            f"B[{cells_sig}]|M:{self.mana}|W:{self.wave}"
            f"|U:{sorted(self.upgrade_levels.items())}|C:{self.summon_cost}|Deck:{sorted(self.deck_units)}"
        )

    def has_game_state_changed(self, other: Optional[GameState]) -> bool:
        """
        Separates visual/animation changes from confirmed game state changes.
        Returns True ONLY if verified board units, ranks, upgrades, mana, or wave changed.
        """
        if other is None:
            return True
        return self.compute_board_hash() != other.compute_board_hash()

    @property
    def mana_display(self) -> str:
        return str(self.mana) if self.mana is not None else "UNKNOWN"

    @property
    def wave_display(self) -> str:
        return str(self.wave) if self.wave is not None else "UNKNOWN"

    @property
    def free_cells_count(self) -> int:
        return self.board.free_cells_count

    @property
    def occupied_cells_count(self) -> int:
        return self.board.occupied_count

    @property
    def board_occupancy_ratio(self) -> float:
        return self.occupied_cells_count / max(1, self.board.total_cells)

    @property
    def available_merges(self) -> List[Tuple[str, str, str, int]]:
        merges = []
        for c1, c2 in self.board.find_available_merges():
            merges.append((c1.label, c2.label, c1.unit_type, c1.rank))
        return merges

    @property
    def available_upgrades(self) -> List[str]:
        if self.mana is None or not self.upgrade_levels:
            return []
        cost_map = {1: 100, 2: 200, 3: 400, 4: 700, 5: 999999}
        can_upgrade = []
        for unit_key, lvl in self.upgrade_levels.items():
            cost = cost_map.get(lvl, 999999)
            if self.mana >= cost and lvl < 5:
                can_upgrade.append(unit_key)
        return can_upgrade

    def to_dict(self) -> dict:
        return {
            "game_screen_state": self.game_screen_state,
            "is_stable": self.is_stable,
            "state_quality": self.state_quality.to_dict(),
            "summon_cost": self.summon_cost,
            "deck_units": list(self.deck_units),
            "timestamp": self.timestamp,
            "frame_id": self.frame_id,
            "board": self.board.to_dict(),
            "mana": self.mana,
            "wave": self.wave,
            "enemies": self.enemies,
            "enemy_health": self.enemy_health,
            "danger_level": round(self.danger_level, 4),
            "upcoming_boss": self.upcoming_boss,
            "boss_timer_sec": self.boss_timer_sec,
            "hero": self.hero,
            "hero_ability": self.hero_ability,
            "abilities": self.abilities,
            "cooldowns": self.cooldowns,
            "upgrade_levels": self.upgrade_levels,
            "free_cells": self.free_cells_count,
            "overall_confidence": round(self.overall_confidence, 4),
            "available_merges": self.available_merges,
            "available_upgrades": self.available_upgrades,
        }

    @classmethod
    def from_dict(cls, data: dict) -> GameState:
        board_data = data.get("board", {})
        board = Board.from_dict(board_data) if board_data else Board()
        return cls(
            game_screen_state=data.get("game_screen_state", "IN_MATCH"),
            is_stable=data.get("is_stable", True),
            state_quality=StateQuality(**{k:v for k,v in data.get("state_quality", {}).items() if k in {f.name for f in fields(StateQuality)}}),
            summon_cost=data.get("summon_cost"),
            deck_units=data.get("deck_units", []),
            timestamp=data.get("timestamp", time.time()),
            frame_id=data.get("frame_id", 0),
            board=board,
            mana=data.get("mana"),
            wave=data.get("wave"),
            enemies=data.get("enemies", 0),
            enemy_health=data.get("enemy_health", 0.0),
            danger_level=data.get("danger_level", 0.0),
            upcoming_boss=data.get("upcoming_boss", "UNKNOWN"),
            boss_timer_sec=data.get("boss_timer_sec", 30.0),
            hero=data.get("hero", "UNKNOWN"),
            hero_ability=data.get("hero_ability", "UNKNOWN"),
            abilities=data.get("abilities", {}),
            cooldowns=data.get("cooldowns", {}),
            upgrade_levels=data.get("upgrade_levels", {}),
            overall_confidence=data.get("overall_confidence", 0.0),
        )
