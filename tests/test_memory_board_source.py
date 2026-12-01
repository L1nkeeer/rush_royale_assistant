"""Memory board source: mode switching, freshness, honest fallback.

No game process is touched here: the thread is never started, the snapshot is
injected directly, so the test runs anywhere.
"""

import time

import pytest

from app.config import AssistantConfig
from data.database import Database
from game.board import Board
from game.game_state import GameState
from memory.board_reader import MemUnit
from memory.hand import HandSlot, HandSnapshot
from memory.live_source import DAMAGE_STALE_SEC, ENEMY_STALE_SEC, RATE_STALE_SEC, MemoryBoardSource
from memory.signals import MatchSignals, SignalReader


def _source(mode="CV"):
    # mode="CV" keeps the background thread off; the rest is injected below.
    src = MemoryBoardSource(mode="CV")
    src.mode = mode
    return src


def _inject(src, units, age=0.0, state="ready"):
    src._board = MemoryBoardSource._to_board(units)
    src.units = len(units)
    src._stamp = time.monotonic() - age
    src.state = state


def _unit(row, column, type_id="coldmage", rank=2, upgrade=1):
    return MemUnit(row=row, column=column, type_id=type_id, rank=rank, upgrade=upgrade, address=0x1000, slot=0x2000)


def test_cv_mode_never_touches_the_board():
    src = _source("CV")
    _inject(src, [_unit(0, 0)], state="off")
    state = GameState()
    state.board.set_cell(0, "Shaman", rank=3)

    assert src.apply_to(state) is False
    assert state.board.cells[0].unit_type == "Shaman"
    assert src.status()["state"] == "off"
    assert "выкл" in src.status_text()


def test_memory_mode_replaces_the_cv_board():
    src = _source("MEMORY")
    _inject(src, [_unit(1, 2, "priestess", rank=4, upgrade=2)])
    state = GameState()
    state.state_quality.board_quality = 0.4

    assert src.apply_to(state) is True
    cell = state.board.get_cell(1, 2)
    assert cell.unit_type == "Priestess"
    assert (cell.rank, cell.upgrade_level) == (4, 2)
    assert cell.match_method == "memory"
    # exact read: downstream quality gates must not reject it
    assert state.state_quality.board_quality == 1.0
    assert src.status()["effective"] == "memory"


def test_board_copy_is_independent_of_the_reader_snapshot():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    state = GameState()
    src.apply_to(state)
    state.board.cells[0].unit_type = "MUTATED"

    state2 = GameState()
    src.apply_to(state2)
    assert state2.board.cells[0].unit_type == "ColdMage"


def test_stale_snapshot_falls_back_to_cv():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)], age=5.0)
    state = GameState()
    state.board.set_cell(0, "Shaman", rank=3)

    assert src.apply_to(state) is False
    assert state.board.cells[0].unit_type == "Shaman"
    assert src.status()["effective"] == "cv"


def test_fresh_signals_replace_cv_mana_and_wave():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._signals_snapshot = MatchSignals(mana=1337, wave=9, stamp=time.monotonic())
    state = GameState()
    state.mana = 12          # CV guess
    state.wave = 3

    assert src.apply_to(state) is True
    assert state.mana == 1337
    assert state.wave == 9
    assert src.status()["mana"] == 1337
    assert "мана 1337" in src.status_text()


def test_stale_signals_leave_cv_values_alone():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._signals_snapshot = MatchSignals(mana=1337, wave=9, stamp=time.monotonic() - 5.0)
    state = GameState()
    state.mana = 12
    state.wave = 3

    src.apply_to(state)
    assert state.mana == 12
    assert state.wave == 3
    assert src.status()["mana"] is None


def test_signal_snapshot_without_numbers_does_not_clobber_cv():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._signals_snapshot = MatchSignals(mana=None, wave=None, stamp=time.monotonic())
    state = GameState()
    state.mana = 55
    state.wave = 4

    src.apply_to(state)
    assert state.mana == 55
    assert state.wave == 4


def test_fresh_damage_map_reaches_the_state():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0), _unit(0, 1)])
    src._damage = {"A1": 0.0, "A2": 48000.0}
    src._damage_stamp = time.monotonic()
    state = GameState()

    assert src.apply_to(state) is True
    assert state.pawn_damage == {"A1": 0.0, "A2": 48000.0}
    assert src.status()["damage_cells"] == 2
    assert "урон 2 пешек" in src.status_text()


def test_stale_damage_map_is_not_applied():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._damage = {"A1": 48000.0}
    src._damage_stamp = time.monotonic() - (DAMAGE_STALE_SEC + 1.0)
    state = GameState()

    src.apply_to(state)
    assert state.pawn_damage == {}
    assert src.status()["damage_cells"] == 1     # visible in status for debugging


def test_new_match_drops_damage_from_the_previous_one():
    """An empty map must clear the state, not leave another match's numbers."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    state = GameState(pawn_damage={"C5": 999.0})

    src.apply_to(state)
    assert state.pawn_damage == {}


def test_fresh_hand_fills_slugs_cost_and_readiness():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._hand_snapshot = HandSnapshot(
        slots=(HandSlot(index=0, slug="shaman"), HandSlot(index=1, slug="witch")),
        spawn_cost=1090,
        can_spawn=False,
        stamp=time.monotonic(),
    )
    state = GameState()

    assert src.apply_to(state) is True
    assert state.hand_units == ["shaman", "witch"]
    assert state.can_spawn is False
    assert state.summon_cost == 1090
    assert src.status()["spawn_cost"] == 1090
    assert "спавн 1090" in src.status_text()


def test_stale_hand_changes_nothing():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._hand_snapshot = HandSnapshot(
        slots=(HandSlot(index=0, slug="shaman"),),
        spawn_cost=1090,
        can_spawn=True,
        stamp=time.monotonic() - 5.0,
    )
    state = GameState(summon_cost=777)

    src.apply_to(state)
    assert state.hand_units == []
    assert state.can_spawn is None
    assert state.summon_cost == 777


def test_signal_reader_parses_the_first_integer():
    assert SignalReader._first_int("Wave 12") == 12
    assert SignalReader._first_int(".Wave 7") == 7
    assert SignalReader._first_int("1 234") == 1
    assert SignalReader._first_int("") is None


def test_signal_reader_without_a_screen_reads_nothing():
    """No cached screen and no live board -> no scan, no values."""
    reader = SignalReader(ic=object(), player_name="test")
    assert reader.read(board_live=False) is None
    assert reader.status()["screen"] == 0


def test_connecting_source_keeps_cv_board():
    src = _source("AUTO")
    src.state = "connecting"
    state = GameState()
    state.board.set_cell(3, "Witch", rank=2)

    assert src.apply_to(state) is False
    assert state.board.cells[3].unit_type == "Witch"
    assert "подключение" in src.status_text()


def test_to_board_maps_units_to_cells_and_display_names():
    board = MemoryBoardSource._to_board([
        _unit(0, 0, "coldmage", rank=1),
        _unit(2, 4, "witch", rank=5),
        _unit(1, 1, "MageCold", rank=3),
    ])
    assert isinstance(board, Board)
    assert board.get_cell(0, 0).unit_type == "ColdMage"
    assert board.get_cell(2, 4).unit_type == "Witch"
    assert board.get_cell(2, 4).rank == 5
    # word order in the prefab name must not create a second unit
    assert board.get_cell(1, 1).unit_type == "ColdMage"
    assert board.get_cell(0, 1).occupied is False


def test_status_reports_units_and_read_cost():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0), _unit(0, 1)])
    src.read_ms = 4.2
    text = src.status_text()
    assert "2 юнитов" in text and "4.2 мс" in text


def test_read_screen_rejects_a_screen_whose_unity_object_is_gone(monkeypatch):
    """The gate runs before any label is parsed, so a dead wrapper costs 4 reads."""
    reader = SignalReader(ic=object(), player_name="test")
    monkeypatch.setattr("memory.signals.is_live", lambda *a, **k: False)

    # `ic` is a bare object(): reaching the label walk would raise AttributeError.
    assert reader.read_screen(0x1000) is None


def test_config_roundtrip_and_validation(tmp_path):
    cfg = AssistantConfig(board_source="MEMORY", base_dir=tmp_path, data_dir=tmp_path / "data")
    path = tmp_path / "config.json"
    cfg.save(path)
    assert AssistantConfig.load(path).board_source == "MEMORY"

    bad = AssistantConfig(board_source="GODMODE", base_dir=tmp_path, data_dir=tmp_path / "data")
    bad.save(path)
    assert AssistantConfig.load(path).board_source == "MEMORY"


def test_config_default_is_memory():
    assert AssistantConfig().board_source == "MEMORY"


def test_recorder_exposes_and_switches_the_board_source(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from data.recorder import MatchRecorder
    from data.storage import ScreenshotStorage

    cfg = AssistantConfig(board_source="CV", data_dir=tmp_path)
    db = Database(cfg.db_path)
    rec = MatchRecorder(cfg, db, ScreenshotStorage(cfg.screenshots_dir), Mock(), Mock())
    assert rec.board_source.status()["state"] == "off"

    # No real reader thread in a unit test: only the switch has to be wired.
    started = []
    monkeypatch.setattr(rec.board_source, "start", lambda: started.append(True))
    monkeypatch.setattr(rec.board_source, "stop", lambda: None)

    rec.set_board_source_mode("MEMORY")
    assert rec.config.board_source == "MEMORY"
    assert rec.board_source.mode == "MEMORY"
    assert started

    rec.set_board_source_mode("CV")
    assert rec.config.board_source == "CV"
    assert rec.board_source.mode == "CV"
    db.close() if hasattr(db, "close") else None


@pytest.mark.parametrize("mode", ["cv", "CV", " memory ", "Auto"])
def test_set_mode_normalizes(mode, monkeypatch):
    src = MemoryBoardSource(mode="CV")
    # Never start a real reader thread (or a read handle to the game) in tests.
    monkeypatch.setattr(src, "start", lambda: None)
    try:
        src.set_mode(mode)
        assert src.mode in ("CV", "MEMORY", "AUTO")
    finally:
        src.stop()


def test_restart_does_not_revive_the_previous_reader(monkeypatch):
    """stop()+start() must not leave two readers polling the same process.

    The old implementation cleared one shared stop event in start(), so a
    reader still busy with a slow read never saw the stop and kept polling
    forever next to the new thread.
    """
    import threading

    gate = threading.Event()
    reader_threads = set()

    class SlowBoardMemory:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            gate.wait(5.0)

        def read_units(self):
            reader_threads.add(threading.get_ident())
            return [_unit(0, 0)]

    monkeypatch.setattr("memory.board_reader.BoardMemory", SlowBoardMemory)
    src = MemoryBoardSource(mode="CV")
    try:
        src.set_mode("MEMORY")
        time.sleep(0.1)
        src.stop()  # joins for 0.5 s, the reader is still inside connect()
        src.start()
        gate.set()

        deadline = time.time() + 2.0
        while time.time() < deadline and len(reader_threads) < 2:
            time.sleep(0.02)
        time.sleep(0.3)  # give a revived old reader time to poll again
        assert len(reader_threads) == 1
    finally:
        src.stop()


def test_failed_connect_is_retried(monkeypatch):
    """A game started after the app must not leave memory mode dead."""
    import memory.live_source as live

    monkeypatch.setattr(live, "RETRY_AFTER_SEC", 0.02)

    class FlakyBoardMemory:
        attempts = 0

        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            type(self).attempts += 1
            if type(self).attempts == 1:
                raise RuntimeError("process not running")

        def read_units(self):
            return [_unit(0, 0, "witch", rank=3)]

    monkeypatch.setattr("memory.board_reader.BoardMemory", FlakyBoardMemory)
    src = MemoryBoardSource(mode="CV")
    try:
        src.set_mode("MEMORY")
        deadline = time.time() + 2.0
        while time.time() < deadline and src.status()["units"] != 1:
            time.sleep(0.02)
        assert FlakyBoardMemory.attempts >= 2
        assert src.status()["state"] == "ready"
        assert src.status()["units"] == 1
    finally:
        src.stop()

def test_unmaterialised_class_retries_fast_and_does_not_escalate(
    monkeypatch,
):
    """`class not found` is a lazy-metadata state, not an offsets drift.

    il2cpp only creates `Il2CppClass` when the first instance exists, so the
    board class is absent until a match starts.  The doubling backoff reached
    60 s there, and the board appeared 145 s after launch.  Those misses must
    retry at the fixed short delay and leave the exponential state untouched.
    """
    import memory.live_source as live

    monkeypatch.setattr(live, "RETRY_AFTER_SEC", 0.01)
    monkeypatch.setattr(live, "CLASS_MISS_RETRY_SEC", 0.01)

    class LazyBoardMemory:
        attempts = 0

        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            type(self).attempts += 1
            if type(self).attempts <= 4:
                raise RuntimeError("class not found: BoardSlotController")

        def read_units(self):
            return [_unit(0, 0, "witch", rank=3)]

    monkeypatch.setattr("memory.board_reader.BoardMemory", LazyBoardMemory)
    src = MemoryBoardSource(mode="CV")
    try:
        src.set_mode("MEMORY")
        deadline = time.time() + 5.0
        while time.time() < deadline and src.status()["state"] != "ready":
            time.sleep(0.01)
        assert LazyBoardMemory.attempts == 5
        assert src.status()["state"] == "ready"
        assert src.status()["units"] == 1
    finally:
        src.stop()


def test_class_miss_detection_ignores_real_errors():
    """Only the lazy-missing-class message gets the fast path."""
    from memory.live_source import _is_lazy_class_miss

    assert _is_lazy_class_miss("class not found: BoardSlotController")
    assert _is_lazy_class_miss("Class Not Found: PawnController")
    assert not _is_lazy_class_miss("process not running")
    assert not _is_lazy_class_miss("Access is denied")
    assert not _is_lazy_class_miss("")


def test_stop_drops_reader_references():
    """After stop() nothing may still describe the finished match."""
    src = _source("MEMORY")
    src._reader = object()
    src._signals = object()
    src._hand = object()
    src._dps = object()
    _inject(src, [_unit(0, 0)])

    src.stop()

    assert src._reader is None
    assert src._signals is None
    assert src._hand is None
    assert src._dps is None
    assert src._board is None
    assert src.status()["dps"] is None


def test_exact_signals_raise_quality_above_the_merge_confidence_gate():
    """The controller needs >= 65 % confidence and the AI multiplies its score by
    `overall_confidence`.  Leaving mana/wave quality at the CV value (usually 0.0
    once the truthfulness rules stopped crediting unread HUD fields) dropped a
    perfect memory board to 0.55 and silently blocked every merge."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0), _unit(0, 1)])
    src._signals_snapshot = MatchSignals(
        mana=1337, wave=9, wave_total=25, stamp=time.monotonic()
    )
    state = GameState()
    state.game_screen_state = "IN_MATCH"
    state.state_quality.screen_quality = 1.0

    assert src.apply_to(state) is True
    q = state.state_quality
    assert q.mana_quality == 1.0
    assert q.wave_quality == 1.0
    # Everything except upgrade/hero, which the memory reader honestly cannot
    # see: 0.20 + 0.25 + 0.20 + 0.10 + 0.10 + 0.05
    assert 0.85 <= state.overall_confidence <= 0.95
    assert q.quality_grade == "HIGH"


def test_endless_timer_is_applied_and_exposed_in_status():
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._signals_snapshot = MatchSignals(
        mana=100, time_left=".05:42", boss_time=".00:05", stamp=time.monotonic()
    )
    state = GameState()

    assert src.apply_to(state) is True
    assert src.status()["time_left"] == ".05:42"
    assert src.status()["time_left_sec"] == 342.0
    # The round clock reaches the UI tile; the boss countdown reaches the AI.
    assert state.time_left == ".05:42"
    assert state.boss_timer_sec == 5.0


# --------------------------------------------------------------- damage loop
class _TickStop:
    """Stop event that lets the loop run a fixed number of ticks, no sleeping."""

    def __init__(self, ticks: int) -> None:
        self.ticks = ticks
        self.calls = 0
        self.stopped = False

    def is_set(self) -> bool:
        return self.stopped

    def wait(self, _timeout: float) -> bool:
        self.calls += 1
        self.stopped = self.calls >= self.ticks
        return self.stopped


class _TokenSequence:
    def __init__(self, tokens) -> None:
        self.tokens = list(tokens)
        self.index = 0

    @property
    def match_token(self) -> int:
        value = self.tokens[min(self.index, len(self.tokens) - 1)]
        self.index += 1
        return value


class _FakeDps:
    def __init__(self, mapped=None) -> None:
        self.rows = [object()]
        self.mapped = {"A1": 12.5} if mapped is None else mapped
        self.invalidations = 0

    def snapshot(self):
        return self.rows

    def cell_damage(self, units, **kwargs):
        return dict(self.mapped)

    def invalidate(self) -> None:
        self.invalidations += 1


def _unit_address(address=0x10):
    return MemUnit(row=0, column=0, type_id="witch", rank=1, address=address)


def test_damage_loop_drops_the_previous_match_on_a_token_change():
    """Pawn ids can repeat between matches, so old rows must not be reused."""
    src = _source("MEMORY")
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._last_units = [_unit_address()]
    dps = _FakeDps()
    src._dps = dps

    src._damage_loop(_TickStop(2), object(), dps)

    assert dps.invalidations == 1
    assert src._damage == {"A1": 12.5}


def test_damage_loop_rescans_when_no_key_matches_the_board():
    """Rows from a finished match map to nothing: rescan instead of staying empty."""
    src = _source("MEMORY")
    src._signals = _TokenSequence([0x1000])
    src._last_units = [_unit_address()]
    dps = _FakeDps(mapped={})
    src._dps = dps

    src._damage_loop(_TickStop(3), object(), dps)

    assert dps.invalidations == 1
    assert src._damage == {}


# ----------------------------------------------------------- damage rate loop
class _FakeFeed:
    """Scripted stand-in for `memory.damage_feed.PopupFeed`."""

    def __init__(self, rate=250000.0, visible=3, collect_every=True) -> None:
        self.rate_value = rate
        self.visible = visible
        self.collect_every = collect_every
        self.collections = 0
        self.polls = 0
        self.resets = 0

    def needs_collection(self, now=None):
        return self.collect_every

    def collect(self, live_only=True):
        self.collections += 1
        return 0

    def poll(self, now=None):
        self.polls += 1
        return []

    def rate(self, now=None):
        return self.rate_value

    def hits_in_window(self, now=None):
        return 4

    def reset(self):
        self.resets += 1
        self.rate_value = None
        self.visible = 0


def test_rate_loop_publishes_a_board_wide_rate_and_never_touches_pawn_damage():
    """The popup number has no slot: it must not reach `state.pawn_damage`."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._damage = {"A1": 500.0}
    src._damage_stamp = time.monotonic()
    feed = _FakeFeed(rate=274000.0)
    src._feed = feed

    src._rate_loop(_TickStop(2), feed)

    status = src.status()
    assert status["damage_rate"] == pytest.approx(274000.0)
    assert status["damage_rate_hits"] == 4
    assert status["damage"] == {"A1": 500.0}   # untouched
    assert feed.polls >= 1

    state = GameState()
    src.apply_to(state)
    assert state.damage_rate == pytest.approx(274000.0)
    assert state.pawn_damage == {"A1": 500.0}


def test_rate_loop_does_nothing_when_nothing_is_visible():
    """No popup on screen: the rate is unknown, not zero."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    feed = _FakeFeed(rate=None, visible=0)
    src._feed = feed

    src._rate_loop(_TickStop(2), feed)

    assert feed.polls >= 1          # the loop really ran
    assert src.status()["damage_rate"] is None
    assert src.apply_to(GameState()) is True
    assert src.status()["damage_rate"] is None


def test_a_stale_rate_is_reported_as_unknown():
    """A rate from a fight that stopped must not be shown as current output."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._rate = 900000.0
    src._rate_stamp = time.monotonic() - (RATE_STALE_SEC + 1.0)
    src._rate_hits = 7
    state = GameState()

    src.apply_to(state)
    assert state.damage_rate is None
    assert state.damage_rate_hits == 0
    assert src.status()["damage_rate"] is None


def test_rate_loop_stops_for_another_feed_and_on_a_match_change():
    src = _source("MEMORY")
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._feed = object()          # a newer connection is in charge
    stale = _FakeFeed()

    src._rate_loop(_TickStop(5), stale)
    assert stale.polls == 0

    # Same feed, but the match changed: the previous match's window is dropped.
    feed = _FakeFeed()
    src._feed = feed
    src._rate_token = 0x1000
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._rate_loop(_TickStop(2), feed)
    assert feed.resets == 1


def test_stop_forgets_the_feed_and_rate():
    src = _source("MEMORY")
    src._feed = object()
    src._rate = 500000.0
    src._rate_stamp = time.monotonic()
    src._rate_hits = 9
    src._enemies = object()
    src._enemy_hp_total = 2700000.0
    src._enemy_hp_stamp = time.monotonic()
    src._enemy_hp_damage = 600000.0
    _inject(src, [_unit(0, 0)])

    src.stop()

    assert src._feed is None
    assert src._rate is None
    assert src.status()["damage_rate"] is None
    assert src.status()["damage_feed"] is None
    assert src._enemies is None
    assert src._enemy_hp_total is None
    assert src.status()["enemy_hp_total"] is None
    assert src.status()["enemy_hp"] == []
    assert src.status()["enemy_health"] is None


# ------------------------------------------------------------ enemy HP loop
class _FakeSampler:
    """Scripted stand-in for `memory.enemy_health.EnemyHealthSampler`."""

    def __init__(self, total=2700000.0, visible=2, collect_every=True) -> None:
        self.total_value = total
        self.visible = visible
        self.collect_every = collect_every
        self.total_damage = 600000.0
        self.collections = 0
        self.polls = 0
        self.resets = 0

    def needs_collection(self, now=None):
        return self.collect_every

    def collect(self, live_only=True):
        self.collections += 1
        return 0

    def poll(self, now=None):
        self.polls += 1
        return []

    def snapshot(self):
        from types import SimpleNamespace

        if not self.visible or self.total_value is None:
            return []
        hp = self.total_value / self.visible
        return [SimpleNamespace(addr=0x1000 + i, hp=hp, text="900K") for i in range(self.visible)]

    def total_hp(self):
        return self.total_value if self.visible else None

    def reset(self):
        self.resets += 1
        self.total_value = None
        self.visible = 0
        self.total_damage = 0.0

    def status(self):
        return {"visible": self.visible, "total_hp": self.total_value, "total_damage": self.total_damage}


def test_enemy_loop_publishes_hp_and_never_touches_cv_enemy_health():
    """Memory HP is a separate field: the CV `enemy_health` stays untouched."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    sampler = _FakeSampler(total=2700000.0, visible=2)
    src._enemies = sampler

    src._enemy_loop(_TickStop(2), sampler)

    status = src.status()
    assert status["enemy_hp_total"] == pytest.approx(2700000.0)
    assert status["enemy_hp_visible"] == 2
    assert status["enemy_hp_damage"] == pytest.approx(600000.0)
    assert len(status["enemy_hp"]) == 2
    assert sampler.polls >= 1

    state = GameState()
    state.enemy_health = 123.0
    src.apply_to(state)
    assert state.enemy_hp_total == pytest.approx(2700000.0)
    assert state.enemy_hp_visible == 2
    assert state.enemy_hp_damage == pytest.approx(600000.0)
    assert state.enemy_health == 123.0  # CV field untouched


def test_enemy_loop_does_nothing_when_nothing_is_visible():
    """No enemy on screen: the HP total is unknown, not zero."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    sampler = _FakeSampler(total=None, visible=0)
    src._enemies = sampler

    src._enemy_loop(_TickStop(2), sampler)

    assert sampler.polls >= 1
    assert src.status()["enemy_hp_total"] is None
    assert src.status()["enemy_hp_visible"] == 0
    state = GameState()
    assert src.apply_to(state) is True
    assert state.enemy_hp_total is None
    assert state.enemy_hp_visible == 0


def test_a_stale_enemy_total_is_reported_as_unknown():
    """HP from a fight that stopped must not be shown as current."""
    src = _source("MEMORY")
    _inject(src, [_unit(0, 0)])
    src._enemy_hp = [{"addr": 0x1000, "hp": 900000.0, "text": "900K"}]
    src._enemy_hp_total = 900000.0
    src._enemy_hp_stamp = time.monotonic() - (ENEMY_STALE_SEC + 1.0)
    src._enemy_hp_damage = 100000.0
    state = GameState()

    src.apply_to(state)
    assert state.enemy_hp_total is None
    assert state.enemy_hp_visible == 0
    assert state.enemy_hp_damage == 0.0
    assert src.status()["enemy_hp_total"] is None


def test_enemy_loop_stops_for_another_sampler_and_on_a_match_change():
    src = _source("MEMORY")
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._enemies = object()  # a newer connection is in charge
    stale = _FakeSampler()

    src._enemy_loop(_TickStop(5), stale)
    assert stale.polls == 0

    sampler = _FakeSampler()
    src._enemies = sampler
    src._enemy_token = 0x1000
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._enemy_loop(_TickStop(2), sampler)
    assert sampler.resets == 1


def test_memory_board_source_is_active_truthfulness():
    src = _source("MEMORY")
    src._running = True

    # Not ready yet
    assert src.is_active() is False

    # Injected ready board
    _inject(src, [_unit(0, 0), _unit(0, 1)], age=0.1, state="ready")
    assert src.is_active() is True

    # CV mode disables it
    src.mode = "CV"
    assert src.is_active() is False

    # Stale board disables it
    src.mode = "MEMORY"
    _inject(src, [_unit(0, 0)], age=2.0, state="ready")
    assert src.is_active() is False

    # Empty board disables it (not in match)
    _inject(src, [], age=0.1, state="ready")
    assert src.is_active() is False


def test_post_match_empty_board_does_not_leak_stale_dps_or_signals():
    """When memory sees 0 units and state is not IN_MATCH, stale DPS/signals must not leak."""
    src = _source("MEMORY")
    _inject(src, [], age=0.1, state="ready")
    src._rate = 3_600_000.0
    src._rate_stamp = time.monotonic()
    src._rate_hits = 12
    src._signals_snapshot = MatchSignals(
        mana=1500,
        wave=5,
        hero_ready=True,
        stamp=time.monotonic(),
    )
    state = GameState(game_screen_state="UNKNOWN")

    assert src.apply_to(state) is False
    assert state.damage_rate is None
    assert state.mana is None
    assert state.hero_ability_ready is None



def test_is_memory_ready_in_menu_and_skip_cells_zero_copy():
    """In MEMORY mode with 0 units (lobby/menu), is_memory_ready is True so CV skips heavy cells."""
    import numpy as np
    from vision.board_detector import BoardDetector

    src = _source("MEMORY")
    src._running = True
    _inject(src, [], age=0.1, state="ready")
    assert src.is_active() is False
    assert src.is_memory_ready() is True

    # Even stale/error/CV must disable is_memory_ready
    src.mode = "CV"
    assert src.is_memory_ready() is False
    src.mode = "AUTO"
    assert src.is_memory_ready() is False
    src.mode = "MEMORY"
    src.state = "connecting"
    assert src.is_memory_ready() is False

    det = BoardDetector()
    frame = np.zeros((1047, 607, 3), dtype=np.uint8)
    t0 = time.perf_counter()
    st, out_frame = det.process_frame(frame, frame_id=1, skip_cells=True)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert out_frame is frame
    assert dt_ms < 50.0
    assert st.game_screen_state == "UNKNOWN"


def test_aux_loops_skip_heap_sweeps_when_board_empty():
    """With 0 units (lobby/menu), aux loops must not run expensive heap scans, while token resets still run."""
    class _CountingDps(_FakeDps):
        def __init__(self):
            super().__init__()
            self.snapshots = 0

        def snapshot(self):
            self.snapshots += 1
            return super().snapshot()

    src = _source("MEMORY")
    src._running = True
    src._last_units = []
    src.units = 0

    dps = _CountingDps()
    src._dps = dps
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._damage_loop(_TickStop(2), object(), dps)
    assert dps.snapshots == 0
    assert dps.invalidations == 1

    feed = _FakeFeed(collect_every=True)
    src._feed = feed
    src._rate_token = 0x1000
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._rate_loop(_TickStop(2), feed)
    assert feed.collections == 0
    assert feed.resets == 1

    sampler = _FakeSampler(collect_every=True)
    src._enemies = sampler
    src._enemy_token = 0x1000
    src._signals = _TokenSequence([0x1000, 0x2000])
    src._enemy_loop(_TickStop(2), sampler)
    assert sampler.collections == 0
    assert sampler.resets == 1


def test_ai_worker_does_not_hold_state_lock_while_idle():
    """Idle AI worker sleeping on last_stable_state=None must not hold _state_lock across target_interval."""
    import threading
    from types import SimpleNamespace
    from data.recorder import MatchRecorder

    rec = MatchRecorder.__new__(MatchRecorder)
    rec.config = SimpleNamespace(ai_fps=4)  # target_interval = 0.25s
    rec.watchdog = SimpleNamespace(heartbeat=lambda _name: None)
    rec._running = True
    rec._paused = False
    rec._ai_gen = 1
    rec._state_lock = threading.RLock()
    rec.diff_tracker = SimpleNamespace(last_stable_state=None)

    stop_evt = threading.Event()
    t = threading.Thread(target=rec._ai_worker, args=(1, stop_evt), daemon=True)
    t.start()
    try:
        # Give _ai_worker time to enter stop_evt.wait(0.25)
        time.sleep(0.05)
        t0 = time.perf_counter()
        acquired = rec._state_lock.acquire(timeout=0.05)
        wait_sec = time.perf_counter() - t0
        assert acquired is True
        try:
            assert wait_sec < 0.04
        finally:
            rec._state_lock.release()
    finally:
        rec._running = False
        stop_evt.set()
        t.join(timeout=1.0)
