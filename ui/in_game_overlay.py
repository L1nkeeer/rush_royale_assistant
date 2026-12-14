"""
In-game transparent tactical HUD overlay directly over the game window (WinRR.exe).
RUSHCODE visual system: obsidian frosted glass (LRU-cached QPixmap panels with
deterministic grain, specular highlight & inner rim) + segmented/interrupted neon
contours + JetBrains Mono tabular telemetry — zero QGraphicsBlurEffect and < 2 ms paint.
"""

from __future__ import annotations

from collections import OrderedDict
import logging
import math
import os
import time
from typing import Any, Callable, Dict, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import QWidget

from ai.archetypes import ArchetypeEngine
from ui.native_overlay import NativeOverlayProxy, _HAVE_NATIVE_OVERLAY

try:
    from game.combat_tracker import find_emergency_dodge_move as _find_emergency_dodge_move
except Exception:
    _find_emergency_dodge_move = None  # type: ignore[assignment]

logger = logging.getLogger("InGameOverlay")

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
    import psutil
    import win32con
    import win32gui

    _user32 = ctypes.windll.user32

WDA_EXCLUDEFROMCAPTURE = 0x00000011

ROW_LETTERS = ["A", "B", "C", "D", "E"]
_ROW_INDEX = {ch: i for i, ch in enumerate(ROW_LETTERS)}

_KEYSTONE_UNITS = frozenset(
    (
        "cultist",
        "inquisitor",
        "monk",
        "bladedancer",
        "blade_dancer",
        "demonhunter",
        "demon_hunter",
        "bruiser",
        "boreas",
        "tesla",
        "zealot",
        "riding_hood",
    )
)

_ARCHETYPE_SHORT: Dict[str, str] = {
    "CULTIST": "Крест",
    "BLADE_DANCER": "Сетка",
    "INQUISITOR": "Инкв",
    "MONK": "Монах",
    "DEMON_HUNTER": "ДХ",
}

# RUSHCODE semantic neon palette
_NEON_MINT = QColor("#8FE8CC")
_NEON_GREEN = QColor("#34D399")
_NEON_AMBER = QColor("#EAB308")
_NEON_CORAL = QColor("#F05252")
_NEON_PURPLE = QColor("#A78BFA")
_NEON_PINK = QColor("#F472B6")
_NEON_ORANGE = QColor("#FB923C")
_NEON_SKY = QColor("#38BDF8")

_INK_PRIMARY = QColor("#E6F0EC")
_INK_SECONDARY = QColor("#7C918B")
_INK_DANGER = QColor(254, 215, 215, 245)
_INK_WARN = QColor(254, 243, 199, 245)

_GLASS_DEFAULT_ACCENT = QColor(143, 232, 204, 72)
_GLASS_MUTED_ACCENT = QColor(124, 145, 139, 56)
_TRACK_DARK = QColor(20, 32, 30, 175)
_COL_RING_IDLE = QColor(124, 145, 139, 96)
_COL_SYNERGY = QColor(143, 232, 204, 75)
_COL_ARROW_BACKING = QColor(5, 8, 8, 175)
_COL_WHITE_PULSE = QColor(246, 255, 251, 245)

_MERGE_PALETTE: Dict[str, Tuple[QColor, QColor]] = {
    "standard": (_NEON_MINT, _COL_ARROW_BACKING),
    "portal_swap": (_NEON_PURPLE, _COL_ARROW_BACKING),
    "mime_merge": (_NEON_PURPLE, _COL_ARROW_BACKING),
    "dryad_upgrade": (_NEON_GREEN, _COL_ARROW_BACKING),
    "harlequin_copy": (_NEON_PURPLE, _COL_ARROW_BACKING),
    "scrapper_consume": (_NEON_PINK, _COL_ARROW_BACKING),
    "dragon_consume": (_NEON_ORANGE, _COL_ARROW_BACKING),
    "shaman_boost": (_NEON_AMBER, _COL_ARROW_BACKING),
}
_MERGE_DEFAULT: Tuple[QColor, QColor] = (_NEON_MINT, _COL_ARROW_BACKING)

_MERGE_GLYPH: Dict[str, str] = {
    "dryad_upgrade": "+1",
    "scrapper_consume": "×",
    "dragon_consume": "×",
    "portal_swap": "⇄",
    "harlequin_copy": "◈",
    "mime_merge": "◈",
    "shaman_boost": "✦",
}

_DASH_FLOW = (8.0, 5.0)
_DASH_TELEMETRY = (10.0, 4.0, 2.0, 4.0)
_DASH_SUBTLE = (5.0, 5.0)

_GLASS_CACHE_MAX = 64
_GLASS_PAD = 4


def calc_available_summons(mana: Optional[int], start_cost: Optional[int] = None) -> int:
    """Calculates how many summons can be bought with current mana."""
    if mana is None or mana <= 0:
        return 0
    cost = max(10, int(start_cost or 100))
    m = int(mana)
    count = 0
    while m >= cost:
        m -= cost
        cost += 10
        count += 1
        if count >= 15:
            break
    return count


def _quantize_alpha(alpha: int) -> int:
    return max(0, min(255, (int(alpha) // 8) * 8))


def _format_compact_number(val: float) -> str:
    if val >= 1_000_000.0:
        return f"{val / 1_000_000.0:.1f}M"
    if val >= 1_000.0:
        return f"{val / 1_000.0:.0f}k"
    return f"{val:.0f}"


def _norm_unit(raw: Any) -> str:
    return str(raw or "").strip().lower().replace("_", "").replace("-", "")


class InGameTacticalOverlay(QWidget):
    """Transparent click-through overlay projecting RUSHCODE neon tactical HUD over WinRR.exe."""

    def __init__(self, config: Any, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.config = config
        self._target_hwnd: int = 0
        self._session_active: bool = False
        self._recommendation: Any = None
        self._recommendations: list[Any] = []
        self._state: Any = None
        self._calib: Any = None
        self._viewport_offset: Optional[Tuple[int, int, int, int]] = None
        self._last_target_geom: Optional[Tuple[int, int, int, int]] = None
        self._click_through_applied: bool = False
        self._capture_excluded_hwnd: int = 0
        self._last_sync_error_at: float = 0.0
        self._anim_phase: float = 0.0

        self._archetype_engine = ArchetypeEngine()
        self._font_family = self._select_mono_font_family()
        self._fonts: Dict[Tuple[int, bool], QFont] = {}
        self._font_metrics: Dict[Tuple[int, bool], QFontMetricsF] = {}
        for pt in (7, 8, 9, 10):
            for is_bold in (False, True):
                weight = QFont.Weight.Bold if is_bold else QFont.Weight.DemiBold
                f = QFont(self._font_family, pt, weight)
                f.setStyleHint(QFont.StyleHint.Monospace)
                f.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
                self._fonts[(pt, is_bold)] = f
                self._font_metrics[(pt, is_bold)] = QFontMetricsF(f)

        self._pen_cache: Dict[Tuple[Any, ...], QPen] = {}
        self._alpha_cache: Dict[Tuple[int, int], QColor] = {}
        self._text_w_cache: Dict[Tuple[str, int, bool], float] = {}
        self._arrow_cache: Dict[Tuple[int, ...], Tuple[QPainterPath, QPointF, QPointF, QPointF, QPointF, QPolygonF]] = {}
        self._bracket_cache: Dict[Tuple[int, int, int, bool], Tuple[QPainterPath, Optional[QPainterPath]]] = {}
        self._glass_cache: OrderedDict[Tuple[Any, ...], QPixmap] = OrderedDict()
        self._stroke_cache: OrderedDict[Tuple[Any, ...], Any] = OrderedDict()
        self._glass_cache_hits: int = 0
        self._glass_cache_misses: int = 0
        self._noise_tile: QPixmap = self._build_noise_tile()
        self._keystone_notch_pm: QPixmap = self._build_keystone_notch_pm()

        self._geom_cache_key: Optional[Tuple[Any, ...]] = None
        self._geom_cache_val: Optional[Tuple[Any, ...]] = None
        self._state_cache_key: Optional[Tuple[Any, ...]] = None
        self._state_cache_val: Optional[Dict[str, Any]] = None
        self._plan_cache_key: Optional[Tuple[Any, ...]] = None
        self._plan_cache_val: Optional[Tuple[Any, ...]] = None
        self._synergy_path_key: Optional[Tuple[Any, ...]] = None
        self._synergy_path_val: Optional[Tuple[QPixmap, int, int]] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._geom_timer = QTimer(self)
        self._geom_timer.setInterval(90)
        self._geom_timer.timeout.connect(self._sync_geometry)
        self._geom_timer.start()

        # Hard cap at <= 30 FPS (34 ms interval ~ 29.4 Hz); stops automatically when idle
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(34)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._native_proxy: Optional[NativeOverlayProxy] = None
        if (
            _HAVE_NATIVE_OVERLAY
            and IS_WINDOWS
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
            and bool(getattr(config, "use_native_overlay", True))
        ):
            self._native_proxy = NativeOverlayProxy(config)

    @staticmethod
    def _select_mono_font_family() -> str:
        try:
            families = {f.lower(): f for f in QFontDatabase.families()}
            for candidate in ("jetbrains mono", "consolas", "cascadia mono", "segoe ui"):
                if candidate in families:
                    return families[candidate]
        except Exception:
            pass
        return "Segoe UI"

    @staticmethod
    def _build_noise_tile() -> QPixmap:
        """Generates a deterministic 64x64 frosted grain tile (alpha 6..10) once in __init__."""
        img = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        seed = 0x5F3759DF
        for y in range(64):
            for x in range(64):
                seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
                tone = 190 + ((seed >> 16) % 66)  # soft cool-mint frosted specks
                alpha = 6 + ((seed >> 24) % 5)    # strictly 6..10
                img.setPixelColor(x, y, QColor(tone, min(255, tone + 8), min(255, tone + 4), alpha))
        return QPixmap.fromImage(img)

    def _font(self, pt: int, bold: bool = True) -> QFont:
        clamped = 7 if pt <= 7 else (10 if pt >= 10 else pt)
        return self._fonts[(clamped, bool(bold))]

    def _text_width(self, text: str, pt: int, bold: bool = True) -> float:
        clamped = 7 if pt <= 7 else (10 if pt >= 10 else pt)
        key = (text, clamped, bool(bold))
        cached = self._text_w_cache.get(key)
        if cached is not None:
            return cached
        if len(self._text_w_cache) >= 512:
            self._text_w_cache.clear()
        val = self._font_metrics[(clamped, bool(bold))].horizontalAdvance(text)
        self._text_w_cache[key] = val
        return val

    def _pen(
        self,
        color: QColor,
        width: float,
        style: Qt.PenStyle = Qt.PenStyle.SolidLine,
        cap: Qt.PenCapStyle = Qt.PenCapStyle.RoundCap,
    ) -> QPen:
        w_q = max(10, int(round(width * 10.0)))
        key = (0, int(color.rgba()), w_q, int(style.value), int(cap.value))
        cached = self._pen_cache.get(key)
        if cached is not None:
            return cached
        if len(self._pen_cache) >= 512:
            self._pen_cache.clear()
        pen = QPen(color, w_q / 10.0, style, cap)
        self._pen_cache[key] = pen
        return pen

    def _dashed_pen(
        self,
        color: QColor,
        width: float,
        pattern: Tuple[float, ...],
        dash_offset: float,
        cap: Qt.PenCapStyle = Qt.PenCapStyle.RoundCap,
    ) -> QPen:
        w_q = max(10, int(round(width * 10.0)))
        cycle = max(1.0, sum(pattern))
        off_q = int(round((dash_offset % cycle) * 2.0))
        key = (1, int(color.rgba()), w_q, pattern, off_q, int(cap.value))
        cached = self._pen_cache.get(key)
        if cached is not None:
            return cached
        if len(self._pen_cache) >= 512:
            self._pen_cache.clear()
        pen = QPen(color, w_q / 10.0, Qt.PenStyle.CustomDashLine, cap)
        pen.setDashPattern(list(pattern))
        pen.setDashOffset(off_q * 0.5)
        self._pen_cache[key] = pen
        return pen

    def _color_alpha(self, base: QColor, alpha: int) -> QColor:
        a_q = _quantize_alpha(alpha)
        key = (int(base.rgb()), a_q)
        cached = self._alpha_cache.get(key)
        if cached is not None:
            return cached
        if len(self._alpha_cache) >= 256:
            self._alpha_cache.clear()
        col = QColor(base.red(), base.green(), base.blue(), a_q)
        self._alpha_cache[key] = col
        return col

    def _get_frosted_panel(
        self,
        w: float,
        h: float,
        radius: float,
        accent: QColor,
        text: str = "",
        text_color: Optional[QColor] = None,
        font_pt: int = 7,
        bold: bool = True,
    ) -> Tuple[QPixmap, int]:
        """Returns LRU-cached pre-baked frosted glass panel QPixmap (optionally with baked label text)."""
        w_i = max(12, int(round(w / 2.0) * 2))
        h_i = max(10, int(round(h / 2.0) * 2))
        r_i = max(2, min(min(w_i, h_i) // 2, int(round(radius))))
        t_rgba = int(text_color.rgba()) if (text and text_color is not None) else 0
        key = (w_i, h_i, r_i, int(accent.rgba()), text, t_rgba, font_pt if text else 0, bool(bold) if text else False)
        cached = self._glass_cache.get(key)
        if cached is not None:
            self._glass_cache.move_to_end(key)
            self._glass_cache_hits += 1
            return cached, _GLASS_PAD

        self._glass_cache_misses += 1
        pad = _GLASS_PAD
        pm = QPixmap(w_i + pad * 2, h_i + pad * 2)
        pm.fill(Qt.GlobalColor.transparent)

        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body = QRectF(float(pad), float(pad), float(w_i), float(h_i))

        # Concentric soft outer halo / ambient shadow baked into pixmap
        for step, (spread, dark_a, acc_a) in enumerate(((3.0, 42, 16), (2.0, 62, 26), (1.0, 82, 38))):
            halo_rect = body.adjusted(-spread, -spread + 0.5, spread, spread + 0.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(2, 4, 4, dark_a))
            p.drawRoundedRect(halo_rect, r_i + spread, r_i + spread)
            if step == 2 and acc_a > 0:
                p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), acc_a))
                p.drawRoundedRect(halo_rect, r_i + spread, r_i + spread)

        clip_path = QPainterPath()
        clip_path.addRoundedRect(body, float(r_i), float(r_i))
        p.save()
        p.setClipPath(clip_path)

        # Obsidian vertical gradient (matching ui_prototype/src/index.css)
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor(14, 22, 21, 215))
        grad.setColorAt(1.0, QColor(5, 8, 8, 226))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRect(body)

        # Subtle top accent mist wash inside frosted glass
        tint_grad = QLinearGradient(body.topLeft(), QPointF(body.left(), body.top() + body.height() * 0.55))
        tint_grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 26))
        tint_grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.setBrush(tint_grad)
        p.drawRect(body)

        # Frosted micro-noise texture baked once into QPixmap
        p.drawTiledPixmap(body, self._noise_tile)

        # Top 1px specular glass highlight
        p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        inset_x = min(body.width() * 0.25, max(3.0, r_i * 0.65))
        p.drawLine(QPointF(body.left() + inset_x, body.top() + 0.7), QPointF(body.right() - inset_x, body.top() + 0.7))
        p.restore()

        # Inner colored rim + outer hairline border
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 110 if accent.alpha() > 140 else 72), 1.0))
        p.drawRoundedRect(body.adjusted(0.6, 0.6, -0.6, -0.6), max(1.0, r_i - 0.6), max(1.0, r_i - 0.6))
        p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        p.drawRoundedRect(body, float(r_i), float(r_i))

        if text and text_color is not None:
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setFont(self._font(font_pt, bold=bold))
            p.setPen(text_color)
            p.drawText(body, Qt.AlignmentFlag.AlignCenter, text)

        p.end()

        self._glass_cache[key] = pm
        while len(self._glass_cache) > _GLASS_CACHE_MAX:
            self._glass_cache.popitem(last=False)
        return pm, pad

    @staticmethod
    def _build_keystone_notch_pm() -> QPixmap:
        """Pre-bakes the subtle top-left gold keystone corner notch once in __init__."""
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(QPointF(4.0, 12.0))
        path.lineTo(QPointF(4.0, 4.0))
        path.lineTo(QPointF(12.0, 4.0))
        p.setPen(QPen(QColor(234, 179, 8, 52), 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)
        p.setPen(QPen(QColor(234, 179, 8, 208), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)
        p.end()
        return pm

    def _put_stroke_cache(self, key: Tuple[Any, ...], val: Any) -> None:
        self._stroke_cache[key] = val
        while len(self._stroke_cache) > 96:
            self._stroke_cache.popitem(last=False)

    def _get_status_pill_pixmap(
        self,
        w_i: int,
        h_i: int,
        accent: QColor,
        dot_col: QColor,
        status_text: str,
    ) -> Tuple[QPixmap, int]:
        """LRU-cached frosted top-left status pill (dot + label) stored in _glass_cache."""
        key = ("status_pill", w_i, h_i, int(accent.rgba()), int(dot_col.rgba()), status_text)
        cached = self._glass_cache.get(key)
        if cached is not None:
            self._glass_cache.move_to_end(key)
            self._glass_cache_hits += 1
            return cached, _GLASS_PAD

        base_pm, pad = self._get_frosted_panel(w_i, h_i, 11.0, accent)
        # Do not count inner base panel lookup separately as an extra cache hit distortion; render into composite
        pm = base_pm.copy()
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot_col)
        p.drawEllipse(QPointF(pad + 10.0, pad + h_i * 0.5), 3.0, 3.0)
        p.setFont(self._font(7, bold=True))
        p.setPen(_INK_PRIMARY)
        p.drawText(
            QRectF(pad + 17.0, float(pad), w_i - 22.0, float(h_i)),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            status_text,
        )
        p.end()
        self._glass_cache[key] = pm
        while len(self._glass_cache) > _GLASS_CACHE_MAX:
            self._glass_cache.popitem(last=False)
        return pm, pad

    def _get_opp_pill_pixmap(
        self,
        w_i: int,
        h_i: int,
        accent: QColor,
        mana_str: str,
        prog_q: int,
        opp_ready: bool,
        cd_str: str,
    ) -> Tuple[QPixmap, int]:
        """LRU-cached frosted top-right opponent pill (mana + hero charge bar + CD) stored in _glass_cache."""
        key = ("opp_pill", w_i, h_i, int(accent.rgba()), mana_str, prog_q, opp_ready, cd_str)
        cached = self._glass_cache.get(key)
        if cached is not None:
            self._glass_cache.move_to_end(key)
            self._glass_cache_hits += 1
            return cached, _GLASS_PAD

        base_pm, pad = self._get_frosted_panel(w_i, h_i, 11.0, accent)
        pm = base_pm.copy()
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setFont(self._font(7, bold=True))
        p.setPen(_INK_PRIMARY)
        p.drawText(
            QRectF(pad + 9.0, float(pad), 64.0, float(h_i)),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            mana_str,
        )
        bar_x = pad + 74.0
        bar_w = 40.0
        bar_y = pad + h_i * 0.5 - 1.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_TRACK_DARK)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 3.0), 1.5, 1.5)
        if prog_q > 0:
            p.setBrush(_NEON_AMBER if opp_ready else _NEON_MINT)
            p.drawRoundedRect(QRectF(bar_x, bar_y, max(4.0, bar_w * (prog_q / 20.0)), 3.0), 1.5, 1.5)
        if cd_str:
            p.setFont(self._font(7, bold=False))
            p.setPen(_INK_SECONDARY)
            p.drawText(
                QRectF(pad + w_i - 22.0, float(pad), 18.0, float(h_i)),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                cd_str,
            )
        p.end()
        self._glass_cache[key] = pm
        while len(self._glass_cache) > _GLASS_CACHE_MAX:
            self._glass_cache.popitem(last=False)
        return pm, pad

    def _get_shred_pill_pixmap(
        self,
        w_i: int,
        h_i: int,
        shred_col: QColor,
        shred_int: int,
        text_col: QColor,
    ) -> Tuple[QPixmap, int]:
        """LRU-cached frosted top-center boss armor shred pill stored in _glass_cache."""
        key = ("shred_pill", w_i, h_i, int(shred_col.rgba()), shred_int)
        cached = self._glass_cache.get(key)
        if cached is not None:
            self._glass_cache.move_to_end(key)
            self._glass_cache_hits += 1
            return cached, _GLASS_PAD

        base_pm, pad = self._get_frosted_panel(w_i, h_i, 11.0, shred_col)
        pm = base_pm.copy()
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        track_w = w_i - 18.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_TRACK_DARK)
        p.drawRoundedRect(QRectF(pad + 9.0, pad + h_i - 4.5, track_w, 2.0), 1.0, 1.0)
        fill_w = max(5.0, track_w * min(1.0, shred_int / 80.0))
        seg_path = QPainterPath(QPointF(pad + 9.5, pad + h_i - 3.5))
        seg_path.lineTo(QPointF(pad + 9.5 + fill_w - 1.0, pad + h_i - 3.5))
        self._draw_segmented_neon_path(p, seg_path, shred_col, 2.0, (6.0, 3.0), 0.0, bloom_scale=0.6)
        p.setFont(self._font(7, bold=True))
        p.setPen(text_col)
        p.drawText(
            QRectF(float(pad), pad + 1.0, float(w_i), h_i - 5.0),
            Qt.AlignmentFlag.AlignCenter,
            f"БРОНЯ -{shred_int}%",
        )
        p.end()
        self._glass_cache[key] = pm
        while len(self._glass_cache) > _GLASS_CACHE_MAX:
            self._glass_cache.popitem(last=False)
        return pm, pad

    def _draw_frosted_pill(
        self,
        painter: QPainter,
        rect: QRectF,
        accent: QColor,
        text: str,
        text_color: QColor,
        font_pt: int = 7,
        bold: bool = True,
        radius: Optional[float] = None,
    ) -> None:
        r = rect.height() * 0.5 if radius is None else radius
        pm, pad = self._get_frosted_panel(
            rect.width(),
            rect.height(),
            r,
            accent,
            text=text,
            text_color=text_color,
            font_pt=font_pt,
            bold=bold,
        )
        painter.drawPixmap(int(round(rect.left() - pad)), int(round(rect.top() - pad)), pm)

    def _draw_segmented_hbar(
        self,
        painter: QPainter,
        x: float,
        y: float,
        track_w: float,
        ratio: float,
        color: QColor,
        off_q: int,
    ) -> None:
        """Draws a pre-baked thin horizontal track + segmented neon bar from _stroke_cache."""
        tw_i = max(12, int(round(track_w)))
        rat_q = max(0, min(40, int(round(ratio * 40.0))))
        key = ("hbar", tw_i, rat_q, int(color.rgba()), off_q)
        pad = 5
        pm = self._stroke_cache.get(key)
        if pm is None:
            pm = QPixmap(tw_i + pad * 2, 12)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_TRACK_DARK)
            p.drawRoundedRect(QRectF(float(pad), 4.5, float(tw_i), 3.0), 1.5, 1.5)
            if rat_q > 0:
                fw = max(6.0, tw_i * (rat_q / 40.0))
                bar_p = QPainterPath(QPointF(pad + 1.5, 6.0))
                bar_p.lineTo(QPointF(pad + fw - 1.5, 6.0))
                self._draw_segmented_neon_path(p, bar_p, color, 2.3, _DASH_FLOW, float(off_q), bloom_scale=0.75)
            p.end()
            self._put_stroke_cache(key, pm)
        else:
            self._stroke_cache.move_to_end(key)
        painter.drawPixmap(int(round(x - pad)), int(round(y - 4.5)), pm)

    def _draw_segmented_neon_path(
        self,
        painter: QPainter,
        path: QPainterPath,
        color: QColor,
        core_w: float,
        pattern: Tuple[float, ...] = _DASH_FLOW,
        dash_offset: float = 0.0,
        bloom_scale: float = 1.0,
    ) -> None:
        bloom_a = max(32, min(72, int(round(62 * (color.alpha() / 255.0) * bloom_scale))))
        bloom_col = self._color_alpha(color, bloom_a)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._dashed_pen(bloom_col, max(4.8, min(7.0, core_w + 3.4)), pattern, dash_offset))
        painter.drawPath(path)

        core_col = self._color_alpha(color, max(120, color.alpha()))
        painter.setPen(self._dashed_pen(core_col, max(1.6, min(2.8, core_w)), pattern, dash_offset))
        painter.drawPath(path)

    def _draw_segmented_neon_rect(
        self,
        painter: QPainter,
        rect: QRectF,
        color: QColor,
        radius: float = 7.0,
        core_w: float = 1.9,
        pattern: Tuple[float, ...] = _DASH_TELEMETRY,
        dash_offset: float = 0.0,
    ) -> None:
        w_i = max(12, int(round(rect.width())))
        h_i = max(12, int(round(rect.height())))
        r_i = max(2, int(round(radius)))
        cycle = max(1.0, sum(pattern))
        off_q = int(round((dash_offset % cycle)))
        split_strips = w_i > 120 and h_i > 120
        key = ("rect", w_i, h_i, r_i, int(color.rgba()), int(round(core_w * 10)), pattern, off_q, split_strips)
        cached = self._stroke_cache.get(key)
        pad = 5
        if cached is None:
            full_w = w_i + pad * 2
            full_h = h_i + pad * 2
            pm = QPixmap(full_w, full_h)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            body = QRectF(float(pad), float(pad), float(w_i), float(h_i))
            bloom_a = max(32, min(68, int(round(56 * (color.alpha() / 255.0)))))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(self._dashed_pen(self._color_alpha(color, bloom_a), min(6.5, core_w + 3.2), pattern, float(off_q)))
            p.drawRoundedRect(body, float(r_i), float(r_i))
            p.setPen(self._dashed_pen(self._color_alpha(color, max(120, color.alpha())), max(1.5, core_w), pattern, float(off_q)))
            p.drawRoundedRect(body, float(r_i), float(r_i))
            p.end()
            if split_strips:
                strip = 16
                mid_h = max(1, full_h - strip * 2)
                cached = (
                    strip,
                    full_w,
                    full_h,
                    pm.copy(0, 0, full_w, strip),
                    pm.copy(0, full_h - strip, full_w, strip),
                    pm.copy(0, strip, strip, mid_h),
                    pm.copy(full_w - strip, strip, strip, mid_h),
                )
            else:
                cached = pm
            self._put_stroke_cache(key, cached)
        else:
            self._stroke_cache.move_to_end(key)

        x0 = int(round(rect.left() - pad))
        y0 = int(round(rect.top() - pad))
        if isinstance(cached, tuple):
            strip, full_w, full_h, top_pm, bot_pm, left_pm, right_pm = cached
            painter.drawPixmap(x0, y0, top_pm)
            painter.drawPixmap(x0, y0 + full_h - strip, bot_pm)
            painter.drawPixmap(x0, y0 + strip, left_pm)
            painter.drawPixmap(x0 + full_w - strip, y0 + strip, right_pm)
        else:
            painter.drawPixmap(x0, y0, cached)

    def _get_corner_bracket_paths(self, w: float, h: float, clen: float, with_edge_ticks: bool) -> Tuple[QPainterPath, Optional[QPainterPath]]:
        w_i = int(round(w))
        h_i = int(round(h))
        c_i = int(round(clen))
        key = (w_i, h_i, c_i, bool(with_edge_ticks))
        cached = self._bracket_cache.get(key)
        if cached is not None:
            return cached
        p = QPainterPath()
        p.moveTo(0.0, float(c_i)); p.lineTo(0.0, 0.0); p.lineTo(float(c_i), 0.0)
        p.moveTo(float(w_i - c_i), 0.0); p.lineTo(float(w_i), 0.0); p.lineTo(float(w_i), float(c_i))
        p.moveTo(0.0, float(h_i - c_i)); p.lineTo(0.0, float(h_i)); p.lineTo(float(c_i), float(h_i))
        p.moveTo(float(w_i - c_i), float(h_i)); p.lineTo(float(w_i), float(h_i)); p.lineTo(float(w_i), float(h_i - c_i))
        t_path: Optional[QPainterPath] = None
        if with_edge_ticks and w_i > 30 and h_i > 30:
            t_path = QPainterPath()
            cx, cy = w_i * 0.5, h_i * 0.5
            tick = 4.0
            t_path.moveTo(cx - tick, 0.0); t_path.lineTo(cx + tick, 0.0)
            t_path.moveTo(cx - tick, float(h_i)); t_path.lineTo(cx + tick, float(h_i))
            t_path.moveTo(0.0, cy - tick); t_path.lineTo(0.0, cy + tick)
            t_path.moveTo(float(w_i), cy - tick); t_path.lineTo(float(w_i), cy + tick)
        if len(self._bracket_cache) >= 64:
            self._bracket_cache.clear()
        self._bracket_cache[key] = (p, t_path)
        return p, t_path

    def _draw_corner_brackets(
        self,
        painter: QPainter,
        rect: QRectF,
        color: QColor,
        stroke_w: float,
        corner_len: Optional[float] = None,
        fill: Optional[QColor] = None,
        with_edge_ticks: bool = True,
    ) -> None:
        """Draws open L-shaped segmented neon corner brackets + ticks from baked _stroke_cache QPixmap."""
        w_i = max(8, int(round(rect.width())))
        h_i = max(8, int(round(rect.height())))
        raw_clen = corner_len if corner_len is not None else max(6.0, min(13.0, min(w_i, h_i) * 0.21))
        clen_i = int(max(6, min(14, int(round(raw_clen / 2.0) * 2))))
        cw = max(1.5, min(2.6, stroke_w))
        cw_q = int(round(cw * 10.0))
        fill_rgba = int(fill.rgba()) if (fill is not None and fill.alpha() > 0) else 0
        key = ("brk", w_i, h_i, clen_i, int(color.rgba()), cw_q, fill_rgba, 1 if with_edge_ticks else 0)
        pad = 6
        pm = self._stroke_cache.get(key)
        if pm is None:
            pm = QPixmap(w_i + pad * 2, h_i + pad * 2)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                body = QRectF(float(pad), float(pad), float(w_i), float(h_i))
                if fill_rgba:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(fill)
                    p.drawRoundedRect(body, 7.0, 7.0)
                main_p, tick_p = self._get_corner_bracket_paths(w_i, h_i, clen_i, with_edge_ticks)
                p.translate(float(pad), float(pad))
                p.setBrush(Qt.BrushStyle.NoBrush)
                bloom_a = max(36, min(68, int(round(58 * (color.alpha() / 255.0)))))
                p.setPen(self._pen(self._color_alpha(color, bloom_a), min(6.2, cw + 3.0)))
                p.drawPath(main_p)
                p.setPen(self._pen(self._color_alpha(color, max(128, color.alpha())), cw))
                p.drawPath(main_p)
                if tick_p is not None:
                    p.setPen(self._pen(self._color_alpha(color, max(96, int(color.alpha() * 0.72))), 1.3))
                    p.drawPath(tick_p)
            finally:
                p.end()
            self._put_stroke_cache(key, pm)
        else:
            self._stroke_cache.move_to_end(key)
        painter.drawPixmap(int(round(rect.left() - pad)), int(round(rect.top() - pad)), pm)

    def _has_active_pulse_stack(self) -> bool:
        if self._state is None or not bool(getattr(self.config, "in_game_overlay_stacks_enabled", True)):
            return False
        board = getattr(self._state, "board", None)
        if board is None:
            return False
        pawn_stacks = getattr(self._state, "pawn_stacks", None) or {}
        for cell in getattr(board, "cells", ()):
            if getattr(cell, "is_empty", True):
                continue
            unit_clean = _norm_unit(getattr(cell, "unit_type", ""))
            if unit_clean in ("scrapper", "dragon", "herodragon", "pawnherodragon"):
                lbl = getattr(cell, "label", "")
                st = int(getattr(cell, "stacks", 0) or pawn_stacks.get(lbl, 0) or 0)
                if (st % 4) == 3:
                    return True
        return False

    def _has_animated_elements(self) -> bool:
        cfg = self.config
        if not bool(getattr(cfg, "in_game_overlay_enabled", True)):
            return False
        state = self._state
        pulse_enabled = bool(getattr(cfg, "in_game_overlay_animated_pulse", True))
        if state is None:
            return bool(pulse_enabled and (self._recommendation is not None or bool(self._recommendations)))
        if str(getattr(state, "game_screen_state", "") or "").upper() != "IN_MATCH":
            return False
        has_dodge = bool(getattr(cfg, "in_game_overlay_dodge_helper", True)) and bool(
            getattr(state, "targeted_cells", None)
        )
        has_rec = pulse_enabled and (self._recommendation is not None or bool(self._recommendations))
        has_stack = self._has_active_pulse_stack()
        has_ready_ring = bool(getattr(cfg, "in_game_overlay_ability_rings", True)) and (
            getattr(state, "hero_ability_ready", None) is True
            or getattr(state, "battle_spell_ready", None) is True
        )
        has_boss_urg = bool(getattr(cfg, "in_game_overlay_boss_threat", True)) and (
            (getattr(state, "boss_timer_sec", 30.0) or 30.0) <= 12.0
            or (bool(getattr(state, "danger_known", False)) and float(getattr(state, "danger_level", 0.0) or 0.0) >= 0.70)
        )
        has_opp_ready = bool(getattr(cfg, "in_game_overlay_opponent_hud", True)) and (
            getattr(state, "opponent_hero_ready", None) is True
        )
        return bool(has_dodge or has_rec or has_stack or has_ready_ring or has_boss_urg or has_opp_ready)

    def _sync_anim_timer(self) -> None:
        if self.isVisible() and self._has_animated_elements():
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            if self._anim_timer.isActive():
                self._anim_timer.stop()

    def closeEvent(self, event) -> None:
        if self._native_proxy is not None:
            self._native_proxy.close()
        if hasattr(self, "_geom_timer") and self._geom_timer.isActive():
            self._geom_timer.stop()
        if hasattr(self, "_anim_timer") and self._anim_timer.isActive():
            self._anim_timer.stop()
        super().closeEvent(event)

    def _on_anim_tick(self) -> None:
        """Advances _anim_phase at <= 30 FPS only when visible and an active animated cue exists."""
        if not self.isVisible():
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            return
        if not self._has_animated_elements():
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            return
        self._anim_phase = (self._anim_phase + 0.05) % 1.0
        self.update()

    def set_target_hwnd(self, hwnd: int) -> None:
        """Sets the WinRR.exe target window handle."""
        if hwnd and int(hwnd) == int(self.winId()):
            return
        if self._native_proxy is not None:
            self._native_proxy.set_target_hwnd(int(hwnd or 0))
        if self._target_hwnd != hwnd:
            self._target_hwnd = hwnd
            self._last_target_geom = None
            self._sync_geometry()

    def set_session_active(self, active: bool) -> None:
        """Controls whether an assistant monitoring/recording session is active."""
        self._session_active = bool(active)
        if self._native_proxy is not None:
            self._native_proxy.set_session_active(self._session_active)
        if not self._session_active:
            self._recommendation = None
            self._recommendations = []
            self._state = None
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            if self.isVisible():
                self.hide()
        else:
            if not self._native_owns_live_hwnd():
                self._sync_geometry()
                self._sync_anim_timer()

    def _native_owns_live_hwnd(self) -> bool:
        return bool(
            self._native_proxy is not None
            and IS_WINDOWS
            and self._target_hwnd
            and _user32.IsWindow(self._target_hwnd)
        )

    def update_tactical(
        self,
        recommendation: Any,
        state: Any,
        calib: Any = None,
        target_hwnd: int = 0,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        recommendations: Optional[list[Any]] = None,
    ) -> None:
        """Pushes latest tactical recommendations and board state to overlay."""
        if target_hwnd > 0 and target_hwnd != int(self.winId()):
            self._target_hwnd = target_hwnd
        in_match = (
            state is not None
            and str(getattr(state, "game_screen_state", "") or "").upper() == "IN_MATCH"
        )
        if state is not None and not in_match:
            self._recommendations = []
            self._recommendation = None
        elif recommendations is not None:
            self._recommendations = [r for r in recommendations if r is not None]
            self._recommendation = self._recommendations[0] if self._recommendations else recommendation
        elif recommendation is not None:
            self._recommendations = [recommendation]
            self._recommendation = recommendation
        else:
            self._recommendations = []
            self._recommendation = None
        self._state = state
        self._state_cache_key = None
        self._plan_cache_key = None
        self._synergy_path_key = None
        if calib is not None:
            self._calib = calib
            self._geom_cache_key = None
        if viewport_offset is not None:
            if self._viewport_offset != viewport_offset:
                self._viewport_offset = viewport_offset
                self._geom_cache_key = None
        if self._native_proxy is not None:
            self._native_proxy.update_tactical(
                recommendation=recommendation,
                state=state,
                calib=calib,
                target_hwnd=target_hwnd,
                viewport_offset=viewport_offset,
                recommendations=recommendations,
            )
            if self._native_owns_live_hwnd():
                if self.isVisible():
                    self.hide()
                return
        self._sync_anim_timer()
        if self.isVisible():
            self.update()

    def _apply_exclude_from_capture(self) -> None:
        """Excludes this overlay window from DXGI/BitBlt screen capture (Win10 2004+)."""
        if not IS_WINDOWS:
            return
        try:
            set_affinity = getattr(_user32, "SetWindowDisplayAffinity", None)
            if set_affinity is None:
                return
            hwnd = int(self.winId())
            if not hwnd or self._capture_excluded_hwnd == hwnd:
                return
            if not getattr(set_affinity, "argtypes", None):
                set_affinity.argtypes = [wintypes.HWND, wintypes.DWORD]
                set_affinity.restype = wintypes.BOOL
            if set_affinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
                self._capture_excluded_hwnd = hwnd
        except Exception as exc:
            logger.debug(f"Could not apply WDA_EXCLUDEFROMCAPTURE: {exc}")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._setup_click_through()
        self._sync_anim_timer()

    def hideEvent(self, event) -> None:
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    def _setup_click_through(self) -> None:
        """Applies Windows extended styles to guarantee transparent click-through."""
        if not IS_WINDOWS:
            return
        try:
            hwnd = int(self.winId())
            ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            needed = (
                win32con.WS_EX_LAYERED
                | win32con.WS_EX_TRANSPARENT
                | win32con.WS_EX_NOACTIVATE
            )
            if (ex_style & needed) != needed:
                win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex_style | needed)
                self._click_through_applied = True
        except Exception as exc:
            logger.debug(f"Could not apply click-through flags: {exc}")
        self._apply_exclude_from_capture()

    def _find_target_hwnd(self) -> int:
        """Dynamically locates the WinRR.exe game window handle if not explicitly bound."""
        if not IS_WINDOWS:
            return 0
        try:
            target_proc_names = getattr(self.config, "target_process_names", ["winrr"]) or ["winrr"]
            found_hwnd = 0

            def _enum_cb(hwnd: int, _):
                nonlocal found_hwnd
                if found_hwnd:
                    return
                if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
                    return
                if hwnd == int(self.winId()):
                    return

                title = win32gui.GetWindowText(hwnd).strip()
                t_lower = title.lower()
                if "rush royale ai" in t_lower or "assistant" in t_lower:
                    return

                try:
                    pid = wintypes.DWORD()
                    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    pname = psutil.Process(pid.value).name().lower()
                    if pid.value == os.getpid() or "python" in pname:
                        return
                    if any(tp in pname for tp in target_proc_names):
                        crect = wintypes.RECT()
                        _user32.GetClientRect(hwnd, ctypes.byref(crect))
                        if (crect.right - crect.left) >= 100:
                            found_hwnd = hwnd
                            return
                except Exception:
                    pass

                if t_lower == "rush royale" or "rush royale" in t_lower:
                    crect = wintypes.RECT()
                    _user32.GetClientRect(hwnd, ctypes.byref(crect))
                    if (crect.right - crect.left) >= 100:
                        found_hwnd = hwnd
                        return

            win32gui.EnumWindows(_enum_cb, None)
            return found_hwnd
        except Exception:
            return 0

    def _sync_geometry(self) -> None:
        """Tracks position, size, and visibility of the target game window."""
        if not IS_WINDOWS:
            return

        if not self._session_active or not bool(getattr(self.config, "in_game_overlay_enabled", True)):
            if self.isVisible():
                self.hide()
            return

        if self._native_owns_live_hwnd():
            if self.isVisible():
                self.hide()
            return

        if not self._target_hwnd or not _user32.IsWindow(self._target_hwnd):
            found = self._find_target_hwnd()
            if found:
                self._target_hwnd = found
            else:
                if self.isVisible():
                    self.hide()
                return

        try:
            if _user32.IsIconic(self._target_hwnd) or not _user32.IsWindowVisible(self._target_hwnd):
                if self.isVisible():
                    self.hide()
                return

            crect = wintypes.RECT()
            _user32.GetClientRect(self._target_hwnd, ctypes.byref(crect))
            w = crect.right - crect.left
            h = crect.bottom - crect.top
            if w < 100 or h < 100:
                if self.isVisible():
                    self.hide()
                return

            pt = wintypes.POINT(0, 0)
            _user32.ClientToScreen(self._target_hwnd, ctypes.byref(pt))
            x, y = pt.x, pt.y

            fg = win32gui.GetForegroundWindow()
            is_relevant = False
            if fg:
                if fg == self._target_hwnd or fg == int(self.winId()):
                    is_relevant = True
                else:
                    root_fg = win32gui.GetAncestor(fg, win32con.GA_ROOT)
                    root_tgt = win32gui.GetAncestor(self._target_hwnd, win32con.GA_ROOT)
                    if root_fg == root_tgt:
                        is_relevant = True
                    else:
                        try:
                            fg_pid = wintypes.DWORD()
                            _user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
                            if fg_pid.value == os.getpid():
                                is_relevant = True
                        except Exception:
                            pass

            if not is_relevant:
                if self.isVisible():
                    self.hide()
                return

            target_geom = self._physical_to_logical_geometry(x, y, w, h)
            if self._last_target_geom != target_geom:
                self._last_target_geom = target_geom
                self._geom_cache_key = None
                self.setGeometry(*target_geom)
                self.update()

            if not self.isVisible():
                self.show()
                self._setup_click_through()
        except Exception:
            now = time.monotonic()
            if now - self._last_sync_error_at >= 5.0:
                self._last_sync_error_at = now
                logger.exception(
                    "Overlay geometry sync failed (target HWND=%s)", self._target_hwnd
                )

    def _physical_to_logical_geometry(self, x: int, y: int, w: int, h: int) -> Tuple[int, int, int, int]:
        """Converts Win32 physical client-rect coordinates into Qt logical coordinates."""
        cx = x + w / 2.0
        cy = y + h / 2.0
        matched_screen = None
        for scr in QGuiApplication.screens():
            g = scr.geometry()
            sdpr = float(scr.devicePixelRatio() or 1.0)
            if sdpr <= 0.0:
                sdpr = 1.0
            sx0 = g.x() * sdpr
            sy0 = g.y() * sdpr
            sx1 = sx0 + g.width() * sdpr
            sy1 = sy0 + g.height() * sdpr
            if sx0 <= cx <= sx1 and sy0 <= cy <= sy1:
                matched_screen = scr
                break
        if matched_screen is None:
            matched_screen = self.screen() or QGuiApplication.primaryScreen()
        dpr = float(matched_screen.devicePixelRatio()) if matched_screen is not None else float(self.devicePixelRatioF() or 1.0)
        if dpr <= 0.0:
            dpr = 1.0
        return (
            int(round(x / dpr)),
            int(round(y / dpr)),
            max(1, int(round(w / dpr))),
            max(1, int(round(h / dpr))),
        )

    def _logical_viewport(self, w: int, h: int) -> Tuple[float, float, float, float]:
        """Maps physical capture viewport offsets into logical widget coordinates."""
        if w <= 0 or h <= 0:
            return 0.0, 0.0, float(max(1, w)), float(max(1, h))
        if self._viewport_offset and len(self._viewport_offset) == 4:
            vx, vy, vw, vh = self._viewport_offset
            if vw > 0 and vh > 0:
                aspect = float(vw) / float(vh)
                w_aspect = float(w) / float(h)
                if vx == 0 and vy == 0:
                    if w_aspect <= 0.78 or abs(w_aspect - aspect) < 0.08:
                        return 0.0, 0.0, float(w), float(h)
                    play_w = min(float(w), float(h) * (9.0 / 16.0))
                    return (float(w) - play_w) * 0.5, 0.0, play_w, float(h)
                if vy == 0 and vx > 0:
                    scale = float(h) / float(vh)
                    vw_l = float(vw) * scale
                    vx_l = float(vx) * scale
                    expected_frame_w = float(vw + 2 * vx) * scale
                    if abs(expected_frame_w - float(w)) > 6.0 or (vx_l + vw_l) > float(w) + 2.0:
                        play_w = min(float(w), vw_l)
                        return max(0.0, (float(w) - play_w) * 0.5), 0.0, play_w, float(h)
                    return vx_l, 0.0, vw_l, float(h)
                if vx == 0 and vy > 0:
                    scale = float(w) / float(vw)
                    vh_l = float(vh) * scale
                    vy_l = float(vy) * scale
                    expected_frame_h = float(vh + 2 * vy) * scale
                    if abs(expected_frame_h - float(h)) > 6.0 or (vy_l + vh_l) > float(h) + 2.0:
                        play_h = min(float(h), vh_l)
                        return 0.0, max(0.0, (float(h) - play_h) * 0.5), float(w), play_h
                    return 0.0, vy_l, float(w), vh_l
        if float(w) / float(h) > 0.78:
            play_w = min(float(w), float(h) * (9.0 / 16.0))
            return (float(w) - play_w) * 0.5, 0.0, play_w, float(h)
        return 0.0, 0.0, float(w), float(h)

    def _board_geometry(self, w: int, h: int) -> Tuple[float, float, float, float, int, int]:
        """Calculates board pixel position (bx, by, bw, bh) and grid size."""
        calib = self._calib or getattr(self.config, "calibration", None)
        if hasattr(calib, "profile") and hasattr(calib.profile, "board"):
            b_obj = calib.profile.board
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        elif hasattr(calib, "board_roi") and hasattr(calib.board_roi, "x"):
            b_obj = calib.board_roi
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        elif hasattr(calib, "board") and hasattr(calib.board, "x"):
            b_obj = calib.board
            bt_x = getattr(b_obj, "x", 0.178)
            bt_y = getattr(b_obj, "y", 0.588)
            bw_ratio = getattr(b_obj, "w", 0.651)
            bh_ratio = getattr(b_obj, "h", 0.230)
        else:
            bt_x = getattr(calib, "board_top_left_x", 0.178)
            bt_y = getattr(calib, "board_top_left_y", 0.588)
            bw_ratio = getattr(calib, "board_width", 0.651)
            bh_ratio = getattr(calib, "board_height", 0.230)

        st_board = getattr(self._state, "board", None) if self._state is not None else None
        rows = int(getattr(st_board, "rows", 0) or getattr(calib, "rows", 3) or 3)
        cols = int(getattr(st_board, "cols", 0) or getattr(calib, "cols", 5) or 5)

        vx, vy, vw, vh = self._logical_viewport(w, h)
        return vx + bt_x * vw, vy + bt_y * vh, bw_ratio * vw, bh_ratio * vh, rows, cols

    def _roi_rect(
        self,
        w: int,
        h: int,
        roi_name: str,
        fallback: Tuple[float, float, float, float],
    ) -> QRectF:
        """Converts a calibrated normalized ROI into overlay widget pixel coordinates."""
        calib = self._calib or getattr(self.config, "calibration", None)
        roi_obj = None
        alias_map = {"deck": ("deck", "deck_cards"), "track": ("track", "enemy_track")}
        candidates = alias_map.get(roi_name, (roi_name,))
        for cand in candidates:
            if hasattr(calib, "profile") and hasattr(calib.profile, cand):
                roi_obj = getattr(calib.profile, cand)
                break
            if hasattr(calib, f"{cand}_roi"):
                roi_obj = getattr(calib, f"{cand}_roi")
                break
            if hasattr(calib, cand):
                roi_obj = getattr(calib, cand)
                break

        if roi_obj is not None and hasattr(roi_obj, "x"):
            rx = float(getattr(roi_obj, "x", fallback[0]))
            ry = float(getattr(roi_obj, "y", fallback[1]))
            rw = float(getattr(roi_obj, "w", fallback[2]))
            rh = float(getattr(roi_obj, "h", fallback[3]))
        elif isinstance(roi_obj, (list, tuple)) and len(roi_obj) >= 4:
            rx, ry, rw, rh = float(roi_obj[0]), float(roi_obj[1]), float(roi_obj[2]), float(roi_obj[3])
        else:
            rx, ry, rw, rh = fallback

        vx, vy, vw, vh = self._logical_viewport(w, h)
        return QRectF(vx + rx * vw, vy + ry * vh, rw * vw, rh * vh)

    def _summon_button_rect(self, w: int, h: int) -> QRectF:
        """Returns the centered full Summon button rectangle in widget coordinates."""
        vx, vy, vw, vh = self._logical_viewport(w, h)
        for name in ("summon_button", "summon_btn"):
            rect = self._roi_rect(w, h, name, (-1.0, -1.0, 0.0, 0.0))
            if rect.width() > 2.0 and rect.height() > 2.0:
                return rect

        raw = self._roi_rect(w, h, "summon", (0.392, 0.830, 0.216, 0.064))
        rel_x = (raw.x() - vx) / max(1.0, vw)
        rel_w = raw.width() / max(1.0, vw)
        if rel_w <= 0.165 and (rel_x + rel_w * 0.5) > 0.535:
            bx, _, bw, _, _, _ = self._board_geometry(w, h)
            board_cx = bx + bw * 0.5
            btn_w = max(raw.width() * 1.95, vw * 0.216)
            btn_h = max(raw.height() * 1.55, vh * 0.064)
            btn_bottom = max(raw.bottom() + vh * 0.004, vy + 0.896 * vh)
            btn_top = min(raw.top() - vh * 0.020, btn_bottom - btn_h)
            return QRectF(board_cx - btn_w * 0.5, btn_top, btn_w, btn_bottom - btn_top)
        return raw

    def _get_cached_geometry(self, w: int, h: int) -> Tuple[Any, ...]:
        """Recomputes viewport, board grid, and key ROIs only when size, calib, or viewport change."""
        calib = self._calib or getattr(self.config, "calibration", None)
        st_board = getattr(self._state, "board", None) if self._state is not None else None
        rows = int(getattr(st_board, "rows", 0) or getattr(calib, "rows", 3) or 3)
        cols = int(getattr(st_board, "cols", 0) or getattr(calib, "cols", 5) or 5)
        key = (w, h, id(calib), self._viewport_offset, rows, cols)
        if self._geom_cache_key == key and self._geom_cache_val is not None:
            return self._geom_cache_val

        vx, vy, vw, vh = self._logical_viewport(w, h)
        bx, by, bw, bh, rows, cols = self._board_geometry(w, h)
        cell_w = bw / max(1, cols)
        cell_h = bh / max(1, rows)
        cell_map: Dict[str, Tuple[float, float, QRectF]] = {}
        rc_map: Dict[Tuple[int, int], Tuple[float, float, QRectF]] = {}
        for r in range(min(rows, len(ROW_LETTERS))):
            row_ch = ROW_LETTERS[r]
            y0 = by + r * cell_h
            cy = y0 + cell_h * 0.5
            for c in range(cols):
                x0 = bx + c * cell_w
                cx = x0 + cell_w * 0.5
                rect = QRectF(x0, y0, cell_w, cell_h)
                entry = (cx, cy, rect)
                cell_map[f"{row_ch}{c + 1}"] = entry
                rc_map[(r, c)] = entry

        summon_rect = self._summon_button_rect(w, h)
        hero_rect = self._roi_rect(w, h, "hero", (0.795, 0.908, 0.163, 0.083))
        spell_rect = self._roi_rect(w, h, "battle_spell", (0.712, 0.828, 0.130, 0.075))
        deck_rect = self._roi_rect(w, h, "deck", (0.037, 0.897, 0.747, 0.095))
        val = (vx, vy, vw, vh, bx, by, bw, bh, rows, cols, cell_w, cell_h, cell_map, rc_map, summon_rect, hero_rect, spell_rect, deck_rect)
        self._geom_cache_key = key
        self._geom_cache_val = val
        return val

    def _resolve_upgrade_slot_index(self, rec: Any) -> Optional[int]:
        """Resolves a 0..4 deck slot index from rec.slot_index or matching deck unit."""
        slot_idx = getattr(rec, "slot_index", None)
        if slot_idx is not None and not isinstance(slot_idx, bool):
            try:
                idx = int(slot_idx)
                if 0 <= idx < 5:
                    return idx
            except (TypeError, ValueError):
                pass
        unit_type = str(getattr(rec, "unit_type", "") or "").strip().lower()
        if not unit_type and self._state is not None:
            cell_lbl = getattr(rec, "target_cell", None) or getattr(rec, "source_cell", None)
            board = getattr(self._state, "board", None)
            if cell_lbl and board is not None and hasattr(board, "get_cell_by_label"):
                cell_obj = board.get_cell_by_label(str(cell_lbl))
                if cell_obj is not None:
                    unit_type = str(getattr(cell_obj, "unit_type", "") or "").strip().lower()
        if not unit_type:
            return None
        deck_list = None
        if self._state is not None:
            deck_list = getattr(self._state, "deck_slots", None) or getattr(self._state, "deck_units", None)
        if not deck_list and self.config is not None:
            deck_list = getattr(self.config, "deck_units", None) or getattr(self.config, "selected_deck", None)
        if isinstance(deck_list, (list, tuple)):
            for idx, entry in enumerate(deck_list[:5]):
                name = str(getattr(entry, "unit_type", entry) or "").strip().lower()
                if name and (name == unit_type or unit_type in name or name in unit_type):
                    return idx
        return None

    def _get_cached_arrow(
        self,
        sx: float,
        sy: float,
        tx: float,
        ty: float,
        cell_w: float,
        cell_h: float,
        is_primary: bool,
    ) -> Optional[Tuple[QPainterPath, QPointF, QPointF, QPointF, QPointF, QPolygonF]]:
        key = (
            int(round(sx)),
            int(round(sy)),
            int(round(tx)),
            int(round(ty)),
            int(round(cell_w)),
            int(round(cell_h)),
            1 if is_primary else 0,
        )
        cached = self._arrow_cache.get(key)
        if cached is not None:
            return cached

        dx = tx - sx
        dy = ty - sy
        dist = math.hypot(dx, dy)
        if dist < 2.0:
            return None
        ux = dx / dist
        uy = dy / dist

        trim_s = min(dist * 0.22, min(cell_w, cell_h) * 0.25)
        trim_e = min(dist * 0.25, min(cell_w, cell_h) * 0.28)
        p0 = QPointF(sx + ux * trim_s, sy + uy * trim_s)
        p2 = QPointF(tx - ux * trim_e, ty - uy * trim_e)

        nx, ny = -uy, ux
        if ny > 0.25:
            nx, ny = -nx, -ny
        arc = max(10.0, min(20.0, dist * 0.13))
        ctrl = QPointF(0.5 * (p0.x() + p2.x()) + nx * arc, 0.5 * (p0.y() + p2.y()) + ny * arc)
        apex = QPointF(
            0.25 * p0.x() + 0.5 * ctrl.x() + 0.25 * p2.x(),
            0.25 * p0.y() + 0.5 * ctrl.y() + 0.25 * p2.y(),
        )

        path = QPainterPath(p0)
        path.quadTo(ctrl, p2)

        tx_vec = p2.x() - ctrl.x()
        ty_vec = p2.y() - ctrl.y()
        if math.hypot(tx_vec, ty_vec) < 1e-3:
            tx_vec, ty_vec = dx, dy
        angle = math.atan2(ty_vec, tx_vec)
        arrow_size = min(cell_w, cell_h) * (0.20 if is_primary else 0.15)
        a1 = angle - 0.36
        a2 = angle + 0.36
        p_left = QPointF(p2.x() - arrow_size * math.cos(a1), p2.y() - arrow_size * math.sin(a1))
        p_right = QPointF(p2.x() - arrow_size * math.cos(a2), p2.y() - arrow_size * math.sin(a2))
        p_notch = QPointF(p2.x() - arrow_size * 0.36 * math.cos(angle), p2.y() - arrow_size * 0.36 * math.sin(angle))
        head_poly = QPolygonF([p2, p_left, p_notch, p_right])

        if len(self._arrow_cache) >= 64:
            self._arrow_cache.clear()
        geom = (path, p0, ctrl, p2, apex, head_poly)
        self._arrow_cache[key] = geom
        return geom

    def _draw_curved_arrow(
        self,
        painter: QPainter,
        sx: float,
        sy: float,
        tx: float,
        ty: float,
        accent: QColor,
        backing: QColor,
        cur_line_w: float,
        cell_w: float,
        cell_h: float,
        is_primary: bool = True,
        animate_pulse: bool = False,
        glyph: str = "",
        speed_mult: float = 1.0,
    ) -> None:
        """Draws a pre-baked segmented-neon Bezier arc + sharp dart head + apex glyph via _stroke_cache."""
        geom = self._get_cached_arrow(sx, sy, tx, ty, cell_w, cell_h, is_primary)
        if geom is None:
            return
        path, p0, ctrl, p2, apex, head_poly = geom

        core_w = max(1.8, min(2.6, cur_line_w * 0.80)) if is_primary else max(1.3, min(1.8, cur_line_w * 0.48))
        alpha_core = 240 if is_primary else 104
        arc_col = self._color_alpha(accent, alpha_core)

        cycle = sum(_DASH_FLOW)
        dash_offset = (cycle - ((self._anim_phase * speed_mult * cycle) % cycle)) if animate_pulse else 0.0
        off_q = int(round(dash_offset % cycle))

        has_glyph = bool(is_primary and glyph and math.hypot(tx - sx, ty - sy) >= min(cell_w, cell_h) * 0.95)
        glyph_key = glyph if has_glyph else ""
        key = (
            "arr",
            int(round(sx)),
            int(round(sy)),
            int(round(tx)),
            int(round(ty)),
            int(round(cell_w)),
            int(round(cell_h)),
            1 if is_primary else 0,
            int(arc_col.rgba()),
            int(round(core_w * 10)),
            glyph_key,
            off_q,
        )
        cached = self._stroke_cache.get(key)
        if cached is None:
            bounds = path.boundingRect().united(head_poly.boundingRect())
            if glyph_key:
                pill_w = 20.0 if len(glyph_key) > 1 else 16.0
                bounds = bounds.united(QRectF(apex.x() - pill_w * 0.5, apex.y() - 8.0, pill_w, 16.0))
            pad = 12
            bx0 = int(math.floor(bounds.left())) - pad
            by0 = int(math.floor(bounds.top())) - pad
            bw_i = max(16, int(math.ceil(bounds.right())) + pad - bx0)
            bh_i = max(16, int(math.ceil(bounds.bottom())) + pad - by0)

            pm = QPixmap(bw_i, bh_i)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.translate(-bx0, -by0)

            if is_primary:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(self._pen(backing, core_w + 2.4))
                p.drawPath(path)

            self._draw_segmented_neon_path(
                p,
                path,
                arc_col,
                core_w,
                pattern=_DASH_FLOW,
                dash_offset=float(off_q),
                bloom_scale=1.0 if is_primary else 0.55,
            )

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(arc_col)
            p.drawEllipse(p0, core_w * 0.65, core_w * 0.65)
            p.setPen(self._pen(backing, 0.9))
            p.drawPolygon(head_poly)

            if glyph_key:
                pill_w = 20.0 if len(glyph_key) > 1 else 16.0
                g_rect = QRectF(apex.x() - pill_w * 0.5, apex.y() - 8.0, pill_w, 16.0)
                self._draw_frosted_pill(p, g_rect, accent, glyph_key, _INK_PRIMARY, font_pt=7, bold=True)
            p.end()
            cached = (pm, bx0, by0)
            self._put_stroke_cache(key, cached)
        else:
            self._stroke_cache.move_to_end(key)

        pm, bx0, by0 = cached
        painter.drawPixmap(bx0, by0, pm)

    def _draw_scrapper_ring(self, painter: QPainter, cx: float, cy: float, ring_rad: float, eat_count: int, pulse_a: int) -> None:
        """Draws a pre-baked 4-segment Scrapper/Dragon eat ring from _stroke_cache."""
        rad_i = max(10, int(round(ring_rad)))
        eff_pa = pulse_a if eat_count == 3 else 0
        key = ("sring", rad_i, eat_count, eff_pa)
        pad = 4
        pm = self._stroke_cache.get(key)
        if pm is None:
            sz = rad_i * 2 + pad * 2
            pm = QPixmap(sz, sz)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setBrush(Qt.BrushStyle.NoBrush)
            ring_box = QRectF(float(pad), float(pad), float(rad_i * 2), float(rad_i * 2))
            amber_pulse = self._color_alpha(_NEON_AMBER, max(128, eff_pa))
            for idx, start_ang in enumerate((45 * 16, 135 * 16, 225 * 16, 315 * 16)):
                if idx < eat_count:
                    p.setPen(self._pen(_NEON_GREEN, 2.0))
                elif eat_count == 3 and idx == 3:
                    p.setPen(self._pen(amber_pulse, 2.1))
                else:
                    p.setPen(self._pen(_COL_RING_IDLE, 1.3))
                p.drawArc(ring_box, start_ang, 72 * 16)
            p.end()
            self._put_stroke_cache(key, pm)
        else:
            self._stroke_cache.move_to_end(key)
        painter.drawPixmap(int(round(cx - rad_i - pad)), int(round(cy - rad_i - pad)), pm)

    def _draw_upgrade_bracket(self, painter: QPainter, sl: float, sr: float, st_y: float, is_primary: bool, btn_w: float, off_q: int, bob_q: int) -> None:
        """Draws a pre-baked top sky-neon UPGRADE slot bracket + animated chevron from _stroke_cache."""
        sw_i = max(16, int(round(sr - sl)))
        key = ("upg", sw_i, 1 if is_primary else 0, int(round(btn_w * 10)), off_q, bob_q)
        pad_x = 6
        pad_top = 16
        pm = self._stroke_cache.get(key)
        if pm is None:
            pm = QPixmap(sw_i + pad_x * 2, pad_top + 16)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            top_br = QPainterPath(QPointF(float(pad_x), pad_top + 9.0))
            top_br.lineTo(QPointF(float(pad_x), float(pad_top)))
            top_br.lineTo(QPointF(float(pad_x + sw_i), float(pad_top)))
            top_br.lineTo(QPointF(float(pad_x + sw_i), pad_top + 9.0))
            self._draw_segmented_neon_path(
                p,
                top_br,
                self._color_alpha(_NEON_SKY, 240 if is_primary else 136),
                btn_w,
                pattern=_DASH_FLOW,
                dash_offset=float(off_q),
            )
            cx = pad_x + sw_i * 0.5
            cy = pad_top - 6.0 + bob_q
            chev = QPolygonF([QPointF(cx, cy - 4.5), QPointF(cx - 5.0, cy + 3.0), QPointF(cx + 5.0, cy + 3.0)])
            p.setPen(self._pen(_COL_ARROW_BACKING, 1.0))
            p.setBrush(_NEON_SKY)
            p.drawPolygon(chev)
            p.end()
            self._put_stroke_cache(key, pm)
        else:
            self._stroke_cache.move_to_end(key)
        painter.drawPixmap(int(round(sl - pad_x)), int(round(st_y - pad_top)), pm)

    def _draw_synergy_links(
        self,
        painter: QPainter,
        cells: Any,
        rows: int,
        cols: int,
        rc_map: Dict[Tuple[int, int], Tuple[float, float, QRectF]],
        state_key: Any = None,
    ) -> None:
        """Draws faint dashed mint synergy skeleton lines via a pre-baked tight QPixmap."""
        s_key = (state_key, self._geom_cache_key)
        if self._synergy_path_key == s_key:
            cached = self._synergy_path_val
            if cached is not None:
                pm, sx0, sy0 = cached
                painter.drawPixmap(sx0, sy0, pm)
            return

        grid: Dict[Tuple[int, int], Tuple[str, bool]] = {}
        for cell in cells:
            if getattr(cell, "is_empty", True):
                continue
            r = int(getattr(cell, "row", -1))
            c = int(getattr(cell, "column", -1))
            if 0 <= r < rows and 0 <= c < cols:
                grid[(r, c)] = (_norm_unit(getattr(cell, "unit_type", "")), True)

        if len(grid) < 2:
            self._synergy_path_key = s_key
            self._synergy_path_val = None
            return

        links: set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()

        def _add_link(a: Tuple[int, int], b: Tuple[int, int]) -> None:
            links.add((a, b) if a < b else (b, a))

        for (r, c), (u, _) in grid.items():
            if u == "cultist":
                adj_c = [nb for nb in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)) if grid.get(nb, ("", False))[0] == "cultist"]
                if len(adj_c) >= 2:
                    for nb in adj_c:
                        _add_link((r, c), nb)
            elif u in ("knightstatue", "grindstone"):
                for nb in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                    if nb in grid and grid[nb][0] not in ("knightstatue", "grindstone"):
                        _add_link((r, c), nb)

        for r in range(rows):
            if all(grid.get((r, c), ("", False))[0] == "monk" for c in range(cols)):
                for c in range(cols - 1):
                    _add_link((r, c), (r, c + 1))
        for c in range(cols):
            if all(grid.get((r, c), ("", False))[0] == "monk" for r in range(rows)):
                for r in range(rows - 1):
                    _add_link((r, c), (r + 1, c))

        if not links:
            self._synergy_path_key = s_key
            self._synergy_path_val = None
            return

        path = QPainterPath()
        for a, b in links:
            pa = rc_map.get(a)
            pb = rc_map.get(b)
            if pa and pb:
                path.moveTo(pa[0], pa[1])
                path.lineTo(pb[0], pb[1])

        bounds = path.boundingRect()
        pad = 4
        sx0 = int(math.floor(bounds.left())) - pad
        sy0 = int(math.floor(bounds.top())) - pad
        sw = max(8, int(math.ceil(bounds.right())) + pad - sx0)
        sh = max(8, int(math.ceil(bounds.bottom())) + pad - sy0)
        pm = QPixmap(sw, sh)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        try:
            p.translate(-sx0, -sy0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(self._dashed_pen(_COL_SYNERGY, 1.2, _DASH_SUBTLE, 0.0))
            p.drawPath(path)
        finally:
            p.end()

        self._synergy_path_key = s_key
        self._synergy_path_val = (pm, sx0, sy0)
        painter.drawPixmap(sx0, sy0, pm)

    def _draw_ability_ring(
        self,
        painter: QPainter,
        rect: QRectF,
        accent: QColor,
        ready: bool,
        progress: float,
        ring_scale: float = 0.44,
    ) -> None:
        """Draws a cached pre-baked segmented neon circular charge/ready ring centered on a button ROI."""
        rad = max(12.0, min(rect.width(), rect.height()) * ring_scale)
        rad_i = int(round(rad))
        cycle = sum(_DASH_FLOW)
        off_step = int(round(((self._anim_phase * cycle * 1.4) % cycle))) if ready else 0
        prog_q = 20 if ready else max(0, min(20, int(round(progress * 20.0))))
        key = ("ring", rad_i, int(accent.rgba()), 1 if ready else 0, prog_q, off_step)

        pad = 6
        pm = self._stroke_cache.get(key)
        if pm is None:
            size_i = rad_i * 2 + pad * 2
            pm = QPixmap(size_i, size_i)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            box = QRectF(float(pad), float(pad), float(rad_i * 2), float(rad_i * 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(self._pen(self._color_alpha(_INK_SECONDARY, 56), 1.4))
            p.drawEllipse(box)
            if ready:
                p.setPen(self._dashed_pen(self._color_alpha(accent, 64), 5.2, _DASH_FLOW, float(off_step)))
                p.drawEllipse(box)
                p.setPen(self._dashed_pen(self._color_alpha(accent, 240), 2.1, _DASH_FLOW, float(off_step)))
                p.drawEllipse(box)
            elif prog_q > 0:
                span = -int(round((prog_q / 20.0) * 360.0 * 16.0))
                p.setPen(self._dashed_pen(self._color_alpha(_NEON_MINT, 160), 1.9, _DASH_SUBTLE, 0.0))
                p.drawArc(box, 90 * 16, span)
            p.end()
            self._stroke_cache[key] = pm
            while len(self._stroke_cache) > 96:
                self._stroke_cache.popitem(last=False)
        else:
            self._stroke_cache.move_to_end(key)

        painter.drawPixmap(int(round(rect.center().x() - rad_i - pad)), int(round(rect.center().y() - rad_i - pad)), pm)

    def _get_state_summary(self, state: Any, cells: Any, arch_preset: str) -> Dict[str, Any]:
        """Caches invariant board extraction, keystone cells, dodge moves, and MVP stats per state."""
        raw_targeted = getattr(state, "targeted_cells", None) or {}
        if isinstance(raw_targeted, dict):
            targeted_map = raw_targeted
        elif isinstance(raw_targeted, (list, tuple, set, frozenset)):
            targeted_map = {str(k).strip().upper(): "boss" for k in raw_targeted if str(k).strip()}
        else:
            targeted_map = {}
        pawn_stacks = getattr(state, "pawn_stacks", None) or {}
        pawn_damage = getattr(state, "pawn_damage", None) or {}
        pawn_shreds = getattr(state, "pawn_shred_output", None) or {}
        pawn_debuffs = getattr(state, "pawn_armor_debuff", None) or {}
        s_key = (
            id(state),
            getattr(state, "frame_id", -1),
            arch_preset,
            len(targeted_map),
            len(pawn_damage),
            len(pawn_stacks),
        )
        if self._state_cache_key == s_key and self._state_cache_val is not None:
            return self._state_cache_val

        active_arch = self._archetype_engine.detect_archetype(state, override=arch_preset)
        arch_protected = self._archetype_engine.find_protected_cells(state, active_arch)

        occupied_cells = []
        targeted_labels = {str(k).strip().upper() for k in targeted_map.keys()}
        occupied_dmg = []
        total_board_dmg = 0.0
        for cell in cells:
            if getattr(cell, "is_empty", True):
                continue
            lbl = str(getattr(cell, "label", "") or "").upper()
            u_clean = _norm_unit(getattr(cell, "unit_type", ""))
            rank = int(getattr(cell, "rank", 0) or 0)
            st = int(getattr(cell, "stacks", 0) or pawn_stacks.get(lbl, 0) or 0)
            is_tgt = bool(getattr(cell, "is_targeted", False) or lbl in targeted_labels)
            if is_tgt:
                targeted_labels.add(lbl)
            is_ks = lbl in arch_protected or (rank >= 3 and u_clean in _KEYSTONE_UNITS)
            occupied_cells.append((lbl, u_clean, rank, st, is_tgt, is_ks))
            dmg = float(pawn_damage.get(lbl, 0.0) or 0.0)
            if dmg > 0.0:
                total_board_dmg += dmg
                occupied_dmg.append((lbl, dmg))

        mvp_lbl = ""
        mvp_pct = 0
        if occupied_dmg and total_board_dmg > 0.0:
            best_lbl, best_dmg = max(occupied_dmg, key=lambda kv: kv[1])
            if best_dmg >= 1_000.0:
                mvp_lbl = best_lbl
                mvp_pct = max(1, min(100, int(round((best_dmg / total_board_dmg) * 100.0))))

        dodge_moves = []
        if targeted_labels and _find_emergency_dodge_move is not None:
            for lbl in targeted_labels:
                try:
                    dodge = _find_emergency_dodge_move(
                        state, targeted_cells={lbl: str(targeted_map.get(lbl, "boss"))}
                    )
                    if dodge:
                        dodge_moves.append((str(dodge[0]).strip().upper(), str(dodge[1]).strip().upper()))
                except Exception:
                    pass

        val = {
            "key": s_key,
            "occupied_cells": occupied_cells,
            "occupied_count": len(occupied_cells),
            "targeted_labels": targeted_labels,
            "occupied_dmg": occupied_dmg,
            "mvp_lbl": mvp_lbl,
            "mvp_pct": mvp_pct,
            "dodge_moves": dodge_moves,
            "pawn_shreds": pawn_shreds,
            "pawn_debuffs": pawn_debuffs,
        }
        self._state_cache_key = s_key
        self._state_cache_val = val
        return val

    def _paint_status_chip_only(self, cfg: Any, w: int, h: int) -> None:
        """Draws the top-left status pill when there is no board state to annotate."""
        painter = QPainter(self)
        try:
            opacity = max(0.2, min(1.0, float(getattr(cfg, "in_game_overlay_opacity", 0.85) or 0.85)))
            painter.setOpacity(opacity)
            auto_k = getattr(cfg, "hotkey_auto_merge", "F9") or "F9"
            merge_mode = getattr(cfg, "merge_mode", None)
            is_auto_active = str(getattr(merge_mode, "value", str(merge_mode))).upper() == "AUTO"
            status_base = f"АВТО·{auto_k}" if is_auto_active else f"РУЧН·{auto_k}"
            arch_preset = str(getattr(cfg, "deck_archetype", "AUTO") or "AUTO").upper()
            arch_lbl = _ARCHETYPE_SHORT.get(arch_preset, "")
            status_text = f"{status_base} · {arch_lbl}" if arch_lbl else status_base
            status_w = int(min(200, max(106, int(round((self._text_width(status_text, 7, True) + 28.0) / 2.0) * 2))))
            st_acc = _NEON_MINT if is_auto_active else _GLASS_MUTED_ACCENT
            st_dot = _NEON_GREEN if is_auto_active else _INK_SECONDARY
            st_pm, st_pad = self._get_status_pill_pixmap(status_w, 22, st_acc, st_dot, status_text)
            painter.drawPixmap(10 - st_pad, 10 - st_pad, st_pm)
        finally:
            painter.end()

    def paintEvent(self, event) -> None:
        w = self.width()
        h = self.height()
        if w < 100 or h < 100:
            return
        cfg = self.config
        if not bool(getattr(cfg, "in_game_overlay_enabled", True)):
            return

        state = self._state
        if state is None:
            # Before any tactical snapshot arrives the overlay still shows its
            # manual/auto status chip instead of compositing a blank window.
            self._paint_status_chip_only(cfg, w, h)
            return
        if str(getattr(state, "game_screen_state", "") or "").upper() != "IN_MATCH":
            return
        board_obj = getattr(state, "board", None)
        if board_obj is None:
            return
        cells = getattr(board_obj, "cells", ()) or ()
        arch_preset = str(getattr(cfg, "deck_archetype", "AUTO") or "AUTO").upper()
        summary = self._get_state_summary(state, cells, arch_preset)
        board_occupied = summary["occupied_count"]
        if board_occupied <= 0:
            return

        painter = QPainter(self)
        opacity = max(0.2, min(1.0, float(getattr(cfg, "in_game_overlay_opacity", 0.85) or 0.85)))
        line_w = max(1.5, min(5.0, float(getattr(cfg, "in_game_overlay_line_width", 3) or 3)))
        painter.setOpacity(opacity)

        try:
            geom = self._get_cached_geometry(w, h)
            recs_to_draw = (
                list(self._recommendations[:6])
                if self._recommendations
                else ([self._recommendation] if self._recommendation is not None else [])
            )
            toggle_sig = (
                bool(getattr(cfg, "in_game_overlay_animated_pulse", True)),
                bool(getattr(cfg, "in_game_overlay_keystone_aura", True)),
                bool(getattr(cfg, "in_game_overlay_rank_preview", True)),
                bool(getattr(cfg, "in_game_overlay_dps_enabled", True)),
                bool(getattr(cfg, "in_game_overlay_summon_counter", True)),
                bool(getattr(cfg, "in_game_overlay_dodge_helper", True)),
                bool(getattr(cfg, "in_game_overlay_stacks_enabled", True)),
                bool(getattr(cfg, "in_game_overlay_armor_shred", True)),
                bool(getattr(cfg, "in_game_overlay_boss_threat", True)),
                bool(getattr(cfg, "in_game_overlay_ability_rings", True)),
                bool(getattr(cfg, "in_game_overlay_dps_mvp", True)),
                bool(getattr(cfg, "in_game_overlay_mana_progress", True)),
                bool(getattr(cfg, "in_game_overlay_board_pressure", True)),
                bool(getattr(cfg, "in_game_overlay_opponent_hud", True)),
                bool(getattr(cfg, "in_game_overlay_synergy_links", True)),
            )
            anim_step = int(round(self._anim_phase * 20.0)) % 20
            auto_k = getattr(cfg, "hotkey_auto_merge", "F9") or "F9"
            is_auto = getattr(cfg, "merge_mode", None)
            is_auto_active = str(getattr(is_auto, "value", str(is_auto))).upper() == "AUTO"
            mana = getattr(state, "mana", None)
            cost = getattr(state, "summon_cost", None)
            can_spawn = getattr(state, "can_spawn", None)
            boss_t = float(getattr(state, "boss_timer_sec", 30.0) or 30.0)
            upcoming_boss = str(getattr(state, "upcoming_boss", "") or "").upper()
            danger_known = bool(getattr(state, "danger_known", False))
            danger_lvl = max(0.0, min(1.0, float(getattr(state, "danger_level", 0.0) or 0.0)))
            boss_shred = float(getattr(state, "boss_armor_broken_pct", 0.0) or 0.0)
            my_ready = getattr(state, "hero_ability_ready", None)
            my_charge = getattr(state, "hero_ability_charge", None)
            my_cd = getattr(state, "my_hero_cooldown_sec", None)
            sp_ready = getattr(state, "battle_spell_ready", None)
            sp_charge = getattr(state, "battle_spell_charge", None)
            opp_mana = getattr(state, "opponent_mana", None)
            opp_ready = getattr(state, "opponent_hero_ready", None)
            opp_charge = getattr(state, "opponent_hero_charge", None)
            opp_cd = getattr(state, "opponent_hero_cooldown_sec", None)
            dmg_rate = getattr(state, "damage_rate", None)

            p_key = (
                self._geom_cache_key,
                summary["key"],
                toggle_sig,
                anim_step,
                int(round(line_w * 10.0)),
                arch_preset,
                auto_k,
                is_auto_active,
                mana,
                cost,
                can_spawn,
                round(boss_t, 1),
                upcoming_boss,
                danger_known,
                round(danger_lvl, 2),
                round(boss_shred, 1),
                my_ready,
                my_charge,
                my_cd,
                sp_ready,
                sp_charge,
                opp_mana,
                opp_ready,
                opp_charge,
                opp_cd,
                dmg_rate,
                tuple((id(r), getattr(r, "action_type", ""), getattr(r, "source_cell", ""), getattr(r, "target_cell", "")) for r in recs_to_draw),
            )
            if self._plan_cache_key == p_key and self._plan_cache_val is not None:
                blits, pills = self._plan_cache_val
            else:
                blits, pills = self._build_frame_plan(
                    w, h, cfg, state, board_obj, cells, summary, geom, recs_to_draw, toggle_sig, line_w, arch_preset, auto_k, is_auto_active
                )
                self._plan_cache_key = p_key
                self._plan_cache_val = (blits, pills)

            for px, py, pm in blits:
                painter.drawPixmap(px, py, pm)
            for px, py, pw, ph, pr, p_acc, p_txt, p_tc, p_pt in pills:
                pm, pad = self._get_frosted_panel(pw, ph, pr, p_acc, text=p_txt, text_color=p_tc, font_pt=p_pt, bold=True)
                painter.drawPixmap(px - pad, py - pad, pm)

        except Exception as exc:
            logger.debug(f"Error in overlay paintEvent: {exc}")
        finally:
            painter.end()

    def _build_frame_plan(
        self,
        w: int,
        h: int,
        cfg: Any,
        state: Any,
        board_obj: Any,
        cells: Any,
        summary: Dict[str, Any],
        geom: Tuple[Any, ...],
        recs_to_draw: list[Any],
        toggle_sig: Tuple[bool, ...],
        line_w: float,
        arch_preset: str,
        auto_k: str,
        is_auto_active: bool,
    ) -> Tuple[list[Tuple[int, int, QPixmap]], list[Tuple[int, int, float, float, float, QColor, str, QColor, int]]]:
        """Builds pre-baked pixmap blit list and frosted-pill call list for near-zero paintEvent CPU."""
        blits: list[Tuple[int, int, QPixmap]] = []
        pills: list[Tuple[int, int, float, float, float, QColor, str, QColor, int]] = []

        class _BlitCollector:
            @staticmethod
            def drawPixmap(x: Any, y: Any, pm: QPixmap) -> None:
                blits.append((int(x), int(y), pm))

        collector = _BlitCollector()

        def queue_pill(rect: QRectF, accent: QColor, text: str, text_color: QColor, font_pt: int = 7) -> None:
            r = rect.height() * 0.5
            # Prime cache on first build too so frame 1 populates _glass_cache & draws properly
            pills.append((int(round(rect.left())), int(round(rect.top())), rect.width(), rect.height(), r, accent, text, text_color, font_pt))

        (
            animate_pulse,
            keystone_on,
            rank_preview_on,
            dps_on,
            summon_counter_on,
            dodge_on,
            stacks_on,
            armor_shred_on,
            boss_threat_on,
            ability_rings_on,
            mvp_on,
            mana_progress_on,
            board_pressure_on,
            opp_hud_on,
            synergy_on,
        ) = toggle_sig

        (
            vx,
            vy,
            vw,
            vh,
            bx,
            by,
            bw,
            bh,
            rows,
            cols,
            cell_w,
            cell_h,
            cell_map,
            rc_map,
            summon_rect,
            hero_rect,
            spell_rect,
            deck_rect,
        ) = geom

        def get_cell_rect(lbl: str) -> Optional[Tuple[float, float, QRectF]]:
            return cell_map.get(lbl)

        occupied_cells = summary["occupied_cells"]
        board_occupied = summary["occupied_count"]
        top_left_busy: set[str] = set()
        top_right_busy: set[str] = set()
        bottom_busy: set[str] = set()

        if synergy_on:
            self._draw_synergy_links(collector, cells, rows, cols, rc_map, state_key=summary["key"])

        if board_pressure_on and board_occupied >= 14:
            is_full = board_occupied >= max(15, rows * cols)
            p_col = _NEON_CORAL if is_full else _NEON_AMBER
            p_rect = QRectF(bx - 4.0, by - 4.0, bw + 8.0, bh + 8.0)
            cycle = sum(_DASH_TELEMETRY)
            d_off = ((self._anim_phase * cycle) % cycle) if is_full else 0.0
            self._draw_segmented_neon_rect(
                collector,
                p_rect,
                self._color_alpha(p_col, 224 if is_full else 184),
                radius=8.0,
                core_w=2.0,
                pattern=_DASH_TELEMETRY,
                dash_offset=d_off,
            )
            tag_txt = f"{board_occupied}/15 FULL" if is_full else f"{board_occupied}/15"
            tag_w = 66.0 if is_full else 44.0
            queue_pill(QRectF(bx, by - 25.0, tag_w, 16.0), p_col, tag_txt, _INK_DANGER if is_full else _INK_WARN, 7)

        if boss_threat_on:
            boss_t = float(getattr(state, "boss_timer_sec", 30.0) or 30.0)
            upcoming_boss = str(getattr(state, "upcoming_boss", "") or "").upper()
            danger_known = bool(getattr(state, "danger_known", False))
            danger_lvl = max(0.0, min(1.0, float(getattr(state, "danger_level", 0.0) or 0.0)))
            boss_urgent = (0.0 <= boss_t <= 12.0) and (upcoming_boss not in ("", "UNKNOWN") or boss_t < 12.0)
            wave_urgent = danger_known and danger_lvl >= 0.60
            if boss_urgent or wave_urgent:
                is_crit = (boss_urgent and boss_t <= 7.0) or (danger_known and danger_lvl >= 0.80)
                t_col = _NEON_CORAL if is_crit else _NEON_AMBER
                ratio = max(
                    max(0.10, min(1.0, (12.0 - boss_t) / 12.0)) if boss_urgent else 0.0,
                    danger_lvl if wave_urgent else 0.0,
                )
                cycle = sum(_DASH_FLOW)
                off_q = int(round((self._anim_phase * cycle) % cycle)) if is_crit else 0
                self._draw_segmented_hbar(collector, bx, by - 7.0, bw, ratio, t_col, off_q)
                b_txt = f"BOSS {int(math.ceil(max(0.0, boss_t)))}s" if boss_urgent else f"THREAT {int(round(danger_lvl * 100))}%"
                b_w = max(58.0, self._text_width(b_txt, 7, True) + 14.0)
                queue_pill(QRectF(bx + bw - b_w, by - 25.0, b_w, 16.0), t_col, b_txt, _INK_DANGER if is_crit else _INK_WARN, 7)

        if keystone_on:
            notch_pm = self._keystone_notch_pm
            for lbl, _, _, _, _, is_ks in occupied_cells:
                if not is_ks:
                    continue
                coords = get_cell_rect(lbl)
                if coords:
                    rc = coords[2]
                    collector.drawPixmap(int(round(rc.left())), int(round(rc.top())), notch_pm)

        if stacks_on:
            pulse_a = _quantize_alpha(int(144 + 96 * math.sin(self._anim_phase * 2.0 * math.pi)))
            for lbl, unit_clean, _, st, _, _ in occupied_cells:
                coords = get_cell_rect(lbl)
                if not coords:
                    continue
                r_cell = coords[2]
                if unit_clean in ("scrapper", "dragon", "herodragon", "pawnherodragon"):
                    eat_count = st % 4
                    ring_rad = min(r_cell.width(), r_cell.height()) * 0.40
                    self._draw_scrapper_ring(collector, coords[0], coords[1], ring_rad, eat_count, pulse_a)
                    badge_rect = QRectF(r_cell.right() - 28.0, r_cell.top() + 3.0, 25.0, 14.0)
                    b_acc = _NEON_AMBER if eat_count == 3 else _NEON_GREEN
                    queue_pill(badge_rect, b_acc, f"{eat_count}/4", _INK_WARN if eat_count == 3 else _NEON_MINT, 7)
                    top_right_busy.add(lbl)
                elif st > 0:
                    is_sword = unit_clean in ("sword", "mysticalsword", "enchantedsword")
                    if is_sword and st >= 10:
                        queue_pill(QRectF(r_cell.right() - 30.0, r_cell.top() + 3.0, 27.0, 14.0), _NEON_AMBER, "MAX", _INK_WARN, 7)
                        top_right_busy.add(lbl)
                    else:
                        txt = f"×{st}"
                        pw = max(24.0, self._text_width(txt, 7, True) + 10.0)
                        queue_pill(QRectF(r_cell.right() - pw - 2.0, r_cell.top() + 3.0, pw, 14.0), _NEON_SKY, txt, _INK_PRIMARY, 7)
                        top_right_busy.add(lbl)

        seen_merge_pairs: set[frozenset[str]] = set()
        drawn_merges = 0
        if dodge_on and summary["targeted_labels"]:
            dodge_a = _quantize_alpha(int(184 + 64 * math.sin(self._anim_phase * 2.0 * math.pi)))
            dodge_col = self._color_alpha(_NEON_CORAL, dodge_a)
            dodge_fill = self._color_alpha(_NEON_CORAL, 16)
            for lbl in summary["targeted_labels"]:
                coords = get_cell_rect(lbl)
                if not coords:
                    continue
                r_cell = coords[2]
                self._draw_corner_brackets(collector, r_cell.adjusted(4.0, 4.0, -4.0, -4.0), dodge_col, 2.5, fill=dodge_fill, with_edge_ticks=True)
                queue_pill(QRectF(r_cell.center().x() - 17.0, r_cell.bottom() - 15.0, 34.0, 14.0), dodge_col, "УДАР", _INK_DANGER, 7)
                bottom_busy.add(lbl)

            for d_src_u, d_tgt_u in summary["dodge_moves"]:
                if drawn_merges >= 2:
                    break
                pair_id = frozenset((d_src_u, d_tgt_u))
                s_coords = get_cell_rect(d_src_u)
                t_coords = get_cell_rect(d_tgt_u)
                if s_coords and t_coords and d_src_u != d_tgt_u and pair_id not in seen_merge_pairs:
                    seen_merge_pairs.add(pair_id)
                    self._draw_curved_arrow(
                        collector,
                        s_coords[0],
                        s_coords[1],
                        t_coords[0],
                        t_coords[1],
                        _NEON_CORAL,
                        _COL_ARROW_BACKING,
                        min(3.2, line_w + 0.2),
                        cell_w,
                        cell_h,
                        is_primary=True,
                        animate_pulse=animate_pulse,
                        glyph="!",
                        speed_mult=1.8,
                    )
                    drawn_merges += 1

        targeted_labels = summary["targeted_labels"]
        for rec_idx, rec in enumerate(recs_to_draw):
            is_primary = rec_idx == 0
            action_type = str(getattr(rec, "action_type", "") or "").upper()
            src_lbl = str(getattr(rec, "source_cell", "") or "").strip().upper()
            tgt_lbl = str(getattr(rec, "target_cell", "") or "").strip().upper()
            is_shaman = "shaman" in str(getattr(rec, "unit_type", "") or "").lower()
            palette_key = "shaman_boost" if is_shaman else str(getattr(rec, "merge_kind", "standard") or "standard")
            base_accent, base_backing = _MERGE_PALETTE.get(palette_key, _MERGE_DEFAULT)

            btn_w = 2.2 if is_primary else 1.5
            cycle_t = sum(_DASH_TELEMETRY)
            btn_off = ((self._anim_phase * cycle_t) % cycle_t) if animate_pulse else 0.0

            if "SUMMON" in action_type:
                self._draw_segmented_neon_rect(
                    collector, summon_rect, self._color_alpha(_NEON_GREEN, 232 if is_primary else 128), radius=8.0, core_w=btn_w, pattern=_DASH_TELEMETRY, dash_offset=btn_off
                )
                continue
            if "HERO" in action_type:
                self._draw_segmented_neon_rect(
                    collector, hero_rect, self._color_alpha(_NEON_AMBER, 232 if is_primary else 128), radius=8.0, core_w=btn_w, pattern=_DASH_TELEMETRY, dash_offset=btn_off
                )
                continue
            if "ABILITY" in action_type or "SPELL" in action_type:
                self._draw_segmented_neon_rect(
                    collector, spell_rect, self._color_alpha(_NEON_PURPLE, 232 if is_primary else 128), radius=8.0, core_w=btn_w, pattern=_DASH_TELEMETRY, dash_offset=btn_off
                )
                continue
            if "UPGRADE" in action_type:
                slot_idx = self._resolve_upgrade_slot_index(rec)
                if slot_idx is not None:
                    sw = deck_rect.width() / 5.0
                    pad_x = max(2.0, sw * 0.06)
                    sl = deck_rect.left() + slot_idx * sw + pad_x
                    sr = deck_rect.left() + (slot_idx + 1) * sw - pad_x
                    st_y = deck_rect.top()
                    cycle_f = sum(_DASH_FLOW)
                    off_q = int(round((self._anim_phase * cycle_f) % cycle_f)) if animate_pulse else 0
                    bob_q = int(round(-1.5 * math.sin(self._anim_phase * 2.0 * math.pi))) if animate_pulse else 0
                    self._draw_upgrade_bracket(collector, sl, sr, st_y, is_primary, btn_w, off_q, bob_q)
                continue

            reason_l = str(getattr(rec, "reason", "") or "").lower()
            is_clearance = palette_key in ("scrapper_consume", "dragon_consume") or "consume" in reason_l or "deadlock" in reason_l
            if is_clearance and hasattr(board_obj, "get_cell_by_label"):
                c_src = board_obj.get_cell_by_label(src_lbl)
                c_tgt = board_obj.get_cell_by_label(tgt_lbl)
                u_src = _norm_unit(getattr(c_src, "unit_type", "")) if c_src else ""
                u_tgt = _norm_unit(getattr(c_tgt, "unit_type", "")) if c_tgt else ""
                if any(s in u_src for s in ("scrapper", "dragon", "herodragon")) and not any(s in u_tgt for s in ("scrapper", "dragon", "herodragon")):
                    src_lbl, tgt_lbl = tgt_lbl, src_lbl

            if not src_lbl or drawn_merges >= 2:
                continue
            if tgt_lbl and tgt_lbl != src_lbl:
                pair_id = frozenset((src_lbl, tgt_lbl))
                if pair_id in seen_merge_pairs:
                    continue
                seen_merge_pairs.add(pair_id)

            src_info = get_cell_rect(src_lbl)
            tgt_info = get_cell_rect(tgt_lbl) if tgt_lbl else None
            is_primary_merge = drawn_merges == 0
            is_dodge_evac = src_lbl in targeted_labels or tgt_lbl in targeted_labels
            m_accent = _NEON_CORAL if is_dodge_evac else (base_accent if is_primary_merge else self._color_alpha(base_accent, 112))
            m_lw = line_w if is_primary_merge else max(1.5, line_w * 0.6)
            fill_tint = self._color_alpha(m_accent, 12 if is_primary_merge else 5)

            if src_info:
                self._draw_corner_brackets(collector, src_info[2].adjusted(4.0, 4.0, -4.0, -4.0), m_accent, m_lw * 0.85, fill=fill_tint, with_edge_ticks=is_primary_merge)
            if tgt_info and tgt_lbl != src_lbl:
                tgt_brackets = tgt_info[2].adjusted(4.0, 4.0, -4.0, -4.0)
                self._draw_corner_brackets(collector, tgt_brackets, self._color_alpha(m_accent, 200 if is_primary_merge else 96), max(1.4, m_lw * 0.72), fill=fill_tint, with_edge_ticks=is_primary_merge)
                if is_primary_merge and not is_clearance and rank_preview_on and tgt_lbl not in top_right_busy:
                    cur_rank = 1
                    if hasattr(board_obj, "get_cell_by_label"):
                        c_tgt = board_obj.get_cell_by_label(tgt_lbl)
                        c_src = board_obj.get_cell_by_label(src_lbl)
                        c_found = c_tgt if (c_tgt and getattr(c_tgt, "rank", 0)) else c_src
                        if c_found and getattr(c_found, "rank", 0):
                            cur_rank = int(c_found.rank)
                    next_rank = min(7, cur_rank + 1)
                    queue_pill(QRectF(tgt_brackets.right() - 24.0, tgt_brackets.top() + 1.0, 22.0, 14.0), m_accent, f"R{next_rank}", _INK_PRIMARY, 7)
                    top_right_busy.add(tgt_lbl)

            if src_info and tgt_info and src_lbl != tgt_lbl:
                self._draw_curved_arrow(
                    collector,
                    src_info[0],
                    src_info[1],
                    tgt_info[0],
                    tgt_info[1],
                    m_accent,
                    base_backing,
                    m_lw,
                    cell_w,
                    cell_h,
                    is_primary=is_primary_merge,
                    animate_pulse=animate_pulse,
                    glyph=_MERGE_GLYPH.get(palette_key, ""),
                    speed_mult=1.8 if is_dodge_evac else 1.0,
                )
                drawn_merges += 1

        occupied_dmg = summary["occupied_dmg"]
        mvp_lbl = summary["mvp_lbl"] if mvp_on else ""
        mvp_pct = summary["mvp_pct"] if mvp_on else 0
        if (dps_on or mvp_on) and occupied_dmg:
            if dps_on:
                for lbl, dmg in occupied_dmg:
                    if dmg < 1_000.0 or lbl in bottom_busy:
                        continue
                    coords = get_cell_rect(lbl)
                    if coords:
                        r_cell = coords[2]
                        dmg_str = _format_compact_number(dmg)
                        pw = max(32.0, self._text_width(dmg_str, 7, True) + 10.0)
                        acc = _NEON_MINT if lbl == mvp_lbl else _GLASS_MUTED_ACCENT
                        queue_pill(QRectF(r_cell.right() - pw - 2.0, r_cell.bottom() - 15.0, pw, 14.0), acc, dmg_str, _INK_PRIMARY, 7)
                        bottom_busy.add(lbl)
            if mvp_lbl and mvp_lbl not in top_left_busy:
                coords = get_cell_rect(mvp_lbl)
                if coords:
                    r_cell = coords[2]
                    mvp_str = f"♛ {mvp_pct}%"
                    pw = max(34.0, self._text_width(mvp_str, 7, True) + 10.0)
                    queue_pill(QRectF(r_cell.left() + 3.0, r_cell.top() + 3.0, pw, 14.0), _NEON_MINT, mvp_str, _NEON_MINT, 7)
                    top_left_busy.add(mvp_lbl)

        if armor_shred_on:
            pawn_shreds = summary["pawn_shreds"]
            pawn_debuffs = summary["pawn_debuffs"]
            if pawn_shreds or pawn_debuffs:
                for lbl, _, _, _, _, _ in occupied_cells:
                    if lbl not in pawn_shreds and lbl not in pawn_debuffs:
                        continue
                    coords = get_cell_rect(lbl)
                    if not coords:
                        continue
                    r_cell = coords[2]
                    t_y = r_cell.top() + (19.0 if (lbl in top_left_busy or lbl in top_right_busy) else 3.0)
                    if lbl in pawn_shreds:
                        queue_pill(QRectF(r_cell.center().x() - 18.0, t_y, 36.0, 14.0), _NEON_AMBER, f"-{float(pawn_shreds[lbl]):.0f}%", _INK_WARN, 7)
                    elif lbl in pawn_debuffs:
                        queue_pill(QRectF(r_cell.center().x() - 18.0, t_y, 36.0, 14.0), _NEON_CORAL, f"{float(pawn_debuffs[lbl]):.0f}%", _INK_DANGER, 7)

        mana = getattr(state, "mana", None)
        cost = getattr(state, "summon_cost", None)
        if summon_counter_on and mana is not None:
            avail = calc_available_summons(mana, cost or 100)
            if avail > 0:
                chip_w = 34.0
                chip_h = 16.0
                chip_x = max(vx + 4.0, min(vx + vw - chip_w - 4.0, summon_rect.right() - chip_w + 4.0))
                chip_y = max(vy + 4.0, min(vy + vh - chip_h - 4.0, summon_rect.top() - 8.0))
                queue_pill(QRectF(chip_x, chip_y, chip_w, chip_h), _NEON_GREEN, f"+{avail}", _NEON_MINT, 8)

        if mana_progress_on and mana is not None:
            eff_cost = int(cost or 100)
            can_spawn = getattr(state, "can_spawn", None)
            if eff_cost > 0 and mana < eff_cost and can_spawn is not True:
                ratio = max(0.0, min(1.0, float(mana) / float(eff_cost)))
                bar_y = summon_rect.bottom() - 2.0
                self._draw_segmented_hbar(collector, summon_rect.left() + 6.0, bar_y, max(10.0, summon_rect.width() - 12.0), ratio, _NEON_MINT, 0)

        if ability_rings_on:
            my_ready = getattr(state, "hero_ability_ready", None)
            my_charge = getattr(state, "hero_ability_charge", None)
            my_cd = getattr(state, "my_hero_cooldown_sec", None)
            if my_ready is not None or my_charge is not None or my_cd is not None:
                h_ready = my_ready is True
                if h_ready:
                    h_prog = 1.0
                elif my_charge is not None:
                    h_prog = max(0.0, min(1.0, float(my_charge)))
                elif my_cd is not None and isinstance(my_cd, (int, float)) and math.isfinite(my_cd):
                    h_prog = max(0.05, min(0.95, 1.0 - float(my_cd) / 60.0))
                else:
                    h_prog = 0.0
                self._draw_ability_ring(collector, hero_rect, _NEON_GREEN, h_ready, h_prog, ring_scale=0.45)

                h_chip_w = max(56.0, min(84.0, float(int(round(max(hero_rect.width() * 0.78, 56.0) / 2.0) * 2))))
                h_chip_h = 16.0
                h_x = max(vx + 4.0, min(vx + vw - h_chip_w - 4.0, hero_rect.center().x() - h_chip_w * 0.5))
                h_y = max(vy + 4.0, min(vy + vh - h_chip_h - 4.0, hero_rect.top() - h_chip_h - 4.0))
                h_rect = QRectF(h_x, h_y, h_chip_w, h_chip_h)
                if h_ready:
                    queue_pill(h_rect, _NEON_GREEN, "HERO", _NEON_MINT, 7)
                elif my_cd is not None and isinstance(my_cd, (int, float)) and math.isfinite(my_cd):
                    queue_pill(h_rect, _GLASS_MUTED_ACCENT, f"H {int(my_cd)}s", _INK_SECONDARY, 7)
                else:
                    queue_pill(h_rect, _GLASS_MUTED_ACCENT, "HERO", _INK_SECONDARY, 7)

            sp_ready = getattr(state, "battle_spell_ready", None)
            sp_charge = getattr(state, "battle_spell_charge", None)
            if sp_ready is not None or sp_charge is not None:
                sp_is_ready = sp_ready is True
                sp_prog = 1.0 if sp_is_ready else (max(0.0, min(1.0, float(sp_charge))) if sp_charge is not None else 0.0)
                self._draw_ability_ring(collector, spell_rect, _NEON_PURPLE, sp_is_ready, sp_prog, ring_scale=0.42)

        status_base = f"АВТО·{auto_k}" if is_auto_active else f"РУЧН·{auto_k}"
        dmg_rate = getattr(state, "damage_rate", None) if mvp_on else None
        if dmg_rate is not None and float(dmg_rate) > 0.0:
            status_text = f"{status_base} · DPS {_format_compact_number(float(dmg_rate))}"
        else:
            arch_lbl = _ARCHETYPE_SHORT.get(arch_preset, "")
            status_text = f"{status_base} · {arch_lbl}" if arch_lbl else status_base

        status_w = int(min(200, max(106, int(round((self._text_width(status_text, 7, True) + 28.0) / 2.0) * 2))))
        st_acc = _NEON_MINT if is_auto_active else _GLASS_MUTED_ACCENT
        st_dot = _NEON_GREEN if is_auto_active else _INK_SECONDARY
        st_pm, st_pad = self._get_status_pill_pixmap(status_w, 22, st_acc, st_dot, status_text)
        collector.drawPixmap(10 - st_pad, 10 - st_pad, st_pm)

        if opp_hud_on:
            opp_mana = getattr(state, "opponent_mana", None)
            opp_ready = getattr(state, "opponent_hero_ready", None)
            opp_charge = getattr(state, "opponent_hero_charge", None)
            opp_cd = getattr(state, "opponent_hero_cooldown_sec", None)
            if opp_mana is not None or opp_ready is not None or opp_charge is not None or opp_cd is not None:
                opp_w = 136
                opp_h = 22
                opp_x = w - opp_w - 10
                opp_is_ready = opp_ready is True
                opp_acc = _NEON_AMBER if opp_is_ready else _GLASS_MUTED_ACCENT
                mana_str = f"OPP {_format_compact_number(float(opp_mana))}" if opp_mana is not None else "OPP —"
                if opp_is_ready:
                    o_prog = 1.0
                elif opp_charge is not None:
                    o_prog = max(0.0, min(1.0, float(opp_charge)))
                elif opp_cd is not None and isinstance(opp_cd, (int, float)) and math.isfinite(opp_cd):
                    o_prog = max(0.08, min(0.92, 1.0 - float(opp_cd) / 60.0))
                else:
                    o_prog = 0.0
                prog_q = max(0, min(20, int(round(o_prog * 20.0))))
                cd_str = f"{int(opp_cd)}" if (not opp_is_ready and opp_cd is not None and isinstance(opp_cd, (int, float)) and math.isfinite(opp_cd)) else ""
                o_pm, o_pad = self._get_opp_pill_pixmap(opp_w, opp_h, opp_acc, mana_str, prog_q, opp_is_ready, cd_str)
                collector.drawPixmap(opp_x - o_pad, 10 - o_pad, o_pm)

                if opp_is_ready:
                    dot_a = _quantize_alpha(int(176 + 72 * math.sin(self._anim_phase * 2.0 * math.pi)))
                    dot_key = ("oppdot", dot_a)
                    dot_pm = self._stroke_cache.get(dot_key)
                    if dot_pm is None:
                        dot_pm = QPixmap(10, 10)
                        dot_pm.fill(Qt.GlobalColor.transparent)
                        dp = QPainter(dot_pm)
                        dp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                        dp.setPen(Qt.PenStyle.NoPen)
                        dp.setBrush(self._color_alpha(_NEON_AMBER, dot_a))
                        dp.drawEllipse(QPointF(5.0, 5.0), 3.0, 3.0)
                        dp.end()
                        self._put_stroke_cache(dot_key, dot_pm)
                    else:
                        self._stroke_cache.move_to_end(dot_key)
                    collector.drawPixmap(opp_x + opp_w - 15, 10 + 6, dot_pm)

        if armor_shred_on:
            boss_shred = float(getattr(state, "boss_armor_broken_pct", 0.0) or 0.0)
            if boss_shred > 0.0:
                b_w = 122
                b_h = 22
                b_x = int(round(w * 0.5 - b_w * 0.5))
                shred_col = _NEON_CORAL if boss_shred >= 35.0 else _NEON_AMBER
                text_col = _INK_DANGER if boss_shred >= 35.0 else _INK_WARN
                b_pm, b_pad = self._get_shred_pill_pixmap(b_w, b_h, shred_col, int(round(boss_shred)), text_col)
                collector.drawPixmap(b_x - b_pad, 10 - b_pad, b_pm)

        return blits, pills
