"""Regression tests for the 2026-11 shadow_ai review.

Each test pins one finding:
- a raising evaluator must not escape the action-recording path;
- SUMMON matches by action type (the landing cell is random);
- UPGRADE unit identity is case/underscore insensitive;
- the "verified units" rejection must name the real reason;
- a stale computation must not overwrite a newer recommendation;
- warm DB reads must not block on the periodic refresh;
- `_stable_hash` must not embed object memory addresses.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import pytest

from ai import shadow_ai as shadow_ai_module
from ai.recommendation_engine import ActionRecommendation, AIConfidenceState
from ai.shadow_ai import ShadowAI
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState, StateQuality


def _rec(action_type, **kwargs):
    return ActionRecommendation(rank_order=1, action_type=action_type, **kwargs)


# --------------------------------------------------------------- 1. scoring guard
def test_player_scoring_failure_skips_the_comparison(monkeypatch):
    state = GameState(overall_confidence=0.9)
    state.board.set_cell(0, "ColdMage", confidence=0.95)
    state.board.set_cell(1, "ColdMage", confidence=0.95)

    shadow = ShadowAI()
    action = ActionRecord(
        action=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="ColdMage",
        state_before=state.to_dict(),
    )

    def boom(*args, **kwargs):
        raise RuntimeError("evaluator exploded")

    monkeypatch.setattr(shadow, "score_player_action", boom)

    # The recorder catches this today, but on_player_action is a public API and
    # the AI half was already guarded: a raise must only cost the comparison.
    assert shadow.on_player_action(action) is None
    assert shadow.total_compared == 0


# --------------------------------------------------------------- 2. summon matching
def test_summon_matches_by_action_type_even_when_the_cell_differs():
    action = ActionRecord(action=PlayerActionType.SUMMON, target_cell="B2")
    # The spawn button drops the pawn on a random cell, so a recommendation
    # that carries a target must still count as the same decision.
    assert ShadowAI._action_matches(action, _rec(PlayerActionType.SUMMON))
    assert ShadowAI._action_matches(
        action, _rec(PlayerActionType.SUMMON, target_cell="C4")
    )
    assert not ShadowAI._action_matches(
        action, _rec(PlayerActionType.MERGE, source_cell="B2", target_cell="B3")
    )


# --------------------------------------------------------------- 3. upgrade matching
def test_upgrade_matching_ignores_case_and_underscores():
    action = ActionRecord(action=PlayerActionType.UPGRADE, unit_type="Cultist")
    assert ShadowAI._action_matches(
        action, _rec(PlayerActionType.UPGRADE, unit_type="cultist")
    )
    assert ShadowAI._action_matches(
        action, _rec(PlayerActionType.UPGRADE, unit_type="Cultist")
    )
    assert not ShadowAI._action_matches(
        action, _rec(PlayerActionType.UPGRADE, unit_type="bladedancer")
    )


# --------------------------------------------------------------- 4. rejection text
def test_low_unit_quality_does_not_blame_the_cell_count():
    state = GameState(
        overall_confidence=0.9,
        state_quality=StateQuality(overall_quality=0.9, unit_quality=0.30),
    )
    # Every occupied cell is identified (confidence >= 0.70), so the only
    # problem is recognition quality.
    for index in range(4):
        state.board.set_cell(index, "ColdMage", confidence=0.95)

    shadow = ShadowAI()
    reject = shadow._validate_state(state, AIConfidenceState.INSUFFICIENT_DATA, 0.40)

    assert reject is not None
    assert reject.status == "WAITING FOR VERIFIED UNITS"
    text = " ".join(reject.explanation.why_points)
    assert "Unit recognition quality" in text
    assert "occupied cells" not in text


def test_missing_cells_still_report_the_cell_count():
    state = GameState(
        overall_confidence=0.9,
        state_quality=StateQuality(overall_quality=0.9, unit_quality=0.9),
    )
    state.board.set_cell(0, "ColdMage", confidence=0.95)
    for index in (1, 2, 3):
        state.board.set_cell(index, "UNKNOWN", confidence=0.45)

    shadow = ShadowAI()
    reject = shadow._validate_state(state, AIConfidenceState.INSUFFICIENT_DATA, 0.40)

    assert reject is not None
    text = " ".join(reject.explanation.why_points)
    assert "1 of 4 occupied cells" in text
    assert "Unit recognition quality" not in text


# --------------------------------------------------------------- 5. stale commit
def test_slower_older_computation_does_not_overwrite_the_newer_one(monkeypatch):
    """Two threads: A starts first, B finishes first, A must not commit."""
    shadow = ShadowAI()
    entered = threading.Event()
    release = threading.Event()

    monkeypatch.setattr(
        ShadowAI,
        "_safe_hash",
        staticmethod(lambda state: getattr(state, "marker", "")),
    )

    def fake_compute(state, conf_state, profile=None):
        marker = getattr(state, "marker", "?")
        if marker == "A":
            entered.set()
            assert release.wait(5.0), "test deadlock: A never released"
        rec = _rec(PlayerActionType.WAIT, reason=marker)
        expl = shadow_ai_module.ShadowExplanation(
            best_action=marker,
            confidence_pct=1,
            confidence_state=conf_state,
            why_points=[],
            alternatives=[],
        )
        return [rec], expl

    monkeypatch.setattr(shadow, "_compute", fake_compute)

    state_a = GameState(overall_confidence=0.9)
    state_a.marker = "A"
    state_b = GameState(overall_confidence=0.9)
    state_b.marker = "B"

    thread_a = threading.Thread(target=shadow.update_state, args=(state_a,), daemon=True)
    thread_a.start()
    assert entered.wait(5.0), "A never started computing"

    shadow.update_state(state_b)
    release.set()
    thread_a.join(5.0)

    assert not thread_a.is_alive()
    assert shadow.last_recommendations
    assert shadow.last_recommendations[0].reason == "B"
    assert shadow.last_explanation.best_action == "B"


# --------------------------------------------------------------- 6. DB refresh
class _GatedDB:
    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()
        self.count_calls = 0
        self.profile_calls = 0

    def get_verified_learning_counts(self):
        self.count_calls += 1
        self.gate.wait(5.0)
        return {"actions": 120, "matches": 4}

    def get_player_profile(self):
        self.profile_calls += 1
        self.gate.wait(5.0)
        return {"merge_aggressiveness": 0.5}


def test_warm_db_read_does_not_block_on_the_periodic_refresh(monkeypatch):
    db = _GatedDB()
    shadow = ShadowAI(database=db)

    # Cold read: nothing cached yet, so this one is allowed to block.
    assert shadow.get_confidence_state() == AIConfidenceState.LEARNING
    assert db.count_calls == 1

    # Expire the TTL and close the gate: the refresh worker will hang on it.
    monkeypatch.setattr(shadow_ai_module, "DB_CACHE_TTL_SEC", 0.0)
    db.gate.clear()

    started = time.monotonic()
    state = shadow.get_confidence_state()
    elapsed = time.monotonic() - started

    # Served from cache immediately instead of waiting for the gated JOIN.
    assert state == AIConfidenceState.LEARNING
    assert elapsed < 1.0
    assert shadow._counts_refreshing is True

    db.gate.set()
    deadline = time.monotonic() + 5.0
    while shadow._counts_refreshing and time.monotonic() < deadline:
        time.sleep(0.01)
    assert shadow._counts_refreshing is False
    assert db.count_calls == 2


def test_profile_version_changes_only_when_the_profile_is_replaced():
    db = _GatedDB()
    shadow = ShadowAI(database=db)

    first, version_a = shadow._profile_snapshot()
    second, version_b = shadow._profile_snapshot()

    assert first == second == {"merge_aggressiveness": 0.5}
    # Second call is a cache hit, so the version must not move.
    assert version_a == version_b


# --------------------------------------------------------------- 7. stable hash
@dataclass
class _Plain:
    value: int


class _AddressOnly:
    def __init__(self):
        self.value = 7


def test_stable_hash_is_deterministic_for_objects_without_a_useful_str():
    a = _AddressOnly()
    b = _AddressOnly()
    # id() differs, so default=str would produce two different hashes.
    assert id(a) != id(b)
    assert ShadowAI._stable_hash({"x": a}) == ShadowAI._stable_hash({"x": b})
    # Dataclasses hash by their fields.
    assert ShadowAI._stable_hash({"x": _Plain(3)}) == ShadowAI._stable_hash(
        {"x": _Plain(3)}
    )
    assert ShadowAI._stable_hash({"x": _Plain(3)}) != ShadowAI._stable_hash(
        {"x": _Plain(4)}
    )


# --------------------------------------------------------------- 8. alternatives
def test_alternatives_do_not_share_the_recommendation_why_list(monkeypatch):
    shadow = ShadowAI()
    state = GameState(overall_confidence=0.9)

    why_best = ["best reason"]
    why_alt = ["alt reason"]
    recs = [
        _rec(PlayerActionType.WAIT, reason="best", why_points=why_best),
        _rec(PlayerActionType.MERGE, source_cell="A1", target_cell="A2", why_points=why_alt),
    ]

    monkeypatch.setattr(
        shadow.recommendation_engine,
        "get_top_recommendations",
        lambda *a, **k: recs,
    )

    _recs, expl = shadow._compute(state, AIConfidenceState.LEARNING, {})

    expl.why_points.append("mutated by consumer")
    expl.alternatives[0]["why"].append("mutated by consumer")

    assert why_best == ["best reason"]
    assert why_alt == ["alt reason"]
