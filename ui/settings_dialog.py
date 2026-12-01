"""Settings window: appearance, sidebar buttons, capture/board source, misc.

The dialog is deliberately separate from the dense DEBUG panel: it is opened on
demand (sidebar button, DEBUG link or Ctrl+,) and it edits the live config
instead of hiding features.  Everything it changes is applied immediately and
written to ``config.json``.
"""

from __future__ import annotations

import colorsys
import logging
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui.icons import apply_icon
from ui.theme import DEFAULT_HUE, THEME_PRESETS, hue_name, install_dark_titlebar

logger = logging.getLogger("Settings")

# Sidebar controls the user may hide.  Keys match
# ``MainWindow.TOGGLE_WIDGETS``; actions stay reachable in the Tools card below.
BUTTON_TOGGLES = [
    ("merge_mode", "Режим слияния", "Выпадающий список: ручной / F8 / авто-пилот"),
    ("merge", "Слияние (СЛИТЬ / АВТО)", "Кнопки F8 и авто-слияние F9"),
    ("summon", "Призыв (ПРИЗВАТЬ / авто)", "Кнопка F7 и переключатель авто-призыва"),
    ("abilities", "Способности (герой / заклинание)", "Переключатели авто-нажатия способностей"),
    ("autofarm", "Авто-фарм (цикл боёв)", "Переключатель авто-входа в бой, режим и лимит"),
    ("dataset", "DATASET", "Снимок кадра в датасет"),
    ("calibration", "CALIBRATION", "Открыть калибровку поля"),
    ("hud", "DEBUG HUD (OFF/COMPACT/FULL)", "Уровень разметки поверх превью"),
    ("frame", "FRAME", "Сохранить сырой кадр"),
    ("replay", "REPLAY", "Открыть повторы матчей"),
    ("scan", "SCAN", "Сканер ассетов игры"),
]

TOOLS = [
    ("Калибровка", "_open_calibration", "target"),
    ("Снимок в датасет", "_capture_dataset_snapshot", "map"),
    ("Сохранить сырой кадр", "_save_raw_frame", "record"),
    ("Повторы матчей", "_open_replay", "forward"),
    ("Сканер ассетов", "_open_asset_scanner", "network"),
    ("Выбрать окно игры", "_open_window_picker", "scan"),
    ("AUTOLABEL (офлайн-разметка)", "_open_autolabel", "settings"),
]

VISIBILITY_PRESETS = {
    "Минимум": {"merge_mode", "merge", "summon", "abilities", "autofarm", "dataset", "calibration", "hud", "frame", "replay", "scan"},
    "Стандарт": {"frame", "replay", "scan"},
    "Всё видно": set(),
}

TAB_APPEARANCE, TAB_BUTTONS, TAB_HOTKEYS, TAB_OVERLAY, TAB_SOURCE, TAB_MISC = range(6)


def _card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    """A glass card with a caption, matching the DEBUG panel sections."""
    frame = QFrame()
    frame.setProperty("class", "card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(10, 8, 10, 10)
    layout.setSpacing(6)
    label = QLabel(title)
    label.setStyleSheet("font-size: 11px; font-weight: 800; color: #DCE9F4; letter-spacing: 0.4px;")
    layout.addWidget(label)
    if subtitle:
        hint = QLabel(subtitle)
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 10px; color: #8EA3B6;")
        layout.addWidget(hint)
    return frame, layout


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("font-size: 10px; color: #8EA3B6;")
    return label


class SettingsDialog(QDialog):
    """Non-modal settings window bound to the live AssistantConfig."""

    _tg_test_done = pyqtSignal(bool, str)

    def __init__(self, main_window, parent: QWidget | None = None):
        super().__init__(parent or main_window)
        install_dark_titlebar(self)
        self.main = main_window
        self.config = main_window.config
        self.setWindowTitle("Настройки")
        self.setMinimumSize(720, 560)
        self.resize(820, 660)
        self.setModal(False)

        # Sliders are cheap to move but a full QSS rebuild is not: coalesce.
        self._appearance_timer = QTimer(self)
        self._appearance_timer.setSingleShot(True)
        self._appearance_timer.setInterval(90)
        self._appearance_timer.timeout.connect(self._apply_appearance)

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._refresh_live_status)
        self._tg_test_done.connect(self._on_tg_test_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("НАСТРОЙКИ")
        title.setStyleSheet("font-size: 14px; font-weight: 800; color: #E6EFF7;")
        header.addWidget(title)
        header.addStretch()
        self.btn_close = QPushButton("ГОТОВО")
        self.btn_close.setObjectName("btn_start")
        self.btn_close.clicked.connect(self._finish)
        header.addWidget(self.btn_close)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._scroll(self._build_appearance_tab()), "Внешний вид")
        self.tabs.addTab(self._scroll(self._build_buttons_tab()), "Кнопки")
        self.tabs.addTab(self._scroll(self._build_hotkeys_tab()), "Горячие клавиши")
        self.tabs.addTab(self._scroll(self._build_overlay_tab()), "Оверлей (ESP)")
        self.tabs.addTab(self._scroll(self._build_source_tab()), "Захват и доска")
        self.tabs.addTab(self._scroll(self._build_misc_tab()), "Прочее")
        root.addWidget(self.tabs, 1)

        self._sync_from_config()

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _scroll(content: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(content)
        return area

    def _call_main(self, method: str) -> None:
        fn = getattr(self.main, method, None)
        if not callable(fn):
            logger.warning("Settings: main window has no %s", method)
            return
        try:
            fn()
        except Exception:
            logger.exception("Settings action %s failed", method)

    def _persist(self) -> None:
        fn = getattr(self.main, "persist_settings", None)
        if callable(fn):
            try:
                fn()
            except Exception:
                logger.exception("Could not persist settings")
        else:
            try:
                self.config.save()
            except Exception:
                logger.exception("Could not persist settings")

    def open_tab(self, index: int) -> None:
        self.tabs.setCurrentIndex(max(0, min(index, self.tabs.count() - 1)))

    # -------------------------------------------------------------- appearance
    def _build_appearance_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card("ТЕМА", "Один ползунок оттенка перекрашивает всю программу. "
                                 "Зелёная START и красная STOP остаются на месте.")
        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        for index, (name, (hue, saturation, brightness)) in enumerate(THEME_PRESETS.items()):
            button = QPushButton(name)
            button.clicked.connect(
                lambda checked=False, h=hue, s=saturation, b=brightness: self._apply_preset(h, s, b)
            )
            preset_grid.addWidget(button, index // 3, index % 3)
        box.addLayout(preset_grid)
        layout.addWidget(card)

        card, box = _card("ЦВЕТА И РАЗМЕР")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        self.swatch = QLabel()
        self.swatch.setFixedSize(54, 18)
        self.swatch.setToolTip("Текущий акцент")
        grid.addWidget(QLabel("Акцент:"), 0, 0)
        self.slider_hue = QSlider(Qt.Orientation.Horizontal)
        self.slider_hue.setRange(0, 359)
        self.slider_hue.setToolTip("Оттенок акцента и всех цветных поверхностей")
        grid.addWidget(self.slider_hue, 0, 1)
        self.lbl_hue = QLabel(f"{DEFAULT_HUE}° · {hue_name(DEFAULT_HUE)}")
        self.lbl_hue.setMinimumWidth(120)
        grid.addWidget(self.lbl_hue, 0, 2)
        grid.addWidget(self.swatch, 0, 3)

        grid.addWidget(QLabel("Насыщенность:"), 1, 0)
        self.slider_sat = QSlider(Qt.Orientation.Horizontal)
        self.slider_sat.setRange(20, 160)
        grid.addWidget(self.slider_sat, 1, 1)
        self.lbl_sat = QLabel("100%")
        grid.addWidget(self.lbl_sat, 1, 2)

        grid.addWidget(QLabel("Яркость фона:"), 2, 0)
        self.slider_bright = QSlider(Qt.Orientation.Horizontal)
        self.slider_bright.setRange(60, 160)
        grid.addWidget(self.slider_bright, 2, 1)
        self.lbl_bright = QLabel("100%")
        grid.addWidget(self.lbl_bright, 2, 2)

        grid.addWidget(QLabel("Размер текста:"), 3, 0)
        self.slider_font = QSlider(Qt.Orientation.Horizontal)
        self.slider_font.setRange(80, 140)
        self.slider_font.setToolTip("Масштаб шрифтов интерфейса (не влияет на игру)")
        grid.addWidget(self.slider_font, 3, 1)
        self.lbl_font = QLabel("100%")
        grid.addWidget(self.lbl_font, 3, 2)

        grid.addWidget(QLabel("Плотность:"), 4, 0)
        self.combo_density = QComboBox()
        self.combo_density.addItem("Обычная", "normal")
        self.combo_density.addItem("Компактная (меньше отступов)", "compact")
        self.combo_density.setMaximumWidth(340)
        grid.addWidget(self.combo_density, 4, 1, 1, 2)
        box.addLayout(grid)

        row = QHBoxLayout()
        self.btn_reset_theme = QPushButton("Сбросить оформление")
        self.btn_reset_theme.clicked.connect(self._reset_appearance)
        row.addWidget(self.btn_reset_theme)
        row.addStretch()
        box.addLayout(row)
        layout.addWidget(card)

        card, box = _card("ФОН", "Видео-фон рисуется за панелями. Файл можно выбрать вручную.")
        self.chk_video_bg = QCheckBox("Видео-фон включён")
        self.chk_video_bg.toggled.connect(self._on_video_bg_toggled)
        box.addWidget(self.chk_video_bg)
        row = QHBoxLayout()
        self.lbl_video_path = QLabel("-")
        self.lbl_video_path.setStyleSheet("font-size: 10px; color: #8EA3B6;")
        self.lbl_video_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.lbl_video_path, 1)
        btn_pick = QPushButton("Выбрать файл…")
        btn_pick.clicked.connect(self._pick_video)
        row.addWidget(btn_pick)
        box.addLayout(row)
        layout.addWidget(card)
        layout.addStretch()

        self.slider_hue.valueChanged.connect(self._on_slider_moved)
        self.slider_sat.valueChanged.connect(self._on_slider_moved)
        self.slider_bright.valueChanged.connect(self._on_slider_moved)
        self.slider_font.valueChanged.connect(self._on_slider_moved)
        for slider in (self.slider_hue, self.slider_sat, self.slider_bright, self.slider_font):
            slider.sliderReleased.connect(self._commit_appearance)
        self.combo_density.currentIndexChanged.connect(self._commit_appearance)
        return page

    def _on_slider_moved(self) -> None:
        self._refresh_appearance_labels()
        self._appearance_timer.start()

    def _refresh_appearance_labels(self) -> None:
        hue = self.slider_hue.value()
        self.lbl_hue.setText(f"{hue}° · {hue_name(hue)}")
        self.lbl_sat.setText(f"{self.slider_sat.value()}%")
        self.lbl_bright.setText(f"{self.slider_bright.value()}%")
        self.lbl_font.setText(f"{self.slider_font.value()}%")
        r, g, b = colorsys.hls_to_rgb(hue / 360.0, 0.55, 0.72)
        self.swatch.setStyleSheet(
            f"background-color: #{int(r * 255):02X}{int(g * 255):02X}{int(b * 255):02X};"
            " border: 1px solid rgba(0, 0, 0, 80); border-radius: 4px;"
        )

    def _apply_preset(self, hue: int, saturation: float, brightness: float) -> None:
        self.slider_hue.setValue(int(hue))
        self.slider_sat.setValue(int(round(saturation * 100)))
        self.slider_bright.setValue(int(round(brightness * 100)))
        self._commit_appearance()

    def _reset_appearance(self) -> None:
        self.slider_hue.setValue(DEFAULT_HUE)
        self.slider_sat.setValue(100)
        self.slider_bright.setValue(100)
        self.slider_font.setValue(100)
        self.combo_density.setCurrentIndex(0)
        self._commit_appearance()

    def _commit_appearance(self) -> None:
        # A preset/reset changes sliders, which starts the 90 ms debounce, and
        # then commits immediately.  Without stopping the timer the whole
        # stylesheet (and every drop-shadow effect) was rebuilt a second time.
        self._appearance_timer.stop()
        self._apply_appearance()
        self._persist()

    def _apply_appearance(self) -> None:
        cfg = self.config
        cfg.ui_hue = int(self.slider_hue.value())
        cfg.ui_saturation = self.slider_sat.value() / 100.0
        cfg.ui_brightness = self.slider_bright.value() / 100.0
        cfg.ui_font_scale = self.slider_font.value() / 100.0
        cfg.ui_density = self.combo_density.currentData() or "normal"
        apply = getattr(self.main, "apply_appearance", None)
        if callable(apply):
            apply()

    def _on_video_bg_toggled(self, enabled: bool) -> None:
        toggle = getattr(self.main, "_toggle_video_background", None)
        if callable(toggle):
            toggle(bool(enabled))
        # "Включён" with no usable file dims the poster and persists a setting
        # that does nothing, so revert the checkbox and say why.
        if enabled and getattr(self.main, "video_bg", None) is None:
            if callable(toggle):
                toggle(False)
            self.chk_video_bg.blockSignals(True)
            self.chk_video_bg.setChecked(False)
            self.chk_video_bg.blockSignals(False)
            self.lbl_video_path.setText("видео не найдено — выберите файл")
        self._update_video_path()

    def _update_video_path(self) -> None:
        raw = str(getattr(self.config, "background_video_path", "") or "")
        path = Path(raw)
        if raw and not path.is_absolute():
            candidates = []
            base = getattr(self.config, "base_dir", None)
            if base:
                candidates.append(Path(base) / path)
            candidates.append(Path(__file__).resolve().parent.parent / path)
            candidates.append(Path(raw))
            for cand in candidates:
                if cand.is_file():
                    path = cand
                    break
            else:
                path = candidates[0]
        state = "включён" if bool(getattr(self.config, "background_video", False)) else "выключен"
        if path.is_file():
            self.lbl_video_path.setText(f"{path.name} · {state}")
            self.lbl_video_path.setToolTip(str(path))
        else:
            self.lbl_video_path.setText(f"файл не найден · {state}")
            self.lbl_video_path.setToolTip(str(path))

    def _pick_video(self) -> None:
        start = Path(self.config.base_dir) / "assets" / "video"
        path, _ = QFileDialog.getOpenFileName(
            self, "Видео-фон", str(start), "Видео (*.mp4 *.webm *.mov *.avi);;Все файлы (*)"
        )
        if not path:
            return
        self.config.background_video_path = path
        self._persist()
        # Rebuild the decoder with the new file instead of keeping the old one.
        reload_bg = getattr(self.main, "_reload_video_background", None)
        if callable(reload_bg):
            reload_bg()
        self._update_video_path()

    # ------------------------------------------------------------------ buttons
    def _build_buttons_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card(
            "ЧТО ПОКАЗЫВАТЬ НА ГЛАВНОЙ ПАНЕЛИ",
            "Сними галочку — кнопка уйдёт с левой панели, но останется доступной "
            "в «Инструментах» ниже. Горячие клавиши работают всегда.",
        )
        presets = QHBoxLayout()
        for name, hidden in VISIBILITY_PRESETS.items():
            button = QPushButton(name)
            button.clicked.connect(lambda checked=False, h=set(hidden): self._apply_visibility_preset(h))
            presets.addWidget(button)
        presets.addStretch()
        box.addLayout(presets)

        self.toggle_boxes: dict[str, QCheckBox] = {}
        for key, title, tip in BUTTON_TOGGLES:
            chk = QCheckBox(title)
            chk.setToolTip(tip)
            chk.toggled.connect(self._on_toggle_changed)
            self.toggle_boxes[key] = chk
            box.addWidget(chk)
        layout.addWidget(card)

        card, box = _card(
            "ИНСТРУМЕНТЫ",
            "Действия скрытых кнопок. Открываются поверх настроек.",
        )
        tools_grid = QGridLayout()
        tools_grid.setSpacing(6)
        for index, (title, method, icon) in enumerate(TOOLS):
            button = QPushButton(title)
            apply_icon(button, icon, 14)
            button.clicked.connect(lambda checked=False, m=method: self._call_main(m))
            tools_grid.addWidget(button, index // 2, index % 2)
        box.addLayout(tools_grid)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _apply_visibility_preset(self, hidden: set) -> None:
        for key, chk in self.toggle_boxes.items():
            chk.blockSignals(True)
            chk.setChecked(key not in hidden)
            chk.blockSignals(False)
        self.config.hidden_buttons = sorted(hidden)
        apply = getattr(self.main, "apply_button_visibility", None)
        if callable(apply):
            apply()
        self._persist()

    def _on_toggle_changed(self) -> None:
        hidden = [key for key, chk in self.toggle_boxes.items() if not chk.isChecked()]
        self.config.hidden_buttons = hidden
        apply = getattr(self.main, "apply_button_visibility", None)
        if callable(apply):
            apply()
        self._persist()

    # ------------------------------------------------------------------ hotkeys
    def _build_hotkeys_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card(
            "ГОРЯЧИЕ КЛАВИШИ",
            "Нажмите на поле и нажмите нужную клавишу на клавиатуре. "
            "Горячие клавиши работают как в окне ассистента, так и прямо во время игры в Rush Royale.",
        )

        grid = QGridLayout()
        grid.setSpacing(10)

        # Auto merge
        grid.addWidget(QLabel("Авто-режим (АВТО):"), 0, 0)
        self.key_auto_merge = QKeySequenceEdit()
        self.key_auto_merge.setMaximumWidth(220)
        self.key_auto_merge.keySequenceChanged.connect(self._on_hotkey_changed)
        grid.addWidget(self.key_auto_merge, 0, 1)
        grid.addWidget(_hint("Включает/выключает авто-слияние и призыв без лишних действий и без видеозахвата"), 0, 2)

        # Single merge
        grid.addWidget(QLabel("Одиночное слияние:"), 1, 0)
        self.key_single_merge = QKeySequenceEdit()
        self.key_single_merge.setMaximumWidth(220)
        self.key_single_merge.keySequenceChanged.connect(self._on_hotkey_changed)
        grid.addWidget(self.key_single_merge, 1, 1)
        grid.addWidget(_hint("Выполняет одно рекомендуемое ИИ слияние"), 1, 2)

        # Single summon
        grid.addWidget(QLabel("Одиночный призыв:"), 2, 0)
        self.key_single_summon = QKeySequenceEdit()
        self.key_single_summon.setMaximumWidth(220)
        self.key_single_summon.keySequenceChanged.connect(self._on_hotkey_changed)
        grid.addWidget(self.key_single_summon, 2, 1)
        grid.addWidget(_hint("Призывает одного юнита при наличии маны"), 2, 2)

        # Emergency stop
        grid.addWidget(QLabel("Экстренный стоп (Паника):"), 3, 0)
        self.key_emergency_stop = QKeySequenceEdit()
        self.key_emergency_stop.setMaximumWidth(220)
        self.key_emergency_stop.keySequenceChanged.connect(self._on_hotkey_changed)
        grid.addWidget(self.key_emergency_stop, 3, 1)
        grid.addWidget(_hint("Мгновенно останавливает авто-режим (клавиша ESC также всегда работает в игре)"), 3, 2)

        box.addLayout(grid)

        # Reset button
        row_btn = QHBoxLayout()
        row_btn.addStretch()
        btn_reset = QPushButton("Сбросить по умолчанию")
        btn_reset.clicked.connect(self._reset_hotkeys_default)
        row_btn.addWidget(btn_reset)
        box.addLayout(row_btn)

        layout.addWidget(card)
        layout.addStretch()
        return page

    def _on_hotkey_changed(self) -> None:
        auto_key = self.key_auto_merge.keySequence().toString() or "F9"
        merge_key = self.key_single_merge.keySequence().toString() or "F8"
        summon_key = self.key_single_summon.keySequence().toString() or "F7"
        emergency_key = self.key_emergency_stop.keySequence().toString() or "F10"

        self.config.hotkey_auto_merge = auto_key
        self.config.hotkey_single_merge = merge_key
        self.config.hotkey_single_summon = summon_key
        self.config.hotkey_emergency_stop = emergency_key

        self._call_main("update_hotkeys")
        self._persist()

    def _reset_hotkeys_default(self) -> None:
        self.config.hotkey_auto_merge = "F9"
        self.config.hotkey_single_merge = "F8"
        self.config.hotkey_single_summon = "F7"
        self.config.hotkey_emergency_stop = "F10"
        self._sync_hotkeys_from_config()
        self._call_main("update_hotkeys")
        self._persist()

    def _sync_hotkeys_from_config(self) -> None:
        cfg = self.config
        for widget, key_name in (
            (self.key_auto_merge, getattr(cfg, "hotkey_auto_merge", "F9") or "F9"),
            (self.key_single_merge, getattr(cfg, "hotkey_single_merge", "F8") or "F8"),
            (self.key_single_summon, getattr(cfg, "hotkey_single_summon", "F7") or "F7"),
            (self.key_emergency_stop, getattr(cfg, "hotkey_emergency_stop", "F10") or "F10"),
        ):
            widget.blockSignals(True)
            widget.setKeySequence(QKeySequence(key_name))
            widget.blockSignals(False)

    # ------------------------------------------------------------------ overlay
    def _build_overlay_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card(
            "ИГРОВОЙ ОВЕРЛЕЙ (ESP) ДЛЯ RUSH ROYALE",
            "Отображает рекомендации ИИ (стрелки слияний, подсветку клеток и защиту ДПС-пешек) "
            "прямо поверх игры. Оверлей на 100% прозрачен для кликов мыши и не снижает игровой FPS.",
        )
        self.chk_overlay_enabled = QCheckBox("Включить игровой оверлей (ESP) поверх Rush Royale")
        self.chk_overlay_enabled.toggled.connect(self._on_overlay_enabled_changed)
        box.addWidget(self.chk_overlay_enabled)

        row_hk = QHBoxLayout()
        row_hk.addWidget(QLabel("Клавиша быстрого скрытия/показа (ESP):"))
        self.key_overlay_toggle = QKeySequenceEdit()
        self.key_overlay_toggle.setMaximumWidth(160)
        self.key_overlay_toggle.keySequenceChanged.connect(self._on_overlay_hotkey_changed)
        row_hk.addWidget(self.key_overlay_toggle)
        row_hk.addWidget(_hint("Скрывает или возвращает оверлей прямо во время матча"))
        row_hk.addStretch()
        box.addLayout(row_hk)
        layout.addWidget(card)

        card2, box2 = _card(
            "ВИЗУАЛЬНЫЕ ЭЛЕМЕНТЫ",
            "Настройка подсказок и анимаций на игровом поле.",
        )
        self.chk_overlay_pulse = QCheckBox("Анимированный световой импульс (бегущий луч по стрелке слияния)")
        self.chk_overlay_pulse.toggled.connect(self._on_overlay_pulse_changed)
        box2.addWidget(self.chk_overlay_pulse)

        self.chk_overlay_keystone = QCheckBox("Золотая аура защиты сильных ДПС-пешек (>= 3 ранг)")
        self.chk_overlay_keystone.toggled.connect(self._on_overlay_keystone_changed)
        box2.addWidget(self.chk_overlay_keystone)

        self.chk_overlay_rank = QCheckBox("Индикатор будущего ранга на клетке слияния (R)")
        self.chk_overlay_rank.toggled.connect(self._on_overlay_rank_changed)
        box2.addWidget(self.chk_overlay_rank)

        self.chk_overlay_dps = QCheckBox("Показывать реальный урон пешек на клетках (DPS)")
        self.chk_overlay_dps.setToolTip("Минималистичный компактный индикатор текущего DPS в самом низу клетки")
        self.chk_overlay_dps.toggled.connect(self._on_overlay_dps_changed)
        box2.addWidget(self.chk_overlay_dps)

        self.chk_overlay_summon_counter = QCheckBox("Счётчик доступных призывов над кнопкой маны (+N)")
        self.chk_overlay_summon_counter.setToolTip("Аккуратный круглый бейдж над кнопкой призыва с числом готовых призывов")
        self.chk_overlay_summon_counter.toggled.connect(self._on_overlay_summon_counter_changed)
        box2.addWidget(self.chk_overlay_summon_counter)

        self.chk_overlay_dodge = QCheckBox("Помощник уклонения от боссов и дебаффов (Dodge Helper)")
        self.chk_overlay_dodge.setToolTip("Тревожная подсветка и стрелка слияния для спасения пешки, в которую целится босс")
        self.chk_overlay_dodge.toggled.connect(self._on_overlay_dodge_changed)
        box2.addWidget(self.chk_overlay_dodge)

        self.chk_overlay_stacks = QCheckBox("Счётчик стаков и зарядов (Меч, Утильщик)")
        self.chk_overlay_stacks.setToolTip("Микро-точки: синие сферы баффа Меча и прогресс поглощений Утильщика")
        self.chk_overlay_stacks.toggled.connect(self._on_overlay_stacks_changed)
        box2.addWidget(self.chk_overlay_stacks)

        self.chk_overlay_armor = QCheckBox("Показывать процент сломанной брони на боссах и пешках (Armor Shred)")
        self.chk_overlay_armor.setToolTip("Отображает % среза брони на боссе сверху экрана и точный срез/ослабление на пешках")
        self.chk_overlay_armor.toggled.connect(self._on_overlay_armor_changed)
        box2.addWidget(self.chk_overlay_armor)

        # Deck Archetype Strategy Preset
        row_arch = QHBoxLayout()
        row_arch.addWidget(QLabel("Стратегия колоды:"))
        self.combo_overlay_archetype = QComboBox()
        self.combo_overlay_archetype.addItem("Авто-определение", "AUTO")
        self.combo_overlay_archetype.addItem("Культист (Кресты)", "CULTIST")
        self.combo_overlay_archetype.addItem("Танцовщица (Сетка)", "BLADE_DANCER")
        self.combo_overlay_archetype.addItem("Инквизитор (1/4/7/9)", "INQUISITOR")
        self.combo_overlay_archetype.addItem("Монах (Линии)", "MONK")
        self.combo_overlay_archetype.addItem("ДХ (Сумма 40)", "DEMON_HUNTER")
        self.combo_overlay_archetype.addItem("Универсал", "GENERAL")
        self.combo_overlay_archetype.currentIndexChanged.connect(self._on_overlay_archetype_changed)
        row_arch.addWidget(self.combo_overlay_archetype, 1)
        box2.addLayout(row_arch)

        layout.addWidget(card2)

        card3, box3 = _card(
            "НАСТРОЙКА ВИДА",
            "Регулировка толщины линий и общей прозрачности оверлея.",
        )
        row_w = QHBoxLayout()
        row_w.addWidget(QLabel("Толщина линий:"))
        self.slider_overlay_width = QSlider(Qt.Orientation.Horizontal)
        self.slider_overlay_width.setRange(1, 8)
        self.slider_overlay_width.valueChanged.connect(self._on_overlay_width_changed)
        self.lbl_overlay_width = QLabel("3 px")
        self.lbl_overlay_width.setFixedWidth(40)
        row_w.addWidget(self.slider_overlay_width, 1)
        row_w.addWidget(self.lbl_overlay_width)
        box3.addLayout(row_w)

        row_o = QHBoxLayout()
        row_o.addWidget(QLabel("Прозрачность:"))
        self.slider_overlay_opacity = QSlider(Qt.Orientation.Horizontal)
        self.slider_overlay_opacity.setRange(20, 100)
        self.slider_overlay_opacity.valueChanged.connect(self._on_overlay_opacity_changed)
        self.lbl_overlay_opacity = QLabel("85%")
        self.lbl_overlay_opacity.setFixedWidth(40)
        row_o.addWidget(self.slider_overlay_opacity, 1)
        row_o.addWidget(self.lbl_overlay_opacity)
        box3.addLayout(row_o)

        layout.addWidget(card3)
        layout.addStretch()
        return page

    def _on_overlay_enabled_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_enabled = bool(checked)
        self._call_main("update_in_game_overlay")
        self._persist()

    def _on_overlay_hotkey_changed(self) -> None:
        key = self.key_overlay_toggle.keySequence().toString() or "F6"
        self.config.hotkey_toggle_overlay = key
        self._call_main("update_hotkeys")
        self._persist()

    def _on_overlay_pulse_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_animated_pulse = bool(checked)
        self._persist()

    def _on_overlay_keystone_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_keystone_aura = bool(checked)
        self._persist()

    def _on_overlay_rank_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_rank_preview = bool(checked)
        self._persist()

    def _on_overlay_dps_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_dps_enabled = bool(checked)
        self._persist()

    def _on_overlay_summon_counter_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_summon_counter = bool(checked)
        self._persist()

    def _on_overlay_dodge_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_dodge_helper = bool(checked)
        self._persist()

    def _on_overlay_stacks_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_stacks_enabled = bool(checked)
        self._persist()

    def _on_overlay_armor_changed(self, checked: bool) -> None:
        self.config.in_game_overlay_armor_shred = bool(checked)
        self._persist()

    def _on_overlay_archetype_changed(self, index: int) -> None:
        if hasattr(self, "combo_overlay_archetype"):
            val = str(self.combo_overlay_archetype.itemData(index) or "AUTO")
            self.config.deck_archetype = val
            self._call_main("update_deck_archetype", val)
            self._persist()

    def _on_overlay_width_changed(self, val: int) -> None:
        self.config.in_game_overlay_line_width = val
        self.lbl_overlay_width.setText(f"{val} px")
        self._persist()

    def _on_overlay_opacity_changed(self, val: int) -> None:
        self.config.in_game_overlay_opacity = val / 100.0
        self.lbl_overlay_opacity.setText(f"{val}%")
        self._persist()

    # ------------------------------------------------------------------- source
    def _build_source_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card("ЗАХВАТ ЭКРАНА", "Как читать кадры игры. AUTO подбирает лучший способ сам.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Режим захвата:"))
        self.combo_backend = QComboBox()
        self.combo_backend.addItem("AUTO (рекомендуется)", "AUTO")
        self.combo_backend.addItem("DXGI (высокий FPS)", "DXGI")
        self.combo_backend.addItem("PrintWindow (изоляция / стрим)", "PrintWindow")
        self.combo_backend.setMaximumWidth(340)
        self.combo_backend.currentIndexChanged.connect(self._on_backend_changed)
        row.addWidget(self.combo_backend, 1)
        box.addLayout(row)
        self.chk_video_disabled = QCheckBox("Отключить видеозахват экрана DXGI (максимальный FPS игры)")
        self.chk_video_disabled.setToolTip(
            "Полностью отключает видеозахват DXGI. Ассистент работает на 100% через память игры, "
            "освобождая видеокарту и шину памяти для максимального FPS в Rush Royale."
        )
        self.chk_video_disabled.toggled.connect(self._on_video_disabled_changed)
        box.addWidget(self.chk_video_disabled)

        box.addWidget(_hint("Смена режима применяется сразу. Если кадры пропали — верни AUTO."))
        layout.addWidget(card)

        card, box = _card(
            "ИСТОЧНИК ДОСКИ",
            "CV — юниты и ранги по скриншотам. Память — прямое чтение объектов WinRR.exe "
            "(точные юнит и ранг, но нужен запущенный процесс и ~20 с на подключение). "
            "Память заменяет только доску: мана, волна и датасет остаются на CV.",
        )
        row = QHBoxLayout()
        row.addWidget(QLabel("Источник:"))
        self.combo_board = QComboBox()
        self.combo_board.addItem("CV (устаревший fallback)", "CV")
        self.combo_board.addItem("Память (Direct Memory, WinRR.exe)", "MEMORY")
        self.combo_board.addItem("Авто (память)", "AUTO")
        self.combo_board.setMaximumWidth(340)
        self.combo_board.currentIndexChanged.connect(self._on_board_changed)
        row.addWidget(self.combo_board, 1)
        box.addLayout(row)
        self.lbl_live_status = QLabel("Память: выкл (CV)")
        self.lbl_live_status.setWordWrap(True)
        self.lbl_live_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #9FD0E8;")
        box.addWidget(self.lbl_live_status)
        layout.addWidget(card)

        card, box = _card(
            "TELEGRAM БОТ (УДАЛЁННЫЙ КОНТРОЛЬ)",
            "Уведомления о матчах, скриншоты и удалённое управление фармом с телефона. "
            "Если Chat ID пустой, он привяжется автоматически при первом сообщении боту.",
        )
        grid_tg = QGridLayout()
        grid_tg.setHorizontalSpacing(8)
        grid_tg.setVerticalSpacing(6)
        grid_tg.setColumnStretch(1, 1)

        grid_tg.addWidget(QLabel("Bot Token:"), 0, 0)
        tok_row = QHBoxLayout()
        tok_row.setContentsMargins(0, 0, 0, 0)
        self.edit_tg_token = QLineEdit()
        self.edit_tg_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_tg_token.setPlaceholderText("123456789:ABCdefGhIJKlmNoPQRstuVWXyz")
        self.edit_tg_token.textChanged.connect(self._on_tg_token_changed)
        self.edit_tg_token.editingFinished.connect(self._apply_telegram_settings)
        tok_row.addWidget(self.edit_tg_token, 1)
        self.btn_tg_show_token = QPushButton("Показать")
        self.btn_tg_show_token.setCheckable(True)
        self.btn_tg_show_token.toggled.connect(self._on_tg_show_token_toggled)
        tok_row.addWidget(self.btn_tg_show_token)
        grid_tg.addLayout(tok_row, 0, 1)

        grid_tg.addWidget(QLabel("Chat ID:"), 1, 0)
        self.edit_tg_chat = QLineEdit()
        self.edit_tg_chat.setPlaceholderText("Пусто = авто-привязка при первом сообщении")
        self.edit_tg_chat.textChanged.connect(self._on_tg_chat_changed)
        self.edit_tg_chat.editingFinished.connect(self._apply_telegram_settings)
        grid_tg.addWidget(self.edit_tg_chat, 1, 1)

        grid_tg.addWidget(QLabel("Прокси:"), 2, 0)
        self.edit_tg_proxy = QLineEdit()
        self.edit_tg_proxy.setPlaceholderText("Пусто = прямое / системный прокси (напр. http://127.0.0.1:9697)")
        self.edit_tg_proxy.textChanged.connect(self._on_tg_proxy_changed)
        self.edit_tg_proxy.editingFinished.connect(self._apply_telegram_settings)
        grid_tg.addWidget(self.edit_tg_proxy, 2, 1)

        box.addLayout(grid_tg)

        self.chk_tg_notify = QCheckBox("Уведомлять в Telegram о завершении каждого матча")
        self.chk_tg_notify.toggled.connect(self._on_tg_notify_changed)
        box.addWidget(self.chk_tg_notify)

        self.chk_tg_alerts = QCheckBox("Умные алерты (зависание фарма, вылет игры, падение FPS)")
        self.chk_tg_alerts.toggled.connect(self._on_tg_alerts_changed)
        box.addWidget(self.chk_tg_alerts)

        tg_actions = QHBoxLayout()
        self.btn_tg_apply = QPushButton("Применить / Перезапустить")
        self.btn_tg_apply.clicked.connect(lambda: self._apply_telegram_settings(force_restart=True))
        tg_actions.addWidget(self.btn_tg_apply)
        self.btn_tg_test = QPushButton("Проверить связь")
        self.btn_tg_test.clicked.connect(self._test_telegram_connection)
        tg_actions.addWidget(self.btn_tg_test)
        tg_actions.addStretch()
        box.addLayout(tg_actions)

        self.lbl_tg_status = QLabel("Telegram: не настроен")
        self.lbl_tg_status.setWordWrap(True)
        self.lbl_tg_status.setStyleSheet("font-size: 10px; color: #9FD0E8;")
        box.addWidget(self.lbl_tg_status)

        box.addWidget(
            _hint("Команды: /menu, /status, /screen, /report, /farm, /stop, /resume, /merge, /summon, /deck, /help")
        )
        layout.addWidget(card)

        card, box = _card("РАСПОЗНАВАНИЕ ЮНИТОВ", "Модель классификатора клеток.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Модель:"))
        self.combo_classifier = QComboBox()
        self.combo_classifier.addItem("unitcnn", "unitcnn")
        self.combo_classifier.addItem("mobilenet", "mobilenet")
        self.combo_classifier.setMaximumWidth(340)
        self.combo_classifier.currentIndexChanged.connect(self._on_classifier_changed)
        row.addWidget(self.combo_classifier, 1)
        box.addLayout(row)
        box.addWidget(_hint("Новая модель загрузится после перезапуска приложения."))
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _on_backend_changed(self) -> None:
        backend = self.combo_backend.currentData()
        setter = getattr(self.main, "set_capture_backend", None)
        if callable(setter) and backend:
            setter(backend)
        self._persist()

    def _on_video_disabled_changed(self, checked: bool) -> None:
        self.config.video_capture_disabled = bool(checked)
        self._persist()

    def _on_board_changed(self) -> None:
        mode = self.combo_board.currentData()
        setter = getattr(self.main, "set_board_source", None)
        if callable(setter) and mode:
            setter(mode)
        self._persist()
        self._refresh_live_status()

    def _on_classifier_changed(self) -> None:
        value = self.combo_classifier.currentData()
        if value:
            self.config.classifier_model = str(value)
        self._persist()

    def _on_tg_show_token_toggled(self, show: bool) -> None:
        self.edit_tg_token.setEchoMode(
            QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        )

    def _on_tg_token_changed(self, text: str) -> None:
        self.config.telegram_bot_token = text.strip()

    def _on_tg_chat_changed(self, text: str) -> None:
        self.config.telegram_chat_id = text.strip()

    def _on_tg_proxy_changed(self, text: str) -> None:
        self.config.telegram_proxy = text.strip()

    def _on_tg_notify_changed(self, checked: bool) -> None:
        self.config.telegram_notify_victories = bool(checked)
        self._persist()

    def _on_tg_alerts_changed(self, checked: bool) -> None:
        self.config.telegram_alerts_enabled = bool(checked)
        self._persist()

    def _apply_telegram_settings(self, force_restart: bool = False) -> None:
        token = self.edit_tg_token.text().strip()
        chat_id = self.edit_tg_chat.text().strip()
        proxy = self.edit_tg_proxy.text().strip()
        self.config.telegram_bot_token = token
        self.config.telegram_chat_id = chat_id
        self.config.telegram_proxy = proxy
        self.config.telegram_notify_victories = bool(self.chk_tg_notify.isChecked())
        if hasattr(self, "chk_tg_alerts"):
            self.config.telegram_alerts_enabled = bool(self.chk_tg_alerts.isChecked())
        self._persist()

        bot = getattr(self.main, "telegram_bot", None)
        if bot is not None:
            norm_proxy = bot._normalize_proxy(proxy) if hasattr(bot, "_normalize_proxy") else proxy
            transport_changed = (
                token != getattr(bot, "bot_token", "")
                or norm_proxy != getattr(bot, "proxy_url", "")
            )
            chat_changed = chat_id != getattr(bot, "chat_id", "")
            needs_start = bool(token) and not getattr(bot, "is_running", getattr(bot, "_running", False))
            if force_restart or transport_changed or needs_start:
                if hasattr(bot, "reconfigure"):
                    if force_restart and not transport_changed and getattr(bot, "is_running", False):
                        bot.stop()
                    bot.reconfigure(bot_token=token, chat_id=chat_id, proxy_url=proxy)
                else:
                    bot.bot_token = token
                    bot.chat_id = chat_id
                    bot.proxy_url = proxy
                    if bot.is_configured and not bot._running:
                        bot.start()
            elif chat_changed:
                if hasattr(bot, "reconfigure"):
                    bot.reconfigure(bot_token=token, chat_id=chat_id, proxy_url=proxy)
                else:
                    bot.chat_id = chat_id
        self._refresh_telegram_status()

    def _test_telegram_connection(self) -> None:
        self._apply_telegram_settings()
        bot = getattr(self.main, "telegram_bot", None)
        if bot is None or not getattr(bot, "is_configured", False):
            self.lbl_tg_status.setText("Telegram: сначала введите Bot Token от @BotFather")
            return
        self.btn_tg_test.setEnabled(False)
        self.lbl_tg_status.setText("Telegram: проверка подключения...")

        import threading

        def _worker() -> None:
            ok, info = bot.test_connection()
            self._tg_test_done.emit(ok, info)

        threading.Thread(target=_worker, daemon=True, name="TelegramConnTest").start()

    def _on_tg_test_finished(self, ok: bool, info: str) -> None:
        self.btn_tg_test.setEnabled(True)
        if ok:
            cid = self.config.telegram_chat_id or "авто-привязка"
            self.lbl_tg_status.setText(f"Telegram: подключение OK ({info}) · Chat ID: {cid}")
        else:
            self.lbl_tg_status.setText(f"Telegram: ошибка подключения ({info})")

    def _refresh_telegram_status(self) -> None:
        if not hasattr(self, "lbl_tg_status"):
            return
        cfg_chat = str(getattr(self.config, "telegram_chat_id", "") or "").strip()
        if hasattr(self, "edit_tg_chat") and not self.edit_tg_chat.hasFocus():
            if self.edit_tg_chat.text().strip() != cfg_chat:
                self.edit_tg_chat.blockSignals(True)
                self.edit_tg_chat.setText(cfg_chat)
                self.edit_tg_chat.blockSignals(False)

        bot = getattr(self.main, "telegram_bot", None)
        if not getattr(self.config, "telegram_bot_token", "").strip():
            self.lbl_tg_status.setText("Telegram: не настроен (укажите Bot Token)")
            return
        if bot is None:
            self.lbl_tg_status.setText("Telegram: сервис не инициализирован")
            return
        running = bool(getattr(bot, "is_running", getattr(bot, "_running", False)))
        err = getattr(bot, "last_error", "")
        uname = getattr(bot, "bot_username", "")
        name_part = f"@{uname} " if uname else ""
        if err:
            self.lbl_tg_status.setText(f"Telegram: {name_part}ошибка ({err})")
        elif running and cfg_chat:
            self.lbl_tg_status.setText(f"Telegram: активен {name_part}· Chat ID: {cfg_chat}")
        elif running:
            self.lbl_tg_status.setText(
                f"Telegram: активен {name_part}· напишите боту /start для авто-привязки Chat ID"
            )
        else:
            self.lbl_tg_status.setText("Telegram: остановлен")

    # --------------------------------------------------------------------- misc
    def _build_misc_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(8)

        card, box = _card("ЗАПИСЬ", "Параметры сохраняемых повторов.")
        self.chk_save_buffer = QCheckBox("Запись видеоповторов действий (Replay Buffer)")
        self.chk_save_buffer.setToolTip(
            "При выключении отключается запись видеоклипов каждого действия, "
            "что исключает спам в логах и экономит ресурсы процессора и диска."
        )
        self.chk_save_buffer.toggled.connect(self._on_save_buffer_changed)
        box.addWidget(self.chk_save_buffer)

        self.chk_replay_full = QCheckBox("Повторы в полном разрешении (рекомендуется)")
        self.chk_replay_full.setToolTip(
            "Полное разрешение даёт читаемые клетки в датасете. Выключение "
            "экономит диск, но клипы станут непригодны для разметки."
        )
        self.chk_replay_full.toggled.connect(self._on_replay_changed)
        box.addWidget(self.chk_replay_full)
        layout.addWidget(card)

        card, box = _card("СЛУЖЕБНОЕ")
        row = QHBoxLayout()
        btn_logs = QPushButton("Открыть логи")
        btn_logs.clicked.connect(lambda: self._open_folder(Path(self.config.base_dir) / "debug"))
        row.addWidget(btn_logs)
        btn_dataset = QPushButton("Открыть датасет")
        btn_dataset.clicked.connect(lambda: self._open_folder(Path(self.config.dataset_dir)))
        row.addWidget(btn_dataset)
        btn_config = QPushButton("Открыть папку конфига")
        btn_config.clicked.connect(lambda: self._open_folder(Path(self.config.base_dir)))
        row.addWidget(btn_config)
        box.addLayout(row)
        layout.addWidget(card)

        card, box = _card("СБРОС", "Возвращает оформление и набор кнопок к состоянию «как было».")
        btn_reset = QPushButton("Сбросить настройки интерфейса")
        btn_reset.clicked.connect(self._reset_all)
        box.addWidget(btn_reset)
        layout.addWidget(card)

        self.lbl_paths = QLabel("")
        self.lbl_paths.setWordWrap(True)
        self.lbl_paths.setStyleSheet("font-size: 10px; color: #8EA3B6;")
        self.lbl_paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.lbl_paths)
        layout.addStretch()
        return page

    def _open_folder(self, path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            import os

            os.startfile(str(path))  # noqa: S606 - Windows shell open
        except Exception:
            logger.exception("Could not open folder %s", path)

    def _on_save_buffer_changed(self, enabled: bool) -> None:
        self.config.save_rolling_buffer = bool(enabled)

    def _on_replay_changed(self, enabled: bool) -> None:
        self.config.replay_full_resolution = bool(enabled)
        self._persist()

    def _reset_all(self) -> None:
        self.config.ui_hue = DEFAULT_HUE
        self.config.ui_saturation = 1.0
        self.config.ui_brightness = 1.0
        self.config.ui_font_scale = 1.0
        self.config.ui_density = "normal"
        self.config.hidden_buttons = ["frame", "replay", "scan"]
        self._sync_from_config()
        apply = getattr(self.main, "apply_appearance", None)
        if callable(apply):
            apply()
        apply_buttons = getattr(self.main, "apply_button_visibility", None)
        if callable(apply_buttons):
            apply_buttons()
        self._persist()
        self._refresh_live_status()

    # -------------------------------------------------------------------- state
    def _sync_from_config(self) -> None:
        cfg = self.config
        widgets = (
            (self.slider_hue, int(getattr(cfg, "ui_hue", DEFAULT_HUE))),
            (self.slider_sat, int(round(float(getattr(cfg, "ui_saturation", 1.0)) * 100))),
            (self.slider_bright, int(round(float(getattr(cfg, "ui_brightness", 1.0)) * 100))),
            (self.slider_font, int(round(float(getattr(cfg, "ui_font_scale", 1.0)) * 100))),
        )
        for slider, value in widgets:
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
        self._refresh_appearance_labels()

        density = str(getattr(cfg, "ui_density", "normal"))
        index = self.combo_density.findData(density)
        self.combo_density.blockSignals(True)
        self.combo_density.setCurrentIndex(index if index >= 0 else 0)
        self.combo_density.blockSignals(False)

        self.chk_video_bg.blockSignals(True)
        self.chk_video_bg.setChecked(bool(getattr(cfg, "background_video", True)))
        self.chk_video_bg.blockSignals(False)
        self._update_video_path()

        hidden = set(getattr(cfg, "hidden_buttons", []) or [])
        for key, chk in self.toggle_boxes.items():
            chk.blockSignals(True)
            chk.setChecked(key not in hidden)
            chk.blockSignals(False)

        backend = getattr(cfg, "capture_backend", "AUTO")
        index = self.combo_backend.findData(backend)
        self.combo_backend.blockSignals(True)
        self.combo_backend.setCurrentIndex(index if index >= 0 else 0)
        self.combo_backend.blockSignals(False)

        board = getattr(cfg, "board_source", "CV")
        index = self.combo_board.findData(board)
        self.combo_board.blockSignals(True)
        self.combo_board.setCurrentIndex(index if index >= 0 else 0)
        self.combo_board.blockSignals(False)

        index = self.combo_classifier.findData(getattr(cfg, "classifier_model", "unitcnn"))
        self.combo_classifier.blockSignals(True)
        self.combo_classifier.setCurrentIndex(index if index >= 0 else 0)
        self.combo_classifier.blockSignals(False)

        if hasattr(self, "chk_save_buffer"):
            self.chk_save_buffer.blockSignals(True)
            self.chk_save_buffer.setChecked(bool(getattr(cfg, "save_rolling_buffer", False)))
            self.chk_save_buffer.blockSignals(False)

        self.chk_replay_full.blockSignals(True)
        self.chk_replay_full.setChecked(bool(getattr(cfg, "replay_full_resolution", True)))
        self.chk_replay_full.blockSignals(False)

        if hasattr(self, "chk_video_disabled"):
            self.chk_video_disabled.blockSignals(True)
            self.chk_video_disabled.setChecked(bool(getattr(cfg, "video_capture_disabled", False)))
            self.chk_video_disabled.blockSignals(False)

        # Sync Overlay (ESP) Tab
        if hasattr(self, "chk_overlay_enabled"):
            self.chk_overlay_enabled.blockSignals(True)
            self.chk_overlay_enabled.setChecked(bool(getattr(cfg, "in_game_overlay_enabled", True)))
            self.chk_overlay_enabled.blockSignals(False)

        if hasattr(self, "key_overlay_toggle"):
            self.key_overlay_toggle.blockSignals(True)
            self.key_overlay_toggle.setKeySequence(QKeySequence(getattr(cfg, "hotkey_toggle_overlay", "F6") or "F6"))
            self.key_overlay_toggle.blockSignals(False)

        if hasattr(self, "chk_overlay_pulse"):
            self.chk_overlay_pulse.blockSignals(True)
            self.chk_overlay_pulse.setChecked(bool(getattr(cfg, "in_game_overlay_animated_pulse", True)))
            self.chk_overlay_pulse.blockSignals(False)

        if hasattr(self, "chk_overlay_keystone"):
            self.chk_overlay_keystone.blockSignals(True)
            self.chk_overlay_keystone.setChecked(bool(getattr(cfg, "in_game_overlay_keystone_aura", True)))
            self.chk_overlay_keystone.blockSignals(False)

        if hasattr(self, "chk_overlay_rank"):
            self.chk_overlay_rank.blockSignals(True)
            self.chk_overlay_rank.setChecked(bool(getattr(cfg, "in_game_overlay_rank_preview", True)))
            self.chk_overlay_rank.blockSignals(False)

        if hasattr(self, "chk_overlay_dps"):
            self.chk_overlay_dps.blockSignals(True)
            self.chk_overlay_dps.setChecked(bool(getattr(cfg, "in_game_overlay_dps_enabled", True)))
            self.chk_overlay_dps.blockSignals(False)

        if hasattr(self, "chk_overlay_summon_counter"):
            self.chk_overlay_summon_counter.blockSignals(True)
            self.chk_overlay_summon_counter.setChecked(bool(getattr(cfg, "in_game_overlay_summon_counter", True)))
            self.chk_overlay_summon_counter.blockSignals(False)

        if hasattr(self, "chk_overlay_dodge"):
            self.chk_overlay_dodge.blockSignals(True)
            self.chk_overlay_dodge.setChecked(bool(getattr(cfg, "in_game_overlay_dodge_helper", True)))
            self.chk_overlay_dodge.blockSignals(False)

        if hasattr(self, "chk_overlay_stacks"):
            self.chk_overlay_stacks.blockSignals(True)
            self.chk_overlay_stacks.setChecked(bool(getattr(cfg, "in_game_overlay_stacks_enabled", True)))
            self.chk_overlay_stacks.blockSignals(False)

        if hasattr(self, "chk_overlay_armor"):
            self.chk_overlay_armor.blockSignals(True)
            self.chk_overlay_armor.setChecked(bool(getattr(cfg, "in_game_overlay_armor_shred", True)))
            self.chk_overlay_armor.blockSignals(False)

        if hasattr(self, "combo_overlay_archetype"):
            self.combo_overlay_archetype.blockSignals(True)
            cur_a = str(getattr(cfg, "deck_archetype", "AUTO") or "AUTO").upper()
            idx = self.combo_overlay_archetype.findData(cur_a)
            if idx >= 0:
                self.combo_overlay_archetype.setCurrentIndex(idx)
            self.combo_overlay_archetype.blockSignals(False)

        if hasattr(self, "slider_overlay_width"):
            w_val = int(getattr(cfg, "in_game_overlay_line_width", 3) or 3)
            self.slider_overlay_width.blockSignals(True)
            self.slider_overlay_width.setValue(w_val)
            self.slider_overlay_width.blockSignals(False)
            self.lbl_overlay_width.setText(f"{w_val} px")

        if hasattr(self, "slider_overlay_opacity"):
            o_val = int(round(float(getattr(cfg, "in_game_overlay_opacity", 0.85) or 0.85) * 100))
            self.slider_overlay_opacity.blockSignals(True)
            self.slider_overlay_opacity.setValue(o_val)
            self.slider_overlay_opacity.blockSignals(False)
            self.lbl_overlay_opacity.setText(f"{o_val}%")

        if hasattr(self, "edit_tg_token"):
            self.edit_tg_token.blockSignals(True)
            self.edit_tg_token.setText(str(getattr(cfg, "telegram_bot_token", "") or ""))
            self.edit_tg_token.blockSignals(False)

        if hasattr(self, "edit_tg_chat"):
            self.edit_tg_chat.blockSignals(True)
            self.edit_tg_chat.setText(str(getattr(cfg, "telegram_chat_id", "") or ""))
            self.edit_tg_chat.blockSignals(False)

        if hasattr(self, "edit_tg_proxy"):
            self.edit_tg_proxy.blockSignals(True)
            self.edit_tg_proxy.setText(str(getattr(cfg, "telegram_proxy", "") or ""))
            self.edit_tg_proxy.blockSignals(False)

        if hasattr(self, "chk_tg_notify"):
            self.chk_tg_notify.blockSignals(True)
            self.chk_tg_notify.setChecked(bool(getattr(cfg, "telegram_notify_victories", True)))
            self.chk_tg_notify.blockSignals(False)

        if hasattr(self, "chk_tg_alerts"):
            self.chk_tg_alerts.blockSignals(True)
            self.chk_tg_alerts.setChecked(bool(getattr(cfg, "telegram_alerts_enabled", True)))
            self.chk_tg_alerts.blockSignals(False)

        self._sync_hotkeys_from_config()

        self.lbl_paths.setText(
            f"Конфиг: {Path(cfg.base_dir) / 'config.json'}\n"
            f"Датасет: {cfg.dataset_dir}\n"
            f"Логи: {Path(cfg.base_dir) / 'debug'}"
        )
        self._refresh_live_status()
        self._refresh_telegram_status()

    def _refresh_live_status(self) -> None:
        if not self.isVisible():
            return
        text = "Память: выкл (CV)"
        recorder = getattr(self.main, "recorder", None)
        source = getattr(recorder, "board_source", None)
        if source is not None and hasattr(source, "status_text"):
            try:
                text = f"Память: {source.status_text()}"
            except Exception:
                text = "Память: нет статуса"
        if self.combo_board.currentData() == "CV":
            text = "Память: выключена (источник CV)"
        self.lbl_live_status.setText(text)
        self._refresh_telegram_status()

    # ------------------------------------------------------------------ events
    def _finish(self) -> None:
        if self._appearance_timer.isActive():
            self._appearance_timer.stop()
            self._apply_appearance()
        self._apply_telegram_settings()
        self._persist()
        self.accept()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_from_config()
        self._status_timer.start()

    def hideEvent(self, event) -> None:
        self._status_timer.stop()
        if self._appearance_timer.isActive():
            self._appearance_timer.stop()
            self._apply_appearance()
            self._persist()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        if self._appearance_timer.isActive():
            self._appearance_timer.stop()
            self._apply_appearance()
        self._status_timer.stop()
        self._apply_telegram_settings()
        self._persist()
        super().closeEvent(event)
