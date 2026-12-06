"""Auto-Farm and Continuous Matchmaking Controller for Rush Royale.

Supports both PvP and Co-op modes:
- Co-op: Chapter 6 (Floor 11-13)
- Co-op: Endless Mode
- PvP: Standard Battle

Orchestrates the complete match loop:
Lobby -> Mode Navigation -> Matchmaking -> Active In-Match Play -> Results Screen -> Return to Lobby.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from enum import Enum
from typing import Any, Callable, List, Optional, Tuple

logger = logging.getLogger("AutoFarmController")

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    _HAS_CV = True
except Exception:  # pragma: no cover - optional runtime guard
    cv2 = None  # type: ignore
    np = None  # type: ignore
    _HAS_CV = False

# Canonical normalized ROIs calibrated against live Rush Royale 9:16 client captures
_DEFAULT_BATTLE_BUTTON_ROI = (0.35, 0.77, 0.34, 0.07)
_DEFAULT_RESULTS_CONTINUE_ROI = (0.37, 0.932, 0.17, 0.036)
_DEFAULT_RESULTS_POPUP_CONTINUE_ROI = (0.55, 0.555, 0.22, 0.055)
_DEFAULT_RESULTS_FALLBACK_ROI = (0.35, 0.50, 0.30, 0.15)
_DEFAULT_COOP_TAB_ROI = (0.76, 0.76, 0.18, 0.07)
_DEFAULT_COOP_CHAPTER6_ROI = (0.20, 0.39, 0.60, 0.08)
_DEFAULT_COOP_ENDLESS_ROI = (0.20, 0.50, 0.60, 0.08)
_DEFAULT_COOP_BATTLE_ROI = (0.38, 0.648, 0.24, 0.042)
_DEFAULT_COOP_RANDOM_PARTNER_ROI = (0.55, 0.378, 0.28, 0.044)
_DEFAULT_COOP_CONFIRM_DIALOG_ROI = (0.38, 0.55, 0.24, 0.08)


class _LobbyScreen:
    UNKNOWN = "UNKNOWN"
    RESULTS_CONTINUE = "RESULTS_CONTINUE"
    MODAL_AD_CONTINUE = "MODAL_AD_CONTINUE"
    MODAL_CONFIRM = "MODAL_CONFIRM"
    MODAL_GENERIC = "MODAL_GENERIC"
    MODAL_DARK = "MODAL_DARK"
    LOBBY_MAIN = "LOBBY_MAIN"
    DUNGEON_SCREEN = "DUNGEON_SCREEN"
    PARTNER_SCREEN = "PARTNER_SCREEN"


class FarmMode(str, Enum):
    PVP = "PVP"
    COOP_CHAPTER_6 = "COOP_CHAPTER_6"
    COOP_ENDLESS = "COOP_ENDLESS"


class FarmState(str, Enum):
    STOPPED = "STOPPED"
    IDLE = "IDLE"
    LOBBY_WAITING = "LOBBY_WAITING"
    NAVIGATING_COOP = "NAVIGATING_COOP"
    SELECTING_FLOOR = "SELECTING_FLOOR"
    CLICKING_BATTLE = "CLICKING_BATTLE"
    CONFIRMING_PARTNER = "CONFIRMING_PARTNER"
    MATCHMAKING = "MATCHMAKING"
    IN_MATCH = "IN_MATCH"
    MATCH_ENDED = "MATCH_ENDED"
    LEAVING_RESULTS = "LEAVING_RESULTS"
    COOLDOWN = "COOLDOWN"


def _crop_norm_hsv(hsv: Any, roi: Tuple[float, float, float, float]) -> Any:
    h, w = hsv.shape[:2]
    rx, ry, rw, rh = roi
    x1 = max(0, min(w - 1, int(rx * w)))
    y1 = max(0, min(h - 1, int(ry * h)))
    x2 = max(x1 + 1, min(w, int((rx + rw) * w)))
    y2 = max(y1 + 1, min(h, int((ry + rh) * h)))
    return hsv[y1:y2, x1:x2]


def _hsv_color_fraction(
    hsv_roi: Any,
    h_lo: int,
    h_hi: int,
    min_s: int,
    min_v: int,
    wrap_red: bool = False,
) -> float:
    if hsv_roi is None or hsv_roi.size == 0:
        return 0.0
    ch_h = hsv_roi[:, :, 0]
    ch_s = hsv_roi[:, :, 1]
    ch_v = hsv_roi[:, :, 2]
    if wrap_red:
        hue_mask = (ch_h <= h_lo) | (ch_h >= h_hi)
    else:
        hue_mask = (ch_h >= h_lo) & (ch_h <= h_hi)
    mask = hue_mask & (ch_s >= min_s) & (ch_v >= min_v)
    return float(np.mean(mask))


def _find_modal_close_roi(hsv: Any) -> Optional[Tuple[float, float, float, float]]:
    """Finds the red circular 'X' button on the upper-right edge of a darkened modal."""
    h, w = hsv.shape[:2]
    rx1, ry1 = int(0.82 * w), int(0.18 * h)
    rx2, ry2 = min(w, int(0.96 * w)), min(h, int(0.46 * h))
    if rx2 <= rx1 or ry2 <= ry1:
        return None
    sub = hsv[ry1:ry2, rx1:rx2]
    mask = (
        ((sub[:, :, 0] <= 9) | (sub[:, :, 0] >= 168))
        & (sub[:, :, 1] >= 125)
        & (sub[:, :, 2] >= 115)
    ).astype(np.uint8)
    n_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    best_roi: Optional[Tuple[float, float, float, float]] = None
    best_area = 0
    for lbl in range(1, n_labels):
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        if area >= 15 and 0.45 <= (bw / max(1, bh)) <= 2.0 and area > best_area:
            best_area = area
            cx = (rx1 + float(centroids[lbl][0])) / float(w)
            cy = (ry1 + float(centroids[lbl][1])) / float(h)
            best_roi = (
                max(0.0, min(0.95, round(cx - 0.02, 4))),
                max(0.0, min(0.95, round(cy - 0.02, 4))),
                0.04,
                0.04,
            )
    return best_roi


def inspect_lobby_screen(
    frame: Optional[Any],
    viewport_offset: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[str, Optional[Tuple[float, float, float, float]]]:
    """
    Lightweight HSV screen classifier for Rush Royale post-match and lobby screens.
    Returns (screen_kind, modal_close_roi).
    """
    if not _HAS_CV or frame is None or not hasattr(frame, "shape") or getattr(frame, "size", 0) == 0:
        return _LobbyScreen.UNKNOWN, None

    fh, fw = frame.shape[:2]
    if fh < 80 or fw < 80:
        return _LobbyScreen.UNKNOWN, None

    vp = frame
    if viewport_offset and len(viewport_offset) == 4:
        vx, vy, vw, vh = [int(v) for v in viewport_offset]
        if vw > 40 and vh > 40 and vx >= 0 and vy >= 0 and (vx + vw) <= fw and (vy + vh) <= fh:
            vp = frame[vy : vy + vh, vx : vx + vw]
    else:
        aspect = fw / float(fh)
        if aspect > 0.70:
            game_w = int(fh * (9.0 / 16.0))
            if 40 < game_w <= fw:
                vx = (fw - game_w) // 2
                vp = frame[:, vx : vx + game_w]

    try:
        hsv = cv2.cvtColor(vp, cv2.COLOR_BGR2HSV)
    except Exception:
        return _LobbyScreen.UNKNOWN, None

    top_band = _crop_norm_hsv(hsv, (0.10, 0.04, 0.80, 0.12))
    top_v = float(np.mean(top_band[:, :, 2])) if top_band.size else 128.0

    ad_blue = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_RESULTS_POPUP_CONTINUE_ROI), 94, 122, 100, 100)
    confirm_roi = _crop_norm_hsv(hsv, _DEFAULT_COOP_CONFIRM_DIALOG_ROI)
    confirm_blue = _hsv_color_fraction(confirm_roi, 94, 122, 100, 100)
    confirm_green = _hsv_color_fraction(confirm_roi, 42, 85, 100, 100)

    if top_v < 75.0:
        if ad_blue >= 0.40:
            return _LobbyScreen.MODAL_AD_CONTINUE, _find_modal_close_roi(hsv)
        if max(confirm_blue, confirm_green) >= 0.35:
            return _LobbyScreen.MODAL_CONFIRM, _find_modal_close_roi(hsv)
        close_roi = _find_modal_close_roi(hsv)
        if close_roi is not None:
            return _LobbyScreen.MODAL_GENERIC, close_roi
        return _LobbyScreen.MODAL_DARK, None

    pvp_yellow = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_BATTLE_BUTTON_ROI), 15, 34, 120, 130)
    coop_blue = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_COOP_TAB_ROI), 94, 122, 100, 100)
    if pvp_yellow >= 0.50 and coop_blue >= 0.30:
        return _LobbyScreen.LOBBY_MAIN, None

    bot_blue = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_RESULTS_CONTINUE_ROI), 94, 122, 100, 100)
    if bot_blue >= 0.40:
        return _LobbyScreen.RESULTS_CONTINUE, None

    dung_yellow = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_COOP_BATTLE_ROI), 15, 34, 120, 130)
    if dung_yellow >= 0.40:
        return _LobbyScreen.DUNGEON_SCREEN, None

    partner_blue = _hsv_color_fraction(_crop_norm_hsv(hsv, _DEFAULT_COOP_RANDOM_PARTNER_ROI), 94, 122, 100, 100)
    partner_x_red = _hsv_color_fraction(_crop_norm_hsv(hsv, (0.88, 0.025, 0.08, 0.055)), 9, 168, 120, 110, wrap_red=True)
    if partner_blue >= 0.40 and partner_x_red >= 0.12:
        return _LobbyScreen.PARTNER_SCREEN, None

    return _LobbyScreen.UNKNOWN, None


class AutoFarmController:
    def __init__(
        self,
        auto_controller: Any,
        config: Optional[Any] = None,
        on_state_changed: Optional[Callable[[FarmState, str], None]] = None,
        on_match_started: Optional[Callable[[int], None]] = None,
        on_match_finished: Optional[Callable[[int, float], None]] = None,
    ):
        self.auto_controller = auto_controller
        self.config = config
        self.on_state_changed = on_state_changed
        self.on_match_started = on_match_started
        self.on_match_finished = on_match_finished

        self.enabled: bool = False
        self.state: FarmState = FarmState.STOPPED
        self.farm_mode: FarmMode = FarmMode.COOP_CHAPTER_6

        # Initialize mode from config if present
        if self.config and hasattr(self.config, "auto_farm_mode"):
            try:
                self.farm_mode = FarmMode(str(self.config.auto_farm_mode).upper())
            except ValueError:
                self.farm_mode = FarmMode.COOP_CHAPTER_6

        # Delays & timeouts (seconds)
        cfg_delay = getattr(self.config, "auto_farm_delay_sec", None) if self.config is not None else None
        try:
            self.lobby_delay_sec: float = max(0.5, float(cfg_delay)) if cfg_delay is not None else 1.5
        except (TypeError, ValueError):
            self.lobby_delay_sec = 1.5
        self.step_delay_sec: float = 1.0
        self.results_settle_delay_sec: float = 1.2
        self.results_dismiss_interval_sec: float = 1.0
        self.cooldown_delay_sec: float = 1.0
        self.matchmaking_timeout_sec: float = 60.0
        self.match_timeout_sec: float = 1800.0  # 30 minutes ceiling for long co-op runs
        self.action_timeout_sec: float = 6.0
        self.click_retry_delay_sec: float = 0.5
        self.match_exit_debounce_sec: float = 1.5
        self.results_reentry_debounce_sec: float = 1.5

        # Results screen dismissals (decks -> damage stats -> rewards -> ad modal -> optional promo)
        self.max_results_clicks: int = 4
        self._results_clicks_done: int = 0
        self._no_maps_confirmed: bool = False

        # Max matches (0 = unlimited)
        self.max_matches: int = 0

        # Statistics
        self.matches_started: int = 0
        self.matches_completed: int = 0
        self.matches_won: int = 0
        self.total_farm_time_sec: float = 0.0
        self.endless_time_sec: float = 0.0
        self.total_waves_cleared: int = 0
        self.wave_history: List[int] = []
        self._current_match_peak_wave: int = 0
        self._current_match_last_lives: Optional[int] = None
        self._current_match_opp_lives: Optional[int] = None
        self._current_match_was_coop_endless: bool = False
        self._last_tick_time: float = 0.0

        # Internal state tracking
        self._lock = threading.RLock()
        self._state_entered_time: float = time.monotonic()
        self._lobby_target_delay: float = self.lobby_delay_sec
        self._match_start_time: float = 0.0
        self._farm_start_time: float = 0.0
        self._last_in_match_seen: float = 0.0
        self._in_match_streak_start: float = 0.0
        self._status_message: str = "Фарм выключен"
        self._action_in_flight: bool = False
        self._action_started_time: float = 0.0
        self._action_generation: int = 0
        self._last_click_failed_time: float = 0.0

    @property
    def is_running(self) -> bool:
        """Returns True if auto farm is active and running."""
        with self._lock:
            return self.enabled

    @property
    def matches_played(self) -> int:
        with self._lock:
            return self.matches_completed

    def get_stats(self, current_wave: int = 0) -> Dict[str, Any]:
        """Returns aggregated auto-farm statistics for GUI / bridge consumers."""
        with self._lock:
            battles = int(self.matches_completed)
            wins = int(self.matches_won)
            active_wave = int(self._current_match_peak_wave) if self.state == FarmState.IN_MATCH else 0
            waves_cleared = int(self.total_waves_cleared) + active_wave
            if self.wave_history:
                avg_wave = round(sum(self.wave_history) / len(self.wave_history), 1)
            elif active_wave > 0:
                avg_wave = float(active_wave)
            elif self.state == FarmState.IN_MATCH and current_wave > 0:
                avg_wave = float(current_wave)
            else:
                avg_wave = 0.0
            elapsed_sec = self.elapsed_farm_time_sec
            return {
                "battles": battles,
                "wins": wins,
                "gold": 0,
                "avgWave": float(avg_wave),
                "wavesCleared": waves_cleared,
                "endlessMin": round(self.endless_time_sec / 60.0, 1),
                "elapsedMin": int(elapsed_sec // 60),
            }

    @property
    def elapsed_farm_time_sec(self) -> float:
        """Returns elapsed wall time since the current farm session started."""
        with self._lock:
            if not self.enabled or self._farm_start_time <= 0.0:
                return 0.0
            return max(0.0, time.monotonic() - self._farm_start_time)

    @property
    def status_message(self) -> str:
        with self._lock:
            return self._status_message

    def _mode_label(self) -> str:
        if self.farm_mode == FarmMode.COOP_CHAPTER_6:
            return "Кооп: Глава 6"
        if self.farm_mode == FarmMode.COOP_ENDLESS:
            return "Кооп: Бесконечный"
        return "PvP"

    def _sample_lobby_delay(self) -> float:
        return max(0.01, self.lobby_delay_sec * random.uniform(0.9, 1.1))

    @staticmethod
    def _run_callbacks(callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
        """Invokes queued callbacks outside self._lock to prevent deadlocks."""
        for cb, args in callbacks:
            try:
                cb(*args)
            except Exception:
                logger.exception("Error in AutoFarmController callback %s", getattr(cb, "__name__", cb))

    def set_mode(self, mode: FarmMode | str) -> None:
        """Sets target farm mode (COOP_CHAPTER_6, COOP_ENDLESS, PVP)."""
        with self._lock:
            if isinstance(mode, str):
                try:
                    mode = FarmMode(mode.upper())
                except ValueError:
                    mode = FarmMode.COOP_CHAPTER_6
            self.farm_mode = mode
            if self.config and hasattr(self.config, "auto_farm_mode"):
                self.config.auto_farm_mode = mode.value
            logger.info("Farm mode set to: %s", mode.value)

    def start(self, max_matches: Optional[int] = None, mode: Optional[FarmMode | str] = None) -> None:
        """Starts the auto-farm loop."""
        callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]] = []
        with self._lock:
            if mode is not None:
                self.set_mode(mode)
            if max_matches is not None:
                self.max_matches = max(0, int(max_matches))
            elif self.config and hasattr(self.config, "auto_farm_max_matches"):
                self.max_matches = max(0, int(self.config.auto_farm_max_matches))

            self.enabled = True
            self._farm_start_time = time.monotonic()
            self._results_clicks_done = 0
            self._no_maps_confirmed = False
            self._in_match_streak_start = 0.0
            self._action_generation += 1
            self._action_in_flight = False
            self._action_started_time = 0.0
            self._last_click_failed_time = 0.0
            self._set_state_locked(
                FarmState.LOBBY_WAITING,
                f"Запуск ({self._mode_label()}). Ожидание в лобби...",
                callbacks,
            )
            logger.info("AutoFarmController started (mode=%s, max=%d)", self.farm_mode.value, self.max_matches)
        self._run_callbacks(callbacks)

    def stop(self, reason: str = "Остановлено пользователем") -> None:
        """Stops the auto-farm loop."""
        callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]] = []
        with self._lock:
            self.enabled = False
            self._action_generation += 1
            self._action_in_flight = False
            self._action_started_time = 0.0
            self._set_state_locked(FarmState.STOPPED, reason, callbacks)
            logger.info("AutoFarmController stopped: %s", reason)
        if self.auto_controller is not None and getattr(self.auto_controller, "enabled", False):
            try:
                self.auto_controller.disable()
            except Exception:
                logger.exception("Error disabling auto_controller on farm stop")
        self._run_callbacks(callbacks)

    def toggle(self) -> bool:
        with self._lock:
            currently_enabled = self.enabled
        if currently_enabled:
            self.stop()
            return False
        self.start()
        return True

    def _set_state_locked(
        self,
        new_state: FarmState,
        msg: str,
        callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]],
    ) -> None:
        """Updates state under self._lock and queues on_state_changed for post-lock execution."""
        self.state = new_state
        self._state_entered_time = time.monotonic()
        if new_state == FarmState.LOBBY_WAITING:
            self._lobby_target_delay = self._sample_lobby_delay()
        self._status_message = msg
        logger.info("AutoFarm state -> %s: %s", new_state.value, msg)
        if self.on_state_changed:
            callbacks.append((self.on_state_changed, (new_state, msg)))

    def _is_in_match(self, state: Optional[Any], board_source: Optional[Any] = None) -> bool:
        screen_state = getattr(state, "game_screen_state", "") if state is not None else ""
        occupied = getattr(state, "occupied_cells_count", 0) if state is not None else 0

        # Exact memory truth takes precedence, but allow 0-unit match start when live HUD is confirmed
        if board_source is not None:
            mode = str(getattr(board_source, "mode", "CV") or "").upper()
            st = getattr(board_source, "state", "")
            if mode != "CV" and st == "ready":
                if getattr(board_source, "units", 0) > 0:
                    return True
                if occupied == 0 and screen_state == "IN_MATCH":
                    return True
                return False

        if state is None:
            return False

        if screen_state == "IN_MATCH":
            return True

        mana = getattr(state, "mana", None)
        wave = getattr(state, "wave", None)
        if occupied > 0 and (mana is not None or wave is not None):
            return True
        return False

    def _is_window_ready(self, target_hwnd: int) -> bool:
        """Checks that target window exists, is visible, not minimized, and focused."""
        ctrl = self.auto_controller
        if ctrl is None:
            return False
        validator = getattr(ctrl, "is_window_valid", None)
        if validator is None:
            return True
        try:
            return bool(validator(target_hwnd, check_foreground=True))
        except TypeError:
            return bool(validator(target_hwnd))
        except Exception:
            logger.exception("Error validating target window")
            return False

    def _check_panic(self, target_hwnd: int) -> Tuple[bool, bool]:
        """Returns (should_stop, trigger_controller_emergency_stop) without holding self._lock."""
        ctrl = self.auto_controller
        if ctrl is None:
            return False, False
        latch = getattr(ctrl, "_stop_latch", None)
        if latch is not None and latch.is_set():
            return True, False
        if hasattr(ctrl, "is_panic_key_pressed") and ctrl.is_panic_key_pressed(target_hwnd):
            return True, True
        return False, False

    def _start_match_locked(
        self,
        now: float,
        callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]],
    ) -> bool:
        """Transitions to IN_MATCH under self._lock. Returns True if auto_controller should be enabled."""
        self.matches_started += 1
        self._match_start_time = now
        self._last_in_match_seen = now
        self._results_clicks_done = 0
        self._no_maps_confirmed = False
        self._current_match_peak_wave = 0
        self._current_match_last_lives = None
        self._current_match_opp_lives = None
        self._current_match_was_coop_endless = self.farm_mode == FarmMode.COOP_ENDLESS
        self._last_tick_time = now
        self._action_generation += 1
        self._action_in_flight = False
        self._action_started_time = 0.0
        self._set_state_locked(
            FarmState.IN_MATCH,
            f"Бой активен: {self._mode_label()} (матч #{self.matches_started})",
            callbacks,
        )
        if self.on_match_started:
            callbacks.append((self.on_match_started, (self.matches_started,)))
        return bool(self.auto_controller and not getattr(self.auto_controller, "enabled", False))

    def _can_attempt_click_locked(self, now: float) -> bool:
        if self._action_in_flight:
            return False
        if (now - self._last_click_failed_time) < self.click_retry_delay_sec:
            return False
        return True

    def tick(
        self,
        state: Optional[Any],
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]] = None,
        board_source: Optional[Any] = None,
        frame: Optional[Any] = None,
    ) -> None:
        """Called periodically (e.g., every 100-250 ms) to drive the state machine."""
        with self._lock:
            if not self.enabled:
                return

        if self.auto_controller is not None and hasattr(self.auto_controller, "_update_target_hwnd"):
            self.auto_controller._update_target_hwnd(target_hwnd)

        panic_stop, trigger_estop = self._check_panic(target_hwnd)
        if panic_stop:
            if trigger_estop and self.auto_controller is not None and hasattr(self.auto_controller, "emergency_stop"):
                self.auto_controller.emergency_stop()
            self.stop("Аварийная остановка (F10/ESC)")
            return

        callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]] = []
        should_enable_auto_ctrl = False
        should_disable_auto_ctrl = False
        pending_click: Optional[Callable[[], None]] = None

        in_match = self._is_in_match(state, board_source=board_source)
        screen_kind = _LobbyScreen.UNKNOWN
        modal_close_roi: Optional[Tuple[float, float, float, float]] = None
        if frame is not None and not in_match and not self._action_in_flight:
            screen_kind, modal_close_roi = inspect_lobby_screen(frame, viewport_offset)

        with self._lock:
            if not self.enabled:
                return

            now = time.monotonic()
            dt_sec = max(0.0, min(5.0, now - self._last_tick_time)) if self._last_tick_time > 0.0 else 0.0
            self._last_tick_time = now
            if in_match:
                self._last_in_match_seen = now
                if self._in_match_streak_start <= 0.0:
                    self._in_match_streak_start = now
                if self.state == FarmState.IN_MATCH:
                    if self._current_match_was_coop_endless or self.farm_mode == FarmMode.COOP_ENDLESS:
                        self.endless_time_sec += dt_sec
                    if state is not None:
                        w = getattr(state, "wave", None)
                        if w is not None:
                            try:
                                wi = int(w)
                                if wi > self._current_match_peak_wave:
                                    self._current_match_peak_wave = wi
                            except (TypeError, ValueError):
                                pass
                        pl = getattr(state, "lives", getattr(state, "player_lives", None))
                        if pl is not None:
                            try:
                                self._current_match_last_lives = int(pl)
                            except (TypeError, ValueError):
                                pass
                        ol = getattr(state, "opponent_lives", None)
                        if ol is not None:
                            try:
                                self._current_match_opp_lives = int(ol)
                            except (TypeError, ValueError):
                                pass
            else:
                self._in_match_streak_start = 0.0

            if self._action_in_flight and (now - self._action_started_time) > self.action_timeout_sec:
                logger.warning(
                    "AutoFarm click action timed out after %.1f s in state %s; clearing in-flight flag",
                    now - self._action_started_time,
                    self.state.value,
                )
                self._action_generation += 1
                self._action_in_flight = False
                self._action_started_time = 0.0
                self._last_click_failed_time = now

            elapsed_in_state = now - self._state_entered_time
            reentry_confirmed = (
                in_match
                and self._in_match_streak_start > 0.0
                and (now - self._in_match_streak_start) >= self.results_reentry_debounce_sec
            )

            # ----------------- State Machine -----------------
            if self.state == FarmState.LOBBY_WAITING:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self._lobby_target_delay:
                    if self.max_matches > 0 and self.matches_completed >= self.max_matches:
                        self.enabled = False
                        self._action_generation += 1
                        self._set_state_locked(
                            FarmState.STOPPED,
                            f"Лимит матчей ({self.max_matches}) достигнут",
                            callbacks,
                        )
                    elif screen_kind == _LobbyScreen.RESULTS_CONTINUE:
                        pending_click = self._prepare_visual_screen_click_locked(
                            screen_kind, modal_close_roi, target_hwnd, calib, viewport_offset, stay_in_lobby=True
                        )
                    elif screen_kind in (_LobbyScreen.MODAL_AD_CONTINUE, _LobbyScreen.MODAL_CONFIRM, _LobbyScreen.MODAL_GENERIC):
                        pending_click = self._prepare_visual_screen_click_locked(
                            screen_kind, modal_close_roi, target_hwnd, calib, viewport_offset, stay_in_lobby=True
                        )
                    elif self.farm_mode != FarmMode.PVP and screen_kind == _LobbyScreen.DUNGEON_SCREEN:
                        pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)
                    elif self.farm_mode != FarmMode.PVP and screen_kind == _LobbyScreen.PARTNER_SCREEN:
                        pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
                    elif self.farm_mode == FarmMode.PVP:
                        pending_click = self._prepare_click_battle_locked(target_hwnd, calib, viewport_offset)
                    else:
                        pending_click = self._prepare_click_coop_tab_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.NAVIGATING_COOP:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    if screen_kind == _LobbyScreen.LOBBY_MAIN:
                        pending_click = self._prepare_click_coop_tab_locked(target_hwnd, calib, viewport_offset)
                    elif screen_kind == _LobbyScreen.MODAL_GENERIC and modal_close_roi is not None:
                        pending_click = self._prepare_click_modal_close_locked(
                            modal_close_roi, target_hwnd, viewport_offset, stay_in_state=True
                        )
                    elif screen_kind == _LobbyScreen.DUNGEON_SCREEN:
                        pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)
                    elif screen_kind == _LobbyScreen.PARTNER_SCREEN:
                        pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
                    else:
                        pending_click = self._prepare_click_floor_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.SELECTING_FLOOR:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    if screen_kind == _LobbyScreen.LOBBY_MAIN:
                        pending_click = self._prepare_click_coop_tab_locked(target_hwnd, calib, viewport_offset)
                    elif screen_kind == _LobbyScreen.PARTNER_SCREEN:
                        pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
                    else:
                        pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.CLICKING_BATTLE:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    if self.farm_mode in (FarmMode.COOP_CHAPTER_6, FarmMode.COOP_ENDLESS):
                        if screen_kind == _LobbyScreen.DUNGEON_SCREEN:
                            pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)
                        elif screen_kind == _LobbyScreen.LOBBY_MAIN:
                            pending_click = self._prepare_click_coop_tab_locked(target_hwnd, calib, viewport_offset)
                        else:
                            pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
                    else:
                        if screen_kind == _LobbyScreen.LOBBY_MAIN and elapsed_in_state >= 2.0:
                            pending_click = self._prepare_click_battle_locked(target_hwnd, calib, viewport_offset)
                        else:
                            self._set_state_locked(
                                FarmState.MATCHMAKING,
                                f"Поиск боя (матч #{self.matches_started + 1})...",
                                callbacks,
                            )

            elif self.state == FarmState.CONFIRMING_PARTNER:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif not self._action_in_flight:
                    mode_name = "Глава 6" if self.farm_mode == FarmMode.COOP_CHAPTER_6 else "Бесконечный"
                    self._set_state_locked(
                        FarmState.MATCHMAKING,
                        f"Поиск напарника: {mode_name} (матч #{self.matches_started + 1})...",
                        callbacks,
                    )

            elif self.state == FarmState.MATCHMAKING:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif elapsed_in_state > self.matchmaking_timeout_sec:
                    logger.warning("Matchmaking timed out after %.1f s", elapsed_in_state)
                    self._no_maps_confirmed = False
                    self._set_state_locked(FarmState.LOBBY_WAITING, "Таймаут поиска. Повторная попытка...", callbacks)
                elif frame is not None:
                    if self._can_attempt_click_locked(now):
                        if screen_kind in (_LobbyScreen.MODAL_AD_CONTINUE, _LobbyScreen.MODAL_CONFIRM) and not self._no_maps_confirmed:
                            roi = (
                                _DEFAULT_RESULTS_POPUP_CONTINUE_ROI
                                if screen_kind == _LobbyScreen.MODAL_AD_CONTINUE
                                else _DEFAULT_COOP_CONFIRM_DIALOG_ROI
                            )
                            pending_click = self._prepare_click_confirm_dialog_locked(
                                target_hwnd, calib, viewport_offset, override_roi=roi
                            )
                        elif screen_kind == _LobbyScreen.MODAL_GENERIC and modal_close_roi is not None:
                            pending_click = self._prepare_click_modal_close_locked(
                                modal_close_roi, target_hwnd, viewport_offset, stay_in_state=True
                            )
                        elif screen_kind == _LobbyScreen.PARTNER_SCREEN and elapsed_in_state >= 3.0:
                            pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
                        elif screen_kind == _LobbyScreen.DUNGEON_SCREEN and elapsed_in_state >= 4.0:
                            pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)
                        elif screen_kind == _LobbyScreen.LOBBY_MAIN and elapsed_in_state >= 4.0:
                            self._no_maps_confirmed = False
                            self._set_state_locked(FarmState.LOBBY_WAITING, "Возврат в лобби...", callbacks)
                elif (
                    self.farm_mode in (FarmMode.COOP_CHAPTER_6, FarmMode.COOP_ENDLESS)
                    and not self._no_maps_confirmed
                    and elapsed_in_state >= 1.5
                    and self._can_attempt_click_locked(now)
                ):
                    pending_click = self._prepare_click_confirm_dialog_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.IN_MATCH:
                if not in_match:
                    if (now - self._last_in_match_seen) >= self.match_exit_debounce_sec:
                        duration = max(0.0, now - self._match_start_time)
                        self.matches_completed += 1
                        self.total_farm_time_sec += duration
                        waves = max(0, int(self._current_match_peak_wave))
                        if waves > 0:
                            self.total_waves_cleared += waves
                            self.wave_history.append(waves)
                        if self.farm_mode == FarmMode.PVP:
                            if (
                                self._current_match_opp_lives is not None
                                and self._current_match_opp_lives <= 0
                            ) or (
                                self._current_match_last_lives is not None
                                and self._current_match_last_lives > 0
                                and (
                                    self._current_match_opp_lives is None
                                    or self._current_match_last_lives > self._current_match_opp_lives
                                )
                            ):
                                self.matches_won += 1
                        elif (
                            self._current_match_last_lives is not None
                            and self._current_match_last_lives > 0
                            and waves >= 1
                        ) or (self.farm_mode == FarmMode.COOP_CHAPTER_6 and waves >= 25):
                            self.matches_won += 1
                        self._results_clicks_done = 0
                        logger.info(
                            "Match #%d finished (duration: %.1f s)",
                            self.matches_completed,
                            duration,
                        )
                        if self.on_match_finished:
                            callbacks.append((self.on_match_finished, (self.matches_completed, duration)))
                        self._set_state_locked(
                            FarmState.MATCH_ENDED,
                            f"Матч #{self.matches_completed} завершен. Экран результатов...",
                            callbacks,
                        )
                        should_disable_auto_ctrl = True
                elif (now - self._match_start_time) > self.match_timeout_sec:
                    logger.warning("Match exceeded safety timeout of %.1f s; stopping auto-farm", self.match_timeout_sec)
                    self.enabled = False
                    self._action_generation += 1
                    self._action_in_flight = False
                    self._action_started_time = 0.0
                    self._set_state_locked(
                        FarmState.STOPPED,
                        f"Таймаут боя ({int(self.match_timeout_sec)} с). Фарм остановлен.",
                        callbacks,
                    )
                    should_disable_auto_ctrl = True

            elif self.state == FarmState.MATCH_ENDED:
                if reentry_confirmed:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif frame is not None and screen_kind == _LobbyScreen.LOBBY_MAIN:
                    self._set_state_locked(FarmState.COOLDOWN, "Возврат в лобби...", callbacks)
                elif elapsed_in_state >= self.results_settle_delay_sec and self._can_attempt_click_locked(now):
                    if screen_kind in (_LobbyScreen.RESULTS_CONTINUE, _LobbyScreen.MODAL_AD_CONTINUE, _LobbyScreen.MODAL_GENERIC):
                        pending_click = self._prepare_visual_screen_click_locked(
                            screen_kind, modal_close_roi, target_hwnd, calib, viewport_offset, stay_in_lobby=False
                        )
                    else:
                        pending_click = self._prepare_click_continue_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.LEAVING_RESULTS:
                if reentry_confirmed:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif not self._action_in_flight:
                    if frame is not None and screen_kind == _LobbyScreen.LOBBY_MAIN:
                        self._set_state_locked(FarmState.COOLDOWN, "Возврат в лобби...", callbacks)
                    elif (
                        frame is not None
                        and screen_kind in (_LobbyScreen.RESULTS_CONTINUE, _LobbyScreen.MODAL_AD_CONTINUE, _LobbyScreen.MODAL_GENERIC)
                        and self._results_clicks_done < max(self.max_results_clicks, 10)
                    ):
                        if elapsed_in_state >= self.results_dismiss_interval_sec and self._can_attempt_click_locked(now):
                            pending_click = self._prepare_visual_screen_click_locked(
                                screen_kind, modal_close_roi, target_hwnd, calib, viewport_offset, stay_in_lobby=False
                            )
                    elif self._results_clicks_done < self.max_results_clicks:
                        if elapsed_in_state >= self.results_dismiss_interval_sec and self._can_attempt_click_locked(now):
                            pending_click = self._prepare_click_continue_locked(target_hwnd, calib, viewport_offset)
                    elif elapsed_in_state >= self.results_dismiss_interval_sec:
                        self._set_state_locked(FarmState.COOLDOWN, "Возврат в лобби...", callbacks)

            elif self.state == FarmState.COOLDOWN:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif elapsed_in_state >= self.cooldown_delay_sec:
                    if self.max_matches > 0 and self.matches_completed >= self.max_matches:
                        self.enabled = False
                        self._action_generation += 1
                        self._set_state_locked(
                            FarmState.STOPPED,
                            f"Лимит матчей ({self.max_matches}) достигнут",
                            callbacks,
                        )
                    else:
                        self._no_maps_confirmed = False
                        self._set_state_locked(FarmState.LOBBY_WAITING, "Готов к следующему бою...", callbacks)

        # Execute external calls and callbacks outside self._lock
        if should_enable_auto_ctrl and self.auto_controller is not None:
            try:
                self.auto_controller.enable()
            except Exception:
                logger.exception("Error enabling auto_controller on match start")
        elif should_disable_auto_ctrl and self.auto_controller is not None and getattr(self.auto_controller, "enabled", False):
            try:
                self.auto_controller.disable()
            except Exception:
                logger.exception("Error disabling auto_controller on match end")

        self._run_callbacks(callbacks)

        if pending_click is not None:
            pending_click()

    def _resolve_roi(
        self, calib: Any, name: str, default: Tuple[float, float, float, float]
    ) -> Tuple[float, float, float, float]:
        """Resolves a normalized ROI with the same priority order as AutoMergeController."""
        roi = None
        if calib is not None:
            profile = getattr(calib, "profile", None)
            if profile is not None:
                roi = getattr(profile, name, None)
            if roi is None:
                roi = getattr(calib, f"{name}_roi", None)
            if roi is None:
                roi = getattr(calib, name, None)

        if roi is None:
            return default

        try:
            if all(hasattr(roi, attr) for attr in ("x", "y", "w", "h")):
                return (float(roi.x), float(roi.y), float(roi.w), float(roi.h))
            if isinstance(roi, (list, tuple)) and len(roi) >= 4:
                return (float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))
        except (TypeError, ValueError):
            logger.warning("Invalid ROI for %s (%r); using default %s", name, roi, default)
        return default

    def _prepare_click_locked(
        self,
        roi: Tuple[float, float, float, float],
        target_hwnd: int,
        action_name: str,
        viewport_offset: Optional[Tuple[int, int, int, int]],
        on_success_locked: Callable[[List[Tuple[Callable[..., Any], Tuple[Any, ...]]]], None],
    ) -> Optional[Callable[[], None]]:
        """
        Reserves the in-flight click slot under self._lock and returns a dispatcher
        callable to execute outside self._lock. State transition happens only if
        the click actually succeeds.
        """
        if self.auto_controller is None:
            logger.warning("AutoFarm cannot execute %s: auto_controller is None", action_name)
            self._last_click_failed_time = time.monotonic()
            return None

        self._action_in_flight = True
        self._action_started_time = time.monotonic()
        gen = self._action_generation

        def _dispatch() -> None:
            if not self._is_window_ready(target_hwnd):
                with self._lock:
                    if self._action_generation == gen:
                        self._action_in_flight = False
                        self._action_started_time = 0.0
                        self._last_click_failed_time = time.monotonic()
                logger.debug("AutoFarm deferred %s: game window not focused or visible", action_name)
                return

            def _on_done(ok: bool) -> None:
                done_callbacks: List[Tuple[Callable[..., Any], Tuple[Any, ...]]] = []
                with self._lock:
                    if self._action_generation != gen or not self.enabled:
                        return
                    self._action_in_flight = False
                    self._action_started_time = 0.0
                    if ok:
                        on_success_locked(done_callbacks)
                    else:
                        self._last_click_failed_time = time.monotonic()
                        logger.warning("AutoFarm click %s did not complete; will retry", action_name)
                self._run_callbacks(done_callbacks)

            started = False
            try:
                started = bool(
                    self.auto_controller.execute_roi_click_async(
                        roi,
                        target_hwnd,
                        action_name=action_name,
                        viewport_offset=viewport_offset,
                        on_completed=_on_done,
                    )
                )
            except Exception:
                logger.exception("AutoFarm error dispatching click %s", action_name)

            if not started:
                with self._lock:
                    if self._action_generation == gen:
                        self._action_in_flight = False
                        self._action_started_time = 0.0
                        self._last_click_failed_time = time.monotonic()

        return _dispatch

    def _prepare_visual_screen_click_locked(
        self,
        screen_kind: str,
        modal_close_roi: Optional[Tuple[float, float, float, float]],
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]],
        stay_in_lobby: bool = False,
    ) -> Optional[Callable[[], None]]:
        """Dispatches a click tailored to the visually identified screen."""
        if screen_kind == _LobbyScreen.MODAL_GENERIC and modal_close_roi is not None:
            return self._prepare_click_modal_close_locked(
                modal_close_roi, target_hwnd, viewport_offset, stay_in_state=stay_in_lobby
            )
        if screen_kind == _LobbyScreen.MODAL_AD_CONTINUE:
            roi = self._resolve_roi(calib, "results_popup_continue", _DEFAULT_RESULTS_POPUP_CONTINUE_ROI)
            desc = "Подтверждение модального окна..."
            action_name = "results_continue"
        elif screen_kind == _LobbyScreen.MODAL_CONFIRM:
            roi = self._resolve_roi(calib, "coop_confirm_dialog", _DEFAULT_COOP_CONFIRM_DIALOG_ROI)
            desc = "Подтверждение диалога..."
            action_name = "coop_confirm_dialog"
        else:
            roi = self._resolve_roi(calib, "results_continue", _DEFAULT_RESULTS_CONTINUE_ROI)
            desc = "Клик «Продолжить»..."
            action_name = "results_continue"

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            if stay_in_lobby:
                self._set_state_locked(FarmState.LOBBY_WAITING, desc, cbs)
            else:
                self._results_clicks_done += 1
                self._set_state_locked(
                    FarmState.LEAVING_RESULTS,
                    f"Клик «Далее» ({self._results_clicks_done}) / пропуск наград...",
                    cbs,
                )

        return self._prepare_click_locked(roi, target_hwnd, action_name, viewport_offset, _on_ok)

    def _prepare_click_modal_close_locked(
        self,
        modal_close_roi: Tuple[float, float, float, float],
        target_hwnd: int,
        viewport_offset: Optional[Tuple[int, int, int, int]],
        stay_in_state: bool = True,
    ) -> Optional[Callable[[], None]]:
        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            if stay_in_state:
                self._state_entered_time = time.monotonic()
            else:
                self._results_clicks_done += 1
                self._set_state_locked(FarmState.LEAVING_RESULTS, "Закрытие промо-окна...", cbs)

        return self._prepare_click_locked(modal_close_roi, target_hwnd, "modal_close", viewport_offset, _on_ok)

    def _prepare_click_coop_tab_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_tab", _DEFAULT_COOP_TAB_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.NAVIGATING_COOP, "Переход во вкладку «Подземелья»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_tab", viewport_offset, _on_ok)

    def _prepare_click_floor_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        if self.farm_mode == FarmMode.COOP_ENDLESS:
            roi = self._resolve_roi(calib, "coop_endless", _DEFAULT_COOP_ENDLESS_ROI)
            action_desc = "Выбор режима «Бесконечный»..."
            name = "coop_endless"
        else:
            roi = self._resolve_roi(calib, "coop_chapter6", _DEFAULT_COOP_CHAPTER6_ROI)
            action_desc = "Выбор «Главы 6» (Этажи 11-13)..."
            name = "coop_chapter6"

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.SELECTING_FLOOR, action_desc, cbs)

        return self._prepare_click_locked(roi, target_hwnd, name, viewport_offset, _on_ok)

    def _prepare_click_coop_battle_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_battle", _DEFAULT_COOP_BATTLE_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CLICKING_BATTLE, "Клик по кнопке «Играть в подземелье»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_battle", viewport_offset, _on_ok)

    def _prepare_click_random_partner_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_random_partner", _DEFAULT_COOP_RANDOM_PARTNER_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CONFIRMING_PARTNER, "Выбор «Случайный игрок»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_random_partner", viewport_offset, _on_ok)

    def _prepare_click_battle_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "battle_button", _DEFAULT_BATTLE_BUTTON_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CLICKING_BATTLE, "Клик по кнопке «В бой»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "battle_button", viewport_offset, _on_ok)

    def _prepare_click_continue_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        next_idx = self._results_clicks_done + 1
        # Fallback sequence when no frame is supplied:
        # 1. Decks screen -> bottom Continue
        # 2. Damage stats screen -> bottom Continue
        # 3. Rewards screen -> bottom Continue
        # 4. Ad decline popup -> right blue Continue
        # 5+. Center fallback click
        if next_idx == 4:
            roi = self._resolve_roi(calib, "results_popup_continue", _DEFAULT_RESULTS_POPUP_CONTINUE_ROI)
        elif next_idx >= 5:
            roi = self._resolve_roi(calib, "results_fallback_continue", _DEFAULT_RESULTS_FALLBACK_ROI)
        else:
            roi = self._resolve_roi(calib, "results_continue", _DEFAULT_RESULTS_CONTINUE_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._results_clicks_done += 1
            self._set_state_locked(
                FarmState.LEAVING_RESULTS,
                f"Клик «Далее» ({self._results_clicks_done}/{self.max_results_clicks}) / пропуск наград...",
                cbs,
            )

        return self._prepare_click_locked(roi, target_hwnd, "results_continue", viewport_offset, _on_ok)

    def _prepare_click_confirm_dialog_locked(
        self,
        target_hwnd: int,
        calib: Any,
        viewport_offset: Optional[Tuple[int, int, int, int]],
        override_roi: Optional[Tuple[float, float, float, float]] = None,
    ) -> Optional[Callable[[], None]]:
        roi = override_roi or self._resolve_roi(calib, "coop_confirm_dialog", _DEFAULT_COOP_CONFIRM_DIALOG_ROI)

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._no_maps_confirmed = True
            logger.info("AutoFarm: confirmed dialog (e.g. play without maps)")

        return self._prepare_click_locked(roi, target_hwnd, "coop_confirm_dialog", viewport_offset, _on_ok)
