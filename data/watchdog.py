"""
Worker Watchdog for Rush Royale Game Assistant.
Monitors heartbeats of Capture, Vision, AI, and Database background threads.
If any worker becomes unresponsive (>5.0s), restarts ONLY that worker.
Never restarts the entire application automatically.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("Watchdog")


class WorkerWatchdog:
    def __init__(self, timeout_sec: float = 5.0):
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._running = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Registered workers and their heartbeat timestamps
        self._heartbeats: Dict[str, float] = {}
        self._restart_callbacks: Dict[str, Callable[[], None]] = {}
        self._restarts_count: Dict[str, int] = {}
        self.total_restarts: int = 0

    def register_worker(self, name: str, restart_cb: Callable[[], None]) -> None:
        """Registers a worker with its restart callback."""
        with self._lock:
            self._heartbeats[name] = time.time()
            self._restart_callbacks[name] = restart_cb
            if name not in self._restarts_count:
                self._restarts_count[name] = 0

    def unregister_worker(self, name: str) -> None:
        with self._lock:
            self._heartbeats.pop(name, None)
            self._restart_callbacks.pop(name, None)

    def heartbeat(self, name: str) -> None:
        """Called by a worker loop on each iteration to report health."""
        with self._lock:
            self._heartbeats[name] = time.time()

    def start(self) -> None:
        # One thread per run, each holding its own stop event.  With a single
        # shared flag a quick stop()+start() revived the dying monitor loop and
        # two watchdogs restarted the same worker forever; the check and the
        # spawn also have to happen under the lock so a double start cannot
        # leave two monitors running.
        with self._lock:
            if self._running:
                return
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._heartbeats = {name: time.time() for name in self._heartbeats}
            self._running = True
            self._thread = threading.Thread(
                target=self._monitor_loop,
                args=(stop_event,),
                daemon=True,
                name="WatchdogThread",
            )
            thread = self._thread
            # Start under the lock: stop() waits for the lock, so it can never
            # observe a thread object that has not been started yet (join()
            # would raise RuntimeError).
            thread.start()
        logger.info("Worker Watchdog started.")

    def stop(self) -> None:
        with self._lock:
            self._running = False
            stop_event = self._stop_event
            thread = self._thread
        stop_event.set()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def _monitor_loop(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            if stop_event.wait(max(0.02, min(0.5, self.timeout_sec / 4.0))):
                break
            now = time.time()
            timed_out_workers = []

            with self._lock:
                for name, last_time in self._heartbeats.items():
                    if now - last_time > self.timeout_sec:
                        timed_out_workers.append(name)

            for name in timed_out_workers:
                if stop_event.is_set():
                    break
                logger.warning(
                    f"WATCHDOG ALERT: Worker '{name}' unresponsive for >{self.timeout_sec}s. Restarting worker..."
                )
                with self._lock:
                    self._restarts_count[name] = self._restarts_count.get(name, 0) + 1
                    self.total_restarts += 1
                    # Reset heartbeat to give restarted worker time to spin up
                    self._heartbeats[name] = time.time() + 3.0
                    cb = self._restart_callbacks.get(name)

                if cb:
                    try:
                        cb()
                        logger.info(f"Worker '{name}' successfully restarted by watchdog.")
                    except Exception as e:
                        logger.error(f"Failed to restart worker '{name}': {e}", exc_info=True)

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total_restarts": self.total_restarts,
                "restarts_per_worker": dict(self._restarts_count),
            }
