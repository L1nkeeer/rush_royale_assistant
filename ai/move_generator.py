"""
Move Generator: generates all legal candidate actions for a given GameState.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from ai.rules_engine import RulesEngine
from game.action import PlayerActionType
from game.game_state import GameState


@dataclass
class CandidateAction:
    action_type: PlayerActionType
    source_cell: Optional[str] = None
    target_cell: Optional[str] = None
    unit_type: Optional[str] = None
    rank: int = 1
    description: str = ""
    estimated_cost: int = 0
    merge_kind: str = "standard"  # "standard", "dryad_upgrade", "harlequin_copy", "scrapper_consume", "mime_merge"


class MoveGenerator:
    def __init__(self):
        self.rules = RulesEngine()

    def _determine_merge_meta(self, c_src, c_tgt) -> Optional[Tuple[str, str]]:
        """Returns (merge_kind, description) or None if directional merge is illegal."""
        s_u = (c_src.unit_type or "").strip().lower().replace("_", "")
        t_u = (c_tgt.unit_type or "").strip().lower().replace("_", "")
        new_rank = c_src.rank + 1

        # Dryad: only dragging Dryad onto target
        if s_u == "dryad" and t_u != "dryad":
            return "dryad_upgrade", f"Dryad promotion: upgrade {c_tgt.label} ({c_tgt.unit_type}) to Rank {new_rank}"
        if t_u == "dryad" and s_u != "dryad":
            return None

        # Harlequin: only dragging Harlequin onto target
        if s_u == "harlequin" and t_u != "harlequin":
            return "harlequin_copy", f"Harlequin copy: transform into {c_tgt.unit_type} at Rank {c_src.rank}"
        if t_u == "harlequin" and s_u != "harlequin":
            return None

        # Scrapper: eats target (or pawn dragged onto scrapper)
        if s_u == "scrapper" and t_u != "scrapper":
            return "scrapper_consume", f"Scrapper consume: feed {c_tgt.label} to charge board-wide rank buff"
        if t_u == "scrapper" and s_u != "scrapper":
            return "scrapper_consume", f"Scrapper consume: feed {c_src.label} to charge board-wide rank buff"

        if s_u == "mime" or t_u == "mime":
            return "mime_merge", f"Mime wildcard merge: {c_src.label} -> {c_tgt.label} (Rank {new_rank})"

        if s_u != t_u:
            return None

        return "standard", f"Merge {c_src.label} into {c_tgt.label} (Rank {c_src.rank} -> {new_rank})"

    def generate_all_candidates(self, state: GameState, summon_cost: Optional[int] = None) -> List[CandidateAction]:
        candidates: List[CandidateAction] = []
        summon_cost = state.summon_cost if summon_cost is None else summon_cost

        # 1. Candidate Merges
        merges = state.board.find_available_merges()
        for c1, c2 in merges:
            # Merge c1 -> c2
            meta_12 = self._determine_merge_meta(c1, c2)
            if meta_12 is not None:
                kind_12, desc_12 = meta_12
                candidates.append(CandidateAction(
                    action_type=PlayerActionType.MERGE,
                    source_cell=c1.label,
                    target_cell=c2.label,
                    unit_type=c1.unit_type,
                    rank=c1.rank,
                    description=desc_12,
                    merge_kind=kind_12,
                ))
            # Merge c2 -> c1 (symmetric option with different target tile location)
            meta_21 = self._determine_merge_meta(c2, c1)
            if meta_21 is not None:
                kind_21, desc_21 = meta_21
                candidates.append(CandidateAction(
                    action_type=PlayerActionType.MERGE,
                    source_cell=c2.label,
                    target_cell=c1.label,
                    unit_type=c2.unit_type,
                    rank=c2.rank,
                    description=desc_21,
                    merge_kind=kind_21,
                ))

        # 2. Candidate Deck Upgrades
        for unit_key in state.available_upgrades:
            if not self.rules.can_upgrade_card(state, unit_key):
                continue
            lvl = state.upgrade_levels.get(unit_key, 1)
            candidates.append(CandidateAction(
                action_type=PlayerActionType.UPGRADE,
                unit_type=unit_key,
                description=f"Power-up {unit_key} to level {lvl + 1}"
            ))

        # 3. Candidate Hero Ability
        if self.rules.can_use_hero_ability(state):
            candidates.append(CandidateAction(
                action_type=PlayerActionType.HERO_ABILITY,
                description=f"Activate hero ability ({state.hero})"
            ))

        # 4. Candidate Summon
        if self.rules.can_summon(state, summon_cost):
            candidates.append(CandidateAction(
                action_type=PlayerActionType.SUMMON,
                estimated_cost=summon_cost,
                description=f"Summon random unit ({summon_cost} mana)"
            ))

        # 5. Candidate Wait / Save Mana
        candidates.append(CandidateAction(
            action_type=PlayerActionType.WAIT,
            description="Wait & save mana for high wave / boss threat"
        ))

        return candidates
