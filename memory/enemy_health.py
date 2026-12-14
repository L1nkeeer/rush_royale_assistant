'''Enemy HP straight out of the game managed heap (read-only).

Verified on build 2026-10 (external reads only, no injection):

    Random.Game.Controllers.Enemies.EnemyController  one per pooled enemy
        0x070 _health -> Random.Common.Letters.LettersText
    Random.Common.Letters.LettersText
        0x030 Text    System.String   '895K', '1.8M', '0'
        0x0A4 HCCD    int32           re-set counter

This is not a number field: there is no scalar HP on the controller, the
client draws the current HP as a formatted label, the same class the damage
popups use. So the sampler reads that label and parses it with the same
suffixes as the popups. '0' is a real value here (dead), unlike in the popup
feed where '0' is a pool leftover.

Two guards, learned from the pool:

* Only shown enemies are sampled: native pointer != 0 and GameObject
  active. A destroyed wrapper keeps its last label frozen forever, and an
  inactive pooled enemy keeps the HP of a previous fight.
* Continuity is active-to-active only. An enemy absent from one poll, a
  rebound label pointer, or a rise in HP all re-baseline instead of
  counting a drop. A rise means the address was reused for a fresh enemy
  (enemies do not heal); counting it as negative damage would invent HP.
  A drop is counted only when the previous poll saw the same enemy, with
  the same label pointer, active, and the new HP is lower.

The pool is not preallocated, so it is re-enumerated on a timer (a heap
sweep is seconds), while a poll is one string read per visible enemy.
'''

from __future__ import annotations

import contextlib
import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from memory.damage_feed import forget_missing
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

ENEMY_CLASS = 'EnemyController'
ENEMY_NAMESPACE = 'Random.Game.Controllers.Enemies'
HEALTH_FIELD = '_health'
TEXT_CLASS = 'LettersText'
TEXT_FIELD = 'Text'
TICK_FIELD = 'HCCD'

# EnemyController._health on build 2026-10. The live value is always taken
# from the field table; this constant is the documented default and what the
# offline tests build their fake space from.
HEALTH_REF_OFF = 0x70

# Native Unity side, from offsets.json ('unity' block).
_UNITY = unity_spec(None)
NATIVE_PTR_OFF = _UNITY['native_ptr_offset']
GAMEOBJECT_OFF = _UNITY['gameobject_offset']
ACTIVE_OFF = _UNITY['active_offset']

DEFAULT_CAP = 1024
# The pool grows during a match, so it is re-enumerated; each sweep is the
# expensive part, so it runs on a timer instead of every poll.
REFRESH_SEC = 20.0
ERROR_RETRY_SEC = 5.0
ERROR_RETRY_MAX_SEC = 30.0
KEEP_DROPS = 200

SUFFIX = {'k': 1e3, 'm': 1e6, 'b': 1e9, 'к': 1e3, 'м': 1e6, 'б': 1e9}
_NUMBER = re.compile(r'^[0-9]*\.?[0-9]+$')

SAMPLE = Tuple[str, Optional[int], int]


def parse_health(text: str) -> Optional[float]:
    ''''895K' -> 895000.0; '0' -> 0.0; None for anything not an HP label.'''
    if not text:
        return None
    cleaned = text.strip().replace(chr(160), '').replace(' ', '').replace(',', '.')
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
    if value != value or value < 0:
        return None
    return value * multiplier


@dataclass
class EnemyItem:
    '''One pooled enemy: where its HP label lives and what it last showed.'''

    addr: int
    text_field: Field
    health_ptr: int = 0
    tick_field: Optional[Field] = None
    health_ref_off: int = 0
    text_ptr: int = 0
    native_off: int = NATIVE_PTR_OFF
    gameobject_off: int = GAMEOBJECT_OFF
    active_off: int = ACTIVE_OFF
    last_hp: Optional[float] = None
    last_tick: Optional[int] = None
    last_text: str = ''
    last_health_ptr: int = 0
    seen_active: bool = False

    def shown(self, ic: Il2Cpp) -> bool:
        '''Destroyed and inactive enemies hold frozen labels from old fights.'''
        native = ic.p.u64(self.addr + self.native_off) if self.addr else 0
        if not native:
            return False
        go = ic.p.u64(native + self.gameobject_off) or 0
        return ic.p.u8(go + self.active_off) == 1 if go else False

    def label(self, ic: Il2Cpp) -> int:
        '''The LettersText this enemy points at now (pooling re-binds it).'''
        if self.health_ref_off:
            current = ic.p.u64(self.addr + self.health_ref_off) or 0
            if current:
                return current
        return self.health_ptr


@dataclass
class EnemyHp:
    addr: int
    hp: float
    text: str = ''
    tick: Optional[int] = None
    health_ptr: int = 0


@dataclass
class HpDrop:
    at: float
    addr: int
    before: float
    after: float
    drop: float
    text: str = ''


def sample(ic: Il2Cpp, items: List[EnemyItem], shown_only: bool = True) -> Dict[int, SAMPLE]:
    '''One cheap read per enemy: the HP label, the re-set counter, the label pointer.'''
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
                        [(int(it.addr), int(it.addr), int(it.health_ref_off), int(it.health_ptr)) for it in items],
                        int(t_off),
                        int(tk_off) if tk_off is not None else None,
                        int(nat_off),
                        int(go_off),
                        int(act_off),
                        bool(shown_only),
                        32,
                    )
                    for key_addr, text, tick, label in raw:
                        out[int(key_addr)] = (text, tick, int(label))
                    return out
                except Exception:
                    out.clear()
    for item in items:
        if shown_only and not item.shown(ic):
            continue
        label = item.label(ic)
        text_obj = (ic.p.u64(label + item.text_field.offset) or 0) if label else 0
        text = ic.read_string(text_obj, 32) if text_obj else ''
        tick = ic.p.i32(label + item.tick_field.offset) if (label and item.tick_field) else None
        out[item.addr] = (text, tick, label)
    return out


class HealthFeed:
    '''Diffs HP samples and turns continuous falls into damage events.

    Kept free of the process so it can be exercised with plain dicts:
    HealthFeed(items).poll({addr: ('1.8M', 2, label)}, now=1.0).
    '''

    def __init__(self, items: List[EnemyItem]):
        self.items = items
        self.drops: List[HpDrop] = []

    def baseline(self, samples: Dict[int, SAMPLE], items: Optional[List[EnemyItem]] = None) -> None:
        '''Absorb the HP already on screen: it is the starting point, not damage.'''
        for item in (self.items if items is None else items):
            if item.addr not in samples:
                continue
            text, tick, health_ptr = samples[item.addr]
            hp = parse_health(text)
            item.last_text, item.last_tick, item.last_health_ptr = text, tick, health_ptr
            item.last_hp = hp
            item.seen_active = hp is not None

    def poll(self, samples: Dict[int, SAMPLE], now: Optional[float] = None) -> List[HpDrop]:
        now = time.monotonic() if now is None else now
        out: List[HpDrop] = []
        for item in self.items:
            if item.addr not in samples:
                # Not visible this poll: the next sighting is a new baseline,
                # never a drop from a value read before the gap.
                item.seen_active = False
                continue
            text, tick, health_ptr = samples[item.addr]
            hp = parse_health(text)
            if hp is None:
                item.seen_active = False
                item.last_text, item.last_tick, item.last_health_ptr = text, tick, health_ptr
                continue
            if (not item.seen_active) or item.last_hp is None or (item.last_health_ptr and health_ptr and health_ptr != item.last_health_ptr):
                item.last_hp, item.last_text, item.last_tick = hp, text, tick
                item.last_health_ptr = health_ptr
                item.seen_active = True
                continue
            if hp > item.last_hp:
                # Growth is reuse (a fresh enemy at the same address), never
                # negative damage. Re-baseline, count nothing.
                item.last_hp, item.last_text, item.last_tick = hp, text, tick
                item.last_health_ptr = health_ptr
                continue
            if hp < item.last_hp:
                drop = HpDrop(now, item.addr, item.last_hp, hp, item.last_hp - hp, text)
                self.drops.append(drop)
                out.append(drop)
            item.last_hp, item.last_text, item.last_tick = hp, text, tick
            item.last_health_ptr = health_ptr
            item.seen_active = True
        return out

    def current(self) -> List[EnemyHp]:
        out: List[EnemyHp] = []
        for item in self.items:
            if not item.seen_active or item.last_hp is None:
                continue
            out.append(EnemyHp(addr=item.addr, hp=item.last_hp, text=item.last_text, tick=item.last_tick, health_ptr=item.last_health_ptr))
        return out


def _objects_with_class(ic: Il2Cpp, klass: Klass, cap: int = DEFAULT_CAP) -> List[int]:
    '''Addresses whose object header is exactly klass (monitor-checked sweep).'''
    out: List[int] = []
    if _HAVE_RR_CORE:
        h_val = proc_handle(ic)
        if h_val:
            lock = getattr(ic, '_sweep_lock', None)
            try:
                with (lock if lock is not None else contextlib.nullcontext()):
                    return rr_core.scan_instances_py(
                        h_val, int(klass.address), int(cap), True, 0x100000000
                    )
            except Exception:
                pass
    arr = np.array([klass.address], dtype=np.uint64)
    lock = getattr(ic, '_sweep_lock', None)
    with (lock if lock is not None else contextlib.nullcontext()):
        for base, buf in ic.p.iter_regions_parallel(workers=8, types=(MEM_PRIVATE, MEM_MAPPED), max_size=1 << 31):
            usable = len(buf) // 8 * 8
            if usable < 8:
                continue
            q = np.frombuffer(buf[:usable], dtype=np.uint64)
            for i in np.nonzero(q == arr[0])[0]:
                if int(i) + 1 >= len(q) or int(q[int(i) + 1]) != 0:
                    continue
                addr = base + int(i) * 8
                if addr < 0x100000000:
                    continue
                out.append(addr)
                if len(out) >= cap:
                    return out
    return out


def collection(ic: Il2Cpp, cap: int = DEFAULT_CAP, live_only: bool = True, cfg: Optional[dict] = None) -> List[EnemyItem]:
    '''Every pooled enemy whose _health points at a real LettersText.'''
    offs = unity_spec(cfg)
    enemy_klass = ic.find_class(ENEMY_CLASS, ENEMY_NAMESPACE) or ic.find_class(ENEMY_CLASS)
    text_klass = ic.find_class(TEXT_CLASS)
    if enemy_klass is None or text_klass is None:
        forget_missing(ic, [ENEMY_CLASS, TEXT_CLASS])
        missing = [n for n, k in ((ENEMY_CLASS, enemy_klass), (TEXT_CLASS, text_klass)) if k is None]
        raise LookupError(f'class not registered yet: {chr(44).join(missing)} - no enemy has been drawn since the game started')
    health_field = ic.field(enemy_klass, HEALTH_FIELD)
    if health_field is None:
        raise LookupError(f'{ENEMY_CLASS}.{HEALTH_FIELD} not found')
    text_field = ic.field(text_klass, TEXT_FIELD)
    if text_field is None:
        raise LookupError(f'{TEXT_CLASS}.{TEXT_FIELD} not found')
    tick_field = ic.field(text_klass, TICK_FIELD)
    items: List[EnemyItem] = []
    addrs = _objects_with_class(ic, enemy_klass, cap=cap)
    if _HAVE_RR_CORE and addrs:
        h_val = proc_handle(ic)
        if h_val:
            try:
                collected = rr_core.batch_collect_label_items_py(
                    h_val,
                    addrs,
                    int(health_field.offset),
                    int(text_field.offset),
                    TEXT_CLASS,
                    int(offs['native_ptr_offset']),
                    int(offs['gameobject_offset']),
                    int(offs['active_offset']),
                    bool(live_only),
                )
                for enemy_addr, health_addr, text_ptr in collected:
                    items.append(
                        EnemyItem(
                            addr=int(enemy_addr),
                            text_field=text_field,
                            health_ptr=int(health_addr),
                            tick_field=tick_field,
                            health_ref_off=health_field.offset,
                            text_ptr=int(text_ptr),
                            native_off=offs['native_ptr_offset'],
                            gameobject_off=offs['gameobject_offset'],
                            active_off=offs['active_offset'],
                        )
                    )
                return items
            except Exception:
                items.clear()
    seen = set()
    for addr in addrs:
        health = ic.p.u64(addr + health_field.offset) or 0
        if not health:
            continue
        owner = ic.class_of(health)
        if owner is None or owner.name != TEXT_CLASS:
            continue
        if health in seen:
            continue
        seen.add(health)
        item = EnemyItem(addr=addr, text_field=text_field, health_ptr=health, tick_field=tick_field, health_ref_off=health_field.offset, text_ptr=ic.p.u64(health + text_field.offset) or 0, native_off=offs['native_ptr_offset'], gameobject_off=offs['gameobject_offset'], active_off=offs['active_offset'])
        if live_only and not item.shown(ic):
            continue
        items.append(item)
    return items


class EnemyHealthSampler:
    '''Live enemy list, HP diffing and a per-enemy damage total.

    One instance belongs to one match (the caller builds it after the board
    reader connects and drops it on reconnect). Nothing here touches the game
    unless collect()/poll() is called. It never raises into the caller and
    never invents HP: with no visible enemy total_hp() is None, not 0.0.
    '''

    def __init__(self, ic: Il2Cpp, *, cfg: Optional[dict] = None, cap: int = DEFAULT_CAP, refresh_sec: float = REFRESH_SEC, clock: Optional[Callable[[], float]] = None):
        self.ic = ic
        self.cfg = cfg
        self.cap = max(1, int(cap))
        self.refresh_sec = max(0.0, float(refresh_sec))
        self._clock = clock or time.monotonic
        self.items: List[EnemyItem] = []
        self._feed = HealthFeed(self.items)
        self.total_damage = 0.0
        self.drop_count = 0
        self._last: Dict[int, EnemyHp] = {}
        self.visible = 0
        self.polls = 0
        self.collections = 0
        self.collection_ms = 0.0
        self.error = ''
        self._retry_sec = ERROR_RETRY_SEC
        self._started_at: Optional[float] = None
        self._polled_at = 0.0
        self._collected_at: Optional[float] = None

    def _find(self) -> List[EnemyItem]:
        return collection(self.ic, cap=self.cap, live_only=True, cfg=self.cfg)

    def collect(self, live_only: bool = True) -> int:
        '''(Re-)enumerate the pool. Returns how many new enemies were added.'''
        started = time.perf_counter()
        self.collections += 1
        try:
            found = self._find() if live_only else collection(self.ic, cap=self.cap, live_only=False, cfg=self.cfg)
            self.error = ''
            self._retry_sec = ERROR_RETRY_SEC
        except LookupError as exc:
            self.error = str(exc)
            self._retry_sec = min(self._retry_sec * 2.0, ERROR_RETRY_MAX_SEC)
            self._collected_at = self._clock()
            self.collection_ms = (time.perf_counter() - started) * 1000.0
            return 0
        except Exception as exc:
            self.error = str(exc)
            self._retry_sec = min(self._retry_sec * 2.0, ERROR_RETRY_MAX_SEC)
            self._collected_at = self._clock()
            self.collection_ms = (time.perf_counter() - started) * 1000.0
            logger.debug('enemy collection failed', exc_info=True)
            return 0
        known = {it.addr for it in self.items}
        added = [it for it in found if it.addr not in known]
        if added:
            self._feed.baseline(sample(self.ic, added), added)
        self.items.extend(added)
        self._collected_at = self._clock()
        self.collection_ms = (time.perf_counter() - started) * 1000.0
        return len(added)

    def needs_collection(self, now: Optional[float] = None) -> bool:
        now = self._clock() if now is None else now
        if self._collected_at is None:
            return True
        if now < self._collected_at:
            return True
        interval = self._retry_sec if (self.error or not self.items) else self.refresh_sec
        if interval <= 0:
            return False
        return (now - self._collected_at) >= interval

    def reset(self) -> None:
        '''Forget everything for a new match: enemies, drops and totals.'''
        self.items.clear()
        self._feed.drops.clear()
        self.total_damage = 0.0
        self.drop_count = 0
        self._last.clear()
        self.visible = 0
        self._started_at = None
        self._polled_at = 0.0
        self._collected_at = 0.0
        self.polls = 0
        self.collections = 0
        self.collection_ms = 0.0
        self.error = ''
        self._retry_sec = ERROR_RETRY_SEC

    def poll(self, now: Optional[float] = None) -> List[HpDrop]:
        '''One cheap sample of every visible enemy; returns the new HP drops.'''
        now = self._clock() if now is None else now
        if not self.items:
            return []
        try:
            samples = sample(self.ic, self.items)
        except Exception:
            logger.debug('enemy sample failed', exc_info=True)
            return []
        self.visible = len(samples)
        drops = self._feed.poll(samples, now=now)
        if drops:
            for drop in drops:
                self.total_damage += drop.drop
                self.drop_count += 1
            del self._feed.drops[:-KEEP_DROPS]
        self._last = {row.addr: row for row in self._feed.current()}
        if self._started_at is None and samples:
            self._started_at = now
        self._polled_at = now
        self.polls += 1
        return drops

    def snapshot(self) -> List[EnemyHp]:
        '''Current HP of every continuously visible enemy, by address.'''
        return sorted(self._last.values(), key=lambda row: row.addr)

    def total_hp(self) -> Optional[float]:
        '''Sum of visible HP, or None when nothing is measured.'''
        if not self._last:
            return None
        return sum(row.hp for row in self._last.values())

    def status(self) -> dict:
        now = self._clock()
        return {'enemies': len(self.items), 'visible': self.visible, 'total_hp': self.total_hp(), 'total_damage': self.total_damage, 'drop_count': self.drop_count, 'polls': self.polls, 'collections': self.collections, 'collection_ms': self.collection_ms, 'age': (now - self._polled_at) if self._polled_at else None, 'error': self.error}
