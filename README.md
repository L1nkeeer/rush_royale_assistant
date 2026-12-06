# RUSHCODE — Rush Royale AI Assistant

![RUSHCODE Preview](docs/media/rushcode_preview.png)

Локальный Windows-ассистент для **Rush Royale**: в реальном времени читает состояние матча из памяти `WinRR.exe` (read-only), рассчитывает оптимальные ходы с Rust-ускорением (`rr_core`), рисует клик-сквозной ESP-оверлей поверх окна игры, помогает уклоняться от атак боссов (`DodgeHelper`), поддерживает автопилот и авто-фарм.

![RUSHCODE Showcase](docs/media/rushcode_showcase.gif)

---

## Что умеет и как работает

- **Чтение состояния игры (`memory/` + `vision/`):**
  - **Основной источник (`board_source: MEMORY`)**: read-only чтение il2cpp-объектов `WinRR.exe` (`OpenProcess` только с `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`, без инъекций и записи в память). Читает доску 3×5, ранги, юнитов, ману, волну, руку, цену призыва, урон по клеткам (`pawn_damage`), стаки (Утильщик `0/4`, Мечи и др.), перезарядки героя/заклинания, HP врагов и данные оппонента.
  - **CV по экрану (`vision/`)**: захват через DXGI Desktop Duplication (`bettercam`) или `PrintWindow`, детекторы поля, рангов (ленивая загрузка `vision/rank_detector.py`), маны, волн и боссов.
- **Тактический ИИ и Rust-ускорение (`ai/`, `rust_core/`):**
  - `rust_core` (`rr_core.pyd`): нативный Rust-модуль для быстрого сканирования памяти (`scan_process_strings_py`, `scan_process_pointers_py`, `batch_read_ranks_py`), оценки ходов и 2-шагового поиска Expectimax (`expectimax_tree_search`, `evaluate_board_moves`) + траекторий мыши (`generate_human_path`).
  - `ai/move_evaluator.py`, `ai/merge_policy.py`, `ai/archetypes.py`: многофакторная оценка ходов с защитой ключевых позиций архетипов (Культист, Инквизитор, Танцовщица клинков, Монах, Джинн и др.) и блокировкой преждевременного съедания Утильщиком при свободном месте на доске.
- **Прозрачный игровой оверлей ESP (`ui/in_game_overlay.py`):**
  - Прозрачное click-through окно (`WS_EX_TRANSPARENT`) поверх `WinRR.exe`, активируется после нажатия `START` (переключение `F6`).
  - Показывает до 3 рекомендаций сразу: основную и альтернативные стрелки слияния, подсветку кнопок `ПРИЗВАТЬ` (`SUMMON`), `ГЕРОЙ` (`HERO_ABILITY`), `ЗАКЛИНАНИЕ` (`ABILITY`), `АПГРЕЙД` (`UPGRADE`), ауру ключевых пешек, подсказку уклонения от боссов (`УДАР`), счётчики Утильщика (`0/4`) и Меча, ДПС по клеткам, счётчик призывов `+N` и срез брони босса.
- **Полная запись матчей и обучение по играм (`data/training_logger.py`, `ai/imitation_learner.py`):**
  - В SQLite (`data/assistant_history.sqlite3`) и JSONL-траектории (`data/training_logs/<match_id>.jsonl`) пишутся действия игрока (`MERGE`, `SUMMON`, `UPGRADE`, `HERO_ABILITY`, `ABILITY`, `SWAP`, `CONSUME`) и осознанные паузы (`WAIT`) с точным таймером матча (`MM:SS`), маной, заполнением доски (`X/15`, `%`), стаками, пассивным треком кликов/перетаскиваний (`ReadOnlyInputTracker`) и отложенным эффектом по ДПС (`+5с`/`+15с`).
  - Кнопка **`ОБУЧИТЬ ИИ ПО МАТЧАМ`** во вкладке `MATCH` (или CLI `python tools/train_from_replays.py`) обучает PyTorch MLP / NumPy-политику по колодам (при наличии достаточных записей сохраняет модель в `data/models/*.npz`) и подключает её в `MoveEvaluator`.
- **Режимы управления (`merge_mode`):**
  - В коде (`app/config.py`) по умолчанию: `board_source = "MEMORY"`, `merge_mode = MANUAL`, `auto_mode_enabled = False`.
  - В текущем `config.json` репозитория: `board_source: "MEMORY"`, `merge_mode: "AUTO"`, `auto_mode_enabled: false`, `deck_units: []`, `deck_archetype: "AUTO"`.
  - `MANUAL` — только подсказки на оверлее и в окне, без кликов; `SEMI_AUTO` — шаг по нажатию горячей клавиши; `AUTO` — управление мышью через `SendInput` (`game/auto_controller.py`, экстренная остановка `F10`, переключение `F9`).

---

## Быстрый запуск

```powershell
python -m pip install -r requirements.txt
python main.py
```

Доступные варианты запуска:
- `START_PYTHON.bat` / `python main.py` — запуск из исходников (при запуске в терминале проигрывается 60-кадровая 3D ASCII-анимация черепа из `app/banner.py` + `app/skull_frames.py`).
- `python main.py --no-banner` — запуск без консольной 3D-анимации.
- `python main.py --mock` — синтетический прогон интерфейса и пайплайна без запущенной игры.
- `python main.py --window "Rush Royale" --interval 67 --auto-start --debug` — дополнительные CLI-флаги (`--interval` пересчитывается в `vision_fps`).
- `START_EXE.bat` / `Rushcode.exe` / `START_ASSISTANT.bat` — запуск собранного исполняемого файла (конфигурация `onedir`-сборки PyInstaller лежит в `packaging/Rushcode.spec`, при наличии папки `dist/Rushcode/` батники подхватывают её автоматически; чистая сборка для передачи другим пользователям запускается через `python tools/build_rushcode_exe.py`).

### Основные горячие клавиши

| Клавиша | Действие (из `config.json`) |
|---|---|
| `F6` | Включить / выключить игровой оверлей ESP |
| `F7` | Одиночный призыв (`SUMMON`) |
| `F8` | Одиночное слияние (`MERGE`) |
| `F9` | Переключить `MANUAL` ↔ `AUTO` |
| `F10` | Экстренная остановка авто-действий (`Panic Stop`) |
| `Ctrl+,` | Открыть окно настроек |

---

## Настройки (`Ctrl+,`)

Открываются кнопкой **НАСТРОЙКИ** в интерфейсе или по `Ctrl+,`:

| Вкладка | Что настраивается |
|---|---|
| **Внешний вид** | Темы, оттенок (`ui_hue`), насыщенность, яркость, масштаб текста (`ui_font_scale`), плотность (`ui_density`), видео-фон |
| **Кнопки** | Видимость элементов левой панели (`hidden_buttons`), пресеты и инструменты |
| **Горячие клавиши** | Назначение биндов (`F6`–`F10`) и управление режимами с клавиатуры |
| **Оверлей (ESP)** | Включение оверлея, толщина/прозрачность, архетип (`AUTO`, `CULTIST`, `BLADE_DANCER`, `INQUISITOR`, `MONK`, `DEMON_HUNTER`, `GENERAL`) и индикаторы |
| **Захват и доска** | Режим захвата (`AUTO` / `DXGI` / `PrintWindow`), источник доски (`MEMORY` / `CV` / `AUTO`), классификатор (`unitcnn` / `mobilenet`) |
| **Прочее** | Параметры повторов, директории данных/логов и сброс |

---

## Чтение памяти игры (`memory/`)

- `memory/live_source.py` — фоновый поток чтения (`memory_poll_hz`, по умолчанию `10.0`), отдаёт готовые снимки доски без блокировки UI.
- `memory/winmem.py` — работа с процессами Windows только на чтение (`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`).
- `memory/il2cpp.py` — поиск классов/полей по метаданным; `memory/offsets.json` хранит имена классов/полей (включая `player_name`, сейчас `Мясник из Кении` — при смене ника в игре нужно обновить).
- `memory/board_reader.py`, `memory/board_source.py`, `memory/signals.py`, `memory/hand.py`, `memory/dps.py`, `memory/damage_feed.py`, `memory/enemy_health.py` — специализированные читатели доски, сигналов матча, руки, урона и здоровья врагов.
- Диагностика памяти без записи в игру:
  ```powershell
  python tools/rr_doctor.py
  python tools/rr_memdump.py board --groups
  python tools/rr_memdump.py fields SlotController
  ```

---

## Данные, обучение и инструменты (`data/`, `dataset/`, `tools/`)

- `data/assistant_history.sqlite3` — база матчей, состояний, действий и оценок Shadow AI.
- `data/training_logs/<match_id>.jsonl` — детальные траектории решений (`decision` + `WAIT` + `dps_after_5s`/`15s`).
- `data/models/` — обученные модели имитации `*.npz` (директория создаётся после первого обучения через `train_from_replays.py`).
- `data/screenshots/<match_id>/` — скриншоты действий (если включено `save_action_screenshots`).
- `dataset/units/` — проверенные шаблоны кропов (`clock`, `coldmage`, `empty`, `priestess`, `shaman`, `witch`).
- `models/` — ONNX/PyTorch классификаторы юнитов (`unit_classifier_mobilenet.onnx`, `unit_classifier.onnx` и классы `.json`), `vision/rank_model.npz` — модель рангов.
- Полезные CLI-скрипты в `tools/` (часть с `--help`, а `evaluate_mana_dataset.py`, `capture_diagnostics.py`, `audit_deck.py` запускаются напрямую):
  ```powershell
  python tools/train_from_replays.py
  python tools/batch_autolabel.py stats
  python tools/audit_deck.py
  python tools/evaluate_unit_dataset.py
  python tools/evaluate_mana_dataset.py
  python tools/capture_diagnostics.py
  ```

---

## Тестирование

По умолчанию в `pytest.ini` включён фильтр `-m "not slow"`:

```powershell
python -m pytest -q                    # быстрый прогон (без slow)
python -m pytest -m slow -q            # тяжёлые UI/интеграционные тесты
python -m pytest -o "addopts=" -q      # все тесты целиком
```

---

## Структура проекта

| Путь | Назначение |
|---|---|
| `main.py` | Точка входа, настройка Qt DLL и запуск `app.main:main` |
| `config.json` | Текущая пользовательская конфигурация (калибровка, хоткеи, оверлей, режимы) |
| `rr_core.pyd`, `rust_core/` | Скомпилированное Rust-расширение и его исходники (`rust_core/src/lib.rs`) |
| `app/` | Конфиг (`config.py`), точка входа (`main.py`), 3D ASCII-баннер (`banner.py`, `skull_frames.py`), Telegram-бот (`telegram_bot.py`) |
| `ai/` | Оценка ходов (`move_evaluator.py`), правила слияний (`merge_policy.py`), архетипы (`archetypes.py`), обучение на повторах (`imitation_learner.py`) + скомпилированные `.pyc`-модули (`shadow_ai.pyc`, `move_generator.pyc`, `board_simulator.pyc`, `boss_advisor.pyc`, `learning_engine.pyc`, `player_model.pyc`, `recommendation_engine.pyc`, `rules_engine.pyc`) |
| `game/` | Доска и клетки (`board.py`, `cell.py`, `game_state.py`), трекер действий (`diff_tracker.py`, `action.py`), трекер боя (`combat_tracker.py`), сессия (`match_session.py`), оценка качества (`state_quality.py`), авто-контроллер и авто-фарм (`auto_controller.py`, `auto_farm.py`) |
| `memory/` | Read-only чтение памяти `WinRR.exe` (`live_source.py`, `board_reader.py`, `offsets.json` и др.) |
| `vision/` | Захват экрана (`screen_capture.py`) и CV-детекторы (`board_detector.py`, `unit_detector.py`, `rank_detector.py`, `mana_detector.py`, `wave_detector.py`, `enemy_detector.py`, `upgrade_detector.py`, `calibration.py`) |
| `data/` | Рекордер (`recorder.py`), логгер обучения (`training_logger.py`), SQLite и вспомогательные `.pyc`-модули (`database.pyc`, `mappers.pyc`, `replay_buffer.pyc`, `storage.pyc`, `watchdog.pyc`) |
| `ui/` | PyQt6-интерфейс (`main_window.py`), прозрачный ESP-оверлей (`in_game_overlay.py`), превью доски, диалоги настроек и разметки |
| `tools/` | Диагностика памяти, сбор датасетов, обучение классификаторов и imitation-модели |
| `tests/` | Автотесты (`pytest`: 74 `test_*.py`, включая 8 модулей с `pytest.mark.slow`) |
| `docs/` | Документация (`README.md`, `PROJECT_STRUCTURE.md`, `MEMORY.md`, `MERGE_AI_PLAN.md`, `ASSET_BRIEF.md`, `BUG_AUDIT_2026-10-27.md`, `README_EXE.txt`) |
| `packaging/` | Спецификация PyInstaller (`Rushcode.spec`, `qt_runtime_hook.py`) |
| `Rushcode.exe`, `START_*.bat` | Собранный бинарник и батники запуска (`START_ASSISTANT.bat`, `START_EXE.bat`, `START_PYTHON.bat`) |
| `debug/`, `reports/` | Runtime-логи (`assistant.log`, `assistant_crash.log`) и отчёты оценки (`reports/README.md`) |
