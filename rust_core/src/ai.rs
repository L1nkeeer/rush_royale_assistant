//! Phase 2: Unified integer-ID Rush Royale AI engine.
//!
//! Replaces per-node `String` allocations and `HashMap` lookups in merge policy,
//! archetype protection, Expectimax tree search, and multi-factor move scoring
//! with stack-allocated fixed arrays (`[CompactCell; 15]`) and `UnitId(u16)`.

use pyo3::prelude::*;
use std::collections::HashMap;

// ============================================================================
// 1. Canonical Unit IDs & O(1) Policy Table
// ============================================================================

pub const U_EMPTY: u16 = 0;
pub const U_WITCH: u16 = 1;
pub const U_CLOCK: u16 = 2;
pub const U_COLDMAGE: u16 = 3;
pub const U_PRIESTESS: u16 = 4;
pub const U_VAMPIRE: u16 = 5;
pub const U_SHAMAN: u16 = 6;
pub const U_SUMMONER: u16 = 7;
pub const U_KNIGHTSTATUE: u16 = 8;
pub const U_CHEMIST: u16 = 9;
pub const U_TRAPPER: u16 = 10;
pub const U_PORTALKEEPER: u16 = 11;
pub const U_GRINDSTONE: u16 = 12;
pub const U_BOMBARDIER: u16 = 13;
pub const U_SHARPSHOOTER: u16 = 14;
pub const U_DRYAD: u16 = 15;
pub const U_HARLEQUIN: u16 = 16;
pub const U_MIME: u16 = 17;
pub const U_SCRAPPER: u16 = 18;
pub const U_SWORD: u16 = 19;
pub const U_MYSTICALSWORD: u16 = 20;
pub const U_DEMONHUNTER: u16 = 21;
pub const U_INQUISITOR: u16 = 22;
pub const U_CULTIST: u16 = 23;
pub const U_MONK: u16 = 24;
pub const U_BLADEDANCER: u16 = 25;
pub const U_GENIE: u16 = 26;
pub const U_BOREAS: u16 = 27;
pub const U_BRUISER: u16 = 28;
pub const U_ENGINEER: u16 = 29;
pub const U_TWINS: u16 = 30;
pub const U_KOBOLD: u16 = 31;
pub const U_BARD: u16 = 32;
pub const U_BANSHEE: u16 = 33;
pub const U_RIDING_HOOD: u16 = 34;
pub const U_SPIRIT_MASTER: u16 = 35;
pub const KNOWN_UNIT_COUNT: usize = 36;
pub const U_DYNAMIC_BASE: u16 = 100;

pub const CELL_LABELS: [&str; 15] = [
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5",
    "C1", "C2", "C3", "C4", "C5",
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum UnitRole {
    Dps = 0,
    Support = 1,
    Control = 2,
    Economy = 3,
    Special = 4,
}

impl UnitRole {
    #[inline]
    pub const fn as_str(self) -> &'static str {
        match self {
            UnitRole::Dps => "DPS",
            UnitRole::Support => "SUPPORT",
            UnitRole::Control => "CONTROL",
            UnitRole::Economy => "ECONOMY",
            UnitRole::Special => "SPECIAL",
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct FastPolicy {
    pub role: UnitRole,
    pub guard_rank: Option<i64>,
    pub guard_veto: bool,
    pub dryad_priority: i32,
}

pub const DEFAULT_POLICY: FastPolicy = FastPolicy {
    role: UnitRole::Dps,
    guard_rank: Some(5),
    guard_veto: true,
    dryad_priority: 0,
};

#[rustfmt::skip]
const KNOWN_POLICIES: [FastPolicy; KNOWN_UNIT_COUNT] = [
    DEFAULT_POLICY, // 0: empty
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 1 }, // 1: witch
    FastPolicy { role: UnitRole::Support, guard_rank: Some(2), guard_veto: false, dryad_priority: 0 }, // 2: clock
    FastPolicy { role: UnitRole::Control, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 3: coldmage
    FastPolicy { role: UnitRole::Economy, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 4: priestess
    FastPolicy { role: UnitRole::Economy, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 5: vampire
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 6: shaman
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 7: summoner
    FastPolicy { role: UnitRole::Support, guard_rank: Some(4), guard_veto: false, dryad_priority: 0 }, // 8: knightstatue
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 9: chemist
    FastPolicy { role: UnitRole::Control, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 10: trapper
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 11: portalkeeper
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 12: grindstone
    FastPolicy { role: UnitRole::Control, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 13: bombardier
    FastPolicy { role: UnitRole::Support, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 14: sharpshooter
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 1 }, // 15: dryad
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 16: harlequin
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 17: mime
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 18: scrapper
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 19: sword
    FastPolicy { role: UnitRole::Special, guard_rank: None,    guard_veto: false, dryad_priority: 0 }, // 20: mysticalsword
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 21: demonhunter
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 22: inquisitor
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 23: cultist
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 24: monk
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 25: bladedancer
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(3), guard_veto: true,  dryad_priority: 1 }, // 26: genie
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 27: boreas
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 28: bruiser
    FastPolicy { role: UnitRole::Dps,     guard_rank: Some(5), guard_veto: true,  dryad_priority: 0 }, // 29: engineer
    DEFAULT_POLICY, // 30: twins
    DEFAULT_POLICY, // 31: kobold
    DEFAULT_POLICY, // 32: bard
    DEFAULT_POLICY, // 33: banshee
    DEFAULT_POLICY, // 34: riding_hood
    DEFAULT_POLICY, // 35: spirit_master
];

const KNOWN_SLUGS: [&str; KNOWN_UNIT_COUNT] = [
    "",
    "witch",
    "clock",
    "coldmage",
    "priestess",
    "vampire",
    "shaman",
    "summoner",
    "knightstatue",
    "chemist",
    "trapper",
    "portalkeeper",
    "grindstone",
    "bombardier",
    "sharpshooter",
    "dryad",
    "harlequin",
    "mime",
    "scrapper",
    "sword",
    "mysticalsword",
    "demonhunter",
    "inquisitor",
    "cultist",
    "monk",
    "bladedancer",
    "genie",
    "boreas",
    "bruiser",
    "engineer",
    "twins",
    "kobold",
    "bard",
    "banshee",
    "riding_hood",
    "spirit_master",
];

#[inline]
pub fn policy_by_id(id: u16) -> FastPolicy {
    let idx = id as usize;
    if idx < KNOWN_UNIT_COUNT {
        KNOWN_POLICIES[idx]
    } else {
        DEFAULT_POLICY
    }
}

#[inline]
pub fn slug_by_id(id: u16) -> Option<&'static str> {
    let idx = id as usize;
    if idx > 0 && idx < KNOWN_UNIT_COUNT {
        Some(KNOWN_SLUGS[idx])
    } else {
        None
    }
}

/// Normalize a raw unit string into a cleaned lowercase string (zero heap if ASCII<=64).
#[inline]
fn clean_ascii_stack(raw: &str, buf: &mut [u8; 64]) -> Option<usize> {
    let mut len = 0usize;
    for &b in raw.as_bytes() {
        if b >= 0x80 {
            return None;
        }
        if b.is_ascii_whitespace() || b == b'_' || b == b'-' {
            continue;
        }
        if len >= buf.len() {
            return None;
        }
        buf[len] = b.to_ascii_lowercase();
        len += 1;
    }
    Some(len)
}

fn match_known_slug(clean: &str) -> Option<u16> {
    match clean {
        "" | "empty" | "unknown" | "none" => Some(U_EMPTY),
        "witch" => Some(U_WITCH),
        "clock" | "clockofpower" | "masterdial" => Some(U_CLOCK),
        "coldmage" | "magecold" | "coldtmage" => Some(U_COLDMAGE),
        "priestess" => Some(U_PRIESTESS),
        "vampire" => Some(U_VAMPIRE),
        "shaman" | "witchdoctor" => Some(U_SHAMAN),
        "summoner" | "призыватель" | "суммонер" => Some(U_SUMMONER),
        "knightstatue" | "статуя" => Some(U_KNIGHTSTATUE),
        "chemist" | "химик" => Some(U_CHEMIST),
        "trapper" | "траппер" => Some(U_TRAPPER),
        "portalkeeper" => Some(U_PORTALKEEPER),
        "grindstone" => Some(U_GRINDSTONE),
        "bombardier" => Some(U_BOMBARDIER),
        "sharpshooter" => Some(U_SHARPSHOOTER),
        "dryad" | "дриада" => Some(U_DRYAD),
        "harlequin" | "арлекин" => Some(U_HARLEQUIN),
        "mime" | "мим" => Some(U_MIME),
        "scrapper"
        | "herodragon"
        | "dragon"
        | "pawnherodragon"
        | "дракончик"
        | "дракон"
        | "утильщик"
        | "скраппер" => Some(U_SCRAPPER),
        "sword" => Some(U_SWORD),
        "mysticalsword" => Some(U_MYSTICALSWORD),
        "demonhunter" | "дх" | "охотник" | "охотникнадемонов" => Some(U_DEMONHUNTER),
        "inquisitor" | "инквизитор" | "инк" => Some(U_INQUISITOR),
        "cultist" | "культист" => Some(U_CULTIST),
        "monk" | "монах" => Some(U_MONK),
        "bladedancer" | "dance" | "танцовщица" | "танец" => Some(U_BLADEDANCER),
        "genie" | "джин" | "джинн" => Some(U_GENIE),
        "boreas" => Some(U_BOREAS),
        "bruiser" => Some(U_BRUISER),
        "engineer" => Some(U_ENGINEER),
        "twins" => Some(U_TWINS),
        "kobold" => Some(U_KOBOLD),
        "bard" => Some(U_BARD),
        "banshee" => Some(U_BANSHEE),
        "ridinghood" | "riding_hood" => Some(U_RIDING_HOOD),
        "spiritmaster" | "spirit_master" => Some(U_SPIRIT_MASTER),
        _ => None,
    }
}

pub fn fast_norm_unit_alloc(name: &str) -> String {
    let mut buf = [0u8; 64];
    if let Some(len) = clean_ascii_stack(name, &mut buf) {
        let clean = unsafe { std::str::from_utf8_unchecked(&buf[..len]) };
        if let Some(id) = match_known_slug(clean) {
            return if id == U_EMPTY {
                clean.to_string()
            } else {
                KNOWN_SLUGS[id as usize].to_string()
            };
        }
        return clean.to_string();
    }
    let mut clean = String::with_capacity(name.len());
    for c in name.chars() {
        if !c.is_whitespace() && c != '_' && c != '-' {
            for lc in c.to_lowercase() {
                clean.push(lc);
            }
        }
    }
    if let Some(id) = match_known_slug(&clean) {
        return if id == U_EMPTY {
            clean
        } else {
            KNOWN_SLUGS[id as usize].to_string()
        };
    }
    clean
}

#[inline]
fn fnv1a_64(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

/// Zero-heap interner for a single board/expectimax call.
/// Known units map in O(1) directly to `1..KNOWN_UNIT_COUNT`.
/// Unknown units map to `U_DYNAMIC_BASE + slot` via stack-resident 64-bit hash table.
#[derive(Clone)]
pub struct LocalInterner {
    dyn_hashes: [u64; 32],
    dyn_len: usize,
}

impl LocalInterner {
    #[inline]
    pub const fn new() -> Self {
        Self {
            dyn_hashes: [0; 32],
            dyn_len: 0,
        }
    }

    #[inline]
    pub fn intern(&mut self, raw: &str) -> (u16, bool, u8) {
        let mut buf = [0u8; 64];
        if let Some(len) = clean_ascii_stack(raw, &mut buf) {
            let clean = unsafe { std::str::from_utf8_unchecked(&buf[..len]) };
            if clean.is_empty() || clean == "empty" || clean == "unknown" || clean == "none" {
                return (U_EMPTY, false, 0);
            }
            let arch_tag = arch_tag_clean(clean);
            let is_scrapper_raw = clean.contains("scrapper")
                || clean.contains("dragon")
                || clean.contains("herodragon");
            if let Some(id) = match_known_slug(clean) {
                return (id, is_scrapper_raw || id == U_SCRAPPER, arch_tag);
            }
            let h = fnv1a_64(clean.as_bytes());
            return (self.intern_hash(h), is_scrapper_raw, arch_tag);
        }

        let norm = fast_norm_unit_alloc(raw);
        if norm.is_empty() || norm == "empty" || norm == "unknown" || norm == "none" {
            return (U_EMPTY, false, 0);
        }
        let low = raw.trim().to_lowercase();
        let clean_low = low.replace(['_', '-', ' '], "");
        let arch_tag = arch_tag_clean(&clean_low);
        let is_scrapper_raw = clean_low.contains("scrapper")
            || clean_low.contains("dragon")
            || clean_low.contains("herodragon");
        if let Some(id) = match_known_slug(&norm) {
            return (id, is_scrapper_raw || id == U_SCRAPPER, arch_tag);
        }
        let h = fnv1a_64(norm.as_bytes());
        (self.intern_hash(h), is_scrapper_raw, arch_tag)
    }

    #[inline]
    fn intern_hash(&mut self, h: u64) -> u16 {
        for i in 0..self.dyn_len {
            if self.dyn_hashes[i] == h {
                return U_DYNAMIC_BASE + i as u16;
            }
        }
        if self.dyn_len < self.dyn_hashes.len() {
            let idx = self.dyn_len;
            self.dyn_hashes[idx] = h;
            self.dyn_len += 1;
            return U_DYNAMIC_BASE + idx as u16;
        }
        U_DYNAMIC_BASE + (self.dyn_hashes.len() as u16 - 1)
    }
}

#[inline]
pub fn parse_cell_label(label: &str) -> Option<usize> {
    let b = label.trim().as_bytes();
    if b.len() != 2 {
        return None;
    }
    let r = match b[0].to_ascii_uppercase() {
        b'A' => 0usize,
        b'B' => 1usize,
        b'C' => 2usize,
        _ => return None,
    };
    let c = match b[1] {
        b'1'..=b'5' => (b[1] - b'1') as usize,
        _ => return None,
    };
    Some(r * 5 + c)
}

#[inline]
fn arch_tag_clean(clean: &str) -> u8 {
    if clean.contains("cultist") {
        1
    } else if clean.contains("dancer") || clean.contains("bladedancer") {
        2
    } else if clean.contains("inquisitor") || clean.contains("inq") {
        3
    } else if clean.contains("monk") {
        4
    } else if clean.contains("demonhunter") || clean == "dh" {
        5
    } else {
        0
    }
}

// ============================================================================
// 2. Stack-Allocated 15-Cell Board & Zero-Alloc Expectimax Search
// ============================================================================

#[derive(Clone, Copy, Default)]
pub struct CompactCell {
    pub unit_id: u16,
    pub rank: i8,
    pub is_scrapper_raw: bool,
    pub arch_tag: u8,
    pub damage_share: f32, // < 0.0 means unknown/omitted
}

impl CompactCell {
    #[inline]
    pub fn occupied(self) -> bool {
        self.unit_id != U_EMPTY && self.rank > 0
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum MergeKindId {
    Standard = 0,
    DryadUpgrade = 1,
    HarlequinCopy = 2,
    ScrapperConsume = 3,
    DragonConsume = 4,
    MimeMerge = 5,
    PortalSwap = 6,
    Unknown = 255,
}

impl MergeKindId {
    #[inline]
    pub fn from_str(s: &str) -> Self {
        let trimmed = s.trim();
        if trimmed.is_empty() {
            return Self::Standard;
        }
        if trimmed.eq_ignore_ascii_case("standard") {
            Self::Standard
        } else if trimmed.eq_ignore_ascii_case("dryad_upgrade") {
            Self::DryadUpgrade
        } else if trimmed.eq_ignore_ascii_case("harlequin_copy") {
            Self::HarlequinCopy
        } else if trimmed.eq_ignore_ascii_case("scrapper_consume") {
            Self::ScrapperConsume
        } else if trimmed.eq_ignore_ascii_case("dragon_consume") {
            Self::DragonConsume
        } else if trimmed.eq_ignore_ascii_case("mime_merge") {
            Self::MimeMerge
        } else if trimmed.eq_ignore_ascii_case("portal_swap") {
            Self::PortalSwap
        } else {
            Self::Unknown
        }
    }

    #[inline]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Standard => "standard",
            Self::DryadUpgrade => "dryad_upgrade",
            Self::HarlequinCopy => "harlequin_copy",
            Self::ScrapperConsume => "scrapper_consume",
            Self::DragonConsume => "dragon_consume",
            Self::MimeMerge => "mime_merge",
            Self::PortalSwap => "portal_swap",
            Self::Unknown => "unknown",
        }
    }
}

#[derive(Clone, Copy)]
struct CompactMove {
    src_idx: u8,
    tgt_idx: u8,
    kind: MergeKindId,
    score: f64,
    allowed: bool,
}

const MAX_COMPACT_MOVES: usize = 210;

struct CompactMoveList {
    items: [CompactMove; MAX_COMPACT_MOVES],
    len: usize,
}

impl CompactMoveList {
    #[inline]
    fn new() -> Self {
        Self {
            items: [CompactMove {
                src_idx: 0,
                tgt_idx: 0,
                kind: MergeKindId::Standard,
                score: 0.0,
                allowed: false,
            }; MAX_COMPACT_MOVES],
            len: 0,
        }
    }

    #[inline]
    fn push(&mut self, mv: CompactMove) {
        if self.len < MAX_COMPACT_MOVES {
            self.items[self.len] = mv;
            self.len += 1;
        }
    }
}

#[inline]
fn eval_board_moves_compact(
    board: &[CompactCell; 15],
    danger: f64,
    out: &mut CompactMoveList,
) {
    out.len = 0;
    let mut active_indices = [0u8; 15];
    let mut active_len = 0usize;
    for idx in 0..15 {
        let c = board[idx];
        if c.unit_id != U_EMPTY && c.rank > 0 && c.rank < 7 {
            active_indices[active_len] = idx as u8;
            active_len += 1;
        }
    }

    for ii in 0..active_len {
        let i = active_indices[ii] as usize;
        let sc = board[i];
        let src_unit = sc.unit_id;
        let src_rank = sc.rank as i64;

        for jj in 0..active_len {
            if ii == jj {
                continue;
            }
            let j = active_indices[jj] as usize;
            let tc = board[j];
            let tgt_unit = tc.unit_id;
            let tgt_rank = tc.rank as i64;

            // 1. Dryad upgrade
            if src_unit == U_DRYAD && tgt_unit != U_DRYAD {
                if src_rank == tgt_rank {
                    let tgt_pol = policy_by_id(tgt_unit);
                    let mut score = 50.0 + (tgt_rank as f64) * 10.0;
                    if tgt_pol.role == UnitRole::Dps || tgt_pol.dryad_priority > 0 {
                        score += 30.0;
                    }
                    if tc.damage_share >= 0.20 {
                        score += 25.0;
                    }
                    out.push(CompactMove {
                        src_idx: i as u8,
                        tgt_idx: j as u8,
                        kind: MergeKindId::DryadUpgrade,
                        score,
                        allowed: true,
                    });
                }
                continue;
            }

            // 2. Harlequin copy
            if src_unit == U_HARLEQUIN && tgt_unit != U_HARLEQUIN {
                if src_rank == tgt_rank {
                    let tgt_pol = policy_by_id(tgt_unit);
                    let mut score = 45.0 + (tgt_rank as f64) * 8.0;
                    if tgt_pol.role == UnitRole::Dps {
                        score += 20.0;
                    }
                    out.push(CompactMove {
                        src_idx: i as u8,
                        tgt_idx: j as u8,
                        kind: MergeKindId::HarlequinCopy,
                        score,
                        allowed: true,
                    });
                }
                continue;
            }

            // 3. Scrapper consume
            let s_scr = src_unit == U_SCRAPPER;
            let t_scr = tgt_unit == U_SCRAPPER;
            if s_scr || t_scr {
                let (scrapper_rank, food_rank, food_cell) = if s_scr && t_scr {
                    if src_rank == tgt_rank {
                        continue;
                    } else if src_rank > tgt_rank {
                        (src_rank, tgt_rank, tc)
                    } else {
                        (tgt_rank, src_rank, sc)
                    }
                } else if s_scr {
                    (src_rank, tgt_rank, tc)
                } else {
                    (tgt_rank, src_rank, sc)
                };

                if food_rank <= scrapper_rank
                    && food_cell.unit_id != U_DRYAD
                    && food_cell.unit_id != U_HARLEQUIN
                {
                    let food_pol = policy_by_id(food_cell.unit_id);
                    let mut allowed = true;
                    if food_pol.guard_veto {
                        if let Some(gr) = food_pol.guard_rank {
                            if food_rank >= gr {
                                allowed = false;
                            }
                        }
                    }
                    if food_cell.damage_share >= 0.50 {
                        allowed = false;
                    }
                    if allowed {
                        let score = 40.0 + (scrapper_rank - food_rank) as f64 * 5.0;
                        out.push(CompactMove {
                            src_idx: i as u8,
                            tgt_idx: j as u8,
                            kind: MergeKindId::ScrapperConsume,
                            score,
                            allowed: true,
                        });
                    }
                }
                continue;
            }

            // 4. Mime wildcard
            if (src_unit == U_MIME || tgt_unit == U_MIME) && src_rank == tgt_rank {
                out.push(CompactMove {
                    src_idx: i as u8,
                    tgt_idx: j as u8,
                    kind: MergeKindId::MimeMerge,
                    score: 35.0 + (src_rank as f64) * 5.0,
                    allowed: true,
                });
                continue;
            }

            // 5. Standard merge
            if src_unit == tgt_unit && src_rank == tgt_rank {
                let pol = policy_by_id(src_unit);
                let mut allowed = true;
                if pol.guard_veto {
                    if let Some(gr) = pol.guard_rank {
                        if src_rank >= gr {
                            allowed = false;
                        }
                    }
                }
                if allowed
                    && danger >= 0.80
                    && (pol.role == UnitRole::Dps || pol.role == UnitRole::Control)
                {
                    allowed = false;
                }
                if allowed {
                    let mut score = 30.0 + (src_rank as f64) * 6.0;
                    if pol.role == UnitRole::Economy || pol.role == UnitRole::Support {
                        score += 15.0;
                    }
                    out.push(CompactMove {
                        src_idx: i as u8,
                        tgt_idx: j as u8,
                        kind: MergeKindId::Standard,
                        score,
                        allowed: true,
                    });
                }
            }
        }
    }
}

/// Zero-allocation Expectimax depth-2 search directly on compact `[CompactCell; 15]`.
pub fn expectimax_compact_top(
    cells: &[CompactCell; 15],
    deck_ids: &[u16],
    depth: usize,
    danger: f64,
) -> Option<(u8, u8, MergeKindId, f64)> {
    let mut initial = CompactMoveList::new();
    eval_board_moves_compact(cells, danger, &mut initial);
    if initial.len == 0 {
        return None;
    }

    if depth > 1 && !deck_ids.is_empty() {
        let deck_prob = 1.0 / deck_ids.len() as f64;
        let mut next_moves = CompactMoveList::new();

        for idx in 0..initial.len {
            let mv = &mut initial.items[idx];
            if !mv.allowed {
                continue;
            }
            let si = mv.src_idx as usize;
            let ti = mv.tgt_idx as usize;
            let sc = cells[si];
            let tc = cells[ti];

            let scrapper_food_idx = if mv.kind == MergeKindId::ScrapperConsume {
                let s_scr = sc.unit_id == U_SCRAPPER;
                let t_scr = tc.unit_id == U_SCRAPPER;
                if s_scr && t_scr {
                    if sc.rank > tc.rank {
                        ti
                    } else {
                        si
                    }
                } else if s_scr {
                    ti
                } else {
                    si
                }
            } else {
                255
            };

            let mut expected_future_score = 0.0;
            for &spawn_id in deck_ids {
                let mut next_board = *cells;
                match mv.kind {
                    MergeKindId::HarlequinCopy => {
                        next_board[si].unit_id = tc.unit_id;
                        next_board[si].rank = tc.rank;
                        next_board[si].is_scrapper_raw = tc.is_scrapper_raw;
                        next_board[si].arch_tag = tc.arch_tag;
                    }
                    MergeKindId::ScrapperConsume => {
                        if scrapper_food_idx < 15 {
                            next_board[scrapper_food_idx] = CompactCell::default();
                        }
                    }
                    MergeKindId::DryadUpgrade => {
                        next_board[si] = CompactCell::default();
                        next_board[ti].rank = tc.rank.saturating_add(1);
                    }
                    _ => {
                        next_board[si] = CompactCell::default();
                        next_board[ti].unit_id = spawn_id;
                        next_board[ti].rank = tc.rank.saturating_add(1);
                        next_board[ti].is_scrapper_raw = spawn_id == U_SCRAPPER;
                    }
                }

                eval_board_moves_compact(&next_board, danger, &mut next_moves);
                let mut best_next = 0.0f64;
                for m_idx in 0..next_moves.len {
                    let nm = next_moves.items[m_idx];
                    if nm.allowed && nm.score > best_next {
                        best_next = nm.score;
                    }
                }
                expected_future_score += deck_prob * best_next;
            }
            mv.score += 0.5 * expected_future_score;
        }
    }

    let mut best_i = 0usize;
    let mut best_score = f64::NEG_INFINITY;
    for idx in 0..initial.len {
        let mv = initial.items[idx];
        if mv.score > best_score {
            best_score = mv.score;
            best_i = idx;
        }
    }
    let top = initial.items[best_i];
    Some((top.src_idx, top.tgt_idx, top.kind, top.score))
}

/// Drop-in zero-alloc replacement for `rr_core.evaluate_board_moves` & `rr_core.expectimax_tree_search`.
pub fn expectimax_tree_search_native(
    cells: &[(String, String, i64)],
    deck: &[String],
    depth: usize,
    danger: Option<f64>,
    damage_shares: Option<&HashMap<String, f64>>,
) -> Vec<(String, String, String, f64, bool, String)> {
    let mut interner = LocalInterner::new();
    let mut compact = [CompactCell::default(); 15];
    let mut extra_labels: HashMap<usize, String> = HashMap::new();

    // Preserve exact non-standard labels if caller didn't use A1..C5
    let mut next_free = 0usize;
    for (lbl, unit_raw, rank) in cells {
        let (uid, is_scr, tag) = interner.intern(unit_raw);
        let share = damage_shares
            .and_then(|m| m.get(lbl))
            .copied()
            .map(|v| v as f32)
            .unwrap_or(-1.0);
        let idx = if let Some(parsed) = parse_cell_label(lbl) {
            parsed
        } else {
            while next_free < 15 && compact[next_free].occupied() {
                next_free += 1;
            }
            if next_free >= 15 {
                continue;
            }
            let i = next_free;
            next_free += 1;
            extra_labels.insert(i, lbl.clone());
            i
        };
        if lbl != CELL_LABELS[idx] {
            extra_labels.insert(idx, lbl.clone());
        }
        compact[idx] = CompactCell {
            unit_id: uid,
            rank: *rank as i8,
            is_scrapper_raw: is_scr,
            arch_tag: tag,
            damage_share: share,
        };
    }

    let d_val = danger.unwrap_or(0.0);
    let mut initial = CompactMoveList::new();
    eval_board_moves_compact(&compact, d_val, &mut initial);

    if depth > 1 && initial.len > 0 && !deck.is_empty() {
        let mut deck_ids = [U_EMPTY; 8];
        let mut deck_len = 0usize;
        for u in deck.iter().take(8) {
            let (uid, _, _) = interner.intern(u);
            deck_ids[deck_len] = uid;
            deck_len += 1;
        }
        let deck_prob = 1.0 / deck_len as f64;
        let mut next_moves = CompactMoveList::new();

        for idx in 0..initial.len {
            let mv = &mut initial.items[idx];
            if !mv.allowed {
                continue;
            }
            let si = mv.src_idx as usize;
            let ti = mv.tgt_idx as usize;
            let sc = compact[si];
            let tc = compact[ti];

            let scrapper_food_idx = if mv.kind == MergeKindId::ScrapperConsume {
                let s_scr = sc.unit_id == U_SCRAPPER;
                let t_scr = tc.unit_id == U_SCRAPPER;
                if s_scr && t_scr {
                    if sc.rank > tc.rank {
                        ti
                    } else {
                        si
                    }
                } else if s_scr {
                    ti
                } else {
                    si
                }
            } else {
                255
            };

            let mut expected_future_score = 0.0;
            for &spawn_id in &deck_ids[..deck_len] {
                let mut next_board = compact;
                match mv.kind {
                    MergeKindId::HarlequinCopy => {
                        next_board[si].unit_id = tc.unit_id;
                        next_board[si].rank = tc.rank;
                        next_board[si].is_scrapper_raw = tc.is_scrapper_raw;
                        next_board[si].arch_tag = tc.arch_tag;
                    }
                    MergeKindId::ScrapperConsume => {
                        if scrapper_food_idx < 15 {
                            next_board[scrapper_food_idx] = CompactCell::default();
                        }
                    }
                    MergeKindId::DryadUpgrade => {
                        next_board[si] = CompactCell::default();
                        next_board[ti].rank = tc.rank.saturating_add(1);
                    }
                    _ => {
                        next_board[si] = CompactCell::default();
                        next_board[ti].unit_id = spawn_id;
                        next_board[ti].rank = tc.rank.saturating_add(1);
                        next_board[ti].is_scrapper_raw = spawn_id == U_SCRAPPER;
                    }
                }
                eval_board_moves_compact(&next_board, d_val, &mut next_moves);
                let mut best_next = 0.0f64;
                for m_idx in 0..next_moves.len {
                    let nm = next_moves.items[m_idx];
                    if nm.allowed && nm.score > best_next {
                        best_next = nm.score;
                    }
                }
                expected_future_score += deck_prob * best_next;
            }
            mv.score += 0.5 * expected_future_score;
        }
    }

    let slice = &mut initial.items[..initial.len];
    slice.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));

    let label_for = |idx: usize| -> String {
        if let Some(s) = extra_labels.get(&idx) {
            s.clone()
        } else {
            CELL_LABELS[idx].to_string()
        }
    };

    let mut out = Vec::with_capacity(slice.len());
    for mv in slice.iter() {
        let reason = match mv.kind {
            MergeKindId::DryadUpgrade => "dryad upgrade",
            MergeKindId::HarlequinCopy => "harlequin copy",
            MergeKindId::ScrapperConsume => "scrapper consume",
            MergeKindId::MimeMerge => "mime merge",
            _ => "standard merge",
        };
        out.push((
            label_for(mv.src_idx as usize),
            label_for(mv.tgt_idx as usize),
            mv.kind.as_str().to_string(),
            mv.score,
            mv.allowed,
            reason.to_string(),
        ));
    }
    out
}

// ============================================================================
// 3. Archetypes Engine & Merge Legality Checker (1:1 Python Parity)
// ============================================================================

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum ArchId {
    Cultist = 0,
    BladeDancer = 1,
    Inquisitor = 2,
    Monk = 3,
    DemonHunter = 4,
    General = 5,
}

impl ArchId {
    #[inline]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Cultist => "CULTIST",
            Self::BladeDancer => "BLADE_DANCER",
            Self::Inquisitor => "INQUISITOR",
            Self::Monk => "MONK",
            Self::DemonHunter => "DEMON_HUNTER",
            Self::General => "GENERAL",
        }
    }

    #[inline]
    pub fn from_override(s: Option<&str>) -> Option<Self> {
        let s = s?.trim();
        if s.is_empty() || s.eq_ignore_ascii_case("AUTO") {
            return None;
        }
        if s.eq_ignore_ascii_case("CULTIST") {
            Some(Self::Cultist)
        } else if s.eq_ignore_ascii_case("BLADE_DANCER") {
            Some(Self::BladeDancer)
        } else if s.eq_ignore_ascii_case("INQUISITOR") {
            Some(Self::Inquisitor)
        } else if s.eq_ignore_ascii_case("MONK") {
            Some(Self::Monk)
        } else if s.eq_ignore_ascii_case("DEMON_HUNTER") {
            Some(Self::DemonHunter)
        } else if s.eq_ignore_ascii_case("GENERAL") {
            Some(Self::General)
        } else {
            None
        }
    }
}

pub fn detect_archetype_compact(
    hand_units: &[String],
    deck_units: &[String],
    board: &[CompactCell; 15],
    override_arch: Option<&str>,
) -> ArchId {
    if let Some(ov) = ArchId::from_override(override_arch) {
        return ov;
    }

    // Order matches ArchetypeEngine.detect_archetype dict iteration order
    let mut scores = [0.0f64; 5]; // Cultist, BD, Inq, Monk, DH
    let mut add_score = |tag: u8, weight: f64| {
        if (1..=5).contains(&tag) {
            scores[(tag - 1) as usize] += weight;
        }
    };

    let mut interner = LocalInterner::new();
    for hu in hand_units {
        if !hu.is_empty() {
            let (_, _, tag) = interner.intern(hu);
            add_score(tag, 4.0);
        }
    }
    for du in deck_units {
        if !du.is_empty() {
            let (_, _, tag) = interner.intern(du);
            add_score(tag, 3.0);
        }
    }
    for c in board {
        if c.occupied() {
            let r = c.rank.max(1) as f64;
            add_score(c.arch_tag, r * 3.0);
        }
    }

    let mut best_idx = 0usize;
    let mut best_score = scores[0];
    for (idx, &sc) in scores.iter().enumerate().skip(1) {
        if sc > best_score {
            best_score = sc;
            best_idx = idx;
        }
    }
    if best_score >= 1.0 {
        match best_idx {
            0 => ArchId::Cultist,
            1 => ArchId::BladeDancer,
            2 => ArchId::Inquisitor,
            3 => ArchId::Monk,
            _ => ArchId::DemonHunter,
        }
    } else {
        ArchId::General
    }
}

pub fn find_protected_mask(board: &[CompactCell; 15], arch: ArchId) -> u16 {
    let mut mask: u16 = 0;
    match arch {
        ArchId::Cultist => {
            let is_cultist = |r: i32, col: i32| -> Option<usize> {
                if !(0..3).contains(&r) || !(0..5).contains(&col) {
                    return None;
                }
                let idx = (r as usize) * 5 + (col as usize);
                if board[idx].occupied() && board[idx].unit_id == U_CULTIST {
                    Some(idx)
                } else {
                    None
                }
            };

            for idx in 0..15 {
                if !board[idx].occupied() || board[idx].unit_id != U_CULTIST {
                    continue;
                }
                let r = (idx / 5) as i32;
                let col = (idx % 5) as i32;
                let top = is_cultist(r - 1, col);
                let bot = is_cultist(r + 1, col);
                let left = is_cultist(r, col - 1);
                let right = is_cultist(r, col + 1);

                if let (Some(t), Some(b), Some(l), Some(ri)) = (top, bot, left, right) {
                    mask |= (1 << idx) | (1 << t) | (1 << b) | (1 << l) | (1 << ri);
                } else if r == 1 && (1..=3).contains(&col) {
                    let mut wings = [0usize; 4];
                    let mut wlen = 0usize;
                    for w in [top, bot, left, right].into_iter().flatten() {
                        wings[wlen] = w;
                        wlen += 1;
                    }
                    if wlen >= 2 {
                        mask |= 1 << idx;
                        for &w in &wings[..wlen] {
                            mask |= 1 << w;
                        }
                    }
                }
            }
        }
        ArchId::Monk => {
            let mut row_cnt = [0u8; 3];
            let mut col_cnt = [0u8; 5];
            for idx in 0..15 {
                if board[idx].occupied() && board[idx].unit_id == U_MONK {
                    row_cnt[idx / 5] += 1;
                    col_cnt[idx % 5] += 1;
                }
            }
            for idx in 0..15 {
                if board[idx].occupied()
                    && board[idx].unit_id == U_MONK
                    && (row_cnt[idx / 5] == 5 || col_cnt[idx % 5] == 3)
                {
                    mask |= 1 << idx;
                }
            }
        }
        ArchId::BladeDancer => {
            for idx in 0..15 {
                if board[idx].occupied() && board[idx].arch_tag == 2 && board[idx].rank >= 2 {
                    mask |= 1 << idx;
                }
            }
        }
        ArchId::Inquisitor => {
            let mut cnt = 0usize;
            for idx in 0..15 {
                if board[idx].occupied() && board[idx].arch_tag == 3 {
                    cnt += 1;
                }
            }
            if matches!(cnt, 1 | 4 | 7 | 10) {
                for idx in 0..15 {
                    if board[idx].occupied() && board[idx].arch_tag == 3 && board[idx].rank >= 2 {
                        mask |= 1 << idx;
                    }
                }
            }
        }
        ArchId::DemonHunter => {
            for idx in 0..15 {
                if board[idx].occupied() && board[idx].arch_tag == 5 && board[idx].rank >= 3 {
                    mask |= 1 << idx;
                }
            }
        }
        ArchId::General => {}
    }
    mask
}

/// Exact parity with `ai.merge_policy.check_merge`.
pub fn check_merge_compact(
    board: &[CompactCell; 15],
    raw_names: &[&str; 15],
    src_idx: Option<usize>,
    tgt_idx: Option<usize>,
    merge_kind: &str,
    danger: Option<f64>,
) -> (bool, String) {
    let (si, ti) = match (src_idx, tgt_idx) {
        (Some(s), Some(t)) if s < 15 && t < 15 => (s, t),
        _ => return (false, "cell outside the board".to_string()),
    };
    let sc = board[si];
    let tc = board[ti];
    if !sc.occupied() || !tc.occupied() {
        return (false, "cell is empty".to_string());
    }

    let kind = MergeKindId::from_str(merge_kind);
    if kind == MergeKindId::Unknown {
        return (false, format!("unknown merge kind: {}", merge_kind));
    }

    let src_unit = sc.unit_id;
    let tgt_unit = tc.unit_id;
    let src_rank = sc.rank as i64;
    let tgt_rank = tc.rank as i64;
    let src_norm = slug_by_id(src_unit).unwrap_or(raw_names[si]);
    let tgt_norm = slug_by_id(tgt_unit).unwrap_or(raw_names[ti]);

    match kind {
        MergeKindId::DragonConsume => {
            if !tc.is_scrapper_raw && tgt_unit != U_SCRAPPER {
                return (false, "dragon must be the consume target".to_string());
            }
            if src_unit == U_DRYAD || src_unit == U_HARLEQUIN {
                return (
                    false,
                    format!("cannot sacrifice wildcard {} to dragon", src_norm),
                );
            }
            if src_unit == U_GENIE && src_rank >= 4 {
                return (
                    false,
                    format!("cannot feed high rank genie ({}) to dragon", src_rank),
                );
            }
            (true, "dragon consume".to_string())
        }
        MergeKindId::DryadUpgrade => {
            if src_unit != U_DRYAD || tgt_unit == U_DRYAD {
                return (false, "dryad must be the merge source".to_string());
            }
            if !(1..7).contains(&src_rank) {
                return (false, format!("dryad rank {} cannot merge", src_rank));
            }
            if !(1..7).contains(&tgt_rank) {
                return (false, format!("target rank {} cannot be upgraded", tgt_rank));
            }
            if src_rank != tgt_rank {
                return (
                    false,
                    format!("same merge rank required ({} vs {})", src_rank, tgt_rank),
                );
            }
            (true, "dryad upgrade".to_string())
        }
        MergeKindId::ScrapperConsume => {
            let s_scr = sc.is_scrapper_raw || src_unit == U_SCRAPPER;
            let t_scr = tc.is_scrapper_raw || tgt_unit == U_SCRAPPER;
            if !s_scr && !t_scr {
                return (false, "scrapper must be one of the cells".to_string());
            }
            let (scrapper_rank, food_rank, food_idx, food_cell) = if s_scr && t_scr {
                if src_rank == tgt_rank {
                    return (
                        false,
                        "scrapper can only consume lower rank scrapper".to_string(),
                    );
                }
                if src_rank > tgt_rank {
                    (src_rank, tgt_rank, ti, tc)
                } else {
                    (tgt_rank, src_rank, si, sc)
                }
            } else if s_scr {
                (src_rank, tgt_rank, ti, tc)
            } else {
                (tgt_rank, src_rank, si, sc)
            };

            if !(1..7).contains(&scrapper_rank) || !(1..7).contains(&food_rank) {
                return (false, "rank out of merge range".to_string());
            }
            if food_rank > scrapper_rank {
                return (
                    false,
                    format!(
                        "scrapper rank {} cannot consume higher rank {}",
                        scrapper_rank, food_rank
                    ),
                );
            }
            let food_norm = slug_by_id(food_cell.unit_id).unwrap_or(raw_names[food_idx]);
            if food_cell.unit_id == U_DRYAD || food_cell.unit_id == U_HARLEQUIN {
                return (
                    false,
                    format!("cannot sacrifice essential wildcard {} to scrapper", food_norm),
                );
            }
            let food_pol = policy_by_id(food_cell.unit_id);
            if food_pol.guard_veto {
                if let Some(gr) = food_pol.guard_rank {
                    if food_rank >= gr {
                        return (
                            false,
                            format!("cannot consume guarded {} at rank {}", food_norm, food_rank),
                        );
                    }
                }
            }
            if food_cell.damage_share >= 0.50 {
                return (
                    false,
                    format!(
                        "attacking {} deals {}% damage",
                        CELL_LABELS[food_idx],
                        (food_cell.damage_share * 100.0) as i64
                    ),
                );
            }
            (true, "scrapper consume".to_string())
        }
        MergeKindId::HarlequinCopy => {
            if src_unit != U_HARLEQUIN || tgt_unit == U_HARLEQUIN {
                return (false, "harlequin must be the copy source".to_string());
            }
            if src_rank != tgt_rank {
                return (
                    false,
                    format!("same merge rank required ({} vs {})", src_rank, tgt_rank),
                );
            }
            (true, "harlequin copy".to_string())
        }
        MergeKindId::PortalSwap => {
            if src_unit != U_PORTALKEEPER && tgt_unit != U_PORTALKEEPER {
                return (false, "portal_swap requires Portal Keeper".to_string());
            }
            if src_rank != tgt_rank || !(1..=7).contains(&src_rank) {
                return (
                    false,
                    format!("same rank required for portal_swap ({} vs {})", src_rank, tgt_rank),
                );
            }
            (true, "portal keeper swap".to_string())
        }
        MergeKindId::MimeMerge => {
            if src_rank != tgt_rank {
                return (
                    false,
                    format!("same merge rank required ({} vs {})", src_rank, tgt_rank),
                );
            }
            (true, "mime merge".to_string())
        }
        MergeKindId::Standard => {
            if src_unit == U_MIME || tgt_unit == U_MIME {
                if src_rank != tgt_rank {
                    return (
                        false,
                        format!("same merge rank required ({} vs {})", src_rank, tgt_rank),
                    );
                }
                return (true, "mime merge".to_string());
            }
            if src_unit != tgt_unit {
                return (
                    false,
                    format!("cannot merge different units ({} vs {})", src_norm, tgt_norm),
                );
            }
            if src_rank != tgt_rank {
                return (
                    false,
                    format!("same merge rank required ({} vs {})", src_rank, tgt_rank),
                );
            }
            if !(1..7).contains(&src_rank) {
                return (false, format!("rank {} out of merge range", src_rank));
            }
            for (c_idx, cell) in [(si, sc), (ti, tc)] {
                let pol = policy_by_id(cell.unit_id);
                let r = cell.rank as i64;
                if pol.guard_veto {
                    if let Some(gr) = pol.guard_rank {
                        if r >= gr {
                            return (
                                false,
                                format!(
                                    "guard rank {} reached for {} on {}; not merged",
                                    gr, raw_names[c_idx], CELL_LABELS[c_idx]
                                ),
                            );
                        }
                    }
                }
            }
            if let Some(d) = danger {
                if d >= 0.80 {
                    for (c_idx, cell) in [(si, sc), (ti, tc)] {
                        let pol = policy_by_id(cell.unit_id);
                        if pol.role == UnitRole::Special {
                            continue;
                        }
                        if pol.role == UnitRole::Dps || pol.role == UnitRole::Control {
                            return (
                                false,
                                format!(
                                    "cannot merge {} {} on {} at high danger ({:.2})",
                                    pol.role.as_str(),
                                    raw_names[c_idx],
                                    CELL_LABELS[c_idx],
                                    d
                                ),
                            );
                        }
                    }
                }
            }
            (true, "standard merge".to_string())
        }
        MergeKindId::Unknown => unreachable!(),
    }
}

// ============================================================================
// 4. Unified MoveEvaluator Scoring Pipeline (1:1 Parity with ai/move_evaluator.py)
// ============================================================================

#[derive(Clone, Debug)]
pub struct CandidateInput {
    pub action_val: String,
    pub src_label: String,
    pub tgt_label: String,
    pub unit_type: String,
    pub rank: i64,
    pub merge_kind: String,
}

#[derive(Clone, Debug)]
pub struct CandidateScoreResult {
    /// [combat_gain, board_space_gain, merge_value, survival_value,
    ///  future_merge_value, ability_value, bad_merge, wasted_mana,
    ///  lost_unit_value, unnecessary_action]
    pub factors: [f64; 10],
    pub why_points: Vec<String>,
}

/// Precomputed board state for integer-ID evaluation of arbitrary candidates.
pub struct PreparedBoardEval {
    board: [CompactCell; 15],
    raw_names: [String; 15],
    interner: LocalInterner,
    occupied_count: usize,
    arch: ArchId,
    protected_mask: u16,
    cultist_full_center_mask: u16,
    inq_count: usize,
    monk_row_cnt: [usize; 3],
    monk_col_cnt: [usize; 5],
    expectimax_top: Option<(u8, u8, MergeKindId, f64)>,
    best_share: f64,
    mana: i64,
    summon_cost: i64,
    danger: f64,
    occupancy_ratio: f64,
    dps_weight: f64,
    space_weight: f64,
    space_mgmt: f64,
    merge_aggr: f64,
    eval_archetype: bool,
}

impl PreparedBoardEval {
    #[allow(clippy::too_many_arguments)]
    pub fn build(
        board_units: &[(String, i64)],
        damage_shares_15: &[f64],
        best_share: f64,
        hand_units: &[String],
        deck_units: &[String],
        mana: i64,
        summon_cost: i64,
        danger: f64,
        occupancy_ratio: f64,
        dps_weight: f64,
        space_weight: f64,
        space_mgmt: f64,
        merge_aggr: f64,
        override_arch: Option<&str>,
        run_expectimax: bool,
        expectimax_depth: usize,
        eval_archetype: bool,
    ) -> Self {
        let mut interner = LocalInterner::new();
        let mut board = [CompactCell::default(); 15];
        let mut raw_names: [String; 15] = std::array::from_fn(|_| String::new());
        let mut occupied_count = 0usize;

        for (idx, (unit_raw, rank)) in board_units.iter().take(15).enumerate() {
            raw_names[idx] = unit_raw.clone();
            let (uid, is_scr, tag) = interner.intern(unit_raw);
            let sh = damage_shares_15.get(idx).copied().unwrap_or(-1.0) as f32;
            board[idx] = CompactCell {
                unit_id: uid,
                rank: *rank as i8,
                is_scrapper_raw: is_scr,
                arch_tag: tag,
                damage_share: sh,
            };
            if uid != U_EMPTY {
                occupied_count += 1;
            }
        }

        let arch = detect_archetype_compact(hand_units, deck_units, &board, override_arch);
        let protected_mask = find_protected_mask(&board, arch);

        let mut cultist_full_center_mask: u16 = 0;
        for idx in 0..15 {
            if board[idx].occupied() && board[idx].unit_id == U_CULTIST {
                let r = idx / 5;
                let col = idx % 5;
                if r > 0 && r < 2 && col > 0 && col < 4 {
                    let top = board[(r - 1) * 5 + col];
                    let bot = board[(r + 1) * 5 + col];
                    let left = board[r * 5 + col - 1];
                    let right = board[r * 5 + col + 1];
                    if top.occupied()
                        && top.unit_id == U_CULTIST
                        && bot.occupied()
                        && bot.unit_id == U_CULTIST
                        && left.occupied()
                        && left.unit_id == U_CULTIST
                        && right.occupied()
                        && right.unit_id == U_CULTIST
                    {
                        cultist_full_center_mask |= 1 << idx;
                    }
                }
            }
        }

        let mut inq_count = 0usize;
        let mut monk_row_cnt = [0usize; 3];
        let mut monk_col_cnt = [0usize; 5];
        for idx in 0..15 {
            let c = board[idx];
            if !c.occupied() {
                continue;
            }
            if c.arch_tag == 3 {
                inq_count += 1;
            }
            if c.arch_tag == 4 {
                monk_row_cnt[idx / 5] += 1;
                monk_col_cnt[idx % 5] += 1;
            }
        }

        let expectimax_top = if run_expectimax {
            let mut ranked_count = 0usize;
            let mut seen_deck = [0u16; 5];
            let mut deck_len = 0usize;
            if !deck_units.is_empty() {
                for u in deck_units.iter().take(5) {
                    let (uid, _, _) = interner.intern(u);
                    if uid != U_EMPTY {
                        seen_deck[deck_len] = uid;
                        deck_len += 1;
                    }
                }
            }
            for c in &board {
                if c.unit_id != U_EMPTY && c.rank > 0 {
                    ranked_count += 1;
                    if deck_units.is_empty() && deck_len < 5 && !seen_deck[..deck_len].contains(&c.unit_id) {
                        seen_deck[deck_len] = c.unit_id;
                        deck_len += 1;
                    }
                }
            }
            if ranked_count >= 2 {
                if deck_len == 0 {
                    seen_deck = [U_INQUISITOR, U_KNIGHTSTATUE, U_DRYAD, U_HARLEQUIN, U_SCRAPPER];
                    deck_len = 5;
                }
                expectimax_compact_top(&board, &seen_deck[..deck_len], expectimax_depth, danger)
            } else {
                None
            }
        } else {
            None
        };

        Self {
            board,
            raw_names,
            interner,
            occupied_count,
            arch,
            protected_mask,
            cultist_full_center_mask,
            inq_count,
            monk_row_cnt,
            monk_col_cnt,
            expectimax_top,
            best_share,
            mana,
            summon_cost,
            danger,
            occupancy_ratio,
            dps_weight,
            space_weight,
            space_mgmt,
            merge_aggr,
            eval_archetype,
        }
    }

    pub fn score_candidate(
        &self,
        action_val: &str,
        src_label: &str,
        tgt_label: &str,
        unit_type: &str,
        rank_in: i64,
        merge_kind_in: &str,
    ) -> CandidateScoreResult {
        let mut f = [0.0f64; 10];
        let mut why: Vec<String> = Vec::with_capacity(8);

        if action_val == "MERGE" {
            let mut local_interner = self.interner.clone();
            let (cand_uid, cand_is_scr_raw, _) = local_interner.intern(unit_type);
            let unit_norm = slug_by_id(cand_uid)
                .map(str::to_string)
                .unwrap_or_else(|| fast_norm_unit_alloc(unit_type));
            let rank = rank_in.max(1);

            f[1] = 3.5
                * self.occupancy_ratio.powf(1.5)
                * (self.space_weight / 1.5)
                * (0.7 + self.space_mgmt * 0.5);
            if f[1] > 1.5 {
                why.push("+ board space".to_string());
            }

            f[0] = 2.0 * (rank as f64) * (self.dps_weight / 1.2);
            f[2] = (2.5 + (rank as f64) * 0.8) * (0.90 + self.merge_aggr * 0.20);
            why.push("+ rank improvement".to_string());

            let src_idx = parse_cell_label(src_label);
            let tgt_idx = parse_cell_label(tgt_label);
            let merge_kind = if merge_kind_in.is_empty() {
                "standard"
            } else {
                merge_kind_in
            };

            let share_at = |opt_i: Option<usize>| -> Option<f64> {
                let sh = self.board[opt_i?].damage_share;
                if sh >= 0.0 {
                    Some(sh as f64)
                } else {
                    None
                }
            };

            let mut lost_shares = [None, None];
            let mut lost_len = 0usize;
            if merge_kind == "dryad_upgrade" || merge_kind == "harlequin_copy" {
                if let Some(s) = share_at(src_idx) {
                    lost_shares[lost_len] = Some(s);
                    lost_len += 1;
                }
            } else if merge_kind == "scrapper_consume" {
                let pick = if cand_uid == U_SCRAPPER { tgt_idx } else { src_idx };
                if let Some(s) = share_at(pick) {
                    lost_shares[lost_len] = Some(s);
                    lost_len += 1;
                }
            } else {
                if let Some(s) = share_at(src_idx) {
                    lost_shares[lost_len] = Some(s);
                    lost_len += 1;
                }
                if let Some(s) = share_at(tgt_idx) {
                    lost_shares[lost_len] = Some(s);
                    lost_len += 1;
                }
            }

            if lost_len > 0 && self.best_share > 0.0 {
                let mut max_s = f64::NEG_INFINITY;
                let mut min_s = f64::INFINITY;
                let mut any_ge_50 = false;
                for s in lost_shares[..lost_len].iter().flatten() {
                    if *s > max_s {
                        max_s = *s;
                    }
                    if *s < min_s {
                        min_s = *s;
                    }
                    if *s >= 0.50 {
                        any_ge_50 = true;
                    }
                }
                if max_s > 0.9 || (merge_kind == "scrapper_consume" && any_ge_50) {
                    f[6] += 1.5;
                    why.push("- merges a top damage dealer".to_string());
                } else if min_s < 0.05 {
                    f[2] += 1.2;
                    why.push("+ its copy deals no damage".to_string());
                }
            }

            if rank < 4 {
                f[4] += 1.8;
                why.push("+ future merge potential".to_string());
            }

            let c_src = src_idx.map(|i| self.board[i]).filter(|c| c.unit_id != U_EMPTY);
            let c_tgt = tgt_idx.map(|i| self.board[i]).filter(|c| c.unit_id != U_EMPTY);
            let s_u = c_src.map(|c| c.unit_id).unwrap_or(cand_uid);
            let t_u = c_tgt.map(|c| c.unit_id).unwrap_or(U_EMPTY);
            let t_unit_raw_name = tgt_idx.map(|i| self.raw_names[i].as_str()).unwrap_or("");
            let s_unit_raw_name = src_idx.map(|i| self.raw_names[i].as_str()).unwrap_or(unit_type);

            let t_norm_str = slug_by_id(t_u)
                .map(str::to_string)
                .unwrap_or_else(|| fast_norm_unit_alloc(t_unit_raw_name));
            let s_norm_str = slug_by_id(s_u)
                .map(str::to_string)
                .unwrap_or_else(|| fast_norm_unit_alloc(s_unit_raw_name));

            let is_consume = merge_kind == "scrapper_consume"
                || merge_kind == "dragon_consume"
                || unit_norm.contains("scrapper")
                || cand_is_scr_raw;
            if is_consume {
                if self.occupancy_ratio >= 0.99 {
                    f[1] += 4.5;
                    f[2] += 2.0;
                    why.push("+ emergency Scrapper board unlock".to_string());
                } else {
                    f[6] += 18.0;
                    f[9] += 6.0;
                    why.push("- premature Scrapper consume (board has space)".to_string());
                }

                let (food_u, food_norm_str) = if s_u == U_SCRAPPER && t_u == U_SCRAPPER {
                    let s_r = c_src.map(|c| c.rank).unwrap_or(1).max(1);
                    let t_r = c_tgt.map(|c| c.rank).unwrap_or(1).max(1);
                    if s_r >= t_r {
                        (t_u, t_norm_str.as_str())
                    } else {
                        (s_u, s_norm_str.as_str())
                    }
                } else if s_u == U_SCRAPPER {
                    (t_u, t_norm_str.as_str())
                } else {
                    (s_u, s_norm_str.as_str())
                };

                if matches!(food_u, U_PRIESTESS | U_COLDMAGE | U_MIME | U_SUMMONER | U_SCRAPPER) {
                    f[2] += 2.0;
                    why.push(format!("+ consume low-priority {}", food_norm_str));
                } else if food_u == U_DRYAD || food_u == U_HARLEQUIN {
                    f[6] += 15.0;
                    why.push(format!("- consume essential {}", food_norm_str));
                } else if policy_by_id(food_u).role == UnitRole::Dps {
                    f[6] += 8.0;
                    why.push("- consume DPS attacker".to_string());
                }
            }

            if s_u == U_PRIESTESS && t_u == U_PRIESTESS {
                f[5] += 3.5;
                f[2] += 1.5;
                why.push("+ Priestess mana potential".to_string());
                let eff_cost = if self.summon_cost > 0 { self.summon_cost } else { 100 };
                if self.mana < eff_cost {
                    f[5] += 4.0;
                    f[3] += 2.0;
                    why.push("+ emergency mana recovery".to_string());
                } else {
                    f[5] += 1.5;
                    why.push("+ economy acceleration".to_string());
                }
            }

            if s_u == U_SHAMAN && t_u == U_SHAMAN {
                f[5] += 4.0;
                f[2] += 2.0;
                why.push("+ Shaman boost".to_string());
                if rank <= 2 {
                    f[5] += 2.0;
                    f[2] += 1.0;
                }
            }

            if s_u == U_WITCH && t_u == U_WITCH {
                f[5] += 3.0;
                if rank <= 2 {
                    why.push("+ Witch curse/buff tempo".to_string());
                } else {
                    why.push("+ opponent pressure".to_string());
                }
            }

            if s_u == U_COLDMAGE && t_u == U_COLDMAGE {
                let mut same_rank_cc = 0usize;
                for c in &self.board {
                    if c.unit_id == U_COLDMAGE && (c.rank as i64) == rank {
                        same_rank_cc += 1;
                    }
                }
                if same_rank_cc >= 4 {
                    f[2] += 2.0;
                    why.push("+ reduce redundant CC".to_string());
                } else {
                    why.push("+ keep crowd control".to_string());
                }
            }

            if self.danger >= 0.7 {
                if self.occupied_count <= 2 {
                    f[6] += 1.5;
                    why.push("- caution: reduces unit count".to_string());
                } else {
                    f[3] += 3.0;
                    why.push("+ survival value".to_string());
                }
            }

            if s_u == U_CLOCK && t_u == U_CLOCK {
                if rank >= 3 {
                    f[6] += 2.0;
                    why.push("- preserve Clock passive buff".to_string());
                } else {
                    f[2] += 1.5;
                    why.push("+ upgrade Clock rank".to_string());
                }
            }

            if (s_u == U_DRYAD || merge_kind == "dryad_upgrade") && c_tgt.is_some() {
                if matches!(
                    t_u,
                    U_INQUISITOR
                        | U_CULTIST
                        | U_MONK
                        | U_BLADEDANCER
                        | U_DEMONHUNTER
                        | U_GENIE
                        | U_WITCH
                        | U_BOREAS
                ) {
                    f[0] += 4.0;
                    f[2] += 4.0;
                    why.push("+ guaranteed core DPS promotion".to_string());
                }
                if t_u == U_GENIE {
                    f[0] += 12.0;
                    f[5] += 8.0;
                    why.push("+ Genie hyper-carry upgrade: boosts vortex burst DPS".to_string());
                }
            }

            if (s_u == U_HARLEQUIN || merge_kind == "harlequin_copy") && t_u == U_SUMMONER {
                f[5] += 6.0;
                f[2] += 3.0;
                why.push("+ Harlequin copy Summoner: free board spawn tempo".to_string());
            }

            if s_u == U_CULTIST {
                if let Some(si) = src_idx {
                    if (self.cultist_full_center_mask & (1 << si)) != 0 {
                        f[6] += 12.0;
                        why.push("- breaks Cultist cross center".to_string());
                    }
                }
            }

            if s_u == U_BLADEDANCER {
                if let Some(si) = src_idx {
                    let r = si / 5;
                    let col = si % 5;
                    let has_adj_bd = (r > 0 && self.board[(r - 1) * 5 + col].occupied() && self.board[(r - 1) * 5 + col].arch_tag == 2)
                        || (r < 2 && self.board[(r + 1) * 5 + col].occupied() && self.board[(r + 1) * 5 + col].arch_tag == 2)
                        || (col > 0 && self.board[r * 5 + col - 1].occupied() && self.board[r * 5 + col - 1].arch_tag == 2)
                        || (col < 4 && self.board[r * 5 + col + 1].occupied() && self.board[r * 5 + col + 1].arch_tag == 2);
                    if has_adj_bd {
                        f[0] += 5.0;
                        f[2] += 2.0;
                        why.push("+ resolves Blade Dancer collision: restores 100% damage multiplier".to_string());
                    }
                }
            }

            if self.eval_archetype {
                let mut arch_delta = 0.0f64;
                if let Some(si) = src_idx {
                    if (self.protected_mask & (1 << si)) != 0 {
                        let msg = format!(
                            "FATAL: destroys protected {} keystone at {} (BREAKS PROTECTED)",
                            self.arch.as_str(),
                            src_label
                        );
                        if !why.contains(&msg) {
                            why.push(msg);
                        }
                        arch_delta -= 25.0;
                    }
                }
                if merge_kind != "dryad_upgrade" {
                    if let Some(ti) = tgt_idx {
                        if (self.protected_mask & (1 << ti)) != 0 {
                            let msg = format!(
                                "FATAL: destroys protected {} keystone at {} (BREAKS PROTECTED)",
                                self.arch.as_str(),
                                tgt_label
                            );
                            if !why.contains(&msg) {
                                why.push(msg);
                            }
                            arch_delta -= 25.0;
                        }
                    }
                }
                if merge_kind == "dryad_upgrade" {
                    if let Some(tc) = c_tgt {
                        if matches!(
                            tc.unit_id,
                            U_INQUISITOR
                                | U_CULTIST
                                | U_MONK
                                | U_BLADEDANCER
                                | U_DEMONHUNTER
                                | U_GENIE
                                | U_WITCH
                                | U_BOREAS
                                | U_BRUISER
                        ) {
                            let msg = format!(
                                "+ guaranteed core DPS promotion: upgrades {} at {} to rank {}",
                                t_unit_raw_name,
                                tgt_label,
                                (tc.rank as i64) + 1
                            );
                            if !why.contains(&msg) {
                                why.push(msg);
                            }
                            arch_delta += 8.0;
                        }
                    }
                }
                if self.arch == ArchId::Inquisitor && merge_kind != "dryad_upgrade" {
                    let s_tag = c_src.map(|c| c.arch_tag).unwrap_or_else(|| arch_tag_clean(&s_norm_str));
                    let t_tag = c_tgt.map(|c| c.arch_tag).unwrap_or(0);
                    if s_tag == 3 || t_tag == 3 {
                        if self.inq_count == 2 {
                            if merge_kind == "mime_merge" {
                                arch_delta += 15.0;
                                let msg = "+ ACTIVATES Inquisitors threshold (2 -> 1)".to_string();
                                if !why.contains(&msg) {
                                    why.push(msg);
                                }
                            } else if merge_kind == "standard" {
                                arch_delta -= 12.0;
                                let msg = "- high risk: standard merge risks dropping Inquisitor count to 0".to_string();
                                if !why.contains(&msg) {
                                    why.push(msg);
                                }
                            }
                        } else if matches!(self.inq_count, 1 | 4 | 7 | 10) {
                            arch_delta -= 15.0;
                            let msg = format!(
                                "- deactivates Inquisitor bonus (drops from active threshold {})",
                                self.inq_count
                            );
                            if !why.contains(&msg) {
                                why.push(msg);
                            }
                        }
                    }
                }
                if self.arch == ArchId::Monk {
                    if let Some(si) = src_idx {
                        if self.board[si].occupied() && self.board[si].arch_tag == 4 {
                            if self.monk_row_cnt[si / 5] >= 5 {
                                arch_delta -= 20.0;
                                let msg = "- breaks completed Monk horizontal line".to_string();
                                if !why.contains(&msg) {
                                    why.push(msg);
                                }
                            }
                            if self.monk_col_cnt[si % 5] >= 3 {
                                arch_delta -= 20.0;
                                let msg = "- breaks completed Monk vertical line".to_string();
                                if !why.contains(&msg) {
                                    why.push(msg);
                                }
                            }
                        }
                    }
                }

                if arch_delta < 0.0 {
                    f[6] += arch_delta.abs();
                } else if arch_delta > 0.0 {
                    f[2] += arch_delta;
                }
            }

            if let Some((top_si, top_ti, _, top_ev)) = self.expectimax_top {
                if src_idx == Some(top_si as usize) && tgt_idx == Some(top_ti as usize) {
                    f[4] += (top_ev * 0.05).max(0.5).min(3.5);
                    why.push(format!("+ Expectimax optimal path (depth 2 EV: {:.1})", top_ev));
                }
            }
        } else if action_val == "WAIT" {
            why.push("neutral wait: board stable".to_string());
        }

        CandidateScoreResult {
            factors: f,
            why_points: why,
        }
    }
}

/// Evaluates all candidates for a single board snapshot in one integer-ID Rust pass.
#[allow(clippy::too_many_arguments)]
pub fn eval_candidates_batch_native(
    board_units: &[(String, i64)],
    damage_shares_15: &[f64],
    best_share: f64,
    hand_units: &[String],
    deck_units: &[String],
    mana: i64,
    summon_cost: i64,
    danger: f64,
    occupancy_ratio: f64,
    dps_weight: f64,
    space_weight: f64,
    space_mgmt: f64,
    merge_aggr: f64,
    override_arch: Option<&str>,
    run_expectimax: bool,
    expectimax_depth: usize,
    candidates: &[CandidateInput],
) -> Vec<CandidateScoreResult> {
    let prep = PreparedBoardEval::build(
        board_units,
        damage_shares_15,
        best_share,
        hand_units,
        deck_units,
        mana,
        summon_cost,
        danger,
        occupancy_ratio,
        dps_weight,
        space_weight,
        space_mgmt,
        merge_aggr,
        override_arch,
        run_expectimax,
        expectimax_depth,
        true,
    );
    candidates
        .iter()
        .map(|cand| {
            prep.score_candidate(
                &cand.action_val,
                &cand.src_label,
                &cand.tgt_label,
                &cand.unit_type,
                cand.rank,
                &cand.merge_kind,
            )
        })
        .collect()
}

#[pyclass]
pub struct BoardEvalContext {
    inner: PreparedBoardEval,
}

#[pymethods]
impl BoardEvalContext {
    #[new]
    #[pyo3(signature = (
        board_units,
        damage_shares_15,
        best_share,
        hand_units,
        deck_units,
        mana,
        summon_cost,
        danger,
        occupancy_ratio,
        dps_weight,
        space_weight,
        space_mgmt,
        merge_aggr,
        override_arch = None,
        run_expectimax = true,
        expectimax_depth = 2,
        eval_archetype = true
    ))]
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        py: Python<'_>,
        board_units: Vec<(String, i64)>,
        damage_shares_15: Vec<f64>,
        best_share: f64,
        hand_units: Vec<String>,
        deck_units: Vec<String>,
        mana: i64,
        summon_cost: i64,
        danger: f64,
        occupancy_ratio: f64,
        dps_weight: f64,
        space_weight: f64,
        space_mgmt: f64,
        merge_aggr: f64,
        override_arch: Option<String>,
        run_expectimax: bool,
        expectimax_depth: usize,
        eval_archetype: bool,
    ) -> Self {
        let inner = py.detach(move || {
            PreparedBoardEval::build(
                &board_units,
                &damage_shares_15,
                best_share,
                &hand_units,
                &deck_units,
                mana,
                summon_cost,
                danger,
                occupancy_ratio,
                dps_weight,
                space_weight,
                space_mgmt,
                merge_aggr,
                override_arch.as_deref(),
                run_expectimax,
                expectimax_depth,
                eval_archetype,
            )
        });
        Self { inner }
    }

    pub fn eval_candidate(
        &self,
        action_val: &str,
        src_label: &str,
        tgt_label: &str,
        unit_type: &str,
        rank: i64,
        merge_kind: &str,
    ) -> (Vec<f64>, Vec<String>) {
        let res = self.inner.score_candidate(
            action_val,
            src_label,
            tgt_label,
            unit_type,
            rank,
            merge_kind,
        );
        (res.factors.to_vec(), res.why_points)
    }

    pub fn eval_batch(
        &self,
        py: Python<'_>,
        candidates: Vec<(String, String, String, String, i64, String)>,
    ) -> Vec<(Vec<f64>, Vec<String>)> {
        py.detach(move || {
            candidates
                .iter()
                .map(|(a, s, t, u, r, k)| {
                    let res = self.inner.score_candidate(a, s, t, u, *r, k);
                    (res.factors.to_vec(), res.why_points)
                })
                .collect()
        })
    }

    pub fn expectimax_top(&self) -> Option<(String, String, f64)> {
        self.inner.expectimax_top.map(|(si, ti, _, ev)| {
            (
                CELL_LABELS[si as usize].to_string(),
                CELL_LABELS[ti as usize].to_string(),
                ev,
            )
        })
    }

    pub fn archetype(&self) -> &'static str {
        self.inner.arch.as_str()
    }
}

// ============================================================================
// 5. PyO3 Bindings for Phase 2 AI
// ============================================================================

#[pyfunction]
pub fn fast_norm_unit_py(name: &str) -> String {
    fast_norm_unit_alloc(name)
}

#[pyfunction]
pub fn fast_get_policy_py(name: &str) -> (String, Option<i64>, i32, bool) {
    let mut interner = LocalInterner::new();
    let (uid, _, _) = interner.intern(name);
    let pol = policy_by_id(uid);
    (
        pol.role.as_str().to_string(),
        pol.guard_rank,
        pol.dryad_priority,
        pol.guard_veto,
    )
}

#[pyfunction]
#[pyo3(signature = (board_units, damage_shares_15, src_label, tgt_label, merge_kind = "standard", danger = None))]
pub fn check_merge_fast_py(
    board_units: Vec<(String, i64)>,
    damage_shares_15: Vec<f64>,
    src_label: &str,
    tgt_label: &str,
    merge_kind: &str,
    danger: Option<f64>,
) -> (bool, String) {
    let mut interner = LocalInterner::new();
    let mut board = [CompactCell::default(); 15];
    let mut raw_names = [""; 15];
    for (idx, (u, r)) in board_units.iter().take(15).enumerate() {
        raw_names[idx] = u.as_str();
        let (uid, is_scr, tag) = interner.intern(u);
        let sh = damage_shares_15.get(idx).copied().unwrap_or(-1.0) as f32;
        board[idx] = CompactCell {
            unit_id: uid,
            rank: *r as i8,
            is_scrapper_raw: is_scr,
            arch_tag: tag,
            damage_share: sh,
        };
    }
    check_merge_compact(
        &board,
        &raw_names,
        parse_cell_label(src_label),
        parse_cell_label(tgt_label),
        merge_kind,
        danger,
    )
}

#[pyfunction]
#[pyo3(signature = (hand_units, deck_units, board_units, override_arch = None))]
pub fn evaluate_archetype_state_py(
    hand_units: Vec<String>,
    deck_units: Vec<String>,
    board_units: Vec<(String, i64)>,
    override_arch: Option<&str>,
) -> (String, u16) {
    let mut interner = LocalInterner::new();
    let mut board = [CompactCell::default(); 15];
    for (idx, (u, r)) in board_units.iter().take(15).enumerate() {
        let (uid, is_scr, tag) = interner.intern(u);
        board[idx] = CompactCell {
            unit_id: uid,
            rank: *r as i8,
            is_scrapper_raw: is_scr,
            arch_tag: tag,
            damage_share: -1.0,
        };
    }
    let arch = detect_archetype_compact(&hand_units, &deck_units, &board, override_arch);
    let mask = find_protected_mask(&board, arch);
    (arch.as_str().to_string(), mask)
}

#[pyfunction]
#[pyo3(signature = (
    board_units,
    damage_shares_15,
    best_share,
    hand_units,
    deck_units,
    mana,
    summon_cost,
    danger,
    occupancy_ratio,
    dps_weight,
    space_weight,
    space_mgmt,
    merge_aggr,
    override_arch,
    run_expectimax,
    expectimax_depth,
    candidates
))]
#[allow(clippy::too_many_arguments)]
pub fn eval_candidates_batch_py(
    py: Python<'_>,
    board_units: Vec<(String, i64)>,
    damage_shares_15: Vec<f64>,
    best_share: f64,
    hand_units: Vec<String>,
    deck_units: Vec<String>,
    mana: i64,
    summon_cost: i64,
    danger: f64,
    occupancy_ratio: f64,
    dps_weight: f64,
    space_weight: f64,
    space_mgmt: f64,
    merge_aggr: f64,
    override_arch: Option<String>,
    run_expectimax: bool,
    expectimax_depth: usize,
    candidates: Vec<(String, String, String, String, i64, String)>,
) -> Vec<(Vec<f64>, Vec<String>)> {
    py.detach(move || {
        let cands: Vec<CandidateInput> = candidates
            .into_iter()
            .map(|(action_val, src_label, tgt_label, unit_type, rank, merge_kind)| CandidateInput {
                action_val,
                src_label,
                tgt_label,
                unit_type,
                rank,
                merge_kind,
            })
            .collect();
        eval_candidates_batch_native(
            &board_units,
            &damage_shares_15,
            best_share,
            &hand_units,
            &deck_units,
            mana,
            summon_cost,
            danger,
            occupancy_ratio,
            dps_weight,
            space_weight,
            space_mgmt,
            merge_aggr,
            override_arch.as_deref(),
            run_expectimax,
            expectimax_depth,
            &cands,
        )
        .into_iter()
        .map(|res| (res.factors.to_vec(), res.why_points))
        .collect()
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_norm_unit_aliases_and_unknown() {
        assert_eq!(fast_norm_unit_alloc("ColdMage"), "coldmage");
        assert_eq!(fast_norm_unit_alloc("cold_mage"), "coldmage");
        assert_eq!(fast_norm_unit_alloc("Clock of Power"), "clock");
        assert_eq!(fast_norm_unit_alloc(" WitchDoctor "), "shaman");
        assert_eq!(fast_norm_unit_alloc("Дракончик"), "scrapper");
        assert_eq!(fast_norm_unit_alloc("My Custom Unit"), "mycustomunit");
    }

    #[test]
    fn test_cultist_cross_protection_mask() {
        let mut interner = LocalInterner::new();
        let (cult_id, scr, tag) = interner.intern("Cultist");
        let mut board = [CompactCell::default(); 15];
        for idx in [2, 6, 7, 8, 12] {
            board[idx] = CompactCell {
                unit_id: cult_id,
                rank: 2,
                is_scrapper_raw: scr,
                arch_tag: tag,
                damage_share: -1.0,
            };
        }
        let mask = find_protected_mask(&board, ArchId::Cultist);
        for idx in [2, 6, 7, 8, 12] {
            assert_ne!(mask & (1 << idx), 0);
        }
    }

    #[test]
    fn test_expectimax_compact_matches_nonzero_ev() {
        let mut interner = LocalInterner::new();
        let (cult_id, _, tag) = interner.intern("Cultist");
        let (dryad_id, _, _) = interner.intern("Dryad");
        let mut board = [CompactCell::default(); 15];
        board[0] = CompactCell { unit_id: dryad_id, rank: 2, is_scrapper_raw: false, arch_tag: 0, damage_share: -1.0 };
        board[1] = CompactCell { unit_id: cult_id, rank: 2, is_scrapper_raw: false, arch_tag: tag, damage_share: 0.45 };
        board[2] = CompactCell { unit_id: cult_id, rank: 2, is_scrapper_raw: false, arch_tag: tag, damage_share: 0.35 };
        let top = expectimax_compact_top(&board, &[cult_id, dryad_id], 2, 0.2);
        assert!(top.is_some());
        let (si, ti, kind, score) = top.unwrap();
        assert_eq!(si, 0);
        assert_eq!(ti, 1);
        assert_eq!(kind, MergeKindId::DryadUpgrade);
        assert!(score > 90.0);
    }

    #[test]
    fn test_check_merge_rules() {
        let mut interner = LocalInterner::new();
        let mut board = [CompactCell::default(); 15];
        let mut raw = [""; 15];
        let (dry, _, _) = interner.intern("Dryad");
        let (inq, _, tag) = interner.intern("Inquisitor");
        board[0] = CompactCell { unit_id: dry, rank: 1, is_scrapper_raw: false, arch_tag: 0, damage_share: -1.0 };
        board[1] = CompactCell { unit_id: inq, rank: 3, is_scrapper_raw: false, arch_tag: tag, damage_share: -1.0 };
        raw[0] = "Dryad";
        raw[1] = "Inquisitor";
        let (ok, reason) = check_merge_compact(&board, &raw, Some(0), Some(1), "dryad_upgrade", None);
        assert!(!ok);
        assert!(reason.contains("same merge rank required"));
    }
}
