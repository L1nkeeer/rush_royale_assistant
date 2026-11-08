"""Damage popups: number parsing, liveness gating and the change detector.

The pool itself needs a running client, but the parts that can lie are pure once
a byte space is faked: the parser that turns `"976.3K"` into a number, the
`shown()` gate that rejects destroyed/inactive popups, and the differ that
decides which label actually showed a *new* hit.  Everything here runs offline.
"""

from __future__ import annotations

import struct

from memory.il2cpp import Field
from tools.rr_damagefeed import (
    ACTIVE_OFF,
    GAMEOBJECT_OFF,
    NATIVE_PTR_OFF,
    TEXT_REF_OFF,
    Feed,
    Item,
    fmt,
    parse_damage,
    sample,
)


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
    """Just the two members `Item.shown` / `sample` touch."""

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
    """One `DamageController` + `LettersText` pair in the fake space.

    Mirrors the real chain: `popup + 0x58 -> LettersText`, and
    `LettersText + 0x30 -> System.String`.
    """
    go = addr + 0x8000  # far from both the popup and its label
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


# --------------------------------------------------------------------- parse
def test_parse_plain_numbers():
    assert parse_damage("5") == 5.0
    assert parse_damage("976") == 976.0
    assert parse_damage("1234.5") == 1234.5


def test_parse_suffixes():
    assert parse_damage("976.3K") == 976300.0
    assert parse_damage("13.1M") == 13100000.0
    assert parse_damage("5.59M") == 5590000.0
    assert parse_damage("1.5B") == 1500000000.0
    assert parse_damage("976.3k") == 976300.0


def test_parse_tolerates_display_noise_only():
    assert parse_damage(" 976.3K ") == 976300.0
    assert parse_damage("976\u00a0300") == 976300.0   # thin-space thousands
    assert parse_damage("976 300") == 976300.0
    assert parse_damage("976,3K") == 976300.0


def test_parse_rejects_non_numbers():
    for text in ("", "0", "Wave 1", "99%", "K", ".", "abc", "-5", "1.2.3"):
        assert parse_damage(text) is None, text


def test_fmt_round_trips_through_parse():
    for text in ("976.3K", "13.1M", "250"):
        value = parse_damage(text)
        assert value is not None
        assert parse_damage(fmt(value)) is not None


# ----------------------------------------------------------------- liveness
def test_shown_accepts_a_live_active_popup():
    mem, ic = FakeMem(), None
    it = popup(mem, 0x1000, 0x2000)
    ic = FakeIc(mem)
    assert it.alive(ic) is True
    assert it.shown(ic) is True


def test_destroyed_wrapper_is_not_shown():
    """Native pointer 0 = Unity destroyed it; the string is frozen history."""
    mem = FakeMem()
    it = popup(mem, 0x1000, 0x2000, native=False)
    ic = FakeIc(mem)
    assert it.alive(ic) is False
    assert it.shown(ic) is False


def test_inactive_popup_is_not_shown():
    mem = FakeMem()
    it = popup(mem, 0x1000, 0x2000, active=0)
    ic = FakeIc(mem)
    assert it.alive(ic) is True
    assert it.shown(ic) is False


def test_sample_skips_everything_not_on_screen():
    mem = FakeMem()
    live = popup(mem, 0x1000, 0x2000, "976.3K")
    dead = popup(mem, 0x3000, 0x4000, "123.7K", native=False)
    idle = popup(mem, 0x5000, 0x6000, "123.7K", active=0)
    ic = FakeIc(mem)
    out = sample(ic, [live, dead, idle])
    assert list(out) == [live.addr]
    assert out[live.addr][0] == "976.3K"


def test_sample_can_include_stale_for_diagnostics():
    mem = FakeMem()
    dead = popup(mem, 0x3000, 0x4000, "123.7K", native=False)
    out = sample(FakeIc(mem), [dead], shown_only=False)
    assert out[dead.addr][0] == "123.7K"


def test_rebound_label_is_followed_not_remembered():
    """Pooling re-points `_text`; the number must follow the live label."""
    mem = FakeMem()
    it = popup(mem, 0x1000, 0x2000, "111")
    ic = FakeIc(mem)
    assert sample(ic, [it])[it.addr][0] == "111"

    # the popup is reused for a different label object
    other = 0x3000
    string_at(mem, other + 0x2000, "222")
    mem.put(other + 0x30, struct.pack("<Q", other + 0x2000))
    mem.put(0x1000 + TEXT_REF_OFF, struct.pack("<Q", other))
    out = sample(ic, [it])
    assert out[it.addr][0] == "222"


def test_popup_without_a_label_pointer_is_silent():
    mem = FakeMem()
    it = popup(mem, 0x1000, 0x2000, "111")
    mem.put(0x1000 + TEXT_REF_OFF, struct.pack("<Q", 0))
    it.text_ptr = 0
    assert sample(FakeIc(mem), [it])[it.addr][0] == ""


def test_missing_class_drops_the_cached_miss():
    """A menu-time miss must not hide a class registered on the first hit."""
    from tools.rr_damagefeed import forget_missing

    class FakeIl2Cpp:
        _klass_cache = {"DamageController": None, ".LettersText": None, "GameScreen": 123}

    forget_missing(FakeIl2Cpp(), ["DamageController", "LettersText"])
    assert FakeIl2Cpp.__dict__["_klass_cache"] == {"GameScreen": 123}


def test_forget_missing_tolerates_other_readers():
    from tools.rr_damagefeed import forget_missing

    class Bare:
        pass

    forget_missing(Bare(), ["DamageController"])  # no cache attribute: no crash


# ---------------------------------------------------------------------- feed
def test_baseline_absorbs_strings_already_on_screen():
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("976.3K", 5)})
    assert feed.poll({it.addr: ("976.3K", 5)}, now=1.0) == []
    assert feed.events == []


def test_new_text_is_one_event():
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    events = feed.poll({it.addr: ("13.1M", 2)}, now=2.0)
    assert len(events) == 1
    assert events[0].amount == 13100000.0
    assert events[0].text == "13.1M"
    assert events[0].tick == 2


def test_same_text_rearmed_counts_once():
    """The pool re-uses a label: text `"100"` twice is two hits, not one."""
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0),
              tick_field=Field("HCCD", 0xA4, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert len(feed.poll({it.addr: ("100", 2)}, now=2.0)) == 1
    assert feed.poll({it.addr: ("100", 2)}, now=3.0) == []


def test_unchanged_text_without_tick_is_stable():
    """Without a re-set counter only a text change can be a hit."""
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("100", None)})
    assert feed.poll({it.addr: ("100", None)}, now=2.0) == []
    assert len(feed.poll({it.addr: ("250", None)}, now=3.0)) == 1


def test_blank_reset_is_not_damage():
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0),
              tick_field=Field("HCCD", 0xA4, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert feed.poll({it.addr: ("", 2)}, now=2.0) == []
    assert feed.poll({it.addr: ("0", 3)}, now=3.0) == []


def test_missing_item_is_skipped_not_counted():
    it = Item(addr=0x1000, text_field=Field("Text", 0x30, 0))
    feed = Feed([it])
    feed.baseline({it.addr: ("100", 1)})
    assert feed.poll({}, now=2.0) == []
    assert feed.poll({it.addr: ("100", 1)}, now=3.0) == []


def test_destroyed_popup_never_produces_an_event():
    """The stale-wrapper trap end to end: a frozen string is not a hit."""
    mem = FakeMem()
    dead = popup(mem, 0x3000, 0x4000, "123.7K", tick=1, native=False)
    ic = FakeIc(mem)
    feed = Feed([dead])
    feed.baseline(sample(ic, [dead]))
    assert feed.poll(sample(ic, [dead]), now=2.0) == []


def test_two_popups_are_two_events():
    a = Item(addr=0x1000, text_field=Field("Text", 0x30, 0))
    b = Item(addr=0x2000, text_field=Field("Text", 0x30, 0))
    feed = Feed([a, b])
    feed.baseline({a.addr: ("1", 1), b.addr: ("1", 1)})
    events = feed.poll({a.addr: ("2", 2), b.addr: ("3", 2)}, now=2.0)
    assert [e.amount for e in events] == [2.0, 3.0]