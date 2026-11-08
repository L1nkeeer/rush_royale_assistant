# Offline tests for memory/enemy_health.py.
#
# The sampler reads HP from the enemy's own LettersText label, so the parts
# that can quietly lie are pinned here: '0' is a real HP value, destroyed and
# inactive pool objects are never sampled, a drop counts only on a continuous
# active->active sighting with the same label, and a rise in HP (address
# reuse for a fresh enemy) re-baselines instead of counting negative damage.
# Everything runs against a fake byte space, no game process involved.

from __future__ import annotations

import struct

import pytest

from memory.enemy_health import (
    ACTIVE_OFF,
    GAMEOBJECT_OFF,
    HEALTH_REF_OFF,
    NATIVE_PTR_OFF,
    EnemyHealthSampler,
    EnemyItem,
    HealthFeed,
    parse_health,
    sample,
)
from memory.il2cpp import Field


class FakeMem:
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
                out[lo - addr: hi - addr] = data[lo - base: hi - base]
        return bytes(out)

    def u64(self, addr: int):
        return struct.unpack('<Q', self.read(addr, 8))[0]

    def i32(self, addr: int):
        return struct.unpack('<i', self.read(addr, 4))[0]

    def u8(self, addr: int):
        return self.read(addr, 1)[0]


class FakeIc:
    def __init__(self, mem: FakeMem) -> None:
        self.p = mem

    def read_string(self, addr: int, limit: int = 32) -> str:
        n = self.p.i32(addr + 0x10)
        if n <= 0 or n > limit:
            return ''
        return self.p.read(addr + 0x14, n * 2).decode('utf-16-le', 'replace')


def string_at(mem: FakeMem, addr: int, text: str) -> None:
    mem.put(addr + 0x10, struct.pack('<i', len(text)))
    mem.put(addr + 0x14, text.encode('utf-16-le'))


def enemy(mem: FakeMem, addr: int, text_addr: int, text: str = '1.8M',
          tick: int = 1, active: int = 1, native: bool = True) -> EnemyItem:
    go = addr + 0x8000
    if native:
        mem.put(addr + NATIVE_PTR_OFF, struct.pack('<Q', addr + 0x5000))
        mem.put(addr + 0x5000 + GAMEOBJECT_OFF, struct.pack('<Q', go))
        mem.put(go + ACTIVE_OFF, struct.pack('<B', active))
    str_addr = text_addr + 0x2000
    string_at(mem, str_addr, text)
    mem.put(addr + HEALTH_REF_OFF, struct.pack('<Q', text_addr))
    mem.put(text_addr + 0x30, struct.pack('<Q', str_addr))
    mem.put(text_addr + 0xA4, struct.pack('<i', tick))
    return EnemyItem(
        addr=addr,
        text_field=Field('Text', 0x30, 0),
        health_ptr=text_addr,
        tick_field=Field('HCCD', 0xA4, 0),
        health_ref_off=HEALTH_REF_OFF,
        text_ptr=str_addr,
    )


# --------------------------------------------------------------------- parse
def test_parse_accepts_the_client_formats():
    assert parse_health('895K') == 895000.0
    assert parse_health('1.8M') == 1800000.0
    assert parse_health('627K') == 627000.0
    assert parse_health('25K') == 25000.0
    assert parse_health('1234') == 1234.0


def test_parse_zero_is_a_real_hp_value():
    # Unlike damage popups, where '0' is a pool leftover, an enemy at 0 HP
    # is a dead enemy: the sampler must see it, not skip it.
    assert parse_health('0') == 0.0


def test_parse_rejects_non_labels():
    for text in ('', 'Wave 1', '99%', 'K', '.', '-5', '1.2.3', 'abc'):
        assert parse_health(text) is None, text


# -------------------------------------------------------------------- sample
def test_destroyed_and_inactive_enemies_are_not_sampled():
    mem = FakeMem()
    live = enemy(mem, 0x10000, 0x20000, '895K')
    dead = enemy(mem, 0x30000, 0x40000, '1.8M', native=False)
    idle = enemy(mem, 0x50000, 0x60000, '1.8M', active=0)
    out = sample(FakeIc(mem), [live, dead, idle])
    assert list(out) == [live.addr]
    assert out[live.addr][0] == '895K'
    assert out[live.addr][2] == live.health_ptr


def test_rebound_label_is_followed():
    mem = FakeMem()
    it = enemy(mem, 0x10000, 0x20000, '1.8M')
    ic = FakeIc(mem)
    assert sample(ic, [it])[it.addr][0] == '1.8M'
    other = 0x40000
    string_at(mem, other + 0x2000, '627K')
    mem.put(other + 0x30, struct.pack('<Q', other + 0x2000))
    mem.put(0x10000 + HEALTH_REF_OFF, struct.pack('<Q', other))
    out = sample(ic, [it])
    assert out[it.addr][0] == '627K'
    assert out[it.addr][2] == other


# ---------------------------------------------------------------------- feed
def _item(addr=0x1000, label=0x2000):
    return EnemyItem(addr=addr, text_field=Field('Text', 0x30, 0),
                     tick_field=Field('HCCD', 0xA4, 0), health_ptr=label)


def test_baseline_absorbs_the_hp_already_on_screen():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('1.8M', 1, it.health_ptr)})
    assert feed.poll({it.addr: ('1.8M', 1, it.health_ptr)}, now=1.0) == []
    assert feed.current()[0].hp == 1800000.0


def test_continuous_drop_counts_once():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('1.8M', 1, it.health_ptr)})
    drops = feed.poll({it.addr: ('1.2M', 2, it.health_ptr)}, now=2.0)
    assert len(drops) == 1
    assert drops[0].before == 1800000.0
    assert drops[0].after == 1200000.0
    assert drops[0].drop == pytest.approx(600000.0)
    assert feed.poll({it.addr: ('1.2M', 2, it.health_ptr)}, now=3.0) == []


def test_growth_is_reuse_never_negative_damage():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('627K', 1, it.health_ptr)})
    # Same address, HP went up: a fresh enemy took the pooled slot.
    assert feed.poll({it.addr: ('1.8M', 2, it.health_ptr)}, now=2.0) == []
    # The next drop is measured from the new baseline, not the old one.
    drops = feed.poll({it.addr: ('1.5M', 3, it.health_ptr)}, now=3.0)
    assert len(drops) == 1
    assert drops[0].drop == pytest.approx(300000.0)


def test_gap_breaks_continuity():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('1.8M', 1, it.health_ptr)})
    assert feed.poll({}, now=2.0) == []
    # Reappearing lower is a new baseline: what happened during the gap
    # (death + reuse, or a real kill) cannot be attributed.
    assert feed.poll({it.addr: ('900K', 2, it.health_ptr)}, now=3.0) == []
    drops = feed.poll({it.addr: ('800K', 3, it.health_ptr)}, now=4.0)
    assert len(drops) == 1
    assert drops[0].drop == pytest.approx(100000.0)


def test_rebound_label_breaks_continuity():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('1.8M', 1, 0x2000)})
    assert feed.poll({it.addr: ('900K', 2, 0x9000)}, now=2.0) == []
    drops = feed.poll({it.addr: ('800K', 3, 0x9000)}, now=3.0)
    assert len(drops) == 1


def test_unparseable_text_breaks_continuity():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('1.8M', 1, it.health_ptr)})
    assert feed.poll({it.addr: ('', 2, it.health_ptr)}, now=2.0) == []
    assert feed.poll({it.addr: ('900K', 3, it.health_ptr)}, now=3.0) == []
    assert feed.current() == [] or feed.current()[0].hp == 900000.0


def test_drop_to_zero_counts():
    it = _item()
    feed = HealthFeed([it])
    feed.baseline({it.addr: ('25K', 1, it.health_ptr)})
    drops = feed.poll({it.addr: ('0', 2, it.health_ptr)}, now=2.0)
    assert len(drops) == 1
    assert drops[0].drop == 25000.0


# ------------------------------------------------------------------- sampler
class _StubSampler(EnemyHealthSampler):
    def __init__(self, script, *, ic=None, **kwargs):
        super().__init__(ic=ic if ic is not None else object(), **kwargs)
        self.script = list(script)

    def _find(self):
        return self.script.pop(0) if self.script else []


def test_sampler_collect_baselines_and_poll_accumulates():
    mem = FakeMem()
    it = enemy(mem, 0x10000, 0x20000, '1.8M')
    sampler = _StubSampler([[it]], ic=FakeIc(mem))
    assert sampler.total_hp() is None
    assert sampler.collect() == 1
    assert sampler.total_damage == 0.0
    string_at(mem, 0x20000 + 0x2000, '1.2M')
    drops = sampler.poll()
    assert len(drops) == 1
    assert sampler.total_damage == pytest.approx(600000.0)
    assert sampler.drop_count == 1
    assert sampler.total_hp() == pytest.approx(1200000.0)
    snap = sampler.snapshot()
    assert len(snap) == 1 and snap[0].addr == it.addr
    status = sampler.status()
    assert status['visible'] == 1
    assert status['total_hp'] == pytest.approx(1200000.0)
    assert status['error'] == ''


def test_sampler_reset_forgets_everything():
    mem = FakeMem()
    it = enemy(mem, 0x10000, 0x20000, '1.8M')
    sampler = _StubSampler([[it]], ic=FakeIc(mem))
    sampler.collect()
    string_at(mem, 0x20000 + 0x2000, '1.2M')
    sampler.poll()
    sampler.reset()
    assert sampler.items == []
    assert sampler.total_hp() is None
    assert sampler.total_damage == 0.0
    assert sampler.drop_count == 0
    assert sampler.snapshot() == []
