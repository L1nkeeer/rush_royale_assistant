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
from ai import merge_policy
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


# `player_profile` rows come from SQLite and may legitimately hold NULL.
# `float(None)` raised inside every evaluate() call, which the caller turned
# into "scoring failed, use the engine score" - i.e. the whole evaluator
# silently stopped working.
def _profile_float(profile: Dict[str, Any], key: str, default: float) -> float:
    value = profile.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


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
        # One normalizer for the whole project: "Clock of Power", "cold_mage"
        # and "MageCold" resolve to the same key as their plain slugs.
        unit = merge_policy.norm_unit(candidate.unit_type)

        if candidate.action_type == PlayerActionType.MERGE:
            # Merging frees up 1 board slot (scaled by space_priority weight).
            # The learned `space_management` multiplier is applied BEFORE the
            # "+ board space" label is decided; otherwise the label could show
            # up next to a value below its own 1.5 threshold.
            space_weight = self.weights.get("space_priority", 1.5)
            space_mgmt = _profile_float(profile, "space_management", 0.82)
            f.board_space_gain = (
                3.5
                * (occupancy_ratio ** 1.5)
                * (space_weight / 1.5)
                * (0.7 + space_mgmt * 0.5)
            )
            if f.board_space_gain > 1.5:
                why_points.append("+ board space")

            # Rank improvement
            dps_weight = self.weights.get("dps_priority", 1.2)
            f.combat_gain = 2.0 * candidate.rank * (dps_weight / 1.2)
            f.merge_value = 2.5 + candidate.rank * 0.8
            why_points.append("+ rank improvement")

            # Real per-pawn contribution, when memory could read it (see
            # memory/dps.py).  Shares are read through merge_policy.DamageView
            # so scoring and the veto logic agree on one definition of "deals
            # nothing".
            view = merge_policy.damage_view_from_state(state)
            src_label = str(getattr(candidate, "source_cell", "") or "")
            tgt_label = str(getattr(candidate, "target_cell", "") or "")
            best_share = max(view.shares.values(), default=0.0)
            merge_kind = getattr(candidate, "merge_kind", "standard")

            def _share(label: str) -> Optional[float]:
                if not label:
                    return None
                value = view.share_of(label)
                if value is None and view.known and best_share > 0.0:
                    # A fresh pawn with no entry yet really dealt nothing.
                    value = 0.0
                return value

            # Which pawns actually disappear matters:
            #  - standard / mime: both cells are consumed, the result is a
            #    random unit one rank higher;
            #  - dryad: only the dryad is consumed, the target is promoted
            #    (penalising a top-DPS target here would punish the ideal play);
            #  - harlequin: the harlequin becomes a copy, the target survives;
            #  - scrapper: the eaten pawn is consumed, the scrapper survives.
            if merge_kind in ("dryad_upgrade", "harlequin_copy"):
                lost_labels = [src_label]
            elif merge_kind == "scrapper_consume":
                lost_labels = [tgt_label] if unit == "scrapper" else [src_label]
            else:
                lost_labels = [src_label, tgt_label]

            shares = [s for s in (_share(label) for label in lost_labels) if s is not None]
            if shares and best_share > 0.0:
                if max(shares) > 0.9:
                    f.bad_merge += 0.6
                    why_points.append("- merges a top damage dealer")
                elif min(shares) < 0.05:
                    f.merge_value += 1.2
                    why_points.append("+ its copy deals no damage")

            # Future merge potential
            if candidate.rank < 4:
                f.future_merge_value = 2.0
                why_points.append("+ future merge potential")

            # Deck-aware effects.
            if merge_kind == "scrapper_consume":
                src_c = state.board.get_cell_by_label(src_label)
                tgt_c = state.board.get_cell_by_label(tgt_label)
                src_u = merge_policy.norm_unit(getattr(src_c, "unit_type", ""))
                tgt_u = merge_policy.norm_unit(getattr(tgt_c, "unit_type", ""))
                food_cell = tgt_c if src_u == "scrapper" else src_c
                food_unit = merge_policy.norm_unit(getattr(food_cell, "unit_type", ""))
                food_rank = int(getattr(food_cell, "rank", 1) or 1)
                food_policy = merge_policy.get_policy(food_unit)

                free_cells = getattr(state, "free_cells_count", 15 - state.occupied_cells_count)
                is_full_board = (state.occupied_cells_count >= 15) and (free_cells <= 0)
                if is_full_board:
                    f.board_space_gain += 4.5
                    f.ability_value += 3.5
                    f.merge_value += 2.0
                    why_points.append("+ emergency Scrapper board unlock")
                else:
                    f.bad_merge += 20.0
                    why_points.append("- premature Scrapper consume (board has space)")

                if food_unit in ("dryad", "harlequin"):
                    f.bad_merge += 15.0
                    why_points.append(f"- consume essential {food_unit}")
                elif food_policy.role == merge_policy.Role.DPS:
                    f.bad_merge += 6.0 + food_rank * 2.0
                    why_points.append("- consume DPS attacker")
                elif food_policy.role in (
                    merge_policy.Role.ECONOMY,
                    merge_policy.Role.CONTROL,
                ) or food_unit in ("priestess", "coldmage", "mime", "scrapper"):
                    if is_full_board:
                        f.merge_value += 2.0
                        why_points.append(f"+ consume low-priority {food_unit}")
            elif unit == "genie":
                if candidate.rank <= 2:
                    f.merge_value += 3.5
                    f.combat_gain += 2.0
                    why_points.append("+ Genie merge vortex / charge tempo")
                else:
                    f.bad_merge += 15.0
                    why_points.append("- preserve high-rank Genie damage dealer")
            elif unit == "summoner":
                f.ability_value += 5.0
                f.board_space_gain += 3.0
                f.merge_value += 2.5
                why_points.append("+ Summoner bonus pawn spawn")
            elif unit in ("sword", "mysticalsword"):
                f.ability_value += 4.0
                f.merge_value += 2.0
                why_points.append("+ Sword orb boost")
            elif unit == "priestess":
                f.future_merge_value += 1.5
                f.ability_value += 2.0
                why_points.append("+ Priestess mana potential")
                mana = getattr(state, "mana", None)
                cost = getattr(state, "summon_cost", None) or 100
                if mana is not None and cost is not None and mana < cost:
                    f.ability_value += 5.0
                    f.combat_gain += 2.5
                    why_points.append("+ emergency mana recovery")
                elif mana is not None and cost is not None and mana < cost * 2:
                    f.ability_value += 2.0
                    why_points.append("+ economy acceleration")
            elif unit == "shaman":
                f.ability_value += 4.5 if candidate.rank <= 2 else 3.5
                if candidate.rank <= 2:
                    f.merge_value += 1.5
                why_points.append("+ Shaman boost")
            elif unit == "witch":
                f.ability_value += 3.0
                if candidate.rank <= 2:
                    f.merge_value += 1.5
                    why_points.append("+ Witch curse/buff tempo")
                else:
                    why_points.append("+ opponent pressure")
            elif unit == "coldmage":
                # Retain 1-2 Cold Mages for crowd control; merge redundant copies
                # (> 2) away.  Only copies of the SAME rank are interchangeable:
                # three mages at ranks 1/2/3 are not "redundant", they are the
                # only legal merge partners for a fourth at each rank.
                cold_count = sum(
                    1
                    for c in getattr(state.board, "cells", [])
                    if merge_policy.norm_unit(getattr(c, "unit_type", "")) == "coldmage"
                    and int(getattr(c, "rank", 0) or 0) == int(candidate.rank or 0)
                )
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

            # Survival value under pressure (scaled by danger_scaling weight).
            # It and the "reduces unit count" caution below are mutually
            # exclusive: firing both produced "+ survival value" and
            # "- caution" in the same explanation and cancelled out.
            danger_scale = self.weights.get("danger_scaling", 2.0)
            thin_board = state.occupied_cells_count <= 4
            if danger > 0.5 and not thin_board:
                f.survival_value += 3.0 * (danger_scale / 2.0)
                why_points.append("+ survival value")

            # Penalty for early merge reducing count under pressure (preserve pawns unless Shaman/Priestess)
            if thin_board and danger > 0.4 and unit not in {"shaman", "priestess"}:
                f.bad_merge += 4.0
                why_points.append("- caution: reduces unit count")

            # Emergency Boss Dodge / Threat Evacuation
            targeted_cells = getattr(state, "targeted_cells", {}) or {}
            src_lbl = getattr(candidate, "source_cell", "")
            if src_lbl and (src_lbl in targeted_cells or any(getattr(c, "is_targeted", False) for c in getattr(getattr(state, "board", None), "cells", []) if getattr(c, "label", "") == src_lbl)):
                f.survival_value += 8.0
                why_points.append("+ Emergency boss dodge: salvages unit under threat")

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
                tgt_cell = state.board.get_cell_by_label(str(getattr(candidate, "target_cell", "") or ""))
                bonus = merge_policy.dryad_bonus(tgt_cell, view)
                if bonus > 0.0:
                    f.merge_value += bonus
                t_u = merge_policy.norm_unit(getattr(tgt_cell, "unit_type", "")) if tgt_cell else ""
                if t_u == "genie":
                    f.ability_value += 8.0
                    f.combat_gain += 6.0
                    f.merge_value += 4.0
                    why_points.append("+ Dryad prioritize Genie hyper-carry")

            if getattr(candidate, "merge_kind", "") == "harlequin_copy":
                tgt_cell = state.board.get_cell_by_label(str(getattr(candidate, "target_cell", "") or ""))
                t_u = merge_policy.norm_unit(getattr(tgt_cell, "unit_type", "")) if tgt_cell else ""
                free_c = getattr(state, "free_cells_count", 15 - state.occupied_cells_count)
                if t_u == "summoner" and (state.occupied_cells_count < 13 or free_c > 2):
                    f.ability_value += 6.0
                    f.merge_value += 4.0
                    why_points.append("+ Harlequin copy Summoner for board swarm")
                elif t_u == "dryad":
                    f.ability_value += 7.0
                    f.combat_gain += 4.0
                    why_points.append("+ Harlequin copy Dryad to promote core carry")
                elif t_u in ("sword", "mysticalsword"):
                    f.ability_value += 4.0
                    why_points.append("+ Harlequin copy Sword for orb buffs")

            for w in arch_eval.why_reasons:
                if w not in why_points:
                    why_points.append(w)

            # 2. EXPECTIMAX MONTE CARLO SIMULATION & BRICK RISK
            # `upgrade_levels` can be present but None (restored state), so the
            # `or {}` is required: only a missing attribute is covered by the
            # getattr default.
            deck_cards = (
                profile.get("deck")
                or getattr(state, "deck_units", None)
                or list((getattr(state, "upgrade_levels", None) or {}).keys())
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

            # Incorporate expected combat value and DPS chance from forward simulation.
            # Capped: the evaluator's other factors are single digits, so an
            # unbounded gain (a late merge can swing dozens of points) would
            # silently turn the score into "combat_gain only".
            curr_power = self.simulator.evaluate_board_simple_power(state.board)
            power_gain = min(5.0, max(0.0, sim_res.expected_value - curr_power))
            if power_gain > 0.0:
                f.combat_gain += round(power_gain * dps_weight * (0.8 + 0.4 * sim_res.dps_probability), 2)
            if sim_res.dps_probability >= 0.4:
                why_points.append(f"+ {int(sim_res.dps_probability * 100)}% chance for DPS upgrade")

            # 3. HIGH RANK DPS MERGE RISK UNDER DANGER
            if merge_policy.get_policy(unit).role == merge_policy.Role.DPS and candidate.rank >= 2:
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
                # Neutral wording: this branch adds no points, so a "+" label
                # made an empty evaluation read like a recommendation.
                why_points.append("hold action and conserve resources (neutral)")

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
            f.merge_value += (_profile_float(profile, "merge_aggressiveness", 0.5) - 0.5) * 0.8
            if f.bad_merge > 0:
                risk_tol = _profile_float(profile, "risk_tolerance", 0.35)
                f.bad_merge *= max(0.5, 1.3 - risk_tol * 0.8)
            # NOTE: `space_management` is already folded into board_space_gain
            # above (before the "+ board space" label was decided).  Applying it
            # twice made the factor both mislabelled and double-scaled.
        elif candidate.action_type == PlayerActionType.UPGRADE:
            f.combat_gain += (_profile_float(profile, "upgrade_priority", 0.5) - 0.5) * 0.8
        elif candidate.action_type in (PlayerActionType.HERO_ABILITY, PlayerActionType.ABILITY):
            f.ability_value += (_profile_float(profile, "ability_usage", 0.5) - 0.5) * 0.6

        score = round(f.total_score, 2)
        reason_str = ", ".join(why_points)
        return score, f, reason_str, why_points
