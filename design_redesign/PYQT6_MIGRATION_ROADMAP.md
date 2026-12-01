# Дорожная карта переноса редизайна в PyQt6 (PYQT6_MIGRATION_ROADMAP)

> **Проект:** Rush Royale AI Assistant (`C:\Users\bykir\OneDrive\Desktop\rush_royale_assistant`)  
> **Стек:** Python 3.12+ · PyQt6 · Windows 10/11 (DWM, Win32 `WM_NCHITTEST`, `WDA_EXCLUDEFROMCAPTURE`)  
> **Ограничение этапа:** данный документ является инженерным планом миграции. Существующий код приложения на текущем этапе **не изменялся**.

---

## 1. Аудит текущего технического долга UI

По результатам статического аудита всех `19` модулей `ui/*.py`, `ui/styles/cosmic.qss` и `app/config.py`:

| Файл | Строк | Локальных `setStyleSheet(` | `QGraphicsDropShadowEffect` | Ключевые архитектурные проблемы |
|---|---:|---:|---:|---|
| `ui/main_window.py` | 5 502 | **47** | **4** *(применяется к 22 кнопкам + 6 пилюлям = 28 виджетам)* | Монолит 5.5K строк; инлайн-цвета в `_apply_accent_styles`, `_auto_merge_stylesheet`, `_add_metric_tile`, `_add_info_row`, `lbl_target_chip`, `lbl_rec_status`; 28 drop-shadow эффектов с `blurRadius=12` перегружают рендер; правая панель `210–245 px` обрезает текст |
| `ui/calibration_dialog.py` | 1 041 | **24** | 0 | Хардкод `#0C1621`/`#1E3448`/`#151920` на каждой карточке ROI и `QDoubleSpinBox`; игнорирует перекрашивание темы; 95% текста на EN |
| `ui/asset_scanner_dialog.py` | 288 | **22** | 0 | Локальный `QFrame#metricsFrame` и 15+ инлайн-стилей на `QLabel`; 100% EN-строки |
| `ui/settings_dialog.py` | 1 311 | **9** | 0 | `_card()` и `_hint()` задают локальные цвета текста `#DCE9F4`/`#8EA3B6`; верхние вкладки вместо левой навигации `196 px` |
| `ui/autolabel_dialog.py` | 639 | **7** | 0 | Инлайн-стили кнопок `btn_scan`, `btn_confirm`, `btn_reject` и `lbl_image` |
| `ui/mini_hud_widget.py` | 225 | **5** | 0 | Собственный автономный QSS `#miniHudPill` и динамический `setStyleSheet` на `lbl_danger` и `btn_farm` при каждом тике |
| `ui/replay_view.py` | 329 | **4** | 0 | Локальные стили заголовков; 100% EN-интерфейс |
| `ui/window_picker_dialog.py` | 137 | **4** | 0 | Инлайн-стили `btn_refresh`, `btn_bind`, хардкод фиолетового `#71558E` в Python; 100% EN |
| `ui/debug_overlay.py` | 172 | **3** | 0 | Устаревший оверлей с локальными инлайн-стилями и EN-строками |
| `ui/game_preview_widget.py` | 1 180 | **2** | 0 | `set_external_background()` переключает `setStyleSheet("background-color: transparent...")` (покрыто тестом `test_video_background.py:69`!) |
| `ui/labeling_dialog.py` | 131 | **2** | 0 | Инлайн-стили превью и кнопки сохранения; EN-строки |
| `ui/window_controls.py` | 46 | **1** | 0 | Хардкод цветов ховера (`#8E2F3C`, `rgba(38,62,84,200)`) в `paintEvent` без чтения `Theme.*` |
| `ui/theme.py` + `ui/styles/cosmic.qss` | 1 001 + 401 | 0 | 0 | **3 конфликтующих пасса** в `DARK_STYLESHEET` (строки 16–479 → «monochrome pass» 480–530 → «accent pass» 532–625) + 4-й пасс из `cosmic.qss` (401 строка). Итого ~1 026 строк взаимоперезаписывающего QSS |
| `ui/toggle_switch.py` | 86 | 0 | 0 | Хардкод бирюзовых цветов (`#5FD8F5`, `#155C7A`, `#0F1D2A`) в `paintEvent` — не реагирует на смену `Theme.ACCENT` |
| `ui/in_game_overlay.py` | 1 152 | 0 | 0 | Читает цвета из констант модуля (`_MERGE_PALETTE`, `#00E5FF`); смешанные EN/RU чипы (`HERO READY`, `MP`, `OPP:`, `MAX`, `R2..R7`) |
| **ИТОГО** | **12 699** | **130** | **4 вызова (28 виджетов)** | |

---

## 2. PyQt6-ограничения и инженерные правила реализации

Перенос из дизайн-системы (`DESIGN_SYSTEM.md`) и прототипа (`prototype.html`) в PyQt6 обязан учитывать платформенные ограничения Qt Widgets:

1. **Никакого `backdrop-filter: blur(...)`:** Qt QSS не поддерживает размытие подложки.
   - В базовом режиме (видео-фон выключен, по умолчанию) используются **непрозрачные твёрдые слои** 4 уровней (`#0C0C0E` → `#131416` → `#1A1B1F` → `#232529`) + hairline-граница `1px solid` (`#212329` / `#2E323B` / `#424854`).
   - При включённом видео-фоне (`config.background_video == True`) — переключение на плотный полупрозрачный альфа-канал `rgba(19, 20, 22, 224)` (`~0.88`) и `rgba(26, 27, 31, 230)` (`~0.90`) с усиленной границей `rgba(255, 255, 255, 26)` поверх `VideoBackground` (`dim = 0.55`).
2. **Никаких CSS `box-shadow` и `QGraphicsDropShadowEffect` на кнопках/пилюлях:**
   - QSS не поддерживает `box-shadow`.
   - `QGraphicsDropShadowEffect` в Qt принудительно растеризует виджет через offscreen-кэш на CPU, ломает субпиксельное сглаживание шрифтов на HiDPI и тормозит `apply_appearance()`.
   - Глубина и состояния передаются исключительно через 4-уровневую светлоту поверхностей, чёткие `1px` границы, контрастную заливку hover/pressed и `2px` акцентный фокус-контур (`:focus`).
   - **Исключение:** `MiniHudWidget` и всплывающие окна используют аппаратное скругление Windows 11 DWM (`DWMWA_WINDOW_CORNER_PREFERENCE = 2`, уже есть в `apply_dark_titlebar`) и `1px solid #424854`.
3. **Разделение QSS vs `QPainter`:**
   - **QSS (единый скомпилированный лист из токенов):** все стандартные виджеты (`QFrame`, `QPushButton`, `QLabel`, `QComboBox`, `QSpinBox`, `QLineEdit`, `QSlider`, `QTabWidget`, `QTableWidget`, `QListWidget`, `QProgressBar`, `QScrollBar`, `QToolTip`). Динамические состояния (например, `metricState="unknown"`, `dangerLevel="high"`, `pillActive="true"`, `variant="primary"`) реализуются через **динамические QSS-свойства** (`widget.setProperty("variant", "danger")` + `unpolish/polish` только при реальном изменении значения!), а не через `widget.setStyleSheet(...)`.
   - **`QPainter` (читает актуальный словарь `Theme.*`):** `ToggleSwitch`, `WindowControlButton`, `GamePreviewWidget`, `InGameTacticalOverlay`, `StaticBackdrop`, `VideoBackground`.
4. **Масштабирование DPI (`100% / 125% / 150%`) и `ui_font_scale` (`0.80–1.40`):**
   - PyQt6 по умолчанию включает Per-Monitor DPI Awareness V2 — логические пиксели Qt автоматически масштабируются на 125% и 150%.
   - В `GamePreviewWidget`, `InGameTacticalOverlay`, `ToggleSwitch`, `WindowControlButton` всегда использовать `devicePixelRatioF()` при создании кэшированных `QPixmap` (уже соблюдено в `_new_layer()`, проверить при рефакторинге).
   - Убрать жёсткие `setFixedWidth()`/`setFixedHeight()` на текстовых кнопках и строках — использовать `setMinimumHeight()` и `QSizePolicy.Policy.MinimumExpanding`, чтобы при `150% DPI` + `font_scale=1.4` текст никогда не обрезался.
   - Шрифт цифр: для KPI-плиток, таймера, FPS и таблиц задавать `QFont` с `Segoe UI Variable` / `Segoe UI` (и `Cascadia Mono` / `Consolas` для числовых колонок и горячих клавиш `kbd`).
5. **Адаптивный ресайз `1000×650` … `2560×1440`:**
   - Минимальный размер `MainWindow` остаётся `1000×650` (`setMinimumSize(1000, 650)`).
   - На ширине `1000–1179 px`: левый сайдбар `260 px`, правая панель `296 px` (в `FULL_DASHBOARD` превью получает `~432 px`), шапка переключается в компактные подписи (`_header_compact = w < 1180`).
   - На `1280×800` (базовый): сайдбар `288 px`, центр `~660 px`, правая панель `320 px` (`min=296`, `max=360`).
   - На `1920×1080` и `2560×1440`: сайдбар и правая панель удерживают комфортные ограничения (`288–310 px` и `320–360 px`), а всё дополнительное пространство отдаётся центру `GamePreviewWidget` (`stretch=1`).
6. **Производительность `apply_appearance()`:**
   - Сейчас `self.setStyleSheet(sheet)` + `app.setStyleSheet(sheet)` + 22× `QGraphicsDropShadowEffect` + `_apply_accent_styles()` выполняется за ~400 мс.
   - После удаления `QGraphicsDropShadowEffect`, сокращения QSS с ~1 026 до ~350 чистых строк и отказа от дублирования `self.setStyleSheet` (достаточно одного `app.setStyleSheet(sheet)` + точечного `update()` на кастомных painter-виджетах) время перестройки темы сократится в **3–5 раз** (до `< 80–120 мс`), делая ползунок Hue плавным в реальном времени.

---

## 3. Пошаговая дорожная карта миграции (7 фаз)

Рекомендуется выполнять миграцию **небольшими изолированными PR/коммитами по фазам**, запуская `pytest` после каждой фазы.

### Фаза 1. Движок токенов и единый QSS (`ui/theme.py`, `ui/styles/theme_base.qss`, `app/config.py`)
**Цель:** заменить 3 конфликтующих пасса в `DARK_STYLESHEET` + `cosmic.qss` единым генератором из 3-уровневых токенов (`DESIGN_SYSTEM.md`).

1. Создать `ui/styles/theme_base.qss` с шаблоном плейсхолдеров (`{{bg_canvas}}`, `{{bg_surface}}`, `{{bg_elevated}}`, `{{bg_interactive}}`, `{{border_subtle}}`, `{{border_default}}`, `{{border_strong}}`, `{{text_primary}}`, `{{text_secondary}}`, `{{text_muted}}`, `{{accent_solid}}`, `{{accent_hover}}`, `{{accent_text}}`, `{{accent_subtle}}`, `{{accent_border}}`, `{{text_on_accent}}`, фиксированные семантические токены `success/warning/danger/info`).
2. В `ui/theme.py`:
   - Ввести функцию `compute_tokens(hue, saturation, brightness, video_bg=False) -> dict[str, str]` с автоматическим **WCAG AA guard** (проверка контрастности `≥ 4.55:1` для `--text-on-accent` и `≥ 5.0:1` для `--accent-text` на `--bg-elevated`).
   - Обновить `DEFAULT_HUE = 226` (Индиго) и `THEME_PRESETS` на 5 канонических пресетов (`Индиго (по умолчанию)`, `Графит`, `Изумруд`, `Янтарь`, `Аметист`).
   - В `app/config.py` расширить миграцию legacy-значений: `LEGACY_UI_HUES = {197, 270}` → при загрузке старого `config.json` без ручного выбора аккуратно переводить на `DEFAULT_HUE = 226` (или оставить явную миграцию `197 -> 226`, согласовав с `test_legacy_stock_hue_is_migrated_but_a_choice_is_kept`).
   - Сохранить публичный API `ui/theme.py`: `DARK_STYLESHEET`, `DEFAULT_HUE`, `THEME_PRESETS`, `BASE_PALETTE`, `Theme`, `build_stylesheet(...)`, `apply_theme(...)`, `hue_name(...)`, `is_stock_theme(...)`, `install_dark_titlebar(...)`, `apply_dark_titlebar(...)`.
   - Реализовать `COMPACT_QSS` на базе сетки 4px (`padding` карточек `10→6px`, кнопок `6px 10px→3px 8px`, `min-height: 16px` — сохраняет контракт `test_compact_density_appends_tight_metrics`).
   - Поддержать параметр `video_bg: bool = False` в `build_stylesheet()` для полупрозрачных поверхностей `rgba(19, 20, 22, 224)` без blur.
   - Постепенно вывести `ui/styles/cosmic.qss` из конкатенации (оставив только `theme_base.qss` как единственный источник правды).
3. **Проверка после Фазы 1:** `pytest tests/test_ui_customization.py -k "theme or retint or font_scale or compact or hue or stock"` — все unit-тесты темы зелёные (с обновлёнными эталонными hex нового пресета Индиго).

---

### Фаза 2. Кастомные painter-виджеты (`ui/toggle_switch.py`, `ui/window_controls.py`, `ui/icons.py`)
**Цель:** заставить все саморисованные контролы читать `Theme.*` и использовать новые 20 иконок.

1. **`ui/toggle_switch.py`:**
   - Заменить захардкоженные `#5FD8F5` / `#155C7A` / `#0F1D2A` на чтение `Theme.ACCENT`, `Theme.BG_INTERACTIVE`, `Theme.BORDER_STRONG`, `Theme.TEXT_PRIMARY`, `Theme.TEXT_DISABLED`.
   - Убрать неоновое свечение вокруг трека (строки 62–64: `QPen(QColor(46, 156, 201, 90), 4.0)`), заменив чистым плоским треком с плавной анимацией бегунка `140 мс`.
   - Добавить поддержку фокуса с клавиатуры (`Qt.FocusPolicy.TabFocus` + акцентная обводка при `hasFocus()`).
2. **`ui/window_controls.py`:**
   - Удалить `self.setStyleSheet(...)` (перенести в общий QSS по классу `window-ctrl`).
   - В `paintEvent` брать цвета ховера/иконок из `Theme.*` (`danger_solid` `#B83242` для кнопки закрытия, `bg_interactive_hover` для свернуть/развернуть).
3. **`ui/icons.py`:**
   - Сохранить `ICON_DIR`, `ui_icon(name)`, `apply_icon(button, name, size)` без изменения сигнатур (`test_ui_icons.py` остаётся 100% зелёным без правок!).
   - Добавить опциональный helper `tinted_icon(name: str, color_hex: str, size: int = 16) -> Optional[QIcon]` (кэшируемый `QPainter.CompositionMode_SourceIn`), чтобы все 20 иконок (включая ранее неиспользованные `alert, boss, energy, link, mana, shield, wave`) идеально попадали в цвет текста/семантики текущей темы.

---

### Фаза 3. Удаление 130 локальных `setStyleSheet` и всех `QGraphicsDropShadowEffect`
**Цель:** полностью перевести стилизацию на QSS-селекторы (`objectName` и динамические свойства `variant`, `role`, `state`).

1. **Удалить `QGraphicsDropShadowEffect` (4 места в `ui/main_window.py`):**
   - Удалить метод `_apply_button_glow()` (`main_window.py:1410–1439`) и его вызовы в `_apply_ui_icons()` (`1363`) и `apply_appearance()` (`4952`).
   - В `_set_pill_active()` (`main_window.py:3534–3550`) удалить создание `QGraphicsDropShadowEffect` на 6 пилюлях статуса — оставить только переключение свойства `class` (`state-pill-active` / `state-pill-inactive`).
   - Удалить импорт `QGraphicsDropShadowEffect` из `main_window.py:54`.
2. **Удалить 47 локальных `setStyleSheet()` в `ui/main_window.py`:**
   - `_apply_accent_styles()` и `_auto_merge_stylesheet()` заменить на QSS-правила для `#btn_single_merge`, `#btn_single_summon`, `#btn_auto_merge[active="true"]` и `widget.setProperty("active", is_active)` + `repolish(widget)`.
   - `lbl_target_chip`, `lbl_rec_status`, `lbl_rec_errors`, `lbl_ai_match`, `lbl_locked` перевести на свойства `severity="idle|recording|paused|warning|danger|success"`.
   - Заголовки карточек, подписи строк (`_add_info_row`), заголовки плиток (`_add_metric_tile`), сплэш закрытия (`_shutdown_splash`) и `size_grip` перевести на QSS-классы (`card-title`, `row-key`, `row-value`, `metric-title`, `splash-card`).
   - Создать единый helper `repolish(widget)` в `ui/theme.py`, вызывающий `unpolish/polish` только если значение свойства реально изменилось (защита от 60 FPS re-polish).
3. **Исключение, требующее аккуратности:**
   - `GamePreviewWidget.set_external_background(enabled)` (`ui/game_preview_widget.py:354`): тест `tests/test_video_background.py:69,72` буквально проверяет `assert "transparent" in widget.styleSheet()`. Оставить эти 2 строки до синхронного обновления теста (или обновлять тест в той же задаче).

---

### Фаза 4. Рефакторинг `ui/main_window.py` (декомпозиция 5 502 строк + IA + локализация)
**Цель:** привести главное окно к архитектуре `IA_AND_SCREENS.md`, устранить перегрузку левого сайдбара, расширить правую панель и русифицировать 100% строк.

1. **Декомпозиция монолита (без ломки публичных атрибутов `MainWindow`):**
   - Вынести построение UI-зон в чистые модули-сборщики (или миксины / подвиджеты), сохранив **все ссылки на виджеты прямо на `self`** (`self.btn_start`, `self.left_sidebar`, `self.right_panel`, `self.floating_game_view_bar`, `self.lbl_wave`…`self.table_unit_inspect`), чтобы ни один внешний caller или тест не сломался:
     - `ui/widgets/top_header.py` — верхняя панель `44 px` (бренд, сводный статус-чип с поповером 6 этапов пайплайна, кнопка «Окно игры», сегментный переключатель `Дашборд / Компакт / Только игра`, `Мини-HUD`, `WindowControlButton`).
     - `ui/widgets/left_sidebar.py` — левый сайдбар (`260–288 px`):
       - **Зона 1 (Запись и сессия):** компактный блок `Старт / Пауза / Стоп` + строка состояния матча.
       - **Зона 2 (Статус матча — 6 основных плиток в 2×3 + сворачиваемый блок «Соперник и детали»):** Волна, Мана, Поле, Угроза, DPS, Герой; Точность/Таймер и Мана/Герой врага в компактной строке или раскрываемом блоке (исключает скролл на 800 px по высоте!).
       - **Зона 3 (Автоматизация — единый блок с чёткой иерархией):** селектор «Режим слияния» + «Колода», пара кнопок `Слить [F8]` / `Авто [F9]`, `Призвать [F7]` + 3 компактных `ToggleSwitch` (`Авто-призыв`, `Авто-навык героя`, `Авто-заклинание`), сворачиваемый блок «Авто-фарм».
       - **Зона 4 (Инструменты и Настройки):** `Калибровка` / `Датасет`, скрытые по умолчанию `Кадр / Повторы / Ассеты`, сегмент «Сетка: Выкл / Кратко / Подробно», прибитая к низу кнопка `Настройки`.
       - Сохранить словари `self._toggle_widgets` (все 11 ключей `hidden_buttons`) и `self._toggle_rows`!
     - `ui/widgets/right_panel.py` — правая панель (`min=296 px`, `default=320 px`, `max=360 px`) с 3 вкладками:
       - `ИИ`: крупная карточка «Лучший ход ИИ» (ход + бейдж уверенности + блок «Почему» + список альтернатив) и карточка «Оценка хода игрока».
       - `Матч`: карточка «Запись», «Сводка матча», кнопки «Открыть повторы» и «Обучить ИИ по матчам», лента «Последние действия».
       - `Отладка`: кнопка «Настройки захвата», компактная сетка FPS/задержки, «Источник захвата», «Инспектор клеток» (таблица 5 видимых колонок с комфортными ширинами при `320 px`).
2. **Обновление пропорций `QSplitter`:**
   - В `_apply_ui_mode(UIMode.FULL_DASHBOARD)`: фиксировать комфортные стартовые доли `[288, total - 608, 320]` (а при `total < 1180`: `[260, total - 556, 296]`), не допуская сужения правой панели до старых `210 px`.
3. **100% русификация:** применить все строки из `LOCALIZATION_GLOSSARY.md` (разделы 2–7, 13).

---

### Фаза 5. Рефакторинг `ui/settings_dialog.py` и `ui/mini_hud_widget.py`
**Цель:** перевести Настройки на современную двухколоночную навигацию (`196 px` + контент) и полностью очистить `MiniHudWidget` от инлайн-QSS.

1. **`ui/settings_dialog.py`:**
   - Размер `860×640` (`min 760×560`), левая боковая навигация `196 px` (`QListWidget` с 6 пунктами: `Внешний вид`, `Кнопки`, `Горячие клавиши`, `Оверлей (ESP)`, `Захват и доска`, `Прочее`) + `QStackedWidget` справа + фиксированный футер `52 px` с кнопкой `Готово`.
   - **Сохранение обратной совместимости с тестами:** предоставить легковесный адаптер `self.tabs` (методы `.count()`, `.tabText(i)`, `.setCurrentIndex(i)`, `.currentIndex()`) поверх навигации + `QStackedWidget`, чтобы `test_ui_customization.py:350–358` и `open_tab(TAB_*)` работали без поломок!
   - Удалить все 9 локальных `setStyleSheet()` (кроме динамического цвета `self.swatch` или перенести `swatch` на `QPainter` мини-виджет).
   - Перевести все подписи, тултипы и статусы на единый RU (`LOCALIZATION_GLOSSARY.md`, раздел 11).
   - Убедиться, что все атрибуты, проверяемые тестами (`slider_hue`, `slider_sat`, `slider_bright`, `slider_font`, `combo_density`, `chk_video_bg`, `toggle_boxes`, `combo_backend`, `combo_board`, `combo_classifier`, `edit_tg_token`, `edit_tg_chat`, `edit_tg_proxy`, `chk_tg_notify`, `chk_tg_alerts`, `btn_tg_apply`, `btn_tg_test`, `chk_overlay_*`, `slider_overlay_*`), сохранены с теми же именами.
2. **`ui/mini_hud_widget.py`:**
   - Высота `38 px`, скругление `10 px`, убрать 5 инлайн-`setStyleSheet` — стилизовать через `#miniHudPill` в общем QSS + динамические свойства `dangerLevel="low|mid|high"` на `lbl_danger` и `farmActive="true|false"` на `btn_farm`.
   - Сохранить все 4 сигнала (`toggle_farm_requested`, `show_main_requested`, `closed_by_user`, `position_changed`), `WDA_EXCLUDEFROMCAPTURE` и перетаскивание мышью.
   - Обновить подписи (`В: 7/15`, `Угр: 82%`, `DPS: 3.4M/с`, `Ход: …`, `Фарм: вкл/выкл`, `Окно`, `×`).

---

### Фаза 6. Рефакторинг 6 диалогов (`calibration`, `replay`, `window_picker`, `autolabel`, `asset_scanner`, `labeling`)
**Цель:** удалить оставшиеся `61` локальный `setStyleSheet`, привести диалоги к единой дизайн-системе и 100% русскому языку.

| Диалог | Что убрать | Что внедрить | Сохранённые контракты |
|---|---|---|---|
| `calibration_dialog.py` | 24 `setStyleSheet`, EN-заголовки, хардкод `#0C1621`/`#151920` | Классы `card`, `badge-ok`/`badge-err`, единый `QDoubleSpinBox` из QSS; 100% RU; русские подписи ROI на превью | `CalibrationDialogManager` singleton, `calib_saved` сигнал, `combo_calib_profiles`, `spin_bx..spin_eh`, `_on_apply_profile_clicked` |
| `replay_view.py` | 4 `setStyleSheet`, EN-строки и ASCII-разделители `====` | Чистая шапка + структурированная карточка деталей (табличный вид или HTML с токенами `Theme.*`), 100% RU | `ReplayWindowManager` singleton, `timeline_list`, `details_view`, `clip_slider` |
| `window_picker_dialog.py` | 4 `setStyleSheet`, хардкод `#71558E` | Подсветка строки `WinRR.exe` через `QColor(Theme.ACCENT_TEXT)`, класс `btn-primary` для «Привязать окно», 100% RU | `selected_hwnd`, `selected_window_info`, `refresh_windows()` |
| `autolabel_dialog.py` | 7 `setStyleSheet`, смешение EN/RU, «мусор»/«кроп» | Классы `btn-success` / `btn-danger` / `preview-frame`, 100% RU | `ScanWorker`, горячие клавиши `Return/Enter/Del/Down`, `_key_sinks` |
| `asset_scanner_dialog.py` | 22 `setStyleSheet`, EN-статусы | 6 плиток `metric-tile` из общего QSS, 100% RU | `scan_completed` сигнал, `btn_start`, `btn_cancel`, `btn_close`, `lbl_status`, `_on_thread_finished` |
| `labeling_dialog.py` | 2 `setStyleSheet`, EN-строки | Класс `preview-frame`, `btn-primary`, 100% RU | `combo`, `provenance`, `_save_label()` с валидацией |

---

### Фаза 7. Обновление `ui/in_game_overlay.py`, `ui/game_preview_widget.py` и `ui/debug_overlay.py`
**Цель:** унифицировать палитру `QPainter`-слоёв с `Theme.*`, повысить читаемость ESP на ярком игровом фоне и русифицировать все чипы.

1. **`ui/in_game_overlay.py`:**
   - Стандартная стрелка слияния читает `Theme.ACCENT_TEXT` (по умолчанию `#6A87E7`) с тёмной обводкой-подложкой `rgba(12, 12, 14, 210)` (`line_w + 3`) — так стрелка читаема и на светлых, и на тёмных участках поля без грязного неонового ореола.
   - Специальные типы слияний сохраняют чёткое цветовое кодирование: Дриада `#10B981`, Арлекин `#A855F7`, Утильщик `#EC4899`, Шаман `#F59E0B`.
   - Подложки всех ESP-чипов унифицировать на `rgba(12, 12, 14, 224)` (`0.88`) + `1px` чёткая рамка.
   - Русифицировать чипы: `MAX` → `МАКС`, `АПГРЕЙД` → `УЛУЧШИТЬ`, `R2..R7` → `Р2..Р7`, `MP`/`OPP:`/`READY`/`{cd}s` → `Мана`/`Враг:`/`ГОТОВ`/`{cd} с`, `HERO READY` → `ГЕРОЙ ГОТОВ`, `СРЕЗ БРОНИ БОССА` → `Срез брони босса`.
   - Сохранить все 8 флагов `in_game_overlay_*`, click-through `WS_EX_TRANSPARENT`, `WDA_EXCLUDEFROMCAPTURE` и таймеры `_geom_timer` / `_anim_timer`.
2. **`ui/game_preview_widget.py`:**
   - Заменить константы `_C_CANVAS`/`_C_CHIP_BG`/`_C_CHIP_BORDER` на чтение из `Theme.*` (с кэш-ключом по `Theme.BG` / `Theme.ACCENT`, чтобы кэш чипов инвалидировался при смене темы!).
   - Русифицировать бейдж записи (`ЗАПИСЬ` / `ПАУЗА`), статус-чип, плейсхолдер (`Трансляция Rush Royale\nОжидание окна игры…`), теги `Р{rank}/У{upg}` и `UNIT_SHORT_NAMES`.
3. **`ui/debug_overlay.py`:**
   - Удалить 3 локальных `setStyleSheet` (перевести на классы из общего QSS) и русифицировать строки (`Слияния`, `Улучш.`, `Угроза`, `Поле`, `Пешка`, `Ранг`, `Ур.`, `Точн.`).

---

## 4. Реестр критических `objectName`, сигналов и слотов (не ломать!)

При рефакторинге **строго сохранить** следующие имена объектов, атрибутов и сигналов, от которых зависят QSS-правила, контроллеры, Telegram-бот и автотесты:

- **Обязательные `objectName`:** `central_widget`, `video_background`, `pill_bar`, `btn_select_window`, `btn_start`, `btn_pause`, `btn_stop`, `btn_calibration`, `btn_dataset`, `btn_raw`, `btn_replay`, `btn_scan`, `btn_dbg_off`, `btn_dbg_compact`, `btn_dbg_full`, `combo_merge_mode`, `combo_deck_archetype`, `btn_single_merge`, `btn_auto_merge`, `btn_single_summon`, `chk_auto_summon`, `chk_auto_hero_ability`, `chk_auto_battle_spell`, `chk_auto_farm`, `combo_farm_mode`, `spin_farm_max_matches`, `btn_settings`, `miniHudPill`, `metricsFrame`.
- **Обязательные атрибуты `MainWindow`:** `left_sidebar`, `right_panel`, `center_container`, `floating_game_view_bar`, `preview_widget`, `in_game_overlay`, `mini_hud`, `backdrop_widget`, `video_bg`, `right_tabs`, `table_unit_inspect`, `list_actions`, `chk_debug_overlay` (скрытый alias), `_toggle_widgets` (11 ключей), `_toggle_rows`, `shortcut_auto_merge`, `shortcut_single_merge_f8`, `shortcut_single_merge_space`, `shortcut_single_summon_f7`, `shortcut_emergency_stop`, `shortcut_emergency_f10`, `shortcut_toggle_overlay`, `shortcut_settings`, `btn_win_min`, `btn_win_max`, `btn_win_close`, `btn_mini_hud`, `lbl_wave`, `lbl_mana`, `lbl_board`, `lbl_danger`, `lbl_hero`, `lbl_conf`, `lbl_timer`, `lbl_dps`, `lbl_opp_mana`, `lbl_opp_hero`, `lbl_obs_merges`, `lbl_obs_upgrades`, `lbl_obs_dps`, `lbl_obs_enemy_hp`, `lbl_obs_last_event`, `lbl_m_actions`, `lbl_m_merges`, `lbl_m_upgrades`, `lbl_m_abilities`, `lbl_m_agreement`, `lbl_rec_action`, `lbl_rec_conf`, `lbl_rec_why`, `lbl_rec_alts`.
- **Обязательные сигналы `MainWindow` (13 шт.):** `frame_ready`, `action_received`, `shadow_received`, `shadow_state_received`, `auto_merge_status_changed`, `auto_merge_event_received`, `panic_stopped`, `stop_finished`, `shutdown_finished`, `start_preflight_done`, `farm_status_changed`, `telegram_action_requested`, `imitation_training_done`.
- **Обязательные сигналы диалогов/виджетов:**
  - `MiniHudWidget`: `toggle_farm_requested`, `show_main_requested`, `closed_by_user`, `position_changed`.
  - `CalibrationDialog`: `calib_saved`, `frame_captured`.
  - `AssetScannerDialog`: `scan_completed`.
  - `AutoLabelDialog` (`ScanWorker`): `progress`, `finished_ok`, `cancelled`, `failed`.
  - `SettingsDialog`: `_tg_test_done`.
- **Контексты горячих клавиш (критично для безопасности!):**
  - `shortcut_single_merge_space` и `shortcut_emergency_stop` (`Esc`) **НЕ должны** быть `ApplicationShortcut` (`test_ui_customization.py:390,405`).
  - `shortcut_emergency_f10` **обязан** быть `ApplicationShortcut` (`test_ui_customization.py:393`).

---

## 5. Стратегия сохранения зелёного `pytest`

В репозитории выявлены **10 UI-ориентированных тестовых файлов**, из которых **6** содержат прямые проверки на конкретные строки, цвета или виджеты. Ниже — точная матрица, какие тесты пройдут без правок, а какие потребуют синхронного обновления в том же PR, что и соответствующая фаза:

| Тест-файл | Что проверяет сейчас | Действие при миграции | Фаза |
|---|---|---|---|
| `tests/test_ui_icons.py` | Все 20 PNG-иконок (`128px` + `24px`), `ui_icon()`, `apply_icon()` | **Не трогать** — 100% совместимо | Фаза 2 |
| `tests/test_ui_statistics.py` | Сброс и обновление 7 лейблов статистики (`lbl_obs_*`, `lbl_m_*`) | **Не трогать** — 100% совместимо | Фаза 4 |
| `tests/test_preview_overlay_stability.py` | Переходы `FULL_DASHBOARD → COMPACT → GAME_VIEW`, `chk_debug_overlay`, 25 циклов перерисовки | **Не трогать** — 100% совместимо | Фаза 4 |
| `tests/test_in_game_overlay.py`, `tests/test_overlay_paint_content.py`, `tests/test_overlay_sync_diagnostics.py` | Видимость, непустой рендер `>2000 px`, статус-чип без рекомендаций, DPI-геометрия | **Не трогать** — проверить после обновления палитры и русских чипов | Фаза 7 |
| `tests/test_telegram_bot.py` | Атрибуты `SettingsDialog` (`chk_tg_notify`, `chk_tg_alerts`, `btn_tg_apply`, `btn_tg_test`, `edit_tg_chat`) и `win.chk_auto_farm` | **Не трогать** — сохранить все имена атрибутов | Фаза 5 |
| `tests/test_ui_customization.py` | 1) Старые hex `#43A96F`, `#C9566B`, `#C080FF`, `#3B2A62`, `DEFAULT_HUE == 270`, пресет `"Космос (по умолчанию)"`<br>2) Тексты `"START"` (L465), `"Waiting"` (L420), `"UNKNOWN"` (L662), `"cancel"` (L582)<br>3) 6 вкладок `dlg.tabs.tabText(i)` (L351)<br>4) 8-направленный `WM_NCHITTEST` (L468) | **Синхронно обновить** в PR соответствующих фаз:<br>• Фаза 1: обновить эталонные hex/hue на Индиго `226` и пресет `"Индиго (по умолчанию)"` + добавить тест WCAG AA контрастности на всех 5 пресетах и 12 углах Hue.<br>• Фаза 4: `"START"` → `"Старт"`, `"Waiting"` → `"Ожидание"`, `"UNKNOWN"` → `"—"` (или `metric-unknown` свойство).<br>• Фаза 6: `"cancel"` → `"отменено"`.<br>• Пункты 3 и 4 проходят без правок благодаря адаптеру `dlg.tabs` и сохранению `nativeEvent`. | Фазы 1, 4, 5, 6 |
| `tests/test_mini_hud_and_calib_profiles.py` | `"ФАРМ: ВКЛ" in hud.btn_farm.text()` (L87), `"7/15"`, `"82%"`, `"3.4M/s"`, сигналы `MiniHudWidget`, профили `CalibrationDialog` | **Синхронно обновить** L87 на case-insensitive проверку (`"фарм: вкл" in hud.btn_farm.text().lower()`) при переводе кнопки на Sentence case `Фарм: вкл`. | Фаза 5 |
| `tests/test_runtime_honesty.py` | `"Awaiting game window feed"` (L128), `"NO GAME FEED"` (L132), точная строка `"RUSH ROYALE LIVE STREAM\n..."` (L136) | **Синхронно обновить** на русские строки из `LOCALIZATION_GLOSSARY.md` (`"Ожидание окна игры"`, `"Нет сигнала от игры"`). | Фаза 7 |
| `tests/test_video_background.py` | `assert "transparent" in widget.styleSheet()` (L69, L72) | Оставить совместимость `GamePreviewWidget.set_external_background()` или синхронно перевести проверку на свойство `widget.property("externalBg")`. | Фаза 3 |

---

## 6. Чеклист приёмки после завершения миграции в PyQt6

Перед слиянием финального PR выполнить полный прогон:

1. **Автотесты:** `pytest -q` — 100% зелёный прогон (включая `pytest -m slow`).
2. **Статический аудит чистоты кода:**
   - `QGraphicsDropShadowEffect` в `ui/*.py` = **0** вхождений.
   - Локальные `setStyleSheet(` в `ui/*.py` = **≤ 2** (только глобальный `app.setStyleSheet` в `MainWindow.apply_appearance` и опциональный `transparent` в `GamePreviewWidget`).
   - Английские UI-строки (кроме `FPS`, `DPS`, `ESP`, `DXGI`, `PvP`, `ROI`, `Мини-HUD`, имён процессов/клавиш) = **0**.
3. **Ручной визуальный чеклист на Windows 10/11:**
   - Проверить все 3 режима (`Дашборд`, `Компакт`, `Только игра`) + `Мини-HUD` на разрешениях `1000×650`, `1280×800`, `1920×1080`, `2560×1440`.
   - Проверить масштабирование Windows DPI `100%`, `125%`, `150%` + `ui_font_scale` `80% / 100% / 140%` + плотность `Обычная / Компактная` — 0 обрезанных кнопок и наложений.
   - Прокрутить ползунок `Оттенок` (`0°–359°`) и все 5 пресетов — плавная перестройка `< 120 мс`, семантика `Старт`/`Пауза`/`Стоп` не сдвигается, текст читаем (WCAG AA).
   - Проверить включение/выключение видео-фона: при `выкл` (по умолчанию) — строгий тёмный матовый интерфейс без швов; при `вкл` — плотные полупрозрачные панели без потери контраста текста.
   - Открыть все 6 диалогов и убедиться, что у каждого тёмный заголовок окна Windows (`install_dark_titlebar`) и они наследуют активную тему.
   - Запустить `InGameTacticalOverlay` поверх `WinRR.exe`: проверить click-through, отсутствие самозахвата (`WDA_EXCLUDEFROMCAPTURE`) и читаемость всех 8 слоёв.
