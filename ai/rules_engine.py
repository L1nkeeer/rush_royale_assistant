"""
Rush Royale game rules and legal move validation engine.
"""

from __future__ import annotations

from typing import List, Tuple

from game.board import Board
from game.cell import Cell
from game.game_state import GameState

UPGRADE_COSTS = {1: 100, 2: 200, 3: 400, 4: 700, 5: 999999}
SUMMON_COST_INCREMENT = 10  # Mana cost increases per summon


class RulesEngine:
    @staticmethod
    def is_valid_merge(c1: Cell, c2: Cell) -> bool:
        """Determines if c1 can be merged into c2."""
        return c1.is_mergeable_with(c2)

    @staticmethod
    def can_summon(state: GameState, summon_cost: int | None = None) -> bool:
        if state.mana is None:
            return False
        cost = state.summon_cost if summon_cost is None else summon_cost
        return cost is not None and state.mana >= cost and state.free_cells_count > 0

    @staticmethod
    def can_upgrade_card(state: GameState, unit_key: str) -> bool:
        if state.mana is None:
            return False
        lvl = state.upgrade_levels.get(unit_key, 1)
        cost = UPGRADE_COSTS.get(lvl, 999999)
        return state.mana >= cost and lvl < 5

    @staticmethod
    def can_use_hero_ability(state: GameState) -> bool:
        return state.hero_ability == "READY"
