"""Regression tests for worker lifetimes, real media and trustworthy comparisons."""
import copy
import json
import threading
import time
from pathlib import Path
from unittest.mock import Mock
import cv2
import numpy as np
import pytest
from app.config import AssistantConfig
from data.database import Database
from data.recorder import MatchRecorder
from data.storage import ScreenshotStorage
from data.replay_buffer import RollingReplayBuffer
from game.game_state import GameState
from game.match_session import MatchSessionService
from game.action import PlayerActionType, ActionRecord
from game.diff_tracker import DiffTracker
from ai.shadow_ai import ShadowAI
from ai.move_generator import MoveGenerator
from vision.unit_detector import UnitDetector

pytestmark = pytest.mark.slow  # multi-worker threaded pipeline soak

@pytest.fixture
def recorder(tmp_path):
    cfg = AssistantConfig(data_dir=tmp_path)
    db = Database(cfg.db_path)
    capture = Mock()
    capture.capture_frame.return_value = (None, True)
    detector = Mock()
    rec = MatchRecorder(cfg, db, ScreenshotStorage(cfg.screenshots_dir), capture, detector)
    yield rec
    if rec.is_running:
        rec.stop_recording()
    rec.shutdown_board_source()


def summoned(before, label="A1"):
    after = copy.deepcopy(before)
    after.timestamp = before.timestamp + 0.1
    cell = after.board.get_cell_by_label(label)
    cell.occupied, cell.unit_type, cell.rank = True, "Witch", 1
    return after


def test_full_session_persists_before_after_clip_and_result(recorder):
    session = MatchSessionService(recorder, recorder.db)
    mid = session.start_match()
    before = GameState(mana=200, summon_cost=100, wave=1, overall_confidence=0.9)
    after = summoned(before)
    after.mana = 100
    before_frame = np.full((100, 100, 3), 40, np.uint8)
    after_frame = np.full((100, 100, 3), 210, np.uint8)
    recorder.process_game_state(before, before_frame)
    recorder.process_game_state(after, after_frame)
    act = recorder.process_game_state(copy.deepcopy(after), after_frame)
    assert act.action == PlayerActionType.SUMMON
    session.pause_match()
    session.resume_match()
    summary = session.finish_match("WIN")
    saved = recorder.db.get_match_action_records(mid)[0]
    assert int(cv2.imread(saved.screenshot_before).mean()) == 40
    assert int(cv2.imread(saved.screenshot_after).mean()) == 210
    clip = Path(saved.screenshot_after).parent / "replays" / saved.action_id / "index.json"
    metadata = json.loads(clip.read_text())
    # Replay sampling keeps every `sample_step`-th vision frame, and this test
    # feeds three synthetic frames, so one survives.  What matters here is that
    # the clip is persisted at capture resolution, not downscaled to 480 px.
    assert len(metadata["frames"]) >= 1
    first_clip = Path(saved.screenshot_after).parent / "replays" / saved.action_id / metadata["frames"][0]["file"]
    assert cv2.imread(str(first_clip)).shape[:2] == before_frame.shape[:2]
    assert metadata["post_window_complete"] is False
    assert recorder.db.get_match(mid)["result"] == "WIN"
    assert summary["learning_result"]["match_result"] == "WIN"
    comp = recorder.db.get_shadow_evaluations(mid)[0]
    assert comp["actual_outcome"] is None
    assert comp["outcome_score"] != 1.5
    assert saved.score == comp["outcome_score"]


def test_state_events_do_not_count_or_train(recorder):
    before = summoned(GameState(overall_confidence=0.9))
    after = copy.deepcopy(before)
    after.board.get_cell_by_label("A1").rank = 2
    recorder.process_game_state(before)
    recorder.process_game_state(after)
    event = recorder.process_game_state(after)
    assert not event.is_player_action
    assert recorder.match_actions_count == 0
    assert recorder.match_rejected_other_count == 1
    assert not recorder.replay_buffer._tagged_actions
    assert not recorder.shadow_ai.recent_comparisons


def test_restart_defers_until_old_engine_call_returns(recorder):
    entered, release = threading.Event(), threading.Event()
    def capture():
        entered.set()
        release.wait(3)
        return np.ones((10,10,3), np.uint8), True
    recorder.capture.capture_frame.side_effect = capture
    recorder._running = True
    recorder._capture_gen = 1
    original_event = recorder._capture_stop
    old = threading.Thread(target=recorder._capture_worker, args=(1, original_event), daemon=True)
    recorder._capture_thread = old
    try:
        old.start()
        assert entered.wait(1)
        recorder._restart_capture_worker()
        assert recorder._capture_thread is old
        assert original_event.is_set()
        release.set()
        old.join(1)
        assert not old.is_alive()
        assert recorder.frame_buffer.get_latest_preview_frame()[0] is None
        recorder.capture.capture_frame.side_effect = None
        recorder.capture.capture_frame.return_value = (None, True)
        recorder._restart_capture_worker()
        assert recorder._capture_thread is not old
        assert recorder._capture_stop is not original_event
        assert original_event.is_set()
    finally:
        release.set()
        recorder._running = False
        recorder._capture_stop.set()
        recorder._capture_thread.join(1)


def test_ai_uses_pre_action_state_even_if_post_state_was_evaluated():
    ai = ShadowAI()
    before = GameState(mana=200, summon_cost=100, overall_confidence=0.9)
    after = summoned(before)
    ai.update_state(after)
    action = DiffTracker().detect_action(before, after)
    comp = ai.on_player_action(action)
    assert comp.state_hash == before.compute_state_hash()
    assert "Heuristic" in comp.rationale


def test_unknown_quality_and_unknown_summon_cost_produce_no_fake_advice():
    state = summoned(GameState())
    assert ShadowAI().update_state(state) == []
    state.mana = 1000
    assert all(c.action_type != PlayerActionType.SUMMON for c in MoveGenerator().generate_all_candidates(state))


def test_upgrade_cache_key_and_state_serialization():
    state = GameState(overall_confidence=0.9, game_screen_state="MENU", is_stable=False)
    state.upgrade_levels = {"Witch": 1}
    previous = state.compute_state_hash()
    state.upgrade_levels["Witch"] = 2
    assert previous != state.compute_state_hash()
    restored = GameState.from_dict(state.to_dict())
    assert restored.game_screen_state == "MENU"
    assert not restored.is_stable
    assert restored.state_quality.overall_quality == 0.9


def test_mana_before_is_latest_unchanged_board_observation():
    tracker = DiffTracker()
    baseline = GameState(mana=100)
    tracker.process_state(baseline)
    recent = GameState(mana=300)
    tracker.process_state(recent)
    after = summoned(recent)
    after.mana = 200
    tracker.process_state(after)
    action = tracker.process_state(after)
    assert action.mana_before == 300


def test_replay_full_window_and_reset():
    buffer = RollingReplayBuffer(buffer_seconds=1, fps=10)
    frame = np.ones((20,20,3),np.uint8)
    for n in range(11):
        buffer.add_frame(n, frame, GameState(timestamp=n/10))
    buffer.tag_action(ActionRecord(timestamp=1))
    for n in range(11,21):
        buffer.add_frame(n, frame, GameState(timestamp=n/10))
    event = buffer.take_ready_events()[0]
    assert event["pre_window_complete"] and event["post_window_complete"]
    assert len(event["frames"]) == 21
    buffer.clear()
    assert not buffer._tagged_actions and buffer.size == 0


def test_replay_keeps_capture_resolution():
    """Cells must stay >=44 px, so a clip may not be downscaled to 480 px."""
    buffer = RollingReplayBuffer(buffer_seconds=2, fps=15, frame_fps=5)
    frame = np.full((1000, 580, 3), 90, np.uint8)
    t = 0.0
    for n in range(60):  # 3 s of 15 fps vision frames
        buffer.add_frame(n, frame, GameState(timestamp=t))
        t += 1 / 15
    assert buffer.size > 0
    assert {bf.frame.shape for bf in buffer.buffer} == {(1000, 580, 3)}
    # 60 vision frames at 15 fps -> every 3rd kept (~5 fps)
    assert 19 <= buffer.size <= 21


def test_replay_save_stride_reduces_written_frames(tmp_path):
    buffer = RollingReplayBuffer(buffer_seconds=1, fps=10)
    frame = np.full((40, 40, 3), 120, np.uint8)
    for n in range(21):
        buffer.add_frame(n, frame, GameState(timestamp=n / 10))
    buffer.tag_action(ActionRecord(timestamp=1.0))
    event = buffer.take_ready_events(final=True)[0]

    storage = ScreenshotStorage(tmp_path)
    stride_path = Path(storage.save_replay("match_20260101_010101_abcdef", event, stride=2))
    stride_written = sorted(stride_path.parent.glob("*.jpg"))
    plain_path = Path(storage.save_replay("match_20260101_020202_abcdef", event, stride=1))
    plain_written = sorted(plain_path.parent.glob("*.jpg"))

    assert len(stride_written) == (len(event["frames"]) + 1) // 2
    assert len(stride_written) < len(plain_written)
    assert len(plain_written) == len(event["frames"])


def test_runtime_does_not_train_on_automatically_named_crops(tmp_path):
    image = np.full((50,50,3),100,np.uint8)
    units = tmp_path / "units" / "witch"
    units.mkdir(parents=True)
    cv2.imwrite(str(units/"automatic.png"), image)
    detector = UnitDetector(assets_dir=str(tmp_path/"assets"), real_samples_dir=str(tmp_path/"real_samples"))
    assert not detector.real_samples_cache
    assert not hasattr(detector, "_load_real_training_samples")
    cv2.imwrite(str(units/"template_manual.png"), image)
    # Image recognition is removed: no crop is ever loaded as a training sample.
    assert detector.real_samples_cache == {}
    assert detector.detect_cell(image, cell_name="A1").unit == "EMPTY"


def test_media_failure_does_not_discard_action(recorder):
    recorder.current_match_id = "test"
    recorder.storage.save_screenshot = Mock(side_effect=OSError("disk full"))
    before = GameState(overall_confidence=0.9)
    after = summoned(before)
    frame = np.ones((20,20,3),np.uint8)
    recorder.process_game_state(before, frame)
    recorder.process_game_state(after, frame)
    action = recorder.process_game_state(after, frame)
    assert action.is_player_action
    assert action.screenshot_before is None
    assert recorder.recording_error_count == 2


def test_threaded_pipeline_records_an_action_from_captured_frames(recorder):
    counter = 0
    def capture():
        nonlocal counter
        counter += 1
        value = 30 if counter < 10 else 200
        return np.full((50,50,3),value,np.uint8), True
    def detect(frame, frame_id):
        state = GameState(mana=200, summon_cost=100, overall_confidence=0.9, frame_id=frame_id)
        if int(frame[0,0,0]) > 100:
            state = summoned(state)
            state.timestamp = time.time()
        return state, frame
    recorder.capture.capture_frame.side_effect = capture
    recorder.detector.process_frame.side_effect = detect
    mid = recorder.start_recording()
    deadline = time.monotonic()+3
    while recorder.actions_recorded_count < 1 and time.monotonic() < deadline:
        time.sleep(0.03)
    summary = recorder.stop_recording()
    assert summary["actions"] == 1 and summary["errors"] == 0
    action = recorder.db.get_match_action_records(mid)[0]
    assert Path(action.screenshot_before).exists() and Path(action.screenshot_after).exists()
    assert all(not worker.is_alive() for worker in (recorder._capture_thread,recorder._vision_thread,recorder._ai_thread,recorder._db_thread))


def test_evaluation_unknown_top_candidate_is_not_counted_as_correct(tmp_path):
    from tools.evaluate_unit_dataset import Sample, UnitDatasetEvaluator
    from vision.dataset_provenance import Provenance
    from vision.unit_detector import UnitDetectionResult
    evaluator = UnitDatasetEvaluator(output_path=str(tmp_path/"evaluation.json"))
    samples = []
    # Enough independent captures that the 15% holdout clears the five-crop
    # minimum behind a published rate (rates are withheld below it).
    for i in range(40):
        path = tmp_path/f"{i}.png"
        cv2.imwrite(str(path), np.full((30,30,3),(i % 12) * 20,np.uint8))
        samples.append(
            Sample(
                path=path,
                label="witch",
                rank=1,
                provenance=Provenance(f"match_2026010{i:02d}_120000_abcdef", "match"),
            )
        )
    evaluator._collect_samples = lambda: samples
    evaluator.detector = Mock()
    evaluator.detector.detect_cell.return_value = UnitDetectionResult(unit="UNKNOWN",top_5=[{"unit":"Witch","confidence":0.3}])
    evaluator.detector.format_top5_diagnostics.return_value = "unknown"
    report = evaluator.evaluate()
    assert report["overall_metrics"]["top_1_accuracy_pct"] == 0
    assert report["overall_metrics"]["unknown_rate_pct"] == 100


def test_player_profile_affects_tie_breaking_without_changing_legality():
    from ai.move_evaluator import MoveEvaluator
    from ai.move_generator import CandidateAction
    state = GameState(overall_confidence=0.9)
    candidate = CandidateAction(action_type=PlayerActionType.MERGE,
                                source_cell="A1", target_cell="A2",
                                unit_type="Priestess", rank=1)
    evaluator = MoveEvaluator()
    cautious = evaluator.evaluate(candidate, state,
                                  {"merge_aggressiveness": 0.0})[0]
    aggressive = evaluator.evaluate(candidate, state,
                                    {"merge_aggressiveness": 1.0})[0]
    assert aggressive > cautious
    assert all(c.action_type != PlayerActionType.SUMMON
               for c in MoveGenerator().generate_all_candidates(state))
