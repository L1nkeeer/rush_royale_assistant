"""AUTO must not skip a tick because the *first* row went stale.

The live 2026-10-30 session showed the bot idle for seconds at a time while
`recommendations[0]` pointed at a pawn that had already been merged away.
Rows 2 and 3 were still legal, but nothing ever looked at them, so the report
was "it thinks and merges very slowly".

These tests pin the selection helper that walks the whole Top-3.  No window,
no recorder, no real controller: a stub answers `can_merge`.
"""

from __future__ import annotations

from types import SimpleNamespace

from ai.recommendation_engine import ActionRecommendation
from game.action import PlayerActionType
from ui.main_window import MainWindow


class _StubController:
    """Answers `can_merge` from a fixed map keyed by (source, target)."""

    def __init__(self, legal):
        self.legal = {(s, t): ok for (s, t), ok in legal.items()}
        self.calls = []

    def can_merge(self, state, recommendation, target_hwnd, ignore_enabled=False):
        key = (recommendation.source_cell, recommendation.target_cell)
        self.calls.append(key)
        ok, reason = self.legal.get(key, (False, "not in test map"))
        return bool(ok), reason


def _merge(src, tgt, unit="inquisitor", conf=90):
    return ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type=unit,
        source_cell=src,
        target_cell=tgt,
        confidence_pct=conf,
    )


def _window(controller):
    """Only the two attributes the helper touches."""
    return SimpleNamespace(auto_controller=controller, latest_game_state=object())


def test_stale_best_row_falls_through_to_the_second_recommendation():
    controller = _StubController(
        {
            ("A1", "B1"): (False, "cell is empty"),
            ("A2", "B2"): (True, "READY"),
        }
    )
    window = _window(controller)

    rec, reason = MainWindow._first_legal_merge(
        window, [_merge("A1", "B1"), _merge("A2", "B2")], 12345
    )

    assert rec is not None
    assert (rec.source_cell, rec.target_cell) == ("A2", "B2")
    assert reason == ""
    assert controller.calls == [("A1", "B1"), ("A2", "B2")]


def test_first_recommendation_wins_when_it_is_still_legal():
    controller = _StubController({("A1", "B1"): (True, "READY"), ("A2", "B2"): (True, "READY")})
    window = _window(controller)

    rec, _reason = MainWindow._first_legal_merge(
        window, [_merge("A1", "B1"), _merge("A2", "B2")], 12345
    )

    assert rec is not None
    assert (rec.source_cell, rec.target_cell) == ("A1", "B1")
    # No second validation: the loop returns immediately.
    assert controller.calls == [("A1", "B1")]


def test_nothing_legal_reports_the_first_reason():
    controller = _StubController(
        {
            ("A1", "B1"): (False, "cell is empty"),
            ("A2", "B2"): (False, "ranks differ (3 vs 4)"),
        }
    )
    window = _window(controller)

    rec, reason = MainWindow._first_legal_merge(
        window, [_merge("A1", "B1"), _merge("A2", "B2")], 12345
    )

    assert rec is None
    # The reason for the *best* row is the useful one for the log.
    assert reason == "cell is empty"


def test_rows_without_both_cells_are_skipped_without_a_validation_call():
    controller = _StubController({("A2", "B2"): (True, "READY")})
    window = _window(controller)

    rec, _reason = MainWindow._first_legal_merge(
        window,
        [_merge(None, "B1"), _merge("A1", None), _merge("A2", "B2")],
        12345,
    )

    assert rec is not None
    assert controller.calls == [("A2", "B2")]


def test_is_merge_rec_accepts_enums_and_plain_strings():
    assert MainWindow._is_merge_rec(_merge("A1", "B1")) is True
    assert MainWindow._is_merge_rec(SimpleNamespace(action_type="MERGE")) is True
    assert MainWindow._is_merge_rec(SimpleNamespace(action_type="SUMMON")) is False
    assert MainWindow._is_merge_rec(SimpleNamespace(action_type=PlayerActionType.SUMMON)) is False
    assert MainWindow._is_merge_rec(SimpleNamespace(action_type=None)) is False