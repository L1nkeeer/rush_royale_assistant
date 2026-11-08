"""Dry run: what the assistant would do with the live board - without clicking.

The GUI applies the memory board, asks Shadow AI for a move and only then clicks.
When a merge "does not happen" it is hard to tell which of those three steps is
the culprit, so this tool runs the same chain in a console:

    memory board + signals + hand  ->  GameState  ->  Shadow AI  ->  merge legality

Nothing is written to the game and no mouse/keyboard event is sent; the drag is
only *validated*, never executed.

    python tools/rr_plan.py            # one report, waits for the first board
    python tools/rr_plan.py --watch 5  # repeat every 5 s
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _board_lines(state: Any) -> List[str]:
    lines: List[str] = []
    board = getattr(state, "board", None)
    if board is None:
        return ["   (доска не прочитана)"]
    for row in range(board.rows):
        cells = [c for c in board.cells if c.row == row]
        parts = []
        for cell in cells:
            if getattr(cell, "occupied", False):
                rank = int(getattr(cell, "rank", 0) or 0)
                mark = "" if getattr(cell, "rank_known", True) else "?"
                parts.append(f"{cell.unit_type[:9]:<9} r{rank}{mark}")
            else:
                parts.append("-" * 12)
        lines.append(f"   {chr(65 + row)} | " + " | ".join(parts))
    return lines


def _rec_lines(state: Any, recs: List[Any]) -> List[str]:
    from game.auto_controller import AutoMergeController

    controller = AutoMergeController()
    out: List[str] = []
    for i, rec in enumerate(recs, 1):
        summary = getattr(rec, "action_summary", str(rec))
        conf = getattr(rec, "confidence_pct", 0)
        score = getattr(rec, "score", 0.0)
        out.append(f"   {i}. {summary}  conf={conf}%  score={score:.2f}")
        for why in (getattr(rec, "why_points", None) or [])[:3]:
            out.append(f"        · {why}")
        if getattr(rec, "action_type", None) is not None:
            action = str(getattr(rec.action_type, "value", rec.action_type))
            if action == "MERGE":
                src, tgt = getattr(rec, "source_cell", None), getattr(rec, "target_cell", None)
                kind = str(getattr(rec, "merge_kind", "standard") or "standard")
                if not src or not tgt or not controller.parse_cell(src) or not controller.parse_cell(tgt):
                    out.append("        ! клетки не разобраны")
                    continue
                legal, why = controller._merge_legality(state, src, tgt, kind)
                out.append(
                    "        -> доска: " + ("ОК, можно тянуть" if legal else f"ОТКАЗ: {why}")
                )
    return out


def _report(source: Any, ai: Any) -> bool:
    from game.game_state import GameState

    state = GameState()
    if not source.apply_to(state):
        print("[-] доска ещё не готова (CV-режим или чтение не удалось)", flush=True)
        return False
    # The GUI gets this from the CV screen detector; here the live memory board
    # itself proves we are in a match, and leaving it at 0.0 would report a
    # quality the app never sees (and hide the confidence gate).
    state.state_quality.screen_quality = 1.0
    state.state_quality.compute_overall()
    state.overall_confidence = state.state_quality.overall_quality

    units = sum(1 for c in state.board.cells if getattr(c, "occupied", False))
    quality = getattr(state.state_quality, "overall_quality", 0.0)
    wave = f"{state.wave}/{state.wave_total}" if state.wave_total else state.wave
    # Read the clock from the live snapshot, not from GameState: that field has
    # a legacy 30 s default that must not be printed as if it were a measurement.
    live_status = source.status()
    clock = ""
    if live_status.get("time_left"):
        clock = f", таймер {str(live_status['time_left']).lstrip('.')}"
    if live_status.get("boss_time"):
        clock += f" (босс {str(live_status['boss_time']).lstrip('.')})"
    print(
        f"[i] юнитов {units}/15, мана {state.mana}, волна {wave}{clock}, "
        f"качество {quality:.2f} ({getattr(state.state_quality, 'quality_grade', '?')}), "
        f"рука {len(state.hand_units)}"
        + (f", спавн {state.summon_cost}" if state.summon_cost is not None else ""),
        flush=True,
    )
    for line in _board_lines(state):
        print(line, flush=True)
    pairs = {}
    for cell in state.board.cells:
        if getattr(cell, "occupied", False):
            pairs.setdefault((cell.unit_type, int(cell.rank or 0)), []).append(cell.label)
    merges = [(k, v) for k, v in pairs.items() if len(v) > 1]
    if merges:
        print("   пары одного ранга: " + ", ".join(f"{k[0]} r{k[1]} {'+'.join(v)}" for k, v in merges), flush=True)
    else:
        print("   пар одного ранга и типа нет — мерджить нечего", flush=True)

    recs = ai.update_state(state)
    status = ai.status
    conf_state = getattr(ai.get_confidence_state(), "value", ai.get_confidence_state())
    print(f"[AI] статус {status} (обучение: {conf_state})", flush=True)
    if recs:
        for line in _rec_lines(state, recs):
            print(line, flush=True)
    else:
        expl = ai.last_explanation
        best = getattr(expl, "best_action", "") if expl is not None else ""
        print(f"[AI] рекомендаций нет: {best or 'нет данных'}", flush=True)
        for why in (getattr(expl, "why_points", None) or [])[:3] if expl is not None else []:
            print(f"        · {why}", flush=True)
    return True


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watch", type=float, default=0.0, help="повторять каждые N секунд (0 = один отчёт)")
    ap.add_argument("--count", type=int, default=0, help="остановиться после N отчётов")
    ap.add_argument("--wait", type=float, default=45.0, help="сколько ждать первую доску, секунд")
    ap.add_argument("--offsets", default="", help="путь к offsets.json")
    args = ap.parse_args(argv)

    from ai.shadow_ai import ShadowAI
    from app.config import AssistantConfig
    from memory.live_source import MemoryBoardSource

    source = MemoryBoardSource("MEMORY", offsets_path=args.offsets or None, poll_hz=10.0)
    # The GUI hands Shadow AI the real database, and its confidence state
    # (INSUFFICIENT_DATA / LEARNING / READY) caps the recommendation confidence:
    # without the database this tool would report ~20 % and disagree with the
    # app it is supposed to explain.
    try:
        from data.database import Database

        db = Database(AssistantConfig().db_path)
    except Exception as exc:
        print(f"[!] БД недоступна ({exc}); уверенность будет занижена", flush=True)
        db = None
    ai = ShadowAI(db)
    started = time.perf_counter()
    printed_connecting = False
    try:
        board_at = 0.0
        signals_wait_printed = False
        while True:
            st = source.status()
            if st["state"] == "error":
                print(f"[-] память: {st.get('error')}", flush=True)
                return 1
            if not printed_connecting:
                print("[i] ждём доску из памяти (~20 с на скан)…", flush=True)
                printed_connecting = True
            elapsed = time.perf_counter() - started
            if st["state"] == "ready" and st.get("units"):
                if not board_at:
                    board_at = time.perf_counter()
                    print(f"[+] доска готова за {board_at - started:.1f} с", flush=True)
                # Mana/wave/hand are discovered by their own ~20 s sweep; a report
                # without them reads like a broken reader instead of "still
                # scanning", so wait for the signals before the first snapshot.
                if st.get("mana") is not None or (time.perf_counter() - started) > args.wait:
                    break
                if not signals_wait_printed:
                    print("[i] ждём ману/волну/руку (свой скан)…", flush=True)
                    signals_wait_printed = True
                time.sleep(0.5)
                continue
            if elapsed > args.wait:
                print(f"[-] доска не появилась за {args.wait:.0f} с (матч идёт?)", flush=True)
                return 1
            time.sleep(0.5)

        seen = 0
        while True:
            ok = _report(source, ai)
            seen += 1
            if args.count and seen >= args.count:
                return 0 if ok else 1
            if args.watch <= 0:
                return 0
            print("", flush=True)
            time.sleep(args.watch)
    finally:
        source.stop()


if __name__ == "__main__":
    raise SystemExit(main())
