# Структура проекта

Актуальная карта репозитория: какие каталоги являются исходным кодом, что скомпилировано в `.pyc`/`.pyd`, что генерируется в рантайме и что безопасно пересобрать.

Правило по умолчанию: **если путь описан как «живые данные» — не удалять и не перемещать без подтверждения владельца.**

## 1. Верхний уровень

| путь | назначение | в git | удалять |
|---|---|---|---|
| `main.py` | точка входа, настройка Qt DLL, делегирует в `app.main` | да | нет |
| `app/` | `config.py`, `main.py`, `banner.py`, `skull_frames.py`, `telegram_bot.py` | да | нет |
| `vision/` | захват экрана, калибровка, CV-детекторы, `rank_model.npz` | да | нет |
| `ui/` | PyQt6-интерфейс, `in_game_overlay.py` (ESP), диалоги | да | нет |
| `game/` | домен: поле 3×5, `GameState`, `DiffTracker`, авто-контроллер и авто-фарм | да | нет |
| `ai/` | `move_evaluator.py`, `merge_policy.py`, `archetypes.py`, `imitation_learner.py` + `.pyc`-модули | частично (`*.py[cod]` в `.gitignore`) | нет |
| `data/` | SQLite (`assistant_history.sqlite3`), `recorder.py`, `training_logger.py`, `training_logs/`, `screenshots/` + `.pyc`-модули | частично | нет |
| `memory/` | read-only чтение доски и телеметрии из `WinRR.exe` (il2cpp) | да | нет |
| `rust_core/`, `rr_core.pyd` | нативное Rust-ускорение памяти, Expectimax и vision | `rust_core/` — да; `rr_core.pyd` — игнор (`*.pyd`) | нет |
| `models/` | ONNX/PyTorch классификаторы юнитов + списки классов | да | нет |
| `dataset/` | шаблоны юнитов (`units/`), ассеты (`game_assets/`), курированные выборки (`real_samples/`), др. наборы | частично | нет |
| `tests/` | pytest (74 файла `test_*.py` + `conftest.py` + `fixtures/`) | да | нет |
| `tools/` | 37 CLI-утилит: обучение, разметка, аудит, memory-пробы | да | нет |
| `assets/` | иконки UI (`ui/`) и видео-фон (`video/`) | да | нет |
| `packaging/` | `qt_runtime_hook.py` (в git) и `RushRoyaleAI.spec` (в `.gitignore` через `*.spec`) | частично | нет |
| `docs/` | `README.md`, `PROJECT_STRUCTURE.md`, `MEMORY.md`, `MERGE_AI_PLAN.md`, `ASSET_BRIEF.md`, `BUG_AUDIT_2026-10-27.md`, `README_EXE.txt` | да | нет |
| `reports/` | директория отчётов (`README.md`, `deck_readiness.json`; отчёты перегенерируются утилитами) | игнор (кроме `README.md`) | отчёты — да |
| `debug/` | `assistant.log`, `assistant_crash.log`, `mana/`, `summon/` | частично | временные артефакты — да |
| `config.json` | живой конфиг приложения (перезаписывается в рантайме) | да | нет |
| `config.json.bak` | автоматический бэкап конфига | игнор | да |
| `pytest.ini` | конфигурация `pytest` и разметка `slow` | да | нет |
| `START_*.bat`, `RushRoyaleAI.exe` | батники запуска (`START_ASSISTANT.bat`, `START_EXE.bat`, `START_PYTHON.bat`) и собранный `.exe` | `*.bat` — да; `*.exe` — игнор | нет |

## 2. Карта пакетов

### `app/`
- `config.py` — `AssistantConfig`, пути, миграции (по умолчанию `board_source = "MEMORY"`, `merge_mode = MANUAL`).
- `main.py` — парсер аргументов (`--mock`, `--window`, `--interval`, `--auto-start`, `--debug`, `--no-banner`), `QApplication`, `MainWindow`.
- `banner.py`, `skull_frames.py` — 60-кадровая 3D ASCII-анимация черепа при запуске в консоли.
- `telegram_bot.py` — опциональный сервис уведомлений/управления через Telegram.

### `vision/`
- `screen_capture.py`, `frame_buffer.py`, `frame_validator.py` — DXGI (`bettercam`) / `PrintWindow` захват и валидация кадров.
- `calibration.py` — калибровка вьюпорта и сетки поля.
- `board_detector.py` — сборка 15 клеток в CV-режиме.
- `unit_detector.py` — оценка занятости клетки (`EMPTY`/`UNKNOWN`); точное распознавание пешек берётся из памяти.
- `rank_detector.py` (ленивая загрузка `rank_model.npz`), `upgrade_detector.py`, `mana_detector.py`, `wave_detector.py`, `enemy_detector.py`.
- `dataset_manager.py`, `dataset_provenance.py`, `self_capture_detector.py`, `mock_generator.py`.

### `ui/`
- `main_window.py` — главное окно, управление записью, авто-режимами и кнопкой обучения по матчам.
- `in_game_overlay.py` — прозрачный click-through ESP-оверлей поверх `WinRR.exe`.
- `autolabel_dialog.py`, `asset_scanner_dialog.py`, `calibration_dialog.py`, `settings_dialog.py`, `labeling_dialog.py`, `window_picker_dialog.py`, `replay_view.py`.
- `game_preview_widget.py`, `debug_overlay.py`, `backdrop.py`, `video_background.py`, `theme.py`, `icons.py`, `toggle_switch.py`, `window_controls.py`, `qt_image.py`, `styles/cosmic.qss`.

### `game/`
- `board.py`, `cell.py`, `game_state.py`, `units.py` — модель доски 3×5, состояния матча и канонических слагов юнитов.
- `action.py`, `diff_tracker.py` — детекция действий игрока (`MERGE`, `SUMMON`, `UPGRADE`, `HERO_ABILITY`, `ABILITY`, `SWAP`, `CONSUME`) с таймером, маной и заполнением поля.
- `combat_tracker.py`, `match_session.py`, `state_quality.py`.
- `auto_controller.py`, `auto_farm.py` — автоматическое выполнение ходов через `SendInput` (`merge_mode: AUTO`) и цикл авто-фарма.

### `ai/`
- Исходники `.py`: `move_evaluator.py`, `merge_policy.py`, `archetypes.py`, `imitation_learner.py`.
- Скомпилированные модули `.pyc` без `.py`-исходников (не удалять): `shadow_ai.pyc`, `move_generator.pyc`, `board_simulator.pyc`, `boss_advisor.pyc`, `learning_engine.pyc`, `player_model.pyc`, `recommendation_engine.pyc`, `rules_engine.pyc`.

### `data/`
- Исходники `.py`: `recorder.py` (многопоточный пайплайн), `training_logger.py` (`MatchTrainingLogger`, `ReadOnlyInputTracker`).
- Скомпилированные модули `.pyc` без `.py`-исходников (не удалять): `database.pyc`, `mappers.pyc`, `replay_buffer.pyc`, `storage.pyc`, `watchdog.pyc`.
- Живые данные (не удалять): `assistant_history.sqlite3`, `training_logs/`, `screenshots/`.

### `memory/` и `rust_core/`
- `memory/`: `winmem.py` → `il2cpp.py` → `unity.py` → `board_reader.py` / `board_source.py` / `live_source.py` / `signals.py` / `hand.py` / `dps.py` / `damage_feed.py` / `enemy_health.py`, плюс `offsets.json`.
- `rust_core/src/lib.rs` → `rr_core.pyd` (используется в корне и в `memory/`).

### `tools/` (37 утилит)
- Данные и разметка: `extract_real_unit_dataset.py`, `extract_real_mana_dataset.py`, `extract_match_dataset.py`, `build_hybrid_dataset.py`, `generate_synthetic_dataset.py`, `audit_real_samples.py`, `reclassify_autolabels.py`, `import_review_batches.py`, `batch_autolabel.py`, `audit_deck.py`.
- Модели и обучение: `train_from_replays.py`, `train_unit_classifier.py`, `train_mobilenet_classifier.py`, `export_to_onnx.py`, `evaluate_unit_dataset.py`, `evaluate_mana_dataset.py`, `benchmark_models.py`, `simulate_self_play.py`.
- Ассеты и диагностика: `asset_scanner.py`, `extract_ui_icons.py`, `build_app_icon.py`, `capture_diagnostics.py`, `ability_probe.py`.
- Memory-диагностика (read-only): `rr_doctor.py`, `rr_live.py`, `rr_cells.py`, `rr_hand.py`, `rr_signals.py`, `rr_dps.py`, `rr_dpslive.py`, `rr_damagefeed.py`, `rr_healthprobe.py`, `rr_statprobe.py`, `rr_graph.py`, `rr_plan.py`, `rr_verify.py`, `rr_memdump.py`.

### `tests/` (74 файла `test_*.py`)
- `conftest.py` — общие фикстуры (offscreen Qt, пути).
- По умолчанию `pytest` запускает быстрый набор (`-m "not slow"` в `pytest.ini`).
- Модули с `pytestmark = pytest.mark.slow`: `test_calibration_stability.py`, `test_end_to_end_match_session.py`, `test_long_session_benchmark.py`, `test_pipeline_integrity.py`, `test_preview_overlay_stability.py`, `test_recording_stability.py`, `test_replay_stability.py`, `test_ui_customization.py`.

## 3. Что безопасно пересобирается

| артефакт | чем восстановить |
|---|---|
| `dataset/autolabel/runs/` | `python tools/batch_autolabel.py scan` |
| `dataset/real_samples/*_manifest.json` | `python tools/audit_real_samples.py --fix` |
| `reports/*.json`, `reports/*.csv` | `tools/evaluate_*.py`, `tools/audit_deck.py`, `tools/benchmark_models.py` |
| `data/models/*.npz` | `python tools/train_from_replays.py` или кнопка `ОБУЧИТЬ ИИ ПО МАТЧАМ` (каталог создаётся после обучения) |
| `__pycache__/`, `.pytest_cache/` | первый запуск Python / `pytest` |
| `config.json.bak` | автоматически пересоздаётся при сохранении `config.json` |

## 4. Политика git

Удалённый репозиторий подключён (`origin`), рабочая ветка — `backup-current-2026-11-23`. В git отслеживаются исходники `.py`, `rust_core/`, `assets/`, `models/`, `dataset/` (без сгенерированных кэшей `autolabel/`, `review_candidates/`), документация, тесты, `START_*.bat`, `config.json`, `pytest.ini` и `packaging/qt_runtime_hook.py`. Согласно `.gitignore` не хранятся скомпилированные артефакты (`*.py[cod]`, `*.pyd`, `*.exe`, `*.spec`), SQLite-база (`*.sqlite3`), скриншоты (`data/screenshots/`), отчёты (`reports/*.json`, `reports/*.csv`), логи и дампы `debug/*.log`, `debug/*.txt`, `debug/**/*.png`. (Локальные `.pyc`-модули в `ai/` и `data/` без `.py`-исходников также не отслеживаются git из-за правила `*.py[cod]`, поэтому их нельзя удалять локально.)
