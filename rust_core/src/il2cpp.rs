use crate::scanner::win::{
    collect_all_regions, raw_read, raw_read_partial, read_cstr, read_cstr_slice, read_i32,
    read_il2cpp_string_limit, read_u64, scan_regions_pointers, scan_regions_strings,
};
use crate::scanner::{
    i32_le, is_plausible_ptr, is_printable_ascii, u64_le, PointerMatcher, StringMatcher,
};
use rustc_hash::{FxHashMap, FxHashSet};
use windows_sys::Win32::Foundation::HANDLE;

pub const CLASS_NAME_OFF: usize = 0x10;
pub const CLASS_NS_OFF: usize = 0x18;
pub const CLASS_BYVAL_OFF: usize = 0x20;
pub const CLASS_PARENT_OFF: usize = 0x58;

pub const FIELD_NAME_OFF: usize = 0x00;
pub const FIELD_TYPE_OFF: usize = 0x08;
pub const FIELD_PARENT_OFF: usize = 0x10;
pub const FIELD_OFFSET_OFF: usize = 0x18;
pub const FIELD_STRIDE: usize = 0x20;

#[allow(dead_code)]
pub const OBJ_KLASS_OFF: u64 = 0x00;
pub const ARRAY_LEN_OFF: u64 = 0x18;
pub const ARRAY_DATA_OFF: u64 = 0x20;

#[derive(Clone, Debug)]
pub struct Il2CppFieldInfo {
    pub name: String,
    pub offset: i32,
    pub type_ptr: u64,
}

#[derive(Clone, Debug)]
pub struct Il2CppKlassInfo {
    pub address: u64,
    pub name: String,
    pub namespace: String,
    pub byval_arg: u64,
    pub parent: u64,
}

#[inline]
pub fn looks_like_class(handle: HANDLE, addr: u64) -> bool {
    if !is_plausible_ptr(addr) {
        return false;
    }
    let Some(name_ptr) = read_u64(handle, addr + CLASS_NAME_OFF as u64) else {
        return false;
    };
    if !is_plausible_ptr(name_ptr) {
        return false;
    }
    let mut buf = [0u8; 96];
    let slice = read_cstr_slice(handle, name_ptr, &mut buf);
    is_printable_ascii(slice)
}

pub fn read_klass_name(handle: HANDLE, klass_addr: u64) -> Option<String> {
    if !is_plausible_ptr(klass_addr) {
        return None;
    }
    let name_ptr = read_u64(handle, klass_addr + CLASS_NAME_OFF as u64)?;
    if !is_plausible_ptr(name_ptr) {
        return None;
    }
    let mut buf = [0u8; 96];
    let slice = read_cstr_slice(handle, name_ptr, &mut buf);
    if !is_printable_ascii(slice) || slice.len() > 64 {
        return None;
    }
    std::str::from_utf8(slice).ok().map(|s| s.to_owned())
}

pub fn read_klass_header(handle: HANDLE, klass_addr: u64) -> Option<Il2CppKlassInfo> {
    if !is_plausible_ptr(klass_addr) {
        return None;
    }
    // Single read of 0x60 bytes covers name (+0x10), namespace (+0x18), byval (+0x20), parent (+0x58).
    let mut hdr = [0u8; 0x60];
    let (name_ptr, ns_ptr, byval_arg, parent) = if unsafe { raw_read(handle, klass_addr, &mut hdr) } {
        (
            u64_le(&hdr, CLASS_NAME_OFF)?,
            u64_le(&hdr, CLASS_NS_OFF)?,
            u64_le(&hdr, CLASS_BYVAL_OFF)?,
            u64_le(&hdr, CLASS_PARENT_OFF)?,
        )
    } else {
        let name_ptr = read_u64(handle, klass_addr + CLASS_NAME_OFF as u64)?;
        let ns_ptr = read_u64(handle, klass_addr + CLASS_NS_OFF as u64).unwrap_or(0);
        let byval_arg = read_u64(handle, klass_addr + CLASS_BYVAL_OFF as u64).unwrap_or(0);
        let parent = read_u64(handle, klass_addr + CLASS_PARENT_OFF as u64).unwrap_or(0);
        (name_ptr, ns_ptr, byval_arg, parent)
    };

    if !is_plausible_ptr(name_ptr) {
        return None;
    }
    let mut name_buf = [0u8; 96];
    let name_slice = read_cstr_slice(handle, name_ptr, &mut name_buf);
    if !is_printable_ascii(name_slice) || name_slice.len() > 64 {
        return None;
    }
    let name = std::str::from_utf8(name_slice).ok()?.to_owned();

    let namespace = if is_plausible_ptr(ns_ptr) {
        let mut ns_buf = [0u8; 96];
        let ns_slice = read_cstr_slice(handle, ns_ptr, &mut ns_buf);
        if !ns_slice.is_empty() && !is_printable_ascii(ns_slice) {
            return None;
        }
        std::str::from_utf8(ns_slice).ok()?.to_owned()
    } else {
        String::new()
    };

    Some(Il2CppKlassInfo {
        address: klass_addr,
        name,
        namespace,
        byval_arg,
        parent,
    })
}

#[allow(dead_code)]
pub fn read_klass_of(handle: HANDLE, obj: u64) -> Option<Il2CppKlassInfo> {
    if !is_plausible_ptr(obj) {
        return None;
    }
    let klass_ptr = read_u64(handle, obj + OBJ_KLASS_OFF)?;
    read_klass_header(handle, klass_ptr)
}

/// Discovers and decodes all fields of `klass_addr` in minimal syscalls.
/// Returns `(member_offset, fields)` where `member_offset` is in `0x40..0x1A0`.
pub fn read_klass_fields(handle: HANDLE, klass_addr: u64) -> Option<(u64, Vec<Il2CppFieldInfo>)> {
    if !is_plausible_ptr(klass_addr) {
        return None;
    }

    const START_OFF: usize = 0x40;
    const END_OFF: usize = 0x1A0;
    const SPAN: usize = END_OFF - START_OFF; // 0x160 = 352 bytes (44 qwords)

    let mut ptrs_buf = [0u8; SPAN];
    let bulk_ok = unsafe { raw_read(handle, klass_addr + START_OFF as u64, &mut ptrs_buf) };

    let mut fname_buf = [0u8; 96];

    for idx in 0..(SPAN / 8) {
        let member_off = START_OFF + idx * 8;
        let arr_ptr = if bulk_ok {
            u64_le(&ptrs_buf, idx * 8).unwrap_or(0)
        } else {
            read_u64(handle, klass_addr + member_off as u64).unwrap_or(0)
        };
        if !is_plausible_ptr(arr_ptr) {
            continue;
        }

        // Validate entry 0: parent == klass_addr and printable field name.
        let mut first = [0u8; FIELD_STRIDE];
        if !unsafe { raw_read(handle, arr_ptr, &mut first) } {
            continue;
        }
        if u64_le(&first, FIELD_PARENT_OFF).unwrap_or(0) != klass_addr {
            continue;
        }
        let name0_ptr = u64_le(&first, FIELD_NAME_OFF).unwrap_or(0);
        if !is_plausible_ptr(name0_ptr) {
            continue;
        }
        let name0_slice = read_cstr_slice(handle, name0_ptr, &mut fname_buf);
        if !is_printable_ascii(name0_slice) {
            continue;
        }

        // Candidate accepted! Bulk-read up to 64 fields at a time (up to 256 total).
        let mut fields = Vec::with_capacity(16);
        let mut bulk_chunk = [0u8; 64 * FIELD_STRIDE];
        let mut i = 0usize;

        while i < 256 {
            let chunk_entries = std::cmp::min(64, 256 - i);
            let chunk_addr = arr_ptr + (i * FIELD_STRIDE) as u64;
            let got = unsafe {
                raw_read_partial(
                    handle,
                    chunk_addr,
                    &mut bulk_chunk[..chunk_entries * FIELD_STRIDE],
                )
            };
            let full_in_chunk = got / FIELD_STRIDE;

            let mut stop = false;
            for j in 0..chunk_entries {
                let entry_slice = if j < full_in_chunk {
                    &bulk_chunk[j * FIELD_STRIDE..(j + 1) * FIELD_STRIDE]
                } else {
                    // Page-boundary fallback: read single 32-byte field entry.
                    let mut single = [0u8; FIELD_STRIDE];
                    if !unsafe {
                        raw_read(handle, arr_ptr + ((i + j) * FIELD_STRIDE) as u64, &mut single)
                    } {
                        stop = true;
                        break;
                    }
                    // Parse inline below using `single`
                    let name_ptr = u64_le(&single, FIELD_NAME_OFF).unwrap_or(0);
                    if name_ptr == 0 {
                        stop = true;
                        break;
                    }
                    let ns = read_cstr_slice(handle, name_ptr, &mut fname_buf);
                    if !is_printable_ascii(ns) {
                        stop = true;
                        break;
                    }
                    if (i + j) > 0 && u64_le(&single, FIELD_PARENT_OFF).unwrap_or(0) != klass_addr {
                        stop = true;
                        break;
                    }
                    let off = i32_le(&single, FIELD_OFFSET_OFF).unwrap_or(-1);
                    if off < 0 || off > 0x4000 {
                        stop = true;
                        break;
                    }
                    let type_ptr = u64_le(&single, FIELD_TYPE_OFF).unwrap_or(0);
                    if let Ok(fname) = std::str::from_utf8(ns) {
                        fields.push(Il2CppFieldInfo {
                            name: fname.to_owned(),
                            offset: off,
                            type_ptr,
                        });
                    } else {
                        stop = true;
                        break;
                    }
                    continue;
                };

                let name_ptr = u64_le(entry_slice, FIELD_NAME_OFF).unwrap_or(0);
                if name_ptr == 0 {
                    stop = true;
                    break;
                }
                let ns = read_cstr_slice(handle, name_ptr, &mut fname_buf);
                if !is_printable_ascii(ns) {
                    stop = true;
                    break;
                }
                if (i + j) > 0 && u64_le(entry_slice, FIELD_PARENT_OFF).unwrap_or(0) != klass_addr {
                    stop = true;
                    break;
                }
                let off = i32_le(entry_slice, FIELD_OFFSET_OFF).unwrap_or(-1);
                if off < 0 || off > 0x4000 {
                    stop = true;
                    break;
                }
                let type_ptr = u64_le(entry_slice, FIELD_TYPE_OFF).unwrap_or(0);
                if let Ok(fname) = std::str::from_utf8(ns) {
                    fields.push(Il2CppFieldInfo {
                        name: fname.to_owned(),
                        offset: off,
                        type_ptr,
                    });
                } else {
                    stop = true;
                    break;
                }
            }

            if stop {
                break;
            }
            i += chunk_entries;
        }

        if !fields.is_empty() {
            return Some((member_off as u64, fields));
        }
    }

    None
}

/// Returns own + inherited fields (parent chain max depth 12), memoized per `klass_addr`.
pub fn all_fields_cached(
    handle: HANDLE,
    klass_addr: u64,
    cache: &mut FxHashMap<u64, (Il2CppKlassInfo, Vec<Il2CppFieldInfo>)>,
) -> Vec<Il2CppFieldInfo> {
    let mut out = Vec::new();
    let mut seen: FxHashSet<u64> = FxHashSet::default();
    let mut cur = klass_addr;

    while is_plausible_ptr(cur) && !seen.contains(&cur) && seen.len() < 12 {
        seen.insert(cur);
        if !cache.contains_key(&cur) {
            let Some(info) = read_klass_header(handle, cur) else {
                break;
            };
            let fields = read_klass_fields(handle, cur).map(|(_, f)| f).unwrap_or_default();
            if fields.is_empty() && cur != klass_addr {
                break;
            }
            cache.insert(cur, (info, fields));
        }
        if let Some((info, fields)) = cache.get(&cur) {
            out.extend(fields.iter().cloned());
            cur = info.parent;
        } else {
            break;
        }
    }
    out
}

pub fn read_field_string_smart(handle: HANDLE, obj: u64, offset: u64, limit: usize) -> String {
    if !is_plausible_ptr(obj) {
        return String::new();
    }
    let Some(ptr) = read_u64(handle, obj + offset) else {
        return String::new();
    };
    if !is_plausible_ptr(ptr) {
        return String::new();
    }
    let header_klass = read_u64(handle, ptr).unwrap_or(0);
    if looks_like_class(handle, header_klass) {
        read_il2cpp_string_limit(handle as usize, ptr, limit).unwrap_or_default()
    } else {
        read_cstr(handle, ptr, 64)
    }
}

pub fn read_array(handle: HANDLE, arr_addr: u64, max_len: usize) -> Option<Vec<u64>> {
    if !is_plausible_ptr(arr_addr) {
        return None;
    }
    let len = read_i32(handle, arr_addr + ARRAY_LEN_OFF)?;
    if len <= 0 || (len as usize) > max_len {
        return Some(Vec::new());
    }
    let n = len as usize;
    let mut raw = vec![0u8; n * 8];
    if !unsafe { raw_read(handle, arr_addr + ARRAY_DATA_OFF, &mut raw) } {
        return None;
    }
    let mut out = Vec::with_capacity(n);
    for chunk in raw.chunks_exact(8) {
        out.push(u64::from_le_bytes(chunk.try_into().unwrap()));
    }
    Some(out)
}

pub type ResolvedExactClass = (
    String,
    Option<String>,
    Il2CppKlassInfo,
    u64,
    Vec<Il2CppFieldInfo>,
);

/// Full Rust replacement for `Il2Cpp.find_exact_many` / `find_class`:
/// 1) Collects readable regions once;
/// 2) Single-pass case-sensitive exact Aho-Corasick scan;
/// 3) Writable pointer scan -> klass header + bulk fields validation;
/// 4) Read-only pointer fallback only for pairs still unresolved.
pub fn find_classes_exact(
    handle_val: usize,
    wanted: &[(String, Option<String>)],
) -> Vec<ResolvedExactClass> {
    if wanted.is_empty() {
        return Vec::new();
    }
    let handle = handle_val as HANDLE;
    let names: Vec<String> = wanted.iter().map(|(n, _)| n.clone()).collect();
    let matcher = StringMatcher::new(&names, false, true);
    if matcher.is_empty() {
        return Vec::new();
    }

    let regions = collect_all_regions(handle);
    let str_hits = scan_regions_strings(handle_val, &regions, &matcher);
    if str_hits.is_empty() {
        return Vec::new();
    }

    let mut str_map: FxHashMap<u64, String> =
        FxHashMap::with_capacity_and_hasher(str_hits.len(), Default::default());
    let mut targets: Vec<u64> = Vec::with_capacity(str_hits.len());
    for (addr, s) in str_hits {
        if str_map.insert(addr, s).is_none() {
            targets.push(addr);
        }
    }

    let ptr_matcher = PointerMatcher::new(&targets);
    let mut remaining: Vec<usize> = (0..wanted.len()).collect();
    let mut out: Vec<ResolvedExactClass> = Vec::with_capacity(wanted.len());
    let mut field_cache: FxHashMap<u64, (u64, Vec<Il2CppFieldInfo>)> = FxHashMap::default();

    for writable_only in [true, false] {
        if remaining.is_empty() {
            break;
        }
        let ptr_hits = scan_regions_pointers(handle_val, &regions, &ptr_matcher, writable_only);
        for (loc, name_ptr) in ptr_hits {
            if remaining.is_empty() {
                break;
            }
            let Some(expected_name) = str_map.get(&name_ptr) else {
                continue;
            };
            if !remaining.iter().any(|&idx| &wanted[idx].0 == expected_name) {
                continue;
            }
            let klass_addr = loc.saturating_sub(CLASS_NAME_OFF as u64);
            let Some(klass) = read_klass_header(handle, klass_addr) else {
                continue;
            };
            if &klass.name != expected_name {
                continue;
            }
            let matches_any = remaining.iter().any(|&idx| {
                wanted[idx].0 == klass.name
                    && wanted[idx]
                        .1
                        .as_deref()
                        .map_or(true, |ns| ns == klass.namespace)
            });
            if !matches_any {
                continue;
            }

            let (member_off, fields) = if let Some(cached) = field_cache.get(&klass.address) {
                cached.clone()
            } else {
                let res = read_klass_fields(handle, klass.address).unwrap_or((0, Vec::new()));
                field_cache.insert(klass.address, res.clone());
                res
            };

            if fields.is_empty() && klass.byval_arg != klass.address {
                continue;
            }

            let mut next_remaining = Vec::with_capacity(remaining.len());
            for idx in remaining {
                let (ref req_name, ref req_ns) = wanted[idx];
                if req_name == &klass.name
                    && req_ns.as_deref().map_or(true, |ns| ns == klass.namespace)
                {
                    out.push((
                        req_name.clone(),
                        req_ns.clone(),
                        klass.clone(),
                        member_off,
                        fields.clone(),
                    ));
                } else {
                    next_remaining.push(idx);
                }
            }
            remaining = next_remaining;
        }
    }

    out
}

/// Full Rust replacement for `Il2Cpp.find_classes(keywords, limit)`.
pub fn find_classes_by_keywords(
    handle_val: usize,
    keywords: &[String],
    limit: usize,
) -> Vec<(Il2CppKlassInfo, u64, Vec<Il2CppFieldInfo>)> {
    if keywords.is_empty() || limit == 0 {
        return Vec::new();
    }
    let handle = handle_val as HANDLE;
    let kw_low: Vec<String> = keywords.iter().map(|k| k.to_ascii_lowercase()).collect();
    let matcher = StringMatcher::new(keywords, true, false);
    if matcher.is_empty() {
        return Vec::new();
    }

    let regions = collect_all_regions(handle);
    let str_hits = scan_regions_strings(handle_val, &regions, &matcher);
    if str_hits.is_empty() {
        return Vec::new();
    }

    let mut str_map: FxHashMap<u64, String> =
        FxHashMap::with_capacity_and_hasher(str_hits.len(), Default::default());
    let mut targets: Vec<u64> = Vec::with_capacity(str_hits.len());
    for (addr, s) in str_hits {
        if str_map.insert(addr, s).is_none() {
            targets.push(addr);
        }
    }

    let ptr_matcher = PointerMatcher::new(&targets);
    let ptr_hits = scan_regions_pointers(handle_val, &regions, &ptr_matcher, true);

    let mut out_map: FxHashMap<u64, (Il2CppKlassInfo, u64, Vec<Il2CppFieldInfo>)> =
        FxHashMap::default();
    for (loc, name_ptr) in ptr_hits {
        if out_map.len() >= limit {
            break;
        }
        let Some(expected_name) = str_map.get(&name_ptr) else {
            continue;
        };
        let klass_addr = loc.saturating_sub(CLASS_NAME_OFF as u64);
        if out_map.contains_key(&klass_addr) {
            continue;
        }
        let Some(klass) = read_klass_header(handle, klass_addr) else {
            continue;
        };
        if &klass.name != expected_name {
            continue;
        }
        let k_low = klass.name.to_ascii_lowercase();
        if !kw_low.iter().any(|w| k_low.contains(w)) {
            continue;
        }
        let Some((member_off, fields)) = read_klass_fields(handle, klass.address) else {
            continue;
        };
        if fields.is_empty() {
            continue;
        }
        out_map.insert(klass.address, (klass, member_off, fields));
    }

    let mut out: Vec<_> = out_map.into_values().collect();
    out.sort_by(|a, b| {
        a.0.name
            .to_ascii_lowercase()
            .cmp(&b.0.name.to_ascii_lowercase())
    });
    out
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;
    use windows_sys::Win32::System::Threading::GetCurrentProcess;

    #[repr(C)]
    struct TestField {
        name: u64,
        type_ptr: u64,
        parent: u64,
        offset: i32,
        pad: i32,
    }

    #[test]
    fn find_classes_exact_resolves_in_process_class_and_fields() {
        let handle = unsafe { GetCurrentProcess() } as usize;
        let cname = b"\x00RrCoreTestExactClass\x00".to_vec();
        let ns = b"\x00RrCore.Test\x00".to_vec();
        let f1_name = b"\x00_alpha\x00".to_vec();
        let f2_name = b"\x00_beta\x00".to_vec();

        let mut klass_buf = vec![0u8; 0x200];
        let klass_addr = klass_buf.as_mut_ptr() as u64;

        let fields_arr = vec![
            TestField {
                name: f1_name.as_ptr() as u64 + 1,
                type_ptr: 0x1111,
                parent: klass_addr,
                offset: 0x20,
                pad: 0,
            },
            TestField {
                name: f2_name.as_ptr() as u64 + 1,
                type_ptr: 0x2222,
                parent: klass_addr,
                offset: 0x28,
                pad: 0,
            },
        ];

        let cname_ptr = cname.as_ptr() as u64 + 1;
        let ns_ptr = ns.as_ptr() as u64 + 1;
        let arr_ptr = fields_arr.as_ptr() as u64;

        klass_buf[CLASS_NAME_OFF..CLASS_NAME_OFF + 8].copy_from_slice(&cname_ptr.to_le_bytes());
        klass_buf[CLASS_NS_OFF..CLASS_NS_OFF + 8].copy_from_slice(&ns_ptr.to_le_bytes());
        klass_buf[0x80..0x88].copy_from_slice(&arr_ptr.to_le_bytes());

        let found = find_classes_exact(
            handle,
            &[("RrCoreTestExactClass".to_string(), Some("RrCore.Test".to_string()))],
        );
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].2.address, klass_addr);
        assert_eq!(found[0].2.name, "RrCoreTestExactClass");
        assert_eq!(found[0].3, 0x80);
        assert_eq!(found[0].4.len(), 2);
        assert_eq!(found[0].4[0].name, "_alpha");
        assert_eq!(found[0].4[0].offset, 0x20);
        assert_eq!(found[0].4[1].name, "_beta");
        assert_eq!(found[0].4[1].offset, 0x28);

        drop(fields_arr);
        drop(klass_buf);
        drop(f1_name);
        drop(f2_name);
        drop(ns);
        drop(cname);
    }
}
