"""Job handlers (SYSTEM_DESIGN §7.3) and what they need while they run.

Every database step of a job happens in a session scoped to the job's workspace, so row-level
security applies to the worker exactly as it does to the API (threat model T-TEN-5). Handlers end
with their job's final transition in the same transaction as their results; the runner settles
failures, retries, deferrals and cancellations.
"""

import dataclasses
import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, delete, exists, func, select
from sqlalchemy.orm import Session, sessionmaker

from codeatlas.ai import service as ai
from codeatlas.ai.contracts import ProviderError
from codeatlas.ai.evidence import build_pack
from codeatlas.ai.models import AiRequestStatus
from codeatlas.ai.prompt import build_request
from codeatlas.ai.providers import provider_for
from codeatlas.ai.validation import validate
from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.core.errors import NotFoundError
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.documents.service import generate_deterministic
from codeatlas.github import sync
from codeatlas.github.client import GitHubApp, GitHubError
from codeatlas.github.models import (
    GitHubConnection,
    GitHubInstallation,
    GitHubPullRequest,
    InstallationStatus,
    PullRequestStatus,
    SyncStatus,
)
from codeatlas.ingestion.models import SourceUpload, UploadStatus
from codeatlas.ingestion.service import archive_limits
from codeatlas.jobs import queue
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.projects.models import Project
from codeatlas.snapshots.models import AnalysisSnapshot, Blob, SnapshotFile, SnapshotStatus
from codeatlas.snapshots.persist import lock_workspace_blobs, persist_snapshot, store_contents
from codeatlas.snapshots.queries import EXPLORABLE
from codeatlas.snapshots.service import AnalysisTarget, Outcome, settle_analysis
from codeatlas.storage.blobs import BlobNotFoundError, BlobStore
from codeatlas.storage.scratch import scratch_directory
from codeatlas.worker.sandbox import (
    Progress,
    SandboxCrashedError,
    SandboxTimeoutError,
    run_sandbox,
)
from codeatlas_analysis.archive import ArchiveRejectedError, prevalidate
from codeatlas_analysis.results import InvalidResultsError, parse_results
from codeatlas_analysis.sandbox import CONTENTS_DIRECTORY

PURGE_RETRY_SECONDS = 60

logger = logging.getLogger(__name__)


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
    """Run the sandbox on the archive (ADR-0010), validate its results, then store the parsed
    files' contents and the snapshot's rows and mark it ready, in one transaction."""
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
        from_github = upload.origin == "github"

    ctx.heartbeat("downloading", 2)
    limits = archive_limits(ctx.settings)
    if from_github:  # GitHub wraps the repository in one "owner-repo-sha" folder
        limits = dataclasses.replace(limits, strip_single_root=1)
    with scratch_directory(ctx.settings.work_root.resolve(), "analysis-") as workdir:
        archive = workdir / "archive.zip"
        try:
            ctx.blobs.copy_to(storage_key, archive)
        except BlobNotFoundError as exc:
            raise PermanentJobError("archive_missing", "The archive is no longer stored.") from exc
        except OSError as exc:
            raise TransientJobError("storage_unavailable", "File storage was unavailable.") from exc

        ctx.heartbeat("analyzing", 5)

        def tick(progress: Progress | None) -> None:
            done = 0 if progress is None or progress.total == 0 else progress.processed
            total = 1 if progress is None or progress.total == 0 else progress.total
            ctx.heartbeat("analyzing", 5 + (85 * done) // total)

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

        ctx.heartbeat("saving_results", 92)
        organization_id = ctx.job.organization_id
        with ctx.session() as db:
            if db.get(AnalysisSnapshot, target.snapshot_id) is not None:  # not purged meanwhile
                lock_workspace_blobs(db, organization_id)
                try:
                    stored = store_contents(
                        db,
                        ctx.blobs,
                        organization_id,
                        workdir / "output" / CONTENTS_DIRECTORY,
                        results,
                    )
                except OSError as exc:
                    raise TransientJobError(
                        "storage_unavailable", "File storage was unavailable."
                    ) from exc
                persist_snapshot(
                    db,
                    organization_id=organization_id,
                    snapshot_id=target.snapshot_id,
                    results=results,
                    stored=stored,
                )
            settle_analysis(
                db, target, outcome=Outcome.SUCCEEDED, settings=ctx.settings, results=results
            )
            ctx.succeed(db)
    if ctx.job.project_id is not None:
        try:
            prune_snapshots(ctx, ctx.job.project_id)
        except Exception:  # the analysis is done; the next one tries again
            logger.exception("old analyses couldn't be deleted")


def prune_snapshots(ctx: JobContext, project_id: uuid.UUID) -> None:
    """Keep a project's latest analyses with results (NFR-PRIV-3); delete everything older, with
    the contents only they used. Failed analyses never push out a usable one."""
    organization_id = ctx.job.organization_id
    of_project = (
        AnalysisSnapshot.organization_id == organization_id,
        AnalysisSnapshot.project_id == project_id,
    )
    with ctx.session() as db:
        oldest_kept = db.scalar(
            select(AnalysisSnapshot.created_at)
            .where(*of_project, AnalysisSnapshot.status.in_(EXPLORABLE))
            .order_by(AnalysisSnapshot.created_at.desc())
            .offset(ctx.settings.snapshots_per_project - 1)
            .limit(1)
        )
        if oldest_kept is None:
            return
        old = db.scalars(
            select(AnalysisSnapshot.id).where(
                *of_project,
                AnalysisSnapshot.created_at < oldest_kept,
                AnalysisSnapshot.status != SnapshotStatus.PENDING.value,
            )
        ).all()
        if not old:
            return
        # Files, symbols, documents and the rest go with them (ON DELETE CASCADE).
        db.execute(delete(AnalysisSnapshot).where(*of_project, AnalysisSnapshot.id.in_(old)))
        removed = remove_unused_blobs(ctx, db)
        record_event(
            db,
            organization_id=organization_id,
            actor_user_id=None,
            action="snapshots.pruned",
            target_type="project",
            target_id=project_id,
            project_id=project_id,
            details={"snapshots": len(old), "contents": removed},
        )
        db.commit()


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


# ---------------------------------------------------------------- generate_document


def _explorable_snapshot(db: Session, snapshot_id: uuid.UUID) -> AnalysisSnapshot:
    snapshot = db.get(AnalysisSnapshot, snapshot_id)
    if snapshot is None:
        raise PermanentJobError("snapshot_missing", "The analysis no longer exists.")
    if snapshot.status not in EXPLORABLE:
        raise PermanentJobError("snapshot_not_ready", "The analysis has no results to document.")
    return snapshot


def generate_document(ctx: JobContext) -> None:
    """Build a snapshot's deterministic document from its indexed facts (FR-DOC-1)."""
    snapshot_id = _uuid(ctx.job.payload, "snapshot_id")
    ctx.heartbeat("generating", 10)
    with ctx.session() as db:
        snapshot = _explorable_snapshot(db, snapshot_id)
        job = db.get(Job, ctx.job.id)
        generate_deterministic(db, snapshot, created_by=job.created_by if job else None)
        ctx.succeed(db)


# ---------------------------------------------------------------- ai_explain


def ai_explain(ctx: JobContext) -> None:
    """Explain one module from its evidence pack (ADR-0014). Nothing reaches the provider unless
    AI is still available here and the request fits the budget; only checked, cited statements
    are stored, labeled as AI-generated; usage is recorded as counts."""
    snapshot_id = _uuid(ctx.job.payload, "snapshot_id")
    file_id = _uuid(ctx.job.payload, "file_id")
    settings = ctx.settings
    provider = provider_for(settings)
    requested = ai.requested_model(settings)
    ctx.heartbeat("gathering evidence", 10)
    with ctx.session() as db:
        snapshot = _explorable_snapshot(db, snapshot_id)
        try:
            ai.check_available(db, snapshot.organization_id, settings)
        except ai.ExplanationFailedError as exc:
            raise PermanentJobError(exc.code, exc.message) from exc
        if ai.stored_explanation(db, snapshot, file_id, requested) is not None:
            ctx.succeed(db)
            return
        try:
            pack = build_pack(db, ctx.blobs, snapshot, file_id)
        except NotFoundError as exc:
            raise PermanentJobError("file_missing", "The file is not in this analysis.") from exc
        job = db.get(Job, ctx.job.id)
        created_by = job.created_by if job else None
    request = build_request(pack, max_output_tokens=settings.ai_max_output_tokens)
    try:
        input_tokens = provider.count_tokens(request)
    except ProviderError as exc:
        error = TransientJobError if exc.transient else PermanentJobError
        raise error(exc.code, "The AI provider couldn't count the request.") from exc
    if input_tokens > settings.ai_max_input_tokens:
        raise PermanentJobError(
            "ai_input_too_large", "The module's evidence is larger than the AI input limit."
        )
    with ctx.session() as db:
        snapshot = _explorable_snapshot(db, snapshot_id)
        try:
            reservation = ai.reserve(
                db,
                snapshot,
                settings,
                provider,
                input_tokens=input_tokens,
                user_id=created_by,
                job_id=ctx.job.id,
            )
        except ai.ExplanationFailedError as exc:
            raise PermanentJobError(exc.code, exc.message) from exc

    ctx.heartbeat("asking the model", 30)
    started = time.monotonic()
    try:
        result = ai.call_provider(
            provider,
            request,
            pack,
            keep_alive=lambda: ctx.heartbeat("asking the model", 30),
            interval=settings.job_heartbeat_seconds,
        )
    except ProviderError as exc:
        with ctx.session() as db:
            ai.settle(
                db,
                reservation,
                AiRequestStatus.PROVIDER_ERROR,
                error_code=exc.code,
                latency_ms=ai.elapsed_ms(started),
            )
            db.commit()
        error = TransientJobError if exc.transient else PermanentJobError
        raise error(exc.code, "The AI provider failed.") from exc
    except JobCancelledError:
        with ctx.session() as db:
            ai.settle(db, reservation, AiRequestStatus.PROVIDER_ERROR, error_code="cancelled")
            db.commit()
        raise
    latency = ai.elapsed_ms(started)

    ctx.heartbeat("checking the answer", 80)
    failures = {
        "refused": (AiRequestStatus.REFUSED, "ai_refused", "The model declined to explain it."),
        "truncated": (
            AiRequestStatus.TRUNCATED,
            "ai_truncated",
            "The answer was longer than the output limit.",
        ),
    }
    with ctx.session() as db:
        if result.outcome in failures:
            status, code, message = failures[result.outcome]
            ai.settle(db, reservation, status, result=result, error_code=code, latency_ms=latency)
            db.commit()
            raise PermanentJobError(code, message)
        if result.answer is None:
            ai.settle(
                db,
                reservation,
                AiRequestStatus.REJECTED,
                result=result,
                error_code="ai_invalid_output",
                latency_ms=latency,
            )
            db.commit()
            raise PermanentJobError("ai_invalid_output", "The answer didn't match the format.")
        grounded = validate(result.answer, pack)
        if not grounded.accepted:
            ai.settle(
                db,
                reservation,
                AiRequestStatus.REJECTED,
                result=result,
                error_code="ai_answer_rejected",
                grounded=grounded,
                latency_ms=latency,
            )
            db.commit()
            raise PermanentJobError(
                "ai_answer_rejected", "No statement in the answer was backed by its evidence."
            )
        snapshot = _explorable_snapshot(db, snapshot_id)
        found = db.get(SnapshotFile, file_id)
        if found is None:
            raise PermanentJobError("file_missing", "The file is not in this analysis.")
        ai.store_explanation(
            db,
            snapshot,
            found,
            ai.explanation_content(pack, grounded, result, requested),
            model=requested,
            created_by=created_by,
        )
        ai.settle(
            db,
            reservation,
            AiRequestStatus.SUCCEEDED,
            result=result,
            grounded=grounded,
            latency_ms=latency,
        )
        logger.info(
            "ai_explanation_stored",
            extra={
                "claims_accepted": len(grounded.accepted),
                "claims_rejected": len(grounded.rejected),
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
            },
        )
        ctx.succeed(db)


# ---------------------------------------------------------------- github_import


def _pull_number(payload: dict[str, object]) -> int | None:
    value = payload.get("pull_number")
    if value is None:
        return None
    if not isinstance(value, int) or value < 1:
        raise PermanentJobError("payload_invalid", "The job's payload is invalid.")
    return value


def _github_failure(exc: GitHubError, message: str) -> PermanentJobError:
    error = TransientJobError if exc.transient else PermanentJobError
    return error(exc.code, message)


def github_import(ctx: JobContext) -> None:
    """Import one commit of a connected repository: the default branch's head, or a pull
    request's head with its metadata and changed files. The archive is fetched through the API
    and then analyzed by the ordinary analysis job; nothing from the repository is run."""
    connection_id = _uuid(ctx.job.payload, "connection_id")
    pull_number = _pull_number(ctx.job.payload)
    settings = ctx.settings
    if settings.github_unavailable_reason is not None:
        raise PermanentJobError("github_not_configured", "No GitHub App is configured.")
    with ctx.session() as db:
        connection = db.get(GitHubConnection, connection_id)
        if connection is None:
            raise PermanentJobError("github_not_connected", "The repository was disconnected.")
        installation = db.get(GitHubInstallation, connection.installation_ref)
        if installation is None or installation.status != InstallationStatus.ACTIVE.value:
            raise PermanentJobError(
                "github_installation_inactive", "The GitHub App was suspended or uninstalled."
            )
        if pull_number is None:
            connection.last_sync_status = SyncStatus.SYNCING.value
        github_installation, repository_id = installation.installation_id, connection.repository_id
        job = db.get(Job, ctx.job.id)
        created_by = job.created_by if job else None
        db.commit()

    ctx.heartbeat("contacting github", 5)
    app = GitHubApp(settings)
    try:
        try:
            token = app.installation_token(github_installation)
            repository = app.repository(token, repository_id)
            pull = files = None
            truncated = False
            if pull_number is not None:
                pull = app.pull_request(token, repository.full_name, pull_number)
                files, truncated = app.pull_request_files(token, repository.full_name, pull_number)
                commit = pull.head_sha
            else:
                commit = app.branch_head(token, repository.full_name, repository.default_branch)
        except GitHubError as exc:
            raise _github_failure(exc, "GitHub refused or failed the request.") from exc

        with ctx.session() as db:
            connection = db.get(GitHubConnection, connection_id)
            if connection is None:
                raise PermanentJobError("github_not_connected", "The repository was disconnected.")
            connection.full_name = repository.full_name  # follows renames and transfers
            connection.default_branch = repository.default_branch
            connection.private = repository.private
            pull_row = (
                sync.upsert_pull_request(db, connection, pull, files=files, truncated=truncated)
                if pull is not None
                else None
            )
            if pull_row is None and sync.latest_import_of(db, connection, commit):
                connection.last_sync_status = SyncStatus.SUCCEEDED.value
                connection.last_synced_sha = commit
                connection.last_synced_at = datetime.now(UTC)
                ctx.succeed(db)  # already imported: nothing new to analyze
                return
            db.commit()

        ctx.heartbeat("downloading", 20)
        limits = dataclasses.replace(archive_limits(settings), strip_single_root=1)
        with scratch_directory(settings.work_root.resolve(), "github-") as workdir:
            archive = workdir / "archive.zip"
            try:
                size = app.download_archive(
                    token, repository.full_name, commit, archive, settings.upload_max_bytes
                )
            except GitHubError as exc:
                raise _github_failure(
                    exc, "The repository archive couldn't be downloaded."
                ) from exc
            digest = hashlib.sha256()
            with archive.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            try:
                summary = prevalidate(archive, limits)
            except ArchiveRejectedError as exc:
                raise PermanentJobError(exc.code.value, exc.message) from exc
            ctx.heartbeat("storing", 60)
            with ctx.session() as db:
                connection = db.get(GitHubConnection, connection_id)
                if connection is None:
                    raise PermanentJobError(
                        "github_not_connected", "The repository was disconnected."
                    )
                try:
                    stored = sync.store_import(
                        db,
                        ctx.blobs,
                        settings,
                        connection,
                        archive=archive,
                        size_bytes=size,
                        sha256=digest.hexdigest(),
                        entries=summary.entries,
                        commit_sha=commit,
                        created_by=created_by,
                    )
                except OSError as exc:
                    raise TransientJobError(
                        "storage_unavailable", "File storage was unavailable."
                    ) from exc
                if pull is not None:
                    row = sync.upsert_pull_request(db, connection, pull)
                    row.snapshot_id = stored.snapshot.id
                    row.status = PullRequestStatus.IMPORTED.value
                else:
                    connection.last_sync_status = SyncStatus.SUCCEEDED.value
                    connection.last_sync_error = None
                    connection.last_synced_sha = commit
                    connection.last_synced_at = datetime.now(UTC)
                ctx.succeed(db)
    finally:
        app.close()


def settle_github_failure(ctx: JobContext, db: Session, code: str | None, outcome: Outcome) -> None:
    """Show the failure where people look: on the connection or the pull request."""
    try:
        connection_id = _uuid(ctx.job.payload, "connection_id")
        pull_number = _pull_number(ctx.job.payload)
    except PermanentJobError:
        return
    connection = db.get(GitHubConnection, connection_id)
    if connection is None:
        return
    if pull_number is None:
        connection.last_sync_status = SyncStatus.FAILED.value
        connection.last_sync_error = (code or "failed")[:64]
        return
    row = db.scalar(
        select(GitHubPullRequest).where(
            GitHubPullRequest.organization_id == connection.organization_id,
            GitHubPullRequest.connection_id == connection.id,
            GitHubPullRequest.number == pull_number,
        )
    )
    if row is not None:
        row.status = PullRequestStatus.FAILED.value
        row.error_code = (code or "failed")[:64]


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
        # Uploads, snapshots, their rows and the project's jobs go with it (ON DELETE CASCADE).
        db.execute(
            delete(Project).where(
                Project.id == project_id, Project.organization_id == ctx.job.organization_id
            )
        )
        removed = remove_unused_blobs(ctx, db)
        record_event(
            db,
            organization_id=ctx.job.organization_id,
            actor_user_id=None,
            action="project.purged",
            target_type="project",
            target_id=project_id,
            project_id=project_id,
            details={"archives": len(keys), "contents": removed},
        )
        ctx.succeed(db)


def remove_unused_blobs(ctx: JobContext, db: Session) -> int:
    """Delete the workspace's stored contents that no remaining snapshot uses: files first, then
    rows, under the workspace's blob lock so a concurrent analysis can't reuse one midway."""
    organization_id = ctx.job.organization_id
    lock_workspace_blobs(db, organization_id)
    in_use = exists().where(
        SnapshotFile.organization_id == Blob.organization_id,
        SnapshotFile.content_sha256 == Blob.sha256,
        SnapshotFile.has_content,
    )
    unused = db.execute(
        select(Blob.sha256, Blob.storage_key).where(
            Blob.organization_id == organization_id, ~in_use
        )
    ).all()
    try:
        for row in unused:
            ctx.blobs.delete(row.storage_key)
    except OSError as exc:
        raise TransientJobError("storage_unavailable", "File storage was unavailable.") from exc
    digests = [row.sha256 for row in unused]
    for start in range(0, len(digests), 5000):
        db.execute(
            delete(Blob).where(
                Blob.organization_id == organization_id,
                Blob.sha256.in_(digests[start : start + 5000]),
            )
        )
    return len(digests)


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
    JobKind.GENERATE_DOCUMENT: Handler(generate_document),
    JobKind.AI_EXPLAIN: Handler(ai_explain),
    JobKind.GITHUB_IMPORT: Handler(github_import, settle_github_failure),
}
