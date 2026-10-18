"""
Unit tests for WorkerWatchdog:
- Worker registration
- Heartbeat tracking
- Isolated worker restarts on timeout
- Whole application is never restarted
"""

import time
import pytest

from data.watchdog import WorkerWatchdog


def test_watchdog_registration_and_heartbeat():
    wd = WorkerWatchdog(timeout_sec=0.2)
    restarted = []

    wd.register_worker("capture", lambda: restarted.append("capture"))
    wd.register_worker("vision", lambda: restarted.append("vision"))

    stats = wd.get_stats()
    assert stats["total_restarts"] == 0
    assert stats["restarts_per_worker"]["capture"] == 0
    assert stats["restarts_per_worker"]["vision"] == 0

    wd.heartbeat("capture")
    wd.heartbeat("vision")

    wd.unregister_worker("vision")
    assert "vision" not in wd._heartbeats


def test_watchdog_isolated_restart():
    wd = WorkerWatchdog(timeout_sec=0.1)
    restarted = []

    wd.register_worker("capture", lambda: restarted.append("capture"))
    wd.register_worker("vision", lambda: restarted.append("vision"))
    wd.register_worker("ai", lambda: restarted.append("ai"))
    wd.register_worker("database", lambda: restarted.append("database"))

    wd.start()

    # Keep vision, ai, and database alive with frequent heartbeats, let capture time out
    for _ in range(5):
        time.sleep(0.04)
        wd.heartbeat("vision")
        wd.heartbeat("ai")
        wd.heartbeat("database")

    wd.stop()

    # Capture should have been restarted, but NOT vision, ai, or database
    assert "capture" in restarted
    assert "vision" not in restarted
    assert "ai" not in restarted
    assert "database" not in restarted

    stats = wd.get_stats()
    assert stats["total_restarts"] >= 1
    assert stats["restarts_per_worker"]["capture"] >= 1
    assert stats["restarts_per_worker"]["vision"] == 0
