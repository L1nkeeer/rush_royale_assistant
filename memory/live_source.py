"""Live memory board source for the assistant pipeline.

The reader itself (`memory/board_reader.py`) is synchronous and occasionally
pays for a heap scan (up to ~3 s).  The vision worker must never wait for that,
so the read runs in its own thread here and the vision worker only copies the
latest snapshot.

Modes:

    CV      - memory is not touched at all (default)
    MEMORY  - board comes from memory when the reader is ready; otherwise the
              CV board is kept and the status says "fallback", never faking it
    AUTO    - memory is used whenever it is ready, CV otherwise

Nothing here writes to the game process; the handle is opened read-only by
`memory/winmem.py`.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

from game.board import Board
from memory.board_source import display_name
from memory.signals import MatchSignals, SignalReader

try:
    import rr_core as _rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core as _rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _rr_core = None
        _HAVE_RR_CORE = False

logger = logging.getLogger(__name__)

MODES = ("CV", "MEMORY", "AUTO")
STALE_AFTER_SEC = 1.5
# While a metadata sweep runs, the board is polled at this rate instead of
# `memory_poll_hz`.  The sweep is Python-heavy; at 20 Hz it took 55 s instead of
# 10 s, which delayed mana/hand by almost a minute after entering a match.
DISCOVERY_POLL_SEC = 0.25
# Per-pawn damage comes from a statistics object that the game updates a few
# times per second.  The value survives a little longer than the board because
# the sweep that finds it is the expensive part, but a map from the previous
# match must never be applied: it would point at cells that now hold other
# pawns.
DAMAGE_STALE_SEC = 5.0
# The popup feed measures a board-wide damage *rate*, not per-pawn damage: the
# floating number carries no slot.  Its own window is short (5 s), so a rate
# older than this belongs to a finished fight and is reported as unknown.
RATE_STALE_SEC = 3.0
# Poll cadence of the popup feed.  20 Hz is enough to see every drawn number
# (popups live for ~1 s) and costs ~30 pointer reads per tick.
RATE_POLL_SEC = 0.05
# Enemy HP labels change only when a hit lands, so 5 Hz is plenty and costs
# one string read per visible enemy.  A total older than this belongs to a
# finished fight and is reported as unknown, never as current HP.
ENEMY_POLL_SEC = 0.2
ENEMY_STALE_SEC = 3.0
# A missing game process is retried instead of disabling memory mode for the
# rest of the session; the delay doubles up to RETRY_MAX_SEC for a real
# offsets/access problem so the heap is not rescanned in a tight loop.
RETRY_AFTER_SEC = 5.0
RETRY_MAX_SEC = 60.0
# A class that is not in the metadata yet is NOT an offsets drift: il2cpp
# materialises `Il2CppClass` lazily, so `BoardSlotController` only appears once
# the first board slot exists, i.e. when a match starts.  The assistant usually
# starts before that.  Backing off to 60 s there made the board appear 145 s
# after launch (4 failed attempts, 22:14..22:16).  These misses retry at a
# fixed short delay instead, because the wait is bounded by the match, not by
# a real error — and one attempt already costs ~20 s of sweeping.
CLASS_MISS_RETRY_SEC = 10.0


def _is_lazy_class_miss(message: str) -> bool:
    """True when the only problem is a class that is not materialised yet."""
    return "class not found" in (message or "").lower()


class MemoryBoardSource:
    """Background reader with an honest status for the DEBUG panel."""

    def __init__(self, mode: str = "CV", offsets_path=None, poll_hz: float = 10.0):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._reader: Any = None
        self._offsets_path = offsets_path
        self._poll_interval = 1.0 / max(1.0, float(poll_hz))

        self.mode = "CV"
        self.state = "off"  # off | connecting | ready | error
        self.error = ""
        self._running = False
        self.units = 0
        self.read_ms = 0.0
        self._board: Optional[Board] = None
        self._stamp = 0.0
        self._reads = 0
        self._last_effective = "cv"
        self._signals: Optional[SignalReader] = None
        self._signals_snapshot: Optional[MatchSignals] = None
        # Latched game-over banner (see the read loop); reset by set_match_hint.
        self._match_over_latched = False
        self._dps = None
        self._damage: Dict[str, float] = {}
        self._damage_stamp = 0.0
        # Board-wide damage rate from the floating numbers (memory/damage_feed).
        # Kept apart from `_damage` on purpose: that map is per pawn and feeds
        # merge scoring, this is one number for the whole board and must never
        # be spread over cells.
        self._feed = None
        self._rate: Optional[float] = None
        self._rate_stamp = 0.0
        self._rate_hits = 0
        self._rate_token = 0
        # Enemy HP from the enemies' own labels (memory/enemy_health).
        # Kept apart from `damage_rate` and from the CV `enemy_health` value:
        # this is a per-enemy snapshot plus a guarded drop total.
        self._enemies = None
        self._enemy_hp: list = []
        self._enemy_hp_total: Optional[float] = None
        self._enemy_hp_stamp = 0.0
        self._enemy_hp_damage = 0.0
        self._enemy_token = 0
        self._last_units: list = []
        self._hand = None
        self._hand_snapshot = None
        self._match_hint_live: bool = False
        self._hub = _rr_core.TelemetryHub() if (_HAVE_RR_CORE and hasattr(_rr_core, "TelemetryHub")) else None
        self._det_cache_board_id: Optional[int] = None
        self._det_cache_rows: tuple = ()

        self.set_mode(mode)

    def set_match_hint(self, live: bool) -> None:
        """Signals whether CV saw a live in-match HUD (e.g. before first unit summon)."""
        self._match_hint_live = bool(live)
        if live:
            # A new match's HUD erases the previous game-over latch so the
            # recorder labels THIS match's result, not the last one's.
            with self._lock:
                self._match_over_latched = False

    # ------------------------------------------------------------------ mode
    def set_mode(self, mode: str) -> None:
        wanted = str(mode or "CV").strip().upper()
        if wanted not in MODES:
            wanted = "CV"
        with self._lock:
            self.mode = wanted
        if wanted == "CV":
            self.stop()
        else:
            self.start()

    # ----------------------------------------------------------------- thread
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        # Each run gets its own stop event.  A single shared event used to be
        # cleared by start() while the previous thread was still inside a slow
        # read, which revived it: two readers polled the game forever and
        # stop() only ever joined the newest one.
        stop_evt = threading.Event()
        self._stop = stop_evt
        with self._lock:
            self.state = "connecting"
            self.error = ""
        self._thread = threading.Thread(
            target=self._run, args=(stop_evt,), name="memory-board", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)
        self._thread = None
        reader = None
        with self._lock:
            reader = self._reader
            self._running = False
            self.state = "off"
            self._board = None
            self.units = 0
            self._last_effective = "cv"
            self._signals_snapshot = None
            self._damage = {}
            self._damage_stamp = 0.0
            self._feed = None
            self._rate = None
            self._rate_stamp = 0.0
            self._rate_hits = 0
            self._rate_token = 0
            self._enemies = None
            self._enemy_hp = []
            self._enemy_hp_total = None
            self._enemy_hp_stamp = 0.0
            self._enemy_hp_damage = 0.0
            self._enemy_token = 0
            self._last_units = []
            self._hand_snapshot = None
            # A stopped source must not keep handing out the old reader: a new
            # start() would build a second one while `status()`/`_discovering()`
            # still described the dead match.  The thread's own `finally` closes
            # the process handle; if it already exited, close it here.
            self._reader = None
            self._signals = None
            self._hand = None
            self._dps = None
        if thread is None or not thread.is_alive():
            self._close_reader(reader)

    # ------------------------------------------------------------------- loop
    def _run(self, stop_evt: threading.Event) -> None:
        my_thread = threading.current_thread()
        with self._lock:
            self._running = True
        # The game may start after the assistant (or restart mid-session), so a
        # failed connect is retried with backoff instead of leaving the feature
        # dead until the user toggles the mode by hand.
        retry_delay = RETRY_AFTER_SEC
        try:
            while not stop_evt.is_set():
                reader = None
                try:
                    try:
                        from memory.board_reader import BoardMemory

                        reader = BoardMemory(self._offsets_path) if self._offsets_path else BoardMemory()
                        with self._lock:
                            self.state = "connecting"
                        started = time.perf_counter()
                        reader.connect()  # 12-23 s: class discovery + cache warm-up
                        logger.info("memory board reader connected in %.1f s", time.perf_counter() - started)
                        if stop_evt.is_set():
                            return
                        with self._lock:
                            self._reader = reader
                            self.state = "ready"
                        cfg = getattr(reader, "cfg", None) or {}
                        # Mana/wave/timer live on `GameScreen`, which has to be found
                        # with one heap scan per match — done on its own thread, so a
                        # 7-14 s scan never stalls the board polling loop.
                        self._signals = None
                        try:
                            self._signals = SignalReader(
                                reader.ic,
                                cfg=cfg,
                                player_name=str((cfg or {}).get("player_name") or ""),
                            )
                        except Exception:  # a bare test double has no il2cpp handle
                            logger.debug("match signals unavailable", exc_info=True)
                        # Per-pawn damage.  Reading the cached statistics object is
                        # cheap, but the sweep that *finds* it costs ~2 s, so the
                        # whole thing runs on its own thread and the board loop only
                        # copies the last mapped result.
                        self._dps = None
                        try:
                            from memory.dps import DamageStats

                            self._dps = DamageStats(reader.ic, cfg=cfg)
                            threading.Thread(
                                target=self._damage_loop,
                                args=(stop_evt, reader, self._dps),
                                name="match-damage",
                                daemon=True,
                            ).start()
                        except Exception:
                            logger.debug("damage stats unavailable", exc_info=True)
                        # Board-wide damage rate from the floating numbers.
                        self._feed = None
                        if bool((cfg or {}).get("enable_damage_feed", True)):
                            try:
                                from memory.damage_feed import PopupFeed

                                self._feed = PopupFeed(reader.ic, cfg=cfg)
                                threading.Thread(
                                    target=self._rate_loop,
                                    args=(stop_evt, self._feed),
                                    name="match-damage-rate",
                                    daemon=True,
                                ).start()
                            except Exception:
                                logger.debug("damage popup feed unavailable", exc_info=True)
                        # Enemy HP from the enemies' own labels.  Disabled by default:
                        # the pool sweep is multi-threaded and locks process memory regions.
                        self._enemies = None
                        if bool((cfg or {}).get("enable_enemy_health", False)):
                            try:
                                from memory.enemy_health import EnemyHealthSampler

                                self._enemies = EnemyHealthSampler(reader.ic, cfg=cfg)
                                threading.Thread(
                                    target=self._enemy_loop,
                                    args=(stop_evt, self._enemies),
                                    name="match-enemy-hp",
                                    daemon=True,
                                ).start()
                            except Exception:
                                logger.debug("enemy health sampler unavailable", exc_info=True)
                        # Hand + spawn cost: the hand icons are read once per match
                        # (background discovery), a warm read is ~20 pointer reads.
                        self._hand = None
                        try:
                            from memory.hand import HandReader

                            self._hand = HandReader(
                                reader.ic,
                                cfg=cfg,
                                player_name=str((cfg or {}).get("player_name") or ""),
                                deck_units=(cfg or {}).get("deck_units"),
                            )
                        except Exception:
                            logger.debug("hand reader unavailable", exc_info=True)
                        retry_delay = RETRY_AFTER_SEC
                    except Exception as exc:  # game closed, offsets drifted, access denied
                        message = str(exc)
                        logger.info("memory board reader unavailable: %s", message)
                        with self._lock:
                            self.state = "error"
                            self.error = message
                        # A class that is not materialised yet must not escalate to
                        # the 60 s backoff: the user is most likely still in a menu
                        # and the board appears within seconds of entering a match.
                        # The fixed delay replaces the doubling on purpose.
                        if _is_lazy_class_miss(message):
                            if stop_evt.wait(CLASS_MISS_RETRY_SEC):
                                return
                            continue
                        if stop_evt.wait(retry_delay):
                            return
                        retry_delay = min(retry_delay * 2.0, RETRY_MAX_SEC)
                        continue

                    reconnect = False
                    while not stop_evt.is_set():
                        with self._lock:
                            if self.mode == "CV":
                                return
                        t0 = time.perf_counter()
                        try:
                            active_opp = ""
                            with self._lock:
                                if self._signals_snapshot and self._signals_snapshot.opponent:
                                    active_opp = self._signals_snapshot.opponent
                            try:
                                units = reader.read_units(opponent=active_opp)
                            except TypeError:
                                units = reader.read_units()
                            # The board must use the same grid as offsets.json:
                            # Board() defaults to 3x5, so a 4-row board silently
                            # dropped its last row (set_cell ignores bad indexes).
                            cfg = getattr(reader, "cfg", None) or {}
                            board = self._to_board(
                                units,
                                rows=int(cfg.get("grid_rows", 3) or 3),
                                cols=int(cfg.get("grid_cols", 5) or 5),
                            )
                            elapsed = (time.perf_counter() - t0) * 1000.0
                            if stop_evt.is_set():
                                return
                            board_live = bool(units) or bool(self._match_hint_live)
                            # Non-blocking: reads the cached GameScreen, kicks off a
                            # background scan when the board is live and it has none.
                            signals = None
                            if self._signals is not None:
                                try:
                                    signals = self._signals.read(board_live=board_live)
                                except Exception:
                                    logger.debug("match signals read failed", exc_info=True)
                            hand = None
                            if self._hand is not None:
                                try:
                                    # One sweep at a time: the hand scan starts only
                                    # after the GameScreen scan finishes, otherwise
                                    # the two 8 GB walks slow each other down.
                                    signals_busy = bool(
                                        self._signals
                                        and (
                                            self._signals.is_discovering()
                                            if hasattr(self._signals, "is_discovering")
                                            else self._signals.status().get("discovering")
                                        )
                                    )
                                    hand = self._hand.read(
                                        board_live=board_live and not signals_busy
                                    )
                                except Exception:
                                    logger.debug("hand read failed", exc_info=True)
                            with self._lock:
                                self._board = board
                                self.units = len(units)
                                self._last_units = list(units)
                                self.read_ms = elapsed
                                self._stamp = time.monotonic()
                                self._reads += 1
                                self.state = "ready"
                                self.error = ""
                                if signals is not None:
                                    self._signals_snapshot = signals
                                    # The game-over banner is active for only
                                    # the last seconds of a match; latch it so
                                    # the recorder can label the result after
                                    # the GameScreen is gone.
                                    if signals.game_over:
                                        self._match_over_latched = True
                                elif not units and not self._match_hint_live:
                                    # Match ended / board empty and GameScreen gone: drop stale
                                    # match-end signals, DPS, and hand so post-match screens
                                    # never display phantom stats from the finished battle.
                                    self._signals_snapshot = None
                                    self._hand_snapshot = None
                                    self._rate = None
                                    self._rate_stamp = 0.0
                                    self._rate_hits = 0
                                    self._enemy_hp = []
                                    self._enemy_hp_total = None
                                    self._enemy_hp_stamp = 0.0
                                    self._enemy_hp_damage = 0.0
                                if hand is not None:
                                    self._hand_snapshot = hand
                            if self._hub is not None:
                                try:
                                    snap_sig = signals
                                    snap_hand = hand
                                    cells_pack = [
                                        (
                                            c.unit_type if c.occupied else "",
                                            int(c.rank),
                                            int(c.upgrade_level),
                                            float(c.confidence),
                                            bool(getattr(c, "rank_known", True)),
                                            bool(c.occupied),
                                        )
                                        for c in board.cells
                                    ]
                                    self._hub.publish_snapshot(
                                        self.mode,
                                        "ready",
                                        "",
                                        "memory" if units else "cv",
                                        board.rows,
                                        board.cols,
                                        float(elapsed),
                                        int(self._reads),
                                        float(self._stamp),
                                        cells_pack,
                                        snap_sig.mana if snap_sig is not None else None,
                                        snap_sig.wave if snap_sig is not None else None,
                                        snap_sig.boss if snap_sig is not None else None,
                                        list(snap_hand.unit_slugs()) if snap_hand is not None else None,
                                        snap_hand.can_spawn if snap_hand is not None else None,
                                        snap_hand.spawn_cost if snap_hand is not None else None,
                                    )
                                except Exception:
                                    pass
                        except Exception as exc:  # process died mid-match
                            logger.debug("memory board read failed: %s", exc)
                            if stop_evt.is_set():
                                return
                            with self._lock:
                                self.state = "error"
                                self.error = str(exc)
                            reconnect = True
                            break
                        # A metadata sweep (GameScreen, hand) is pure Python+numpy
                        # over gigabytes of regions; polling at 20 Hz starves it and
                        # a 10 s scan turns into a minute.  Slow the loop down while a
                        # discovery runs, then go back to the normal rate.
                        wait = self._poll_interval
                        if self._discovering():
                            wait = max(wait, DISCOVERY_POLL_SEC)
                        stop_evt.wait(wait)
                    if not reconnect:
                        return
                    if stop_evt.wait(RETRY_AFTER_SEC):
                        return
                finally:
                    # Each reconnect opens a new read handle; without this the old
                    # OpenProcess handle stayed open until the app exited.
                    #
                    # Only tear down *this* run's readers: `stop()` joins the board
                    # thread for 0.5 s, far less than a 10-20 s discovery, so the
                    # old thread can reach this block after a new run has already
                    # installed its signals/hand/damage.  Wiping them here made the
                    # new board loop publish a board with frozen mana, no hand and a
                    # dead damage thread until the next mode toggle.
                    with self._lock:
                        if self._reader is reader:
                            self._reader = None
                            self._signals = None
                            self._signals_snapshot = None
                            self._dps = None
                            self._damage = {}
                            self._damage_stamp = 0.0
                            self._feed = None
                            self._rate = None
                            self._rate_stamp = 0.0
                            self._rate_hits = 0
                            self._rate_token = 0
                            self._enemies = None
                            self._enemy_hp = []
                            self._enemy_hp_total = None
                            self._enemy_hp_stamp = 0.0
                            self._enemy_hp_damage = 0.0
                            self._enemy_token = 0
                            self._hand = None
                            self._hand_snapshot = None
                    self._close_reader(reader)
        finally:
            with self._lock:
                if self._thread is my_thread or self._thread is None:
                    self._running = False

    def _discovering(self) -> bool:
        """True while a heap sweep for a match anchor is running."""
        for reader in (self._signals, self._hand):
            if reader is None:
                continue
            try:
                if hasattr(reader, "is_discovering"):
                    if reader.is_discovering():
                        return True
                elif reader.status().get("discovering"):
                    return True
            except Exception:
                continue
        return False

    def _damage_loop(self, stop_evt: threading.Event, reader, dps) -> None:
        """Keep `self._damage` (cell -> damage) fresh, off the board thread.

        `dps.snapshot()` may sweep the heap (~2 s) when the statistics object is
        unknown or the match changed, so it must not run inside the 20 Hz loop.
        The key field is resolved from the live board; rows whose key has no live
        pawn are dropped, so a merged-away pawn cannot leave damage behind.
        """
        klass = getattr(reader, "_unit_klass", None)
        prefer = (getattr(reader, "_unit_fields", None) or {}).get("type")
        last_token = 0
        misses = 0
        empty_since: Optional[float] = None
        empty_reset = False
        while not stop_evt.is_set():
            if self._dps is not dps:
                return
            try:
                # Never compete with a match-anchor sweep: one heap scan at a
                # time keeps the board loop responsive.
                if self._discovering():
                    stop_evt.wait(1.0)
                    continue
                # A new `GameScreen` means a new match: the cached statistics
                # object belongs to the previous one and must not be mapped
                # onto the new board (pawn ids can repeat between matches).
                # The token lives on the signals reader, not on the board one.
                with self._lock:
                    signals = self._signals
                token = int(getattr(signals, "match_token", 0) or 0) if signals is not None else 0
                if token and last_token and token != last_token:
                    logger.info("damage stats: match changed, rescanning")
                    dps.invalidate()
                    misses = 0
                if token:
                    last_token = token
                with self._lock:
                    has_board = bool(self.units > 0 or self._last_units)
                if not has_board:
                    now = time.monotonic()
                    if empty_since is None:
                        empty_since = now
                    with self._lock:
                        self._damage = {}
                        self._damage_stamp = 0.0
                    if (now - empty_since) > 5.0 and not empty_reset:
                        dps.invalidate()
                        empty_reset = True
                    stop_evt.wait(1.0)
                    continue
                rows = dps.snapshot()
                if rows:
                    with self._lock:
                        units = list(self._last_units)
                    if units:
                        empty_since = None
                        empty_reset = False
                        # The key field is resolved from the live board (HZHB
                        # turned out to be shared), then cached per statistics
                        # object by `cell_damage`.
                        mapped = dps.cell_damage(units, klass=klass, prefer=prefer)
                        if mapped:
                            misses = 0
                            with self._lock:
                                self._damage = mapped
                                self._damage_stamp = time.monotonic()
                        else:
                            # Rows exist but none of their keys matches a live
                            # pawn: the object is from another match.  Rescan
                            # instead of publishing an empty map forever.
                            misses += 1
                            if misses >= 3:
                                logger.info("damage stats: no key matches the board, rescanning")
                                dps.invalidate()
                                misses = 0
                    else:
                        # Board empty: the match is over (or still loading).
                        # Drop the old map at once and the cached object after
                        # a few seconds, so the next match starts from a scan.
                        now = time.monotonic()
                        if empty_since is None:
                            empty_since = now
                        with self._lock:
                            self._damage = {}
                            self._damage_stamp = 0.0
                        if (now - empty_since) > 5.0 and not empty_reset:
                            # One reset per empty period; the scan backoff then
                            # keeps an idle client from sweeping the heap.
                            dps.invalidate()
                            empty_reset = True
                else:
                    # No rows: between matches or before the first attack.
                    # Expire an old map instead of showing a previous match.
                    misses = 0
                    empty_since = None
                    with self._lock:
                        if (time.monotonic() - self._damage_stamp) > DAMAGE_STALE_SEC:
                            self._damage = {}
            except Exception:
                logger.debug("damage stats read failed", exc_info=True)
            stop_evt.wait(1.0)

    def _rate_loop(self, stop_evt: threading.Event, feed) -> None:
        """Keep the board-wide damage rate from the floating numbers fresh.

        This is deliberately **not** `state.pawn_damage`: a popup has no slot
        field, so its number cannot be attributed to a cell.  Spreading one
        board-wide rate over the cells would make merge scoring confidently
        wrong, so the result goes out as a separate field (`damage_rate`) and
        only while it is fresh.

        Runs at `RATE_POLL_SEC` while popups exist.  The pool sweep (~6 s) is
        gated: it only runs when the list is empty, when it is `REFRESH_SEC` old,
        or after a failed lookup - and never while a match-anchor sweep is using
        the same heap lock.
        """
        while not stop_evt.is_set():
            if self._feed is not feed:
                return
            try:
                # The stats loop can invalidate on a match change; a rate from
                # the previous match must not be published either.  Both loops
                # run per connection, so a token change means "start over".
                with self._lock:
                    signals = self._signals
                token = int(getattr(signals, "match_token", 0) or 0) if signals is not None else 0
                if token and getattr(self, "_rate_token", 0) and token != self._rate_token:
                    logger.info("damage rate: match changed, restarting the popup feed")
                    feed.reset()
                    with self._lock:
                        self._rate = None
                        self._rate_stamp = 0.0
                        self._rate_hits = 0
                if token:
                    self._rate_token = token
                with self._lock:
                    has_board = bool(self.units > 0 or self._last_units)
                now = time.monotonic()
                if has_board and feed.needs_collection(now):
                    # Never compete with a board/anchor sweep for the heap lock:
                    # one 8 GB pass at a time keeps the board loop responsive.
                    if self._discovering():
                        stop_evt.wait(0.5)
                        continue
                    added = feed.collect()
                    if added:
                        logger.info("damage rate: +%d popup(s) from rescan", added)
                feed.poll(now)
                # A rate is only meaningful while the popups are still being
                # read: once nothing is visible any more (match over, pool
                # emptied) the last number must not be published as current.
                value = feed.rate(now) if feed.visible else None
                with self._lock:
                    if value is not None:
                        self._rate = value
                        self._rate_stamp = now
                        self._rate_hits = feed.hits_in_window(now)
                    elif (now - self._rate_stamp) > RATE_STALE_SEC:
                        self._rate = None
                        self._rate_stamp = 0.0
                        self._rate_hits = 0
            except Exception:
                logger.debug("damage rate read failed", exc_info=True)
            # No popups at all means the classes are not registered (menu or
            # pre-first-hit): the feed asks for a quick retry only until its
            # backoff grows, so this wait stays short without spinning.
            stop_evt.wait(RATE_POLL_SEC)

    def _enemy_loop(self, stop_evt: threading.Event, sampler) -> None:
        """Keep the per-enemy HP snapshot and guarded drop total fresh.

        This is deliberately **not** `state.enemy_health`: that field is the
        CV track estimate.  The sampler result goes out as separate fields
        (`enemy_hp_total` / `enemy_hp_damage`) and only while it is fresh.

        Runs at `ENEMY_POLL_SEC`.  The pool sweep is gated the same way as
        the popup feed's: never while a match-anchor sweep is using the
        same heap lock.
        """
        while not stop_evt.is_set():
            if self._enemies is not sampler:
                return
            try:
                with self._lock:
                    signals = self._signals
                token = int(getattr(signals, "match_token", 0) or 0) if signals is not None else 0
                if token and getattr(self, "_enemy_token", 0) and token != self._enemy_token:
                    logger.info("enemy health: match changed, restarting the sampler")
                    sampler.reset()
                    with self._lock:
                        self._enemy_hp = []
                        self._enemy_hp_total = None
                        self._enemy_hp_stamp = 0.0
                        self._enemy_hp_damage = 0.0
                if token:
                    self._enemy_token = token
                with self._lock:
                    has_board = bool(self.units > 0 or self._last_units)
                now = time.monotonic()
                if has_board and sampler.needs_collection(now):
                    if self._discovering():
                        stop_evt.wait(0.5)
                        continue
                    added = sampler.collect()
                    if added:
                        logger.info("enemy health: +%d enemy(ies) from rescan", added)
                sampler.poll(now)
                rows = sampler.snapshot() if sampler.visible else []
                total = sampler.total_hp() if sampler.visible else None
                with self._lock:
                    if total is not None:
                        self._enemy_hp = [{"addr": row.addr, "hp": row.hp, "text": row.text} for row in rows]
                        self._enemy_hp_total = total
                        self._enemy_hp_stamp = now
                        self._enemy_hp_damage = sampler.total_damage
                    elif (now - self._enemy_hp_stamp) > ENEMY_STALE_SEC:
                        self._enemy_hp = []
                        self._enemy_hp_total = None
                        self._enemy_hp_stamp = 0.0
                        self._enemy_hp_damage = 0.0
            except Exception:
                logger.debug("enemy health read failed", exc_info=True)
            stop_evt.wait(ENEMY_POLL_SEC)

    @staticmethod
    def _close_reader(reader) -> None:
        proc = getattr(reader, "proc", None) if reader is not None else None
        if proc is None:
            return
        try:
            proc.close()
        except Exception:
            logger.debug("failed to close memory reader handle", exc_info=True)

    @staticmethod
    def _to_board(units, rows: int = 3, cols: int = 5) -> Board:
        board = Board(rows=max(1, int(rows)), cols=max(1, int(cols)))
        for unit in units:
            idx = unit.row * board.cols + unit.column
            board.set_cell(
                idx,
                display_name(unit.type_id),
                rank=max(1, min(7, int(unit.rank))),
                confidence=1.0 if getattr(unit, "rank_known", True) else 0.5,
                upgrade_level=max(1, int(unit.upgrade)),
            )
            board.cells[idx].match_method = "memory"
            board.cells[idx].rank_known = bool(getattr(unit, "rank_known", True))
        return board

    # ------------------------------------------------------------------ access
    def is_memory_ready(self) -> bool:
        """True when memory mode is explicitly selected and connected/ready (even in menu with 0 units)."""
        if not self._running:
            return False
        with self._lock:
            return self.mode == "MEMORY" and self.state == "ready"

    def is_active(self) -> bool:
        """True when the memory source has a fresh, valid board ready right now."""
        if not self._running:
            return False
        with self._lock:
            if self.mode == "CV" or self.state != "ready" or self._board is None:
                return False
            if self.units <= 0:
                return False
            return (time.monotonic() - self._stamp) <= STALE_AFTER_SEC

    def read_fast_slice(self):
        """Wait-free atomic telemetry slice from Rust TelemetryHub (sub-0.1ms)."""
        if self._hub is not None:
            return self._hub.read_board_slice()
        return None

    @staticmethod
    def _clone_board(board: Board) -> Board:
        clone = Board(rows=board.rows, cols=board.cols)
        src_cells = board.cells
        dst_cells = clone.cells
        for idx, cell in enumerate(src_cells):
            if idx >= len(dst_cells):
                break
            if cell.occupied:
                d = dst_cells[idx]
                d.unit_type = cell.unit_type
                d.rank = cell.rank
                d.confidence = cell.confidence
                d.upgrade_level = cell.upgrade_level
                d.occupied = True
                d.match_method = cell.match_method
                d.rank_known = bool(getattr(cell, "rank_known", True))
        return clone

    def latest(self) -> Optional[Board]:
        """Fresh board copy, or None when memory cannot be trusted right now."""
        now = time.monotonic()
        with self._lock:
            if self.mode == "CV" or self.state != "ready" or self._board is None:
                return None
            # An empty read means "no live board" (menu, loading, match over).
            # Replacing a CV board with it would silently wipe real cells.
            if self.units <= 0:
                return None
            if (now - self._stamp) > STALE_AFTER_SEC:
                return None
            board = self._board
        return self._clone_board(board)

    def apply_to(self, state) -> bool:
        """Replace the CV board with the memory board when it is usable."""
        now = time.monotonic()
        state_gs = str(getattr(state, "game_screen_state", "") or "").upper()
        with self._lock:
            if self.mode == "CV":
                self._last_effective = "cv"
                return False
            src_board = None
            if (
                self.state == "ready"
                and self._board is not None
                and self.units > 0
                and (now - self._stamp) <= STALE_AFTER_SEC
            ):
                src_board = self._board
            snapshot = self._signals_snapshot
            hand = self._hand_snapshot
            in_match_state = src_board is not None or state_gs == "IN_MATCH"
            fresh_damage = (
                dict(self._damage)
                if in_match_state and self._damage and (now - self._damage_stamp) <= DAMAGE_STALE_SEC
                else {}
            )
            # Board-wide rate: same freshness rule, separate field.  It is *not*
            # per pawn and must never end up in `state.pawn_damage`.
            fresh_rate = (
                self._rate
                if in_match_state
                and self._rate is not None
                and (now - self._rate_stamp) <= RATE_STALE_SEC
                else None
            )
            rate_hits = self._rate_hits if fresh_rate is not None else 0
            enemy_fresh = (
                in_match_state
                and self._enemy_hp_total is not None
                and self._enemy_hp_stamp > 0
                and (now - self._enemy_hp_stamp) <= ENEMY_STALE_SEC
            )
            enemy_rows = [dict(row) for row in self._enemy_hp] if enemy_fresh else []
            enemy_total = self._enemy_hp_total if enemy_fresh else None
            enemy_damage = self._enemy_hp_damage if enemy_fresh else 0.0
            self._last_effective = "memory" if src_board is not None else "cv"

        board = self._clone_board(src_board) if src_board is not None else None
        applied_board = False
        if board is not None:
            state.board = board
            state.game_screen_state = "IN_MATCH"
            src_board_id = id(src_board)
            if self._det_cache_board_id != src_board_id or not self._det_cache_rows:
                self._det_cache_rows = tuple(self._detections(board))
                self._det_cache_board_id = src_board_id
            state.unit_detections = list(self._det_cache_rows)
            applied_board = True
        if applied_board:
            target_board = board or getattr(state, "board", None)
            quality = getattr(state, "state_quality", None)
            if quality is None and target_board is not None:
                try:
                    from game.state_quality import StateQuality
                    quality = StateQuality()
                    state.state_quality = quality
                except Exception:
                    quality = None
            if quality is not None and target_board is not None:
                # Memory says nothing about the upgrade panel and only the cells it
                # actually read are exact: an UNKNOWN unit is not a perfect read,
                # and upgrade_quality=1.0 was a plain lie (the reader has no
                # upgrade field at all).  The weighted overall has to be recomputed
                # too, otherwise the old CV value kept describing the replaced board.
                cells = [c for c in target_board.cells if getattr(c, "occupied", False)]
                if cells:
                    known = sum(
                        1
                        for c in cells
                        if str(getattr(c, "unit_type", "")).upper() not in ("", "UNKNOWN")
                    )
                    # A missing merge label used to be reported as rank 1 with
                    # 100 % confidence; a guessed rank must not look exact.
                    ranked = sum(
                        1
                        for c in cells
                        if bool(getattr(c, "rank_known", True)) and int(getattr(c, "rank", 0) or 0) > 0
                    )
                    quality.units = known / len(cells)
                    quality.rank = ranked / len(cells)
                quality.board = 1.0
                quality.screen = 1.0
                fresh = snapshot is not None and snapshot.fresh()
                # Mana and wave are read *exactly* from the client, so leaving the
                # detector's OCR-based 0.0 here described the replaced CV pipeline,
                # not this state.  That cost 15 % of the overall score and pushed
                # every merge recommendation under the controller's 65 % gate - the
                # bot silently stopped merging while the board was perfect.
                if fresh and snapshot.mana is not None:
                    quality.mana = 1.0
                if fresh and (snapshot.wave is not None or snapshot.time_left_sec is not None):
                    quality.wave = 1.0
                # Readiness comes from the widget's own fill amount, so a known
                # value is an exact read like mana, not a detector guess.
                if fresh and snapshot.hero_ready is not None:
                    quality.hero = 1.0
                if hasattr(quality, "compute_overall"):
                    overall = quality.compute_overall()
                else:
                    overall = (
                        quality.screen * 0.25
                        + quality.board * 0.20
                        + quality.units * 0.20
                        + quality.rank * 0.10
                        + quality.upgrade * 0.05
                        + quality.mana * 0.10
                        + quality.wave * 0.05
                        + quality.hero * 0.05
                    )
                    quality.overall = overall
                if hasattr(state, "overall_confidence"):
                    state.overall_confidence = overall
        # Mana and wave are exact numbers when the GameScreen is known: the CV
        # values come from OCR and cost a crop+recognise per frame.  Only a
        # fresh snapshot is applied — a stale one would fight the CV detector.
        if in_match_state and snapshot is not None and snapshot.fresh():
            if snapshot.mana is not None:
                state.mana = int(snapshot.mana)
            if snapshot.wave is not None:
                state.wave = int(snapshot.wave)
            state.wave_total = (
                int(snapshot.wave_total) if snapshot.wave_total is not None else None
            )
            state.time_left = snapshot.time_left
            if getattr(snapshot, "boss", None):
                state.upcoming_boss = str(snapshot.boss)
            # In endless/PVE runs the game exposes two clocks: the round timer
            # (`_timeText`) and the countdown to the next boss (`_bossTimeText`).
            # The AI's boss advisor wants the second one; fall back to the round
            # timer only when the boss clock is absent.
            seconds = snapshot.boss_time_sec
            if seconds is None:
                seconds = snapshot.time_left_sec
            if seconds is not None:
                state.boss_timer_sec = seconds
            # Exact ability readiness.  `hero_ability` is the string the AI and
            # the HUD already understand; an unknown read leaves the CV value
            # alone instead of inventing a state.
            if snapshot.hero_ready is not None:
                state.hero_ability_ready = bool(snapshot.hero_ready)
                state.hero_ability_charge = snapshot.hero_charge
                state.hero_ability = "READY" if snapshot.hero_ready else "COOLDOWN"
            state.my_hero_cooldown_sec = getattr(snapshot, "my_hero_cooldown_sec", None)
            if snapshot.battle_spell_ready is not None:
                state.battle_spell_ready = bool(snapshot.battle_spell_ready)
                state.battle_spell_charge = snapshot.battle_spell_charge

            # Opponent / teammate stats from memory snapshot
            state.opponent_name = str(getattr(snapshot, "opponent", "") or "")
            state.opponent_mana = getattr(snapshot, "opponent_mana", None)
            state.opponent_hero_charge = getattr(snapshot, "opponent_hero_charge", None)
            state.opponent_hero_ready = getattr(snapshot, "opponent_hero_ready", None)
            state.opponent_hero_cooldown_sec = getattr(snapshot, "opponent_hero_cooldown_sec", None)
        # Per-pawn damage is always assigned, including the empty case: a map
        # left over from the previous match would score merges on the wrong
        # cells, and "no numbers" is better than wrong ones.
        state.pawn_damage = fresh_damage
        # The board-wide damage rate is a *different* kind of number: it is the
        # sum of the floating hit numbers over the last few seconds, with no
        # slot attached.  It gets its own field so `merge_policy` (which treats
        # every `pawn_damage` entry as one pawn's share) can never read it.
        # `None` means "not measured", including the zero-hit case.
        try:
            state.damage_rate = fresh_rate
            state.damage_rate_hits = int(rate_hits)
        except Exception:  # a caller with a stripped state object (tests, probes)
            logger.debug("state has no damage_rate field", exc_info=True)
        try:
            state.enemy_hp_total = enemy_total
            state.enemy_hp_visible = len(enemy_rows)
            state.enemy_hp_damage = float(enemy_damage)
        except Exception:  # a caller with a stripped state object (tests, probes)
            logger.debug("state has no enemy_hp fields", exc_info=True)
        # Hand and spawn price: the auto-spawn controller needs both, and the
        # price is otherwise OCR'd off the button every frame.  A stale hand
        # would offer a unit that is no longer available, so it follows the same
        # freshness rule as mana.
        if in_match_state and hand is not None and hand.fresh():
            state.hand_units = list(hand.unit_slugs())
            state.can_spawn = hand.can_spawn
            if hand.spawn_cost is not None:
                state.summon_cost = int(hand.spawn_cost)
        return applied_board

    @staticmethod
    def _detections(board: Board) -> list:
        """One inspect row per cell, shaped like `UnitDetectionResult`."""
        try:
            from vision.unit_detector import UnitDetectionResult
        except Exception:  # vision package unavailable: leave the table alone
            return []
        rows = []
        for idx, cell in enumerate(board.cells):
            name = f"{chr(65 + idx // board.cols)}{idx % board.cols + 1}"
            occupied = bool(getattr(cell, "occupied", False))
            rows.append(
                UnitDetectionResult(
                    cell=name,
                    unit=cell.unit_type if occupied else "EMPTY",
                    rank=int(cell.rank) if occupied else 0,
                    upgrade=int(cell.upgrade_level) if occupied else 0,
                    confidence=1.0,
                    reference_asset=None,
                    match_method="memory",
                    match_source="memory",
                    library_version="winrr-memory",
                    status="MEMORY" if occupied else "EMPTY",
                )
            )
        return rows

    # ------------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        # Snapshot references under the lock, then do the process I/O outside:
        # `SignalReader.status()`/`DamageStats.status()` each call
        # ReadProcessMemory, and the 10 Hz GUI tick must not block the 20 Hz
        # publisher for that long.
        with self._lock:
            snapshot = self._signals_snapshot
            signals_reader = self._signals
            damage = self._damage
            damage_age = time.monotonic() - self._damage_stamp if self._damage_stamp else None
            hand = self._hand_snapshot
            dps_reader = self._dps
            feed_reader = self._feed
            rate = self._rate
            rate_stamp = self._rate_stamp
            rate_hits = self._rate_hits
            enemy_reader = self._enemies
            enemy_hp_rows = self._enemy_hp
            enemy_hp_total = self._enemy_hp_total
            enemy_hp_stamp = self._enemy_hp_stamp
            enemy_hp_damage = self._enemy_hp_damage
            mode, state, error = self.mode, self.state, self.error
            units, read_ms, reads = self.units, self.read_ms, self._reads
            effective = self._last_effective
        signals = None
        if signals_reader is not None:
            try:
                signals = signals_reader.status()
            except Exception:
                signals = None
        dps = None
        if dps_reader is not None:
            try:
                dps = dps_reader.status()
            except Exception:
                dps = None
        feed = None
        if feed_reader is not None:
            try:
                feed = feed_reader.status()
            except Exception:
                feed = None
        enemies = None
        if enemy_reader is not None:
            try:
                enemies = enemy_reader.status()
            except Exception:
                enemies = None
        enemy_age = time.monotonic() - enemy_hp_stamp if enemy_hp_stamp else None
        enemy_fresh = enemy_hp_total is not None and enemy_age is not None and enemy_age <= ENEMY_STALE_SEC
        # Same rule as `apply_to`: an old rate is reported as unknown, not as
        # the current damage output.
        rate_age = time.monotonic() - rate_stamp if rate_stamp else None
        rate_fresh = rate is not None and rate_age is not None and rate_age <= RATE_STALE_SEC
        return {
            "mode": mode,
            "state": state,
            "error": error,
            "units": units,
            "match_over": self._match_over_latched,
            "read_ms": read_ms,
            "reads": reads,
            "effective": effective,
            "mana": snapshot.mana if snapshot is not None and snapshot.fresh() else None,
            "wave": snapshot.wave if snapshot is not None and snapshot.fresh() else None,
            "wave_total": snapshot.wave_total if snapshot is not None and snapshot.fresh() else None,
            "time_left": snapshot.time_left if snapshot is not None and snapshot.fresh() else "",
            "time_left_sec": snapshot.time_left_sec if snapshot is not None and snapshot.fresh() else None,
            "boss_time": snapshot.boss_time if snapshot is not None and snapshot.fresh() else "",
            "signals": signals,
            "damage_cells": len(damage),
            "damage_age": damage_age,
            "damage": dict(damage),
            "dps": dps,
            # Board-wide damage rate (per second) and the popups behind it.  Both
            # None/0 while the feed has nothing fresh to report.
            "damage_rate": rate if rate_fresh else None,
            "damage_rate_age": rate_age,
            "damage_rate_hits": int(rate_hits) if rate_fresh else 0,
            "damage_feed": feed,
            "enemy_hp": [dict(row) for row in enemy_hp_rows] if enemy_fresh else [],
            "enemy_hp_total": enemy_hp_total if enemy_fresh else None,
            "enemy_hp_age": enemy_age,
            "enemy_hp_visible": len(enemy_hp_rows) if enemy_fresh else 0,
            "enemy_hp_damage": float(enemy_hp_damage) if enemy_fresh else 0.0,
            "enemy_health": enemies,
            "hand": list(hand.unit_slugs()) if hand is not None and hand.fresh() else [],
            "spawn_cost": hand.spawn_cost if hand is not None and hand.fresh() else None,
            "can_spawn": hand.can_spawn if hand is not None and hand.fresh() else None,
        }

    def status_text(self) -> str:
        s = self.status()
        if s["mode"] == "CV":
            return "выкл (CV)"
        if s["state"] == "connecting":
            return "подключение… (≈20 с)"
        if s["state"] == "error":
            return f"ошибка: {s['error'][:60]}"
        if s["state"] == "ready":
            if s["units"] <= 0:
                return "готово, доски нет (меню/загрузка)"
            text = f"{s['units']} юнитов, {s['read_ms']:.1f} мс"
            if s["mana"] is not None:
                text += f", мана {s['mana']}"
            if s["wave"] is not None:
                total = s.get("wave_total")
                text += f", волна {s['wave']}" + (f"/{total}" if total else "")
            if s.get("time_left"):
                text += f", время {s['time_left'].lstrip('.')}"
            if s["spawn_cost"] is not None:
                text += f", спавн {s['spawn_cost']}"
                if s["can_spawn"] is False:
                    text += " X"
            if s["damage_cells"]:
                best = max(s["damage"].values()) if s["damage"] else 0.0
                text += f", урон {s['damage_cells']} пешек (макс {best:.0f})"
            if s.get("damage_rate") is not None:
                # Board-wide, measured from the client's own hit popups.  Marked
                # as such so the line cannot be read as a per-pawn number.
                text += f", урон/с {s['damage_rate']:.0f} (по доске)"
            if s.get("enemy_hp_total") is not None:
                text += f", HP врагов {s['enemy_hp_total']:.0f} ({s['enemy_hp_visible']})"
            if s["effective"] == "cv":
                text += " (пока CV)"
            return text
        return s["state"]
