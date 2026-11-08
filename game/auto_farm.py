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
from typing import Any, Callable, Optional, Tuple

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
        self.lobby_delay_sec: float = 1.5
        self.step_delay_sec: float = 1.0
        self.results_settle_delay_sec: float = 1.2
        self.results_dismiss_interval_sec: float = 0.8
        self.cooldown_delay_sec: float = 1.0
        self.matchmaking_timeout_sec: float = 60.0
        self.match_timeout_sec: float = 1800.0  # 30 minutes ceiling for long co-op runs

        # Results screen dismissals (Rush Royale shows victory banner -> stats table -> quest popup)
        self.max_results_clicks: int = 2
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
        self._match_start_time: float = 0.0
        self._farm_start_time: float = 0.0
        self._last_in_match_seen: float = 0.0
        self._status_message: str = "Фарм выключен"
        self._action_in_flight: bool = False

    @property
    def is_running(self) -> bool:
        """Returns True if auto farm is active and running."""
        return self.enabled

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
            mode_desc = (
                "Кооп: Глава 6"
                if self.farm_mode == FarmMode.COOP_CHAPTER_6
                else ("Кооп: Бесконечный" if self.farm_mode == FarmMode.COOP_ENDLESS else "PvP")
            )
            self._set_state(FarmState.LOBBY_WAITING, f"Запуск ({mode_desc}). Ожидание в лобби...")
            logger.info("AutoFarmController started (mode=%s, max=%d)", self.farm_mode.value, self.max_matches)

    def stop(self, reason: str = "Остановлено пользователем") -> None:
        """Stops the auto-farm loop."""
        with self._lock:
            self.enabled = False
            self._set_state(FarmState.STOPPED, reason)
            logger.info("AutoFarmController stopped: %s", reason)

    def toggle(self) -> bool:
        if self.enabled:
            self.stop()
            return False
        self.start()
        return True

    @property
    def status_message(self) -> str:
        with self._lock:
            return self._status_message

    def _set_state(self, new_state: FarmState, msg: str) -> None:
        self.state = new_state
        self._state_entered_time = time.monotonic()
        self._status_message = msg
        logger.info("AutoFarm state -> %s: %s", new_state.value, msg)
        if self.on_state_changed:
            try:
                self.on_state_changed(new_state, msg)
            except Exception:
                logger.exception("Error in on_state_changed callback")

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

            now = time.monotonic()
            in_match = self._is_in_match(state, board_source=board_source)
            if in_match:
                self._last_in_match_seen = now

            # Panic key or latch check
            if (
                self.auto_controller
                and (
                    self.auto_controller.is_panic_key_pressed(target_hwnd)
                    or getattr(self.auto_controller, "_stop_latch", threading.Event()).is_set()
                )
            ):
                self.stop("Аварийная остановка (F10/ESC)")
                return

            elapsed_in_state = now - self._state_entered_time

            # ----------------- State Machine -----------------
            if self.state == FarmState.LOBBY_WAITING:
                if in_match:
                    self._start_match(now)
                    return
                target_delay = max(0.01, self.lobby_delay_sec + random.uniform(-0.1, 0.1) * self.lobby_delay_sec)
                if elapsed_in_state >= target_delay:
                    if self.max_matches > 0 and self.matches_completed >= self.max_matches:
                        self.stop(f"Лимит матчей ({self.max_matches}) достигнут")
                        return

                    if self.farm_mode == FarmMode.PVP:
                        self._click_battle(target_hwnd, calib, viewport_offset)
                    else:
                        # Co-op modes: Chapter 6 or Endless
                        self._click_coop_tab(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.NAVIGATING_COOP:
                if in_match:
                    self._start_match(now)
                    return
                if not self._action_in_flight and elapsed_in_state >= self.step_delay_sec:
                    self._click_floor(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.SELECTING_FLOOR:
                if in_match:
                    self._start_match(now)
                    return
                if not self._action_in_flight and elapsed_in_state >= self.step_delay_sec:
                    self._click_coop_battle(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.CLICKING_BATTLE:
                if in_match:
                    self._start_match(now)
                    return
                if not self._action_in_flight and elapsed_in_state >= self.step_delay_sec:
                    if self.farm_mode in (FarmMode.COOP_CHAPTER_6, FarmMode.COOP_ENDLESS):
                        self._click_random_partner(target_hwnd, calib, viewport_offset)
                    else:
                        self._set_state(
                            FarmState.MATCHMAKING,
                            f"Поиск боя (матч #{self.matches_started + 1})...",
                        )

            elif self.state == FarmState.CONFIRMING_PARTNER:
                if in_match:
                    self._start_match(now)
                    return
                if not self._action_in_flight:
                    mode_name = "Глава 6" if self.farm_mode == FarmMode.COOP_CHAPTER_6 else "Бесконечный"
                    self._set_state(
                        FarmState.MATCHMAKING,
                        f"Поиск напарника: {mode_name} (матч #{self.matches_started + 1})...",
                    )

            elif self.state == FarmState.MATCHMAKING:
                if in_match:
                    self._start_match(now)
                    return
                # In Co-op, if "Play without maps" dialog appears, confirm it after a short delay
                if (
                    self.farm_mode in (FarmMode.COOP_CHAPTER_6, FarmMode.COOP_ENDLESS)
                    and not self._no_maps_confirmed
                    and elapsed_in_state >= 1.5
                    and not self._action_in_flight
                ):
                    self._no_maps_confirmed = True
                    self._click_confirm_dialog(target_hwnd, calib, viewport_offset)

                if elapsed_in_state > self.matchmaking_timeout_sec:
                    logger.warning("Matchmaking timed out after %.1f s", elapsed_in_state)
                    self._set_state(FarmState.LOBBY_WAITING, "Таймаут поиска. Повторная попытка...")

            elif self.state == FarmState.IN_MATCH:
                if not in_match:
                    # Debounce: ensure no match data seen for at least 1.5 s
                    if (now - self._last_in_match_seen) >= 1.5:
                        duration = now - self._match_start_time
                        self.matches_completed += 1
                        self.total_farm_time_sec += duration
                        self._results_clicks_done = 0
                        logger.info(
                            "Match #%d finished (duration: %.1f s)",
                            self.matches_completed,
                            duration,
                        )
                        if self.on_match_finished:
                            try:
                                self.on_match_finished(self.matches_completed, duration)
                            except Exception:
                                logger.exception("Error in on_match_finished callback")
                        self._set_state(
                            FarmState.MATCH_ENDED,
                            f"Матч #{self.matches_completed} завершен. Экран результатов...",
                        )
                else:
                    if (now - self._match_start_time) > self.match_timeout_sec:
                        logger.warning("Match exceeded safety timeout of %.1f s", self.match_timeout_sec)
                        self._set_state(FarmState.MATCH_ENDED, "Таймаут боя. Принудительный выход...")

            elif self.state == FarmState.MATCH_ENDED:
                if in_match:
                    self._start_match(now)
                    return
                if elapsed_in_state >= self.results_settle_delay_sec and not self._action_in_flight:
                    self._click_continue(target_hwnd, calib, viewport_offset)

            elif self.state == FarmState.LEAVING_RESULTS:
                if in_match:
                    self._start_match(now)
                    return
                if not self._action_in_flight:
                    if self._results_clicks_done < self.max_results_clicks and elapsed_in_state >= self.results_dismiss_interval_sec:
                        self._click_continue(target_hwnd, calib, viewport_offset)
                    elif self._results_clicks_done >= self.max_results_clicks and elapsed_in_state >= self.results_dismiss_interval_sec:
                        self._set_state(FarmState.COOLDOWN, "Возврат в лобби...")

            elif self.state == FarmState.COOLDOWN:
                if in_match:
                    self._start_match(now)
                    return
                if elapsed_in_state >= self.cooldown_delay_sec:
                    if self.max_matches > 0 and self.matches_completed >= self.max_matches:
                        self.stop(f"Лимит матчей ({self.max_matches}) достигнут")
                        return
                    self._set_state(FarmState.LOBBY_WAITING, "Готов к следующему бою...")

    def _start_match(self, now: float) -> None:
        self.matches_started += 1
        self._match_start_time = now
        self._last_in_match_seen = now
        self._results_clicks_done = 0
        self._no_maps_confirmed = False
        if self.auto_controller and not self.auto_controller.enabled:
            self.auto_controller.enable()
        mode_label = (
            "Кооп Глава 6"
            if self.farm_mode == FarmMode.COOP_CHAPTER_6
            else ("Кооп Бесконечный" if self.farm_mode == FarmMode.COOP_ENDLESS else "PvP")
        )
        self._set_state(FarmState.IN_MATCH, f"Бой активен: {mode_label} (матч #{self.matches_started})")
        if self.on_match_started:
            try:
                self.on_match_started(self.matches_started)
            except Exception:
                logger.exception("Error in on_match_started callback")

    def _resolve_roi(self, calib: Any, name: str, default: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        roi = getattr(calib, f"{name}_roi", None) or getattr(calib, name, None)
        if roi is None and hasattr(calib, "profile"):
            roi = getattr(calib.profile, name, None)
        if roi is None or (isinstance(roi, (list, tuple)) and len(roi) < 4):
            return default
        if hasattr(roi, "x") and hasattr(roi, "y"):
            return (float(roi.x), float(roi.y), float(roi.w), float(roi.h))
        return (float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))

    def _click_coop_tab(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        roi = self._resolve_roi(calib, "coop_tab", (0.75, 0.75, 0.20, 0.11))
        self._action_in_flight = True
        self._set_state(FarmState.NAVIGATING_COOP, "Переход во вкладку «Подземелья»...")

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="coop_tab", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_floor(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        if self.farm_mode == FarmMode.COOP_ENDLESS:
            roi = self._resolve_roi(calib, "coop_endless", (0.20, 0.50, 0.60, 0.08))
            action_desc = "Выбор режима «Бесконечный»..."
            name = "coop_endless"
        else:
            roi = self._resolve_roi(calib, "coop_chapter6", (0.20, 0.39, 0.60, 0.08))
            action_desc = "Выбор «Главы 6» (Этажи 11-13)..."
            name = "coop_chapter6"

        self._action_in_flight = True
        self._set_state(FarmState.SELECTING_FLOOR, action_desc)

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name=name, viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_coop_battle(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        roi = self._resolve_roi(calib, "coop_battle", (0.36, 0.66, 0.30, 0.06))
        self._action_in_flight = True
        self._set_state(FarmState.CLICKING_BATTLE, "Клик по кнопке «Играть в подземелье»...")

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="coop_battle", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_random_partner(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        roi = self._resolve_roi(calib, "coop_random_partner", (0.52, 0.37, 0.36, 0.06))
        self._action_in_flight = True
        self._set_state(FarmState.CONFIRMING_PARTNER, "Выбор «Случайный игрок»...")

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="coop_random_partner", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_battle(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        roi = self._resolve_roi(calib, "battle_button", (0.32, 0.78, 0.40, 0.09))
        self._action_in_flight = True
        self._set_state(FarmState.CLICKING_BATTLE, "Клик по кнопке «В бой»...")

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="battle_button", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_continue(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        self._results_clicks_done += 1
        click_idx = self._results_clicks_done
        # Alternating clicks: center screen to dismiss modal reward/quest banners,
        # and bottom button to click "Далее" (Continue).
        if click_idx % 2 == 0:
            roi = (0.35, 0.50, 0.30, 0.15)
        else:
            roi = self._resolve_roi(calib, "results_continue", (0.30, 0.86, 0.40, 0.08))

        self._action_in_flight = True
        self._set_state(
            FarmState.LEAVING_RESULTS,
            f"Клик «Далее» ({click_idx}/{self.max_results_clicks}) / пропуск наград...",
        )

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="results_continue", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False

    def _click_confirm_dialog(
        self, target_hwnd: int, calib: Any, viewport_offset: Optional[Tuple[int, int, int, int]]
    ) -> None:
        # Green "В бой" confirmation button in the "Play without maps" dialog
        roi = self._resolve_roi(calib, "coop_confirm_dialog", (0.42, 0.58, 0.20, 0.07))
        self._action_in_flight = True
        logger.info("AutoFarm: tapping confirmation button (e.g. play without maps)")

        def _on_done(ok: bool) -> None:
            with self._lock:
                self._action_in_flight = False

        if not self.auto_controller.execute_roi_click_async(
            roi, target_hwnd, action_name="coop_confirm_dialog", viewport_offset=viewport_offset, on_completed=_on_done
        ):
            self._action_in_flight = False
