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

        # Results screen dismissals (stats table -> quest/reward popup -> ad decline popup)
        self.max_results_clicks: int = 4
        self._results_clicks_done: int = 0
        self._no_maps_confirmed: bool = False

        # Max matches (0 = unlimited)
        self.max_matches: int = 0

        # Statistics
        self.matches_started: int = 0
        self.matches_completed: int = 0
        self.total_farm_time_sec: float = 0.0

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
        # Exact memory truth takes absolute precedence when available
        if board_source is not None:
            mode = str(getattr(board_source, "mode", "CV") or "").upper()
            st = getattr(board_source, "state", "")
            if mode != "CV" and st == "ready":
                return getattr(board_source, "units", 0) > 0

        if state is None:
            return False

        # In CV mode: require game_screen_state == "IN_MATCH" or recognized HUD,
        # never just occupied_cells_count > 0 which triggers on victory/defeat screens
        screen_state = getattr(state, "game_screen_state", "")
        if screen_state == "IN_MATCH":
            return True

        mana = getattr(state, "mana", None)
        wave = getattr(state, "wave", None)
        occupied = getattr(state, "occupied_cells_count", 0)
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
    ) -> None:
        """Called periodically (e.g., every 100-250 ms) to drive the state machine."""
        with self._lock:
            if not self.enabled:
                return

        # Keep controller target_hwnd fresh and check panic outside self._lock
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

        with self._lock:
            if not self.enabled:
                return

            now = time.monotonic()
            in_match = self._is_in_match(state, board_source=board_source)
            if in_match:
                self._last_in_match_seen = now
                if self._in_match_streak_start <= 0.0:
                    self._in_match_streak_start = now
            else:
                self._in_match_streak_start = 0.0

            # Guard against a lost on_completed callback freezing the state machine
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
                    elif self.farm_mode == FarmMode.PVP:
                        pending_click = self._prepare_click_battle_locked(target_hwnd, calib, viewport_offset)
                    else:
                        pending_click = self._prepare_click_coop_tab_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.NAVIGATING_COOP:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    pending_click = self._prepare_click_floor_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.SELECTING_FLOOR:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    pending_click = self._prepare_click_coop_battle_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.CLICKING_BATTLE:
                if in_match:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif self._can_attempt_click_locked(now) and elapsed_in_state >= self.step_delay_sec:
                    if self.farm_mode in (FarmMode.COOP_CHAPTER_6, FarmMode.COOP_ENDLESS):
                        pending_click = self._prepare_click_random_partner_locked(target_hwnd, calib, viewport_offset)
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
                elif elapsed_in_state >= self.results_settle_delay_sec and self._can_attempt_click_locked(now):
                    pending_click = self._prepare_click_continue_locked(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.LEAVING_RESULTS:
                if reentry_confirmed:
                    should_enable_auto_ctrl = self._start_match_locked(now, callbacks)
                elif not self._action_in_flight:
                    if self._results_clicks_done < self.max_results_clicks:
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

    def _prepare_click_coop_tab_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_tab", (0.60, 0.73, 0.28, 0.08))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.NAVIGATING_COOP, "Переход во вкладку «Подземелья»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_tab", viewport_offset, _on_ok)

    def _prepare_click_floor_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        if self.farm_mode == FarmMode.COOP_ENDLESS:
            # Note: calibrate profile.coop_endless / coop_endless_roi if button position differs from coop_battle
            roi = self._resolve_roi(calib, "coop_endless", (0.35, 0.62, 0.30, 0.08))
            action_desc = "Выбор режима «Бесконечный»..."
            name = "coop_endless"
        else:
            roi = self._resolve_roi(calib, "coop_chapter6", (0.20, 0.39, 0.60, 0.08))
            action_desc = "Выбор «Главы 6» (Этажи 11-13)..."
            name = "coop_chapter6"

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.SELECTING_FLOOR, action_desc, cbs)

        return self._prepare_click_locked(roi, target_hwnd, name, viewport_offset, _on_ok)

    def _prepare_click_coop_battle_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_battle", (0.35, 0.62, 0.30, 0.08))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CLICKING_BATTLE, "Клик по кнопке «Играть в подземелье»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_battle", viewport_offset, _on_ok)

    def _prepare_click_random_partner_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_random_partner", (0.55, 0.35, 0.25, 0.08))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CONFIRMING_PARTNER, "Выбор «Случайный игрок»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "coop_random_partner", viewport_offset, _on_ok)

    def _prepare_click_battle_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "battle_button", (0.32, 0.78, 0.40, 0.09))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._set_state_locked(FarmState.CLICKING_BATTLE, "Клик по кнопке «В бой»...", cbs)

        return self._prepare_click_locked(roi, target_hwnd, "battle_button", viewport_offset, _on_ok)

    def _prepare_click_continue_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        next_idx = self._results_clicks_done + 1
        # Sequence of post-match dismissal:
        # 1. First results screen -> click bottom Continue (0.35, 0.91, 0.30, 0.06)
        # 2. Stats / quest popup -> click bottom Continue (0.35, 0.91, 0.30, 0.06)
        # 3. Ad confirmation popup -> click blue 'Продолжить' (0.55, 0.54, 0.22, 0.07)
        # 4. Fallback center click if modal is still open
        if next_idx == 3:
            roi = self._resolve_roi(calib, "results_popup_continue", (0.55, 0.54, 0.22, 0.07))
        elif next_idx >= 4:
            roi = self._resolve_roi(calib, "results_fallback_continue", (0.35, 0.50, 0.30, 0.15))
        else:
            roi = self._resolve_roi(calib, "results_continue", (0.35, 0.91, 0.30, 0.06))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._results_clicks_done += 1
            self._set_state_locked(
                FarmState.LEAVING_RESULTS,
                f"Клик «Далее» ({self._results_clicks_done}/{self.max_results_clicks}) / пропуск наград...",
                cbs,
            )

        return self._prepare_click_locked(roi, target_hwnd, "results_continue", viewport_offset, _on_ok)

    def _prepare_click_confirm_dialog_locked(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> Optional[Callable[[], None]]:
        roi = self._resolve_roi(calib, "coop_confirm_dialog", (0.42, 0.58, 0.20, 0.07))

        def _on_ok(cbs: List[Tuple[Callable[..., Any], Tuple[Any, ...]]]) -> None:
            self._no_maps_confirmed = True
            logger.info("AutoFarm: confirmed dialog (e.g. play without maps)")

        return self._prepare_click_locked(roi, target_hwnd, "coop_confirm_dialog", viewport_offset, _on_ok)
