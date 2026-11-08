"""Unit names read out of the game client map onto our canonical slugs.

The memory board reader gets the unit from the prefab / animation clip name
("PawnMageCold(Clone)", "PawnMageCold_Idle").  Everything downstream — deck,
CV, dataset folders — speaks slugs ("coldmage"), so the translation has to be
exact and predictable.
"""

import pytest

from game.units import DISPLAY_NAMES, slug_from_animation, unit_slug


@pytest.mark.parametrize(
    ("clip", "expected"),
    [
        ("PawnMageCold(Clone)", "coldmage"),
        ("PawnMageCold_Idle", "coldmage"),
        ("MageCold", "coldmage"),
        ("PawnPriestess_Idle", "priestess"),
        ("PawnPriestess(Clone)", "priestess"),
        ("PawnShaman_Idle", "shaman"),
        ("PawnWitch_Attack", "witch"),
        ("PawnWitchDoctor(Clone)", "shaman"),
        ("PawnClock_Idle", "clock"),
        ("PawnDemonHunter_Idle", "demonhunter"),
        ("PawnBladeDancer(Clone)", "bladedancer"),
        ("PawnKnightStatue_Idle", "knightstatue"),
        ("PawnMageCold", "coldmage"),
    ],
)
def test_slug_from_animation(clip, expected):
    assert slug_from_animation(clip) == expected


def test_slug_from_animation_survives_empty_input():
    assert slug_from_animation("") == ""
    assert slug_from_animation(None) == ""
    assert slug_from_animation("_Idle") == ""


def test_slug_from_animation_agrees_with_display_names():
    # every mapped clip name must be something the UI can render
    for clip in ("PawnMageCold_Idle", "PawnPriestess_Idle", "PawnShaman_Idle"):
        assert slug_from_animation(clip) in DISPLAY_NAMES


def test_unit_slug_still_accepts_russian_and_display_names():
    assert unit_slug("Маг холода") == "coldmage"
    assert unit_slug("ColdMage") == "coldmage"
    assert unit_slug("coldmage") == "coldmage"
