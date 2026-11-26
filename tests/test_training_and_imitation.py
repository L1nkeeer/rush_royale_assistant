import json
import time
from pathlib import Path

from ai.imitation_learner import ImitationPolicyManager, train_from_logs
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction
from data.training_logger import MatchTrainingLogger
from game.action import PlayerActionType
from game.board import Board
from game.diff_tracker import DiffTracker
from game.game_state import GameState


def _populate(board: Board, mapping: dict) -> None:
    for lbl, (unit, rank) in mapping.items():
        c = board.get_cell_by_label(lbl)
        if c:
            c.occupied = True
            c.unit_type = unit
            c.rank = rank


def test_diff_tracker_records_timer_mana_occupancy_and_battle_spell():
    tracker = DiffTracker(stabilization_frames=1)
    t0 = 1000.0
    tracker.set_match_start_time(t0)

    s1 = GameState(
        timestamp=t0 + 65.0,
        mana=420,
        wave=3,
        battle_spell_ready=True,
        battle_spell_charge=1.0,
        hero_ability="READY",
        hero_ability_ready=True,
    )
    _populate(s1.board, {"A1": ("cultist", 2), "A2": ("cultist", 2), "B2": ("dryad", 1)})

    s2 = GameState(
        timestamp=t0 + 65.0,
        mana=420,
        wave=3,
        battle_spell_ready=False,
        battle_spell_charge=0.0,
        hero_ability="READY",
        hero_ability_ready=True,
    )
    _populate(s2.board, {"A1": ("cultist", 2), "A2": ("cultist", 2), "B2": ("dryad", 1)})

    tracker.process_state(s1)
    act = tracker.process_state(s2)

    assert act is not None
    assert act.action == PlayerActionType.ABILITY
    assert act.is_player_action is True
    assert act.match_minute_str == "01:05"
    assert abs(act.match_elapsed_sec - 65.0) < 0.01
    assert act.mana_before == 420
    assert act.board_occupied_before == 3
    assert act.board_total_cells == 15
    assert act.board_occupancy_pct == 20.0
    assert act.enemy_state["match_time"] == "01:05"
    assert act.enemy_state["board_occupied"] == 3


def test_diff_tracker_detects_scrapper_consume_with_auto_rank_up_and_is_player_action():
    tracker = DiffTracker(stabilization_frames=1)
    t0 = 2000.0
    tracker.set_match_start_time(t0)

    s1 = GameState(timestamp=t0 + 120.0, mana=310, wave=4)
    _populate(s1.board, {"A1": ("scrapper", 2), "A2": ("clock", 1), "B2": ("inquisitor", 2)})

    s2 = GameState(timestamp=t0 + 123.0, mana=310, wave=4)
    _populate(s2.board, {"A1": ("scrapper", 2), "B2": ("inquisitor", 3)})

    tracker.process_state(s1)
    act = tracker.process_state(s2)

    assert act is not None
    assert act.action == PlayerActionType.CONSUME
    assert act.is_player_action is True
    assert act.source_cell == "A2"
    assert act.target_cell == "A1"
    assert act.match_minute_str == "02:03"
    assert act.mana_before == 310
    assert act.board_occupied_before == 3


def test_training_logger_and_imitation_learner_end_to_end(tmp_path: Path):
    logger = MatchTrainingLogger(tmp_path, wait_interval_sec=1.0)
    t0 = 5000.0
    logger.start_match("match_test_01", started_at=t0)

    tracker = DiffTracker(stabilization_frames=1)
    tracker.set_match_start_time(t0)

    # Create 8 diverse decisions (MERGE, SUMMON, ABILITY, WAIT) so PyTorch MLP trains cleanly
    for step in range(6):
        ts_before = t0 + step * 10.0
        ts_after = ts_before + 1.0
        s_before = GameState(
            timestamp=ts_before,
            mana=350 + step * 20,
            summon_cost=100,
            wave=2 + step // 2,
            damage_rate=1000.0 + step * 250.0,
            deck_units=["cultist", "dryad", "harlequin", "summoner", "scrapper"],
            battle_spell_ready=True,
        )
        _populate(s_before.board, {
            "A1": ("summoner", 1),
            "A2": ("summoner", 1),
            "B2": ("cultist", 2),
        })

        s_after = GameState(
            timestamp=ts_after,
            mana=350 + step * 20,
            summon_cost=100,
            wave=2 + step // 2,
            damage_rate=1400.0 + step * 250.0,
            deck_units=["cultist", "dryad", "harlequin", "summoner", "scrapper"],
            battle_spell_ready=True,
        )
        _populate(s_after.board, {
            "A2": ("summoner", 2),
            "B2": ("cultist", 2),
        })

        act = tracker.detect_action(s_before, s_after)
        assert act is not None
        logger.log_player_action(act, state_before=s_before, state_after=s_after)

        # Also log a WAIT hold sample 3s later
        s_wait = GameState(
            timestamp=ts_after + 3.0,
            mana=500,
            summon_cost=100,
            wave=2 + step // 2,
            damage_rate=1600.0 + step * 250.0,
            deck_units=["cultist", "dryad", "harlequin", "summoner", "scrapper"],
        )
        _populate(s_wait.board, {"A2": ("summoner", 2), "B2": ("cultist", 2), "C1": ("dryad", 1), "C2": ("dryad", 1)})
        w_rec = logger.observe_stable_state(s_wait)
        assert w_rec is not None
        assert w_rec["action_type"] == "WAIT"
        assert w_rec["board_occupied"] == 4

    out_jsonl = logger.finalize_match(result="VICTORY")
    assert out_jsonl is not None and out_jsonl.exists()
    rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) >= 8
    assert rows[0]["match_result"] == "VICTORY"
    assert rows[0]["final_wave"] >= 4
    assert "match_minute_str" in rows[0]
    assert "board_occupancy_pct" in rows[0]

    train_res = train_from_logs(tmp_path, min_samples=3)
    assert train_res["ok"] is True
    assert train_res["models_trained"] >= 1
    assert train_res["total_samples"] >= 8

    # Verify MoveEvaluator loads the trained model and scores candidates without errors
    class DummyCfg:
        data_dir = tmp_path
        deck_archetype = "AUTO"

    ev = MoveEvaluator(config=DummyCfg())
    assert ev.imitation_policy.summary()["models_loaded"] >= 1

    probe_state = GameState(
        mana=300,
        summon_cost=100,
        wave=3,
        deck_units=["cultist", "dryad", "harlequin", "summoner", "scrapper"],
    )
    _populate(probe_state.board, {"A1": ("summoner", 1), "A2": ("summoner", 1), "B2": ("cultist", 2)})
    cand = CandidateAction(
        action_type=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="summoner",
        rank=1,
        merge_kind="standard",
    )
    score, factors, reason, why_points = ev.evaluate(cand, probe_state)
    assert isinstance(score, float)
    assert any("learned policy" in pt for pt in why_points)

    ranked = ev.imitation_policy.rank_all_actions(probe_state, match_elapsed_sec=30.0)
    assert len(ranked) >= 3
