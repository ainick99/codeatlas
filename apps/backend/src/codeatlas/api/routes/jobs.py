"""Job status, cancellation and retry (PRD FR-JOB-1, FR-JOB-4, FR-JOB-5). Scoped by the Workspace
dependency like every workspace route."""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from codeatlas.api.deps import (
    AppSettings,
    DbSession,
    Identity,
    Meta,
    Workspace,
    enforce_hourly_limit,
)
from codeatlas.api.errors import error_responses
from codeatlas.jobs import service
from codeatlas.jobs.models import Job


def _payload_id(payload: dict[str, Any], key: str) -> UUID | None:
    try:
        return UUID(str(payload[key]))
    except KeyError, ValueError:
        return None


class JobOut(BaseModel):
    id: UUID
    kind: str
    status: str = Field(description="queued, running, succeeded, failed or cancelled.")
    progress_stage: str
    progress_percent: int = Field(description="Only moves forward within a run.")
    attempts: int
    max_attempts: int
    error_code: str | None
    error_message: str | None
    project_id: UUID | None
    upload_id: UUID | None
    snapshot_id: UUID | None
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, job: Job) -> JobOut:
        return cls(
            id=job.id,
            kind=job.kind,
            status=job.status,
            progress_stage=job.progress_stage,
            progress_percent=job.progress_percent,
            attempts=job.attempts,
            max_attempts=job.max_attempts,
            error_code=job.error_code,
            error_message=job.error_message,
            project_id=job.project_id,
            upload_id=_payload_id(job.payload, "upload_id"),
            snapshot_id=_payload_id(job.payload, "snapshot_id"),
            cancel_requested=job.cancel_requested_at is not None,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


RETRIES_PER_USER_PER_HOUR = 20  # each may run an analysis for as long as an upload does

router = APIRouter(prefix="/api/v1/orgs/{workspace_id}", tags=["jobs"])


@router.get("/jobs/{job_id}", responses=error_responses(401, 404))
def get_job(job_id: UUID, access: Workspace, db: DbSession) -> JobOut:
    return JobOut.of(service.get_job(db, access, job_id))


@router.post("/jobs/{job_id}/cancel", responses=error_responses(401, 403, 404, 409))
def cancel_job(job_id: UUID, access: Workspace, db: DbSession, settings: AppSettings) -> JobOut:
    return JobOut.of(service.cancel_job(db, access, job_id, settings=settings))


@router.post("/jobs/{job_id}/retry", responses=error_responses(401, 403, 404, 409, 429))
def retry_job(
    job_id: UUID, access: Workspace, db: DbSession, identity: Identity, meta: Meta
) -> JobOut:
    enforce_hourly_limit(identity, meta, access.user_id, "retry:user", RETRIES_PER_USER_PER_HOUR)
    return JobOut.of(service.retry_job(db, access, job_id))
