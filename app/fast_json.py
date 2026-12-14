"""Fast JSON serialization for UI snapshots.

Uses the Rust `rr_core.dumps_json_py` walker when available (byte-identical to
`json.dumps(..., ensure_ascii=False)` for the plain dict/list/str/int/float/
bool/None snapshot graphs) and falls back to the standard library encoder for
anything the fast path does not cover.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import rr_core as _rr_core
except ImportError:
    try:
        from memory import rr_core as _rr_core  # type: ignore[no-redef]
    except ImportError:
        _rr_core = None  # type: ignore[assignment]

_HAS_FAST_JSON = bool(_rr_core is not None and hasattr(_rr_core, "dumps_json_py"))


def dumps_json(payload: Any, *, compact: bool = False) -> str:
    """Serialize `payload` to a JSON string with ``ensure_ascii=False``."""
    if _HAS_FAST_JSON:
        try:
            out = _rr_core.dumps_json_py(payload, compact)
            if out is not None:
                return out
        except Exception:
            pass
    if compact:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(payload, ensure_ascii=False)
