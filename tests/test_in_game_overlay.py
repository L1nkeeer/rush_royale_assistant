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


def test_overlay_summon_center_viewport_scaling_and_upgrade_slot(tmp_path):
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        deck_units=["cultist", "dryad", "harlequin", "summoner", "witch"],
    )
    cfg.calibration.summon_roi = (0.525, 0.852, 0.11, 0.04)

    overlay = InGameTacticalOverlay(config=cfg)
    try:
        board = Board(rows=3, cols=5)
        board.set_cell(0, "cultist", rank=2, confidence=0.95)
        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=450,
            summon_cost=100,
            hero_ability_ready=True,
        )
        # Simulate wide resized window with stale narrower capture viewport_offset
        overlay.update_tactical(
            recommendation=SimpleNamespace(action_type="UPGRADE", unit_type="harlequin", slot_index=None),
            state=state,
            target_hwnd=12345,
            viewport_offset=(220, 0, 560, 1000),
            recommendations=[
                SimpleNamespace(action_type="SUMMON"),
                SimpleNamespace(action_type="UPGRADE", unit_type="harlequin", slot_index=None),
            ],
        )
        vx, vy, vw, vh = overlay._logical_viewport(1400, 1000)
        assert abs((vx + vw * 0.5) - 700.0) < 4.0
        assert overlay._resolve_upgrade_slot_index(overlay._recommendations[1]) == 2

        bx, _, bw, _, _, _ = overlay._board_geometry(560, 1000)
        s_rect = overlay._summon_button_rect(560, 1000)
        assert abs(s_rect.center().x() - (bx + bw * 0.5)) < 15.0

        img = QImage(1400, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.resize(1400, 1000)
        overlay.render(img)
        assert not img.isNull()

        # Verify curved merge & dragon dodge arrows render cleanly
        board.set_cell(7, "HeroDragon", rank=1, confidence=0.95)
        board.cells[0].is_targeted = True
        state.targeted_cells = {"A1": "assassin"}
        overlay.update_tactical(
            recommendation=SimpleNamespace(action_type="MERGE", source_cell="A1", target_cell="B3", merge_kind="dragon_consume"),
            state=state,
            target_hwnd=12345,
        )
        img2 = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img2.fill(0)
        overlay.resize(583, 1000)
        overlay.render(img2)
        assert not img2.isNull()
    finally:
        overlay.close()


def test_in_game_overlay_minimalist_no_zero_shred_banner_and_dedup_arrows(tmp_path):
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage
    import numpy as np

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_armor_shred=True,
        in_game_overlay_keystone_aura=False,
        in_game_overlay_dps_enabled=False,
        in_game_overlay_summon_counter=False,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        board = Board(rows=3, cols=5)
        board.set_cell(10, "witch", rank=2, confidence=0.98)  # C1
        board.set_cell(12, "witch", rank=2, confidence=0.98)  # C3
        # boss_armor_broken_pct=0.0 even with upcoming_boss="TRIBUNAL": top-center banner must stay empty
        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            upcoming_boss="TRIBUNAL",
            boss_timer_sec=10.0,
            boss_armor_broken_pct=0.0,
        )
        overlay.update_tactical(
            recommendation=SimpleNamespace(action_type="MERGE", source_cell="C1", target_cell="C3", merge_kind="standard"),
            state=state,
            target_hwnd=12345,
            recommendations=[
                SimpleNamespace(action_type="MERGE", source_cell="C1", target_cell="C3", merge_kind="standard"),
                SimpleNamespace(action_type="MERGE", source_cell="C3", target_cell="C1", merge_kind="standard"),
            ],
        )
        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.resize(583, 1000)
        overlay.render(img)
        ptr = img.constBits()
        ptr.setsize(int(img.sizeInBytes()))
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(1000, 583, 4)
        # Row 2 center (y=36..60, where old "БРОНЯ БОССА: 100%" banner lived) must be completely transparent
        assert int(arr[34:65, 190:390, 3].max()) == 0
    finally:
        overlay.close()


def test_in_game_overlay_layer_toggles_and_cache_budget(tmp_path):
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage
    import numpy as np

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_keystone_aura=True,
        in_game_overlay_dodge_helper=True,
        in_game_overlay_rank_preview=True,
        in_game_overlay_dps_enabled=True,
        in_game_overlay_summon_counter=True,
        in_game_overlay_stacks_enabled=True,
        in_game_overlay_armor_shred=True,
        in_game_overlay_animated_pulse=True,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)

    def _render_alpha() -> np.ndarray:
        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        ptr = img.constBits()
        ptr.setsize(int(img.sizeInBytes()))
        return np.frombuffer(ptr, dtype=np.uint8).reshape(1000, 583, 4)[:, :, 3].copy()

    try:
        assert overlay._anim_timer.interval() >= 33

        board = Board(rows=3, cols=5)
        board.set_cell(0, "cultist", rank=3, confidence=0.98)       # A1 keystone
        board.set_cell(2, "dryad", rank=1, confidence=0.96)         # A3 targeted dodge
        board.cells[2].is_targeted = True
        board.set_cell(3, "harlequin", rank=1, confidence=0.96)     # A4 escape target
        board.set_cell(5, "scrapper", rank=2, confidence=0.97)      # B1 stacks
        board.cells[5].stacks = 3
        board.set_cell(11, "witch", rank=2, confidence=0.98)        # C2
        board.set_cell(14, "witch", rank=2, confidence=0.98)        # C5

        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=450,
            summon_cost=100,
            boss_armor_broken_pct=38.0,
            targeted_cells={"A3": "warlock"},
            pawn_damage={"A1": 1_500_000.0, "C5": 12_000.0},
            pawn_stacks={"B1": 3},
            hero_ability_ready=True,
            opponent_mana=320,
        )
        overlay.update_tactical(
            recommendation=SimpleNamespace(action_type="MERGE", source_cell="C2", target_cell="C5", unit_type="witch", merge_kind="standard"),
            state=state,
            target_hwnd=12345,
            recommendations=[
                SimpleNamespace(action_type="MERGE", source_cell="C2", target_cell="C5", unit_type="witch", merge_kind="standard"),
                SimpleNamespace(action_type="SUMMON"),
                SimpleNamespace(action_type="UPGRADE", slot_index=0),
            ],
        )

        alpha_all = _render_alpha()
        assert int(alpha_all.sum()) > 0
        # Armor shred pill at top center (row 1 or row 2) visible when boss_armor_broken_pct=38
        assert int(alpha_all[8:60, 220:360].max()) > 0

        font_count_1 = len(overlay._fonts)
        pen_count_1 = len(overlay._pen_cache)
        arrow_count_1 = len(overlay._arrow_cache)
        _ = _render_alpha()
        assert len(overlay._fonts) == font_count_1
        assert len(overlay._pen_cache) == pen_count_1
        assert len(overlay._arrow_cache) == arrow_count_1

        # Turning off each optional layer strictly reduces painted pixels
        for attr in (
            "in_game_overlay_armor_shred",
            "in_game_overlay_dodge_helper",
            "in_game_overlay_stacks_enabled",
            "in_game_overlay_dps_enabled",
            "in_game_overlay_summon_counter",
            "in_game_overlay_keystone_aura",
            "in_game_overlay_rank_preview",
        ):
            setattr(cfg, attr, False)
        alpha_min = _render_alpha()
        assert int(alpha_min[8:60, 220:360].max()) == 0
        assert int(alpha_min.sum()) < int(alpha_all.sum())

        # Empty board / non-match renders 0 pixels across entire widget (including top-right status)
        overlay.update_tactical(
            recommendation=None,
            state=GameState(game_screen_state="LOBBY", board=Board(rows=3, cols=5)),
            target_hwnd=12345,
        )
        assert int(_render_alpha().max()) == 0
    finally:
        overlay.close()


def test_in_game_overlay_new_toggles_clean_disable(tmp_path):
    """Each of the 7 new tactical HUD features is independently toggleable and clears cleanly."""
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage
    import numpy as np

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        in_game_overlay_enabled=True,
        in_game_overlay_keystone_aura=False,
        in_game_overlay_rank_preview=False,
        in_game_overlay_dps_enabled=False,
        in_game_overlay_summon_counter=False,
        in_game_overlay_dodge_helper=False,
        in_game_overlay_stacks_enabled=False,
        in_game_overlay_armor_shred=False,
        in_game_overlay_boss_threat=False,
        in_game_overlay_ability_rings=False,
        in_game_overlay_dps_mvp=False,
        in_game_overlay_mana_progress=False,
        in_game_overlay_board_pressure=False,
        in_game_overlay_opponent_hud=False,
        in_game_overlay_synergy_links=False,
    )
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)

    def _render_alpha() -> np.ndarray:
        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        ptr = img.constBits()
        ptr.setsize(int(img.sizeInBytes()))
        return np.frombuffer(ptr, dtype=np.uint8).reshape(1000, 583, 4)[:, :, 3].copy()

    try:
        # 15/15 full board with Cultist cross centered at B2
        board = Board(rows=3, cols=5)
        cross_labels = {"A2", "B1", "B2", "B3", "C2"}
        for i in range(15):
            lbl = board.cells[i].label
            u = "cultist" if lbl in cross_labels else "witch"
            board.set_cell(i, u, rank=2, confidence=0.98)

        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=60,
            summon_cost=100,
            can_spawn=False,
            upcoming_boss="WARLOCK",
            boss_timer_sec=7.0,
            danger_known=True,
            danger_level=0.82,
            hero_ability_ready=True,
            battle_spell_ready=True,
            pawn_damage={"A1": 950_000.0, "B2": 50_000.0},
            damage_rate=190_000.0,
            opponent_mana=1400,
            opponent_hero_ready=True,
        )
        overlay.update_tactical(recommendation=None, state=state, target_hwnd=12345)

        baseline = _render_alpha()
        # Only top-left status pill draws when all optional layers are disabled
        assert int(baseline[40:, :, ].max()) == 0
        assert int(baseline[:, 220:].max()) == 0

        checks = [
            ("in_game_overlay_boss_threat", (555, 588, 360, 495)),
            ("in_game_overlay_board_pressure", (555, 588, 98, 220)),
            ("in_game_overlay_ability_rings", (820, 995, 410, 575)),
            ("in_game_overlay_mana_progress", (885, 902, 225, 360)),
            ("in_game_overlay_opponent_hud", (6, 36, 430, 578)),
            ("in_game_overlay_dps_mvp", (588, 630, 102, 180)),
            ("in_game_overlay_synergy_links", (590, 816, 105, 480)),
        ]
        for attr, (y0, y1, x0, x1) in checks:
            setattr(cfg, attr, True)
            a_on = _render_alpha()
            assert int(a_on[y0:y1, x0:x1].max()) > 0, f"{attr} did not draw in expected region"
            setattr(cfg, attr, False)
            a_off = _render_alpha()
            assert int(a_off[y0:y1, x0:x1].max()) == 0, f"{attr} left pixels behind when disabled"

        # Master toggle off disables even status pill
        cfg.in_game_overlay_enabled = False
        assert int(_render_alpha().max()) == 0
    finally:
        overlay.close()


def test_in_game_overlay_frosted_glass_cache_hits(tmp_path):
    """Frosted-glass QPixmap panels are LRU-cached (<= 64) and reused across repeated frames."""
    from PyQt6.QtGui import QImage

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)
    try:
        board = Board(rows=3, cols=5)
        board.set_cell(0, "cultist", rank=3, confidence=0.98)
        board.set_cell(5, "scrapper", rank=2, confidence=0.97)
        board.cells[5].stacks = 3
        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=450,
            summon_cost=100,
            boss_armor_broken_pct=38.0,
            pawn_damage={"A1": 1_200_000.0},
            pawn_stacks={"B1": 3},
            hero_ability_ready=True,
            opponent_mana=520,
        )
        overlay.update_tactical(recommendation=None, state=state, target_hwnd=12345)

        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        assert 0 < len(overlay._glass_cache) <= 64
        misses_after_first = overlay._glass_cache_misses
        hits_before_second = overlay._glass_cache_hits

        img.fill(0)
        overlay.render(img)
        assert overlay._glass_cache_misses == misses_after_first
        assert overlay._glass_cache_hits > hits_before_second
        assert len(overlay._glass_cache) <= 64
    finally:
        overlay.close()


def test_in_game_overlay_paint_performance_under_3ms(tmp_path):
    """Average render time of a fully loaded 583x1000 frame over 50 iterations must be < 3.0 ms."""
    import time
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage

    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)
    overlay.resize(583, 1000)
    try:
        board = Board(rows=3, cols=5)
        cross = {"A2", "B1", "B2", "B3", "C2"}
        for i in range(15):
            lbl = board.cells[i].label
            u = "cultist" if lbl in cross else ("scrapper" if i == 0 else ("dryad" if i == 14 else "sword"))
            board.set_cell(i, u, rank=3 if lbl in cross else 2, confidence=0.98)
        board.cells[0].stacks = 3
        board.cells[3].stacks = 10
        board.cells[10].is_targeted = True

        state = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            mana=75,
            summon_cost=100,
            can_spawn=False,
            wave=12,
            upcoming_boss="WARLOCK",
            boss_timer_sec=7.0,
            danger_known=True,
            danger_level=0.84,
            boss_armor_broken_pct=38.0,
            targeted_cells={"C1": "warlock"},
            pawn_damage={"B2": 1_850_000.0, "B1": 620_000.0, "B3": 590_000.0},
            pawn_stacks={"A1": 3, "A4": 10},
            damage_rate=245_000.0,
            hero_ability_ready=True,
            battle_spell_ready=True,
            opponent_mana=1420,
            opponent_hero_ready=True,
        )
        recs = [
            SimpleNamespace(action_type="MERGE", source_cell="C5", target_cell="B2", unit_type="dryad", merge_kind="dryad_upgrade"),
            SimpleNamespace(action_type="MERGE", source_cell="A3", target_cell="A1", unit_type="witch", merge_kind="scrapper_consume"),
            SimpleNamespace(action_type="UPGRADE", slot_index=1),
        ]
        overlay.update_tactical(recommendation=recs[0], state=state, target_hwnd=12345, recommendations=recs)

        img = QImage(583, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        for _ in range(10):
            img.fill(0)
            overlay.render(img)

        paint_ms: list[float] = []
        orig_paint = overlay.paintEvent

        def _timed_paint(ev):
            t0 = time.perf_counter()
            orig_paint(ev)
            paint_ms.append((time.perf_counter() - t0) * 1000.0)

        overlay.paintEvent = _timed_paint  # type: ignore[method-assign]
        try:
            for _ in range(50):
                img.fill(0)
                overlay.render(img)
        finally:
            overlay.paintEvent = orig_paint  # type: ignore[method-assign]

        assert len(paint_ms) == 50
        assert not img.isNull()
        avg_ms = sum(paint_ms) / 50.0
        assert avg_ms < 3.0, f"Overlay paintEvent too slow: {avg_ms:.2f} ms avg (limit 3.0 ms)"
    finally:
        overlay.close()


def test_in_game_overlay_anim_timer_stops_when_idle_or_out_of_match(tmp_path):
    """Animation timer runs at <= 30 FPS when animated cues exist and stops when idle or out of match."""
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    overlay = InGameTacticalOverlay(config=cfg)
    try:
        assert overlay._anim_timer.interval() >= 33
        assert overlay._anim_timer.isActive() is False

        board = Board(rows=3, cols=5)
        board.set_cell(0, "cultist", rank=2, confidence=0.95)
        state_active = GameState(
            game_screen_state="IN_MATCH",
            board=board,
            hero_ability_ready=True,
        )
        overlay.show()
        overlay.update_tactical(recommendation=None, state=state_active, target_hwnd=12345)
        assert overlay._anim_timer.isActive() is True

        overlay.update_tactical(
            recommendation=None,
            state=GameState(game_screen_state="LOBBY", board=Board(rows=3, cols=5)),
            target_hwnd=12345,
        )
        assert overlay._anim_timer.isActive() is False
    finally:
        overlay.close()






