"""Silent self-update for the installed Rushcode desktop app.

Checks the public GitHub release feed, downloads the new Inno Setup package
into ``%LOCALAPPDATA%\\Rushcode\\updates``, verifies its SHA-256 against the
release asset digest and launches the installer with ``/VERYSILENT``.

Standard library only: the lightweight Qt-free shell must not pull PyQt6 or
cv2 just because the updater is imported at startup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("AutoUpdate")

REPO_SLUG = "L1nkeeer/rush_royale_assistant"
RELEASES_API = f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"
ASSET_NAME = "Rushcode_Setup.exe"
USER_AGENT = "Rushcode-Updater/1.0"
CHECK_INTERVAL_SEC = 6 * 60 * 60
HTTP_TIMEOUT_SEC = 20
DOWNLOAD_CHUNK = 1 << 20

_USER_FILES = ("config.json", "config.json.bak", "config.local.json")
_USER_DIRS = ("data",)


def _state_root() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Rushcode" / "updates"
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Local" / "Rushcode" / "updates"
    return Path.home() / ".rushcode" / "updates"


STATE_DIR = _state_root()
STATE_FILE = STATE_DIR / "state.json"


def normalize_version(tag: str) -> tuple[int, ...]:
    """``v7.0.8`` -> ``(7, 0, 8)``; unknown formats -> ``(0,)``."""
    text = str(tag or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    parts = re.findall(r"\d+", text)
    if not parts:
        return (0,)
    return tuple(int(p) for p in parts[:4])


def version_is_newer(latest: str, current: str) -> bool:
    a, b = normalize_version(latest), normalize_version(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def read_state() -> dict:
    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def installed_version() -> str:
    """Reads the Inno Setup DisplayVersion, with a state-file fallback."""
    state = read_state()
    if state.get("installed_version"):
        return str(state["installed_version"])
    if sys.platform == "win32":
        try:
            import winreg

            base = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
            )
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(base, idx)
                except OSError:
                    break
                idx += 1
                try:
                    sub = winreg.OpenKey(base, sub_name)
                    name = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                    if name.lower().startswith("rushcode"):
                        version = str(winreg.QueryValueEx(sub, "DisplayVersion")[0])
                        winreg.CloseKey(sub)
                        winreg.CloseKey(base)
                        return version
                    winreg.CloseKey(sub)
                except OSError:
                    continue
            winreg.CloseKey(base)
        except Exception:
            pass
    return "0.0.0"


def installed_dir() -> Optional[Path]:
    state = read_state()
    if state.get("install_dir"):
        candidate = Path(str(state["install_dir"]))
        if candidate.is_dir():
            return candidate
    if sys.platform == "win32":
        try:
            import winreg

            base = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
            )
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(base, idx)
                except OSError:
                    break
                idx += 1
                try:
                    sub = winreg.OpenKey(base, sub_name)
                    name = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                    if name.lower().startswith("rushcode"):
                        location = str(winreg.QueryValueEx(sub, "InstallLocation")[0])
                        winreg.CloseKey(sub)
                        winreg.CloseKey(base)
                        if location and Path(location).is_dir():
                            return Path(location)
                    else:
                        winreg.CloseKey(sub)
                except OSError:
                    continue
            winreg.CloseKey(base)
        except Exception:
            pass
        fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Rushcode"
        if fallback.is_dir():
            return fallback
    return None


def fetch_latest(*, timeout: float = HTTP_TIMEOUT_SEC, url: str = RELEASES_API) -> dict:
    """Returns normalized metadata for the newest published release asset."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    tag = str(payload.get("tag_name") or "0.0.0")
    asset = next(
        (a for a in (payload.get("assets") or []) if a.get("name") == ASSET_NAME),
        None,
    )
    if asset is None:
        raise RuntimeError(f"release {tag} has no {ASSET_NAME} asset")
    digest = str(asset.get("digest") or "")
    sha256 = digest.split(":", 1)[1] if ":" in digest else digest
    if not sha256:
        raise RuntimeError(f"release {tag} asset has no SHA-256 digest")
    return {
        "tag": tag,
        "version": ".".join(str(n) for n in normalize_version(tag)),
        "url": str(asset.get("browser_download_url") or ""),
        "size": int(asset.get("size") or 0),
        "sha256": sha256,
        "published_at": str(payload.get("published_at") or ""),
        "html_url": str(payload.get("html_url") or ""),
    }


def download_asset(
    url: str,
    dest: Path,
    expected_size: int,
    sha256: str,
    *,
    opener: Optional[Callable[..., Any]] = None,
) -> Path:
    """Streams the asset into ``dest`` and rejects wrong size or digest."""
    if not url:
        raise ValueError("empty download URL")
    opener = opener or urllib.request.urlopen
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    written = 0
    try:
        with opener(request, timeout=HTTP_TIMEOUT_SEC) as response, part.open("wb") as fh:
            while True:
                chunk = response.read(DOWNLOAD_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                digest.update(chunk)
                fh.write(chunk)
        if expected_size and written != expected_size:
            raise ValueError(f"size mismatch: got {written}, expected {expected_size}")
        if digest.hexdigest().lower() != str(sha256).lower():
            raise ValueError("SHA-256 mismatch; update discarded")
        part.replace(dest)
        return dest
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def backup_user_files(install_dir: Path, backup_dir: Path) -> list[str]:
    """Copies settings and local data before an installer overwrites them."""
    saved: list[str] = []
    if not install_dir or not install_dir.is_dir():
        return saved
    backup_dir.mkdir(parents=True, exist_ok=True)
    for name in _USER_FILES:
        src = install_dir / name
        if src.is_file():
            shutil.copy2(src, backup_dir / name)
            saved.append(name)
    for name in _USER_DIRS:
        src = install_dir / name
        if src.is_dir():
            shutil.copytree(src, backup_dir / name, dirs_exist_ok=True)
            saved.append(name + "/")
    return saved


def restore_user_files(install_dir: Path, backup_dir: Path) -> int:
    """Restores backed-up settings after an update (manual recovery command)."""
    if not install_dir or not install_dir.is_dir() or not backup_dir.is_dir():
        return 0
    count = 0
    for name in _USER_FILES:
        src = backup_dir / name
        if src.is_file():
            shutil.copy2(src, install_dir / name)
            count += 1
    for name in _USER_DIRS:
        src = backup_dir / name
        if src.is_dir():
            shutil.copytree(src, install_dir / name, dirs_exist_ok=True)
            count += 1
    return count


def run_installer(exe: Path, log_file: Path) -> int:
    """Launches the verified Inno Setup package silently; returns its PID."""
    args = [
        str(exe),
        "/VERYSILENT",
        "/NORESTART",
        "/CLOSEAPPLICATIONS",
        "/RESTARTAPPLICATIONS",
        f"/LOG={log_file}",
    ]
    proc = subprocess.Popen(args, cwd=str(exe.parent))
    return int(proc.pid)


def check_and_update(
    *,
    force: bool = False,
    install: bool = True,
    now: Optional[float] = None,
    fetcher: Optional[Callable[[], dict]] = None,
    downloader: Optional[Callable[..., Path]] = None,
    installer: Optional[Callable[[Path, Path], int]] = None,
) -> dict:
    """Checks the feed, downloads, verifies and (optionally) installs an update."""
    fetcher = fetcher or fetch_latest
    downloader = downloader or download_asset
    installer = installer or run_installer
    now = time.time() if now is None else float(now)
    state = read_state()

    pending = state.get("pending_version")
    if pending:
        observed = installed_version()
        if not version_is_newer(str(pending), observed):
            state.pop("pending_version", None)
            state.pop("pending_tag", None)
            state["installed_version"] = observed
            if state.get("state_digest") == state.get("pending_digest"):
                state["installed_digest"] = state.get("pending_digest")
            state["last_check"] = 0.0
            write_state(state)

    if not force and state.get("last_check") and now - float(state["last_check"]) < CHECK_INTERVAL_SEC:
        return {"status": "skipped", "reason": "recent_check"}

    current = installed_version()
    try:
        latest = fetcher()
    except Exception as exc:
        logger.warning("update check failed: %s", exc)
        return {"status": "error", "stage": "check", "error": str(exc)}

    state["last_check"] = now
    state["installed_version"] = current
    if not version_is_newer(latest["version"], current):
        state["installed_digest"] = latest["sha256"]
        write_state(state)
        return {
            "status": "up_to_date",
            "current": current,
            "latest": latest["tag"],
        }

    install_dir = installed_dir()
    if install_dir is None:
        return {"status": "error", "stage": "install_dir", "error": "install location not found"}

    dest = STATE_DIR / "downloads" / f"Rushcode_Setup-{latest['tag']}.exe"
    backup_dir = STATE_DIR / "backups" / latest["tag"]
    try:
        saved = backup_user_files(install_dir, backup_dir)
    except Exception as exc:
        logger.warning("update backup failed: %s", exc)
        saved = []

    if not dest.is_file():
        try:
            downloader(latest["url"], dest, latest["size"], latest["sha256"])
        except Exception as exc:
            logger.warning("update download rejected: %s", exc)
            write_state(state)
            return {"status": "error", "stage": "download", "error": str(exc)}

    state.update(
        {
            "pending_version": latest["version"],
            "pending_tag": latest["tag"],
            "pending_digest": latest["sha256"],
            "state_digest": state.get("installed_digest", ""),
            "backup_dir": str(backup_dir),
            "last_check": 0.0,  # verify again on the next start after install
        }
    )
    write_state(state)
    result: dict[str, Any] = {
        "status": "downloaded",
        "current": current,
        "latest": latest["tag"],
        "path": str(dest),
        "backup": saved,
    }
    if not install:
        return result
    try:
        pid = installer(dest, STATE_DIR / "install.log")
    except Exception as exc:
        logger.warning("update installer failed: %s", exc)
        return {**result, "status": "error", "stage": "install", "error": str(exc)}
    return {**result, "status": "installing", "pid": pid}


def start_background_check(*, force: bool = False, install: bool = True) -> Optional[threading.Thread]:
    """Starts a daemon thread; safe to call from the frozen app entrypoint."""
    if not force and not getattr(sys, "frozen", False):
        if os.environ.get("RUSHCODE_AUTO_UPDATE", "").strip().lower() not in ("1", "true", "yes"):
            return None

    def _run() -> None:
        try:
            result = check_and_update(force=force, install=install)
            logger.info("auto update: %s", result.get("status"))
        except Exception as exc:  # never break app startup because of the updater
            logger.debug("auto update failed", exc_info=True)

    thread = threading.Thread(
        target=_run,
        name="rr-auto-update",
        daemon=True,
    )
    thread.start()
    return thread


def main() -> int:
    parser = argparse.ArgumentParser(description="Rushcode self-update")
    parser.add_argument("--check", action="store_true", help="check the release feed")
    parser.add_argument("--check-only", action="store_true", help="check versions without downloading")
    parser.add_argument("--force", action="store_true", help="ignore the poll interval")
    parser.add_argument("--install", action="store_true", help="run the downloaded installer silently")
    parser.add_argument("--restore", action="store_true", help="restore backed-up settings")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    restore_dir = STATE_DIR / "backups"
    if args.restore:
        target = installed_dir()
        if target is None:
            print(json.dumps({"status": "error", "error": "install location not found"}))
            return 1
        backups = sorted(restore_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not backups:
            print(json.dumps({"status": "noop", "reason": "no backup"}))
            return 0
        print(json.dumps({"status": "restored", "count": restore_user_files(target, backups[0]), "from": str(backups[0])}))
        return 0

    if args.check_only:
        latest = fetch_latest()
        current = installed_version()
        result = {
            "status": "update_available" if version_is_newer(latest["version"], current) else "up_to_date",
            "current": current,
            "latest": latest["tag"],
            "asset": latest["url"],
            "sha256": latest["sha256"],
        }
    else:
        result = check_and_update(force=args.force, install=args.install)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") not in ("error",) else 1


if __name__ == "__main__":
    raise SystemExit(main())
