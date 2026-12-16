"""Local 1-command Rushcode release builder and GitHub Release publisher.

Runs completely on the local maintainer machine (so compiled private `.pyc`
modules in `ai/` and `data/` never need to be uploaded to GitHub source):
  1. Resolves/bumps version in `packaging/Rushcode.iss`.
  2. Builds & tests `rust_core` and deploys `rr_core.pyd` + `memory/rr_core.pyd`.
  3. Runs the test suite (`python -m pytest -o "addopts=" -q`).
  4. Builds the sanitized bundle (`tools/build_rushcode_exe.py`).
  5. Builds `dist/Rushcode_Setup.exe` + `dist/SHA256SUMS.txt` (`tools/build_installer.py`).
  6. Commits any version bump, creates/pushes `v<version>` tag on `origin`.
  7. Publishes the GitHub Release (`Rushcode_Setup.exe` + `SHA256SUMS.txt`) via `gh`.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISS_PATH = ROOT / "packaging" / "Rushcode.iss"
RUST_DIR = ROOT / "rust_core"
DIST_SETUP = ROOT / "dist" / "Rushcode_Setup.exe"
DIST_SHA = ROOT / "dist" / "SHA256SUMS.txt"

_VER_RE = re.compile(r'(#define\s+MyAppVersion\s+")(\d+\.\d+\.\d+)(")')


def _run(cmd: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print(">>>", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(cwd), env=env, check=True)


def _read_iss_version() -> str:
    txt = ISS_PATH.read_text(encoding="utf-8")
    m = _VER_RE.search(txt)
    if not m:
        raise RuntimeError(f"Could not find MyAppVersion in {ISS_PATH}")
    return m.group(2)


def _write_iss_version(version: str) -> bool:
    txt = ISS_PATH.read_text(encoding="utf-8")
    m = _VER_RE.search(txt)
    if not m:
        raise RuntimeError(f"Could not find MyAppVersion in {ISS_PATH}")
    if m.group(2) == version:
        return False
    updated = _VER_RE.sub(rf"\g<1>{version}\g<3>", txt, count=1)
    ISS_PATH.write_text(updated, encoding="utf-8")
    return True


def _bump_semver(cur: str, kind: str) -> str:
    parts = [int(x) for x in cur.split(".")]
    while len(parts) < 3:
        parts.append(0)
    maj, min_, pat = parts[0], parts[1], parts[2]
    if kind == "major":
        return f"{maj + 1}.0.0"
    if kind == "minor":
        return f"{maj}.{min_ + 1}.0"
    return f"{maj}.{min_}.{pat + 1}"


def _find_gh() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    for cand in (
        Path(r"C:\Program Files\GitHub CLI\gh.exe"),
        Path(r"C:\Program Files (x86)\GitHub CLI\gh.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "GitHub CLI" / "gh.exe",
    ):
        if cand.is_file():
            return str(cand)
    return None


def _build_rust() -> None:
    _run(["cargo", "check", "--offline"], cwd=RUST_DIR)
    _run(["cargo", "test", "--offline", "--", "--test-threads=1"], cwd=RUST_DIR)
    _run(["cargo", "build", "--release", "--offline"], cwd=RUST_DIR)
    dll = RUST_DIR / "target" / "release" / "rr_core.dll"
    if not dll.is_file():
        raise FileNotFoundError(f"Expected Rust DLL not found: {dll}")
    shutil.copy2(dll, ROOT / "rr_core.pyd")
    shutil.copy2(dll, ROOT / "memory" / "rr_core.pyd")
    print(f"Deployed {dll.name} ({dll.stat().st_size} B) -> rr_core.pyd & memory/rr_core.pyd")


def _git_tag_exists(tag: str) -> bool:
    res = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    return res.returncode == 0


def _publish_git_and_gh(version: str, *, skip_git: bool, skip_gh: bool) -> int:
    tag = f"v{version}"
    if not skip_git:
        st = subprocess.run(
            ["git", "diff", "--name-only", "packaging/Rushcode.iss"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        if st.stdout.strip():
            _run(["git", "add", "packaging/Rushcode.iss"])
            _run(["git", "commit", "-m", f"chore(release): bump version to {version}"])

        if not _git_tag_exists(tag):
            _run(["git", "tag", "-a", tag, "-m", f"RUSHCODE {tag}"])

        _run(["git", "push", "origin", "master"])
        _run(["git", "push", "origin", tag])

    if skip_gh:
        return 0

    gh = _find_gh()
    if not gh:
        print(
            "GitHub CLI (gh) not found. Install it (`winget install GitHub.cli`), "
            "run `gh auth login`, then run:\n"
            f"  python tools/release.py --publish-only --version {version}",
            file=sys.stderr,
        )
        return 2

    auth = subprocess.run([gh, "auth", "status"], cwd=str(ROOT), capture_output=True, text=True)
    if auth.returncode != 0:
        print(
            "GitHub CLI is not authenticated. Run `gh auth login` once, then publish with:\n"
            f"  python tools/release.py --publish-only --version {version}\n"
            f"Built installer ready at: {DIST_SETUP}",
            file=sys.stderr,
        )
        return 2

    if not DIST_SETUP.is_file() or not DIST_SHA.is_file():
        raise FileNotFoundError(f"Missing release artifacts: {DIST_SETUP} / {DIST_SHA}")

    view = subprocess.run([gh, "release", "view", tag], cwd=str(ROOT), capture_output=True, text=True)
    if view.returncode == 0:
        _run([gh, "release", "upload", tag, str(DIST_SETUP), str(DIST_SHA), "--clobber"])
        _run([gh, "release", "edit", tag, "--draft=false", "--latest", "--title", f"Rushcode {tag}"])
    else:
        _run(
            [
                gh,
                "release",
                "create",
                tag,
                str(DIST_SETUP),
                str(DIST_SHA),
                "--title",
                f"Rushcode {tag}",
                "--generate-notes",
            ]
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local Rushcode builder & GitHub Release publisher")
    parser.add_argument("--version", default="", help="Explicit version (e.g. 7.0.12)")
    parser.add_argument(
        "--bump",
        choices=("patch", "minor", "major"),
        default="",
        help="Auto-bump MyAppVersion in packaging/Rushcode.iss",
    )
    parser.add_argument("--lightweight", action="store_true", help="Build with RR_LIGHTWEIGHT=1")
    parser.add_argument("--skip-rust", action="store_true", help="Skip cargo build/test")
    parser.add_argument("--skip-tests", action="store_true", help="Skip pytest run")
    parser.add_argument("--skip-git", action="store_true", help="Skip git commit/tag/push")
    parser.add_argument("--skip-gh", action="store_true", help="Build local installer only; do not upload to GitHub")
    parser.add_argument("--publish-only", action="store_true", help="Only publish existing dist/Rushcode_Setup.exe")
    args = parser.parse_args(argv)

    cur_ver = _read_iss_version()
    if args.version:
        target_ver = args.version.strip().lstrip("vV")
    elif args.bump:
        target_ver = _bump_semver(cur_ver, args.bump)
    else:
        target_ver = cur_ver

    if not re.match(r"^\d+\.\d+\.\d+$", target_ver):
        raise ValueError(f"Expected X.Y.Z version, got {target_ver!r}")

    if not args.publish_only:
        _write_iss_version(target_ver)
        if not args.skip_rust:
            _build_rust()
        if not args.skip_tests:
            env = dict(os.environ)
            env["QT_QPA_PLATFORM"] = "offscreen"
            _run([sys.executable, "-m", "pytest", "-o", "addopts=", "-q"], env=env)

        env = dict(os.environ)
        if args.lightweight:
            env["RR_LIGHTWEIGHT"] = "1"
        _run([sys.executable, "tools/build_rushcode_exe.py"], env=env)
        _run(
            [
                sys.executable,
                "tools/build_installer.py",
                "--version",
                target_ver,
                "--sha256-file",
                str(DIST_SHA),
            ]
        )

    return _publish_git_and_gh(target_ver, skip_git=args.skip_git, skip_gh=args.skip_gh)


if __name__ == "__main__":
    raise SystemExit(main())
