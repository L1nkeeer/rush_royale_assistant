"""The memory layer must stay read-only unless someone asks for a write handle.

A handle with `PROCESS_VM_WRITE` on a live match is what anti-cheat treats as a
cheat handle, so the default is tested here against our own process: no game
needed, nothing is written anywhere.
"""

import ctypes
import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only ctypes layer")

from memory.winmem import WRITABLE, Process, ProcessError


@pytest.fixture()
def own_process():
    proc = Process(os.getpid())
    try:
        yield proc
    finally:
        proc.close()


def test_write_is_refused_on_a_read_only_handle(own_process):
    assert own_process.writable is False
    with pytest.raises(ProcessError, match="read-only"):
        own_process.write(0x1000, b"\x00" * 4)


def test_read_roundtrip_in_own_process(own_process):
    buf = ctypes.create_string_buffer(b"memory-board", 32)
    data = own_process.read(ctypes.addressof(buf), 32)
    assert data.startswith(b"memory-board")


def test_read_returns_empty_instead_of_raising_on_bad_address(own_process):
    assert own_process.read(0x1, 8) == b""


def test_writable_filter_only_yields_writable_pages(own_process):
    from memory.winmem import MBI, k32, C, MEM_COMMIT

    checked = 0
    mbi = MBI()
    for base, chunk in own_process.iter_regions(writable=True, max_size=4 << 20):
        assert k32.VirtualQueryEx(own_process.handle, C.c_void_p(base), C.byref(mbi), C.sizeof(mbi))
        assert mbi.State == MEM_COMMIT
        assert (int(mbi.Protect) & 0xFF) in WRITABLE
        assert chunk
        checked += 1
        if checked >= 25:
            break
    assert checked, "expected at least one writable region in this process"


def test_readable_sweep_is_a_superset_of_the_writable_one(own_process):
    from memory.winmem import PAGE_READONLY

    read_only = [r for r in own_process.regions() if (r.protect & 0xFF) == PAGE_READONLY]
    if not read_only:
        pytest.skip("no read-only region in this process")
    bases = {base for base, _ in own_process.iter_regions(writable=True, max_size=4 << 20)}
    assert not ({r.base for r in read_only} & bases)
