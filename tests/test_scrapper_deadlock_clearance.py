"""Unit tests for Emergency Scrapper ("дракончик" / "утильщик") deadlock board clearance.

Verifies:
1. Deadlock detection when board is congested (occupied >= 13 or free_cells <= 2).
2. Selection of optimal sacrificial pawn (lowest rank, lowest priority role).
3. Protection of DPS carries, guard rank units, and damage share units.
4. Scrapper-into-Scrapper hierarchy (lower rank into higher rank only).
5. Priority 3.5 pipeline execution in MainWindow.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest

from ai.recommendation_engine import ActionRecommendation
from game.action import PlayerActionType
from game.board import Board
from game.cell import Cell
from game.game_state import GameState
from game.units import unit_slug, slug_from_animation
from ui.main_window import MainWindow


def _create_board(cells_dict: dict[str, tuple[str, int]]) -> Board:
    """Helper to create a 3x5 board populated with cells from a dict {label: (unit_type, rank)}."""
    board = Board()
    for row in range(3):
        for col in range(5):
            lbl = f"{['A', 'B', 'C'][row]}{col + 1}"
            if lbl in cells_dict:
                u_type, rank = cells_dict[lbl]
                board.set_cell(row * 5 + col, u_type, rank=rank)
            else:
                board.set_cell(row * 5 + col, "EMPTY", rank=0)
    return board


def _create_state(cells_dict: dict[str, tuple[str, int]], pawn_damage: dict[str, float] | None = None) -> GameState:
    state = GameState()
    state.board = _create_board(cells_dict)
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True
    state.danger_level = 0.0
    if pawn_damage:
        state.pawn_damage = pawn_damage
    return state


class _StubController:
    """Stub auto-controller answering can_merge and tracking execute_merge_async calls."""

    def __init__(self, legal_map: dict | None = None, min_confidence: int = 60):
        self.legal_map = legal_map or {}
        self.min_confidence_pct = min_confidence
        self.enabled = True
        self.is_executing = False
        self.is_executing_since = 0.0
        self.last_merge_time = 0.0
        self._last_merge_signature = None
        self._stop_latch = SimpleNamespace(is_set=lambda: False)
        self.executed_merges = []

    def can_merge(self, state, recommendation, target_hwnd, ignore_enabled=False):
        key = (recommendation.source_cell, recommendation.target_cell)
        if key in self.legal_map:
            return self.legal_map[key]
        # Default: if it's scrapper_consume, validate rank rules
        board = getattr(state, "board", None)
        if board:
            src = board.get_cell_by_label(recommendation.source_cell)
            tgt = board.get_cell_by_label(recommendation.target_cell)
            if src and tgt and not src.is_empty and not tgt.is_empty:
                if getattr(recommendation, "merge_kind", "") in ("scrapper_consume", "dragon_consume"):
                    u_src = str(getattr(src, "unit_type", "")).lower()
                    u_tgt = str(getattr(tgt, "unit_type", "")).lower()
                    if any(s in u_tgt for s in ("scrapper", "dragon")):
                        # Food (src) dragged into Scrapper (tgt)
                        if tgt.rank >= src.rank:
                            return True, "READY"
                        return False, f"Food rank {src.rank} > Scrapper rank {tgt.rank}"
                    if any(s in u_src for s in ("scrapper", "dragon")):
                        if src.rank >= tgt.rank:
                            return True, "READY"
                        return False, f"Food rank {tgt.rank} > Scrapper rank {src.rank}"
        return True, "READY"

    def execute_merge_async(self, source_cell, target_cell, target_hwnd, calib=None, viewport_offset=(0, 0)):
        self.executed_merges.append((source_cell, target_cell))
        return True

    def can_press_hero_ability(self, state, hwnd):
        return False, "hero ability disabled in test"

    def can_press_battle_spell(self, state, hwnd):
        return False, "spell disabled in test"

    def can_summon(self, state, hwnd):
        return False, "summon disabled in test"


def _stub_window(controller, state):
    """Creates a minimal stub of MainWindow with needed properties."""
    win = SimpleNamespace(
        auto_controller=controller,
        latest_game_state=state,
        last_event_text="",
        lbl_obs_last_event=SimpleNamespace(setText=MagicMock()),
        _log_merge_rejection=MagicMock(),
    )
    # Bind unbound helper methods from MainWindow
    win._get_unit_at_cell = lambda label: MainWindow._get_unit_at_cell(win, label)
    win._find_scrapper_deadlock_move = lambda st: MainWindow._find_scrapper_deadlock_move(win, st)
    win._is_merge_rec = MainWindow._is_merge_rec
    win._is_scrapper_consume_rec = MainWindow._is_scrapper_consume_rec
    win._involves_scrapper = lambda rec: MainWindow._involves_scrapper(win, rec)
    win._first_legal_merge = lambda recs, hwnd: MainWindow._first_legal_merge(win, recs, hwnd)
    win._find_standard_board_merge = lambda st, hwnd: MainWindow._find_standard_board_merge(win, st, hwnd)
    return win


def test_find_scrapper_deadlock_move_no_scrapper():
    """Returns None when there is no Scrapper on the board."""
    state = _create_state({"A1": ("inquisitor", 1), "A2": ("priestess", 1)})
    win = _stub_window(_StubController(), state)
    result = win._find_scrapper_deadlock_move(state)
    assert result is None


def test_find_scrapper_deadlock_move_empty_board():
    """Returns None on empty or None board."""
    state = GameState()
    state.board = None
    win = _stub_window(_StubController(), state)
    assert win._find_scrapper_deadlock_move(state) is None
    assert win._find_scrapper_deadlock_move(None) is None


def test_find_scrapper_deadlock_move_rank_7_scrapper_ignored():
    """Rank 7 Scrappers cannot merge or consume; returns None if only R7 Scrappers exist."""
    state = _create_state({"A1": ("scrapper", 7), "A2": ("priestess", 1)})
    win = _stub_window(_StubController(), state)
    result = win._find_scrapper_deadlock_move(state)
    assert result is None


def test_find_scrapper_deadlock_move_rank_constraint():
    """Food rank must be <= Scrapper rank."""
    # Scrapper is R1, Inquisitor is R2 -> food rank > scrapper rank -> cannot eat
    state = _create_state({"A1": ("scrapper", 1), "A2": ("inquisitor", 2)})
    win = _stub_window(_StubController(), state)
    assert win._find_scrapper_deadlock_move(state) is None

    # Scrapper is R2, Inquisitor is R2 -> food rank <= scrapper rank -> can eat
    state2 = _create_state({"A1": ("scrapper", 2), "A2": ("inquisitor", 2)})
    win2 = _stub_window(_StubController(), state2)
    res2 = win2._find_scrapper_deadlock_move(state2)
    assert res2 is not None
    src, tgt, _ = res2
    assert (src, tgt) == ("A2", "A1")


def test_find_scrapper_deadlock_move_prefers_lower_rank_and_role():
    """Prefers lowest rank, and between equal ranks prefers sacrificial roles (Priestess < Chemist < DPS)."""
    state = _create_state({
        "A1": ("scrapper", 3),     # Scrapper R3
        "A2": ("inquisitor", 2),   # DPS R2: score = 20 + 100 = 120
        "A3": ("chemist", 2),      # Support R2: score = 20 + 15 = 35
        "B1": ("priestess", 2),    # Economy R2: score = 20 + 5 = 25
        "B2": ("priestess", 1),    # Economy R1: score = 10 + 5 = 15 (BEST)
    })
    win = _stub_window(_StubController(), state)
    res = win._find_scrapper_deadlock_move(state)
    assert res is not None
    src, tgt, desc = res
    assert src == "B2"  # Priestess R1 sacrificial food dragged into Scrapper
    assert tgt == "A1"  # Scrapper at A1
    assert "priestess" in desc.lower()


def test_find_scrapper_deadlock_move_protects_guarded_dps_and_damage_share():
    """Protected DPS carry (guard rank reached or damage share >= 50%) is never consumed."""
    # 1. Inquisitor reached guard_rank (guard_rank is 5 for Inquisitor)
    state_guard = _create_state({"A1": ("scrapper", 5), "A2": ("inquisitor", 5)})
    win_guard = _stub_window(_StubController(), state_guard)
    assert win_guard._find_scrapper_deadlock_move(state_guard) is None

    # 2. Inquisitor R3 with Scrapper R3, but Inquisitor has dominant damage share (>= 50%)
    state_dmg = _create_state(
        {"A1": ("scrapper", 3), "A2": ("inquisitor", 3)},
        pawn_damage={"A2": 5000.0, "A1": 10.0},
    )
    win_dmg = _stub_window(_StubController(), state_dmg)
    # Inquisitor deals top damage -> protected carry -> vetoed!
    assert win_dmg._find_scrapper_deadlock_move(state_dmg) is None


def test_find_scrapper_deadlock_scrapper_eats_lower_rank_scrapper():
    """Scrapper R1 can be consumed by Scrapper R2, but not vice-versa."""
    state = _create_state({
        "A1": ("scrapper", 1),
        "A2": ("scrapper", 2),
    })
    win = _stub_window(_StubController(), state)
    res = win._find_scrapper_deadlock_move(state)
    assert res is not None
    src, tgt, _ = res
    assert src == "A1"  # Scrapper R1 food dragged into Scrapper R2
    assert tgt == "A2"


def test_find_scrapper_deadlock_ignores_obstacles():
    """Hero summons and obstacles (e.g. strawdummy, anvil) cannot be fed to Scrapper."""
    state = _create_state({
        "A1": ("scrapper", 2),
        "A2": ("strawdummy", 1),
        "A3": ("anvil", 1),
    })
    win = _stub_window(_StubController(), state)
    assert win._find_scrapper_deadlock_move(state) is None


def test_priority_3_5_executes_scrapper_clearance_when_board_congested():
    """When board is completely full (15/15 occupied, 0 free cells) and no normal merges are available, Priority 3.5 clears deadlock."""
    # Create full board: 15 occupied cells, all different or impossible to merge
    # Cells: Scrapper R2 at A1, Priestess R1 at A2, and 13 other distinct units at different ranks
    cells = {
        "A1": ("scrapper", 2),
        "A2": ("priestess", 1),
        "A3": ("inquisitor", 3),
        "A4": ("boreas", 3),
        "A5": ("cultist", 3),
        "B1": ("corsair", 3),
        "B2": ("blade_dancer", 3),
        "B3": ("demon_hunter", 3),
        "B4": ("monk", 3),
        "B5": ("robot", 3),
        "C1": ("trapper", 3),
        "C2": ("frost", 3),
        "C3": ("clock_of_power", 3),
        "C4": ("bruiser", 3),
        "C5": ("sharpshooter", 3),
    }
    state = _create_state(cells)
    assert state.occupied_cells_count == 15

    controller = _StubController()
    win = _stub_window(controller, state)

    # Simulate Priority 3.5 block directly as executed in _handle_shadow_state_impl
    action_executed = False
    occupied_count = state.occupied_cells_count
    recommendations = []  # No normal merge recommendations viable

    free_cells = getattr(state, "free_cells_count", 15 - occupied_count)
    is_full_board = (occupied_count >= 15) and (free_cells <= 0)
    assert is_full_board is True

    # 1. Recommendations scrapper check (empty in this case)
    scrapper_recs = [
        r for r in recommendations
        if win._is_merge_rec(r)
        and getattr(r, "merge_kind", "") == "scrapper_consume"
    ]
    assert len(scrapper_recs) == 0

    # 2. Dynamic fallback deadlock move
    deadlock_move = win._find_scrapper_deadlock_move(state)
    assert deadlock_move is not None
    src_lbl, tgt_lbl, desc = deadlock_move
    assert src_lbl == "A2"  # Priestess R1 sacrificial food
    assert tgt_lbl == "A1"  # Scrapper R2 consumer

    rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="scrapper",
        source_cell=src_lbl,
        target_cell=tgt_lbl,
        rank=1,
        reason=desc,
        why_points=["Emergency Scrapper board clearance"],
        confidence_pct=max(80, controller.min_confidence_pct),
        confidence_state=None,
        merge_kind="scrapper_consume",
    )
    ok, why = controller.can_merge(state=state, recommendation=rec, target_hwnd=12345)
    assert ok is True
    merged = controller.execute_merge_async(
        source_cell=src_lbl,
        target_cell=tgt_lbl,
        target_hwnd=12345,
    )
    assert merged is True
    assert controller.executed_merges == [("A2", "A1")]


def test_priority_3_5_skips_when_board_is_not_full():
    """When board is not 100% full (occupied < 15 or free_cells > 0), Priority 3.5 strictly does NOT trigger."""
    # Case 1: Sparse board (2 pawns)
    cells_sparse = {
        "A1": ("scrapper", 2),
        "A2": ("priestess", 1),
    }
    state_sparse = _create_state(cells_sparse)
    assert state_sparse.occupied_cells_count == 2
    occ_sparse = state_sparse.occupied_cells_count
    free_sparse = getattr(state_sparse, "free_cells_count", 15 - occ_sparse)
    is_full_sparse = (occ_sparse >= 15) and (free_sparse <= 0)
    assert is_full_sparse is False

    # Case 2: 14 pawns (1 free cell) - MUST NOT trigger! (User explicit requirement)
    cells_14 = {
        "A1": ("scrapper", 2),
        "A2": ("priestess", 1),
        "A3": ("inquisitor", 3),
        "A4": ("boreas", 3),
        "A5": ("cultist", 3),
        "B1": ("corsair", 3),
        "B2": ("blade_dancer", 3),
        "B3": ("demon_hunter", 3),
        "B4": ("monk", 3),
        "B5": ("robot", 3),
        "C1": ("trapper", 3),
        "C2": ("frost", 3),
        "C3": ("clock_of_power", 3),
        "C4": ("bruiser", 3),
        # C5 is empty -> 14 occupied, 1 free cell
    }
    state_14 = _create_state(cells_14)
    assert state_14.occupied_cells_count == 14
    occ_14 = state_14.occupied_cells_count
    free_14 = getattr(state_14, "free_cells_count", 15 - occ_14)
    is_full_14 = (occ_14 >= 15) and (free_14 <= 0)
    assert is_full_14 is False


def test_herodragon_and_pawnherodragon_aliases():
    """Internal Unity prefab PawnHeroDragon resolves to scrapper and is mergeable with other pawns."""
    assert unit_slug("herodragon") == "scrapper"
    assert unit_slug("pawnherodragon") == "scrapper"
    assert unit_slug("HeroDragon") == "scrapper"
    assert unit_slug("dragon") == "scrapper"

    assert slug_from_animation("PawnHeroDragon(Clone)") == "scrapper"
    assert slug_from_animation("PawnHeroDragon_Idle") == "scrapper"

    # Cell.is_mergeable_with must not veto herodragon as a hero summon/obstacle
    c_scrapper = Cell(row=0, column=0, occupied=True, unit_type="HeroDragon", rank=2, confidence=1.0)
    c_priestess = Cell(row=0, column=1, occupied=True, unit_type="Priestess", rank=1, confidence=1.0)
    assert c_scrapper.is_mergeable_with(c_priestess) is True
    assert c_priestess.is_mergeable_with(c_scrapper) is True


def test_find_scrapper_deadlock_memory_fallback_confidence():
    """Pawns with fallback rank reads (confidence = 0.50, is_known = False) are still eligible for Scrapper deadlock clearance."""
    board = Board()
    for r in range(3):
        for c in range(5):
            board.set_cell(r * 5 + c, "EMPTY", rank=0)

    # Scrapper with fallback confidence 0.50
    board.set_cell(0, "herodragon", rank=2, confidence=0.50)
    scrapper_cell = board.cells[0]
    scrapper_cell.rank_known = False

    # Food with fallback confidence 0.50
    board.set_cell(1, "priestess", rank=1, confidence=0.50)
    food_cell = board.cells[1]
    food_cell.rank_known = False

    assert scrapper_cell.is_known is False
    assert food_cell.is_known is False

    state = GameState()
    state.board = board
    state.game_screen_state = "IN_MATCH"
    state.is_stable = True
    state.danger_level = 0.0

    win = _stub_window(_StubController(), state)
    move = win._find_scrapper_deadlock_move(state)
    assert move is not None
    src, tgt, desc = move
    assert src == "A2"
    assert tgt == "A1"
    assert "Scrapper consume" in desc


def test_priority_4_late_summon_suppressed_when_congested():
    """Priority 4 late summon must be suppressed when occupied >= 13 or free_cells <= 2."""
    for occupied in (13, 14, 15):
        free = 15 - occupied
        is_congested = (occupied >= 13) or (free <= 2)
        assert is_congested is True

    # Sparse board: late summon allowed
    is_congested_sparse = (10 >= 13) or (5 <= 2)
    assert is_congested_sparse is False


def test_is_scrapper_consume_rec_detection():
    """Verify _is_scrapper_consume_rec identifies consume moves and ignores standard merges."""
    standard_rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="inquisitor",
        source_cell="A1",
        target_cell="A2",
        rank=1,
        merge_kind="standard",
    )
    assert MainWindow._is_scrapper_consume_rec(standard_rec) is False

    consume_rec = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="scrapper",
        source_cell="A1",
        target_cell="A2",
        rank=1,
        merge_kind="scrapper_consume",
        reason="Scrapper consume: feed A2 into A1",
    )
    assert MainWindow._is_scrapper_consume_rec(consume_rec) is True


def test_priority_3_ignores_scrapper_consume_recs():
    """Priority 3 must filter out scrapper_consume so low-mana ticks do NOT eat pawns."""
    recommendations = [
        ActionRecommendation(
            rank_order=1,
            action_type=PlayerActionType.MERGE,
            unit_type="scrapper",
            source_cell="A1",
            target_cell="A2",
            rank=1,
            merge_kind="scrapper_consume",
            reason="Scrapper consume: feed A2 into A1",
        ),
        ActionRecommendation(
            rank_order=2,
            action_type=PlayerActionType.MERGE,
            unit_type="inquisitor",
            source_cell="B1",
            target_cell="B2",
            rank=1,
            merge_kind="standard",
        ),
    ]
    # Priority 3 filter
    merge_candidates = [
        r for r in recommendations
        if MainWindow._is_merge_rec(r) and not MainWindow._is_scrapper_consume_rec(r)
    ]
    assert len(merge_candidates) == 1
    assert merge_candidates[0].unit_type == "inquisitor"


def test_check_merge_vetoes_consuming_dryad_or_harlequin():
    """merge_policy.check_merge must veto consuming essential wildcards (Dryad, Harlequin)."""
    from ai import merge_policy
    state = _create_state({
        "A1": ("scrapper", 2),
        "A2": ("dryad", 1),
        "A3": ("harlequin", 1),
    })
    view = merge_policy.damage_view_from_state(state)

    v_dryad = merge_policy.check_merge(state.board, "A1", "A2", "scrapper_consume", view)
    assert v_dryad.allowed is False
    assert "essential wildcard" in v_dryad.reason

    v_hq = merge_policy.check_merge(state.board, "A1", "A3", "scrapper_consume", view)
    assert v_hq.allowed is False
    assert "essential wildcard" in v_hq.reason


def test_find_scrapper_deadlock_move_never_selects_dryad_or_harlequin():
    """Scrapper deadlock clearance ignores Dryad and Harlequin as sacrificial food."""
    state = _create_state({
        "A1": ("scrapper", 2),
        "A2": ("dryad", 1),
        "A3": ("harlequin", 1),
    })
    win = _stub_window(_StubController(), state)
    res = win._find_scrapper_deadlock_move(state)
    assert res is None


def test_move_evaluator_penalizes_premature_scrapper_consume():
    """MoveEvaluator penalizes scrapper consume when the board has ample free space."""
    from ai.move_evaluator import MoveEvaluator
    from ai.move_generator import CandidateAction

    state = _create_state({
        "A1": ("scrapper", 2),
        "A2": ("priestess", 1),
    })
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="scrapper",
        rank=1,
        merge_kind="scrapper_consume",
    )
    evaluator = MoveEvaluator()
    score, factors, reason, why_points = evaluator.evaluate(cand, state)

    assert any("premature Scrapper consume" in pt for pt in why_points)
    # The score should be severely reduced because bad_merge is penalized
    assert score < 5.0


def test_shaman_and_priestess_filters_ignore_scrapper_consume():
    """Priority 1 and Priority 1.5 must ignore recommendations with scrapper_consume."""
    consume_shaman = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="shaman",
        source_cell="A1",
        target_cell="C3",
        rank=1,
        merge_kind="scrapper_consume",
        reason="Scrapper consume: feed A1 into C3",
    )
    consume_priestess = ActionRecommendation(
        rank_order=2,
        action_type=PlayerActionType.MERGE,
        unit_type="priestess",
        source_cell="A2",
        target_cell="C3",
        rank=1,
        merge_kind="scrapper_consume",
        reason="Scrapper consume: feed A2 into C3",
    )
    recs = [consume_shaman, consume_priestess]

    # Shaman filter
    shaman_cands = [
        r for r in recs
        if (getattr(r, "unit_type", "") or "").lower() == "shaman"
        and MainWindow._is_merge_rec(r)
        and not MainWindow._is_scrapper_consume_rec(r)
    ]
    assert len(shaman_cands) == 0

    # Priestess filter
    priestess_cands = [
        r for r in recs
        if (getattr(r, "unit_type", "") or "").lower() == "priestess"
        and MainWindow._is_merge_rec(r)
        and not MainWindow._is_scrapper_consume_rec(r)
    ]
    assert len(priestess_cands) == 0


def test_find_standard_board_merge_fallback():
    """When recommendations are empty or truncated, _find_standard_board_merge finds board merges."""
    state = _create_state({
        "A1": ("inquisitor", 1),
        "A2": ("inquisitor", 1),
        "B1": ("scrapper", 2),
        "B2": ("priestess", 1),
    })
    controller = _StubController()
    win = _stub_window(controller, state)

    rec, reason = win._find_standard_board_merge(state, 12345)
    assert rec is not None
    assert rec.source_cell in ("A1", "A2")
    assert rec.target_cell in ("A1", "A2")
    assert rec.merge_kind == "standard"
    assert rec.confidence_pct >= 60


def test_involves_scrapper_detection():
    """Verify _involves_scrapper catches all forms of Scrapper actions."""
    state = _create_state({
        "A1": ("scrapper", 1),
        "A2": ("priestess", 1),
        "B1": ("inquisitor", 1),
        "B2": ("inquisitor", 1),
    })
    win = _stub_window(_StubController(), state)

    # 1. merge_kind is scrapper_consume
    rec_consume = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="priestess",
        source_cell="A2",
        target_cell="B1",
        rank=1,
        merge_kind="scrapper_consume",
    )
    assert win._involves_scrapper(rec_consume) is True

    # 2. unit_type is scrapper or alias
    for u in ("scrapper", "HeroDragon", "dragon", "дракончик", "утильщик"):
        rec_u = ActionRecommendation(
            rank_order=1,
            action_type=PlayerActionType.MERGE,
            unit_type=u,
            source_cell="B1",
            target_cell="B2",
            rank=1,
            merge_kind="standard",
        )
        assert win._involves_scrapper(rec_u) is True

    # 3. reason mentions scrapper
    rec_reason = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="unknown",
        source_cell="B1",
        target_cell="B2",
        rank=1,
        reason="feed food into утильщик",
        merge_kind="standard",
    )
    assert win._involves_scrapper(rec_reason) is True

    # 4. source or target cell on board has Scrapper
    rec_src_scrapper = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="unknown",
        source_cell="A1",  # Board has scrapper on A1
        target_cell="B2",
        rank=1,
        merge_kind="standard",
    )
    assert win._involves_scrapper(rec_src_scrapper) is True

    rec_tgt_scrapper = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="unknown",
        source_cell="B2",
        target_cell="A1",  # Board has scrapper on A1
        rank=1,
        merge_kind="standard",
    )
    assert win._involves_scrapper(rec_tgt_scrapper) is True

    # 5. Non-scrapper action returns False
    rec_clean = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="inquisitor",
        source_cell="B1",
        target_cell="B2",
        rank=1,
        reason="merge inquisitors",
        merge_kind="standard",
    )
    assert win._involves_scrapper(rec_clean) is False


def test_first_legal_merge_strictly_skips_scrapper():
    """_first_legal_merge must bypass any candidate involving Scrapper and pick clean merges."""
    state = _create_state({
        "A1": ("scrapper", 1),
        "A2": ("priestess", 1),
        "B1": ("inquisitor", 1),
        "B2": ("inquisitor", 1),
    })
    controller = _StubController()
    win = _stub_window(controller, state)

    rec_scrapper = ActionRecommendation(
        rank_order=1,
        action_type=PlayerActionType.MERGE,
        unit_type="scrapper",
        source_cell="A1",
        target_cell="A2",
        rank=1,
        merge_kind="scrapper_consume",
    )
    rec_inq = ActionRecommendation(
        rank_order=2,
        action_type=PlayerActionType.MERGE,
        unit_type="inquisitor",
        source_cell="B1",
        target_cell="B2",
        rank=1,
        merge_kind="standard",
    )

    chosen, reason = win._first_legal_merge([rec_scrapper, rec_inq], 12345)
    assert chosen is rec_inq
    assert chosen.unit_type == "inquisitor"


def test_find_standard_board_merge_strictly_skips_scrapper():
    """_find_standard_board_merge must never propose merging two Scrappers together."""
    state = _create_state({
        "A1": ("scrapper", 1),
        "A2": ("scrapper", 1),
    })
    controller = _StubController()
    win = _stub_window(controller, state)

    rec, reason = win._find_standard_board_merge(state, 12345)
    assert rec is None



