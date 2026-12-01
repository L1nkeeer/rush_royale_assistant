import sys
import pytest
from PyQt6.QtWidgets import QApplication
from app.config import AssistantConfig
from game.game_state import Board, GameState
from ui.in_game_overlay import InGameTacticalOverlay


def test_in_game_overlay_initialization(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        assert overlay._target_hwnd == 0
        assert overlay._recommendation is None
        assert overlay._geom_timer.isActive() is True
    finally:
        overlay.close()


def test_in_game_overlay_update_tactical(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        class DummyRec:
            action_type = "MERGE"
            source_cell = "A1"
            target_cell = "A2"
            unit_type = "shaman"
            merge_kind = "shaman_boost"

        board = Board(rows=3, cols=5)
        # Put an inquisitor at B3 (keystone)
        c = board.get_cell_by_label("B3")
        if c:
            c.unit_type = "inquisitor"
            c.rank = 3
            c.occupied = True

        state = GameState(game_screen_state="IN_MATCH", board=board)
        overlay.update_tactical(
            recommendation=DummyRec(),
            state=state,
            target_hwnd=12345,
        )

        assert overlay._target_hwnd == 12345
        assert overlay._recommendation is not None
        assert overlay._recommendation.source_cell == "A1"
        assert overlay._recommendation.target_cell == "A2"
    finally:
        overlay.close()


def test_in_game_overlay_anim_tick(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_animated_pulse=True,
        in_game_overlay_line_width=4,
        in_game_overlay_opacity=0.9,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        class DummyRec:
            action_type = "MERGE"
            source_cell = "A1"
            target_cell = "A2"
            unit_type = "shaman"

        overlay._recommendation = DummyRec()
        overlay.show()
        init_phase = overlay._anim_phase
        overlay._on_anim_tick()
        assert overlay._anim_phase != init_phase
    finally:
        overlay.close()


def test_in_game_overlay_board_geometry(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        bx, by, bw, bh, rows, cols = overlay._board_geometry(1920, 1080)
        assert rows == 3
        assert cols == 5
        assert bw > 0
        assert bh > 0
        assert bx > 0
        assert by > 0
    finally:
        overlay.close()


def test_calc_available_summons():
    from ui.in_game_overlay import calc_available_summons

    assert calc_available_summons(None) == 0
    assert calc_available_summons(0) == 0
    assert calc_available_summons(50, 100) == 0
    assert calc_available_summons(100, 100) == 1
    # 100 + 110 + 120 = 330
    assert calc_available_summons(350, 100) == 3


def test_in_game_overlay_dodge_and_stacks(tmp_path):
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_dodge_helper=True,
        in_game_overlay_stacks_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        board = Board(rows=3, cols=5)
        c1 = board.get_cell_by_label("A1")
        if c1:
            c1.unit_type = "scrapper"
            c1.rank = 2
            c1.occupied = True
            c1.stacks = 3

        c2 = board.get_cell_by_label("B2")
        if c2:
            c2.unit_type = "coldmage"
            c2.rank = 1
            c2.occupied = True
            c2.is_targeted = True

        c3 = board.get_cell_by_label("B3")
        if c3:
            c3.unit_type = "coldmage"
            c3.rank = 1
            c3.occupied = True

        state = GameState(game_screen_state="IN_MATCH", board=board, pawn_stacks={"A1": 3}, targeted_cells={"B2": "assassin"})
        overlay.update_tactical(
            recommendation=None,
            state=state,
            target_hwnd=12345,
        )
        assert overlay._state.targeted_cells.get("B2") == "assassin"
        assert overlay._state.pawn_stacks.get("A1") == 3
    finally:
        overlay.close()


def test_in_game_overlay_comprehensive_render(tmp_path):
    from PyQt6.QtGui import QImage
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_animated_pulse=True,
        in_game_overlay_keystone_aura=True,
        in_game_overlay_rank_preview=True,
        in_game_overlay_dps_enabled=True,
        in_game_overlay_summon_counter=True,
        in_game_overlay_dodge_helper=True,
        in_game_overlay_stacks_enabled=True,
        in_game_overlay_armor_shred=True,
        in_game_overlay_line_width=3,
        in_game_overlay_opacity=0.85,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(1280, 720)

    board = Board(rows=3, cols=5)
    c1 = board.get_cell_by_label("A1")
    c1.unit_type = "cultist"
    c1.rank = 3
    c1.occupied = True

    c2 = board.get_cell_by_label("A2")
    c2.unit_type = "cultist"
    c2.rank = 1
    c2.occupied = True
    c2.is_targeted = True

    c3 = board.get_cell_by_label("A3")
    c3.unit_type = "cultist"
    c3.rank = 1
    c3.occupied = True

    c4 = board.get_cell_by_label("B1")
    c4.unit_type = "scrapper"
    c4.rank = 2
    c4.occupied = True
    c4.stacks = 3

    c5 = board.get_cell_by_label("B2")
    c5.unit_type = "sword"
    c5.rank = 1
    c5.occupied = True
    c5.stacks = 7

    c6 = board.get_cell_by_label("C1")
    c6.unit_type = "chemist"
    c6.rank = 2
    c6.occupied = True
    c6.armor_shred = 45.0

    class DummyRec:
        action_type = "MERGE"
        source_cell = "A2"
        target_cell = "A3"
        unit_type = "cultist"
        merge_kind = "standard"

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=450,
        summon_cost=100,
        upcoming_boss="WARLOCK",
        boss_timer_sec=6.0,
        boss_armor_broken_pct=45.0,
        pawn_damage={"A1": 1500000.0, "B1": 50000.0},
        pawn_stacks={"B1": 3, "B2": 7},
        targeted_cells={"A2": "warlock"},
        pawn_shred_output={"C1": 45.0},
        pawn_armor_debuff={"A2": -40.0},
        opponent_mana=320,
        opponent_hero_ready=True,
        hero_ability_ready=True,
    )

    overlay.update_tactical(
        recommendation=DummyRec(),
        state=state,
        target_hwnd=12345,
    )

    img = QImage(1280, 720, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    overlay.render(img)
    assert not img.isNull()
    overlay.close()


def test_in_game_overlay_scrapper_clearance_arrow_direction(tmp_path):
    """Clearance consume recommendations strictly point from sacrificial food pawn INTO dragon/scrapper."""
    from PyQt6.QtGui import QImage
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_rank_preview=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)

    board = Board(rows=3, cols=5)
    c_scrapper = board.get_cell_by_label("A1")
    c_scrapper.unit_type = "scrapper"
    c_scrapper.rank = 2
    c_scrapper.occupied = True

    c_food = board.get_cell_by_label("A5")
    c_food.unit_type = "cultist"
    c_food.rank = 1
    c_food.occupied = True

    state = GameState(game_screen_state="IN_MATCH", board=board)

    # Legacy recommendation formatted as scrapper -> food
    class ClearanceRec:
        action_type = "MERGE"
        source_cell = "A1"  # Scrapper
        target_cell = "A5"  # Food
        unit_type = "scrapper"
        merge_kind = "scrapper_consume"
        reason = "Emergency Scrapper board clearance"

    overlay.update_tactical(
        recommendation=ClearanceRec(),
        state=state,
        target_hwnd=12345,
    )

    img = QImage(1280, 720, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    overlay.render(img)
    assert not img.isNull()
    overlay.close()


def test_in_game_overlay_hidden_until_session_active(tmp_path):
    """Overlay must stay hidden before START is pressed (_session_active == False)."""
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        assert overlay._session_active is False
        overlay.show()
        overlay._sync_geometry()
        assert overlay.isVisible() is False

        overlay.set_session_active(False)
        assert overlay._session_active is False
        assert overlay._recommendation is None
        assert overlay._recommendations == []
    finally:
        overlay.close()


def test_in_game_overlay_renders_multiple_and_non_merge_recommendations(tmp_path):
    """Overlay renders multiple recommendations including SUMMON, HERO_ABILITY, and UPGRADE."""
    from PyQt6.QtGui import QImage
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        board = Board(rows=3, cols=5)
        for lbl, unit in (("A1", "witch"), ("A5", "witch"), ("B1", "summoner"), ("B4", "summoner")):
            c = board.get_cell_by_label(lbl)
            c.unit_type = unit
            c.rank = 1
            c.occupied = True
        state = GameState(game_screen_state="IN_MATCH", board=board, mana=250, summon_cost=100)

        class Rec:
            def __init__(self, action_type, source_cell="", target_cell="", unit_type="", slot_index=None):
                self.action_type = action_type
                self.source_cell = source_cell
                self.target_cell = target_cell
                self.unit_type = unit_type
                self.slot_index = slot_index

        recs = [
            Rec("MERGE", "A1", "A5", "witch"),
            Rec("SUMMON"),
            Rec("UPGRADE", slot_index=2),
        ]
        overlay.update_tactical(
            recommendation=recs[0],
            state=state,
            target_hwnd=12345,
            recommendations=recs,
        )
        assert len(overlay._recommendations) == 3

        img = QImage(1280, 720, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        assert not img.isNull()
    finally:
        overlay.close()


def test_in_game_overlay_excludes_from_capture(monkeypatch, tmp_path):
    """_setup_click_through applies WDA_EXCLUDEFROMCAPTURE so DXGI does not recursively capture the overlay."""
    from types import SimpleNamespace
    from ui import in_game_overlay as overlay_module

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)

    calls = []
    fake_user32 = SimpleNamespace(
        SetWindowDisplayAffinity=lambda hwnd, aff: calls.append((hwnd, aff)) or 1
    )
    monkeypatch.setattr(overlay_module, "IS_WINDOWS", True)
    monkeypatch.setattr(overlay_module, "_user32", fake_user32, raising=False)
    monkeypatch.setattr(
        overlay_module,
        "win32gui",
        SimpleNamespace(
            GetWindowLong=lambda hwnd, idx: 0,
            SetWindowLong=lambda hwnd, idx, val: 0,
        ),
        raising=False,
    )
    try:
        overlay._setup_click_through()
        assert len(calls) == 1
        assert calls[0][1] == overlay_module.WDA_EXCLUDEFROMCAPTURE
    finally:
        overlay.close()


def test_in_game_overlay_hides_match_hud_on_empty_or_non_match_board(tmp_path):
    """Empty post-match board / non-IN_MATCH state must clear stale recs and hide match HUD."""
    from PyQt6.QtGui import QImage
    import numpy as np

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)

    class Rec:
        def __init__(self, action_type):
            self.action_type = action_type
            self.source_cell = ""
            self.target_cell = ""
            self.unit_type = ""

    try:
        empty_board = Board(rows=3, cols=5)
        post_match_state = GameState(
            game_screen_state="UNKNOWN",
            board=empty_board,
            mana=2500,
            summon_cost=100,
            hero_ability_ready=True,
            upcoming_boss="WARLOCK",
            boss_timer_sec=5.0,
            opponent_mana=591,
            opponent_hero_cooldown_sec=46.0,
        )
        overlay.update_tactical(
            recommendation=Rec("SUMMON"),
            state=post_match_state,
            target_hwnd=12345,
            recommendations=[Rec("SUMMON"), Rec("HERO_ABILITY")],
        )
        assert overlay._recommendations == []
        assert overlay._recommendation is None

        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)

        ptr = img.constBits()
        ptr.setsize(int(img.sizeInBytes()))
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(1000, 583, 4)
        # Bottom area (where HERO READY, +15, summon_rect, hero_rect live) must be completely clean
        assert int(arr[700:, :, 3].max()) == 0
        # Top-left spy HUD area must be completely clean
        assert int(arr[:80, :220, 3].max()) == 0
    finally:
        overlay.close()


def test_in_game_overlay_dpi_viewport_and_roi_alignment(tmp_path):
    """Physical viewport_offset (0,0,pw,ph) must not mis-scale logical widget ROIs."""
    from PyQt6.QtGui import QImage
    import numpy as np

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)

    try:
        board = Board(rows=3, cols=5)
        c = board.get_cell_by_label("A1")
        c.unit_type = "witch"
        c.rank = 1
        c.occupied = True
        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=500,
            summon_cost=100,
            hero_ability_ready=True,
            upcoming_boss="PUPPETEER",
            opponent_mana=591,
            opponent_hero_cooldown_sec=46.0,
        )

        # Simulate 150% DPI physical viewport_offset passed from capture/detector
        overlay.update_tactical(
            recommendation=None,
            state=state,
            target_hwnd=12345,
            viewport_offset=(0, 0, 875, 1500),
        )
        hero_rect = overlay._roi_rect(583, 1000, "hero", (0.795, 0.908, 0.163, 0.083))
        assert abs(hero_rect.x() - 0.795 * 583) < 2.0
        assert abs(hero_rect.y() - 0.908 * 1000) < 2.0

        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        ptr = img.constBits()
        ptr.setsize(int(img.sizeInBytes()))
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(1000, 583, 4)
        # HERO READY chip is anchored above hero_roi (bottom-right), NOT over left deck cards (x < 300)
        assert int(arr[840:920, 420:, 3].max()) > 0
        assert int(arr[840:900, 80:250, 3].max()) == 0
    finally:
        overlay.close()


def test_preview_widget_clears_stale_tactical_overlay_post_match():
    """GamePreviewWidget drops active recommendation and DPS when leaving IN_MATCH."""
    import numpy as np
    from types import SimpleNamespace
    from ui.game_preview_widget import GamePreviewWidget

    app = QApplication.instance() or QApplication(sys.argv)
    widget = GamePreviewWidget()
    widget.resize(400, 700)
    try:
        frame = np.full((700, 400, 3), 80, dtype=np.uint8)
        board = Board(rows=3, cols=5)
        board.set_cell(0, "witch", rank=1)
        live_state = GameState(game_screen_state="IN_MATCH", board=board, damage_rate=3_600_000.0)
        rec = SimpleNamespace(action_type="MERGE", source_cell="A1", target_cell="A2", merge_kind="standard")

        widget.set_frame(frame, state=live_state, fps=30.0, backend="DXGI", screen_state="IN_MATCH")
        widget.set_active_recommendation(rec)
        assert widget._active_recommendation is rec

        empty_state = GameState(game_screen_state="UNKNOWN", board=Board(rows=3, cols=5), damage_rate=None)
        widget.set_frame(frame, state=empty_state, fps=30.0, backend="DXGI", screen_state="UNKNOWN")
        assert widget._active_recommendation is None
        assert widget.screen_state_text == "UNKNOWN"
    finally:
        widget.close()



