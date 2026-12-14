use crate::il2cpp::{
    all_fields_cached, read_array, read_field_string_smart, read_klass_fields, read_klass_header,
    read_klass_name, Il2CppFieldInfo, Il2CppKlassInfo,
};
use crate::scanner::win::{
    raw_read, raw_read_partial, read_cstr, read_cstr_slice, read_f32, read_i32,
    read_il2cpp_digits, read_il2cpp_string_limit, read_u32, read_u64, read_u8, SendHandle,
};
use crate::scanner::{
    f32_le, f64_le, i32_le, i64_le, is_plausible_ptr, u32_le, u64_le,
};
use pyo3::prelude::*;
use rayon::prelude::*;
use rustc_hash::{FxHashMap, FxHashSet};
use std::sync::Mutex;
use windows_sys::Win32::Foundation::HANDLE;

const INT_LIMIT: i64 = 1_000_000_000;

/// Checks `memory.unity.is_live` semantics:
/// native != 0, gameobject != 0, and active byte is either unreadable (None -> live=true) or != 0.
#[inline]
pub fn unity_is_live(
    handle: HANDLE,
    obj: u64,
    native_off: u64,
    go_off: u64,
    active_off: u64,
) -> bool {
    if !is_plausible_ptr(obj) {
        return false;
    }
    let Some(native) = read_u64(handle, obj + native_off) else {
        return false;
    };
    if !is_plausible_ptr(native) {
        return false;
    }
    let Some(go) = read_u64(handle, native + go_off) else {
        return false;
    };
    if !is_plausible_ptr(go) {
        return false;
    }
    match read_u8(handle, go + active_off) {
        None => true,
        Some(flag) => flag != 0,
    }
}

/// Checks `Item.shown` / `EnemyItem.shown` semantics (strict `active == 1`).
#[inline]
pub fn unity_is_shown(
    handle: HANDLE,
    obj: u64,
    native_off: u64,
    go_off: u64,
    active_off: u64,
) -> bool {
    if !is_plausible_ptr(obj) {
        return false;
    }
    let Some(native) = read_u64(handle, obj + native_off) else {
        return false;
    };
    if !is_plausible_ptr(native) {
        return false;
    }
    let Some(go) = read_u64(handle, native + go_off) else {
        return false;
    };
    if !is_plausible_ptr(go) {
        return false;
    }
    read_u8(handle, go + active_off) == Some(1)
}

#[inline]
fn klass_matches(
    handle: HANDLE,
    obj: u64,
    expected_addr: u64,
    expected_name: &str,
    name_cache: &mut FxHashMap<u64, Option<String>>,
) -> bool {
    if !is_plausible_ptr(obj) {
        return false;
    }
    let Some(kptr) = read_u64(handle, obj) else {
        return false;
    };
    if !is_plausible_ptr(kptr) {
        return false;
    }
    if expected_addr != 0 && kptr == expected_addr {
        return true;
    }
    let cached = name_cache
        .entry(kptr)
        .or_insert_with(|| read_klass_name(handle, kptr));
    cached.as_deref() == Some(expected_name)
}

#[inline]
fn klass_name_cached<'a>(
    handle: HANDLE,
    kptr: u64,
    name_cache: &'a mut FxHashMap<u64, Option<String>>,
) -> Option<&'a str> {
    if !is_plausible_ptr(kptr) {
        return None;
    }
    name_cache
        .entry(kptr)
        .or_insert_with(|| read_klass_name(handle, kptr))
        .as_deref()
}

// ============================================================================
// 1. Board Reader Batching
// ============================================================================

/// Returns `(obj, debug_str, group_id, slot_ptr, link_ptr, slot_valid)` for each valid `BoardSlotController`.
pub fn batch_read_board_groups(
    handle_val: usize,
    objs: &[u64],
    board_klass_addr: u64,
    board_klass_name: &str,
    index_off: u64,
    group_off: u64,
    slot_off: u64,
    link_off: u64,
) -> Vec<(u64, String, i32, u64, u64, bool)> {
    let handle = handle_val as HANDLE;
    let mut out = Vec::with_capacity(objs.len());
    let mut klass_names: FxHashMap<u64, Option<String>> = FxHashMap::default();
    let max_off = [index_off, group_off, slot_off, link_off]
        .into_iter()
        .max()
        .unwrap_or(0) as usize
        + 8;

    let mut obj_buf = vec![0u8; std::cmp::min(max_off, 512)];

    for &obj in objs {
        if !is_plausible_ptr(obj) {
            continue;
        }
        let bulk = max_off <= obj_buf.len() && unsafe { raw_read(handle, obj, &mut obj_buf[..max_off]) };
        let kptr = if bulk {
            u64_le(&obj_buf, 0).unwrap_or(0)
        } else {
            read_u64(handle, obj).unwrap_or(0)
        };
        if !is_plausible_ptr(kptr) {
            continue;
        }
        if board_klass_addr != 0 && kptr != board_klass_addr {
            if klass_name_cached(handle, kptr, &mut klass_names) != Some(board_klass_name) {
                continue;
            }
        } else if board_klass_addr == 0
            && klass_name_cached(handle, kptr, &mut klass_names) != Some(board_klass_name)
        {
            continue;
        }

        let index_ptr = if bulk {
            u64_le(&obj_buf, index_off as usize).unwrap_or(0)
        } else {
            read_u64(handle, obj + index_off).unwrap_or(0)
        };
        let debug_str = if is_plausible_ptr(index_ptr) {
            let str_kptr = read_u64(handle, index_ptr).unwrap_or(0);
            if str_kptr != 0 && klass_name_cached(handle, str_kptr, &mut klass_names).is_some() {
                read_il2cpp_string_limit(handle_val, index_ptr, 128).unwrap_or_default()
            } else {
                read_cstr(handle, index_ptr, 64)
            }
        } else {
            String::new()
        };

        let gid = if group_off > 0 {
            if bulk {
                i32_le(&obj_buf, group_off as usize).unwrap_or(0)
            } else {
                read_i32(handle, obj + group_off).unwrap_or(0)
            }
        } else {
            0
        };

        let slot_ptr = if slot_off > 0 {
            if bulk {
                u64_le(&obj_buf, slot_off as usize).unwrap_or(0)
            } else {
                read_u64(handle, obj + slot_off).unwrap_or(0)
            }
        } else {
            0
        };

        let link_ptr = if link_off > 0 {
            if bulk {
                u64_le(&obj_buf, link_off as usize).unwrap_or(0)
            } else {
                read_u64(handle, obj + link_off).unwrap_or(0)
            }
        } else {
            0
        };

        let slot_valid = if is_plausible_ptr(slot_ptr) {
            let sk = read_u64(handle, slot_ptr).unwrap_or(0);
            klass_name_cached(handle, sk, &mut klass_names).is_some()
        } else {
            false
        };

        out.push((obj, debug_str, gid, slot_ptr, link_ptr, slot_valid));
    }
    out
}

/// Reads all 15 board cells in one `py.detach` batch.
/// Returns `(rank, pawn_addr, pawn_alive, prefab_short_name)` per slot.
pub fn batch_read_board_cells(
    handle_val: usize,
    slot_addrs: &[u64],
    rank_field_off: u64,
    text_member_off: u64,
    pawn_field_off: u64,
    expected_unit_klass_addr: u64,
    expected_unit_klass_name: &str,
    go_off: u64,
    name_off: u64,
    prefix: &str,
) -> Vec<(Option<i64>, u64, bool, Option<String>)> {
    let handle = handle_val as HANDLE;
    let mut out = Vec::with_capacity(slot_addrs.len());
    let mut klass_names: FxHashMap<u64, Option<String>> = FxHashMap::default();
    let max_slot_off = std::cmp::max(rank_field_off, pawn_field_off) as usize + 8;
    let mut slot_buf = vec![0u8; std::cmp::min(max_slot_off, 512)];
    let mut cstr_buf = [0u8; 64];

    for &slot in slot_addrs {
        if !is_plausible_ptr(slot) {
            out.push((None, 0, false, None));
            continue;
        }
        let bulk = max_slot_off <= slot_buf.len()
            && unsafe { raw_read(handle, slot, &mut slot_buf[..max_slot_off]) };

        // 1. Rank
        let rank = if rank_field_off > 0 && text_member_off > 0 {
            let text_obj = if bulk {
                u64_le(&slot_buf, rank_field_off as usize).unwrap_or(0)
            } else {
                read_u64(handle, slot + rank_field_off).unwrap_or(0)
            };
            if is_plausible_ptr(text_obj) {
                let str_ptr = read_u64(handle, text_obj + text_member_off).unwrap_or(0);
                if is_plausible_ptr(str_ptr) {
                    read_il2cpp_digits(handle, str_ptr)
                } else {
                    None
                }
            } else {
                None
            }
        } else {
            None
        };

        // 2. Pawn pointer & class check
        let mut pawn = if pawn_field_off > 0 {
            if bulk {
                u64_le(&slot_buf, pawn_field_off as usize).unwrap_or(0)
            } else {
                read_u64(handle, slot + pawn_field_off).unwrap_or(0)
            }
        } else {
            0
        };

        if !is_plausible_ptr(pawn) {
            out.push((rank, 0, false, None));
            continue;
        }
        if !klass_matches(
            handle,
            pawn,
            expected_unit_klass_addr,
            expected_unit_klass_name,
            &mut klass_names,
        ) {
            out.push((rank, 0, false, None));
            continue;
        }

        // 3. Liveness + prefab name: pawn+0x10 -> native +go_off -> go +name_off -> cstr
        let native = read_u64(handle, pawn + 0x10).unwrap_or(0);
        if !is_plausible_ptr(native) {
            pawn = 0;
            out.push((rank, pawn, false, None));
            continue;
        }

        let prefab = (|| -> Option<String> {
            let go = read_u64(handle, native + go_off)?;
            if !is_plausible_ptr(go) {
                return None;
            }
            let name_ptr = read_u64(handle, go + name_off)?;
            if !is_plausible_ptr(name_ptr) {
                return None;
            }
            let raw_bytes = read_cstr_slice(handle, name_ptr, &mut cstr_buf);
            if raw_bytes.is_empty() || !raw_bytes.iter().all(|&b| (32..127).contains(&b)) {
                return None;
            }
            let raw = std::str::from_utf8(raw_bytes).ok()?;
            if !prefix.is_empty() && !raw.starts_with(prefix) {
                return None;
            }
            let after_prefix = if !prefix.is_empty() {
                &raw[prefix.len()..]
            } else {
                raw
            };
            let short = after_prefix.replace("(Clone)", "");
            let trimmed = short.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some(trimmed.to_owned())
            }
        })();

        out.push((rank, pawn, true, prefab));
    }
    out
}

pub fn batch_read_ranks(
    handle_val: usize,
    slot_addrs: &[u64],
    rank_field_off: u64,
    text_member_off: u64,
) -> Vec<Option<i64>> {
    let handle = handle_val as HANDLE;
    slot_addrs
        .iter()
        .map(|&slot| {
            if !is_plausible_ptr(slot) {
                return None;
            }
            let text_obj = read_u64(handle, slot + rank_field_off)?;
            if !is_plausible_ptr(text_obj) {
                return None;
            }
            let str_ptr = read_u64(handle, text_obj + text_member_off)?;
            read_il2cpp_digits(handle, str_ptr)
        })
        .collect()
}

// ============================================================================
// 2. Shared Text & Field Resolver Cache (for Signals & Hand hot paths)
// ============================================================================

#[derive(Default)]
struct ResolverCache {
    klass_fields: FxHashMap<u64, (Il2CppKlassInfo, Vec<Il2CppFieldInfo>)>,
    /// `klass_addr -> Some((offset, is_wrapper))` or `None` if no m_text/_text
    text_member: FxHashMap<u64, Option<(u64, bool)>>,
    /// `(klass_addr, field_name) -> Option<offset>`
    field_offsets: FxHashMap<(u64, String), Option<u64>>,
}

impl ResolverCache {
    fn get_klass_name(&mut self, handle: HANDLE, klass_addr: u64) -> Option<String> {
        if !is_plausible_ptr(klass_addr) {
            return None;
        }
        if let Some((info, _)) = self.klass_fields.get(&klass_addr) {
            return Some(info.name.clone());
        }
        let info = read_klass_header(handle, klass_addr)?;
        let name = info.name.clone();
        let fields = read_klass_fields(handle, klass_addr)
            .map(|(_, f)| f)
            .unwrap_or_default();
        self.klass_fields.insert(klass_addr, (info, fields));
        Some(name)
    }

    fn obj_has_class(&mut self, handle: HANDLE, obj: u64, expected: &str) -> bool {
        if !is_plausible_ptr(obj) {
            return false;
        }
        let Some(kptr) = read_u64(handle, obj) else {
            return false;
        };
        self.get_klass_name(handle, kptr).as_deref() == Some(expected)
    }

    fn obj_valid_class(&mut self, handle: HANDLE, obj: u64) -> bool {
        if !is_plausible_ptr(obj) {
            return false;
        }
        let Some(kptr) = read_u64(handle, obj) else {
            return false;
        };
        self.get_klass_name(handle, kptr).is_some()
    }

    fn field_offset(&mut self, handle: HANDLE, obj: u64, field_name: &str) -> Option<u64> {
        if !is_plausible_ptr(obj) || field_name.is_empty() {
            return None;
        }
        let kptr = read_u64(handle, obj)?;
        if !is_plausible_ptr(kptr) {
            return None;
        }
        let key = (kptr, field_name.to_owned());
        if let Some(&cached) = self.field_offsets.get(&key) {
            return cached;
        }
        // Own fields first, then inherited (matching SignalReader.field & HandReader._field)
        let own = {
            if !self.klass_fields.contains_key(&kptr) {
                if let Some(info) = read_klass_header(handle, kptr) {
                    let fields = read_klass_fields(handle, kptr)
                        .map(|(_, f)| f)
                        .unwrap_or_default();
                    self.klass_fields.insert(kptr, (info, fields));
                }
            }
            self.klass_fields
                .get(&kptr)
                .and_then(|(_, fs)| fs.iter().find(|f| f.name == field_name))
                .map(|f| f.offset as u64)
        };
        let found = if own.is_some() {
            own
        } else {
            let all = all_fields_cached(handle, kptr, &mut self.klass_fields);
            all.into_iter()
                .find(|f| f.name == field_name)
                .map(|f| f.offset as u64)
        };
        self.field_offsets.insert(key, found);
        found
    }

    fn linked_ptr(&mut self, handle: HANDLE, obj: u64, field_name: &str) -> u64 {
        let Some(off) = self.field_offset(handle, obj, field_name) else {
            return 0;
        };
        read_u64(handle, obj + off).unwrap_or(0)
    }

    fn text_of(&mut self, handle: HANDLE, obj: u64, depth: u8) -> String {
        if !is_plausible_ptr(obj) || depth == 0 {
            return String::new();
        }
        let Some(kptr) = read_u64(handle, obj) else {
            return String::new();
        };
        if !is_plausible_ptr(kptr) {
            return String::new();
        }
        let member = if let Some(&cached) = self.text_member.get(&kptr) {
            cached
        } else {
            let all = all_fields_cached(handle, kptr, &mut self.klass_fields);
            let mut resolved = all
                .iter()
                .find(|f| f.name == "m_text")
                .map(|f| (f.offset as u64, false));
            if resolved.is_none() {
                if let Some((_, own)) = self.klass_fields.get(&kptr) {
                    resolved = own
                        .iter()
                        .find(|f| f.name == "_text")
                        .map(|f| (f.offset as u64, true));
                }
            }
            self.text_member.insert(kptr, resolved);
            resolved
        };
        let Some((off, is_wrapper)) = member else {
            return String::new();
        };
        if is_wrapper {
            let inner = read_u64(handle, obj + off).unwrap_or(0);
            return self.text_of(handle, inner, depth - 1);
        }
        read_field_string_smart(handle, obj, off, 128)
    }

    fn read_f32_field(&mut self, handle: HANDLE, obj: u64, field_name: &str) -> Option<f64> {
        let off = self.field_offset(handle, obj, field_name)?;
        let v = read_f32(handle, obj + off)?;
        if v.is_finite() {
            Some(v as f64)
        } else {
            None
        }
    }

    fn read_bool_field(&mut self, handle: HANDLE, obj: u64, field_name: &str) -> Option<bool> {
        let off = self.field_offset(handle, obj, field_name)?;
        read_u8(handle, obj + off).map(|b| b != 0)
    }
}

// ============================================================================
// 3. Signals Session (hot tick in 1 py.detach call)
// ============================================================================

#[pyclass]
pub struct SignalsSession {
    handle: usize,
    screen_class: String,
    screen_players: String,
    screen_overlay: String,
    screen_game_over: String,
    player_nickname: String,
    player_mana: String,
    overlay_wave_view: String,
    wave_text: String,
    time_left: String,
    boss_name: String,
    screen_pve_waves: String,
    pve_waves_count: String,
    pve_waves_progress: String,
    screen_endless_wave: String,
    endless_time: String,
    endless_boss_time: String,
    player_hero_ability: String,
    hero_charge_progress: String,
    hero_fill_member: String,
    player_battle_skills: String,
    battle_spell_view: String,
    battle_spell_filler: String,
    battle_spell_button: String,
    spell_fill_member: String,
    button_interactable_member: String,
    native_ptr_off: u64,
    gameobject_off: u64,
    active_off: u64,
    cache: Mutex<ResolverCache>,
}

pub type PlayerRawSignals = (String, String, Option<f64>, Option<f64>, Option<bool>);
pub type ScreenRawSignals = (
    String,            // wave_raw
    String,            // time_raw
    String,            // boss_time_raw
    String,            // boss
    String,            // overlay_time_left
    bool,              // game_over
    PlayerRawSignals,  // player 0
    PlayerRawSignals,  // player 1
);

#[pymethods]
impl SignalsSession {
    #[new]
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (
        handle,
        screen_class,
        screen_players,
        screen_overlay,
        screen_game_over,
        player_nickname,
        player_mana,
        overlay_wave_view,
        wave_text,
        time_left,
        boss_name,
        screen_pve_waves,
        pve_waves_count,
        pve_waves_progress,
        screen_endless_wave,
        endless_time,
        endless_boss_time,
        player_hero_ability,
        hero_charge_progress,
        hero_fill_member,
        player_battle_skills,
        battle_spell_view,
        battle_spell_filler,
        battle_spell_button,
        spell_fill_member,
        button_interactable_member,
        native_ptr_off,
        gameobject_off,
        active_off,
    ))]
    fn new(
        handle: usize,
        screen_class: String,
        screen_players: String,
        screen_overlay: String,
        screen_game_over: String,
        player_nickname: String,
        player_mana: String,
        overlay_wave_view: String,
        wave_text: String,
        time_left: String,
        boss_name: String,
        screen_pve_waves: String,
        pve_waves_count: String,
        pve_waves_progress: String,
        screen_endless_wave: String,
        endless_time: String,
        endless_boss_time: String,
        player_hero_ability: String,
        hero_charge_progress: String,
        hero_fill_member: String,
        player_battle_skills: String,
        battle_spell_view: String,
        battle_spell_filler: String,
        battle_spell_button: String,
        spell_fill_member: String,
        button_interactable_member: String,
        native_ptr_off: u64,
        gameobject_off: u64,
        active_off: u64,
    ) -> Self {
        Self {
            handle,
            screen_class,
            screen_players,
            screen_overlay,
            screen_game_over,
            player_nickname,
            player_mana,
            overlay_wave_view,
            wave_text,
            time_left,
            boss_name,
            screen_pve_waves,
            pve_waves_count,
            pve_waves_progress,
            screen_endless_wave,
            endless_time,
            endless_boss_time,
            player_hero_ability,
            hero_charge_progress,
            hero_fill_member,
            player_battle_skills,
            battle_spell_view,
            battle_spell_filler,
            battle_spell_button,
            spell_fill_member,
            button_interactable_member,
            native_ptr_off,
            gameobject_off,
            active_off,
            cache: Mutex::new(ResolverCache::default()),
        }
    }

    fn read_screen(&self, py: Python<'_>, screen: u64) -> Option<ScreenRawSignals> {
        py.detach(move || self.read_screen_inner(screen))
    }
}

impl SignalsSession {
    fn view_text(
        &self,
        handle: HANDLE,
        c: &mut ResolverCache,
        screen: u64,
        view_field: &str,
        text_field: &str,
    ) -> String {
        let view = c.linked_ptr(handle, screen, view_field);
        if !c.obj_valid_class(handle, view) {
            return String::new();
        }
        if !unity_is_live(handle, view, self.native_ptr_off, self.gameobject_off, self.active_off) {
            return String::new();
        }
        let lbl = c.linked_ptr(handle, view, text_field);
        c.text_of(handle, lbl, 2)
    }

    fn overlay_text(
        &self,
        handle: HANDLE,
        c: &mut ResolverCache,
        screen: u64,
        field_name: &str,
    ) -> String {
        let overlay = c.linked_ptr(handle, screen, &self.screen_overlay);
        if !c.obj_valid_class(handle, overlay) {
            return String::new();
        }
        let lbl = c.linked_ptr(handle, overlay, field_name);
        c.text_of(handle, lbl, 2)
    }

    fn read_player(&self, handle: HANDLE, c: &mut ResolverCache, player: u64) -> PlayerRawSignals {
        let nick_ptr = c.linked_ptr(handle, player, &self.player_nickname);
        let nick = c.text_of(handle, nick_ptr, 2);

        let mana_ptr = c.linked_ptr(handle, player, &self.player_mana);
        let mana_text = c.text_of(handle, mana_ptr, 2);

        let mut hero_charge: Option<f64> = None;
        let hero_view = c.linked_ptr(handle, player, &self.player_hero_ability);
        if is_plausible_ptr(hero_view)
            && unity_is_live(
                handle,
                hero_view,
                self.native_ptr_off,
                self.gameobject_off,
                self.active_off,
            )
        {
            let progress = c.linked_ptr(handle, hero_view, &self.hero_charge_progress);
            hero_charge = c.read_f32_field(handle, progress, &self.hero_fill_member);
        }

        let mut spell_charge: Option<f64> = None;
        let mut spell_interactable: Option<bool> = None;
        let skills = c.linked_ptr(handle, player, &self.player_battle_skills);
        let spell_view = c.linked_ptr(handle, skills, &self.battle_spell_view);
        if is_plausible_ptr(spell_view)
            && unity_is_live(
                handle,
                spell_view,
                self.native_ptr_off,
                self.gameobject_off,
                self.active_off,
            )
        {
            let filler = c.linked_ptr(handle, spell_view, &self.battle_spell_filler);
            spell_charge = c.read_f32_field(handle, filler, &self.spell_fill_member);
            if spell_charge.is_some() {
                let button = c.linked_ptr(handle, spell_view, &self.battle_spell_button);
                if is_plausible_ptr(button) {
                    spell_interactable =
                        c.read_bool_field(handle, button, &self.button_interactable_member);
                }
            }
        }

        (nick, mana_text, hero_charge, spell_charge, spell_interactable)
    }

    fn read_screen_inner(&self, screen: u64) -> Option<ScreenRawSignals> {
        let handle = self.handle as HANDLE;
        if !unity_is_live(
            handle,
            screen,
            self.native_ptr_off,
            self.gameobject_off,
            self.active_off,
        ) {
            return None;
        }

        let mut c = self.cache.lock().ok()?;
        if !c.obj_has_class(handle, screen, &self.screen_class) {
            return None;
        }
        let arr_ptr = c.linked_ptr(handle, screen, &self.screen_players);
        let players = read_array(handle, arr_ptr, 16)?;
        if players.len() != 2
            || !c.obj_valid_class(handle, players[0])
            || !c.obj_valid_class(handle, players[1])
        {
            return None;
        }

        let mut wave_raw = self.view_text(
            handle,
            &mut c,
            screen,
            &self.screen_pve_waves,
            &self.pve_waves_count,
        );
        if wave_raw.is_empty() {
            let overlay = c.linked_ptr(handle, screen, &self.screen_overlay);
            if c.obj_valid_class(handle, overlay) {
                let wave_view = c.linked_ptr(handle, overlay, &self.overlay_wave_view);
                if c.obj_valid_class(handle, wave_view)
                    && unity_is_live(
                        handle,
                        wave_view,
                        self.native_ptr_off,
                        self.gameobject_off,
                        self.active_off,
                    )
                {
                    let lbl = c.linked_ptr(handle, wave_view, &self.wave_text);
                    wave_raw = c.text_of(handle, lbl, 2);
                }
            }
        }

        let time_raw = self.view_text(
            handle,
            &mut c,
            screen,
            &self.screen_endless_wave,
            &self.endless_time,
        );
        let boss_time_raw = self.view_text(
            handle,
            &mut c,
            screen,
            &self.screen_endless_wave,
            &self.endless_boss_time,
        );

        if wave_raw.is_empty() && time_raw.is_empty() {
            return None;
        }

        let p0 = self.read_player(handle, &mut c, players[0]);
        let p1 = self.read_player(handle, &mut c, players[1]);

        let mut boss = self.view_text(
            handle,
            &mut c,
            screen,
            &self.screen_pve_waves,
            &self.pve_waves_progress,
        );
        if boss.is_empty() {
            boss = self.overlay_text(handle, &mut c, screen, &self.boss_name);
        }
        let overlay_time = if time_raw.is_empty() {
            self.overlay_text(handle, &mut c, screen, &self.time_left)
        } else {
            String::new()
        };

        let go_ptr = c.linked_ptr(handle, screen, &self.screen_game_over);
        let game_over = is_plausible_ptr(go_ptr)
            && unity_is_live(
                handle,
                go_ptr,
                self.native_ptr_off,
                self.gameobject_off,
                self.active_off,
            );

        Some((
            wave_raw,
            time_raw,
            boss_time_raw,
            boss,
            overlay_time,
            game_over,
            p0,
            p1,
        ))
    }
}

// ============================================================================
// 4. Hand Reader Batching (verify + compose in 1 py.detach call)
// ============================================================================

#[pyclass]
pub struct HandSession {
    handle: usize,
    screen_class: String,
    hand_view_class: String,
    hand_pawn_class: String,
    native_ptr_off: u64,
    gameobject_off: u64,
    active_off: u64,
    cache: Mutex<ResolverCache>,
}

pub type HandPawnRaw = (u64, u32, Option<i64>, Option<i64>);
pub type HandHotRaw = (
    bool,              // hand_ok
    bool,              // button_ok
    String,            // cost_text
    Option<i64>,       // cost_nullable
    String,            // mana_text
    Option<bool>,      // interactive
    Option<i64>,       // spawn_state
    Vec<HandPawnRaw>,  // pawns
);

#[pymethods]
impl HandSession {
    #[new]
    fn new(
        handle: usize,
        screen_class: String,
        hand_view_class: String,
        hand_pawn_class: String,
        native_ptr_off: u64,
        gameobject_off: u64,
        active_off: u64,
    ) -> Self {
        Self {
            handle,
            screen_class,
            hand_view_class,
            hand_pawn_class,
            native_ptr_off,
            gameobject_off,
            active_off,
            cache: Mutex::new(ResolverCache::default()),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn verify_and_compose(
        &self,
        py: Python<'_>,
        verify_match: bool,
        require_hand: bool,
        screen: u64,
        player: u64,
        hand: u64,
        spawn_button: u64,
        players_off: u64,
        overlay_off: u64,
        wave_view_off: u64,
        wave_text_off: u64,
        mana_off: u64,
        hand_off: u64,
        spawn_button_off: u64,
        cost_text_off: u64,
        cost_nullable_off: u64,
        state_nullable_off: u64,
        interactive_off: u64,
        interactive_obj: u64,
        pawn_level_off: u64,
        pawn_ascension_off: u64,
        pawn_fraction_off: u64,
        pawns: Vec<u64>,
    ) -> Option<HandHotRaw> {
        py.detach(move || {
            let handle = self.handle as HANDLE;
            let mut c = self.cache.lock().ok()?;

            if verify_match {
                if !c.obj_has_class(handle, screen, &self.screen_class) {
                    return None;
                }
                if !unity_is_live(
                    handle,
                    screen,
                    self.native_ptr_off,
                    self.gameobject_off,
                    self.active_off,
                ) {
                    return None;
                }
                if players_off > 0 {
                    let arr = read_u64(handle, screen + players_off).unwrap_or(0);
                    let players = read_array(handle, arr, 16)?;
                    if players.len() != 2 {
                        return None;
                    }
                    if player != 0 && !players.contains(&player) {
                        return None;
                    }
                    if player != 0 && hand_off > 0 && hand != 0 {
                        if read_u64(handle, player + hand_off).unwrap_or(0) != hand {
                            return None;
                        }
                    }
                    if player != 0 && spawn_button_off > 0 && spawn_button != 0 {
                        if read_u64(handle, player + spawn_button_off).unwrap_or(0) != spawn_button
                        {
                            return None;
                        }
                    }
                }
                if overlay_off > 0 && wave_view_off > 0 && wave_text_off > 0 {
                    let overlay = read_u64(handle, screen + overlay_off).unwrap_or(0);
                    let wave_view = read_u64(handle, overlay + wave_view_off).unwrap_or(0);
                    let lbl = read_u64(handle, wave_view + wave_text_off).unwrap_or(0);
                    if c.text_of(handle, lbl, 2).is_empty() {
                        return None;
                    }
                }
            }

            let hand_ok = c.obj_has_class(handle, hand, &self.hand_view_class);
            let button_ok = spawn_button != 0 && c.obj_valid_class(handle, spawn_button);
            if require_hand && !hand_ok && !button_ok {
                return None;
            }

            let cost_text = if button_ok && cost_text_off > 0 {
                let lbl = read_u64(handle, spawn_button + cost_text_off).unwrap_or(0);
                c.text_of(handle, lbl, 2).trim().to_owned()
            } else {
                String::new()
            };

            let read_nullable = |obj: u64, off: u64| -> Option<i64> {
                if off == 0 || !is_plausible_ptr(obj) {
                    return None;
                }
                let mut buf = [0u8; 8];
                if !unsafe { raw_read(handle, obj + off, &mut buf) } {
                    return None;
                }
                if buf[0] == 0 {
                    return None;
                }
                let v = i32_le(&buf, 4)? as i64;
                if v >= 0 && v <= INT_LIMIT {
                    Some(v)
                } else {
                    None
                }
            };

            let cost_nullable = if button_ok {
                read_nullable(spawn_button, cost_nullable_off)
            } else {
                None
            };

            let mana_text = if is_plausible_ptr(player) && mana_off > 0 {
                let lbl = read_u64(handle, player + mana_off).unwrap_or(0);
                c.text_of(handle, lbl, 2)
            } else {
                String::new()
            };

            let interactive = if button_ok && is_plausible_ptr(interactive_obj) && interactive_off > 0
            {
                read_u8(handle, interactive_obj + interactive_off).map(|b| b != 0)
            } else {
                None
            };

            let spawn_state = if button_ok {
                read_nullable(spawn_button, state_nullable_off)
            } else {
                None
            };

            let mut pawn_rows = Vec::with_capacity(pawns.len());
            for pawn in pawns {
                if !c.obj_has_class(handle, pawn, &self.hand_pawn_class) {
                    continue;
                }
                let lvl = read_i32(handle, pawn + pawn_level_off)
                    .map(|v| v as i64)
                    .filter(|&v| (0..=999).contains(&v));
                let asc = read_i32(handle, pawn + pawn_ascension_off)
                    .map(|v| v as i64)
                    .filter(|&v| (0..=99).contains(&v));
                let fraction = read_u64(handle, pawn + pawn_fraction_off).unwrap_or(0);
                let raw_id = if is_plausible_ptr(fraction) {
                    read_u32(handle, fraction + 0x10).unwrap_or(0)
                } else {
                    0
                };
                pawn_rows.push((pawn, raw_id, lvl, asc));
            }

            Some((
                hand_ok,
                button_ok,
                cost_text,
                cost_nullable,
                mana_text,
                interactive,
                spawn_state,
                pawn_rows,
            ))
        })
    }
}

pub fn batch_read_pawn_configs(
    handle_val: usize,
    addrs: &[u64],
    klass_name: &str,
    field_offsets: &[u64],
    wanted_ids: &[u32],
    max_reads: usize,
) -> Vec<(u32, String)> {
    let handle = handle_val as HANDLE;
    let mut klass_names: FxHashMap<u64, Option<String>> = FxHashMap::default();
    let wanted: FxHashSet<u32> = wanted_ids.iter().copied().collect();
    let mut found: FxHashMap<u32, String> = FxHashMap::default();
    let mut reads = 0usize;
    let max_off = field_offsets.iter().copied().max().unwrap_or(0) as usize + 8;
    let mut obj_buf = vec![0u8; std::cmp::min(max_off, 1024)];

    for &addr in addrs {
        if reads >= max_reads || found.len() >= wanted.len() {
            break;
        }
        if !is_plausible_ptr(addr) {
            continue;
        }
        let kptr = read_u64(handle, addr).unwrap_or(0);
        if klass_name_cached(handle, kptr, &mut klass_names) != Some(klass_name) {
            continue;
        }
        let bulk = max_off <= obj_buf.len()
            && unsafe { raw_read(handle, addr, &mut obj_buf[..max_off]) };

        let mut key_str = String::new();
        for &off in field_offsets {
            reads += 1;
            let ptr = if bulk {
                u64_le(&obj_buf, off as usize).unwrap_or(0)
            } else {
                read_u64(handle, addr + off).unwrap_or(0)
            };
            if !is_plausible_ptr(ptr) {
                continue;
            }
            if let Some(text) = read_il2cpp_string_limit(handle_val, ptr, 64) {
                if text.starts_with("pawn_") && text.ends_with("_name") {
                    key_str = text;
                    break;
                }
            }
        }
        if key_str.is_empty() {
            continue;
        }
        for &off in field_offsets {
            if reads >= max_reads {
                break;
            }
            reads += 1;
            let val = if bulk {
                u32_le(&obj_buf, off as usize)
            } else {
                read_u32(handle, addr + off)
            };
            if let Some(v) = val {
                if wanted.contains(&v) {
                    found.insert(v, key_str.clone());
                }
            }
        }
    }

    found.into_iter().collect()
}

// ============================================================================
// 5. DPS / Statistics Batching
// ============================================================================

const COUNT_OFF: u64 = 0x20;
const ENTRIES_OFF: u64 = 0x18;
const ENTRY_ARRAY_LEN_OFF: u64 = 0x18;
const ENTRY_ARRAY_DATA_OFF: u64 = 0x20;
const ENTRY_STRIDE: usize = 0x18;
const FREE_HASH: u32 = 0xFFFF_FFFF;

pub fn batch_read_dict_entries(
    handle_val: usize,
    table: u64,
    limit: usize,
) -> Vec<(usize, u32, i64, u64, u64)> {
    let handle = handle_val as HANDLE;
    if !is_plausible_ptr(table) || limit == 0 {
        return Vec::new();
    }
    let Some(count) = read_u32(handle, table + COUNT_OFF) else {
        return Vec::new();
    };
    let Some(entries) = read_u64(handle, table + ENTRIES_OFF) else {
        return Vec::new();
    };
    if !is_plausible_ptr(entries) || count == 0 {
        return Vec::new();
    }
    let capacity = read_u32(handle, entries + ENTRY_ARRAY_LEN_OFF).unwrap_or(0);
    let mut slots = std::cmp::min(count as usize, limit);
    if capacity > 0 && (capacity as usize) < slots {
        slots = capacity as usize;
    }
    if slots == 0 {
        return Vec::new();
    }

    let mut raw = vec![0u8; slots * ENTRY_STRIDE];
    let got = unsafe { raw_read_partial(handle, entries + ENTRY_ARRAY_DATA_OFF, &mut raw) };
    let actual_slots = if got >= ENTRY_STRIDE {
        got / ENTRY_STRIDE
    } else {
        // Fallback if partial page boundary
        let mut n = 0usize;
        for i in 0..slots {
            if !unsafe {
                raw_read(
                    handle,
                    entries + ENTRY_ARRAY_DATA_OFF + (i * ENTRY_STRIDE) as u64,
                    &mut raw[i * ENTRY_STRIDE..(i + 1) * ENTRY_STRIDE],
                )
            } {
                break;
            }
            n = i + 1;
        }
        n
    };

    let mut out = Vec::with_capacity(actual_slots);
    for i in 0..actual_slots {
        let base = i * ENTRY_STRIDE;
        let hash = u32_le(&raw, base).unwrap_or(FREE_HASH);
        if hash == FREE_HASH {
            continue;
        }
        let key64 = u64_le(&raw, base + 0x08).unwrap_or(0);
        let upper = u32_le(&raw, base + 0x0C).unwrap_or(0);
        let key: i64 = if upper == 0 || upper == 0xFFFF_FFFF {
            i32_le(&raw, base + 0x08).unwrap_or(0) as i64
        } else {
            key64 as i64
        };
        let value = u64_le(&raw, base + 0x10).unwrap_or(0);
        out.push((i, hash, key, value, key64));
    }
    out
}

pub type ModelFieldRaw = (
    String,       // name
    i32,          // offset
    usize,        // size
    bool,         // wide
    bool,         // readable
    u64,          // raw
    Option<i64>,  // int_value
    Option<f64>,  // float_value
    Option<i32>,  // int32_value
    Option<f64>,  // float32_value
    String,       // ptr_class
    String,       // text
);

pub type ModelDumpRaw = (String, u64, String, String, Vec<ModelFieldRaw>);
pub type PawnStatsRowRaw = (i64, u64, i32, i32, i32, Vec<ModelDumpRaw>);

pub fn batch_read_pawn_stats(
    handle_val: usize,
    table: u64,
    limit: usize,
    pawn_name: &str,
    stats_name: &str,
    lvl_name: &str,
    amt_name: &str,
    sum_name: &str,
    include_models: bool,
) -> Vec<PawnStatsRowRaw> {
    let entries = batch_read_dict_entries(handle_val, table, limit);
    if entries.is_empty() {
        return Vec::new();
    }
    let handle = handle_val as HANDLE;
    let mut cache: FxHashMap<u64, (Il2CppKlassInfo, Vec<Il2CppFieldInfo>)> = FxHashMap::default();
    let mut rows = Vec::with_capacity(entries.len());

    let get_class = |c: &mut FxHashMap<u64, (Il2CppKlassInfo, Vec<Il2CppFieldInfo>)>,
                     obj: u64|
     -> Option<Il2CppKlassInfo> {
        if !is_plausible_ptr(obj) {
            return None;
        }
        let kptr = read_u64(handle, obj)?;
        if !is_plausible_ptr(kptr) {
            return None;
        }
        if let Some((info, _)) = c.get(&kptr) {
            return Some(info.clone());
        }
        let info = read_klass_header(handle, kptr)?;
        let fields = read_klass_fields(handle, kptr)
            .map(|(_, f)| f)
            .unwrap_or_default();
        c.insert(kptr, (info.clone(), fields));
        Some(info)
    };

    let find_ci = |fields: &[Il2CppFieldInfo], name: &str| -> Option<i32> {
        if let Some(f) = fields.iter().find(|f| f.name == name) {
            return Some(f.offset);
        }
        fields
            .iter()
            .find(|f| f.name.eq_ignore_ascii_case(name))
            .map(|f| f.offset)
    };

    for (_idx, _hash, key, value, _key64) in entries {
        let Some(klass) = get_class(&mut cache, value) else {
            continue;
        };
        if klass.name != pawn_name {
            continue;
        }
        let pawn_fields = cache
            .get(&klass.address)
            .map(|(_, f)| f.clone())
            .unwrap_or_default();

        let lvl_off = find_ci(&pawn_fields, lvl_name);
        let amt_off = find_ci(&pawn_fields, amt_name);
        let sum_off = find_ci(&pawn_fields, sum_name);

        let max_pawn_off = pawn_fields
            .iter()
            .map(|f| f.offset as usize + 8)
            .max()
            .unwrap_or(0x40);
        let mut pawn_buf = vec![0u8; std::cmp::min(max_pawn_off, 512)];
        let pawn_bulk = max_pawn_off <= pawn_buf.len()
            && unsafe { raw_read(handle, value, &mut pawn_buf[..max_pawn_off]) };

        let read_pawn_i32 = |off_opt: Option<i32>| -> i32 {
            let Some(off) = off_opt else {
                return 0;
            };
            if pawn_bulk {
                i32_le(&pawn_buf, off as usize).unwrap_or(0)
            } else {
                read_i32(handle, value + off as u64).unwrap_or(0)
            }
        };

        let merge_level = read_pawn_i32(lvl_off);
        let merge_amount = read_pawn_i32(amt_off);
        let summon_amount = read_pawn_i32(sum_off);

        let mut models = Vec::new();
        if include_models {
            for (role, m_field_name) in [
                ("damage", "_damageModel"),
                ("critical", "_criticalModel"),
                ("heal", "_healModel"),
            ] {
                let Some(m_off) = find_ci(&pawn_fields, m_field_name) else {
                    continue;
                };
                let ptr = if pawn_bulk {
                    u64_le(&pawn_buf, m_off as usize).unwrap_or(0)
                } else {
                    read_u64(handle, value + m_off as u64).unwrap_or(0)
                };
                let Some(target) = get_class(&mut cache, ptr) else {
                    continue;
                };
                if target.name == pawn_name || target.name == stats_name {
                    continue;
                }
                let mut m_fields = cache
                    .get(&target.address)
                    .map(|(_, f)| f.clone())
                    .unwrap_or_default();
                m_fields.sort_by_key(|f| f.offset);
                let active_fields: Vec<&Il2CppFieldInfo> =
                    m_fields.iter().filter(|f| f.offset >= 0x10).collect();
                if active_fields.is_empty() {
                    models.push((
                        role.to_owned(),
                        ptr,
                        target.name,
                        target.namespace,
                        Vec::new(),
                    ));
                    continue;
                }

                let max_m_off = active_fields
                    .last()
                    .map(|f| f.offset as usize + 8)
                    .unwrap_or(0x20);
                let mut m_buf = vec![0u8; std::cmp::min(max_m_off, 1024)];
                let m_bulk = max_m_off <= m_buf.len()
                    && unsafe { raw_read(handle, ptr, &mut m_buf[..max_m_off]) };

                let mut decoded = Vec::with_capacity(active_fields.len());
                for (fi, f) in active_fields.iter().enumerate() {
                    let span = if fi + 1 < active_fields.len() {
                        active_fields[fi + 1].offset - f.offset
                    } else {
                        8
                    };
                    let size: usize = if span > 0 && span < 8 { 4 } else { 8 };
                    let off_u = f.offset as usize;
                    let mut fallback_raw = [0u8; 8];
                    let f_slice: &[u8] = if m_bulk && off_u + size <= m_buf.len() {
                        &m_buf[off_u..off_u + size]
                    } else {
                        let got = unsafe {
                            raw_read_partial(handle, ptr + f.offset as u64, &mut fallback_raw[..size])
                        };
                        &fallback_raw[..got]
                    };

                    if f_slice.len() < 4 {
                        decoded.push((
                            f.name.clone(),
                            f.offset,
                            size,
                            size >= 8,
                            false,
                            0,
                            None,
                            None,
                            None,
                            None,
                            String::new(),
                            String::new(),
                        ));
                        continue;
                    }

                    let int32_value = i32_le(f_slice, 0).unwrap_or(0);
                    let float32_value = f32_le(f_slice, 0).unwrap_or(0.0) as f64;
                    let wide = size >= 8 && f_slice.len() >= 8;
                    let raw_u64 = if wide {
                        u64_le(f_slice, 0).unwrap_or(0)
                    } else {
                        u32_le(f_slice, 0).unwrap_or(0) as u64
                    };
                    let int64 = if wide { i64_le(f_slice, 0) } else { None };
                    let float64 = if wide { f64_le(f_slice, 0) } else { None };

                    let mut ptr_class = String::new();
                    let mut text = String::new();
                    if wide && is_plausible_ptr(raw_u64) {
                        if let Some(pk) = get_class(&mut cache, raw_u64) {
                            ptr_class = pk.name;
                            if ptr_class == "String" {
                                text = read_il2cpp_string_limit(handle_val, raw_u64, 48)
                                    .unwrap_or_default();
                            }
                        }
                    }

                    decoded.push((
                        f.name.clone(),
                        f.offset,
                        size,
                        wide,
                        true,
                        raw_u64,
                        int64,
                        float64,
                        Some(int32_value),
                        Some(float32_value),
                        ptr_class,
                        text,
                    ));
                }

                models.push((role.to_owned(), ptr, target.name, target.namespace, decoded));
            }
        }

        rows.push((
            key,
            value,
            merge_level,
            merge_amount,
            summon_amount,
            models,
        ));
    }

    rows
}

/// Reads multiple fields from multiple objects (used by `dps.probe_key_sources` & `pawn_ids`).
/// Returns `Vec<Vec<Option<i64>>>` indexed `[field_idx][addr_idx]`.
pub fn batch_read_pawn_fields(
    handle_val: usize,
    addrs: &[u64],
    offsets: &[u64],
    width: usize,
) -> Vec<Vec<Option<i64>>> {
    let handle = handle_val as HANDLE;
    let mut out = vec![vec![None; addrs.len()]; offsets.len()];
    if addrs.is_empty() || offsets.is_empty() {
        return out;
    }
    let max_off = offsets.iter().copied().max().unwrap_or(0) as usize + width;
    let mut buf = vec![0u8; std::cmp::min(max_off, 1024)];

    for (ai, &addr) in addrs.iter().enumerate() {
        if !is_plausible_ptr(addr) {
            continue;
        }
        let bulk = max_off <= buf.len() && unsafe { raw_read(handle, addr, &mut buf[..max_off]) };
        for (fi, &off) in offsets.iter().enumerate() {
            let val = if width == 8 {
                if bulk {
                    u64_le(&buf, off as usize).map(|v| v as i64)
                } else {
                    read_u64(handle, addr + off).map(|v| v as i64)
                }
            } else if bulk {
                i32_le(&buf, off as usize).map(|v| v as i64)
            } else {
                read_i32(handle, addr + off).map(|v| v as i64)
            };
            out[fi][ai] = val;
        }
    }
    out
}

// ============================================================================
// 6. Damage Feed & Enemy Health Batched Sampling + Collection
// ============================================================================

/// Samples `DamageController` / `EnemyController` items in one `py.detach` call.
/// Each item is `(key_addr, obj_addr, ref_off, fallback_label_ptr)`.
/// Returns `(key_addr, text, tick, label_ptr)` for sampled items.
pub fn batch_sample_labels(
    handle_val: usize,
    items: &[(u64, u64, u64, u64)],
    text_off: u64,
    tick_off: Option<u64>,
    native_off: u64,
    go_off: u64,
    active_off: u64,
    shown_only: bool,
    str_limit: usize,
) -> Vec<(u64, String, Option<i32>, u64)> {
    let send_handle = SendHandle(handle_val);
    let sample_one = |&(key_addr, obj_addr, ref_off, fallback_label): &(u64, u64, u64, u64)| -> Option<(u64, String, Option<i32>, u64)> {
        let handle = send_handle.0 as HANDLE;
        if shown_only && !unity_is_shown(handle, obj_addr, native_off, go_off, active_off) {
            return None;
        }
        let label = if ref_off > 0 && is_plausible_ptr(obj_addr) {
            let cur = read_u64(handle, obj_addr + ref_off).unwrap_or(0);
            if cur != 0 { cur } else { fallback_label }
        } else {
            fallback_label
        };
        if !is_plausible_ptr(label) {
            return Some((key_addr, String::new(), None, label));
        }

        let text_obj = read_u64(handle, label + text_off).unwrap_or(0);
        let text = if is_plausible_ptr(text_obj) {
            read_il2cpp_string_limit(send_handle.0, text_obj, str_limit).unwrap_or_default()
        } else {
            String::new()
        };
        let tick = tick_off.and_then(|toff| read_i32(handle, label + toff));
        Some((key_addr, text, tick, label))
    };

    if items.len() >= 64 {
        items.par_iter().filter_map(sample_one).collect()
    } else {
        items.iter().filter_map(sample_one).collect()
    }
}

/// Validates and collects `DamageController` / `EnemyController` candidates in one `py.detach` call.
/// Returns `(obj_addr, label_addr, text_ptr)` deduplicated by `label_addr`.
pub fn batch_collect_label_items(
    handle_val: usize,
    addrs: &[u64],
    ref_off: u64,
    text_off: u64,
    text_klass_name: &str,
    native_off: u64,
    go_off: u64,
    active_off: u64,
    live_only: bool,
) -> Vec<(u64, u64, u64)> {
    let handle = handle_val as HANDLE;
    let mut klass_names: FxHashMap<u64, Option<String>> = FxHashMap::default();
    let mut seen: FxHashSet<u64> = FxHashSet::with_capacity_and_hasher(addrs.len(), Default::default());
    let mut out = Vec::with_capacity(addrs.len());

    for &addr in addrs {
        if !is_plausible_ptr(addr) {
            continue;
        }
        let label = read_u64(handle, addr + ref_off).unwrap_or(0);
        if !is_plausible_ptr(label) || seen.contains(&label) {
            continue;
        }
        let kptr = read_u64(handle, label).unwrap_or(0);
        if klass_name_cached(handle, kptr, &mut klass_names) != Some(text_klass_name) {
            continue;
        }
        if live_only && !unity_is_shown(handle, addr, native_off, go_off, active_off) {
            continue;
        }
        seen.insert(label);
        let text_ptr = read_u64(handle, label + text_off).unwrap_or(0);
        out.push((addr, label, text_ptr));
    }
    out
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;
    use windows_sys::Win32::System::Threading::GetCurrentProcess;

    #[test]
    fn batch_sample_labels_reads_active_only_and_follows_rebind() {
        let handle = unsafe { GetCurrentProcess() } as usize;
        // Build fake System.String "976.3K"
        let text_u16: Vec<u16> = "976.3K".encode_utf16().collect();
        let mut str_buf = vec![0u8; 0x14 + text_u16.len() * 2];
        str_buf[0x10..0x14].copy_from_slice(&(text_u16.len() as i32).to_le_bytes());
        for (i, ch) in text_u16.iter().enumerate() {
            str_buf[0x14 + i * 2..0x14 + i * 2 + 2].copy_from_slice(&ch.to_le_bytes());
        }
        let str_addr = str_buf.as_ptr() as u64;

        let mut lbl_buf = vec![0u8; 0xB0];
        lbl_buf[0x30..0x38].copy_from_slice(&str_addr.to_le_bytes());
        lbl_buf[0xA4..0xA8].copy_from_slice(&42i32.to_le_bytes());
        let lbl_addr = lbl_buf.as_ptr() as u64;

        let mut go_active = vec![0u8; 0x60];
        go_active[0x47] = 1;
        let go_active_addr = go_active.as_ptr() as u64;

        let mut go_inactive = vec![0u8; 0x60];
        go_inactive[0x47] = 0;
        let go_inactive_addr = go_inactive.as_ptr() as u64;

        let mut nat_active = vec![0u8; 0x30];
        nat_active[0x20..0x28].copy_from_slice(&go_active_addr.to_le_bytes());
        let mut nat_inactive = vec![0u8; 0x30];
        nat_inactive[0x20..0x28].copy_from_slice(&go_inactive_addr.to_le_bytes());

        let mut pop_live = vec![0u8; 0x70];
        pop_live[0x10..0x18].copy_from_slice(&(nat_active.as_ptr() as u64).to_le_bytes());
        pop_live[0x58..0x60].copy_from_slice(&lbl_addr.to_le_bytes());
        let pop_live_addr = pop_live.as_ptr() as u64;

        let mut pop_idle = vec![0u8; 0x70];
        pop_idle[0x10..0x18].copy_from_slice(&(nat_inactive.as_ptr() as u64).to_le_bytes());
        pop_idle[0x58..0x60].copy_from_slice(&lbl_addr.to_le_bytes());
        let pop_idle_addr = pop_idle.as_ptr() as u64;

        let sampled = batch_sample_labels(
            handle,
            &[
                (lbl_addr, pop_live_addr, 0x58, 0),
                (lbl_addr + 8, pop_idle_addr, 0x58, 0),
            ],
            0x30,
            Some(0xA4),
            0x10,
            0x20,
            0x47,
            true,
            32,
        );
        assert_eq!(sampled.len(), 1);
        assert_eq!(sampled[0], (lbl_addr, "976.3K".to_string(), Some(42), lbl_addr));

        drop(pop_live);
        drop(pop_idle);
        drop(nat_active);
        drop(nat_inactive);
        drop(go_active);
        drop(go_inactive);
        drop(lbl_buf);
        drop(str_buf);
    }

    #[test]
    fn batch_read_dict_entries_parses_int32_and_long_keys() {
        let handle = unsafe { GetCurrentProcess() } as usize;
        let mut entries_buf = vec![0u8; 0x20 + 3 * ENTRY_STRIDE];
        entries_buf[0x18..0x1C].copy_from_slice(&3u32.to_le_bytes());
        // Slot 0: int32 key -7 -> 0x1111
        entries_buf[0x20..0x24].copy_from_slice(&1u32.to_le_bytes());
        entries_buf[0x24..0x28].copy_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
        entries_buf[0x28..0x30].copy_from_slice(&(-7i64).to_le_bytes());
        entries_buf[0x30..0x38].copy_from_slice(&0x1111u64.to_le_bytes());
        // Slot 1: free
        entries_buf[0x38..0x3C].copy_from_slice(&FREE_HASH.to_le_bytes());
        // Slot 2: 64-bit key 0x1_0000_0009 -> 0x2222
        let big: u64 = 0x1_0000_0009;
        entries_buf[0x50..0x54].copy_from_slice(&2u32.to_le_bytes());
        entries_buf[0x54..0x58].copy_from_slice(&0xFFFF_FFFFu32.to_le_bytes());
        entries_buf[0x58..0x60].copy_from_slice(&big.to_le_bytes());
        entries_buf[0x60..0x68].copy_from_slice(&0x2222u64.to_le_bytes());

        let entries_ptr = entries_buf.as_ptr() as u64;
        let mut dict_hdr = vec![0u8; 0x40];
        dict_hdr[0x18..0x20].copy_from_slice(&entries_ptr.to_le_bytes());
        dict_hdr[0x20..0x24].copy_from_slice(&3u32.to_le_bytes());
        let dict_addr = dict_hdr.as_ptr() as u64;

        let out = batch_read_dict_entries(handle, dict_addr, 16);
        assert_eq!(out.len(), 2);
        assert_eq!(out[0], (0, 1, -7, 0x1111, (-7i64) as u64));
        assert_eq!(out[1], (2, 2, big as i64, 0x2222, big));

        drop(dict_hdr);
        drop(entries_buf);
    }
}
