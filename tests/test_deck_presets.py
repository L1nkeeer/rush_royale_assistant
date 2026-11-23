import sys
import pytest
from PyQt6.QtWidgets import QApplication
from app.config import AssistantConfig
from game.board import Board
from game.game_state import GameState
from ai.archetypes import DeckArchetype, ArchetypeEngine
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction
from game.action import PlayerActionType


def test_deck_archetype_manual_override(tmp_path):
    engine = ArchetypeEngine()
    board = Board(rows=3, cols=5)

    # Put a single monk on board
    c1 = board.get_cell_by_label("B2")
    c1.unit_type = "monk"
    c1.rank = 1
    c1.occupied = True

    state = GameState(board=board)

    # 1. AUTO detect -> MONK
    detected = engine.detect_archetype(state, override="AUTO")
    assert detected == DeckArchetype.MONK

    # 2. Forced override -> CULTIST
    forced = engine.detect_archetype(state, override="CULTIST")
    assert forced == DeckArchetype.CULTIST

    # 3. Forced override -> INQUISITOR
    forced_inq = engine.detect_archetype(state, override="INQUISITOR")
    assert forced_inq == DeckArchetype.INQUISITOR


def test_evaluator_respects_deck_archetype_config(tmp_path):
    cfg = AssistantConfig(deck_archetype="CULTIST")
    evaluator = MoveEvaluator(config=cfg)

    board = Board(rows=3, cols=5)
    # Form a center cross candidate for Cultist
    c_center = board.get_cell_by_label("B2")
    c_center.unit_type = "cultist"
    c_center.rank = 2
    c_center.occupied = True

    c_top = board.get_cell_by_label("A2")
    c_top.unit_type = "cultist"
    c_top.rank = 2
    c_top.occupied = True

    c_bot = board.get_cell_by_label("C2")
    c_bot.unit_type = "cultist"
    c_bot.rank = 2
    c_bot.occupied = True

    state = GameState(board=board)

    # Attempt to merge protected center cross
    cand = CandidateAction(
        source_cell="B2",
        target_cell="B3",
        unit_type="cultist",
        rank=2,
        action_type=PlayerActionType.MERGE,
    )

    score, factors, reason, why = evaluator.evaluate(cand, state)
    assert factors.bad_merge > 10.0
    assert any("FATAL: destroys protected CULTIST keystone" in w for w in why)
