"""Phase 3 native Rust Win32/Direct2D ESP overlay & lightweight Web Shell tests."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

import rr_core
from app.config import AssistantConfig, MergeMode
from game.board import Board
from game.game_state import GameState
from ui.lightweight_shell import LightweightDesktopHost, resolve_web_dist_dir
from ui.native_overlay import NativeOverlayProxy


def _full_board_state() -> tuple[GameState, SimpleNamespace]:
    board = Board(rows=3, cols=5)
    cross = {"A3", "B2", "B3", "B4", "C3"}
    for i in range(15):
        lbl = board.cells[i].label
        u = "cultist" if lbl in cross else ("scrapper" if i == 0 else ("dryad" if i == 14 else "sword"))
        board.set_cell(i, u, rank=3 if lbl in cross else 2, confidence=0.98)
    board.cells[0].stacks = 3
    board.cells[3].stacks = 10
    board.cells[10].is_targeted = True

    state = GameState(
        game_screen_state="IN_MATCH",
        board=board,
        mana=150,
        summon_cost=100,
        can_spawn=True,
        wave=12,
        upcoming_boss="WARLOCK",
        boss_timer_sec=7.0,
        danger_known=True,
        danger_level=0.84,
        boss_armor_broken_pct=42.0,
        targeted_cells={"C1": "warlock"},
        pawn_damage={"B3": 1_850_000.0, "B2": 620_000.0, "B4": 590_000.0},
        pawn_stacks={"A1": 3, "A4": 10},
        damage_rate=245_000.0,
        hero_ability_ready=True,
        battle_spell_ready=True,
        opponent_mana=1420,
        opponent_hero_ready=True,
    )
    rec = SimpleNamespace(
        action_type="MERGE",
        source_cell="C5",
        target_cell="B3",
        unit_type="dryad",
        merge_kind="dryad_upgrade",
    )
    return state, rec


def test_native_direct2d_overlay_renders_fast_without_qt(tmp_path):
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", in_game_overlay_enabled=True)
    proxy = NativeOverlayProxy(cfg)
    try:
        state, rec = _full_board_state()
        proxy._session_active = True
        proxy.update_tactical(recommendation=rec, state=state, recommendations=[rec])
        bgra, avg_ms = proxy.render_offscreen_bgra(583, 1000, repeats=20)
        assert len(bgra) == 583 * 1000 * 4

        import numpy as np

        arr = np.frombuffer(bgra, dtype=np.uint8).reshape((1000, 583, 4))
        nonzero_px = int((arr.max(axis=2) > 0).sum())
        assert nonzero_px > 3000, f"Expected >3000 visible pixels, got {nonzero_px}"
        assert avg_ms < 2.0, f"Direct2D average frame took {avg_ms:.3f} ms"
    finally:
        proxy.close()


def test_native_overlay_worker_lifecycle(tmp_path):
    eng = rr_core.NativeOverlayEngine()
    assert eng.start() is True
    eng.set_target_hwnd(0)
    eng.set_session_active(True)
    eng.set_session_active(False)
    eng.stop()


def test_lightweight_web_shell_serves_ui_and_handles_commands(tmp_path):
    dist_root = resolve_web_dist_dir()
    if not (dist_root / "index.html").is_file():
        pytest.skip("Built ui/web_dist/index.html missing")

    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    host = LightweightDesktopHost(cfg, dist_root=dist_root, headless=True)
    try:
        url = host.start(port=0, launch_browser=False)
        assert url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(url, timeout=3) as resp:
            html = resp.read().decode("utf-8", errors="replace")
            assert resp.status == 200
            assert "window.__RUSHCODE_DESKTOP__ = true" in html
            assert "window.QWebChannel" in html

        snap_url = url.rsplit("/", 1)[0] + "/api/snapshot"
        with urllib.request.urlopen(snap_url, timeout=3) as resp2:
            snap = json.loads(resp2.read().decode("utf-8"))
            assert snap["isDesktop"] is True
            assert snap["lightweightMode"] is True

        cmd_url = url.rsplit("/", 1)[0] + "/api/command"
        req = urllib.request.Request(
            cmd_url,
            data=b'{"mode":"autopilot"}',
            headers={"Content-Type": "application/json", "X-Rushcode-Action": "set_merge_mode"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp3:
            assert resp3.status == 200

        handled = host.process_commands()
        assert handled == 1
        assert cfg.merge_mode == MergeMode.AUTO
    finally:
        host.close()


def test_lightweight_web_shell_handles_repeated_and_split_requests(tmp_path):
    """Accepted sockets must be blocking and read complete headers.

    Regression: the listener is non-blocking, and on Windows accepted sockets
    inherit that flag.  The handler answered mid-headers and closed with unread
    bytes in the kernel buffer, producing TCP RST / ConnectionAbortedError.
    """
    import socket
    import time

    dist_root = resolve_web_dist_dir()
    if not (dist_root / "index.html").is_file():
        pytest.skip("Built ui/web_dist/index.html missing")

    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data")
    host = LightweightDesktopHost(cfg, dist_root=dist_root, headless=True)
    try:
        url = host.start(port=0, launch_browser=False)
        port = int(url.split(":")[2].split("/")[0])
        req = b"GET /api/snapshot HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        for i in range(30):
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                if i % 2 == 0:
                    sock.sendall(req)
                else:
                    sock.sendall(req[:18])
                    time.sleep(0.015)
                    sock.sendall(req[18:])
                chunks = []
                while True:
                    part = sock.recv(65536)
                    if not part:
                        break
                    chunks.append(part)
                resp = b"".join(chunks)
            assert b"200 OK" in resp, f"request {i} failed: {resp[:80]!r}"
            assert b'"lightweightMode":true' in resp, f"request {i} body: {resp[:120]!r}"
    finally:
        host.close()


def test_lightweight_shell_imports_zero_pyqt6_and_zero_cv2():
    code = (
        "import sys; "
        "from app.config import AssistantConfig; "
        "from ui.lightweight_shell import LightweightDesktopHost; "
        "assert 'PyQt6' not in sys.modules; "
        "assert 'cv2' not in sys.modules; "
        "print('OK')"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert proc.stdout.strip() == "OK"
