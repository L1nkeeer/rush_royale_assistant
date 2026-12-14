"""End-to-end verification of `rr_core` 2.0 scanners, IL2CPP reflection, and batched readers.

Runs against the current Windows process via real `OpenProcess` + `VirtualQueryEx` +
`ReadProcessMemory` syscalls on in-process `ctypes` buffers (read-only, no game needed).
"""

from __future__ import annotations

import os
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only native memory layer")

import rr_core  # noqa: E402
from memory.board_reader import BoardMemory  # noqa: E402
from memory.damage_feed import collection as collect_popups, sample as sample_popups  # noqa: E402
from memory.dps import DamageStats, dict_entries, pawn_ids, resolve_key_field  # noqa: E402
from memory.enemy_health import collection as collect_enemies, sample as sample_enemies  # noqa: E402
from memory.hand import HandReader  # noqa: E402
from memory.il2cpp import Il2Cpp  # noqa: E402
from memory.signals import SignalReader  # noqa: E402
from memory.winmem import Process  # noqa: E402
from tools.bench_rust_core import ProcessArena, _build_synthetic_world  # noqa: E402


def test_scan_buffer_strings_boundary_and_case_insensitive():
    buf = (
        b"\x00BoardSlotController\x00"
        b"PrefixBoardSlotController\x00"
        b"gamescreen\x00"
        b"\x00PawnController\x00"
    )
    hits = rr_core.scan_buffer_strings(
        0x1000,
        buf,
        ["BoardSlotController", "GameScreen", "PawnController", "Slot"],
    )
    assert hits == [
        (0x1001, "BoardSlotController"),
        (0x102F, "gamescreen"),
        (0x103B, "PawnController"),
    ]


def test_scan_buffer_pointers_matches_all_qwords():
    p1 = 0x0000_1122_3344_5566
    p2 = 0x0000_AABB_CCDD_EEFF
    raw = bytearray(64)
    raw[8:16] = p1.to_bytes(8, "little")
    raw[40:48] = p2.to_bytes(8, "little")
    targets = [p1 + i * 8 for i in range(40)] + [p2]
    hits = rr_core.scan_buffer_pointers(0x8000, bytes(raw), targets)
    assert hits == [(0x8008, p1), (0x8028, p2)]


def test_end_to_end_native_readers_against_self_process():
    arena = ProcessArena()
    world = _build_synthetic_world(arena)
    proc = Process(os.getpid())
    try:
        ic = Il2Cpp(proc)

        # 1. IL2CPP exact discovery + bulk fields
        resolved = ic.find_exact_many(
            [
                ("BenchBoardSlotController", "Random.Game.Controllers"),
                ("BenchPawnController", "Random.Game.Controllers.Pawns"),
                ("BenchGameScreen", "Random.Game.View"),
                ("NonExistentBenchClass", "Random.Game"),
            ]
        )
        k_board = resolved[("BenchBoardSlotController", "Random.Game.Controllers")]
        k_pawn = resolved[("BenchPawnController", "Random.Game.Controllers.Pawns")]
        k_screen = resolved[("BenchGameScreen", "Random.Game.View")]
        assert k_board is not None and k_board.address == world["board_slot_klass"]
        assert k_pawn is not None and k_pawn.address == world["pawn_klass"]
        assert k_screen is not None and k_screen.address == world["screen_klass"]
        assert resolved[("NonExistentBenchClass", "Random.Game")] is None

        # 2. Instance scan
        inst = ic.instances(k_board, limit=100)
        for obj in world["board_objs"]:
            assert obj in inst

        # 3. BoardMemory batched groups & cell read
        bm = BoardMemory()
        bm.proc = proc
        bm.ic = ic
        bm._board_klass = k_board
        bm._unit_klass = k_pawn
        bm._board_fields = bm._resolve(
            k_board,
            {"index": "HLMZ", "group": "HLMX", "slot": "_slotController", "link": "<HLMC>k__BackingField"},
        )
        bm._unit_fields = bm._resolve(k_pawn, {"slot": "<HZHM>k__BackingField", "type": "HZHB"})
        bm._board_objs = list(world["board_objs"])
        units = bm.read_units(exhaustive=False)
        assert len(units) == 15
        assert units[0].type_id in ("coldmage", "witch", "clock", "shaman", "priestess")
        assert all(u.rank_known for u in units)

        # 4. SignalReader batched read_screen
        sig_cfg = {
            "signals": {
                "screen_class": "BenchGameScreen",
                "screen_namespace": "Random.Game.View",
                "screen_players": "_playerViews",
                "screen_overlay": "_gameOverlayView",
                "screen_game_over": "_gameOver",
                "player_nickname": "_nicknameText",
                "player_mana": "_mpText",
                "overlay_wave_view": "_waveView",
                "wave_text": "_waveText",
                "wave_counter": "_waveCounterText",
                "time_left": "_timeLeftText",
                "boss_name": "_bossName",
                "screen_pve_waves": "_pveDungeonWavesView",
                "pve_waves_count": "_wavesCountText",
                "pve_waves_progress": "_wavesProgressText",
                "screen_endless_wave": "_pveDungeonEndlessWaveView",
                "endless_time": "_timeText",
                "endless_boss_time": "_bossTimeText",
                "player_hero_ability": "_heroAbilityButton",
                "hero_charge_progress": "_chargeProgress",
                "hero_fill_member": "m_FillAmount",
                "player_battle_skills": "_battleSkillsView",
                "battle_spell_view": "_battleSpellView",
                "battle_spell_filler": "_filler",
                "battle_spell_button": "_button",
                "spell_fill_member": "m_FillAmount",
                "button_interactable_member": "m_Interactable",
            }
        }
        sig = SignalReader(ic, cfg=sig_cfg, player_name="BenchPlayer")
        snap_sig = sig.read_screen(world["screen"])
        assert snap_sig is not None
        assert snap_sig.mana == 1303
        assert snap_sig.opponent_mana == 500
        assert (snap_sig.wave, snap_sig.wave_total) == (13, 25)
        assert snap_sig.time_left == ".02:30"
        assert snap_sig.boss_time == ".00:45"
        assert snap_sig.hero_charge == pytest.approx(0.75)
        assert snap_sig.hero_ready is False
        assert snap_sig.battle_spell_ready is True
        assert snap_sig.game_over is False

        # 5. HandReader batched read
        hand_cfg = {
            "hand": {
                "player_view_class": "BenchPlayerView",
                "player_view_namespace": "Random.Game.View",
                "player_hand_field": "_playerHand",
                "hand_view_class": "BenchPlayerHandView",
                "hand_pawn_class": "BenchPlayerHandPawn",
                "spawn_button_field": "_spawnButton",
                "spawn_cost_field": "_costText",
            },
            "signals": sig_cfg["signals"],
        }
        hand = HandReader(ic, cfg=hand_cfg, player_name="BenchPlayer", deck_units=["shaman", "witch"])
        hand._cache = hand._scan_screen(world["screen"], require_live=True)
        snap_hand = hand.read(board_live=False)
        assert snap_hand is not None
        assert snap_hand.spawn_cost == 120
        assert snap_hand.mana == 1303
        assert snap_hand.can_spawn is True
        assert list(snap_hand.unit_slugs()) == ["shaman", "witch", "clock", "coldmage", "priestess"]
        assert [s.level for s in snap_hand.slots] == [10, 11, 12, 13, 14]

        # 6. DamageStats batched dict + pawn stats + key resolution
        entries = dict_entries(ic, world["dict_addr"], limit=64)
        assert len(entries) == 15
        dps_cfg = {
            "stats": {
                "class": "BenchPlayerStatisticsData",
                "namespace": "Random.Game.Model.Statistics.Data",
                "damage_total_field": "_damageTotal",
                "pawn_stats_field": "_pawnStatistics",
                "pawn_class": "BenchPawnStatistics",
                "pawn_namespace": "Random.Game.Model.Statistics",
            }
        }
        dps = DamageStats(ic, cfg=dps_cfg)
        dps._klass = ic.find_class("BenchPlayerStatisticsData", "Random.Game.Model.Statistics.Data")
        dps._stats_fields = {f.name: f for f in ic.fields(dps._klass)}
        dps._addr = world["stats_obj"]
        dps._addr_at = time.monotonic()
        rows = dps.snapshot()
        assert len(rows) == 15
        assert rows[0].damage == pytest.approx(139000.0)
        assert rows[0].source("damage") == "_total"

        keys = {r.key for r in rows}
        rk = resolve_key_field(ic, units, keys, klass=k_pawn)
        assert rk is not None and rk.field.name == "HZCI"
        pids = pawn_ids(ic, units, rk.field, width=rk.width)
        assert len(pids) == 15

        # 7. Damage feed & Enemy health batched sample
        pop_samples = sample_popups(ic, world["popup_items"], shown_only=True)
        assert len(pop_samples) == 140
        en_samples = sample_enemies(ic, world["enemy_items"], shown_only=True)
        assert len(en_samples) == 80
    finally:
        proc.close()
