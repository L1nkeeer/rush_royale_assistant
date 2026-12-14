//! Phase 2: Fast native BossStrikeDetector (BGR->HSV + masked NCC reticle matcher)
//! and parallel BGRA -> BGR ROI pixel converter / Win32 DIB helper.

use pyo3::prelude::*;
use pyo3::types::PyBytes;
use rayon::prelude::*;
use std::collections::HashMap;

// ============================================================================
// 1. BGR -> OpenCV HSV single-pass thresholds + EMA / Streak Strike Detector
// ============================================================================

#[inline(always)]
fn bgr_to_hsv_ocv(b: u8, g: u8, r: u8) -> (u8, u8, u8) {
    let bi = b as i32;
    let gi = g as i32;
    let ri = r as i32;

    let vmax = bi.max(gi).max(ri);
    let vmin = bi.min(gi).min(ri);
    let diff = vmax - vmin;

    let v = vmax as u8;
    if vmax == 0 || diff == 0 {
        return (0, 0, v);
    }

    let s = ((diff * 255 + (vmax >> 1)) / vmax).min(255) as u8;

    let mut h = if vmax == ri {
        (30 * (gi - bi)) / diff
    } else if vmax == gi {
        60 + (30 * (bi - ri)) / diff
    } else {
        120 + (30 * (ri - gi)) / diff
    };

    if h < 0 {
        h += 180;
    } else if h >= 180 {
        h -= 180;
    }
    (h as u8, s, v)
}

#[derive(Clone, Copy)]
struct TemplatePt {
    dx: usize,
    dy: usize,
    tb: f32,
    tg: f32,
    tr: f32,
}

#[derive(Clone)]
struct CachedTemplate {
    ts: usize,
    pts: Vec<TemplatePt>,
    t_norm_sq: f32,
    coarse_pts: Vec<TemplatePt>,
    coarse_t_norm_sq: f32,
}

#[derive(Clone)]
struct RawTemplate {
    key: String,
    default_threat: String,
    w: usize,
    h: usize,
    bgr: Vec<u8>,
    mask: Vec<u8>,
}

fn build_scaled_template(raw: &RawTemplate, ts: usize) -> Option<CachedTemplate> {
    if ts < 12 || raw.w < 2 || raw.h < 2 {
        return None;
    }

    // Area/bilinear-style downscale for BGR and nearest-neighbor for mask (matches cv2 INTER_AREA / INTER_NEAREST)
    let mut active_raw: Vec<(usize, usize, f32, f32, f32)> = Vec::new();
    let sx = raw.w as f32 / ts as f32;
    let sy = raw.h as f32 / ts as f32;

    for ty in 0..ts {
        let my = (((ty as f32 + 0.5) * sy) as usize).min(raw.h - 1);
        let y0 = ((ty as f32) * sy).floor() as usize;
        let y1 = (((ty + 1) as f32 * sy).ceil() as usize).clamp(y0 + 1, raw.h);

        for tx in 0..ts {
            let mx = (((tx as f32 + 0.5) * sx) as usize).min(raw.w - 1);
            if raw.mask[my * raw.w + mx] == 0 {
                continue;
            }
            let x0 = ((tx as f32) * sx).floor() as usize;
            let x1 = (((tx + 1) as f32 * sx).ceil() as usize).clamp(x0 + 1, raw.w);

            let mut sb = 0u32;
            let mut sg = 0u32;
            let mut sr = 0u32;
            let mut cnt = 0u32;
            for ry in y0..y1 {
                let row_off = ry * raw.w * 3;
                for rx in x0..x1 {
                    let p = row_off + rx * 3;
                    sb += raw.bgr[p] as u32;
                    sg += raw.bgr[p + 1] as u32;
                    sr += raw.bgr[p + 2] as u32;
                    cnt += 1;
                }
            }
            let inv = 1.0 / cnt.max(1) as f32;
            active_raw.push((tx, ty, sb as f32 * inv, sg as f32 * inv, sr as f32 * inv));
        }
    }

    if active_raw.len() < 16 {
        return None;
    }

    let n = active_raw.len() as f32;
    let mut sum_b = 0.0f32;
    let mut sum_g = 0.0f32;
    let mut sum_r = 0.0f32;
    for &(_, _, b, g, r) in &active_raw {
        sum_b += b;
        sum_g += g;
        sum_r += r;
    }
    let mb = sum_b / n;
    let mg = sum_g / n;
    let mr = sum_r / n;

    let mut pts = Vec::with_capacity(active_raw.len());
    let mut t_norm_sq = 0.0f32;
    for (dx, dy, b, g, r) in active_raw {
        let tb = b - mb;
        let tg = g - mg;
        let tr = r - mr;
        t_norm_sq += tb * tb + tg * tg + tr * tr;
        pts.push(TemplatePt { dx, dy, tb, tg, tr });
    }
    if t_norm_sq <= 1e-6 {
        return None;
    }

    // Coarse subset for 2x2 strided pre-filter (zero-meaned independently)
    let coarse_raw: Vec<(usize, usize, f32, f32, f32)> = pts
        .iter()
        .filter(|p| (p.dx & 1) == 0 && (p.dy & 1) == 0)
        .map(|p| (p.dx, p.dy, p.tb + mb, p.tg + mg, p.tr + mr))
        .collect();
    let (coarse_pts, coarse_t_norm_sq) = if coarse_raw.len() >= 12 {
        let cn = coarse_raw.len() as f32;
        let cmb = coarse_raw.iter().map(|x| x.2).sum::<f32>() / cn;
        let cmg = coarse_raw.iter().map(|x| x.3).sum::<f32>() / cn;
        let cmr = coarse_raw.iter().map(|x| x.4).sum::<f32>() / cn;
        let mut c_norm = 0.0f32;
        let cpts: Vec<TemplatePt> = coarse_raw
            .into_iter()
            .map(|(dx, dy, b, g, r)| {
                let tb = b - cmb;
                let tg = g - cmg;
                let tr = r - cmr;
                c_norm += tb * tb + tg * tg + tr * tr;
                TemplatePt { dx, dy, tb, tg, tr }
            })
            .collect();
        (cpts, c_norm)
    } else {
        (pts.clone(), t_norm_sq)
    };

    Some(CachedTemplate {
        ts,
        pts,
        t_norm_sq,
        coarse_pts,
        coarse_t_norm_sq,
    })
}

#[inline]
fn eval_patch_ncc(
    frame: &[u8],
    stride: usize,
    ox: usize,
    oy: usize,
    pts: &[TemplatePt],
    t_norm_sq: f32,
) -> f32 {
    let n = pts.len() as f32;
    let mut sum_ib = 0.0f32;
    let mut sum_ig = 0.0f32;
    let mut sum_ir = 0.0f32;
    let mut sum_ib2 = 0.0f32;
    let mut sum_ig2 = 0.0f32;
    let mut sum_ir2 = 0.0f32;
    let mut cross = 0.0f32;

    for pt in pts {
        let p = (oy + pt.dy) * stride + (ox + pt.dx) * 3;
        let b = unsafe { *frame.get_unchecked(p) } as f32;
        let g = unsafe { *frame.get_unchecked(p + 1) } as f32;
        let r = unsafe { *frame.get_unchecked(p + 2) } as f32;
        sum_ib += b;
        sum_ig += g;
        sum_ir += r;
        sum_ib2 += b * b;
        sum_ig2 += g * g;
        sum_ir2 += r * r;
        cross += b * pt.tb + g * pt.tg + r * pt.tr;
    }

    let vb = (sum_ib2 - (sum_ib * sum_ib) / n).max(0.0);
    let vg = (sum_ig2 - (sum_ig * sum_ig) / n).max(0.0);
    let vr = (sum_ir2 - (sum_ir * sum_ir) / n).max(0.0);
    let i_norm_sq = vb + vg + vr;
    let denom = (t_norm_sq * i_norm_sq).sqrt();
    if denom <= 1e-4 {
        0.0
    } else {
        cross / denom
    }
}

fn match_template_roi(
    frame: &[u8],
    stride: usize,
    x1: usize,
    y1: usize,
    x2: usize,
    y2: usize,
    tmpl: &CachedTemplate,
) -> f32 {
    let cw = x2 - x1;
    let ch = y2 - y1;
    let ts = tmpl.ts;
    if ts >= cw || ts >= ch {
        return 0.0;
    }
    let max_ox = x2 - ts;
    let max_oy = y2 - ts;

    let mut best = 0.0f32;
    let mut peaks: Vec<(usize, usize)> = Vec::new();

    if tmpl.coarse_t_norm_sq > 1e-6 {
        let mut oy = y1;
        while oy <= max_oy {
            let mut ox = x1;
            while ox <= max_ox {
                let s = eval_patch_ncc(
                    frame,
                    stride,
                    ox,
                    oy,
                    &tmpl.coarse_pts,
                    tmpl.coarse_t_norm_sq,
                );
                if s >= 0.40 {
                    peaks.push((ox, oy));
                }
                ox += 3;
            }
            oy += 3;
        }
    }

    for (px, py) in peaks {
        let sy0 = py.saturating_sub(1).max(y1);
        let sy1 = (py + 1).min(max_oy);
        let sx0 = px.saturating_sub(1).max(x1);
        let sx1 = (px + 1).min(max_ox);
        for oy in sy0..=sy1 {
            for ox in sx0..=sx1 {
                let s = eval_patch_ncc(frame, stride, ox, oy, &tmpl.pts, tmpl.t_norm_sq);
                if s > best {
                    best = s;
                }
            }
        }
    }
    best
}

#[inline]
fn is_purple_red_caster(slug: &str) -> bool {
    matches!(
        slug,
        "shaman"
            | "witch"
            | "demonologist"
            | "cultist"
            | "stasis"
            | "pyrotechnic"
            | "darkmoloch"
            | "vampire"
            | "hex"
    )
}

#[inline]
fn compute_cell_hsv_ratios(
    frame: &[u8],
    stride: usize,
    x1: usize,
    y1: usize,
    x2: usize,
    y2: usize,
) -> (f64, f64, f64) {
    let w = x2 - x1;
    let h = y2 - y1;
    let total = w * h;
    if total == 0 {
        return (0.0, 0.0, 0.0);
    }
    let mut fire_cnt = 0u32;
    let mut assassin_cnt = 0u32;
    let mut bright_cnt = 0u32;

    for y in y1..y2 {
        let row_start = y * stride + x1 * 3;
        let row = &frame[row_start..row_start + w * 3];
        for px in row.chunks_exact(3) {
            let (hc, sc, vc) = bgr_to_hsv_ocv(px[0], px[1], px[2]);
            if (hc <= 22 || hc >= 165) && sc >= 145 && vc >= 150 {
                fire_cnt += 1;
            }
            if (132..=172).contains(&hc) && sc >= 120 && vc >= 115 {
                assassin_cnt += 1;
            }
            if vc >= 210 && sc >= 110 {
                bright_cnt += 1;
            }
        }
    }
    let inv = 1.0 / (total as f64);
    (
        fire_cnt as f64 * inv,
        assassin_cnt as f64 * inv,
        bright_cnt as f64 * inv,
    )
}

#[pyclass]
pub struct RustStrikeDetector {
    hold_sec: f64,
    baselines: HashMap<String, (f64, f64, f64)>,
    signatures: HashMap<String, (String, i64)>,
    cell_changed_at: HashMap<String, f64>,
    streaks: HashMap<String, (String, usize)>,
    active_targets: HashMap<String, (String, f64)>,
    raw_templates: Vec<RawTemplate>,
    scaled_cache: HashMap<(String, usize), CachedTemplate>,
}

#[pymethods]
impl RustStrikeDetector {
    #[new]
    #[pyo3(signature = (hold_sec = 1.6))]
    pub fn new(hold_sec: f64) -> Self {
        Self {
            hold_sec,
            baselines: HashMap::new(),
            signatures: HashMap::new(),
            cell_changed_at: HashMap::new(),
            streaks: HashMap::new(),
            active_targets: HashMap::new(),
            raw_templates: Vec::new(),
            scaled_cache: HashMap::new(),
        }
    }

    pub fn add_template(
        &mut self,
        key: String,
        default_threat: String,
        w: usize,
        h: usize,
        bgr_bytes: &[u8],
        mask_bytes: &[u8],
    ) {
        if w < 2 || h < 2 || bgr_bytes.len() < w * h * 3 || mask_bytes.len() < w * h {
            return;
        }
        self.raw_templates.push(RawTemplate {
            key,
            default_threat,
            w,
            h,
            bgr: bgr_bytes[..w * h * 3].to_vec(),
            mask: mask_bytes[..w * h].to_vec(),
        });
    }

    pub fn reset(&mut self) {
        self.baselines.clear();
        self.signatures.clear();
        self.cell_changed_at.clear();
        self.streaks.clear();
        self.active_targets.clear();
    }

    pub fn template_count(&self) -> usize {
        self.raw_templates.len()
    }

    /// Evaluates all cells over a dense BGR bytes slice in one Rust pass.
    #[allow(clippy::too_many_arguments)]
    pub fn detect(
        &mut self,
        py: Python<'_>,
        vp_bgr: &[u8],
        vw: usize,
        vh: usize,
        stride: usize,
        cells: Vec<(String, String, i64, bool, usize, usize, usize, usize)>,
        prefer_assassin: bool,
        prefer_warlock: bool,
        known_non_strike_boss: bool,
        now_ts: f64,
    ) -> HashMap<String, String> {
        let _ = py;
        self.detect_impl(
            vp_bgr,
            vw,
            vh,
            stride,
            cells,
            prefer_assassin,
            prefer_warlock,
            known_non_strike_boss,
            now_ts,
        )
    }

    /// Zero-copy pointer entry point for numpy BGR arrays (supports strided ROIs without `.tobytes()`).
    #[allow(clippy::too_many_arguments)]
    pub fn detect_ptr(
        &mut self,
        py: Python<'_>,
        data_ptr: usize,
        vw: usize,
        vh: usize,
        stride: usize,
        cells: Vec<(String, String, i64, bool, usize, usize, usize, usize)>,
        prefer_assassin: bool,
        prefer_warlock: bool,
        known_non_strike_boss: bool,
        now_ts: f64,
    ) -> HashMap<String, String> {
        if data_ptr == 0 || vw < 40 || vh < 40 || stride < vw * 3 {
            return HashMap::new();
        }
        let byte_len = (vh - 1) * stride + vw * 3;
        py.detach(move || {
            let vp_bgr = unsafe { std::slice::from_raw_parts(data_ptr as *const u8, byte_len) };
            self.detect_impl(
                vp_bgr,
                vw,
                vh,
                stride,
                cells,
                prefer_assassin,
                prefer_warlock,
                known_non_strike_boss,
                now_ts,
            )
        })
    }
}

impl RustStrikeDetector {
    #[allow(clippy::too_many_arguments)]
    fn detect_impl(
        &mut self,
        vp_bgr: &[u8],
        vw: usize,
        vh: usize,
        stride: usize,
        cells: Vec<(String, String, i64, bool, usize, usize, usize, usize)>,
        prefer_assassin: bool,
        prefer_warlock: bool,
        known_non_strike_boss: bool,
        now_ts: f64,
    ) -> HashMap<String, String> {
        if vw < 40 || vh < 40 || stride < vw * 3 || vp_bgr.len() < (vh - 1) * stride + vw * 3 {
            return HashMap::new();
        }

        let mut occupied_labels: Vec<String> = Vec::with_capacity(cells.len());

        for (lbl, u_slug, rank_raw, occ, x1, y1, x2, y2) in cells {
            if lbl.is_empty() {
                continue;
            }
            if !occ {
                self.baselines.remove(&lbl);
                self.signatures.remove(&lbl);
                self.cell_changed_at.remove(&lbl);
                self.streaks.remove(&lbl);
                self.active_targets.remove(&lbl);
                continue;
            }
            occupied_labels.push(lbl.clone());
            let sig = (u_slug.clone(), rank_raw.max(1));
            let prev_sig = self.signatures.get(&lbl).cloned();
            if prev_sig.as_ref() != Some(&sig) {
                self.signatures.insert(lbl.clone(), sig);
                self.baselines.remove(&lbl);
                self.streaks.remove(&lbl);
                self.active_targets.remove(&lbl);
                if prev_sig.is_some() {
                    self.cell_changed_at.insert(lbl.clone(), now_ts);
                }
            }

            if let Some(&changed_at) = self.cell_changed_at.get(&lbl) {
                if (now_ts - changed_at) < 1.2 {
                    continue;
                }
            } else if (now_ts - (-999.0)) < 1.2 {
                continue;
            }

            let x1c = x1.min(vw);
            let y1c = y1.min(vh);
            let x2c = x2.min(vw);
            let y2c = y2.min(vh);
            if x2c <= x1c + 4 || y2c <= y1c + 4 {
                continue;
            }

            let (fire_r, assassin_r, bright_r) =
                compute_cell_hsv_ratios(vp_bgr, stride, x1c, y1c, x2c, y2c);

            let base = match self.baselines.get(&lbl).copied() {
                Some(b) => b,
                None => {
                    if fire_r >= 0.42 {
                        let b = (0.08, assassin_r.min(0.12), 0.08);
                        self.baselines.insert(lbl.clone(), b);
                        b
                    } else if assassin_r >= 0.42 {
                        let b = (fire_r.min(0.12), 0.08, 0.08);
                        self.baselines.insert(lbl.clone(), b);
                        b
                    } else {
                        self.baselines.insert(lbl, (fire_r, assassin_r, bright_r));
                        continue;
                    }
                }
            };

            let (b_fire, b_assassin, b_bright) = base;
            let d_fire = fire_r - b_fire;
            let d_assassin = assassin_r - b_assassin;
            let d_bright = bright_r - b_bright;

            let (fire_hit, assassin_hit) = if known_non_strike_boss {
                (false, false)
            } else if prefer_warlock {
                (
                    (d_fire >= 0.22 && fire_r >= 0.28)
                        || (d_fire >= 0.17 && d_bright >= 0.14 && fire_r >= 0.24),
                    d_assassin >= 0.42 && assassin_r >= 0.48,
                )
            } else if prefer_assassin {
                let fh = d_fire >= 0.42 && fire_r >= 0.48;
                let ah = if is_purple_red_caster(&u_slug) {
                    d_assassin >= 0.30 && assassin_r >= 0.38
                } else {
                    (d_assassin >= 0.22 && assassin_r >= 0.28)
                        || (d_assassin >= 0.17 && d_bright >= 0.14 && assassin_r >= 0.24)
                };
                (fh, ah)
            } else {
                (
                    d_fire >= 0.40 && fire_r >= 0.45,
                    d_assassin >= 0.42 && assassin_r >= 0.48,
                )
            };

            // Reticle template matching (with color-aura pre-gate & cached sparse templates)
            let template_hit = self.match_reticle_templates_native(
                vp_bgr,
                stride,
                x1c,
                y1c,
                x2c,
                y2c,
                fire_r,
                assassin_r,
                d_bright,
                prefer_assassin,
                prefer_warlock,
            );

            let mut threat: Option<&'static str> = None;
            let mut max_delta = 0.0f64;

            if let Some(th) = template_hit {
                threat = Some(th);
                max_delta = d_fire.max(d_assassin).max(0.28);
            } else if fire_hit && assassin_hit {
                threat = Some(if prefer_assassin && !prefer_warlock {
                    "assassin"
                } else if prefer_warlock && !prefer_assassin {
                    "warlock"
                } else if d_fire >= d_assassin {
                    "warlock"
                } else {
                    "assassin"
                });
                max_delta = d_fire.max(d_assassin);
            } else if fire_hit {
                threat = Some("warlock");
                max_delta = d_fire;
            } else if assassin_hit {
                threat = Some("assassin");
                max_delta = d_assassin;
            }

            if let Some(th) = threat {
                let cnt = match self.streaks.get(&lbl) {
                    Some((prev_t, prev_cnt)) if prev_t == th => prev_cnt + 1,
                    _ => 1,
                };
                self.streaks.insert(lbl.clone(), (th.to_string(), cnt));
                let needed = if max_delta >= 0.36 { 2 } else { 3 };
                if template_hit.is_some() || cnt >= needed {
                    self.active_targets
                        .insert(lbl, (th.to_string(), now_ts + self.hold_sec));
                }
            } else {
                self.streaks.remove(&lbl);
                self.baselines.insert(
                    lbl,
                    (
                        0.85 * b_fire + 0.15 * fire_r,
                        0.85 * b_assassin + 0.15 * assassin_r,
                        0.85 * b_bright + 0.15 * bright_r,
                    ),
                );
            }
        }

        self.active_targets
            .retain(|lbl, (_, expiry)| occupied_labels.iter().any(|l| l == lbl) && now_ts <= *expiry);

        self.active_targets
            .iter()
            .map(|(k, (v, _))| (k.clone(), v.clone()))
            .collect()
    }

    #[allow(clippy::too_many_arguments)]
    fn match_reticle_templates_native(
        &mut self,
        frame: &[u8],
        stride: usize,
        x1: usize,
        y1: usize,
        x2: usize,
        y2: usize,
        fire_r: f64,
        assassin_r: f64,
        d_bright: f64,
        prefer_assassin: bool,
        prefer_warlock: bool,
    ) -> Option<&'static str> {
        if self.raw_templates.is_empty() {
            return None;
        }
        let cw = x2 - x1;
        let ch = y2 - y1;
        let min_side = ch.min(cw);
        if min_side < 20 {
            return None;
        }

        let mut best_threat: Option<&'static str> = None;
        let mut best_score = 0.0f32;

        // Pre-populate any needed scaled templates first (avoiding borrow conflict)
        let keys_len = self.raw_templates.len();
        for idx in 0..keys_len {
            let key = self.raw_templates[idx].key.clone();
            let default_threat = self.raw_templates[idx].default_threat.clone();

            if key == "witch_target_ring" || key == "boss_target_ring" {
                if fire_r < 0.08 && assassin_r < 0.08 {
                    continue;
                }
            } else if key == "assassin_hit_fx" {
                if assassin_r < 0.08 {
                    continue;
                }
            } else if key == "darkpriest_target" && assassin_r < 0.06 && d_bright < 0.08 {
                continue;
            }

            for scale_frac in [0.62f64, 0.71f64, 0.80f64] {
                let ts = ((min_side as f64 * scale_frac).round() as usize).max(12);
                if ts >= ch || ts >= cw {
                    continue;
                }
                let cache_key = (key.clone(), ts);
                if !self.scaled_cache.contains_key(&cache_key) {
                    if let Some(built) = build_scaled_template(&self.raw_templates[idx], ts) {
                        self.scaled_cache.insert(cache_key.clone(), built);
                    }
                }
                if let Some(tmpl) = self.scaled_cache.get(&cache_key) {
                    let score = match_template_roi(frame, stride, x1, y1, x2, y2, tmpl);
                    if score >= 0.66 && score > best_score {
                        best_score = score;
                        best_threat = if key == "boss_target_ring" {
                            Some(if prefer_assassin && !prefer_warlock {
                                "assassin"
                            } else if prefer_warlock && !prefer_assassin {
                                "warlock"
                            } else if assassin_r >= fire_r {
                                "assassin"
                            } else {
                                "warlock"
                            })
                        } else {
                            match default_threat.as_str() {
                                "assassin" => Some("assassin"),
                                "priest" => Some("priest"),
                                _ => Some("warlock"),
                            }
                        };
                    }
                }
            }
        }
        best_threat
    }
}

// ============================================================================
// 2. Fast Parallel BGRA -> BGR ROI Converter
// ============================================================================

/// Crops and strips alpha from a dense BGRA buffer (`src_w x src_h x 4`) into contiguous BGR bytes.
#[pyfunction]
#[pyo3(signature = (src_bgra, src_w, src_h, roi_x = 0, roi_y = 0, roi_w = None, roi_h = None))]
pub fn bgra_roi_to_bgr_bytes_py<'py>(
    py: Python<'py>,
    src_bgra: &[u8],
    src_w: usize,
    src_h: usize,
    roi_x: usize,
    roi_y: usize,
    roi_w: Option<usize>,
    roi_h: Option<usize>,
) -> PyResult<Bound<'py, PyBytes>> {
    let rw = roi_w.unwrap_or_else(|| src_w.saturating_sub(roi_x));
    let rh = roi_h.unwrap_or_else(|| src_h.saturating_sub(roi_y));
    if src_w == 0 || src_h == 0 || rw == 0 || rh == 0 || roi_x + rw > src_w || roi_y + rh > src_h {
        return Ok(PyBytes::new(py, &[]));
    }
    let needed = src_w * src_h * 4;
    if src_bgra.len() < needed {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "source BGRA buffer shorter than src_w * src_h * 4",
        ));
    }

    let out_len = rw * rh * 3;
    let src_stride = src_w * 4;
    let dst_stride = rw * 3;

    let use_ssse3 = {
        #[cfg(target_arch = "x86_64")]
        {
            std::arch::is_x86_feature_detected!("ssse3")
        }
        #[cfg(not(target_arch = "x86_64"))]
        {
            false
        }
    };

    // Sequential tight unrolled copy avoids rayon task scheduling overhead for sub-4MB ROIs.
    PyBytes::new_with(py, out_len, |dst| {
        if out_len <= 4 * 1024 * 1024 {
            for dy in 0..rh {
                let srow_start = (roi_y + dy) * src_stride + roi_x * 4;
                let drow_start = dy * dst_stride;
                pack_bgra_row(
                    &src_bgra[srow_start..srow_start + rw * 4],
                    &mut dst[drow_start..drow_start + dst_stride],
                    use_ssse3,
                );
            }
        } else {
            dst.par_chunks_mut(dst_stride)
                .enumerate()
                .for_each(|(dy, drow)| {
                    let srow_start = (roi_y + dy) * src_stride + roi_x * 4;
                    let srow = &src_bgra[srow_start..srow_start + rw * 4];
                    pack_bgra_row(srow, drow, use_ssse3);
                });
        }
        Ok(())
    })
}

#[inline(always)]
fn pack_bgra_row(srow: &[u8], drow: &mut [u8], use_ssse3: bool) {
    #[cfg(target_arch = "x86_64")]
    {
        if use_ssse3 {
            unsafe { pack_bgra_row_ssse3(srow, drow) };
            return;
        }
    }
    let _ = use_ssse3;
    pack_bgra_row_scalar(srow, drow);
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "ssse3")]
unsafe fn pack_bgra_row_ssse3(srow: &[u8], drow: &mut [u8]) {
    use std::arch::x86_64::*;
    unsafe {
        let mask = _mm_setr_epi8(0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14, -1, -1, -1, -1);
        let mut i = 0usize;
        let mut o = 0usize;
        let len = srow.len();
        let dlen = drow.len();
        while i + 16 <= len && o + 16 <= dlen {
            let v = _mm_loadu_si128(srow.as_ptr().add(i) as *const __m128i);
            let packed = _mm_shuffle_epi8(v, mask);
            _mm_storeu_si128(drow.as_mut_ptr().add(o) as *mut __m128i, packed);
            i += 16;
            o += 12;
        }
        if i < len && o < dlen {
            pack_bgra_row_scalar(&srow[i..], &mut drow[o..]);
        }
    }
}

#[inline(always)]
fn pack_bgra_row_scalar(srow: &[u8], drow: &mut [u8]) {
    let mut s_chunks = srow.chunks_exact(16);
    let mut d_chunks = drow.chunks_exact_mut(12);
    for (s, d) in s_chunks.by_ref().zip(d_chunks.by_ref()) {
        d[0] = s[0];
        d[1] = s[1];
        d[2] = s[2];
        d[3] = s[4];
        d[4] = s[5];
        d[5] = s[6];
        d[6] = s[8];
        d[7] = s[9];
        d[8] = s[10];
        d[9] = s[12];
        d[10] = s[13];
        d[11] = s[14];
    }
    for (s, d) in s_chunks
        .remainder()
        .chunks_exact(4)
        .zip(d_chunks.into_remainder().chunks_exact_mut(3))
    {
        d[0] = s[0];
        d[1] = s[1];
        d[2] = s[2];
    }
}

/// Zero-copy raw-pointer BGRA -> BGR ROI converter (writes straight into pre-allocated DIB/numpy buffer).
/// Safety: caller passes valid `src_ptr` (>= src_w * src_h * 4) and `dst_ptr` (>= roi_w * roi_h * 3).
#[pyfunction]
#[pyo3(signature = (src_ptr, src_w, src_h, roi_x, roi_y, roi_w, roi_h, dst_ptr))]
#[allow(clippy::too_many_arguments)]
pub fn bgra_ptr_to_bgr_roi_into_py(
    py: Python<'_>,
    src_ptr: usize,
    src_w: usize,
    src_h: usize,
    roi_x: usize,
    roi_y: usize,
    roi_w: usize,
    roi_h: usize,
    dst_ptr: usize,
) -> bool {
    if src_ptr == 0
        || dst_ptr == 0
        || roi_w == 0
        || roi_h == 0
        || roi_x + roi_w > src_w
        || roi_y + roi_h > src_h
    {
        return false;
    }
    let use_ssse3 = {
        #[cfg(target_arch = "x86_64")]
        {
            std::arch::is_x86_feature_detected!("ssse3")
        }
        #[cfg(not(target_arch = "x86_64"))]
        {
            false
        }
    };
    py.detach(move || {
        let src_len = src_w * src_h * 4;
        let dst_len = roi_w * roi_h * 3;
        let src = unsafe { std::slice::from_raw_parts(src_ptr as *const u8, src_len) };
        let dst = unsafe { std::slice::from_raw_parts_mut(dst_ptr as *mut u8, dst_len) };
        let src_stride = src_w * 4;
        let dst_stride = roi_w * 3;
        if dst_len <= 4 * 1024 * 1024 {
            for dy in 0..roi_h {
                let srow_start = (roi_y + dy) * src_stride + roi_x * 4;
                let drow_start = dy * dst_stride;
                pack_bgra_row(
                    &src[srow_start..srow_start + roi_w * 4],
                    &mut dst[drow_start..drow_start + dst_stride],
                    use_ssse3,
                );
            }
        } else {
            dst.par_chunks_mut(dst_stride)
                .enumerate()
                .for_each(|(dy, drow)| {
                    let srow_start = (roi_y + dy) * src_stride + roi_x * 4;
                    let srow = &src[srow_start..srow_start + roi_w * 4];
                    pack_bgra_row(srow, drow, use_ssse3);
                });
        }
        true
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hsv_matches_pure_red_and_magenta() {
        // Pure red in BGR = (0, 0, 255) -> H=0, S=255, V=255
        let (h, s, v) = bgr_to_hsv_ocv(0, 0, 255);
        assert_eq!((h, s, v), (0, 255, 255));
        // Assassin magenta-violet in BGR = (210, 40, 235)
        let (h2, s2, v2) = bgr_to_hsv_ocv(210, 40, 235);
        assert!((132..=172).contains(&h2));
        assert!(s2 >= 120);
        assert!(v2 >= 115);
    }

    #[test]
    fn sparse_template_matcher_finds_ring() {
        let mut frame = vec![50u8; 200 * 160 * 3];
        // Synthetic 64x64 bright orange ring template
        let ts = 48usize;
        let mut tbgr = vec![0u8; ts * ts * 3];
        let mut tmask = vec![0u8; ts * ts];
        for y in 0..ts {
            for x in 0..ts {
                let dx = x as f32 - 23.5;
                let dy = y as f32 - 23.5;
                let d = (dx * dx + dy * dy).sqrt();
                if (16.0..=22.0).contains(&d) {
                    tmask[y * ts + x] = 255;
                    let p = (y * ts + x) * 3;
                    tbgr[p] = (20 + x * 2) as u8;
                    tbgr[p + 1] = (100 + y * 2) as u8;
                    tbgr[p + 2] = (250 - x) as u8;
                }
            }
        }
        // Paint the exact ring inside crop [20..120, 20..120]
        for y in 0..ts {
            for x in 0..ts {
                if tmask[y * ts + x] > 0 {
                    let fp = ((40 + y) * 160 + (50 + x)) * 3;
                    let tp = (y * ts + x) * 3;
                    frame[fp..fp + 3].copy_from_slice(&tbgr[tp..tp + 3]);
                }
            }
        }
        let raw = RawTemplate {
            key: "boss_target_ring".to_string(),
            default_threat: "warlock".to_string(),
            w: ts,
            h: ts,
            bgr: tbgr,
            mask: tmask,
        };
        let cached = build_scaled_template(&raw, 48).unwrap();
        let score = match_template_roi(&frame, 160 * 3, 20, 20, 120, 120, &cached);
        assert!(score > 0.90, "expected >0.90 got {}", score);
    }

    #[test]
    fn pack_bgra_row_strips_alpha() {
        let src = vec![10, 20, 30, 255, 40, 50, 60, 255, 70, 80, 90, 0, 1, 2, 3, 128, 9, 8, 7, 255];
        let mut dst = vec![0u8; 15];
        pack_bgra_row(&src, &mut dst, false);
        assert_eq!(dst, vec![10, 20, 30, 40, 50, 60, 70, 80, 90, 1, 2, 3, 9, 8, 7]);
    }
}
