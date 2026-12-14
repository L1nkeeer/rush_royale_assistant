use pyo3::prelude::*;
use std::collections::HashMap;
use std::f64::consts::PI;

mod ai;
#[cfg(windows)]
mod il2cpp;
mod json_fast;
#[cfg(windows)]
mod overlay;
#[cfg(windows)]
mod readers;
mod scanner;
mod telemetry;
mod vision;
mod web_shell;

// ============================================================================
// 1. Fast PRNG
// ============================================================================
struct FastRng(u64);

impl FastRng {
    fn new() -> Self {
        use std::time::{SystemTime, UNIX_EPOCH};
        let seed = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64)
            .unwrap_or(0x853c49e6748fea9b);
        Self(seed ^ 0x9e3779b97f4a7c15)
    }

    #[inline(always)]
    fn next_u64(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    #[inline(always)]
    fn gen_f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / 9007199254740992.0)
    }

    #[inline(always)]
    fn gen_range(&mut self, min: f64, max: f64) -> f64 {
        min + self.gen_f64() * (max - min)
    }

    #[inline(always)]
    fn choice_sign(&mut self) -> f64 {
        if (self.next_u64() & 1) == 0 {
            -1.0
        } else {
            1.0
        }
    }
}

// ============================================================================
// 2. Humanized Mouse Trajectory Generator (Cubic Bezier + Smoothstep)
// ============================================================================
#[pyfunction]
#[pyo3(signature = (x1, y1, x2, y2, steps = 20))]
fn generate_human_path(x1: i32, y1: i32, x2: i32, y2: i32, steps: usize) -> Vec<(i32, i32)> {
    let dx = (x2 - x1) as f64;
    let dy = (y2 - y1) as f64;
    let dist = (dx * dx + dy * dy).sqrt();

    if dist < 2.0 || steps < 1 {
        return vec![(x1, y1), (x2, y2)];
    }

    let mut rng = FastRng::new();

    let nx = -dy / dist;
    let ny = dx / dist;

    let side = rng.choice_sign();
    let curvature = rng.gen_range(0.06, 0.14) * dist * side;

    let c1x = x1 as f64 + dx * rng.gen_range(0.25, 0.40) + nx * curvature * rng.gen_range(0.8, 1.2);
    let c1y = y1 as f64 + dy * rng.gen_range(0.25, 0.40) + ny * curvature * rng.gen_range(0.8, 1.2);

    let c2x = x1 as f64 + dx * rng.gen_range(0.60, 0.75) + nx * curvature * rng.gen_range(0.6, 1.0);
    let c2y = y1 as f64 + dy * rng.gen_range(0.60, 0.75) + ny * curvature * rng.gen_range(0.6, 1.0);

    let mut points = Vec::with_capacity(steps + 1);

    for i in 0..=steps {
        let t = i as f64 / steps as f64;
        let te = 3.0 * t * t - 2.0 * t * t * t;
        let u = 1.0 - te;

        let px = (u * u * u) * (x1 as f64)
            + 3.0 * (u * u) * te * c1x
            + 3.0 * u * (te * te) * c2x
            + (te * te * te) * (x2 as f64);

        let py = (u * u * u) * (y1 as f64)
            + 3.0 * (u * u) * te * c1y
            + 3.0 * u * (te * te) * c2y
            + (te * te * te) * (y2 as f64);

        let jitter_scale = (t * PI).sin() * 1.5;
        let jx = rng.gen_range(-jitter_scale, jitter_scale);
        let jy = rng.gen_range(-jitter_scale, jitter_scale);

        points.push(((px + jx).round() as i32, (py + jy).round() as i32));
    }

    if let Some(first) = points.first_mut() {
        *first = (x1, y1);
    }
    if let Some(last) = points.last_mut() {
        *last = (x2, y2);
    }

    points
}

// ============================================================================
// 3. Fast AI Board Simulator & Expectimax Tree Search
// ============================================================================
#[pyclass]
#[derive(Clone, Debug)]
pub struct CandidateMove {
    #[pyo3(get)]
    pub source: String,
    #[pyo3(get)]
    pub target: String,
    #[pyo3(get)]
    pub merge_kind: String,
    #[pyo3(get)]
    pub score: f64,
    #[pyo3(get)]
    pub allowed: bool,
    #[pyo3(get)]
    pub reason: String,
}

fn to_candidate_moves(raw: Vec<(String, String, String, f64, bool, String)>) -> Vec<CandidateMove> {
    raw.into_iter()
        .map(|(source, target, merge_kind, score, allowed, reason)| CandidateMove {
            source,
            target,
            merge_kind,
            score,
            allowed,
            reason,
        })
        .collect()
}

#[pyfunction]
#[pyo3(signature = (cells, danger = None, damage_shares = None))]
fn evaluate_board_moves(
    py: Python<'_>,
    cells: Vec<(String, String, i64)>,
    danger: Option<f64>,
    damage_shares: Option<HashMap<String, f64>>,
) -> Vec<CandidateMove> {
    py.detach(move || {
        to_candidate_moves(ai::expectimax_tree_search_native(
            &cells,
            &[],
            1,
            danger,
            damage_shares.as_ref(),
        ))
    })
}

#[pyfunction]
#[pyo3(signature = (cells, deck, depth = 2, danger = None, damage_shares = None))]
fn expectimax_tree_search(
    py: Python<'_>,
    cells: Vec<(String, String, i64)>,
    deck: Vec<String>,
    depth: usize,
    danger: Option<f64>,
    damage_shares: Option<HashMap<String, f64>>,
) -> Vec<CandidateMove> {
    py.detach(move || {
        to_candidate_moves(ai::expectimax_tree_search_native(
            &cells,
            &deck,
            depth,
            danger,
            damage_shares.as_ref(),
        ))
    })
}

// ============================================================================
// 4. Fast Vision SIMD Tile Evaluator
// ============================================================================
#[pyfunction]
fn fast_thumbnail_l1_diff(prev: &[u8], curr: &[u8]) -> f32 {
    if prev.is_empty() || prev.len() != curr.len() {
        return 999.0;
    }
    let sum: u64 = prev
        .iter()
        .zip(curr.iter())
        .map(|(&a, &b)| (a as i32 - b as i32).abs() as u64)
        .sum();
    (sum as f64 / prev.len() as f64) as f32
}

#[pyfunction]
fn fast_cell_stats(center_bgr: &[u8]) -> (f32, f32, f32) {
    let n_pixels = center_bgr.len() / 3;
    if n_pixels == 0 {
        return (0.0, 0.0, 0.0);
    }

    let mut sum_gray = 0.0;
    let mut sum_gray_sq = 0.0;
    let mut sum_sat = 0.0;

    for chunk in center_bgr.chunks_exact(3) {
        let b = chunk[0] as f64;
        let g = chunk[1] as f64;
        let r = chunk[2] as f64;

        let gray = 0.114 * b + 0.587 * g + 0.299 * r;
        sum_gray += gray;
        sum_gray_sq += gray * gray;

        let max_c = b.max(g).max(r);
        let min_c = b.min(g).min(r);
        let sat = if max_c > 0.0 {
            (max_c - min_c) / max_c * 255.0
        } else {
            0.0
        };
        sum_sat += sat;
    }

    let mean_gray = (sum_gray / n_pixels as f64) as f32;
    let variance = (sum_gray_sq / n_pixels as f64) - (mean_gray as f64 * mean_gray as f64);
    let std_gray = (variance.max(0.0).sqrt()) as f32;
    let mean_sat = (sum_sat / n_pixels as f64) as f32;

    (mean_gray, std_gray, mean_sat)
}

// ============================================================================
// 5. Fast Windows Process Memory Scanner, IL2CPP Reflection & Batched Readers
// ============================================================================
#[pyfunction]
fn scan_buffer_strings(base: u64, buf: &[u8], keywords: Vec<String>) -> Vec<(u64, String)> {
    let matcher = scanner::StringMatcher::new(&keywords, true, false);
    let mut out = Vec::new();
    matcher.scan_slice(base, buf, &mut out);
    out
}

#[pyfunction]
fn scan_buffer_pointers(base: u64, buf: &[u8], targets: Vec<u64>) -> Vec<(u64, u64)> {
    let matcher = scanner::PointerMatcher::new(&targets);
    let mut out = Vec::new();
    matcher.scan_slice(base, buf, &mut out);
    out
}

#[pyfunction]
fn batch_read_ranks_py(
    py: Python<'_>,
    handle: usize,
    slot_addrs: Vec<u64>,
    rank_field_off: u64,
    text_member_off: u64,
) -> Vec<Option<i64>> {
    #[cfg(windows)]
    {
        py.detach(move || readers::batch_read_ranks(handle, &slot_addrs, rank_field_off, text_member_off))
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        vec![None; slot_addrs.len()]
    }
}

#[pyfunction]
fn read_il2cpp_string_py(py: Python<'_>, handle: usize, str_ptr: u64) -> Option<String> {
    #[cfg(windows)]
    {
        py.detach(move || scanner::win::read_il2cpp_string(handle, str_ptr))
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        None
    }
}

#[pyfunction]
fn scan_process_strings_py(
    py: Python<'_>,
    handle: usize,
    keywords: Vec<String>,
) -> Vec<(u64, String)> {
    #[cfg(windows)]
    {
        py.detach(move || scanner::win::scan_process_strings(handle, keywords))
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        Vec::new()
    }
}

#[pyfunction]
fn scan_process_pointers_py(
    py: Python<'_>,
    handle: usize,
    targets: Vec<u64>,
    writable_only: bool,
) -> Vec<(u64, u64)> {
    #[cfg(windows)]
    {
        py.detach(move || scanner::win::scan_process_pointers(handle, targets, writable_only))
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        Vec::new()
    }
}

#[pyfunction]
#[pyo3(signature = (handle, klass_addr, limit = 256, require_zero_monitor = false, min_addr = 0))]
fn scan_instances_py(
    py: Python<'_>,
    handle: usize,
    klass_addr: u64,
    limit: usize,
    require_zero_monitor: bool,
    min_addr: u64,
) -> Vec<u64> {
    #[cfg(windows)]
    {
        py.detach(move || {
            scanner::win::scan_instances(handle, klass_addr, limit, require_zero_monitor, min_addr)
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, klass_addr, limit, require_zero_monitor, min_addr);
        Vec::new()
    }
}

#[pyfunction]
fn read_il2cpp_klass_py(py: Python<'_>, handle: usize, klass_addr: u64) -> Option<(u64, String, String, u64, u64)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            il2cpp::read_klass_header(handle as windows_sys::Win32::Foundation::HANDLE, klass_addr)
                .map(|k| (k.address, k.name, k.namespace, k.byval_arg, k.parent))
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, klass_addr);
        None
    }
}

#[pyfunction]
fn read_il2cpp_fields_py(
    py: Python<'_>,
    handle: usize,
    klass_addr: u64,
) -> Option<(u64, Vec<(String, i32, u64)>)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            il2cpp::read_klass_fields(handle as windows_sys::Win32::Foundation::HANDLE, klass_addr)
                .map(|(off, fs)| {
                    (
                        off,
                        fs.into_iter()
                            .map(|f| (f.name, f.offset, f.type_ptr))
                            .collect(),
                    )
                })
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, klass_addr);
        None
    }
}

type ExactClassPy = (
    String,
    Option<String>,
    u64,
    String,
    String,
    u64,
    Vec<(String, i32, u64)>,
);

#[pyfunction]
fn find_il2cpp_classes_exact_py(
    py: Python<'_>,
    handle: usize,
    wanted: Vec<(String, Option<String>)>,
) -> Vec<ExactClassPy> {
    #[cfg(windows)]
    {
        py.detach(move || {
            il2cpp::find_classes_exact(handle, &wanted)
                .into_iter()
                .map(|(rn, rns, k, moff, fs)| {
                    (
                        rn,
                        rns,
                        k.address,
                        k.name,
                        k.namespace,
                        moff,
                        fs.into_iter()
                            .map(|f| (f.name, f.offset, f.type_ptr))
                            .collect(),
                    )
                })
                .collect()
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, wanted);
        Vec::new()
    }
}

type KeywordClassPy = (u64, String, String, u64, Vec<(String, i32, u64)>);

#[pyfunction]
#[pyo3(signature = (handle, keywords, limit = 400))]
fn find_il2cpp_classes_py(
    py: Python<'_>,
    handle: usize,
    keywords: Vec<String>,
    limit: usize,
) -> Vec<KeywordClassPy> {
    #[cfg(windows)]
    {
        py.detach(move || {
            il2cpp::find_classes_by_keywords(handle, &keywords, limit)
                .into_iter()
                .map(|(k, moff, fs)| {
                    (
                        k.address,
                        k.name,
                        k.namespace,
                        moff,
                        fs.into_iter()
                            .map(|f| (f.name, f.offset, f.type_ptr))
                            .collect(),
                    )
                })
                .collect()
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, keywords, limit);
        Vec::new()
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn batch_read_board_groups_py(
    py: Python<'_>,
    handle: usize,
    objs: Vec<u64>,
    board_klass_addr: u64,
    board_klass_name: String,
    index_off: u64,
    group_off: u64,
    slot_off: u64,
    link_off: u64,
) -> Vec<(u64, String, i32, u64, u64, bool)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_read_board_groups(
                handle,
                &objs,
                board_klass_addr,
                &board_klass_name,
                index_off,
                group_off,
                slot_off,
                link_off,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (
            py,
            handle,
            objs,
            board_klass_addr,
            board_klass_name,
            index_off,
            group_off,
            slot_off,
            link_off,
        );
        Vec::new()
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn batch_read_board_cells_py(
    py: Python<'_>,
    handle: usize,
    slot_addrs: Vec<u64>,
    rank_field_off: u64,
    text_member_off: u64,
    pawn_field_off: u64,
    expected_unit_klass_addr: u64,
    expected_unit_klass_name: String,
    go_off: u64,
    name_off: u64,
    prefix: String,
) -> Vec<(Option<i64>, u64, bool, Option<String>)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_read_board_cells(
                handle,
                &slot_addrs,
                rank_field_off,
                text_member_off,
                pawn_field_off,
                expected_unit_klass_addr,
                &expected_unit_klass_name,
                go_off,
                name_off,
                &prefix,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (
            py,
            handle,
            slot_addrs,
            rank_field_off,
            text_member_off,
            pawn_field_off,
            expected_unit_klass_addr,
            expected_unit_klass_name,
            go_off,
            name_off,
            prefix,
        );
        Vec::new()
    }
}

#[pyfunction]
fn batch_read_pawn_configs_py(
    py: Python<'_>,
    handle: usize,
    addrs: Vec<u64>,
    klass_name: String,
    field_offsets: Vec<u64>,
    wanted_ids: Vec<u32>,
    max_reads: usize,
) -> Vec<(u32, String)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_read_pawn_configs(
                handle,
                &addrs,
                &klass_name,
                &field_offsets,
                &wanted_ids,
                max_reads,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, addrs, klass_name, field_offsets, wanted_ids, max_reads);
        Vec::new()
    }
}

#[pyfunction]
fn batch_read_dict_entries_py(
    py: Python<'_>,
    handle: usize,
    table: u64,
    limit: usize,
) -> Vec<(usize, u32, i64, u64, u64)> {
    #[cfg(windows)]
    {
        py.detach(move || readers::batch_read_dict_entries(handle, table, limit))
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, table, limit);
        Vec::new()
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn batch_read_pawn_stats_py(
    py: Python<'_>,
    handle: usize,
    table: u64,
    limit: usize,
    pawn_name: String,
    stats_name: String,
    lvl_name: String,
    amt_name: String,
    sum_name: String,
    include_models: bool,
) -> Vec<readers::PawnStatsRowRaw> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_read_pawn_stats(
                handle,
                table,
                limit,
                &pawn_name,
                &stats_name,
                &lvl_name,
                &amt_name,
                &sum_name,
                include_models,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (
            py,
            handle,
            table,
            limit,
            pawn_name,
            stats_name,
            lvl_name,
            amt_name,
            sum_name,
            include_models,
        );
        Vec::new()
    }
}

#[pyfunction]
fn batch_read_pawn_fields_py(
    py: Python<'_>,
    handle: usize,
    addrs: Vec<u64>,
    offsets: Vec<u64>,
    width: usize,
) -> Vec<Vec<Option<i64>>> {
    #[cfg(windows)]
    {
        py.detach(move || readers::batch_read_pawn_fields(handle, &addrs, &offsets, width))
    }
    #[cfg(not(windows))]
    {
        let _ = (py, handle, addrs, offsets, width);
        Vec::new()
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (handle, items, text_off, tick_off, native_off, go_off, active_off, shown_only = true, str_limit = 32))]
fn batch_sample_labels_py(
    py: Python<'_>,
    handle: usize,
    items: Vec<(u64, u64, u64, u64)>,
    text_off: u64,
    tick_off: Option<u64>,
    native_off: u64,
    go_off: u64,
    active_off: u64,
    shown_only: bool,
    str_limit: usize,
) -> Vec<(u64, String, Option<i32>, u64)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_sample_labels(
                handle,
                &items,
                text_off,
                tick_off,
                native_off,
                go_off,
                active_off,
                shown_only,
                str_limit,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (
            py, handle, items, text_off, tick_off, native_off, go_off, active_off, shown_only,
            str_limit,
        );
        Vec::new()
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (handle, addrs, ref_off, text_off, text_klass_name, native_off, go_off, active_off, live_only = true))]
fn batch_collect_label_items_py(
    py: Python<'_>,
    handle: usize,
    addrs: Vec<u64>,
    ref_off: u64,
    text_off: u64,
    text_klass_name: String,
    native_off: u64,
    go_off: u64,
    active_off: u64,
    live_only: bool,
) -> Vec<(u64, u64, u64)> {
    #[cfg(windows)]
    {
        py.detach(move || {
            readers::batch_collect_label_items(
                handle,
                &addrs,
                ref_off,
                text_off,
                &text_klass_name,
                native_off,
                go_off,
                active_off,
                live_only,
            )
        })
    }
    #[cfg(not(windows))]
    {
        let _ = (
            py,
            handle,
            addrs,
            ref_off,
            text_off,
            text_klass_name,
            native_off,
            go_off,
            active_off,
            live_only,
        );
        Vec::new()
    }
}

#[pymodule]
fn rr_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<CandidateMove>()?;
    m.add_class::<ai::BoardEvalContext>()?;
    m.add_class::<telemetry::TelemetryHub>()?;
    m.add_class::<vision::RustStrikeDetector>()?;
    m.add_class::<web_shell::NativeWebShellServer>()?;
    #[cfg(windows)]
    {
        m.add_class::<overlay::NativeOverlayEngine>()?;
        m.add_class::<readers::SignalsSession>()?;
        m.add_class::<readers::HandSession>()?;
    }
    m.add_function(wrap_pyfunction!(generate_human_path, m)?)?;
    m.add_function(wrap_pyfunction!(evaluate_board_moves, m)?)?;
    m.add_function(wrap_pyfunction!(expectimax_tree_search, m)?)?;
    m.add_function(wrap_pyfunction!(ai::fast_norm_unit_py, m)?)?;
    m.add_function(wrap_pyfunction!(ai::fast_get_policy_py, m)?)?;
    m.add_function(wrap_pyfunction!(ai::check_merge_fast_py, m)?)?;
    m.add_function(wrap_pyfunction!(ai::evaluate_archetype_state_py, m)?)?;
    m.add_function(wrap_pyfunction!(ai::eval_candidates_batch_py, m)?)?;
    m.add_function(wrap_pyfunction!(telemetry::compute_combat_step_py, m)?)?;
    m.add_function(wrap_pyfunction!(telemetry::find_emergency_dodge_move_py, m)?)?;
    m.add_function(wrap_pyfunction!(vision::bgra_roi_to_bgr_bytes_py, m)?)?;
    m.add_function(wrap_pyfunction!(vision::bgra_ptr_to_bgr_roi_into_py, m)?)?;
    m.add_function(wrap_pyfunction!(fast_thumbnail_l1_diff, m)?)?;
    m.add_function(wrap_pyfunction!(fast_cell_stats, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_ranks_py, m)?)?;
    m.add_function(wrap_pyfunction!(read_il2cpp_string_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_buffer_strings, m)?)?;
    m.add_function(wrap_pyfunction!(scan_buffer_pointers, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_strings_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_pointers_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_instances_py, m)?)?;
    m.add_function(wrap_pyfunction!(read_il2cpp_klass_py, m)?)?;
    m.add_function(wrap_pyfunction!(read_il2cpp_fields_py, m)?)?;
    m.add_function(wrap_pyfunction!(find_il2cpp_classes_exact_py, m)?)?;
    m.add_function(wrap_pyfunction!(find_il2cpp_classes_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_board_groups_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_board_cells_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_pawn_configs_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_dict_entries_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_pawn_stats_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_pawn_fields_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_sample_labels_py, m)?)?;
    m.add_function(wrap_pyfunction!(batch_collect_label_items_py, m)?)?;
    m.add_function(wrap_pyfunction!(json_fast::dumps_json_py, m)?)?;
    Ok(())
}
