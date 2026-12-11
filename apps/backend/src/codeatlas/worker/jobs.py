"""Job handlers (SYSTEM_DESIGN §7.3) and what they need while they run.

Every database step of a job happens in a session scoped to the job's workspace, so row-level
security applies to the worker exactly as it does to the API (threat model T-TEN-5). Handlers end
with their job's final transition in the same transaction as their results; the runner settles
failures, retries, deferrals and cancellations.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.ingestion.models import SourceUpload, UploadStatus
from codeatlas.ingestion.service import archive_limits
from codeatlas.jobs import queue
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.projects.models import Project
from codeatlas.snapshots.service import AnalysisTarget, Outcome, settle_analysis
from codeatlas.storage.blobs import BlobNotFoundError, BlobStore
from codeatlas.storage.scratch import scratch_directory
from codeatlas.worker.sandbox import (
    Progress,
    SandboxCrashedError,
    SandboxTimeoutError,
    run_sandbox,
)
from codeatlas_analysis.results import InvalidResultsError, parse_results

PURGE_RETRY_SECONDS = 60


class PermanentJobError(Exception):
    """Stop now: retrying can't help (a refused archive, a timeout, invalid results)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TransientJobError(PermanentJobError):
    """Retry later with backoff while attempts remain (storage down, a crashed child)."""


class JobCancelledError(Exception):
    pass


class JobDeferredError(Exception):
    """Not failing, just waiting: requeue without using up an attempt."""

    def __init__(self, seconds: float) -> None:
        super().__init__(f"deferred for {seconds} s")
        self.seconds = seconds


@dataclass
class JobContext:
    job: queue.ClaimedJob
    worker_id: str
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    blobs: BlobStore

    def session(self) -> Session:
        """A session scoped to the job's workspace."""
        db = self.session_factory()
        set_rls_context(db, RlsContext(org_id=self.job.organization_id))
        return db

    def heartbeat(self, stage: str, percent: int) -> None:
        """Extend the lease and record progress; raises when the job was cancelled or lost."""
        with self.engine.begin() as connection:
            beat = queue.heartbeat(
                connection,
                self.job,
                worker=self.worker_id,
                lease_seconds=self.settings.job_lease_seconds,
                stage=stage,
                percent=percent,
            )
        if beat.cancel_requested:
            raise JobCancelledError

    def succeed(self, db: Session) -> None:
        queue.finish(db, self.job, worker=self.worker_id, status=JobStatus.SUCCEEDED)
        db.commit()


def _uuid(payload: dict[str, object], key: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(payload[key]))
    except (KeyError, ValueError) as exc:
        raise PermanentJobError("payload_invalid", "The job's payload is invalid.") from exc


# ---------------------------------------------------------------- analyze_upload


def _analysis_target(ctx: JobContext) -> AnalysisTarget:
    try:
        return AnalysisTarget.from_payload(ctx.job.payload)
    except ValueError as exc:
        raise PermanentJobError("payload_invalid", "The job's payload is invalid.") from exc


def analyze_upload(ctx: JobContext) -> None:
    """Milestone 4: the authoritative archive read in the sandbox, settled into the snapshot.
    The parsers join this same sandbox run in Milestone 5."""
    target = _analysis_target(ctx)
    with ctx.session() as db:
        upload = db.get(SourceUpload, target.upload_id)
        project = db.get(Project, upload.project_id) if upload is not None else None
        if upload is None or project is None:
            raise PermanentJobError("upload_missing", "The upload no longer exists.")
        if project.deleted_at is not None:
            raise JobCancelledError
        if upload.status == UploadStatus.EXPIRED.value:
            raise PermanentJobError("archive_expired", "The archive has been deleted.")
        storage_key = upload.storage_key

    ctx.heartbeat("downloading", 2)
    limits = archive_limits(ctx.settings)
    with scratch_directory(ctx.settings.work_root.resolve(), "analysis-") as workdir:
        archive = workdir / "archive.zip"
        try:
            ctx.blobs.copy_to(storage_key, archive)
        except BlobNotFoundError as exc:
            raise PermanentJobError("archive_missing", "The archive is no longer stored.") from exc
        except OSError as exc:
            raise TransientJobError("storage_unavailable", "File storage was unavailable.") from exc

        ctx.heartbeat("reading_archive", 5)

        def tick(progress: Progress | None) -> None:
            done = 0 if progress is None or progress.total == 0 else progress.processed
            total = 1 if progress is None or progress.total == 0 else progress.total
            ctx.heartbeat("reading_archive", 5 + (85 * done) // total)

        try:
            raw = run_sandbox(
                archive,
                workdir / "output",
                limits,
                timeout_seconds=ctx.settings.analysis_timeout_seconds,
                memory_bytes=ctx.settings.sandbox_memory_bytes,
                tick_seconds=ctx.settings.job_heartbeat_seconds,
                on_tick=tick,
            )
        except SandboxTimeoutError as exc:
            raise PermanentJobError(
                "analysis_timeout",
                f"The analysis took longer than {ctx.settings.analysis_timeout_seconds} seconds.",
            ) from exc
        except SandboxCrashedError as exc:
            raise TransientJobError(
                "analysis_crashed",
                f"The analysis process stopped unexpectedly (exit code {exc.exit_code}).",
            ) from exc

    try:
        results = parse_results(raw, limits)
    except InvalidResultsError as exc:
        raise PermanentJobError(
            "results_invalid", "The analysis produced invalid results."
        ) from exc
    if results.status == "rejected" and results.error_code is not None:
        raise PermanentJobError(
            results.error_code.value, results.error_message or "The archive was refused."
        )

    ctx.heartbeat("saving_results", 95)
    with ctx.session() as db:
        settle_analysis(
            db, target, outcome=Outcome.SUCCEEDED, settings=ctx.settings, results=results
        )
        ctx.succeed(db)


def settle_analysis_failure(
    ctx: JobContext, db: Session, code: str | None, outcome: Outcome
) -> None:
    try:
        target = AnalysisTarget.from_payload(ctx.job.payload)
    except ValueError:
        return  # nothing to settle for a malformed payload
    settle_analysis(db, target, outcome=outcome, settings=ctx.settings, code=code)


# ---------------------------------------------------------------- expire_archive


def expire_archive(ctx: JobContext) -> None:
    """Delete a raw archive at the end of its retention period (NFR-PRIV-3)."""
    upload_id = _uuid(ctx.job.payload, "upload_id")
    with ctx.session() as db:
        upload = db.get(SourceUpload, upload_id)
        key = upload.storage_key if upload is not None else None
    if key is not None:
        try:
            ctx.blobs.delete(key)
        except OSError as exc:
            raise TransientJobError("storage_unavailable", "File storage was unavailable.") from exc
    with ctx.session() as db:
        upload = db.get(SourceUpload, upload_id)
        if upload is not None and upload.status != UploadStatus.EXPIRED.value:
            upload.status = UploadStatus.EXPIRED.value
            record_event(
                db,
                organization_id=upload.organization_id,
                actor_user_id=None,
                action="upload.expired",
                target_type="upload",
                target_id=upload.id,
                project_id=upload.project_id,
            )
        ctx.succeed(db)


# ---------------------------------------------------------------- purge_project


def purge_project(ctx: JobContext) -> None:
    """Remove a deleted project's stored archives, then its rows (FR-PROJ-1)."""
    project_id = _uuid(ctx.job.payload, "project_id")
    with ctx.session() as db:
        project = db.get(Project, project_id)
        if project is None:  # already purged
            ctx.succeed(db)
            return
        if project.deleted_at is None:
            raise PermanentJobError("project_not_deleted", "Only deleted projects are purged.")
        busy = db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.organization_id == ctx.job.organization_id,
                Job.project_id == project_id,
                Job.status == JobStatus.RUNNING.value,
            )
        )
        keys = list(
            db.scalars(
                select(SourceUpload.storage_key).where(
                    SourceUpload.organization_id == ctx.job.organization_id,
                    SourceUpload.project_id == project_id,
                )
            )
        )
    if busy:
        raise JobDeferredError(PURGE_RETRY_SECONDS)  # its jobs are being cancelled
    try:
        for key in keys:
            ctx.blobs.delete(key)
    except OSError as exc:
        raise TransientJobError("storage_unavailable", "File storage was unavailable.") from exc
    with ctx.session() as db:
        # Uploads, snapshots and the project's jobs go with it (ON DELETE CASCADE).
        db.execute(
            delete(Project).where(
                Project.id == project_id, Project.organization_id == ctx.job.organization_id
            )
        )
        record_event(
            db,
            organization_id=ctx.job.organization_id,
            actor_user_id=None,
            action="project.purged",
            target_type="project",
            target_id=project_id,
            project_id=project_id,
            details={"archives": len(keys)},
        )
        ctx.succeed(db)


# ---------------------------------------------------------------- registry


@dataclass(frozen=True, slots=True)
class Handler:
    run: Callable[[JobContext], None]
    # Called in the job's final failing or cancelling transaction.
    settle: Callable[[JobContext, Session, str | None, Outcome], None] | None = None


HANDLERS: dict[JobKind, Handler] = {
    JobKind.ANALYZE_UPLOAD: Handler(analyze_upload, settle_analysis_failure),
    JobKind.EXPIRE_ARCHIVE: Handler(expire_archive),
    JobKind.PURGE_PROJECT: Handler(purge_project),
}
