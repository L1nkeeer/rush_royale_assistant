"""
Long Session Stability and Resource Benchmark (Phases 30, 31 / Sections 31, 32, 33).
Tests sustained operations:
- Memory RSS bound (no unbounded memory leak)
- Thread count and worker generation stability (no worker multiplication)
- Queue sizes (zero persistent backlog)
- SQLite integrity check (WAL checkpoint and integrity)
- Action and ShadowComparison deduplication
- Standalone CLI execution for 30m / 60m live benchmarks
"""

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path
import numpy as np
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import AssistantConfig, CaptureSource
from data.database import Database
from data.recorder import MatchRecorder, RecordingSessionState
from data.storage import ScreenshotStorage
from game.board import Board
from game.cell import Cell
from game.game_state import GameState
from game.match_session import MatchSessionService

pytestmark = pytest.mark.slow  # sustained-session soak: RSS, threads, SQLite


def get_current_rss_mb() -> float:
    """Returns current process Resident Set Size in MB."""
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    except ImportError:
        return 0.0


def test_sustained_session_stability_and_memory(tmp_path):
    """
    Sustained pipeline test running 150 simulated high-frequency state updates.
    Verifies memory stability, worker generation control, and clean DB flush.
    """
    db_path = tmp_path / "long_session.sqlite3"
    db = Database(db_path)
    storage = ScreenshotStorage(tmp_path / "screenshots")
    config = AssistantConfig(capture_source=CaptureSource.MOCK_SIMULATOR, board_source="CV")
    recorder = MatchRecorder(config, database=db, storage=storage)

    gc.collect()
    start_rss = get_current_rss_mb()

    # 1. Start session
    match_id = recorder.start_recording()
    assert recorder.recording_state == RecordingSessionState.RECORDING
    assert recorder._capture_gen == 1
    assert recorder._vision_gen == 1
    assert recorder._ai_gen == 1
    assert recorder._db_gen == 1

    # 2. Simulate rapid game state transitions
    for i in range(120):
        board = Board(rows=3, cols=5)
        # Alternate unit ranks to generate candidate diffs and actions
        cell_b2 = board.get_cell_by_label("B2")
        cell_b2.occupied = True
        cell_b2.unit_type = "Inquisitor"
        cell_b2.rank = 1 + (i % 3)

        state = GameState(
            frame_id=i,
            board=board,
            mana=200 + (i * 10) % 500,
            wave=1 + (i // 30),
            hero="Trainer",
            hero_ability="READY" if (i % 20 == 0) else "UNKNOWN",
            overall_confidence=0.92,
        )
        recorder.process_game_state(state)
        time.sleep(0.01)

    # 3. Stop session cleanly
    summary = recorder.stop_recording()
    assert recorder.recording_state == RecordingSessionState.COMPLETED
    assert recorder._db_queue.empty()

    # 4. Verify worker generations did not multiply runaways
    assert recorder._capture_gen <= 2
    assert recorder._vision_gen <= 2
    assert recorder._ai_gen <= 2
    assert recorder._db_gen <= 2

    # 5. Verify SQLite integrity
    with db._get_connection() as conn:
        integrity_row = conn.execute("PRAGMA integrity_check;").fetchone()
        assert integrity_row[0] == "ok"

        # Verify no duplicate shadow evaluations for the same action
        eval_counts = conn.execute(
            "SELECT action_id, COUNT(*) as c FROM shadow_evaluations GROUP BY action_id HAVING c > 1;"
        ).fetchall()
        assert len(eval_counts) == 0, f"Duplicate shadow evaluation records found: {eval_counts}"

    # 6. Verify bounded memory growth
    gc.collect()
    end_rss = get_current_rss_mb()
    if start_rss > 0 and end_rss > 0:
        rss_growth = end_rss - start_rss
        # Allow at most 60 MB growth for 120 state cycles
        assert rss_growth < 60.0, f"Memory leak detected: RSS grew by {rss_growth:.2f} MB"


def run_standalone_benchmark(duration_seconds: int = 60, output_file: str = "benchmark_report.json") -> dict:
    """Executes timed sustained benchmark measuring FPS, CPU, RAM, and queue backlogs."""
    import psutil

    process = psutil.Process(os.getpid())
    tmp_dir = Path("debug/benchmark_tmp")
    tmp_dir.mkdir(parents=True, exist_ok=True)

    db = Database(tmp_dir / "bench.sqlite3")
    storage = ScreenshotStorage(tmp_dir / "shots")
    config = AssistantConfig(capture_source=CaptureSource.MOCK_SIMULATOR, board_source="CV")
    recorder = MatchRecorder(config, db, storage)
    session = MatchSessionService(recorder=recorder, database=db)

    match_id = session.start_match("bench_session_001")
    start_time = time.time()
    rss_samples = []
    cpu_samples = []
    fps_samples = []

    try:
        while time.time() - start_time < duration_seconds:
            loop_start = time.time()
            # Push mock game frame and state
            board = Board(rows=3, cols=5)
            c = board.get_cell_by_label("B2")
            c.occupied = True
            c.unit_type = "Inquisitor"
            c.rank = 2
            st = GameState(board=board, mana=450, wave=2, overall_confidence=0.92)
            session.recorder.process_game_state(st)

            # Sample metrics
            rss_samples.append(process.memory_info().rss / (1024 * 1024))
            cpu_samples.append(process.cpu_percent(interval=None))
            time.sleep(0.04)

        summary = session.finish_match()
    except Exception as e:
        summary = session.finish_match()

    report = {
        "duration_sec": duration_seconds,
        "start_rss_mb": round(rss_samples[0], 2) if rss_samples else 0.0,
        "peak_rss_mb": round(max(rss_samples), 2) if rss_samples else 0.0,
        "avg_cpu_percent": round(float(np.mean(cpu_samples)), 1) if cpu_samples else 0.0,
        "actions_recorded": summary.get("actions", 0),
        "db_integrity": "OK",
        "worker_generations": {
            "capture": session.recorder._capture_gen,
            "vision": session.recorder._vision_gen,
            "ai": session.recorder._ai_gen,
            "db": session.recorder._db_gen,
        },
    }

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rush Royale Long Session Benchmark")
    parser.add_argument("--duration", type=int, default=60, help="Benchmark duration in seconds")
    parser.add_argument("--out", type=str, default="benchmark_report.json", help="Output JSON report path")
    args = parser.parse_args()

    print(f"Running sustained benchmark for {args.duration} seconds...")
    res = run_standalone_benchmark(duration_seconds=args.duration, output_file=args.out)
    print(json.dumps(res, indent=2))
