# Дизайн-система — Rush Royale AI Assistant

> **Версия спецификации:** 2.0 (Полный редизайн)  
> **Эстетическое направление:** Minimalist Dark Pro-Tool (ориентир — Linear, Raycast)  
> **Платформа:** Windows 10/11 · PyQt6 (`QSS` + `QPainter`) · DPI 100% / 125% / 150%  
> **Язык интерфейса:** 100% единый русский (допустимые тех. аббревиатуры: `FPS`, `DPS`, `ESP`, `DXGI`, `PvP`, `ROI`)

---

## 1. Философия, принципы и инженерные ограничения PyQt6

### 1.1 Визуальное направление
Интерфейс **Rush Royale AI Assistant** переводится в категорию **Minimalist Dark Pro-Tool** (режим *Operate*): спокойный, предельно собранный инструмент с высокой информационной плотностью, в котором ни один декоративный элемент не конкурирует с живым игровым полем и телеметрией матча.

- **Спокойная глубина вместо «геймерского космоса»:** чистый глубокий нейтральный тёмный холст (`#0C0C0E`) и 4 строго разведённых уровня поверхностей с деликатными 1px hairline-границами.
- **Полный отказ от визуального шума:** никаких радиальных неоновых градиентов (`qradialgradient`), кислотных обводок кнопок, разноцветных «радужных» рядов кнопок и `QGraphicsDropShadowEffect` (в текущей кодовой базе он навешивался на 22 кнопки и 6 пилюль, нагружая CPU при перерисовке).
- **Цвет = смысл, а не декор:** 90% площади экрана — нейтральная графитовая палитра; цвет используется строго для акцента фокуса/выбора, фиксированной семантики состояний и высококонтрастного тактического ESP-слоя.
- **Честные данные:** при отсутствии данных отображается аккуратный прочерк `—` или явный статус (`Ожидание`, `Нет данных`), без фальшивых цифр.
- **Видео-фон выключен по умолчанию:** по умолчанию окно рендерит чистый тёмный холст без видео и без постера; опция видео-фона/постера сохраняется в разделе «Настройки → Внешний вид» с продуманной адаптацией поверхностей.

### 1.2 Жёсткие инженерные ограничения PyQt6
Каждый токен, компонент и состояние в этой спецификации гарантированно реализуемы средствами **PyQt6 (`QSS` + `QPainter`)** без компромиссов по производительности:

| Ограничение | Правило дизайн-системы |
|---|---|
| Нет `backdrop-filter: blur()` | Запрещён размытый «стеклянный» фон. Глубина строится через 4 непрозрачных ступени поверхностей + 1px hairline-границы (в режиме видео-фона — плотная полупрозрачность `rgba(..., 0.88–0.92)` без блюра). |
| Нет `QGraphicsDropShadowEffect` на кнопках и карточках | Запрещены тени/свечения вокруг кнопок, карточек и пилюль. Состояния различаются заливкой, контрастом 1px-границы и изменением цвета текста/иконки. |
| Единый источник стилей | Никаких локальных `setStyleSheet(...)` в 130 местах кода. Вся стилизация управляется централизованной QSS-таблицей + динамическими свойствами Qt (`setProperty("variant", ...)`, `setProperty("state", ...)`). |
| HiDPI (Windows 100% / 125% / 150%) | Все линейные отступы кратны `4px` (минимум `2px` для тонких штрихов), шрифты задаются в логических `px` (масштабируемых Qt DPR + пользовательским `ui_font_scale`), иконки векторные / HiDPI-рендер. |
| Ресайз `1000×650 .. 2560×1440` | Запрещена обрезка подписей и горизонтальный скролл панелей; жёсткие минимальные ширины колонок согласованы с `1000×650`. |

---

## 2. Трёхуровневая архитектура дизайн-токенов

Архитектура построена строго по схеме **`Primitive → Semantic → Component`**. Компоненты **никогда** не обращаются напрямую к примитивным hex-значениям: смена пресета, поворот оттенка `Hue`, переключение плотности или включение видео-фона меняют только семантический слой.

### 2.1 Уровень 1 — Примитивные токены (`Primitive Tokens`)

Базовая тема по умолчанию — **«Индиго»** (`hue = 226°`, `saturation = 1.00`, `brightness = 1.00`).

#### Нейтральная шкала (базовая, с едва заметным холодным подтоном `s <= 8%`)
| Токен (CSS / QSS-ключ) | Значение | Назначение в палитре |
|---|---|---|
| `--p-neutral-950` | `#0C0C0E` | Самый глубокий холст (Уровень 0) |
| `--p-neutral-920` | `#101114` | Заглубление при нажатии (`pressed`) |
| `--p-neutral-900` | `#131416` | Основные структурные панели (Уровень 1) |
| `--p-neutral-850` | `#1A1B1F` | Вложенные карточки, инпуты, таблицы (Уровень 2) |
| `--p-neutral-800` | `#232529` | Интерактивные контролы по умолчанию (Уровень 3) |
| `--p-neutral-750` | `#2C2F36` | Интерактивные контролы при наведении (`hover`) |
| `--p-neutral-700` | `#212329` | Тончайшие разделители (`border-subtle`) |
| `--p-neutral-650` | `#2E323B` | Базовые 1px границы (`border-default`) |
| `--p-neutral-600` | `#424854` | Акцентные нейтральные границы (`border-strong`) |
| `--p-neutral-500` | `#525C6C` | Отключённый текст и неактивные иконки |
| `--p-neutral-400` | `#8592A4` | Приглушённые подписи и метаданные |
| `--p-neutral-300` | `#A4AFBF` | Вторичный текст, заголовки колонок |
| `--p-neutral-100` | `#F1F3F6` | Основной высококонтрастный текст |
| `--p-neutral-0` | `#FFFFFF` | Чистый белый (текст на тёмных заливках CTA) |

#### Акцентная шкала по умолчанию (Индиго, `H = 226°`, `S = 1.00`, `B = 1.00`)
| Токен | Значение | Роль |
|---|---|---|
| `--p-accent-900` | `#1A2137` | Мягкая тонированная подложка (`accent-subtle`) |
| `--p-accent-700` | `#2F4693` | Тонированная граница (`accent-border`) |
| `--p-accent-600` | `#2948B0` | Нажатое состояние залитой кнопки (`accent-pressed`) |
| `--p-accent-500` | `#345AD5` | Основная заливка акцента (`accent-solid`) |
| `--p-accent-450` | `#4066E0` | Наведение залитой кнопки (`accent-hover`) |
| `--p-accent-300` | `#6A87E7` | Читаемый акцентный текст и иконки (`accent-text`) |

#### Фиксированная семантическая шкала (не зависит от `Hue`)
| Семейство | Solid (`-500`) | Hover (`-450`) | Pressed (`-600`) | Subtle BG (`-900`) | Border (`-700`) | Text (`-300`) | Dot (`-400`) |
|---|---|---|---|---|---|---|---|
| **Успех (`emerald`)** | `#15774E` | `#188557` | `#105E3D` | `#11261E` | `#256B4E` | `#6BE3AE` | `#34D399` |
| **Предупреждение (`amber`)** | `#D4962A` | `#E2A63C` | `#B87E1C` | `#271F11` | `#70521B` | `#F5CB6E` | `#F5B73B` |
| **Опасность (`crimson`)** | `#B83242` | `#CC3E4F` | `#962634` | `#2A1418` | `#7A2B36` | `#F6929D` | `#F06474` |
| **Информация (`sky`)** | `#2372AE` | `#277AB8` | `#1B5B8C` | `#11212E` | `#285B82` | `#7DC5FA` | `#54B0F5` |

#### Примитивы тактического ESP-оверлея (`InGameTacticalOverlay`)
| Токен | Значение | Применение |
|---|---|---|
| `--p-esp-dryad` | `#10B981` | Стрелка и рамка слияния Дриады (Изумруд) |
| `--p-esp-harlequin` | `#A855F7` | Стрелка и рамка копирования Арлекина (Фиолет) |
| `--p-esp-scrapper` | `#EC4899` | Стрелка поглощения Утильщика (Маджента) |
| `--p-esp-shaman` | `#F59E0B` | Стрелка усиления Шамана (Янтарь) |
| `--p-esp-keystone` | `#F59E0B` | Золотая аура защиты ключевых DPS-пешек (`>= 3` ранг / формация) |
| `--p-esp-dodge` | `#EF4444` | Аварийная подсветка цели босса и стрелка уклонения (Помощник уклонения) |
| `--p-esp-sword` | `#38BDF8` | Сферы стаков Зачарованного меча (`1..9`; на `10/МАКС` — `#F59E0B`) |
| `--p-esp-backdrop` | `rgba(12, 12, 14, 0.88)` | Контрастная подложка чипов (`DPS`, `Р2–Р7`, `+N`, срез брони, статус) |

#### Примитивы сетки, радиусов и типографики
- **Отступы (`4px`-сетка):** `--space-0: 0px`, `--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-5: 20px`, `--space-6: 24px` (вспомогательный полушаг `--space-05: 2px` только для внутренних микро-выравниваний иконок и чипов).
- **Скругления:** `--radius-xs: 4px` (kbd, микро-бейджи), `--radius-sm: 6px` (кнопки, инпуты, комбобоксы, вкладки, строки), `--radius-md: 8px` (карточки, секции, таблицы), `--radius-lg: 10px` (окна диалогов, Мини-HUD, поповеры, тосты), `--radius-full: 999px` (тумблеры, статус-точки, счётчик `+N`).
- **Шрифтовые семейства:**
  - `--font-sans: "Segoe UI Variable", "Segoe UI", system-ui, sans-serif`
  - `--font-mono: "Cascadia Mono", "Consolas", monospace`
- **Размеры шрифтов:** `--text-xs: 10px`, `--text-sm: 11px`, `--text-base: 12px`, `--text-md: 13px`, `--text-lg: 15px`, `--text-xl: 18px`.

---

### 2.2 Уровень 2 — Семантические токены (`Semantic Tokens`) + аудит WCAG AA

#### 4 уровня поверхностей (`Canvas → Surface → Elevated → Interactive`)
| Уровень | Семантический токен | Примитив | Hex (по умолч.) | Где применяется |
|---|---|---|---|---|
| **Уровень 0** | `--bg-canvas` | `--p-neutral-950` | `#0C0C0E` | Фон главного окна, подложка вокруг превью игры (letterbox), разделительные каналы между панелями |
| **Уровень 1** | `--bg-surface` | `--p-neutral-900` | `#131416` | Верхняя панель (`44px`), левый сайдбар, правая панель, тело диалогов и боковая навигация Настроек |
| **Уровень 2** | `--bg-elevated` | `--p-neutral-850` | `#1A1B1F` | Внутренние карточки, плитки метрик, поля ввода, выпадающие меню, заголовки таблиц, поповер статуса, тосты, Мини-HUD |
| **Уровень 3** | `--bg-interactive` | `--p-neutral-800` | `#232529` | Вторичные кнопки (default), трек сегментированного контрола, неактивные чипы, элементы hover на Уровне 1 |
| **Уровень 3 (Hover)** | `--bg-interactive-hover` | `--p-neutral-750` | `#2C2F36` | Hover кнопок, активное наведение на строки таблиц/списков |
| **Уровень 3 (Pressed)** | `--bg-interactive-pressed` | `--p-neutral-920` | `#101114` | Состояние нажатия (`pressed`) кнопок и кликабельных плиток |

#### Границы (`1px hairline`)
| Семантический токен | Hex (по умолч.) | Назначение |
|---|---|---|
| `--border-subtle` | `#212329` | Разделение панелей `MainWindow`, линии сетки таблиц, разделители внутри карточек |
| `--border-default` | `#2E323B` | Обводка карточек, полей ввода, вторичных кнопок, сегментированных контейнеров |
| `--border-strong` | `#424854` | Hover-граница кнопок/инпутов, рамка плавающих окон (Мини-HUD, поповеры, тосты, диалоги) |
| `--border-focus` | `var(--accent-solid)` (`#345AD5`) | Клавиатурный фокус всех интерактивных контролов |

#### Текст и проверенная контрастность WCAG AA
| Семантический токен | Hex | Контраст на `surface (#131416)` | Контраст на `elevated (#1A1B1F)` | Контраст на `interactive (#232529)` | Статус WCAG AA |
|---|---|---|---|---|---|
| `--text-primary` | `#F1F3F6` | **16.60 : 1** | **15.48 : 1** | **13.85 : 1** | AAA (≥ 7.0) |
| `--text-secondary` | `#A4AFBF` | **8.22 : 1** | **7.75 : 1** | **6.86 : 1** | AAA (≥ 7.0) |
| `--text-muted` | `#8592A4` | **5.83 : 1** | **5.44 : 1** | **4.86 : 1** | **AA (≥ 4.5)** |
| `--text-disabled` | `#525C6C` | 2.73 : 1 | 2.55 : 1 | 2.28 : 1 | Допустимо для disabled (WCAG 1.4.3 искл.) |
| `--text-on-accent` | `#FFFFFF` / `#0B0D10` | Автоподбор по люминансу `--accent-solid` | — | — | **AA (≥ 4.51 для всех 360°)** |

#### Акцент и фиксированная семантика (проверено по формуле W3C Relative Luminance)
| Группа | Токены | Значения (по умолч.) | Контраст (текст на фоне) | Статус WCAG AA |
|---|---|---|---|---|
| **Акцент (динамич.)** | `--accent-solid` / `--text-on-accent` | `#345AD5` / `#FFFFFF` | **5.88 : 1** | AA |
| | `--accent-text` на `--bg-elevated` | `#6A87E7` / `#1A1B1F` | **5.11 : 1** | AA |
| | `--accent-text` на `--accent-subtle` | `#6A87E7` / `#1A2137` | **4.73 : 1** | AA |
| **Успех / Старт** | `--sem-success-solid` / `#FFFFFF` | `#15774E` (hover `#188557`) | **5.55 : 1** (hover **4.62 : 1**) | AA |
| | `--sem-success-text` на `--sem-success-subtle` | `#6BE3AE` / `#11261E` | **10.02 : 1** | AAA |
| **Предупрежд. / Пауза** | `--sem-warning-solid` / `#0B0D10` | `#D4962A` (hover `#E2A63C`) | **7.59 : 1** (hover **9.04 : 1**) | AAA |
| | `--sem-warning-text` на `--sem-warning-subtle` | `#F5CB6E` / `#271F11` | **10.58 : 1** | AAA |
| **Опасность / Стоп / Авто-алерт** | `--sem-danger-solid` / `#FFFFFF` | `#B83242` (hover `#CC3E4F`) | **5.88 : 1** (hover **4.81 : 1**) | AA |
| | `--sem-danger-text` на `--sem-danger-subtle` | `#F6929D` / `#2A1418` | **7.85 : 1** | AAA |
| **Инфо / Телеметрия** | `--sem-info-solid` / `#FFFFFF` | `#2372AE` (hover `#277AB8`) | **5.13 : 1** (hover **4.66 : 1**) | AA |
| | `--sem-info-text` на `--sem-info-subtle` | `#7DC5FA` / `#11212E` | **8.77 : 1** | AAA |

---

### 2.3 Уровень 3 — Компонентные токены (`Component Tokens`)

Компонентный слой связывает конкретные виджеты PyQt6 и HTML-прототипа с семантическими переменными:

| Компонент | Компонентные токены | Маппинг на семантический слой |
|---|---|---|
| **Кнопка Primary** | `--btn-primary-bg`, `--btn-primary-fg`, `--btn-primary-border` | `var(--accent-solid)`, `var(--text-on-accent)`, `var(--accent-solid)` |
| **Кнопка Secondary** | `--btn-secondary-bg`, `--btn-secondary-fg`, `--btn-secondary-border` | `var(--bg-interactive)`, `var(--text-primary)`, `var(--border-default)` |
| **Кнопка Ghost** | `--btn-ghost-bg`, `--btn-ghost-hover-bg`, `--btn-ghost-fg` | `transparent`, `var(--bg-interactive)`, `var(--text-secondary)` |
| **Кнопка Success (Старт)** | `--btn-success-bg`, `--btn-success-hover`, `--btn-success-fg` | `var(--sem-success-solid)`, `#188557`, `#FFFFFF` |
| **Кнопка Warning (Пауза)** | `--btn-warning-bg`, `--btn-warning-border`, `--btn-warning-fg` | `var(--sem-warning-subtle)`, `var(--sem-warning-border)`, `var(--sem-warning-text)` |
| **Кнопка Danger (Стоп / Паника)** | `--btn-danger-bg` (мягк./залит.), `--btn-danger-border`, `--btn-danger-fg` | Мягкий Стоп: `var(--sem-danger-subtle)` / `var(--sem-danger-border)` / `var(--sem-danger-text)`; Активный Авто-пилот: `var(--sem-danger-solid)` / `#FFFFFF` |
| **Сегментированный выбор** | `--seg-track-bg`, `--seg-item-active-bg`, `--seg-item-active-border` | `var(--bg-canvas)`, `var(--bg-interactive)`, `var(--border-strong)` |
| **Тумблер (`ToggleSwitch`)** | `--switch-off-bg`, `--switch-on-bg`, `--switch-knob` | `var(--bg-interactive)`, `var(--accent-solid)`, `var(--text-primary)` (on: `var(--text-on-accent)`) |
| **Инпуты / Комбо / Спин** | `--input-bg`, `--input-border`, `--input-focus-border` | `var(--bg-elevated)`, `var(--border-default)`, `var(--border-focus)` |
| **Вкладки (`TabBar`)** | `--tab-bg`, `--tab-active-bg`, `--tab-indicator` | `transparent`, `var(--bg-elevated)`, `var(--accent-solid)` |
| **Таблица (`TableWidget`)** | `--table-bg`, `--table-alt-bg`, `--table-header-bg`, `--table-selected-bg` | `var(--bg-surface)`, `var(--bg-elevated)`, `var(--bg-elevated)`, `var(--accent-subtle)` |
| **Клавиша (`kbd`)** | `--kbd-bg`, `--kbd-border`, `--kbd-fg` | `var(--bg-canvas)`, `var(--border-default)`, `var(--text-secondary)` |
| **Тост / Поповер** | `--popover-bg`, `--popover-border` | `var(--bg-elevated)`, `var(--border-strong)` |
| **Мини-HUD** | `--hud-bg`, `--hud-border`, `--hud-sep` | `rgba(19, 20, 22, 0.94)`, `var(--border-strong)`, `var(--border-default)` |

---

## 3. Типографическая система

### 3.1 Шрифтовые стеки
- **Интерфейсный шрифт (Sans):** `"Segoe UI Variable", "Segoe UI", system-ui, sans-serif` — нативный шрифт Windows 11/10, оптимально рендерится ClearType без размытия и сторонних файлов шрифтов.
- **Моноширинный шрифт (Mono / Числа):** `"Cascadia Mono", "Consolas", monospace` с обязательным **`font-variant-numeric: tabular-nums`**.

### 3.2 Типографическая шкала (`10 / 11 / 12 / 13 / 15 / 18 px`)

| Ступень | Токен | Размер (`100%`) | Line-Height | Начертание | Трекинг | Назначение |
|---|---|---|---|---|---|---|
| **Micro** | `--text-xs` | `10px` | `14px` (1.40) | `600` (SemiBold) | `+0.04em` (CAPS для микро-лейблов) | Названия секций/плиток (`ВОЛНА`, `МАНА`), `kbd`-чипы, мета-подписи таблиц, ESP-чипы |
| **Compact / Meta** | `--text-sm` | `11px` | `16px` (1.45) | `500–600` | `0` | Строки 15-ячеечной таблицы, пилюли статусов, вторичные пояснения, заголовки колонок, Мини-HUD |
| **Body / Control** | `--text-base` | `12px` | `17px` (1.42) | `400 / 600` | `0` | Базовый текст интерфейса, кнопки, инпуты, комбобоксы, пункты навигации Настроек, тумблеры |
| **Subheading** | `--text-md` | `13px` | `18px` (1.38) | `600` | `-0.01em` | Заголовки карточек, название приложения в шапке, заголовок рекомендации ИИ (`Слить B2 → B3`) |
| **Section / Dialog Title** | `--text-lg` | `15px` | `20px` (1.33) | `600–700` | `-0.015em` | Заголовки разделов в Настройках, заголовки всех 6 вторичных диалогов, ключевые метрики плиток |
| **KPI Display** | `--text-xl` | `18px` | `22px` (1.22) | `700` | `-0.02em` | Крупные показатели (угроза в карточке, KPI-таймеры, крупные счётчики сканера ассетов) |

### 3.3 Строгое правило `tabular-nums` (моноширинные цифры)
Во избежание горизонтального «дрожания» чисел при обновлении телеметрии на 20–30 Гц моноширинный стек (`--font-mono` + `tabular-nums`) **обязателен** для:
- Счётчиков `FPS` (захват, превью, зрение, ИИ, запись в БД), задержки `мс`, дропов кадров, очереди БД;
- Таймеров раунда (`04:18`), длительности записи (`03:42`), КД способностей (`12 с`);
- Ресурсов матча: мана (`840`), стоимость призыва (`190`), `DPS` (`1.4M/с`), процент угрозы (`28%`), уверенность (`94%`), волна (`4/5`), поле (`13/15`), срез брони (`-45%`);
- Координат клеток (`A1`–`C5`), рангов/улучшений (`Р4`, `Ур. 3`), нормализованных координат калибровки (`0.178`, `0.588`), `PID` / `HWND` / разрешений (`1920×1080`);
- Всех `kbd`-чипов (`F6`, `F7`, `F8`, `F9`, `F10`, `Пробел`, `Esc`, `Ctrl+,`, `Enter`, `Del`).

### 3.4 Масштабирование шрифта (`ui_font_scale`: `80% – 140%`)
Все размеры в QSS пересчитываются формулой `max(8, round(base_px * ui_font_scale))`. При `ui_font_scale > 115%`:
- Плитки метрик автоматически сохраняют перенос подписей или используют сокращённые форматы (`1.4M`, `4/5`) без обрезки;
- Кнопки используют `min-height` вместо жёсткого `setFixedHeight`, чтобы текст никогда не срезался сверху/снизу.

---

## 4. Пространственная 4px-сетка, скругления и режим «Компактная плотность»

| Параметр | Обычная плотность (`normal`) | Компактная плотность (`compact`) | Примечание |
|---|---|---|---|
| Внешние поля окна (`root_layout`) | `8px` | `4px` | Между рамкой окна и зонами |
| Зазор между 3 зонами сплиттера | `6px` | `4px` | Чистый зазор фона `--bg-canvas` |
| Высота верхней панели (`top_bar`) | `44px` | `38px` | Единая однострочная шапка |
| Padding внутри карточек | `10px 12px` | `6px 8px` | `4px`-кратность сохраняется |
| Зазор между карточками/секциями | `8px` | `4px` | Повышает видимость без скролла |
| Padding кнопок (Primary/Secondary) | `6px 12px` (высота `30px`) | `3px 8px` (высота `24px`) | Минимальный хитбокс ≥ 24px |
| Padding инпутов / комбобоксов | `5px 8px` (высота `30px`) | `3px 6px` (высота `24px`) | Единая базовая линия с кнопками |
| Высота строки таблицы (3×5, окна) | `26px` | `22px` | 15 строк занимают `390px` / `330px` |
| Высота вкладки (`QTabBar::tab`) | `30px` (`padding: 6px 12px`) | `24px` (`padding: 3px 10px`) | Без лишнего вертикального воздуха |
| Скругления (кнопки / карточки / окна) | `6px` / `8px` / `10px` | `5px` / `6px` / `8px` | Аккуратная геометрия в компактном режиме |

**Адаптация под Windows DPI (100% / 125% / 150%):**
- Все размеры заданы в логических пикселях Qt (при 150% DPI на 1920×1080 логическое пространство равно `1280×720`, что полностью укладывается в дефолтный брейкпоинт `1280×800`, а при 150% на 1600×900 — `1066×600`, где включается компактная ширина сайдбара и правой панели).
- Все границы `1px` рисуются в логическом пикселе (для `QPainter` при DPR `1.25/1.5` используется `cosmetic` или `1.0px` с выравниванием по полупикселю `+0.5` для чётких линий без мыла).

---

## 5. Динамическая система тем (Hue / Saturation / Brightness) + гарантия WCAG AA

### 5.1 Пять кураторских пресетов тем
Пресеты заменяют старый «космический неон» на сдержанные pro-tool палитры. Устаревшие названия из старых `config.json` автоматически мигрируются на ближайший пресет с сохранением пользовательских `ui_hue / ui_saturation / ui_brightness`.

| Пресет | `Hue` | `Saturation` | `Brightness` | `--bg-canvas` | `--bg-surface` | `--accent-solid` (`--text-on-accent`) | `--accent-text` | Миграция из старых пресетов |
|---|---|---|---|---|---|---|---|---|
| **Индиго** *(по умолчанию)* | `226°` | `100%` (`1.00`) | `100%` (`1.00`) | `#0C0C0E` | `#131416` | `#345AD5` (`#FFFFFF`, CR **5.88**) | `#6A87E7` (CR **5.11**) | *Новый стандарт* |
| **Графит** | `220°` | `18%` (`0.18`) | `98%` (`0.98`) | `#0C0C0D` | `#141414` | `#768093` (`#0B0D10`, CR **4.89**) | `#99A3B8` (CR **6.72**) | ← `Графит` |
| **Изумруд** | `158°` | `92%` (`0.92`) | `100%` (`1.00`) | `#0C0E0D` | `#131615` | `#3ACF98` (`#0B0D10`, CR **9.78**) | `#6EE2B8` (CR **10.52**) | ← `Изумруд`, `Неон` |
| **Янтарь** | `34°` | `95%` (`0.95`) | `102%` (`1.02`) | `#0E0D0C` | `#161513` | `#D18F38` (`#0B0D10`, CR **7.13**) | `#E4B06D` (CR **8.58**) | ← `Закат` |
| **Аметист** | `266°` | `95%` (`0.95`) | `100%` (`1.00`) | `#0D0C0E` | `#141316` | `#7A38D1` (`#FFFFFF`, CR **6.34**) | `#A675E5` (CR **5.17**) | ← `Космос`, `Пурпур` |

### 5.2 Математика динамического перекрашивания и WCAG AA Guard
В отличие от старой реализации в `ui/theme.py` (где regex перебирал сырые hex-строки и мог случайно сломать контрастность жёлтых/голубых оттенков), новая система генерирует все токены параметрически из `(hue, sat, bright)` и **гарантирует WCAG AA во всей матрице** (`Hue 0–359°`, `Saturation 20%–140%`, `Brightness 70%–135%` — ползунок Настроек `60–160%` мягко отображается в безопасный диапазон яркости фона `[0.70 .. 1.35]`):

```python
def derive_theme_tokens(hue: int, saturation: float, brightness: float) -> dict[str, str]:
    h = (int(hue) % 360) / 360.0
    sm = clamp(saturation, 0.10, 1.40)          # 10%..140%
    bm = clamp(0.70 + (brightness - 0.60) * 0.65, 0.70, 1.35)  # безопасный коридор яркости

    # 1. Поверхности: ультранизкая хроматичность (pro-tool нейтральность)
    s_bg = min(0.14, 0.08 * sm)
    s_bd = min(0.22, 0.14 * sm)
    bg_canvas   = hsl(h, s_bg, clamp(0.050 * bm, 0.03, 0.10))
    bg_surface  = hsl(h, s_bg, clamp(0.080 * bm, 0.05, 0.14))
    bg_elevated = hsl(h, s_bg, clamp(0.112 * bm, 0.08, 0.18))
    bg_inter    = hsl(h, s_bg, clamp(0.150 * bm, 0.11, 0.22))
    bg_hover    = hsl(h, s_bg, clamp(0.190 * bm, 0.14, 0.26))
    bd_subtle   = hsl(h, s_bd, clamp(0.150 * bm, 0.11, 0.22))
    bd_default  = hsl(h, s_bd, clamp(0.205 * bm, 0.15, 0.28))
    bd_strong   = hsl(h, s_bd, clamp(0.290 * bm, 0.22, 0.38))

    # 2. Заливка акцента (--accent-solid) + автоматический WCAG AA Guard (>= 4.55:1)
    s_acc = clamp(0.66 * sm, 0.12, 0.82)
    l_solid = 0.52
    acc_solid = hsl(h, s_acc, l_solid)
    cw, cd = contrast("#FFFFFF", acc_solid), contrast("#0B0D10", acc_solid)
    if max(cw, cd) < 4.55:
        step = -0.015 if cw >= cd else +0.015
        while 0.34 <= l_solid <= 0.66 and max(contrast("#FFFFFF", acc_solid), contrast("#0B0D10", acc_solid)) < 4.55:
            l_solid += step
            acc_solid = hsl(h, s_acc, l_solid)
    on_accent = "#FFFFFF" if contrast("#FFFFFF", acc_solid) >= contrast("#0B0D10", acc_solid) else "#0B0D10"
    acc_hover = hsl(h, s_acc, clamp(l_solid + (0.06 if on_accent == "#0B0D10" else 0.05), 0.28, 0.72))
    if contrast(on_accent, acc_hover) < 4.50:
        acc_hover = hsl(h, s_acc, clamp(l_solid - 0.05, 0.26, 0.68))

    # 3. Акцентный текст (--accent-text): гарантированный контраст >= 5.0:1 на bg_elevated
    l_txt = 0.66
    acc_text = hsl(h, min(0.82, s_acc + 0.06), l_txt)
    while l_txt < 0.88 and contrast(acc_text, bg_elevated) < 5.0:
        l_txt += 0.02
        acc_text = hsl(h, min(0.82, s_acc + 0.06), l_txt)

    # 4. Тонированная подложка и граница акцента
    acc_subtle = hsl(h, min(0.50, 0.36 * sm), clamp(0.16 * bm, 0.12, 0.22))
    acc_border = hsl(h, min(0.65, 0.52 * sm), clamp(0.38 * bm, 0.32, 0.46))
    ...
```

**Результат автоматической верификации по всей матрице (72 угла × 4 насыщенности × 3 яркости = 864 комбинации):**
- Худший контраст `Primary CTA` (`--text-on-accent` на `--accent-solid`): **4.51 : 1** (WCAG AA выполнен на 100%).
- Худший контраст `--accent-text` на `--bg-elevated`: **5.01 : 1** (WCAG AA выполнен на 100%).
- Худший контраст `--text-muted` (`#8592A4`) на самом светлом `elevated`-фоне (`bright=1.35`): **4.52 : 1** (WCAG AA выполнен на 100%).
- **Защита семантики:** токены `--sem-success-*`, `--sem-warning-*`, `--sem-danger-*`, `--sem-info-*` и палитра ESP (`Дриада/Арлекин/Утильщик/Шаман/Аура/Уклонение`) **исключены** из генератора и остаются стабильными при любых ползунках темы.

---

## 6. Адаптация под опциональный видео-фон / постер

По умолчанию в новом конфиге `background_video = False`, статичный постер также скрыт — окно открывается на чистом холсте `--bg-canvas` (`#0C0C0E`), что снижает потребление RAM/GPU и убирает визуальный шум.

Когда пользователь осознанно включает тумблер **«Фоновое видео / постер»** в разделе «Настройки → Внешний вид»:
1. Под панелями появляется фоновый слой с жёстким затемнением (`dim = 0.55` для видео, `0.62` для статичного постера) — гарантирует, что яркие участки фона не пробивают текст.
2. Поверхности переключаются на **плотную полупрозрачность (без `backdrop-filter: blur()`)**:
   - `--bg-surface` → `rgba(19, 20, 22, 0.88)`
   - `--bg-elevated` → `rgba(26, 27, 31, 0.92)`
   - `--bg-interactive` → `rgba(35, 37, 41, 0.94)`
3. Границы слегка усиливаются для читаемости контуров поверх движущегося фона:
   - `--border-subtle` → `rgba(255, 255, 255, 0.08)`
   - `--border-default` → `rgba(255, 255, 255, 0.13)`
4. Центральный виджет `GamePreviewWidget` в состоянии ожидания (`Ожидание`) становится прозрачным для фона с мягким скримом `rgba(12, 12, 14, 0.52)`; при запуске записи декодер видео автоматически ставится на паузу (`video_bg.set_active(False)`), чтобы 100% ресурсов GPU/CPU шло на захват и ИИ.

---

## 7. Полная спецификация компонентов (все 6 состояний)

Каждый интерактивный компонент ниже имеет строго определённые **6 состояний**: `default`, `hover`, `pressed`, `checked` (или `selected`), `focus`, `disabled`. Во всех компонентах запрещены скачки геометрии (border всегда `1px` во всех состояниях — никаких переходов `1px → 2px`, вызывающих дёрганье раскладки).

### 7.1 Кнопки (`QPushButton`)
Общие параметры: `height: 30px` (`24px` в Компакте), `padding: 6px 12px`, `border-radius: 6px`, `font: 600 12px`, `gap: 6px` между иконкой (`16px`) и подписью.

| Вариант | `default` | `hover` | `pressed` | `checked` | `focus` | `disabled` |
|---|---|---|---|---|---|---|
| **Primary** (Привязать, Сохранить, Готово) | bg `--accent-solid`, fg `--text-on-accent`, bd `--accent-solid` | bg `--accent-hover`, bd `--accent-hover` | bg `--accent-pressed`, bd `--accent-pressed` | bg `--accent-pressed`, bd `--accent-text` | bd `--text-primary` (контрастный внутренний контур 1px) | bg `--bg-elevated`, fg `--text-disabled`, bd `--border-subtle` |
| **Secondary** (Калибровка, Снимок, Слить, Настройки) | bg `--bg-interactive`, fg `--text-primary`, bd `--border-default` | bg `--bg-interactive-hover`, bd `--border-strong` | bg `--bg-interactive-pressed`, bd `--border-default` | bg `--accent-subtle`, fg `--accent-text`, bd `--accent-border` | bd `--border-focus` | bg `--bg-surface`, fg `--text-disabled`, bd `--border-subtle` |
| **Ghost** (Выбрать окно, Сброс, иконочные кнопки) | bg `transparent`, fg `--text-secondary`, bd `transparent` | bg `--bg-interactive`, fg `--text-primary`, bd `--border-subtle` | bg `--bg-interactive-pressed`, fg `--text-primary` | bg `--accent-subtle`, fg `--accent-text`, bd `--accent-border` | bd `--border-focus` | bg `transparent`, fg `--text-disabled`, bd `transparent` |
| **Success** (`Старт`, `Подтвердить`) | bg `#15774E`, fg `#FFFFFF`, bd `#1B8F5F` | bg `#188557`, bd `#24A871` | bg `#105E3D`, bd `#15774E` | bg `#11261E`, fg `#6BE3AE`, bd `#256B4E` | bd `#6BE3AE` | bg `--bg-elevated`, fg `--text-disabled`, bd `--border-subtle` |
| **Warning** (`Пауза`) | bg `#271F11`, fg `#F5CB6E`, bd `#70521B` | bg `#332916`, bd `#966D24` | bg `#1F180D`, bd `#70521B` | bg `#D4962A`, fg `#0B0D10`, bd `#D4962A` | bd `#F5CB6E` | bg `--bg-elevated`, fg `--text-disabled`, bd `--border-subtle` |
| **Danger** (`Стоп`, `Отклонить`, активный `Авто-пилот`) | Мягкий: bg `#2A1418`, fg `#F6929D`, bd `#7A2B36`. Залитый (Авто-пилот вкл.): bg `#B83242`, fg `#FFFFFF`, bd `#B83242` | Мягкий: bg `#381A20`, bd `#A33948`. Залитый: bg `#CC3E4F` | bg `#962634`, fg `#FFFFFF`, bd `#962634` | bg `#B83242`, fg `#FFFFFF`, bd `#DC4A5B` | bd `#F6929D` | bg `--bg-elevated`, fg `--text-disabled`, bd `--border-subtle` |

**Кнопки управления окном (`WindowControlButton` — Свернуть / Развернуть / Закрыть):** `28×26px`, радиус `6px`, иконка `10px` (`stroke 1.35px`). `default`: transparent + `--text-muted`; `hover`: `--bg-interactive` + `--text-primary` (для `Закрыть`: `#B83242` + `#FFFFFF`); `pressed`: `--bg-interactive-pressed` (для `Закрыть`: `#962634`).

---

### 7.2 Сегментированные переключатели (`SegmentedControl`)
Применяются для: режимов вида (`Дашборд | Компакт | Только игра`), режима ассистента (`Наблюдение | Тень | Анализ | Тренер`), уровня отладки HUD (`Выкл | Кратко | Подробно`).
Контейнер: bg `--bg-canvas`, `border: 1px solid var(--border-subtle)`, `border-radius: 7px`, `padding: 2px`, `gap: 2px`.

| Состояние сегмента | Заливка | Текст | Граница |
|---|---|---|---|
| `default` | `transparent` | `--text-muted` (`600`) | `1px solid transparent` |
| `hover` | `--bg-surface` | `--text-primary` | `1px solid transparent` |
| `pressed` | `--bg-interactive-pressed` | `--text-primary` | `1px solid var(--border-subtle)` |
| `checked` (активный сегмент) | `--bg-interactive` | `--text-primary` | `1px solid var(--border-strong)` |
| `focus` | текущая | `--text-primary` | `1px solid var(--border-focus)` |
| `disabled` | `transparent` | `--text-disabled` | `1px solid transparent` |

---

### 7.3 Тумблеры (`ToggleSwitch`, кастомный `QPainter`)
Трек `32×18px` (`radius: 9px`), бегунок `12×12px` (отступ `3px` от края трека, плавная анимация `140ms`). **Убран старый неоновый ореол вокруг трека!**

| Состояние | Трек (BG) | Трек (Border) | Бегунок (Knob) | Текст метки |
|---|---|---|---|---|
| `default` (выкл) | `--bg-interactive` | `--border-default` | `--text-muted` | `--text-secondary` |
| `hover` (выкл / вкл) | `--bg-interactive-hover` / `--accent-hover` | `--border-strong` / `--accent-hover` | `--text-primary` / `--text-on-accent` | `--text-primary` |
| `pressed` | `--bg-interactive-pressed` / `--accent-pressed` | `--border-strong` / `--accent-pressed` | `--text-primary` (слегка вытянут `14×12px`) | `--text-primary` |
| `checked` (вкл) | `--accent-solid` (для опасного Авто-фарма опционально `--sem-success-solid`) | `--accent-solid` | `--text-on-accent` | `--text-primary` |
| `focus` | текущая | `--border-focus` (внешний контур `1px`) | текущий | `--text-primary` |
| `disabled` | `--bg-surface` | `--border-subtle` | `--text-disabled` | `--text-disabled` |

---

### 7.4 Чекбоксы (`QCheckBox`)
Индикатор `16×16px`, `border-radius: 4px`, чёткая векторная галочка (SVG/QPainter) вместо сплошного фиолетового квадрата.

| Состояние | Индикатор BG | Индикатор Border | Галочка | Подпись |
|---|---|---|---|---|
| `default` | `--bg-elevated` | `--border-default` | — | `--text-secondary` |
| `hover` | `--bg-interactive` | `--border-strong` | — | `--text-primary` |
| `pressed` | `--bg-interactive-pressed` | `--accent-solid` | — | `--text-primary` |
| `checked` | `--accent-solid` | `--accent-solid` | `--text-on-accent` | `--text-primary` |
| `focus` | текущая | `--border-focus` | текущая | `--text-primary` |
| `disabled` | `--bg-surface` | `--border-subtle` | `--text-disabled` | `--text-disabled` |

---

### 7.5 Поля ввода, Комбобоксы, Спинбоксы, Поля горячих клавиш (`QLineEdit`, `QComboBox`, `QSpinBox`, `QDoubleSpinBox`, `QKeySequenceEdit`)
Единая высота `30px` (`24px` в Компакте), `border-radius: 6px`, `padding: 5px 8px`. Числовые поля используют `--font-mono` + `tabular-nums`.

| Состояние | Заливка | Текст | Граница | Особенности |
|---|---|---|---|---|
| `default` | `--bg-elevated` | `--text-primary` (placeholder `--text-muted`) | `1px solid var(--border-default)` | Для `QComboBox` — шеврон `12px` цвета `--text-muted` |
| `hover` | `--bg-elevated` | `--text-primary` | `1px solid var(--border-strong)` | Шеврон переходит в `--text-primary` |
| `pressed` (открыт список / запись хоткея) | `--bg-surface` | `--text-primary` | `1px solid var(--accent-solid)` | Для `QKeySequenceEdit`: подсказка «Нажмите клавишу…» цветом `--accent-text` |
| `checked` (выбранный пункт в popup) | `--accent-subtle` | `--accent-text` | `border-left: 2px solid var(--accent-solid)` | Выпадающий список: `--bg-elevated`, `1px solid var(--border-strong)`, радиус `8px` |
| `focus` | `--bg-surface` | `--text-primary` | `1px solid var(--border-focus)` | Выделение текста: bg `--accent-subtle`, fg `--text-primary` |
| `disabled` | `--bg-surface` | `--text-disabled` | `1px solid var(--border-subtle)` | Стрелки/шеврон цвета `--text-disabled` |

---

### 7.6 Слайдеры (`QSlider`)
Трек `4px`, скругление `2px`. Круглая ручка `14×14px` (радиус `7px`), без размытых теней. Для ползунка оттенка `Hue 0–359°` трек может отображать приглушённый линейный спектр оттенков `hsl(0..360, 62%, 48%)`, а рядом — живой свотч и моноширинное значение `226° · синий`.

| Состояние | Трек (незаполн.) | Заполнение (`sub-page`) | Ручка (`handle`) |
|---|---|---|---|
| `default` | `--bg-interactive` | `--accent-solid` | bg `--text-primary`, bd `1px solid var(--bg-canvas)` |
| `hover` | `--bg-interactive-hover` | `--accent-hover` | bg `#FFFFFF`, bd `1px solid var(--accent-solid)` |
| `pressed` (перетаскивание) | `--bg-interactive` | `--accent-hover` | bg `#FFFFFF`, bd `2px solid var(--accent-solid)` |
| `checked` (пресет совпал) | — | `--accent-solid` | значение справа подсвечено `--text-primary` |
| `focus` | `--bg-interactive` | `--accent-solid` | bg `#FFFFFF`, bd `2px solid var(--border-focus)` |
| `disabled` | `--bg-surface` | `--border-default` | bg `--text-disabled`, bd `--border-subtle` |

---

### 7.7 Вкладки (`QTabWidget` и боковая навигация Настроек)

**Горизонтальные вкладки правой панели (`ИИ | Матч | Отладка`):**
Стиль нижней линии (underline tabs) внутри единой шапки `36px` с нижней границей `1px solid var(--border-subtle)`.

| Состояние | Фон вкладки | Текст | Нижний индикатор |
|---|---|---|---|
| `default` | `transparent` | `--text-muted` (`600`) | `2px solid transparent` |
| `hover` | `--bg-elevated` | `--text-primary` | `2px solid var(--border-strong)` |
| `pressed` | `--bg-interactive-pressed` | `--text-primary` | `2px solid var(--accent-solid)` |
| `checked` (`selected`) | `transparent` | `--text-primary` | `2px solid var(--accent-solid)` |
| `focus` | `--bg-elevated` | `--text-primary` | `1px solid var(--border-focus)` |
| `disabled` | `transparent` | `--text-disabled` | `2px solid transparent` |

**Вертикальная боковая навигация Настроек (`196px` слева, 6 разделов):**
Пункты высотой `34px`, радиус `6px`, иконка `16px` + подпись `12px`. `default`: transparent / `--text-secondary`; `hover`: `--bg-elevated` / `--text-primary`; `pressed`: `--bg-interactive-pressed`; `checked` (активный раздел): `--accent-subtle` / `--accent-text` + левый 2px штрих `--accent-solid` (или `--bg-interactive` + `--text-primary` + акцентная иконка); `focus`: `1px solid var(--border-focus)`; `disabled`: `--text-disabled`.

---

### 7.8 Таблицы (`QTableWidget`) и Списки (`QListWidget`)
Применяются для 15-строчной таблицы клеток `3×5` (`A1–C5`), таблицы окон (`WindowPickerDialog`), ленты действий (`Матч`), таймлайна повторов (`ReplayDialog`), очереди авторазметки (`AutoLabelDialog`).

- Заголовок таблицы (`QHeaderView::section`): высота `26px`, bg `--bg-elevated`, fg `--text-muted` (`10px`, `600`, верхний регистр), нижняя граница `1px solid var(--border-default)`.
- Строки: высота `26px` (`22px` в Компакте), чередование `zebra`: `--bg-surface` / `#16181D`, горизонтальные линии `1px solid var(--border-subtle)` (вертикальные сетки скрыты для визуальной чистоты).

| Состояние строки | Фон | Текст | Левый индикатор / граница |
|---|---|---|---|
| `default` | `--bg-surface` / alt | `--text-primary` (вторич. колонки `--text-secondary`) | `none` |
| `hover` | `--bg-elevated` | `--text-primary` | `none` |
| `pressed` | `--bg-interactive-pressed` | `--text-primary` | `none` |
| `checked` (`selected`) | `--accent-subtle` | `--text-primary` | `2px solid var(--accent-solid)` слева |
| `focus` | `--accent-subtle` | `--text-primary` | `1px solid var(--border-focus)` |
| `disabled` | `--bg-surface` | `--text-disabled` | `none` |

---

### 7.9 Бейджи, пилюли статусов, `kbd`-чипы, тосты, прогресс-бары и пустые состояния

- **Статус-пилюли (`StatusBadge`):** высота `22px`, `padding: 2px 8px`, `border-radius: 999px`, `11px` `600`, слева — точка `6×6px` (без пульсирующего свечения; в состоянии «Запись» — ровная красная точка `#F06474`, в состоянии «Окно не найдено» — приглушённая серая/красная).
  - *Активно / Готово:* bg `--sem-success-subtle`, bd `--sem-success-border`, fg `--sem-success-text`, dot `#34D399`.
  - *Обучение / Пауза:* bg `--sem-warning-subtle`, bd `--sem-warning-border`, fg `--sem-warning-text`, dot `#F5B73B`.
  - *Авто-пилот / Тревога / Ошибка:* bg `--sem-danger-subtle`, bd `--sem-danger-border`, fg `--sem-danger-text`, dot `#F06474`.
  - *Неактивно / Ожидание:* bg `--bg-elevated`, bd `--border-default`, fg `--text-muted`, dot `--text-disabled`.
- **Клавишные чипы (`kbd`):** `font: 600 10px var(--font-mono)`, `padding: 1px 5px`, `min-width: 20px`, bg `--bg-canvas`, `border: 1px solid var(--border-default)`, `border-bottom-width: 2px` (тактильный рельеф клавиши без теней), `border-radius: 4px`, fg `--text-secondary`. Внутри залитых кнопок (`Старт`, активный `Авто-пилот`): bg `rgba(0,0,0,0.28)`, bd `rgba(255,255,255,0.22)`, fg `inherit`.
- **Тосты обратной связи (`Toast`):** появляются в правом нижнем углу (`16px` от края), ширина `280–340px`, bg `--bg-elevated`, `border: 1px solid var(--border-strong)`, слева вертикальная полоска `3px` семантического цвета, иконка `16px` + краткий текст + кнопка закрытия `×`. Автоскрытие через `3.5 с` (критические ошибки — до закрытия).
- **Прогресс-бар (`QProgressBar`):** высота `6px` (без текста внутри — процент и счётчики выводятся строкой над баром в `--font-mono`), трек `--bg-interactive`, заливка `--accent-solid` (или `--sem-success-solid` на `100%`), радиус `3px`.
- **Тонкие скроллбары (`QScrollBar`):** ширина `6px`, трек `transparent`, ползунок `--border-default` (hover `--border-strong`), радиус `3px`, стрелки скрыты (`width: 0; height: 0`). **В отличие от старого `cosmic.qss`, скроллбар левого сайдбара больше не обнуляется до `0px`**, а сам сайдбар скомпонован так, чтобы на `1280×800` вообще не требовать прокрутки!
- **Пустые состояния (`EmptyState`):** центрированный блок с линейной иконкой `28px` (`--text-muted`, `stroke 1.5px`), коротким заголовком `13px` (`--text-primary`), однострочным объяснением следующего шага `12px` (`--text-secondary`) и одной конкретной кнопкой действия (например, «Выбрать окно игры» или «Обновить список»).

---

## 8. Спецификация набора из 20 линейных монохромных иконок

Весь существующий каталог `assets/ui/icons/icon_<name>.png` (20 уникальных ключей, проверяемых тестом `test_ui_icons.py`) перерисовывается в единую систему строгих геометрических линейных иконок (ориентир — Lucide / Phosphor Linear).

### 8.1 Технические стандарты иконографии
- **Холст (viewBox):** `24×24`, безопасная зона (live area) `20×20` (`2px` оптические поля).
- **Рабочие размеры в интерфейсе:** `16px` (кнопки, навигация Настроек, строки, пилюли) и `20px` (заголовки диалогов, пустые состояния, тулбары).
- **Толщина штриха:** `1.5px` на `20px` и `1.75px` на `16px` (визуально одинаковый вес на 100% DPI), `stroke-linecap="round"`, `stroke-linejoin="round"`, `fill="none"`.
- **Цвет:** монохромные (`currentColor`), наследуют цвет текста контрола (в PyQt6 — SVG-источник в `assets/ui/icons/svg/` + рендер в `QPixmap`/`QIcon` через `QSvgRenderer` с динамической окраской под активную тему, либо экспорт `icon_<name>_24.png` и `icon_<name>.png` для обратной совместимости `test_ui_icons.py`).
- **Запрет эмодзи:** ни одного эмодзи (`⚙️`, `🚀`, `🎯`, `🔥`) в качестве структурных иконок интерфейса.

### 8.2 Каталог всех 20 иконок и их назначение в новом UI

| № | Ключ (`ui_icon(name)`) | Геометрия (24×24, stroke 1.5–1.75px) | Назначение в редизайне |
|---|---|---|---|
| 1 | `play` | Скруглённый треугольник воспроизведения (`M6 4l14 8-14 8V4z`) | Кнопка «Старт» (`btn_start`), запуск сканера ассетов |
| 2 | `pause` | Две вертикальные линии/прямоугольника (`x=7, 15`, `h=14`) | Кнопка «Пауза» (`btn_pause`, `btn_gv_pause`) |
| 3 | `stop` | Скруглённый квадрат (`x=6, y=6, w=12, h=12, rx=2`) | Кнопка «Стоп» (`btn_stop`, `btn_gv_stop`), аварийный стоп |
| 4 | `merge` | Две сходящиеся стрелки слияния в одну вершину | Кнопка «Слить [F8]», счётчик слияний, вкладка «ИИ» |
| 5 | `summon` | Квадрат клетки с «+» в центре и направленным лучом | Кнопка «Призвать [F7]», авто-призыв, счётчик `+N` |
| 6 | `loop` | Две замкнутые дуговые стрелки цикла | Переключатель «Авто-пилот [F9]» и секция «Авто-фарм» |
| 7 | `target` | Прицел-перекрестие с угловыми скобками ROI | Кнопка «Калибровка» (`btn_calibration`), статус калибровки |
| 8 | `scan` | Рамка окна с горизонтальной линией сканирования | Кнопка «Выбрать окно» (`btn_select_window`), авто-детекция |
| 9 | `map` | Сетка поля `3×5` (три ряда, вертикальные деления) | Кнопка «Датасет» (`btn_dataset`), плитка «Поле 3×5» |
| 10 | `record` | Двойной концентрический круг (внешнее кольцо + внутренняя точка) | Кнопка «Сырой кадр» (`btn_save_raw`), индикатор записи |
| 11 | `forward` | Иконка таймлайна / перемотки повтора (`>>` в рамке) | Кнопка «Повторы» (`btn_open_replay_ctrl`), вкладка «Матч» |
| 12 | `network` | Узлы графа / структура ассетов (3 узла со связями) | Кнопка «Сканер ассетов» (`btn_scan_assets`), раздел «Захват и доска» |
| 13 | `settings` | Строгая шестигранная шестерёнка с центральным кольцом | Кнопка «Настройки [Ctrl+,]», Авторазметка |
| 14 | `alert` | Треугольник предупреждения с восклицательным знаком | Баннер «Высокая угроза» / «Авто-пилот активен», ошибки захвата, Помощник уклонения |
| 15 | `boss` | Геометрическая корона / рогатый щит босса (минимализм, 4 линии) | Индикатор ближайшего босса, таймер босса, срез брони босса |
| 16 | `energy` | Лаконичная молния (`polyline` 5 точек) | Показатель `DPS`, блок «Способности» (герой / заклинание) |
| 17 | `link` | Два сцепленных звена цепи (45°) | Индикатор подключения к `WinRR.exe` / прямой памяти (`Direct Memory`) |
| 18 | `mana` | Геометрическая капля маны с внутренним бликом-штрихом | Плитка «Мана», мана соперника, стоимость призыва |
| 19 | `shield` | Строгий геральдический щит (5 вершин) | Индикатор защиты DPS-пешек (золотая аура `>= 3` ранг), режим «Только наблюдение» |
| 20 | `wave` | Двойная синусоидальная линия волны (2 гребня) | Плитка «Волна / Таймер», статус волны в Мини-HUD |

> **Итог по иконографии:** все 20 существующих ключей `assets/ui/icons/` полностью сохранены (обратная совместимость с `ui/icons.py` и `test_ui_icons.py`) и все 20 реально задействованы в интерфейсе — ни одной «мертвой» иконки.
