//! Phase 4: Fast JSON serializer for HybridBridge / lightweight shell snapshots.
//!
//! Walks plain Python objects (`dict`, `list`, `tuple`, `str`, `int`, `float`,
//! `bool`, `None`) and emits JSON equivalent to `json.dumps(obj, ensure_ascii=False)`
//! (or compact separators when requested). Unsupported objects return `None`
//! so the Python caller falls back to the standard library encoder unchanged.

use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};

const MAX_DEPTH: usize = 32;

#[inline]
fn write_escaped_str(out: &mut String, s: &str) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0C}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                const HEX: &[u8; 16] = b"0123456789abcdef";
                let code = c as u32;
                out.push_str("\\u00");
                out.push(HEX[((code >> 4) & 0xF) as usize] as char);
                out.push(HEX[(code & 0xF) as usize] as char);
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn encode_value(
    obj: &Bound<'_, PyAny>,
    out: &mut String,
    compact: bool,
    depth: usize,
) -> Option<()> {
    if depth > MAX_DEPTH {
        return None;
    }
    if obj.is_none() {
        out.push_str("null");
        return Some(());
    }
    if obj.is_instance_of::<PyBool>() {
        let v: bool = obj.extract().ok()?;
        out.push_str(if v { "true" } else { "false" });
        return Some(());
    }
    if let Ok(s) = obj.cast::<PyString>() {
        let text = s.to_str().ok()?;
        write_escaped_str(out, text);
        return Some(());
    }
    if obj.is_instance_of::<PyInt>() {
        let v: i64 = obj.extract().ok()?;
        out.push_str(&v.to_string());
        return Some(());
    }
    if let Ok(f_obj) = obj.cast::<PyFloat>() {
        let v: f64 = f_obj.value();
        if v.is_nan() {
            out.push_str("NaN");
        } else if v.is_infinite() {
            out.push_str(if v > 0.0 { "Infinity" } else { "-Infinity" });
        } else {
            // Python's repr() is the exact shortest round-trip format used by
            // json.dumps (including the trailing ".0" for integral floats).
            let repr = f_obj.repr().ok()?;
            out.push_str(repr.to_str().ok()?);
        }
        return Some(());
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        out.push('{');
        let mut first = true;
        for (k, v) in dict.iter() {
            if !first {
                out.push_str(if compact { "," } else { ", " });
            }
            first = false;
            let key = k.cast::<PyString>().ok()?.to_str().ok()?;
            write_escaped_str(out, key);
            out.push_str(if compact { ":" } else { ": " });
            encode_value(&v, out, compact, depth + 1)?;
        }
        out.push('}');
        return Some(());
    }
    if let Ok(list) = obj.cast::<PyList>() {
        out.push('[');
        let mut first = true;
        for item in list.iter() {
            if !first {
                out.push_str(if compact { "," } else { ", " });
            }
            first = false;
            encode_value(&item, out, compact, depth + 1)?;
        }
        out.push(']');
        return Some(());
    }
    if let Ok(tuple) = obj.cast::<PyTuple>() {
        out.push('[');
        let mut first = true;
        for item in tuple.iter() {
            if !first {
                out.push_str(if compact { "," } else { ", " });
            }
            first = false;
            encode_value(&item, out, compact, depth + 1)?;
        }
        out.push(']');
        return Some(());
    }
    None
}

/// Serializes a plain Python object to a JSON string, or returns `None` when
/// the object graph contains a type this fast path does not cover.
#[pyfunction]
#[pyo3(signature = (obj, compact = false))]
pub fn dumps_json_py(obj: &Bound<'_, PyAny>, compact: bool) -> Option<String> {
    let mut out = String::with_capacity(1024);
    encode_value(obj, &mut out, compact, 0)?;
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escapes_quotes_backslashes_and_controls() {
        let mut out = String::new();
        write_escaped_str(&mut out, "a\"b\\c\n\t\u{0001}Ж");
        assert_eq!(out, "\"a\\\"b\\\\c\\n\\t\\u0001Ж\"");
    }
}
