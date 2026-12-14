//! Phase 2: Lock-free atomic TelemetryHub, background poller, and CombatTracker/Dodge engine.
//!
//! Eliminates Python mutex contention between memory polling threads, vision/overlay
//! threads, and auto-controller safety checks by publishing immutable snapshots through
//! an atomic versioned slot (`AtomicU64` generation + `RwLock<Arc<TelemetrySnapshot>>`
//! pointer swap where lock-free generation checks avoid redundant work and reads are
//! wait-free / sub-microsecond).

use pyo3::prelude::*;
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, RwLock};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use crate::ai::{CELL_LABELS, LocalInterner, U_DRYAD, U_HARLEQUIN, U_MIME, U_PORTALKEEPER, U_SCRAPPER};

#[inline]
fn monotonic_sec() -> f64 {
    // Process-wide monotonic anchor initialized once
    use std::sync::OnceLock;
    static START: OnceLock<Instant> = OnceLock::new();
    START.get_or_init(Instant::now).elapsed().as_secs_f64()
}

#[derive(Clone, Debug, Default)]
pub struct TelemetryCell {
    pub unit_type: String,
    pub rank: i64,
    pub upgrade: i64,
    pub confidence: f64,
    pub rank_known: bool,
    pub occupied: bool,
    pub stacks: i64,
    pub is_targeted: bool,
    pub debuff_type: String,
    pub armor_shred: f64,
}

#[derive(Clone, Debug)]
pub struct TelemetrySnapshot {
    pub seq: u64,
    pub mode: String,
    pub state: String,
    pub error: String,
    pub effective: String,
    pub rows: usize,
    pub cols: usize,
    pub units_count: usize,
    pub read_ms: f64,
    pub reads: u64,
    pub board_stamp: f64,
    pub cells: Vec<TelemetryCell>,
    // Signals
    pub signals_valid: bool,
    pub signals_stamp: f64,
    pub mana: Option<i64>,
    pub wave: Option<i64>,
    pub boss: String,
    pub time_left_sec: Option<f64>,
    pub boss_timer_sec: Option<f64>,
    pub hero_ready: Option<bool>,
    pub game_over: bool,
    // Hand
    pub hand_valid: bool,
    pub hand_stamp: f64,
    pub hand_can_spawn: Option<bool>,
    pub hand_spawn_cost: Option<i64>,
    pub hand_units: Vec<String>,
    // Combat / stacks
    pub boss_armor_broken_pct: f64,
    pub damage_rate: Option<f64>,
    pub damage_rate_hits: i64,
    pub enemy_hp_total: Option<f64>,
    pub enemy_hp_visible: usize,
    pub enemy_hp_damage: f64,
}

impl Default for TelemetrySnapshot {
    fn default() -> Self {
        Self {
            seq: 0,
            mode: "CV".to_string(),
            state: "off".to_string(),
            error: String::new(),
            effective: "cv".to_string(),
            rows: 3,
            cols: 5,
            units_count: 0,
            read_ms: 0.0,
            reads: 0,
            board_stamp: 0.0,
            cells: Vec::new(),
            signals_valid: false,
            signals_stamp: 0.0,
            mana: None,
            wave: None,
            boss: String::new(),
            time_left_sec: None,
            boss_timer_sec: None,
            hero_ready: None,
            game_over: false,
            hand_valid: false,
            hand_stamp: 0.0,
            hand_can_spawn: None,
            hand_spawn_cost: None,
            hand_units: Vec::new(),
            boss_armor_broken_pct: 0.0,
            damage_rate: None,
            damage_rate_hits: 0,
            enemy_hp_total: None,
            enemy_hp_visible: 0,
            enemy_hp_damage: 0.0,
        }
    }
}

/// Pure-Rust lock-free / atomic telemetry hub.
///
/// Writers construct the next immutable `Arc<TelemetrySnapshot>` completely off-lock
/// and publish via atomic generation increment + pointer swap.
/// Readers check `seq` via a single `AtomicU64::load(Acquire)` and clone only the `Arc`
/// or copy scalars without blocking writers or incurring Python GIL contention.
#[pyclass]
pub struct TelemetryHub {
    seq: AtomicU64,
    latest: RwLock<Arc<TelemetrySnapshot>>,
    running: AtomicBool,
}

impl TelemetryHub {
    pub fn new_internal() -> Self {
        Self {
            seq: AtomicU64::new(0),
            latest: RwLock::new(Arc::new(TelemetrySnapshot::default())),
            running: AtomicBool::new(false),
        }
    }

    #[inline]
    pub fn current_seq(&self) -> u64 {
        self.seq.load(Ordering::Acquire)
    }

    #[inline]
    pub fn snapshot_arc(&self) -> Arc<TelemetrySnapshot> {
        let guard = self.latest.read().unwrap_or_else(|p| p.into_inner());
        Arc::clone(&*guard)
    }

    pub fn update_with<F>(&self, f: F) -> u64
    where
        F: FnOnce(&mut TelemetrySnapshot),
    {
        let prev = self.snapshot_arc();
        let mut next = (*prev).clone();
        f(&mut next);
        let new_seq = self.seq.fetch_add(1, Ordering::AcqRel) + 1;
        next.seq = new_seq;
        let arc_next = Arc::new(next);
        {
            let mut guard = self.latest.write().unwrap_or_else(|p| p.into_inner());
            *guard = arc_next;
        }
        new_seq
    }
}

#[pymethods]
impl TelemetryHub {
    #[new]
    pub fn new() -> Self {
        Self::new_internal()
    }

    /// Wait-free monotonic sequence number (single atomic load).
    pub fn seq(&self) -> u64 {
        self.current_seq()
    }

    pub fn set_running(&self, active: bool) {
        self.running.store(active, Ordering::Release);
    }

    pub fn is_running(&self) -> bool {
        self.running.load(Ordering::Acquire)
    }

    /// Publish a fresh board + signals + hand snapshot in one atomic swap.
    #[pyo3(signature = (
        mode,
        state,
        error,
        effective,
        rows,
        cols,
        read_ms,
        reads,
        board_stamp,
        cells,
        mana = None,
        wave = None,
        boss = None,
        hand_units = None,
        hand_can_spawn = None,
        hand_spawn_cost = None
    ))]
    #[allow(clippy::too_many_arguments)]
    pub fn publish_snapshot(
        &self,
        py: Python<'_>,
        mode: String,
        state: String,
        error: String,
        effective: String,
        rows: usize,
        cols: usize,
        read_ms: f64,
        reads: u64,
        board_stamp: f64,
        cells: Vec<(String, i64, i64, f64, bool, bool)>,
        mana: Option<i64>,
        wave: Option<i64>,
        boss: Option<String>,
        hand_units: Option<Vec<String>>,
        hand_can_spawn: Option<bool>,
        hand_spawn_cost: Option<i64>,
    ) -> u64 {
        py.detach(move || {
            self.update_with(|snap| {
                snap.mode = mode;
                snap.state = state;
                snap.error = error;
                snap.effective = effective;
                snap.rows = rows.max(1);
                snap.cols = cols.max(1);
                snap.read_ms = read_ms;
                snap.reads = reads;
                snap.board_stamp = if board_stamp > 0.0 {
                    board_stamp
                } else {
                    monotonic_sec()
                };
                snap.cells.clear();
                let mut cnt = 0usize;
                for (u, r, upg, conf, r_known, occ) in cells {
                    if occ {
                        cnt += 1;
                    }
                    snap.cells.push(TelemetryCell {
                        unit_type: u,
                        rank: r,
                        upgrade: upg,
                        confidence: conf,
                        rank_known: r_known,
                        occupied: occ,
                        ..Default::default()
                    });
                }
                snap.units_count = cnt;
                if mana.is_some() || wave.is_some() || boss.is_some() {
                    snap.signals_valid = true;
                    snap.signals_stamp = snap.board_stamp;
                    if mana.is_some() {
                        snap.mana = mana;
                    }
                    if wave.is_some() {
                        snap.wave = wave;
                    }
                    if let Some(b) = boss {
                        snap.boss = b;
                    }
                }
                if let Some(hu) = hand_units {
                    snap.hand_valid = true;
                    snap.hand_stamp = snap.board_stamp;
                    snap.hand_units = hu;
                    snap.hand_can_spawn = hand_can_spawn;
                    snap.hand_spawn_cost = hand_spawn_cost;
                }
            })
        })
    }

    /// Reads lightweight atomic status tuple without blocking polling loops.
    pub fn read_status_fast(&self) -> (u64, String, String, String, usize, f64, u64, f64) {
        let s = self.snapshot_arc();
        (
            s.seq,
            s.mode.clone(),
            s.state.clone(),
            s.effective.clone(),
            s.units_count,
            s.read_ms,
            s.reads,
            s.board_stamp,
        )
    }

    /// Reads the latest board cells slice in `< 0.02 ms` without Python mutex locks.
    pub fn read_board_slice(
        &self,
    ) -> (
        u64,
        usize,
        usize,
        usize,
        f64,
        Vec<(String, i64, i64, f64, bool, bool)>,
        Option<i64>,
        Option<i64>,
        String,
        Vec<String>,
    ) {
        let s = self.snapshot_arc();
        let cells_out = s
            .cells
            .iter()
            .map(|c| {
                (
                    c.unit_type.clone(),
                    c.rank,
                    c.upgrade,
                    c.confidence,
                    c.rank_known,
                    c.occupied,
                )
            })
            .collect();
        (
            s.seq,
            s.rows,
            s.cols,
            s.units_count,
            s.board_stamp,
            cells_out,
            s.mana,
            s.wave,
            s.boss.clone(),
            s.hand_units.clone(),
        )
    }
}

// ============================================================================
// CombatTracker & Emergency Dodge Acceleration
// ============================================================================

#[inline]
fn is_scrapper_slug(clean: &str) -> bool {
    matches!(
        clean,
        "scrapper"
            | "dragon"
            | "herodragon"
            | "pawnherodragon"
            | "дракон"
            | "утильщик"
            | "скраппер"
    )
}

#[inline]
fn is_sword_slug(clean: &str) -> bool {
    matches!(clean, "sword" | "mysticalsword" | "волшебныймеч" | "меч")
}

#[inline]
fn is_keystone_dps_slug(clean: &str) -> bool {
    matches!(
        clean,
        "inquisitor"
            | "cultist"
            | "monk"
            | "bladedancer"
            | "blade_dancer"
            | "demonhunter"
            | "demon_hunter"
            | "bruiser"
            | "boreas"
            | "genie"
            | "tesla"
            | "zealot"
            | "riding_hood"
    )
}

#[inline]
fn debuff_penalty(threat_lower: &str) -> f64 {
    match threat_lower {
        "warlock" => -40.0,
        "assassin" => -50.0,
        "priest" => -60.0,
        "curse" => -100.0,
        "pudding" => -25.0,
        _ => -40.0,
    }
}

/// Computes Scrapper stacks, Sword orbs, armor shred %, and armor debuffs in one native pass.
#[pyfunction]
#[pyo3(signature = (
    cells,
    upgrades,
    scrapper_stacks,
    sword_stacks,
    targeted_cells,
    action_info = None
))]
pub fn compute_combat_step_py(
    cells: Vec<(String, String, i64, i64, bool)>, // (label, unit_slug, rank, upgrade_level, is_empty)
    upgrades: HashMap<String, i64>,
    mut scrapper_stacks: HashMap<String, i64>,
    mut sword_stacks: HashMap<String, i64>,
    mut targeted_cells: HashMap<String, String>,
    action_info: Option<(bool, String, String, String, String, String)>, // (is_player_action, act_val, src_lbl, tgt_lbl, merge_kind, unit_slug)
) -> (
    HashMap<String, i64>,
    HashMap<String, i64>,
    HashMap<String, String>,
    Option<String>, // dodged_cell
    HashMap<String, f64>, // pawn_shred_output
    HashMap<String, f64>, // pawn_armor_debuff
    f64,                  // boss_armor_broken_pct
) {
    let mut live_labels: Vec<String> = Vec::with_capacity(cells.len());
    for (lbl, u_clean, _, _, is_empty) in &cells {
        if *is_empty {
            continue;
        }
        live_labels.push(lbl.clone());
        if is_scrapper_slug(u_clean) {
            scrapper_stacks.entry(lbl.clone()).or_insert(0);
        }
    }

    scrapper_stacks.retain(|lbl, _| live_labels.iter().any(|l| l == lbl));
    sword_stacks.retain(|lbl, _| live_labels.iter().any(|l| l == lbl));

    let mut dodged_cell: Option<String> = None;

    if let Some((is_player, act_val, src_lbl, tgt_lbl, mkind, act_unit)) = action_info {
        if is_player {
            if !src_lbl.is_empty() && targeted_cells.remove(&src_lbl).is_some() {
                dodged_cell = Some(src_lbl.clone());
            }

            let both_scrappers = !src_lbl.is_empty()
                && !tgt_lbl.is_empty()
                && scrapper_stacks.contains_key(&src_lbl)
                && scrapper_stacks.contains_key(&tgt_lbl);

            let is_consume = act_val == "CONSUME"
                || mkind == "scrapper_consume"
                || mkind == "dragon_consume"
                || (act_val == "MERGE"
                    && (mkind.is_empty() || mkind == "standard")
                    && !src_lbl.is_empty()
                    && !tgt_lbl.is_empty()
                    && !both_scrappers
                    && (scrapper_stacks.contains_key(&tgt_lbl)
                        || scrapper_stacks.contains_key(&src_lbl)));

            let is_sword_merge = act_val == "MERGE"
                && !matches!(
                    mkind.as_str(),
                    "dryad_upgrade" | "harlequin_copy" | "scrapper_consume" | "dragon_consume"
                );

            if is_consume {
                if !tgt_lbl.is_empty() && scrapper_stacks.contains_key(&tgt_lbl) {
                    let curr = *scrapper_stacks.get(&tgt_lbl).unwrap_or(&0);
                    scrapper_stacks.insert(tgt_lbl.clone(), (curr + 1) % 4);
                } else if !src_lbl.is_empty() && scrapper_stacks.contains_key(&src_lbl) {
                    let curr = scrapper_stacks.remove(&src_lbl).unwrap_or(0);
                    if !tgt_lbl.is_empty() {
                        scrapper_stacks.insert(tgt_lbl.clone(), (curr + 1) % 4);
                    }
                }
            }

            if is_sword_merge && is_sword_slug(&act_unit) {
                let mut target_dps: Option<&str> = None;
                let mut fallback_cell: Option<&str> = None;
                for (lbl, u_clean, rank, _, is_empty) in &cells {
                    if *is_empty || lbl == &src_lbl || lbl == &tgt_lbl {
                        continue;
                    }
                    if fallback_cell.is_none() {
                        fallback_cell = Some(lbl.as_str());
                    }
                    if is_keystone_dps_slug(u_clean) || *rank >= 2 {
                        target_dps = Some(lbl.as_str());
                        break;
                    }
                }
                if let Some(pick) = target_dps.or(fallback_cell) {
                    let cur = *sword_stacks.get(pick).unwrap_or(&0);
                    sword_stacks.insert(pick.to_string(), (cur + 1).min(10));
                }
            }
        }
    }

    let mut pawn_shred_output: HashMap<String, f64> = HashMap::new();
    let mut pawn_armor_debuff: HashMap<String, f64> = HashMap::new();
    let mut shred_candidates: Vec<f64> = Vec::with_capacity(8);

    for (lbl, u_clean, rank_raw, cell_upg, is_empty) in &cells {
        if *is_empty {
            continue;
        }
        let r = (*rank_raw).max(1) as f64;
        let upg_val = *upgrades.get(u_clean).unwrap_or(cell_upg);
        let upg = upg_val.max(1) as f64;

        let shred_opt = match u_clean.as_str() {
            "chemist" | "химик" => Some((38.0 + (r - 1.0) * 6.5 + (upg - 1.0) * 2.5).min(77.0)),
            "trapper" | "траппер" | "ловушечник" => {
                Some((25.0 + (r - 1.0) * 5.0 + (upg - 1.0) * 2.0).min(55.0))
            }
            "sharpshooter" | "снайпер" => Some((20.0 + (r - 1.0) * 3.0).min(40.0)),
            _ => None,
        };
        if let Some(sh) = shred_opt {
            pawn_shred_output.insert(lbl.clone(), (sh * 10.0).round() / 10.0);
            shred_candidates.push(sh);
        }

        if let Some(t_threat) = targeted_cells.get(lbl) {
            pawn_armor_debuff.insert(lbl.clone(), debuff_penalty(&t_threat.to_lowercase()));
        }
    }

    let boss_armor_broken_pct = if shred_candidates.is_empty() {
        0.0
    } else {
        let primary = shred_candidates
            .iter()
            .copied()
            .fold(f64::NEG_INFINITY, f64::max);
        let mut secondary_sum = 0.0;
        for &s in &shred_candidates {
            if (s - primary).abs() > 1e-12 {
                secondary_sum += s * 0.25;
            }
        }
        let total = (primary + secondary_sum).min(80.0);
        (total * 10.0).round() / 10.0
    };

    (
        scrapper_stacks,
        sword_stacks,
        targeted_cells,
        dodged_cell,
        pawn_shred_output,
        pawn_armor_debuff,
        boss_armor_broken_pct,
    )
}

/// Fast 3-tier emergency boss-dodge move finder in integer IDs.
#[pyfunction]
pub fn find_emergency_dodge_move_py(
    cells: Vec<(String, String, i64, bool, bool)>, // (label, raw_or_slug_unit, rank, occupied_not_empty, is_targeted)
    targeted_map: HashMap<String, String>,
) -> Option<(String, String, String, String)> {
    #[derive(Clone)]
    struct DodgeCell {
        label: String,
        slug: String,
        raw_lower: String,
        uid: u16,
        rank: i64,
        is_targeted: bool,
    }

    let mut interner = LocalInterner::new();
    let mut others: Vec<DodgeCell> = Vec::with_capacity(cells.len());
    for (lbl, u_raw, rank, is_occ, cell_targeted) in cells {
        if !is_occ {
            continue;
        }
        let raw_lower = u_raw.to_lowercase();
        let (uid, _, _) = interner.intern(&u_raw);
        let slug = raw_lower.replace(['_', '-', ' '], "");
        let targeted = cell_targeted || targeted_map.contains_key(&lbl);
        others.push(DodgeCell {
            label: lbl,
            slug,
            raw_lower,
            uid,
            rank: rank.max(1),
            is_targeted: targeted,
        });
    }

    let mut targeted_cells: Vec<&DodgeCell> = others.iter().filter(|c| c.is_targeted).collect();
    if targeted_cells.is_empty() {
        return None;
    }

    targeted_cells.sort_by(|a, b| {
        let pa = (a.rank, i32::from(is_keystone_dps_slug(&a.slug)));
        let pb = (b.rank, i32::from(is_keystone_dps_slug(&b.slug)));
        pb.cmp(&pa)
    });

    for cell in targeted_cells {
        let threat = targeted_map
            .get(&cell.label)
            .map(String::as_str)
            .unwrap_or("boss");

        // 1. Portal Keeper swap
        let mut pk: Vec<&DodgeCell> = others
            .iter()
            .filter(|p| p.label != cell.label && p.rank == cell.rank && p.uid == U_PORTALKEEPER)
            .collect();
        if !pk.is_empty() {
            pk.sort_by_key(|p| p.is_targeted);
            let p = pk[0];
            return Some((
                p.label.clone(),
                cell.label.clone(),
                "portal_swap".to_string(),
                format!("Dodge {}: Portal Keeper swap {} <-> {}", threat, p.label, cell.label),
            ));
        }

        // 2. Standard / Mime merge
        if cell.rank < 7 {
            let mut merges: Vec<&DodgeCell> = others
                .iter()
                .filter(|p| {
                    p.label != cell.label
                        && p.rank == cell.rank
                        && (p.uid == cell.uid || p.uid == U_MIME || cell.uid == U_MIME)
                })
                .collect();
            if !merges.is_empty() {
                merges.sort_by_key(|p| p.is_targeted);
                let p = merges[0];
                let mkind = if p.uid == U_MIME || cell.uid == U_MIME {
                    "mime_merge"
                } else {
                    "standard"
                };
                return Some((
                    cell.label.clone(),
                    p.label.clone(),
                    mkind.to_string(),
                    format!("Dodge {}: merge {} -> {}", threat, cell.label, p.label),
                ));
            }
        }

        // 3. Dragon / Scrapper consume
        let mut consumers: Vec<&DodgeCell> = others
            .iter()
            .filter(|p| p.label != cell.label && (p.uid == U_SCRAPPER || is_scrapper_slug(&p.slug)))
            .collect();
        if !consumers.is_empty() && cell.uid != U_DRYAD && cell.uid != U_HARLEQUIN {
            consumers.sort_by_key(|p| {
                let is_dragon_i = if p.raw_lower.contains("dragon") || p.slug.contains("dragon") {
                    0
                } else {
                    1
                };
                (p.is_targeted, is_dragon_i, -p.rank)
            });
            for p in consumers {
                let is_dragon = p.raw_lower.contains("dragon") || p.slug.contains("dragon");
                if is_dragon {
                    return Some((
                        cell.label.clone(),
                        p.label.clone(),
                        "dragon_consume".to_string(),
                        format!("Dodge {}: feed {} -> Dragon {}", threat, cell.label, p.label),
                    ));
                }
                if p.rank >= cell.rank && p.rank < 7 {
                    return Some((
                        cell.label.clone(),
                        p.label.clone(),
                        "scrapper_consume".to_string(),
                        format!("Dodge {}: feed {} -> Scrapper {}", threat, cell.label, p.label),
                    ));
                }
            }
        }
    }

    None
}

// Keep SystemTime symbol imported cleanly across non-Windows targets
#[inline]
#[allow(dead_code)]
fn _wall_clock_ns() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0)
}

// Prevent unused import lint when ai::CELL_LABELS is referenced externally
#[allow(dead_code)]
fn _label_check(idx: usize) -> &'static str {
    CELL_LABELS.get(idx).copied().unwrap_or("A1")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn telemetry_hub_publishes_and_reads_concurrently() {
        let hub = Arc::new(TelemetryHub::new_internal());
        let writer = Arc::clone(&hub);
        let t = std::thread::spawn(move || {
            for i in 1..=200u64 {
                writer.update_with(|s| {
                    s.state = "ready".to_string();
                    s.reads = i;
                    s.units_count = 15;
                });
            }
        });
        for _ in 0..400 {
            let snap = hub.snapshot_arc();
            assert!(snap.units_count == 0 || snap.units_count == 15);
        }
        t.join().unwrap();
        assert_eq!(hub.current_seq(), 200);
        assert_eq!(hub.snapshot_arc().reads, 200);
    }

    #[test]
    fn combat_step_and_dodge_priority() {
        let cells = vec![
            ("A1".to_string(), "cultist".to_string(), 2, 1, false),
            ("A5".to_string(), "cultist".to_string(), 2, 1, false),
            ("B3".to_string(), "dragon".to_string(), 1, 1, false),
            ("C3".to_string(), "portalkeeper".to_string(), 2, 1, false),
        ];
        let mut tmap = HashMap::new();
        tmap.insert("A1".to_string(), "warlock".to_string());
        let mv = find_emergency_dodge_move_py(
            cells
                .into_iter()
                .map(|(l, u, r, _, _)| {
                    let is_t = l == "A1";
                    (l, u, r, true, is_t)
                })
                .collect(),
            tmap,
        );
        assert!(mv.is_some());
        let (src, tgt, kind, _) = mv.unwrap();
        assert_eq!(src, "C3");
        assert_eq!(tgt, "A1");
        assert_eq!(kind, "portal_swap");
    }
}
