"""
Unit tests for ReplayWindowManager and ReplayDialog:
Test cases:
1. Valid match
2. Empty match (no actions)
3. Missing screenshot
4. Incomplete/corrupted actions record
5. Closed replay window
6. Reopen replay
7. Open replay twice (singleton verification)
Expected: ZERO main-app crashes.
"""

import os
import sys
import tempfile
import time
import pytest
from PyQt6.QtWidgets import QApplication

from data.database import Database
from game.action import ActionRecord, PlayerActionType
from ui.replay_view import ReplayDialog, ReplayWindowManager

pytestmark = pytest.mark.slow  # session replays with modal Qt dialogs


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_replay_all_seven_edge_cases(qapp, tmp_path):
    db_path = str(tmp_path / "test_replay.db")
    tmp_dir = str(tmp_path)
    db = Database(db_path)

    # ----------------------------------------------------
    # Test Case 2: Empty Match (no actions)
    # ----------------------------------------------------
    dlg_empty = ReplayWindowManager.open_replay(db)
    assert dlg_empty is not None
    assert "NO REPLAY DATA" in dlg_empty.details_view.toPlainText()
    dlg_empty.close()
    assert ReplayWindowManager.is_open() is False

    # Create a match and insert actions
    match_id = "test_match_rep"
    db.create_match(match_id)
    now = time.time()

    # 1. Valid action with real screenshots
    shot_before = os.path.join(tmp_dir, "shot_before.png")
    shot_after = os.path.join(tmp_dir, "shot_after.png")
    with open(shot_before, "wb") as f:
        f.write(b"PNG_DATA")
    with open(shot_after, "wb") as f:
        f.write(b"PNG_DATA")

    act_valid = ActionRecord(
        timestamp=now,
        action=PlayerActionType.MERGE,
        source_cell="A1",
        target_cell="A2",
        unit_type="Inquisitor",
        rank_before=1,
        rank_after=2,
        mana_before=100,
        mana_after=50,
        screenshot_before=shot_before,
        screenshot_after=shot_after,
        result="Success",
        score=15.0,
    )
    db.log_action(match_id, act_valid)

    # ----------------------------------------------------
    # Test Case 3: Missing Screenshot
    # ----------------------------------------------------
    missing_shot = os.path.join(tmp_dir, "non_existent_screenshot.png")
    act_missing_shot = ActionRecord(
        timestamp=now + 1.0,
        action=PlayerActionType.SUMMON,
        source_cell="B1",
        target_cell="B1",
        unit_type="Dryad",
        rank_before=0,
        rank_after=1,
        mana_before=50,
        mana_after=0,
        screenshot_before=missing_shot,
        screenshot_after=None,
        result="Success",
        score=10.0,
    )
    db.log_action(match_id, act_missing_shot)

    # ----------------------------------------------------
    # Test Case 4: Incomplete actions / raw SQL insertion with missing fields
    # ----------------------------------------------------
    with db._get_connection() as conn:
        conn.execute(
            "INSERT INTO actions (match_id, timestamp, action_type) "
            "VALUES (?, ?, ?)",
            (match_id, now + 2.0, "CORRUPT_ACTION"),
        )

    # ----------------------------------------------------
    # Test Case 1: Valid Match Loading
    # ----------------------------------------------------
    dlg_valid = ReplayWindowManager.open_replay(db)
    assert dlg_valid is not None
    assert dlg_valid.timeline_list.count() == 3
    # Select first item and verify detail rendering
    dlg_valid.timeline_list.setCurrentRow(0)
    assert "ACTION REPLAY:" in dlg_valid.details_view.toPlainText()

    # Select missing screenshot item
    dlg_valid.timeline_list.setCurrentRow(1)
    assert "Missing" in dlg_valid.details_view.toPlainText() or "Not stored" in dlg_valid.details_view.toPlainText()

    # Select incomplete action item
    dlg_valid.timeline_list.setCurrentRow(2)
    assert "CORRUPT_ACTION" in dlg_valid.details_view.toPlainText()

    # ----------------------------------------------------
    # Test Case 7: Open Replay Twice (Singleton Check)
    # ----------------------------------------------------
    dlg_second = ReplayWindowManager.open_replay(db)
    assert dlg_second is dlg_valid, "ReplayWindowManager must return the existing window"

    # ----------------------------------------------------
    # Test Case 5: Closed Replay Window
    # ----------------------------------------------------
    dlg_valid.close()
    assert ReplayWindowManager.is_open() is False

    # ----------------------------------------------------
    # Test Case 6: Reopen Replay
    # ----------------------------------------------------
    dlg_reopened = ReplayWindowManager.open_replay(db)
    assert dlg_reopened is not None
    assert ReplayWindowManager.is_open() is True
    dlg_reopened.close()
    assert ReplayWindowManager.is_open() is False


def test_replay_null_score_renders_without_an_error(qapp, tmp_path):
    # ``actions.score`` is nullable.  Formatting None with ``:.2f`` used to
    # replace the whole detail pane with "Error rendering action details".
    db = Database(str(tmp_path / "null_score.db"))
    db.create_match("nullable_score")
    with db._get_connection() as conn:
        conn.execute(
            "INSERT INTO actions (match_id, timestamp, action_type, score) "
            "VALUES (?, ?, ?, NULL)",
            ("nullable_score", time.time(), "SUMMON"),
        )

    dlg = ReplayDialog(db)
    assert dlg.timeline_list.count() == 1
    dlg._on_action_selected(dlg.timeline_list.item(0))

    text = dlg.details_view.toPlainText()
    assert "SUMMON" in text
    assert "Tactical Score:  N/A" in text
    assert "Error rendering" not in text
    dlg.close()

