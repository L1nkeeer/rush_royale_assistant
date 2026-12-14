"""Runtime il2cpp reflection for `WinRR.exe`, from outside the process.

Why not Il2CppDumper: field offsets and class layouts move every game patch, and
re-running a dumper + hand-editing offsets is exactly the chore we're removing.

What is stable in il2cpp (all Unity 2019+ x64 builds):

    Il2CppClass            name @ +0x10, namespaze @ +0x18, byval_arg @ +0x20
    Il2CppField            name @ +0x00, type @ +0x08, parent @ +0x10, offset @ +0x18
    Il2CppObject           klass @ +0x00, monitor @ +0x08
    Il2CppArray            max_length @ +0x18, elements @ +0x20 (SZARRAY)

The *position* of `fields`/`static_fields` inside Il2CppClass differs between
Unity versions, so it is discovered instead of hardcoded: a candidate array is
accepted only when its first Il2CppField says `parent == klass`.

Phase 4: the heap sweeps and reflection table walks live exclusively in the
Rust `rr_core` extension (`scanner.rs` / `il2cpp.rs`).  The old pure-Python
fallback scanners were unreachable with the shipped `rr_core.pyd` and have been
removed; single-pointer reads (`class_of`, `read_field_*`, `array`) stay here.
"""

from __future__ import annotations

import struct
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from memory.winmem import Process, proc_handle

try:
    import rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _HAVE_RR_CORE = False

CLASS_NAME_OFF = 0x10
CLASS_NS_OFF = 0x18
CLASS_BYVAL_OFF = 0x20

FIELD_NAME_OFF = 0x00
FIELD_TYPE_OFF = 0x08
FIELD_PARENT_OFF = 0x10
FIELD_OFFSET_OFF = 0x18

OBJ_KLASS_OFF = 0x00
ARRAY_LEN_OFF = 0x18
ARRAY_DATA_OFF = 0x20


@dataclass(frozen=True)
class Field:
    name: str
    offset: int
    type_ptr: int

    def __repr__(self) -> str:
        return f"{self.name} @0x{self.offset:X}"


@dataclass(frozen=True)
class Klass:
    address: int
    name: str
    namespace: str

    def __repr__(self) -> str:
        ns = f"{self.namespace}." if self.namespace else ""
        return f"{ns}{self.name} @0x{self.address:X}"


def _printable(s: str) -> bool:
    if not s:
        return False
    if len(s) > 80:
        return False
    return all(32 <= ord(c) < 127 for c in s)


class Il2Cpp:
    _ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.<>`$[]")

    def __init__(self, proc: Process):
        if not _HAVE_RR_CORE:
            raise RuntimeError("rr_core native extension is required for il2cpp reflection")
        self.p = proc
        self._klass_cache: Dict[str, Optional[Klass]] = {}
        self._fields_cache: Dict[int, List[Field]] = {}
        self._fields_miss: Dict[int, float] = {}
        self._fields_member: Dict[int, int] = {}
        # One sweep at a time.  The board, signals, hand and damage threads
        # share this object; letting two 8 GB passes run together doubled a
        # 10 s scan into 20 s and starved the 20 Hz board loop.  Re-entrant
        # because find_class() composes the two primitives below.
        self._sweep_lock = threading.RLock()

    # ------------------------------------------------------------------
    # low-level Rust bridge helpers
    # ------------------------------------------------------------------
    def _handle(self) -> int:
        return proc_handle(self.p) if self.p is not None else 0

    def _scan_name_strings(self, keywords: Sequence[str]) -> Dict[int, str]:
        """`{address: string}` for identifier-looking strings containing a keyword."""
        handle_val = self._handle()
        if not handle_val:
            return {}
        try:
            with self._sweep_lock:
                return dict(rr_core.scan_process_strings_py(handle_val, list(keywords)))
        except Exception:
            return {}

    def _pointer_hits(self, targets, *, writable: bool = True) -> List[Tuple[int, int]]:
        """(location, value) for every qword equal to one of `targets`."""
        if len(targets) == 0:
            return []
        handle_val = self._handle()
        if not handle_val:
            return []
        try:
            tgt_list = [int(t) for t in targets]
            with self._sweep_lock:
                return rr_core.scan_process_pointers_py(handle_val, tgt_list, writable)
        except Exception:
            return []

    def _read_klass(self, addr: int) -> Optional[Klass]:
        handle_val = self._handle()
        if not handle_val:
            return None
        try:
            res = rr_core.read_il2cpp_klass_py(handle_val, int(addr))
            return Klass(res[0], res[1], res[2]) if res is not None else None
        except Exception:
            return None

    def _cache_rust_fields(self, klass_addr: int, member_off: int, raw_fields) -> List[Field]:
        fields = [Field(str(fn), int(foff), int(ft)) for fn, foff, ft in raw_fields]
        if fields:
            self._fields_cache[klass_addr] = fields
            self._fields_miss.pop(klass_addr, None)
            if member_off:
                self._fields_member[klass_addr] = int(member_off)
        return fields

    # ------------------------------------------------------------------
    # class lookup
    # ------------------------------------------------------------------
    def find_class(self, name: str, namespace: Optional[str] = None) -> Optional[Klass]:
        key = f"{namespace or ''}.{name}"
        if key in self._klass_cache:
            return self._klass_cache[key]
        handle_val = self._handle()
        found: Optional[Klass] = None
        if handle_val:
            try:
                with self._sweep_lock:
                    rows = rr_core.find_il2cpp_classes_exact_py(handle_val, [(name, namespace)])
                if rows:
                    _rn, _rns, addr, kname, kns, moff, raw_fields = rows[0]
                    found = Klass(int(addr), kname, kns)
                    self._cache_rust_fields(int(addr), int(moff), raw_fields)
            except Exception:
                found = None
        self._klass_cache[key] = found
        return found

    def find_exact_many(
        self, wanted: Sequence[Tuple[str, Optional[str]]]
    ) -> Dict[Tuple[str, Optional[str]], Optional[Klass]]:
        """Resolve several exact class names with a single heap pass.

        `find_class` walks the whole address space for every name; the board
        reader needs two classes at connect time, so they are resolved together.
        """
        result: Dict[Tuple[str, Optional[str]], Optional[Klass]] = {}
        pending = []
        for name, ns in wanted:
            key = f"{ns or ''}.{name}"
            if key in self._klass_cache:
                result[(name, ns)] = self._klass_cache[key]
            else:
                pending.append((name, ns))
        if not pending:
            return result

        resolved_map: Dict[Tuple[str, Optional[str]], Klass] = {}
        handle_val = self._handle()
        if handle_val:
            try:
                with self._sweep_lock:
                    rows = rr_core.find_il2cpp_classes_exact_py(
                        handle_val, [(str(n), ns) for n, ns in pending]
                    )
                for rn, rns, addr, kname, kns, moff, raw_fields in rows:
                    k = Klass(int(addr), kname, kns)
                    self._cache_rust_fields(int(addr), int(moff), raw_fields)
                    resolved_map[(rn, rns)] = k
            except Exception:
                resolved_map = {}

        for pair in pending:
            name, ns = pair
            klass = resolved_map.get(pair)
            self._klass_cache[f"{ns or ''}.{name}"] = klass
            result[pair] = klass
        return result

    def find_classes(self, keywords: Sequence[str], limit: int = 400) -> List[Klass]:
        """Every il2cpp class whose name contains one of `keywords`."""
        handle_val = self._handle()
        if not handle_val:
            return []
        try:
            with self._sweep_lock:
                rows = rr_core.find_il2cpp_classes_py(handle_val, list(keywords), int(limit))
        except Exception:
            return []
        out: List[Klass] = []
        for addr, kname, kns, moff, raw_fields in rows:
            k = Klass(int(addr), kname, kns)
            self._cache_rust_fields(int(addr), int(moff), raw_fields)
            out.append(k)
        return out

    # ------------------------------------------------------------------
    # fields
    # ------------------------------------------------------------------
    def fields(self, klass: Klass) -> List[Field]:
        if klass.address in self._fields_cache:
            return self._fields_cache[klass.address]
        # A miss is not a fact about the class: the read may land while the game
        # is still starting or the metadata is paged out.  Caching an empty list
        # forever made that class permanently fieldless, so a miss is retried
        # after a short pause instead.
        missed_at = self._fields_miss.get(klass.address)
        if missed_at is not None and (time.monotonic() - missed_at) < 2.0:
            return []

        handle_val = self._handle()
        fields: List[Field] = []
        if handle_val:
            try:
                res = rr_core.read_il2cpp_fields_py(handle_val, int(klass.address))
                if res is not None:
                    moff, raw_fields = res
                    fields = self._cache_rust_fields(klass.address, int(moff), raw_fields)
            except Exception:
                fields = []
        if fields:
            return fields
        self._fields_miss[klass.address] = time.monotonic()
        return []

    def field(self, klass: Klass, name: str) -> Optional[Field]:
        low = name.lower()
        for f in self.fields(klass):
            if f.name.lower() == low:
                return f
        return None

    def parent_of(self, klass: Klass) -> Optional[Klass]:
        ptr = self.p.u64(klass.address + 0x58)
        if not ptr:
            return None
        k = self._read_klass(ptr)
        return k if k and self.fields(k) else None

    def all_fields(self, klass: Klass, max_depth: int = 12) -> List[Tuple[Klass, Field]]:
        """Own fields plus every base class, so derived controllers expose the
        model references their parents declare."""
        out: List[Tuple[Klass, Field]] = []
        seen = set()
        k: Optional[Klass] = klass
        while k and k.address not in seen and len(seen) < max_depth:
            seen.add(k.address)
            out.extend((k, f) for f in self.fields(k))
            k = self.parent_of(k)
        return out

    # ------------------------------------------------------------------
    # objects
    # ------------------------------------------------------------------
    def instances(self, klass: Klass, limit: int = 256) -> List[int]:
        """Addresses of live objects whose header points at `klass`.

        The sweep stops as soon as `limit * 8` candidates are collected: reading
        the whole private heap at vision rate is what makes a naive
        implementation cost seconds per frame.
        """
        handle_val = self._handle()
        if not handle_val:
            return []
        try:
            with self._sweep_lock:
                return rr_core.scan_instances_py(
                    handle_val, int(klass.address), max(1, int(limit)) * 8, False, 0
                )
        except Exception:
            return []

    def class_of(self, obj: int) -> Optional[Klass]:
        klass_ptr = self.p.u64(obj + OBJ_KLASS_OFF)
        if not klass_ptr:
            return None
        name = self.p.cstr(self.p.u64(klass_ptr + CLASS_NAME_OFF) or 0)
        if not _printable(name):
            return None
        ns = self.p.cstr(self.p.u64(klass_ptr + CLASS_NS_OFF) or 0)
        return Klass(klass_ptr, name, ns)

    def looks_like_class(self, addr: int) -> bool:
        if not addr:
            return False
        name = self.p.cstr(self.p.u64(addr + CLASS_NAME_OFF) or 0)
        return _printable(name)

    def read_string(self, addr: int, limit: int = 128) -> str:
        """il2cpp System.String: length @ +0x10, UTF-16 chars @ +0x14."""
        if not addr:
            return ""
        handle_val = self._handle()
        if not handle_val:
            return ""
        try:
            s = rr_core.read_il2cpp_string_py(handle_val, addr)
            if s is not None:
                return "" if len(s) > limit else s
        except Exception:
            pass
        return ""

    def read_field_int(self, obj: int, f: Field) -> Optional[int]:
        raw = self.p.read(obj + f.offset, 4)
        if len(raw) != 4:
            return None
        return int.from_bytes(raw, "little", signed=True)

    def read_field_ptr(self, obj: int, f: Field) -> Optional[int]:
        return self.p.u64(obj + f.offset)

    def read_field_string(self, obj: int, f: Field) -> str:
        ptr = self.read_field_ptr(obj, f)
        if not ptr:
            return ""
        # a managed string is an object, not a char*: header first
        if self.looks_like_class(self.p.u64(ptr) or 0):
            return self.read_string(ptr)
        return self.p.cstr(ptr, 64)

    # ------------------------------------------------------------------
    # arrays
    # ------------------------------------------------------------------
    def array(self, addr: int) -> List[int]:
        """Elements of an il2cpp SZARRAY of references."""
        if not addr:
            return []
        n = self.p.i32(addr + ARRAY_LEN_OFF)
        if not n or n < 0 or n > 4096:
            return []
        raw = self.p.read(addr + ARRAY_DATA_OFF, n * 8)
        if len(raw) < n * 8:
            return []
        return list(struct.unpack(f"<{n}Q", raw))

    def array_len(self, addr: int) -> int:
        if not addr:
            return 0
        n = self.p.i32(addr + ARRAY_LEN_OFF)
        return n if n and 0 < n <= 4096 else 0
