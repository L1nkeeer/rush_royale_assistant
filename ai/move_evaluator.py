"""
Move Evaluator: evaluates actions based on multi-factor heuristics and historical performance.
Implements structured explanations (+ board space, + rank improvement, + survival value, etc.).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ai.archetypes import ArchetypeEngine, DeckArchetype
from ai.board_simulator import BoardSimulator
from ai.boss_advisor import BossAdvisor
from ai.move_generator import CandidateAction
from game.action import PlayerActionType
from game.game_state import GameState


@dataclass
class EvaluationFactors:
    combat_gain: float = 0.0
    board_space_gain: float = 0.0
    merge_value: float = 0.0
    survival_value: float = 0.0
    future_merge_value: float = 0.0
    ability_value: float = 0.0
    bad_merge: float = 0.0
    wasted_mana: float = 0.0
    lost_unit_value: float = 0.0
    unnecessary_action: float = 0.0

    @property
    def total_score(self) -> float:
        return (
            self.combat_gain
            + self.board_space_gain
            + self.merge_value
            + self.survival_value
            + self.future_merge_value
            + self.ability_value
            - self.bad_merge
            - self.wasted_mana
            - self.lost_unit_value
            - self.unnecessary_action
        )


class MoveEvaluator:
    def __init__(self):
        self.weights: Dict[str, float] = {
            "space_priority": 1.5,
            "danger_scaling": 2.0,
            "dps_priority": 1.2,
        }
        self.simulator = BoardSimulator()
        self.archetype_engine = ArchetypeEngine()
        self.boss_advisor = BossAdvisor()

    def evaluate(
        self,
        candidate: CandidateAction,
        state: GameState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, EvaluationFactors, str, List[str]]:
        """
        Evaluates a candidate action against current game state.
        Returns: (total_score: float, factors: EvaluationFactors, reason: str, why_points: List[str]).
        """
        f = EvaluationFactors()
        why_points: List[str] = []

        occupancy_ratio = state.board_occupancy_ratio
        danger = state.danger_level
        profile = player_profile or {}
        unit = (candidate.unit_type or "").lower().replace("_", "").replace("-", "")

        if candidate.action_type == PlayerActionType.MERGE:
            # Merging frees up 1 board slot (scaled by space_priority weight)
            space_weight = self.weights.get("space_priority", 1.5)
            f.board_space_gain = 3.5 * (occupancy_ratio ** 1.5) * (space_weight / 1.5)
            if f.board_space_gain > 1.5:
                why_points.append("+ board space")

            # Rank improvement
            dps_weight = self.weights.get("dps_priority", 1.2)
            f.combat_gain = 2.0 * candidate.rank * (dps_weight / 1.2)
            f.merge_value = 2.5 + candidate.rank * 0.8
            why_points.append("+ rank improvement")

            # Future merge potential
            if candidate.rank < 4:
                f.future_merge_value = 2.0
                why_points.append("+ future merge potential")

            # Deck-aware effects.
            if unit == "priestess":
                f.future_merge_value += 1.5
                why_points.append("+ Priestess mana potential")
            elif unit == "shaman":
                f.ability_value += 3.5
                why_points.append("+ Shaman boost")
            elif unit == "witch":
                f.ability_value += 2.0
                why_points.append("+ opponent pressure")
            elif unit == "coldmage":
                # Retain 1-2 Cold Mages for crowd control; merge redundant copies (> 2) away
                cold_count = sum(1 for c in getattr(state.board, "cells", []) if (getattr(c, "unit_type", "") or "").lower() == "coldmage")
                if cold_count > 2:
                    f.board_space_gain += 2.0
                    why_points.append("+ reduce redundant CC")
                else:
                    f.survival_value += 1.0
                    why_points.append("+ keep crowd control")
            elif unit == "clock":
                # Clock of Power provides passive attack speed boost/debuff; hold higher ranks
                if candidate.rank >= 2:
                    f.bad_merge += 1.5
                    why_points.append("- preserve Clock passive buff")
                else:
                    f.merge_value += 1.0
                    why_points.append("+ upgrade Clock rank")

            # Survival value under pressure (scaled by danger_scaling weight)
            danger_scale = self.weights.get("danger_scaling", 2.0)
            if danger > 0.5 or (danger * danger_scale > 1.0):
                f.survival_value = 3.0 * (danger_scale / 2.0)
                why_points.append("+ survival value")

            # Penalty for early merge reducing count under pressure (preserve pawns unless Shaman/Priestess)
            if state.occupied_cells_count <= 4 and danger > 0.4 and unit not in {"shaman", "priestess"}:
                f.bad_merge = 4.0
                why_points.append("- caution: reduces unit count")

            # 1. ADVANCED ARCHETYPE & SPATIAL FORMATION EVALUATION
            arch_eval = self.archetype_engine.evaluate_action_synergy(
                src_label=candidate.source_cell,
                tgt_label=candidate.target_cell,
                unit_type=candidate.unit_type,
                rank=candidate.rank,
                merge_kind=getattr(candidate, "merge_kind", "standard"),
                state=state,
            )
            if arch_eval.synergy_score_delta > 0:
                f.combat_gain += arch_eval.synergy_score_delta
            elif arch_eval.synergy_score_delta < 0:
                f.bad_merge += abs(arch_eval.synergy_score_delta)

            if unit == "dryad" or getattr(candidate, "merge_kind", "") == "dryad_upgrade":
                f.merge_value += 3.0

            for w in arch_eval.why_reasons:
                if w not in why_points:
                    why_points.append(w)

            # 2. EXPECTIMAX MONTE CARLO SIMULATION & BRICK RISK
            deck_cards = (
                profile.get("deck")
                or getattr(state, "deck_units", None)
                or list(getattr(state, "upgrade_levels", {}).keys())
            )
            sim_res = self.simulator.simulate_merge(
                candidate, state, player_deck=deck_cards
            )
            if sim_res.brick_probability > 0.15:
                f.bad_merge += sim_res.brick_probability * 5.0
                why_points.append(f"- caution: {int(sim_res.brick_probability * 100)}% risk of bricking high-rank unit")
            if sim_res.is_deterministic and unit != "dryad":
                f.merge_value += 1.5
                why_points.append("+ deterministic merge outcome")

            # Incorporate expected combat value and DPS chance from forward simulation
            curr_power = self.simulator.evaluate_board_simple_power(state.board)
            power_gain = max(0.0, sim_res.expected_value - curr_power)
            if power_gain > 0.0:
                f.combat_gain += round(power_gain * dps_weight * (0.8 + 0.4 * sim_res.dps_probability), 2)
            if sim_res.dps_probability >= 0.4:
                why_points.append(f"+ {int(sim_res.dps_probability * 100)}% chance for DPS upgrade")

            # 3. HIGH RANK DPS MERGE RISK UNDER DANGER
            if unit in ("inquisitor", "demonhunter", "cultist", "monk", "bladedancer") and candidate.rank >= 2:
                if danger > 0.40:
                    f.bad_merge += 3.5
                    why_points.append("- high risk: converting DPS into random unit under threat")

            # 4. BOSS THREAT ADVISOR
            boss_adv = self.boss_advisor.advise_for_action(candidate, state)
            if boss_adv.action_modifier > 0:
                f.survival_value += boss_adv.action_modifier
            elif boss_adv.action_modifier < 0:
                f.bad_merge += abs(boss_adv.action_modifier)
            for w in boss_adv.why_points:
                if w not in why_points:
                    why_points.append(w)

        elif candidate.action_type == PlayerActionType.SUMMON:
            if state.free_cells_count > 0:
                f.combat_gain = 3.0
                f.future_merge_value = 2.5
                why_points.append("+ board presence")
                why_points.append("+ future merge potential")
                if danger > 0.4:
                    f.survival_value = 2.0
                    why_points.append("+ survival value")
            else:
                f.unnecessary_action = 10.0
                why_points.append("- no board space")

        elif candidate.action_type == PlayerActionType.UPGRADE:
            f.combat_gain = 4.0
            why_points.append("+ global unit power")
            if danger > 0.5:
                f.survival_value = 2.5
                why_points.append("+ survival value")
            else:
                why_points.append("+ damage scaling")

        elif candidate.action_type in (PlayerActionType.HERO_ABILITY, PlayerActionType.ABILITY):
            if danger > 0.4:
                f.ability_value = 7.0
                f.survival_value = 5.0
                why_points.append("+ emergency hero defense")
                why_points.append("+ survival value")
            else:
                f.unnecessary_action = 3.0
                why_points.append("- hero ability saved for higher threat wave")

        elif candidate.action_type == PlayerActionType.WAIT:
            if danger < 0.25 and occupancy_ratio < 0.85:
                f.combat_gain = 1.0
                why_points.append("+ bank mana for boss")
            elif danger > 0.5:
                f.unnecessary_action = 6.0
                why_points.append("- waiting under high danger is risky")
            else:
                why_points.append("+ hold action and conserve resources")

        if candidate.action_type != PlayerActionType.MERGE:
            boss_adv = self.boss_advisor.advise_for_action(candidate, state)
            if boss_adv.action_modifier > 0:
                f.survival_value += boss_adv.action_modifier
            elif boss_adv.action_modifier < 0:
                f.unnecessary_action += abs(boss_adv.action_modifier)
            for w in boss_adv.why_points:
                if w not in why_points:
                    why_points.append(w)

        if not why_points:
            why_points.append("+ maintain tactical board tempo")

        # Learned player style gently adjusts tie-breaking without overriding
        # legality or the tactical factors above.
        if candidate.action_type == PlayerActionType.MERGE:
            f.merge_value += (float(profile.get("merge_aggressiveness", 0.5)) - 0.5) * 0.8
            if f.bad_merge > 0:
                risk_tol = float(profile.get("risk_tolerance", 0.35))
                f.bad_merge *= max(0.5, 1.3 - risk_tol * 0.8)
            space_mgmt = float(profile.get("space_management", 0.82))
            f.board_space_gain *= (0.7 + space_mgmt * 0.5)
        elif candidate.action_type == PlayerActionType.UPGRADE:
            f.combat_gain += (float(profile.get("upgrade_priority", 0.5)) - 0.5) * 0.8
        elif candidate.action_type in (PlayerActionType.HERO_ABILITY, PlayerActionType.ABILITY):
            f.ability_value += (float(profile.get("ability_usage", 0.5)) - 0.5) * 0.6

        score = round(f.total_score, 2)
        reason_str = ", ".join(why_points)
        return score, f, reason_str, why_points
