"""One command that answers "does the memory layer still match this build?".

Every reader in `memory/` depends on a chain of *names*, resolved at runtime:
a class (`BoardSlotController`), its fields (`_slotController`), the native Unity
link, and a second class hanging off the first (`LettersText`).  A game patch
renames or removes one of them and the assistant does not crash - it silently
reports fewer pawns, no mana, or an empty hand.  Hunting that down by hand means
running four probes and comparing their output.

`rr_doctor.py` walks the same contract the app walks, in one process, and prints
one line per link:

    connect    ok       10924, за 19.0 с
    board_read ok       7 пешек (clock x4, witch x3), 6.4 мс
    board      ok       BoardSlotController: 4 полей
    pawn       ok       PawnController: 2 полей
    slot       ok       SlotController: 2 полей
    screen     ok       GameScreen: 4 полей
    player     ok       PlayerView: 3 полей
    popup      ok       DamageController: 1 полей
    label      ok       LettersText: 2 полей
    classes    ok       11/11 за 50.9 с
    screen_read ok      игрок Мясник из Кении, мана 40574, волна 24/25
    hand_read  empty    рука не найдена (меню или матч без руки)
    popup_read ok       27 видимых, урон/с 11672709 (98 за окно)
    stats_read empty    строк нет (ожидаемо: статистика пуста в бою)

Two groups of lines: the `classes` block checks *names* (a class exists and
declares the fields the readers ask for), the `_read` lines check *values*
(the shipped reader, run for real).  A patch usually breaks one group and not
the other, and the split says which.

Statuses:

    ok       class + fields resolve and the live read works
    empty    the contract is intact, the game just has nothing to show
             (menu, no hand drawn, no hit drawn yet)
    missing  a name from `memory/offsets.json` no longer exists in the client
    error    the read raised (process gone, access denied)
    skip     not evaluated (`--no-wait`, or the GameScreen heap walk has not
             finished yet)

A class il2cpp creates lazily (`DamageController`, `LettersText`, the hand
views, `PawnStatistics`) reports `empty` when absent: before the first drawn
hit or the first hand the class genuinely is not in memory, and a young session
must not look like a broken build.

Exit code: 0 unless a link the assistant cannot work without is `missing`
(board / pawn / slot / screen classes and their fields).  `--strict` also fails
on `empty`.  Read-only: the handle is opened with `PROCESS_VM_READ`.

Usage:

    python tools/rr_doctor.py                # full check (connect ~20 s)
    python tools/rr_doctor.py --json         # machine-readable
    python tools/rr_doctor.py --no-wait      # do not wait for the GameScreen scan
    python tools/rr_doctor.py --watch 3      # also measure the damage rate for 3 s
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OK = "ok"
EMPTY = "empty"
MISSING = "missing"
ERROR = "error"
SKIP = "skip"

# A link the assistant cannot run without.  Everything else degrades a feature.
# `slot` is in here because the board reader resolves the pawn and the rank text
# through `SlotController`, so a renamed `<HZSJ>` yields a board with every cell
# empty - a failure that would otherwise look like "no pawns on screen".
FATAL = {"board", "pawn", "slot", "screen"}

# How long to wait for the off-thread `GameScreen` discovery before reporting
# "skip".  The scan is a ~2 GB heap walk; on a busy machine it has taken 20 s.
SCREEN_WAIT_SEC = 30.0


@dataclass(frozen=True)
class Check:
    """One link of the chain, as measured."""

    key: str
    status: str
    detail: str

    @property
    def fatal(self) -> bool:
        if self.key in ("process", "connect") and self.status == ERROR:
            return True
        return self.key in FATAL and self.status == MISSING


@dataclass(frozen=True)
class Spec:
    """One class the assistant resolves, and the fields it needs from it."""

    key: str
    klass: str
    namespace: Optional[str]
    fields: Tuple[str, ...] = ()
    # il2cpp materialises a class struct on first use, so "not in memory" can
    # mean "the game has not needed it yet" (the popup classes appear only once
    # a hit is drawn).  A lazy miss is `empty`, not `missing` - a broken build
    # and a young session must not look identical.
    lazy: bool = False


def slot_class_name(reader: Any) -> Optional[str]:
    """Name of the class the board's `_slotController` really points at.

    The reader does not hardcode this - it calls `class_of(slot)` on the live
    object - so the doctor must not invent it either.  Reading it off a cell of
    the board that was just read is the same discovery the app performs, which
    means a patch that renames the class cannot make the doctor pass while the
    assistant fails (or the reverse).
    """
    cells = getattr(getattr(reader, "_picked", None), "cells", None)
    if not cells:
        return None
    ic = getattr(reader, "ic", None)
    if ic is None:
        return None
    try:
        slot = next(iter(cells.values()))
        klass = ic.class_of(slot) if slot else None
    except Exception:
        return None
    return klass.name if klass is not None else None


def contract(cfg: Dict[str, Any], slot_class: Optional[str] = None) -> List[Spec]:
    """The class/field names the readers use, read from `offsets.json`.

    Names - never offsets: a patch that moves a field is harmless, a patch that
    renames one is exactly what this tool is for.  Popup class names come from
    `memory.damage_feed` so the doctor cannot drift from the shipped reader;
    `slot_class` is the live name found by `slot_class_name`.
    """
    sig = cfg.get("signals") if isinstance(cfg.get("signals"), dict) else {}
    dh = cfg.get("hand") if isinstance(cfg.get("hand"), dict) else {}
    st = cfg.get("stats") if isinstance(cfg.get("stats"), dict) else {}

    from memory.damage_feed import POOL_CLASS, TEXT_CLASS

    def pick(*keys: str) -> Optional[str]:
        for k in keys:
            v = cfg.get(k)
            if v:
                return str(v)
        return None

    specs = [
        Spec(
            "board",
            pick("board_class") or "",
            pick("board_namespace"),
            tuple(
                item.strip()
                for k in ("board_index_field", "board_group_field", "board_slot_field",
                          "board_link_field")
                if cfg.get(k)
                for item in str(cfg[k]).split(",")
                if item.strip()
            ),
        ),
        Spec(
            "pawn",
            pick("unit_class") or "",
            pick("unit_namespace"),
            tuple(
                item.strip()
                for k in ("unit_slot_field", "unit_id_field")
                if cfg.get(k)
                for item in str(cfg[k]).split(",")
                if item.strip()
            ),
        ),
        # The pawn link and the rank label live on the *slot*, not on the pawn:
        # `BoardSlotController._slotController` -> the slot class, which carries
        # `<HZSJ>` (the pawn) and `_mergeText`.  Reading them off PawnController
        # is the mistake this table used to make.
        #
        # The name is not in `offsets.json` because the reader does not read it
        # from there either - it asks `class_of()` on a live cell.  Until a cell
        # exists there is nothing to check, so the spec is simply absent.
        Spec(
            "slot",
            str(slot_class or ""),
            pick("board_namespace"),
            tuple(
                item.strip()
                for k in ("unit_pawn_field", "rank_text_field")
                if cfg.get(k)
                for item in str(cfg[k]).split(",")
                if item.strip()
            ),
        ),
        # Mana and nickname are PlayerView fields reached through GameScreen,
        # not GameScreen fields: the screen only holds `_playerViews`.
        Spec(
            "screen",
            str(sig.get("screen_class") or ""),
            sig.get("screen_namespace"),
            tuple(
                str(sig[k])
                for k in ("screen_players", "screen_overlay", "screen_pve_waves",
                          "screen_endless_wave")
                if sig.get(k)
            ),
        ),
        Spec(
            "player",
            str(dh.get("player_view_class") or ""),
            dh.get("player_view_namespace"),
            tuple(
                str(src[k])
                for src in (sig, dh)
                for k in ("player_mana", "player_nickname", "player_hand_field")
                if src.get(k)
            ),
        ),
        Spec("hand_view", str(dh.get("hand_view_class") or ""), None, (), lazy=True),
        Spec("hand_pawn", str(dh.get("hand_pawn_class") or ""), None, (), lazy=True),
        Spec("popup", POOL_CLASS, None, ("_text",), lazy=True),
        Spec("label", TEXT_CLASS, None, ("Text", "HCCD"), lazy=True),
        Spec(
            "stats",
            str(st.get("class") or ""),
            st.get("namespace"),
            tuple(str(st[k]) for k in ("damage_total_field", "pawn_stats_field") if st.get(k)),
        ),
        Spec("stats_pawn", str(st.get("pawn_class") or ""), st.get("pawn_namespace"), (), lazy=True),
    ]
    return [s for s in specs if s.klass]


def field_gaps(ic: Any, klass: Any, names: Sequence[str]) -> List[str]:
    """Field names from `names` that `klass` does not declare, inherited included.

    Includes base classes because the readers do: `PawnController._sprite` lives
    on a parent and a check that only looked at the own field table would report
    a healthy build as broken.
    """
    if not names:
        return []
    present = {f.name for _owner, f in ic.all_fields(klass)}
    return [n for n in names if n not in present]


def resolve(ic: Any, specs: Sequence[Spec]) -> Dict[str, Optional[Any]]:
    """Resolve every class in one heap pass (`find_exact_many`)."""
    wanted = [(s.klass, s.namespace) for s in specs]
    found = ic.find_exact_many(wanted)
    return {s.key: found.get((s.klass, s.namespace)) for s in specs}


def contract_checks(ic: Any, specs: Sequence[Spec], classes: Dict[str, Optional[Any]]) -> List[Check]:
    """Class presence + required fields, before any live read.

    A class missing from memory is `missing` for the board/pawn/screen chain
    (the app cannot start without it) and `empty` for a lazily created class
    (popup, hand, statistics - normal before the game has needed them).
    """
    out: List[Check] = []
    for spec in specs:
        klass = classes.get(spec.key)
        absent = EMPTY if spec.lazy else MISSING
        if klass is None:
            ns = f"{spec.namespace}." if spec.namespace else ""
            out.append(
                Check(spec.key, absent, f"класс {ns}{spec.klass} ещё не создан клиентом")
                if spec.lazy
                else Check(spec.key, absent, f"класс {ns}{spec.klass} не найден")
            )
            continue
        gaps = field_gaps(ic, klass, spec.fields)
        if gaps:
            have = ", ".join(f.name for _o, f in ic.all_fields(klass)) or "—"
            out.append(
                Check(
                    spec.key,
                    absent,
                    f"{klass.name}: нет поля {', '.join(gaps)} (есть: {have[:160]})",
                )
            )
            continue
        detail = f"{klass.name}: {len(spec.fields)} полей" if spec.fields else klass.name
        out.append(Check(spec.key, OK, detail))
    return out


def summarize(checks: Sequence[Check], strict: bool = False) -> Tuple[int, str]:
    """(exit code, one-line verdict) for a finished run."""
    fatal = [c for c in checks if c.fatal]
    if fatal:
        return 1, "сломано: " + ", ".join(f"{c.key} ({c.detail})" for c in fatal)
    if strict and any(c.status in (EMPTY, MISSING, ERROR) for c in checks):
        bad = [c.key for c in checks if c.status in (EMPTY, MISSING, ERROR)]
        return 1, "--strict: не всё готово: " + ", ".join(bad)
    broken = [c.key for c in checks if c.status == MISSING]
    if broken:
        return 0, "работает, но потеряно: " + ", ".join(broken)
    return 0, "всё на месте"


def _fmt(check: Check, width: int = 10) -> str:
    return f"  {check.key:<{width}} {check.status:<7} {check.detail}"


def _board_check(reader: Any) -> Check:
    started = time.perf_counter()
    try:
        units = reader.read_units()
    except Exception as exc:
        return Check("board_read", ERROR, f"read_units: {exc}")
    ms = (time.perf_counter() - started) * 1000.0
    if not units:
        return Check("board_read", EMPTY, "пешек нет (меню / загрузка / конец матча)")
    by_type: Dict[str, int] = {}
    for u in units:
        by_type[str(u.type_id)] = by_type.get(str(u.type_id), 0) + 1
    kinds = ", ".join(f"{k} x{v}" for k, v in sorted(by_type.items(), key=lambda kv: -kv[1]))
    return Check("board_read", OK, f"{len(units)} пешек ({kinds}), {ms:.1f} мс")


def _screen_check(signals: Any, board_live: bool, wait: float) -> Check:
    try:
        signals.ensure_discovery()
        started = time.perf_counter()
        while time.perf_counter() - started < wait and not signals.status()["screen"]:
            time.sleep(0.25)
        snapshot = signals.read(board_live=board_live)
    except Exception as exc:
        return Check("screen_read", ERROR, f"signals: {exc}")
    if snapshot is None:
        state = signals.status()
        if state.get("discovering"):
            # Not a negative result: the heap walk is still running, and the
            # board above can be perfectly readable while it does (the board
            # needs 2 classes, the screen scan is its own sweep).
            return Check("screen_read", SKIP, "скан GameScreen ещё идёт (не дождались)")
        if not state.get("screen"):
            return Check("screen_read", EMPTY, "GameScreen не найден (меню / загрузка)")
        return Check("screen_read", EMPTY, "экран есть, но волна и таймер пусты")
    parts: List[str] = []
    if snapshot.player:
        parts.append(f"игрок {snapshot.player}")
    parts.append(f"мана {snapshot.mana}" if snapshot.mana is not None else "мана ?")
    if snapshot.wave is not None:
        total = snapshot.wave_total
        parts.append(f"волна {snapshot.wave}/{total}" if total else f"волна {snapshot.wave}")
    else:
        parts.append("волна ?")
    if snapshot.time_left:
        parts.append(f"таймер {snapshot.time_left}")
    return Check("screen_read", OK, ", ".join(parts))


def _hand_check(hand: Any, board_live: bool, wait: float = 0.0) -> Check:
    """Live hand read.  `read()` never scans on the calling thread: its first
    call returns `None` and *starts* the background scan, so a single read
    during a match would always look like "no hand".  Wait for the scan the
    same way the screen check does, then re-read.
    """
    try:
        snapshot = hand.read(board_live=board_live)
        if snapshot is None:
            started = time.perf_counter()
            while time.perf_counter() - started < wait:
                state = hand.status()
                if not state.get("discovering"):
                    break
                time.sleep(0.25)
                snapshot = hand.read(board_live=board_live)
                if snapshot is not None:
                    break
    except Exception as exc:
        return Check("hand_read", ERROR, f"hand: {exc}")
    if snapshot is None:
        if hand.status().get("discovering"):
            return Check("hand_read", SKIP, "скан руки ещё идёт (не дождались)")
        return Check("hand_read", EMPTY, "рука не найдена (меню или матч без руки)")
    slugs = list(snapshot.unit_slugs())
    if not slugs:
        note = snapshot.note or "слотов нет"
        return Check("hand_read", EMPTY, note[:120])
    cost = f", спавн {snapshot.spawn_cost}" if snapshot.spawn_cost is not None else ""
    basis = f" ({snapshot.can_spawn_basis})" if snapshot.can_spawn_basis not in ("", "unknown") else ""
    return Check("hand_read", OK, "/".join(slugs) + cost + basis)


def _popup_check(feed: Any, watch: float = 0.0) -> Check:
    try:
        feed.collect()
    except Exception as exc:
        return Check("popup_read", ERROR, f"collection: {exc}")
    if feed.error:
        # Before the first drawn hit il2cpp has not created the classes yet.
        state = MISSING if "not found" in feed.error else EMPTY
        return Check("popup_read", state, feed.error[:140])
    if not feed.items:
        return Check("popup_read", EMPTY, "видимых всплывашек нет (ни одного удара на экране)")
    if watch <= 0:
        return Check("popup_read", OK, f"{len(feed.items)} видимых")
    deadline = time.monotonic() + watch
    while time.monotonic() < deadline:
        time.sleep(0.05)
        feed.poll()
    rate = feed.rate()
    hits = feed.hits_in_window()
    if rate is None:
        return Check("popup_read", OK, f"{len(feed.items)} видимых, урон/с не измерен")
    return Check("popup_read", OK, f"{len(feed.items)} видимых, урон/с {rate:.0f} ({hits} за окно)")


def _stats_check(dps: Any) -> Check:
    try:
        rows = dps.snapshot()
    except Exception as exc:
        return Check("stats_read", ERROR, f"stats: {exc}")
    if not rows:
        # Documented result: the statistics objects stay empty during a match.
        return Check("stats_read", EMPTY, "строк нет (ожидаемо: статистика пуста в бою)")
    return Check("stats_read", OK, f"{len(rows)} строк")


def run(
    *,
    offsets: str = "",
    wait: float = SCREEN_WAIT_SEC,
    watch: float = 0.0,
    cfg: Optional[Dict[str, Any]] = None,
) -> List[Check]:
    """Walk the whole chain once.  Never raises: a dead process is a check."""
    from memory.board_reader import BoardMemory
    from memory.damage_feed import PopupFeed
    from memory.dps import DamageStats
    from memory.hand import HandReader
    from memory.signals import SignalReader

    try:
        reader = BoardMemory(offsets) if offsets else BoardMemory()
    except Exception as exc:
        return [Check("process", ERROR, f"не открыть процесс: {exc}")]
    local_cfg = dict(cfg if cfg is not None else (getattr(reader, "cfg", None) or {}))

    checks: List[Check] = []
    started = time.perf_counter()
    try:
        reader.connect()
    except Exception as exc:
        return [Check("connect", ERROR, str(exc)[:200])]
    checks.append(
        Check("connect", OK, f"{reader.proc.pid if reader.proc else '?'}, "
                            f"за {time.perf_counter() - started:.1f} с")
    )

    ic = reader.ic
    board = _board_check(reader)
    checks.append(board)
    board_live = board.status == OK

    # One heap pass for every other class in the contract.  The slot class is
    # discovered from a live cell (exactly as the reader does), so it is only
    # part of the contract when the board actually had a cell to look at.
    slot_class = slot_class_name(reader)
    specs = contract(local_cfg, slot_class=slot_class)
    started = time.perf_counter()
    try:
        classes = resolve(ic, specs)
    except Exception as exc:
        checks.append(Check("classes", ERROR, str(exc)[:160]))
        classes = {}
    checks.extend(contract_checks(ic, specs, classes))
    note = "" if slot_class else " (класс слота не проверен: доска пуста)"
    checks.append(Check("classes", OK, f"{sum(1 for v in classes.values() if v)}/{len(specs)} "
                                        f"за {time.perf_counter() - started:.1f} с{note}"))

    # Live reads.  Each reader is the one the app uses, so a pass here means the
    # shipped code path works, not a reimplementation of it.
    try:
        signals = SignalReader(ic, cfg=local_cfg, player_name=str(local_cfg.get("player_name") or ""))
        checks.append(_screen_check(signals, board_live, wait))
    except Exception as exc:
        checks.append(Check("screen_read", ERROR, str(exc)[:160]))

    try:
        hand = HandReader(
            ic,
            cfg=local_cfg,
            player_name=str(local_cfg.get("player_name") or ""),
            deck_units=local_cfg.get("deck_units"),
            resolve_ids=False,
        )
        checks.append(_hand_check(hand, board_live, wait))
    except Exception as exc:
        checks.append(Check("hand_read", ERROR, str(exc)[:160]))

    feed = None
    try:
        feed = PopupFeed(ic, cfg=local_cfg)
        checks.append(_popup_check(feed, watch=watch))
    except Exception as exc:
        checks.append(Check("popup_read", ERROR, str(exc)[:160]))

    try:
        checks.append(_stats_check(DamageStats(ic, cfg=local_cfg)))
    except Exception as exc:
        checks.append(Check("stats_read", ERROR, str(exc)[:160]))
    return checks


def main(argv: Optional[Sequence[str]] = None) -> int:
    # The status words are Russian; the Windows console defaults to cp1251 and
    # would raise on any character outside it.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--offsets", default="", help="path to offsets.json")
    ap.add_argument("--no-wait", action="store_true",
                    help="do not wait for the GameScreen heap scan (report skip)")
    ap.add_argument("--wait", type=float, default=SCREEN_WAIT_SEC,
                    help=f"seconds to wait for the GameScreen scan (default {SCREEN_WAIT_SEC:.0f})")
    ap.add_argument("--watch", type=float, default=0.0,
                    help="seconds to poll the popup pool and report a damage rate")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 on empty/missing/error, not just on a broken board chain")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    checks = run(
        offsets=args.offsets,
        wait=0.0 if args.no_wait else max(0.0, args.wait),
        watch=max(0.0, args.watch),
    )
    code, verdict = summarize(checks, strict=args.strict)

    if args.json:
        print(json.dumps({"checks": [asdict(c) for c in checks],
                          "verdict": verdict, "code": code}, ensure_ascii=False))
        return code

    for check in checks:
        print(_fmt(check), flush=True)
    print(f"\n{verdict}", flush=True)
    if any(c.status == MISSING for c in checks):
        print("подсказка: какие имена живы сейчас — "
              "python tools/rr_statprobe.py --filter <часть имени>", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())