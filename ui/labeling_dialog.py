"""
Unit Labeling Dialog: allows manual tagging and template registration of real unit crops.
"""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ui.theme import DARK_STYLESHEET
from game.units import RUSSIAN_NAMES, unit_slug
from vision.dataset_manager import DatasetManager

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
        self.crop = cell_crop
        self.dataset_manager = dataset_manager
        self.cell_label = cell_label
        self.provenance = {}
        self.setWindowTitle(f"Label Unit Crop - Cell {cell_label}")
        self.setStyleSheet(DARK_STYLESHEET)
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
            rgb = cv2.cvtColor(self.crop, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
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
        unit_name = self.combo.currentText().strip()
        if unit_name and self.crop is not None and self.crop.size > 0:
            self.dataset_manager.label_unit_crop(self.crop, unit_name, self.provenance)
            self.accept()
