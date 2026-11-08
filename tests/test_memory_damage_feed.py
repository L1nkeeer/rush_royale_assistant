"""The in-process popup feed (`memory/damage_feed.py`).

`tools/rr_damagefeed.py` proved the chain live; this module is what the
assistant actually runs, so the parts that can quietly lie are pinned here: the
trailing rate must not divide by a window it has not watched yet, a rescan must
not fabricate hits, and "nothing measured" must stay `None` instead of becoming
a confident zero.  Everything below runs offline against a fake byte space.
"""

from __future__ import annotations

import struct

import pytest

from memory.damage_feed import (
    ACTIVE_OFF,
    GAMEOBJECT_OFF,
    NATIVE_PTR_OFF,
    TEXT_REF_OFF,
    Feed,
    Item,
    PopupFeed,
    fmt,
    parse_damage,
    sample,
)
from memory.il2cpp import Field


class FakeMem:
    """Sparse byte space: unwritten addresses read as zero."""

    def __init__(self) -> None:
        self.blocks: list[tuple[int, bytearray]] = []

    def put(self, addr: int, data: bytes) -> None:
        self.blocks.append((int(addr), bytearray(data)))

    def read(self, addr: int, size: int) -> bytes:
        addr = int(addr)
        out = bytearray(size)
        for base, data in self.blocks:
            lo = max(addr, base)
            hi = min(addr + size, base + len(data))
            if lo < hi:
                out[lo - addr : hi - addr] = data[lo - base : hi - base]
        return bytes(out)

    def u64(self, addr: int):
        return struct.unpack("<Q", self.read(addr, 8))[0]

    def i32(self, addr: int):
        return struct.unpack("<i", self.read(addr, 4))[0]

    def u8(self, addr: int):
        return self.read(addr, 1)[0]


class FakeIc:
    """Only the members `Item.shown` / `sample` touch."""

    def __init__(self, mem: FakeMem) -> None:
        self.p = mem

    def read_string(self, addr: int, limit: int = 32) -> str:
        n = self.p.i32(addr + 0x10)
        if n <= 0 or n > limit:
            return ""
        return self.p.read(addr + 0x14, n * 2).decode("utf-16-le", "replace")


def string_at(mem: FakeMem, addr: int, text: str) -> None:
    """il2cpp `System.String`: length at +0x10, UTF-16 chars at +0x14."""
    mem.put(addr + 0x10, struct.pack("<i", len(text)))
    mem.put(addr + 0x14, text.encode("utf-16-le"))


def popup(mem: FakeMem, addr: int, text_addr: int, text: str = "100",
          tick: int = 1, active: int = 1, native: bool = True) -> Item:
    """One `DamageController` + `LettersText` pair in the fake space."""
    go = addr + 0x8000
    if native:
        mem.put(addr + NATIVE_PTR_OFF, struct.pack("<Q", addr + 0x5000))
        mem.put(addr + 0x5000 + GAMEOBJECT_OFF, struct.pack("<Q", go))
        mem.put(go + ACTIVE_OFF, struct.pack("<B", active))
    str_addr = text_addr + 0x2000
    string_at(mem, str_addr, text)
    mem.put(addr + TEXT_REF_OFF, struct.pack("<Q", text_addr))
    mem.put(text_addr + 0x30, struct.pack("<Q", str_addr))
    mem.put(text_addr + 0xA4, struct.pack("<i", tick))
    return Item(
        addr=text_addr,
        text_field=Field("Text", 0x30, 0),
        popup=addr,
        tick_field=Field("HCCD", 0xA4, 0),
        text_ref_off=TEXT_REF_OFF,
        text_ptr=str_addr,
    )


# --------------------------------------------------------------------- numbers
def test_parse_accepts_the_client_formats():
    assert parse_damage("976.3K") == 976300.0
    assert parse_damage("13.1M") == 13100000.0
    assert parse_damage("1.5B") == 1500000000.0
    assert parse_damage("13.1м") == 13100000.0  # localised suffix
    assert parse_damage("1234") == 1234.0


def test_parse_rejects_pool_leftovers():
    """`"0"` and non-numbers live in the same pool and must never be damage."""
    for text in ("", "0", "Wave 1", "99%", "K", ".", "-5", "1.2.3"):
        assert parse_damage(text) is None, text


def test_fmt_is_parseable():
    for text in ("976.3K", "13.1M", "250"):
        value = parse_damage(text)
        assert value is not None and parse_damage(fmt(value)) is not None


# -------------------------------------------------------------------- liveness
def test_destroyed_and_inactive_popups_are_not_sampled():
    mem = FakeMem()
    live = popup(mem, 0x1000, 0x2000, "976.3K")
    dead = popup(mem, 0x3000, 0x4000, "123.7K", native=False)
    idle = popup(mem, 0x5000, 0x6000, "123.7K", active=0)
    out = sample(FakeIc(mem), [live, dead, idle])
    assert list(out) == [live.addr]
    assert out[live.addr][0] == "976.3K"


def test_rebound_label_is_followed():
    mem = FakeMem()
    it = popup(mem, 0x1000, 0x2000, "111")
    ic = FakeIc(mem)
    assert sample(ic, [it])[it.addr][0] == "111"

    other = 0x3000
    string_at(mem, other + 0x2000, "222")
    mem.put(other + 0x30, struct.pack("<Q", other + 0x2000))
    mem.put(0x1000 + TEXT_REF_OFF, struct.pack("<Q", other))
    assert sample(ic, [it])[it.addr][0] == "222"


# ------------------------------------------------------------------------ feed
def _item(addr=0x1000):
    return Item(addr=addr, text_field=Field("Text", 0x30, 0),
                tick_field=Field("HCCD", 0xA4, 0))


def test_baseline_absorbs_the_strings_already_on_screen():
    it = _item()
    feed = Feed([it])
    feed.baseline({it.addr: ("976.3K", 5)})
    assert feed.poll({it.addr: ("976.3K", 5)}, now=1.0) == []


def test_text_change_is_one_event():
    it = _item()
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    events = feed.poll({it.addr: ("13.1M", 2)}, now=2.0)
    assert [e.amount for e in events] == [13100000.0]


def test_tick_only_change_counts_once():
    """The pool re-uses a label: text `"100"` twice is two hits, not one."""
    it = _item()
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert len(feed.poll({it.addr: ("100", 2)}, now=2.0)) == 1
    assert feed.poll({it.addr: ("100", 2)}, now=3.0) == []


def test_missing_item_keeps_its_state_and_is_not_a_hit():
    """The anti-fabrication rule: an absent popup is skipped, never reset."""
    it = _item()
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert feed.poll({}, now=2.0) == []
    # Reappearing with the same string is still not a new hit.
    assert feed.poll({it.addr: ("100", 1)}, now=3.0) == []


def test_blank_and_zero_are_not_damage():
    it = _item()
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert feed.poll({it.addr: ("", 2)}, now=2.0) == []
    assert feed.poll({it.addr: ("0", 3)}, now=3.0) == []


# ------------------------------------------------------------------ PopupFeed
class _StubFeed(PopupFeed):
    """`PopupFeed` with only the heap sweep scripted.

    `collect()` itself (dedup, baseline of new popups, timers, error handling)
    stays the real code path, so what these tests assert is what the assistant
    will do - a stub that re-implemented `collect()` hid the very bug it was
    meant to catch.
    """

    def __init__(self, script, *, ic=None, **kwargs):
        super().__init__(ic=ic if ic is not None else object(), **kwargs)
        self.script = list(script)

    def _find(self):
        return list(self.script.pop(0)) if self.script else []


def _clock_at(values):
    state = {"i": 0}

    def tick():
        i = min(state["i"], len(values) - 1)
        state["i"] += 1
        return values[i]

    return tick


def test_rate_is_none_before_anything_is_measured():
    feed = PopupFeed(ic=object(), clock=lambda: 0.0)
    assert feed.rate() is None
    assert feed.status()["rate"] is None
    assert feed.status()["popups"] == 0


def test_rate_divides_by_the_time_actually_watched():
    """One hit after 1 s is 1/s, not 0.2/s (the window is not full yet)."""
    feed = PopupFeed(ic=object(), window_sec=5.0, clock=lambda: 0.0)
    feed._started_at = 0.0
    feed._marks = [(1.0, 500.0)]
    assert feed.rate(now=1.0) == pytest.approx(500.0)


def test_old_hits_leave_the_window():
    feed = PopupFeed(ic=object(), window_sec=5.0, clock=lambda: 0.0)
    feed._started_at = 0.0
    feed._marks = [(1.0, 100.0), (9.0, 50.0)]
    assert feed.rate(now=10.0) == pytest.approx(10.0)  # 50 over 5 s
    assert feed.hits_in_window(now=10.0) == 1


def test_zero_hits_with_popups_is_zero_not_none():
    """Popups are visible and nothing moved: a real, measured zero."""
    feed = PopupFeed(ic=object(), window_sec=5.0, clock=lambda: 0.0)
    feed.items = [_item()]
    feed._started_at = 0.0
    assert feed.rate(now=4.0) == 0.0


def test_reset_forgets_the_previous_match():
    feed = PopupFeed(ic=object(), clock=lambda: 0.0)
    feed.items.extend([_item()])
    feed._started_at = 1.0
    feed._marks = [(2.0, 900.0)]
    feed.hits, feed.total = 1, 900.0
    feed.error = "class not registered yet"

    feed.reset()

    assert feed.items == [] and feed._feed.items is feed.items
    assert (feed.hits, feed.total, feed._marks, feed._started_at) == (0, 0.0, [], None)
    assert feed.error == ""
    assert feed.rate(now=3.0) is None


def test_needs_collection_before_the_pool_is_known_and_on_the_refresh_timer():
    feed = PopupFeed(ic=object(), refresh_sec=20.0, clock=lambda: 0.0)
    assert feed.needs_collection(now=0.0) is True  # nothing found yet

    feed.items = [_item()]
    feed._collected_at = 100.0
    feed.error = ""
    assert feed.needs_collection(now=110.0) is False
    assert feed.needs_collection(now=121.0) is True


def test_a_failed_lookup_backs_off_instead_of_sweeping_at_full_rate():
    feed = PopupFeed(ic=object(), refresh_sec=20.0, clock=lambda: 0.0)
    feed.items = []            # before the first drawn hit of a session
    feed._collected_at = 100.0
    feed.error = "class not registered yet"
    # The first retry is quick (a hit can start any second) ...
    assert feed._retry_sec == 5.0
    assert feed.needs_collection(now=103.0) is False
    assert feed.needs_collection(now=106.0) is True
    # ... and every failed sweep grows the delay, so an idle client is not
    # sweeping an 8 GB heap every five seconds forever.
    feed._retry_sec = 20.0
    assert feed.needs_collection(now=110.0) is False
    assert feed.needs_collection(now=121.0) is True


def test_new_popup_from_a_rescan_is_a_baseline_not_a_hit():
    """A popup that starts existing mid-match must not report its first string."""
    mem = FakeMem()
    known = popup(mem, 0x1000, 0x2000, "100", tick=1)
    late = popup(mem, 0x3000, 0x4000, "5.0M", tick=7)
    ic = FakeIc(mem)

    feed = _StubFeed([[known]], ic=ic, clock=lambda: 0.0)
    feed.collect()
    assert feed.poll(now=1.0) == []
    assert feed.visible == 1

    feed.script = [[known, late]]
    added = feed.collect()
    assert added == 1
    # The late popup's first string is history; only a later change is a hit.
    assert feed.poll(now=2.0) == []
    mem.put(0x4000 + 0x30, struct.pack("<Q", 0x6000))
    string_at(mem, 0x6000, "6.0M")
    events = feed.poll(now=3.0)
    assert [e.amount for e in events] == [6000000.0]


def test_baseline_can_target_the_newly_found_popups_only():
    """The `added` subset must be baselined: they are not in `feed.items` yet.

    Regression: `collect()` baselined with the default list *before* extending
    it, so every newly discovered popup kept `last_text=""` and its first
    string was reported as a hit - 15 fabricated hits in a measured rescan.
    """
    mem = FakeMem()
    late = popup(mem, 0x3000, 0x4000, "5.0M", tick=7)
    ic = FakeIc(mem)
    feed = Feed([])
    samples = sample(ic, [late])

    feed.baseline(samples, [late])
    feed.items.append(late)
    assert feed.poll(samples, now=1.0) == []


def test_collection_errors_are_reported_not_raised():
    class BrokenIc:
        def find_class(self, *_a, **_k):
            raise RuntimeError("process died")

    feed = PopupFeed(ic=BrokenIc(), clock=lambda: 0.0)
    assert feed.collect() == 0
    assert "process died" in feed.error
    assert feed.rate() is None