"""Worker main loop.

Each iteration sends due emails from the outbox (password resets, email verification). Claiming
and running workspace jobs from the PostgreSQL queue arrives in Milestone 4 (ADR-0007).
"""

import logging
import threading

from sqlalchemy import Engine

from codeatlas.core.config import Settings
from codeatlas.db.engine import ping_database
from codeatlas.db.session import create_session_factory
from codeatlas.email.sender import EmailSender
from codeatlas.identity.outbox import OutboxRun, process_email_outbox

logger = logging.getLogger("codeatlas.worker")

MAX_RETRY_DELAY_SECONDS = 30.0


class Worker:
    def __init__(self, settings: Settings, engine: Engine, *, sender: EmailSender) -> None:
        self._settings = settings
        self._engine = engine
        self._session_factory = create_session_factory(engine)
        self._sender = sender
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

    def run_once(self) -> OutboxRun:
        """One unit of work: send due emails. Workspace jobs join in Milestone 4."""
        return process_email_outbox(self._session_factory, self._sender, self._settings)

    def run(self) -> None:
        logger.info("worker starting")
        if not self.wait_for_database():
            logger.info("worker stopped before the database became reachable")
            return
        logger.info("worker ready; processing the email outbox")
        self.ready.set()
        while not self._stop.is_set():
            try:
                outcome = self.run_once()
                if outcome.processed:
                    logger.info(
                        "email outbox: %d sent, %d retried, %d failed, %d skipped",
                        outcome.sent,
                        outcome.retried,
                        outcome.failed,
                        outcome.skipped,
                    )
            except Exception:  # keep the worker alive; the next iteration retries
                logger.exception("worker iteration failed")
            self._stop.wait(self._settings.worker_poll_interval_seconds)
        logger.info("worker stopped")
