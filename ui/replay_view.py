"""
Match Replay & Timeline Viewer with ReplayWindowManager Singleton.
Guarantees:
- Exactly one Replay window exists (never duplicate windows).
- Safe exception handling on database, timeline, and screenshot loading.
- Robust handling of empty/corrupt/incomplete match and action records.
- Zero main application crashes.
"""

from __future__ import annotations

import logging
import os
import json
from pathlib import Path
import time
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from data.database import Database
from ui.theme import install_dark_titlebar

logger = logging.getLogger("ReplayView")


class ReplayWindowManager:
    """Singleton manager ensuring only one Replay window exists at any time."""

    _instance: Optional[ReplayDialog] = None

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.isVisible()

    @classmethod
    def open_replay(
        cls, database: Optional[Database], parent: Optional[QWidget] = None
    ) -> Optional[ReplayDialog]:
        try:
            if cls._instance is not None and cls._instance.isVisible():
                cls._instance.raise_()
                cls._instance.activateWindow()
                return cls._instance

            dialog = ReplayDialog(database, parent=parent)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            cls._instance = dialog
            dialog.finished.connect(cls._on_dialog_finished)
            dialog.show()
            return dialog
        except Exception as e:
            logger.exception(f"Critical error initializing replay window: {e}")
            if parent is not None:
                msg_box = QMessageBox(parent)
                install_dark_titlebar(msg_box)
                msg_box.setIcon(QMessageBox.Icon.Critical)
                msg_box.setWindowTitle("REPLAY ERROR")
                msg_box.setText("REPLAY ERROR")
                msg_box.setInformativeText(f"Details:\n{e}\n\nThe main application will remain running.")
                btn_retry = msg_box.addButton("RETRY", QMessageBox.ButtonRole.ActionRole)
                msg_box.addButton("CLOSE", QMessageBox.ButtonRole.RejectRole)
                msg_box.exec()
                if msg_box.clickedButton() == btn_retry:
                    return cls.open_replay(database, parent=parent)
            return None

    @classmethod
    def _on_dialog_finished(cls, result: int) -> None:
        cls._instance = None


class ReplayDialog(QDialog):
    def __init__(self, database: Optional[Database], parent: Optional[QWidget] = None):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.db = database
        self.setWindowTitle("Rushcode — Match Replay & Action Timeline")
        self.resize(880, 560)
        self.setMinimumSize(700, 440)

        # The application stylesheet (rebuildable from Settings) styles this
        # dialog; a local stock sheet here would ignore the user's theme.

        self._init_ui()
        self._load_matches()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Header status banner
        self.lbl_header = QLabel("MATCH REPLAY & TIMELINE")
        self.lbl_header.setStyleSheet("font-size: 13px; font-weight: 700; color: #F1F3F5;")
        layout.addWidget(self.lbl_header)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left panel: Actions timeline
        left_widget = QWidget()
        left_box = QVBoxLayout(left_widget)
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(4)
        left_lbl = QLabel("Actions Timeline:")
        left_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #8EA3B6;")
        self.timeline_list = QListWidget()
        self.timeline_list.itemClicked.connect(self._on_action_selected)
        left_box.addWidget(left_lbl)
        left_box.addWidget(self.timeline_list, 1)

        # Right panel: Action details & Screenshots
        right_widget = QWidget()
        right_box = QVBoxLayout(right_widget)
        right_box.setContentsMargins(0, 0, 0, 0)
        right_box.setSpacing(4)
        right_lbl = QLabel("Action & Decision Details:")
        right_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #8EA3B6;")
        self.details_view = QTextEdit()
        self.details_view.setReadOnly(True)

        # Screenshot previews container
        self.lbl_shot_info = QLabel("")
        self.lbl_shot_info.setStyleSheet("color: #8EA3B6; font-size: 10px;")

        right_box.addWidget(right_lbl)
        right_box.addWidget(self.details_view, 1)
        right_box.addWidget(self.lbl_shot_info)
        self.before_image = QLabel("Before: no frame")
        self.after_image = QLabel("After: no frame")
        images = QHBoxLayout()
        for label in (self.before_image, self.after_image):
            label.setMinimumSize(160, 100)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            images.addWidget(label)
        right_box.addLayout(images)
        self.clip_image = QLabel("No saved clip")
        self.clip_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_box.addWidget(self.clip_image)
        self.clip_slider = QSlider(Qt.Orientation.Horizontal)
        self.clip_slider.valueChanged.connect(self._show_clip_frame)
        right_box.addWidget(self.clip_slider)
        self._clip_frames = []
        self._clip_folder = None

        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([340, 520])

        layout.addWidget(splitter, 1)

        # Bottom buttons
        btn_bar = QHBoxLayout()
        self.btn_refresh = QPushButton("REFRESH TIMELINE")
        self.btn_refresh.clicked.connect(self._load_matches)
        btn_bar.addWidget(self.btn_refresh)

        btn_bar.addStretch()

        self.btn_close = QPushButton("CLOSE")
        self.btn_close.clicked.connect(self.close)
        btn_bar.addWidget(self.btn_close)

        layout.addLayout(btn_bar)

    def _load_matches(self) -> None:
        """Loads actions safely from database; never crashes on missing or corrupted data."""
        self.timeline_list.clear()

        if self.db is None:
            self.details_view.setPlainText("NO REPLAY DATA\n\nDatabase instance is not configured.")
            return

        try:
            with self.db._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM actions ORDER BY timestamp DESC LIMIT 60"
                ).fetchall()
        except Exception as e:
            logger.warning(f"Error querying replay database: {e}")
            self.details_view.setPlainText(
                f"REPLAY DATA INCOMPLETE\n\nCould not query actions table:\n{e}\n\n"
                "Please verify database file integrity."
            )
            return

        if not rows:
            self.details_view.setPlainText(
                "NO REPLAY DATA\n\n"
                "No recorded match actions found in database.\n\n"
                "To record matches:\n"
                "1. Connect to Rush Royale (WinRR.exe)\n"
                "2. Click [START] in the dashboard\n"
                "3. Observation data and player actions will automatically be recorded here."
            )
            return

        for r in rows:
            try:
                item_data = dict(r)
                ts = item_data.get("timestamp", 0)
                ts_str = time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "00:00:00"
                act_type = str(item_data.get("action_type", "UNKNOWN"))
                res = str(item_data.get("result", ""))[:28]
                title = f"[{ts_str}] {act_type} - {res}"
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, item_data)
                self.timeline_list.addItem(item)
            except Exception as row_err:
                logger.debug(f"Skipping malformed action row: {row_err}")

        if self.timeline_list.count() > 0:
            self.timeline_list.setCurrentRow(0)
            self._on_action_selected(self.timeline_list.item(0))

    def _on_action_selected(self, item: Optional[QListWidgetItem]) -> None:
        if not item:
            return

        data = item.data(Qt.ItemDataRole.UserRole)
        if not data or not isinstance(data, dict):
            self.details_view.setPlainText("REPLAY DATA INCOMPLETE\n\nSelected action record contains no data.")
            return

        try:
            ts = data.get("timestamp", 0)
            ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "N/A"
            act_type = data.get("action_type", "UNKNOWN")
            result = data.get("result", "")
            # score is nullable in the schema; an old row with NULL used to
            # kill the whole detail pane with "unsupported format string".
            try:
                score_text = f"{float(data.get('score')):.2f}"
            except (TypeError, ValueError):
                score_text = "N/A"
            src = data.get("source_cell", "N/A")
            tgt = data.get("target_cell", "N/A")
            unit = data.get("unit_type", "N/A")
            rb = data.get("rank_before", "N/A")
            ra = data.get("rank_after", "N/A")
            mb = data.get("mana_before", "N/A")
            ma = data.get("mana_after", "N/A")
            wave = data.get("wave", "N/A")
            hero = data.get("hero_state", "N/A")
            shot_before = data.get("screenshot_before")
            shot_after = data.get("screenshot_after")

            sb_status = shot_before if (shot_before and os.path.exists(shot_before)) else f"Not stored or missing ({shot_before})"
            sa_status = shot_after if (shot_after and os.path.exists(shot_after)) else f"Not stored or missing ({shot_after})"

            text = f"""==================================================
ACTION REPLAY: {act_type}
==================================================
Time:            {ts_str}
Outcome:         {result}
Tactical Score:  {score_text}

----------------- Board Positions ----------------
Source Cell:     {src}
Target Cell:     {tgt}
Unit Type:       {unit}
Rank Change:     {rb} -> {ra}

----------------- Game Resources -----------------
Mana:            {mb} -> {ma}
Wave:            {wave}
Hero State:      {hero}

----------------- Media References ---------------
Before Frame:    {sb_status}
After Frame:     {sa_status}
"""
            self.details_view.setPlainText(text)
            for label, path, caption in ((self.before_image, shot_before, "Before"), (self.after_image, shot_after, "After")):
                label.clear()
                pix = QPixmap(path) if path else QPixmap()
                if pix.isNull():
                    label.setText(f"{caption}: no frame")
                else:
                    label.setPixmap(pix.scaled(240, 150, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self._load_clip(data)
            self.lbl_shot_info.setText(f"Action ID: {data.get('id', 'N/A')} | Recorded locally")
        except Exception as e:
            logger.warning(f"Error formatting action replay: {e}")
            self.details_view.setPlainText(f"REPLAY DATA INCOMPLETE\n\nError rendering action details:\n{e}")

    def _load_clip(self, data):
        self._clip_frames = []
        self.clip_image.clear()
        self.clip_image.setText("No saved clip")
        shot = data.get("screenshot_after") or data.get("screenshot_before")
        if not shot or not data.get("action_id"):
            self.clip_slider.setEnabled(False)
            return
        folder = Path(shot).parent / "replays" / data["action_id"]
        index = folder / "index.json"
        try:
            metadata = json.loads(index.read_text(encoding="utf-8"))
            self._clip_folder = folder
            self._clip_frames = metadata.get("frames", [])
            complete = metadata.get("pre_window_complete") and metadata.get("post_window_complete")
            self.clip_slider.setToolTip("Full clip" if complete else "Partial clip: recording started or stopped within the replay window")
        except (OSError, ValueError):
            pass
        self.clip_slider.setEnabled(bool(self._clip_frames))
        self.clip_slider.setRange(0, max(0, len(self._clip_frames)-1))
        self.clip_slider.setValue(0)
        self._show_clip_frame(0)

    def _show_clip_frame(self, index):
        if 0 <= index < len(self._clip_frames):
            path = self._clip_folder / Path(self._clip_frames[index]["file"]).name
            pix = QPixmap(str(path))
            if not pix.isNull():
                self.clip_image.setPixmap(pix.scaled(400, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
