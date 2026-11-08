"""
Asset Scanner Progress Dialog for Rush Royale.

Provides real-time feedback during read-only asset scanning:
- Scanning status
- Files: XXXX / XXXX
- Assets: XXXX
- Units mapped: XX
- Heroes mapped: XX
- Errors: XX
- Safe non-blocking cancellation support.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tools.asset_scanner import AssetScanProgress, DEFAULT_GAME_PATH, GameAssetScanner
from ui.theme import install_dark_titlebar

logger = logging.getLogger("AssetScannerDialog")


class AssetScannerDialog(QDialog):
    """
    Non-blocking dialog that hosts and controls the GameAssetScanner worker thread.
    """

    scan_completed = pyqtSignal(dict)

    def __init__(self, parent: Optional[QWidget] = None, game_path: Optional[str] = None):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.game_path = game_path or DEFAULT_GAME_PATH
        self.scanner: Optional[GameAssetScanner] = None
        self._is_closing = False
        # A cancelled scan suppresses scan_finished, so QThread.finished has to
        # know whether the UI was already restored by a real result.
        self._result_received = False

        self.setWindowTitle("Game Asset Scanner — Rush Royale")
        self.setFixedSize(540, 420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._init_ui()
        self._apply_styling()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 24, 24, 24)
        main_layout.setSpacing(16)

        # Header Card
        header_layout = QVBoxLayout()
        self.lbl_title = QLabel("LOCAL GAME ASSET SCANNER")
        self.lbl_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.lbl_title.setStyleSheet("color: #F1F3F5; letter-spacing: 1px;")

        self.lbl_status = QLabel("Ready to scan local game assets.")
        self.lbl_status.setFont(QFont("Segoe UI", 9))
        self.lbl_status.setStyleSheet("color: #8EA3B6;")

        header_layout.addWidget(self.lbl_title)
        header_layout.addWidget(self.lbl_status)
        main_layout.addLayout(header_layout)

        # Progress Bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        main_layout.addWidget(self.progress_bar)

        # Metrics Grid (Files, Assets, Units mapped, Heroes mapped, Errors)
        metrics_frame = QFrame()
        metrics_frame.setObjectName("metricsFrame")
        grid = QGridLayout(metrics_frame)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(14)

        # Files scanned
        self.val_files = QLabel("0 / 0")
        self.val_files.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.val_files.setStyleSheet("color: #F1F3F5;")
        lbl_files = QLabel("Files Scanned")
        lbl_files.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_files, 0, 0)
        grid.addWidget(self.val_files, 1, 0)

        # Assets extracted
        self.val_assets = QLabel("0")
        self.val_assets.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.val_assets.setStyleSheet("color: #F1F3F5;")
        lbl_assets = QLabel("Assets Extracted")
        lbl_assets.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_assets, 0, 1)
        grid.addWidget(self.val_assets, 1, 1)

        # Units mapped
        self.val_units = QLabel("0")
        self.val_units.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.val_units.setStyleSheet("color: #F1F3F5;")
        lbl_units = QLabel("Units Mapped")
        lbl_units.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_units, 0, 2)
        grid.addWidget(self.val_units, 1, 2)

        # Heroes mapped
        self.val_heroes = QLabel("0")
        self.val_heroes.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.val_heroes.setStyleSheet("color: #F1F3F5;")
        lbl_heroes = QLabel("Heroes Mapped")
        lbl_heroes.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_heroes, 2, 0)
        grid.addWidget(self.val_heroes, 3, 0)

        # Errors
        self.val_errors = QLabel("0")
        self.val_errors.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.val_errors.setStyleSheet("color: #F1F3F5;")
        lbl_errors = QLabel("Errors Handled")
        lbl_errors.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_errors, 2, 1)
        grid.addWidget(self.val_errors, 3, 1)

        # Current file
        self.val_current_file = QLabel("Idle")
        self.val_current_file.setFont(QFont("Segoe UI", 9))
        self.val_current_file.setStyleSheet("color: #8EA3B6;")
        self.val_current_file.setWordWrap(True)
        lbl_current = QLabel("Current File")
        lbl_current.setStyleSheet("color: #8EA3B6; font-size: 11px;")
        grid.addWidget(lbl_current, 2, 2)
        grid.addWidget(self.val_current_file, 3, 2)

        main_layout.addWidget(metrics_frame)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        self.btn_start = QPushButton("START SCAN")
        self.btn_start.setFixedHeight(34)
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self.start_scan)

        self.btn_cancel = QPushButton("CANCEL")
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.cancel_scan)

        self.btn_close = QPushButton("CLOSE")
        self.btn_close.setFixedHeight(34)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.accept)

        btn_layout.addWidget(self.btn_start)
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_close)
        main_layout.addLayout(btn_layout)

    def _apply_styling(self) -> None:
        # Extra rules only: the base sheet (and the user's colours/font scale)
        # comes from the application so every dialog follows the theme.
        self.setStyleSheet(
            """
            QFrame#metricsFrame {
                background-color: #0C1621;
                border: 1px solid #1E3448;
                border-radius: 7px;
            }
            """
        )

    def start_scan(self) -> None:
        if self.scanner and self.scanner.isRunning():
            return

        self.lbl_status.setText("Scanning...")
        self.lbl_status.setStyleSheet("color: #F1F3F5;")
        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_close.setEnabled(False)
        self.progress_bar.setValue(0)
        self._result_received = False

        self.scanner = GameAssetScanner(game_path=self.game_path, parent=self)
        self.scanner.progress_updated.connect(self._on_progress)
        self.scanner.scan_finished.connect(self._on_finished)
        self.scanner.scan_error.connect(self._on_error)
        # A cancelled scan does not emit scan_finished, so the dialog has to
        # learn from QThread itself that it is finally safe to disappear.
        self.scanner.finished.connect(self._on_thread_finished)
        self.scanner.start()

    def cancel_scan(self) -> None:
        if self.scanner and self.scanner.isRunning():
            self.lbl_status.setText("Cancelling scan...")
            self.lbl_status.setStyleSheet("color: #C9566B;")
            self.btn_cancel.setEnabled(False)
            self.scanner.cancel()

    def _on_progress(self, progress: AssetScanProgress) -> None:
        self.lbl_status.setText(f"Scanning... ({progress.status_text})")
        self.val_files.setText(f"{progress.files_scanned} / {progress.total_files}")
        self.val_assets.setText(f"{progress.assets_extracted}")
        self.val_units.setText(f"{progress.units_mapped}")
        self.val_heroes.setText(f"{progress.heroes_mapped}")
        self.val_errors.setText(f"{progress.errors}")
        self.val_current_file.setText(progress.current_file or "Processing...")

        if progress.total_files > 0:
            pct = int((progress.files_scanned / progress.total_files) * 100)
            self.progress_bar.setValue(min(100, max(0, pct)))

    def _on_finished(self, summary: dict) -> None:
        self._result_received = True
        if summary.get("cancelled"):
            self.lbl_status.setText("Scan cancelled by user.")
            self.lbl_status.setStyleSheet("color: #D2A95C;")
        else:
            self.lbl_status.setText(f"Scan complete: {summary.get('mappings_verified', 0)} verified units mapped.")
            self.lbl_status.setStyleSheet("color: #A7D4B0;")
            self.progress_bar.setValue(100)

        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.btn_close.setEnabled(True)
        self.scan_completed.emit(summary)

    def _on_error(self, err_msg: str) -> None:
        self._result_received = True
        self.lbl_status.setText(f"Scan encountered an error: {err_msg}")
        self.lbl_status.setStyleSheet("color: #C9566B;")
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.btn_close.setEnabled(True)

    def _on_thread_finished(self) -> None:
        # Only close automatically when the user asked to close during a scan;
        # a normal finish must leave the summary readable.
        if self._is_closing:
            self.close()
            return
        if not self._result_received:
            # cancel() suppresses scan_finished, and start_scan() had disabled
            # START/CANCEL/CLOSE.  Without this branch the dialog soft-locked:
            # the scan was gone, but no button could be pressed again.
            self.lbl_status.setText("Scan cancelled by user.")
            self.lbl_status.setStyleSheet("color: #D2A95C;")
            self.btn_start.setEnabled(True)
            self.btn_cancel.setEnabled(False)
            self.btn_close.setEnabled(True)

    def closeEvent(self, event) -> None:
        if self.scanner and self.scanner.isRunning():
            # Destroying the dialog (or the app) while its QThread still runs
            # aborts with "QThread: Destroyed while thread is still running".
            # Ask the scan to stop and keep the window until it is really gone.
            self._is_closing = True
            self.btn_start.setEnabled(False)
            self.btn_cancel.setEnabled(False)
            self.btn_close.setEnabled(False)
            self.lbl_status.setText("Останавливаю скан… окно закроется автоматически")
            self.lbl_status.setStyleSheet("color: #D2A95C;")
            self.scanner.cancel()
            event.ignore()
            return
        event.accept()
