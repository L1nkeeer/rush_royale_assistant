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
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from memory.winmem import MEM_MAPPED, MEM_PRIVATE, Process, proc_handle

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
    def __init__(self, proc: Process):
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
    # class lookup
    # ------------------------------------------------------------------
    _ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.<>`$[]")

    def _scan_name_strings(self, keywords: Sequence[str]) -> Dict[int, str]:
        """`{address: string}` for identifier-looking strings containing a keyword.

        Strings come from the mapped global-metadata; the class objects that point
        at them are found in the next pass.
        """
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    with self._sweep_lock:
                        return dict(rr_core.scan_process_strings_py(handle_val, list(keywords)))
                except Exception:
                    pass

        words = [w.lower().encode("utf-8") for w in keywords]
        found: Dict[int, str] = {}
        with self._sweep_lock:
            for base, buf in self.p.iter_regions_parallel(workers=8, max_size=1 << 31):
                low = buf.lower()  # ASCII-only lowering, offsets stay valid
                for w in words:
                    start = 0
                    while True:
                        i = low.find(w, start)
                        if i < 0:
                            break
                        start = i + 1
                        if i and chr(buf[i - 1]) in self._ID_CHARS:
                            continue
                        tail = buf[i:i + 96].split(b"\x00", 1)[0]
                        try:
                            s = tail.decode("utf-8")
                        except UnicodeDecodeError:
                            continue
                        if not s or len(s) > 64:
                            continue
                        if not all(c in self._ID_CHARS for c in s):
                            continue
                        if not any(word.lower() in s.lower() for word in keywords):
                            continue
                        found[base + i] = s
        return found

    def _pointer_hits(self, targets: np.ndarray, *, writable: bool = True) -> List[Tuple[int, int]]:
        """(location, value) for every qword equal to one of `targets`.

        Class objects live in writable memory (BSS of GameAssembly, private heap),
        so the sweep skips code and read-only sections.  ``writable=False`` is the
        slow fallback if a build ever keeps a class object in a read-only page.
        """
        hits: List[Tuple[int, int]] = []
        if len(targets) == 0:
            return hits

        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    tgt_list = [int(t) for t in targets]
                    with self._sweep_lock:
                        return rr_core.scan_process_pointers_py(handle_val, tgt_list, writable)
                except Exception:
                    pass

        vals = [int(t) for t in targets[:64]]
        big = len(targets) > 64
        with self._sweep_lock:
            for base, buf in self.p.iter_regions_parallel(
                workers=8, max_size=1 << 31, writable=writable
            ):
                usable = len(buf) // 8 * 8
                if usable < 8:
                    continue
                q = np.frombuffer(buf[:usable], dtype=np.uint64)
                if not big:
                    mask = q == vals[0]
                    for v in vals[1:]:
                        mask |= q == v
                    for i in np.flatnonzero(mask):
                        hits.append((base + int(i) * 8, int(q[i])))
                    continue
                # many targets (probe mode): slice to keep the index array small
                step = 4_000_000
                for s in range(0, len(q), step):
                    qs = q[s:s + step]
                    idx = np.searchsorted(targets, qs)
                    np.clip(idx, 0, len(targets) - 1, out=idx)
                    for i in np.flatnonzero(targets[idx] == qs):
                        hits.append((base + (s + int(i)) * 8, int(qs[i])))
        return hits

    def _read_klass(self, addr: int) -> Optional[Klass]:
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    res = rr_core.read_il2cpp_klass_py(handle_val, int(addr))
                    return Klass(res[0], res[1], res[2]) if res is not None else None
                except Exception:
                    pass
        name = self.p.cstr(self.p.u64(addr + CLASS_NAME_OFF) or 0)
        if not _printable(name) or len(name) > 64:
            return None
        ns = self.p.cstr(self.p.u64(addr + CLASS_NS_OFF) or 0)
        if ns and not _printable(ns):
            return None
        return Klass(addr, name, ns)

    def _cache_rust_fields(self, klass_addr: int, member_off: int, raw_fields) -> List[Field]:
        fields = [Field(str(fn), int(foff), int(ft)) for fn, foff, ft in raw_fields]
        if fields:
            self._fields_cache[klass_addr] = fields
            self._fields_miss.pop(klass_addr, None)
            if member_off:
                self._fields_member[klass_addr] = int(member_off)
        return fields

    def find_class(self, name: str, namespace: Optional[str] = None) -> Optional[Klass]:
        key = f"{namespace or ''}.{name}"
        if key in self._klass_cache:
            return self._klass_cache[key]
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    with self._sweep_lock:
                        rows = rr_core.find_il2cpp_classes_exact_py(handle_val, [(name, namespace)])
                    found: Optional[Klass] = None
                    if rows:
                        _rn, _rns, addr, kname, kns, moff, raw_fields = rows[0]
                        found = Klass(int(addr), kname, kns)
                        self._cache_rust_fields(int(addr), int(moff), raw_fields)
                    self._klass_cache[key] = found
                    return found
                except Exception:
                    pass
        found = None

        strings = {a: s for a, s in self._scan_name_strings([name]).items() if s == name}
        if strings:
            targets = np.array(sorted(strings), dtype=np.uint64)
            for writable in (True, False):  # full sweep only if the fast one misses
                for loc, _value in self._pointer_hits(targets, writable=writable):
                    k = self._read_klass(loc - CLASS_NAME_OFF)
                    if k is None or k.name != name:
                        continue
                    if namespace is not None and k.namespace != namespace:
                        continue
                    # a real class has a field table; empty classes are accepted only
                    # when byval_arg points at the class itself
                    if self.fields(k) or self.p.u64(k.address + CLASS_BYVAL_OFF) == k.address:
                        found = k
                        break
                if found is not None:
                    break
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

        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    with self._sweep_lock:
                        rows = rr_core.find_il2cpp_classes_exact_py(
                            handle_val, [(str(n), ns) for n, ns in pending]
                        )
                    resolved_map: Dict[Tuple[str, Optional[str]], Klass] = {}
                    for rn, rns, addr, kname, kns, moff, raw_fields in rows:
                        k = Klass(int(addr), kname, kns)
                        self._cache_rust_fields(int(addr), int(moff), raw_fields)
                        resolved_map[(rn, rns)] = k
                    for pair in pending:
                        name, ns = pair
                        klass = resolved_map.get(pair)
                        self._klass_cache[f"{ns or ''}.{name}"] = klass
                        result[pair] = klass
                    return result
                except Exception:
                    pass

        name_set = {n for n, _ in pending}
        strings = {
            a: s for a, s in self._scan_name_strings(list(name_set)).items() if s in name_set
        }
        # Resolve per (name, namespace) pair, not per bare name: with two
        # namespaces requesting the same class name the first Klass found was
        # validated against one namespace and then cached as None for the other.
        resolved: Dict[Tuple[str, Optional[str]], Klass] = {}
        remaining = set(pending)
        if strings:
            targets = np.array(sorted(strings), dtype=np.uint64)
            for writable in (True, False):  # full sweep only if the fast one misses
                for loc, name_ptr in self._pointer_hits(targets, writable=writable):
                    s = strings.get(name_ptr)
                    if s is None or all(name != s for name, _ns in remaining):
                        continue
                    k = self._read_klass(loc - CLASS_NAME_OFF)
                    if k is None or k.name != s:
                        continue
                    if not (self.fields(k) or self.p.u64(k.address + CLASS_BYVAL_OFF) == k.address):
                        continue
                    for pair in list(remaining):
                        name, ns = pair
                        if name != s or (ns is not None and k.namespace != ns):
                            continue
                        resolved[pair] = k
                        remaining.discard(pair)
                    if not remaining:
                        break
                if not remaining:
                    break

        for pair in pending:
            name, ns = pair
            klass = resolved.get(pair)
            self._klass_cache[f"{ns or ''}.{name}"] = klass
            result[pair] = klass
        return result

    def find_classes(self, keywords: Sequence[str], limit: int = 400) -> List[Klass]:
        """Every il2cpp class whose name contains one of `keywords`."""
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    with self._sweep_lock:
                        rows = rr_core.find_il2cpp_classes_py(handle_val, list(keywords), int(limit))
                    out: List[Klass] = []
                    for addr, kname, kns, moff, raw_fields in rows:
                        k = Klass(int(addr), kname, kns)
                        self._cache_rust_fields(int(addr), int(moff), raw_fields)
                        out.append(k)
                    return out
                except Exception:
                    pass
        kw = [k.lower() for k in keywords]
        strings = self._scan_name_strings(kw)
        if not strings:
            return []

        targets = np.array(sorted(strings), dtype=np.uint64)
        out: Dict[int, Klass] = {}
        for loc, name_ptr in self._pointer_hits(targets):
            k = self._read_klass(loc - CLASS_NAME_OFF)
            if k is None or k.name != strings.get(name_ptr):
                continue
            if not any(w in k.name.lower() for w in kw):
                continue
            if k.address in out:
                continue
            if not self.fields(k):
                continue
            out[k.address] = k
            if len(out) >= limit:
                break
        return sorted(out.values(), key=lambda k: k.name.lower())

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

        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    res = rr_core.read_il2cpp_fields_py(handle_val, int(klass.address))
                    if res is not None:
                        moff, raw_fields = res
                        fields = self._cache_rust_fields(klass.address, int(moff), raw_fields)
                        if fields:
                            return fields
                    self._fields_miss[klass.address] = time.monotonic()
                    return []
                except Exception:
                    pass

        # il2cpp stores the field table inline (Il2CppField*, stride 0x20), so a
        # candidate member is the array itself; entry 0 must belong to this class.
        result: List[Field] = []
        for member_off in range(0x40, 0x1A0, 8):
            arr_ptr = self.p.u64(klass.address + member_off)
            if not arr_ptr or arr_ptr < 0x10000:
                continue
            if self.p.u64(arr_ptr + FIELD_PARENT_OFF) != klass.address:
                continue
            fname = self.p.cstr(self.p.u64(arr_ptr + FIELD_NAME_OFF) or 0)
            if not _printable(fname):
                continue

            fields: List[Field] = []
            for i in range(256):
                entry = arr_ptr + i * 0x20
                name_ptr = self.p.u64(entry)
                if not name_ptr:
                    break
                fname = self.p.cstr(name_ptr)
                if not _printable(fname):
                    break
                if i and self.p.u64(entry + FIELD_PARENT_OFF) != klass.address:
                    break
                off = self.p.i32(entry + FIELD_OFFSET_OFF)
                type_ptr = self.p.u64(entry + FIELD_TYPE_OFF) or 0
                if off is None or off < 0 or off > 0x4000:
                    break
                fields.append(Field(fname, off, type_ptr))
            if fields:
                result = fields
                self._fields_member[klass.address] = member_off
                break

        if result:
            self._fields_cache[klass.address] = result
            self._fields_miss.pop(klass.address, None)
        else:
            self._fields_miss[klass.address] = time.monotonic()
        return result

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
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    with self._sweep_lock:
                        return rr_core.scan_instances_py(
                            handle_val, int(klass.address), max(1, int(limit)) * 8, False, 0
                        )
                except Exception:
                    pass
        arr = np.array([klass.address], dtype=np.uint64)
        cap = max(1, int(limit)) * 8
        hits: List[int] = []
        with self._sweep_lock:
            for base, buf in self.p.iter_regions_parallel(workers=8, types=(MEM_PRIVATE, MEM_MAPPED), max_size=1 << 31):
                usable = len(buf) // 8 * 8
                if usable < 8:
                    continue
                q = np.frombuffer(buf[:usable], dtype=np.uint64)
                idx = np.nonzero(q == arr[0])[0]
                for i in idx:
                    hits.append(base + int(i) * 8)
                    if len(hits) >= cap:
                        return hits[:cap]
        return hits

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
        if _HAVE_RR_CORE:
            handle_val = proc_handle(self.p)
            if handle_val:
                try:
                    s = rr_core.read_il2cpp_string_py(handle_val, addr)
                    if s is not None:
                        return "" if len(s) > limit else s
                except Exception:
                    pass
        n = self.p.i32(addr + 0x10)
        if n is None or n < 0 or n > limit:
            return ""
        raw = self.p.read(addr + 0x14, n * 2)
        if len(raw) < n * 2:
            return ""
        return raw.decode("utf-16-le", "replace")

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
        return list(np.frombuffer(raw, dtype=np.uint64).astype(np.uint64).tolist())

    def array_len(self, addr: int) -> int:
        if not addr:
            return 0
        n = self.p.i32(addr + ARRAY_LEN_OFF)
        return n if n and 0 < n <= 4096 else 0
