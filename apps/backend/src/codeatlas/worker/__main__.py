"""Run the background worker: ``codeatlas-worker`` (or ``python -m codeatlas.worker``).

``codeatlas-worker --check`` verifies configuration and database connectivity and exits with
status 0 or 1, for container health checks and scripts.
"""

import argparse
import logging
import signal
import sys
from types import FrameType

from codeatlas.core.config import get_settings
from codeatlas.core.logging import configure_logging
from codeatlas.db.engine import create_db_engine, ping_database

logger = logging.getLogger("codeatlas.worker")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="codeatlas-worker", description="Run the background worker."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="check configuration and database connectivity, then exit",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings)
    engine = create_db_engine(settings, application_name="codeatlas-worker")
    try:
        if args.check:
            try:
                ping_database(engine)
            except Exception as exc:
                logger.error(  # the error type is enough here; no traceback needed
                    "worker check failed: database not reachable",
                    extra={"error_type": type(exc).__name__},
                )
                return 1
            logger.info("worker check passed")
            return 0

        # Imported here so the health check stays quick: it needs configuration and the database
        # only, not the job runner, the analyzer and every job's dependencies.
        from codeatlas.email.sender import SmtpEmailSender
        from codeatlas.worker.runner import Worker
        from codeatlas.worker.sandbox import make_worker_undumpable

        make_worker_undumpable()  # the sandbox child can't read this process (ADR-0010)
        worker = Worker(settings, engine, sender=SmtpEmailSender(settings))

        def _request_stop(_signum: int, _frame: FrameType | None) -> None:
            logger.info("stop requested")
            worker.request_stop()

        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if (sig := getattr(signal, name, None)) is not None:
                signal.signal(sig, _request_stop)
        worker.run()
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
