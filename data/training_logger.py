"""
Full Match Trajectory Logger & Lightweight Read-Only Input Tracker.

Records every manual/auto decision during a match into structured JSONL logs
under `data/training_logs/<match_id>.jsonl`, including:
- Exact match timer (`match_elapsed_sec`, `match_minute_str` e.g. "02:15")
- Exact mana at that second (`mana_before`, `mana_after`, `summon_cost`)
- Exact board fullness (`board_occupied`, `board_total`, `board_occupancy_pct`)
- Full board layout (units, ranks, stacks, per-pawn DPS, armor debuffs)
- All player actions (SUMMON, MERGE, CONSUME, SWAP, UPGRADE, HERO_ABILITY, ABILITY)
- Conscious WAIT intervals (holding mana/board while moves are available)
- Read-only mouse click/drag intent mapped to game window regions
- Post-match / delayed outcome metrics (DPS delta +5s/+15s, wave survived, result)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState

logger = logging.getLogger("TrainingLogger")

IS_WINDOWS = os.name == "nt"
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
    import win32api
    import win32con

    _user32 = ctypes.windll.user32


def format_match_timer(elapsed_sec: float) -> str:
    sec = max(0, int(elapsed_sec))
    mins, rem = divmod(sec, 60)
    return f"{mins:02d}:{rem:02d}"


def serialize_board_compact(state: Optional[GameState]) -> List[Dict[str, Any]]:
    """Extracts compact per-cell state including stacks, damage, and debuffs."""
    if state is None or not getattr(state, "board", None):
        return []
    stacks = getattr(state, "pawn_stacks", None) or {}
    damage = getattr(state, "pawn_damage", None) or {}
    debuffs = getattr(state, "pawn_armor_debuff", None) or {}
    shreds = getattr(state, "pawn_shred_output", None) or {}
    targeted = getattr(state, "targeted_cells", None) or {}

    out: List[Dict[str, Any]] = []
    for c in getattr(state.board, "cells", []) or []:
        lbl = getattr(c, "label", "")
        out.append({
            "label": lbl,
            "row": int(getattr(c, "row", 0)),
            "col": int(getattr(c, "column", 0)),
            "occupied": bool(getattr(c, "occupied", False)),
            "unit": str(getattr(c, "unit_type", "EMPTY") or "EMPTY"),
            "rank": int(getattr(c, "rank", 0) or 0),
            "upgrade_level": int(getattr(c, "upgrade_level", 1) or 1),
            "stacks": int(getattr(c, "stacks", 0) or stacks.get(lbl, 0) or 0),
            "damage": float(damage.get(lbl, 0.0) or 0.0),
            "debuff": float(debuffs.get(lbl, 0.0) or 0.0),
            "shred": float(shreds.get(lbl, 0.0) or 0.0),
            "targeted": bool(getattr(c, "is_targeted", False) or lbl in targeted),
        })
    return out


class ReadOnlyInputTracker:
    """Passively observes mouse clicks & drags over the target game HWND without injecting input."""

    def __init__(self, calib: Any = None, max_events: int = 64):
        self.calib = calib
        self._target_hwnd: int = 0
        self._events: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pressed: bool = False
        self._press_pos: Optional[Tuple[float, float]] = None
        self._press_time: float = 0.0

    def set_target_hwnd(self, hwnd: Any) -> None:
        try:
            self._target_hwnd = int(hwnd or 0)
        except (TypeError, ValueError):
            self._target_hwnd = 0

    def start(self) -> None:
        if not IS_WINDOWS:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._pressed = False
        self._press_pos = None
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="ReadOnlyInputTracker"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _client_norm(self, sx: int, sy: int) -> Optional[Tuple[float, float]]:
        if not IS_WINDOWS or not self._target_hwnd:
            return None
        try:
            fg = _user32.GetForegroundWindow()
            if fg != self._target_hwnd:
                return None
            crect = wintypes.RECT()
            if not _user32.GetClientRect(self._target_hwnd, ctypes.byref(crect)):
                return None
            w = crect.right - crect.left
            h = crect.bottom - crect.top
            if w < 100 or h < 100:
                return None
            pt = wintypes.POINT(0, 0)
            _user32.ClientToScreen(self._target_hwnd, ctypes.byref(pt))
            nx = (sx - pt.x) / float(w)
            ny = (sy - pt.y) / float(h)
            if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
                return round(nx, 4), round(ny, 4)
        except Exception:
            pass
        return None

    def _map_point_region(self, nx: float, ny: float) -> str:
        """Maps normalized client coordinates to board cell or HUD button."""
        bx, by, bw, bh = 0.178, 0.588, 0.651, 0.230
        calib = self.calib
        if calib is not None:
            if hasattr(calib, "profile") and hasattr(calib.profile, "board"):
                b = calib.profile.board
                bx, by, bw, bh = b.x, b.y, b.w, b.h
            elif hasattr(calib, "board_top_left_x"):
                bx = float(getattr(calib, "board_top_left_x", bx))
                by = float(getattr(calib, "board_top_left_y", by))
                bw = float(getattr(calib, "board_width", bw))
                bh = float(getattr(calib, "board_height", bh))

        if bx <= nx <= bx + bw and by <= ny <= by + bh:
            cols = max(1, int(getattr(calib, "cols", 5) or 5)) if calib is not None else 5
            rows = max(1, int(getattr(calib, "rows", 3) or 3)) if calib is not None else 3
            col = min(cols - 1, max(0, int(((nx - bx) / max(1e-5, bw)) * cols)))
            row = min(rows - 1, max(0, int(((ny - by) / max(1e-5, bh)) * rows)))
            row_ch = "ABCDE"[row] if row < 5 else f"R{row}"
            return f"{row_ch}{col + 1}"
        if 0.42 <= nx <= 0.62 and 0.80 <= ny <= 0.89:
            return "SUMMON_BTN"
        if 0.62 <= nx <= 0.74 and 0.81 <= ny <= 0.90:
            return "HERO_BTN"
        if 0.74 <= nx <= 0.88 and 0.81 <= ny <= 0.90:
            return "SPELL_BTN"
        if 0.08 <= nx <= 0.92 and 0.89 <= ny <= 0.99:
            slot = min(5, max(1, int(((nx - 0.08) / 0.84) * 5) + 1))
            return f"UPGRADE_SLOT_{slot}"
        return "OTHER_UI"

    def _poll_loop(self) -> None:
        while not self._stop_evt.is_set():
            try:
                down = bool(win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000)
                now = time.time()
                if down and not self._pressed:
                    x, y = win32api.GetCursorPos()
                    norm = self._client_norm(x, y)
                    if norm is not None:
                        self._pressed = True
                        self._press_pos = norm
                        self._press_time = now
                elif not down and self._pressed:
                    x, y = win32api.GetCursorPos()
                    norm = self._client_norm(x, y) or self._press_pos
                    start_pos = self._press_pos
                    self._pressed = False
                    self._press_pos = None
                    if start_pos and norm:
                        dist = ((norm[0] - start_pos[0]) ** 2 + (norm[1] - start_pos[1]) ** 2) ** 0.5
                        ev = {
                            "timestamp": now,
                            "duration_ms": int((now - self._press_time) * 1000),
                            "kind": "drag" if dist >= 0.03 else "click",
                            "start_norm": list(start_pos),
                            "end_norm": list(norm),
                            "start_region": self._map_point_region(*start_pos),
                            "end_region": self._map_point_region(*norm),
                        }
                        with self._lock:
                            self._events.append(ev)
            except Exception:
                pass
            self._stop_evt.wait(0.02)

    def pop_recent_near(self, timestamp: float, window_sec: float = 1.5) -> Optional[Dict[str, Any]]:
        with self._lock:
            best = None
            best_dt = window_sec
            for ev in self._events:
                dt = abs(timestamp - ev["timestamp"])
                if dt <= best_dt:
                    best = ev
                    best_dt = dt
            return dict(best) if best else None


class MatchTrainingLogger:
    """Persists full action + WAIT trajectory logs with outcome back-propagation."""

    MAX_RECORDS_PER_MATCH: int = 5000

    def __init__(self, base_dir: Path, wait_interval_sec: float = 2.5):
        self.logs_dir = Path(base_dir) / "training_logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.wait_interval_sec = float(wait_interval_sec)
        self._lock = threading.Lock()
        self._match_id: Optional[str] = None
        self._started_at: float = 0.0
        self._records: Deque[Dict[str, Any]] = deque(maxlen=self.MAX_RECORDS_PER_MATCH)
        self._timeline_dps: Deque[Tuple[float, float]] = deque(maxlen=self.MAX_RECORDS_PER_MATCH)
        self._last_action_at: float = 0.0
        self._last_wait_at: float = 0.0
        self._latest_state: Optional[GameState] = None

    def start_match(self, match_id: str, started_at: Optional[float] = None) -> None:
        with self._lock:
            self._match_id = match_id
            self._started_at = float(started_at or time.time())
            self._records.clear()
            self._timeline_dps.clear()
            self._last_action_at = self._started_at
            self._last_wait_at = self._started_at
            self._latest_state = None

    def _state_snapshot(self, state: GameState, ts: Optional[float] = None) -> Dict[str, Any]:
        now_ts = float(ts or getattr(state, "timestamp", 0.0) or time.time())
        elapsed = max(0.0, now_ts - self._started_at) if self._started_at else 0.0
        total_cells = max(1, getattr(state.board, "total_cells", 15))
        occupied = getattr(state.board, "occupied_count", 0)
        occ_pct = round((occupied / total_cells) * 100.0, 1)
        return {
            "timestamp": now_ts,
            "match_elapsed_sec": round(elapsed, 2),
            "match_minute_str": format_match_timer(elapsed),
            "mana": state.mana,
            "summon_cost": state.summon_cost,
            "board_occupied": occupied,
            "board_total": total_cells,
            "board_occupancy_pct": occ_pct,
            "wave": state.wave,
            "upcoming_boss": getattr(state, "upcoming_boss", "UNKNOWN"),
            "boss_timer_sec": getattr(state, "boss_timer_sec", None),
            "danger_level": round(float(getattr(state, "danger_level", 0.0) or 0.0), 3),
            "damage_rate": getattr(state, "damage_rate", None),
            "enemy_hp_total": getattr(state, "enemy_hp_total", None),
            "hero": getattr(state, "hero", "UNKNOWN"),
            "hero_ability": getattr(state, "hero_ability", "UNKNOWN"),
            "hero_ability_ready": getattr(state, "hero_ability_ready", None),
            "battle_spell_ready": getattr(state, "battle_spell_ready", None),
            "deck_units": list(getattr(state, "deck_units", None) or []),
            "upgrade_levels": dict(getattr(state, "upgrade_levels", None) or {}),
            "board": serialize_board_compact(state),
        }

    def observe_stable_state(
        self,
        state: GameState,
        raw_input: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Records DPS timeline and logs conscious WAIT samples during stable holds."""
        if not self._match_id or state is None or state.game_screen_state != "IN_MATCH":
            return None
        with self._lock:
            self._latest_state = state
            ts = float(getattr(state, "timestamp", 0.0) or time.time())
            dps = getattr(state, "damage_rate", None)
            if isinstance(dps, (int, float)):
                self._timeline_dps.append((ts, float(dps)))

            # Log conscious WAIT sample only when player stayed idle >= wait_interval_sec
            # AND actually had resources or merges available (so WAIT is a real choice).
            if (ts - self._last_action_at) < self.wait_interval_sec:
                return None
            if (ts - self._last_wait_at) < self.wait_interval_sec:
                return None

            mana = state.mana
            cost = state.summon_cost or 100
            has_free = getattr(state, "free_cells_count", 0) > 0
            can_summon = (mana is not None and mana >= cost and has_free)
            has_merges = bool(getattr(state, "available_merges", []))
            hero_ready = getattr(state, "hero_ability_ready", None) is True or state.hero_ability == "READY"
            spell_ready = getattr(state, "battle_spell_ready", None) is True
            if not (can_summon or has_merges or hero_ready or spell_ready):
                return None

            self._last_wait_at = ts
            snap = self._state_snapshot(state, ts=ts)
            rec = {
                "record_type": "decision",
                "match_id": self._match_id,
                **snap,
                "action_type": PlayerActionType.WAIT.value,
                "source_cell": None,
                "target_cell": None,
                "unit_type": None,
                "rank_before": None,
                "rank_after": None,
                "upgrade_level": None,
                "merge_kind": "wait_hold",
                "raw_input": raw_input,
                "is_wait": True,
            }
            self._records.append(rec)
            return rec

    def log_player_action(
        self,
        action: ActionRecord,
        state_before: Optional[GameState] = None,
        state_after: Optional[GameState] = None,
        raw_input: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not self._match_id or action is None or not action.is_player_action:
            return None
        with self._lock:
            ts = float(action.timestamp or time.time())
            self._last_action_at = ts
            self._last_wait_at = ts
            if state_after is not None:
                self._latest_state = state_after
                dps = getattr(state_after, "damage_rate", None)
                if isinstance(dps, (int, float)):
                    self._timeline_dps.append((ts, float(dps)))

            if state_before is not None:
                snap = self._state_snapshot(state_before, ts=ts)
            else:
                elapsed = action.match_elapsed_sec or (
                    max(0.0, ts - self._started_at) if self._started_at else 0.0
                )
                snap = {
                    "timestamp": ts,
                    "match_elapsed_sec": round(elapsed, 2),
                    "match_minute_str": action.match_minute_str or format_match_timer(elapsed),
                    "mana": action.mana_before,
                    "summon_cost": (action.enemy_state or {}).get("summon_cost"),
                    "board_occupied": action.board_occupied_before,
                    "board_total": action.board_total_cells,
                    "board_occupancy_pct": action.board_occupancy_pct,
                    "wave": action.wave,
                    "upcoming_boss": (action.enemy_state or {}).get("boss", "UNKNOWN"),
                    "boss_timer_sec": (action.enemy_state or {}).get("boss_timer_sec"),
                    "danger_level": (action.enemy_state or {}).get("danger", 0.0),
                    "damage_rate": (action.enemy_state or {}).get("damage_rate"),
                    "enemy_hp_total": (action.enemy_state or {}).get("enemy_hp_total"),
                    "hero": "UNKNOWN",
                    "hero_ability": action.hero_state,
                    "hero_ability_ready": None,
                    "battle_spell_ready": None,
                    "deck_units": (action.enemy_state or {}).get("deck_units", []),
                    "upgrade_levels": {},
                    "board": [],
                }

            rec = {
                "record_type": "decision",
                "match_id": self._match_id,
                **snap,
                "action_id": action.action_id,
                "action_type": action.action.value,
                "source_cell": action.source_cell,
                "target_cell": action.target_cell,
                "unit_type": action.unit_type,
                "rank_before": action.rank_before,
                "rank_after": action.rank_after,
                "upgrade_level": action.upgrade_level,
                "merge_kind": getattr(action, "merge_kind", "") or "",
                "mana_after": action.mana_after,
                "raw_input": raw_input,
                "is_wait": False,
            }
            self._records.append(rec)
            return rec

    def _dps_near(self, target_ts: float, tolerance_sec: float = 4.0) -> Optional[float]:
        best_dps = None
        best_dt = tolerance_sec
        for ts, dps in self._timeline_dps:
            dt = abs(ts - target_ts)
            if dt <= best_dt:
                best_dt = dt
                best_dps = dps
        return best_dps

    def finalize_match(self, result: str = "UNKNOWN") -> Optional[Path]:
        """Enriches all steps with delayed DPS outcome + final wave and writes JSONL."""
        with self._lock:
            if not self._match_id or not self._records:
                self._match_id = None
                return None

            final_wave = 0
            for r in self._records:
                w = r.get("wave")
                if isinstance(w, int) and w > final_wave:
                    final_wave = w
                elif isinstance(w, str) and w.isdigit() and int(w) > final_wave:
                    final_wave = int(w)

            end_ts = self._records[-1].get("timestamp", time.time())
            duration_sec = max(0.0, float(end_ts) - self._started_at) if self._started_at else 0.0

            out_path = self.logs_dir / f"{self._match_id}.jsonl"
            try:
                with out_path.open("w", encoding="utf-8") as f:
                    for rec in self._records:
                        ts = float(rec.get("timestamp", 0.0) or 0.0)
                        dps_now = rec.get("damage_rate")
                        dps_5s = self._dps_near(ts + 5.0)
                        dps_15s = self._dps_near(ts + 15.0)
                        rec["dps_after_5s"] = dps_5s
                        rec["dps_after_15s"] = dps_15s
                        rec["dps_delta_5s"] = (
                            round(dps_5s - dps_now, 1)
                            if isinstance(dps_now, (int, float)) and isinstance(dps_5s, (int, float))
                            else None
                        )
                        rec["dps_delta_15s"] = (
                            round(dps_15s - dps_now, 1)
                            if isinstance(dps_now, (int, float)) and isinstance(dps_15s, (int, float))
                            else None
                        )
                        rec["match_result"] = result
                        rec["final_wave"] = final_wave
                        rec["match_duration_sec"] = round(duration_sec, 2)
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                logger.info(
                    "Saved training log %s (%d records, final_wave=%d, result=%s)",
                    out_path.name,
                    len(self._records),
                    final_wave,
                    result,
                )
                return out_path
            except Exception as exc:
                logger.error("Failed to write training log %s: %s", out_path, exc)
                return None
            finally:
                self._match_id = None
                self._records.clear()
                self._timeline_dps.clear()
