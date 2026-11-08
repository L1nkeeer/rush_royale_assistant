"""
Window Picker Dialog for Rush Royale Assistant.
Allows manual and automatic selection of the target game window.
Zero emoji characters throughout.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from vision.screen_capture import ScreenCaptureEngine
from ui.theme import install_dark_titlebar


class WindowPickerDialog(QDialog):
    def __init__(self, capture_engine: ScreenCaptureEngine, parent=None):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.capture_engine = capture_engine
        self.selected_hwnd: Optional[int] = None
        self.selected_window_info: Optional[Dict[str, Any]] = None

        self.setWindowTitle("Select Target Game Window")
        self.resize(780, 460)
        self.setModal(True)

        self._init_ui()
        self.refresh_windows()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        # Header Info
        header_layout = QHBoxLayout()
        info_label = QLabel("Select the target process running Rush Royale to bind direct window capture:")
        info_label.setStyleSheet("font-weight: 600; color: #E7EAEE;")
        header_layout.addWidget(info_label)

        btn_refresh = QPushButton("REFRESH LIST")
        btn_refresh.setStyleSheet("background-color: #101A26; border: 1px solid #2E5A78; color: #C9D6E4;")
        btn_refresh.clicked.connect(self.refresh_windows)
        header_layout.addWidget(btn_refresh)
        layout.addLayout(header_layout)

        # Windows Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Process Name", "PID", "HWND", "Client Size", "Window Title"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.itemDoubleClicked.connect(self._on_table_double_clicked)
        layout.addWidget(self.table)

        # Status note
        self.lbl_note = QLabel("Highlighting WinRR.exe automatically if detected.")
        self.lbl_note.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        layout.addWidget(self.lbl_note)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_bind = QPushButton("BIND SELECTED WINDOW")
        self.btn_bind.setStyleSheet("background-color: #15231C; border: 1px solid #355C46; color: #BBD1C3; font-weight: 700;")
        self.btn_bind.clicked.connect(self._on_bind_clicked)
        btn_layout.addWidget(self.btn_bind)

        btn_cancel = QPushButton("CANCEL")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        layout.addLayout(btn_layout)

    def refresh_windows(self):
        windows = self.capture_engine.list_available_windows()
        self.windows_data = windows
        self.table.setRowCount(len(windows))

        selected_row = -1
        for row, w in enumerate(windows):
            item_proc = QTableWidgetItem(w["process"])
            item_pid = QTableWidgetItem(str(w["pid"]))
            item_hwnd = QTableWidgetItem(str(w["hwnd"]))
            item_size = QTableWidgetItem(f"{w['width']}x{w['height']}")
            item_title = QTableWidgetItem(w["title"])

            # Highlight the configured game process
            if self.capture_engine.matches_target_process(w["process"]) or "rush royale" in w["title"].lower():
                accent = QColor("#71558E")
                item_proc.setForeground(accent)
                item_title.setForeground(accent)
                if selected_row == -1:
                    selected_row = row

            self.table.setItem(row, 0, item_proc)
            self.table.setItem(row, 1, item_pid)
            self.table.setItem(row, 2, item_hwnd)
            self.table.setItem(row, 3, item_size)
            self.table.setItem(row, 4, item_title)

        if selected_row != -1:
            self.table.selectRow(selected_row)
            self.lbl_note.setText(f"Rush Royale found at row {selected_row + 1} and preselected.")
        else:
            self.lbl_note.setText("Rush Royale not automatically detected. Select it manually from the list.")

    def _on_table_double_clicked(self, item):
        self._on_bind_clicked()

    def _on_bind_clicked(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.windows_data):
            info = self.windows_data[row]
            self.selected_hwnd = info["hwnd"]
            self.selected_window_info = info
            self.accept()
