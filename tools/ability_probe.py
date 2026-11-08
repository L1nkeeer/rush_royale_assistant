"""Read-only probe: print the match signals the assistant will act on.

Run this during a match (``python tools/ability_probe.py``) to see the exact
numbers the memory reader produces, including both ability charges.  It never
clicks, injects, or writes to the game process.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory.il2cpp import Il2Cpp
from memory.signals import SignalReader
from memory.winmem import Process


def main() -> int:
    cfg = json.loads((ROOT / "memory" / "offsets.json").read_text(encoding="utf-8"))
    proc = Process.by_name(["WinRR.exe", "winrr"])
    ic = Il2Cpp(proc)
    reader = SignalReader(ic, cfg=cfg, player_name=str(cfg.get("player_name") or ""))
    snap = reader.read(board_live=False)
    print("status:", reader.status())
    if snap is None:
        print("no live match screen (the game is in the lobby or still loading)")
        return 0
    print(
        "wave=%r/%r time=%r mana=%r boss=%r"
        % (snap.wave, snap.wave_total, snap.time_left, snap.mana, snap.boss)
    )
    print(
        "hero_charge=%r hero_ready=%r spell_charge=%r spell_ready=%r"
        % (
            snap.hero_charge,
            snap.hero_ready,
            snap.battle_spell_charge,
            snap.battle_spell_ready,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
