"""Visual boss-strike detection (Warlock meteors, Assassin strikes) per 3x5 board cell."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ai.modifier_advisor import extract_viewport
from game.units import unit_slug

try:
    import rr_core as _rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core as _rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _rr_core = None
        _HAVE_RR_CORE = False

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _HAS_CV = True
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore
    np = None  # type: ignore
    _HAS_CV = False

_DEFAULT_BOARD_ROI = (0.178, 0.588, 0.651, 0.230)
_DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "assets" / "ui" / "dodge_templates"

_TEMPLATE_THREATS: Tuple[Tuple[str, str], ...] = (
    ("witch_target_ring", "warlock"),
    ("boss_target_ring", "warlock"),
    ("assassin_hit_fx", "assassin"),
    ("darkpriest_target", "priest"),
)


def _resolve_board_roi(calib: Any) -> Tuple[float, float, float, float]:
    if calib is None:
        return _DEFAULT_BOARD_ROI
    prof = getattr(calib, "profile", None)
    b_obj = getattr(prof, "board", None) if prof is not None else None
    if b_obj is None:
        b_obj = getattr(calib, "board_roi", None) or getattr(calib, "board", None)
    if b_obj is not None and hasattr(b_obj, "x"):
        return (
            float(getattr(b_obj, "x", _DEFAULT_BOARD_ROI[0])),
            float(getattr(b_obj, "y", _DEFAULT_BOARD_ROI[1])),
            float(getattr(b_obj, "w", _DEFAULT_BOARD_ROI[2])),
            float(getattr(b_obj, "h", _DEFAULT_BOARD_ROI[3])),
        )
    if isinstance(b_obj, (list, tuple)) and len(b_obj) >= 4:
        return (float(b_obj[0]), float(b_obj[1]), float(b_obj[2]), float(b_obj[3]))
    return (
        float(getattr(calib, "board_top_left_x", _DEFAULT_BOARD_ROI[0])),
        float(getattr(calib, "board_top_left_y", _DEFAULT_BOARD_ROI[1])),
        float(getattr(calib, "board_width", _DEFAULT_BOARD_ROI[2])),
        float(getattr(calib, "board_height", _DEFAULT_BOARD_ROI[3])),
    )


_PURPLE_RED_CASTER_SLUGS = frozenset(
    {
        "shaman",
        "witch",
        "demonologist",
        "cultist",
        "stasis",
        "pyrotechnic",
        "darkmoloch",
        "vampire",
        "hex",
    }
)


class BossStrikeDetector:
    """Detects sudden per-cell boss targeting overlays (Warlock fire / Assassin crosshairs).

    Compares each occupied cell's HSV color distribution against a per-cell EMA baseline so
    naturally red/purple units (Cultist, Witch, Demonologist, Pyrotechnic) do not false-trigger.
    """

    def __init__(self, hold_sec: float = 1.6, template_dir: Optional[Path] = None) -> None:
        self.hold_sec = float(hold_sec)
        self._baselines: Dict[str, Tuple[float, float, float]] = {}
        self._signatures: Dict[str, Tuple[str, int]] = {}
        self._cell_changed_at: Dict[str, float] = {}
        self._streaks: Dict[str, Tuple[str, int]] = {}
        self._active_targets: Dict[str, Tuple[str, float]] = {}
        self._template_dir = Path(template_dir) if template_dir is not None else _DEFAULT_TEMPLATE_DIR
        self._raw_templates: Dict[str, Tuple[str, Any, Any]] = {}
        self._scaled_templates: Dict[Tuple[str, int], Tuple[Any, Any]] = {}
        self._rust = (
            _rr_core.RustStrikeDetector(hold_sec=self.hold_sec)
            if (_HAVE_RR_CORE and hasattr(_rr_core, "RustStrikeDetector"))
            else None
        )
        self._load_templates()

    def _load_templates(self) -> None:
        if not _HAS_CV or not self._template_dir.is_dir():
            return
        for key, default_threat in _TEMPLATE_THREATS:
            path = self._template_dir / f"{key}.png"
            if not path.is_file():
                continue
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is None or img.ndim != 3:
                continue
            bgr = np.ascontiguousarray(img[:, :, :3].copy())
            if img.shape[2] >= 4:
                mask = (img[:, :, 3] > 32).astype(np.uint8) * 255
            else:
                mask = np.full(bgr.shape[:2], 255, dtype=np.uint8)
            if int(np.count_nonzero(mask)) < 16:
                continue
            self._raw_templates[key] = (default_threat, bgr, mask)
            if self._rust is not None:
                self._rust.add_template(
                    key,
                    default_threat,
                    int(bgr.shape[1]),
                    int(bgr.shape[0]),
                    bgr.tobytes(),
                    np.ascontiguousarray(mask).tobytes(),
                )

    def _match_reticle_templates(
        self,
        padded_crop: Any,
        fire_r: float,
        assassin_r: float,
        d_bright: float,
        prefer_assassin: bool,
        prefer_warlock: bool,
    ) -> Optional[str]:
        if not self._raw_templates or padded_crop is None:
            return None
        ch, cw = padded_crop.shape[:2]
        min_side = min(ch, cw)
        if min_side < 20:
            return None
        ts = max(14, int(round(min_side * 0.78)))
        if ts >= ch or ts >= cw:
            ts = max(12, min_side - 4)
        if ts < 12:
            return None

        best_threat: Optional[str] = None
        best_score = 0.0
        for key, (default_threat, raw_bgr, raw_mask) in self._raw_templates.items():
            # Require corresponding color aura presence to reject grayscale shape coincidences
            if key in ("witch_target_ring", "boss_target_ring"):
                if fire_r < 0.08 and assassin_r < 0.08:
                    continue
            elif key == "assassin_hit_fx":
                if assassin_r < 0.08:
                    continue
            elif key == "darkpriest_target":
                if assassin_r < 0.06 and d_bright < 0.08:
                    continue

            for scale_frac in (0.62, 0.71, 0.80):
                ts = max(12, int(round(min_side * scale_frac)))
                if ts >= ch or ts >= cw:
                    continue
                cached = self._scaled_templates.get((key, ts))
                if cached is None:
                    tb = cv2.resize(raw_bgr, (ts, ts), interpolation=cv2.INTER_AREA)
                    tm = cv2.resize(raw_mask, (ts, ts), interpolation=cv2.INTER_NEAREST)
                    self._scaled_templates[(key, ts)] = (tb, tm)
                else:
                    tb, tm = cached

                try:
                    res = cv2.matchTemplate(padded_crop, tb, cv2.TM_CCOEFF_NORMED, mask=tm)
                    score = float(np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0).max())
                except Exception:
                    continue
                if score >= 0.66 and score > best_score:
                    best_score = score
                    if key == "boss_target_ring":
                        if prefer_assassin and not prefer_warlock:
                            best_threat = "assassin"
                        elif prefer_warlock and not prefer_assassin:
                            best_threat = "warlock"
                        else:
                            best_threat = "assassin" if assassin_r >= fire_r else "warlock"
                    else:
                        best_threat = default_threat
        return best_threat

    def reset(self) -> None:
        self._baselines.clear()
        self._signatures.clear()
        self._cell_changed_at.clear()
        self._streaks.clear()
        self._active_targets.clear()
        if self._rust is not None:
            self._rust.reset()

    def detect_targeted_cells(
        self,
        frame: Optional[Any],
        state: Optional[Any],
        calib: Any = None,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, str]:
        now_ts = time.monotonic() if now is None else float(now)
        if not _HAS_CV or frame is None or state is None:
            return {}
        screen_state = str(getattr(state, "game_screen_state", "IN_MATCH") or "").upper()
        if screen_state != "IN_MATCH":
            self.reset()
            return {}

        board = getattr(state, "board", None)
        cells = getattr(board, "cells", []) if board is not None else []
        if not cells:
            return {}

        vp = extract_viewport(frame, viewport_offset)
        if vp is None or not hasattr(vp, "shape") or vp.size == 0:
            return {}

        vh, vw = vp.shape[:2]
        if vh < 40 or vw < 40:
            return {}

        bx_r, by_r, bw_r, bh_r = _resolve_board_roi(calib)
        rows = max(1, int(getattr(board, "rows", 3) or 3))
        cols = max(1, int(getattr(board, "cols", 5) or 5))
        bx = bx_r * vw
        by = by_r * vh
        cw = (bw_r * vw) / cols
        ch = (bh_r * vh) / rows
        pad_x = cw * 0.10
        pad_y = ch * 0.10

        upcoming = str(getattr(state, "upcoming_boss", "") or "").strip().upper()
        prefer_assassin = "ASSASSIN" in upcoming or "АССАСИН" in upcoming
        prefer_warlock = "WARLOCK" in upcoming or "КОЛДУН" in upcoming or "SORCERER" in upcoming or "ЧЕРНОКНИЖ" in upcoming
        known_non_strike_boss = bool(
            upcoming
            and upcoming not in ("UNKNOWN", "NONE", "—")
            and not prefer_assassin
            and not prefer_warlock
        )

        if (
            self._rust is not None
            and hasattr(vp, "dtype")
            and vp.dtype == np.uint8
            and vp.ndim == 3
            and vp.shape[2] == 3
        ):
            rust_cells = []
            for cell in cells:
                lbl = str(getattr(cell, "label", "") or "").upper()
                if not lbl:
                    continue
                occ = not getattr(cell, "is_empty", True) and bool(getattr(cell, "occupied", True))
                if not occ:
                    rust_cells.append((lbl, "", 0, False, 0, 0, 0, 0))
                    continue
                u_slug = unit_slug(getattr(cell, "unit_type", ""))
                rank = max(1, int(getattr(cell, "rank", 1) or 1))
                r_idx = int(getattr(cell, "row", 0) or 0)
                c_idx = int(getattr(cell, "column", 0) or 0)
                x1 = max(0, int(bx + c_idx * cw - pad_x))
                y1 = max(0, int(by + r_idx * ch - pad_y))
                x2 = min(vw, int(bx + (c_idx + 1) * cw + pad_x))
                y2 = min(vh, int(by + (r_idx + 1) * ch + pad_y))
                rust_cells.append((lbl, u_slug, rank, True, x1, y1, x2, y2))

            if vp.strides[1] == 3 and vp.strides[2] == 1:
                return self._rust.detect_ptr(
                    int(vp.ctypes.data),
                    int(vw),
                    int(vh),
                    int(vp.strides[0]),
                    rust_cells,
                    prefer_assassin,
                    prefer_warlock,
                    known_non_strike_boss,
                    now_ts,
                )
            vp_c = np.ascontiguousarray(vp)
            return self._rust.detect_ptr(
                int(vp_c.ctypes.data),
                int(vw),
                int(vh),
                int(vp_c.strides[0]),
                rust_cells,
                prefer_assassin,
                prefer_warlock,
                known_non_strike_boss,
                now_ts,
            )

        occupied_labels = set()
        for cell in cells:
            lbl = str(getattr(cell, "label", "") or "").upper()
            if not lbl:
                continue
            if getattr(cell, "is_empty", True) or not getattr(cell, "occupied", True):
                self._baselines.pop(lbl, None)
                self._signatures.pop(lbl, None)
                self._cell_changed_at.pop(lbl, None)
                self._streaks.pop(lbl, None)
                self._active_targets.pop(lbl, None)
                continue

            occupied_labels.add(lbl)
            u_slug = unit_slug(getattr(cell, "unit_type", ""))
            sig = (u_slug, max(1, int(getattr(cell, "rank", 1) or 1)))
            prev_sig = self._signatures.get(lbl)
            if prev_sig != sig:
                self._signatures[lbl] = sig
                self._baselines.pop(lbl, None)
                self._streaks.pop(lbl, None)
                self._active_targets.pop(lbl, None)
                if prev_sig is not None:
                    self._cell_changed_at[lbl] = now_ts

            if (now_ts - self._cell_changed_at.get(lbl, -999.0)) < 1.2:
                continue

            r_idx = int(getattr(cell, "row", 0) or 0)
            c_idx = int(getattr(cell, "column", 0) or 0)
            x1 = max(0, int(bx + c_idx * cw - pad_x))
            y1 = max(0, int(by + r_idx * ch - pad_y))
            x2 = min(vw, int(bx + (c_idx + 1) * cw + pad_x))
            y2 = min(vh, int(by + (r_idx + 1) * ch + pad_y))
            if x2 <= x1 + 4 or y2 <= y1 + 4:
                continue

            crop = vp[y1:y2, x1:x2]
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            h_ch = hsv[:, :, 0]
            s_ch = hsv[:, :, 1]
            v_ch = hsv[:, :, 2]

            fire_mask = ((h_ch <= 22) | (h_ch >= 165)) & (s_ch >= 145) & (v_ch >= 150)
            assassin_mask = (h_ch >= 132) & (h_ch <= 172) & (s_ch >= 120) & (v_ch >= 115)
            bright_mask = (v_ch >= 210) & (s_ch >= 110)

            fire_r = float(np.mean(fire_mask))
            assassin_r = float(np.mean(assassin_mask))
            bright_r = float(np.mean(bright_mask))

            base = self._baselines.get(lbl)
            if base is None:
                # Seed baseline calmly unless the very first frame shows an extreme flash overlay
                if fire_r >= 0.42:
                    self._baselines[lbl] = (0.08, min(assassin_r, 0.12), 0.08)
                    base = self._baselines[lbl]
                elif assassin_r >= 0.42:
                    self._baselines[lbl] = (min(fire_r, 0.12), 0.08, 0.08)
                    base = self._baselines[lbl]
                else:
                    self._baselines[lbl] = (fire_r, assassin_r, bright_r)
                    continue

            b_fire, b_assassin, b_bright = base
            d_fire = fire_r - b_fire
            d_assassin = assassin_r - b_assassin
            d_bright = bright_r - b_bright

            if known_non_strike_boss:
                fire_hit = False
                assassin_hit = False
            elif prefer_warlock:
                fire_hit = (d_fire >= 0.22 and fire_r >= 0.28) or (
                    d_fire >= 0.17 and d_bright >= 0.14 and fire_r >= 0.24
                )
                assassin_hit = d_assassin >= 0.42 and assassin_r >= 0.48
            elif prefer_assassin:
                fire_hit = d_fire >= 0.42 and fire_r >= 0.48
                if u_slug in _PURPLE_RED_CASTER_SLUGS:
                    assassin_hit = d_assassin >= 0.30 and assassin_r >= 0.38
                else:
                    assassin_hit = (d_assassin >= 0.22 and assassin_r >= 0.28) or (
                        d_assassin >= 0.17 and d_bright >= 0.14 and assassin_r >= 0.24
                    )
            else:
                fire_hit = d_fire >= 0.40 and fire_r >= 0.45
                assassin_hit = d_assassin >= 0.42 and assassin_r >= 0.48

            threat: Optional[str] = None
            max_delta = 0.0
            template_hit = self._match_reticle_templates(
                crop,
                fire_r=fire_r,
                assassin_r=assassin_r,
                d_bright=d_bright,
                prefer_assassin=prefer_assassin,
                prefer_warlock=prefer_warlock,
            )
            if template_hit is not None:
                threat = template_hit
                max_delta = max(d_fire, d_assassin, 0.28)
            elif fire_hit and assassin_hit:
                if prefer_assassin and not prefer_warlock:
                    threat = "assassin"
                elif prefer_warlock and not prefer_assassin:
                    threat = "warlock"
                else:
                    threat = "warlock" if d_fire >= d_assassin else "assassin"
                max_delta = max(d_fire, d_assassin)
            elif fire_hit:
                threat = "warlock"
                max_delta = d_fire
            elif assassin_hit:
                threat = "assassin"
                max_delta = d_assassin

            if threat is not None:
                prev_t, prev_cnt = self._streaks.get(lbl, ("", 0))
                cnt = (prev_cnt + 1) if prev_t == threat else 1
                self._streaks[lbl] = (threat, cnt)
                needed_cnt = 2 if max_delta >= 0.36 else 3
                if template_hit is not None or cnt >= needed_cnt:
                    self._active_targets[lbl] = (threat, now_ts + self.hold_sec)
            else:
                self._streaks.pop(lbl, None)
                self._baselines[lbl] = (
                    0.85 * b_fire + 0.15 * fire_r,
                    0.85 * b_assassin + 0.15 * assassin_r,
                    0.85 * b_bright + 0.15 * bright_r,
                )

        for lbl in list(self._active_targets.keys()):
            threat, expiry = self._active_targets[lbl]
            if lbl not in occupied_labels or now_ts > expiry:
                self._active_targets.pop(lbl, None)

        return {lbl: threat for lbl, (threat, _) in self._active_targets.items()}
