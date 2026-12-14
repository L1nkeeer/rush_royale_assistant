"""
Qt WebEngine shell hosting the built DeadCode / RUSHCODE frontend inside
the PyQt6 frameless desktop window with custom `rushcode://` scheme serving
and QWebChannel IPC.
"""

from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import QBuffer, QFile, QIODevice, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.hybrid_bridge import HybridBridge

if TYPE_CHECKING:
    from ui.main_window import MainWindow

logger = logging.getLogger("HybridShell")

SCHEME_NAME = b"rushcode"
_SCHEME_REGISTERED = False

_MIME_OVERRIDES = {
    ".html": "text/html",
    ".htm": "text/html",
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".ico": "image/x-icon",
}


def register_hybrid_scheme() -> None:
    """Registers the `rushcode://` custom scheme BEFORE QApplication is created."""
    global _SCHEME_REGISTERED
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    if _SCHEME_REGISTERED:
        return
    scheme = QWebEngineUrlScheme(SCHEME_NAME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(
        QWebEngineUrlScheme.Flag.SecureScheme
        | QWebEngineUrlScheme.Flag.CorsEnabled
        | QWebEngineUrlScheme.Flag.FetchApiAllowed
    )
    QWebEngineUrlScheme.registerScheme(scheme)
    _SCHEME_REGISTERED = True


class _DistSchemeHandler(QWebEngineUrlSchemeHandler):
    """Serves built Vite static files securely from `ui/web_dist`."""

    def __init__(self, dist_root: Path, parent=None):
        super().__init__(parent)
        self._dist_root = dist_root.resolve()

    def requestStarted(self, info: QWebEngineUrlRequestJob) -> None:
        raw_path = info.requestUrl().path().lstrip("/") or "index.html"
        target = (self._dist_root / raw_path).resolve()

        if (not target.is_relative_to(self._dist_root) or not target.is_file()) and raw_path.startswith("unit_icons/"):
            slug = Path(raw_path).stem.lower().replace("_", "")
            assets_units = (self._dist_root.parent.parent / "dataset" / "game_assets" / "units").resolve()
            for candidate_name in (Path(raw_path).stem.lower(), slug):
                for fname in ("reference_nobg.png", "reference.png"):
                    cand = (assets_units / candidate_name / fname).resolve()
                    if cand.is_relative_to(assets_units) and cand.is_file():
                        target = cand
                        break
                if target.is_file():
                    break

        is_asset_icon = raw_path.startswith("unit_icons/") or raw_path.startswith("boss_icons/")
        if not (target.is_file() and (target.is_relative_to(self._dist_root) or is_asset_icon)):
            # SPA route fallback
            target = (self._dist_root / "index.html").resolve()
            if not target.is_file():
                info.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                return

        ext = target.suffix.lower()
        mime = _MIME_OVERRIDES.get(ext) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        data = target.read_bytes()

        buf = QBuffer(info)
        buf.setData(data)
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        info.reply(mime.encode("ascii"), buf)


def _load_qt_webchannel_js() -> str:
    qfile = QFile(":/qtwebchannel/qwebchannel.js")
    if qfile.open(QIODevice.OpenModeFlag.ReadOnly):
        try:
            return bytes(qfile.readAll()).decode("utf-8", errors="replace")
        finally:
            qfile.close()
    logger.warning("Failed to load :/qtwebchannel/qwebchannel.js from Qt resources")
    return ""


class HybridWebShell(QWidget):
    """Container widget embedding QWebEngineView + QWebChannel bridge."""

    def __init__(self, main_window: MainWindow, dist_root: Path, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._mw = main_window
        self._dist_root = dist_root.resolve()
        self._page_loaded = False
        self._shutting_down = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._profile = QWebEngineProfile(self)
        self._scheme_handler = _DistSchemeHandler(self._dist_root, self._profile)
        self._profile.installUrlSchemeHandler(SCHEME_NAME, self._scheme_handler)

        # Inject desktop flag + qwebchannel.js before React mounts
        init_script = QWebEngineScript()
        init_script.setName("rushcode-desktop-init")
        init_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        init_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        init_script.setRunsOnSubFrames(False)
        wc_js = _load_qt_webchannel_js()
        init_script.setSourceCode(f"window.__RUSHCODE_DESKTOP__ = true;\n{wc_js}\n")
        self._profile.scripts().insert(init_script)

        self._page = QWebEnginePage(self._profile, self)
        self._page.setBackgroundColor(QColor("#000000"))
        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)

        self.bridge = HybridBridge(main_window, self)
        self._channel = QWebChannel(self._page)
        self._channel.registerObject("rushcodeBridge", self.bridge)
        self._page.setWebChannel(self._channel)

        self.view = QWebEngineView(self)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.setPage(self._page)
        layout.addWidget(self.view)

        self.view.loadFinished.connect(self._on_load_finished)

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(120)
        self._sync_timer.timeout.connect(self._on_sync_tick)

        self.view.load(QUrl("rushcode://app/index.html"))

    def _on_load_finished(self, ok: bool) -> None:
        if self._shutting_down:
            return
        self._page_loaded = bool(ok)
        if ok:
            self.bridge.emit_snapshot(include_config=True)
            pending = getattr(self._mw, "_pending_hybrid_notices", None)
            if isinstance(pending, list) and pending:
                for notice in list(pending):
                    self.bridge.emit_notice(notice)
                pending.clear()
                self.bridge.emit_snapshot(include_config=False)
            if not self._sync_timer.isActive():
                self._sync_timer.start()
        else:
            logger.error("HybridWebShell failed to load rushcode://app/index.html")

    def _on_sync_tick(self) -> None:
        if self._shutting_down or not self._page_loaded:
            return
        self.bridge.emit_snapshot(include_config=False)

    def shutdown(self) -> None:
        """Cleanly tears down WebChannel and WebEnginePage before profile destruction."""
        self._shutting_down = True
        self._page_loaded = False
        if self._sync_timer.isActive():
            self._sync_timer.stop()
        try:
            self._channel.deregisterObject(self.bridge)
        except Exception:
            pass
        try:
            self._page.setWebChannel(None)
        except Exception:
            pass
        try:
            self.view.setPage(None)
        except Exception:
            pass
        try:
            self._page.deleteLater()
        except Exception:
            pass
