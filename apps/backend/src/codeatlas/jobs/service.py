"""Jobs as the API exposes them (PRD FR-JOB-1, FR-JOB-4, FR-JOB-5): read, cancel, retry.

A queued job is cancelled at once; a running one gets a cancellation request that its worker sees
at the next heartbeat. Only failed analyses can be retried, and not when the archive was refused
(the same bytes would fail the same way) or has already been deleted.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.clock import utcnow
from codeatlas.core.config import Settings
from codeatlas.core.errors import JobNotCancellableError, JobNotRetryableError, NotFoundError
from codeatlas.ingestion.models import SourceUpload, UploadStatus
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotStatus
from codeatlas.snapshots.service import (
    ARCHIVE_REJECTIONS,
    AnalysisTarget,
    Outcome,
    settle_analysis,
)
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess

# Failures a new run can't fix: the archive or its records are gone.
GONE = frozenset({"archive_missing", "archive_expired", "upload_missing", "payload_invalid"})


def get_job(db: Session, access: WorkspaceAccess, job_id: uuid.UUID) -> Job:
    access.require(Permission.PROJECTS_READ)
    job = db.scalar(
        select(Job).where(Job.id == job_id, Job.organization_id == access.organization.id)
    )
    if job is None:
        raise NotFoundError("Job not found.")
    return job


def _audit(db: Session, access: WorkspaceAccess, job: Job, action: str) -> None:
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action=action,
        target_type="job",
        target_id=job.id,
        project_id=job.project_id,
        details={"kind": job.kind},
    )


def cancel_job(
    db: Session, access: WorkspaceAccess, job_id: uuid.UUID, *, settings: Settings
) -> Job:
    access.require(Permission.PROJECTS_WRITE)
    job = get_job(db, access, job_id)
    if job.status == JobStatus.QUEUED.value:
        job.status = JobStatus.CANCELLED.value
        job.progress_stage = "cancelled"
        job.finished_at = utcnow()
        if job.kind == JobKind.ANALYZE_UPLOAD.value:
            settle_analysis(
                db,
                AnalysisTarget.from_payload(job.payload),
                outcome=Outcome.CANCELLED,
                settings=settings,
                actor_user_id=access.user_id,
            )
    elif job.status == JobStatus.RUNNING.value:
        job.cancel_requested_at = job.cancel_requested_at or utcnow()
    else:
        raise JobNotCancellableError
    _audit(db, access, job, "job.cancel_requested")
    db.commit()
    return job


def retry_job(db: Session, access: WorkspaceAccess, job_id: uuid.UUID) -> Job:
    access.require(Permission.PROJECTS_WRITE)
    job = get_job(db, access, job_id)
    if job.status != JobStatus.FAILED.value or job.kind != JobKind.ANALYZE_UPLOAD.value:
        raise JobNotRetryableError
    if job.error_code in ARCHIVE_REJECTIONS:
        raise JobNotRetryableError("The archive was refused; upload a corrected one instead.")
    if job.error_code in GONE:
        raise JobNotRetryableError("The archive has been deleted; upload it again.")
    target = AnalysisTarget.from_payload(job.payload)
    upload = db.get(SourceUpload, target.upload_id)
    snapshot = db.get(AnalysisSnapshot, target.snapshot_id)
    if upload is None or snapshot is None or upload.status == UploadStatus.EXPIRED.value:
        raise JobNotRetryableError("The archive has been deleted; upload it again.")
    # A new run: progress starts over, attempts are counted afresh.
    job.status = JobStatus.QUEUED.value
    job.attempts = 0
    job.run_after = utcnow()
    job.progress_stage = JobStatus.QUEUED.value
    job.progress_percent = 0
    job.error_code = job.error_message = None
    job.started_at = job.finished_at = job.cancel_requested_at = None
    snapshot.status = SnapshotStatus.PENDING.value
    snapshot.error_code = None
    snapshot.finished_at = None
    _audit(db, access, job, "job.retried")
    db.commit()
    return job
