"""
Imitation & Policy Learner from Full Match Trajectories.

Learns a player's macro + micro decision policy (when to WAIT/hold mana,
SUMMON, UPGRADE, cast HERO/SPELL, MERGE, SWAP, or CONSUME) per deck
archetype from JSONL trajectories recorded in `data/training_logs/`.
"""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ai import merge_policy
from game.board import Board
from game.game_state import GameState

try:
    import torch
    import torch.nn as nn
    _HAVE_TORCH = True
except ImportError:
    _HAVE_TORCH = False

logger = logging.getLogger("ImitationLearner")

FEATURE_DIM = 33
_KEYSTONE_SLUGS = frozenset(
    ("cultist", "inquisitor", "monk", "bladedancer", "demonhunter", "genie", "tesla", "bruiser", "boreas", "ridinghood")
)
_SUPPORT_SLUGS = frozenset(
    ("dryad", "harlequin", "scrapper", "mime", "knightstatue", "sword", "summoner", "priestess", "witch", "clock", "shaman", "trapper", "chemist")
)


def deck_signature(units: Optional[List[str]]) -> str:
    """Produces a canonical sorted deck key from unit names."""
    if not units:
        return "global"
    cleaned = sorted({merge_policy.norm_unit(u) for u in units if u and str(u).upper() not in ("UNKNOWN", "EMPTY", "?")})
    if len(cleaned) < 2:
        return "global"
    return "_".join(cleaned[:5])


def infer_deck_from_state(state: Any) -> str:
    """Derives deck key from state.deck_units or occupied cells on board."""
    deck_units = list(getattr(state, "deck_units", None) or [])
    if len(deck_units) >= 2:
        return deck_signature(deck_units)
    board = getattr(state, "board", None)
    if board is not None:
        found = []
        for c in getattr(board, "cells", []) or []:
            if not getattr(c, "is_empty", True):
                u = merge_policy.norm_unit(getattr(c, "unit_type", ""))
                if u and u not in ("unknown", "empty"):
                    found.append(u)
        return deck_signature(found)
    return "global"


@dataclass
class CandidateOption:
    action_type: str
    source_cell: str = ""
    target_cell: str = ""
    unit_type: str = ""
    rank: int = 1
    merge_kind: str = ""
    slot_index: Optional[int] = None

    def key(self) -> Tuple[str, str, str, str]:
        act = self.action_type.upper()
        mkind = self.merge_kind.lower()
        if act in ("SUMMON", "UPGRADE"):
            return (act, "", "", "")
        if act == "HERO_ABILITY":
            return (act, "", "", "hero_ability")
        if act == "ABILITY":
            return (act, "", "", "battle_spell")
        if act == "WAIT":
            return (act, "", "", "wait_hold")
        src = self.source_cell.upper()
        tgt = self.target_cell.upper()
        if act == "CONSUME" or mkind in ("scrapper_consume", "dragon_consume"):
            return ("CONSUME", src, tgt, "scrapper_consume")
        if mkind in ("", "standard", "mime_merge"):
            norm_mk = "mime_merge" if mkind == "mime_merge" else "standard"
            s1, s2 = (src, tgt) if src <= tgt else (tgt, src)
            return ("MERGE", s1, s2, norm_mk)
        return (act, src, tgt, mkind)


def _has_cultist_cross(board: Board) -> float:
    for c in getattr(board, "cells", []) or []:
        if c.is_empty or merge_policy.norm_unit(c.unit_type) != "cultist":
            continue
        r, col = c.row, c.column
        neighbors = (
            board.get_cell(r - 1, col),
            board.get_cell(r + 1, col),
            board.get_cell(r, col - 1),
            board.get_cell(r, col + 1),
        )
        if all(n and not n.is_empty and merge_policy.norm_unit(n.unit_type) == "cultist" for n in neighbors):
            return 1.0
    return 0.0


def _is_inquisitor_active_count(board: Board) -> float:
    cnt = sum(
        1 for c in getattr(board, "cells", []) or []
        if not c.is_empty and merge_policy.norm_unit(c.unit_type) == "inquisitor"
    )
    return 1.0 if cnt in (1, 4, 7, 10) else 0.0


def _has_bd_collision(board: Board) -> float:
    for c in getattr(board, "cells", []) or []:
        if c.is_empty or "dancer" not in merge_policy.norm_unit(c.unit_type):
            continue
        r, col = c.row, c.column
        for n in (
            board.get_cell(r - 1, col),
            board.get_cell(r + 1, col),
            board.get_cell(r, col - 1),
            board.get_cell(r, col + 1),
        ):
            if n and not n.is_empty and "dancer" in merge_policy.norm_unit(n.unit_type):
                return 1.0
    return 0.0


def _cell_pos_frac(board: Optional[Board], label: str) -> float:
    if not board or not label:
        return 0.0
    c = board.get_cell_by_label(label)
    if c is None:
        return 0.0
    total = max(1, board.rows * board.cols)
    return float(c.row * board.cols + c.column + 1) / float(total)


def _extract_state_prefix(state: GameState, match_elapsed_sec: float = 0.0) -> np.ndarray:
    """Computes the 22 state-level features once per GameState."""
    board = getattr(state, "board", None)
    cells = list(getattr(board, "cells", []) or []) if board else []
    total_cells = max(1, len(cells) or 15)
    occupied = [c for c in cells if not getattr(c, "is_empty", True)]
    occ_count = len(occupied)
    occ_ratio = occ_count / float(total_cells)
    free_norm = max(0, total_cells - occ_count) / float(total_cells)

    mana = float(getattr(state, "mana", 0) or 0.0)
    cost = float(getattr(state, "summon_cost", 100) or 100.0)
    wave_raw = getattr(state, "wave", 1)
    try:
        wave_val = float(int(wave_raw))
    except (TypeError, ValueError):
        wave_val = 1.0
    boss_timer = float(getattr(state, "boss_timer_sec", 30.0) or 30.0)
    danger = float(getattr(state, "danger_level", 0.0) or 0.0)
    dps = float(getattr(state, "damage_rate", 0.0) or 0.0)
    hero_ready = 1.0 if (getattr(state, "hero_ability_ready", None) is True or getattr(state, "hero_ability", "") == "READY") else 0.0
    spell_ready = 1.0 if getattr(state, "battle_spell_ready", None) is True else 0.0

    ranks = [int(getattr(c, "rank", 1) or 1) for c in occupied]
    max_rank = max(ranks, default=0) / 7.0
    avg_rank = (sum(ranks) / len(ranks) / 7.0) if ranks else 0.0
    norm_units = [merge_policy.norm_unit(c.unit_type) for c in occupied]
    n_dps = sum(1 for u in norm_units if u in _KEYSTONE_SLUGS)
    n_sup = sum(1 for u in norm_units if u in _SUPPORT_SLUGS)
    scrappers = [c for c, u in zip(occupied, norm_units) if u == "scrapper"]
    stacks_map = getattr(state, "pawn_stacks", None) or {}
    max_scrap_st = max((int(getattr(c, "stacks", 0) or stacks_map.get(c.label, 0) or 0) % 4 for c in scrappers), default=0)

    avail_merges = len(board.find_available_merges()) if board else 0

    return np.array([
        min(3.0, max(0.0, float(match_elapsed_sec) / 600.0)),
        occ_ratio,
        free_norm,
        min(2.0, mana / 1000.0),
        min(1.0, (mana / max(10.0, cost)) / 5.0),
        1.0 if (mana >= cost and occ_count < total_cells) else 0.0,
        min(2.0, wave_val / 15.0),
        min(1.0, max(0.0, boss_timer) / 60.0),
        min(1.0, max(0.0, danger)),
        min(1.0, math.log1p(max(0.0, dps)) / 15.0),
        hero_ready,
        spell_ready,
        max_rank,
        avg_rank,
        n_dps / float(total_cells),
        n_sup / float(total_cells),
        min(1.0, len(scrappers) / 5.0),
        max_scrap_st / 3.0,
        _has_cultist_cross(board) if board else 0.0,
        _is_inquisitor_active_count(board) if board else 0.0,
        _has_bd_collision(board) if board else 0.0,
        min(1.0, avail_merges / 10.0),
    ], dtype=np.float32)


def _extract_option_suffix(board: Optional[Board], option: Any) -> np.ndarray:
    """Computes the 11 action-specific features for one candidate."""
    act_raw = getattr(option, "action_type", getattr(option, "action", "MERGE"))
    act_str = str(getattr(act_raw, "value", act_raw) or "MERGE").upper()
    mkind = str(getattr(option, "merge_kind", "") or "").lower()
    src_lbl = str(getattr(option, "source_cell", "") or "")
    tgt_lbl = str(getattr(option, "target_cell", "") or "")
    rank_val = float(getattr(option, "rank", getattr(option, "rank_before", 1)) or 1)

    is_merge_std = 1.0 if act_str == "MERGE" and mkind in ("", "standard", "mime_merge") else 0.0
    is_dryad = 1.0 if act_str == "MERGE" and mkind == "dryad_upgrade" else 0.0
    is_hq = 1.0 if act_str == "MERGE" and mkind == "harlequin_copy" else 0.0
    is_consume = 1.0 if (act_str == "CONSUME" or mkind in ("scrapper_consume", "dragon_consume")) else 0.0
    is_swap = 1.0 if act_str == "SWAP" else 0.0
    is_summon = 1.0 if act_str == "SUMMON" else 0.0
    is_upgrade = 1.0 if act_str == "UPGRADE" else 0.0
    is_ability = 1.0 if act_str in ("HERO_ABILITY", "ABILITY") else 0.0
    is_wait = 1.0 if act_str == "WAIT" else 0.0

    src_cell = board.get_cell_by_label(src_lbl) if (board and src_lbl) else None
    tgt_cell = board.get_cell_by_label(tgt_lbl) if (board and tgt_lbl) else None
    src_u = merge_policy.norm_unit(getattr(src_cell, "unit_type", "")) if src_cell else ""
    tgt_u = merge_policy.norm_unit(getattr(tgt_cell, "unit_type", "")) if tgt_cell else ""
    src_keystone = 1.0 if (src_u in _KEYSTONE_SLUGS and int(getattr(src_cell, "rank", 0) or 0) >= 3) else 0.0
    tgt_keystone = 0.25 if (tgt_u in _KEYSTONE_SLUGS and int(getattr(tgt_cell, "rank", 0) or 0) >= 2) else 0.0
    pos_sig = 0.05 * _cell_pos_frac(board, src_lbl) + 0.02 * _cell_pos_frac(board, tgt_lbl)

    return np.array([
        is_merge_std,
        is_dryad,
        is_hq,
        is_consume,
        is_swap,
        is_summon,
        is_upgrade,
        is_ability,
        is_wait,
        min(1.0, rank_val / 7.0),
        src_keystone + tgt_keystone + pos_sig,
    ], dtype=np.float32)


def extract_decision_features(
    state: GameState,
    option: Any,
    match_elapsed_sec: float = 0.0,
) -> np.ndarray:
    """Extracts a 33-dim float32 feature vector for a (GameState, CandidateAction) pair."""
    prefix = _extract_state_prefix(state, match_elapsed_sec)
    suffix = _extract_option_suffix(getattr(state, "board", None), option)
    return np.concatenate((prefix, suffix), axis=0)


def extract_group_features(
    state: GameState,
    options: List[Any],
    match_elapsed_sec: float = 0.0,
) -> np.ndarray:
    """Computes (K, 33) feature matrix reusing state prefix across all K options."""
    if not options:
        return np.zeros((0, FEATURE_DIM), dtype=np.float32)
    prefix = _extract_state_prefix(state, match_elapsed_sec)
    board = getattr(state, "board", None)
    rows = np.empty((len(options), FEATURE_DIM), dtype=np.float32)
    rows[:, :22] = prefix
    for idx, opt in enumerate(options):
        rows[idx, 22:] = _extract_option_suffix(board, opt)
    return rows


def generate_candidate_options(state: GameState) -> List[CandidateOption]:
    """Enumerates all legal competing actions (MERGE, CONSUME, SUMMON, UPGRADE, HERO, ABILITY, WAIT)."""
    options: List[CandidateOption] = []
    seen = set()
    board = getattr(state, "board", None)
    if board is not None:
        for c1, c2 in board.find_available_merges():
            u1 = merge_policy.norm_unit(c1.unit_type)
            u2 = merge_policy.norm_unit(c2.unit_type)
            r1 = int(c1.rank or 1)
            r2 = int(c2.rank or 1)

            if (u1 == "dryad") != (u2 == "dryad"):
                if r1 != r2:
                    continue
                src_c, tgt_c = (c1, c2) if u1 == "dryad" else (c2, c1)
                opt = CandidateOption("MERGE", src_c.label, tgt_c.label, src_c.unit_type, int(src_c.rank or 1), "dryad_upgrade")
            elif (u1 == "harlequin") != (u2 == "harlequin"):
                if r1 != r2:
                    continue
                src_c, tgt_c = (c1, c2) if u1 == "harlequin" else (c2, c1)
                opt = CandidateOption("MERGE", src_c.label, tgt_c.label, src_c.unit_type, int(src_c.rank or 1), "harlequin_copy")
            elif u1 == "scrapper" or u2 == "scrapper":
                if u1 == "scrapper" and u2 == "scrapper":
                    if r1 == r2:
                        continue
                    food_c, scr_c = (c2, c1) if r1 > r2 else (c1, c2)
                elif u1 == "scrapper":
                    if r2 > r1:
                        continue
                    food_c, scr_c = c2, c1
                else:
                    if r1 > r2:
                        continue
                    food_c, scr_c = c1, c2
                if merge_policy.norm_unit(food_c.unit_type) in ("dryad", "harlequin"):
                    continue
                opt = CandidateOption("CONSUME", food_c.label, scr_c.label, food_c.unit_type, int(food_c.rank or 1), "scrapper_consume")
            elif u1 == "mime" or u2 == "mime":
                if r1 != r2:
                    continue
                opt = CandidateOption("MERGE", c1.label, c2.label, c1.unit_type, r1, "mime_merge")
            elif u1 == u2 and r1 == r2:
                opt = CandidateOption("MERGE", c1.label, c2.label, c1.unit_type, r1, "standard")
            else:
                continue

            k = opt.key()
            if k not in seen:
                seen.add(k)
                options.append(opt)

    mana = getattr(state, "mana", None)
    cost = getattr(state, "summon_cost", None) or 100
    if mana is not None and mana >= cost and getattr(state, "free_cells_count", 0) > 0:
        options.append(CandidateOption(action_type="SUMMON"))
    if mana is not None and mana >= 100:
        upg_slot = None
        upg_unit = ""
        try:
            from game.combat_helpers import choose_deck_upgrade_slot

            pick = choose_deck_upgrade_slot(state, priority="dps_only")
            if pick is not None:
                upg_slot = int(pick[0])
                upg_unit = str(pick[1] or "")
        except Exception:
            pass
        options.append(CandidateOption(action_type="UPGRADE", unit_type=upg_unit, slot_index=upg_slot))
    if getattr(state, "hero_ability_ready", None) is True or getattr(state, "hero_ability", "") == "READY":
        options.append(CandidateOption(action_type="HERO_ABILITY", merge_kind="hero_ability"))
    if getattr(state, "battle_spell_ready", None) is True:
        options.append(CandidateOption(action_type="ABILITY", merge_kind="battle_spell"))
    options.append(CandidateOption(action_type="WAIT", merge_kind="wait_hold"))
    return options


def _reconstruct_state(record: Dict[str, Any]) -> GameState:
    raw_cells = record.get("board") or []
    board_total = int(record.get("board_total", 15) or 15)
    max_row = max(3, board_total // 5)
    max_col = 5
    for cell_d in raw_cells:
        lbl = str(cell_d.get("label", "") or "").strip().upper()
        if len(lbl) >= 2 and lbl[0].isalpha() and lbl[1:].isdigit():
            max_row = max(max_row, ord(lbl[0]) - ord("A") + 1)
            max_col = max(max_col, int(lbl[1:]))
    board = Board(rows=min(5, max_row), cols=min(9, max_col))
    stacks: Dict[str, int] = {}
    damage: Dict[str, float] = {}
    for cell_d in raw_cells:
        lbl = cell_d.get("label", "")
        c = board.get_cell_by_label(lbl)
        if c is not None:
            c.occupied = bool(cell_d.get("occupied", False))
            c.unit_type = str(cell_d.get("unit", "EMPTY") or "EMPTY")
            c.rank = int(cell_d.get("rank", 0) or 0)
            c.upgrade_level = int(cell_d.get("upgrade_level", 1) or 1)
            c.stacks = int(cell_d.get("stacks", 0) or 0)
            if c.stacks:
                stacks[lbl] = c.stacks
            dmg = float(cell_d.get("damage", 0.0) or 0.0)
            if dmg > 0:
                damage[lbl] = dmg
    return GameState(
        timestamp=float(record.get("timestamp", 0.0) or 0.0),
        board=board,
        mana=record.get("mana"),
        wave=record.get("wave", 1),
        summon_cost=record.get("summon_cost"),
        deck_units=list(record.get("deck_units") or []),
        danger_level=float(record.get("danger_level", 0.0) or 0.0),
        upcoming_boss=str(record.get("upcoming_boss", "UNKNOWN") or "UNKNOWN"),
        boss_timer_sec=float(record.get("boss_timer_sec", 30.0) or 30.0),
        hero=str(record.get("hero", "UNKNOWN") or "UNKNOWN"),
        hero_ability=str(record.get("hero_ability", "UNKNOWN") or "UNKNOWN"),
        hero_ability_ready=record.get("hero_ability_ready"),
        battle_spell_ready=record.get("battle_spell_ready"),
        upgrade_levels=dict(record.get("upgrade_levels") or {}),
        pawn_stacks=stacks,
        pawn_damage=damage,
        damage_rate=record.get("damage_rate"),
        enemy_hp_total=record.get("enemy_hp_total"),
    )


def _record_to_chosen_option(record: Dict[str, Any], state: Optional[GameState] = None) -> CandidateOption:
    act = str(record.get("action_type", "WAIT") or "WAIT").upper()
    mkind = str(record.get("merge_kind", "") or "").lower()
    src = str(record.get("source_cell", "") or "").upper()
    tgt = str(record.get("target_cell", "") or "").upper()

    if act in ("SUMMON", "UPGRADE"):
        return CandidateOption(action_type=act, rank=1)
    if act == "HERO_ABILITY":
        return CandidateOption(action_type=act, merge_kind="hero_ability", rank=1)
    if act == "ABILITY":
        return CandidateOption(action_type=act, merge_kind="battle_spell", rank=1)
    if act == "WAIT":
        return CandidateOption(action_type="WAIT", merge_kind="wait_hold", rank=1)

    if act == "CONSUME" or mkind in ("scrapper_consume", "dragon_consume"):
        act = "CONSUME"
        mkind = "scrapper_consume"
        board = getattr(state, "board", None) if state is not None else None
        if board and src and tgt:
            cs = board.get_cell_by_label(src)
            ct = board.get_cell_by_label(tgt)
            us = merge_policy.norm_unit(getattr(cs, "unit_type", "")) if cs else ""
            ut = merge_policy.norm_unit(getattr(ct, "unit_type", "")) if ct else ""
            if us == "scrapper" and ut != "scrapper":
                src, tgt = tgt, src
            elif us == "scrapper" and ut == "scrapper" and cs and ct and int(cs.rank or 0) > int(ct.rank or 0):
                src, tgt = tgt, src

    return CandidateOption(
        action_type=act,
        source_cell=src,
        target_cell=tgt,
        unit_type=str(record.get("unit_type", "") or ""),
        rank=max(1, int(record.get("rank_before", 1) or 1)),
        merge_kind=mkind,
    )


def _sample_weight(record: Dict[str, Any]) -> float:
    w = 1.0
    result = str(record.get("match_result", "UNKNOWN") or "UNKNOWN").upper()
    if "WIN" in result or "VICTORY" in result:
        w += 0.75
    elif "LOSS" in result or "DEFEAT" in result:
        w -= 0.25
    final_wave = record.get("final_wave") or 0
    if isinstance(final_wave, (int, float)) and final_wave >= 5:
        w += min(0.8, float(final_wave) / 20.0)
    dps_delta = record.get("dps_delta_15s")
    if isinstance(dps_delta, (int, float)):
        if dps_delta > 0:
            w += 0.35
        elif dps_delta < -500:
            w -= 0.15
    return max(0.25, w)


class LinearOrMLPPolicy:
    """Portable inference wrapper backed by saved NumPy weights (MLP or linear)."""

    def __init__(self, weights: Dict[str, np.ndarray], meta: Dict[str, Any]):
        self.weights = weights
        self.meta = meta
        self.mean = weights["feat_mean"]
        self.std = np.where(weights["feat_std"] < 1e-5, 1.0, weights["feat_std"])

    def score_batch(self, x: np.ndarray) -> np.ndarray:
        xn = (x - self.mean) / self.std
        if "w1" in self.weights and "w2" in self.weights and "w3" in self.weights:
            h1 = np.maximum(0.0, xn @ self.weights["w1"].T + self.weights["b1"])
            h2 = np.maximum(0.0, h1 @ self.weights["w2"].T + self.weights["b2"])
            out = h2 @ self.weights["w3"].T + self.weights["b3"]
            return out.reshape(-1)
        return (xn @ self.weights["w_lin"].reshape(-1) + self.weights["b_lin"]).reshape(-1)


def _train_group_weights(
    groups: List[Tuple[np.ndarray, int, float]],
    epochs: int = 80,
    lr: float = 0.02,
) -> Tuple[Dict[str, np.ndarray], float, float]:
    """Trains a listwise preference scorer over (state, chosen_idx, weight) decision groups."""
    all_feats = np.concatenate([g[0] for g in groups], axis=0)
    feat_mean = all_feats.mean(axis=0).astype(np.float32)
    feat_std = all_feats.std(axis=0).astype(np.float32)
    feat_std_safe = np.where(feat_std < 1e-5, 1.0, feat_std)

    if _HAVE_TORCH and len(groups) >= 8:
        torch.manual_seed(42)
        net = nn.Sequential(
            nn.Linear(FEATURE_DIM, 64),
            nn.ReLU(),
            nn.Linear(64, 32),
            nn.ReLU(),
            nn.Linear(32, 1),
        )
        opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-3)
        g_count = len(groups)
        max_k = max(g[0].shape[0] for g in groups)
        padded = np.zeros((g_count, max_k, FEATURE_DIM), dtype=np.float32)
        mask_np = np.zeros((g_count, max_k), dtype=bool)
        pos_np = np.zeros(g_count, dtype=np.int64)
        w_np = np.zeros(g_count, dtype=np.float32)
        for i, (g_x, pos_idx, w) in enumerate(groups):
            k = g_x.shape[0]
            padded[i, :k] = (g_x - feat_mean) / feat_std_safe
            mask_np[i, :k] = True
            pos_np[i] = int(pos_idx)
            w_np[i] = float(w)

        tx = torch.from_numpy(padded)
        tmask = torch.from_numpy(mask_np)
        tpos = torch.from_numpy(pos_np)
        tw = torch.from_numpy(w_np)
        row_idx = torch.arange(g_count)

        for _ in range(epochs):
            opt.zero_grad()
            logits = net(tx).squeeze(-1).masked_fill(~tmask, -1e9)
            log_probs = torch.log_softmax(logits, dim=1)
            loss = -(tw * log_probs[row_idx, tpos]).mean()
            loss.backward()
            opt.step()

        with torch.no_grad():
            scores_all = net(tx).squeeze(-1).masked_fill(~tmask, -1e9).numpy()
        order_all = np.argsort(-scores_all, axis=1)
        top1_ok = int(np.sum(order_all[:, 0] == pos_np))
        top3_ok = int(sum(1 for i in range(g_count) if pos_np[i] in order_all[i, : min(3, int(mask_np[i].sum()))]))
        layers = [m for m in net.modules() if isinstance(m, nn.Linear)]
        weights = {
            "feat_mean": feat_mean,
            "feat_std": feat_std,
            "w1": layers[0].weight.detach().numpy().astype(np.float32),
            "b1": layers[0].bias.detach().numpy().astype(np.float32),
            "w2": layers[1].weight.detach().numpy().astype(np.float32),
            "b2": layers[1].bias.detach().numpy().astype(np.float32),
            "w3": layers[2].weight.detach().numpy().astype(np.float32),
            "b3": layers[2].bias.detach().numpy().astype(np.float32),
        }
        return weights, top1_ok / g_count, top3_ok / g_count

    # Pure NumPy listwise softmax logistic regression fallback
    w_lin = np.zeros(FEATURE_DIM, dtype=np.float32)
    b_lin = np.float32(0.0)
    norm_groups_np = [((g_x - feat_mean) / feat_std_safe, int(pos_idx), float(w)) for g_x, pos_idx, w in groups]
    for _ in range(epochs):
        grad_w = np.zeros_like(w_lin)
        for gx, pos_idx, gw in norm_groups_np:
            logits = gx @ w_lin
            logits = logits - np.max(logits)
            exp_l = np.exp(logits)
            probs = exp_l / np.sum(exp_l)
            probs[pos_idx] -= 1.0
            grad_w += gw * (probs @ gx)
        w_lin -= lr * (grad_w / max(1, len(norm_groups_np)))

    top1_ok = 0
    top3_ok = 0
    for gx, pos_idx, _ in norm_groups_np:
        order = np.argsort(-(gx @ w_lin))
        if order[0] == pos_idx:
            top1_ok += 1
        if pos_idx in order[:3]:
            top3_ok += 1
    weights = {"feat_mean": feat_mean, "feat_std": feat_std, "w_lin": w_lin, "b_lin": np.array([b_lin], dtype=np.float32)}
    return weights, top1_ok / len(norm_groups_np), top3_ok / len(norm_groups_np)


def train_from_logs(data_dir: Path, min_samples: int = 5) -> Dict[str, Any]:
    """Reads all JSONL match trajectories and trains per-deck + global imitation policies."""
    logs_dir = Path(data_dir) / "training_logs"
    models_dir = Path(data_dir) / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    if not logs_dir.exists():
        return {"ok": False, "reason": "No training_logs directory found", "models_trained": 0, "total_samples": 0}

    files = sorted(logs_dir.glob("*.jsonl"))
    if not files:
        return {"ok": False, "reason": "No recorded match JSONL files yet", "models_trained": 0, "total_samples": 0}

    by_deck: Dict[str, List[Tuple[np.ndarray, int, float]]] = {"global": []}
    match_ids_by_deck: Dict[str, set] = {"global": set()}
    total_records = 0

    for fp in files:
        try:
            file_records: List[Dict[str, Any]] = []
            match_units_seen: List[str] = []
            with fp.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        logger.warning("Skipping malformed JSON line in %s", fp.name)
                        continue
                    if not isinstance(rec, dict) or not rec.get("board"):
                        continue
                    file_records.append(rec)
                    for du in rec.get("deck_units") or []:
                        if du:
                            match_units_seen.append(str(du))
                    for cell_d in rec.get("board") or []:
                        u_val = cell_d.get("unit")
                        if u_val:
                            match_units_seen.append(str(u_val))

            file_deck_key = deck_signature(match_units_seen)
            for rec in file_records:
                state = _reconstruct_state(rec)
                chosen = _record_to_chosen_option(rec, state=state)
                cands = generate_candidate_options(state)
                chosen_idx = None
                chosen_key = chosen.key()
                for idx, c in enumerate(cands):
                    if c.key() == chosen_key:
                        chosen_idx = idx
                        break

                elapsed = float(rec.get("match_elapsed_sec", 0.0) or 0.0)
                if chosen_idx is None:
                    # Avoid appending a duplicate if another candidate produces identical features
                    cand_mat = extract_group_features(state, cands, elapsed)
                    chosen_vec = extract_decision_features(state, chosen, elapsed)
                    dup_indices = np.where(np.all(np.isclose(cand_mat, chosen_vec, atol=1e-6), axis=1))[0]
                    if len(dup_indices) > 0:
                        chosen_idx = int(dup_indices[0])
                        feat_mat = cand_mat
                    else:
                        cands.append(chosen)
                        chosen_idx = len(cands) - 1
                        feat_mat = np.vstack([cand_mat, chosen_vec.reshape(1, -1)]) if len(cand_mat) else chosen_vec.reshape(1, -1)
                else:
                    feat_mat = extract_group_features(state, cands, elapsed)

                if len(cands) < 2:
                    continue

                weight = _sample_weight(rec)
                deck_key = deck_signature(rec.get("deck_units")) if rec.get("deck_units") else file_deck_key
                mid = str(rec.get("match_id") or fp.stem)

                by_deck["global"].append((feat_mat, chosen_idx, weight))
                match_ids_by_deck["global"].add(mid)
                if deck_key != "global":
                    by_deck.setdefault(deck_key, []).append((feat_mat, chosen_idx, weight))
                    match_ids_by_deck.setdefault(deck_key, set()).add(mid)
                total_records += 1
        except Exception as exc:
            logger.warning("Skipping unreadable training log %s: %s", fp.name, exc)

    trained_models: Dict[str, Any] = {}
    for deck_key, groups in by_deck.items():
        if len(groups) < min_samples:
            continue
        weights, top1, top3 = _train_group_weights(groups)
        meta = {
            "deck_key": deck_key,
            "matches_count": len(match_ids_by_deck.get(deck_key, set())),
            "samples_count": len(groups),
            "top1_acc": round(float(top1), 3),
            "top3_acc": round(float(top3), 3),
            "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "backend": "torch_mlp" if (_HAVE_TORCH and len(groups) >= 8) else "numpy_linear",
        }
        np.savez(models_dir / f"{deck_key}.npz", **weights)
        (models_dir / f"{deck_key}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        trained_models[deck_key] = meta

    return {
        "ok": bool(trained_models),
        "models_trained": len(trained_models),
        "total_samples": total_records,
        "total_matches": len(match_ids_by_deck.get("global", set())),
        "models": trained_models,
    }


class ImitationPolicyManager:
    """Loads per-deck learned policies and scores candidate actions for MoveEvaluator."""

    def __init__(self, data_dir: Optional[Path] = None):
        self.data_dir = Path(data_dir) if data_dir else Path("data")
        self.models_dir = self.data_dir / "models"
        self._cache: Dict[str, LinearOrMLPPolicy] = {}
        self._state_cache_key: Optional[Any] = None
        self._state_cache_val: Optional[Tuple[Optional[LinearOrMLPPolicy], np.ndarray]] = None
        self.reload()

    def reload(self) -> int:
        self._cache.clear()
        if not self.models_dir.exists():
            return 0
        for npz_path in self.models_dir.glob("*.npz"):
            deck_key = npz_path.stem
            meta_path = self.models_dir / f"{deck_key}.json"
            try:
                with np.load(npz_path) as data:
                    weights = {k: data[k] for k in data.files}
                meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"deck_key": deck_key}
                self._cache[deck_key] = LinearOrMLPPolicy(weights, meta)
            except Exception as exc:
                logger.warning("Could not load imitation model %s: %s", npz_path.name, exc)
        return len(self._cache)

    def get_policy(self, state: Any) -> Optional[LinearOrMLPPolicy]:
        if not self._cache:
            return None
        deck_key = infer_deck_from_state(state)
        return self._cache.get(deck_key) or self._cache.get("global")

    def summary(self) -> Dict[str, Any]:
        global_meta = self._cache.get("global").meta if "global" in self._cache else {}
        return {
            "models_loaded": len(self._cache),
            "decks": [k for k in self._cache.keys() if k != "global"],
            "global": global_meta,
        }

    def _cached_policy_and_prefix(
        self, state: GameState, match_elapsed_sec: float = 0.0
    ) -> Tuple[Optional[LinearOrMLPPolicy], Optional[np.ndarray]]:
        if not self._cache:
            return None, None
        board = getattr(state, "board", None)
        cells = getattr(board, "cells", None) if board is not None else None
        if cells is not None:
            board_sig = tuple(
                (
                    getattr(c, "unit_type", "") if not getattr(c, "is_empty", True) else "",
                    int(getattr(c, "rank", 0) or 0) if not getattr(c, "is_empty", True) else 0,
                    int(getattr(c, "stacks", 0) or 0) if not getattr(c, "is_empty", True) else 0,
                )
                for c in cells
            )
        else:
            board_sig = ()
        hand_u = tuple(getattr(state, "hand_units", None) or ())
        deck_u = tuple(getattr(state, "deck_units", None) or ())
        stacks_sig = tuple(sorted((getattr(state, "pawn_stacks", None) or {}).items()))
        key = (
            board_sig,
            hand_u,
            deck_u,
            stacks_sig,
            getattr(state, "mana", 0),
            getattr(state, "summon_cost", 100),
            getattr(state, "wave", 1),
            getattr(state, "boss_timer_sec", 30.0),
            getattr(state, "danger_level", 0.0),
            getattr(state, "damage_rate", 0.0),
            getattr(state, "hero_ability_ready", None),
            getattr(state, "hero_ability", ""),
            getattr(state, "battle_spell_ready", None),
            round(float(match_elapsed_sec), 2),
        )
        if self._state_cache_key == key and self._state_cache_val is not None:
            return self._state_cache_val
        policy = self.get_policy(state)
        if policy is None:
            self._state_cache_key = key
            self._state_cache_val = (None, None)
            return None, None
        prefix = _extract_state_prefix(state, match_elapsed_sec)
        self._state_cache_key = key
        self._state_cache_val = (policy, prefix)
        return policy, prefix

    def score_candidate(self, candidate: Any, state: GameState, match_elapsed_sec: float = 0.0) -> Tuple[float, str]:
        policy, prefix = self._cached_policy_and_prefix(state, match_elapsed_sec)
        if policy is None or prefix is None:
            return 0.0, ""
        board = getattr(state, "board", None)
        suffix = _extract_option_suffix(board, candidate)
        feat = np.concatenate((prefix, suffix), axis=0).reshape(1, -1)
        raw_logit = float(policy.score_batch(feat)[0])
        # Bounded preference adjustment in [-5.0, +5.0]
        bonus = round(5.0 * math.tanh(raw_logit / 2.5), 2)
        deck_lbl = policy.meta.get("deck_key", "learned")
        return bonus, f"learned policy ({deck_lbl}: {bonus:+.1f})"

    def score_candidates_batch(
        self, candidates: List[Any], state: GameState, match_elapsed_sec: float = 0.0
    ) -> List[Tuple[float, str]]:
        if not candidates:
            return []
        policy, prefix = self._cached_policy_and_prefix(state, match_elapsed_sec)
        if policy is None or prefix is None:
            return [(0.0, "") for _ in candidates]
        board = getattr(state, "board", None)
        mat = np.empty((len(candidates), FEATURE_DIM), dtype=np.float32)
        mat[:, :22] = prefix
        for idx, cand in enumerate(candidates):
            mat[idx, 22:] = _extract_option_suffix(board, cand)
        logits = policy.score_batch(mat)
        deck_lbl = policy.meta.get("deck_key", "learned")
        out: List[Tuple[float, str]] = []
        for raw_logit in logits:
            bonus = round(5.0 * math.tanh(float(raw_logit) / 2.5), 2)
            out.append((bonus, f"learned policy ({deck_lbl}: {bonus:+.1f})"))
        return out

    def rank_all_actions(self, state: GameState, match_elapsed_sec: float = 0.0) -> List[Tuple[CandidateOption, float]]:
        policy = self.get_policy(state)
        cands = generate_candidate_options(state)
        if not cands or policy is None:
            return []
        mat = extract_group_features(state, cands, match_elapsed_sec)
        scores = policy.score_batch(mat)
        paired = list(zip(cands, [float(s) for s in scores]))
        paired.sort(key=lambda x: x[1], reverse=True)
        return paired
