# tools/

Консольные утилиты и пробы. Все запускаются из корня проекта:

```powershell
python tools\<имя>.py --help   # для CLI с аргументами (argparse)
```

Скрипты без `--help` (запускаются напрямую без аргументов): `ability_probe.py`,
`asset_scanner.py`, `audit_deck.py`, `benchmark_models.py`, `build_app_icon.py`,
`build_hybrid_dataset.py`, `capture_diagnostics.py`, `evaluate_mana_dataset.py`,
`export_to_onnx.py`, `extract_match_dataset.py`, `extract_real_mana_dataset.py`,
`extract_real_unit_dataset.py`, `train_mobilenet_classifier.py`,
`train_unit_classifier.py`.

## Данные и разметка

| файл | назначение |
|---|---|
| `batch_autolabel.py` | офлайн-скан кадров → очередь `cell → unit → rank` |
| `import_review_batches.py` | живые пачки `real_samples/review_candidates` → очередь AUTOLABEL |
| `audit_real_samples.py` | гигиена `dataset/units` и `real_samples`; `--fix` пересобирает манифесты |
| `reclassify_autolabels.py` | помечает принятые по порогу кропы как непроверенные |
| `extract_real_unit_dataset.py` | нарезка кропов юнитов из записей матчей |
| `extract_real_mana_dataset.py` | нарезка кропов маны |
| `extract_match_dataset.py` | извлечение датасета из записи матча |
| `build_hybrid_dataset.py` | сборка hybrid-датасета для классификатора |
| `generate_synthetic_dataset.py` | синтетические кадры |
| `audit_deck.py` | проверка колоды: есть ли эталоны и подтверждённые кропы |

## Модели

| файл | назначение |
|---|---|
| `train_unit_classifier.py` | обучение классификатора юнитов + экспорт ONNX |
| `train_mobilenet_classifier.py` | экспериментальный MobileNetV3-Small |
| `export_to_onnx.py` | `.pt` → `.onnx` |
| `evaluate_unit_dataset.py` | оценка классификатора юнитов |
| `evaluate_mana_dataset.py` | оценка детектора маны |
| `benchmark_models.py` | сравнение моделей на реальных фото |
| `train_from_replays.py` | обучение политики ИИ (`ai/imitation_learner.py`) по `data/training_logs/*.jsonl` |

## Ассеты и UI

| файл | назначение |
|---|---|
| `asset_scanner.py` | read-only сканер игровых ассетов → библиотека эталонов |
| `extract_ui_icons.py` | нарезка иконок из листа |
| `build_app_icon.py` | SVG → `.ico`/`.png` |
| `capture_diagnostics.py` | диагностика захвата экрана (запускается напрямую, без `--help`) |
| `ability_probe.py` | проба состояния абилок и заклинаний |
| `simulate_self_play.py` | self-play симуляция |

## Memory (read-only пробы)

`rr_live.py`, `rr_cells.py`, `rr_hand.py`, `rr_signals.py`, `rr_dps.py`,
`rr_healthprobe.py`, `rr_plan.py`, `rr_verify.py`, `rr_memdump.py`. Запускаются при работающем клиенте, ничего в
процесс игры не пишут.

Инструменты разбора самой памяти (когда нужного поля ещё нет в `offsets.json`):

| файл | что делает |
|---|---|
| `rr_statprobe.py` | `--fields _damage` — все классы с полем по имени; `--type DamageLog` — все поля такого типа; `--owners GivenDamageData` — кто ссылается на объект; `--watch` — какие поля меняются |
| `rr_graph.py` | обход живого графа объектов от `--screen` / `--class` / `--addr`, с числами и указателями |
| `rr_dpslive.py` | снимок объектов статистики + `--watch` с вердиктом «меняется/пусто»; `--allow-empty` — смотреть после матча |
| `rr_damagefeed.py` | живые числа урона из пула всплывающего текста: `--pool` — снимок пула, `--watch 0.05 --seconds 60` — события + сумма + средний урон/с |

`rr_damagefeed.py` — единственный источник урона, который реально показывает
числа во время матча (текст вида `"976.3K"`). Два ограничения, проверенные на
живом клиенте: пул не предвыделен (25 → 125 → 236 объектов за сессию, поэтому
`--refresh` периодически пересканирует), и объекты пула переживают матч —
на пустом поле 236 объектов ещё держат последнюю строку, из них живых 50 и
видимых 0. Эти строки статичны (30 с диффа на простое дали 0 событий), но
снимок по ним врёт: `--pool` показывал 236 «живых» всплывашек при пустом поле.
Поэтому опрашиваются только объекты с живым native-указателем и
`GameObject.m_IsActive == 1`; если матч не идёт, тул печатает отказ, а не сумму
истории. Текст округлён для показа, клиент может склеивать всплывашки, так что
сумма — нижняя оценка; привязки к пешке в пуле нет (это урон по всему полю).

Тот же код живёт в ассистенте: `memory/damage_feed.py` (`PopupFeed`) повторяет
опрос и дифф, а `MemoryBoardSource._rate_loop` публикует результат как
`status()["damage_rate"]` и `GameState.damage_rate` (урон/с по доске, `None`,
если мерить было нечего). В `state.pawn_damage` он не попадает: там каждая
запись — доля одной пешки, а у всплывашки нет слота.

### `rr_doctor.py` — проверка контракта после патча

Один запуск отвечает на вопрос «слой памяти ещё соответствует этому билду?».
Классы и поля резолвятся по именам в рантайме, поэтому патч, переименовавший
`<HZSJ>` или `_mpText`, не роняет ассистент — он молча показывает меньше пешек
или пустую руку. Доктор проходит тот же контракт, что и приложение, и печатает
по строке на звено:

```
  board      ok      BoardSlotController: 4 полей
  slot       ok      SlotController: 2 полей
  screen     ok      GameScreen: 4 полей
  classes    ok      11/11 за 50.9 с
  hand_read  ok      shaman/witch/clock/coldmage/priestess, спавн 700 (button)
  popup_read ok      22 видимых, урон/с 17735319 (91 за окно)
  stats_read empty   строк нет (ожидаемо: статистика пуста в бою)
```

Две группы: `classes`-строки проверяют *имена* (класс есть и объявляет нужные
поля, унаследованные тоже), `*_read`-строки — *значения* (запускается тот же
ридер, что в приложении). Патч обычно ломает одну группу и не ломает другую, и
по этому видно, где искать.

Статусы: `ok`, `empty` (контракт цел, показывать нечего — меню, рука не
нарисована, ни одного удара ещё не было), `missing` (имени больше нет в
клиенте), `error` (чтение упало), `skip` (не проверяли: `--no-wait` или скан
ещё идёт). Классы, которые il2cpp создаёт лениво (`DamageController`,
`LettersText`, вью руки, `PawnStatistics`), при отсутствии дают `empty`, а не
`missing`: до первого удара их правда нет в памяти.

Код возврата 1 только если сломано звено, без которого ассистент не работает
(`board`, `pawn`, `slot`, `screen`); `--strict` дополнительно валит `empty`.
Класс слота доктор не берёт из конфига — он спрашивает `class_of()` у живой
клетки доски, ровно как ридер; при пустой доске проверка слота просто
пропускается с пометкой в строке `classes`.

Ручки: `--json`, `--no-wait`, `--wait 30`, `--watch 5` (ещё и замерить урон/с),
`--strict`, `--offsets`. Подключение ~15–35 с, весь прогон ~60 с.
