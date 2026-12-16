"""The GitHub integration as the worker runs it (Milestone 9).

Imports turn one commit of a connected repository into an upload and a pending snapshot, then
queue the ordinary analysis job: the same checks, sandbox and limits as a ZIP upload. Webhook
deliveries are processed like the email outbox: one at a time, each in its own transactions.
To route a delivery the worker sets ``app.github_installation_id`` and may then read only the
installations and connections of that installation (migration 0006); every change it makes
happens inside one workspace's context.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.github.client import ChangedFile, PullRequest
from codeatlas.github.models import (
    DeliveryStatus,
    GitHubConnection,
    GitHubInstallation,
    GitHubPullRequest,
    GitHubWebhookDelivery,
    InstallationStatus,
    PullRequestStatus,
    SyncStatus,
)
from codeatlas.ingestion.models import SourceUpload
from codeatlas.jobs import queue
from codeatlas.jobs.models import JobKind
from codeatlas.snapshots.models import AnalysisSnapshot
from codeatlas.snapshots.service import AnalysisTarget
from codeatlas.storage.blobs import BlobStore, upload_key

logger = logging.getLogger(__name__)

DELIVERY_KEEP = timedelta(days=7)
MAX_DELIVERY_ATTEMPTS = 5
GITHUB_JOB_MAX_ATTEMPTS = 3


# ---------------------------------------------------------------- imports


def changed_files_json(files: list[ChangedFile]) -> list[dict[str, Any]]:
    return [
        {"path": item.path, "status": item.status, "previous_path": item.previous_path}
        for item in files
    ]


def upsert_pull_request(
    db: Session,
    connection: GitHubConnection,
    pull: PullRequest,
    *,
    files: list[ChangedFile] | None = None,
    truncated: bool = False,
) -> GitHubPullRequest:
    row = db.scalar(
        select(GitHubPullRequest).where(
            GitHubPullRequest.organization_id == connection.organization_id,
            GitHubPullRequest.connection_id == connection.id,
            GitHubPullRequest.number == pull.number,
        )
    )
    if row is None:
        row = GitHubPullRequest(
            organization_id=connection.organization_id,
            connection_id=connection.id,
            number=pull.number,
        )
        db.add(row)
    new_head = row.head_sha != pull.head_sha if row.head_sha else True
    row.title = pull.title
    row.author_login = pull.author_login
    row.state = pull.state
    row.base_ref = pull.base_ref
    row.head_ref = pull.head_ref
    row.head_sha = pull.head_sha
    row.updated_at = datetime.now(UTC)
    if files is not None:
        row.changed_files = changed_files_json(files)
        row.changed_files_total = len(files) + (1 if truncated else 0)
    if new_head:  # a new head commit needs a new analysis
        row.status = PullRequestStatus.QUEUED.value
        row.snapshot_id = None
        row.error_code = None
    db.flush()
    return row


@dataclass(frozen=True, slots=True)
class StoredImport:
    upload: SourceUpload
    snapshot: AnalysisSnapshot


def store_import(
    db: Session,
    blobs: BlobStore,
    settings: Settings,
    connection: GitHubConnection,
    *,
    archive: Path,
    size_bytes: int,
    sha256: str,
    entries: int,
    commit_sha: str,
    created_by: uuid.UUID | None,
) -> StoredImport:
    """Store the archive, record the upload and a pending snapshot, and queue its analysis, in
    the caller's transaction. The blob is removed again if the transaction fails."""
    upload_id = uuid.uuid7()
    key = upload_key(connection.organization_id, upload_id)
    blobs.put_file(key, archive)
    try:
        upload = SourceUpload(
            id=upload_id,
            organization_id=connection.organization_id,
            project_id=connection.project_id,
            uploaded_by=created_by,
            original_filename=f"{connection.full_name}@{commit_sha[:12]}.zip"[:255],
            size_bytes=size_bytes,
            sha256=sha256,
            storage_key=key,
            entry_count=entries,
            origin="github",
            commit_sha=commit_sha,
        )
        snapshot = AnalysisSnapshot(
            organization_id=connection.organization_id,
            project_id=connection.project_id,
            upload_id=upload_id,
        )
        db.add_all([upload, snapshot])
        db.flush()
        queue.enqueue(
            db,
            organization_id=connection.organization_id,
            project_id=connection.project_id,
            kind=JobKind.ANALYZE_UPLOAD,
            payload=AnalysisTarget(upload_id=upload_id, snapshot_id=snapshot.id).payload(),
            max_attempts=settings.job_max_attempts,
            created_by=created_by,
            idempotency_key=f"upload:{upload_id}",
        )
        record_event(
            db,
            organization_id=connection.organization_id,
            actor_user_id=created_by,
            action="github.commit_imported",
            target_type="upload",
            target_id=upload_id,
            project_id=connection.project_id,
            details={"repository_id": connection.repository_id, "commit": commit_sha},
        )
    except BaseException:
        blobs.delete(key)
        raise
    return StoredImport(upload, snapshot)


def latest_import_of(db: Session, connection: GitHubConnection, commit_sha: str) -> bool:
    """Whether this commit was already imported for the project (nothing new to analyze)."""
    return (
        db.scalar(
            select(SourceUpload.id)
            .where(
                SourceUpload.organization_id == connection.organization_id,
                SourceUpload.project_id == connection.project_id,
                SourceUpload.origin == "github",
                SourceUpload.commit_sha == commit_sha,
            )
            .limit(1)
        )
        is not None
    )


# ---------------------------------------------------------------- webhook deliveries


@dataclass(slots=True)
class DeliveryRun:
    processed: int = 0
    ignored: int = 0
    failed: int = 0
    queued_jobs: int = 0
    notes: list[str] = field(default_factory=list)


def _enqueue(
    db: Session, connection: GitHubConnection, key: str, pull_number: int | None = None
) -> bool:
    payload: dict[str, Any] = {"connection_id": str(connection.id)}
    if pull_number is not None:
        payload["pull_number"] = pull_number
    try:
        with db.begin_nested():
            queue.enqueue(
                db,
                organization_id=connection.organization_id,
                project_id=connection.project_id,
                kind=JobKind.GITHUB_IMPORT,
                payload=payload,
                max_attempts=GITHUB_JOB_MAX_ATTEMPTS,
                idempotency_key=key[:255],
            )
    except IntegrityError:
        return False  # the same event was already queued
    return True


def _targets(
    session_factory: sessionmaker[Session], installation_id: int
) -> tuple[list[tuple[uuid.UUID, uuid.UUID]], list[tuple[uuid.UUID, uuid.UUID, int]]]:
    """Installations and connections of this GitHub installation, across workspaces: the only
    cross-workspace read the worker can make, and only with this installation ID set."""
    with session_factory() as db:
        set_rls_context(db, RlsContext(github_installation_id=installation_id))
        installations = [
            (row.organization_id, row.id)
            for row in db.execute(
                select(GitHubInstallation.organization_id, GitHubInstallation.id).where(
                    GitHubInstallation.installation_id == installation_id
                )
            )
        ]
        connections = [
            (row.organization_id, row.id, row.repository_id)
            for row in db.execute(
                select(
                    GitHubConnection.organization_id,
                    GitHubConnection.id,
                    GitHubConnection.repository_id,
                ).where(GitHubConnection.github_installation_id == installation_id)
            )
        ]
    return installations, connections


def _apply(
    session_factory: sessionmaker[Session],
    event: str,
    installation_id: int,
    summary: dict[str, Any],
) -> int:
    """Act on one delivery in each workspace it concerns; return the jobs queued."""
    installations, connections = _targets(session_factory, installation_id)
    action = summary.get("action", "")
    queued = 0
    if event == "installation" and action in ("deleted", "suspend", "unsuspend"):
        status = {
            "deleted": InstallationStatus.DELETED,
            "suspend": InstallationStatus.SUSPENDED,
            "unsuspend": InstallationStatus.ACTIVE,
        }[action]
        for organization_id, row_id in installations:
            with session_factory() as db:
                set_rls_context(db, RlsContext(org_id=organization_id))
                row = db.get(GitHubInstallation, row_id)
                if row is not None:
                    row.status = status.value
                    row.updated_at = datetime.now(UTC)
                    record_event(
                        db,
                        organization_id=organization_id,
                        actor_user_id=None,
                        action=f"github.installation_{status.value}",
                        target_type="workspace",
                        target_id=organization_id,
                        details={"installation_id": installation_id},
                    )
                db.commit()
        return 0
    repository_id = summary.get("repository_id")
    removed = set(summary.get("removed") or [])
    for organization_id, connection_id, connection_repository in connections:
        if event == "installation_repositories":
            if connection_repository not in removed:
                continue
        elif connection_repository != repository_id:
            continue
        with session_factory() as db:
            set_rls_context(db, RlsContext(org_id=organization_id))
            connection = db.get(GitHubConnection, connection_id)
            if connection is None:
                continue
            if event == "installation_repositories":
                connection.last_sync_status = SyncStatus.FAILED.value
                connection.last_sync_error = "github_repository_removed"
            elif event == "push":
                if (
                    connection.sync_default_branch
                    and summary.get("ref") == f"refs/heads/{connection.default_branch}"
                ):
                    after = str(summary["after"])
                    if _enqueue(db, connection, f"github:{connection.id}:{after}"):
                        connection.last_sync_status = SyncStatus.QUEUED.value
                        queued += 1
            elif event == "pull_request" and connection.analyze_pull_requests:
                data = summary["pull_request"]
                pull = PullRequest(
                    number=int(data["number"]),
                    title=str(data["title"]),
                    author_login=str(data["author_login"]),
                    state=str(data["state"]),
                    base_ref=str(data["base_ref"]),
                    head_ref=str(data["head_ref"]),
                    head_sha=str(data["head_sha"]),
                )
                upsert_pull_request(db, connection, pull)
                if pull.state == "open" and action in ("opened", "reopened", "synchronize"):
                    key = f"github-pr:{connection.id}:{pull.number}:{pull.head_sha}"
                    if _enqueue(db, connection, key, pull.number):
                        queued += 1
            db.commit()
    return queued


def process_deliveries(session_factory: sessionmaker[Session], *, limit: int = 20) -> DeliveryRun:
    """Handle up to ``limit`` pending deliveries, oldest first, and forget old ones."""
    run = DeliveryRun()
    for _ in range(limit):
        with session_factory() as db:
            delivery = db.scalar(
                select(GitHubWebhookDelivery)
                .where(GitHubWebhookDelivery.status == DeliveryStatus.PENDING.value)
                .order_by(GitHubWebhookDelivery.received_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if delivery is None:
                break
            delivery.attempts += 1
            delivery_id, event = delivery.delivery_id, delivery.event
            installation_id, summary = delivery.installation_id, dict(delivery.summary)
            attempts = delivery.attempts
            db.commit()
        outcome = DeliveryStatus.PROCESSED
        try:
            if installation_id is None or event == "ping":
                outcome = DeliveryStatus.IGNORED
            else:
                run.queued_jobs += _apply(session_factory, event, installation_id, summary)
        except Exception:
            logger.exception("github delivery failed", extra={"delivery_id": delivery_id})
            outcome = (
                DeliveryStatus.FAILED
                if attempts >= MAX_DELIVERY_ATTEMPTS
                else DeliveryStatus.PENDING
            )
        with session_factory() as db:
            db.execute(
                text(
                    "UPDATE github_webhook_deliveries SET status = :status,"
                    " processed_at = CASE WHEN :status = 'pending' THEN NULL ELSE now() END"
                    " WHERE delivery_id = :id"
                ),
                {"status": outcome.value, "id": delivery_id},
            )
            db.commit()
        if outcome is DeliveryStatus.PROCESSED:
            run.processed += 1
        elif outcome is DeliveryStatus.IGNORED:
            run.ignored += 1
        elif outcome is DeliveryStatus.FAILED:
            run.failed += 1
        if outcome is DeliveryStatus.PENDING:
            break  # retry on a later round
    with session_factory() as db:
        db.execute(
            delete(GitHubWebhookDelivery).where(
                GitHubWebhookDelivery.status != DeliveryStatus.PENDING.value,
                GitHubWebhookDelivery.received_at < datetime.now(UTC) - DELIVERY_KEEP,
            )
        )
        db.commit()
    return run
