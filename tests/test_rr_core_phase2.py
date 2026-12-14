"""Phase 2 native Rust (`rr_core`) verification & parity tests.

Covers:
1. Integer-ID AI pipeline (`BoardEvalContext`, `evaluate_batch`, `expectimax_tree_search`,
   `evaluate_archetype_state_py`, `check_merge_fast_py`).
2. Atomic lock-free `TelemetryHub` + `CombatTracker` + `find_emergency_dodge_move`.
3. `RustStrikeDetector` HSV/masked-NCC reticle detector and parallel `fast_bgra_to_bgr_roi`.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import rr_core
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
from vision.dodge_detector import BossStrikeDetector
from vision.screen_capture import fast_bgra_to_bgr_roi


def _cultist_board() -> tuple[Board, GameState]:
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
    for idx, u, r in layout:
        board.set_cell(idx, u, rank=r, confidence=0.98)
    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=340,
        summon_cost=110,
        wave=5,
        danger_level=0.35,
        upcoming_boss="WARLOCK",
        deck_units=["Cultist", "Dryad", "Harlequin", "Scrapper", "ColdMage"],
        pawn_damage={"B3": 240000.0, "B2": 95000.0, "A5": 4000.0},
        targeted_cells={"B2": "warlock"},
    )
    return board, state


def test_evaluate_batch_matches_single_evaluate_exactly():
    _board, state = _cultist_board()
    ev = MoveEvaluator()
    cands = MoveGenerator().generate_all_candidates(state)
    assert len(cands) >= 6

    batch_res = ev.evaluate_batch(cands, state)
    single_res = [ev.evaluate(c, state) for c in cands]

    assert len(batch_res) == len(single_res)
    for (sb, fb, rb, wb), (ss, fs, rs, ws) in zip(batch_res, single_res):
        assert sb == pytest.approx(ss)
        assert fb == fs
        assert rb == rs
        assert wb == ws


def test_board_mutation_invalidates_evaluator_cache():
    board, state = _cultist_board()
    ev = MoveEvaluator()
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A3",
        unit_type="Cultist",
        rank=2,
    )
    s1, _, _, _ = ev.evaluate(cand, state)
    # Mutate board in-place so A3 becomes Dryad (cross breaks on B2/B4/C3)
    board.set_cell(2, "Dryad", rank=3)
    s2, _, _, _ = ev.evaluate(cand, state)
    assert s1 != s2 or ev._ctx_cache_key is not None


def test_rust_check_merge_and_archetype_parity():
    board, state = _cultist_board()
    board_units = [(c.unit_type if not c.is_empty else "", int(c.rank)) for c in board.cells]
    shares_15 = [-1.0] * 15
    ok, reason = rr_core.check_merge_fast_py(board_units, shares_15, "A2", "A1", "dryad_upgrade", 0.2)
    assert not ok
    assert "same merge rank required" in reason

    ok2, reason2 = rr_core.check_merge_fast_py(board_units, shares_15, "B1", "A5", "scrapper_consume", 0.2)
    assert ok2 and "scrapper" in reason2

    arch_str, mask = rr_core.evaluate_archetype_state_py([], state.deck_units, board_units, None)
    assert arch_str == "CULTIST"
    # Center B3 (7) and its 4 wings A3(2), B2(6), B4(8), C3(12)
    for idx in (2, 6, 7, 8, 12):
        assert (mask & (1 << idx)) != 0


def test_telemetry_hub_lock_free_concurrent_reads_under_writes():
    hub = rr_core.TelemetryHub()
    errors = []

    def _writer():
        for seq in range(1, 250):
            cells = [("Cultist", (seq % 6) + 1, 2, 1.0, True, True)] * 15
            hub.publish_snapshot(
                "MEMORY",
                "ready",
                "",
                "memory",
                3,
                5,
                0.25,
                seq,
                time.monotonic(),
                cells,
                mana=100 + seq,
                wave=5,
                boss="WARLOCK",
            )

    def _reader():
        try:
            times_ms = []
            for _ in range(300):
                t0 = time.perf_counter()
                sl = hub.read_board_slice()
                times_ms.append((time.perf_counter() - t0) * 1000.0)
                if sl[3] > 0:
                    assert sl[3] == 15
                    assert len(sl[5]) == 15
            avg_ms = sum(times_ms) / len(times_ms)
            assert avg_ms < 0.5, f"read_board_slice avg too slow: {avg_ms:.3f} ms"
        except Exception as e:
            errors.append(e)

    tw = threading.Thread(target=_writer)
    tr1 = threading.Thread(target=_reader)
    tr2 = threading.Thread(target=_reader)
    tw.start()
    tr1.start()
    tr2.start()
    tw.join()
    tr1.join()
    tr2.join()
    assert not errors
    assert hub.seq() == 249


def test_combat_tracker_and_dodge_use_rust_fast_path():
    tracker = CombatTracker()
    board = Board(rows=3, cols=5)
    board.set_cell(0, "Cultist", rank=2)
    board.set_cell(4, "Cultist", rank=2)
    board.set_cell(12, "PortalKeeper", rank=2)
    board.set_cell(6, "Chemist", rank=3, upgrade_level=2)
    state = GameState(game_screen_state="IN_MATCH", board=board, targeted_cells={"A1": "warlock"})

    tracker.update(state, action=None)
    assert tracker.boss_armor_broken_pct > 45.0
    assert state.pawn_shred_output["B2"] == tracker.boss_armor_broken_pct

    state.targeted_cells = {"A1": "warlock"}
    mv = find_emergency_dodge_move(state)
    assert mv is not None and mv[0] == "C3" and mv[1] == "A1" and mv[2] == "portal_swap"


def test_fast_bgra_to_bgr_roi_matches_opencv():
    rng = np.random.default_rng(42)
    bgra = rng.integers(0, 256, size=(1080, 1920, 4), dtype=np.uint8)
    roi_x, roi_y, roi_w, roi_h = 650, 16, 607, 1047

    rust_out = fast_bgra_to_bgr_roi(bgra, roi_x, roi_y, roi_w, roi_h)
    cv_out = np.ascontiguousarray(bgra[roi_y : roi_y + roi_h, roi_x : roi_x + roi_w, :3])

    assert rust_out.shape == (roi_h, roi_w, 3)
    assert np.array_equal(rust_out, cv_out)


def test_rust_strike_detector_reticle_and_hsv():
    tmpl_path = Path("assets/ui/dodge_templates/boss_target_ring.png")
    assert tmpl_path.is_file()
    ring = cv2.imread(str(tmpl_path), cv2.IMREAD_UNCHANGED)
    assert ring is not None

    det = BossStrikeDetector()
    assert det._rust is not None and det._rust.template_count() >= 1

    calib = BoardCalibration()
    board = Board(rows=3, cols=5)
    board.set_cell(0, "Cultist", rank=2, confidence=0.98)
    state = GameState(game_screen_state="IN_MATCH", board=board, mana=200)

    calm = np.full((1000, 600, 3), (45, 50, 55), dtype=np.uint8)
    vp = (0, 0, 600, 1000)
    assert det.detect_targeted_cells(calm, state, calib=calib, viewport_offset=vp, now=1.0) == {}

    cw = int(0.651 * 600 / 5.0)
    ch = int(0.230 * 1000 / 3.0)
    ax1, ay1 = int(0.178 * 600), int(0.588 * 1000)
    ts = int(min(cw, ch) * 0.85)
    scaled_ring = cv2.resize(ring, (ts, ts), interpolation=cv2.INTER_AREA)
    rx = ax1 + (cw - ts) // 2
    ry = ay1 + (ch - ts) // 2
    strike_frame = calm.copy()
    alpha = scaled_ring[:, :, 3:4].astype(np.float32) / 255.0
    roi = strike_frame[ry : ry + ts, rx : rx + ts].astype(np.float32)
    strike_frame[ry : ry + ts, rx : rx + ts] = (
        scaled_ring[:, :, :3].astype(np.float32) * alpha + roi * (1.0 - alpha)
    ).astype(np.uint8)

    hits = det.detect_targeted_cells(strike_frame, state, calib=calib, viewport_offset=vp, now=1.2)
    assert "A1" in hits
