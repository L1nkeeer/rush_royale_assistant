---
name: vision-diagnostics
description: Diagnostic procedures for inspecting Rush Royale board tiles, occupancy, HSV signatures, and OCR numbers.
---

# Vision Diagnostics Skill for Rush Royale

## Purpose
Use when diagnosing board cell recognition, false positive pawns, empty tile misclassifications, and OCR detection issues on mana/summon badges.

## Diagnostic Steps:
1. **Raw Frame Inspection**:
   - Extract raw crops from `debug/real_game_capture.png` or live game frame using `BoardCalibration.get_cell_rois(vw, vh)`.
2. **Occupancy & Tile Analysis**:
   - Check `is_cell_empty(cell_bgr)`:
     - Plain stone tile: `mean_sat < 35 and std_gray < 24` or `edge_density < 0.025`.
     - Empty Mana Booster tile: `cyan >= 35%`, `yellow < 2%`, `dark < 2.5%`.
     - Real Cold Mage: `cyan >= 35%`, `yellow >= 3%` (hat brim), dark shadows.
3. **Numeric HUD Inspection**:
   - Mana Flask: light text on dark background (`gray > 165`).
   - Summon Button: dark text on bright yellow badge (`yellow_bg > 20%`, `gray < 140`).
   - Test with `ManaDetector(debug_dir="debug/test_inspect")`.
