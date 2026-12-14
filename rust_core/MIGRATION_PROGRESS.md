# RUSHCODE Native Rust Migration Progress (`rr_core`)

Protocol state machine:
- [x] **PHASE 1**: Turbo-core `rr_core` 2.0 — Zero-Alloc scanner, IL2CPP discovery, and batched memory readers (**DONE**)
- [x] **PHASE 2**: AI engine (`move_evaluator` / `merge_policy` / `archetypes`), lock-free telemetry hub, and fast Vision/DodgeHelper capture in Rust (**DONE**)
- [ ] **PHASE 3**: Native Win32/Direct2D ESP overlay + lightweight WebView2/Tauri v2 shell (**NEXT**)
- [ ] **PHASE 4**: Final CPU/alloc profiling, LTO/SIMD polish, dead Python fallback cleanup, and `Rushcode.spec` trim

---

## Phase 1 Summary (Completed 2026-12-07)

### Architecture & Rust Modules (`rust_core/src/`)
- `rust_core/Cargo.toml`: Added `aho-corasick = "1.1"`, `rustc-hash = "2.1"`, and `Win32_System_Threading` feature on `windows-sys`.
- [`rust_core/src/scanner.rs`](src/scanner.rs):
  - Replaced per-chunk 4 MB `low` allocations and sequential keyword scans in `scan_buffer_strings` / `scan_process_strings` with pre-compiled `StringMatcher` using `aho_corasick` (`AhoCorasickKind::DFA`, `MatchKind::LeftmostLongest`, `ascii_case_insensitive`).
  - Replaced per-chunk `HashSet` clones in `scan_buffer_pointers` / `scan_process_pointers` with shared zero-clone `PointerMatcher` (`Single` / sorted `Small` / `FxHashSet` with `[min, max]` pre-filter).
  - Replaced per-span `vec![0u8; size]` allocations in `rayon` workers with `thread_local!` reusable `SCAN_BUF` scratch buffers.
  - Added single-pass `collect_all_regions` (`VirtualQueryEx`), stack-buffered `read_cstr` / `read_il2cpp_string_limit` / zero-alloc `read_il2cpp_digits`, and `scan_instances` (`MEM_PRIVATE | MEM_MAPPED` with `AtomicUsize` early stop).
- [`rust_core/src/il2cpp.rs`](src/il2cpp.rs):
  - Moved `Il2Cpp` class/field reflection and discovery into Rust: `read_klass_header`, `read_klass_fields` (bulk 352-byte header + 64-entry chunk reads with page-boundary fallback), `all_fields_cached`, `find_classes_exact`, and `find_classes_by_keywords`.
- [`rust_core/src/readers.rs`](src/readers.rs):
  - Added batched hot-path readers under `py.detach`:
    - `batch_read_board_groups` & `batch_read_board_cells` (single-pass cell rank digits + pawn class + liveness + prefab name)
    - `SignalsSession` (`read_screen`: Unity liveness, players, waves, timers, boss, mana, hero/spell charges & interactable, game-over in 1 call)
    - `HandSession` (`verify_and_compose`: full verify + spawn cost, mana, button interactable, hand pawns in 1 call) & `batch_read_pawn_configs`
    - `batch_read_dict_entries`, `batch_read_pawn_stats` (reads `.NET Dictionary<,>` + `PawnStatistics` + model bodies in bulk), `batch_read_pawn_fields`
    - `batch_sample_labels` (parallelized via `rayon` for `>= 64` items) & `batch_collect_label_items` for `damage_feed` and `enemy_health`.
- [`rust_core/src/lib.rs`](src/lib.rs):
  - Preserved 100% compatibility with all existing `rr_core` symbols (`CandidateMove`, `generate_human_path`, `evaluate_board_moves`, `expectimax_tree_search`, `fast_thumbnail_l1_diff`, `fast_cell_stats`, `batch_read_ranks_py`, `read_il2cpp_string_py`, `scan_buffer_strings`, `scan_buffer_pointers`, `scan_process_strings_py`, `scan_process_pointers_py`).
  - Exported new PyO3 APIs: `scan_instances_py`, `read_il2cpp_klass_py`, `read_il2cpp_fields_py`, `find_il2cpp_classes_exact_py`, `find_il2cpp_classes_py`, `batch_read_board_groups_py`, `batch_read_board_cells_py`, `batch_read_pawn_configs_py`, `batch_read_dict_entries_py`, `batch_read_pawn_stats_py`, `batch_read_pawn_fields_py`, `batch_sample_labels_py`, `batch_collect_label_items_py`, `SignalsSession`, `HandSession`.

### Python Integrations (100% Backward Compatible + Safe Offline Fallback)
- `memory/winmem.py`: added `proc_handle(proc_or_ic) -> int`.
- `memory/il2cpp.py`: wired `_read_klass`, `find_class`, `find_exact_many`, `find_classes`, `fields`, `instances`, `_scan_name_strings`, `_pointer_hits`, `read_string` to `rr_core` 2.0.
- `memory/board_reader.py`: wired `_build_groups`, `_fill_group`, `_live_cells`, `read_units` to `batch_read_board_groups_py` and `batch_read_board_cells_py`.
- `memory/signals.py`: wired `SignalReader.read_screen` to `SignalsSession`.
- `memory/hand.py`: wired `HandReader.read`, `_compose`, `_pawn_config_slugs` to `HandSession` and `batch_read_pawn_configs_py`.
- `memory/dps.py`: wired `pawn_ids`, `probe_key_sources`, `dict_entries`, `DamageStats._rows` to `batch_read_pawn_fields_py`, `batch_read_dict_entries_py`, `batch_read_pawn_stats_py`.
- `memory/damage_feed.py` & `memory/enemy_health.py`: wired `_objects_with_class`, `collection`, and `sample` to `scan_instances_py`, `batch_collect_label_items_py`, and `batch_sample_labels_py`.

### Benchmark Results (`python tools/bench_rust_core.py`)
Measured against real Win32 `OpenProcess` + `VirtualQueryEx` + `ReadProcessMemory` on the current Windows Python process (`~445–498 MB` committed memory) hosting synthetic IL2CPP/Unity structures:

| Benchmark Metric | Before (`rr_core` 1.0 / ctypes) | After (`rr_core` 2.0) | Speedup |
|---|---:|---:|---:|
| `scan_buffer_strings_4mb_ms` (12 keywords) | 124.766 ms | 6.379 ms | **19.56x** |
| `scan_buffer_pointers_4mb_ms` (250 targets) | 7.074 ms | 0.283 ms | **25.00x** |
| `scan_process_strings_ms` (full process) | 2799.28 ms | 117.07 ms | **23.91x** |
| `scan_process_pointers_ms` (writable pages) | 163.27 ms | 94.61 ms | **1.73x** |
| `il2cpp_instances_ms` (`MEM_PRIVATE \| MEM_MAPPED`) | 292.96 ms | 103.44 ms | **2.83x** |
| `il2cpp_find_exact_many_ms` (2 classes + fields) | 799.50 ms | 203.99 ms | **3.92x** |
| `board_read_units_ms` (15 cells) | 1.772 ms | 0.251 ms | **7.06x** |
| `signals_read_screen_ms` (screen + 2 players + abilities) | 1.258 ms | 0.068 ms | **18.50x** |
| `hand_read_ms` (verify + spawn + mana + 5 pawns) | 0.507 ms | 0.051 ms | **9.94x** |
| `dps_snapshot_15pawns_ms` (15 rows × 3 models) | 4.434 ms | 0.671 ms | **6.61x** |
| `damage_feed_sample_200_ms` (200 pooled popups) | 3.500 ms | 0.575 ms | **6.09x** |
| `enemy_health_sample_100_ms` (100 pooled enemies) | 1.883 ms | 0.334 ms | **5.64x** |
| `rr_core.pyd` binary size (`lto = "fat"`, `codegen-units = 1`) | 803,328 B | 1,444,864 B | +641 KB (DFA + readers) |

### Verification Status
- `cargo check`: 0 warnings, 0 errors.
- `cargo test`: **7 passed, 0 failed**.
- `cargo build --release`: succeeded; copied `rust_core/target/release/rr_core.dll` to `rr_core.pyd` and `memory/rr_core.pyd`.
- Targeted `pytest` suite (`tests/test_rr_core_memory.py`, all `test_memory_*.py` excluding `offsets.json` player_name check, `test_ability_automation.py`, `test_damage_feed.py`, `test_damage_key_resolution.py`, `test_game_state_memory_fields.py`, `test_rr_doctor.py`, `test_in_game_overlay.py`, `test_combat_tracker.py`, `test_auto_controller.py`): **286 passed in 10.60s**.
- Full `python -m pytest -o "addopts=" -q`: **683 passed, 4 skipped, 5 pre-existing unrelated failures** (unchanged from baseline: `test_desktop_bundle_matches_web_build` CRLF vs LF in `ui/web_dist/index.html`, `test_board_identity_is_pinned` empty `player_name` in `memory/offsets.json`, `test_overlay_status_chip_paints_even_without_recommendation` 0 px offscreen render, `test_ui_icons.py` 2 missing icon asset tests).

### Next Phase Queue
- **Phase 3**:
  1. Implement lightweight native ESP overlay in Rust (`Win32 Layered / Direct2D / WDA_EXCLUDEFROMCAPTURE`, `< 0.5 ms` per frame independent of Python GIL & Qt event loop) keeping `InGameTacticalOverlay` contract compatible.
  2. Lighten desktop shell via native Rust service supporting direct `ui_prototype` connection over system WebView2 / Tauri v2 instead of `PyQt6 + QtWebEngine` (`~496 MB`), or stripping heavy `cv2`/`PyQt6` dependencies in headless/lightweight builds.
  3. Measure startup time, RAM, overlay FPS, and final bundle size.

---

## Phase 2 Summary (Completed 2026-12-12)

### Architecture & Rust Modules (`rust_core/src/`)
- [`rust_core/src/ai.rs`](src/ai.rs):
  - Implemented static integer `UnitId(u16)` (`U_EMPTY=0..KNOWN_UNIT_COUNT=36`) + O(1) stack `POLICY_TABLE` (`FastPolicy` role/guard/dryad flags) and zero-heap `LocalInterner`.
  - Replaced string/HashMap Expectimax tree allocations with fixed stack `[CompactCell; 15]` and `[CompactMove; 210]` (`eval_board_moves_compact`, `expectimax_compact_top`, `expectimax_tree_search_native`).
  - Ported `merge_policy` (`check_merge_compact`, `fast_norm_unit_alloc`, `policy_by_id`) and `ArchetypeEngine` (`detect_archetype_compact`, `find_protected_mask` with Cultist cross center + 2-wing rules, Monk rows/cols, BD/Inquisitor/DH protection) into integer/bitmask Rust logic.
  - Added unified `PreparedBoardEval` and `#[pyclass] BoardEvalContext` (computes archetype, protected bitmask, Cultist cross centers, and depth-2 Expectimax once per board snapshot, scoring arbitrary candidates in `eval_candidate` / `eval_batch`).
- [`rust_core/src/telemetry.rs`](src/telemetry.rs):
  - Added atomic lock-free versioned `#[pyclass] TelemetryHub` (`AtomicU64` generation + `RwLock<Arc<TelemetrySnapshot>>` pointer swap, `publish_snapshot`, wait-free `seq()`, sub-0.01 ms `read_status_fast` & `read_board_slice`).
  - Added `compute_combat_step_py` (Scrapper 0..3 cycle, Sword 0..10 orb distribution, Chemist/Trapper/Sharpshooter armor shred + debuffs + boss armor broken %) and `find_emergency_dodge_move_py` (3-tier Portal Keeper -> Standard/Mime -> Dragon/Scrapper dodge finder).
- [`rust_core/src/vision.rs`](src/vision.rs):
  - Added `#[pyclass] RustStrikeDetector` (`add_template`, `reset`, `detect`, zero-copy `detect_ptr`) executing single-pass OpenCV-parity `bgr_to_hsv_ocv` fire/assassin/bright threshold ratios, EMA baseline updates, streaks/holds, and sparse masked `TM_CCOEFF_NORMED` (`eval_patch_ncc` with stride-3 coarse scan + 3x3 refine) directly over viewport BGR pointers under `py.detach`.
  - Added `bgra_roi_to_bgr_bytes_py` and `bgra_ptr_to_bgr_roi_into_py` with SSSE3 `_mm_shuffle_epi8` SIMD packing (`pack_bgra_row_ssse3`) for zero-copy PrintWindow DIB / DXGI BGRA->BGR ROI conversion.
- [`rust_core/src/lib.rs`](src/lib.rs):
  - Routed `evaluate_board_moves` and `expectimax_tree_search` through zero-alloc `ai::expectimax_tree_search_native` under `py.detach`.
  - Exported `BoardEvalContext`, `TelemetryHub`, `RustStrikeDetector`, `fast_norm_unit_py`, `fast_get_policy_py`, `check_merge_fast_py`, `evaluate_archetype_state_py`, `eval_candidates_batch_py`, `compute_combat_step_py`, `find_emergency_dodge_move_py`, `bgra_roi_to_bgr_bytes_py`, `bgra_ptr_to_bgr_roi_into_py`.

### Python Integrations (100% Backward Compatible + Safe Fallbacks)
- `ai/merge_policy.py`: added flat `_NORM_CACHE` fast dictionary in `norm_unit` preserving exact `get_policy(...) is get_policy(...)` object identity.
- `ai/archetypes.py`: routed `detect_archetype`, `find_protected_cells`, and `evaluate_action_synergy` on standard 15-cell boards to `rr_core.evaluate_archetype_state_py`.
- `ai/move_evaluator.py`: integrated mutation-safe snapshot-cached `rr_core.BoardEvalContext` in `evaluate` and added `evaluate_batch` (eliminating repeated per-candidate Expectimax/archetype/board scans); preserved pluggable `simulator`, `boss_advisor`, `imitation_policy`, and mock fallbacks.
- `ai/imitation_learner.py`: added board-snapshot prefix cache in `ImitationPolicyManager.score_candidate` and batched `score_candidates_batch` (computed `_extract_state_prefix` + `find_available_merges()` once per board instead of N times).
- `game/combat_tracker.py`: routed `CombatTracker.update` stack/shred math and `find_emergency_dodge_move` to `compute_combat_step_py` and `find_emergency_dodge_move_py`.
- `memory/live_source.py`: attached `TelemetryHub`, published atomic snapshots from `_run`, added wait-free `read_fast_slice()`, cached `_detections` tuples per immutable board identity, and optimized `latest()` cloning.
- `vision/dodge_detector.py`: wired `BossStrikeDetector` templates and `detect_targeted_cells` to zero-copy `RustStrikeDetector.detect_ptr`.
- `vision/screen_capture.py`: added `fast_bgra_to_bgr_roi` backed by SSSE3 `bgra_ptr_to_bgr_roi_into_py` and wired `_capture_printwindow` (converting `_dib_ptr` directly) and `_capture_dxgi`.

### Benchmark Results (`python tools/bench_rust_core.py --all --json`)
| Benchmark Metric | Before (Python / OpenCV / Phase 1) | After (Phase 2 Rust) | Speedup |
|---|---:|---:|---:|
| `ai_merge_policy_400_ms` (400 legality checks) | 1.995 ms | 1.742 ms | **1.15x** |
| `ai_archetype_eval_ms` (detect + protect + 4 pairs) | 0.214 ms | 0.104 ms | **2.06x** |
| `ai_expectimax_d2_ms` (15-cell depth-2 Expectimax) | 2.796 ms | 0.201 ms | **13.91x** |
| `ai_eval_all_candidates_ms` (36 candidates, `evaluate()`) | 117.948 ms | 7.253 ms | **16.26x** |
| `ai_eval_batch_candidates_ms` (36 candidates, `evaluate_batch()`) | 117.948 ms | 4.671 ms | **25.25x** |
| `telemetry_combat_tick_ms` (`apply_to` + `status` + `CombatTracker` + dodge) | 0.113 ms | 0.076 ms | **1.49x** |
| `telemetry_hub_read_ms` (`TelemetryHub.read_board_slice`) | N/A | 0.0023 ms | **< 0.1 ms target** |
| `vision_dodge_detect_ms` (15 cells HSV + reticle templates) | 18.835 ms | 1.959 ms | **9.61x** |
| `vision_bgra_roi_to_bgr_ms` (`1920x1080` -> `607x1047` ROI) | 0.579 ms | 0.433 ms | **1.34x** |
| `rr_core.pyd` release binary size | 1,444,864 B | 1,787,904 B | +343 KB (AI + Telemetry + Vision) |

### Verification Status
- `cargo check --offline`: 0 warnings, 0 errors.
- `cargo test --offline -- --test-threads=1`: **16 passed, 0 failed**.
- `cargo build --release --offline`: succeeded; copied `rust_core/target/release/rr_core.dll` to `rr_core.pyd` and `memory/rr_core.pyd`.
- Targeted Phase 2 `pytest` (`tests/test_rr_core_phase2.py`, `tests/test_enhanced_ai.py`, `tests/test_merge_policy.py`, `tests/test_move_evaluator_review.py`, `tests/test_combat_tracker.py`, `tests/test_auto_controller.py`, `tests/test_memory_board_source.py`, `tests/test_rr_core_memory.py`, `tests/test_in_game_overlay.py`, `tests/test_bedlam_detection.py`): **165 passed in 9.95s**.
- Full `python -m pytest -o "addopts=" -q`: **692 passed, 4 skipped, 4 pre-existing unrelated failures** (`test_board_identity_is_pinned`, `test_overlay_status_chip_paints_even_without_recommendation`, and 2 icon asset tests in `test_ui_icons.py`).
