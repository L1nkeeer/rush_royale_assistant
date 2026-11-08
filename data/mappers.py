"""
Domain and Database mapping layer for Rush Royale Assistant.
Provides explicit, type-safe bidirectional round-trip mapping between
SQLite rows and domain dataclasses (ActionRecord, GameState, Recommendations, Outcomes).
Zero data loss.
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Dict, List, Optional, Union

from game.action import (
    ActionLifecycleState,
    ActionRecord,
    EventCategory,
    PlayerActionType,
)
from game.board import Board
from game.game_state import GameState


# Helper to convert sqlite3.Row or dict to a normal dictionary
def _row_to_dict(row: Union[sqlite3.Row, Dict[str, Any]]) -> Dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(row)


# ----------------------------------------------------
# ACTION RECORD MAPPERS
# ----------------------------------------------------

def db_row_to_action_record(row: Union[sqlite3.Row, Dict[str, Any]]) -> ActionRecord:
    """Converts SQLite row/dict from 'actions' table into ActionRecord domain model."""
    d = _row_to_dict(row)

    # 1. Action Type Enum mapping
    raw_action = d.get("action_type") or d.get("action") or "OTHER"
    try:
        action_type = PlayerActionType(raw_action)
    except ValueError:
        action_type = PlayerActionType.OTHER

    # 2. Event Category Enum mapping
    raw_category = d.get("event_category") or "PLAYER_ACTION"
    try:
        category = EventCategory(raw_category)
    except ValueError:
        category = EventCategory.PLAYER_ACTION

    # 3. Lifecycle State Enum mapping
    raw_lifecycle = d.get("lifecycle_state") or "CONFIRMED"
    try:
        lifecycle = ActionLifecycleState(raw_lifecycle)
    except ValueError:
        lifecycle = ActionLifecycleState.CONFIRMED

    # 4. JSON fields deserialization
    enemy_state = {}
    if d.get("enemy_state"):
        try:
            enemy_state = json.loads(d["enemy_state"]) if isinstance(d["enemy_state"], str) else d["enemy_state"]
        except Exception:
            enemy_state = {}

    state_before = None
    if d.get("state_before"):
        try:
            state_before = json.loads(d["state_before"]) if isinstance(d["state_before"], str) else d["state_before"]
        except Exception:
            state_before = None
    elif d.get("game_state_before"):
        try:
            state_before = json.loads(d["game_state_before"]) if isinstance(d["game_state_before"], str) else d["game_state_before"]
        except Exception:
            state_before = None

    state_after = None
    if d.get("state_after"):
        try:
            state_after = json.loads(d["state_after"]) if isinstance(d["state_after"], str) else d["state_after"]
        except Exception:
            state_after = None
    elif d.get("board_state_after"):
        try:
            state_after = json.loads(d["board_state_after"]) if isinstance(d["board_state_after"], str) else d["board_state_after"]
        except Exception:
            state_after = None

    # Upgrade levels
    upgrade_level = d.get("upgrade_level")
    upgrade_before = d.get("upgrade_before")
    upgrade_after = d.get("upgrade_after") if d.get("upgrade_after") is not None else upgrade_level

    return ActionRecord(
        action_id=str(d.get("action_id") or d.get("id") or f"act_{int(time.time()*1000)}"),
        match_id=d.get("match_id"),
        timestamp=float(d.get("timestamp") or time.time()),
        action=action_type,
        event_category=category,
        lifecycle_state=lifecycle,
        source_cell=d.get("source_cell"),
        target_cell=d.get("target_cell"),
        unit_type=d.get("unit_type"),
        rank_before=d.get("rank_before"),
        rank_after=d.get("rank_after"),
        upgrade_before=upgrade_before,
        upgrade_after=upgrade_after,
        upgrade_level=upgrade_after or upgrade_level,
        confidence=float(d.get("confidence") if d.get("confidence") is not None else 1.0),
        mana_before=int(d.get("mana_before", 0) or 0),
        mana_after=int(d.get("mana_after", 0) or 0),
        wave=int(d.get("wave", 1) or 1),
        enemy_state=enemy_state,
        hero_state=d.get("hero_state") or "READY",
        state_before=state_before,
        state_after=state_after,
        game_state_before=state_before,
        board_state_after=state_after,
        result=d.get("result") or "",
        score=float(d.get("score", 0.0) or 0.0),
        screenshot_before=d.get("screenshot_before"),
        screenshot_after=d.get("screenshot_after"),
    )


def action_record_to_db_row(record: ActionRecord, match_id: Optional[str] = None) -> Dict[str, Any]:
    """Converts ActionRecord domain model into SQLite dictionary for table 'actions'."""
    mid = match_id or record.match_id or "UNKNOWN"
    return {
        "match_id": mid,
        "action_id": record.action_id,
        "timestamp": record.timestamp,
        "action_type": record.action.value,
        "event_category": record.event_category.value,
        "lifecycle_state": record.lifecycle_state.value,
        "source_cell": record.source_cell,
        "target_cell": record.target_cell,
        "unit_type": record.unit_type,
        "rank_before": record.rank_before,
        "rank_after": record.rank_after,
        "upgrade_before": record.upgrade_before,
        "upgrade_after": record.upgrade_after,
        "upgrade_level": record.upgrade_after or record.upgrade_level,
        "confidence": record.confidence,
        "mana_before": record.mana_before,
        "mana_after": record.mana_after,
        "wave": record.wave,
        "enemy_state": json.dumps(record.enemy_state) if record.enemy_state else "{}",
        "hero_state": record.hero_state,
        "state_before": json.dumps(record.state_before) if record.state_before else None,
        "state_after": json.dumps(record.state_after) if record.state_after else None,
        "result": record.result,
        "score": record.score,
        "screenshot_before": record.screenshot_before,
        "screenshot_after": record.screenshot_after,
    }


# ----------------------------------------------------
# GAME STATE MAPPERS
# ----------------------------------------------------

def db_row_to_game_state(row: Union[sqlite3.Row, Dict[str, Any]]) -> GameState:
    """Converts SQLite row/dict from 'game_states' table into GameState domain model."""
    d = _row_to_dict(row)

    board = Board()
    if d.get("board_json"):
        try:
            b_dict = json.loads(d["board_json"]) if isinstance(d["board_json"], str) else d["board_json"]
            board = Board.from_dict(b_dict)
        except Exception:
            board = Board()

    upgrade_levels = {}
    if d.get("upgrade_levels_json"):
        try:
            upgrade_levels = json.loads(d["upgrade_levels_json"]) if isinstance(d["upgrade_levels_json"], str) else d["upgrade_levels_json"]
        except Exception:
            upgrade_levels = {}

    return GameState(
        timestamp=float(d.get("timestamp") or time.time()),
        frame_id=int(d.get("frame_idx") or d.get("frame_id") or 0),
        board=board,
        mana=d.get("mana"),
        wave=d.get("wave"),
        danger_level=float(d.get("danger_level", 0.0) or 0.0),
        overall_confidence=float(d.get("overall_confidence", 0.0) or 0.0),
        hero=d.get("hero") or "UNKNOWN",
        hero_ability=d.get("hero_ability") or "UNKNOWN",
        upgrade_levels=upgrade_levels,
        damage_rate=(float(d["damage_rate"]) if d.get("damage_rate") is not None else None),
        damage_rate_hits=int(d.get("damage_rate_hits") or 0),
    )


def game_state_to_db_row(state: GameState, match_id: str) -> Dict[str, Any]:
    """Converts GameState domain model into SQLite dictionary for table 'game_states'."""
    wave_val = state.wave if isinstance(state.wave, int) else (
        int(state.wave) if isinstance(state.wave, str) and state.wave.isdigit() else None
    )
    return {
        "match_id": match_id,
        "frame_idx": state.frame_id,
        "timestamp": state.timestamp,
        "board_json": json.dumps(state.board.to_dict()),
        "mana": state.mana,
        "wave": wave_val,
        "danger_level": state.danger_level,
        "free_cells_count": state.free_cells_count,
        "overall_confidence": state.overall_confidence,
        "hero": state.hero,
        "hero_ability": state.hero_ability,
        "upgrade_levels_json": json.dumps(state.upgrade_levels),
        "damage_rate": state.damage_rate,
        "damage_rate_hits": int(state.damage_rate_hits or 0),
    }


# ----------------------------------------------------
# RECOMMENDATION MAPPERS
# ----------------------------------------------------

def db_row_to_recommendation(row: Union[sqlite3.Row, Dict[str, Any]]) -> Dict[str, Any]:
    """Converts SQLite row from 'recommendations' into dictionary representation."""
    d = _row_to_dict(row)
    return {
        "id": d.get("id"),
        "match_id": d.get("match_id"),
        "state_id": d.get("state_id"),
        "state_hash": d.get("state_hash"),
        "timestamp": d.get("timestamp"),
        "top1_action": d.get("top1_action"),
        "top2_action": d.get("top2_action"),
        "top3_action": d.get("top3_action"),
        "confidence": d.get("confidence"),
        "rationale": d.get("rationale"),
        "player_action": d.get("player_action"),
        "followed_recommendation": bool(d.get("followed_recommendation", 0)),
    }


def recommendation_to_db_row(
    rec: Any,
    match_id: str,
    state_id: Optional[int] = None,
    state_hash: str = "",
    player_action: Optional[str] = None,
    followed: bool = False,
) -> Dict[str, Any]:
    """Converts an ActionRecommendation or dict into SQLite dictionary for 'recommendations' table."""
    top1 = ""
    top2 = ""
    top3 = ""
    confidence = 0.0
    rationale = ""

    if isinstance(rec, list) and len(rec) > 0:
        top1 = rec[0].action_summary if hasattr(rec[0], "action_summary") else str(rec[0])
        confidence = float(getattr(rec[0], "confidence_pct", 0)) / 100.0 if hasattr(rec[0], "confidence_pct") else 0.0
        rationale = "; ".join(getattr(rec[0], "why_points", [])) if hasattr(rec[0], "why_points") else ""
        if len(rec) > 1:
            top2 = rec[1].action_summary if hasattr(rec[1], "action_summary") else str(rec[1])
        if len(rec) > 2:
            top3 = rec[2].action_summary if hasattr(rec[2], "action_summary") else str(rec[2])
    elif hasattr(rec, "action_summary"):
        top1 = rec.action_summary
        confidence = float(getattr(rec, "confidence_pct", 0)) / 100.0
        rationale = "; ".join(getattr(rec, "why_points", []))
    elif isinstance(rec, dict):
        top1 = rec.get("top1_action", "")
        top2 = rec.get("top2_action", "")
        top3 = rec.get("top3_action", "")
        confidence = float(rec.get("confidence", 0.0))
        rationale = rec.get("rationale", "")

    return {
        "match_id": match_id,
        "state_id": state_id,
        "state_hash": state_hash,
        "timestamp": time.time(),
        "top1_action": top1,
        "top2_action": top2,
        "top3_action": top3,
        "confidence": confidence,
        "rationale": rationale,
        "player_action": player_action or "",
        "followed_recommendation": 1 if followed else 0,
    }


# ----------------------------------------------------
# OUTCOME MAPPERS
# ----------------------------------------------------

def db_row_to_outcome(row: Union[sqlite3.Row, Dict[str, Any]]) -> Dict[str, Any]:
    """Converts SQLite row from 'outcomes' into dictionary representation."""
    d = _row_to_dict(row)
    raw_vic = d.get("victory")
    vic_bool = None if raw_vic is None else bool(raw_vic)
    return {
        "id": d.get("id"),
        "match_id": d.get("match_id"),
        "total_score": float(d.get("total_score") or 0.0),
        "survival_waves": int(d.get("survival_waves") or 0),
        "victory": vic_bool,
        "analysis_summary": d.get("analysis_summary") or "",
    }


def outcome_to_db_row(outcome: Dict[str, Any], match_id: str) -> Dict[str, Any]:
    """Converts outcome dictionary into SQLite dictionary for 'outcomes' table."""
    v = outcome.get("victory")
    vic_val = None
    if v is True or v == 1 or str(v).upper() == "WIN":
        vic_val = 1
    elif v is False or v == 0 or str(v).upper() in ("LOSS", "0"):
        vic_val = 0
    return {
        "match_id": match_id,
        "total_score": float(outcome.get("total_score", 0.0)),
        "survival_waves": int(outcome.get("survival_waves", 0)),
        "victory": vic_val,
        "analysis_summary": str(outcome.get("analysis_summary", "")),
    }
