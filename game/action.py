"""
Player Action representation and transition records for Rush Royale.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any, Dict, Optional


class ActionLifecycleState(str, Enum):
    NO_CHANGE = "NO_CHANGE"
    CANDIDATE = "CANDIDATE"
    STABILIZING = "STABILIZING"
    CONFIRMED = "CONFIRMED"
    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"


class EventCategory(str, Enum):
    PLAYER_ACTION = "PLAYER_ACTION"
    STATE_EVENT = "STATE_EVENT"
    SYSTEM_EVENT = "SYSTEM_EVENT"


class PlayerActionType(str, Enum):
    MERGE = "MERGE"
    UPGRADE = "UPGRADE"
    SUMMON = "SUMMON"
    ABILITY = "ABILITY"
    HERO_ABILITY = "HERO_ABILITY"
    WAIT = "WAIT"
    SWAP = "SWAP"
    CONSUME = "CONSUME"
    OTHER = "OTHER"


class StateEventType(str, Enum):
    WAVE_CHANGED = "WAVE_CHANGED"
    BOARD_CHANGED = "BOARD_CHANGED"
    MANA_CHANGED = "MANA_CHANGED"
    BOSS_CHANGED = "BOSS_CHANGED"
    STATE_STABILIZED = "STATE_STABILIZED"


class SystemEventType(str, Enum):
    FRAME_DROPPED = "FRAME_DROPPED"
    OCR_FAILED = "OCR_FAILED"
    CAPTURE_RECONNECTED = "CAPTURE_RECONNECTED"
    WORKER_RESTART = "WORKER_RESTART"


@dataclass
class ActionRecord:
    action_id: str = field(default_factory=lambda: f"act_{uuid.uuid4().hex[:10]}")
    match_id: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    action: PlayerActionType = PlayerActionType.OTHER
    event_category: EventCategory = EventCategory.PLAYER_ACTION
    lifecycle_state: ActionLifecycleState = ActionLifecycleState.CONFIRMED
    event_type: Optional[str] = None

    # Action specifics
    source_cell: Optional[str] = None  # e.g., "B2"
    target_cell: Optional[str] = None  # e.g., "B3"
    unit_type: Optional[str] = None  # e.g., "Inquisitor"
    rank_before: Optional[int] = None
    rank_after: Optional[int] = None
    upgrade_before: Optional[int] = None
    upgrade_after: Optional[int] = None
    upgrade_level: Optional[int] = None
    confidence: float = 1.0

    # Context before action
    mana_before: int = 0
    mana_after: int = 0
    wave: int = 1
    enemy_state: Dict[str, Any] = field(default_factory=dict)
    hero_state: str = "READY"

    # Match timing & board fullness telemetry
    match_elapsed_sec: float = 0.0
    match_minute_str: str = "00:00"
    board_occupied_before: int = 0
    board_total_cells: int = 15
    board_occupancy_pct: float = 0.0
    merge_kind: str = ""
    slot_index: Optional[int] = None

    # Board states
    state_before: Optional[Dict[str, Any]] = None
    state_after: Optional[Dict[str, Any]] = None
    game_state_before: Optional[Dict[str, Any]] = None
    board_state_after: Optional[Dict[str, Any]] = None

    # Evaluation & Result
    result: str = ""
    score: float = 0.0

    # Associated media
    screenshot_before: Optional[str] = None
    screenshot_after: Optional[str] = None

    def __post_init__(self):
        # Sync aliases for state_before / game_state_before
        if self.state_before is None and self.game_state_before is not None:
            self.state_before = self.game_state_before
        elif self.game_state_before is None and self.state_before is not None:
            self.game_state_before = self.state_before

        # Sync aliases for state_after / board_state_after
        if self.state_after is None and self.board_state_after is not None:
            self.state_after = self.board_state_after
        elif self.board_state_after is None and self.state_after is not None:
            self.board_state_after = self.state_after

        # Sync upgrade_after and upgrade_level
        if self.upgrade_level is not None and self.upgrade_after is None:
            self.upgrade_after = self.upgrade_level
        elif self.upgrade_after is not None and self.upgrade_level is None:
            self.upgrade_level = self.upgrade_after

    @property
    def action_type(self) -> PlayerActionType:
        return self.action

    @action_type.setter
    def action_type(self, val: PlayerActionType) -> None:
        self.action = val

    @property
    def is_player_action(self) -> bool:
        return self.event_category == EventCategory.PLAYER_ACTION and self.action in (
            PlayerActionType.MERGE,
            PlayerActionType.UPGRADE,
            PlayerActionType.SUMMON,
            PlayerActionType.ABILITY,
            PlayerActionType.HERO_ABILITY,
            PlayerActionType.SWAP,
            PlayerActionType.CONSUME,
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["action"] = self.action.value
        data["event_category"] = self.event_category.value
        data["lifecycle_state"] = self.lifecycle_state.value
        return data

    @classmethod
    def from_dict(cls, data: dict) -> ActionRecord:
        data_copy = dict(data)
        if "action" not in data_copy and "action_type" in data_copy:
            data_copy["action"] = data_copy["action_type"]
        if "action" in data_copy and isinstance(data_copy["action"], str):
            try:
                data_copy["action"] = PlayerActionType(data_copy["action"])
            except ValueError:
                data_copy["action"] = PlayerActionType.OTHER
        if "event_category" in data_copy and isinstance(data_copy["event_category"], str):
            try:
                data_copy["event_category"] = EventCategory(data_copy["event_category"])
            except ValueError:
                data_copy["event_category"] = EventCategory.PLAYER_ACTION
        if "lifecycle_state" in data_copy and isinstance(data_copy["lifecycle_state"], str):
            try:
                data_copy["lifecycle_state"] = ActionLifecycleState(data_copy["lifecycle_state"])
            except ValueError:
                data_copy["lifecycle_state"] = ActionLifecycleState.CONFIRMED
        valid_fields = {f.name for f in fields(cls)}
        filtered_data = {k: v for k, v in data_copy.items() if k in valid_fields}
        return cls(**filtered_data)
