"""Worker main loop.

Each round sends due emails from the outbox, requeues jobs whose lease expired (a crashed worker's
jobs resume elsewhere; one that keeps crashing workers fails after its attempts), sweeps stale
scratch directories, then claims and runs one workspace job (ADR-0007). A round that found work
is followed immediately by the next.
"""

import logging
import os
import socket
import threading
import time
import uuid

from sqlalchemy import Engine

from codeatlas.core.config import Settings
from codeatlas.core.request_context import job_id_var
from codeatlas.db.engine import ping_database
from codeatlas.db.session import RlsContext, create_session_factory, set_rls_context
from codeatlas.email.sender import EmailSender
from codeatlas.github.sync import process_deliveries
from codeatlas.identity.outbox import process_email_outbox
from codeatlas.jobs import queue
from codeatlas.jobs.models import JobStatus
from codeatlas.snapshots.service import Outcome
from codeatlas.storage.blobs import BlobStore, LocalFilesystemBlobStore
from codeatlas.storage.scratch import sweep_stale
from codeatlas.worker.jobs import (
    HANDLERS,
    Handler,
    JobCancelledError,
    JobContext,
    JobDeferredError,
    PermanentJobError,
    TransientJobError,
)
from codeatlas.worker.retention import delete_expired

logger = logging.getLogger("codeatlas.worker")

MAX_RETRY_DELAY_SECONDS = 30.0
REAP_EVERY_SECONDS = 15.0
REAP_BATCH = 20
SWEEP_EVERY_SECONDS = 600.0
RETENTION_EVERY_SECONDS = 3600.0
WORKER_LOST = "The worker running this job stopped responding."


def default_worker_id() -> str:
    return f"{socket.gethostname()[:64]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


class Worker:
    def __init__(
        self,
        settings: Settings,
        engine: Engine,
        *,
        sender: EmailSender,
        blobs: BlobStore | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._settings = settings
        self._engine = engine
        self._session_factory = create_session_factory(engine)
        self._sender = sender
        self._blobs = blobs or LocalFilesystemBlobStore.from_settings(settings)
        self.worker_id = worker_id or default_worker_id()
        self._stop = threading.Event()
        self._next_reap = 0.0
        self._next_sweep = 0.0
        self._next_retention = 0.0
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

    # ---------------------------------------------------------------- one round

    def send_emails(self) -> bool:
        outcome = process_email_outbox(self._session_factory, self._sender, self._settings)
        if outcome.processed:
            logger.info(
                "email outbox: %d sent, %d retried, %d failed, %d skipped",
                outcome.sent,
                outcome.retried,
                outcome.failed,
                outcome.skipped,
            )
        return outcome.processed > 0

    def process_jobs(self) -> bool:
        now = time.monotonic()
        if now >= self._next_reap:
            self._next_reap = now + REAP_EVERY_SECONDS
            self.reap_expired()
        if now >= self._next_sweep:
            self._next_sweep = now + SWEEP_EVERY_SECONDS
            age = self._settings.analysis_timeout_seconds + 3600  # longer than any job can run
            sweep_stale(self._settings.work_root.resolve(), older_than_seconds=age)
        if now >= self._next_retention:
            self._next_retention = now + RETENTION_EVERY_SECONDS
            deleted = delete_expired(self._engine)
            if deleted:
                logger.info("deleted expired rows: %s", deleted)
        job = self.claim()
        if job is None:
            return False
        self.run_job(job)
        return True

    def run_once(self) -> bool:
        """One round; True when there was work, so the next round starts at once."""
        sent = self.send_emails()
        routed = self.route_github_deliveries()
        worked = self.process_jobs()
        return sent or routed or worked

    def route_github_deliveries(self) -> bool:
        """Verified webhook deliveries become pull request records and import jobs."""
        if self._settings.github_unavailable_reason is not None:
            return False
        run = process_deliveries(self._session_factory)
        if run.processed or run.ignored or run.failed:
            logger.info(
                "github deliveries: %d processed, %d ignored, %d failed, %d jobs queued",
                run.processed,
                run.ignored,
                run.failed,
                run.queued_jobs,
            )
        return (run.processed + run.ignored) > 0

    # ---------------------------------------------------------------- jobs

    def claim(self) -> queue.ClaimedJob | None:
        with self._engine.begin() as connection:
            return queue.claim(
                connection,
                worker=self.worker_id,
                lease_seconds=self._settings.job_lease_seconds,
                per_workspace=self._settings.jobs_per_workspace,
            )

    def _context(self, job: queue.ClaimedJob, worker_id: str | None = None) -> JobContext:
        return JobContext(
            job=job,
            worker_id=worker_id or self.worker_id,
            settings=self._settings,
            engine=self._engine,
            session_factory=self._session_factory,
            blobs=self._blobs,
        )

    def _settle(
        self,
        ctx: JobContext,
        handler: Handler,
        status: JobStatus,
        code: str | None,
        message: str | None,
    ) -> None:
        """A final failure or a cancellation, in one transaction with what it means."""
        outcome = Outcome.CANCELLED if status is JobStatus.CANCELLED else Outcome.FAILED
        try:
            with ctx.session() as db:
                if handler.settle is not None:
                    handler.settle(ctx, db, code, outcome)
                queue.finish(
                    db, ctx.job, worker=ctx.worker_id, status=status, code=code, message=message
                )
                db.commit()
        except queue.LeaseLostError:
            logger.warning("job lease lost before it could be settled")

    def _retry(self, ctx: JobContext, error: PermanentJobError) -> None:
        try:
            with self._engine.begin() as connection:
                queue.retry_later(
                    connection,
                    ctx.job,
                    worker=ctx.worker_id,
                    code=error.code,
                    message=error.message,
                )
        except queue.LeaseLostError:
            logger.warning("job lease lost before it could be retried")

    def run_job(self, job: queue.ClaimedJob) -> str:
        handler = HANDLERS[job.kind]
        ctx = self._context(job)
        token = job_id_var.set(str(job.id))
        started = time.monotonic()
        outcome, code = "succeeded", None
        try:
            handler.run(ctx)
        except JobCancelledError:
            outcome = "cancelled"
            self._settle(ctx, handler, JobStatus.CANCELLED, None, None)
        except JobDeferredError as deferral:
            outcome = "deferred"
            with self._engine.begin() as connection:
                queue.defer(connection, job, worker=self.worker_id, seconds=deferral.seconds)
        except queue.LeaseLostError:
            outcome = "lease_lost"
        except TransientJobError as error:
            code = error.code
            if job.attempts_left:
                outcome = "retrying"
                self._retry(ctx, error)
            else:
                outcome = "failed"
                self._settle(ctx, handler, JobStatus.FAILED, error.code, error.message)
        except PermanentJobError as error:
            outcome, code = "failed", error.code
            self._settle(ctx, handler, JobStatus.FAILED, error.code, error.message)
        except Exception:  # a bug: retry like a transient error, but keep the traceback
            logger.exception("job handler failed unexpectedly")
            failure = TransientJobError("internal_error", "The job failed unexpectedly.")
            outcome, code = (
                ("retrying", failure.code) if job.attempts_left else ("failed", failure.code)
            )
            if job.attempts_left:
                self._retry(ctx, failure)
            else:
                self._settle(ctx, handler, JobStatus.FAILED, failure.code, failure.message)
        finally:
            logger.info(
                "job %s",
                outcome,
                extra={
                    "kind": job.kind.value,
                    "org_id": str(job.organization_id),
                    "attempt": job.attempts,
                    "outcome": outcome,
                    "error_code": code,
                    "duration_ms": round((time.monotonic() - started) * 1000, 1),
                },
            )
            job_id_var.reset(token)
        return outcome

    def reap_expired(self) -> int:
        """Requeue (or, out of attempts, fail) jobs whose worker stopped heartbeating."""
        reaped = 0
        for _ in range(REAP_BATCH):
            with self._session_factory() as db, db.begin():
                found = queue.next_expired(db.connection())
                if found is None:
                    break
                job, owner = found
                set_rls_context(db, RlsContext(org_id=job.organization_id))
                if job.attempts_left:
                    queue.retry_later(
                        db, job, worker=owner, code="worker_lost", message=WORKER_LOST, delay=0
                    )
                else:
                    handler = HANDLERS[job.kind]
                    if handler.settle is not None:
                        handler.settle(self._context(job, owner), db, "worker_lost", Outcome.FAILED)
                    queue.finish(
                        db,
                        job,
                        worker=owner,
                        status=JobStatus.FAILED,
                        code="worker_lost",
                        message=WORKER_LOST,
                    )
            reaped += 1
        if reaped:
            logger.warning("requeued or failed %d jobs whose worker stopped responding", reaped)
        return reaped

    # ---------------------------------------------------------------- loop

    def run(self) -> None:
        logger.info("worker starting")
        if not self.wait_for_database():
            logger.info("worker stopped before the database became reachable")
            return
        logger.info("worker ready; processing jobs and the email outbox")
        self.ready.set()
        while not self._stop.is_set():
            try:
                worked = self.run_once()
            except Exception:  # keep the worker alive; the next round retries
                logger.exception("worker round failed")
                worked = False
            if not worked:
                self._stop.wait(self._settings.worker_poll_interval_seconds)
        logger.info("worker stopped")
