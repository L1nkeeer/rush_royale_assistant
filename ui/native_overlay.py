"""Qt-free proxy and scene serializer for the native Rust Win32/Direct2D ESP overlay."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from ai.archetypes import ArchetypeEngine

try:
    import rr_core as _rr_core

    _HAVE_NATIVE_OVERLAY = hasattr(_rr_core, "NativeOverlayEngine")
except ImportError:
    try:
        from memory import rr_core as _rr_core  # type: ignore[no-redef]

        _HAVE_NATIVE_OVERLAY = hasattr(_rr_core, "NativeOverlayEngine")
    except ImportError:
        _rr_core = None  # type: ignore[assignment]
        _HAVE_NATIVE_OVERLAY = False

logger = logging.getLogger("NativeOverlay")

TOGGLE_PULSE = 1 << 0
TOGGLE_KEYSTONE = 1 << 1
TOGGLE_RANK_PREVIEW = 1 << 2
TOGGLE_DPS = 1 << 3
TOGGLE_SUMMON = 1 << 4
TOGGLE_DODGE = 1 << 5
TOGGLE_STACKS = 1 << 6
TOGGLE_SHRED = 1 << 7
TOGGLE_THREAT = 1 << 8
TOGGLE_ABILITY = 1 << 9
TOGGLE_MVP = 1 << 10
TOGGLE_MANA_PROG = 1 << 11
TOGGLE_PRESSURE = 1 << 12
TOGGLE_OPP_HUD = 1 << 13
TOGGLE_SYNERGY = 1 << 14

_ROW_INDEX = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}
_ARCHETYPE_SHORT = {
    "CULTIST": "Крест",
    "BLADE_DANCER": "Сетка",
    "INQUISITOR": "Инкв",
    "MONK": "Монах",
    "DEMON_HUNTER": "ДХ",
}
_KEYSTONE_UNITS = frozenset(
    (
        "cultist",
        "inquisitor",
        "monk",
        "bladedancer",
        "blade_dancer",
        "demonhunter",
        "demon_hunter",
        "bruiser",
        "boreas",
        "tesla",
        "zealot",
        "riding_hood",
    )
)


def cell_label_to_index(label: Optional[str], cols: int = 5) -> int:
    if not label or not isinstance(label, str):
        return -1
    s = label.strip().upper()
    if len(s) < 2:
        return -1
    r = _ROW_INDEX.get(s[0])
    if r is None:
        return -1
    try:
        c = int(s[1:]) - 1
    except ValueError:
        return -1
    if 0 <= c < cols and 0 <= r < 3:
        return r * cols + c
    return -1


def resolve_board_roi(calib: Any, cfg: Any = None) -> Tuple[float, float, float, float]:
    c = calib or (getattr(cfg, "calibration", None) if cfg is not None else None)
    if c is None:
        return (0.178, 0.588, 0.651, 0.230)
    if hasattr(c, "profile") and hasattr(c.profile, "board"):
        b = c.profile.board
        return (
            float(getattr(b, "x", 0.178)),
            float(getattr(b, "y", 0.588)),
            float(getattr(b, "w", 0.651)),
            float(getattr(b, "h", 0.230)),
        )
    if hasattr(c, "board_roi") and hasattr(c.board_roi, "x"):
        b = c.board_roi
        return (
            float(getattr(b, "x", 0.178)),
            float(getattr(b, "y", 0.588)),
            float(getattr(b, "w", 0.651)),
            float(getattr(b, "h", 0.230)),
        )
    return (
        float(getattr(c, "board_top_left_x", 0.178)),
        float(getattr(c, "board_top_left_y", 0.588)),
        float(getattr(c, "board_width", 0.651)),
        float(getattr(c, "board_height", 0.230)),
    )


def pack_toggle_mask(cfg: Any) -> int:
    flags = (
        ("in_game_overlay_animated_pulse", TOGGLE_PULSE),
        ("in_game_overlay_keystone_aura", TOGGLE_KEYSTONE),
        ("in_game_overlay_rank_preview", TOGGLE_RANK_PREVIEW),
        ("in_game_overlay_dps_enabled", TOGGLE_DPS),
        ("in_game_overlay_summon_counter", TOGGLE_SUMMON),
        ("in_game_overlay_dodge_helper", TOGGLE_DODGE),
        ("in_game_overlay_stacks_enabled", TOGGLE_STACKS),
        ("in_game_overlay_armor_shred", TOGGLE_SHRED),
        ("in_game_overlay_boss_threat", TOGGLE_THREAT),
        ("in_game_overlay_ability_rings", TOGGLE_ABILITY),
        ("in_game_overlay_dps_mvp", TOGGLE_MVP),
        ("in_game_overlay_mana_progress", TOGGLE_MANA_PROG),
        ("in_game_overlay_board_pressure", TOGGLE_PRESSURE),
        ("in_game_overlay_opponent_hud", TOGGLE_OPP_HUD),
        ("in_game_overlay_synergy_links", TOGGLE_SYNERGY),
    )
    mask = 0
    for attr, bit in flags:
        if bool(getattr(cfg, attr, True)):
            mask |= bit
    return mask


def push_scene_to_engine(
    engine: Any,
    cfg: Any,
    session_active: bool,
    recommendation: Any,
    recommendations: Optional[List[Any]],
    state: Any,
    calib: Any = None,
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
    archetype_engine: Optional[ArchetypeEngine] = None,
) -> int:
    """Packs current GameState + recommendations and publishes atomically to Rust Direct2D engine."""
    if engine is None:
        return 0
    enabled = bool(getattr(cfg, "in_game_overlay_enabled", True))
    opacity = max(0.2, min(1.0, float(getattr(cfg, "in_game_overlay_opacity", 0.85) or 0.85)))
    line_width = max(1.5, min(5.0, float(getattr(cfg, "in_game_overlay_line_width", 3.0) or 3.0)))
    toggle_mask = pack_toggle_mask(cfg)
    board_roi = resolve_board_roi(calib, cfg)

    in_match = bool(
        state is not None
        and str(getattr(state, "game_screen_state", "") or "").upper() == "IN_MATCH"
    )
    board_obj = getattr(state, "board", None) if state is not None else None
    rows = int(getattr(board_obj, "rows", 3) or 3) if board_obj is not None else 3
    cols = int(getattr(board_obj, "cols", 5) or 5) if board_obj is not None else 5

    raw_cells = list(getattr(board_obj, "cells", ()) or ()) if board_obj is not None else []
    pawn_damage = getattr(state, "pawn_damage", None) or {}
    total_dmg = sum(float(v) for v in pawn_damage.values() if isinstance(v, (int, float)) and v > 0)
    mvp_label = ""
    if pawn_damage:
        try:
            mvp_label = max(pawn_damage.items(), key=lambda kv: float(kv[1] or 0.0))[0]
        except Exception:
            mvp_label = ""
    pawn_stacks = getattr(state, "pawn_stacks", None) or {}
    targeted_map = getattr(state, "targeted_cells", None) or {}
    shred_map = getattr(state, "pawn_shred_output", None) or {}

    arch_eng = archetype_engine or ArchetypeEngine()
    arch_preset = str(getattr(cfg, "deck_archetype", "AUTO") or "AUTO").upper()
    protected_labels: set[str] = set()
    arch_short = ""
    if state is not None and board_obj is not None:
        try:
            det_arch = arch_eng.detect_archetype(state, override=arch_preset)
            protected_labels = arch_eng.find_protected_cells(state, det_arch)
            arch_short = _ARCHETYPE_SHORT.get(det_arch.value, "")
        except Exception:
            protected_labels = set()

    packed_cells = []
    synergy_links: List[Tuple[int, int, int]] = []
    cultist_indices: List[int] = []

    for idx in range(15):
        if idx >= len(raw_cells):
            packed_cells.append((False, 0, 0, False, False, False, 0, 0.0, 0.0, False))
            continue
        c = raw_cells[idx]
        occ = bool(getattr(c, "occupied", False) and not getattr(c, "is_empty", True))
        if not occ:
            packed_cells.append((False, 0, 0, False, False, False, 0, 0.0, 0.0, False))
            continue
        lbl = str(getattr(c, "label", "") or "")
        u_clean = str(getattr(c, "unit_type", "") or "").lower().replace("_", "").replace("-", "").replace(" ", "")
        if "cultist" in u_clean:
            cultist_indices.append(idx)
        rank = max(1, int(getattr(c, "rank", 1) or 1))
        stacks = int(getattr(c, "stacks", 0) or pawn_stacks.get(lbl, 0) or 0)
        is_scr = "scrapper" in u_clean or "dragon" in u_clean
        is_key = lbl in protected_labels or (u_clean in _KEYSTONE_UNITS and rank >= 3)
        threat_str = str(targeted_map.get(lbl, "") or getattr(c, "debuff_type", "") or "").lower()
        is_tgt = bool(getattr(c, "is_targeted", False) or lbl in targeted_map)
        tk = 1 if "warlock" in threat_str else (2 if "assassin" in threat_str else (3 if "priest" in threat_str else (1 if is_tgt else 0)))
        shred = float(shred_map.get(lbl, getattr(c, "armor_shred", 0.0)) or 0.0)
        dmg_val = float(pawn_damage.get(lbl, 0.0) or 0.0)
        dmg_share = (dmg_val / total_dmg) if total_dmg > 0.0 else 0.0
        is_mvp = bool(mvp_label and lbl == mvp_label and dmg_share >= 0.15)
        packed_cells.append((True, rank, stacks, is_scr, is_key, is_tgt, tk, shred, dmg_share, is_mvp))

    # Connect adjacent Cultists for synergy visualization
    c_set = set(cultist_indices)
    for ci in cultist_indices:
        r, col = ci // cols, ci % cols
        if col + 1 < cols and (ci + 1) in c_set:
            synergy_links.append((ci, ci + 1, 0))
        if r + 1 < rows and (ci + cols) in c_set:
            synergy_links.append((ci, ci + cols, 0))

    rec_list = list(recommendations[:6]) if recommendations else ([recommendation] if recommendation is not None else [])
    packed_recs = []
    for rec in rec_list:
        if rec is None:
            continue
        act_raw = getattr(rec, "action_type", "MERGE")
        act_val = str(getattr(act_raw, "value", act_raw) or "MERGE").upper()
        mkind = str(getattr(rec, "merge_kind", "") or "").lower()
        src_i = cell_label_to_index(getattr(rec, "source_cell", None), cols=cols)
        tgt_i = cell_label_to_index(getattr(rec, "target_cell", None), cols=cols)
        slot_i = int(getattr(rec, "slot_index", -1) or -1)
        kind_code = 0
        if "dodge" in mkind or (src_i >= 0 and str(getattr(rec, "source_cell", "") or "") in targeted_map):
            kind_code = 3
        elif act_val == "SUMMON":
            kind_code = 2
        elif act_val == "UPGRADE":
            kind_code = 1
        packed_recs.append((kind_code, src_i, tgt_i, slot_i, mkind, str(getattr(rec, "reason", "") or "")))

    auto_k = str(getattr(cfg, "hotkey_auto_merge", "F9") or "F9")
    merge_mode = getattr(cfg, "merge_mode", None)
    auto_active = str(getattr(merge_mode, "value", merge_mode) or "").upper() == "AUTO"

    mana = int(getattr(state, "mana", -1) if (state is not None and getattr(state, "mana", None) is not None) else -1)
    cost = int(getattr(state, "summon_cost", -1) if (state is not None and getattr(state, "summon_cost", None) is not None) else -1)
    can_spawn = bool(getattr(state, "can_spawn", False)) if state is not None else False
    danger_known = bool(getattr(state, "danger_known", False)) if state is not None else False
    danger_level = float(getattr(state, "danger_level", 0.0) or 0.0) if state is not None else 0.0
    boss_timer = float(getattr(state, "boss_timer_sec", 30.0) or 30.0) if state is not None else 30.0
    boss_shred = float(getattr(state, "boss_armor_broken_pct", 0.0) or 0.0) if state is not None else 0.0
    dmg_rate = float(getattr(state, "damage_rate", -1.0) if (state is not None and getattr(state, "damage_rate", None) is not None) else -1.0)

    hr = getattr(state, "hero_ability_ready", None) if state is not None else None
    hero_ready = -1 if hr is None else (1 if hr else 0)
    sr = getattr(state, "battle_spell_ready", None) if state is not None else None
    spell_ready = -1 if sr is None else (1 if sr else 0)
    opp_m = getattr(state, "opponent_mana", None) if state is not None else None
    opp_mana = -1 if opp_m is None else int(opp_m)
    or_raw = getattr(state, "opponent_hero_ready", None) if state is not None else None
    opp_ready = -1 if or_raw is None else (1 if or_raw else 0)

    return int(
        engine.publish_scene(
            enabled,
            bool(session_active),
            in_match,
            opacity,
            line_width,
            toggle_mask,
            board_roi,
            viewport_offset,
            rows,
            cols,
            packed_cells,
            packed_recs,
            synergy_links,
            auto_active,
            auto_k,
            arch_short,
            mana,
            cost,
            can_spawn,
            danger_known,
            danger_level,
            boss_timer,
            boss_shred,
            dmg_rate,
            hero_ready,
            spell_ready,
            opp_mana,
            opp_ready,
        )
    )


class NativeOverlayProxy:
    """Qt-free Win32 + Direct2D tactical ESP overlay controller."""

    def __init__(self, config: Any) -> None:
        self.config = config
        self._target_hwnd: int = 0
        self._session_active: bool = False
        self._recommendation: Any = None
        self._recommendations: List[Any] = []
        self._state: Any = None
        self._calib: Any = None
        self._viewport_offset: Optional[Tuple[int, int, int, int]] = None
        self._archetype_engine = ArchetypeEngine()
        self._engine = _rr_core.NativeOverlayEngine() if _HAVE_NATIVE_OVERLAY else None

    def set_target_hwnd(self, hwnd: int) -> None:
        self._target_hwnd = int(hwnd or 0)
        if self._engine is not None:
            self._engine.set_target_hwnd(self._target_hwnd)

    def set_session_active(self, active: bool) -> None:
        self._session_active = bool(active)
        if not self._session_active:
            self._recommendation = None
            self._recommendations = []
            self._state = None
        if self._engine is not None:
            if self._session_active and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                self._engine.start()
            self._engine.set_session_active(self._session_active)

    def update_tactical(
        self,
        recommendation: Any,
        state: Any,
        calib: Any = None,
        target_hwnd: int = 0,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        recommendations: Optional[List[Any]] = None,
    ) -> None:
        if target_hwnd > 0:
            self.set_target_hwnd(target_hwnd)
        if state is not None and str(getattr(state, "game_screen_state", "") or "").upper() != "IN_MATCH":
            self._recommendations = []
            self._recommendation = None
        elif recommendations is not None:
            self._recommendations = [r for r in recommendations if r is not None]
            self._recommendation = self._recommendations[0] if self._recommendations else recommendation
        elif recommendation is not None:
            self._recommendations = [recommendation]
            self._recommendation = recommendation
        else:
            self._recommendations = []
            self._recommendation = None

        self._state = state
        if calib is not None:
            self._calib = calib
        if viewport_offset is not None:
            self._viewport_offset = viewport_offset

        if self._engine is not None:
            push_scene_to_engine(
                self._engine,
                self.config,
                self._session_active,
                self._recommendation,
                self._recommendations,
                self._state,
                calib=self._calib,
                viewport_offset=self._viewport_offset,
                archetype_engine=self._archetype_engine,
            )

    def render_offscreen_bgra(self, width: int = 583, height: int = 1000, repeats: int = 1) -> Tuple[bytes, float]:
        if self._engine is None:
            return b"", 0.0
        return self._engine.render_offscreen_bgra(width, height, 0.25, repeats)

    def metrics(self) -> Tuple[int, float, int]:
        if self._engine is None:
            return (0, 0.0, 0)
        return self._engine.metrics()

    def close(self) -> None:
        if self._engine is not None:
            self._engine.stop()
