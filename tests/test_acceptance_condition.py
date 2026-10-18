"""Live smoke test: capture and CV health, not certification of invented actions."""
import cv2
import pytest
from ai.shadow_ai import ShadowAI
from app.config import AssistantConfig, CaptureSource
from vision.board_detector import BoardDetector
from vision.screen_capture import ScreenCaptureEngine
from game.game_state import GameState

def test_live_capture_and_recognition_gating(tmp_path):
    cfg = AssistantConfig.load()
    engine = ScreenCaptureEngine(source=CaptureSource.REAL_GAME, assistant_hwnd=99999999)
    if not engine.auto_bind_game_window():
        pytest.skip("Rush Royale window is not open")
    frame, is_mock = engine.capture_frame()
    assert not is_mock and frame is not None
    valid, _ = engine.recursion_detector.inspect_frame(frame, engine.target_hwnd)
    assert valid
    detector = BoardDetector(calibration=cfg.calibration, deck_units=cfg.deck_units)
    state, annotated = detector.process_frame(frame)
    assert len(state.board.cells) == 15
    assert all(c.bbox[2] > 0 and c.bbox[3] > 0 for c in state.board.cells)
    assert GameState.from_dict(state.to_dict()).game_screen_state == state.game_screen_state
    shadow = ShadowAI()
    recommendations = shadow.update_state(state)
    if (
        state.game_screen_state != "IN_MATCH"
        or state.state_quality.overall_quality < shadow.quality_threshold
        or 0.0 < state.state_quality.unit_quality < 0.50
    ):
        assert recommendations == []
    else:
        assert shadow.last_explanation is not None
    assert not shadow.recent_comparisons
    cv2.imwrite(str(tmp_path/"live_capture.png"), frame)
