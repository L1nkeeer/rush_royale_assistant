# Структура проекта

Документ для того, кто открывает дерево после перерыва (человек или агент).
Здесь три вещи, которых нет в `README.md`: что является исходником, что
генерируется и что можно удалить без потери данных.

Правило по умолчанию: **если путь описан как «живые данные» — не удалять и не
перемещать без явного подтверждения владельца.** Всё остальное в разделе
«Безопасно удалить» восстановимо командой из третьей колонки.

## 1. Верхний уровень

| путь | назначение | в git | удалять |
|---|---|---|---|
| `main.py` | точка входа, делегирует в `app.main` | да | нет |
| `app/` | загрузка `config.json`, логирование, старт окна | да | нет |
| `vision/` | захват экрана, калибровка, детекторы поля/юнитов/рангов/маны | да | нет |
| `ui/` | PyQt6: главное окно, AUTOLABEL, калибровка, реплеи | да | нет |
| `game/` | домен: поле 3×5, `GameState`, авто-контроллер | да | нет |
| `ai/` | легальные ходы, эвристики, рекомендации, Shadow AI | да | нет |
| `data/` | SQLite, рекордер, реплей-буфер, хранилище скриншотов | да | нет |
| `memory/` | read-only чтение доски из `WinRR.exe` (il2cpp) | пока нет | нет |
| `models/` | ONNX/PyTorch классификатор юнитов + списки классов | да | нет |
| `dataset/` | шаблоны юнитов, эталонные ассеты, живые кропы | частично | по разделу 3 |
| `tests/` | pytest, 63 файла `test_*.py` + `conftest.py` | да | нет |
| `tools/` | обучение, разметка, аудит, memory-пробы (28 файлов) | да | нет |
| `assets/` | иконки, постер, фоновое видео | да | нет |
| `packaging/` | `RushRoyaleAI.spec`, `qt_runtime_hook.py` | да | нет |
| `docs/` | этот документ, `MEMORY.md`, аудит багов, бриф ассетов | частично | нет |
| `reports/` | отчёты оценки моделей и готовности колоды | игнор | да (перегенерируются) |
| `debug/` | логи, падения детекторов, тестовый кадр | игнор | почти всё (см. 5) |
| `data/screenshots/` | записи матчей, 1.6 ГБ | игнор | нет |
| `config.json` | живой конфиг приложения (перезаписывается в рантайме) | да | нет |
| `config.json.bak` | бэкап, который пишется при сохранении конфига (лежит в корне) | игнор | да |
| `pytest.ini` | fast/slow-разметка тестов | да (добавить) | нет |
| `*.bat` | запуск и сборка EXE | да | нет |
| `_archive/` | убранные из работы, но не удалённые файлы | игнор | нет |
| `.agents/` | правила и плагины агентов | да | нет |
| `.initial_env/` | venv агента, сам себя игнорирует | игнор | да |

## 2. Карта пакетов

### `app/`
- `config.py` — `AssistantConfig`, пути (`application_root`, `resource_root`), миграции.
- `main.py` — сборка `QApplication`, главное окно.
- `__init__.py` — версия пакета.

### `vision/`
- `screen_capture.py`, `frame_buffer.py`, `frame_validator.py` — захват и валидация кадров.
- `calibration.py` — калибровка вьюпорта и сетки поля.
- `board_detector.py`, `cell`-логика в `game/` — сборка 15 клеток.
- `unit_detector.py` — только занятость клетки (EMPTY/UNKNOWN); распознавание пешек по картинке удалено, идентичность пешек — из памяти.
- `rank_detector.py`, `upgrade_detector.py`, `mana_detector.py`, `wave_detector.py`, `enemy_detector.py`.
- `dataset_manager.py` — запись кропов, сайдкары, `capture_review_snapshot`.
- `dataset_provenance.py` — происхождение кропа (`label_source`, `match_id`, `verified`).
- `recursion_detector.py`, `self_capture_detector.py` — защита от захвата собственного окна.
- `mock_generator.py` — синтетические кадры для `--mock`.

### `ui/`
- `main_window.py` — главное окно и почти все кнопки.
- `autolabel_dialog.py` — очередь AUTOLABEL (чтение `queue.json`, accept/reject).
- `calibration_dialog.py`, `settings_dialog.py`, `labeling_dialog.py`, `window_picker_dialog.py`.
- `game_preview_widget.py`, `debug_overlay.py`, `backdrop.py`, `video_background.py`.
- `theme.py`, `icons.py`, `toggle_switch.py`, `window_controls.py`, `qt_image.py`.
- `replay_view.py` — просмотр записанных матчей.
- `styles/cosmic.qss` — стили.

### `game/`
- `board.py`, `cell.py`, `game_state.py` — модель состояния.
- `units.py` — канонические slug'и юнитов, общие для UI, CV и отчётов.
- `action.py`, `diff_tracker.py` — действия и стабилизация между кадрами.
- `match_session.py`, `state_quality.py` — сессия и оценка качества состояния.
- `auto_controller.py` — `SendInput`, только при `merge_mode: AUTO`.

### `ai/`
- `rules_engine.py`, `move_generator.py`, `move_evaluator.py`, `recommendation_engine.py`.
- `board_simulator.py`, `boss_advisor.py`, `archetypes.py`.
- `player_model.py`, `learning_engine.py`, `shadow_ai.py`.

### `data/`
- `database.py`, `mappers.py` — SQLite и преобразование домена.
- `recorder.py` — decoupled pipeline, `current_match_id`, запуск/остановка записи.
- `replay_buffer.py`, `storage.py`, `watchdog.py`.

### `memory/`
Экспериментальный источник доски `MEMORY` (read-only, без инъекций):
`winmem.py` → `il2cpp.py` → `unity.py` → `board_source.py`/`hand.py`/`signals.py`/`dps.py`.
`tools/rr_*.py` — консольные пробы к этим модулям.

### `tools/`
- Данные: `extract_real_unit_dataset.py`, `extract_real_mana_dataset.py`, `extract_match_dataset.py`,
  `build_hybrid_dataset.py`, `generate_synthetic_dataset.py`, `audit_real_samples.py`,
  `reclassify_autolabels.py`, `import_review_batches.py`, `batch_autolabel.py`.
- Модели: `train_unit_classifier.py`, `train_mobilenet_classifier.py`, `export_to_onnx.py`,
  `evaluate_unit_dataset.py`, `evaluate_mana_dataset.py`, `benchmark_models.py`.
- Ассеты и UI: `asset_scanner.py`, `extract_ui_icons.py`, `build_app_icon.py`, `capture_diagnostics.py`.
- Аудит: `audit_deck.py`, `simulate_self_play.py`.
- Memory-пробы: `rr_live.py`, `rr_cells.py`, `rr_hand.py`, `rr_signals.py`, `rr_dps.py`,
  `rr_verify.py`, `rr_memdump.py`.

### `tests/`
- `conftest.py` — общие фикстуры (offscreen Qt, пути).
- Быстрый набор — всё, что без маркера.
- `pytestmark = pytest.mark.slow` — сборка реального `MainWindow`, длинные soak-циклы,
  реплеи записанных сессий (`test_ui_customization.py`, `test_calibration_stability.py`,
  `test_long_session_benchmark.py`, `test_end_to_end_match_session.py`,
  `test_acceptance_condition.py`, `test_audit_fixes_2026_10.py`).

## 3. Жизненный цикл данных

```
data/screenshots/<match>/            запись рекордера (живые данные, не в git)
        │  кнопка снапшота в бою
        ▼
dataset/real_samples/review_candidates/<ts>/
        review_manifest.json         PENDING_MANUAL_REVIEW, match_id, frame_id
        │  python tools/import_review_batches.py
        ▼
dataset/autolabel/runs/imported_<ts>/queue.json
        │  DEBUG → AUTOLABEL: accept / reject
        ▼
dataset/units/<unit>/<name>.png + <name>.json   ← единственный источник шаблонов
        │  tools/audit_real_samples.py --fix
        ▼
dataset/real_samples/units_manifest.json
dataset/real_samples/mana_manifest.json
```

Правила, которые нельзя нарушать:

1. Живое предсказание **никогда** не пишется напрямую в `dataset/units` — только
   через AUTOLABEL/`accept_candidate` с сайдкаром.
2. `label_source: auto_threshold` — не подтверждено человеком; в сертификацию не идёт.
3. Кроп без `match_id` годится для обучения, но не для сертификации распознавания.
4. Манифесты производные: их пересобирают из диска (`audit_real_samples.py --fix`),
   а не восстанавливают удалённые кропы.
5. Кропы не удаляются автоматикой. `dataset/quarantine/` — ручная зона для мусора.

### Каталоги `dataset/`

| путь | что это | в git |
|---|---|---|
| `game_assets/` | эталонные спрайты и `meta.json` по юнитам | да |
| `units/` | рабочие шаблоны + сайдкары, сюда пишет AUTOLABEL | частично |
| `real_samples/mana/`, `actions/`, `board_states/`, `empty_cells/` | курированные примеры | да |
| `real_samples/*_manifest.json` | производные манифесты | да |
| `real_samples/review_candidates/` | сырые живые пачки до импорта | игнор |
| `autolabel/runs/` | очереди автолейбла (сканы и импорт) | игнор |
| `quarantine/` | отбракованные кропы для разбора | игнор |
| `full_frames/` | пустой legacy-каталог после очистки 28.10 (`test_extract/` удалён) | да |

## 4. Производное и восстановимое

| артефакт | чем восстановить |
|---|---|
| `dataset/autolabel/runs/` | новые очереди — `tools/batch_autolabel.py scan`; staged-кропы старых ранов не пересоздаются |
| `dataset/quarantine/` | не восстанавливается, но и не нужно для работы |
| `dataset/real_samples/*_manifest.json` | `python tools/audit_real_samples.py --fix` |
| `reports/*.json`, `reports/*.csv` | `tools/evaluate_*.py`, `tools/audit_deck.py` |
| `models/backup_*/` | повторный экспорт из `.pt` |
| `__pycache__/`, `.pytest_cache/` | первый же запуск Python/pytest |
| `build/`, `dist/` | `build_single_exe.bat` |
| `debug/*.log`, `debug/**/*.json`, `debug/**/*.png` | перезапуск приложения |

## 5. Что можно удалять, а что нет

Безопасно (восстановимо, не влияет на данные):

```powershell
Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Remove-Item .pytest_cache -Recurse -Force
Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item config.json.bak -Force
```

Не удалять:

- `dataset/units/` и `dataset/real_samples/` — размеченные данные, вручную собранные;
- `data/screenshots/` — записи матчей (1.6 ГБ, единственный источник для переразметки);
- `models/*.onnx`, `models/*.pt` — рабочие веса;
- `debug/real_game_capture.png` — **тестовый фикстур** для `test_real_unit_recognition.py`
  (в git его нет, но без него тесты пропускаются);
- `memory/` — исходники memory-источника, ещё не в git;
- `config.json` — живое состояние приложения;
- `.agents/` — правила проекта;
- `_archive/` — убранное из работы, но не удалённое; это страховка, а не мусор.

## 6. Политика git

Репозиторий локальный, remote нет. В git держим код, тесты, документы, конфиг
приложения, небольшие модели и курированные данные. Не держим: скриншоты
матчей, SQLite, очереди автолейбла, бэкапы весов, отчёты.

`config.json` перезаписывается запущенным приложением — его правки в `git status`
это норма, а не ошибка. Не откатывать.

## 7. Тесты

```powershell
pytest                      # быстрый набор (по умолчанию, -m "not slow")
pytest -m slow              # только тяжёлые
pytest -o "addopts="        # всё; в PowerShell пустой -m "" съедается
```

Тяжёлый файл помечается один раз в начале модуля:

```python
pytestmark = pytest.mark.slow
```

Новый тяжёлый тест не должен попадать в быстрый набор: иначе цикл правок
замедляется до минуты.

## 8. Состояние дерева на 28.10.2026

Снимок на 28.10.2026, ~04:00 (локальный git, 2 коммита). Числа плавают: в это же
время дерево правит параллельная сессия, поэтому считай их ориентиром, а не
контрактом.

- ≈230 удалённых файлов: старые кропы маны, шаблоны юнитов, `test_extract`,
  `full_frames`, мелочь в `debug/`, `AUDIT.md` (заменён `docs/`);
- ≈245 изменённых файлов: код после трёх параллельных сессий + переэкспортированные
  `dataset/game_assets`;
- ≈1175 неотслеживаемых записей: 1135 кропов `dataset/units/` (из ≈1670 файлов
  датасета отслеживается 563), файлы кода/тестов, `memory/`, `docs/*.md`, `pytest.ini`,
  очереди автолейбла.

Удаления согласованы с очисткой датасета 19.10 и с пересобранными манифестами
(`mana_manifest.json` — 25 записей, `units_manifest.json` — 921). Восстанавливать
их не нужно; решение «закоммитить удаления» за владельцем.
