"""Worker main loop.

Milestone 2 provides the process lifecycle only: wait for the database, idle until asked to
stop, shut down cleanly. Claiming and running jobs from the PostgreSQL queue arrives in
Milestone 4 (ADR-0007); until then the worker deliberately does no work.
"""

import logging
import threading

from sqlalchemy import Engine

from codeatlas.core.config import Settings
from codeatlas.db.engine import ping_database

logger = logging.getLogger("codeatlas.worker")

MAX_RETRY_DELAY_SECONDS = 30.0


class Worker:
    def __init__(self, settings: Settings, engine: Engine) -> None:
        self._settings = settings
        self._engine = engine
        self._stop = threading.Event()
        self.ready = threading.Event()  # set once the database answered and the loop started

    def request_stop(self) -> None:
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    def wait_for_database(self) -> bool:
        """Retry with exponential backoff until the database answers.

        Returns False if a stop was requested before the database became reachable.
        """
        delay = 1.0
        attempt = 0
        while not self._stop.is_set():
            attempt += 1
            try:
                ping_database(self._engine)
            except Exception as exc:  # any driver or network failure means "not yet"
                logger.warning(
                    "database not reachable yet",
                    extra={"attempt": attempt, "error_type": type(exc).__name__},
                )
                self._stop.wait(delay)
                delay = min(delay * 2, MAX_RETRY_DELAY_SECONDS)
            else:
                return True
        return False

    def run(self) -> None:
        logger.info("worker starting")
        if not self.wait_for_database():
            logger.info("worker stopped before the database became reachable")
            return
        logger.info("worker ready; no job handlers are registered until Milestone 4")
        self.ready.set()
        while not self._stop.wait(self._settings.worker_poll_interval_seconds):
            pass  # Milestone 4: claim and run one job per iteration.
        logger.info("worker stopped")
