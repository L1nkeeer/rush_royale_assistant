"""
In-game transparent HUD overlay directly over the game window (WinRR.exe).
Renders tactical AI recommendations (neon directional arrows, cell glow, keystone protection aura)
with 100% click-through (WS_EX_TRANSPARENT) so mouse input passes seamlessly into the game.
"""

from __future__ import annotations

import logging
import math
import os
import time
from typing import Any, Dict, Optional, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

from ai.archetypes import ArchetypeEngine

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

_MERGE_PALETTE: Dict[str, Tuple[QColor, QColor]] = {
    "dryad_upgrade": (QColor("#10B981"), QColor(16, 185, 129, 70)),
    "harlequin_copy": (QColor("#A855F7"), QColor(168, 85, 247, 70)),
    "scrapper_consume": (QColor("#EC4899"), QColor(236, 72, 153, 70)),
    "shaman_boost": (QColor("#F59E0B"), QColor(245, 158, 11, 75)),
}
_MERGE_DEFAULT = (QColor("#00E5FF"), QColor(0, 229, 255, 70))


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


class InGameTacticalOverlay(QWidget):
    """Transparent click-through overlay that projects AI move recommendations over WinRR.exe."""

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

        # Configure window flags: frameless, top-level on top, transparent, tool (hidden from taskbar)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        # Periodic geometry synchronizer to follow WinRR.exe position/size
        self._geom_timer = QTimer(self)
        self._geom_timer.setInterval(90)
        self._geom_timer.timeout.connect(self._sync_geometry)
        self._geom_timer.start()

        # Smooth pulse animation timer (30 FPS)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._anim_timer.start()

    def closeEvent(self, event) -> None:
        """Stops background timers cleanly on close to avoid resource leakage."""
        if hasattr(self, "_geom_timer") and self._geom_timer.isActive():
            self._geom_timer.stop()
        if hasattr(self, "_anim_timer") and self._anim_timer.isActive():
            self._anim_timer.stop()
        super().closeEvent(event)

    def _on_anim_tick(self) -> None:
        """Drives the smooth flowing energy particle along the merge arrow."""
        if not self.isVisible() or not bool(getattr(self.config, "in_game_overlay_animated_pulse", True)):
            return
        # Only repaint when there is an active recommendation requiring animation, or dodging alert
        has_dodge = bool(getattr(self.config, "in_game_overlay_dodge_helper", True)) and bool(getattr(self._state, "targeted_cells", None))
        if self._recommendation is None and not has_dodge:
            return
        self._anim_phase = (self._anim_phase + 0.05) % 1.0
        self.update()

    def set_target_hwnd(self, hwnd: int) -> None:
        """Sets the WinRR.exe target window handle."""
        if hwnd and int(hwnd) == int(self.winId()):
            return
        if self._target_hwnd != hwnd:
            self._target_hwnd = hwnd
            self._last_target_geom = None
            self._sync_geometry()

    def set_session_active(self, active: bool) -> None:
        """Controls whether an assistant monitoring/recording session is active."""
        self._session_active = bool(active)
        if not self._session_active:
            self._recommendation = None
            self._recommendations = []
            self._state = None
            if self.isVisible():
                self.hide()
        else:
            self._sync_geometry()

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
        if calib is not None:
            self._calib = calib
        if viewport_offset is not None:
            self._viewport_offset = viewport_offset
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
            # Never fall back to WDA_MONITOR (0x1): that renders a solid black box
            # over the game client in DXGI captures.
            if set_affinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
                self._capture_excluded_hwnd = hwnd
        except Exception as exc:
            logger.debug(f"Could not apply WDA_EXCLUDEFROMCAPTURE: {exc}")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._setup_click_through()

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

                # Exclude assistant windows explicitly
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
        """Tracks the position, size, and visibility of the target game window."""
        if not IS_WINDOWS:
            return

        if not self._session_active:
            if self.isVisible():
                self.hide()
            return

        if not bool(getattr(self.config, "in_game_overlay_enabled", True)):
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

            # Show when game window or assistant is active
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
                self.setGeometry(*target_geom)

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
        if self._viewport_offset and len(self._viewport_offset) == 4:
            vx, vy, vw, vh = self._viewport_offset
            if vw > 0 and vh > 0:
                if vx == 0 and vy == 0:
                    return 0.0, 0.0, float(w), float(h)
                if vy == 0 and vx > 0:
                    scale = float(h) / float(vh)
                    return vx * scale, 0.0, vw * scale, float(h)
                if vx == 0 and vy > 0:
                    scale = float(w) / float(vw)
                    return 0.0, vy * scale, float(w), vh * scale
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

        bx = vx + bt_x * vw
        by = vy + bt_y * vh
        bw = bw_ratio * vw
        bh = bh_ratio * vh
        return bx, by, bw, bh, rows, cols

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

    def paintEvent(self, event) -> None:
        w = self.width()
        h = self.height()
        if w < 100 or h < 100:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        opacity = max(0.2, min(1.0, float(getattr(self.config, "in_game_overlay_opacity", 0.85) or 0.85)))
        line_w = max(1.5, min(8.0, float(getattr(self.config, "in_game_overlay_line_width", 3) or 3)))
        painter.setOpacity(opacity)

        try:
            bx, by, bw, bh, rows, cols = self._board_geometry(w, h)
            cell_w = bw / max(1, cols)
            cell_h = bh / max(1, rows)

            board_obj = getattr(self._state, "board", None) if self._state is not None else None
            board_occupied = (
                sum(1 for c in getattr(board_obj, "cells", []) if not getattr(c, "is_empty", True))
                if board_obj is not None
                else 0
            )
            in_match = (
                self._state is not None
                and str(getattr(self._state, "game_screen_state", "") or "").upper() == "IN_MATCH"
                and board_occupied > 0
            )

            def get_cell_rect(lbl: str) -> Optional[Tuple[float, float, QRectF]]:
                lbl = (lbl or "").strip().upper()
                if len(lbl) < 2:
                    return None
                r = _ROW_INDEX.get(lbl[0])
                if r is None:
                    return None
                try:
                    c = int(lbl[1:]) - 1
                except ValueError:
                    return None
                if not (0 <= r < rows and 0 <= c < cols):
                    return None
                x0 = bx + c * cell_w
                y0 = by + r * cell_h
                return x0 + cell_w / 2.0, y0 + cell_h / 2.0, QRectF(x0, y0, cell_w, cell_h)

            # 1. Golden Keystone Protection Aura
            if in_match and bool(getattr(self.config, "in_game_overlay_keystone_aura", True)):
                if self._state and hasattr(self._state, "board") and self._state.board:
                    # Determine active archetype protected cells
                    arch_preset = str(getattr(self.config, "deck_archetype", "AUTO") or "AUTO").upper()
                    arch_engine = ArchetypeEngine()
                    active_archetype = arch_engine.detect_archetype(self._state, override=arch_preset)
                    archetype_protected = arch_engine.find_protected_cells(self._state, active_archetype)

                    painter.setPen(QPen(QColor(245, 158, 11, 220), line_w + 0.5))
                    painter.setBrush(QColor(245, 158, 11, 35))
                    for cell in getattr(self._state.board, "cells", []):
                        try:
                            if getattr(cell, "is_empty", False):
                                continue
                            lbl = getattr(cell, "label", "")
                            rank = int(getattr(cell, "rank", 0) or 0)
                            unit_type = str(getattr(cell, "unit_type", "") or "").strip().lower()
                            unit_clean = unit_type.replace("_", "")

                            # Highlight if cell is part of the deck archetype core formation, or high-rank keystone
                            is_arch_keystone = lbl in archetype_protected
                            is_rank_keystone = rank >= 3 and (unit_type in _KEYSTONE_UNITS or unit_clean in _KEYSTONE_UNITS)

                            if is_arch_keystone or is_rank_keystone:
                                coords = get_cell_rect(lbl)
                                if coords:
                                    r_cell = coords[2].adjusted(4, 4, -4, -4)
                                    painter.drawRoundedRect(r_cell, 8, 8)
                        except Exception:
                            continue

            # 1.5. Dodge Helper: Boss Threat & Targeted Cell Emergency Evacuation
            if in_match and bool(getattr(self.config, "in_game_overlay_dodge_helper", True)):
                targeted_map = getattr(self._state, "targeted_cells", {}) or {}
                if self._state and hasattr(self._state, "board") and self._state.board:
                    for cell in getattr(self._state.board, "cells", []):
                        lbl = getattr(cell, "label", "")
                        is_threat = getattr(cell, "is_targeted", False) or (lbl in targeted_map)
                        if is_threat and not getattr(cell, "is_empty", False):
                            coords = get_cell_rect(lbl)
                            if coords:
                                r_cell = coords[2].adjusted(3, 3, -3, -3)
                                # Urgent Crimson-Amber warning pulse
                                threat_alpha = int(160 + 80 * math.sin(self._anim_phase * 2 * math.pi))
                                painter.setPen(QPen(QColor(239, 68, 68, threat_alpha), line_w + 1.2, Qt.PenStyle.DashLine))
                                painter.setBrush(QColor(239, 68, 68, 30))
                                painter.drawRoundedRect(r_cell, 8, 8)

                                # Tiny warning badge in corner
                                b_w, b_h = 32.0, 15.0
                                b_rect = QRectF(r_cell.left() + 3.0, r_cell.top() + 3.0, b_w, b_h)
                                painter.setBrush(QColor(20, 10, 10, 220))
                                painter.setPen(QPen(QColor(239, 68, 68, 220), 1.0))
                                painter.drawRoundedRect(b_rect, 3, 3)
                                painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                                painter.setPen(QColor(254, 202, 202, 240))
                                painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, "УДАР")

                                # Search for an emergency dodge merge partner
                                for partner in getattr(self._state.board, "cells", []):
                                    if partner.label != cell.label and not partner.is_empty:
                                        u1 = str(getattr(cell, "unit_type", "") or "").lower()
                                        u2 = str(getattr(partner, "unit_type", "") or "").lower()
                                        r1 = int(getattr(cell, "rank", 0) or 0)
                                        r2 = int(getattr(partner, "rank", 0) or 0)
                                        is_match = (r1 == r2) and (u1 == u2 or u1 == "mime" or u2 == "mime")
                                        if is_match:
                                            p_coords = get_cell_rect(partner.label)
                                            if p_coords:
                                                sx, sy, _ = coords
                                                tx, ty, _ = p_coords

                                                # Glowing Crimson-Orange Emergency Dodge Arrow
                                                painter.setPen(QPen(QColor(245, 158, 11, 140), line_w * 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                                                painter.drawLine(int(sx), int(sy), int(tx), int(ty))
                                                painter.setPen(QPen(QColor(239, 68, 68, 255), line_w + 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                                                painter.drawLine(int(sx), int(sy), int(tx), int(ty))

                                                # Arrowhead
                                                d_angle = math.atan2(ty - sy, tx - sx)
                                                d_size = min(cell_w, cell_h) * 0.28
                                                d_tip_x = tx - math.cos(d_angle) * (d_size * 0.35)
                                                d_tip_y = ty - math.sin(d_angle) * (d_size * 0.35)
                                                dp1 = QPointF(d_tip_x, d_tip_y)
                                                dp2 = QPointF(d_tip_x - d_size * math.cos(d_angle - math.pi / 6.0), d_tip_y - d_size * math.sin(d_angle - math.pi / 6.0))
                                                dp3 = QPointF(d_tip_x - d_size * math.cos(d_angle + math.pi / 6.0), d_tip_y - d_size * math.sin(d_angle + math.pi / 6.0))
                                                painter.setBrush(QColor(239, 68, 68, 255))
                                                painter.setPen(QPen(QColor(255, 255, 255, 220), 1))
                                                painter.drawPolygon(QPolygonF([dp1, dp2, dp3]))
                                                break

            # 1.8. Stack Counter: Scrapper Absorbs (Progress Ring) & Enchanted Sword Orbs
            if in_match and bool(getattr(self.config, "in_game_overlay_stacks_enabled", True)):
                pawn_stacks = getattr(self._state, "pawn_stacks", {}) or {}
                if self._state and hasattr(self._state, "board") and self._state.board:
                    for cell in getattr(self._state.board, "cells", []):
                        if getattr(cell, "is_empty", False):
                            continue
                        lbl = getattr(cell, "label", "")
                        unit_type = str(getattr(cell, "unit_type", "") or "").strip().lower()
                        unit_clean = unit_type.replace("_", "")
                        coords = get_cell_rect(lbl)
                        if not coords:
                            continue
                        r_cell = coords[2]
                        st = int(getattr(cell, "stacks", 0) or pawn_stacks.get(lbl, 0) or 0)

                        # Scrapper: Progress-Ring (e.g. 3/4) around the Scrapper
                        if unit_clean in ("scrapper", "dragon", "herodragon", "pawnherodragon"):
                            eat_count = st % 4
                            cx = r_cell.center().x()
                            cy = r_cell.center().y()
                            ring_rad = min(r_cell.width(), r_cell.height()) * 0.44
                            ring_box = QRectF(cx - ring_rad, cy - ring_rad, ring_rad * 2.0, ring_rad * 2.0)

                            # 4 segment angles (45, 135, 225, 315)
                            seg_angles = [45 * 16, 135 * 16, 225 * 16, 315 * 16]
                            for i in range(4):
                                if i < eat_count:
                                    # Filled segment (vibrant emerald neon)
                                    painter.setPen(QPen(QColor(16, 185, 129, 240), line_w + 0.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                                    painter.setBrush(Qt.BrushStyle.NoBrush)
                                    painter.drawArc(ring_box, seg_angles[i], 72 * 16)
                                else:
                                    # Empty segment
                                    if eat_count == 3 and i == 3:
                                        # 4th segment is ready! Amber pulse: 1 more to upgrade!
                                        p_alpha = int(120 + 90 * math.sin(self._anim_phase * 2 * math.pi))
                                        painter.setPen(QPen(QColor(245, 158, 11, p_alpha), line_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                                    else:
                                        painter.setPen(QPen(QColor(71, 85, 105, 130), line_w - 0.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                                    painter.setBrush(Qt.BrushStyle.NoBrush)
                                    painter.drawArc(ring_box, seg_angles[i], 72 * 16)

                            # Top-right corner badge: "3/4"
                            badge_w, badge_h = 24.0, 15.0
                            badge_rect = QRectF(r_cell.right() - badge_w - 3.0, r_cell.top() + 3.0, badge_w, badge_h)
                            painter.setBrush(QColor(10, 18, 26, 215))
                            border_col = QColor(245, 158, 11, 230) if eat_count == 3 else QColor(16, 185, 129, 210)
                            painter.setPen(QPen(border_col, 1.0))
                            painter.drawRoundedRect(badge_rect, 3, 3)
                            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                            painter.setPen(QColor(245, 158, 11, 255) if eat_count == 3 else QColor(52, 211, 153, 245))
                            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"{eat_count}/4")

                        # Sword / Enchanted Sword: up to 10 blue spheres along right edge
                        elif st > 0 or unit_clean in ("sword", "mysticalsword"):
                            dots_count = min(10, max(1, st)) if st > 0 else (1 if unit_clean in ("sword", "mysticalsword") else 0)
                            if dots_count > 0:
                                dot_r = 2.5
                                spacing = min(6.0, (r_cell.height() - 18.0) / 10.0)
                                start_x = r_cell.right() - 6.0
                                start_y = r_cell.top() + 8.0
                                for i in range(dots_count):
                                    if dots_count >= 10:
                                        painter.setBrush(QColor(245, 158, 11, 245))
                                    else:
                                        painter.setBrush(QColor(56, 189, 248, 235))
                                    painter.setPen(QPen(QColor(0, 229, 255, 90), 1))
                                    painter.drawEllipse(QPointF(start_x, start_y + i * spacing), dot_r, dot_r)

                                if dots_count >= 10:
                                    painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                                    painter.setPen(QColor(245, 158, 11, 245))
                                    painter.drawText(QRectF(start_x - 14, start_y - 8, 20, 10), Qt.AlignmentFlag.AlignCenter, "MAX")

            # 2. Active AI Recommendations (Arrows for Merges + Highlights for Summon/Upgrade/Hero/Spell)
            recs_to_draw = (
                (list(self._recommendations[:3]) if self._recommendations else (
                    [self._recommendation] if self._recommendation is not None else []
                ))
                if in_match
                else []
            )
            has_primary_summon_rec = False
            has_primary_hero_rec = False
            for rec_idx, rec in enumerate(recs_to_draw):
                is_primary = (rec_idx == 0)
                action_type = str(getattr(rec, "action_type", "")).upper()
                src_lbl = getattr(rec, "source_cell", "")
                tgt_lbl = getattr(rec, "target_cell", "")
                is_shaman = "shaman" in str(getattr(rec, "unit_type", "")).lower()
                palette_key = "shaman_boost" if is_shaman else str(getattr(rec, "merge_kind", "standard"))
                base_accent, base_glow = _MERGE_PALETTE.get(palette_key, _MERGE_DEFAULT)

                if is_primary:
                    accent = base_accent
                    glow = base_glow
                    cur_line_w = line_w
                else:
                    accent = QColor(base_accent.red(), base_accent.green(), base_accent.blue(), 135)
                    glow = QColor(base_glow.red(), base_glow.green(), base_glow.blue(), 32)
                    cur_line_w = max(1.5, line_w * 0.65)

                # Non-merge actions: Summon, Hero Ability, Battle Spell, Unit Upgrade
                if "SUMMON" in action_type:
                    s_rect = self._roi_rect(w, h, "summon", (0.525, 0.852, 0.11, 0.04))
                    painter.setPen(QPen(QColor(16, 185, 129, 235 if is_primary else 140), cur_line_w))
                    painter.setBrush(QColor(16, 185, 129, 45 if is_primary else 20))
                    painter.drawRoundedRect(s_rect, 8, 8)
                    if is_primary:
                        has_primary_summon_rec = True
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(220, 255, 240, 245))
                        painter.drawText(s_rect.adjusted(0, -18, 0, -s_rect.height()), Qt.AlignmentFlag.AlignCenter, "ПРИЗВАТЬ")
                    continue

                if "HERO" in action_type:
                    h_btn_rect = self._roi_rect(w, h, "hero", (0.795, 0.908, 0.163, 0.083))
                    painter.setPen(QPen(QColor(245, 158, 11, 235 if is_primary else 140), cur_line_w))
                    painter.setBrush(QColor(245, 158, 11, 45 if is_primary else 20))
                    painter.drawRoundedRect(h_btn_rect, 8, 8)
                    if is_primary:
                        has_primary_hero_rec = True
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(254, 243, 199, 245))
                        painter.drawText(h_btn_rect.adjusted(0, -18, 0, -h_btn_rect.height()), Qt.AlignmentFlag.AlignCenter, "ГЕРОЙ")
                    continue

                if "ABILITY" in action_type or "SPELL" in action_type:
                    sp_rect = self._roi_rect(w, h, "battle_spell", (0.712, 0.828, 0.130, 0.075))
                    painter.setPen(QPen(QColor(168, 85, 247, 235 if is_primary else 140), cur_line_w))
                    painter.setBrush(QColor(168, 85, 247, 45 if is_primary else 20))
                    painter.drawRoundedRect(sp_rect, 8, 8)
                    if is_primary:
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(243, 232, 255, 245))
                        painter.drawText(sp_rect.adjusted(0, -18, 0, -sp_rect.height()), Qt.AlignmentFlag.AlignCenter, "ЗАКЛИНАНИЕ")
                    continue

                if "UPGRADE" in action_type:
                    deck_rect = self._roi_rect(w, h, "deck", (0.037, 0.897, 0.747, 0.095))
                    slot_idx = getattr(rec, "slot_index", None)
                    if isinstance(slot_idx, int) and 0 <= slot_idx < 5:
                        sw = deck_rect.width() / 5.0
                        up_rect = QRectF(deck_rect.left() + slot_idx * sw, deck_rect.top(), sw, deck_rect.height())
                    else:
                        up_rect = deck_rect
                    painter.setPen(QPen(QColor(56, 189, 248, 235 if is_primary else 140), cur_line_w))
                    painter.setBrush(QColor(56, 189, 248, 40 if is_primary else 18))
                    painter.drawRoundedRect(up_rect, 8, 8)
                    if is_primary:
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(224, 242, 254, 245))
                        painter.drawText(up_rect.adjusted(0, -18, 0, -up_rect.height()), Qt.AlignmentFlag.AlignCenter, "АПГРЕЙД")
                    continue

                # For clearance (Scrapper / Dragon consume):
                # Ensure arrow strictly points from the sacrificial food pawn INTO the dragon/scrapper,
                # never dragging the dragon across the board.
                is_clearance = (
                    palette_key in ("scrapper_consume", "dragon_consume")
                    or "consume" in str(getattr(rec, "reason", "")).lower()
                    or "deadlock" in str(getattr(rec, "reason", "")).lower()
                )
                if is_clearance and self._state and hasattr(self._state, "board") and self._state.board:
                    c_src = self._state.board.get_cell_by_label(src_lbl)
                    c_tgt = self._state.board.get_cell_by_label(tgt_lbl)
                    u_src = str(getattr(c_src, "unit_type", "")).lower() if c_src else ""
                    u_tgt = str(getattr(c_tgt, "unit_type", "")).lower() if c_tgt else ""
                    if any(s in u_src for s in ("scrapper", "dragon", "herodragon")) and not any(s in u_tgt for s in ("scrapper", "dragon", "herodragon")):
                        src_lbl, tgt_lbl = tgt_lbl, src_lbl

                # Check if it's a merge recommendation
                if src_lbl and "SUMMON" not in action_type:
                    src_info = get_cell_rect(src_lbl)
                    tgt_info = get_cell_rect(tgt_lbl) if tgt_lbl else None

                    # Highlight Source cell (solid neon outline)
                    if src_info:
                        painter.setPen(QPen(accent, cur_line_w, Qt.PenStyle.SolidLine if is_primary else Qt.PenStyle.DashLine))
                        painter.setBrush(glow)
                        painter.drawRoundedRect(src_info[2].adjusted(3, 3, -3, -3), 8, 8)

                    # Highlight Target cell (dashed neon outline)
                    if tgt_info and tgt_lbl != src_lbl:
                        painter.setPen(QPen(accent, max(1.5, cur_line_w - 0.5), Qt.PenStyle.DashLine))
                        painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 35 if is_primary else 15))
                        painter.drawRoundedRect(tgt_info[2].adjusted(3, 3, -3, -3), 8, 8)

                        # Rank Preview (Tiny star indicator in corner of target cell, non-intrusive)
                        # Disabled for clearance consumes since the target is consuming, not ranking up
                        if is_primary and not is_clearance and bool(getattr(self.config, "in_game_overlay_rank_preview", True)):
                            cur_rank = 1
                            if self._state and hasattr(self._state, "board") and self._state.board:
                                c_tgt = self._state.board.get_cell_by_label(tgt_lbl)
                                c_src = self._state.board.get_cell_by_label(src_lbl)
                                c_found = c_tgt if (c_tgt and getattr(c_tgt, "rank", 0)) else c_src
                                if c_found and getattr(c_found, "rank", 0):
                                    cur_rank = int(c_found.rank)
                            next_rank = min(7, cur_rank + 1)
                            r_tgt = tgt_info[2]
                            b_w, b_h = 24.0, 16.0
                            badge_rect = QRectF(r_tgt.right() - b_w - 4, r_tgt.top() + 4, b_w, b_h)
                            painter.setBrush(QColor(15, 20, 30, 210))
                            painter.setPen(QPen(accent, 1.2))
                            painter.drawRoundedRect(badge_rect, 3, 3)
                            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                            painter.setPen(QColor(255, 255, 255, 240))
                            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"R{next_rank}")

                    # Directional arrow between Source and Target
                    if src_info and tgt_info and src_lbl != tgt_lbl:
                        sx, sy, _ = src_info
                        tx, ty, _ = tgt_info

                        # Outer glow line
                        painter.setPen(QPen(glow, cur_line_w * 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        painter.drawLine(int(sx), int(sy), int(tx), int(ty))

                        # Sharp neon core line
                        line_style = Qt.PenStyle.SolidLine if is_primary else Qt.PenStyle.DashLine
                        painter.setPen(QPen(accent, cur_line_w, line_style, Qt.PenCapStyle.RoundCap))
                        painter.drawLine(int(sx), int(sy), int(tx), int(ty))

                        # Flowing animated particle pulse along the primary arrow
                        if is_primary and bool(getattr(self.config, "in_game_overlay_animated_pulse", True)):
                            px = sx + (tx - sx) * self._anim_phase
                            py = sy + (ty - sy) * self._anim_phase
                            painter.setPen(QPen(QColor(255, 255, 255, 230), 1.5))
                            painter.setBrush(QColor(255, 255, 255, 255))
                            painter.drawEllipse(QPointF(px, py), cur_line_w + 1.5, cur_line_w + 1.5)

                        # Arrowhead
                        angle = math.atan2(ty - sy, tx - sx)
                        arrow_size = min(cell_w, cell_h) * (0.28 if is_primary else 0.21)
                        tip_x = tx - math.cos(angle) * (arrow_size * 0.35)
                        tip_y = ty - math.sin(angle) * (arrow_size * 0.35)
                        a1 = angle - math.pi / 6.0
                        a2 = angle + math.pi / 6.0

                        p1 = QPointF(tip_x, tip_y)
                        p2 = QPointF(tip_x - arrow_size * math.cos(a1), tip_y - arrow_size * math.sin(a1))
                        p3 = QPointF(tip_x - arrow_size * math.cos(a2), tip_y - arrow_size * math.sin(a2))

                        painter.setBrush(accent)
                        painter.setPen(QPen(QColor(255, 255, 255, 200 if is_primary else 110), 1))
                        painter.drawPolygon(QPolygonF([p1, p2, p3]))

            # 3. Minimalist Per-Pawn DPS Indicator on cells
            if in_match and bool(getattr(self.config, "in_game_overlay_dps_enabled", True)):
                pawn_damage = getattr(self._state, "pawn_damage", None) or {}
                if pawn_damage and self._state and hasattr(self._state, "board") and self._state.board:
                    for cell in getattr(self._state.board, "cells", []):
                        lbl = getattr(cell, "label", "")
                        dmg = pawn_damage.get(lbl, 0.0)
                        if dmg and dmg > 0:
                            coords = get_cell_rect(lbl)
                            if coords:
                                if dmg >= 1_000_000:
                                    dmg_str = f"{dmg / 1_000_000:.1f}M"
                                elif dmg >= 1_000:
                                    dmg_str = f"{dmg / 1_000:.0f}K"
                                else:
                                    dmg_str = f"{int(dmg)}"

                                r_cell = coords[2]
                                d_w = 40.0
                                d_h = 13.0
                                d_x = r_cell.center().x() - d_w / 2.0
                                d_y = r_cell.bottom() - d_h - 2.0
                                d_rect = QRectF(d_x, d_y, d_w, d_h)

                                painter.setBrush(QColor(12, 16, 24, 185))
                                painter.setPen(QPen(QColor(0, 229, 255, 120), 1))
                                painter.drawRoundedRect(d_rect, 3, 3)

                                painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                                painter.setPen(QColor(220, 240, 255, 230))
                                painter.drawText(d_rect, Qt.AlignmentFlag.AlignCenter, dmg_str)

            # 4. Minimalist Summon Counter above summon button (+N)
            if in_match and bool(getattr(self.config, "in_game_overlay_summon_counter", True)):
                mana = getattr(self._state, "mana", None)
                cost = getattr(self._state, "summon_cost", None) or 100
                if mana is not None:
                    avail = calc_available_summons(mana, cost)
                    if avail > 0:
                        s_rect = self._roi_rect(w, h, "summon", (0.525, 0.852, 0.11, 0.04))
                        chip_w = 34.0
                        chip_h = 18.0
                        chip_x = max(6.0, min(w - chip_w - 6.0, s_rect.center().x() - chip_w / 2.0))
                        y_offset = -22.0 if has_primary_summon_rec else -4.0
                        chip_y = max(6.0, min(h - chip_h - 4.0, s_rect.top() - chip_h + y_offset))
                        chip_rect = QRectF(chip_x, chip_y, chip_w, chip_h)

                        painter.setBrush(QColor(10, 16, 26, 210))
                        painter.setPen(QPen(QColor(16, 185, 129, 210), 1.2))
                        painter.drawRoundedRect(chip_rect, 9, 9)

                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(52, 211, 153, 245))
                        painter.drawText(chip_rect, Qt.AlignmentFlag.AlignCenter, f"+{avail}")

            # 5. Compact In-Game Status Chip (top right corner of game window)
            chip_w = min(185, max(120, int(w * 0.32)))
            chip_h = 24
            chip_rect = QRectF(w - chip_w - 12, 12, chip_w, chip_h)
            painter.setBrush(QColor(12, 15, 22, 190))
            painter.setPen(QPen(QColor(50, 60, 80, 180), 1))
            painter.drawRoundedRect(chip_rect, 4, 4)

            auto_k = getattr(self.config, "hotkey_auto_merge", "F9") or "F9"
            is_auto = getattr(self.config, "merge_mode", None)
            is_auto_active = str(getattr(is_auto, "value", str(is_auto))).upper() == "AUTO"

            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            dot_color = QColor("#4ADE80") if is_auto_active else QColor("#A0AEC0")
            painter.setBrush(dot_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(chip_rect.left() + 10, chip_rect.center().y()), 3.5, 3.5)

            status_str = f"АВТО [{auto_k}]" if is_auto_active else f"РУЧНОЙ [{auto_k}]"
            arch_preset = str(getattr(self.config, "deck_archetype", "AUTO") or "AUTO").upper()
            arch_label = {
                "CULTIST": "Крест",
                "BLADE_DANCER": "Сетка",
                "INQUISITOR": "Инкв",
                "MONK": "Монах",
                "DEMON_HUNTER": "ДХ",
            }.get(arch_preset, "")

            painter.setPen(QColor(220, 230, 245, 230))
            label_display = f"{status_str} [{arch_label}] | ESC" if arch_label else f"{status_str} | ESC"
            painter.drawText(
                QRectF(chip_rect.left() + 20, chip_rect.top(), chip_w - 24, chip_h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label_display,
            )

            # 6. Opponent / Teammate Spy HUD Chip (top left corner of game window)
            opp_mana = getattr(self._state, "opponent_mana", None) if in_match else None
            opp_ready = getattr(self._state, "opponent_hero_ready", None) if in_match else None
            opp_cd = getattr(self._state, "opponent_hero_cooldown_sec", None) if in_match else None

            spy_right = 12.0
            if in_match and (opp_mana is not None or opp_cd is not None or opp_ready is not None):
                spy_w = min(175.0, max(125.0, chip_rect.left() - 20.0))
                spy_h = 22.0
                spy_rect = QRectF(12, 12, spy_w, spy_h)
                spy_right = spy_rect.right()
                painter.setBrush(QColor(15, 23, 42, 215))
                painter.setPen(QPen(QColor(51, 65, 85, 190), 1))
                painter.drawRoundedRect(spy_rect, 4, 4)

                mana_text = f"MP {opp_mana}" if opp_mana is not None else "MP —"

                if opp_ready is True:
                    ability_text = "READY"
                    ability_color = QColor("#F43F5E")
                elif opp_cd is not None and isinstance(opp_cd, (int, float)) and math.isfinite(opp_cd):
                    ability_text = f"{int(opp_cd)}s"
                    ability_color = QColor("#E2E8F0")
                else:
                    ability_text = "—"
                    ability_color = QColor("#64748B")

                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
                painter.setPen(QColor(56, 189, 248, 240))
                painter.drawText(
                    QRectF(spy_rect.left() + 8, spy_rect.top(), 55, spy_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    mana_text,
                )
                painter.setPen(QColor(100, 116, 139, 210))
                painter.drawText(
                    QRectF(spy_rect.left() + 66, spy_rect.top(), 32, spy_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    "OPP:",
                )
                painter.setPen(ability_color)
                painter.drawText(
                    QRectF(spy_rect.left() + 100, spy_rect.top(), spy_w - 108, spy_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    ability_text,
                )

            # 7. Local Hero Cooldown Chip (anchored above bottom-right hero button)
            my_ready = getattr(self._state, "hero_ability_ready", None) if in_match else None
            my_cd = getattr(self._state, "my_hero_cooldown_sec", None) if in_match else None
            if in_match and (my_ready is not None or my_cd is not None):
                hero_rect = self._roi_rect(w, h, "hero", (0.795, 0.908, 0.163, 0.083))
                h_chip_w = 86.0
                h_chip_h = 18.0
                h_x = max(6.0, min(w - h_chip_w - 6.0, hero_rect.center().x() - h_chip_w / 2.0))
                y_offset = -22.0 if has_primary_hero_rec else -4.0
                h_y = max(6.0, min(h - h_chip_h - 4.0, hero_rect.top() - h_chip_h + y_offset))
                h_rect = QRectF(h_x, h_y, h_chip_w, h_chip_h)
                painter.setBrush(QColor(15, 23, 42, 215))
                painter.setPen(QPen(QColor(16, 185, 129, 180) if my_ready else QColor(51, 65, 85, 180), 1))
                painter.drawRoundedRect(h_rect, 4, 4)

                if my_ready:
                    h_text = "HERO READY"
                    h_color = QColor("#34D399")
                elif my_cd is not None and isinstance(my_cd, (int, float)) and math.isfinite(my_cd):
                    h_text = f"HERO {int(my_cd)}s"
                    h_color = QColor("#94A3B8")
                else:
                    h_text = "HERO —"
                    h_color = QColor("#64748B")

                painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                painter.setPen(h_color)
                painter.drawText(h_rect, Qt.AlignmentFlag.AlignCenter, h_text)

            # 8. Armor Destruction / Shred on Boss and Pawns
            if in_match and bool(getattr(self.config, "in_game_overlay_armor_shred", True)):
                boss_shred = float(getattr(self._state, "boss_armor_broken_pct", 0.0) or 0.0)
                upcoming_boss = str(getattr(self._state, "upcoming_boss", "") or "").strip()
                boss_timer = getattr(self._state, "boss_timer_sec", None)
                show_boss_shred = (boss_shred > 0) or (bool(upcoming_boss) and upcoming_boss.upper() != "UNKNOWN") or (
                    boss_timer is not None and isinstance(boss_timer, (int, float)) and math.isfinite(boss_timer) and boss_timer <= 20.0
                )

                # Boss Armor Shred Badge (Top Center on wide windows, Row 2 on narrow portrait windows)
                if show_boss_shred:
                    b_chip_w = min(205.0, max(150.0, w - 24.0))
                    b_chip_h = 24.0
                    b_chip_x = w * 0.5 - b_chip_w / 2.0
                    fits_row1 = (b_chip_x >= spy_right + 8.0) and ((b_chip_x + b_chip_w) <= chip_rect.left() - 8.0)
                    b_chip_y = 12.0 if fits_row1 else 40.0
                    b_chip_rect = QRectF(b_chip_x, b_chip_y, b_chip_w, b_chip_h)

                    painter.setBrush(QColor(10, 15, 24, 215))
                    border_color = QColor(245, 158, 11, 230) if boss_shred > 0 else QColor(100, 116, 139, 160)
                    painter.setPen(QPen(border_color, 1.2))
                    painter.drawRoundedRect(b_chip_rect, 5, 5)

                    if boss_shred > 0:
                        # Progress bar for shredded armor %
                        bar_w = b_chip_w - 14.0
                        bar_h = 3.0
                        bar_rect = QRectF(b_chip_x + 7.0, b_chip_y + b_chip_h - 5.0, bar_w, bar_h)
                        painter.setBrush(QColor(30, 41, 59, 200))
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.drawRoundedRect(bar_rect, 1.5, 1.5)

                        fill_w = max(3.0, bar_w * min(1.0, boss_shred / 80.0))
                        fill_rect = QRectF(b_chip_x + 7.0, b_chip_y + b_chip_h - 5.0, fill_w, bar_h)
                        painter.setBrush(QColor(245, 158, 11, 240))
                        painter.drawRoundedRect(fill_rect, 1.5, 1.5)

                        # Text label
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(254, 243, 199, 245))
                        painter.drawText(
                            QRectF(b_chip_x, b_chip_y, b_chip_w, b_chip_h - 4.0),
                            Qt.AlignmentFlag.AlignCenter,
                            f"СРЕЗ БРОНИ БОССА: -{boss_shred:.0f}%",
                        )
                    else:
                        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        painter.setPen(QColor(148, 163, 184, 230))
                        painter.drawText(
                            b_chip_rect,
                            Qt.AlignmentFlag.AlignCenter,
                            "БРОНЯ БОССА: 100% (БЕЗ СРЕЗА)",
                        )

                # Per-Pawn Shred Output (Chemist/Trapper) & Debuff Penalty on Cells
                pawn_shreds = getattr(self._state, "pawn_shred_output", {}) or {}
                pawn_debuffs = getattr(self._state, "pawn_armor_debuff", {}) or {}
                if (pawn_shreds or pawn_debuffs) and self._state and hasattr(self._state, "board") and self._state.board:
                    for cell in getattr(self._state.board, "cells", []):
                        if getattr(cell, "is_empty", False):
                            continue
                        lbl = getattr(cell, "label", "")
                        coords = get_cell_rect(lbl)
                        if not coords:
                            continue
                        r_cell = coords[2]

                        # Active Armor Shredder (Chemist / Trapper / Sharpshooter)
                        if lbl in pawn_shreds:
                            shred_val = pawn_shreds[lbl]
                            t_w = 46.0
                            t_h = 14.0
                            t_x = r_cell.center().x() - t_w / 2.0
                            t_y = r_cell.top() + 4.0
                            t_rect = QRectF(t_x, t_y, t_w, t_h)
                            painter.setBrush(QColor(10, 20, 28, 220))
                            painter.setPen(QPen(QColor(245, 158, 11, 230), 1.0))
                            painter.drawRoundedRect(t_rect, 3, 3)
                            painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                            painter.setPen(QColor(254, 243, 199, 245))
                            painter.drawText(t_rect, Qt.AlignmentFlag.AlignCenter, f"-{shred_val:.0f}%")

                        # Broken Armor / Curse Debuff suffered on pawn
                        elif lbl in pawn_debuffs:
                            pen_val = pawn_debuffs[lbl]
                            t_w = 46.0
                            t_h = 14.0
                            t_x = r_cell.center().x() - t_w / 2.0
                            t_y = r_cell.top() + 4.0
                            t_rect = QRectF(t_x, t_y, t_w, t_h)
                            painter.setBrush(QColor(30, 10, 15, 225))
                            painter.setPen(QPen(QColor(239, 68, 68, 235), 1.0))
                            painter.drawRoundedRect(t_rect, 3, 3)
                            painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                            painter.setPen(QColor(254, 202, 202, 245))
                            painter.drawText(t_rect, Qt.AlignmentFlag.AlignCenter, f"{pen_val:.0f}%")

        except Exception as e:
            logger.debug(f"Error in overlay paintEvent: {e}")
        finally:
            painter.end()
