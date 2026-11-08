# debug/

Рабочие артефакты, не исходники.

| файл | что это |
|---|---|
| `assistant.log` | основной лог, ротация 10 МБ × 5 |
| `assistant_crash.log` | traceback необработанного падения |
| `real_game_capture.png` | **тестовый фикстур** `test_real_unit_recognition.py`; не удалять |
| `mana_failure.json`, `mana/`, `summon/` | диагностика неудачного чтения HUD; создаётся заново при сбое |

Логи и `*_failure.json` можно удалять в любой момент — они не нужны приложению.
`real_game_capture.png` — нужен: без него часть тестов пропускается.
