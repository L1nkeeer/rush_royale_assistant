"""ctypes-only external process access for the Rush Royale client.

No pymem, no injected DLL: OpenProcess + ReadProcessMemory + VirtualQueryEx.
Everything here is read-only; `write` exists only for the future freeze knob
and is never called by the board reader.
"""

from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple

k32 = C.WinDLL("kernel32", use_last_error=True)
psapi = C.WinDLL("psapi", use_last_error=True)

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008

MEM_COMMIT = 0x1000
MEM_IMAGE = 0x1000000
MEM_MAPPED = 0x40000
MEM_PRIVATE = 0x20000

PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE_WRITECOPY = 0x80

READABLE = {
    PAGE_READONLY, PAGE_READWRITE, PAGE_WRITECOPY,
    PAGE_EXECUTE_READ, PAGE_EXECUTE_READWRITE, PAGE_EXECUTE_WRITECOPY,
}

# Managed objects (class objects, instances, arrays) only ever live in writable
# pages; code and read-only data can be skipped when hunting for pointers.
WRITABLE = {PAGE_READWRITE, PAGE_WRITECOPY, PAGE_EXECUTE_READWRITE, PAGE_EXECUTE_WRITECOPY}

LIST_MODULES_ALL = 0x03


class MBI(C.Structure):
    _fields_ = [
        ("BaseAddress", C.c_void_p),
        ("AllocationBase", C.c_void_p),
        ("AllocationProtect", W.DWORD),
        ("__align1", W.DWORD),
        ("RegionSize", C.c_size_t),
        ("State", W.DWORD),
        ("Protect", W.DWORD),
        ("Type", W.DWORD),
        ("__align2", W.DWORD),
    ]


class MODULEINFO(C.Structure):
    _fields_ = [
        ("lpBaseOfDll", C.c_void_p),
        ("SizeOfImage", W.DWORD),
        ("EntryPoint", C.c_void_p),
    ]


k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
k32.OpenProcess.restype = W.HANDLE
k32.CloseHandle.argtypes = [W.HANDLE]
k32.ReadProcessMemory.argtypes = [W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)]
k32.ReadProcessMemory.restype = W.BOOL
k32.WriteProcessMemory.argtypes = [W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)]
k32.WriteProcessMemory.restype = W.BOOL
k32.VirtualQueryEx.argtypes = [W.HANDLE, C.c_void_p, C.POINTER(MBI), C.c_size_t]
k32.VirtualQueryEx.restype = C.c_size_t
psapi.EnumProcessModulesEx.argtypes = [W.HANDLE, C.POINTER(W.HMODULE), W.DWORD, C.POINTER(W.DWORD), W.DWORD]
psapi.EnumProcessModulesEx.restype = W.BOOL
psapi.GetModuleInformation.argtypes = [W.HANDLE, W.HMODULE, C.POINTER(MODULEINFO), W.DWORD]
psapi.GetModuleInformation.restype = W.BOOL
psapi.GetModuleBaseNameW.argtypes = [W.HANDLE, W.HMODULE, W.LPWSTR, W.DWORD]
psapi.GetModuleBaseNameW.restype = W.DWORD


@dataclass(frozen=True)
class Region:
    base: int
    size: int
    protect: int
    type: int


@dataclass(frozen=True)
class Module:
    name: str
    base: int
    size: int


class ProcessError(RuntimeError):
    pass


def proc_handle(proc_or_ic) -> int:
    """Return raw Windows HANDLE as a positive int if backed by a live Process, else 0."""
    p = getattr(proc_or_ic, "p", proc_or_ic)
    h = getattr(p, "handle", None)
    return h if type(h) is int and h > 0 else 0


class Process:
    """Read-only view of another process' address space.

    ``OpenProcess`` asks for write rights only when ``write=True`` is passed
    explicitly.  The board reader never needs them, and a handle that *can*
    write is exactly what a kernel-level anti-cheat treats as a cheat handle:
    requesting ``PROCESS_VM_WRITE`` on a live match is an unnecessary risk.
    """

    def __init__(self, pid: int, write: bool = False):
        self.pid = pid
        self.writable = bool(write)
        rights = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
        if self.writable:
            rights |= PROCESS_VM_OPERATION | PROCESS_VM_WRITE
        self.handle = k32.OpenProcess(rights, False, pid)
        if not self.handle:
            raise ProcessError(f"OpenProcess({pid}) failed: {C.get_last_error()}")
        self._modules: Optional[List[Module]] = None

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if getattr(self, "handle", None):
            k32.CloseHandle(self.handle)
            self.handle = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self) -> "Process":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @classmethod
    def by_name(cls, names: List[str]) -> "Process":
        import psutil

        wanted = {n.lower() for n in names}
        for p in psutil.process_iter(["pid", "name"]):
            try:
                name = (p.info["name"] or "").lower()
            except Exception:
                continue
            if name in wanted or name.removesuffix(".exe") in wanted:
                return cls(p.info["pid"])
        raise ProcessError(f"process not running: {', '.join(names)}")

    # -- raw io ------------------------------------------------------------
    def read(self, addr: int, size: int) -> bytes:
        if not addr or size <= 0 or not self.handle:
            return b""
        buf = C.create_string_buffer(size)
        got = C.c_size_t(0)
        ok = k32.ReadProcessMemory(self.handle, C.c_void_p(addr), buf, size, C.byref(got))
        if not ok:
            return b""
        return buf.raw[: got.value]

    def write(self, addr: int, data: bytes) -> bool:
        if not self.writable:
            raise ProcessError("process handle opened read-only; construct Process(pid, write=True) to enable writes")
        if not addr or not data or not self.handle:
            return False
        got = C.c_size_t(0)
        buf = C.create_string_buffer(data, len(data))
        ok = k32.WriteProcessMemory(self.handle, C.c_void_p(addr), buf, len(data), C.byref(got))
        return bool(ok) and got.value == len(data)

    def read_into(self, addr: int, size: int) -> Optional[bytes]:
        data = self.read(addr, size)
        return data if len(data) == size else None

    def u8(self, addr: int) -> Optional[int]:
        d = self.read(addr, 1)
        return d[0] if d else None

    def i32(self, addr: int) -> Optional[int]:
        d = self.read(addr, 4)
        return int.from_bytes(d, "little", signed=True) if len(d) == 4 else None

    def u32(self, addr: int) -> Optional[int]:
        d = self.read(addr, 4)
        return int.from_bytes(d, "little") if len(d) == 4 else None

    def u64(self, addr: int) -> Optional[int]:
        d = self.read(addr, 8)
        return int.from_bytes(d, "little") if len(d) == 8 else None

    def cstr(self, addr: int, limit: int = 96) -> str:
        if not addr:
            return ""
        raw = self.read(addr, limit)
        if not raw:
            return ""
        raw = raw.split(b"\x00", 1)[0]
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1", "replace")

    # -- layout ------------------------------------------------------------
    @property
    def modules(self) -> List[Module]:
        if self._modules is not None:
            return self._modules
        if not self.handle:
            return []
        needed = W.DWORD(0)
        arr = (W.HMODULE * 1024)()
        if not psapi.EnumProcessModulesEx(self.handle, arr, C.sizeof(arr), C.byref(needed), LIST_MODULES_ALL):
            self._modules = []
            return self._modules
        count = needed.value // C.sizeof(W.HMODULE)
        out: List[Module] = []
        for i in range(min(count, 1024)):
            info = MODULEINFO()
            if not psapi.GetModuleInformation(self.handle, arr[i], C.byref(info), C.sizeof(info)):
                continue
            name_buf = C.create_unicode_buffer(260)
            psapi.GetModuleBaseNameW(self.handle, arr[i], name_buf, 260)
            out.append(Module(name_buf.value, int(info.lpBaseOfDll or 0), int(info.SizeOfImage)))
        self._modules = out
        return out

    def module(self, name: str) -> Optional[Module]:
        low = name.lower()
        for m in self.modules:
            if m.name.lower() == low:
                return m
        return None

    def regions(self) -> Iterator[Region]:
        addr = 0
        limit = 0x7FFFFFFEFFFF
        mbi = MBI()
        while addr < limit:
            if not k32.VirtualQueryEx(self.handle, C.c_void_p(addr), C.byref(mbi), C.sizeof(mbi)):
                break
            base = int(mbi.BaseAddress or 0)
            size = int(mbi.RegionSize)
            if size <= 0:
                break
            if mbi.State == MEM_COMMIT:
                yield Region(base, size, int(mbi.Protect), int(mbi.Type))
            addr = base + size

    def iter_regions(
        self,
        *,
        readable: bool = True,
        writable: bool = False,
        types: Optional[Tuple[int, ...]] = None,
        min_size: int = 0x1000,
        max_size: int = 1 << 31,
        chunk: int = 8 << 20,
    ) -> Iterator[Tuple[int, bytes]]:
        """Yield (address, bytes) chunks of committed memory."""
        for r in self.regions():
            if r.size < min_size or r.size > max_size:
                continue
            if types is not None and r.type not in types:
                continue
            if readable and (r.protect & 0xFF) not in READABLE:
                continue
            if writable and (r.protect & 0xFF) not in WRITABLE:
                continue
            if r.protect & PAGE_GUARD:
                continue
            off = 0
            while off < r.size:
                n = min(chunk, r.size - off)
                data = self.read(r.base + off, n)
                if data:
                    # keep 8-byte alignment relative to the region base
                    yield r.base + off, data
                off += n

    def iter_regions_parallel(
        self,
        *,
        workers: int = 4,
        readable: bool = True,
        writable: bool = False,
        types: Optional[Tuple[int, ...]] = None,
        min_size: int = 0x1000,
        max_size: int = 1 << 31,
        chunk: int = 8 << 20,
    ) -> Iterator[Tuple[int, bytes]]:
        """Same as iter_regions but reads stay in flight on a thread pool.

        ReadProcessMemory is syscall-bound and releases the GIL, so 8 workers cut
        a full address-space sweep from ~8 s to ~2 s.
        """
        from concurrent.futures import ThreadPoolExecutor

        def spans():
            # Built lazily: a full sweep is thousands of chunks and there is no
            # reason to materialise them all before the first read starts.
            for r in self.regions():
                if r.size < min_size or r.size > max_size:
                    continue
                if types is not None and r.type not in types:
                    continue
                if readable and (r.protect & 0xFF) not in READABLE:
                    continue
                if writable and (r.protect & 0xFF) not in WRITABLE:
                    continue
                if r.protect & PAGE_GUARD:
                    continue
                off = 0
                while off < r.size:
                    n = min(chunk, r.size - off)
                    yield r.base + off, n
                    off += n

        def job(span: Tuple[int, int]) -> Tuple[int, bytes]:
            return span[0], self.read(span[0], span[1])

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for addr, data in pool.map(job, spans(), chunksize=1):
                if data:
                    yield addr, data

