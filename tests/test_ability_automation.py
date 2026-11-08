"""Regression tests for the hero / battle-spell automation.

The two abilities are HUD buttons whose readiness comes from the client's own
widgets (`Image.m_FillAmount` and `Selectable.m_Interactable`), so the tests pin:

* the memory parsing of those widgets (`SignalReader._player_abilities`);
* the controller's safety gates (`can_press_ability`);
* the ROI-centre click math (`ability_to_screen_coords`);
* the calibration/config round-trip that carries the battle-spell ROI.
"""

from __future__ import annotations

import json
import struct
import time
from dataclasses import dataclass

import pytest

from app.config import AssistantConfig, BoardCalibration
from game.auto_controller import AutoMergeController
from game.game_state import GameState
from memory import signals as signals_module
from memory.signals import ABILITY_READY_FILL, SignalReader
from vision.calibration import CalibrationProfile, CalibrationSystem, ViewportROI


# --------------------------------------------------------------------------- #
# Fake il2cpp heap: enough of the reflection API for `_player_abilities`.
# --------------------------------------------------------------------------- #
@dataclass
class _Field:
    name: str
    offset: int


class _Class:
    def __init__(self, name: str, fields: list[_Field]):
        self.name = name
        self.fields = fields


class _Proc:
    def __init__(self, pointers: dict[int, int], floats: dict[int, float], bools: dict[int, bool]):
        self.pointers = pointers
        self.floats = floats
        self.bools = bools

    def u64(self, addr: int) -> int:
        return self.pointers.get(addr, 0)

    def read(self, addr: int, n: int) -> bytes:
        if addr in self.floats:
            return struct.pack("<f", self.floats[addr])[:n]
        if addr in self.bools:
            return bytes([1 if self.bools[addr] else 0])[:n]
        return b""


class _Ic:
    def __init__(self, classes: dict[int, _Class], proc: _Proc):
        self.classes = classes
        self.p = proc

    def class_of(self, addr: int):
        return self.classes.get(addr)

    def fields(self, klass: _Class):
        return klass.fields

    def all_fields(self, klass: _Class):
        return []


PLAYER = 0x100000
HERO_VIEW = 0x200000
CHARGE = 0x210000
SKILLS = 0x300000
SPELL_VIEW = 0x400000
FILLER = 0x410000
BUTTON = 0x420000

PLAYER_CLASS = _Class(
    "PlayerView",
    [_Field("_heroAbilityButton", 0x20), _Field("_battleSkillsView", 0x28)],
)
HERO_CLASS = _Class("HeroAbilityButtonView", [_Field("_chargeProgress", 0x30)])
IMAGE_CLASS = _Class("Image", [_Field("m_FillAmount", 0xFC)])
SKILLS_CLASS = _Class("BattleSkillsView", [_Field("_battleSpellView", 0x28)])
SPELL_CLASS = _Class(
    "BattleSpellView",
    [_Field("_filler", 0x28), _Field("_button", 0x30)],
)
BUTTON_CLASS = _Class("Button", [_Field("m_Interactable", 0xD8)])


def _reader(
    *,
    hero_fill: float | None = 1.0,
    spell_fill: float | None = 1.0,
    spell_interactable: bool | None = True,
    hero_view: int | None = HERO_VIEW,
    spell_view: int | None = SPELL_VIEW,
) -> SignalReader:
    pointers = {
        PLAYER + 0x20: hero_view or 0,
        PLAYER + 0x28: SKILLS,
        HERO_VIEW + 0x30: CHARGE,
        SKILLS + 0x28: spell_view or 0,
        SPELL_VIEW + 0x28: FILLER,
        SPELL_VIEW + 0x30: BUTTON,
    }
    floats: dict[int, float] = {}
    if hero_fill is not None:
        floats[CHARGE + 0xFC] = hero_fill
    if spell_fill is not None:
        floats[FILLER + 0xFC] = spell_fill
    bools: dict[int, bool] = {}
    if spell_interactable is not None:
        bools[BUTTON + 0xD8] = spell_interactable

    classes = {
        PLAYER: PLAYER_CLASS,
        HERO_VIEW: HERO_CLASS,
        CHARGE: IMAGE_CLASS,
        SKILLS: SKILLS_CLASS,
        SPELL_VIEW: SPELL_CLASS,
        FILLER: IMAGE_CLASS,
        BUTTON: BUTTON_CLASS,
    }
    ic = _Ic(classes, _Proc(pointers, floats, bools))
    return SignalReader(ic)


@pytest.fixture(autouse=True)
def _live_widgets(monkeypatch):
    # The fake heap has no native GameObject; every widget is "live" for the
    # parsing tests, which is what the real HUD reports during a match.
    monkeypatch.setattr(signals_module, "is_live", lambda *a, **k: True)


# --------------------------------------------------------------------------- #
# Memory parsing
# --------------------------------------------------------------------------- #
def test_full_charge_marks_both_abilities_ready():
    reader = _reader(hero_fill=1.0, spell_fill=1.0, spell_interactable=True)
    hero_charge, hero_ready, spell_charge, spell_ready = reader._player_abilities(PLAYER)

    assert hero_charge == 1.0
    assert hero_ready is True
    assert spell_charge == 1.0
    assert spell_ready is True


def test_partial_charge_is_not_ready():
    reader = _reader(hero_fill=0.42, spell_fill=0.73, spell_interactable=True)
    hero_charge, hero_ready, spell_charge, spell_ready = reader._player_abilities(PLAYER)

    assert hero_charge == pytest.approx(0.42)
    assert hero_ready is False
    assert spell_charge == pytest.approx(0.73)
    assert spell_ready is False


def test_fill_at_the_ready_threshold_counts_as_ready():
    reader = _reader(hero_fill=ABILITY_READY_FILL, spell_fill=ABILITY_READY_FILL)
    _, hero_ready, _, spell_ready = reader._player_abilities(PLAYER)

    assert hero_ready is True
    assert spell_ready is True


def test_full_fill_but_disabled_button_is_not_ready():
    reader = _reader(hero_fill=1.0, spell_fill=1.0, spell_interactable=False)
    _, hero_ready, _, spell_ready = reader._player_abilities(PLAYER)

    assert hero_ready is True
    # The spell spends a charge but the game still refuses the press.
    assert spell_ready is False


def test_missing_widgets_report_unknown_not_ready():
    reader = _reader(hero_view=0, spell_view=0)
    hero_charge, hero_ready, spell_charge, spell_ready = reader._player_abilities(PLAYER)

    assert hero_charge is None
    assert hero_ready is None
    assert spell_charge is None
    assert spell_ready is None


def test_non_finite_fill_is_rejected():
    reader = _reader(hero_fill=float("nan"), spell_fill=float("inf"))
    hero_charge, hero_ready, spell_charge, spell_ready = reader._player_abilities(PLAYER)

    assert hero_charge is None
    assert hero_ready is None
    assert spell_charge is None
    assert spell_ready is None


def test_inactive_widget_is_not_read(monkeypatch):
    monkeypatch.setattr(signals_module, "is_live", lambda *a, **k: False)
    reader = _reader(hero_fill=1.0, spell_fill=1.0)
    hero_charge, hero_ready, spell_charge, spell_ready = reader._player_abilities(PLAYER)

    assert hero_charge is None and hero_ready is None
    assert spell_charge is None and spell_ready is None


# --------------------------------------------------------------------------- #
# Controller gates
# --------------------------------------------------------------------------- #
def _state(**kwargs) -> GameState:
    state = GameState()
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True
    state.hero_ability_ready = True
    state.battle_spell_ready = True
    for key, value in kwargs.items():
        setattr(state, key, value)
    return state


def _controller() -> AutoMergeController:
    controller = AutoMergeController()
    controller.enable()
    controller.is_window_valid = lambda *a, **k: True
    controller.is_panic_key_pressed = staticmethod(lambda *a, **k: False)
    return controller


def test_ability_requires_explicit_readiness():
    controller = _controller()

    ok, reason = controller.can_press_hero_ability(_state(hero_ability_ready=None), 123)
    assert ok is False
    assert "not ready" in reason.lower()

    ok, reason = controller.can_press_hero_ability(_state(hero_ability_ready=False), 123)
    assert ok is False
    assert "not ready" in reason.lower()

    ok, reason = controller.can_press_hero_ability(_state(), 123)
    assert ok is True


def test_ability_respects_feature_toggle():
    controller = _controller()
    controller.auto_hero_ability_enabled = False
    controller.auto_battle_spell_enabled = False

    ok, reason = controller.can_press_hero_ability(_state(), 123)
    assert ok is False
    assert "disabled" in reason.lower()

    ok, reason = controller.can_press_battle_spell(_state(), 123)
    assert ok is False
    assert "disabled" in reason.lower()


def test_ability_requires_auto_mode():
    controller = _controller()
    controller.disable()

    ok, reason = controller.can_press_battle_spell(_state(), 123)
    assert ok is False
    assert "disabled" in reason.lower()

    ok, _ = controller.can_press_battle_spell(_state(), 123, ignore_enabled=True)
    assert ok is True


def test_ability_cooldown_blocks_an_immediate_second_press():
    controller = _controller()
    state = _state()

    assert controller.can_press_hero_ability(state, 123)[0] is True
    controller.last_hero_ability_time = time.monotonic()
    ok, reason = controller.can_press_hero_ability(state, 123)
    assert ok is False
    assert "cooldown" in reason.lower()

    # The spell has its own clock.
    assert controller.can_press_battle_spell(state, 123)[0] is True


def test_ability_requires_live_match():
    controller = _controller()

    ok, reason = controller.can_press_hero_ability(
        _state(game_screen_state="MAIN_MENU"), 123
    )
    assert ok is False
    assert "not in active match" in reason.lower()

    ok, reason = controller.can_press_battle_spell(_state(is_stable=False), 123)
    assert ok is False
    assert "stabilizing" in reason.lower()


# --------------------------------------------------------------------------- #
# ROI click math
# --------------------------------------------------------------------------- #
def test_ability_coords_use_the_roi_centre():
    controller = _controller()
    controller._client_rect = lambda hwnd: (100, 200, 1000, 2000)
    profile = CalibrationProfile(
        hero=ViewportROI(0.80, 0.90, 0.10, 0.05),
        battle_spell=ViewportROI(0.70, 0.82, 0.12, 0.06),
    )

    hero_x, hero_y = controller.ability_to_screen_coords("hero", 123, profile)
    # centre = (0.85 * 1000 + 100, 0.925 * 2000 + 200) with a few px of jitter.
    assert abs(hero_x - 950) <= 8
    assert abs(hero_y - 2050) <= 8

    spell_x, spell_y = controller.ability_to_screen_coords("battle_spell", 123, profile)
    assert abs(spell_x - 860) <= 8
    assert abs(spell_y - 1900) <= 8


def test_ability_coords_accept_board_calibration_tuples():
    controller = _controller()
    controller._client_rect = lambda hwnd: (0, 0, 500, 1000)
    calib = BoardCalibration(battle_spell_roi=(0.70, 0.82, 0.10, 0.06))

    spell_x, spell_y = controller.ability_to_screen_coords("battle_spell", 123, calib)
    assert abs(spell_x - 375) <= 8  # (0.70 + 0.05) * 500
    assert abs(spell_y - 850) <= 8  # (0.82 + 0.03) * 1000


def test_ability_coords_are_none_without_a_window():
    controller = _controller()
    controller._client_rect = lambda hwnd: None

    assert controller.ability_to_screen_coords("hero", 123, CalibrationProfile()) is None


# --------------------------------------------------------------------------- #
# Calibration / config round-trip
# --------------------------------------------------------------------------- #
def test_battle_spell_roi_survives_the_calibration_profile():
    calib = BoardCalibration(
        hero_roi=(0.80, 0.90, 0.10, 0.05),
        battle_spell_roi=(0.70, 0.82, 0.10, 0.06),
    )
    profile = CalibrationProfile.from_board_calibration(calib)

    assert (profile.hero.x, profile.hero.y) == (0.80, 0.90)
    assert (profile.battle_spell.x, profile.battle_spell.y) == (0.70, 0.82)
    # The legacy name now points at the spell, never at the hero.
    assert profile.ability == profile.battle_spell


def test_calibration_file_round_trip_keeps_battle_spell(tmp_path):
    system = CalibrationSystem()
    system.battle_spell_roi = ViewportROI(0.66, 0.80, 0.11, 0.07)
    path = tmp_path / "calibration.json"

    system.save_to_file(path)
    loaded = CalibrationSystem.load_from_file(path)

    roi = loaded.battle_spell_roi
    assert (roi.x, roi.y, roi.w, roi.h) == pytest.approx((0.66, 0.80, 0.11, 0.07))
    assert loaded.profile.ability == roi


def test_old_calibration_file_without_battle_spell_still_loads(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text(
        json.dumps(
            {
                "board": {"x": 0.1, "y": 0.5, "w": 0.8, "h": 0.2},
                "mana": {"x": 0.3, "y": 0.8, "w": 0.2, "h": 0.06},
                "wave": {"x": 0.3, "y": 0.5, "w": 0.4, "h": 0.06},
                "hero": {"x": 0.8, "y": 0.9, "w": 0.1, "h": 0.05},
                "ability": {"x": 0.70, "y": 0.82, "w": 0.13, "h": 0.075},
            }
        ),
        encoding="utf-8",
    )

    loaded = CalibrationSystem.load_from_file(path)
    roi = loaded.battle_spell_roi
    # The old "ability" field was the battle-spell ROI on this build.
    assert (roi.x, roi.y) == (0.70, 0.82)


def test_config_round_trip_keeps_ability_toggles(tmp_path):
    path = tmp_path / "config.json"
    config = AssistantConfig()
    config.auto_hero_ability_enabled = False
    config.auto_battle_spell_enabled = False
    config.calibration.battle_spell_roi = (0.70, 0.82, 0.12, 0.06)

    config.save(path)
    loaded = AssistantConfig.load(path)

    assert loaded.auto_hero_ability_enabled is False
    assert loaded.auto_battle_spell_enabled is False
    assert loaded.calibration.battle_spell_roi == pytest.approx((0.70, 0.82, 0.12, 0.06))
