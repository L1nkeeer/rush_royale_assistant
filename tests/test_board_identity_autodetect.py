"""Board identity without a configured nickname.

With `player_name: "auto"` both live boards share the match group id, so the
opponent's nickname from `MatchSignals` is the only reliable discriminator.
"""

from __future__ import annotations

from memory.board_reader import BoardGroup, BoardMemory


def _group(player: str, group_id: int = 7) -> BoardGroup:
    group = BoardGroup(player=player, group_id=group_id)
    group.linked = True
    group.cells = {i: 0x1000 + i for i in range(15)}
    return group


def test_pick_from_excludes_opponent_board_when_no_nickname(monkeypatch):
    bm = BoardMemory()
    own = _group("МойНик")
    opponent = _group("HappyTrees")
    monkeypatch.setattr(bm, "_live_cells", lambda group: 15)

    assert bm._configured_player_name() == ""
    assert bm._pick_from([opponent, own], opponent="HappyTrees") is own
    assert bm._pick_from([own, opponent], opponent="HappyTrees") is own


def test_pick_board_drops_previously_latched_opponent_board(monkeypatch):
    bm = BoardMemory()
    own = _group("МойНик")
    opponent = _group("HappyTrees")
    monkeypatch.setattr(bm, "groups", lambda: [opponent, own])
    monkeypatch.setattr(bm, "_fill_group", lambda group: None)
    monkeypatch.setattr(bm, "_live_cells", lambda group: 15)
    monkeypatch.setattr(bm, "_rescan_due", lambda: False)

    bm._picked = opponent
    assert bm.pick_board(opponent="HappyTrees") is own


def test_configured_nickname_still_selects_own_board(monkeypatch):
    bm = BoardMemory()
    bm.cfg["player_name"] = "МойНик"
    own = _group("МойНик")
    opponent = _group("HappyTrees")
    monkeypatch.setattr(bm, "_live_cells", lambda group: 15)

    assert bm._configured_player_name() == "мойник"
    assert bm._pick_from([opponent, own], opponent="HappyTrees") is own
