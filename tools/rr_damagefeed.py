"""Live damage numbers from the floating-text pool (read-only).

The statistics classes (`PlayerStatisticsData`, `PawnStatistics`, `DamageModel`)
stay at zero during a match and after it, but the client *does* draw every hit:
each hit shows a `DamageController` from `GameController._damagesPool`, and the
number it shows is a managed string.

Verified on build 2026-10:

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

`--watch N` polls every N seconds, prints one line per new number and keeps a
running total, i.e. a measured damage rate rather than a guess.

Two things this tool learned the hard way, and therefore enforces:

* **A destroyed popup still answers.** Unity destroys the native object and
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

Caveats printed with the verdict, because they matter for how the number may be
used:

* the text is the *client's* number, formatted for display ("976.3K" is rounded
  to four significant digits), so a single hit is approximate;
* the client may merge or skip popups when many hits land at once, so the sum is
  a lower bound on the damage that was actually dealt.

Attribution to a pawn is not available here: `DamageController` has no slot field
and the popup position lives on the native transform side.  This is a board-wide
rate.  For per-lane work use `EnemyController._health` or the slot data in
`memory/board_reader.py`.

Read-only: the game handle is opened with `PROCESS_VM_READ`.

Usage:

    python tools/rr_damagefeed.py --pool             # snapshot of the pool
    python tools/rr_damagefeed.py --watch 0.05 --seconds 60
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.il2cpp import Field, Il2Cpp  # noqa: E402
from memory.winmem import Process, ProcessError  # noqa: E402
from tools.rr_statprobe import objects_with_class  # noqa: E402

POOL_CLASS = "DamageController"
TEXT_CLASS = "LettersText"
TEXT_FIELD = "Text"
TICK_FIELD = "HCCD"
TEXT_PTR_FIELD = "_text"
TEXT_REF_OFF = 0x58  # DamageController._text -> LettersText

NATIVE_PTR_OFF = 0x10  # UnityObject.m_CachedPtr
GAMEOBJECT_OFF = 0x20  # native Transform -> GameObject
ACTIVE_OFF = 0x47      # GameObject.m_IsActive (see memory/offsets.json "unity")

# The game's compact number suffixes.  Cyrillic variants are accepted because
# the client is localised; the parser only ever sees digits plus one suffix.
SUFFIX = {"k": 1e3, "m": 1e6, "b": 1e9, "к": 1e3, "м": 1e6, "б": 1e9}
_NUMBER = re.compile(r"^[0-9]*\.?[0-9]+$")

SAMPLE = Tuple[str, Optional[int]]


def utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def parse_damage(text: str) -> Optional[float]:
    """`"976.3K"` -> 976300.0; None for anything that is not a damage number.

    Keeping this strict matters: the pool also holds `"0"` and leftovers from
    the previous match, and a lenient parser would turn those into fake damage.
    """
    if not text:
        return None
    cleaned = (
        text.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    )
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
    if value >= 1e9:
        return f"{value / 1e9:.3f}B"
    if value >= 1e6:
        return f"{value / 1e6:.3f}M"
    if value >= 1e3:
        return f"{value / 1e3:.3f}K"
    return f"{value:.0f}"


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

    def alive(self, ic: Il2Cpp) -> bool:
        return bool(ic.p.u64(self.popup + NATIVE_PTR_OFF)) if self.popup else False

    def shown(self, ic: Il2Cpp) -> bool:
        """Destroyed *and* inactive popups hold frozen strings from old hits."""
        native = ic.p.u64(self.popup + NATIVE_PTR_OFF) if self.popup else 0
        if not native:
            return False
        go = ic.p.u64(native + GAMEOBJECT_OFF) or 0
        return ic.p.u8(go + ACTIVE_OFF) == 1 if go else False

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

    def baseline(self, samples: Dict[int, SAMPLE]) -> None:
        """Absorb the strings already on screen: they are older hits, not new."""
        for item in self.items:
            text, tick = samples.get(item.addr, ("", None))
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


def collection(ic: Il2Cpp, cap: int = 512, live_only: bool = True) -> List[Item]:
    """Every pooled popup whose `_text` points at a real `LettersText`.

    `live_only` keeps only popups that are alive **and active**, i.e. the ones
    the player can actually see.  A pooled popup that is inactive still carries
    the string of its previous hit, and a destroyed one keeps it forever; both
    are excluded, because they are history rather than damage.

    A heap sweep is the only way to find the pool: `DamagesPool.HJTD` is a free
    list keyed by prefab, so it lists *available* popups, not the visible ones.
    """
    pool = ic.find_class(POOL_CLASS)
    text_klass = ic.find_class(TEXT_CLASS)
    if pool is None or text_klass is None:
        # il2cpp creates class structs lazily: before the first hit of a session
        # neither the popup nor its label class exists in memory, so "missing"
        # means "no damage drawn yet", not "wrong build".  Drop the cached miss
        # so the next call can see a class that got registered meanwhile.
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
    tick_field = ic.field(text_klass, TICK_FIELD)

    items: List[Item] = []
    seen = set()
    for addr in objects_with_class(ic, pool, cap=cap):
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
        )
        if live_only and not item.shown(ic):
            continue
        items.append(item)
    return items


def dump(ic: Il2Cpp, items: List[Item], samples: Dict[int, SAMPLE]) -> None:
    print(f"[pool] {len(items)} live {POOL_CLASS} popup(s) -> {TEXT_CLASS}")
    for item in items:
        text, tick = samples.get(item.addr, ("", None))
        label = item.label(ic)
        shown = item.shown(ic)
        print(
            f"   0x{item.popup:X} label=0x{label:X} active={int(shown)} "
            f"{text!r:<12} tick={tick}"
        )
    numbers = [parse_damage(text) for text, _tick in samples.values()]
    known = [n for n in numbers if n is not None]
    if not items:
        print(f"[-] no live {POOL_CLASS}: no match is running")
    elif known:
        print(f"[pool] {len(known)} number(s), largest {fmt(max(known))}")
    else:
        print("[pool] no numeric popup text right now")


def main(argv=None) -> int:
    utf8_stdout()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--watch", type=float, default=0.05,
                        help="poll interval in seconds (0 = one snapshot)")
    parser.add_argument("--seconds", type=float, default=30.0, help="how long to watch")
    parser.add_argument("--refresh", type=float, default=20.0,
                        help="seconds between heap sweeps that pick up new popups (0 = never)")
    parser.add_argument("--pool", action="store_true", help="print the pool and exit")
    parser.add_argument("--all", action="store_true",
                        help="include destroyed popups too (diagnostics only: they are stale)")
    parser.add_argument("--process", nargs="*", default=["WinRR.exe", "winrr"])
    args = parser.parse_args(argv)

    try:
        proc = Process.by_name(args.process)
    except ProcessError as exc:
        print(f"[-] {exc}")
        return 1

    ic = Il2Cpp(proc)
    try:
        items = collection(ic, live_only=not args.all)
    except LookupError as exc:
        print(f"[-] {exc}")
        return 1
    if not items:
        print(f"[-] no live {POOL_CLASS} popup: the match scene is not running "
              "(pool objects exist but every popup is destroyed or inactive)")
        return 1

    if args.pool or not args.watch:
        dump(ic, items, sample(ic, items))
        return 0

    feed = Feed(items)
    feed.baseline(sample(ic, items))
    print(f"[feed] watching {len(items)} popup(s), poll {args.watch * 1000:.0f} ms, "
          f"{args.seconds:.0f}s, rescan every {args.refresh:.0f}s", flush=True)

    started = time.monotonic()
    deadline = started + max(1.0, args.seconds)
    last_refresh = started
    total = 0.0
    hits = 0
    try:
        while time.monotonic() < deadline:
            time.sleep(max(0.01, args.watch))
            if args.refresh > 0 and time.monotonic() - last_refresh >= args.refresh:
                last_refresh = time.monotonic()
                try:
                    fresh = collection(ic)
                except LookupError:
                    fresh = []
                known = {it.addr for it in feed.items}
                added = [it for it in fresh if it.addr not in known]
                # A popup that started existing mid-watch is a new object, not a
                # new hit: its first string belongs to a baseline, not a total.
                # The subset must be passed explicitly: the new items are not in
                # `feed.items` yet, so a default baseline would skip them and
                # their first string would read as a change (one fake hit each).
                if added:
                    feed.items.extend(added)
                    feed.baseline(
                        {it.addr: sample(ic, [it]).get(it.addr, ("", None)) for it in added},
                        added,
                    )
                    print(f"[feed] +{len(added)} popup(s) from rescan "
                          f"(now {len(feed.items)})", flush=True)
            for event in feed.poll(sample(ic, feed.items)):
                total += event.amount
                hits += 1
                print(f"[{time.strftime('%H:%M:%S')}] +{fmt(event.amount):>10} "
                      f"({hits:>3} hits, total {fmt(total)})  {event.text!r}",
                      flush=True)
    except KeyboardInterrupt:
        pass

    elapsed = max(1e-6, time.monotonic() - started)
    print(f"\n[verdict] {hits} hit(s), total {fmt(total)}, "
          f"mean {fmt(total / elapsed)}/s over {elapsed:.1f}s")
    if not hits:
        print("[!] no popup changed: either nothing was hit or the match scene "
              "was not running; this is not a damage measurement")
    else:
        print("[i] popup text is display-rounded and the client may merge popups, "
              "so the sum is a lower bound of real damage")
        print("[i] board-wide rate, not per-pawn: the popup has no slot field")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())