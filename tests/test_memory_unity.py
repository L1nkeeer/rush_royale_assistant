"""Liveness of a managed object: destroyed wrapper vs inactive prefab vs live.

The bug this covers: `GameScreen` wrappers stay readable after the native object
is destroyed, so a finished match kept reporting a frozen mana and an old hand.
`memory.unity` is the single place that decides "is this object still a view".
"""

import struct

from memory.unity import (
    DEFAULTS,
    cstring,
    inspect,
    is_destroyed,
    is_live,
    spec,
)


class FakeMem:
    """Sparse address space; reads stop at the first hole."""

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

    def u64(self, addr: int):
        data = self.read(addr, 8)
        return int.from_bytes(data, "little") if len(data) == 8 else None


class FakeIc:
    def __init__(self) -> None:
        self.p = FakeMem()

    def put(self, addr: int, data: bytes) -> None:
        self.p.put(addr, data)


def _managed(ic: FakeIc, native: int) -> int:
    obj = 0x2000000 + (native & 0xFFF)
    ic.put(obj + 0x10, struct.pack("<Q", native))
    return obj


def _gameobject(ic: FakeIc, name: str, active=None, address: int = 0x3000000) -> int:
    ic.put(address + 0x20, b"\x00" * 8)  # not used, keeps the block present
    if name:
        text = address + 0x100
        ic.put(text, name.encode("utf-8") + b"\x00")
        ic.put(address + 0x50, struct.pack("<Q", text))
    if active is not None:
        ic.put(address + 0x47, b"\x01" if active else b"\x00")
    return address


def _native(ic: FakeIc, gameobject: int) -> int:
    native = 0x4000000
    ic.put(native + 0x20, struct.pack("<Q", gameobject))
    return native


# ------------------------------------------------------------------- offsets
def test_spec_reads_hex_strings_from_config_and_falls_back():
    assert spec(None) == {k: int(v, 0) for k, v in DEFAULTS.items()}
    assert spec({}) == spec(None)
    assert spec({"unity": {"active_offset": "0x48"}})["active_offset"] == 0x48
    assert spec({"unity": {"active_offset": 0x50}})["active_offset"] == 0x50
    # garbage in config must not kill the reader
    assert spec({"unity": {"name_offset": "nonsense"}})["name_offset"] == 0x50
    assert spec({"unity": "not-a-dict"}) == spec(None)


# ------------------------------------------------------------------ liveness
def test_destroyed_wrapper_is_not_alive():
    ic = FakeIc()
    obj = _managed(ic, native=0)  # native pointer nulled by Unity
    view = inspect(ic, obj)
    assert view.alive is False
    assert view.live is False
    assert view.name == ""
    assert is_live(ic, obj) is False
    assert is_destroyed(ic, obj) is True


def test_inactive_prefab_is_alive_but_not_live():
    ic = FakeIc()
    go = _gameobject(ic, "GameScreen_PVE_Portrait", active=False)
    obj = _managed(ic, _native(ic, go))
    view = inspect(ic, obj)
    assert view.alive is True
    assert view.active is False
    assert view.live is False
    assert view.name == "GameScreen_PVE_Portrait"
    assert is_destroyed(ic, obj) is False


def test_active_clone_is_live_and_carries_its_name():
    ic = FakeIc()
    go = _gameobject(ic, "GameScreen_PVE_Portrait(Clone)", active=True)
    obj = _managed(ic, _native(ic, go))
    view = inspect(ic, obj)
    assert view.live is True
    assert view.name.endswith("(Clone)")
    assert is_live(ic, obj) is True


def test_unreadable_active_byte_is_unknown_not_dead():
    """A moved offset must degrade to the old behaviour, not blind the reader."""
    ic = FakeIc()
    go = _gameobject(ic, "GameScreen_PVE_Portrait(Clone)", active=None)
    obj = _managed(ic, _native(ic, go))
    view = inspect(ic, obj)
    assert view.active is None
    assert view.live is True


def test_missing_gameobject_and_bad_pointers_are_survivable():
    ic = FakeIc()
    obj = _managed(ic, native=0x5555000)  # native object, no GameObject
    view = inspect(ic, obj)
    assert view.native == 0x5555000
    assert view.gameobject == 0
    assert view.alive is False
    assert inspect(ic, 0).live is False
    assert is_live(ic, 0xFFFFFFFF) is False  # unmapped address


def test_cstring_stops_at_nul_and_survives_garbage():
    ic = FakeIc()
    ic.put(0x9000000, b"PawnMageCold\x00leftovers")
    assert cstring(ic, 0x9000000) == "PawnMageCold"
    ic.put(0x9001000, b"\xff\xfe\xfd\x00")
    assert cstring(ic, 0x9001000) == ""
    assert cstring(ic, 0) == ""
    assert cstring(ic, 0xDEAD0000) == ""
