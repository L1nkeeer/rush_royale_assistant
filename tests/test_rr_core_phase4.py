"""Phase 4 tests: Rust fast JSON serializer, UTF-16 decode, and snapshot cache."""

from __future__ import annotations

import ctypes
import json
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import rr_core
from app.fast_json import dumps_json
from game.board import Board
from game.game_state import GameState


def _sample_payload() -> dict:
    return {
        "isDesktop": True,
        "title": "Повысить A2 → A1",
        "ctrl": "quote\" slash\\ nl\n tab\t unit\x01",
        "nums": [0, 1, -7, 2.0, -0.0, 1e-5, 1e20, 0.5],
        "flags": [True, False, None],
        "nested": {"emptyList": [], "emptyDict": {}, "tuple": ("a", 1, 2.5)},
        "ru": "Культист · Дриада · Ёжик",
    }


def test_fast_json_matches_stdlib_byte_for_byte():
    payload = _sample_payload()
    assert rr_core.dumps_json_py(payload, False) == json.dumps(payload, ensure_ascii=False)
    assert rr_core.dumps_json_py(payload, True) == json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    )
    assert dumps_json(payload) == json.dumps(payload, ensure_ascii=False)
    assert dumps_json(payload, compact=True) == json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    )


def test_fast_json_falls_back_for_unsupported_objects():
    # non-string dict keys are delegated to the stdlib encoder, which stringifies them
    payload = {1: "x", 2: [True, None]}
    assert rr_core.dumps_json_py(payload, False) is None
    assert dumps_json(payload) == json.dumps(payload, ensure_ascii=False)
    # an unserializable object still raises the same TypeError as json.dumps
    with pytest.raises(TypeError):
        dumps_json({"ok": 1, "bad": {1, 2, 3}})


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only native memory layer")
def test_utf16_string_decode_reads_ascii_cyrillic_and_surrogates():
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    handle = int(k32.GetCurrentProcess() or 0)
    assert handle

    for text in ("1303", "Волна 13/25", "PawnMageCold(Clone)", "A\U0001F600B"):
        units = text.encode("utf-16-le")
        buf = ctypes.create_string_buffer(0x14 + len(units) + 8)
        addr = ctypes.addressof(buf)
        struct.pack_into("<i", buf, 0x10, len(units) // 2)
        ctypes.memmove(addr + 0x14, units, len(units))
        assert rr_core.read_il2cpp_string_py(handle, addr) == text

    # lone surrogate decodes to U+FFFD like str.decode("utf-16-le", "replace")
    raw = b"\x41\x00\x00\xd8\x42\x00"
    buf = ctypes.create_string_buffer(0x14 + len(raw) + 8)
    addr = ctypes.addressof(buf)
    struct.pack_into("<i", buf, 0x10, 3)
    ctypes.memmove(addr + 0x14, raw, len(raw))
    assert rr_core.read_il2cpp_string_py(handle, addr) == "A\ufffdB"


def _make_bridge(tmp_path: Path):
    from tests.test_hybrid_ui_parity import _make_stub_main_window
    from ui.hybrid_bridge import HybridBridge

    mw = _make_stub_main_window(tmp_path)
    return mw, HybridBridge(mw)  # type: ignore[arg-type]


def test_hybrid_bridge_snapshot_cache_invalidates_on_board_and_hand_changes(tmp_path):
    mw, bridge = _make_bridge(tmp_path)
    board = Board()
    board.set_cell(0, "Cultist", rank=2, confidence=0.95)
    board.set_cell(6, "Cultist", rank=2, confidence=0.95)
    board.set_cell(12, "Cultist", rank=2, confidence=0.95)
    board.set_cell(7, "Cultist", rank=2, confidence=0.95)
    board.set_cell(11, "Cultist", rank=2, confidence=0.95)
    gs = GameState(board=board, wave=5, mana=300, summon_cost=100)
    mw.recorder.is_running = True
    mw.latest_game_state = gs

    snap1 = bridge.build_snapshot(include_config=False)
    assert snap1["detectedArchetype"] == "Культист"
    assert [c["slug"] for c in snap1["board"] if c["coord"] == "A1"] == ["cultist"]

    # Same board content must reuse the cached deck/archetype result.
    snap2 = bridge.build_snapshot(include_config=False)
    assert snap2["detectedArchetype"] == snap1["detectedArchetype"]
    assert snap2["detectedDeck"] == snap1["detectedDeck"]

    # Board mutation invalidates the cache and is reflected in the snapshot.
    board.set_cell(0, "Dryad", rank=3, confidence=0.95)
    board.set_cell(6, "EMPTY", rank=0)
    board.set_cell(12, "EMPTY", rank=0)
    board.set_cell(7, "EMPTY", rank=0)
    board.set_cell(11, "EMPTY", rank=0)
    snap3 = bridge.build_snapshot(include_config=False)
    assert snap3["board"][0]["slug"] == "dryad"
    assert snap3["board"][0]["rank"] == 3
    assert snap3["detectedArchetype"] != "Культист"

    # Hand change also invalidates the cache.
    gs.hand_units = ["monk", "monk"]
    snap4 = bridge.build_snapshot(include_config=False)
    assert snap4["detectedArchetype"] == "Монах"


def test_hybrid_bridge_emitted_json_matches_stdlib(tmp_path):
    mw, bridge = _make_bridge(tmp_path)
    board = Board()
    board.set_cell(1, "Dryad", rank=2, confidence=0.96)
    mw.latest_game_state = GameState(board=board, wave=3, mana=150, summon_cost=100)
    payload = bridge.build_snapshot(include_config=False)
    assert bridge.getInitialState() == json.dumps(
        bridge.build_snapshot(include_config=True), ensure_ascii=False
    )
    received = []
    bridge.snapshotUpdated.connect(received.append)
    bridge.emit_snapshot(include_config=False)
    assert received and received[-1] == json.dumps(payload, ensure_ascii=False)
