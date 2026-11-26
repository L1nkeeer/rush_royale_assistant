"""
Rush Royale AI Game Assistant - Move Evaluator.
Evaluates candidate actions against current game state using multi-factor heuristics.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ai import merge_policy
from ai.archetypes import ArchetypeEngine
from ai.board_simulator import BoardSimulator
from ai.boss_advisor import BossAdvisor
from ai.imitation_learner import ImitationPolicyManager
from ai.move_generator import CandidateAction
from game.action import PlayerActionType
from game.game_state import GameState

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

logger = logging.getLogger("MoveEvaluator")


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
        positive = (
            self.combat_gain
            + self.board_space_gain
            + self.merge_value
            + self.survival_value
            + self.future_merge_value
            + self.ability_value
        )
        negative = (
            self.bad_merge
            + self.wasted_mana
            + self.lost_unit_value
            + self.unnecessary_action
        )
        return round(positive - negative, 2)


def _profile_float(profile: Dict[str, Any], key: str, default: float) -> float:
    try:
        return float(profile.get(key, default))
    except (TypeError, ValueError):
        return default


class MoveEvaluator:
    def __init__(
        self,
        weights: Optional[Dict[str, float]] = None,
        simulator: Optional[BoardSimulator] = None,
        boss_advisor: Optional[BossAdvisor] = None,
        archetypes: Optional[ArchetypeEngine] = None,
        config: Optional[Any] = None,
    ):
        self.weights = weights or {}
        self.simulator = simulator or BoardSimulator()
        self.boss_advisor = boss_advisor or BossAdvisor()
        self.archetypes = archetypes or ArchetypeEngine()
        self._config = config
        data_dir = getattr(config, "data_dir", None) if config is not None else None
        self.imitation_policy = ImitationPolicyManager(data_dir=data_dir)

    @property
    def config(self) -> Optional[Any]:
        return self._config

    @config.setter
    def config(self, value: Optional[Any]) -> None:
        self._config = value
        new_data_dir = getattr(value, "data_dir", None) if value is not None else None
        if new_data_dir is not None and self.imitation_policy is not None:
            from pathlib import Path
            target_dir = Path(new_data_dir)
            if self.imitation_policy.data_dir != target_dir:
                self.imitation_policy.data_dir = target_dir
                self.imitation_policy.models_dir = target_dir / "models"
                self.imitation_policy.reload()

    def evaluate(
        self,
        candidate: CandidateAction,
        state: GameState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, EvaluationFactors, str, List[str]]:
        f = EvaluationFactors()
        why_points: List[str] = []

        occupancy_ratio = getattr(state, "board_occupancy_ratio", 0.5)
        danger = getattr(state, "danger_level", 0.0) or 0.0
        profile = player_profile or {}

        unit = merge_policy.norm_unit(getattr(candidate, "unit_type", ""))
        action_type = getattr(candidate, "action_type", PlayerActionType.MERGE)
        action_val = getattr(action_type, "value", str(action_type))

        if action_val == "MERGE":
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

            dps_weight = self.weights.get("dps_priority", 1.2)
            merge_aggr = _profile_float(profile, "merge_aggressiveness", 0.5)
            rank = getattr(candidate, "rank", 1) or 1
            f.combat_gain = 2.0 * rank * (dps_weight / 1.2)
            f.merge_value = (2.5 + rank * 0.8) * (0.90 + merge_aggr * 0.20)
            why_points.append("+ rank improvement")

            view = merge_policy.damage_view_from_state(state)
            src_label = str(getattr(candidate, "source_cell", "") or "")
            tgt_label = str(getattr(candidate, "target_cell", "") or "")
            best_share = max(view.shares.values(), default=0.0)
            merge_kind = getattr(candidate, "merge_kind", "standard") or "standard"

            def _share(label: str) -> Optional[float]:
                if not label:
                    return None
                # Missing labels are unknown, not proof of zero damage. Memory
                # snapshots can omit a pawn after movement/merge; only an
                # explicit zero in the source data should count as zero damage.
                return view.share_of(label)

            if merge_kind in ("dryad_upgrade", "harlequin_copy"):
                lost_labels = [src_label]
            elif merge_kind == "scrapper_consume":
                lost_labels = [tgt_label] if unit == "scrapper" else [src_label]
            else:
                lost_labels = [src_label, tgt_label]

            shares = [s for s in (_share(lbl) for lbl in lost_labels) if s is not None]
            if shares and best_share > 0.0:
                if max(shares) > 0.9 or (merge_kind == "scrapper_consume" and any(s >= 0.50 for s in shares)):
                    f.bad_merge += 1.5
                    why_points.append("- merges a top damage dealer")
                elif min(shares) < 0.05:
                    f.merge_value += 1.2
                    why_points.append("+ its copy deals no damage")

            if rank < 4:
                f.future_merge_value += 1.8
                why_points.append("+ future merge potential")

            board = getattr(state, "board", None)
            c_src = board.get_cell_by_label(src_label) if (board and src_label) else None
            c_tgt = board.get_cell_by_label(tgt_label) if (board and tgt_label) else None
            t_u = merge_policy.norm_unit(getattr(c_tgt, "unit_type", "")) if c_tgt else ""
            s_u = merge_policy.norm_unit(getattr(c_src, "unit_type", "")) if c_src else unit

            # Scrapper / Dragon consume scoring
            is_consume_move = merge_kind in ("scrapper_consume", "dragon_consume") or "scrapper" in unit
            if is_consume_move:
                if occupancy_ratio >= 0.99:
                    f.board_space_gain += 4.5
                    f.merge_value += 2.0
                    why_points.append("+ emergency Scrapper board unlock")
                else:
                    f.bad_merge += 18.0
                    f.unnecessary_action += 6.0
                    why_points.append("- premature Scrapper consume (board has space)")

                if s_u == "scrapper" and t_u == "scrapper":
                    s_r = int(getattr(c_src, "rank", 1) or 1)
                    t_r = int(getattr(c_tgt, "rank", 1) or 1)
                    food_u = t_u if s_r >= t_r else s_u
                elif s_u == "scrapper":
                    food_u = t_u
                else:
                    food_u = s_u

                if food_u in ("priestess", "coldmage", "mime", "summoner", "scrapper"):
                    f.merge_value += 2.0
                    why_points.append(f"+ consume low-priority {food_u}")
                elif food_u in ("dryad", "harlequin"):
                    f.bad_merge += 15.0
                    why_points.append(f"- consume essential {food_u}")
                elif merge_policy.get_policy(food_u).role == merge_policy.Role.DPS:
                    f.bad_merge += 8.0
                    why_points.append("- consume DPS attacker")

            # Priestess battery scoring
            if s_u == "priestess" and t_u == "priestess":
                f.ability_value += 3.5
                f.merge_value += 1.5
                why_points.append("+ Priestess mana potential")
                mana = getattr(state, "mana", 0) or 0
                summon_cost = getattr(state, "summon_cost", 100) or 100
                if mana < summon_cost:
                    f.ability_value += 4.0
                    f.survival_value += 2.0
                    why_points.append("+ emergency mana recovery")
                else:
                    f.ability_value += 1.5
                    why_points.append("+ economy acceleration")

            # Shaman boost scoring
            if s_u == "shaman" and t_u == "shaman":
                f.ability_value += 4.0
                f.merge_value += 2.0
                why_points.append("+ Shaman boost")
                if rank <= 2:
                    f.ability_value += 2.0
                    f.merge_value += 1.0

            # Witch curse/tempo scoring
            if s_u == "witch" and t_u == "witch":
                f.ability_value += 3.0
                if rank <= 2:
                    why_points.append("+ Witch curse/buff tempo")
                else:
                    why_points.append("+ opponent pressure")

            # CC reduction scoring
            if s_u == "coldmage" and t_u == "coldmage" and board:
                same_rank_cc = sum(1 for _c in board.cells if not _c.is_empty and merge_policy.norm_unit(_c.unit_type) == "coldmage" and _c.rank == rank)
                if same_rank_cc >= 4:
                    f.merge_value += 2.0
                    why_points.append("+ reduce redundant CC")
                else:
                    why_points.append("+ keep crowd control")

            # Survival vs caution under danger
            if danger >= 0.7 and board:
                occupied_count = sum(1 for _c in board.cells if not _c.is_empty)
                if occupied_count <= 2:
                    f.bad_merge += 1.5
                    why_points.append("- caution: reduces unit count")
                else:
                    f.survival_value += 3.0
                    why_points.append("+ survival value")

            # Clock scoring
            if s_u == "clock" and t_u == "clock":
                if rank >= 3:
                    f.bad_merge += 2.0
                    why_points.append("- preserve Clock passive buff")
                else:
                    f.merge_value += 1.5
                    why_points.append("+ upgrade Clock rank")

            # Dryad upgrade on core DPS & Genie
            is_dryad_action = (s_u == "dryad") or (merge_kind == "dryad_upgrade")
            if is_dryad_action and c_tgt and not getattr(c_tgt, "is_empty", True):
                if t_u in ("inquisitor", "cultist", "monk", "bladedancer", "demonhunter", "genie", "witch", "boreas"):
                    f.combat_gain += 4.0
                    f.merge_value += 4.0
                    why_points.append("+ guaranteed core DPS promotion")
                if t_u == "genie":
                    f.combat_gain += 12.0
                    f.ability_value += 8.0
                    why_points.append("+ Genie hyper-carry upgrade: boosts vortex burst DPS")

            # Harlequin copy Summoner
            is_hq_action = (s_u == "harlequin") or (merge_kind == "harlequin_copy")
            if is_hq_action and t_u == "summoner":
                f.ability_value += 6.0
                f.merge_value += 3.0
                why_points.append("+ Harlequin copy Summoner: free board spawn tempo")

            # Cultist cross center protection check
            if board and s_u == "cultist":
                for c in board.cells:
                    if not c.is_empty and merge_policy.norm_unit(c.unit_type) == "cultist":
                        r, col = c.row, c.column
                        top = board.get_cell(r - 1, col)
                        bot = board.get_cell(r + 1, col)
                        left = board.get_cell(r, col - 1)
                        right = board.get_cell(r, col + 1)
                        def _isc(_cell):
                            return bool(_cell and not _cell.is_empty and merge_policy.norm_unit(_cell.unit_type) == "cultist")
                        if _isc(top) and _isc(bot) and _isc(left) and _isc(right):
                            # Active cross center is c
                            if src_label == c.label:
                                f.bad_merge += 12.0
                                why_points.append("- breaks Cultist cross center")

            # Blade Dancer collision resolution
            if board and s_u == "bladedancer":
                # Check if src_label has orthogonal adjacent Blade Dancer
                if c_src:
                    r, col = c_src.row, c_src.column
                    adj_bds = [
                        _c for _c in (
                            board.get_cell(r - 1, col),
                            board.get_cell(r + 1, col),
                            board.get_cell(r, col - 1),
                            board.get_cell(r, col + 1),
                        )
                        if _c and not _c.is_empty and "dancer" in merge_policy.norm_unit(_c.unit_type)
                    ]
                    if adj_bds:
                        f.combat_gain += 5.0
                        f.merge_value += 2.0
                        why_points.append("+ resolves Blade Dancer collision: restores 100% damage multiplier")

            # Archetype evaluation
            override_arch = getattr(self.config, "deck_archetype", None) if self.config else None
            arch_eval = self.archetypes.evaluate_action_synergy(
                src_label=src_label,
                tgt_label=tgt_label,
                unit_type=unit,
                rank=rank,
                merge_kind=merge_kind,
                state=state,
                override_archetype=override_arch,
            )
            if arch_eval.synergy_score_delta < 0:
                f.bad_merge += abs(arch_eval.synergy_score_delta)
            elif arch_eval.synergy_score_delta > 0:
                f.merge_value += arch_eval.synergy_score_delta

            for w in arch_eval.why_reasons:
                if w not in why_points:
                    why_points.append(w)

            # Forward simulator integration
            if self.simulator:
                try:
                    sim_res = self.simulator.simulate_merge(candidate, state)
                    if sim_res and hasattr(sim_res, "expected_value"):
                        capped_gain = min(5.0, float(sim_res.expected_value))
                        f.combat_gain += capped_gain * dps_weight * (0.8 + 0.4)
                except Exception:
                    pass

            # Fast Expectimax future tree bonus from Rust rr_core
            if _HAVE_RR_CORE and hasattr(state, "board") and state.board:
                try:
                    best_moves = self.expectimax_tree_search(state, depth=2)
                    if best_moves:
                        top = best_moves[0]
                        if src_label == top.source and tgt_label == top.target:
                            f.future_merge_value += min(3.5, max(0.5, top.score * 0.05))
                            why_points.append(f"+ Expectimax optimal path (depth 2 EV: {top.score:.1f})")
                except Exception:
                    pass

        elif action_val == "WAIT":
            why_points.append("neutral wait: board stable")

        if self.boss_advisor:
            try:
                targeted = list((getattr(state, "targeted_cells", None) or {}).keys())
                advice = self.boss_advisor.advise_for_action(candidate, state, targeted_tiles=targeted)
                if advice:
                    mod = float(getattr(advice, "action_modifier", 0.0) or 0.0)
                    if mod > 0:
                        f.survival_value += mod
                    elif mod < 0:
                        f.bad_merge += abs(mod)
                    for w in getattr(advice, "why_points", None) or []:
                        if w not in why_points:
                            why_points.append(w)
            except Exception:
                pass

        if self.imitation_policy is not None:
            try:
                learned_bonus, learned_why = self.imitation_policy.score_candidate(candidate, state)
                if learned_why:
                    if learned_bonus >= 0:
                        f.ability_value += learned_bonus
                    else:
                        f.unnecessary_action += abs(learned_bonus)
                    why_points.append(f"{'+' if learned_bonus >= 0 else '-'} {learned_why}")
            except Exception:
                pass

        reason = why_points[0] if why_points else "Standard merge evaluation"
        return f.total_score, f, reason, why_points

    def expectimax_tree_search(
        self,
        state: GameState,
        deck: Optional[List[str]] = None,
        depth: int = 2,
    ) -> List[Any]:
        """Multi-step stochastic expectimax tree search via compiled Rust rr_core.

        Evaluates permutations of future board states with unit drop probabilities.
        """
        if not _HAVE_RR_CORE or not getattr(state, "board", None):
            return []
        board = state.board
        if not hasattr(board, "cells") or not board.cells:
            return []

        cells_data = []
        for c in board.cells:
            if c.occupied and not c.is_empty and c.rank > 0:
                cells_data.append((c.label, c.unit_type, int(c.rank)))

        if len(cells_data) < 2:
            return []

        active_deck = deck or []
        if not active_deck:
            active_deck = list({u for _, u, _ in cells_data if u})[:5]
        if not active_deck:
            active_deck = ["inquisitor", "knight_statue", "dryad", "harlequin", "scrapper"]

        danger = getattr(state, "danger_level", 0.0) or 0.0
        shares = dict(merge_policy.damage_view_from_state(state).shares) or None

        try:
            return rr_core.expectimax_tree_search(
                cells_data, active_deck, depth, danger, shares
            )
        except Exception as e:
            logger.debug("Rust expectimax_tree_search failed: %s", e)
            return []
