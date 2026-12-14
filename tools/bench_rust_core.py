"""Benchmark suite for Phase 1..4 `rr_core` & memory optimizations.

Runs real Win32 `OpenProcess` + `VirtualQueryEx` + `ReadProcessMemory` against
synthetic IL2CPP/Unity structures hosted inside this process's address space
(or against a live `WinRR.exe` if ``--live`` is passed).

Usage:
    python tools/bench_rust_core.py
    python tools/bench_rust_core.py --json
    python tools/bench_rust_core.py --live
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import rr_core  # noqa: E402
from memory.board_reader import BoardMemory  # noqa: E402
from memory.damage_feed import (  # noqa: E402
    ACTIVE_OFF,
    GAMEOBJECT_OFF,
    NATIVE_PTR_OFF,
    TEXT_REF_OFF,
    Item as PopupItem,
    sample as sample_popups,
)
from memory.dps import (  # noqa: E402
    COUNT_OFF,
    ENTRIES_OFF,
    ENTRY_ARRAY_DATA_OFF,
    ENTRY_ARRAY_LEN_OFF,
    DamageStats,
    DictEntry,
    read_pawn,
)
from memory.enemy_health import (  # noqa: E402
    HEALTH_REF_OFF,
    EnemyItem,
    sample as sample_enemies,
)
from memory.hand import HandReader  # noqa: E402
from memory.il2cpp import (  # noqa: E402
    ARRAY_DATA_OFF,
    ARRAY_LEN_OFF,
    CLASS_BYVAL_OFF,
    CLASS_NAME_OFF,
    CLASS_NS_OFF,
    FIELD_NAME_OFF,
    FIELD_OFFSET_OFF,
    FIELD_PARENT_OFF,
    Il2Cpp,
)
from memory.signals import SignalReader  # noqa: E402
from memory.winmem import Process  # noqa: E402


class ProcessArena:
    """Allocates real readable/writable memory blocks inside the current process."""

    def __init__(self) -> None:
        self._keepalive: List[ctypes.Array[ctypes.c_char]] = []

    def alloc(self, size: int) -> int:
        buf = ctypes.create_string_buffer(size)
        self._keepalive.append(buf)
        return ctypes.addressof(buf)

    def put(self, addr: int, data: bytes) -> None:
        ctypes.memmove(addr, data, len(data))

    def cstr(self, text: str) -> int:
        raw = b"\x00" + text.encode("utf-8") + b"\x00"
        addr = self.alloc(len(raw))
        self.put(addr, raw)
        return addr + 1

    def il2cpp_string(self, text: str, str_klass: int) -> int:
        u16 = text.encode("utf-16-le")
        obj = self.alloc(0x18 + len(u16) + 4)
        self.put(obj, struct.pack("<Q", str_klass))
        self.put(obj + 0x10, struct.pack("<i", len(text)))
        if u16:
            self.put(obj + 0x14, u16)
        return obj

    def il2cpp_array(self, arr_klass: int, items: List[int]) -> int:
        obj = self.alloc(0x20 + len(items) * 8)
        self.put(obj, struct.pack("<Q", arr_klass))
        self.put(obj + ARRAY_LEN_OFF, struct.pack("<i", len(items)))
        for i, item in enumerate(items):
            self.put(obj + ARRAY_DATA_OFF + i * 8, struct.pack("<Q", item))
        return obj

    def unity_view(self, name: str, active: bool = True) -> int:
        native = self.alloc(0x40)
        go = self.alloc(0x80)
        name_ptr = self.cstr(name)
        self.put(go + 0x50, struct.pack("<Q", name_ptr))
        self.put(go + 0x47, b"\x01" if active else b"\x00")
        self.put(native + 0x20, struct.pack("<Q", go))
        return native

    def make_class(
        self,
        name: str,
        namespace: str,
        fields: List[tuple[str, int]],
        member_off: int = 0x80,
    ) -> int:
        klass = self.alloc(0x200)
        self.put(klass + CLASS_NAME_OFF, struct.pack("<Q", self.cstr(name)))
        self.put(klass + CLASS_NS_OFF, struct.pack("<Q", self.cstr(namespace)))
        if fields:
            arr = self.alloc(len(fields) * 0x20 + 0x20)
            for idx, (fname, foff) in enumerate(fields):
                entry = arr + idx * 0x20
                self.put(entry + FIELD_NAME_OFF, struct.pack("<Q", self.cstr(fname)))
                self.put(entry + FIELD_PARENT_OFF, struct.pack("<Q", klass))
                self.put(entry + FIELD_OFFSET_OFF, struct.pack("<i", foff))
            self.put(klass + member_off, struct.pack("<Q", arr))
        else:
            self.put(klass + CLASS_BYVAL_OFF, struct.pack("<Q", klass))
        return klass

    def make_dict(self, pairs: List[tuple[int, int]]) -> int:
        cap = max(1, len(pairs))
        entries = self.alloc(0x20 + cap * 0x18)
        self.put(entries + ENTRY_ARRAY_LEN_OFF, struct.pack("<I", cap))
        for i, (k, v) in enumerate(pairs):
            self.put(
                entries + ENTRY_ARRAY_DATA_OFF + i * 0x18,
                struct.pack("<IIqQ", i + 1, 0xFFFFFFFF, k, v),
            )
        header = self.alloc(0x40)
        self.put(header + ENTRIES_OFF, struct.pack("<Q", entries))
        self.put(header + COUNT_OFF, struct.pack("<I", len(pairs)))
        return header


def _build_synthetic_world(arena: ProcessArena) -> Dict[str, Any]:
    str_klass = arena.make_class("BenchString", "System", [])
    tmp_klass = arena.make_class("BenchTMP", "TMPro", [("m_text", 0x10)])
    letters_klass = arena.make_class("BenchLettersText", "Random.Common.Letters", [("Text", 0x30), ("HCCD", 0xA4)])
    img_klass = arena.make_class("BenchImage", "UnityEngine.UI", [("m_FillAmount", 0xFC)])
    btn_klass = arena.make_class("BenchButton", "UnityEngine.UI", [("m_Interactable", 0xD8)])
    sprite_klass = arena.make_class("Sprite", "UnityEngine", [])

    board_slot_klass = arena.make_class(
        "BenchBoardSlotController",
        "Random.Game.Controllers",
        [
            ("HLMZ", 0x20),
            ("HLMX", 0x28),
            ("_slotController", 0x30),
            ("<HLMC>k__BackingField", 0x38),
        ],
    )
    slot_klass = arena.make_class(
        "BenchSlotController",
        "Random.Game.Controllers",
        [("_mergeText", 0x20), ("<HZSJ>k__BackingField", 0x28)],
    )
    pawn_klass = arena.make_class(
        "BenchPawnController",
        "Random.Game.Controllers.Pawns",
        [("<HZHM>k__BackingField", 0x20), ("HZHB", 0x28), ("HZCI", 0x30)],
    )
    screen_klass = arena.make_class(
        "BenchGameScreen",
        "Random.Game.View",
        [
            ("_playerViews", 0x30),
            ("_gameOverlayView", 0x38),
            ("_pveDungeonWavesView", 0x40),
            ("_pveDungeonEndlessWaveView", 0x48),
            ("_gameOver", 0x50),
        ],
    )
    overlay_klass = arena.make_class(
        "BenchGameOverlayView",
        "Random.Game.View",
        [("_waveView", 0x20), ("_bossName", 0x28), ("_timeLeftText", 0x30)],
    )
    wave_klass = arena.make_class("BenchWaveView", "Random.Game.View", [("_waveText", 0x20)])
    pve_waves_klass = arena.make_class(
        "BenchPveWavesView",
        "Random.Game.View",
        [("_wavesCountText", 0x20), ("_wavesProgressText", 0x28)],
    )
    endless_klass = arena.make_class(
        "BenchEndlessWaveView",
        "Random.Game.View",
        [("_timeText", 0x20), ("_bossTimeText", 0x28)],
    )
    game_over_klass = arena.make_class("BenchGameOverView", "Random.Game.View", [])
    player_klass = arena.make_class(
        "BenchPlayerView",
        "Random.Game.View",
        [
            ("_nicknameText", 0x20),
            ("_mpText", 0x28),
            ("_heroAbilityButton", 0x30),
            ("_battleSkillsView", 0x38),
            ("_playerHand", 0x40),
            ("_spawnButton", 0x48),
        ],
    )
    hero_klass = arena.make_class("BenchHeroAbilityView", "Random.Game.View", [("_chargeProgress", 0x30)])
    skills_klass = arena.make_class("BenchBattleSkillsView", "Random.Game.View", [("_battleSpellView", 0x28)])
    spell_klass = arena.make_class(
        "BenchBattleSpellView", "Random.Game.View", [("_filler", 0x28), ("_button", 0x30)]
    )
    hand_view_klass = arena.make_class("BenchPlayerHandView", "Random.Game.View", [("_playerHandUIController", 0x30)])
    hand_ctrl_klass = arena.make_class("BenchHandCtrl", "Random.Game.Controllers", [("_strategies", 0x20)])
    strategy_klass = arena.make_class("BenchDefaultStrategy", "Random.Game.Controllers", [("HZHT", 0x38), ("HZHP", 0x40)])
    hand_pawn_klass = arena.make_class(
        "BenchPlayerHandPawn", "", [("Level", 0x10), ("AscensionRank", 0x20), ("Fraction", 0x30)]
    )
    spawn_btn_klass = arena.make_class(
        "BenchSpawnButtonView",
        "Random.Game.View",
        [("_costText", 0x28), ("_button", 0x30), ("HPXP", 0x110), ("HPXD", 0x130)],
    )
    stats_klass = arena.make_class(
        "BenchPlayerStatisticsData",
        "Random.Game.Model.Statistics.Data",
        [("_damageTotal", 0x18), ("_pawnStatistics", 0x28)],
    )
    pawn_stats_klass = arena.make_class(
        "BenchPawnStatistics",
        "Random.Game.Model.Statistics",
        [
            ("_damageModel", 0x10),
            ("_criticalModel", 0x18),
            ("_healModel", 0x20),
            ("_mergeLevel", 0x28),
            ("_mergeAmount", 0x2C),
            ("_summonAmount", 0x30),
        ],
    )
    dmg_model_klass = arena.make_class(
        "BenchDamageModel", "Random.Game.Model.Statistics", [("_count", 0x10), ("_value", 0x14), ("_total", 0x18)]
    )
    popup_klass = arena.make_class("BenchDamageController", "Random.Game.Controllers", [("_text", TEXT_REF_OFF)])
    enemy_klass = arena.make_class("BenchEnemyController", "Random.Game.Controllers.Enemies", [("_health", HEALTH_REF_OFF)])

    def make_tmp(txt: str) -> int:
        obj = arena.alloc(0x40)
        arena.put(obj, struct.pack("<Q", tmp_klass))
        arena.put(obj + 0x10, struct.pack("<Q", arena.il2cpp_string(txt, str_klass)))
        return obj

    # 15 board slots + pawns
    prefabs = ["PawnMageCold(Clone)", "PawnWitch(Clone)", "PawnMasterDial(Clone)", "PawnWitchDoctor(Clone)", "PawnPriestess(Clone)"]
    board_objs: List[int] = []
    pawn_objs: List[int] = []
    for idx in range(15):
        bs = arena.alloc(0x60)
        arena.put(bs, struct.pack("<Q", board_slot_klass))
        dbg = arena.il2cpp_string(f"Player: BenchPlayer index: {idx}, isEffectSlot: False", str_klass)
        arena.put(bs + 0x20, struct.pack("<Q", dbg))
        arena.put(bs + 0x28, struct.pack("<i", 1))
        slot = arena.alloc(0x40)
        arena.put(slot, struct.pack("<Q", slot_klass))
        arena.put(slot + 0x20, struct.pack("<Q", make_tmp(str((idx % 5) + 1))))
        pawn = arena.alloc(0x60)
        arena.put(pawn, struct.pack("<Q", pawn_klass))
        arena.put(pawn + 0x10, struct.pack("<Q", arena.unity_view(prefabs[idx % len(prefabs)], active=True)))
        arena.put(pawn + 0x20, struct.pack("<Q", slot))
        arena.put(pawn + 0x28, struct.pack("<i", 9105))
        arena.put(pawn + 0x30, struct.pack("<i", 100 + idx))
        arena.put(slot + 0x28, struct.pack("<Q", pawn))
        arena.put(bs + 0x30, struct.pack("<Q", slot))
        arena.put(bs + 0x38, struct.pack("<Q", bs))  # linked non-null
        board_objs.append(bs)
        pawn_objs.append(pawn)

    # GameScreen + Players + Hand
    def make_player(nick: str, mana_str: str) -> tuple[int, int, int, int, List[int], List[int]]:
        pl = arena.alloc(0x80)
        arena.put(pl, struct.pack("<Q", player_klass))
        arena.put(pl + 0x20, struct.pack("<Q", make_tmp(nick)))
        arena.put(pl + 0x28, struct.pack("<Q", make_tmp(mana_str)))

        hero_view = arena.alloc(0x50)
        arena.put(hero_view, struct.pack("<Q", hero_klass))
        arena.put(hero_view + 0x10, struct.pack("<Q", arena.unity_view("HeroAbility", active=True)))
        charge_img = arena.alloc(0x110)
        arena.put(charge_img, struct.pack("<Q", img_klass))
        arena.put(charge_img + 0xFC, struct.pack("<f", 0.75))
        arena.put(hero_view + 0x30, struct.pack("<Q", charge_img))
        arena.put(pl + 0x30, struct.pack("<Q", hero_view))

        skills = arena.alloc(0x40)
        arena.put(skills, struct.pack("<Q", skills_klass))
        spell_view = arena.alloc(0x40)
        arena.put(spell_view, struct.pack("<Q", spell_klass))
        arena.put(spell_view + 0x10, struct.pack("<Q", arena.unity_view("BattleSpell", active=True)))
        filler = arena.alloc(0x110)
        arena.put(filler, struct.pack("<Q", img_klass))
        arena.put(filler + 0xFC, struct.pack("<f", 1.0))
        btn = arena.alloc(0xF0)
        arena.put(btn, struct.pack("<Q", btn_klass))
        arena.put(btn + 0xD8, b"\x01")
        arena.put(spell_view + 0x28, struct.pack("<Q", filler))
        arena.put(spell_view + 0x30, struct.pack("<Q", btn))
        arena.put(skills + 0x28, struct.pack("<Q", spell_view))
        arena.put(pl + 0x38, struct.pack("<Q", skills))

        # Hand
        sprite_names = [
            "PawnWitchDoctor_icon",
            "PawnWitch_icon",
            "PawnMasterDial_icon",
            "PawnMageCold_icon",
            "PawnPriestess_icon",
        ]
        sprites: List[int] = []
        hand_pawns: List[int] = []
        for i, sname in enumerate(sprite_names):
            sp = arena.alloc(0x30)
            arena.put(sp, struct.pack("<Q", sprite_klass))
            nat = arena.alloc(0x40)
            arena.put(nat + 0x20, struct.pack("<Q", arena.cstr(sname)))
            arena.put(sp + 0x10, struct.pack("<Q", nat))
            sprites.append(sp)

            hp = arena.alloc(0x40)
            arena.put(hp, struct.pack("<Q", hand_pawn_klass))
            arena.put(hp + 0x10, struct.pack("<i", 10 + i))
            arena.put(hp + 0x20, struct.pack("<i", i % 3))
            frac = arena.alloc(0x20)
            arena.put(frac + 0x10, struct.pack("<I", 0x7000 + i))
            arena.put(hp + 0x30, struct.pack("<Q", frac))
            hand_pawns.append(hp)

        strat = arena.alloc(0x60)
        arena.put(strat, struct.pack("<Q", strategy_klass))
        arena.put(strat + 0x38, struct.pack("<Q", arena.il2cpp_array(sprite_klass, sprites)))
        arena.put(strat + 0x40, struct.pack("<Q", arena.il2cpp_array(hand_pawn_klass, hand_pawns)))
        hctrl = arena.alloc(0x30)
        arena.put(hctrl, struct.pack("<Q", hand_ctrl_klass))
        arena.put(hctrl + 0x20, struct.pack("<Q", arena.il2cpp_array(strategy_klass, [strat])))
        hview = arena.alloc(0x40)
        arena.put(hview, struct.pack("<Q", hand_view_klass))
        arena.put(hview + 0x30, struct.pack("<Q", hctrl))
        arena.put(pl + 0x40, struct.pack("<Q", hview))

        sbtn = arena.alloc(0x150)
        arena.put(sbtn, struct.pack("<Q", spawn_btn_klass))
        arena.put(sbtn + 0x28, struct.pack("<Q", make_tmp("120")))
        arena.put(sbtn + 0x30, struct.pack("<Q", btn))
        arena.put(sbtn + 0x110, struct.pack("<B", 1) + b"\x00\x00\x00" + struct.pack("<i", 120))
        arena.put(sbtn + 0x130, struct.pack("<B", 1) + b"\x00\x00\x00" + struct.pack("<i", 1))
        arena.put(pl + 0x48, struct.pack("<Q", sbtn))
        return pl, hview, hctrl, strat, sprites, hand_pawns

    p_opp, *_ = make_player("Enemy", "500")
    p_me, hview, hctrl, strat, sprites, hand_pawns = make_player("BenchPlayer", "1303")

    screen = arena.alloc(0x80)
    arena.put(screen, struct.pack("<Q", screen_klass))
    arena.put(screen + 0x10, struct.pack("<Q", arena.unity_view("GameScreen_PVE_Portrait(Clone)", active=True)))
    arena.put(screen + 0x30, struct.pack("<Q", arena.il2cpp_array(player_klass, [p_opp, p_me])))

    overlay = arena.alloc(0x40)
    arena.put(overlay, struct.pack("<Q", overlay_klass))
    wview = arena.alloc(0x30)
    arena.put(wview, struct.pack("<Q", wave_klass))
    arena.put(wview + 0x10, struct.pack("<Q", arena.unity_view("WaveView", active=True)))
    arena.put(wview + 0x20, struct.pack("<Q", make_tmp("Wave 13")))
    arena.put(overlay + 0x20, struct.pack("<Q", wview))
    arena.put(overlay + 0x28, struct.pack("<Q", make_tmp("Warlock")))
    arena.put(overlay + 0x30, struct.pack("<Q", make_tmp("01:20")))
    arena.put(screen + 0x38, struct.pack("<Q", overlay))

    pve_waves = arena.alloc(0x40)
    arena.put(pve_waves, struct.pack("<Q", pve_waves_klass))
    arena.put(pve_waves + 0x10, struct.pack("<Q", arena.unity_view("PveWaves", active=True)))
    arena.put(pve_waves + 0x20, struct.pack("<Q", make_tmp("Волна 13/25")))
    arena.put(pve_waves + 0x28, struct.pack("<Q", make_tmp("2 волны до босса")))
    arena.put(screen + 0x40, struct.pack("<Q", pve_waves))

    endless = arena.alloc(0x40)
    arena.put(endless, struct.pack("<Q", endless_klass))
    arena.put(endless + 0x10, struct.pack("<Q", arena.unity_view("Endless", active=True)))
    arena.put(endless + 0x20, struct.pack("<Q", make_tmp(".02:30")))
    arena.put(endless + 0x28, struct.pack("<Q", make_tmp(".00:45")))
    arena.put(screen + 0x48, struct.pack("<Q", endless))

    gover = arena.alloc(0x20)
    arena.put(gover, struct.pack("<Q", game_over_klass))
    arena.put(gover + 0x10, struct.pack("<Q", arena.unity_view("GameOver", active=False)))
    arena.put(screen + 0x50, struct.pack("<Q", gover))

    # DPS stats (15 pawns, 3 models each)
    pairs: List[tuple[int, int]] = []
    for idx in range(15):
        ps = arena.alloc(0x40)
        arena.put(ps, struct.pack("<Q", pawn_stats_klass))
        for moff, val in ((0x10, 125000.0 + idx * 1000.0), (0x18, 42000.0), (0x20, 0.0)):
            m = arena.alloc(0x30)
            arena.put(m, struct.pack("<Q", dmg_model_klass))
            arena.put(m + 0x10, struct.pack("<i", 10 + idx))
            arena.put(m + 0x14, struct.pack("<f", val / 10.0))
            arena.put(m + 0x18, struct.pack("<d", val))
            arena.put(ps + moff, struct.pack("<Q", m))
        arena.put(ps + 0x28, struct.pack("<i", 3))
        arena.put(ps + 0x2C, struct.pack("<i", 4))
        arena.put(ps + 0x30, struct.pack("<i", 1))
        pairs.append((100 + idx, ps))

    stats_obj = arena.alloc(0x40)
    arena.put(stats_obj, struct.pack("<Q", stats_klass))
    arena.put(stats_obj + 0x18, struct.pack("<d", 2500000.0))
    dict_addr = arena.make_dict(pairs)
    arena.put(stats_obj + 0x28, struct.pack("<Q", dict_addr))

    # 200 Damage popups (70% active, 30% inactive/dead)
    from memory.il2cpp import Field as IlField
    popup_items: List[PopupItem] = []
    txt_f = IlField("Text", 0x30, 0)
    tick_f = IlField("HCCD", 0xA4, 0)
    for i in range(200):
        pop = arena.alloc(0x80)
        arena.put(pop, struct.pack("<Q", popup_klass))
        active = (i % 10) < 7
        arena.put(pop + NATIVE_PTR_OFF, struct.pack("<Q", arena.unity_view("DmgPopup", active=active)))
        lbl = arena.alloc(0xB0)
        arena.put(lbl, struct.pack("<Q", letters_klass))
        s_addr = arena.il2cpp_string(f"{100 + i}.3K", str_klass)
        arena.put(lbl + 0x30, struct.pack("<Q", s_addr))
        arena.put(lbl + 0xA4, struct.pack("<i", i + 1))
        arena.put(pop + TEXT_REF_OFF, struct.pack("<Q", lbl))
        popup_items.append(
            PopupItem(addr=lbl, text_field=txt_f, popup=pop, tick_field=tick_f, text_ref_off=TEXT_REF_OFF, text_ptr=s_addr)
        )

    # 100 Enemies (80% active)
    enemy_items: List[EnemyItem] = []
    for i in range(100):
        en = arena.alloc(0x90)
        arena.put(en, struct.pack("<Q", enemy_klass))
        active = (i % 5) != 0
        arena.put(en + NATIVE_PTR_OFF, struct.pack("<Q", arena.unity_view("Enemy", active=active)))
        lbl = arena.alloc(0xB0)
        arena.put(lbl, struct.pack("<Q", letters_klass))
        s_addr = arena.il2cpp_string(f"{895 - i}K", str_klass)
        arena.put(lbl + 0x30, struct.pack("<Q", s_addr))
        arena.put(lbl + 0xA4, struct.pack("<i", i + 1))
        arena.put(en + HEALTH_REF_OFF, struct.pack("<Q", lbl))
        enemy_items.append(
            EnemyItem(
                addr=en,
                text_field=txt_f,
                health_ptr=lbl,
                tick_field=tick_f,
                health_ref_off=HEALTH_REF_OFF,
                text_ptr=s_addr,
            )
        )

    return {
        "board_slot_klass": board_slot_klass,
        "slot_klass": slot_klass,
        "pawn_klass": pawn_klass,
        "screen_klass": screen_klass,
        "stats_klass": stats_klass,
        "pawn_stats_klass": pawn_stats_klass,
        "board_objs": board_objs,
        "pawn_objs": pawn_objs,
        "screen": screen,
        "stats_obj": stats_obj,
        "dict_addr": dict_addr,
        "popup_items": popup_items,
        "enemy_items": enemy_items,
    }


def _bench_best_ms(fn, repeats: int = 10, batches: int = 3) -> float:
    best = float("inf")
    for _ in range(batches):
        t0 = time.perf_counter()
        for _ in range(repeats):
            fn()
        dt = (time.perf_counter() - t0) * 1000.0 / max(1, repeats)
        if dt < best:
            best = dt
    return best


def run_offline_benchmarks() -> Dict[str, Any]:
    arena = ProcessArena()
    world = _build_synthetic_world(arena)
    proc = Process(os.getpid())
    try:
        ic = Il2Cpp(proc)

        # 1. Buffer scanners (50 x 4 MB = 200 MB)
        buf = bytes(
            b"\x00" * 4096
            + b"BoardSlotController\x00PawnController\x00GameScreen\x00"
            + b"\x00" * (4 * 1024 * 1024 - 4096 - 46)
        )
        kws = [
            "BoardSlotController",
            "PawnController",
            "GameScreen",
            "PlayerView",
            "PlayerHandView",
            "PlayerHandPawn",
            "SpawnButtonView",
            "PlayerStatisticsData",
            "PawnStatistics",
            "DamageController",
            "LettersText",
            "EnemyController",
        ]
        tgts = [world["board_slot_klass"] + i * 8 for i in range(250)]

        t_buf_str = _bench_best_ms(lambda: rr_core.scan_buffer_strings(0x1000, buf, kws), repeats=10, batches=2)
        t_buf_ptr = _bench_best_ms(lambda: rr_core.scan_buffer_pointers(0x1000, buf, tgts), repeats=10, batches=2)

        # 2. Full process scanners on current PID
        t_proc_str = _bench_best_ms(lambda: rr_core.scan_process_strings_py(proc.handle, kws), repeats=1, batches=2)
        t_proc_ptr = _bench_best_ms(
            lambda: rr_core.scan_process_pointers_py(proc.handle, tgts[:64], True), repeats=1, batches=2
        )
        t_instances = _bench_best_ms(
            lambda: ic.instances(
                type("K", (), {"address": world["board_slot_klass"]})(), limit=400
            ),
            repeats=1,
            batches=2,
        )

        # 3. IL2CPP find_exact_many + fields
        def _run_find_many():
            local_ic = Il2Cpp(proc)
            return local_ic.find_exact_many(
                [
                    ("BenchBoardSlotController", "Random.Game.Controllers"),
                    ("BenchPawnController", "Random.Game.Controllers.Pawns"),
                ]
            )

        t_find_many = _bench_best_ms(_run_find_many, repeats=1, batches=2)

        # Resolve classes once for hot-loop benchmarks
        k_board = ic.find_class("BenchBoardSlotController", "Random.Game.Controllers")
        k_pawn = ic.find_class("BenchPawnController", "Random.Game.Controllers.Pawns")
        k_screen = ic.find_class("BenchGameScreen", "Random.Game.View")
        assert k_board and k_pawn and k_screen, "Failed to discover synthetic classes"

        # 4. BoardMemory.read_units hot tick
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
        units_initial = bm.read_units(exhaustive=False)
        assert len(units_initial) == 15, f"expected 15 units, got {len(units_initial)}"
        t_board_tick = _bench_best_ms(lambda: bm.read_units(exhaustive=False), repeats=30, batches=3)

        # 5. SignalReader.read_screen hot tick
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
        sig_reader = SignalReader(ic, cfg=sig_cfg, player_name="BenchPlayer")
        snap_sig = sig_reader.read_screen(world["screen"])
        assert snap_sig is not None and snap_sig.mana == 1303 and snap_sig.wave == 13
        t_signals_tick = _bench_best_ms(lambda: sig_reader.read_screen(world["screen"]), repeats=30, batches=3)

        # 6. HandReader.read hot tick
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
        hand_reader = HandReader(ic, cfg=hand_cfg, player_name="BenchPlayer", deck_units=["shaman", "witch"])
        hand_reader._cache = hand_reader._scan_screen(world["screen"], require_live=True)
        snap_hand = hand_reader.read(board_live=False)
        assert snap_hand is not None and snap_hand.spawn_cost == 120 and len(snap_hand.slots) == 5
        assert list(snap_hand.unit_slugs()) == ["shaman", "witch", "clock", "coldmage", "priestess"]
        t_hand_tick = _bench_best_ms(lambda: hand_reader.read(board_live=False), repeats=30, batches=3)

        # 7. DamageStats.snapshot hot tick (15 pawns x 3 models)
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
        dps_reader = DamageStats(ic, cfg=dps_cfg)
        dps_reader._klass = ic.find_class("BenchPlayerStatisticsData", "Random.Game.Model.Statistics.Data")
        dps_reader._stats_fields = {f.name: f for f in ic.fields(dps_reader._klass)}
        dps_reader._addr = world["stats_obj"]
        dps_reader._addr_at = time.monotonic()
        rows_dps = dps_reader.snapshot()
        assert len(rows_dps) == 15
        t_dps_tick = _bench_best_ms(lambda: dps_reader.snapshot(), repeats=20, batches=3)

        # 8. damage_feed.sample (200 popups)
        pop_out = sample_popups(ic, world["popup_items"], shown_only=True)
        assert len(pop_out) == 140
        t_popups_tick = _bench_best_ms(
            lambda: sample_popups(ic, world["popup_items"], shown_only=True), repeats=20, batches=3
        )

        # 9. enemy_health.sample (100 enemies)
        en_out = sample_enemies(ic, world["enemy_items"], shown_only=True)
        assert len(en_out) == 80
        t_enemies_tick = _bench_best_ms(
            lambda: sample_enemies(ic, world["enemy_items"], shown_only=True), repeats=20, batches=3
        )

        regions = list(proc.regions())
        return {
            "pid": proc.pid,
            "committed_mb": round(sum(r.size for r in regions) / (1024 * 1024), 1),
            "scan_buffer_strings_4mb_ms": round(t_buf_str, 3),
            "scan_buffer_pointers_4mb_ms": round(t_buf_ptr, 3),
            "scan_process_strings_ms": round(t_proc_str, 2),
            "scan_process_pointers_ms": round(t_proc_ptr, 2),
            "il2cpp_instances_ms": round(t_instances, 2),
            "il2cpp_find_exact_many_ms": round(t_find_many, 2),
            "board_read_units_ms": round(t_board_tick, 3),
            "signals_read_screen_ms": round(t_signals_tick, 3),
            "hand_read_ms": round(t_hand_tick, 3),
            "dps_snapshot_15pawns_ms": round(t_dps_tick, 3),
            "damage_feed_sample_200_ms": round(t_popups_tick, 3),
            "enemy_health_sample_100_ms": round(t_enemies_tick, 3),
        }
    finally:
        proc.close()


def run_live_benchmarks() -> Dict[str, Any]:
    bm = BoardMemory()
    t0 = time.perf_counter()
    bm.connect()
    connect_ms = (time.perf_counter() - t0) * 1000.0
    try:
        t_board = _bench_best_ms(lambda: bm.read_units(exhaustive=False), repeats=20, batches=3)
        return {
            "live_pid": bm.proc.pid if bm.proc else 0,
            "live_connect_ms": round(connect_ms, 1),
            "live_board_read_units_ms": round(t_board, 3),
        }
    finally:
        bm.close()


def run_phase2_benchmarks() -> Dict[str, Any]:
    import cv2
    import numpy as np
    from ai import merge_policy
    from ai.archetypes import ArchetypeEngine, DeckArchetype
    from ai.move_evaluator import MoveEvaluator
    from ai.move_generator import CandidateAction, MoveGenerator
    from app.config import BoardCalibration
    from game.action import ActionRecord, PlayerActionType
    from game.board import Board
    from game.combat_tracker import CombatTracker, find_emergency_dodge_move
    from game.game_state import GameState
    from memory.board_reader import MemUnit
    from memory.live_source import MemoryBoardSource
    from memory.signals import MatchSignals
    from vision.dodge_detector import BossStrikeDetector

    # 1. Build a realistic Cultist + Dryad + Harlequin + Scrapper + ColdMage 15-cell board
    board = Board()
    layout = [
        (0, "Cultist", 2),
        (1, "Dryad", 1),
        (2, "Cultist", 3),
        (3, "Harlequin", 2),
        (4, "ColdMage", 1),
        (5, "Scrapper", 2),
        (6, "Cultist", 3),
        (7, "Cultist", 4),
        (8, "Cultist", 3),
        (9, "Dryad", 2),
        (10, "ColdMage", 2),
        (11, "Harlequin", 1),
        (12, "Cultist", 3),
        (13, "Scrapper", 1),
        (14, "Dryad", 2),
    ]
    for idx, unit, rank in layout:
        board.set_cell(idx, unit, rank=rank, confidence=0.98)

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=340,
        summon_cost=110,
        wave=5,
        danger_level=0.35,
        upcoming_boss="WARLOCK",
        deck_units=["Cultist", "Dryad", "Harlequin", "Scrapper", "ColdMage"],
        pawn_damage={
            "B3": 240000.0,
            "B2": 95000.0,
            "B4": 92000.0,
            "A3": 88000.0,
            "C3": 90000.0,
            "A5": 4000.0,
        },
        targeted_cells={"B2": "warlock"},
    )

    view = merge_policy.damage_view_from_state(state)
    pair_samples = [
        ("A1", "A3", "standard"),
        ("A2", "A1", "dryad_upgrade"),
        ("A4", "B2", "harlequin_copy"),
        ("B1", "A5", "scrapper_consume"),
    ]

    def _bench_merge_policy():
        for _ in range(100):
            for s, t, k in pair_samples:
                merge_policy.check_merge(board, s, t, k, view, danger=0.35)

    t_merge_policy_400 = _bench_best_ms(_bench_merge_policy, repeats=5, batches=3)

    arch_engine = ArchetypeEngine()

    def _bench_archetype():
        arch = arch_engine.detect_archetype(state)
        _ = arch_engine.find_protected_cells(state, arch)
        for s, t, k in pair_samples:
            arch_engine.evaluate_action_synergy(s, t, "Cultist", 2, k, state)

    t_archetype_eval = _bench_best_ms(_bench_archetype, repeats=20, batches=3)

    evaluator = MoveEvaluator()
    generator = MoveGenerator()
    candidates = generator.generate_all_candidates(state)
    # Cap/pad at realistic ~14 candidates
    assert len(candidates) >= 6

    t_expectimax_d2 = _bench_best_ms(
        lambda: evaluator.expectimax_tree_search(state, deck=state.deck_units, depth=2),
        repeats=10,
        batches=3,
    )

    def _bench_eval_all_candidates():
        for cand in candidates:
            evaluator.evaluate(cand, state)

    t_eval_board_moves = _bench_best_ms(_bench_eval_all_candidates, repeats=5, batches=3)
    t_eval_batch_moves = _bench_best_ms(
        lambda: evaluator.evaluate_batch(candidates, state), repeats=5, batches=3
    )

    # 2. Telemetry / CombatTracker hot tick
    src = MemoryBoardSource(mode="CV")
    src.mode = "MEMORY"
    mem_units = [
        MemUnit(row=i // 5, column=i % 5, type_id=u.lower(), rank=r, upgrade=2, address=0x1000 + i * 64, slot=0x2000 + i * 64)
        for i, u, r in layout
    ]
    src._board = MemoryBoardSource._to_board(mem_units)
    src.units = len(mem_units)
    src._stamp = time.monotonic()
    src.state = "ready"
    src._signals_snapshot = MatchSignals(mana=420, wave=6, boss="WARLOCK", stamp=time.monotonic())

    tracker = CombatTracker()
    act = ActionRecord(action=PlayerActionType.MERGE, source_cell="B5", target_cell="B1", unit_type="Scrapper")

    def _bench_telemetry_tick():
        now = time.monotonic()
        src._stamp = now
        src._signals_snapshot = MatchSignals(mana=420, wave=6, boss="WARLOCK", stamp=now)
        src.apply_to(state)
        _ = src.status()
        tracker.update(state, action=act)
        _ = find_emergency_dodge_move(state)

    hub = getattr(src, "_hub", None)
    if hub is not None:
        hub.publish_snapshot(
            "MEMORY",
            "ready",
            "",
            "memory",
            3,
            5,
            0.1,
            1,
            time.monotonic(),
            [(u, r, 2, 1.0, True, True) for _, u, r in layout],
            mana=420,
            wave=6,
            boss="WARLOCK",
        )
        t_hub_read = _bench_best_ms(lambda: hub.read_board_slice(), repeats=100, batches=3)
    else:
        t_hub_read = 0.0

    t_telemetry_tick = _bench_best_ms(_bench_telemetry_tick, repeats=40, batches=3)

    # 3. Vision: BossStrikeDetector + BGRA -> BGR ROI conversion
    calib = BoardCalibration()
    detector = BossStrikeDetector()
    calm = np.full((1000, 600, 3), (45, 50, 55), dtype=np.uint8)
    vp = (0, 0, 600, 1000)
    # Warm baseline frame
    detector.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=1.0)
    strike_frame = calm.copy()
    ay1 = int(0.588 * 1000)
    ay2 = int((0.588 + 0.230 / 3.0) * 1000)
    ax1 = int(0.178 * 600)
    ax2 = int((0.178 + 0.651 / 5.0) * 600)
    strike_frame[ay1:ay2, ax1:ax2] = (30, 110, 245)

    t_dodge_detect = _bench_best_ms(
        lambda: detector.detect_targeted_cells(strike_frame, state, calib=calib, viewport_offset=vp, now=1.2),
        repeats=20,
        batches=3,
    )

    bgra_1080p = np.full((1080, 1920, 4), 120, dtype=np.uint8)
    roi_x, roi_y, roi_w, roi_h = 650, 16, 607, 1047
    from vision.screen_capture import fast_bgra_to_bgr_roi
    out_roi_buf = np.empty((roi_h, roi_w, 3), dtype=np.uint8)

    def _bench_bgra_to_bgr_roi():
        return fast_bgra_to_bgr_roi(bgra_1080p, roi_x, roi_y, roi_w, roi_h, out=out_roi_buf)

    t_bgra_roi = _bench_best_ms(_bench_bgra_to_bgr_roi, repeats=40, batches=3)

    return {
        "ai_merge_policy_400_ms": round(t_merge_policy_400, 3),
        "ai_archetype_eval_ms": round(t_archetype_eval, 3),
        "ai_expectimax_d2_ms": round(t_expectimax_d2, 3),
        "ai_eval_all_candidates_ms": round(t_eval_board_moves, 3),
        "ai_eval_batch_candidates_ms": round(t_eval_batch_moves, 3),
        "ai_candidate_count": len(candidates),
        "telemetry_combat_tick_ms": round(t_telemetry_tick, 3),
        "telemetry_hub_read_ms": round(t_hub_read, 4),
        "vision_dodge_detect_ms": round(t_dodge_detect, 3),
        "vision_bgra_roi_to_bgr_ms": round(t_bgra_roi, 3),
    }


def run_phase3_benchmarks() -> Dict[str, Any]:
    import subprocess
    from types import SimpleNamespace
    from app.config import AssistantConfig
    from game.board import Board
    from game.game_state import GameState
    from ui.native_overlay import NativeOverlayProxy
    from ui.lightweight_shell import LightweightDesktopHost, resolve_web_dist_dir

    # 1. Native Direct2D overlay frame time (583x1000 full match scene)
    cfg = AssistantConfig()
    proxy = NativeOverlayProxy(cfg)
    board = Board(rows=3, cols=5)
    for i in range(15):
        board.set_cell(i, "cultist" if i in (2, 6, 7, 8, 12) else "dryad", rank=3 if i in (2, 6, 7, 8, 12) else 2)
    board.cells[0].stacks = 3
    board.cells[10].is_targeted = True
    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=150,
        summon_cost=100,
        can_spawn=True,
        wave=12,
        upcoming_boss="WARLOCK",
        danger_known=True,
        danger_level=0.84,
        boss_armor_broken_pct=42.0,
        targeted_cells={"C1": "warlock"},
        pawn_damage={"B3": 1_850_000.0, "B2": 620_000.0},
        pawn_stacks={"A1": 3, "A4": 10},
        damage_rate=245_000.0,
        hero_ability_ready=True,
        battle_spell_ready=True,
        opponent_mana=1420,
        opponent_hero_ready=True,
    )
    rec = SimpleNamespace(
        action_type="MERGE",
        source_cell="C5",
        target_cell="B3",
        unit_type="dryad",
        merge_kind="dryad_upgrade",
    )
    proxy._session_active = True
    proxy.update_tactical(recommendation=rec, state=state, recommendations=[rec])
    try:
        bgra, d2d_ms = proxy.render_offscreen_bgra(583, 1000, repeats=50)
        assert len(bgra) == 583 * 1000 * 4
    finally:
        proxy.close()
    d2d_fps = round(1000.0 / max(0.01, d2d_ms), 1)

    # 2. Subprocess cold startup & RAM comparison: Lightweight (rr_core + NativeWebShellServer) vs PyQt6+QtWebEngine
    probe_light = (
        "import json, time, psutil; "
        "t0=time.perf_counter(); "
        "import rr_core; from app.config import AssistantConfig; from ui.lightweight_shell import LightweightDesktopHost; "
        "h=LightweightDesktopHost(AssistantConfig(), headless=True); h.start(port=0, launch_browser=False); h.close(); "
        "dt=(time.perf_counter()-t0)*1e3; rss=psutil.Process().memory_info().rss/(1024*1024); "
        "print(json.dumps({'ms':round(dt,1),'rss_mb':round(rss,1)}))"
    )
    probe_qt = (
        "import json, os, time, psutil; os.environ['QT_QPA_PLATFORM']='offscreen'; "
        "t0=time.perf_counter(); "
        "from PyQt6.QtWidgets import QApplication; from PyQt6.QtWebEngineWidgets import QWebEngineView; "
        "from ui.hybrid_shell import register_hybrid_scheme; register_hybrid_scheme(); "
        "app=QApplication([]); "
        "dt=(time.perf_counter()-t0)*1e3; rss=psutil.Process().memory_info().rss/(1024*1024); "
        "print(json.dumps({'ms':round(dt,1),'rss_mb':round(rss,1)}))"
    )
    p_light = subprocess.run([sys.executable, "-c", probe_light], capture_output=True, text=True, check=True)
    p_qt = subprocess.run([sys.executable, "-c", probe_qt], capture_output=True, text=True, check=True)
    res_light = json.loads(p_light.stdout.strip().splitlines()[-1])
    res_qt = json.loads(p_qt.stdout.strip().splitlines()[-1])

    # 3. Web shell snapshot push throughput
    host = LightweightDesktopHost(cfg, dist_root=resolve_web_dist_dir(), headless=True)
    host.start(port=0, launch_browser=False)
    try:
        t_push = _bench_best_ms(lambda: host.push_snapshot(include_config=False), repeats=30, batches=3)
    finally:
        host.close()

    return {
        "overlay_d2d_frame_ms": round(d2d_ms, 3),
        "overlay_d2d_max_fps": d2d_fps,
        "shell_lightweight_startup_ms": res_light["ms"],
        "shell_lightweight_rss_mb": res_light["rss_mb"],
        "shell_qt_startup_ms": res_qt["ms"],
        "shell_qt_rss_mb": res_qt["rss_mb"],
        "web_shell_push_snapshot_ms": round(t_push, 3),
    }


def run_phase4_benchmarks() -> Dict[str, Any]:
    """Phase 4: HybridBridge snapshot build/serialization and UTF-16 string decode."""
    import json as _json
    import tempfile
    from types import SimpleNamespace

    from app.fast_json import dumps_json
    from game.board import Board
    from game.game_state import GameState
    from tests.test_hybrid_ui_parity import _make_stub_main_window
    from ui.hybrid_bridge import HybridBridge

    tmp_dir = Path(tempfile.mkdtemp(prefix="rr_bench_p4_"))
    mw = _make_stub_main_window(tmp_dir)
    bridge = HybridBridge(mw)  # type: ignore[arg-type]
    board = Board()
    for i in range(15):
        board.set_cell(i, "Cultist" if i in (0, 6, 7, 8, 12) else "Dryad", rank=3, confidence=0.97)
    board.cells[0].stacks = 12
    board.cells[0].is_targeted = True
    gs = GameState(
        board=board,
        mana=640,
        summon_cost=190,
        wave=9,
        time_left="0:24",
        danger_level=0.78,
        danger_known=True,
        overall_confidence=0.97,
        damage_rate=345000.0,
        pawn_damage={f"{'ABC'[i // 5]}{i % 5 + 1}": 50000.0 + i * 1000 for i in range(15)},
        pawn_stacks={"A1": 12},
        hero_ability_ready=True,
        opponent_mana=410,
        opponent_hero_cooldown_sec=7.0,
        enemy_hp_total=125000.0,
    )
    mw.recorder.is_running = True
    mw.latest_game_state = gs
    mw._last_recommendations = [SimpleNamespace(from_cell="A2", to_cell="A1", reason="Повысить Культиста A1")]
    mw._last_explanation = SimpleNamespace(
        best_action="Повысить A2 → A1",
        confidence_pct=94,
        why_points=["Босс нацелен на A1", "Выгодный апгрейд ранга"],
        alternatives=[{"action": "Призвать", "score": "70%"}],
    )
    for i in range(40):
        bridge.push_feed_event(f"event {i}", f"detail {i}", "system")

    snap = bridge.build_snapshot(include_config=False)
    snap_cfg = bridge.build_snapshot(include_config=True)
    fast_tick = dumps_json(snap)
    stdlib_tick = _json.dumps(snap, ensure_ascii=False)
    assert fast_tick == stdlib_tick, "Rust JSON serializer diverged from json.dumps"
    assert _json.loads(dumps_json(snap_cfg)) == snap_cfg

    t_build = _bench_best_ms(lambda: bridge.build_snapshot(include_config=False), repeats=200, batches=3)
    t_dumps = _bench_best_ms(lambda: dumps_json(snap), repeats=200, batches=3)
    t_dumps_stdlib = _bench_best_ms(
        lambda: _json.dumps(snap, ensure_ascii=False), repeats=200, batches=3
    )
    t_emit = _bench_best_ms(
        lambda: dumps_json(bridge.build_snapshot(include_config=False)), repeats=200, batches=3
    )

    def _bench_miss() -> float:
        t0 = time.perf_counter()
        n = 100
        for i in range(n):
            board.cells[0].rank = 3 if (i % 2 == 0) else 4
            bridge.build_snapshot(include_config=False)
        board.cells[0].rank = 3
        return (time.perf_counter() - t0) * 1000.0 / n

    t_miss = min(_bench_miss() for _ in range(3))

    # UTF-16 il2cpp string decode through the real RPM path against this process.
    arena = ProcessArena()
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    self_handle = int(k32.GetCurrentProcess() or 0)

    def _make_il2cpp_string(text: str) -> int:
        units = text.encode("utf-16-le")
        addr = arena.alloc(0x14 + len(units) + 8)
        arena.put(addr + 0x10, struct.pack("<i", len(text)))
        arena.put(addr + 0x14, units)
        return addr

    def _bench_read_str(addr: int, n: int = 3000) -> float:
        t0 = time.perf_counter()
        for _ in range(n):
            rr_core.read_il2cpp_string_py(self_handle, addr)
        return (time.perf_counter() - t0) * 1_000_000.0 / n

    ascii_addr = _make_il2cpp_string("1303")
    cyr_addr = _make_il2cpp_string("Волна 13/25")
    assert rr_core.read_il2cpp_string_py(self_handle, ascii_addr) == "1303"
    assert rr_core.read_il2cpp_string_py(self_handle, cyr_addr) == "Волна 13/25"
    t_ascii_us = min(_bench_read_str(ascii_addr) for _ in range(3))
    t_cyr_us = min(_bench_read_str(cyr_addr) for _ in range(3))

    return {
        "hybrid_snapshot_build_ms": round(t_build, 4),
        "hybrid_snapshot_build_miss_ms": round(t_miss, 4),
        "hybrid_snapshot_dumps_ms": round(t_dumps, 4),
        "hybrid_snapshot_dumps_stdlib_ms": round(t_dumps_stdlib, 4),
        "hybrid_snapshot_emit_ms": round(t_emit, 4),
        "utf16_read_ascii_us": round(t_ascii_us, 3),
        "utf16_read_cyrillic_us": round(t_cyr_us, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--phase2", action="store_true")
    parser.add_argument("--phase3", action="store_true")
    parser.add_argument("--phase4", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    res: Dict[str, Any] = {}
    if args.phase2:
        res.update(run_phase2_benchmarks())
    elif args.phase3:
        res.update(run_phase3_benchmarks())
    elif args.phase4:
        res.update(run_phase4_benchmarks())
    elif args.all:
        res.update(run_offline_benchmarks())
        res.update(run_phase2_benchmarks())
        res.update(run_phase3_benchmarks())
        res.update(run_phase4_benchmarks())
    else:
        res.update(run_offline_benchmarks())
    if args.live:
        res.update(run_live_benchmarks())

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("=== RR_CORE / MEMORY BENCHMARK ===")
        for k, v in res.items():
            print(f"  {k:<32}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
