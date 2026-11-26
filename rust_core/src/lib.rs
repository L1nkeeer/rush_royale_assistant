use pyo3::prelude::*;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use std::ffi::c_void;
use std::f64::consts::PI;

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

#[derive(Clone, Copy, PartialEq, Eq)]
enum UnitRole {
    Dps,
    Support,
    Control,
    Economy,
    Special,
}

struct FastPolicy {
    role: UnitRole,
    guard_rank: Option<i64>,
    guard_veto: bool,
    dryad_priority: i32,
}

fn fast_norm_unit(name: &str) -> String {
    let mut clean = String::with_capacity(name.len());
    for c in name.chars() {
        if !c.is_whitespace() && c != '_' && c != '-' {
            for lc in c.to_lowercase() {
                clean.push(lc);
            }
        }
    }

    match clean.as_str() {
        "clockofpower" => "clock".to_string(),
        "witchdoctor" => "shaman".to_string(),
        "magecold" => "coldmage".to_string(),
        "herodragon" | "dragon" | "pawnherodragon" | "дракончик" | "дракон" | "утильщик" | "скраппер" => "scrapper".to_string(),
        "dance" | "blade_dancer" | "танцовщица" | "танец" => "bladedancer".to_string(),
        "культист" => "cultist".to_string(),
        "монах" => "monk".to_string(),
        "инквизитор" | "инк" => "inquisitor".to_string(),
        "дх" | "охотник" | "охотникнадемонов" | "demon_hunter" => "demonhunter".to_string(),
        "дриада" => "dryad".to_string(),
        "арлекин" => "harlequin".to_string(),
        "мим" => "mime".to_string(),
        "джин" | "джинн" => "genie".to_string(),
        "призыватель" | "суммонер" => "summoner".to_string(),
        "статуя" => "knightstatue".to_string(),
        "химик" => "chemist".to_string(),
        "траппер" => "trapper".to_string(),
        _ => clean,
    }
}

fn fast_get_policy(unit: &str) -> FastPolicy {
    match unit {
        "witch" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 1 },
        "clock" => FastPolicy { role: UnitRole::Support, guard_rank: Some(2), guard_veto: false, dryad_priority: 0 },
        "knightstatue" => FastPolicy { role: UnitRole::Support, guard_rank: Some(4), guard_veto: false, dryad_priority: 0 },
        "coldmage" | "trapper" | "bombardier" => FastPolicy { role: UnitRole::Control, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "priestess" | "vampire" => FastPolicy { role: UnitRole::Economy, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "shaman" | "summoner" | "chemist" | "portalkeeper" | "grindstone" | "sharpshooter" => {
            FastPolicy { role: UnitRole::Support, guard_rank: None, guard_veto: false, dryad_priority: 0 }
        }
        "dryad" => FastPolicy { role: UnitRole::Special, guard_rank: None, guard_veto: false, dryad_priority: 1 },
        "harlequin" => FastPolicy { role: UnitRole::Special, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "mime" => FastPolicy { role: UnitRole::Special, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "scrapper" => FastPolicy { role: UnitRole::Special, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "sword" | "mysticalsword" => FastPolicy { role: UnitRole::Special, guard_rank: None, guard_veto: false, dryad_priority: 0 },
        "demonhunter" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        "inquisitor" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        "cultist" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        "monk" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        "bladedancer" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        "genie" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(3), guard_veto: true, dryad_priority: 1 },
        "boreas" | "bruiser" | "engineer" => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
        _ => FastPolicy { role: UnitRole::Dps, guard_rank: Some(5), guard_veto: true, dryad_priority: 0 },
    }
}

#[pyfunction]
#[pyo3(signature = (cells, danger = None, damage_shares = None))]
fn evaluate_board_moves(
    cells: Vec<(String, String, i64)>,
    danger: Option<f64>,
    damage_shares: Option<HashMap<String, f64>>,
) -> Vec<CandidateMove> {
    let mut valid_cells = Vec::new();
    for (label, unit_raw, rank) in cells {
        let norm = fast_norm_unit(&unit_raw);
        if !norm.is_empty() && norm != "empty" && norm != "unknown" && rank > 0 && rank < 7 {
            valid_cells.push((label, norm, rank));
        }
    }

    let shares = damage_shares.unwrap_or_default();
    let d_val = danger.unwrap_or(0.0);
    let mut candidates = Vec::new();

    for i in 0..valid_cells.len() {
        for j in 0..valid_cells.len() {
            if i == j {
                continue;
            }
            let (src_lbl, src_unit, src_rank) = &valid_cells[i];
            let (tgt_lbl, tgt_unit, tgt_rank) = &valid_cells[j];

            // 1. Dryad upgrade
            if src_unit == "dryad" && tgt_unit != "dryad" {
                if src_rank == tgt_rank {
                    let tgt_pol = fast_get_policy(tgt_unit);
                    let mut score = 50.0 + (*tgt_rank as f64) * 10.0;
                    if tgt_pol.role == UnitRole::Dps || tgt_pol.dryad_priority > 0 {
                        score += 30.0;
                    }
                    if let Some(&sh) = shares.get(tgt_lbl) {
                        if sh >= 0.20 {
                            score += 25.0;
                        }
                    }
                    candidates.push(CandidateMove {
                        source: src_lbl.clone(),
                        target: tgt_lbl.clone(),
                        merge_kind: "dryad_upgrade".to_string(),
                        score,
                        allowed: true,
                        reason: "dryad upgrade".to_string(),
                    });
                }
                continue;
            }

            // 2. Harlequin copy
            if src_unit == "harlequin" && tgt_unit != "harlequin" {
                if src_rank == tgt_rank {
                    let tgt_pol = fast_get_policy(tgt_unit);
                    let mut score = 45.0 + (*tgt_rank as f64) * 8.0;
                    if tgt_pol.role == UnitRole::Dps {
                        score += 20.0;
                    }
                    candidates.push(CandidateMove {
                        source: src_lbl.clone(),
                        target: tgt_lbl.clone(),
                        merge_kind: "harlequin_copy".to_string(),
                        score,
                        allowed: true,
                        reason: "harlequin copy".to_string(),
                    });
                }
                continue;
            }

            // 3. Scrapper consume
            let s_is_scrapper = src_unit == "scrapper";
            let t_is_scrapper = tgt_unit == "scrapper";
            if s_is_scrapper || t_is_scrapper {
                let (scrapper_rank, food_rank, food_lbl, food_unit) = if s_is_scrapper && t_is_scrapper {
                    if src_rank == tgt_rank {
                        continue;
                    } else if src_rank > tgt_rank {
                        (*src_rank, *tgt_rank, tgt_lbl, tgt_unit)
                    } else {
                        (*tgt_rank, *src_rank, src_lbl, src_unit)
                    }
                } else if s_is_scrapper {
                    (*src_rank, *tgt_rank, tgt_lbl, tgt_unit)
                } else {
                    (*tgt_rank, *src_rank, src_lbl, src_unit)
                };

                if food_rank <= scrapper_rank && food_unit != "dryad" && food_unit != "harlequin" {
                    let food_pol = fast_get_policy(food_unit);
                    let mut allowed = true;
                    let mut reason = "scrapper consume".to_string();

                    if food_pol.guard_veto && food_pol.guard_rank.is_some() && food_rank >= food_pol.guard_rank.unwrap() {
                        allowed = false;
                        reason = format!("cannot consume guarded {} at rank {}", food_unit, food_rank);
                    }
                    if let Some(&sh) = shares.get(food_lbl) {
                        if sh >= 0.50 {
                            allowed = false;
                            reason = format!("attacking {} deals {:.0}% damage", food_lbl, sh * 100.0);
                        }
                    }

                    if allowed {
                        let score = 40.0 + (scrapper_rank - food_rank) as f64 * 5.0;
                        candidates.push(CandidateMove {
                            source: src_lbl.clone(),
                            target: tgt_lbl.clone(),
                            merge_kind: "scrapper_consume".to_string(),
                            score,
                            allowed: true,
                            reason,
                        });
                    }
                }
                continue;
            }

            // 4. Mime wildcard
            if (src_unit == "mime" || tgt_unit == "mime") && src_rank == tgt_rank {
                candidates.push(CandidateMove {
                    source: src_lbl.clone(),
                    target: tgt_lbl.clone(),
                    merge_kind: "mime_merge".to_string(),
                    score: 35.0 + (*src_rank as f64) * 5.0,
                    allowed: true,
                    reason: "mime merge".to_string(),
                });
                continue;
            }

            // 5. Standard merge
            if src_unit == tgt_unit && src_rank == tgt_rank {
                let pol = fast_get_policy(src_unit);
                let mut allowed = true;
                let mut reason = "standard merge".to_string();

                if pol.guard_veto && pol.guard_rank.is_some() && *src_rank >= pol.guard_rank.unwrap() {
                    allowed = false;
                    reason = format!("guard rank {} reached for {}", pol.guard_rank.unwrap(), src_unit);
                }

                if allowed && d_val >= 0.80 && (pol.role == UnitRole::Dps || pol.role == UnitRole::Control) {
                    allowed = false;
                    reason = format!("danger too high ({:.2}) to merge DPS", d_val);
                }

                if allowed {
                    let mut score = 30.0 + (*src_rank as f64) * 6.0;
                    if pol.role == UnitRole::Economy || pol.role == UnitRole::Support {
                        score += 15.0;
                    }
                    candidates.push(CandidateMove {
                        source: src_lbl.clone(),
                        target: tgt_lbl.clone(),
                        merge_kind: "standard".to_string(),
                        score,
                        allowed: true,
                        reason,
                    });
                }
            }
        }
    }

    candidates.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
    candidates
}

#[pyfunction]
#[pyo3(signature = (cells, deck, depth = 2, danger = None, damage_shares = None))]
fn expectimax_tree_search(
    cells: Vec<(String, String, i64)>,
    deck: Vec<String>,
    depth: usize,
    danger: Option<f64>,
    damage_shares: Option<HashMap<String, f64>>,
) -> Vec<CandidateMove> {
    let mut initial_moves = evaluate_board_moves(cells.clone(), danger, damage_shares.clone());
    if depth <= 1 || initial_moves.is_empty() || deck.is_empty() {
        return initial_moves;
    }

    let norm_deck: Vec<String> = deck.iter().map(|u| fast_norm_unit(u)).collect();
    let deck_prob = 1.0 / norm_deck.len() as f64;

    for mv in initial_moves.iter_mut() {
        if !mv.allowed {
            continue;
        }

        let mut src_unit = String::new();
        let mut src_rank: i64 = 0;
        let mut tgt_unit = String::new();
        let mut tgt_rank: i64 = 0;
        for (lbl, u, r) in &cells {
            if lbl == &mv.source {
                src_unit = u.clone();
                src_rank = *r;
            } else if lbl == &mv.target {
                tgt_unit = u.clone();
                tgt_rank = *r;
            }
        }
        let scrapper_food_lbl: &str = if mv.merge_kind == "scrapper_consume" {
            let s_scr = fast_norm_unit(&src_unit) == "scrapper";
            let t_scr = fast_norm_unit(&tgt_unit) == "scrapper";
            if s_scr && t_scr {
                if src_rank > tgt_rank { &mv.target } else { &mv.source }
            } else if s_scr {
                &mv.target
            } else {
                &mv.source
            }
        } else {
            ""
        };

        let mut expected_future_score = 0.0;

        for spawned_unit in &norm_deck {
            let mut next_cells = Vec::with_capacity(cells.len());
            for (lbl, u, r) in &cells {
                match mv.merge_kind.as_str() {
                    "harlequin_copy" => {
                        if lbl == &mv.source {
                            next_cells.push((lbl.clone(), tgt_unit.clone(), tgt_rank));
                        } else {
                            next_cells.push((lbl.clone(), u.clone(), *r));
                        }
                    }
                    "scrapper_consume" => {
                        if lbl != scrapper_food_lbl {
                            next_cells.push((lbl.clone(), u.clone(), *r));
                        }
                    }
                    "dryad_upgrade" => {
                        if lbl == &mv.source {
                            continue;
                        }
                        if lbl == &mv.target {
                            next_cells.push((lbl.clone(), u.clone(), r + 1));
                        } else {
                            next_cells.push((lbl.clone(), u.clone(), *r));
                        }
                    }
                    _ => {
                        // "standard" and "mime_merge"
                        if lbl == &mv.source {
                            continue;
                        }
                        if lbl == &mv.target {
                            next_cells.push((lbl.clone(), spawned_unit.clone(), r + 1));
                        } else {
                            next_cells.push((lbl.clone(), u.clone(), *r));
                        }
                    }
                }
            }

            let next_moves = evaluate_board_moves(next_cells, danger, damage_shares.clone());
            let best_next = next_moves.iter().filter(|m| m.allowed).map(|m| m.score).fold(0.0, f64::max);
            expected_future_score += deck_prob * best_next;
        }

        // EV = current move score + 0.5 * expected future best move score
        mv.score += 0.5 * expected_future_score;
    }

    initial_moves.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
    initial_moves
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
// 5. Fast Windows Process Memory Scanner & Batched Pointer Reader
// ============================================================================
#[inline(always)]
fn is_id_char(b: u8) -> bool {
    matches!(b, b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'_' | b'.' | b'<' | b'>' | b'`' | b'$' | b'[' | b']')
}

#[pyfunction]
fn scan_buffer_strings(base: u64, buf: &[u8], keywords: Vec<String>) -> Vec<(u64, String)> {
    let mut results = Vec::new();
    if buf.is_empty() || keywords.is_empty() {
        return results;
    }

    let kw_bytes: Vec<Vec<u8>> = keywords.iter().map(|k| k.to_ascii_lowercase().into_bytes()).collect();

    let mut low = vec![0u8; buf.len()];
    for (i, &b) in buf.iter().enumerate() {
        low[i] = b.to_ascii_lowercase();
    }

    for (k_idx, kw) in kw_bytes.iter().enumerate() {
        if kw.is_empty() || kw.len() > buf.len() {
            continue;
        }

        let kw_len = kw.len();
        let limit = buf.len() - kw_len;
        let mut i = 0;

        while i <= limit {
            if &low[i..i + kw_len] == kw.as_slice() {
                if i > 0 && is_id_char(buf[i - 1]) {
                    i += 1;
                    continue;
                }

                let tail_end = std::cmp::min(i + 96, buf.len());
                let tail = &buf[i..tail_end];
                let null_pos = tail.iter().position(|&c| c == 0).unwrap_or(tail.len());
                let s_bytes = &tail[..null_pos];

                if !s_bytes.is_empty() && s_bytes.len() <= 64 && s_bytes.iter().all(|&c| is_id_char(c)) {
                    if let Ok(s) = std::str::from_utf8(s_bytes) {
                        let s_low = s.to_ascii_lowercase();
                        if s_low.contains(&keywords[k_idx].to_ascii_lowercase()) {
                            results.push((base + i as u64, s.to_string()));
                        }
                    }
                }
                i += 1;
            } else {
                i += 1;
            }
        }
    }

    results
}

#[pyfunction]
fn scan_buffer_pointers(base: u64, buf: &[u8], targets: Vec<u64>) -> Vec<(u64, u64)> {
    let mut hits = Vec::new();
    let usable = (buf.len() / 8) * 8;
    if usable < 8 || targets.is_empty() {
        return hits;
    }

    let target_set: HashSet<u64> = targets.iter().copied().collect();

    for i in (0..usable).step_by(8) {
        let val = u64::from_le_bytes(buf[i..i + 8].try_into().unwrap());
        if target_set.contains(&val) {
            hits.push((base + i as u64, val));
        }
    }

    hits
}

#[cfg(windows)]
mod win_scanner {
    use super::*;
    use windows_sys::Win32::Foundation::HANDLE;
    use windows_sys::Win32::System::Diagnostics::Debug::ReadProcessMemory;
    use windows_sys::Win32::System::Memory::{
        VirtualQueryEx, MEMORY_BASIC_INFORMATION, MEM_COMMIT, PAGE_EXECUTE_READ,
        PAGE_EXECUTE_READWRITE, PAGE_EXECUTE_WRITECOPY, PAGE_GUARD, PAGE_READONLY,
        PAGE_READWRITE, PAGE_WRITECOPY,
    };

    #[derive(Clone, Copy)]
    struct SendHandle(usize);
    unsafe impl Send for SendHandle {}
    unsafe impl Sync for SendHandle {}

    const READABLE: u32 = PAGE_READONLY
        | PAGE_READWRITE
        | PAGE_WRITECOPY
        | PAGE_EXECUTE_READ
        | PAGE_EXECUTE_READWRITE
        | PAGE_EXECUTE_WRITECOPY;

    const WRITABLE: u32 =
        PAGE_READWRITE | PAGE_WRITECOPY | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;

    struct MemRegion {
        base: u64,
        size: usize,
    }

    #[inline(always)]
    pub unsafe fn raw_read(handle: HANDLE, addr: u64, buf: &mut [u8]) -> bool {
        if addr == 0 || buf.is_empty() {
            return false;
        }
        let mut read = 0;
        unsafe {
            ReadProcessMemory(
                handle,
                addr as *const c_void,
                buf.as_mut_ptr() as *mut c_void,
                buf.len(),
                &mut read,
            ) != 0
                && read == buf.len()
        }
    }

    #[inline(always)]
    pub unsafe fn read_u64(handle: HANDLE, addr: u64) -> Option<u64> {
        let mut buf = [0u8; 8];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(u64::from_le_bytes(buf))
        } else {
            None
        }
    }

    #[inline(always)]
    pub unsafe fn read_i32(handle: HANDLE, addr: u64) -> Option<i32> {
        let mut buf = [0u8; 4];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(i32::from_le_bytes(buf))
        } else {
            None
        }
    }

    pub fn read_il2cpp_string(handle_val: usize, str_ptr: u64) -> Option<String> {
        if str_ptr == 0 {
            return None;
        }
        let handle = handle_val as HANDLE;
        let len = unsafe { read_i32(handle, str_ptr + 0x10)? };
        if len < 0 || len > 256 {
            return None;
        }
        if len == 0 {
            return Some(String::new());
        }
        let byte_len = (len as usize) * 2;
        let mut buf = vec![0u8; byte_len];
        if unsafe { raw_read(handle, str_ptr + 0x14, &mut buf) } {
            let u16s: Vec<u16> = buf
                .chunks_exact(2)
                .map(|chunk| u16::from_le_bytes([chunk[0], chunk[1]]))
                .collect();
            String::from_utf16(&u16s).ok()
        } else {
            None
        }
    }

    pub fn batch_read_ranks(
        handle_val: usize,
        slot_addrs: Vec<u64>,
        rank_field_off: u64,
        text_member_off: u64,
    ) -> Vec<Option<i64>> {
        let handle = handle_val as HANDLE;
        slot_addrs
            .iter()
            .map(|&slot| {
                if slot == 0 {
                    return None;
                }
                let text_obj = unsafe { read_u64(handle, slot + rank_field_off)? };
                if text_obj == 0 {
                    return None;
                }
                let str_ptr = unsafe { read_u64(handle, text_obj + text_member_off)? };
                if str_ptr == 0 {
                    return None;
                }
                let s = read_il2cpp_string(handle_val, str_ptr)?;
                let digits: String = s.chars().filter(|c| c.is_ascii_digit()).collect();
                digits.parse::<i64>().ok()
            })
            .collect()
    }

    fn collect_regions(handle: HANDLE, writable_only: bool) -> Vec<MemRegion> {
        let mut regions = Vec::new();
        let mut addr: u64 = 0;
        let limit: u64 = 0x7FFF_FFFF_FFFF;
        let mut mbi: MEMORY_BASIC_INFORMATION = unsafe { std::mem::zeroed() };
        let mbi_size = std::mem::size_of::<MEMORY_BASIC_INFORMATION>();

        while addr < limit {
            let res = unsafe {
                VirtualQueryEx(
                    handle,
                    addr as *const c_void,
                    &mut mbi,
                    mbi_size,
                )
            };
            if res == 0 {
                break;
            }

            let base = mbi.BaseAddress as u64;
            let size = mbi.RegionSize;
            if size == 0 {
                break;
            }

            if mbi.State == MEM_COMMIT {
                let prot = mbi.Protect & 0xFF;
                let guard = (mbi.Protect & PAGE_GUARD) != 0;
                let ok = if writable_only {
                    (prot & WRITABLE) != 0 && !guard
                } else {
                    (prot & READABLE) != 0 && !guard
                };

                if ok && size >= 0x1000 && size <= (1 << 31) {
                    regions.push(MemRegion { base, size });
                }
            }

            addr = base.saturating_add(size as u64);
        }

        regions
    }

    pub fn scan_process_strings(handle_val: usize, keywords: Vec<String>) -> Vec<(u64, String)> {
        let handle = handle_val as HANDLE;
        let send_handle = SendHandle(handle_val);
        let regions = collect_regions(handle, false);
        const CHUNK_SIZE: usize = 4 * 1024 * 1024;

        let mut spans = Vec::new();
        for r in &regions {
            let mut off = 0;
            while off < r.size {
                let n = std::cmp::min(CHUNK_SIZE, r.size - off);
                spans.push((r.base + off as u64, n));
                off += n;
            }
        }

        spans
            .par_iter()
            .map(|&(addr, size)| {
                let mut buf = vec![0u8; size];
                let mut read = 0;
                let ok = unsafe {
                    ReadProcessMemory(
                        send_handle.0 as HANDLE,
                        addr as *const c_void,
                        buf.as_mut_ptr() as *mut c_void,
                        size,
                        &mut read,
                    )
                };
                if ok != 0 && read > 0 {
                    scan_buffer_strings(addr, &buf[..read], keywords.clone())
                } else {
                    Vec::new()
                }
            })
            .flatten()
            .collect()
    }

    pub fn scan_process_pointers(
        handle_val: usize,
        targets: Vec<u64>,
        writable_only: bool,
    ) -> Vec<(u64, u64)> {
        let handle = handle_val as HANDLE;
        let send_handle = SendHandle(handle_val);
        let regions = collect_regions(handle, writable_only);
        const CHUNK_SIZE: usize = 4 * 1024 * 1024;

        let mut spans = Vec::new();
        for r in &regions {
            let mut off = 0;
            while off < r.size {
                let n = std::cmp::min(CHUNK_SIZE, r.size - off);
                spans.push((r.base + off as u64, n));
                off += n;
            }
        }

        spans
            .par_iter()
            .map(|&(addr, size)| {
                let mut buf = vec![0u8; size];
                let mut read = 0;
                let ok = unsafe {
                    ReadProcessMemory(
                        send_handle.0 as HANDLE,
                        addr as *const c_void,
                        buf.as_mut_ptr() as *mut c_void,
                        size,
                        &mut read,
                    )
                };
                if ok != 0 && read > 0 {
                    scan_buffer_pointers(addr, &buf[..read], targets.clone())
                } else {
                    Vec::new()
                }
            })
            .flatten()
            .collect()
    }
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
        py.detach(move || {
            win_scanner::batch_read_ranks(handle, slot_addrs, rank_field_off, text_member_off)
        })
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
        py.detach(move || win_scanner::read_il2cpp_string(handle, str_ptr))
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
        py.detach(move || win_scanner::scan_process_strings(handle, keywords))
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
        py.detach(move || win_scanner::scan_process_pointers(handle, targets, writable_only))
    }
    #[cfg(not(windows))]
    {
        let _ = py;
        Vec::new()
    }
}

#[pymodule]
fn rr_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<CandidateMove>()?;
    m.add_function(wrap_pyfunction!(generate_human_path, m)?)?;
    m.add_function(wrap_pyfunction!(evaluate_board_moves, m)?)?;
    m.add_function(wrap_pyfunction!(expectimax_tree_search, m)?)?;
    m.add_function(wrap_pyfunction!(fast_thumbnail_l1_diff, m)?)?;
    m.add_function(wrap_pyfunction!(fast_cell_stats, m)?)?;
    m.add_function(wrap_pyfunction!(batch_read_ranks_py, m)?)?;
    m.add_function(wrap_pyfunction!(read_il2cpp_string_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_buffer_strings, m)?)?;
    m.add_function(wrap_pyfunction!(scan_buffer_pointers, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_strings_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_pointers_py, m)?)?;
    Ok(())
}
