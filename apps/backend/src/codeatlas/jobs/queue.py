"""The PostgreSQL job queue (ADR-0007; SYSTEM_DESIGN §7).

- Enqueueing happens inside the caller's transaction, so a job commits with its cause or not at
  all (PRD FR-ING-4).
- Claiming takes the oldest runnable job with ``FOR UPDATE SKIP LOCKED``, skipping workspaces
  already at their concurrency limit, and grants a lease the worker extends with heartbeats.
- Every transition out of ``running`` names the worker holding the lease, so a worker that lost
  its lease can never overwrite what another worker or the reaper did.
- Database time is used everywhere: worker clocks don't matter.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from codeatlas.jobs.models import Job, JobKind, JobStatus

# Transient failures wait 30 s, 2 min, then 8 min (with jitter) before the next attempt.
BACKOFF_SECONDS = (30, 120, 480)
JITTER = 0.2


class LeaseLostError(Exception):
    """The job is no longer ours: its lease expired, or it was finished or re-claimed."""


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID | None
    kind: JobKind
    payload: dict[str, Any]
    attempts: int
    max_attempts: int

    @property
    def attempts_left(self) -> bool:
        return self.attempts < self.max_attempts


@dataclass(frozen=True, slots=True)
class Heartbeat:
    cancel_requested: bool


def backoff_seconds(attempts: int) -> float:
    base = BACKOFF_SECONDS[min(max(attempts, 1), len(BACKOFF_SECONDS)) - 1]
    return base * random.uniform(1 - JITTER, 1 + JITTER)  # noqa: S311 - jitter, not security


# ---------------------------------------------------------------- inside a caller's transaction


def enqueue(
    db: Session,
    *,
    organization_id: uuid.UUID,
    kind: JobKind,
    payload: dict[str, Any],
    max_attempts: int,
    project_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    run_after: datetime | None = None,
) -> Job:
    job = Job(
        organization_id=organization_id,
        project_id=project_id,
        kind=kind.value,
        payload=payload,
        max_attempts=max_attempts,
        created_by=created_by,
        idempotency_key=idempotency_key,
    )
    if run_after is not None:
        job.run_after = run_after
    db.add(job)
    db.flush()
    return job


# ---------------------------------------------------------------- worker side, own transactions

_CLAIM = text(
    """
    UPDATE jobs
    SET status = 'running',
        attempts = attempts + 1,
        locked_by = :worker,
        lease_expires_at = now() + make_interval(secs => :lease),
        heartbeat_at = now(),
        started_at = coalesce(started_at, now()),
        progress_stage = 'starting'
    WHERE id = (
        SELECT candidate.id
        FROM jobs AS candidate
        WHERE candidate.status = 'queued'
          AND candidate.run_after <= now()
          AND (
              SELECT count(*) FROM jobs AS busy
              WHERE busy.organization_id = candidate.organization_id
                AND busy.status = 'running'
          ) < :per_workspace
        ORDER BY candidate.priority DESC, candidate.run_after, candidate.id
        LIMIT 1
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id, organization_id, project_id, kind, payload, attempts, max_attempts
    """
)

_HEARTBEAT = text(
    """
    UPDATE jobs
    SET lease_expires_at = now() + make_interval(secs => :lease),
        heartbeat_at = now(),
        progress_stage = :stage,
        progress_percent = greatest(progress_percent, :percent)
    WHERE id = :id AND status = 'running' AND locked_by = :worker
    RETURNING cancel_requested_at IS NOT NULL AS cancel_requested
    """
)

_FINISH = text(
    """
    UPDATE jobs
    SET status = :status,
        finished_at = now(),
        progress_stage = :stage,
        progress_percent = CASE WHEN :status = 'succeeded' THEN 100 ELSE progress_percent END,
        error_code = :code,
        error_message = :message,
        locked_by = NULL,
        lease_expires_at = NULL
    WHERE id = :id AND status = 'running' AND locked_by = :worker
    """
)

_RETRY_LATER = text(
    """
    UPDATE jobs
    SET status = 'queued',
        run_after = now() + make_interval(secs => :delay),
        progress_stage = 'retrying',
        error_code = :code,
        error_message = :message,
        locked_by = NULL,
        lease_expires_at = NULL
    WHERE id = :id AND status = 'running' AND locked_by = :worker
    """
)

_EXPIRED = text(
    """
    SELECT id, organization_id, project_id, kind, payload, attempts, max_attempts, locked_by
    FROM jobs
    WHERE status = 'running' AND lease_expires_at < now()
    ORDER BY lease_expires_at
    LIMIT 1
    FOR UPDATE SKIP LOCKED
    """
)


def _claimed(row: Any) -> ClaimedJob:
    return ClaimedJob(
        id=row.id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        kind=JobKind(row.kind),
        payload=dict(row.payload),
        attempts=row.attempts,
        max_attempts=row.max_attempts,
    )


def claim(
    connection: Connection, *, worker: str, lease_seconds: int, per_workspace: int
) -> ClaimedJob | None:
    row = connection.execute(
        _CLAIM, {"worker": worker, "lease": lease_seconds, "per_workspace": per_workspace}
    ).first()
    return None if row is None else _claimed(row)


def heartbeat(
    connection: Connection,
    job: ClaimedJob,
    *,
    worker: str,
    lease_seconds: int,
    stage: str,
    percent: int,
) -> Heartbeat:
    row = connection.execute(
        _HEARTBEAT,
        {
            "id": job.id,
            "worker": worker,
            "lease": lease_seconds,
            "stage": stage[:32],
            "percent": max(0, min(percent, 99)),
        },
    ).first()
    if row is None:
        raise LeaseLostError
    return Heartbeat(cancel_requested=bool(row.cancel_requested))


def finish(
    connection: Connection | Session,
    job: ClaimedJob,
    *,
    worker: str,
    status: JobStatus,
    code: str | None = None,
    message: str | None = None,
) -> None:
    """Move a running job to succeeded, failed or cancelled, if we still hold its lease."""
    stage = {JobStatus.SUCCEEDED: "done"}.get(status, status.value)
    result = connection.execute(
        _FINISH,
        {
            "id": job.id,
            "worker": worker,
            "status": status.value,
            "stage": stage,
            "code": code,
            "message": message[:500] if message else None,
        },
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise LeaseLostError


def retry_later(
    connection: Connection | Session,
    job: ClaimedJob,
    *,
    worker: str,
    code: str,
    message: str,
    delay: float | None = None,
) -> float:
    """Back to the queue after a transient failure, waiting ``delay`` (default: the backoff)."""
    delay = backoff_seconds(job.attempts) if delay is None else delay
    result = connection.execute(
        _RETRY_LATER,
        {"id": job.id, "worker": worker, "delay": delay, "code": code, "message": message[:500]},
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise LeaseLostError
    return delay


_DEFER = text(
    """
    UPDATE jobs
    SET status = 'queued',
        attempts = greatest(attempts - 1, 0),
        run_after = now() + make_interval(secs => :delay),
        progress_stage = 'waiting',
        locked_by = NULL,
        lease_expires_at = NULL
    WHERE id = :id AND status = 'running' AND locked_by = :worker
    """
)


def defer(connection: Connection, job: ClaimedJob, *, worker: str, seconds: float) -> None:
    """Back to the queue without using up an attempt: the job is waiting, not failing."""
    result = connection.execute(_DEFER, {"id": job.id, "worker": worker, "delay": seconds})
    if result.rowcount != 1:
        raise LeaseLostError


def next_expired(connection: Connection) -> tuple[ClaimedJob, str] | None:
    """The oldest job whose lease ran out, locked for this transaction, with its last owner."""
    row = connection.execute(_EXPIRED).first()
    return None if row is None else (_claimed(row), str(row.locked_by))
