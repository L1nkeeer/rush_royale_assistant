# Rush Royale Assistant

Windows application that passively observes Rush Royale, reconstructs the player's
3×5 board, records confirmed actions and shows explainable move recommendations.
It never clicks the game or sends input.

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

Для готового приложения запускайте `RushRoyaleAI.exe` в корне проекта или
`dist/RushRoyaleAI.exe`. BAT-файлы запускают соответствующий режим автоматически.

For a synthetic UI/pipeline run:

```powershell
python main.py --mock
```

Before starting a real match, use the calibration window if the game layout differs
from the stored 590×1009 client calibration. Select the match result before pressing
STOP so learning records a real WIN/LOSS/DRAW/ABANDONED value. Leaving it unchanged
stores UNKNOWN.

## Data and replay

- `data/assistant_history.sqlite3` contains matches, states, actions and comparisons.
- `data/screenshots/<match>/` contains before/after action images.
- `data/screenshots/<match>/replays/<action>/` contains the rolling replay clip.
- `dataset/units/<unit>/template_*.png` contains manually verified templates.
- `tests/fixtures/mana_27757.png` is a regression crop for the mana OCR path.
- `tests/fixtures/real_deck_game.png` covers a full board with Shaman and Witch
  side by side, preventing the reported class mix-up from returning.
- `reports/` contains reproducible quality and readiness reports.

State events are stored for diagnosis but are not counted as player actions. Shadow
AI compares both the player move and recommendation on the same pre-action state.
Its values are heuristic points, not measured damage or predicted victory.

## Verification

```powershell
python -m pytest tests -q
python tools/evaluate_unit_dataset.py
python tools/evaluate_unit_dataset.py --deck
python tools/evaluate_mana_dataset.py
python tools/audit_deck.py
python tools/capture_diagnostics.py
```

Dataset evaluation splits by match, trains only on its training split and removes
byte-identical images from training when they occur in validation or test data.
Reports still mark readiness as partial until every deck unit has enough manually
verified examples from independent matches.

## Source layout

- `app/`: configuration and entrypoint
- `vision/`: capture, calibration and recognition
- `game/`: board, state and action inference
- `data/`: SQLite persistence, replay and workers
- `ai/`: legal moves, heuristic scoring and player profile
- `ui/`: PyQt6 interface
- `tools/`: maintained diagnostics and dataset evaluation
- `tests/`: unit, integration and live smoke tests

## Структура проекта

- `app`, `ai`, `vision`, `ui`, `data`, `game`, `models` — исходный код приложения.
- `dataset` — рабочий датасет и игровые ассеты.
- `tools` — утилиты подготовки и проверки данных.
- `tests` — тесты.
- `data`, `debug`, `reports` — результаты работы, логи и отчёты.
- `docs` — документация запуска EXE.
- `packaging` — настройки сборки PyInstaller.
- `build` и `dist` — результаты сборки.
- `main.py`, `config.json` и BAT-файлы оставлены в корне для быстрого запуска.
