"""Probe the non-board signals: mana, lives, wave, boss, enemies, timer.

The board reader already proves that runtime il2cpp reflection works on this
build.  This tool answers the next question: how much of what CV still guesses
(mana, wave, lives, enemies) can be read exactly from the same heap.

Nothing here is wired into the app yet — it is the measuring instrument.

    python tools/rr_signals.py
    python tools/rr_signals.py --watch 1
    python tools/rr_signals.py --enemies --limit 12
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.il2cpp import Il2Cpp, Klass, _printable  # noqa: E402
from memory.unity import inspect as unity_inspect  # noqa: E402
from memory.winmem import Process  # noqa: E402

GAME_SCREEN = ("GameScreen", "Random.Game.View")
PLAYER_VIEW = ("PlayerView", "Random.Game.View")
ENEMY = ("EnemyController", "Random.Game.Controllers.Enemies")


def plausible(ptr: Optional[int]) -> bool:
    return bool(ptr) and ptr > 0x10000


class Signals:
    def __init__(self, ic: Il2Cpp) -> None:
        self.ic = ic
        self._text_member: dict = {}
        self._screens: List[int] = []

    # ---------------------------------------------------------------- helpers
    def text_of(self, obj: int, depth: int = 2) -> str:
        """TMP text of a `*_Text` view object (`m_text` lives on the base class).

        Some labels are wrapped: `_nicknameText` is a `NicknameComponent` whose
        own `_text` is the TMP object, so one level of indirection is allowed.
        """
        if not plausible(obj) or depth <= 0:
            return ""
        klass = self.ic.class_of(obj)
        if klass is None:
            return ""
        member = self._text_member.get(klass.name)
        if member is None:
            member = False
            for _owner, f in self.ic.all_fields(klass):
                if f.name == "m_text":
                    member = f
                    break
            if member is False:
                # Not a text object: try its own `_text` child (NicknameComponent).
                for f in self.ic.fields(klass):
                    if f.name == "_text":
                        member = f
                        break
            self._text_member[klass.name] = member
        if member is False:
            return ""
        if member.name == "_text":
            return self.text_of(self.ptr(obj, member.offset), depth - 1)
        return self.ic.read_field_string(obj, member) or ""

    def ptr(self, obj: int, offset: int) -> int:
        return self.ic.p.u64(obj + offset) or 0

    def field(self, klass: Klass, name: str):
        for f in self.ic.fields(klass):
            if f.name == name:
                return f
        for _owner, f in self.ic.all_fields(klass):
            if f.name == name:
                return f
        return None

    def live_instances(self, spec, limit: int = 4096) -> List[int]:
        """Exact-class objects that still have real references.

        `instances()` is a pointer scan, so most candidates are heap noise: a
        random word equal to the class address.  Requiring the object's own
        class check plus one or two named references kills nearly all of it.
        """
        name, namespace = spec
        klass = self.ic.find_class(name, namespace) or self.ic.find_class(name)
        if klass is None:
            return []
        out: List[int] = []
        for addr in self.ic.instances(klass, limit=limit):
            k = self.ic.class_of(addr)
            if k is None or k.name != klass.name:
                continue
            out.append(addr)
        return out

    # ------------------------------------------------------------------- views
    def load_players(self, addr: int) -> Optional[list]:
        """PlayerView array of a GameScreen, or None if it is not usable."""
        klass = self.ic.class_of(addr)
        if klass is None or klass.name != GAME_SCREEN[0]:
            return None
        f_players = self.field(klass, "_playerViews")
        if f_players is None:
            return None
        arr = self.ptr(addr, f_players.offset)
        if not plausible(arr):
            return None
        try:
            count = self.ic.array_len(arr)
            players = self.ic.array(arr)
        except Exception:
            return None
        if count != 2 or len(players) != 2:
            return None
        if not all(plausible(p) and self.ic.class_of(p) for p in players):
            return None
        return players

    def game_screens(self) -> List[Tuple[int, int, list]]:
        """GameScreen instances that actually carry a player list.

        The pointer scan behind `instances()` costs ~13 s on this heap, so a
        discovered address is cached and only re-validated (a handful of reads)
        until the match ends.
        """
        if self._screens:
            found = []
            for addr in self._screens:
                players = self.load_players(addr)
                if players is not None:
                    found.append((addr, 2, players))
            if found:
                return found
            self._screens = []
        name, namespace = GAME_SCREEN
        klass = self.ic.find_class(name, namespace)
        if klass is None:
            return []
        found = []
        for addr in self.live_instances(GAME_SCREEN):
            players = self.load_players(addr)
            if players is None:
                continue
            found.append((addr, 2, players))
            self._screens.append(addr)
        return found

    def player_view(self, obj: int) -> dict:
        klass = self.ic.class_of(obj)
        out = {"addr": obj, "class": klass.name if klass else "?"}
        if klass is None:
            return out
        fields = {f.name: f for f in self.ic.fields(klass)}
        for key, field_name, kind in (
            ("nickname", "_nicknameText", "text"),
            ("mana_text", "_mpText", "text"),
        ):
            f = fields.get(field_name)
            if f:
                out[key] = self.text_of(self.ptr(obj, f.offset))
        for key, field_name in (("life_on", "_lifeImages"), ("life_off", "_noLifeImages")):
            f = fields.get(field_name)
            if f:
                arr = self.ptr(obj, f.offset)
                try:
                    out[key] = self.ic.array_len(arr) if plausible(arr) else 0
                except Exception:
                    out[key] = 0
        raw = out.get("mana_text") or ""
        digits = re.sub(r"\D", "", raw)
        out["mana"] = int(digits) if digits else None
        return out

    def screen_view(self, obj: int) -> dict:
        klass = self.ic.class_of(obj)
        out: dict = {"addr": obj}
        if klass is None:
            return out
        fields = {f.name: f for f in self.ic.fields(klass)}
        for key, field_name in (
            ("wave", "_waveText"),
            ("wave_counter", "_waveCounterText"),
            ("wave_pvp", "_wavePvpText"),
            ("time_left", "_timeLeftText"),
            ("boss_name", "_bossName"),
        ):
            f = fields.get(field_name)
            if f:
                out[key] = self.text_of(self.ptr(obj, f.offset))
        f = fields.get("_bossGroup")
        if f:
            out["boss_group"] = plausible(self.ptr(obj, f.offset))
        f = fields.get("_gameOver")
        if f:
            out["game_over"] = plausible(self.ptr(obj, f.offset))
        return out

    def enemy_probe(self, limit: int = 8) -> dict:
        klass = self.ic.find_class(*ENEMY) or self.ic.find_class(ENEMY[0])
        if klass is None:
            return {"alive": 0, "error": "class not found"}
        f_health = self.field(klass, "_health")
        f_slot = self.field(klass, "_slot")
        rows = []
        for addr in self.live_instances(ENEMY, limit=2048)[:limit]:
            native = self.ptr(addr, 0x10)
            health = self.ptr(addr, f_health.offset) if f_health else 0
            hk = self.ic.class_of(health) if plausible(health) else None
            slot = self.ptr(addr, f_slot.offset) if f_slot else 0
            rows.append(
                {
                    "addr": addr,
                    "native": native,
                    "health_ptr": health,
                    "health_class": hk.name if hk else "",
                    "slot": slot,
                }
            )
        return {"alive": len(rows), "rows": rows}


def board_link_probe(limit: int = 6) -> None:
    """Follow `BoardSlotController.<HLMC>` — the model behind the board.

    If the linked object carries the owner (and the owner carries mana / wave),
    the match state is reachable from the board we already read, and no heap
    scan of `GameScreen` is needed at all.
    """
    from memory.board_reader import BoardMemory

    bm = BoardMemory(proc=Process.by_name(["WinRR.exe", "winrr"]))
    bm.connect()
    units = bm.read_units()
    group = bm._picked
    print(f"board: units={len(units)} group={group.label() if group else '-'}", flush=True)
    if group is None:
        print("  no board: not in a match", flush=True)
        return
    ic = bm.ic
    link_f = bm._board_fields.get("link")
    if link_f is None:
        print("  no link field in offsets.json", flush=True)
        return
    seen = set()
    for obj in group.objects[:limit]:
        link = ic.read_field_ptr(obj, link_f)
        if not link or not plausible(link) or link in seen:
            continue
        seen.add(link)
        klass = ic.class_of(link)
        print(f"  <HLMC> 0x{link:X} <{klass.name if klass else '?'}>", flush=True)
        if klass is None:
            continue
        for f in ic.fields(klass)[:24]:
            raw = ic.p.u64(link + f.offset)
            extra = ""
            if plausible(raw):
                sub = ic.class_of(raw)
                if sub is not None:
                    extra = f"<{sub.name}>"
                else:
                    s = ic.read_string(raw, 24)
                    if s and _printable(s):
                        extra = repr(s)
            print(f"     0x{f.offset:03X} {f.name:<28} 0x{raw:X} {extra}", flush=True)


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watch", type=float, default=0.0, help="repeat every N seconds")
    ap.add_argument("--enemies", action="store_true", help="include enemy instances")
    ap.add_argument("--board", action="store_true", help="follow the board's <HLMC> link")
    ap.add_argument("--limit", type=int, default=8, help="enemy rows to show")
    ap.add_argument("--process", nargs="*", default=None)
    return ap.parse_args(argv)


def snapshot(sig: Signals, args) -> None:
    started = time.perf_counter()
    screens = sig.game_screens()
    print(f"screens={len(screens)}  scan={1000 * (time.perf_counter() - started):.0f} ms", flush=True)
    if not screens:
        print("  no live GameScreen: not in a match", flush=True)
        return
    # The active clone of the current match goes first; the rest are leftovers.
    screens.sort(key=lambda row: not unity_inspect(sig.ic, row[0]).live)
    for addr, count, players in screens[:2]:
        view = sig.screen_view(addr)
        # A destroyed wrapper keeps its old labels: show the native state so a
        # frozen number can be recognised instead of trusted.
        u = unity_inspect(sig.ic, addr)
        print(
            f"GameScreen 0x{addr:X} players={count} live={u.live} "
            f"active={u.active} name={u.name!r}",
            flush=True,
        )
        print(
            f"  wave={view.get('wave')!r} counter={view.get('wave_counter')!r} "
            f"pvp={view.get('wave_pvp')!r} time={view.get('time_left')!r}",
            flush=True,
        )
        print(
            f"  boss={view.get('boss_name')!r} boss_group={view.get('boss_group')} "
            f"game_over={view.get('game_over')}",
            flush=True,
        )
        for p in players:
            pv = sig.player_view(p)
            print(
                f"  player {pv.get('nickname')!r} mana={pv.get('mana')} "
                f"(raw {pv.get('mana_text')!r}) lives={pv.get('life_on')}/{pv.get('life_off')}",
                flush=True,
            )
    if args.enemies:
        info = sig.enemy_probe(args.limit)
        print(f"enemies: alive={info['alive']}", flush=True)
        for row in info.get("rows", []):
            print(
                f"   0x{row['addr']:X} native={'yes' if plausible(row['native']) else 'no'} "
                f"health=0x{row['health_ptr']:X} <{row['health_class']}> slot=0x{row['slot']:X}",
                flush=True,
            )


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.board:
        board_link_probe(args.limit)
        return 0
    proc = Process.by_name(args.process or ["WinRR.exe", "winrr"])
    print(f"[+] pid {proc.pid}", flush=True)
    sig = Signals(Il2Cpp(proc))
    if args.watch <= 0:
        snapshot(sig, args)
        return 0
    while True:
        snapshot(sig, args)
        print("", flush=True)
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
