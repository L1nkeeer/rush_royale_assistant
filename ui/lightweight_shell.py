"""Lightweight Qt-free Desktop Shell powered by Rust NativeWebShellServer + Direct2D ESP.

Hosts `ui/web_dist/` over localhost HTTP/SSE + QWebChannel shim for system WebView2 /
Microsoft Edge `--app` mode or headless orchestration without importing `PyQt6` or `QtWebEngine`.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import AssistantConfig, CaptureSource, MergeMode
from app.fast_json import dumps_json
from game.game_state import GameState
from ui.native_overlay import NativeOverlayProxy

try:
    import rr_core as _rr_core

    _HAVE_WEB_SHELL = hasattr(_rr_core, "NativeWebShellServer")
except ImportError:
    try:
        from memory import rr_core as _rr_core  # type: ignore[no-redef]

        _HAVE_WEB_SHELL = hasattr(_rr_core, "NativeWebShellServer")
    except ImportError:
        _rr_core = None  # type: ignore[assignment]
        _HAVE_WEB_SHELL = False

logger = logging.getLogger("LightweightShell")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_web_dist_dir(project_root: Optional[Path] = None) -> Path:
    root = project_root or _PROJECT_ROOT
    for candidate in (root / "ui" / "web_dist", root / "ui_prototype" / "dist"):
        if (candidate / "index.html").is_file():
            return candidate
    return root / "ui" / "web_dist"


def find_edge_or_webview_binary() -> Optional[Path]:
    """Finds installed Microsoft Edge binary capable of standalone `--app` WebView2 hosting."""
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for p in candidates:
        if p.is_file():
            return p
    found = shutil.which("msedge")
    return Path(found) if found else None


class LightweightDesktopHost:
    """Qt-free assistant shell bridging Rust `NativeWebShellServer` and `NativeOverlayProxy`."""

    def __init__(
        self,
        config: AssistantConfig,
        dist_root: Optional[Path] = None,
        headless: bool = False,
    ) -> None:
        if not _HAVE_WEB_SHELL:
            raise RuntimeError("rr_core.NativeWebShellServer is unavailable")
        self.config = config
        self.dist_root = resolve_web_dist_dir(dist_root.parent.parent if dist_root else None) if dist_root is None else Path(dist_root)
        self.headless = bool(headless)
        self.server = _rr_core.NativeWebShellServer(str(self.dist_root))
        self.overlay = NativeOverlayProxy(config)
        self.state = GameState()
        self.session_active = False
        self._stop_evt = threading.Event()
        self._browser_proc: Optional[subprocess.Popen[Any]] = None
        self._port: int = 0
        self._memory_source: Any = None
        self._last_snapshot_json: str = ""

    def start(self, port: int = 0, launch_browser: Optional[bool] = None) -> str:
        self._port = int(self.server.start(int(port)))
        url = self.server.url()
        self.push_snapshot(include_config=True)

        want_browser = (not self.headless) if launch_browser is None else bool(launch_browser)
        if want_browser:
            self._launch_edge_app(url)
        return url

    def _launch_edge_app(self, url: str) -> Optional[int]:
        edge = find_edge_or_webview_binary()
        if edge is None:
            logger.warning("Microsoft Edge binary not found; serving WebUI at %s", url)
            return None
        prof_dir = Path(tempfile.gettempdir()) / "rushcode_webview2_profile"
        prof_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(edge),
            f"--app={url}",
            "--window-size=1320,840",
            f"--user-data-dir={prof_dir}",
            "--no-first-run",
            "--disable-features=msEdgeSidebarV2",
        ]
        try:
            self._browser_proc = subprocess.Popen(cmd)
            return int(self._browser_proc.pid)
        except Exception as exc:
            logger.warning("Failed to launch Edge --app window: %s", exc)
            return None

    def build_snapshot(self, include_config: bool = False) -> Dict[str, Any]:
        merge_val = str(getattr(self.config.merge_mode, "value", self.config.merge_mode)).upper()
        merge_web = "autopilot" if merge_val == "AUTO" else ("hotkey" if merge_val == "SEMI_AUTO" else "manual")
        bs = str(getattr(self.config, "board_source", "MEMORY") or "MEMORY").upper()
        cap_web = "memory" if bs == "MEMORY" else ("cv" if bs == "CV" else "hybrid")

        cells_payload = []
        board = getattr(self.state, "board", None)
        if board is not None:
            for c in getattr(board, "cells", ()) or ():
                if getattr(c, "occupied", False) and not getattr(c, "is_empty", True):
                    cells_payload.append({
                        "cell": c.label,
                        "unit": str(c.unit_type),
                        "rank": int(c.rank),
                        "upgrade": int(getattr(c, "upgrade_level", 1) or 1),
                        "stacks": int(getattr(c, "stacks", 0) or 0),
                        "targeted": bool(getattr(c, "is_targeted", False)),
                    })

        snap: Dict[str, Any] = {
            "isDesktop": True,
            "lightweightMode": True,
            "sessionState": "active" if self.session_active else "idle",
            "mergeMode": merge_web,
            "captureSource": cap_web,
            "deckArchetype": str(getattr(self.config, "deck_archetype", "AUTO") or "AUTO"),
            "mana": int(getattr(self.state, "mana", 0) or 0),
            "summonCost": int(getattr(self.state, "summon_cost", 100) or 100),
            "wave": int(getattr(self.state, "wave", 1) or 1),
            "upcomingBoss": str(getattr(self.state, "upcoming_boss", "") or ""),
            "threatPct": round(float(getattr(self.state, "danger_level", 0.0) or 0.0) * 100.0, 1),
            "bossArmorShred": float(getattr(self.state, "boss_armor_broken_pct", 0.0) or 0.0),
            "board": cells_payload,
            "espEnabled": bool(getattr(self.config, "in_game_overlay_enabled", True)),
            "espLineWidth": float(getattr(self.config, "in_game_overlay_line_width", 3.0) or 3.0),
            "espOpacity": float(getattr(self.config, "in_game_overlay_opacity", 0.85) or 0.85),
        }
        if include_config:
            snap["hotkeyAutoMerge"] = str(getattr(self.config, "hotkey_auto_merge", "F9") or "F9")
            snap["minConfidencePct"] = int(getattr(self.config, "min_confidence_pct", 60) or 60)
        return snap

    def push_snapshot(self, include_config: bool = False) -> str:
        raw = dumps_json(self.build_snapshot(include_config=include_config), compact=True)
        self._last_snapshot_json = raw
        self.server.publish_snapshot_json(raw)
        return raw

    def process_commands(self) -> int:
        cmds = self.server.drain_commands()
        count = 0
        for action, payload_raw in cmds:
            count += 1
            try:
                payload = json.loads(payload_raw) if payload_raw else {}
            except Exception:
                payload = {}
            self._handle_command(action, payload)
        return count

    def _handle_command(self, action: str, payload: Dict[str, Any]) -> None:
        if action == "__window_close__":
            self._stop_evt.set()
            return
        if action in ("start_recording", "start_session"):
            self.session_active = True
            self.overlay.set_session_active(True)
            if str(getattr(self.config, "board_source", "MEMORY")).upper() in ("MEMORY", "AUTO"):
                self._ensure_memory_source()
        elif action in ("stop_recording", "stop_session"):
            self.session_active = False
            self.overlay.set_session_active(False)
            self._stop_memory_source()
        elif action == "set_merge_mode":
            mode = str(payload.get("mode", "manual")).lower()
            self.config.merge_mode = (
                MergeMode.AUTO if mode == "autopilot"
                else (MergeMode.SEMI_AUTO if mode == "hotkey" else MergeMode.MANUAL)
            )
        elif action == "set_capture_source":
            src = str(payload.get("source", "memory")).lower()
            self.config.board_source = "MEMORY" if src == "memory" else ("CV" if src == "cv" else "AUTO")
            self.config.capture_source = CaptureSource.REAL_GAME
        elif action == "set_esp_enabled":
            self.config.in_game_overlay_enabled = bool(payload.get("enabled", True))
        self.overlay.update_tactical(None, self.state)
        self.push_snapshot(include_config=False)

    def _ensure_memory_source(self) -> None:
        if self._memory_source is not None:
            return
        from memory.live_source import MemoryBoardSource

        self._memory_source = MemoryBoardSource(mode=str(getattr(self.config, "board_source", "MEMORY")))
        self._memory_source.start()

    def _stop_memory_source(self) -> None:
        if self._memory_source is not None:
            try:
                self._memory_source.stop()
            except Exception:
                pass
            self._memory_source = None

    def run_loop(self, auto_start: bool = False) -> int:
        if auto_start:
            self._handle_command("start_session", {})
        try:
            while not self._stop_evt.is_set():
                self.process_commands()
                if self._memory_source is not None:
                    self._memory_source.apply_to(self.state)
                    self.overlay.update_tactical(None, self.state)
                self.push_snapshot(include_config=False)
                if self._browser_proc is not None and self._browser_proc.poll() is not None:
                    break
                self._stop_evt.wait(0.10)
        except KeyboardInterrupt:
            pass
        finally:
            self.close()
        return 0

    def close(self) -> None:
        self._stop_evt.set()
        self._stop_memory_source()
        self.overlay.close()
        self.server.stop()
        if self._browser_proc is not None and self._browser_proc.poll() is None:
            try:
                self._browser_proc.terminate()
            except Exception:
                pass
            self._browser_proc = None


def run_lightweight(args: Any) -> int:
    """Entrypoint for Qt-free lightweight/WebView2 mode."""
    config = AssistantConfig.load()
    if getattr(args, "mock", False):
        config.capture_source = CaptureSource.MOCK_SIMULATOR
        config.board_source = "MEMORY"
        config.save_on_close = False
    if getattr(args, "window", None):
        config.target_window_title = args.window

    host = LightweightDesktopHost(config, headless=bool(getattr(args, "headless", False)))
    url = host.start()
    logger.info("RUSHCODE Lightweight Shell running at %s", url)
    print(f"RUSHCODE Lightweight WebUI: {url}", flush=True)
    return host.run_loop(auto_start=bool(getattr(args, "auto_start", False)))
