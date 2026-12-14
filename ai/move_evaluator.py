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


_CELL_LABELS = (
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5",
    "C1", "C2", "C3", "C4", "C5",
)
_CELL_INDEX_MAP = {lbl: idx for idx, lbl in enumerate(_CELL_LABELS)}


def _profile_float(profile: Dict[str, Any], key: str, default: float) -> float:
    try:
        v = profile.get(key, default)
        return float(default if v is None else v)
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
        self._ctx_cache_key: Optional[Any] = None
        self._ctx_cache_obj: Optional[Any] = None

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

    def _build_or_get_rust_ctx(
        self,
        state: GameState,
        profile: Dict[str, Any],
        dps_weight: float,
        space_weight: float,
        space_mgmt: float,
        merge_aggr: float,
        override_arch: Optional[str],
        eval_archetype: bool,
        run_expectimax: bool,
    ) -> Optional[Any]:
        if not _HAVE_RR_CORE or not hasattr(rr_core, "BoardEvalContext"):
            return None
        board = getattr(state, "board", None)
        cells = getattr(board, "cells", None) if board else None
        if cells is None or len(cells) != 15:
            return None

        # Fast mutation-safe board snapshot key (~1.5 us in CPython)
        board_units = tuple(
            (
                str(getattr(c, "unit_type", "") or "")
                if (not getattr(c, "is_empty", True) and getattr(c, "occupied", True) and (getattr(c, "rank", 0) or 0) > 0)
                else "",
                int(getattr(c, "rank", 0) or 0)
                if (not getattr(c, "is_empty", True) and getattr(c, "occupied", True) and (getattr(c, "rank", 0) or 0) > 0)
                else 0,
            )
            for c in cells
        )

        raw_dmg = getattr(state, "pawn_damage", None) or {}
        dmg_key = tuple(sorted(raw_dmg.items())) if raw_dmg else ()
        hand_u = tuple(str(u) for u in (getattr(state, "hand_units", None) or []) if u)
        deck_raw = getattr(state, "deck_units", None) or []
        if not deck_raw:
            deck_u = tuple(
                dict.fromkeys(u for u, r in board_units if u and r > 0)
            )[:5]
        else:
            deck_u = tuple(str(u) for u in deck_raw if u)

        mana = int(getattr(state, "mana", 0) or 0)
        summon_cost = int(getattr(state, "summon_cost", 100) or 100)
        danger = float(getattr(state, "danger_level", 0.0) or 0.0)
        occupancy_ratio = float(getattr(state, "board_occupancy_ratio", 0.5))

        cache_key = (
            board_units,
            dmg_key,
            hand_u,
            deck_u,
            mana,
            summon_cost,
            danger,
            occupancy_ratio,
            dps_weight,
            space_weight,
            space_mgmt,
            merge_aggr,
            override_arch,
            eval_archetype,
            run_expectimax,
        )
        if self._ctx_cache_key == cache_key and self._ctx_cache_obj is not None:
            return self._ctx_cache_obj

        shares_15 = [-1.0] * 15
        best_share = 0.0
        if raw_dmg:
            view = merge_policy.damage_view_from_state(state)
            if view.known and view.shares:
                best_share = max(view.shares.values(), default=0.0)
                for lbl, sh in view.shares.items():
                    idx = _CELL_INDEX_MAP.get(lbl)
                    if idx is not None:
                        shares_15[idx] = float(sh)

        ctx = rr_core.BoardEvalContext(
            list(board_units),
            shares_15,
            float(best_share),
            list(hand_u),
            list(deck_u),
            mana,
            summon_cost,
            danger,
            occupancy_ratio,
            float(dps_weight),
            float(space_weight),
            float(space_mgmt),
            float(merge_aggr),
            override_arch,
            bool(run_expectimax),
            2,
            bool(eval_archetype),
        )
        self._ctx_cache_key = cache_key
        self._ctx_cache_obj = ctx
        return ctx

    def _finish_post_eval(
        self,
        candidate: CandidateAction,
        state: GameState,
        f: EvaluationFactors,
        why_points: List[str],
        action_val: str,
        dps_weight: float,
        used_rust_arch: bool,
        used_rust_expectimax: bool,
        precomputed_imit: Optional[Tuple[float, str]] = None,
    ) -> Tuple[float, EvaluationFactors, str, List[str]]:
        if action_val == "MERGE":
            if not used_rust_arch:
                src_label = str(getattr(candidate, "source_cell", "") or "")
                tgt_label = str(getattr(candidate, "target_cell", "") or "")
                unit = merge_policy.norm_unit(getattr(candidate, "unit_type", ""))
                rank = getattr(candidate, "rank", 1) or 1
                merge_kind = getattr(candidate, "merge_kind", "standard") or "standard"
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

            if self.simulator:
                try:
                    sim_res = self.simulator.simulate_merge(candidate, state)
                    if sim_res and hasattr(sim_res, "expected_value"):
                        capped_gain = min(5.0, float(sim_res.expected_value))
                        f.combat_gain += capped_gain * dps_weight * (0.8 + 0.4)
                except Exception:
                    pass

            if not used_rust_expectimax and _HAVE_RR_CORE and hasattr(state, "board") and state.board:
                try:
                    best_moves = self.expectimax_tree_search(state, depth=2)
                    if best_moves:
                        top = best_moves[0]
                        src_label = str(getattr(candidate, "source_cell", "") or "")
                        tgt_label = str(getattr(candidate, "target_cell", "") or "")
                        if src_label == top.source and tgt_label == top.target:
                            f.future_merge_value += min(3.5, max(0.5, top.score * 0.05))
                            why_points.append(f"+ Expectimax optimal path (depth 2 EV: {top.score:.1f})")
                except Exception:
                    pass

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
                if precomputed_imit is not None:
                    learned_bonus, learned_why = precomputed_imit
                else:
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

    def evaluate_batch(
        self,
        candidates: List[CandidateAction],
        state: GameState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[float, EvaluationFactors, str, List[str]]]:
        """Evaluates all candidates for one state in a single batched Rust integer-ID call."""
        if not candidates:
            return []
        profile = player_profile or {}
        dps_weight = self.weights.get("dps_priority", 1.2)
        space_weight = self.weights.get("space_priority", 1.5)
        space_mgmt = _profile_float(profile, "space_management", 0.82)
        merge_aggr = _profile_float(profile, "merge_aggressiveness", 0.5)
        override_arch = getattr(self.config, "deck_archetype", None) if self.config else None
        use_rust_arch = type(self.archetypes) is ArchetypeEngine
        use_rust_expectimax = type(self).expectimax_tree_search is MoveEvaluator.expectimax_tree_search

        ctx = self._build_or_get_rust_ctx(
            state=state,
            profile=profile,
            dps_weight=dps_weight,
            space_weight=space_weight,
            space_mgmt=space_mgmt,
            merge_aggr=merge_aggr,
            override_arch=override_arch,
            eval_archetype=use_rust_arch,
            run_expectimax=use_rust_expectimax,
        )
        if ctx is None:
            return [self.evaluate(c, state, player_profile=profile) for c in candidates]

        raw_cands = []
        action_vals = []
        for cand in candidates:
            action_type = getattr(cand, "action_type", PlayerActionType.MERGE)
            action_val = getattr(action_type, "value", str(action_type))
            action_vals.append(action_val)
            raw_cands.append((
                action_val,
                str(getattr(cand, "source_cell", "") or ""),
                str(getattr(cand, "target_cell", "") or ""),
                str(getattr(cand, "unit_type", "") or ""),
                int(getattr(cand, "rank", 1) or 1),
                str(getattr(cand, "merge_kind", "standard") or "standard"),
            ))

        rust_results = ctx.eval_batch(raw_cands)
        imit_batch: Optional[List[Tuple[float, str]]] = None
        if self.imitation_policy is not None and hasattr(self.imitation_policy, "score_candidates_batch"):
            try:
                imit_batch = self.imitation_policy.score_candidates_batch(candidates, state)
            except Exception:
                imit_batch = None

        out: List[Tuple[float, EvaluationFactors, str, List[str]]] = []
        for idx, (cand, action_val, (fac, why_pts)) in enumerate(zip(candidates, action_vals, rust_results)):
            f = EvaluationFactors(
                combat_gain=fac[0],
                board_space_gain=fac[1],
                merge_value=fac[2],
                survival_value=fac[3],
                future_merge_value=fac[4],
                ability_value=fac[5],
                bad_merge=fac[6],
                wasted_mana=fac[7],
                lost_unit_value=fac[8],
                unnecessary_action=fac[9],
            )
            out.append(
                self._finish_post_eval(
                    cand,
                    state,
                    f,
                    list(why_pts),
                    action_val,
                    dps_weight,
                    used_rust_arch=use_rust_arch,
                    used_rust_expectimax=use_rust_expectimax,
                    precomputed_imit=imit_batch[idx] if imit_batch is not None else None,
                )
            )
        return out

    def evaluate(
        self,
        candidate: CandidateAction,
        state: GameState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, EvaluationFactors, str, List[str]]:
        profile = player_profile or {}
        dps_weight = self.weights.get("dps_priority", 1.2)
        space_weight = self.weights.get("space_priority", 1.5)
        space_mgmt = _profile_float(profile, "space_management", 0.82)
        merge_aggr = _profile_float(profile, "merge_aggressiveness", 0.5)
        override_arch = getattr(self.config, "deck_archetype", None) if self.config else None
        use_rust_arch = type(self.archetypes) is ArchetypeEngine
        use_rust_expectimax = type(self).expectimax_tree_search is MoveEvaluator.expectimax_tree_search

        action_type = getattr(candidate, "action_type", PlayerActionType.MERGE)
        action_val = getattr(action_type, "value", str(action_type))

        ctx = self._build_or_get_rust_ctx(
            state=state,
            profile=profile,
            dps_weight=dps_weight,
            space_weight=space_weight,
            space_mgmt=space_mgmt,
            merge_aggr=merge_aggr,
            override_arch=override_arch,
            eval_archetype=use_rust_arch,
            run_expectimax=use_rust_expectimax,
        )
        if ctx is not None and action_val in ("MERGE", "WAIT"):
            fac, why_pts = ctx.eval_candidate(
                action_val,
                str(getattr(candidate, "source_cell", "") or ""),
                str(getattr(candidate, "target_cell", "") or ""),
                str(getattr(candidate, "unit_type", "") or ""),
                int(getattr(candidate, "rank", 1) or 1),
                str(getattr(candidate, "merge_kind", "standard") or "standard"),
            )
            f = EvaluationFactors(
                combat_gain=fac[0],
                board_space_gain=fac[1],
                merge_value=fac[2],
                survival_value=fac[3],
                future_merge_value=fac[4],
                ability_value=fac[5],
                bad_merge=fac[6],
                wasted_mana=fac[7],
                lost_unit_value=fac[8],
                unnecessary_action=fac[9],
            )
            return self._finish_post_eval(
                candidate,
                state,
                f,
                list(why_pts),
                action_val,
                dps_weight,
                used_rust_arch=use_rust_arch,
                used_rust_expectimax=use_rust_expectimax,
            )

        # Safe fallback path for custom/non-15-cell boards or non-MERGE/WAIT actions
        f = EvaluationFactors()
        why_points: List[str] = []

        occupancy_ratio = getattr(state, "board_occupancy_ratio", 0.5)
        danger = getattr(state, "danger_level", 0.0) or 0.0

        unit = merge_policy.norm_unit(getattr(candidate, "unit_type", ""))

        if action_val == "MERGE":
            f.board_space_gain = (
                3.5
                * (occupancy_ratio ** 1.5)
                * (space_weight / 1.5)
                * (0.7 + space_mgmt * 0.5)
            )
            if f.board_space_gain > 1.5:
                why_points.append("+ board space")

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

            if s_u == "shaman" and t_u == "shaman":
                f.ability_value += 4.0
                f.merge_value += 2.0
                why_points.append("+ Shaman boost")
                if rank <= 2:
                    f.ability_value += 2.0
                    f.merge_value += 1.0

            if s_u == "witch" and t_u == "witch":
                f.ability_value += 3.0
                if rank <= 2:
                    why_points.append("+ Witch curse/buff tempo")
                else:
                    why_points.append("+ opponent pressure")

            if s_u == "coldmage" and t_u == "coldmage" and board:
                same_rank_cc = sum(1 for _c in board.cells if not _c.is_empty and merge_policy.norm_unit(_c.unit_type) == "coldmage" and _c.rank == rank)
                if same_rank_cc >= 4:
                    f.merge_value += 2.0
                    why_points.append("+ reduce redundant CC")
                else:
                    why_points.append("+ keep crowd control")

            if danger >= 0.7 and board:
                occupied_count = sum(1 for _c in board.cells if not _c.is_empty)
                if occupied_count <= 2:
                    f.bad_merge += 1.5
                    why_points.append("- caution: reduces unit count")
                else:
                    f.survival_value += 3.0
                    why_points.append("+ survival value")

            if s_u == "clock" and t_u == "clock":
                if rank >= 3:
                    f.bad_merge += 2.0
                    why_points.append("- preserve Clock passive buff")
                else:
                    f.merge_value += 1.5
                    why_points.append("+ upgrade Clock rank")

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

            is_hq_action = (s_u == "harlequin") or (merge_kind == "harlequin_copy")
            if is_hq_action and t_u == "summoner":
                f.ability_value += 6.0
                f.merge_value += 3.0
                why_points.append("+ Harlequin copy Summoner: free board spawn tempo")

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
                            if src_label == c.label:
                                f.bad_merge += 12.0
                                why_points.append("- breaks Cultist cross center")

            if board and s_u == "bladedancer" and c_src:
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

            return self._finish_post_eval(
                candidate,
                state,
                f,
                why_points,
                action_val,
                dps_weight,
                used_rust_arch=False,
                used_rust_expectimax=False,
            )

        elif action_val == "WAIT":
            why_points.append("neutral wait: board stable")

        return self._finish_post_eval(
            candidate,
            state,
            f,
            why_points,
            action_val,
            dps_weight,
            used_rust_arch=True,
            used_rust_expectimax=True,
        )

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
