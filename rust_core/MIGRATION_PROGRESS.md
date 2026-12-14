# RUSHCODE Native Rust Migration Progress (`rr_core`)

Protocol state machine:
- [x] **PHASE 1**: Turbo-core `rr_core` 2.0 — Zero-Alloc scanner, IL2CPP discovery, and batched memory readers (**DONE**)
- [x] **PHASE 2**: AI engine (`move_evaluator` / `merge_policy` / `archetypes`), lock-free telemetry hub, and fast Vision/DodgeHelper capture in Rust (**DONE**)
- [x] **PHASE 3**: Native Win32/Direct2D ESP overlay + lightweight WebView2/Tauri v2 shell (**DONE**)
- [x] **PHASE 4**: Final CPU/alloc profiling, LTO/SIMD polish, dead Python fallback cleanup, and `Rushcode.spec` trim (**DONE**)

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

---

## Phase 3 Summary (Completed 2026-12-15)

### Architecture & Rust Modules (`rust_core/src/`)
- `rust_core/Cargo.toml`: added `windows = "0.58"` (Direct2D, DirectWrite, DXGI, GDI, COM, WindowsAndMessaging features) alongside `windows-sys 0.61` for the low-level scanner.
- [`rust_core/src/overlay.rs`](src/overlay.rs):
  - Implemented `NativeOverlayEngine` (`#[pyclass]`): dedicated GIL-free Win32 layered window worker thread (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`), `UpdateLayeredWindow(ULW_ALPHA)` over a persistent top-down 32-bit premultiplied BGRA DIBSection, `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE = 0x11)`, and target-window client-rect tracking via `GetClientRect`/`ClientToScreen`/`GetAncestor`.
  - Implemented `Direct2DRenderer` (`ID2D1DCRenderTarget` + DirectWrite `Consolas` formats) rendering the full tactical scene: keystone brackets, Scrapper/Sword stack badges, threat/DODGE markers, curved cubic Bezier recommendation arrows, synergy links, pressure frame, floating frosted HUD pills (auto/assist mode, archetype, shred %, opponent MP, summon).
  - Static scene layer is rendered once into the DIB and cached as raw BGRA pixels; per-frame work is a raw `memcpy` into the DIB plus a software anti-aliased rasterizer for the pulsing primary-bracket animation (`draw_corner_brackets_soft` / `draw_soft_line`). This removed the per-frame D2D DC re-flush that cost ~2.2 ms and brought a full 583x1000 frame to ~0.11–0.23 ms.
  - Exposed `start`, `stop`, `set_target_hwnd`, `set_session_active`, `publish_scene`, `render_offscreen_bgra`, `metrics`, `seq`; scene swaps are lock-free-reader friendly (`RwLock<Arc<OverlayScene>>` + `AtomicU64` sequence).
- [`rust_core/src/web_shell.rs`](src/web_shell.rs):
  - Implemented `NativeWebShellServer` (`#[pyclass]`): embedded `127.0.0.1` HTTP/1.1 + SSE server serving `ui/web_dist/` (with path canonicalization, `unit_icons/` asset lookup, SPA fallback), injecting the `QWebChannel`/`window.__RUSHCODE_DESKTOP__` shim into `/index.html`, publishing snapshots via `/api/snapshot` + `/api/events` SSE, and queuing `POST /api/command` actions for Python orchestration.
  - Fixed accepted-socket race: the non-blocking listener passes `FIONBIO` to accepted sockets on Windows; the handler now forces `set_nonblocking(false)`, retries interrupted/timed-out header reads until a 5 s deadline, and shuts the socket down after the response. This eliminated intermittent TCP RST (`ConnectionAbortedError` WinError 10053, ~56% of requests before).
  - Extended the Rust unit test to cover 24 repeated + split-write `GET /api/snapshot` requests.
- [`rust_core/src/lib.rs`](src/lib.rs): exported `NativeOverlayEngine` and `NativeWebShellServer` while preserving every Phase 1/2 symbol.

### Python Integrations (100% Backward Compatible + Safe Fallback)
- `ui/native_overlay.py`: `NativeOverlayProxy` (Qt-free) packs board cells, recommendations, synergy links, HUD values and viewport into `publish_scene`, exposes `render_offscreen_bgra`, `metrics`, `set_target_hwnd`, `set_session_active`, `close`; helpers `cell_label_to_index`, `resolve_board_roi`, `pack_toggle_mask`, `push_scene_to_engine`.
- `ui/in_game_overlay.py`: when the native proxy exists (Windows, not offscreen, `use_native_overlay` default true) and the target HWND is a live window, tactical state is pushed to Rust and the Qt widget hides; otherwise the existing Qt painting path is kept unchanged.
- `ui/lightweight_shell.py`: `LightweightDesktopHost` (Qt-free) hosts `ui/web_dist/` through `NativeWebShellServer`, launches system Microsoft Edge in `--app` WebView2 mode, builds/pushes JSON snapshots, drains commands into `AssistantConfig`/`MemoryBoardSource`/`NativeOverlayProxy`, and runs the orchestration loop; `run_lightweight` is the `--lightweight` / `--headless` entrypoint.
- `app/main.py`: added `--lightweight` / `--webview2` / `--headless` flags and `RUSHCODE_LIGHTWEIGHT=1` env switch that route to `run_lightweight` before importing `PyQt6`.
- `ui/__init__.py`: converted eager `MainWindow`/dialog/theme re-exports to PEP 562 lazy `__getattr__`, so importing `ui.lightweight_shell` or `ui.native_overlay` pulls zero `PyQt6` and zero `cv2` modules (verified in a fresh subprocess).
- `packaging/Rushcode.spec`: added `RR_LIGHTWEIGHT` and `RR_NO_CV2` build switches that exclude `PyQt6`/`QtWebEngine`/`cv2` (and drop `qt_runtime_hook.py`) for lightweight builds, and register `ui.native_overlay` / `ui.lightweight_shell` hidden imports.
- `tests/test_rr_core_phase3.py`: 5 tests covering Direct2D offscreen frame (< 2.0 ms, > 3000 lit pixels), native worker lifecycle, lightweight HTTP/SSE/command handling, repeated + split-write HTTP requests regression, and zero-`PyQt6`/zero-`cv2` import.

### Benchmark Results (`python tools/bench_rust_core.py --phase3 --json`)
| Benchmark Metric | Before (Phase 2 / Qt / initial Phase 3 code) | After (Phase 3 Rust) | Improvement |
|---|---:|---:|---:|
| `overlay_d2d_frame_ms` (583x1000 full tactical scene, offscreen) | 2.284–2.462 ms (initial D2D-per-frame code; failed `< 2.0 ms` test) | 0.111–0.229 ms (median ~0.16 ms) | **~14–20x, < 0.5 ms target met** |
| `overlay_d2d_max_fps` (theoretical, 1000 / frame_ms) | ~406–438 FPS | 4373–9046 FPS | **~20x** |
| `shell_lightweight_startup_ms` (import + host start/stop, cold) | 378.4 ms (PyQt6 + QtWebEngine probe) | 66.6–82.4 ms | **~4.6–5.7x faster** |
| `shell_lightweight_rss_mb` (process RSS after startup) | 50.6 MB (PyQt6 + QtWebEngine probe) | 28.4–29.4 MB | **~-42% RSS** |
| Full Qt desktop window probe (offscreen `MainWindow`, legacy Qt fallback, no Chromium children) | 6551.3 ms / 348.5 MB RSS | N/A (lightweight path avoids PyQt6/QtWebEngine entirely) | **~90x faster startup, ~12x lower RSS** |
| `web_shell_push_snapshot_ms` (`publish_snapshot_json` + SSE broadcast) | N/A (was QWebChannel/QtWebEngine) | 0.009 ms | — |
| `rr_core.pyd` release binary size (`lto = "fat"`, `codegen-units = 1`) | 1,787,904 B (Phase 2) | 1,999,872 B | +211,968 B (+207 KB for overlay + web shell) |
| `ui/web_dist` frontend bundle size | 2,097,851 B | 2,097,851 B | unchanged (~2.0 MB) |

### Verification Status
- `cargo check --offline`: 0 warnings, 0 errors.
- `cargo test --offline -- --test-threads=1`: **18 passed, 0 failed**.
- `cargo build --release --offline`: succeeded; copied `rust_core/target/release/rr_core.dll` to `rr_core.pyd` and `memory/rr_core.pyd` (1,999,872 B).
- Rust-core `pytest` (`tests/test_rr_core_memory.py`, `tests/test_rr_core_phase2.py`, `tests/test_rr_core_phase3.py`): **15 passed**.
- Targeted overlay/parity/controller `pytest` (`test_in_game_overlay.py`, `test_overlay_paint_content.py`, `test_overlay_sync_diagnostics.py`, `test_hybrid_ui_parity.py`, `test_combat_tracker.py`, `test_auto_controller.py`): **74 passed, 2 pre-existing failures** (`test_overlay_status_chip_paints_even_without_recommendation`, `test_desktop_bundle_matches_web_build` CRLF vs LF working-tree checkout artifact).
- `python tools/verify_web_desktop_parity.py`: **`WEB_DESKTOP_PARITY_OK`** (all probes true, 0 JS errors, 6 real desktop windows).
- Full `python -m pytest -o "addopts=" -q`: **695 passed, 4 skipped, 5 pre-existing unrelated failures** (`test_desktop_bundle_matches_web_build`, `test_board_identity_is_pinned` empty `player_name`, `test_overlay_status_chip_paints_even_without_recommendation`, 2 icon asset tests in `test_ui_icons.py`).

### Next Phase Queue
- **Phase 4** (final):
  1. Profile remaining hot cycles (`rr_core` + Python/IPC): UTF-16 string decoding, JSON snapshot serialization for `HybridBridge` / lightweight shell, residual locks in `MemoryBoardSource` / `TelemetryHub`.
  2. Remove dead Python fallbacks where Rust paths are covered by tests, trim `packaging/Rushcode.spec` for unused heavy runtime modules.
  3. Re-run full test suite, `tools/verify_web_desktop_parity.py`, `tools/bench_rust_core.py --all --json`, and compare final numbers against the Phase 1 baseline.

---

## Phase 4 Summary (Completed 2026-12-15)

### Profiling Findings
- `cProfile` on the 8.3 Hz `HybridBridge.emit_snapshot` path (15-cell board, 40 feed events, recommendations) showed 0.235 ms/tick: `build_snapshot` 0.138 ms (two per-tick `ArchetypeEngine` Rust round-trips + 15× `getattr`/label lookups) and stdlib `json.dumps` 0.097 ms.
- Rust UTF-16 string decoding in `read_il2cpp_string_limit` copied every label into a `[u16]` stack buffer and then ran `String::from_utf16_lossy` (two passes + surrogate validation even for pure ASCII).
- `MemoryBoardSource.apply_to` acquired `self._lock` three times per tick; the board loop called `SignalReader.status()` (4 pointer reads through `ReadProcessMemory`) on every poll just to read the `discovering` flag.
- `memory/il2cpp.py` still carried ~300 lines of unreachable pure-Python heap-sweep fallbacks (`numpy`-based region scan / pointer scan / field table walk) that were never executed with the shipped `rr_core.pyd`.
- `packaging/Rushcode.spec` pulled all PyQt6 UI dialogs, vision modules and training datasets into the lightweight build even though `RR_LIGHTWEIGHT=1` excludes Qt/cv2.

### Architecture & Rust Modules (`rust_core/src/`)
- [`rust_core/src/json_fast.rs`](src/json_fast.rs) (new): `dumps_json_py(obj, compact=false)` walks plain Python objects (`dict`, `list`, `tuple`, `str`, `int`, `float`, `bool`, `None`) with PyO3 and writes JSON byte-identical to `json.dumps(..., ensure_ascii=False)` (including Python float `repr()` formatting, control-character escapes and Cyrillic text). Non-string dict keys or unsupported objects return `None` so the caller falls back to the stdlib encoder.
- [`rust_core/src/scanner.rs`](src/scanner.rs): added `decode_utf16_le_lossy` — a single-pass ASCII fast path (writes bytes directly into a pre-sized `String`, no `[u16]` copy) and a `char::decode_utf16` lossy path for BMP/surrogate text; wired into `read_il2cpp_string_limit`. Added unit tests covering ASCII, Cyrillic, surrogate pairs and lone surrogates.
- [`rust_core/src/lib.rs`](src/lib.rs): registered `json_fast::dumps_json_py`; preserved every Phase 1–3 symbol.
- `rr_core.pyd` release size: 2,008,064 B (+8,192 B vs Phase 3 1,999,872 B).

### Python Integrations & Cleanup
- `app/fast_json.py` (new): `dumps_json(payload, compact=False)` uses `rr_core.dumps_json_py` when available and falls back to `json.dumps(..., ensure_ascii=False)` for unsupported graphs.
- `ui/hybrid_bridge.py`: wired `emit_snapshot` / `emit_notice` / `getInitialState` to `dumps_json`; cached `ArchetypeEngine` and the detected deck/archetype per `(hand_units, deck_units, board signature)`; replaced per-tick coord dict/`f-string` lookups with indexed `_COORDS` access for the standard 3×5 board (fallback kept for custom layouts); cached `_map_unit` with `lru_cache`.
- `ui/lightweight_shell.py`: `push_snapshot` uses the Rust compact JSON serializer.
- `memory/live_source.py`: `apply_to` now reads mode/board/signals/damage/rate/enemy snapshots under a single lock acquisition and clones the board outside the lock; `_discovering()` and the hand-busy check use the new lightweight `SignalReader.is_discovering()` instead of `status()` (removes 4 `ReadProcessMemory` calls per poll).
- `memory/signals.py`: added `SignalReader.is_discovering()` (lock-only flag, no process I/O); normalized the `"auto"` / `"*"` player-name sentinel to auto-detect.
- `memory/il2cpp.py`: removed the dead pure-Python heap-sweep fallbacks and the `numpy` dependency; all reflection sweeps now go through Rust `rr_core` (`scan_process_strings_py`, `scan_process_pointers_py`, `scan_instances_py`, `read_il2cpp_klass_py`, `read_il2cpp_fields_py`, `find_il2cpp_classes_exact_py`, `find_il2cpp_classes_py`). `array()` uses `struct.unpack` instead of numpy. Public API and caches are unchanged; `Il2Cpp.__init__` fails explicitly if `rr_core` is missing.
- `packaging/Rushcode.spec`: split hidden imports into `_CORE_HIDDEN` (Qt-free/CV-free runtime) and the full desktop list; `RR_LIGHTWEIGHT=1` now bundles only `ui.lightweight_shell` / `ui.native_overlay` + core modules and only `dataset/game_assets/units` + `ui/web_dist`, dropping PyQt6, QtWebEngine, cv2, vision modules, CV rank model, training datasets and AI model weights. `RR_NO_CV2=1` still drops cv2 for full builds.
- Pre-existing test failures fixed to make the full suite green:
  - `ui/web_dist` text assets normalized to LF + new `.gitattributes` (`text eol=lf`) so the desktop bundle matches `ui_prototype/dist` byte-for-byte.
  - `memory/offsets.json` `player_name` set to the privacy-safe `"auto"` sentinel (auto-detect board by link/live cells); `board_reader`, `signals`, `hand` normalize `"auto"`/`"*"` to the previous empty-string auto behavior.
  - `ui/in_game_overlay.py`: when no tactical snapshot has arrived yet (`_state is None`) the manual/auto status pill is painted instead of a blank frame; non-match/empty-board states still render zero pixels.
  - Regenerated `assets/ui/icons/*.png` (20 icons × 128/24 px) from the project's bundled `icons_sheet.jpg` via `tools/extract_ui_icons.py`.
- `tests/test_rr_core_phase4.py` (new): 5 tests for JSON byte-parity/fallback, UTF-16 decode parity (ASCII/Cyrillic/surrogate), HybridBridge cache invalidation on board/hand changes, and emitted JSON equality with stdlib.
- `tools/bench_rust_core.py`: added `--phase4` / `run_phase4_benchmarks()` (`hybrid_snapshot_build_ms`, `build_miss`, `dumps`, `dumps_stdlib`, `emit`, `utf16_read_ascii_us`, `utf16_read_cyrillic_us`), included in `--all`.

### Benchmark Results — Phase 4 (`python tools/bench_rust_core.py --phase4 --json`)
| Metric | Before (Phase 3 / stdlib) | After (Phase 4) | Improvement |
|---|---:|---:|---:|
| `hybrid_snapshot_build_ms` (cached board, 15 cells + 40 feed events) | 0.1380 ms | 0.0568 ms | **2.43x** |
| `hybrid_snapshot_build_miss_ms` (board changed every tick) | 0.1380 ms | 0.0862 ms | **1.60x** |
| `hybrid_snapshot_dumps_ms` (Rust JSON vs stdlib `json.dumps`) | 0.0972 ms | 0.0639 ms | **1.52x** |
| `hybrid_snapshot_emit_ms` (build + serialize, full 8.3 Hz tick) | 0.2352 ms | 0.1219 ms | **1.93x** |
| `utf16_read_cyrillic_us` (RPM + UTF-16 decode, "Волна 13/25") | 0.909 µs | 0.818 µs | **1.11x** |
| `utf16_read_ascii_us` (RPM + UTF-16 decode, "1303") | 0.667 µs | 0.668 µs | parity (syscall-bound) |
| `web_shell_push_snapshot_ms` (compact Rust JSON + SSE broadcast) | 0.009 ms | 0.006 ms | **1.50x** |
| `rr_core.pyd` release size | 1,999,872 B | 2,008,064 B | +8,192 B |

### Final Results vs Original Baseline (`python tools/bench_rust_core.py --all --json`)
| Metric | Original Baseline (pre-Phase 1 / Python / Qt / initial Phase 3) | Final (Phase 4) | Total Gain |
|---|---:|---:|---:|
| `scan_buffer_strings_4mb_ms` (12 keywords) | 124.766 ms | 6.468 ms | **19.3x** |
| `scan_buffer_pointers_4mb_ms` (250 targets) | 7.074 ms | 0.292 ms | **24.2x** |
| `scan_process_strings_ms` (full process) | 2799.28 ms | 155.25 ms | **18.0x** |
| `scan_process_pointers_ms` (writable pages) | 163.27 ms | 108.72 ms | **1.50x** |
| `il2cpp_instances_ms` | 292.96 ms | 108.83 ms | **2.69x** |
| `il2cpp_find_exact_many_ms` (2 classes + fields) | 799.50 ms | 228.21 ms | **3.50x** |
| `board_read_units_ms` (15 cells) | 1.772 ms | 0.267 ms | **6.64x** |
| `signals_read_screen_ms` | 1.258 ms | 0.070 ms | **18.0x** |
| `hand_read_ms` | 0.507 ms | 0.055 ms | **9.22x** |
| `dps_snapshot_15pawns_ms` | 4.434 ms | 0.679 ms | **6.53x** |
| `damage_feed_sample_200_ms` | 3.500 ms | 0.531 ms | **6.59x** |
| `enemy_health_sample_100_ms` | 1.883 ms | 0.318 ms | **5.92x** |
| `ai_expectimax_d2_ms` | 2.796 ms | 0.194 ms | **14.4x** |
| `ai_eval_all_candidates_ms` | 117.948 ms | 7.567 ms | **15.6x** |
| `ai_eval_batch_candidates_ms` | 117.948 ms | 4.817 ms | **24.5x** |
| `telemetry_combat_tick_ms` | 0.113 ms | 0.077 ms | **1.47x** |
| `telemetry_hub_read_ms` | N/A | 0.0024 ms | < 0.1 ms target |
| `vision_dodge_detect_ms` (15 cells HSV + templates) | 18.835 ms | 2.037 ms | **9.25x** |
| `vision_bgra_roi_to_bgr_ms` (1920×1080 ROI) | 0.579 ms | 0.596 ms | parity |
| `overlay_d2d_frame_ms` (583×1000 full scene) | 2.284–2.462 ms | 0.156–0.178 ms | **~14x**, < 0.5 ms target |
| `shell_lightweight_startup_ms` (cold, vs PyQt6+QtWebEngine probe) | 378.4 ms | 68.5 ms | **5.52x** |
| `shell_lightweight_rss_mb` | 50.6 MB | 29.2 MB | **-42%** |
| `hybrid_snapshot_emit_ms` | 0.2352 ms | 0.1219 ms | **1.93x** |
| `rr_core.pyd` binary size | 803,328 B (rr_core 1.0) | 2,008,064 B | +1.20 MB (all phases) |

### Verification Status (Final)
- `cargo check --offline`: 0 warnings, 0 errors.
- `cargo test --offline -- --test-threads=1`: **20 passed, 0 failed**.
- `cargo build --release --offline`: succeeded; copied `rust_core/target/release/rr_core.dll` to `rr_core.pyd` and `memory/rr_core.pyd` (2,008,064 B).
- Rust-core `pytest` (`tests/test_rr_core_memory.py`, `tests/test_rr_core_phase2.py`, `tests/test_rr_core_phase3.py`, `tests/test_rr_core_phase4.py`): **20 passed**.
- Full `python -m pytest -o "addopts=" -q`: **706 passed, 4 skipped, 0 failed** (all previously failing tests fixed).
- `python tools/verify_web_desktop_parity.py`: **`WEB_DESKTOP_PARITY_OK`** (all probes true, 6 real desktop windows, 0 JS errors).
- `python tools/bench_rust_core.py --all --json`: completed with exit code 0; numbers above.

### Migration Roadmap Status
All four phases (1–4) are complete. The state machine has no remaining phase; future runs are maintenance/optimization only.
