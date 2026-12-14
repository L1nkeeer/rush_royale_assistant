"""The floating damage numbers, measured instead of guessed (read-only).

The statistics classes (`PlayerStatisticsData`, `PawnStatistics`, `DamageModel`)
stay at zero during a match and after it (measured: see `docs/MEMORY.md`), but the
client *does* draw every hit: each hit shows a `DamageController` from
`GameController._damagesPool`, and the number it shows is a managed string.

Verified on build 2026-10 (external reads only, no injection):

    Random.Game.Controllers.DamageController      one object per drawn popup
        0x010 native pointer -> GameObject     (the standard Unity object link)
        0x040 HJTG -> Random.Game.Controllers.DamagesPool
        0x058 _text -> Random.Common.Letters.LettersText

    Random.Common.Letters.LettersText
        0x030 Text              System.String   "976.3K", "13.1M", "5.59M"
        0x060 _maxTextLength    int32
        0x0A4 HCCD              int32           re-set counter, moves on every reuse

    DamagesPool
        0x020 HJTD -> Dictionary<DamageController prefab, Stack<DamageController>>
                       i.e. a free list per prefab, *not* a per-pawn ledger

Two things this module learned the hard way, and therefore enforces:

* **A destroyed popup still answers.**  Unity destroys the native object and
  leaves the managed wrapper behind with its last string frozen - the same trap
  `memory/unity.py` documents for `GameScreen`.  Measured on an empty board: 236
  pool objects carried a `LettersText`, only 50 were alive and **0** were
  visible, yet the invisible ones still read "114K", "6K", ...  Those strings do
  not move on their own (30 s of ungated diffing produced 0 events), but a
  snapshot or a sum over them describes a finished match, so a popup is only
  sampled while its `native pointer != 0` *and* its GameObject is active.
* **The pool is not preallocated.**  It grew from 25 to 236 objects during one
  session, so a list taken once goes stale.  Re-enumeration is a heap sweep
  (5.8 s warm, 48 s cold), so it happens on a timer, not every poll.

What the numbers mean, and what they do not:

* the text is the *client's* number, formatted for display ("976.3K" is rounded
  to four significant digits), so a single hit is approximate;
* the client may merge or skip popups when many hits land at once, so the sum is
  a lower bound on the damage that was actually dealt;
* attribution to a pawn is not available here: `DamageController` has no slot
  field and the popup position lives on the native transform side.  This is a
  **board-wide** rate.  For per-lane work use `EnemyController._health` or the
  slot data in `memory/board_reader.py`.

Measured live (90 s match): 1548 popup changes, 24.677M total, mean 274K/s;
a 20 s control run gave 349 hits / 5.776M / 288.6K/s.  `HCCD` is what proves
those are real re-sets and not one frozen label read repeatedly: in 20 s there
were 234 text changes vs 246 tick changes, only 12 tick-only (~5 %).

`PopupFeed` wraps the loop the assistant needs: collect the pool once, poll the
visible popups cheaply, re-collect on a timer, and keep a trailing rate.  It
never raises into the caller and never invents a number: with no popups (or no
fresh poll) the rate is ``None``, not ``0.0``.

Read-only: the game handle is opened with `PROCESS_VM_READ` by `memory/winmem.py`.
The CLI for the same logic is `tools/rr_damagefeed.py`.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from memory.il2cpp import Field, Il2Cpp, Klass
from memory.unity import spec as unity_spec
from memory.winmem import MEM_MAPPED, MEM_PRIVATE, proc_handle

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

logger = logging.getLogger(__name__)

POOL_CLASS = "DamageController"
TEXT_CLASS = "LettersText"
TEXT_FIELD = "Text"
TICK_FIELD = "HNGD, HCCD"
TEXT_PTR_FIELD = "_text"

# `DamageController._text` on build 2026-10.  The live value is always taken
# from the field table (a patch may move it); this constant is the documented
# default and what the offline tests build their fake space from.
TEXT_REF_OFF = 0x58

# Native Unity side, from offsets.json ("unity" block) so a Unity upgrade is a
# config edit and this module cannot drift from `memory/unity.py`.
_UNITY = unity_spec(None)
NATIVE_PTR_OFF = _UNITY["native_ptr_offset"]
GAMEOBJECT_OFF = _UNITY["gameobject_offset"]
ACTIVE_OFF = _UNITY["active_offset"]

# The game's compact number suffixes.  Cyrillic variants are accepted because
# the client is localised; the parser only ever sees digits plus one suffix.
SUFFIX = {"k": 1e3, "m": 1e6, "b": 1e9, "к": 1e3, "м": 1e6, "б": 1e9}
_NUMBER = re.compile(r"^[0-9]*\.?[0-9]+$")

SAMPLE = Tuple[str, Optional[int]]

DEFAULT_CAP = 512
# Trailing window for the rate.  Long enough that a single popup does not make
# the number jump, short enough that it follows a wave.
WINDOW_SEC = 5.0
# The pool grows during a match, so it is re-enumerated; each sweep is the
# expensive part (5.8 s warm), so it runs on a timer instead of every poll.
REFRESH_SEC = 20.0
# Before the first hit of a session the popup classes are not registered yet;
# retrying the (two-sweep) lookup every 5 s forever would eat the CPU, so the
# delay doubles up to the max while nothing is drawn.
ERROR_RETRY_SEC = 5.0
ERROR_RETRY_MAX_SEC = 30.0
# Event history kept for debugging; the rate only needs the trailing window.
KEEP_EVENTS = 200


# --------------------------------------------------------------------- numbers
def parse_damage(text: str) -> Optional[float]:
    """`"976.3K"` -> 976300.0; None for anything that is not a damage number.

    Keeping this strict matters: the pool also holds `"0"` and leftovers from
    the previous match, and a lenient parser would turn those into fake damage.
    """
    if not text:
        return None
    cleaned = text.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        return None
    multiplier = 1.0
    suffix = cleaned[-1].lower()
    if suffix in SUFFIX:
        multiplier = SUFFIX[suffix]
        cleaned = cleaned[:-1]
    if not cleaned or not _NUMBER.match(cleaned):
        return None
    value = float(cleaned)
    if value != value or value <= 0:
        return None
    return value * multiplier


def fmt(value: float) -> str:
    """Short human form of a measured amount ("274.090K")."""
    if value >= 1e9:
        return f"{value / 1e9:.3f}B"
    if value >= 1e6:
        return f"{value / 1e6:.3f}M"
    if value >= 1e3:
        return f"{value / 1e3:.3f}K"
    return f"{value:.0f}"


# ---------------------------------------------------------------------- popups
@dataclass
class Item:
    """One pooled popup: where its number lives and whether it still exists.

    `addr` is the `LettersText` object (the one that owns `Text` and `HCCD`);
    `popup` is the `DamageController` that references it.
    """

    addr: int
    text_field: Field
    popup: int = 0
    tick_field: Optional[Field] = None
    text_ref_off: int = 0
    text_ptr: int = 0
    last_text: str = ""
    last_tick: Optional[int] = None
    native_off: int = NATIVE_PTR_OFF
    gameobject_off: int = GAMEOBJECT_OFF
    active_off: int = ACTIVE_OFF

    def alive(self, ic: Il2Cpp) -> bool:
        return bool(ic.p.u64(self.popup + self.native_off)) if self.popup else False

    def shown(self, ic: Il2Cpp) -> bool:
        """Destroyed *and* inactive popups hold frozen strings from old hits."""
        native = ic.p.u64(self.popup + self.native_off) if self.popup else 0
        if not native:
            return False
        go = ic.p.u64(native + self.gameobject_off) or 0
        return ic.p.u8(go + self.active_off) == 1 if go else False

    def label(self, ic: Il2Cpp) -> int:
        """The `LettersText` this popup points at *now*.

        Pooling re-binds `_text`, so the pointer captured at discovery may be
        stale; a freed label could even read as a plausible number.  Re-reading
        one qword per poll keeps the number attached to the live popup.
        """
        if self.text_ref_off:
            current = ic.p.u64(self.popup + self.text_ref_off) or 0
            if current:
                return current
        return self.text_ptr


@dataclass
class Event:
    at: float
    addr: int
    text: str
    amount: float
    tick: Optional[int] = None


def sample(ic: Il2Cpp, items: List[Item], shown_only: bool = True) -> Dict[int, SAMPLE]:
    """One cheap read per popup: the string and the re-set counter.

    With `shown_only`, destroyed and inactive popups are simply absent from the
    result.  Their managed wrappers keep the last string forever, so reading
    them is what turned an empty board into a fake 1.2M/s; `Feed.poll` skips
    addresses it does not see, which also covers a popup destroyed mid-poll.
    """
    out: Dict[int, SAMPLE] = {}
    if _HAVE_RR_CORE and items:
        h_val = proc_handle(ic)
        if h_val:
            first = items[0]
            t_off = first.text_field.offset
            tk_off = first.tick_field.offset if first.tick_field else None
            nat_off = first.native_off
            go_off = first.gameobject_off
            act_off = first.active_off
            uniform = all(
                it.text_field.offset == t_off
                and (it.tick_field.offset if it.tick_field else None) == tk_off
                and it.native_off == nat_off
                and it.gameobject_off == go_off
                and it.active_off == act_off
                for it in items
            )
            if uniform:
                try:
                    raw = rr_core.batch_sample_labels_py(
                        h_val,
                        [(int(it.addr), int(it.popup), int(it.text_ref_off), int(it.text_ptr)) for it in items],
                        int(t_off),
                        int(tk_off) if tk_off is not None else None,
                        int(nat_off),
                        int(go_off),
                        int(act_off),
                        bool(shown_only),
                        32,
                    )
                    for key_addr, text, tick, _lbl in raw:
                        out[int(key_addr)] = (text, tick)
                    return out
                except Exception:
                    out.clear()
    for item in items:
        if shown_only and not item.shown(ic):
            continue
        label = item.label(ic)
        # `Text` is a class-typed field: it stores the System.String pointer,
        # not the characters.
        text_obj = (ic.p.u64(label + item.text_field.offset) or 0) if label else 0
        text = ic.read_string(text_obj, 32) if text_obj else ""
        tick = ic.p.i32(label + item.tick_field.offset) if (label and item.tick_field) else None
        out[item.addr] = (text, tick)
    return out


class Feed:
    """Diffs popup samples and turns new values into damage events.

    Kept free of the process so it can be exercised with plain dictionaries:
    `Feed(items).poll({addr: ("976.3K", 12)}, now=1.0)`.
    """

    def __init__(self, items: List[Item]):
        self.items = items
        self.events: List[Event] = []

    def baseline(self, samples: Dict[int, SAMPLE], items: Optional[List[Item]] = None) -> None:
        """Absorb the strings already on screen: they are older hits, not new.

        `items` defaults to this feed's list.  Passing the subset that was just
        discovered matters: `collect()` used to baseline *before* extending the
        list, so the new popups were not in `self.items` and kept `last_text=""`
        - their first string then read as a change, i.e. one fabricated hit per
        popup a rescan found (15 in a measured run).

        Items *absent* from `samples` keep their previous state.  Wiping them to
        `""` (what a naive loop does) made the next poll report every visible
        popup as changed.
        """
        for item in (self.items if items is None else items):
            if item.addr not in samples:
                continue
            text, tick = samples[item.addr]
            item.last_text, item.last_tick = text, tick

    def poll(self, samples: Dict[int, SAMPLE], now: Optional[float] = None) -> List[Event]:
        now = time.monotonic() if now is None else now
        out: List[Event] = []
        for item in self.items:
            if item.addr not in samples:
                continue
            text, tick = samples[item.addr]
            fresh = text != item.last_text or (
                tick is not None and item.last_tick is not None and tick != item.last_tick
            )
            item.last_text, item.last_tick = text, tick
            if not fresh:
                continue
            amount = parse_damage(text)
            if amount is None:
                continue
            event = Event(now, item.addr, text, amount, tick)
            self.events.append(event)
            out.append(event)
        return out


def forget_missing(ic: Il2Cpp, names: List[str]) -> None:
    """Drop cached `find_class` misses for `names`.

    `Il2Cpp.find_class` caches a negative result (`None`) in `_klass_cache`
    forever, which is fine for a one-shot reader but wrong here: il2cpp registers
    `DamageController`/`LettersText` lazily on the first drawn hit, so a miss
    recorded in the menu must not hide the class for the rest of the session.
    Only misses are dropped; a resolved class stays cached.
    """
    cache = getattr(ic, "_klass_cache", None)
    if not isinstance(cache, dict):
        return
    for name in names:
        for key in (name, f".{name}"):
            if cache.get(key, 0) is None:
                cache.pop(key, None)


def _objects_with_class(ic: Il2Cpp, klass: Klass, cap: int = DEFAULT_CAP) -> List[int]:
    """Addresses whose object header is exactly `klass`.

    Same sweep as `tools/rr_statprobe.objects_with_class`; copied instead of
    imported because the tool layer depends on this package, not the other way
    round.  One sweep at a time: the reader shares `_sweep_lock` with the board,
    signals and hand threads.
    """
    out: List[int] = []
    if _HAVE_RR_CORE:
        h_val = proc_handle(ic)
        if h_val:
            lock = getattr(ic, "_sweep_lock", None)
            try:
                with (lock if lock is not None else contextlib.nullcontext()):
                    return rr_core.scan_instances_py(
                        h_val, int(klass.address), int(cap), True, 0x100000000
                    )
            except Exception:
                pass
    arr = np.array([klass.address], dtype=np.uint64)
    lock = getattr(ic, "_sweep_lock", None)
    with (lock if lock is not None else contextlib.nullcontext()):
        for base, buf in ic.p.iter_regions_parallel(
            workers=8, types=(MEM_PRIVATE, MEM_MAPPED), max_size=1 << 31
        ):
            usable = len(buf) // 8 * 8
            if usable < 8:
                continue
            q = np.frombuffer(buf[:usable], dtype=np.uint64)
            for i in np.nonzero(q == arr[0])[0]:
                if int(i) + 1 >= len(q) or int(q[int(i) + 1]) != 0:
                    continue  # monitor != 0 is not a plain object header
                addr = base + int(i) * 8
                if addr < 0x100000000:
                    continue
                out.append(addr)
                if len(out) >= cap:
                    return out
    return out


def collection(
    ic: Il2Cpp,
    cap: int = DEFAULT_CAP,
    live_only: bool = True,
    cfg: Optional[dict] = None,
) -> List[Item]:
    """Every pooled popup whose `_text` points at a real `LettersText`.

    `live_only` keeps only popups that are alive **and active**, i.e. the ones
    the player can actually see.  A pooled popup that is inactive still carries
    the string of its previous hit, and a destroyed one keeps it forever; both
    are excluded, because they are history rather than damage.

    A heap sweep is the only way to find the pool: `DamagesPool.HJTD` is a free
    list keyed by prefab, so it lists *available* popups, not the visible ones.
    """
    offs = unity_spec(cfg)
    pool = ic.find_class(POOL_CLASS)
    text_klass = ic.find_class(TEXT_CLASS)
    if pool is None or text_klass is None:
        # il2cpp creates class structs lazily: before the first hit of a session
        # neither the popup nor its label class exists in memory, so "missing"
        # means "no damage drawn yet", not "wrong build".
        forget_missing(ic, [POOL_CLASS, TEXT_CLASS])
        missing = [n for n, k in ((POOL_CLASS, pool), (TEXT_CLASS, text_klass)) if k is None]
        raise LookupError(
            f"class not registered yet: {', '.join(missing)} - the game has not "
            "drawn a damage number since it started (menu, or pre-first-hit)"
        )
    ptr_field = ic.field(pool, TEXT_PTR_FIELD)
    if ptr_field is None:
        raise LookupError(f"{POOL_CLASS}.{TEXT_PTR_FIELD} not found")
    text_field = ic.field(text_klass, TEXT_FIELD)
    if text_field is None:
        raise LookupError(f"{TEXT_CLASS}.{TEXT_FIELD} not found")
    tick_field = None
    for cand in [c.strip() for c in TICK_FIELD.split(",") if c.strip()]:
        tf = ic.field(text_klass, cand)
        if tf is not None:
            tick_field = tf
            break

    items: List[Item] = []
    addrs = _objects_with_class(ic, pool, cap=cap)
    if _HAVE_RR_CORE and addrs:
        h_val = proc_handle(ic)
        if h_val:
            try:
                collected = rr_core.batch_collect_label_items_py(
                    h_val,
                    addrs,
                    int(ptr_field.offset),
                    int(text_field.offset),
                    TEXT_CLASS,
                    int(offs["native_ptr_offset"]),
                    int(offs["gameobject_offset"]),
                    int(offs["active_offset"]),
                    bool(live_only),
                )
                for popup_addr, text_addr, text_ptr in collected:
                    items.append(
                        Item(
                            addr=int(text_addr),
                            text_field=text_field,
                            popup=int(popup_addr),
                            tick_field=tick_field,
                            text_ref_off=ptr_field.offset,
                            text_ptr=int(text_ptr),
                            native_off=offs["native_ptr_offset"],
                            gameobject_off=offs["gameobject_offset"],
                            active_off=offs["active_offset"],
                        )
                    )
                return items
            except Exception:
                items.clear()
    seen = set()
    for addr in addrs:
        text_addr = ic.p.u64(addr + ptr_field.offset) or 0
        if not text_addr:
            continue
        owner = ic.class_of(text_addr)
        if owner is None or owner.name != TEXT_CLASS:
            continue  # metadata look-alike, not a pooled popup
        if text_addr in seen:
            continue  # two popups sharing one label must not count twice
        seen.add(text_addr)
        item = Item(
            addr=text_addr,
            text_field=text_field,
            popup=addr,
            tick_field=tick_field,
            text_ref_off=ptr_field.offset,
            text_ptr=ic.p.u64(text_addr + text_field.offset) or 0,
            native_off=offs["native_ptr_offset"],
            gameobject_off=offs["gameobject_offset"],
            active_off=offs["active_offset"],
        )
        if live_only and not item.shown(ic):
            continue
        items.append(item)
    return items


# ------------------------------------------------------------------ feed state
class PopupFeed:
    """Live popup list, change detection and a trailing damage rate.

    One instance belongs to one match (the caller builds it after the board
    reader connects and drops it on reconnect).  Nothing here touches the game
    unless `collect()`/`poll()` is called, so it is trivially testable.

    `rate()` returns damage per second over the last `window_sec` of *observed*
    time: it divides by the span the feed has actually been watching, so the
    first second does not report 1/5 of the real rate.  It returns ``None`` when
    there is nothing to measure (no popups, or no poll yet), never a fake 0.0.
    """

    def __init__(
        self,
        ic: Il2Cpp,
        *,
        cfg: Optional[dict] = None,
        cap: int = DEFAULT_CAP,
        window_sec: float = WINDOW_SEC,
        refresh_sec: float = REFRESH_SEC,
        clock: Optional[Callable[[], float]] = None,
    ):
        self.ic = ic
        self.cfg = cfg
        self.cap = max(1, int(cap))
        self.window_sec = max(0.5, float(window_sec))
        self.refresh_sec = max(0.0, float(refresh_sec))
        self._clock = clock or time.monotonic

        self.items: List[Item] = []
        self._feed = Feed(self.items)
        self.hits = 0
        self.total = 0.0
        self._marks: List[Tuple[float, float]] = []
        self._started_at: Optional[float] = None
        self._polled_at = 0.0
        self._collected_at: Optional[float] = None
        # Popups actually on screen in the last poll.  This is what decides
        # whether a rate is measurable: with nothing visible the client is
        # drawing no numbers, and 0 hits is "not observed", not "no damage".
        self.visible = 0

        self.polls = 0
        self.collections = 0
        self.collection_ms = 0.0
        self.error = ""
        self._retry_sec = ERROR_RETRY_SEC

    # -------------------------------------------------------------- discovery
    def _find(self) -> List[Item]:
        """One pool sweep.  Split out so a test can script the found list while
        the add/baseline logic below stays the real one."""
        return collection(self.ic, cap=self.cap, live_only=True, cfg=self.cfg)

    def collect(self, live_only: bool = True) -> int:
        """(Re-)enumerate the pool.  Returns how many new popups were added."""
        started = time.perf_counter()
        self.collections += 1
        try:
            found = self._find() if live_only else collection(
                self.ic, cap=self.cap, live_only=False, cfg=self.cfg
            )
            self.error = ""
            self._retry_sec = ERROR_RETRY_SEC
        except LookupError as exc:
            # Normal before the first drawn hit of a session.  The caller keeps
            # polling; the retry delay backs off so an idle client is not swept.
            self.error = str(exc)
            self._retry_sec = min(self._retry_sec * 2.0, ERROR_RETRY_MAX_SEC)
            self._collected_at = self._clock()
            self.collection_ms = (time.perf_counter() - started) * 1000.0
            return 0
        except Exception as exc:  # process died mid-sweep
            self.error = str(exc)
            self._retry_sec = min(self._retry_sec * 2.0, ERROR_RETRY_MAX_SEC)
            self._collected_at = self._clock()
            self.collection_ms = (time.perf_counter() - started) * 1000.0
            logger.debug("popup collection failed", exc_info=True)
            return 0

        by_key = {(it.popup or it.addr): it for it in self.items}
        seen_text_addrs = {it.addr for it in self.items if it.addr}
        added: List[Item] = []
        rebound: List[Item] = []
        for it in found:
            key = it.popup or it.addr
            existing = by_key.get(key)
            if existing is not None:
                if it.addr and it.addr != existing.addr:
                    seen_text_addrs.discard(existing.addr)
                    existing.addr = it.addr
                    existing.text_ptr = it.text_ptr
                    seen_text_addrs.add(it.addr)
                    rebound.append(existing)
                continue
            if it.addr and it.addr in seen_text_addrs:
                continue
            if it.addr:
                seen_text_addrs.add(it.addr)
            by_key[key] = it
            added.append(it)
        if rebound:
            self._feed.baseline(sample(self.ic, rebound), rebound)
        if added:
            # A popup that starts existing mid-match is a new object, not a new
            # hit: its first string belongs to a baseline, not to a total.  Pass
            # `added` explicitly - they are not in `_feed.items` yet.
            self._feed.baseline(sample(self.ic, added), added)
        self.items.extend(added)
        self._collected_at = self._clock()
        self.collection_ms = (time.perf_counter() - started) * 1000.0
        return len(added)

    def needs_collection(self, now: Optional[float] = None) -> bool:
        """True when the pool is unknown, empty, or old enough to re-enumerate."""
        now = self._clock() if now is None else now
        if self._collected_at is None:
            return True
        if now < self._collected_at:  # clock went backwards (or injected)
            return True
        # A failed lookup (classes not registered yet) backs off; a successful
        # one that found nothing retries quickly because a match may have just
        # started; a populated pool is only re-swept on the refresh timer.
        interval = self._retry_sec if (self.error or not self.items) else self.refresh_sec
        if interval <= 0:
            return False
        return (now - self._collected_at) >= interval

    # ------------------------------------------------------------------- poll
    def reset(self) -> None:
        """Forget everything for a new match: popups, counters and the window.

        Pawn ids and the pool are per match; a rate that survived into the next
        match would credit a fresh board with the previous fight's damage.
        """
        self.items.clear()  # `_feed.items` is this same list
        self._feed.events.clear()
        self.hits = 0
        self.total = 0.0
        self._marks.clear()
        self._started_at = None
        self._polled_at = 0.0
        self._collected_at = 0.0
        self.polls = 0
        self.collections = 0
        self.collection_ms = 0.0
        self.error = ""
        self._retry_sec = ERROR_RETRY_SEC

    def poll(self, now: Optional[float] = None) -> List[Event]:
        """One cheap sample of every visible popup; returns the new hits."""
        now = self._clock() if now is None else now
        if not self.items:
            return []
        try:
            samples = sample(self.ic, self.items)
        except Exception:
            logger.debug("popup sample failed", exc_info=True)
            return []
        self.visible = len(samples)
        events = self._feed.poll(samples, now=now)
        if events:
            for event in events:
                self.hits += 1
                self.total += event.amount
                self._marks.append((now, event.amount))
            # `Feed.events` is an audit trail, not the accumulator: cap it so a
            # long session cannot grow without bound.
            del self._feed.events[:-KEEP_EVENTS]
        # The rate counts from the first poll that actually saw a popup: before
        # that the pool may be known but nothing has been drawn, which is "not
        # observed", not "zero damage".
        if self._started_at is None and samples:
            self._started_at = now
        self._polled_at = now
        self.polls += 1
        return events

    # ------------------------------------------------------------------ rates
    def _window(self, now: Optional[float] = None) -> Tuple[float, float]:
        """(span, total) of the trailing window, span in seconds."""
        now = self._clock() if now is None else now
        start = now - self.window_sec
        if self._started_at is not None:
            start = max(start, self._started_at)
        # Drop events that can never re-enter the window (list stays small).
        cutoff = now - self.window_sec
        if self._marks and self._marks[0][0] < cutoff:
            self._marks = [(t, a) for t, a in self._marks if t >= cutoff]
        total = sum(a for t, a in self._marks if t >= start)
        span = now - start
        return max(0.0, span), total

    def rate(self, now: Optional[float] = None) -> Optional[float]:
        """Damage per second over the trailing window, or None if not measured.

        ``None`` means "no popup was ever observed", which is the only case where
        a rate would be invention.  Once popups have been seen, a window with no
        events is a genuine zero: every hit draws a popup, so five seconds of
        unchanged popups *is* zero damage per second.
        """
        if self._started_at is None:
            return None
        span, total = self._window(now)
        if span <= 0:
            return None
        return total / span

    def hits_in_window(self, now: Optional[float] = None) -> int:
        now = self._clock() if now is None else now
        start = now - self.window_sec
        if self._started_at is not None:
            start = max(start, self._started_at)
        return sum(1 for t, _a in self._marks if t >= start)

    # ----------------------------------------------------------------- status
    def status(self) -> dict:
        now = self._clock()
        return {
            "popups": len(self.items),
            "collections": self.collections,
            "collection_ms": self.collection_ms,
            "polls": self.polls,
            "hits": self.hits,
            "total": self.total,
            "rate": self.rate(now),
            "hits_window": self.hits_in_window(now),
            "window_sec": self.window_sec,
            "age": (now - self._polled_at) if self._polled_at else None,
            "error": self.error,
        }