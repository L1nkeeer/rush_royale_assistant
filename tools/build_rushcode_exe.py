"""
Sanitized Rushcode EXE release builder.

Stages clean shareable copies of config.json, memory/offsets.json (player_name=""),
and dataset manifests (without C:/Users/... paths or personal Telegram secrets),
verifies ui/web_dist is present, builds dist/Rushcode/Rushcode.exe via PyInstaller,
and checks the output directory for personal data leaks.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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


def _strip_json_paths(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("source_file", "raw_source", "original_path") and isinstance(v, str):
                out[k] = Path(v).name
            else:
                out[k] = _strip_json_paths(v)
        return out
    if isinstance(obj, list):
        return [_strip_json_paths(x) for x in obj]
    if isinstance(obj, str) and re.search(r"[A-Za-z]:[\\/]+Users[\\/]+", obj):
        return Path(obj.replace("\\", "/")).name
    return obj


def _build_sanitized_stage(stage: Path) -> dict:
    # 1. Clean config.json for universal out-of-the-box setup on other PCs
    cfg_raw = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    cfg_raw["telegram_bot_token"] = ""
    cfg_raw["telegram_chat_id"] = ""
    cfg_raw["telegram_proxy"] = ""
    cfg_raw["background_video"] = False
    cfg_raw["background_video_path"] = "assets/video/background_loop.mp4"
    cfg_raw["auto_farm_enabled"] = False
    cfg_raw["auto_mode_enabled"] = False
    cfg_raw["merge_mode"] = "MANUAL"
    cfg_raw["deck_units"] = []
    cfg_raw["deck_archetype"] = "GENERAL"
    cfg_raw["calibration_profiles"] = {}
    cfg_raw["use_hybrid_ui"] = True
    cfg_raw["board_source"] = "MEMORY"
    cfg_raw["window_x"] = -1
    cfg_raw["window_y"] = -1
    cfg_raw["window_width"] = 1280
    cfg_raw["window_height"] = 800
    cfg_raw["window_maximized"] = False
    cfg_raw["mini_hud_enabled"] = False
    cfg_raw["mini_hud_x"] = -1
    cfg_raw["mini_hud_y"] = -1
    cfg_raw["hidden_buttons"] = []
    cfg_raw["ui_font_scale"] = 1.0
    cfg_raw["ui_density"] = "standard"
    cfg_raw["gui_settings"] = {"language": "ru", "startupIntroEnabled": True}
    (stage / "config.json").write_text(
        json.dumps(cfg_raw, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 2. Clean memory/offsets.json (empty player_name so memory works for every user)
    (stage / "memory").mkdir(parents=True, exist_ok=True)
    off_raw = json.loads((ROOT / "memory" / "offsets.json").read_text(encoding="utf-8"))
    off_raw["player_name"] = ""
    (stage / "memory" / "offsets.json").write_text(
        json.dumps(off_raw, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 3. Clean dataset copies without C:/Users/... source_file metadata
    for rel in ("dataset/game_assets", "dataset/units"):
        src = ROOT / rel
        dst = stage / rel
        if not src.exists():
            continue
        shutil.copytree(src, dst)
        for jpath in dst.rglob("*.json"):
            try:
                parsed = json.loads(jpath.read_text(encoding="utf-8"))
                cleaned = _strip_json_paths(parsed)
                jpath.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

    # Empty canonical dataset/real_samples skeleton (never ship personal frames/actions)
    real_dst = stage / "dataset" / "real_samples"
    for sub in (
        "occupied_cells",
        "empty_cells",
        "labeled_cells",
        "actions",
        "mana",
        "wave",
        "board_states",
        "review_candidates",
    ):
        (real_dst / sub).mkdir(parents=True, exist_ok=True)
    return cfg_raw


def main() -> int:
    if not (ROOT / "ui" / "web_dist" / "index.html").is_file():
        print("ui/web_dist/index.html missing; run npm run build:desktop in ui_prototype first.")
        return 1

    with tempfile.TemporaryDirectory(prefix="rushcode_stage_") as tmp:
        stage = Path(tmp)
        clean_cfg = _build_sanitized_stage(stage)

        env = dict(os.environ)
        env["RUSHCODE_STAGE_DIR"] = str(stage)
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            str(ROOT / "packaging" / "Rushcode.spec"),
        ]
        print("Running:", " ".join(cmd))
        rc = subprocess.call(cmd, cwd=str(ROOT), env=env)
        if rc != 0:
            return rc

        dist_dir = ROOT / "dist" / "Rushcode"
        if not dist_dir.is_dir():
            print("Missing dist output:", dist_dir)
            return 1

        # Remove any stale personal artifacts and write clean root runtime configs
        for stale in ("config.local.json", "config.json.bak", "data", "debug", "dataset"):
            target = dist_dir / stale
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            elif target.is_file():
                target.unlink()

        (dist_dir / "config.json").write_text(
            json.dumps(clean_cfg, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (dist_dir / "config.local.json").write_text(
            json.dumps(
                {
                    "telegram_bot_token": "",
                    "telegram_chat_id": "",
                    "telegram_proxy": "",
                    "telegram_notify_victories": True,
                    "telegram_alerts_enabled": True,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        for doc_src, doc_name in (("START_EXE.bat", "START_EXE.bat"), ("docs/README_EXE.txt", "README_EXE.txt")):
            p = ROOT / doc_src
            if p.is_file():
                shutil.copy2(p, dist_dir / doc_name)

        # Audit final dist/Rushcode for personal leaks & leftover runtime artifacts
        leaks = []
        forbidden_runtime = []
        scan_exts = {".json", ".txt", ".py", ".log", ".bat", ".js", ".html", ".css", ".cfg", ".ini"}
        for f in dist_dir.rglob("*"):
            if not f.is_file():
                continue
            rel_str = str(f.relative_to(dist_dir)).replace("\\", "/")
            if f.suffix.lower() in {".sqlite3", ".db", ".log"}:
                forbidden_runtime.append(rel_str)
            if ".dist-info/licenses/" in rel_str.lower():
                continue
            if f.suffix.lower() in scan_exts:
                txt = f.read_text(encoding="utf-8", errors="ignore")
                if PERSONAL_RE.search(txt):
                    leaks.append(rel_str)
        if forbidden_runtime:
            print("FORBIDDEN RUNTIME ARTIFACTS IN DIST:", forbidden_runtime)
            return 2
        if leaks:
            print("PERSONAL DATA LEAK DETECTED IN DIST:", leaks)
            return 2

        print(f"Clean Rushcode EXE release ready at: {dist_dir}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
