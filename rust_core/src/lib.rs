use pyo3::prelude::*;
use rayon::prelude::*;
use std::collections::HashSet;
use std::ffi::c_void;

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
        const CHUNK_SIZE: usize = 4 * 1024 * 1024; // 4MB chunks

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
fn scan_process_strings_py(handle: usize, keywords: Vec<String>) -> Vec<(u64, String)> {
    #[cfg(windows)]
    {
        win_scanner::scan_process_strings(handle, keywords)
    }
    #[cfg(not(windows))]
    {
        Vec::new()
    }
}

#[pyfunction]
fn scan_process_pointers_py(handle: usize, targets: Vec<u64>, writable_only: bool) -> Vec<(u64, u64)> {
    #[cfg(windows)]
    {
        win_scanner::scan_process_pointers(handle, targets, writable_only)
    }
    #[cfg(not(windows))]
    {
        Vec::new()
    }
}

#[pymodule]
fn rr_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scan_buffer_strings, m)?)?;
    m.add_function(wrap_pyfunction!(scan_buffer_pointers, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_strings_py, m)?)?;
    m.add_function(wrap_pyfunction!(scan_process_pointers_py, m)?)?;
    Ok(())
}
