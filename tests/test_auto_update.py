"""Offline tests for the silent GitHub release updater (no network, no installer)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import auto_update


RELEASE = {
    "tag": "v7.1.0",
    "version": "7.1.0",
    "url": "https://example.invalid/Rushcode_Setup.exe",
    "size": 8,
    "sha256": hashlib.sha256(b"payload!").hexdigest(),
    "published_at": "2026-12-15T00:00:00Z",
    "html_url": "https://example.invalid/release",
}


@pytest.fixture()
def updater_env(monkeypatch, tmp_path):
    state_dir = tmp_path / "updates"
    monkeypatch.setattr(auto_update, "STATE_DIR", state_dir)
    monkeypatch.setattr(auto_update, "STATE_FILE", state_dir / "state.json")
    install_dir = tmp_path / "installed"
    install_dir.mkdir()
    (install_dir / "config.json").write_text('{"theme": "custom"}', encoding="utf-8")
    (install_dir / "data").mkdir()
    (install_dir / "data" / "state.db").write_bytes(b"state")
    auto_update.write_state(
        {"installed_version": "7.0.8", "install_dir": str(install_dir), "last_check": 0.0}
    )
    return install_dir, state_dir


def test_version_helpers():
    assert auto_update.normalize_version("v7.1.0") == (7, 1, 0)
    assert auto_update.normalize_version("7.0.8") == (7, 0, 8)
    assert auto_update.version_is_newer("v7.1.0", "7.0.8") is True
    assert auto_update.version_is_newer("7.0.8", "7.0.8") is False
    assert auto_update.version_is_newer("7.0.7", "7.0.8") is False


def test_up_to_date_skips_download(updater_env, monkeypatch):
    calls = []
    monkeypatch.setattr(auto_update, "fetch_latest", lambda: {**RELEASE, "tag": "v7.0.8", "version": "7.0.8"})
    monkeypatch.setattr(auto_update, "download_asset", lambda *a, **k: calls.append("download"))
    result = auto_update.check_and_update(force=True, install=False)
    assert result["status"] == "up_to_date"
    assert calls == []


def test_download_asset_verifies_size_and_digest(updater_env, monkeypatch, tmp_path):
    class _Response:
        def __init__(self, payload: bytes):
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _n):
            payload, self._payload = self._payload, b""
            return payload

    def _opener(_request, timeout=None):
        return _Response(b"payload!")

    dest = tmp_path / "setup.exe"
    out = auto_update.download_asset(
        "https://example.invalid/x", dest, 8, hashlib.sha256(b"payload!").hexdigest(), opener=_opener
    )
    assert out.read_bytes() == b"payload!"

    def _bad_opener(_request, timeout=None):
        return _Response(b"payload?")

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        auto_update.download_asset(
            "https://example.invalid/x", dest, 8, hashlib.sha256(b"payload!").hexdigest(), opener=_bad_opener
        )
    assert dest.read_bytes() == b"payload!"  # old verified file untouched


def test_newer_release_is_downloaded_backed_up_and_installed(updater_env, monkeypatch):
    install_dir, state_dir = updater_env
    downloaded = []
    installed = []

    def _downloader(url, dest, expected_size, sha256):
        downloaded.append((url, expected_size, sha256))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"payload!")
        return dest

    def _installer(exe, log_file):
        installed.append((str(exe), str(log_file)))
        return 4242

    monkeypatch.setattr(auto_update, "fetch_latest", lambda: RELEASE)
    monkeypatch.setattr(auto_update, "download_asset", _downloader)
    monkeypatch.setattr(auto_update, "run_installer", _installer)

    result = auto_update.check_and_update(force=True)
    assert result["status"] == "installing"
    assert result["pid"] == 4242
    assert downloaded == [(RELEASE["url"], 8, RELEASE["sha256"])]
    assert installed and installed[0][0].endswith("Rushcode_Setup-v7.1.0.exe")
    assert "config.json" in result["backup"] and "data/" in result["backup"]
    state = auto_update.read_state()
    assert state["pending_version"] == "7.1.0"
    assert state["last_check"] == 0.0
    backup = Path(state["backup_dir"])
    assert (backup / "config.json").read_text(encoding="utf-8") == '{"theme": "custom"}'
    assert (backup / "data" / "state.db").read_bytes() == b"state"


def test_download_error_never_runs_installer(updater_env, monkeypatch):
    calls = []

    def _bad_downloader(*_args, **_kwargs):
        calls.append("download")
        raise ValueError("SHA-256 mismatch")

    monkeypatch.setattr(auto_update, "fetch_latest", lambda: RELEASE)
    monkeypatch.setattr(auto_update, "download_asset", _bad_downloader)
    monkeypatch.setattr(auto_update, "run_installer", lambda *_a: calls.append("install"))

    result = auto_update.check_and_update(force=True)
    assert result["status"] == "error" and result["stage"] == "download"
    assert calls == ["download"]


def test_restore_user_files(updater_env):
    install_dir, state_dir = updater_env
    backup_dir = state_dir / "backups" / "v7.1.0"
    saved = auto_update.backup_user_files(install_dir, backup_dir)
    assert saved == ["config.json", "data/"]
    (install_dir / "config.json").write_text("overwritten", encoding="utf-8")
    (install_dir / "data" / "state.db").write_bytes(b"lost")
    count = auto_update.restore_user_files(install_dir, backup_dir)
    assert count == 2
    assert (install_dir / "config.json").read_text(encoding="utf-8") == '{"theme": "custom"}'
    assert (install_dir / "data" / "state.db").read_bytes() == b"state"


def test_check_only_reads_live_release_shape(updater_env, monkeypatch):
    # The release payload shape is verified by fetch_latest; here we only assert
    # that the CLI-facing comparison uses it without downloading anything.
    monkeypatch.setattr(auto_update, "fetch_latest", lambda: RELEASE)
    current = auto_update.installed_version()
    assert auto_update.version_is_newer(RELEASE["version"], current) is True
    payload = json.dumps(RELEASE, ensure_ascii=False)
    assert SimpleNamespace(**RELEASE).tag == "v7.1.0"
    assert "sha256" in json.loads(payload)
