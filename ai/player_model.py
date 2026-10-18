"""
Player Style Model: tracks player behavioral tendencies, aggressiveness,
and decision preferences across observed matches.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import List

from game.action import ActionRecord, PlayerActionType


@dataclass
class PlayerStyle:
    merge_aggressiveness: float = 0.62
    upgrade_priority: float = 0.71
    ability_usage: float = 0.48
    risk_tolerance: float = 0.35
    space_management: float = 0.82
    total_matches_observed: int = 0

    def update_from_actions(self, actions: List[ActionRecord]) -> None:
        """Updates behavioral style metrics from a completed match."""
        if not actions:
            return

        total = len(actions)
        merges = sum(1 for a in actions if a.action == PlayerActionType.MERGE)
        upgrades = sum(1 for a in actions if a.action == PlayerActionType.UPGRADE)
        abilities = sum(1 for a in actions if a.action in (PlayerActionType.ABILITY, PlayerActionType.HERO_ABILITY))

        # Alpha smoothing factor for online update
        alpha = 0.15

        # Merge aggressiveness: proportion of merges vs other actions
        observed_merge_rate = merges / total
        self.merge_aggressiveness = round(
            (1 - alpha) * self.merge_aggressiveness + alpha * min(1.0, observed_merge_rate * 2.0), 2
        )

        # Upgrade priority
        observed_upgrade_rate = upgrades / total
        self.upgrade_priority = round(
            (1 - alpha) * self.upgrade_priority + alpha * min(1.0, observed_upgrade_rate * 3.0), 2
        )

        # Ability usage
        observed_ability_rate = abilities / total
        self.ability_usage = round(
            (1 - alpha) * self.ability_usage + alpha * min(1.0, observed_ability_rate * 4.0), 2
        )

        # Risk tolerance: proportion of higher-rank merges
        high_rank_merges = sum(
            1 for a in actions
            if a.action == PlayerActionType.MERGE and (getattr(a, "rank_before", 1) or 1) >= 2
        )
        observed_risk = (high_rank_merges / max(1, merges)) if merges > 0 else self.risk_tolerance
        self.risk_tolerance = round(
            (1 - alpha) * self.risk_tolerance + alpha * min(1.0, observed_risk * 1.5), 2
        )

        # Space management: actions maintaining board capacity
        space_actions = sum(
            1 for a in actions if a.action in (PlayerActionType.MERGE, PlayerActionType.SUMMON)
        )
        observed_space = space_actions / total
        self.space_management = round(
            (1 - alpha) * self.space_management + alpha * min(1.0, observed_space * 1.2), 2
        )

        self.total_matches_observed += 1

    def to_dict(self) -> dict:
        return asdict(self)
