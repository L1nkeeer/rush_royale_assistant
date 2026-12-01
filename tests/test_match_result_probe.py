"""Regression tests: game-over latch fields and the recorder result probe.

The game's own game-over banner (GameScreen._gameOver) is active for only
the last seconds of a match.  memory/signals.py reads it into
MatchSignals.game_over, the memory source latches it and exposes
status()["match_over"], and MatchRecorder.stop_recording() probes that
latch so a UI STOP writes a labeled result instead of UNKNOWN.
"""

from __future__ import annotations

from types import SimpleNamespace

from data.recorder import MatchRecorder
from game.game_state import GameState
from memory.signals import MatchSignals


def _recorder_with(board_source: object) -> MatchRecorder:
    # __new__ skips the heavy constructor: the probe only needs board_source.
    rec = MatchRecorder.__new__(MatchRecorder)
    rec.board_source = board_source
    return rec


def test_game_state_has_match_over_default_false():
    state = GameState()
    assert state.match_over is False


def test_match_signals_carries_game_over():
    assert MatchSignals(game_over=True).game_over is True
    assert MatchSignals().game_over is None


def test_probe_unknown_without_status():
    rec = _recorder_with(SimpleNamespace())  # no status attr
    assert rec.detect_match_result() == "UNKNOWN"


def test_probe_labels_match_over_from_latch():
    rec = _recorder_with(SimpleNamespace(status=lambda: {"match_over": True}))
    assert rec.detect_match_result() == "MATCH_OVER"


def test_probe_unknown_when_not_latched():
    rec = _recorder_with(SimpleNamespace(status=lambda: {}))
    assert rec.detect_match_result() == "UNKNOWN"


def test_probe_survives_status_error():
    def boom() -> dict:
        raise RuntimeError("status failed")

    rec = _recorder_with(SimpleNamespace(status=boom))
    assert rec.detect_match_result() == "UNKNOWN"
