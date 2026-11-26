"""
AUTOLABEL review window.

The batch scanner (``tools/batch_autolabel.py``) proposes ``cell -> unit -> rank``
readings from recorded frames.  This dialog is the human gate: one crop at a
time, confirm / correct / reject.  Nothing lands in ``dataset/units`` without a
click here or an explicit ``batch_autolabel.py accept``.

Keys: Enter confirm, Del reject, Down next.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np
from PyQt6.QtCore import QEvent, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import AssistantConfig
from game.units import RUSSIAN_NAMES
from tools.batch_autolabel import (
    Candidate,
    RunSummary,
    accept_candidate,
    default_run_root,
    load_queue,
    queue_stats,
    reject_candidate,
    save_queue,
    scan,
)
from ui.theme import install_dark_titlebar
from ui.qt_image import bgr_to_qimage
from vision.calibration import CalibrationSystem
from vision.dataset_manager import read_image_safe

EXTRA_UNITS = [
    "Shaman", "Witch", "Clock", "ColdMage", "Priestess", "Inquisitor", "Dryad",
    "Harlequin", "Boreas", "Trapper", "Chemist", "Sword", "DemonHunter",
    "Cultist", "Monk", "Scrapper", "Mime", "BladeDancer", "KnightStatue",
]


class ScanWorker(QThread):
    """Runs the offline scan without freezing the review window."""

    progress = pyqtSignal(str, int, int)
    finished_ok = pyqtSignal(str)
    cancelled = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(
        self,
        config: AssistantConfig,
        stride: int = 4,
        min_conf: float = 0.70,
        max_per_cell: int = 20,
        include_clips: bool = False,
    ):
        super().__init__()
        self.config = config
        self.stride = stride
        self.min_conf = min_conf
        self.max_per_cell = max_per_cell
        self.include_clips = include_clips
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102 - QThread entrypoint
        try:
            run_dir, _summary = scan(
                self.config,
                stride=self.stride,
                min_confidence=self.min_conf,
                max_per_cell=self.max_per_cell,
                min_votes=2,
                newest=0,
                include_stills=True,
                include_clips=self.include_clips,
                progress=lambda message, staged, frames: self.progress.emit(message, staged, frames),
                should_stop=lambda: self._stop,
            )
            # scan() returns the partial run directory when should_stop fired.
            # Reporting that as a completed scan used to load a truncated queue
            # as if the pass had finished.
            if self._stop:
                self.cancelled.emit(str(run_dir))
            else:
                self.finished_ok.emit(str(run_dir))
        except Exception as exc:  # surfaced in the dialog, never swallowed
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AutoLabelDialog(QDialog):
    """Review queue for offline autolabel candidates."""

    def __init__(self, config: AssistantConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.config = config
        self.calib = CalibrationSystem(board_roi=config.calibration)
        self.run_dir: Optional[Path] = None
        self.summary: Optional[RunSummary] = None
        self.candidates: List[Candidate] = []
        self.worker: Optional[ScanWorker] = None
        self._is_closing = False
        self._key_sinks: List[QWidget] = []

        self.setWindowTitle("AUTOLABEL - офлайн-разметка записей (b4)")
        self.resize(980, 620)
        self._build_ui()
        self._install_shortcuts()
        self._refresh_runs()
        self._load_latest_run()

    # ------------------------------------------------------------------ ui

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        row_top = QHBoxLayout()
        row_top.addWidget(QLabel("Прогон:"))
        self.combo_runs = QComboBox()
        self.combo_runs.setMinimumWidth(320)
        self.combo_runs.currentIndexChanged.connect(self._on_run_selected)
        row_top.addWidget(self.combo_runs)

        self.btn_scan = QPushButton("СКАНИРОВАТЬ ЗАПИСИ")
        self.btn_scan.setStyleSheet(
            "background-color: #101A26; color: #C9D6E4; border: 1px solid #2E5A78; font-weight: 700;"
        )
        self.btn_scan.clicked.connect(self._start_scan)
        row_top.addWidget(self.btn_scan)

        self.chk_clips = QCheckBox("клипы 32px (мусор для датасета)")
        self.chk_clips.setToolTip(
            "Роллинг-буфер пишется в 278x480, клетка там ~32px. Стиллы full-res дают ~67px.\n"
            "Включай только если нужен объём, качество будет хуже."
        )
        row_top.addWidget(self.chk_clips)
        root.addLayout(row_top)

        self.lbl_status = QLabel("Выбери прогон или запусти сканирование.")
        self.lbl_status.setStyleSheet("color: #9FA7B3; font-size: 11px;")
        root.addWidget(self.lbl_status)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        left.setProperty("class", "glass-panel")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.addWidget(QLabel("Очередь подтверждения"))
        self.list_candidates = QListWidget()
        self.list_candidates.currentRowChanged.connect(self._on_selection_changed)
        left_layout.addWidget(self.list_candidates)
        splitter.addWidget(left)

        right = QFrame()
        right.setProperty("class", "glass-panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(6)

        self.lbl_image = QLabel("нет кадра")
        self.lbl_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_image.setMinimumSize(260, 260)
        self.lbl_image.setStyleSheet("background: #081018; border: 1px solid #303642; border-radius: 7px;")
        right_layout.addWidget(self.lbl_image, stretch=1)

        row_unit = QHBoxLayout()
        row_unit.addWidget(QLabel("Юнит:"))
        self.combo_unit = QComboBox()
        self.combo_unit.setEditable(True)
        names = list(RUSSIAN_NAMES.values()) + EXTRA_UNITS
        self.combo_unit.addItems(names)
        row_unit.addWidget(self.combo_unit, stretch=1)
        right_layout.addLayout(row_unit)

        row_rank = QHBoxLayout()
        row_rank.addWidget(QLabel("Ранг:"))
        self.spin_rank = QSpinBox()
        self.spin_rank.setRange(1, 7)
        row_rank.addWidget(self.spin_rank)
        row_rank.addStretch()
        right_layout.addLayout(row_rank)

        self.lbl_detail = QLabel("")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setStyleSheet("color: #9FA7B3; font-size: 11px;")
        right_layout.addWidget(self.lbl_detail)

        row_actions = QHBoxLayout()
        self.btn_confirm = QPushButton("ПОДТВЕРДИТЬ (Enter)")
        self.btn_confirm.setStyleSheet(
            "background-color: #12281A; color: #BFE6C4; border: 1px solid #2E7A46; font-weight: 700;"
        )
        self.btn_confirm.clicked.connect(self._confirm_current)
        self.btn_reject = QPushButton("ОТКЛОНИТЬ (Del)")
        self.btn_reject.setStyleSheet("background-color: #2A1414; color: #E6C4C4; border: 1px solid #7A2E2E;")
        self.btn_reject.clicked.connect(self._reject_current)
        row_actions.addWidget(self.btn_confirm)
        row_actions.addWidget(self.btn_reject)
        right_layout.addLayout(row_actions)

        self.btn_bulk = QPushButton("Принять все с уверенностью >= 95%")
        self.btn_bulk.clicked.connect(self._accept_high_confidence)
        right_layout.addWidget(self.btn_bulk)

        # Escape hatch, not a default: some users want the volume even at 32px.
        self.chk_lowres = QCheckBox("разрешить кропы меньше 44px (из клипов)")
        self.chk_lowres.toggled.connect(self._on_allow_lowres_toggled)
        right_layout.addWidget(self.chk_lowres)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, stretch=1)

        row_bottom = QHBoxLayout()
        self.lbl_counters = QLabel("")
        self.lbl_counters.setStyleSheet("color: #C9D6E4; font-size: 11px;")
        row_bottom.addWidget(self.lbl_counters, stretch=1)
        btn_close = QPushButton("ЗАКРЫТЬ")
        btn_close.clicked.connect(self.close)
        row_bottom.addWidget(btn_close)
        root.addLayout(row_bottom)

    def _install_shortcuts(self) -> None:
        # Keep Python references: a QShortcut created as a local gets collected
        # and the binding silently dies.
        #
        # One entry per key.  Registering both "Del" and "Delete" made the pair
        # ambiguous and Qt disabled *both* -- that is why Del did nothing at all.
        self._shortcuts = []
        for sequence, handler in (
            (QKeySequence("Return"), self._confirm_current),
            (QKeySequence("Enter"), self._confirm_current),
            (QKeySequence("Del"), self._reject_current),
        ):
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(handler)
            self._shortcuts.append(shortcut)

        # Widgets that swallow Delete before the window shortcut sees it: an
        # editable combo / spin box hands the key to its internal line edit.
        self._key_sinks = [self.list_candidates]
        for widget in (self.combo_unit, self.spin_rank):
            line_edit = widget.lineEdit()
            if line_edit is not None:
                self._key_sinks.append(line_edit)
        for widget in self._key_sinks:
            widget.installEventFilter(self)

    # No closeEvent: the dialog owns no application-wide filters.

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt signature
        """Delete/Return on the widgets that would otherwise eat the key."""
        if event.type() == QEvent.Type.KeyPress and obj in self._key_sinks:
            key = event.key()
            if key == Qt.Key.Key_Delete:
                self._reject_current()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and obj is self.list_candidates:
                self._confirm_current()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt signature
        """Fallback for when focus sits on a widget that eats the key first."""
        key = event.key()
        if key == Qt.Key.Key_Delete:
            self._reject_current()
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm_current()
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            row = self.list_candidates.currentRow()
            if row + 1 < self.list_candidates.count():
                self.list_candidates.setCurrentRow(row + 1)
                event.accept()
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------------- run load

    def _refresh_runs(self) -> None:
        self.combo_runs.blockSignals(True)
        self.combo_runs.clear()
        root = default_run_root(self.config)
        if root.is_dir():
            for run_dir in sorted(root.iterdir(), reverse=True):
                if (run_dir / "queue.json").is_file():
                    self.combo_runs.addItem(run_dir.name, str(run_dir))
        self.combo_runs.blockSignals(False)

    def _load_latest_run(self) -> None:
        if self.combo_runs.count():
            self.combo_runs.setCurrentIndex(0)
            self._load_run(Path(self.combo_runs.currentData()))
        else:
            self.lbl_status.setText("Прогонов нет. Нажми СКАНИРОВАТЬ ЗАПИСИ.")

    def _on_run_selected(self, index: int) -> None:
        if index < 0:
            return
        self._load_run(Path(self.combo_runs.itemData(index)))

    def _load_run(self, run_dir: Path) -> None:
        try:
            self.summary, self.candidates = load_queue(run_dir)
        except Exception as exc:
            self.lbl_status.setText(f"Не удалось прочитать очередь: {exc}")
            return
        self.run_dir = run_dir
        self._rebuild_list()

    # ---------------------------------------------------------------- queue

    def _pending_indexes(self) -> List[int]:
        # Best first: the queue is a review job, not a log.
        return sorted(
            (i for i, c in enumerate(self.candidates) if c.status == "pending"),
            key=lambda i: -self.candidates[i].confidence,
        )

    def _rebuild_list(self, select_row: int = 0) -> None:
        pending = self._pending_indexes()
        self.list_candidates.blockSignals(True)
        self.list_candidates.clear()
        for index in pending:
            candidate = self.candidates[index]
            item = QListWidgetItem(
                f"{candidate.cell}  {candidate.unit}  r{candidate.rank}  {candidate.confidence * 100:.0f}%"
            )
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.list_candidates.addItem(item)
        self.list_candidates.blockSignals(False)

        if self.summary is not None:
            stats = queue_stats(self.run_dir) if self.run_dir else {}
            self.lbl_status.setText(
                f"{self.run_dir.name if self.run_dir else ''} | кадров {self.summary.frames_scanned} | "
                f"дубликатов отсеяно {self.summary.skipped_duplicate} | "
                f"без ранга {self.summary.skipped_no_rank}"
            )
            self.lbl_counters.setText(
                f"в очереди {len(pending)} из {len(self.candidates)} | "
                f"принято {(stats.get('per_status') or {}).get('accepted', 0)} | "
                f"отклонено {(stats.get('per_status') or {}).get('rejected', 0)}"
            )

        if pending:
            self.list_candidates.setCurrentRow(min(select_row, len(pending) - 1))
            self._on_selection_changed(self.list_candidates.currentRow())
        else:
            self.lbl_image.setText("очередь пуста")
            self.lbl_image.setPixmap(QPixmap())
            self._set_actions_enabled(False)

    def _set_actions_enabled(self, enabled: bool) -> None:
        for widget in (self.btn_confirm, self.btn_reject, self.combo_unit, self.spin_rank, self.btn_bulk):
            widget.setEnabled(enabled)

    def _current_candidate(self) -> Optional[Candidate]:
        item = self.list_candidates.currentItem()
        if item is None or self.run_dir is None:
            return None
        index = item.data(Qt.ItemDataRole.UserRole)
        if index is None or not (0 <= index < len(self.candidates)):
            return None
        return self.candidates[index]

    def _on_selection_changed(self, row: int) -> None:
        candidate = self._current_candidate()
        if candidate is None or self.run_dir is None:
            self._set_actions_enabled(False)
            return

        self._set_actions_enabled(True)
        image = read_image_safe(self.run_dir / candidate.image)
        size_text = ""
        if image is None or image.size == 0:
            self.lbl_image.setText("кроп не читается")
        else:
            height, width = image.shape[:2]
            size_text = f" | кроп {width}x{height} px"
            # The cell on its own is ambiguous ("is that a Shaman under rank-up
            # VFX or a Witch?").  Show the same cell boxed inside the source
            # frame so the surrounding board decides it.
            context = self._context_view(candidate)
            self._show_image(context if context is not None else image)

        self._select_unit(candidate.unit)
        self.spin_rank.setValue(max(1, min(7, candidate.rank or 1)))
        flags = []
        if candidate.note == "off_deck":
            flags.append("ВНЕ КОЛОДЫ")
        if candidate.low_res:
            flags.append("НИЗКОЕ РАЗРЕШЕНИЕ - кроп из клипа, подтверждение закрыто")
        self.lbl_detail.setText(
            f"{candidate.cell} | {candidate.match_id} | клип {candidate.clip} | кадр {candidate.frame}{size_text}\n"
            f"unit conf {candidate.confidence:.2f} | rank conf {candidate.rank_confidence:.2f}"
            + ("\n" + " | ".join(flags) if flags else "")
        )
        # A 32px clip crop would teach the detector the JPEG smear, not the unit.
        allow_lowres = self.chk_lowres.isChecked()
        self.btn_confirm.setEnabled(allow_lowres or not candidate.low_res)
        self.btn_confirm.setToolTip(
            "Кроп меньше 44px. Галка «разрешить кропы меньше 44px» снимет блок." if candidate.low_res else ""
        )

    def _context_view(self, candidate: Candidate) -> Optional[np.ndarray]:
        """Source frame cropped around the cell, with the cell boxed. None on failure."""
        if not candidate.source_file or not candidate.bbox:
            return None
        frame = read_image_safe(candidate.source_file)
        if frame is None or frame.size == 0:
            return None

        height, width = frame.shape[:2]
        x, y, w, h = (int(v) for v in candidate.bbox)
        pad_x, pad_y = int(w * 1.2), int(h * 0.9)
        x0 = max(0, x - pad_x)
        y0 = max(0, y - pad_y)
        x1 = min(width, x + w + pad_x)
        y1 = min(height, y + h + pad_y)
        view = frame[y0:y1, x0:x1].copy()
        if view.size == 0:
            return None
        cv2.rectangle(view, (x - x0, y - y0), (x - x0 + w, y - y0 + h), (0, 230, 255), 2)
        return view

    def _show_image(self, image: np.ndarray) -> None:
        qimg = bgr_to_qimage(image)
        if qimg is None or qimg.isNull():
            self.lbl_image.setText("кроп не читается")
            return
        pixmap = QPixmap.fromImage(qimg)
        if pixmap.isNull():
            self.lbl_image.setText("кроп не читается")
            return
        # Nearest-neighbour on purpose: the crop is ~60x90 px, and smoothing it
        # to 400 px invented detail that was never in the pixels.
        self.lbl_image.setPixmap(
            pixmap.scaled(
                max(200, self.lbl_image.width() - 16),
                max(200, self.lbl_image.height() - 16),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        )

    def _select_unit(self, slug: str) -> None:
        wanted = [RUSSIAN_NAMES.get(slug, ""), slug]
        for name in wanted:
            if not name:
                continue
            index = self.combo_unit.findText(name, Qt.MatchFlag.MatchFixedString)
            if index >= 0:
                self.combo_unit.setCurrentIndex(index)
                return
        self.combo_unit.setEditText(slug)

    # --------------------------------------------------------------- actions

    def _on_allow_lowres_toggled(self, checked: bool) -> None:
        candidate = self._current_candidate()
        if candidate is not None:
            self.btn_confirm.setEnabled(checked or not candidate.low_res)

    def _confirm_current(self) -> None:
        # The Return shortcut used to fire even with the button disabled, which
        # is where the "баг вылетает" modal came from.
        if not self.btn_confirm.isEnabled():
            return
        candidate = self._current_candidate()
        if candidate is None or self.run_dir is None:
            return
        row = self.list_candidates.currentRow()
        unit_text = self.combo_unit.currentText().strip()
        if not unit_text:
            QMessageBox.warning(self, "AUTOLABEL", "Укажи юнита перед подтверждением.")
            return
        if accept_candidate(
            self.run_dir,
            candidate,
            self.config,
            unit_override=unit_text,
            rank_override=self.spin_rank.value(),
            confirmed_by="user",
            force_low_res=self.chk_lowres.isChecked(),
        ) is None:
            QMessageBox.warning(
                self,
                "AUTOLABEL",
                "Кроп не записан: меньше 44px (клип вместо стилла) или файл пропал.\n"
                "Отсканируй заново без галки «клипы».",
            )
            return
        save_queue(self.run_dir, self.summary, self.candidates)
        self._rebuild_list(select_row=row)

    def _reject_current(self) -> None:
        candidate = self._current_candidate()
        if candidate is None or self.run_dir is None:
            return
        row = self.list_candidates.currentRow()
        reject_candidate(candidate)
        save_queue(self.run_dir, self.summary, self.candidates)
        self._rebuild_list(select_row=row)

    def _accept_high_confidence(self) -> None:
        if self.run_dir is None:
            return
        accepted = 0
        skipped_low_res = 0
        include_low = self.chk_lowres.isChecked()
        for candidate in self.candidates:
            if candidate.status != "pending" or candidate.confidence < 0.95:
                continue
            if candidate.low_res and not include_low:
                skipped_low_res += 1
                continue
            if accept_candidate(
                self.run_dir, candidate, self.config, confirmed_by="threshold", force_low_res=include_low
            ):
                accepted += 1
        save_queue(self.run_dir, self.summary, self.candidates)
        self._rebuild_list()
        message = f"Принято без правок: {accepted}"
        if skipped_low_res:
            message += f"\nПропущено низкого разрешения: {skipped_low_res}"
        QMessageBox.information(self, "AUTOLABEL", message)

    # ------------------------------------------------------------------ scan

    def _start_scan(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            # The button keeps saying "СТОП" until the worker really returns;
            # renaming it to "СКАНИРОВАТЬ" here made the next click silently
            # re-stop a scan that was still running.
            self.worker.stop()
            self.btn_scan.setEnabled(False)
            self.btn_scan.setText("ОСТАНОВКА…")
            self.lbl_status.setText("Останавливаю скан…")
            return
        self.worker = ScanWorker(
            self.config,
            stride=4,
            min_conf=float(getattr(self.config, "confidence_threshold", 0.70)),
            max_per_cell=20,
            include_clips=self.chk_clips.isChecked(),
        )
        self.worker.progress.connect(self._on_scan_progress)
        self.worker.finished_ok.connect(self._on_scan_done)
        self.worker.cancelled.connect(self._on_scan_cancelled)
        self.worker.failed.connect(self._on_scan_failed)
        # A cancelled scan does not emit finished_ok; QThread.finished is the
        # only reliable point at which the worker is really gone.
        self.worker.finished.connect(self._on_thread_finished)
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("ОСТАНОВИТЬ")
        self.lbl_status.setText("Сканирование записей...")
        self.worker.start()

    def _on_scan_progress(self, message: str, staged: int, frames: int = 0) -> None:
        self.lbl_status.setText(f"кадров {frames} | в очереди {staged} | {message}")

    def _on_scan_done(self, run_dir: str) -> None:
        self.btn_scan.setText("СКАНИРОВАТЬ ЗАПИСИ")
        self._refresh_runs()
        index = self.combo_runs.findData(run_dir)
        if index >= 0:
            self.combo_runs.setCurrentIndex(index)
        self._load_run(Path(run_dir))
        pending = len(self._pending_indexes())
        if pending:
            self.lbl_status.setText(f"Сканирование готово: в очереди {pending}")
        else:
            self.lbl_status.setText(
                "Сканирование готово, но кандидатов 0: в записях нет стиллов "
                "act_*_before/after.jpg. Включи «клипы 32px», чтобы взять кадры из буфера."
            )

    def _on_scan_failed(self, message: str) -> None:
        self.btn_scan.setText("СКАНИРОВАТЬ ЗАПИСИ")
        self.lbl_status.setText(f"Ошибка: {message}")
        QMessageBox.critical(self, "AUTOLABEL", message)

    def _on_scan_cancelled(self, run_dir: str) -> None:
        """A stop request is not a finished scan: keep the partial run unloaded."""
        self.lbl_status.setText("Скан остановлен — частичная очередь не загружена")

    def _on_thread_finished(self) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("СКАНИРОВАТЬ ЗАПИСИ")
        if self._is_closing:
            self.close()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt signature
        if self.worker is not None and self.worker.isRunning():
            # Never block the GUI thread waiting for a disk-bound scan, and
            # never let the dialog die while its QThread still runs.
            self._is_closing = True
            self.worker.stop()
            self.btn_scan.setEnabled(False)
            self.btn_scan.setText("ОСТАНОВКА…")
            self.lbl_status.setText("Останавливаю скан… окно закроется автоматически")
            event.ignore()
            return
        super().closeEvent(event)
