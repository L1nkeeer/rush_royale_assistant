"""`tools/rr_doctor.py`: the post-patch contract check.

The tool exists so a renamed field is a one-line diagnosis instead of "the
assistant shows fewer pawns".  Its whole value is in *where* it looks: each
class/field pair must match what `memory/` actually reads, and a class that
il2cpp creates lazily (popups, hand) must not be reported as a broken build.

Everything here runs offline against stubs: no game process, no heap scans.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import rr_doctor
from tools.rr_doctor import (
    EMPTY,
    ERROR,
    FATAL,
    MISSING,
    OK,
    SKIP,
    Check,
    Spec,
    contract,
    contract_checks,
    field_gaps,
    summarize,
)

OFFSETS = Path(__file__).resolve().parents[1] / "memory" / "offsets.json"


class FakeField:
    def __init__(self, name: str, offset: int = 0) -> None:
        self.name = name
        self.offset = offset


class FakeKlass:
    def __init__(self, name: str, namespace: str = "", fields=()) -> None:
        self.name = name
        self.namespace = namespace
        self.address = hash(name) & 0xFFFFFFFF
        self._fields = [FakeField(f) for f in fields]


class FakeIc:
    """`all_fields` over a class plus an optional parent chain."""

    def __init__(self, parents=None) -> None:
        self.parents = parents or {}

    def all_fields(self, klass):
        out = [(klass, f) for f in klass._fields]
        parent = self.parents.get(klass.name)
        if parent is not None:
            out.extend((parent, f) for f in parent._fields)
        return out


# ------------------------------------------------------------------ contract
def test_contract_reads_the_shipped_offsets_file():
    cfg = json.loads(OFFSETS.read_text(encoding="utf-8"))
    specs = contract(cfg, slot_class="SlotController")
    keys = {s.key for s in specs}
    assert {"board", "pawn", "slot", "screen", "player", "popup", "label"} <= keys
    by_key = {s.key: s for s in specs}
    assert by_key["board"].klass == "BoardSlotController"
    assert by_key["pawn"].klass == "PawnController"
    assert by_key["slot"].klass == "SlotController"
    assert by_key["popup"].klass == "DamageController"
    assert by_key["label"].klass == "LettersText"


def test_contract_puts_each_field_on_the_class_that_declares_it():
    """The trap this tool hit on its first live run.

    `_mpText`/`_nicknameText` are `PlayerView` fields reached through
    `GameScreen._playerViews`, and `<HZSJ>`/`_mergeText` are the slot class's
    fields.  Asking `GameScreen`/`PawnController` for them reported a healthy
    build as broken.
    """
    cfg = json.loads(OFFSETS.read_text(encoding="utf-8"))
    by_key = {s.key: s for s in contract(cfg, slot_class="SlotController")}

    assert "_playerViews" in by_key["screen"].fields
    assert "_mpText" not in by_key["screen"].fields, "mana lives on PlayerView"
    assert "_mpText" in by_key["player"].fields
    assert "_playerHand" in by_key["player"].fields

    assert "<HZSJ>k__BackingField" in by_key["slot"].fields
    assert "_mergeText" in by_key["slot"].fields
    assert "<HZSJ>k__BackingField" not in by_key["pawn"].fields


def test_contract_skips_a_spec_without_a_class_name():
    """No live cell -> no slot name -> no slot spec.

    The popup names do survive an empty config because they come from
    `memory.damage_feed` (the shipped reader), not from `offsets.json`.
    """
    specs = contract({"board_class": "B", "unit_class": "", "signals": {"screen_class": ""}})
    keys = [s.key for s in specs]
    assert "slot" not in keys, "the slot class is discovered, never assumed"
    assert keys[0] == "board" and specs[0].klass == "B"
    assert "popup" in keys and "label" in keys


def test_lazily_created_classes_are_marked_and_the_board_chain_is_not():
    cfg = json.loads(OFFSETS.read_text(encoding="utf-8"))
    by_key = {s.key: s for s in contract(cfg, slot_class="SlotController")}
    # il2cpp materialises these on first use: absent in the menu.
    for key in ("popup", "label", "hand_view", "hand_pawn"):
        assert by_key[key].lazy, key
    # The app cannot start without these, so a miss is a broken build.
    for key in ("board", "pawn", "slot", "screen"):
        assert not by_key[key].lazy, key


# -------------------------------------------------------------------- checks
def test_slot_class_name_comes_from_a_live_cell_not_from_config():
    """The reader finds the slot class with `class_of()`; the doctor mirrors it."""

    class _Ic:
        def class_of(self, addr):
            return FakeKlass("SlotController") if addr == 0xABC else None

    class _Picked:
        cells = {0: 0xABC, 1: 0xABC}

    class _Reader:
        ic = _Ic()
        _picked = _Picked()

    assert rr_doctor.slot_class_name(_Reader()) == "SlotController"


def test_slot_class_name_is_none_without_a_board_or_a_process():
    class _Empty:
        ic = None
        _picked = None

    assert rr_doctor.slot_class_name(_Empty()) is None

    class _NoCells:
        class _Ic:
            def class_of(self, addr):
                raise AssertionError("must not be called")

        ic = _Ic()
        _picked = type("P", (), {"cells": {}})()

    assert rr_doctor.slot_class_name(_NoCells()) is None


def test_field_gaps_sees_inherited_fields():
    parent = FakeKlass("Base", fields=["_sprite"])
    child = FakeKlass("PawnController", fields=["HZHB"])
    ic = FakeIc({child.name: parent})
    assert field_gaps(ic, child, ["HZHB", "_sprite"]) == []
    assert field_gaps(ic, child, ["HZHB", "_nope"]) == ["_nope"]


def test_a_missing_board_class_is_fatal_and_a_missing_popup_is_not():
    specs = [Spec("board", "BoardSlotController", None, ()), Spec("popup", "DamageController", None, (), lazy=True)]
    checks = contract_checks(FakeIc(), specs, {"board": None, "popup": None})
    by_key = {c.key: c for c in checks}
    assert by_key["board"].status == MISSING
    assert by_key["board"].fatal is True
    assert by_key["popup"].status == EMPTY, "lazy class absent is not a broken build"
    assert by_key["popup"].fatal is False

    code, verdict = summarize(checks)
    assert code == 1 and "board" in verdict


def test_a_missing_field_on_a_lazy_class_is_empty_not_missing():
    klass = FakeKlass("LettersText", fields=["Text"])
    specs = [Spec("label", "LettersText", None, ("Text", "HCCD"), lazy=True)]
    checks = contract_checks(FakeIc(), specs, {"label": klass})
    assert checks[0].status == EMPTY
    assert "HCCD" in checks[0].detail
    assert summarize(checks)[0] == 0


def test_a_missing_field_on_the_slot_class_is_fatal():
    """Renaming `<HZSJ>` empties every cell; that must not read as 'no pawns'."""
    klass = FakeKlass("SlotController", fields=["_mergeText"])
    specs = [Spec("slot", "SlotController", None, ("<HZSJ>k__BackingField", "_mergeText"))]
    checks = contract_checks(FakeIc(), specs, {"slot": klass})
    assert checks[0].status == MISSING
    assert checks[0].fatal is True
    assert "slot" in FATAL


def test_a_healthy_contract_reports_ok_and_exits_zero():
    klass = FakeKlass("BoardSlotController", fields=["HLMZ", "_slotController"])
    specs = [Spec("board", "BoardSlotController", None, ("HLMZ", "_slotController"))]
    checks = contract_checks(FakeIc(), specs, {"board": klass})
    assert checks[0].status == OK
    assert summarize(checks) == (0, "всё на месте")


# ------------------------------------------------------------------- verdict
def test_strict_fails_on_empty_but_the_default_does_not():
    checks = [Check("board", OK, ""), Check("hand_read", EMPTY, "руки нет")]
    assert summarize(checks)[0] == 0
    code, verdict = summarize(checks, strict=True)
    assert code == 1 and "hand_read" in verdict


def test_a_non_fatal_miss_is_a_warning_not_a_failure():
    checks = [Check("board", OK, ""), Check("stats", MISSING, "нет класса")]
    code, verdict = summarize(checks)
    assert code == 0
    assert "потеряно" in verdict and "stats" in verdict


def test_an_error_check_does_not_change_the_exit_code_by_default():
    checks = [Check("board", OK, ""), Check("screen_read", ERROR, "process died")]
    assert summarize(checks)[0] == 0


def test_status_words_are_the_documented_ones():
    assert {OK, EMPTY, MISSING, ERROR, SKIP} == {"ok", "empty", "missing", "error", "skip"}


# --------------------------------------------------------------- formatting
def test_fmt_keeps_the_key_column_aligned():
    line = rr_doctor._fmt(Check("board", OK, "x"))
    assert line.startswith("  board ")
    assert OK in line and line.endswith("x")


def test_json_output_is_serialisable():
    """`--json` must not leak a dataclass into `json.dumps`."""
    checks = [Check("board", OK, "fine")]
    payload = {"checks": [c.__dict__ for c in checks], "verdict": "ok", "code": 0}
    assert json.loads(json.dumps(payload, ensure_ascii=False))["checks"][0]["status"] == OK


# ------------------------------------------------------------- live readers
class _Unit:
    def __init__(self, type_id: str) -> None:
        self.type_id = type_id


def test_board_check_reports_types_and_empty_board():
    class Reader:
        def __init__(self, units):
            self._units = units

        def read_units(self):
            return self._units

    check = rr_doctor._board_check(Reader([_Unit("witch"), _Unit("witch"), _Unit("clock")]))
    assert check.status == OK
    assert "3 пешек" in check.detail and "witch x2" in check.detail

    empty = rr_doctor._board_check(Reader([]))
    assert empty.status == EMPTY


def test_board_check_turns_a_raise_into_an_error_check():
    class Reader:
        def read_units(self):
            raise RuntimeError("access denied")

    check = rr_doctor._board_check(Reader())
    assert check.status == ERROR
    assert "access denied" in check.detail


def test_last_poll_wins_for_an_empty_pool():
    """A pool that is known but drawing nothing is `empty`, not a 0/s rate."""
    class Feed:
        items = []
        error = ""

        def collect(self):
            return 0

    check = rr_doctor._popup_check(Feed(), watch=0.0)
    assert check.status == EMPTY


def test_a_pool_that_never_registered_is_reported_as_empty():
    class Feed:
        items = []
        error = "class not registered yet: DamageController"

        def collect(self):
            return 0

    check = rr_doctor._popup_check(Feed(), watch=0.0)
    assert check.status == EMPTY
    assert "registered" in check.detail


def test_stats_that_are_empty_are_the_documented_result():
    class Dps:
        def snapshot(self):
            return []

    check = rr_doctor._stats_check(Dps())
    assert check.status == EMPTY
    assert "ожидаемо" in check.detail


class _HandSnapshot:
    def __init__(self, slugs, spawn_cost=None, basis="unknown", note=""):
        self._slugs = tuple(slugs)
        self.spawn_cost = spawn_cost
        self.can_spawn_basis = basis
        self.note = note

    def unit_slugs(self):
        return self._slugs


def test_hand_check_waits_for_the_background_scan():
    """`read()` returns None on its first call and starts the scan; a doctor
    that read once would call a live match "no hand" every single time."""

    class Hand:
        def __init__(self):
            self.calls = 0
            self.busy = True

        def read(self, board_live=False):
            self.calls += 1
            if self.calls == 1:
                return None  # start of the scan
            self.busy = False
            return _HandSnapshot(["witch", "clock"], spawn_cost=3, basis="mana")

        def status(self):
            return {"discovering": self.busy}

    check = rr_doctor._hand_check(Hand(), board_live=True, wait=5.0)
    assert check.status == OK
    assert check.detail.startswith("witch/clock")
    assert "спавн 3" in check.detail


def test_hand_check_reports_a_still_running_scan_as_skip_not_empty():
    class Hand:
        def read(self, board_live=False):
            return None

        def status(self):
            return {"discovering": True}

    check = rr_doctor._hand_check(Hand(), board_live=True, wait=0.1)
    assert check.status == SKIP
    assert "ещё идёт" in check.detail


def test_hand_check_reports_a_finished_scan_with_no_hand_as_empty():
    class Hand:
        def read(self, board_live=False):
            return None

        def status(self):
            return {"discovering": False}

    check = rr_doctor._hand_check(Hand(), board_live=True, wait=0.1)
    assert check.status == EMPTY


def test_hand_check_shows_no_basis_when_it_is_unknown():
    class Hand:
        def read(self, board_live=False):
            return _HandSnapshot(["witch"], spawn_cost=4)

        def status(self):
            return {"discovering": False}

    check = rr_doctor._hand_check(Hand(), board_live=True)
    assert check.status == OK
    assert "(" not in check.detail