"""Rush Royale Match Modifier ('Выберите модификатор') Detector & Advisor.

Uses HSV layout gating + local Windows WinSDK OCR (ru / en) to read the two
in-match modifier cards, score them with Rush Royale combat heuristics, and
return the exact normalized ROI of the best card to click.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

logger = logging.getLogger("ModifierAdvisor")

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    _HAS_CV = True
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore
    np = None  # type: ignore
    _HAS_CV = False

try:
    import winsdk.windows.globalization as _wgl  # type: ignore
    import winsdk.windows.graphics.imaging as _wimg  # type: ignore
    import winsdk.windows.media.ocr as _wocr  # type: ignore
    import winsdk.windows.storage.streams as _wst  # type: ignore
    _HAS_WINSDK_OCR = True
except Exception:  # pragma: no cover
    _HAS_WINSDK_OCR = False

LEFT_CARD_CLICK_ROI = (0.10, 0.28, 0.35, 0.19)
RIGHT_CARD_CLICK_ROI = (0.55, 0.28, 0.35, 0.19)
_LEFT_TEXT_ROI = (0.065, 0.365, 0.415, 0.115)
_RIGHT_TEXT_ROI = (0.520, 0.365, 0.415, 0.115)


@dataclass
class ModifierChoiceResult:
    detected: bool = False
    best_side: str = "right"
    roi: Tuple[float, float, float, float] = RIGHT_CARD_CLICK_ROI
    left_text: str = ""
    right_text: str = ""
    left_score: float = 0.0
    right_score: float = 0.0
    reasons: List[str] = field(default_factory=list)


_POSITIVE_RULES: Tuple[Tuple[str, float, str], ...] = (
    (r"повыс\w*\s+ранг|ранг\w*\s+слиян|merge\s*rank|rank\s*up", 45.0, "rank_up"),
    (r"призыва\w*\s+(?:нов\w*\s+)?пешк|spawn\w*\s+(?:a\s+)?(?:new\s+)?pawn|random\s+pawn", 42.0, "free_spawn"),
    (r"скопир|копиру\w*|copy|duplicate", 32.0, "copy_pawn"),
    (r"скорост\w*\s+атак|attack\s*speed|атаку\w*\s+быстр|быстрее\s+атак|faster", 32.0, "attack_speed"),
    (r"критическ\w*|шанс\w*\s+крит|crit(?:ical)?", 30.0, "crit"),
    (r"урон\w*\s+пеш|повыша\w*\s+урон|увелич\w*\s+урон|\+?\d+%?\s*(?:к\s+)?урон|damage\s+bonus|pawn\s+damage", 28.0, "damage_up"),
    (r"маны?|доп\w*\s+ман|снижа\w*\s+стоим|дешевл|mana|summon\s+cost", 26.0, "mana_econ"),
    (r"босс\w*|boss", 18.0, "boss_synergy"),
    (r"минибосс|mini[-\s]?boss", 14.0, "miniboss"),
    (r"оглуш|stun|замедл|slow|брон|armor", 18.0, "control_shred"),
    (r"перезаряд|cooldown|геро|hero", 20.0, "hero_cd"),
    (r"клетк|грибн|амулет|tile|enchant|square", 15.0, "board_tile"),
    (r"слияни|merge", 14.0, "merge_synergy"),
)

_NEGATIVE_RULES: Tuple[Tuple[str, float, str], ...] = (
    (r"теря\w*|уменьша\w*\s+урон|снижа\w*\s+урон|меньше\s+урон|reduce\w*\s+damage", -32.0, "damage_down"),
    (r"дорож|увелич\w*\s+стоим|меньше\s+ман|cost\s+more|less\s+mana", -28.0, "mana_tax"),
    (r"враг\w*\s+быстр|монстр\w*\s+быстр|больше\s+здоров|enemy\s+speed|more\s+health", -26.0, "enemy_buff"),
    (r"проклина|отключа|заморажив\w*\s+пеш|stun\w*\s+your|silence|disable", -30.0, "self_curse"),
)


def extract_viewport(
    frame: Optional[Any],
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> Optional[Any]:
    if not _HAS_CV or frame is None or not hasattr(frame, "shape") or getattr(frame, "size", 0) == 0:
        return None
    fh, fw = frame.shape[:2]
    if fh < 120 or fw < 80:
        return None
    if viewport_offset and len(viewport_offset) == 4:
        vx, vy, vw, vh = [int(v) for v in viewport_offset]
        if vw > 40 and vh > 40 and vx >= 0 and vy >= 0 and (vx + vw) <= fw and (vy + vh) <= fh:
            return frame[vy : vy + vh, vx : vx + vw]
    if (fw / float(fh)) > 0.70:
        game_w = int(fh * (9.0 / 16.0))
        if 40 < game_w <= fw:
            vx = (fw - game_w) // 2
            return frame[:, vx : vx + game_w]
    return frame


def _card_color_fraction(hsv: Any, roi: Tuple[float, float, float, float]) -> float:
    """Fraction of pixels matching purple OR blue Rush Royale modifier card backgrounds."""
    h, w = hsv.shape[:2]
    rx, ry, rw, rh = roi
    x1, y1 = max(0, int(rx * w)), max(0, int(ry * h))
    x2, y2 = min(w, int((rx + rw) * w)), min(h, int((ry + rh) * h))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    sub = hsv[y1:y2, x1:x2]
    purple_mask = (sub[:, :, 0] >= 130) & (sub[:, :, 0] <= 168)
    blue_mask = (sub[:, :, 0] >= 92) & (sub[:, :, 0] <= 129)
    mask = (purple_mask | blue_mask) & (sub[:, :, 1] >= 65) & (sub[:, :, 2] >= 85)
    return float(np.mean(mask))


def _yellow_fraction(hsv: Any, roi: Tuple[float, float, float, float]) -> float:
    h, w = hsv.shape[:2]
    rx, ry, rw, rh = roi
    x1, y1 = max(0, int(rx * w)), max(0, int(ry * h))
    x2, y2 = min(w, int((rx + rw) * w)), min(h, int((ry + rh) * h))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    sub = hsv[y1:y2, x1:x2]
    mask = (sub[:, :, 0] >= 15) & (sub[:, :, 0] <= 34) & (sub[:, :, 1] >= 120) & (sub[:, :, 2] >= 130)
    return float(np.mean(mask))


def is_modifier_choice_modal(
    frame: Optional[Any],
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> bool:
    """True when the in-match 'Выберите модификатор:' two-card overlay is visible."""
    vp = extract_viewport(frame, viewport_offset)
    if vp is None:
        return False
    try:
        hsv = cv2.cvtColor(vp, cv2.COLOR_BGR2HSV)
    except Exception:
        return False
    card_l = _card_color_fraction(hsv, (0.08, 0.28, 0.39, 0.20))
    card_r = _card_color_fraction(hsv, (0.53, 0.28, 0.39, 0.20))
    if card_l < 0.54 or card_r < 0.54:
        return False
    summon_y = _yellow_fraction(hsv, (0.41, 0.84, 0.18, 0.05))
    return summon_y >= 0.20


def score_modifier_text(text: str) -> Tuple[float, List[str]]:
    """Heuristic desirability score for a Rush Royale modifier description."""
    norm = " ".join(str(text or "").lower().split())
    if not norm:
        return 0.0, []

    score = 0.0
    hits: List[str] = []
    for pattern, weight, tag in _POSITIVE_RULES:
        if re.search(pattern, norm):
            score += weight
            hits.append(f"{tag}(+{int(weight)})")

    for pattern, penalty, tag in _NEGATIVE_RULES:
        if re.search(pattern, norm):
            score += penalty
            hits.append(f"{tag}({int(penalty)})")

    # Small reward for multi-unit / percentage scale when overall modifier is helpful
    if score > 0:
        pct_matches = [int(m) for m in re.findall(r"(\d+)\s*%", norm)]
        if pct_matches:
            bonus = min(15.0, max(pct_matches) * 0.25)
            score += bonus
        count_matches = [int(m) for m in re.findall(r"\b(\d+)\s+(?:пеш\w*|pawn\w*)", norm)]
        if count_matches:
            score += min(12.0, max(count_matches) * 3.0)

    return round(score, 2), hits


async def _ocr_winsdk_async(bgr: Any) -> str:
    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        return ""
    stream = _wst.InMemoryRandomAccessStream()
    writer = _wst.DataWriter(stream)
    writer.write_bytes(buf.tobytes())
    await writer.store_async()
    stream.seek(0)
    decoder = await _wimg.BitmapDecoder.create_async(stream)
    sbmp = await decoder.get_software_bitmap_async()

    best_text = ""
    for tag in ("ru", "en-US"):
        try:
            engine = _wocr.OcrEngine.try_create_from_language(_wgl.Language(tag))
            if engine is None:
                continue
            res = await engine.recognize_async(sbmp)
            txt = " ".join((res.text or "").split())
            if len(txt) > len(best_text):
                best_text = txt
            if tag == "ru" and len(txt) >= 12:
                return txt
        except Exception:
            continue
    return best_text


def read_crop_text(bgr: Optional[Any]) -> str:
    """Runs local WinSDK OCR safely on a small BGR crop without crashing UI threads."""
    if not _HAS_CV or not _HAS_WINSDK_OCR or bgr is None or getattr(bgr, "size", 0) == 0:
        return ""
    try:
        up = cv2.resize(bgr, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        box = {"text": ""}

        def _runner() -> None:
            try:
                box["text"] = asyncio.run(_ocr_winsdk_async(up))
            except Exception as exc:
                logger.debug("WinSDK OCR worker error: %s", exc)

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join(timeout=1.5)
        return box["text"]
    except Exception:
        return ""


def choose_best_modifier(
    frame: Optional[Any],
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> ModifierChoiceResult:
    """Detects the modifier selection overlay and chooses the higher-value buff card."""
    vp = extract_viewport(frame, viewport_offset)
    if vp is None or not is_modifier_choice_modal(vp, viewport_offset=None):
        return ModifierChoiceResult(detected=False)

    h, w = vp.shape[:2]

    def _crop(roi: Tuple[float, float, float, float]) -> Any:
        rx, ry, rw, rh = roi
        x1, y1 = max(0, int(rx * w)), max(0, int(ry * h))
        x2, y2 = min(w, int((rx + rw) * w)), min(h, int((ry + rh) * h))
        return vp[y1:y2, x1:x2]

    left_text = read_crop_text(_crop(_LEFT_TEXT_ROI))
    right_text = read_crop_text(_crop(_RIGHT_TEXT_ROI))
    left_score, left_hits = score_modifier_text(left_text)
    right_score, right_hits = score_modifier_text(right_text)

    if right_score > left_score:
        best_side = "right"
        best_roi = RIGHT_CARD_CLICK_ROI
        reasons = right_hits or ["higher_score_right"]
    else:
        best_side = "left"
        best_roi = LEFT_CARD_CLICK_ROI
        reasons = left_hits or ["default_left_or_higher_score"]

    return ModifierChoiceResult(
        detected=True,
        best_side=best_side,
        roi=best_roi,
        left_text=left_text,
        right_text=right_text,
        left_score=left_score,
        right_score=right_score,
        reasons=reasons,
    )
