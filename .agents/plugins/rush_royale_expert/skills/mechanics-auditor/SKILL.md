---
name: mechanics-auditor
description: Verification workflows for Rush Royale pawn directional merges, move generator candidate evaluation, and auto-controller safety gates.
---

# Mechanics Auditor Skill for Rush Royale

## Purpose
Use when verifying merge mechanics, special pawn rules (Dryad, Harlequin, Scrapper), and auto-controller execution safety.

## Key Rules:
1. **Directional Merging**:
   - Dryad (`dryad`): Can be dragged ONTO another unit to rank it up. Other units CANNOT be dragged onto Dryad.
   - Harlequin (`harlequin`): Can be dragged ONTO another unit to copy it. Other units CANNOT be dragged onto Harlequin.
   - Scrapper (`scrapper`): Can consume units dragged onto it, or eat lower rank pawns.
2. **Move Generator Validation**:
   - Verify that candidates in `MoveGenerator.generate_all_candidates(state)` do not include illegal directional moves.
3. **Safety Gates in AutoMergeController**:
   - `can_merge` must verify board stability, focus window, valid move candidate, and pause keys.
   - `can_summon` must verify match state, free cell count (< 15), mana readiness (with estimated fallback when OCR is obscured), and cooldown.
4. **Validation Command**:
   - Always verify changes with `python -m pytest tests -q`.
