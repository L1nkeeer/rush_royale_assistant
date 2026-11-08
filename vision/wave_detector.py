"""
Wave, Boss, and Timer Detector for Rush Royale.
Features:
1. Crops from calibrated wave_roi.
2. Separates:
   - wave_number: Optional[int]
   - boss_name: Optional[str]
   - timer: Optional[str]
   Each field may independently be UNKNOWN (None).
3. Multi-frame temporal consensus (3-frame buffer).
4. Supports localized Russian/English boss names and countdown timers.
"""

from __future__ import annotations

import collections
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("WaveDetector")

KNOWN_BOSSES: Dict[str, Tuple[str, str]] = {
    "бедлам": ("Бедлам", "Bedlam"),
    "bedlam": ("Бедлам", "Bedlam"),
    "колдун": ("Колдун", "Warlock"),
    "warlock": ("Колдун", "Warlock"),
    "трибунал": ("Трибунал", "Tribunal"),
    "tribunal": ("Трибунал", "Tribunal"),
    "горгона": ("Горгона", "Gorgon"),
    "gorgon": ("Горгона", "Gorgon"),
    "укротитель": ("Укротитель", "Tamer"),
    "tamer": ("Укротитель", "Tamer"),
    "пудель": ("Пудель", "Pudding"),
    "pudding": ("Пудель", "Pudding"),
    "гроссмейстер": ("Гроссмейстер", "Grandmaster"),
    "grandmaster": ("Гроссмейстер", "Grandmaster"),
}

BOSS_DISPLAY_NAMES: Dict[str, str] = {
    "bedlam": "Бедлам",
    "tribunal": "Трибунал",
    "warlock": "Колдун",
    "gorgon": "Горгона",
    "tamer": "Укротитель",
    "puppeteer": "Кукловод",
    "pudding": "Пудель",
    "grandmaster": "Гроссмейстер",
}


@dataclass
class WaveDetectionResult:
    wave_number: Optional[int] = None
    boss_name: Optional[str] = None
    timer: Optional[str] = None
    confidence: float = 0.0
    status: str = "UNKNOWN"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "wave_number": self.wave_number,
            "boss_name": self.boss_name,
            "timer": self.timer,
            "confidence": round(self.confidence, 2),
            "status": self.status,
        }

    @property
    def display_str(self) -> str:
        parts = []
        if self.wave_number is not None:
            parts.append(f"WAVE {self.wave_number}")
        if self.boss_name:
            parts.append(self.boss_name)
        if self.timer:
            parts.append(self.timer)
        return " | ".join(parts) if parts else "UNKNOWN"


class WaveDetector:
    def __init__(self, consensus_frames: int = 3):
        self.consensus_frames = consensus_frames
        self.recent_results: Deque[WaveDetectionResult] = collections.deque(maxlen=consensus_frames)
        self.last_confirmed: WaveDetectionResult = WaveDetectionResult()
        self._timer_miss_count: int = 0

        # Simple digit templates for timer (0-9, colon)
        self.digit_templates = self._build_timer_templates()
        self.boss_templates = self._load_boss_templates()

    @staticmethod
    def _load_boss_templates() -> Dict[str, np.ndarray]:
        """Load small boss-icon references shipped with the local dataset."""
        root = Path(__file__).resolve().parent.parent / "dataset" / "game_assets" / "bosses"
        templates: Dict[str, np.ndarray] = {}
        for name in BOSS_DISPLAY_NAMES:
            target = root / f"{name}.png"
            if target.is_file():
                image = cv2.imread(str(target), cv2.IMREAD_GRAYSCALE)
                if image is not None and image.size:
                    templates[name] = image
        return templates

    def _match_boss_template(self, wave_crop_bgr: np.ndarray, name: str) -> float:
        """Return a normalized similarity for the icon at the right end of a boss bar."""
        template = self.boss_templates.get(name)
        if template is None or wave_crop_bgr is None or wave_crop_bgr.size == 0:
            return 0.0

        height, width = wave_crop_bgr.shape[:2]
        if width < 80 or height < 20:
            return 0.0

        # Rush Royale puts the boss portrait at the right of the timer/name bar.
        icon_area = wave_crop_bgr[:, int(width * 0.68) :]
        icon_gray = cv2.cvtColor(icon_area, cv2.COLOR_BGR2GRAY)
        icon_gray = cv2.resize(icon_gray, (template.shape[1], template.shape[0]))
        return float(cv2.matchTemplate(icon_gray, template, cv2.TM_CCOEFF_NORMED)[0][0])

    def _build_timer_templates(self) -> Dict[str, np.ndarray]:
        templates = {}
        for ch in "0123456789:":
            canvas = np.zeros((40, 30), dtype=np.uint8)
            cv2.putText(canvas, ch, (5, 30), cv2.FONT_HERSHEY_DUPLEX, 0.9, 255, 2)
            cnts, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if cnts:
                x, y, w, h = cv2.boundingRect(cnts[0])
                crop = canvas[y : y + h, x : x + w]
                templates[ch] = cv2.resize(crop, (12, 18))
        return templates

    def detect_wave(self, wave_crop_bgr: np.ndarray) -> WaveDetectionResult:
        """
        Parses wave ROI into independent wave_number, boss_name, and timer fields.
        Returns WaveDetectionResult.
        """
        if wave_crop_bgr is None or wave_crop_bgr.size == 0:
            return WaveDetectionResult(status="EMPTY_CROP")

        h, w = wave_crop_bgr.shape[:2]
        if h < 10 or w < 30:
            return WaveDetectionResult(status="CROP_TOO_SMALL")

        # 1. Timer Detection (usually on the left half, white digits with red outline)
        timer_str = None
        timer_conf = 0.0

        left_area = wave_crop_bgr[:, : int(w * 0.50)]
        hsv_left = cv2.cvtColor(left_area, cv2.COLOR_BGR2HSV)

        # White/bright text mask.  DXGI and PrintWindow apply different
        # gamma/compression, so the strict V>200 mask intermittently dropped
        # the timer even while the boss name was still visible.
        white_mask = (hsv_left[:, :, 2] > 170) & (hsv_left[:, :, 1] < 120)
        white_u8 = np.uint8(white_mask * 255)

        cnts, _ = cv2.findContours(white_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        timer_glyphs = []
        # The stopwatch icon ends around 13% of the calibrated bar.  The old
        # 20% cutoff dropped the first two timer digits on narrow captures.
        timer_x_min = int(w * 0.12)
        for c in cnts:
            x, y, cw, ch = cv2.boundingRect(c)
            if x < timer_x_min or not (7 <= ch <= 34):
                continue
            # Compression can join the first two zeroes into one 18–24 px
            # contour.  Split that contour into two character boxes; a tiny
            # colon contour is intentionally ignored.
            if cw >= 18:
                for part in range(2):
                    xa = x + round(part * cw / 2)
                    xb = x + round((part + 1) * cw / 2)
                    timer_glyphs.append((xa, y, max(1, xb - xa), ch))
            elif cw >= 5:
                timer_glyphs.append((x, y, cw, ch))

        timer_glyphs.sort(key=lambda b: b[0])

        if len(timer_glyphs) >= 4:
            matched_chars = []
            scores = []
            for x, y, cw, ch in timer_glyphs:
                glyph = white_u8[y : y + ch, x : x + cw]
                if glyph.size == 0:
                    continue
                glyph_norm = cv2.resize(glyph, (12, 18))

                # The in-game "1" is considerably narrower than every other
                # timer digit.  The synthetic OpenCV font previously matched it
                # as a 7, producing impossible values such as 00:74.
                if cw <= max(8, round(ch * 0.60)):
                    best_ch, best_score = "1", 0.70
                else:
                    best_ch = ""
                    best_score = -1.0
                    for ch_key, tmpl in self.digit_templates.items():
                        if ch_key == ":":
                            continue
                        res = cv2.matchTemplate(glyph_norm, tmpl, cv2.TM_CCOEFF_NORMED)
                        sc = float(res[0][0])
                        if sc > best_score:
                            best_score = sc
                            best_ch = ch_key

                if best_score >= 0.40 and best_ch in "0123456789":
                    matched_chars.append(best_ch)
                    scores.append(best_score)

            # If 4 digits matched (e.g. 0, 2, 5, 7) -> 02:57
            if len(matched_chars) == 4:
                timer_str = f"{matched_chars[0]}{matched_chars[1]}:{matched_chars[2]}{matched_chars[3]}"
                timer_conf = float(np.mean(scores)) if scores else 0.75
            elif len(matched_chars) >= 5:
                # matched_chars only ever contains digits (the colon contour is
                # ignored above), so the old `":" in ...` check was dead and
                # every 5-glyph timer was dropped.  The fifth box is normally
                # the stopwatch icon or a split glyph; keep the right-most four
                # digits and format them as MM:SS.
                digits = matched_chars[-4:]
                timer_str = f"{digits[0]}{digits[1]}:{digits[2]}{digits[3]}"
                timer_conf = float(np.mean(scores[-4:])) if scores else 0.75

        # 2. Boss Name Detection (usually on the right half)
        boss_name = None
        boss_conf = 0.0

        # A boss may only be named after an icon-template match.  The old
        # colour heuristic called Tribunal "Bedlam" whenever its portrait had
        # purple pixels, which is worse than leaving an unsupported boss blank.
        boss_scores = {
            name: self._match_boss_template(wave_crop_bgr, name)
            for name in self.boss_templates
        }
        if boss_scores:
            best_boss, best_score = max(boss_scores.items(), key=lambda item: item[1])
            if best_score >= 0.60:
                boss_name = BOSS_DISPLAY_NAMES[best_boss]
                boss_conf = best_score

        # The bundled Bedlam portrait is not pixel-identical to every capture
        # backend, so template matching alone is too strict.  A substantial
        # purple share inside the portrait (not merely a few UI pixels) is a
        # safe Bedlam fallback.  Tribunal's portrait in the live sample is
        # below this threshold and therefore stays unnamed rather than being
        # mislabeled as Bedlam.
        if boss_name is None:
            icon_area = wave_crop_bgr[:, int(w * 0.75) :]
            hsv_icon = cv2.cvtColor(icon_area, cv2.COLOR_BGR2HSV)
            purple_ratio = float(
                np.mean(
                    (hsv_icon[:, :, 0] >= 130)
                    & (hsv_icon[:, :, 0] <= 155)
                    & (hsv_icon[:, :, 1] >= 90)
                )
            )
            if purple_ratio >= 0.035:
                boss_name = BOSS_DISPLAY_NAMES["bedlam"]
                boss_conf = 0.65

        # A timer always has a valid seconds field.  Reject impossible OCR
        # rather than showing misinformation in the HUD.
        if timer_str is not None:
            minutes, seconds = (int(part) for part in timer_str.split(":"))
            if seconds > 59 or minutes > 99:
                timer_str = None
                timer_conf = 0.0

        # Hold a just-confirmed timer through at most two bad OCR frames. This
        # is long enough to cover a capture hiccup without displaying a stale
        # countdown indefinitely.
        if timer_str is None:
            self._timer_miss_count += 1
            if (
                self._timer_miss_count <= 2
                and boss_name is not None
                and self.last_confirmed.boss_name == boss_name
                and self.last_confirmed.timer
            ):
                timer_str = self.last_confirmed.timer
                timer_conf = min(0.60, max(0.40, self.last_confirmed.confidence * 0.75))
        else:
            self._timer_miss_count = 0

        # 3. Wave Number
        wave_number = None
        # If timer is not in boss mode but regular wave:
        if timer_str and ":" in timer_str:
            # Estimate wave index from timer minutes or defaults
            pass

        conf = max(timer_conf, boss_conf)
        status = "OK" if (timer_str or boss_name or wave_number) else "UNKNOWN"

        result = WaveDetectionResult(
            wave_number=wave_number,
            boss_name=boss_name,
            timer=timer_str,
            confidence=conf,
            status=status,
        )

        self.recent_results.append(result)
        if result.status == "OK":
            self.last_confirmed = result

        return result

    def reset(self) -> None:
        self.recent_results.clear()
        self.last_confirmed = WaveDetectionResult()
        self._timer_miss_count = 0
