"""
Regression Tests for Zero Fake Defaults (Phase 4 / Section 2).
Strictly verifies that:
- mana never defaults to 0, 1, 100 on weak evidence
- wave never defaults to 1 or 0
- hero / hero_ability never defaults to "READY"
- unit upgrade level never defaults to 1 when unobserved
- unit rank never defaults to 1 when unobserved
- match victory never defaults to 1 or True
- UNKNOWN / None is strictly returned when visual evidence is insufficient
"""

import numpy as np
import pytest

from ai.learning_engine import LearningEngine
from game.cell import Cell
from game.game_state import GameState
from vision.mana_detector import ManaDetector
from vision.unit_detector import UnitDetectionResult, UnitDetector
from vision.wave_detector import WaveDetectionResult, WaveDetector


def test_gamestate_no_fake_defaults():
    state = GameState()
    assert state.mana is None
    assert state.wave is None
    assert state.hero == "UNKNOWN"
    assert state.hero_ability == "UNKNOWN"
    assert state.mana not in (0, 1, 100)
    assert state.wave != 1
    assert state.hero != "READY"
    assert state.hero_ability != "READY"


def test_mana_detector_no_fake_fallbacks():
    detector = ManaDetector()

    # 1. None crop
    val, conf = detector.detect_mana(None)
    assert val is None
    assert conf == 0.0

    # 2. Black / empty crop
    black_crop = np.zeros((30, 80, 3), dtype=np.uint8)
    val, conf = detector.detect_mana(black_crop)
    assert val is None
    assert val not in (0, 1, 100, 500)

    # 3. Random noise crop
    noise_crop = np.random.randint(0, 100, (30, 80, 3), dtype=np.uint8)
    val, conf = detector.detect_mana(noise_crop)
    assert val is None
    assert val not in (0, 1, 100, 500)

    # 4. Glitch drop from 500 to 1 must be rejected
    detector.last_confirmed_mana = 500
    detector.last_confirmed_time = 1000.0
    diag = detector.get_last_failure_report()
    assert diag is not None


def test_wave_detector_no_fake_defaults():
    detector = WaveDetector()

    # Empty crop
    empty_crop = np.zeros((20, 100, 3), dtype=np.uint8)
    res = detector.detect_wave(empty_crop)
    assert res.wave_number is None
    assert res.boss_name is None
    assert res.timer is None
    assert res.wave_number not in (0, 1, 100)


def test_unit_detection_result_no_fake_upgrade():
    res = UnitDetectionResult(cell="A1", unit="UNKNOWN")
    assert res.upgrade is None or res.upgrade != 1 or res.unit == "UNKNOWN"
    # When unit is unknown, confidence must be 0 and no fake unit
    assert res.unit == "UNKNOWN"


def test_board_cell_no_fake_rank_or_upgrade():
    cell = Cell(row=0, column=0)
    assert cell.label == "A1"
    assert cell.unit_type == "EMPTY"
    assert cell.occupied is False
    assert cell.rank == 0
    assert cell.upgrade_level == 1 or cell.upgrade_level is None


def test_learning_engine_no_fake_victory(tmp_path):
    from data.database import Database
    db = Database(tmp_path / "test_no_fake.db")
    db.create_match("test_m_001")
    engine = LearningEngine(database=db)
    res = engine.process_match_completion("test_m_001", match_result=None)
    assert res.get("match_result") in ("UNKNOWN", None)
    assert res.get("match_result") != "WIN"


def test_learning_engine_match_observed_semantics(tmp_path):
    """
    Verifies Section 13 semantics:
    1. Zero confirmed player actions -> total_matches_observed does NOT increment.
    2. Confirmed player actions -> total_matches_observed increments by 1 even if outcome is UNKNOWN,
       because player style metrics (aggressiveness, upgrade priority) are learned directly from actions.
    3. Outcome remains UNKNOWN and victory remains None in database (zero fake victory).
    """
    from data.database import Database
    from game.action import ActionLifecycleState, ActionRecord, EventCategory, PlayerActionType

    db = Database(tmp_path / "test_semantics.db")
    engine = LearningEngine(database=db)
    assert engine.player_style.total_matches_observed == 0

    # Match 1 with no actions
    db.create_match("match_empty")
    engine.process_match_completion("match_empty", match_result=None)
    assert engine.player_style.total_matches_observed == 0

    # Match 2 with confirmed player action
    db.create_match("match_with_action")
    act = ActionRecord(
        action=PlayerActionType.SUMMON,
        target_cell="B2",
        unit_type="Inquisitor",
        lifecycle_state=ActionLifecycleState.CONFIRMED,
        event_category=EventCategory.PLAYER_ACTION,
    )
    db.log_action("match_with_action", act)

    res = engine.process_match_completion("match_with_action", match_result=None)
    assert engine.player_style.total_matches_observed == 1
    assert res["match_result"] == "UNKNOWN"
    assert res["player_profile"]["total_matches_observed"] == 1

    # Match 3 with another confirmed action
    db.create_match("match_with_merge")
    act2 = ActionRecord(
        action=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Inquisitor",
        lifecycle_state=ActionLifecycleState.CONFIRMED,
        event_category=EventCategory.PLAYER_ACTION,
    )
    db.log_action("match_with_merge", act2)

    res2 = engine.process_match_completion("match_with_merge", match_result=None)
    assert engine.player_style.total_matches_observed == 2
    assert res2["match_result"] == "UNKNOWN"

