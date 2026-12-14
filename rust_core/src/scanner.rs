use aho_corasick::{AhoCorasick, AhoCorasickKind, MatchKind};
use rayon::prelude::*;
use rustc_hash::FxHashSet;
use std::cell::RefCell;
use std::ffi::c_void;
use std::sync::atomic::{AtomicUsize, Ordering};

pub const PTR_MIN: u64 = 0x10000;
pub const PTR_MAX: u64 = 0x7FFF_FFFF_FFFF;
pub const SCAN_CHUNK_SIZE: usize = 4 * 1024 * 1024;
const MAX_IDENT_LEN: usize = 64;
const TAIL_PEEK_LEN: usize = 96;

#[inline(always)]
pub fn is_plausible_ptr(ptr: u64) -> bool {
    ptr > PTR_MIN && ptr < PTR_MAX
}

#[inline(always)]
pub fn is_id_char(b: u8) -> bool {
    matches!(
        b,
        b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'_' | b'.' | b'<' | b'>' | b'`' | b'$' | b'[' | b']'
    )
}

#[inline(always)]
pub fn is_printable_ascii(bytes: &[u8]) -> bool {
    !bytes.is_empty() && bytes.len() <= 80 && bytes.iter().all(|&b| (32..127).contains(&b))
}

/// Decodes little-endian UTF-16 bytes (without BOM) into a UTF-8 `String`,
/// replacing unpaired surrogates with U+FFFD exactly like `String::from_utf16_lossy`.
///
/// Fast path: pure ASCII labels ("1303", "Wave 7", "PawnMageCold") are written
/// straight into a pre-sized buffer without building an intermediate `[u16]`
/// copy or running surrogate validation.
pub fn decode_utf16_le_lossy(bytes: &[u8]) -> String {
    let units = bytes.len() / 2;
    if units == 0 {
        return String::new();
    }
    let mut ascii = true;
    for ch in bytes[..units * 2].chunks_exact(2) {
        if ch[1] != 0 || ch[0] >= 0x80 {
            ascii = false;
            break;
        }
    }
    if ascii {
        let mut s = String::with_capacity(units);
        // SAFETY: every byte pushed is < 0x80, so the buffer is valid UTF-8.
        unsafe {
            let v = s.as_mut_vec();
            for ch in bytes[..units * 2].chunks_exact(2) {
                v.push(ch[0]);
            }
        }
        return s;
    }
    let mut out = String::with_capacity(units * 2);
    for decoded in char::decode_utf16(
        bytes[..units * 2]
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]])),
    ) {
        match decoded {
            Ok(c) => out.push(c),
            Err(_) => out.push('\u{FFFD}'),
        }
    }
    out
}

#[inline(always)]
pub fn u64_le(buf: &[u8], off: usize) -> Option<u64> {
    let slice = buf.get(off..off + 8)?;
    Some(u64::from_le_bytes(slice.try_into().ok()?))
}

#[inline(always)]
pub fn u32_le(buf: &[u8], off: usize) -> Option<u32> {
    let slice = buf.get(off..off + 4)?;
    Some(u32::from_le_bytes(slice.try_into().ok()?))
}

#[inline(always)]
pub fn i32_le(buf: &[u8], off: usize) -> Option<i32> {
    let slice = buf.get(off..off + 4)?;
    Some(i32::from_le_bytes(slice.try_into().ok()?))
}

#[inline(always)]
pub fn i64_le(buf: &[u8], off: usize) -> Option<i64> {
    let slice = buf.get(off..off + 8)?;
    Some(i64::from_le_bytes(slice.try_into().ok()?))
}

#[inline(always)]
pub fn f32_le(buf: &[u8], off: usize) -> Option<f32> {
    let slice = buf.get(off..off + 4)?;
    Some(f32::from_le_bytes(slice.try_into().ok()?))
}

#[inline(always)]
pub fn f64_le(buf: &[u8], off: usize) -> Option<f64> {
    let slice = buf.get(off..off + 8)?;
    Some(f64::from_le_bytes(slice.try_into().ok()?))
}

/// Pre-compiled multi-pattern identifier matcher (single-pass, zero-alloc per chunk).
pub struct StringMatcher {
    ac: Option<AhoCorasick>,
    case_insensitive: bool,
    exact_bytes: FxHashSet<Vec<u8>>,
}

impl StringMatcher {
    pub fn new(keywords: &[String], case_insensitive: bool, exact_only: bool) -> Self {
        let mut clean: Vec<String> = Vec::with_capacity(keywords.len());
        let mut seen: FxHashSet<String> = FxHashSet::default();
        let mut exact_bytes: FxHashSet<Vec<u8>> = FxHashSet::default();

        for kw in keywords {
            if kw.is_empty() || kw.len() > MAX_IDENT_LEN {
                continue;
            }
            let bytes = kw.as_bytes();
            if !bytes.iter().all(|&b| is_id_char(b)) {
                continue;
            }
            let dedup_key = if case_insensitive {
                kw.to_ascii_lowercase()
            } else {
                kw.clone()
            };
            if seen.insert(dedup_key) {
                if exact_only {
                    exact_bytes.insert(bytes.to_vec());
                }
                clean.push(kw.clone());
            }
        }

        if clean.is_empty() {
            return Self {
                ac: None,
                case_insensitive,
                exact_bytes,
            };
        }

        // LeftmostLongest ensures that if both "Foo" and "FooBar" are keywords,
        // "FooBar" is matched cleanly while still starting at the leftmost boundary.
        // Prefer DFA for ~5-10x faster throughput on large memory regions.
        let ac = AhoCorasick::builder()
            .kind(Some(AhoCorasickKind::DFA))
            .match_kind(MatchKind::LeftmostLongest)
            .ascii_case_insensitive(case_insensitive)
            .build(&clean)
            .or_else(|_| {
                AhoCorasick::builder()
                    .match_kind(MatchKind::LeftmostLongest)
                    .ascii_case_insensitive(case_insensitive)
                    .build(&clean)
            })
            .ok();

        Self {
            ac,
            case_insensitive,
            exact_bytes,
        }
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.ac.is_none()
    }

    /// Scans `buf` and appends `(base + offset, matched_ident)` to `out`.
    /// Zero chunk-sized allocations: operates directly in-place on `buf`.
    pub fn scan_slice(&self, base: u64, buf: &[u8], out: &mut Vec<(u64, String)>) {
        let Some(ref ac) = self.ac else {
            return;
        };
        if buf.is_empty() {
            return;
        }
        let exact_only = !self.exact_bytes.is_empty() && !self.case_insensitive;
        let mut last_emitted_start: Option<usize> = None;

        for mat in ac.find_iter(buf) {
            let i = mat.start();
            if i > 0 && is_id_char(buf[i - 1]) {
                continue;
            }
            if last_emitted_start == Some(i) {
                continue;
            }

            let tail_end = std::cmp::min(i + TAIL_PEEK_LEN, buf.len());
            let tail = &buf[i..tail_end];
            let null_pos = memchr_nul(tail).unwrap_or(tail.len());
            if null_pos == 0 || null_pos > MAX_IDENT_LEN {
                continue;
            }
            let s_bytes = &tail[..null_pos];
            if exact_only && !self.exact_bytes.contains(s_bytes) {
                continue;
            }
            if !s_bytes.iter().all(|&c| is_id_char(c)) {
                continue;
            }
            // All `is_id_char` bytes are valid 7-bit ASCII / UTF-8.
            if let Ok(s) = std::str::from_utf8(s_bytes) {
                last_emitted_start = Some(i);
                out.push((base + i as u64, s.to_owned()));
            }
        }
    }

    /// Scans `buf` up to `scan_limit` bytes (while allowing identifier tail peeks into the overlap).
    pub fn scan_slice_window(
        &self,
        base: u64,
        buf: &[u8],
        scan_limit: usize,
        out: &mut Vec<(u64, String)>,
    ) {
        let Some(ref ac) = self.ac else {
            return;
        };
        if buf.is_empty() || scan_limit == 0 {
            return;
        }
        let limit = std::cmp::min(scan_limit, buf.len());
        let exact_only = !self.exact_bytes.is_empty() && !self.case_insensitive;
        let mut last_emitted_start: Option<usize> = None;

        for mat in ac.find_iter(buf) {
            let i = mat.start();
            if i >= limit {
                break;
            }
            if i > 0 && is_id_char(buf[i - 1]) {
                continue;
            }
            if last_emitted_start == Some(i) {
                continue;
            }

            let tail_end = std::cmp::min(i + TAIL_PEEK_LEN, buf.len());
            let tail = &buf[i..tail_end];
            let null_pos = memchr_nul(tail).unwrap_or(tail.len());
            if null_pos == 0 || null_pos > MAX_IDENT_LEN {
                continue;
            }
            let s_bytes = &tail[..null_pos];
            if exact_only && !self.exact_bytes.contains(s_bytes) {
                continue;
            }
            if !s_bytes.iter().all(|&c| is_id_char(c)) {
                continue;
            }
            if let Ok(s) = std::str::from_utf8(s_bytes) {
                last_emitted_start = Some(i);
                out.push((base + i as u64, s.to_owned()));
            }
        }
    }
}

#[inline(always)]
fn memchr_nul(haystack: &[u8]) -> Option<usize> {
    haystack.iter().position(|&b| b == 0)
}

/// Pre-compiled pointer matcher shared across Rayon worker threads without cloning.
pub enum PointerMatcher {
    Empty,
    Single(u64),
    Small {
        min: u64,
        max: u64,
        sorted: Vec<u64>,
    },
    Hash {
        min: u64,
        max: u64,
        set: FxHashSet<u64>,
    },
}

impl PointerMatcher {
    pub fn new(targets: &[u64]) -> Self {
        if targets.is_empty() {
            return Self::Empty;
        }
        let mut uniq: Vec<u64> = targets.to_vec();
        uniq.sort_unstable();
        uniq.dedup();
        if uniq.len() == 1 {
            return Self::Single(uniq[0]);
        }
        let min = uniq[0];
        let max = uniq[uniq.len() - 1];
        if uniq.len() <= 16 {
            return Self::Small {
                min,
                max,
                sorted: uniq,
            };
        }
        let mut set = FxHashSet::with_capacity_and_hasher(uniq.len(), Default::default());
        for &v in &uniq {
            set.insert(v);
        }
        Self::Hash { min, max, set }
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        matches!(self, Self::Empty)
    }

    pub fn scan_slice(&self, base: u64, buf: &[u8], out: &mut Vec<(u64, u64)>) {
        let usable = (buf.len() / 8) * 8;
        if usable < 8 {
            return;
        }
        let aligned = &buf[..usable];

        match self {
            Self::Empty => {}
            Self::Single(target) => {
                let t = *target;
                for (idx, chunk) in aligned.chunks_exact(8).enumerate() {
                    let val = u64::from_le_bytes(chunk.try_into().unwrap());
                    if val == t {
                        out.push((base + (idx as u64) * 8, val));
                    }
                }
            }
            Self::Small { min, max, sorted } => {
                let lo = *min;
                let hi = *max;
                for (idx, chunk) in aligned.chunks_exact(8).enumerate() {
                    let val = u64::from_le_bytes(chunk.try_into().unwrap());
                    if val >= lo && val <= hi && sorted.contains(&val) {
                        out.push((base + (idx as u64) * 8, val));
                    }
                }
            }
            Self::Hash { min, max, set } => {
                let lo = *min;
                let hi = *max;
                for (idx, chunk) in aligned.chunks_exact(8).enumerate() {
                    let val = u64::from_le_bytes(chunk.try_into().unwrap());
                    if val >= lo && val <= hi && set.contains(&val) {
                        out.push((base + (idx as u64) * 8, val));
                    }
                }
            }
        }
    }
}

#[cfg(windows)]
pub mod win {
    use super::*;
    use windows_sys::Win32::Foundation::HANDLE;
    use windows_sys::Win32::System::Diagnostics::Debug::ReadProcessMemory;
    use windows_sys::Win32::System::Memory::{
        VirtualQueryEx, MEMORY_BASIC_INFORMATION, MEM_COMMIT, MEM_MAPPED, MEM_PRIVATE,
        PAGE_EXECUTE_READ, PAGE_EXECUTE_READWRITE, PAGE_EXECUTE_WRITECOPY, PAGE_GUARD,
        PAGE_READONLY, PAGE_READWRITE, PAGE_WRITECOPY,
    };

    #[derive(Clone, Copy)]
    pub struct SendHandle(pub usize);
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

    #[derive(Clone, Copy)]
    pub struct MemRegion {
        pub base: u64,
        pub size: usize,
        pub writable: bool,
        pub mem_type: u32,
    }

    thread_local! {
        static SCAN_BUF: RefCell<Vec<u8>> = RefCell::new(Vec::new());
    }

    #[inline(always)]
    pub fn with_scan_buf<R>(size: usize, f: impl FnOnce(&mut [u8]) -> R) -> R {
        SCAN_BUF.with(|cell| {
            let mut buf = cell.borrow_mut();
            if buf.len() < size {
                buf.resize(size, 0);
            }
            f(&mut buf[..size])
        })
    }

    #[inline(always)]
    pub unsafe fn raw_read(handle: HANDLE, addr: u64, buf: &mut [u8]) -> bool {
        if addr == 0 || buf.is_empty() {
            return false;
        }
        let mut read = 0usize;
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
    pub unsafe fn raw_read_partial(handle: HANDLE, addr: u64, buf: &mut [u8]) -> usize {
        if addr == 0 || buf.is_empty() {
            return 0;
        }
        let mut read = 0usize;
        let ok = unsafe {
            ReadProcessMemory(
                handle,
                addr as *const c_void,
                buf.as_mut_ptr() as *mut c_void,
                buf.len(),
                &mut read,
            )
        };
        if ok != 0 {
            read
        } else {
            0
        }
    }

    #[inline(always)]
    pub fn read_u64(handle: HANDLE, addr: u64) -> Option<u64> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 8];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(u64::from_le_bytes(buf))
        } else {
            None
        }
    }

    #[inline(always)]
    pub fn read_u32(handle: HANDLE, addr: u64) -> Option<u32> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 4];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(u32::from_le_bytes(buf))
        } else {
            None
        }
    }

    #[inline(always)]
    pub fn read_i32(handle: HANDLE, addr: u64) -> Option<i32> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 4];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(i32::from_le_bytes(buf))
        } else {
            None
        }
    }

    #[inline(always)]
    pub fn read_u8(handle: HANDLE, addr: u64) -> Option<u8> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 1];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(buf[0])
        } else {
            None
        }
    }

    #[inline(always)]
    pub fn read_f32(handle: HANDLE, addr: u64) -> Option<f32> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 4];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(f32::from_le_bytes(buf))
        } else {
            None
        }
    }

    #[allow(dead_code)]
    #[inline(always)]
    pub fn read_f64(handle: HANDLE, addr: u64) -> Option<f64> {
        if !is_plausible_ptr(addr) {
            return None;
        }
        let mut buf = [0u8; 8];
        if unsafe { raw_read(handle, addr, &mut buf) } {
            Some(f64::from_le_bytes(buf))
        } else {
            None
        }
    }

    /// Reads an ASCII/UTF-8 C string into a stack buffer (zero alloc on fail).
    pub fn read_cstr(handle: HANDLE, addr: u64, limit: usize) -> String {
        if !is_plausible_ptr(addr) || limit == 0 {
            return String::new();
        }
        let mut stack_buf = [0u8; 128];
        let cap = std::cmp::min(limit, stack_buf.len());
        // Read exact or fallback to smaller probe if near page end
        let read = unsafe { raw_read_partial(handle, addr, &mut stack_buf[..cap]) };
        let valid_len = if read > 0 {
            read
        } else {
            // Near a page boundary, a 128-byte read can fail even if a shorter string fits on page.
            let mut got = 0usize;
            for i in 0..cap {
                let mut b = [0u8; 1];
                if !unsafe { raw_read(handle, addr + i as u64, &mut b) } {
                    break;
                }
                stack_buf[i] = b[0];
                got = i + 1;
                if b[0] == 0 {
                    break;
                }
            }
            got
        };
        if valid_len == 0 {
            return String::new();
        }
        let slice = &stack_buf[..valid_len];
        let nul = memchr_nul(slice).unwrap_or(valid_len);
        let raw = &slice[..nul];
        match std::str::from_utf8(raw) {
            Ok(s) => s.to_owned(),
            Err(_) => raw.iter().map(|&b| b as char).collect(),
        }
    }

    /// Reads C string into `out_buf` and returns byte slice without String heap allocation.
    pub fn read_cstr_slice<'a>(handle: HANDLE, addr: u64, out_buf: &'a mut [u8]) -> &'a [u8] {
        if !is_plausible_ptr(addr) || out_buf.is_empty() {
            return &[];
        }
        let read = unsafe { raw_read_partial(handle, addr, out_buf) };
        let valid_len = if read > 0 {
            read
        } else {
            let mut got = 0usize;
            for i in 0..out_buf.len() {
                let mut b = [0u8; 1];
                if !unsafe { raw_read(handle, addr + i as u64, &mut b) } {
                    break;
                }
                out_buf[i] = b[0];
                got = i + 1;
                if b[0] == 0 {
                    break;
                }
            }
            got
        };
        if valid_len == 0 {
            return &[];
        }
        let slice = &out_buf[..valid_len];
        let nul = memchr_nul(slice).unwrap_or(valid_len);
        &slice[..nul]
    }

    /// Reads an il2cpp `System.String` using a stack buffer when length <= 256.
    pub fn read_il2cpp_string_limit(handle_val: usize, str_ptr: u64, limit: usize) -> Option<String> {
        if !is_plausible_ptr(str_ptr) {
            return None;
        }
        let handle = handle_val as HANDLE;
        // Read header (+0x10 len) and up to 64 UTF-16 chars (128 bytes) in ONE syscall!
        // Most game labels ("1303", "Волна 13/25", "976.3K", "1", "PawnMageCold") fit in <= 64 chars.
        let mut inline_buf = [0u8; 4 + 128];
        let got = unsafe { raw_read_partial(handle, str_ptr + 0x10, &mut inline_buf) };
        let len = if got >= 4 {
            i32::from_le_bytes(inline_buf[0..4].try_into().unwrap())
        } else {
            read_i32(handle, str_ptr + 0x10)?
        };
        if len < 0 || (len as usize) > limit {
            return None;
        }
        if len == 0 {
            return Some(String::new());
        }
        let ulen = len as usize;
        let byte_len = ulen * 2;
        if got >= 4 + byte_len {
            return Some(decode_utf16_le_lossy(&inline_buf[4..4 + byte_len]));
        }

        if ulen <= 256 {
            let mut stack_bytes = [0u8; 512];
            if unsafe { raw_read(handle, str_ptr + 0x14, &mut stack_bytes[..byte_len]) } {
                return Some(decode_utf16_le_lossy(&stack_bytes[..byte_len]));
            }
            return None;
        }

        let mut buf = vec![0u8; byte_len];
        if unsafe { raw_read(handle, str_ptr + 0x14, &mut buf) } {
            Some(decode_utf16_le_lossy(&buf))
        } else {
            None
        }
    }

    pub fn read_il2cpp_string(handle_val: usize, str_ptr: u64) -> Option<String> {
        read_il2cpp_string_limit(handle_val, str_ptr, 256)
    }

    /// Reads an il2cpp `System.String` and extracts ASCII digits directly into `i64` with zero heap allocs.
    pub fn read_il2cpp_digits(handle: HANDLE, str_ptr: u64) -> Option<i64> {
        if !is_plausible_ptr(str_ptr) {
            return None;
        }
        // Single RPM read for length + up to 32 UTF-16 chars (68 bytes).
        let mut buf = [0u8; 4 + 64];
        let got = unsafe { raw_read_partial(handle, str_ptr + 0x10, &mut buf) };
        let len = if got >= 4 {
            i32::from_le_bytes(buf[0..4].try_into().unwrap())
        } else {
            read_i32(handle, str_ptr + 0x10)?
        };
        if len <= 0 || len > 128 {
            return None;
        }
        let ulen = len as usize;
        let byte_len = ulen * 2;
        if got >= 4 + byte_len {
            return parse_utf16_digits(&buf[4..4 + byte_len]);
        }
        if ulen <= 128 {
            let mut sbuf = [0u8; 256];
            if unsafe { raw_read(handle, str_ptr + 0x14, &mut sbuf[..byte_len]) } {
                return parse_utf16_digits(&sbuf[..byte_len]);
            }
        }
        None
    }

    #[inline]
    fn parse_utf16_digits(bytes: &[u8]) -> Option<i64> {
        let mut acc: i64 = 0;
        let mut any = false;
        for ch in bytes.chunks_exact(2) {
            let code = u16::from_le_bytes([ch[0], ch[1]]);
            if (b'0' as u16..=b'9' as u16).contains(&code) {
                any = true;
                acc = acc.checked_mul(10)?.checked_add((code - b'0' as u16) as i64)?;
            }
        }
        if any {
            Some(acc)
        } else {
            None
        }
    }

    /// Collects all committed readable memory regions in one `VirtualQueryEx` pass.
    pub fn collect_all_regions(handle: HANDLE) -> Vec<MemRegion> {
        let mut regions = Vec::with_capacity(512);
        let mut addr: u64 = 0;
        let limit: u64 = PTR_MAX;
        let mut mbi: MEMORY_BASIC_INFORMATION = unsafe { std::mem::zeroed() };
        let mbi_size = std::mem::size_of::<MEMORY_BASIC_INFORMATION>();

        while addr < limit {
            let res = unsafe { VirtualQueryEx(handle, addr as *const c_void, &mut mbi, mbi_size) };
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
                if (prot & READABLE) != 0 && !guard && size >= 0x1000 && size <= (1 << 31) {
                    regions.push(MemRegion {
                        base,
                        size,
                        writable: (prot & WRITABLE) != 0,
                        mem_type: mbi.Type,
                    });
                }
            }
            let next = base.saturating_add(size as u64);
            if next <= addr {
                break;
            }
            addr = next;
        }
        regions
    }

    pub fn scan_regions_strings(
        handle_val: usize,
        regions: &[MemRegion],
        matcher: &StringMatcher,
    ) -> Vec<(u64, String)> {
        if matcher.is_empty() || regions.is_empty() {
            return Vec::new();
        }
        let send_handle = SendHandle(handle_val);
        let mut spans: Vec<(u64, usize, usize)> = Vec::with_capacity(regions.len() * 2);

        for r in regions {
            let mut off = 0usize;
            while off < r.size {
                let core_len = std::cmp::min(SCAN_CHUNK_SIZE, r.size - off);
                let peek = std::cmp::min(TAIL_PEEK_LEN, r.size - (off + core_len));
                spans.push((r.base + off as u64, core_len + peek, core_len));
                off += core_len;
            }
        }

        spans
            .par_iter()
            .map(|&(addr, read_len, scan_limit)| {
                with_scan_buf(read_len, |buf| {
                    let read = unsafe { raw_read_partial(send_handle.0 as HANDLE, addr, buf) };
                    let mut local = Vec::new();
                    if read > 0 {
                        matcher.scan_slice_window(addr, &buf[..read], scan_limit, &mut local);
                    }
                    local
                })
            })
            .flatten()
            .collect()
    }

    pub fn scan_process_strings(handle_val: usize, keywords: Vec<String>) -> Vec<(u64, String)> {
        let matcher = StringMatcher::new(&keywords, true, false);
        if matcher.is_empty() {
            return Vec::new();
        }
        let regions = collect_all_regions(handle_val as HANDLE);
        scan_regions_strings(handle_val, &regions, &matcher)
    }

    pub fn scan_regions_pointers(
        handle_val: usize,
        regions: &[MemRegion],
        matcher: &PointerMatcher,
        writable_only: bool,
    ) -> Vec<(u64, u64)> {
        if matcher.is_empty() || regions.is_empty() {
            return Vec::new();
        }
        let send_handle = SendHandle(handle_val);
        let mut spans: Vec<(u64, usize)> = Vec::with_capacity(regions.len() * 2);

        for r in regions {
            if writable_only && !r.writable {
                continue;
            }
            let mut off = 0usize;
            while off < r.size {
                let n = std::cmp::min(SCAN_CHUNK_SIZE, r.size - off);
                spans.push((r.base + off as u64, n));
                off += n;
            }
        }

        spans
            .par_iter()
            .map(|&(addr, size)| {
                with_scan_buf(size, |buf| {
                    let read = unsafe { raw_read_partial(send_handle.0 as HANDLE, addr, buf) };
                    let mut local = Vec::new();
                    if read >= 8 {
                        matcher.scan_slice(addr, &buf[..read], &mut local);
                    }
                    local
                })
            })
            .flatten()
            .collect()
    }

    pub fn scan_process_pointers(
        handle_val: usize,
        targets: Vec<u64>,
        writable_only: bool,
    ) -> Vec<(u64, u64)> {
        let matcher = PointerMatcher::new(&targets);
        if matcher.is_empty() {
            return Vec::new();
        }
        let regions = collect_all_regions(handle_val as HANDLE);
        scan_regions_pointers(handle_val, &regions, &matcher, writable_only)
    }

    /// Scans `MEM_PRIVATE | MEM_MAPPED` readable regions for live managed objects whose
    /// header qword equals `klass_addr` (optionally verifying `monitor == 0` and `addr >= min_addr`).
    pub fn scan_instances(
        handle_val: usize,
        klass_addr: u64,
        limit: usize,
        require_zero_monitor: bool,
        min_addr: u64,
    ) -> Vec<u64> {
        if !is_plausible_ptr(klass_addr) || limit == 0 {
            return Vec::new();
        }
        let regions = collect_all_regions(handle_val as HANDLE);
        let send_handle = SendHandle(handle_val);
        let mut spans: Vec<(u64, usize)> = Vec::with_capacity(regions.len());

        for r in &regions {
            if r.mem_type != MEM_PRIVATE && r.mem_type != MEM_MAPPED {
                continue;
            }
            let mut off = 0usize;
            while off < r.size {
                let n = std::cmp::min(SCAN_CHUNK_SIZE, r.size - off);
                spans.push((r.base + off as u64, n));
                off += n;
            }
        }

        let found_total = AtomicUsize::new(0);
        let mut out: Vec<u64> = spans
            .par_iter()
            .map(|&(addr, size)| {
                if found_total.load(Ordering::Relaxed) >= limit {
                    return Vec::new();
                }
                with_scan_buf(size, |buf| {
                    if found_total.load(Ordering::Relaxed) >= limit {
                        return Vec::new();
                    }
                    let read = unsafe { raw_read_partial(send_handle.0 as HANDLE, addr, buf) };
                    let usable = (read / 8) * 8;
                    if usable < 8 {
                        return Vec::new();
                    }
                    let mut local = Vec::new();
                    let aligned = &buf[..usable];
                    let qwords = usable / 8;

                    if require_zero_monitor {
                        let mut i = 0usize;
                        while i + 1 < qwords {
                            let off = i * 8;
                            let v = u64::from_le_bytes(aligned[off..off + 8].try_into().unwrap());
                            if v == klass_addr {
                                let mon = u64::from_le_bytes(aligned[off + 8..off + 16].try_into().unwrap());
                                let obj_addr = addr + off as u64;
                                if mon == 0 && obj_addr >= min_addr {
                                    local.push(obj_addr);
                                    if found_total.fetch_add(1, Ordering::Relaxed) + 1 >= limit {
                                        break;
                                    }
                                }
                            }
                            i += 1;
                        }
                    } else {
                        for (i, chunk) in aligned.chunks_exact(8).enumerate() {
                            let v = u64::from_le_bytes(chunk.try_into().unwrap());
                            if v == klass_addr {
                                let obj_addr = addr + (i as u64) * 8;
                                if obj_addr >= min_addr {
                                    local.push(obj_addr);
                                    if found_total.fetch_add(1, Ordering::Relaxed) + 1 >= limit {
                                        break;
                                    }
                                }
                            }
                        }
                    }
                    local
                })
            })
            .flatten()
            .collect();

        if out.len() > limit {
            out.truncate(limit);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn utf16_decoder_matches_std_for_ascii_cyrillic_and_surrogates() {
        let cases: Vec<Vec<u16>> = vec![
            "1303".encode_utf16().collect(),
            "Волна 13/25".encode_utf16().collect(),
            "PawnMageCold(Clone)".encode_utf16().collect(),
            "A\u{1F600}B".encode_utf16().collect(),
            vec![0x0041, 0xD800, 0x0042], // lone high surrogate
            vec![0x0041, 0xDC00, 0x0042], // lone low surrogate
            vec![0x00E9, 0x0416, 0x4E2D],
            vec![],
        ];
        for units in cases {
            let mut bytes = Vec::with_capacity(units.len() * 2);
            for u in &units {
                bytes.extend_from_slice(&u.to_le_bytes());
            }
            let expected = String::from_utf16_lossy(&units);
            assert_eq!(decode_utf16_le_lossy(&bytes), expected);
        }
    }

    #[test]
    fn string_matcher_preserves_boundary_and_case_rules() {
        let mut buf = Vec::new();
        buf.extend_from_slice(b"\x00BoardSlotController\x00");
        buf.extend_from_slice(b"PrefixBoardSlotController\x00");
        buf.extend_from_slice(b"gamescreen\x00");
        buf.extend_from_slice(b"PawnController\x00");
        buf.extend_from_slice(b"NotAn!IdPawnController\x00");

        let matcher = StringMatcher::new(
            &[
                "BoardSlotController".to_string(),
                "GameScreen".to_string(),
                "PawnController".to_string(),
                "Slot".to_string(),
            ],
            true,
            false,
        );
        let mut out = Vec::new();
        matcher.scan_slice(0x1000, &buf, &mut out);
        let strs: Vec<&str> = out.iter().map(|(_, s)| s.as_str()).collect();
        assert_eq!(strs, vec!["BoardSlotController", "gamescreen", "PawnController"]);
    }

    #[test]
    fn string_matcher_handles_overlapping_prefix_keywords() {
        let buf = b"\x00abcd\x00\x00abc\x00";
        let matcher = StringMatcher::new(&["b".to_string(), "abc".to_string()], true, false);
        let mut out = Vec::new();
        matcher.scan_slice(0x2000, buf, &mut out);
        assert_eq!(out, vec![(0x2001, "abcd".to_string()), (0x2007, "abc".to_string())]);
    }

    #[test]
    fn pointer_matcher_single_small_and_hash_all_match() {
        let mut buf = vec![0u8; 64];
        let p1: u64 = 0x1234_5678_9ABC;
        let p2: u64 = 0x2234_5678_9ABC;
        buf[8..16].copy_from_slice(&p1.to_le_bytes());
        buf[32..40].copy_from_slice(&p2.to_le_bytes());

        let m_single = PointerMatcher::new(&[p1]);
        let mut hits = Vec::new();
        m_single.scan_slice(0x5000, &buf, &mut hits);
        assert_eq!(hits, vec![(0x5008, p1)]);

        let m_small = PointerMatcher::new(&[p1, p2]);
        hits.clear();
        m_small.scan_slice(0x5000, &buf, &mut hits);
        assert_eq!(hits, vec![(0x5008, p1), (0x5020, p2)]);

        let many: Vec<u64> = (0..100).map(|i| p1 + i * 8).chain(std::iter::once(p2)).collect();
        let m_hash = PointerMatcher::new(&many);
        hits.clear();
        m_hash.scan_slice(0x5000, &buf, &mut hits);
        assert_eq!(hits, vec![(0x5008, p1), (0x5020, p2)]);
    }

    #[cfg(windows)]
    #[test]
    fn win_scanner_finds_self_process_strings_and_pointers() {
        use windows_sys::Win32::System::Threading::GetCurrentProcess;
        let handle = unsafe { GetCurrentProcess() } as usize;
        let sentinel = b"\x00RrCorePhase1UniqueSentinelClass\x00".to_vec();
        let sentinel_addr = (sentinel.as_ptr() as u64) + 1;
        let ptr_holder = Box::new(sentinel_addr);
        let holder_addr = (&*ptr_holder as *const u64) as u64;

        let str_hits = win::scan_process_strings(handle, vec!["RrCorePhase1UniqueSentinelClass".to_string()]);
        assert!(str_hits.iter().any(|(a, s)| *a == sentinel_addr && s == "RrCorePhase1UniqueSentinelClass"));

        let ptr_hits = win::scan_process_pointers(handle, vec![sentinel_addr], true);
        assert!(ptr_hits.iter().any(|(loc, val)| *loc == holder_addr && *val == sentinel_addr));

        // Keep buffers alive until assertions finish
        drop(sentinel);
        drop(ptr_holder);
    }
}
