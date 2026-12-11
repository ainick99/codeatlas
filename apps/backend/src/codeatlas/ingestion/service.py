"""Accepting uploads (PRD FR-ING-1 to FR-ING-5; ADR-0010 first line).

The API has already streamed the body into a scratch file under the size limit and hashed it.
Here the archive gets the cheap first-line checks, is stored under a key built from IDs, and its
upload record, pending snapshot, analysis job and audit event are committed in one transaction:
an accepted upload can't lose its job. Rejected archives are never stored; they leave an audit
event with the rule they broke.
"""

import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.core.errors import (
    IdempotencyKeyReusedError,
    StorageUnavailableError,
    UploadRejectedError,
)
from codeatlas.ingestion.models import SourceUpload
from codeatlas.jobs.models import Job, JobKind
from codeatlas.jobs.queue import enqueue
from codeatlas.projects.models import Project
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotStatus
from codeatlas.snapshots.service import AnalysisTarget
from codeatlas.storage.blobs import BlobStore, upload_key
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess
from codeatlas_analysis import __version__ as analyzer_version
from codeatlas_analysis.archive import ArchiveLimits, ArchiveRejectedError, prevalidate

DEFAULT_FILENAME = "upload.zip"


@dataclass(frozen=True, slots=True)
class AcceptedUpload:
    upload: SourceUpload
    job: Job
    snapshot: AnalysisSnapshot
    identical_snapshot_id: uuid.UUID | None  # an earlier analysis of the same content (FR-ING-5)
    replayed: bool  # answered from an earlier request with the same Idempotency-Key


def archive_limits(settings: Settings) -> ArchiveLimits:
    return ArchiveLimits(
        max_entries=settings.archive_max_entries,
        max_directory_bytes=settings.archive_max_directory_bytes,
        max_total_bytes=settings.archive_max_uncompressed_bytes,
        max_entry_bytes=settings.archive_max_entry_bytes,
        max_ratio=settings.archive_max_ratio,
    )


def clean_filename(raw: str | None) -> str:
    """A display name only, never used to build a path: last segment, no control characters."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if not unicodedata.category(char).startswith("C"))
    return name.strip()[:255] or DEFAULT_FILENAME


def _analysis_records(db: Session, upload: SourceUpload) -> tuple[Job, AnalysisSnapshot]:
    job = db.scalar(
        select(Job).where(
            Job.organization_id == upload.organization_id,
            Job.kind == JobKind.ANALYZE_UPLOAD.value,
            Job.idempotency_key == f"upload:{upload.id}",
        )
    )
    snapshot = db.scalar(
        select(AnalysisSnapshot)
        .where(
            AnalysisSnapshot.organization_id == upload.organization_id,
            AnalysisSnapshot.upload_id == upload.id,
        )
        .order_by(AnalysisSnapshot.created_at.desc())
    )
    if job is None or snapshot is None:  # pragma: no cover - created together in one transaction
        msg = "upload without its analysis records"
        raise RuntimeError(msg)
    return job, snapshot


def identical_snapshot(
    db: Session, upload: SourceUpload, *, excluding: uuid.UUID
) -> uuid.UUID | None:
    """A ready snapshot of the same project, made from the same bytes by this analyzer version."""
    return db.scalar(
        select(AnalysisSnapshot.id)
        .join(
            SourceUpload,
            (SourceUpload.organization_id == AnalysisSnapshot.organization_id)
            & (SourceUpload.id == AnalysisSnapshot.upload_id),
        )
        .where(
            AnalysisSnapshot.organization_id == upload.organization_id,
            AnalysisSnapshot.project_id == upload.project_id,
            AnalysisSnapshot.status == SnapshotStatus.READY.value,
            AnalysisSnapshot.analyzer_version == analyzer_version,
            AnalysisSnapshot.id != excluding,
            SourceUpload.sha256 == upload.sha256,
        )
        .order_by(AnalysisSnapshot.created_at.desc())
        .limit(1)
    )


def _replay(
    db: Session, existing: SourceUpload, *, project: Project, sha256: str
) -> AcceptedUpload:
    """Same key, same request: the original answer. Same key, different upload: refused."""
    if existing.project_id != project.id or existing.sha256 != sha256:
        raise IdempotencyKeyReusedError
    job, snapshot = _analysis_records(db, existing)
    return AcceptedUpload(
        upload=existing,
        job=job,
        snapshot=snapshot,
        identical_snapshot_id=identical_snapshot(db, existing, excluding=snapshot.id),
        replayed=True,
    )


def _find_by_key(db: Session, organization_id: uuid.UUID, key: str) -> SourceUpload | None:
    return db.scalar(
        select(SourceUpload).where(
            SourceUpload.organization_id == organization_id,
            SourceUpload.idempotency_key == key,
        )
    )


def accept_upload(
    db: Session,
    access: WorkspaceAccess,
    project: Project,
    *,
    archive: Path,
    size_bytes: int,
    sha256: str,
    filename: str | None,
    idempotency_key: str | None,
    settings: Settings,
    blobs: BlobStore,
) -> AcceptedUpload:
    access.require(Permission.PROJECTS_WRITE)
    organization_id = access.organization.id
    if idempotency_key is not None:
        existing = _find_by_key(db, organization_id, idempotency_key)
        if existing is not None:
            return _replay(db, existing, project=project, sha256=sha256)

    try:
        summary = prevalidate(archive, archive_limits(settings))
    except ArchiveRejectedError as exc:
        record_event(
            db,
            organization_id=organization_id,
            actor_user_id=access.user_id,
            action="upload.rejected",
            target_type="project",
            target_id=project.id,
            project_id=project.id,
            details={"code": exc.code.value, "size_bytes": size_bytes},
        )
        db.commit()
        raise UploadRejectedError(exc.code.value, exc.message) from exc

    upload_id = uuid.uuid7()
    key = upload_key(organization_id, upload_id)
    try:  # stored before the transaction commits, so the job always finds its archive
        blobs.put_file(key, archive)
    except OSError as exc:
        raise StorageUnavailableError from exc
    try:
        upload = SourceUpload(
            id=upload_id,
            organization_id=organization_id,
            project_id=project.id,
            uploaded_by=access.user_id,
            original_filename=clean_filename(filename),
            size_bytes=size_bytes,
            sha256=sha256,
            storage_key=key,
            entry_count=summary.entries,
            idempotency_key=idempotency_key,
        )
        snapshot = AnalysisSnapshot(
            organization_id=organization_id, project_id=project.id, upload_id=upload_id
        )
        db.add_all([upload, snapshot])
        db.flush()
        job = enqueue(
            db,
            organization_id=organization_id,
            project_id=project.id,
            kind=JobKind.ANALYZE_UPLOAD,
            payload=AnalysisTarget(upload_id=upload_id, snapshot_id=snapshot.id).payload(),
            max_attempts=settings.job_max_attempts,
            created_by=access.user_id,
            idempotency_key=f"upload:{upload_id}",
        )
        record_event(
            db,
            organization_id=organization_id,
            actor_user_id=access.user_id,
            action="upload.accepted",
            target_type="upload",
            target_id=upload_id,
            project_id=project.id,
            details={"size_bytes": size_bytes, "entries": summary.entries},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        blobs.delete(key)
        # A concurrent request with the same Idempotency-Key won the race: answer as it did.
        winner = _find_by_key(db, organization_id, idempotency_key) if idempotency_key else None
        if winner is None:
            raise
        return _replay(db, winner, project=project, sha256=sha256)
    except BaseException:
        db.rollback()
        blobs.delete(key)
        raise
    return AcceptedUpload(
        upload=upload,
        job=job,
        snapshot=snapshot,
        identical_snapshot_id=identical_snapshot(db, upload, excluding=snapshot.id),
        replayed=False,
    )


def list_uploads(db: Session, access: WorkspaceAccess, project: Project) -> list[SourceUpload]:
    access.require(Permission.PROJECTS_READ)
    return list(
        db.scalars(
            select(SourceUpload)
            .where(
                SourceUpload.organization_id == access.organization.id,
                SourceUpload.project_id == project.id,
            )
            .order_by(SourceUpload.created_at.desc(), SourceUpload.id.desc())
            .limit(100)
        )
    )
