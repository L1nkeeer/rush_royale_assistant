# Rush Royale Assistant - Core Project Rules

## Development Guidelines
1. **Source-Only Modifications (NO EXE BUILDS)**:
   - Never run PyInstaller or create/rebuild `.exe` binaries unless the user explicitly requests an EXE build.
   - Always run and test changes directly with Python: `python main.py` or `python -m pytest tests -q`.

2. **Computer Vision & OCR Guidelines**:
   - High precision first (Zero False Data Rule).
   - Empty tile classification (`is_cell_empty`) must distinguish plain stone tiles and empty modifier tiles (Mana Booster, Power Tiles) from pawns.
   - Genuine pawns (e.g. Cold Mage) have complex features (golden hat brim, facial features, dark robes) whereas empty modifier tiles have uniform cyan frames and potion icons without pawns.
   - OCR on numeric HUD elements must handle both light-on-dark (Mana flask) and dark-on-light (yellow badge on summon button).
   - Never fail critical actions (like auto-summon) due to transient OCR drops when the player has abundant mana (`mana >= 250`). Use estimated cost fallback.

3. **Game Mechanics & Directional Merging**:
   - Dryad, Harlequin, and Scrapper are directional pawns: dragging onto them is prohibited unless both pawns are of the same special type.
   - Reverse merges (e.g. pawn -> Dryad) must never be executed or classified as standard merges.

4. **Testing Requirements**:
   - Run `python -m pytest tests -q` to verify that all tests pass without regressions before completing tasks.
