"""
Builds the native Windows Inno Setup installer (`dist/Rushcode_Setup.exe`)
from the clean `dist/Rushcode` folder:
    1. Audits `dist/Rushcode` for personal data leaks and forbidden runtime files.
    2. Locates Inno Setup 6 compiler (`ISCC.exe`).
    3. Compiles `packaging/Rushcode.iss` into `dist/Rushcode_Setup.exe`.
    4. Prints the installer size and SHA-256 checksum.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_APP_DIR = ROOT / "dist" / "Rushcode"
ISS_PATH = ROOT / "packaging" / "Rushcode.iss"
OUT_SETUP = ROOT / "dist" / "Rushcode_Setup.exe"

_EXTRA_PATTERNS = [
    re.escape(p.strip())
    for p in os.environ.get("RUSHCODE_AUDIT_PATTERNS", "").split(",")
    if p.strip()
]
PERSONAL_RE = re.compile(
    "|".join(
        [
            r"OneDrive",
            r"C:[\\/]+Users[\\/]+",
            r"/Users/",
            r"\b\d{8,11}:[A-Za-z0-9_-]{30,}\b",
            *_EXTRA_PATTERNS,
        ]
    ),
    re.I,
)
SCAN_EXTS = {".json", ".txt", ".py", ".log", ".bat", ".js", ".html", ".css", ".cfg", ".ini"}
FORBIDDEN_SUFFIXES = {".sqlite3", ".db", ".log"}


def _audit_clean_release(dist_dir: Path) -> int:
    if not (dist_dir / "Rushcode.exe").is_file():
        raise FileNotFoundError(
            f"Missing {dist_dir / 'Rushcode.exe'}; run tools/build_rushcode_exe.py first."
        )

    file_count = 0
    leaks: list[str] = []
    forbidden_runtime: list[str] = []

    for f in dist_dir.rglob("*"):
        if not f.is_file():
            continue
        file_count += 1
        rel = str(f.relative_to(dist_dir)).replace("\\", "/")
        suffix = f.suffix.lower()
        if suffix in FORBIDDEN_SUFFIXES:
            forbidden_runtime.append(rel)
            continue
        if ".dist-info/licenses/" in rel.lower():
            continue
        if suffix in SCAN_EXTS:
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if PERSONAL_RE.search(txt):
                leaks.append(rel)

    if forbidden_runtime:
        raise RuntimeError(f"Forbidden runtime files found in release bundle: {forbidden_runtime}")
    if leaks:
        raise RuntimeError(f"Personal data leak detected in release bundle: {leaks}")
    return file_count


def _find_iscc() -> Path:
    candidates: list[Path] = [
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Inno Setup 6" / "ISCC.exe")

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    which_iscc = shutil.which("ISCC.exe") or shutil.which("iscc")
    if which_iscc:
        return Path(which_iscc)

    raise FileNotFoundError(
        "Inno Setup 6 compiler (ISCC.exe) not found. Install it with: "
        "winget install --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements"
    )


def _sha256_file(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1048576), b""):
            sha.update(chunk)
    return sha.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Rushcode Windows installer")
    parser.add_argument(
        "--version",
        default=os.environ.get("RUSHCODE_VERSION", ""),
        help="Optional app version override passed to Inno Setup (/DMyAppVersion=...)",
    )
    parser.add_argument(
        "--sha256-file",
        default="",
        help="Optional output path for SHA256SUMS file",
    )
    args = parser.parse_args(argv)

    if not ISS_PATH.is_file():
        raise FileNotFoundError(f"Missing Inno Setup script: {ISS_PATH}")

    file_count = _audit_clean_release(DIST_APP_DIR)
    iscc_path = _find_iscc()
    print(f"Using Inno Setup compiler: {iscc_path}")
    print(f"Audited {file_count} release files in {DIST_APP_DIR} (0 leaks).")

    if OUT_SETUP.exists():
        OUT_SETUP.unlink()

    cmd = [str(iscc_path)]
    ver = str(args.version or "").strip().lstrip("vV")
    if ver:
        if not re.match(r"^\d+(\.\d+){1,3}$", ver):
            raise ValueError(f"Invalid installer version string: {args.version!r}")
        cmd.append(f"/DMyAppVersion={ver}")
    cmd.append(str(ISS_PATH))

    subprocess.run(cmd, cwd=str(ROOT), check=True)

    if not OUT_SETUP.is_file():
        raise FileNotFoundError(f"Inno Setup finished without producing: {OUT_SETUP}")

    size_bytes = OUT_SETUP.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    digest = _sha256_file(OUT_SETUP)

    if args.sha256_file:
        sha_path = Path(args.sha256_file)
        if not sha_path.is_absolute():
            sha_path = ROOT / sha_path
        sha_path.parent.mkdir(parents=True, exist_ok=True)
        sha_path.write_text(f"{digest}  {OUT_SETUP.name}\n", encoding="utf-8")

    print(f"Installer built cleanly: {OUT_SETUP}")
    print(f"Size: {size_mb:.2f} MB ({size_bytes} bytes)")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
