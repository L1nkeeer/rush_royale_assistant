"""
Unit Labeling Dialog: allows manual tagging and template registration of real unit crops.
"""

from __future__ import annotations

import logging
from typing import Optional

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ui.qt_image import bgr_to_qimage
from game.units import RUSSIAN_NAMES
from vision.dataset_manager import DatasetManager
from ui.theme import install_dark_titlebar

logger = logging.getLogger("LabelingDialog")

STANDARD_UNITS = [
    "DemonHunter",
    "Inquisitor",
    "Dryad",
    "Harlequin",
    "Chemist",
    "Sword",
    "Trapper",
    "Witch",
    "Boreas",
    "Clock",
    "Mime",
    "Scrapper",
    "Statue",
    "Shaman",
    "ColdMage",
    "Priestess",
]


class LabelingDialog(QDialog):
    def __init__(
        self,
        cell_crop: np.ndarray,
        dataset_manager: DatasetManager,
        cell_label: str = "A1",
        parent: Optional[QDialog] = None,
    ):
        super().__init__(parent)
        install_dark_titlebar(self)
        self.crop = cell_crop
        self.dataset_manager = dataset_manager
        self.cell_label = cell_label
        self.provenance = {}
        self.setWindowTitle(f"Label Unit Crop - Cell {cell_label}")
        self.resize(320, 360)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)

        lbl_info = QLabel(f"Tag unknown unit from Cell {self.cell_label}:")
        layout.addWidget(lbl_info)

        # Image preview
        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setFixedSize(140, 140)
        self.img_label.setStyleSheet("background: #081018; border: 1px solid #303642; border-radius: 7px;")

        if self.crop is not None and self.crop.size > 0:
            qimg = bgr_to_qimage(self.crop)
            if qimg is not None and not qimg.isNull():
                self.img_label.setPixmap(
                    QPixmap.fromImage(qimg).scaled(
                        130, 130, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                    )
                )

        layout.addWidget(self.img_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # Unit Selection Dropdown or Custom Text
        layout.addWidget(QLabel("Select Unit Name:"))
        self.combo = QComboBox()
        self.combo.addItems(list(RUSSIAN_NAMES.values()) + STANDARD_UNITS)
        self.combo.setEditable(True)
        layout.addWidget(self.combo)

        # Buttons
        btn_box = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save & Train")
        btn_save.setStyleSheet("background-color: #101A26; color: #C9D6E4; border: 1px solid #2E5A78; font-weight: 700;")
        btn_save.clicked.connect(self._save_label)

        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_save)
        layout.addLayout(btn_box)

    def _save_label(self) -> None:
        # A disabled-looking save used to be a silent no-op: empty name or an
        # empty crop closed nothing and wrote nothing, with no explanation.
        unit_name = self.combo.currentText().strip()
        if not unit_name:
            QMessageBox.warning(self, "Label Unit", "Укажи имя юнита перед сохранением.")
            self.combo.setFocus()
            return
        if self.crop is None or self.crop.size == 0:
            QMessageBox.warning(self, "Label Unit", "Кроп пустой — сохранять нечего.")
            return
        try:
            self.dataset_manager.label_unit_crop(self.crop, unit_name, self.provenance)
        except Exception as exc:
            logger.error("Failed to save unit template for %s: %s", unit_name, exc, exc_info=True)
            QMessageBox.critical(
                self,
                "Label Unit",
                f"Не удалось сохранить шаблон «{unit_name}»:\n{exc}",
            )
            return
        self.accept()
