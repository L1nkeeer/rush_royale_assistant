"""Hand reader: cost parsing, sprite names, slot mapping, cheap cached reads.

Everything here is offline: a sparse fake address space and a small il2cpp
reflection double stand in for `WinRR.exe`.  No sleeps, no game process, no heap
scan on the calling thread.
"""

from __future__ import annotations

import struct

from memory.hand import (
    HandReader,
    HandSlot,
    derive_can_spawn,
    display_name_for,
    parse_cost_text,
    slug_from_key,
    slug_from_sprite,
)
from memory.il2cpp import Field, Klass

PLAYER_NAME = "TestPlayer"
DECK = ["shaman", "witch", "clock", "coldmage", "priestess"]
ICON_NAMES = [
    "PawnWitchDoctor_icon",
    "PawnWitch_icon",
    "PawnMasterDial_icon",
    "PawnMageCold_icon",
    "PawnPriestess_icon",
]
ENEMY_ICONS = ["PawnKnightStatue_icon", "PawnDemonHunter_icon", "PawnDryad_icon"]


# --------------------------------------------------------------------- fakes
class FakeMem:
    """Sparse byte space: reads stop at the first unreadable byte."""

    def __init__(self) -> None:
        self.blocks = []

    def put(self, addr: int, data: bytes) -> None:
        self.blocks.append((int(addr), bytes(data)))

    def read(self, addr: int, size: int) -> bytes:
        addr = int(addr)
        out = bytearray()
        while len(out) < size:
            for base, data in reversed(self.blocks):
                if base <= addr < base + len(data):
                    take = min(size - len(out), base + len(data) - addr)
                    out += data[addr - base : addr - base + take]
                    addr += take
                    break
            else:
                break
        return bytes(out)

    def u32(self, addr: int):
        data = self.read(addr, 4)
        return int.from_bytes(data, "little") if len(data) == 4 else None

    def i32(self, addr: int):
        data = self.read(addr, 4)
        return int.from_bytes(data, "little", signed=True) if len(data) == 4 else None

    def u64(self, addr: int):
        data = self.read(addr, 8)
        return int.from_bytes(data, "little") if len(data) == 8 else None

    def cstr(self, addr: int, limit: int = 64) -> str:
        data = self.read(addr, limit)
        raw = data.split(b"\x00", 1)[0]
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return ""


class FakeIc:
    """Just enough il2cpp reflection for `memory.hand`."""

    def __init__(self) -> None:
        self.p = FakeMem()
        self.classes = {}
        self.tables = {}
        self.parents = {}
        self.objects = {}
        self.scans = 0
        self._next = 0x100000
        self.string_class = self.add_class("String", "System", [])

    # -- allocation ------------------------------------------------------
    def alloc(self, size: int) -> int:
        addr = self._next
        self._next += (size + 0xFFF) & ~0xFFF
        return addr

    def put(self, addr: int, data: bytes) -> None:
        self.p.put(addr, data)

    def add_class(self, name: str, namespace: str, fields, parent=None) -> Klass:
        klass = Klass(self.alloc(0x200), name, namespace)
        self.classes[klass.address] = klass
        self.tables[klass.address] = [Field(n, off, 0) for n, off in fields]
        self.parents[klass.address] = parent.address if parent is not None else 0
        self.objects[klass.address] = []
        return klass

    def add_object(self, klass: Klass) -> int:
        obj = self.alloc(0x200)
        self.put(obj, struct.pack("<Q", klass.address))
        self.objects[klass.address].append(obj)
        return obj

    def add_string(self, text: str) -> int:
        obj = self.add_object(self.string_class)
        self.put(obj + 0x10, struct.pack("<i", len(text)))
        self.put(obj + 0x14, text.encode("utf-16-le"))
        return obj

    def add_array(self, element: Klass, items) -> int:
        array_class = self.find_class(element.name + "[]")
        if array_class is None:
            array_class = self.add_class(element.name + "[]", element.namespace, [])
        obj = self.add_object(array_class)
        self.put(obj + 0x18, struct.pack("<i", len(items)))
        for i, item in enumerate(items):
            self.put(obj + 0x20 + i * 8, struct.pack("<Q", item))
        return obj

    # -- reflection API used by memory.hand -------------------------------
    def find_class(self, name: str, namespace=None):
        for klass in self.classes.values():
            if klass.name == name and (namespace is None or klass.namespace == namespace):
                return klass
        return None

    def fields(self, klass: Klass):
        return self.tables.get(klass.address, [])

    def parent_of(self, klass: Klass):
        ptr = self.parents.get(klass.address, 0)
        return self.classes.get(ptr) if ptr else None

    def all_fields(self, klass: Klass):
        out = []
        seen = set()
        current = klass
        while current is not None and current.address not in seen:
            seen.add(current.address)
            out.extend((current, f) for f in self.fields(current))
            current = self.parent_of(current)
        return out

    def class_of(self, addr: int):
        pointer = self.p.u64(addr)
        return self.classes.get(pointer) if pointer else None

    def instances(self, klass: Klass, limit: int = 256):
        self.scans += 1
        return list(self.objects.get(klass.address, []))[:limit]

    def read_string(self, addr: int, limit: int = 128) -> str:
        if not addr:
            return ""
        n = self.p.i32(addr + 0x10)
        if n is None or n < 0 or n > limit:
            return ""
        raw = self.p.read(addr + 0x14, n * 2)
        if len(raw) < n * 2:
            return ""
        return raw.decode("utf-16-le", "replace")

    def read_field_string(self, obj: int, field: Field) -> str:
        pointer = self.p.u64(obj + field.offset)
        return self.read_string(pointer) if pointer else ""

    def array_len(self, addr: int) -> int:
        if not addr:
            return 0
        n = self.p.i32(addr + 0x18)
        return n if n and 0 < n <= 4096 else 0

    def array(self, addr: int):
        n = self.array_len(addr)
        if not n:
            return []
        raw = self.p.read(addr + 0x20, n * 8)
        return list(struct.unpack("<" + "Q" * (len(raw) // 8), raw[: len(raw) // 8 * 8]))


# ----------------------------------------------------------------------- world
class World:
    def __init__(self, **kwargs) -> None:
        self.ic = FakeIc()
        self.classes = {}
        self.live_screen = 0
        self.stale_screen = 0
        self.dead_screen = 0
        self.prefab_screen = 0
        self.player = 0
        self._build(**kwargs)


def _sprite(ic: FakeIc, sprite_class: Klass, name: str) -> int:
    sprite = ic.add_object(sprite_class)
    native = ic.alloc(0x100)
    text = ic.alloc(len(name) + 1)
    ic.put(text, name.encode("utf-8") + b"\x00")
    ic.put(native + 0x20, struct.pack("<Q", text))
    ic.put(sprite + 0x10, struct.pack("<Q", native))
    return sprite


def _text(ic: FakeIc, text_class: Klass, value: str) -> int:
    obj = ic.add_object(text_class)
    ic.put(obj + 0x10, struct.pack("<Q", ic.add_string(value)))
    return obj


def _unity_view(ic: FakeIc, name: str, active: bool) -> int:
    """Native side of a MonoBehaviour: native object -> GameObject -> name+flag.

    `memory.unity` walks exactly this, and it is what separates a running match
    from the destroyed wrappers and prefabs that also carry a wave label.
    """
    native = ic.alloc(0x100)
    gameobject = ic.alloc(0x100)
    text = ic.alloc(len(name) + 1)
    ic.put(text, name.encode("utf-8") + b"\x00")
    ic.put(gameobject + 0x50, struct.pack("<Q", text))
    ic.put(gameobject + 0x47, b"\x01" if active else b"\x00")
    ic.put(native + 0x20, struct.pack("<Q", gameobject))
    return native


def _build(self: World, *, icons=ICON_NAMES, pawns=None, cost="120", mana="1303",
           wave="Wave 3", interactive=True, use_pawn_container=True) -> None:
    ic = self.ic
    cls = self.classes

    cls["screen"] = ic.add_class(
        "GameScreen", "Random.Game.View",
        [("_playerViews", 0x30), ("_gameOverlayView", 0x38)],
    )
    cls["overlay"] = ic.add_class("GameOverlayView", "Random.Game.View", [("_waveView", 0x20)])
    cls["wave"] = ic.add_class("WaveView", "Random.Game.View", [("_waveText", 0x28)])
    cls["player"] = ic.add_class(
        "PlayerView", "Random.Game.View",
        [
            ("_playerHand", 0x48),
            ("_nicknameText", 0x58),
            ("_spawnButton", 0x60),
            ("_mpText", 0x68),
        ],
    )
    cls["hand"] = ic.add_class(
        "PlayerHandView", "Random.Game.View", [("_playerHandUIController", 0x30)]
    )
    cls["controller"] = ic.add_class(
        "PlayerHandUIController", "Random.Game.Controllers.PlayerHand", [("_strategies", 0x20)]
    )
    cls["strategy"] = ic.add_class(
        "PlayerHandDefaultStrategy",
        "Random.Game.Controllers.PlayerHand.Strategies",
        [("HZHT", 0x38), ("HZHP", 0x40)],
    )
    cls["sprite"] = ic.add_class("Sprite", "UnityEngine", [])
    cls["spawn"] = ic.add_class(
        "SpawnButtonView", "Random.Game.View",
        [("_costText", 0x28), ("_button", 0x30), ("HPXP", 0x110), ("HPXD", 0x130)],
    )
    cls["button"] = ic.add_class("Button", "UnityEngine.UI", [("m_Interactable", 0xD8)])
    cls["text"] = ic.add_class("TextMeshProUGUI", "TMPro", [("m_text", 0x10)])
    cls["pawn"] = ic.add_class(
        "PlayerHandPawn", "",
        [("Level", 0x10), ("AscensionRank", 0x20), ("Fraction", 0x30)],
    )
    cls["config_id"] = ic.add_class(
        "ConfigId`1", "Core.Configs", [("<Id>k__BackingField", 0x10)]
    )

    def build_player(nickname: str, icon_names, pawn_specs):
        player = ic.add_object(cls["player"])
        ic.put(player + 0x48, struct.pack("<Q", 0))  # filled by caller below
        ic.put(player + 0x58, struct.pack("<Q", _text(ic, cls["text"], nickname)))
        ic.put(player + 0x68, struct.pack("<Q", _text(ic, cls["text"], mana)))

        # hand -> controller -> strategy
        strategy = ic.add_object(cls["strategy"])
        sprite_objs = [_sprite(ic, cls["sprite"], name) for name in icon_names]
        if icon_names:
            ic.put(strategy + 0x38, struct.pack("<Q", ic.add_array(cls["sprite"], sprite_objs)))
        if pawn_specs:
            pawn_objs = []
            for raw_id, level, ascension in pawn_specs:
                pawn = ic.add_object(cls["pawn"])
                ic.put(pawn + 0x10, struct.pack("<i", level))
                ic.put(pawn + 0x20, struct.pack("<i", ascension))
                config_id = ic.add_object(cls["config_id"])
                ic.put(config_id + 0x10, struct.pack("<I", raw_id))
                ic.put(pawn + 0x30, struct.pack("<Q", config_id))
                pawn_objs.append(pawn)
            if use_pawn_container:
                ic.put(strategy + 0x40, struct.pack("<Q", ic.add_array(cls["pawn"], pawn_objs)))

        controller = ic.add_object(cls["controller"])
        ic.put(controller + 0x20, struct.pack("<Q", ic.add_array(cls["strategy"], [strategy])))
        hand = ic.add_object(cls["hand"])
        ic.put(hand + 0x30, struct.pack("<Q", controller))
        ic.put(player + 0x48, struct.pack("<Q", hand))

        # spawn button
        button_view = ic.add_object(cls["spawn"])
        ic.put(button_view + 0x28, struct.pack("<Q", _text(ic, cls["text"], cost)))
        button = ic.add_object(cls["button"])
        ic.put(button + 0xD8, b"\x01" if interactive else b"\x00")
        ic.put(button_view + 0x30, struct.pack("<Q", button))
        parsed = parse_cost_text(cost)
        if parsed is not None:
            ic.put(button_view + 0x110, struct.pack("<B", 1) + b"\x00\x00\x00" + struct.pack("<i", parsed))
        ic.put(button_view + 0x130, struct.pack("<B", 1) + b"\x00\x00\x00" + struct.pack("<i", 1))
        ic.put(player + 0x60, struct.pack("<Q", button_view))
        return player

    enemy = build_player("Enemy", ENEMY_ICONS, [])
    ours = build_player(PLAYER_NAME, icons, pawns or [])
    self.player = ours

    def build_screen(wave_text: str, active: bool = True, clone: bool = True,
                     destroy_native: bool = False):
        screen = ic.add_object(cls["screen"])
        overlay = ic.add_object(cls["overlay"])
        wave_view = ic.add_object(cls["wave"])
        ic.put(wave_view + 0x28, struct.pack("<Q", _text(ic, cls["text"], wave_text)))
        ic.put(overlay + 0x20, struct.pack("<Q", wave_view))
        ic.put(screen + 0x38, struct.pack("<Q", overlay))
        ic.put(screen + 0x30, struct.pack("<Q", ic.add_array(cls["player"], [enemy, ours])))
        base = "GameScreen_PVE_Portrait(Clone)" if clone else "GameScreen_PVE_Portrait"
        ic.put(screen + 0x10, struct.pack("<Q", 0 if destroy_native else _unity_view(ic, base, active)))
        return screen

    # A healthy match: one active clone.  Everything else in the heap is what
    # the real client leaves behind.
    self.stale_screen = build_screen("", active=False, clone=False)
    self.dead_screen = build_screen("Wave 3", destroy_native=True)      # managed wrapper, no native object
    self.prefab_screen = build_screen("Wave 3", active=False, clone=False)
    self.live_screen = build_screen(wave)


World._build = _build


def build_world(**kwargs) -> World:
    return World(**kwargs)


def make_reader(world: World, **kwargs) -> HandReader:
    return HandReader(
        world.ic,
        cfg={"hand": {}, "player_name": PLAYER_NAME},
        deck_units=DECK,
        **kwargs,
    )


# ------------------------------------------------------------------ pure logic
def test_cost_text_parses_plain_spaced_and_empty_labels():
    assert parse_cost_text("120") == 120
    assert parse_cost_text("1 200") == 1200
    assert parse_cost_text("1\u00a0030") == 1030
    assert parse_cost_text("1,170") == 1170
    assert parse_cost_text("\u2014") is None
    assert parse_cost_text("") is None
    assert parse_cost_text(None) is None
    assert parse_cost_text("n/a") is None
    assert parse_cost_text("1234567890") is None  # garbage, not a price


def test_sprite_names_map_to_the_configured_deck():
    slugs = [slug_from_sprite(name) for name in ICON_NAMES]
    assert slugs == DECK
    assert slug_from_sprite("PawnMageCold_icon") == "coldmage"
    assert slug_from_sprite("PawnWitchDoctor_icon") == "shaman"
    assert slug_from_sprite("PawnMasterDial_icon") == "clock"
    assert slug_from_sprite("") == ""
    assert display_name_for("coldmage") == "ColdMage"
    assert display_name_for("") == ""


def test_localisation_keys_map_to_slugs():
    # PawnConfig exposes `pawn_..._name`, not a sprite name: feeding those to
    # slug_from_sprite always returned "" and the id mapping never matched.
    assert slug_from_key("pawn_engineer_name") == "engineer"
    assert slug_from_key("pawn_mage_cold_name") == "coldmage"
    assert slug_from_key("pawn_witch_doctor_name") == "shaman"
    assert slug_from_key("pawn_master_dial_name") == "clock"
    assert slug_from_key("PawnMageCold_icon") == ""
    assert slug_from_key("") == ""


def test_can_spawn_derivation_is_honest_about_its_basis():
    assert derive_can_spawn(False, 500, 100) == (False, "button")
    assert derive_can_spawn(True, 500, 100) == (True, "mana>=cost")
    assert derive_can_spawn(True, 50, 100) == (False, "mana>=cost")
    assert derive_can_spawn(True, None, 100) == (None, "unknown")
    assert derive_can_spawn(True, 500, None) == (None, "unknown")


def test_slot_line_and_snapshot_helpers():
    slot = HandSlot(index=0, slug="shaman", display_name="Shaman", level=3, ascension=1)
    assert "Shaman" in slot.line()
    assert slot.to_dict()["slug"] == "shaman"


# --------------------------------------------------------------- full snapshot
def test_live_screen_wins_and_slots_come_from_verified_sprites():
    world = build_world(pawns=[
        (0x720168FC, 12, 1),
        (0x720168FD, 7, 0),
        (0x720168FE, 15, 2),
        (0x720168FF, 9, 0),
        (0x72016900, 11, 1),
    ])
    reader = make_reader(world)

    snap = reader.discover_now()

    assert snap is not None
    assert snap.screen == world.live_screen          # the stale prefab was skipped
    assert snap.player == world.player               # chosen by nickname
    assert [s.slug for s in snap.slots] == DECK
    assert [s.display_name for s in snap.slots] == ["Shaman", "Witch", "Clock", "ColdMage", "Priestess"]
    assert [s.level for s in snap.slots] == [12, 7, 15, 9, 11]
    assert [s.ascension for s in snap.slots] == [1, 0, 2, 0, 1]
    assert all(s.match == "order" for s in snap.slots)
    assert snap.spawn_cost == 120
    assert snap.mana == 1303
    assert snap.can_spawn is True
    assert snap.can_spawn_basis == "mana>=cost"
    assert snap.button_interactable is True
    assert snap.spawn_state == 1
    assert snap.player_name == PLAYER_NAME


def test_empty_hand_is_a_snapshot_not_an_error():
    world = build_world(icons=[], pawns=[], cost="\u2014")
    reader = make_reader(world)

    snap = reader.discover_now()

    assert snap is not None
    assert snap.slots == ()
    assert snap.hand != 0
    assert snap.spawn_cost is None
    assert snap.cost_text == "\u2014"
    assert snap.mana == 1303
    assert snap.can_spawn is None
    assert snap.can_spawn_basis == "unknown"
    assert "hand is empty" in snap.note


def test_disabled_button_is_a_hard_veto_even_with_enough_mana():
    world = build_world(interactive=False)
    reader = make_reader(world)

    snap = reader.discover_now()

    assert snap is not None
    assert snap.button_interactable is False
    assert snap.can_spawn is False
    assert snap.can_spawn_basis == "button"


def test_spawn_cost_falls_back_to_the_nullable_int():
    world = build_world(cost="\u2014")
    # The label is empty but the typed field still carries the price.
    button = world.ic.p.u64(world.player + 0x60)
    world.ic.put(button + 0x110, struct.pack("<B", 1) + b"\x00\x00\x00" + struct.pack("<i", 1030))
    reader = make_reader(world)

    snap = reader.discover_now()

    assert snap is not None
    assert snap.spawn_cost == 1030


def test_read_uses_the_cache_without_touching_the_heap():
    world = build_world(pawns=[(7, 3, 0)] * 5)
    reader = make_reader(world)
    first = reader.discover_now()
    assert first is not None

    world.ic.scans = 0
    snap = reader.read(board_live=True)

    assert snap is not None
    assert world.ic.scans == 0
    assert reader.status()["scans"] == 1
    assert snap.slots[0].level == 3


def test_read_without_a_cache_starts_discovery_but_does_not_scan_inline():
    world = build_world()
    reader = make_reader(world)

    # Pretend a scan just happened, so `ensure_discovery` is rate limited and
    # no thread is started: `read` must still return immediately.
    now = __import__("time").monotonic()
    reader._last_scan = now
    reader._next_attempt = now + 30.0
    snap = reader.read(board_live=True)

    assert snap is None
    assert world.ic.scans == 0


def test_garbage_hand_pointer_degrades_to_an_empty_hand():
    world = build_world(pawns=[(7, 3, 0)] * 5)
    reader = make_reader(world)
    assert reader.discover_now() is not None
    cache = reader._cache
    assert cache is not None

    # A stale hand object (freed between matches, or a bad pointer) must not
    # raise and must not mix the cached slots with a new hand object: the cache
    # is invalidated (the caller's next live read starts a rediscovery).
    cache.hand = 0x10
    cache.icons = ()
    cache.pawns = ()
    cache.ordered_pawns = False

    snap = reader.read(board_live=False)

    assert snap is None
    assert reader._cache is None
    assert isinstance(reader.status()["error"], str)


def test_snapshot_freshness_is_measured_from_the_read():
    import time
    from dataclasses import replace

    world = build_world()
    reader = make_reader(world)
    snap = reader.discover_now()

    assert snap is not None
    assert snap.stamp > 0
    assert snap.fresh(60.0) is True
    assert snap.fresh(-1.0) is False
    stale = replace(snap, stamp=time.monotonic() - 10.0)
    assert stale.fresh(1.5) is False
    assert (time.monotonic() - snap.stamp) < 5.0

# ------------------------------------------------------- dead wrappers, prefabs
def test_wave_text_alone_is_not_liveness():
    """A destroyed screen keeps its last wave label - it must never be chosen.

    Measured live: 578 of 1444 GameScreen wrappers had a null native pointer and
    851 were inactive prefabs; both kinds still answered with an old wave text and
    froze mana/hand at the last value of a finished match.
    """
    world = build_world()
    reader = make_reader(world)

    assert reader._screen_live(world.dead_screen) is False     # native object gone
    assert reader._screen_live(world.prefab_screen) is False   # inactive prefab
    assert reader._screen_live(world.live_screen) is True
    # the dead wrapper still hands back the same wave label as the live one
    assert reader._wave_text(world.dead_screen) == reader._wave_text(world.live_screen)


def test_discovery_skips_dead_and_inactive_screens_with_wave_text():
    world = build_world()
    reader = make_reader(world)

    snap = reader.discover_now()

    assert snap is not None
    assert snap.screen == world.live_screen
    assert snap.screen not in (world.dead_screen, world.prefab_screen)


def test_no_active_screen_means_no_snapshot():
    world = build_world()
    # The match ends: Unity destroys the native object behind the live screen.
    world.ic.put(world.live_screen + 0x10, struct.pack("<Q", 0))
    reader = make_reader(world)

    assert reader.discover_now() is None
    assert "no live GameScreen" in reader.status()["error"]


def test_a_screen_that_dies_mid_read_is_forgotten():
    world = build_world()
    reader = make_reader(world)
    assert reader.discover_now() is not None

    world.ic.put(world.live_screen + 0x10, struct.pack("<Q", 0))

    assert reader.read(board_live=False) is None
    assert reader.status()["screen"] == 0


def test_allow_stale_still_inspects_a_finished_match():
    """Probe tools may ask for the leftovers explicitly; the live loop never does."""
    world = build_world()
    world.ic.put(world.live_screen + 0x10, struct.pack("<Q", 0))
    reader = make_reader(world)

    snap = reader.discover_now(allow_stale=True)

    assert snap is not None
    assert snap.screen == world.dead_screen   # hand + wave text, in heap order
    assert [s.slug for s in snap.slots] == DECK
    assert reader.read(board_live=False) is None  # the live path still refuses it

def test_unmatched_nickname_does_not_fall_back_to_the_opponent_hand():
    """The screen array is [enemy, ours].  Caching player[0] when the nickname
    has not rendered yet made the bot spawn from the enemy hand and read the
    enemy mana for the whole match."""
    world = build_world()
    reader = HandReader(
        world.ic,
        cfg={"hand": {}, "player_name": "совсем другой ник"},
        deck_units=[],
    )
    assert reader._scan_screen(world.live_screen, require_live=True) is None
    assert reader.discover_now() is None
