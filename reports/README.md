# reports/

Производные отчёты оценки. Не исходники: любой файл здесь можно удалить и
пересобрать.

| файл | чем создаётся |
|---|---|
| `unit_evaluation.json` | `tools/evaluate_unit_dataset.py` |
| `mana_evaluation.json` | `tools/evaluate_mana_dataset.py` |
| `mobilenet_confusion_matrix.{json,csv}` | `tools/evaluate_unit_dataset.py` |
| `full_benchmark_comparison.json` | `tools/benchmark_models.py` |
| `deck_evaluation.json`, `deck_readiness.json` | `tools/audit_deck.py` |

Цифры в отчётах зависят от текущего датасета, поэтому старые файлы не
показательны — перезапускай инструмент, а не сравнивай даты.
