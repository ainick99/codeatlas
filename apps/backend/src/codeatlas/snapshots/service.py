"""Settling an analysis: what a finished, failed or cancelled analysis job means for its snapshot,
its upload, the archive's retention and the audit log. The API (cancelling a queued job) and the
worker (everything else) share this, so an analysis always ends the same way.

Callers run it inside a transaction scoped to the job's workspace (row-level security), together
with the job's own transition, so all of it commits or none of it does.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.clock import utcnow
from codeatlas.core.config import Settings
from codeatlas.ingestion.models import SourceUpload, UploadStatus
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.jobs.queue import enqueue
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotStatus
from codeatlas_analysis.archive import ArchiveError
from codeatlas_analysis.results import RESULTS_SCHEMA_VERSION, AnalysisResults

ARCHIVE_REJECTIONS = frozenset(code.value for code in ArchiveError)


class Outcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class AnalysisTarget:
    """What an ``analyze_upload`` job works on, from its payload (IDs only)."""

    upload_id: uuid.UUID
    snapshot_id: uuid.UUID

    @classmethod
    def from_payload(cls, payload: dict[str, object]) -> AnalysisTarget:
        try:
            return cls(
                upload_id=uuid.UUID(str(payload["upload_id"])),
                snapshot_id=uuid.UUID(str(payload["snapshot_id"])),
            )
        except (KeyError, ValueError) as exc:
            msg = "not an analysis job payload"
            raise ValueError(msg) from exc

    def payload(self) -> dict[str, object]:
        return {"upload_id": str(self.upload_id), "snapshot_id": str(self.snapshot_id)}


def schedule_archive_expiry(db: Session, upload: SourceUpload, settings: Settings) -> None:
    """Raw archives are deleted a retention period after their analysis finishes (NFR-PRIV-3)."""
    expires_at = utcnow() + timedelta(days=settings.archive_retention_days)
    upload.archive_expires_at = expires_at
    key = f"expire:{upload.id}"
    existing = db.scalar(
        select(Job).where(
            Job.organization_id == upload.organization_id,
            Job.kind == JobKind.EXPIRE_ARCHIVE.value,
            Job.idempotency_key == key,
        )
    )
    if existing is None:
        enqueue(
            db,
            organization_id=upload.organization_id,
            project_id=upload.project_id,
            kind=JobKind.EXPIRE_ARCHIVE,
            payload={"upload_id": str(upload.id)},
            max_attempts=settings.job_max_attempts,
            idempotency_key=key,
            run_after=expires_at,
        )
    elif existing.status == JobStatus.QUEUED.value:
        existing.run_after = expires_at  # a retried analysis restarts the retention period


def settle_analysis(
    db: Session,
    target: AnalysisTarget,
    *,
    outcome: Outcome,
    settings: Settings,
    results: AnalysisResults | None = None,
    code: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    snapshot = db.get(AnalysisSnapshot, target.snapshot_id)
    upload = db.get(SourceUpload, target.upload_id)
    if snapshot is None or upload is None:  # purged meanwhile: nothing left to settle
        return
    now = utcnow()
    snapshot.finished_at = now
    details: dict[str, object]
    if outcome is Outcome.SUCCEEDED and results is not None:
        partial = results.status == "partial"
        snapshot.status = (SnapshotStatus.PARTIAL if partial else SnapshotStatus.READY).value
        snapshot.analyzer_version = results.analyzer_version
        snapshot.schema_version = RESULTS_SCHEMA_VERSION
        snapshot.adapter_versions = results.adapters
        snapshot.stats = results.stats
        snapshot.result_digest = results.digest
        snapshot.error_code = None
        upload.status = UploadStatus.ANALYZED.value
        stats = results.stats
        details = {
            "files": stats.get("files", 0),
            "bytes": stats.get("bytes", 0),
            "symbols": stats.get("symbols", 0),
            "partial": partial,
        }
    else:
        snapshot.status = SnapshotStatus.FAILED.value
        snapshot.error_code = "cancelled" if outcome is Outcome.CANCELLED else code
        if code in ARCHIVE_REJECTIONS:
            upload.status = UploadStatus.REJECTED.value
            upload.rejection_code = code
        details = {"code": snapshot.error_code}
    schedule_archive_expiry(db, upload, settings)
    record_event(
        db,
        organization_id=upload.organization_id,
        actor_user_id=actor_user_id,
        action=f"analysis.{outcome.value}",
        target_type="snapshot",
        target_id=snapshot.id,
        project_id=upload.project_id,
        details=details,
    )
