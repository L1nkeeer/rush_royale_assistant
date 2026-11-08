# Rush Royale Assistant

Windows application that observes Rush Royale, reconstructs the player's
3×5 board, records confirmed actions and shows explainable move recommendations.

## Что это (кратко)

Локальный помощник для Rush Royale на Windows: смотрит на экран, находит поле 3×5,
распознаёт юнитов и их ранги, ведёт историю матчей в SQLite и показывает подсказки
по слияниям. Основной источник — пиксели экрана. Дополнительно есть
экспериментальный источник доски `MEMORY`: он читает объекты `WinRR.exe` через
read-only handle (см. раздел «Чтение доски из памяти игры»). Ни инъекций, ни
записи в процесс игры нет. По умолчанию ничего не нажимает (`merge_mode: MANUAL`).

**Пути:**

| путь | что внутри |
|---|---|
| `main.py` | точка входа (`python main.py`, `--mock` — прогон без игры) |
| `config.json` | живой конфиг: колода, `merge_mode`, калибровка, имя процесса игры |
| `app/` | загрузка конфига, логирование, запуск |
| `vision/` | захват экрана, калибровка, детекторы поля, юнитов, рангов, маны |
| `game/` | модель поля, состояние матча, авто-контроллер |
| `ai/` | легальные ходы, эвристики, профиль игрока |
| `data/` | SQLite-история (`assistant_history.sqlite3`), запись реплеев, `screenshots/<match>/` |
| `ui/` | PyQt6-интерфейс, окно AUTOLABEL |
| `memory/` | экспериментальное чтение доски из `WinRR.exe` (read-only) |
| `models/` | ONNX-классификатор юнитов (`mobilenet`) + список классов |
| `dataset/units/` | шаблоны юнитов для рантайм-матчинга; сюда пишет AUTOLABEL |
| `dataset/hybrid_training/` | генерируется `tools/build_hybrid_dataset.py`; в репозитории отсутствует |
| `tools/` | обучение, разметка, аудит колоды, оценка качества |
| `tests/` | pytest |
| `debug/` | `assistant.log` (ротация 10 МБ × 5) и crash-лог |
| `reports/` | отчёты оценки и готовности колоды |

Подробная карта пакетов, жизненный цикл датасета и правила уборки —
[`docs/PROJECT_STRUCTURE.md`](docs/PROJECT_STRUCTURE.md).

Input behaviour depends on `merge_mode`, and the default does not touch the game:

- `MANUAL` (default) — overlay recommendations only; no mouse or keyboard input.
- `SEMI_AUTO` — merges on the user's key/button press.
- `AUTO` — `game/auto_controller.py` drives the mouse through `SendInput`
  (humanised Bezier paths, F10 panic key). `auto_mode_enabled` is `false` in the
  shipped config; read the controller before turning it on.

## Current deck

The checked-in configuration is tuned for:

- Shaman
- Witch
- Clock of Power
- Cold Mage
- Priestess

The detector only compares occupied cells with units from this deck. The installed
game assets provide verified unit card references, a Gadget hero portrait, and
real-digit mana templates. The scanner reads all current `sprites*.bin` bundles,
including `sprites3.bin`, and resolves game aliases to project slugs.
The supplied deck crops are stored under `dataset/units/` as labeled training
examples for all five units. They cover the current visual style; independent
matches with other ranks and effects are still needed before readiness is certified.

During a match open **DEBUG → Unit Inspect**, double-click a cell, choose its true
unit and select **Save & Train**. Gather different ranks and visual effects from
separate matches. Run `python tools/audit_deck.py` to inspect readiness.

## Run

```powershell
python -m pip install -r requirements.txt
python main.py
```

Готовый EXE в репозитории не хранится: соберите его `build_single_exe.bat`
(или `build_exe.bat`), результат появится в `dist/RushRoyaleAI.exe`.

For a synthetic UI/pipeline run:

```powershell
python main.py --mock
```

Before starting a real match, use the calibration window if the game layout differs
from the stored normalized ROIs (`config.json` → `calibration`); they scale to the
captured client size. Select the match result before pressing
STOP so learning records a real WIN/LOSS/DRAW/ABANDONED value. Leaving it unchanged
stores UNKNOWN.

## Настройки (внешний вид, кнопки, захват)

Открываются тремя способами: кнопка **НАСТРОЙКИ** внизу левой панели, кнопка
**⚙ НАСТРОЙКИ** на вкладке DEBUG или `Ctrl+,`.

| Вкладка | Что настраивается |
|---|---|
| **Внешний вид** | 6 готовых тем, оттенок 0–359°, насыщенность, яркость фона, размер текста 80–140 %, плотность, видео-фон |
| **Кнопки** | какие элементы левой панели показывать, пресеты «Минимум / Стандарт / Всё видно», инструменты скрытых кнопок |
| **Захват и доска** | режим захвата (AUTO/DXGI/PrintWindow), источник доски (CV/память/авто), модель классификатора |
| **Прочее** | повторы в полном разрешении, папки логов/датасета/конфига, сброс |

Внешний вид, кнопки, режим захвата и источник доски применяются сразу и
пишутся в `config.json`; выбранная модель классификатора загрузится после
перезапуска приложения. Ключи: `ui_hue`, `ui_saturation`, `ui_brightness`,
`ui_font_scale`, `ui_density`, `hidden_buttons`, `capture_backend`,
`board_source`, `classifier_model`. Перекрашивается вся программа: тёмно-синие
поверхности, границы, акценты и ползунки едут за оттенком, а зелёная START,
красная STOP и светлый текст остаются на месте, чтобы не ломать привычные
сигналы.

`--interval` задаёт интервал сэмплирования зрения в миллисекундах и
пересчитывается в `vision_fps` (частота, с которой детектор получает кадры).
Частоту захвата определяет `capture_fps`, частоту опроса памяти —
`memory_poll_hz` (1–60, по умолчанию 10).

**Меньше кнопок.** Редкие действия (FRAME, REPLAY, SCAN) по умолчанию убраны с
левой панели: они доступны в `Настройки → Кнопки → Инструменты`. Там же
скрываются слияние, призыв, HUD и DATASET/CALIBRATION, если они не нужны —
горячие клавиши (`F7`, `F8`, `F9`, `Space`) продолжают работать независимо от
видимости кнопок.

## AUTOLABEL — offline dataset growth

`tools/batch_autolabel.py` walks the frames the recorder already saved, runs the
existing vision stack over them and stages `cell -> unit -> rank` candidates.
Nothing live is touched: the input is a folder of jpgs. Duplicates are filtered
by dHash against the current run *and* against `dataset/units`, and a cell only
re-stages when its reading actually changes. Full-resolution stills are trusted
from one frame (`votes_required = 1`); inside a clip a reading must survive
`--min-votes` sampled frames.

**Resolution matters.** Replay clips are written at capture resolution
(`replay_full_resolution`, default on), so a clip cell is the same ~67–80 px as
an `act_*_before/after` still. Clips from before that change were 278×480 with
~32 px cells; the scanner flags crops under 44 px (`MIN_TEMPLATE_PX`) as
`low_res` and refuses to confirm them unless you tick *разрешить кропы меньше
44px*. Those old clips were removed from `data/screenshots` during the 2026-10-28
cleanup; the crops moved out of the dataset remain in
`dataset/quarantine/lowres_20261020/`.

```powershell
python tools/batch_autolabel.py scan                  # all matches, stills only
python tools/batch_autolabel.py scan --newest 5
python tools/batch_autolabel.py scan --matches match_20261020_012753_08801f --stride 2
python tools/batch_autolabel.py stats
python tools/batch_autolabel.py accept --min-conf 0.95 --units shaman witch
```

The queue lives in `dataset/autolabel/runs/<run_id>/queue.json` and crops stay
staged until something confirms them: **DEBUG → AUTOLABEL (офлайн-разметка)**
(Enter confirm, Del reject, unit/rank editable) or `accept` above. Confirmed
crops land in `dataset/units/<unit>/template_<ts>__al.png` with a `match_id`
sidecar, so `tools/audit_deck.py` counts them as independent captures instead of
unprovenanced pool material.

## Переобучение классификатора юнитов

Три шага, строго по порядку (~4–5 минут на CPU):

```powershell
python tools/generate_synthetic_dataset.py   # 20 юнитов + empty -> dataset/synthetic_training
python tools/build_hybrid_dataset.py         # реальные кропы + синтетика -> dataset/hybrid_training
python tools/train_mobilenet_classifier.py   # -> models/unit_classifier_mobilenet.onnx
```

`build_hybrid_dataset.py` пропускает кропы меньше 44 px и пишет в лог, сколько
пропустил: размытый кроп 30×30 не «учит» силуэт, а приучает модель считать
любое пятно ColdMage. Старые клипы 278×480 давали именно такие кропы — они
лежат в `dataset/quarantine/lowres_20261020/`.

`dataset/units` на 28.10.2026 содержит только пять колодных юнитов и `empty`
(6 папок, ≈1670 файлов; число меняется по мере разметки). Классификатор
выпускается на 21 класс, поэтому
переобучение только из этой папки не воспроизведёт все классы: остальные даёт
`generate_synthetic_dataset.py`, а `build_hybrid_dataset.py` смешивает их с
реальными кропами.

Прежняя модель сохраняется в `models/backup_<дата>/` — вернуть её можно простым
копированием трёх файлов (`unit_classifier_mobilenet.onnx`, `.pt`,
`unit_classes_mobilenet.json`) на место. `models/backup_20261020_eval97/` —
историческая копия: «eval97» в имени относится к прошлому замеру, в метаданных
у неё `best_val_acc: 0.9981`, и это валидация на синтетике/гибриде, а не
held-out на реальных кропах.

## Data and replay

- `data/assistant_history.sqlite3` contains matches, states, actions and comparisons.
- `data/screenshots/<match>/` contains before/after action images.
- `data/screenshots/<match>/replays/<action>/` contains the rolling replay clip.
- `dataset/units/<unit>/template_*.png` contains manually verified templates.
- `dataset/quarantine/` holds crops that were pulled out of `dataset/units`
  (e.g. `lowres_20261020/` — everything under 44 px). Nothing is deleted: put
  the files back into `dataset/units/<unit>/` if you disagree with the move.
- `tests/fixtures/mana_27757.png` is a regression crop for the mana OCR path.
- `tests/fixtures/real_deck_game.png` covers a full board with Shaman and Witch
  side by side, preventing the reported class mix-up from returning.
- `reports/` contains reproducible quality and readiness reports.

State events are stored for diagnosis but are not counted as player actions. Shadow
AI compares both the player move and recommendation on the same pre-action state.
Its values are heuristic points, not measured damage or predicted victory.

## Чтение доски из памяти игры (`memory/`)

Экспериментальный источник доски без CV: читает объекты il2cpp из `WinRR.exe`.
Подключается к приложению как переключаемый источник доски.

**Как включить:** `НАСТРОЙКИ` (⚙ внизу слева или `Ctrl+,`) → `Захват и доска` →
`Источник доски`. Текущее состояние видно на вкладке `DEBUG` в строке `Память:`.

- `CV (камера)` — как раньше, всё по скриншотам (значение по умолчанию в коде);
- `Память (WinRR.exe)` — доска из памяти игры, точные юнит и ранг;
- `Авто (память → CV)` — сейчас ведёт себя так же, как `Память`: пока память не
  готова, остаётся CV. Режимы различаются только названием.

В `config.json` этого дерева стоит `board_source: MEMORY`, то есть приложение
сразу пытается читать память. Вернуть чисто пиксельный режим — выбрать
`CV (камера)`.

Выбор сохраняется в `config.json` → `board_source` и применяется сразу, без
перезапуска. Строка `Память:` под переключателем показывает состояние:
`подключение… (≈20 с)`, `15 юнитов, 4.1 мс`, `ошибка: …`,
`готово, доски нет (меню/загрузка)`.

Что именно подменяет память (см. `MemoryBoardSource.apply_to`):

- **доска** — всегда, как только снимок готов;
- **мана и волна** — когда свежий (`< 1.5 с`) снимок `GameScreen`;
- **рука, цена призыва, `can_spawn`** — когда свежий снимок руки;
- **урон по юнитам** (`pawn_damage`) — всегда, включая пустой случай.

Таймер матча, босс, состояние экрана и сбор датасета остаются на CV, поэтому
AUTOLABEL и статистика не меняются. Если память пустая (меню, загрузка, конец
матча) или снимок старше 1.5 с, значения не подменяются — остаётся CV, а статус
пишет `(пока CV)`.

Если поле маны в памяти залипнет на одном значении, автоматический призыв
останавливается: после трёх кликов без изменения маны `can_summon` отвечает
`Mana is not updating`, а после 30 с без действий пропускается один пробный
клик. Это защита от повтора `summon click (repeated 64x)`, который случился
28.10 на замороженном `11791`. Блок снимается сам, как только значение маны
сдвинется.

- `memory/live_source.py` — фоновый поток чтения: `connect()` и редкие обходы
  кучи (до ~3 с) не попадают в vision-поток, тот получает готовую копию доски.
- `memory/winmem.py` — процесс, регионы, чтение. Хэндл открывается **только на чтение**
  (`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`), `write()` отказывает без `write=True`.
- `memory/il2cpp.py` — поиск классов по именам, поля, массивы, обход инстансов.
  Классы ищутся по строкам метаданных, а не по жёстким адресам, поэтому патч игры
  ломает только имена полей, а не смещения.
- `memory/offsets.json` — **имена** классов и полей (`BoardSlotController`,
  `PawnController`, `<HZHM>`, `_mergeText` …), без числовых адресов.
- `memory/board_reader.py` — `connect()` → `groups()` → `read_units()`.
- `memory/board_source.py` — `BoardMemorySource.update()` отдаёт `game.board.Board`,
  то есть формат тот же, что у CV-детектора.
- `tools/rr_memdump.py` — разведка: `classes`, `fields <Class>`, `board --groups`, `link`.

Откуда берутся данные:

| что | откуда | стоимость |
| --- | --- | --- |
| доска (кто чей) | `BoardSlotController` + `_slotController` + текст ника | один обход памяти, ~3 с |
| ранг юнита | `SlotController._mergeText` → `TextMeshProUGUI.m_text` | ~3 чтения на клетку |
| тип юнита | имя нативного объекта пауна (`PawnMageCold(Clone)`), а не `HZHB` | ~4 чтения на клетку |
| адрес пауна | `SlotController.<HZSJ>` → `PawnController` | 1 чтение |

`HZHB` — идентификатор инстанса **на матч**, а не тип юнита: его значения меняются
от матча к матчу, поэтому `type_ids` в `offsets.json` бесполезен и оставлен пустым.
Имя префаба переводится в наш слаг через `game.units.slug_from_animation`
(`PawnMageCold(Clone)` → `coldmage`), чтобы совпадало с колодой, CV и папками датасета.

Замеры на живом клиенте (после оптимизаций):

```text
open process (read-only)      30–50 мс
connect (поиск классов + прогрев)  12–23 с   ← один раз за запуск
groups() первый раз           ~2–3 с     ← обход памяти за объектами досок
groups() дальше               ~1 мс      ← доски переиспользуются
read_units()                  p50 4 мс, p90 5 мс, max ~50 мс
read_units(exhaustive=True)   ~3 с       ← только для снимка/CLI
```

`read_units()` в рабочем режиме не сканирует память вообще: клетка читается через
`<HZSJ>` (паун) и `_mergeText` (ранг). Если паун только что заспавнился и ссылки
ещё нет, чтение повторяется через 3 мс; обход кучи включается максимум раз в
3 секунды и только если без него не обойтись. `connect()` прогревает кэши, чтобы
первое живое чтение не платило за сканирование.

Ограничения, которые ещё не закрыты:

- `connect()` упирается в два полных обхода памяти (поиск строк ~6.5 с, поиск
  указателей ~8.5 с). Указатели ищутся только в записываемых страницах, с
  автоматическим откатом на полный проход, если класс не нашёлся.
- Если у клетки пуст `<HZSJ>`, её имя подхватывается из кэша прошлых тиков либо
  из одного обхода кучи; в первые секунды матча одна-две клетки могут быть
  пропущены в отдельном тике.
- Доски прошлых матчей остаются в куче и тоже показывают ранг. Живая доска
  отличается тем, что за паунами стоит читаемый префаб, поэтому `pick_board()`
  сортирует доски по числу «живых» клеток, а ник игрока задан в
  `offsets.json` → `player_name` (сейчас `Мясник из Кении`). После смены ника
  поправь это поле, иначе выбор доски снова станет приблизительным.

Проверка без записи в игру:

```powershell
python tools/rr_memdump.py board --groups
python tools/rr_memdump.py fields SlotController
```

## Verification

```powershell
python -m pytest tests -q
python -m pytest tests -q -m slow
python tools/evaluate_unit_dataset.py
python tools/evaluate_unit_dataset.py --deck
python tools/evaluate_mana_dataset.py
python tools/audit_deck.py
python tools/capture_diagnostics.py
```

`-m slow` — GUI и интеграционные тесты. Они создают настоящее окно, а
`tests/test_acceptance_condition.py` подключается к уже открытому окну игры,
если оно есть; на машине без игры этот тест пропускается.

### What the unit numbers mean

`tools/evaluate_unit_dataset.py` splits by **capture**, not by sample: a crop is
grouped by real match id, live session id, or the captured-frame batch it was
exported from. A capture never straddles train/test, and near-identical re-exports
of a holdout crop are removed from training (dHash, not just byte equality).

Crops whose capture cannot be established — hand-sorted photo folders such as
`RushRoyale_AI_Photos/board`, and legacy templates with a stripped sidecar — are
**training material only**. They are never scored, because there is no way to prove
they did not also train the detector.

The report therefore states three things plainly:

- `provenance_summary` — how many crops came from a match / session / frame / pool.
- `certification` — how much held-out coverage exists per unit versus the required
  50 crops, and how many independent captures back it.
- `rates_publishable` — `false` means the held-out set is too small to publish a
  percentage at all; counts are reported and every rate reads `N/A`.

Run `python tools/audit_deck.py` for the same rules expressed as deck readiness, and
`python tools/benchmark_models.py` for latency plus a *training-set ceiling* — that
file says `TRAIN_SET_CEILING` in its output because those crops trained the model.

To add certifiable data: start a recording, open **DEBUG → Unit Inspect**, and save
each cell's true unit during the match. The crop is stamped with its live
`match_id` (`ui/main_window.py` builds `dlg.provenance`,
`vision/dataset_manager.py::label_unit_crop` writes the sidecar), which is what
makes it count as independent evidence.

Dataset evaluation splits by match, trains only on its training split and removes
byte-identical images from training when they occur in validation or test data.

Состояние на 28.10.2026: `reports/deck_readiness.json` (от 27.10) отвечает на
узкий вопрос — есть ли у каждого колодного юнита ≥50 пригодных кропов и хотя
бы один независимый захват. Он говорит `READY` (55–145 кропов на юнит,
16–18 захватов), но точность не измеряет. Публиковать по нему нельзя:
`reports/deck_evaluation.json` всё ещё `rates_publishable: false`, а
`reports/unit_evaluation.json` — `acceptance_status: INSUFFICIENT_DATA`
(4 held-out кропа, 0–1 на юнит при норме 50). Отчёты датированы 20–27.10 и
после последних сканов/разметки не пересобирались.

## Source layout

- `app/`: configuration and entrypoint
- `vision/`: capture, calibration and recognition
- `game/`: board, state and action inference
- `data/`: SQLite persistence, replay and workers
- `ai/`: legal moves, heuristic scoring and player profile
- `ui/`: PyQt6 interface
- `memory/`: read-only board and state reader for `WinRR.exe`
- `tools/`: maintained diagnostics and dataset evaluation
- `tests/`: unit, integration and live smoke tests

## Структура проекта

- `app`, `ai`, `vision`, `ui`, `data`, `game`, `memory`, `models` — исходный код приложения.
- `dataset` — рабочий датасет и игровые ассеты.
- `tools` — утилиты подготовки и проверки данных.
- `tests` — тесты.
- `data`, `debug`, `reports` — результаты работы, логи и отчёты.
- `docs` — аудит багов, устройство чтения памяти, бриф по ассетам.
- `packaging` — настройки сборки PyInstaller.
- `build` и `dist` — результаты сборки.
- `main.py`, `config.json` и BAT-файлы оставлены в корне для быстрого запуска.
