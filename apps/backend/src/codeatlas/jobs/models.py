"""Jobs (SYSTEM_DESIGN §7). The API sees its workspace's jobs; the worker role claims across
workspaces and then works inside the job's workspace context (migration 0002)."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class JobKind(StrEnum):
    ANALYZE_UPLOAD = "analyze_upload"
    PURGE_PROJECT = "purge_project"
    EXPIRE_ARCHIVE = "expire_archive"
    GENERATE_DOCUMENT = "generate_document"
    AI_EXPLAIN = "ai_explain"
    GITHUB_IMPORT = "github_import"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('analyze_upload', 'purge_project', 'expire_archive', 'generate_document',"
            " 'ai_explain', 'github_import')",
            name="kind_allowed",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="status_allowed",
        ),
        CheckConstraint("progress_percent BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("attempts >= 0 AND max_attempts BETWEEN 1 AND 20", name="attempts_range"),
        CheckConstraint("char_length(progress_stage) <= 32", name="progress_stage_length"),
        CheckConstraint("char_length(error_code) <= 64", name="error_code_length"),
        CheckConstraint("char_length(error_message) <= 500", name="error_message_length"),
        CheckConstraint("char_length(idempotency_key) <= 255", name="idempotency_key_length"),
        CheckConstraint("char_length(locked_by) <= 128", name="locked_by_length"),
        CheckConstraint("octet_length(payload::text) <= 2048", name="payload_size"),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "kind", "idempotency_key"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        Index("ix_jobs_runnable", "run_after", postgresql_where=text("status = 'queued'")),
        Index(
            "ix_jobs_running_organization",
            "organization_id",
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "ix_jobs_running_lease", "lease_expires_at", postgresql_where=text("status = 'running'")
        ),
        Index("ix_jobs_project", "organization_id", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    # Null for jobs that must outlive their project's rows, such as its purge.
    project_id: Mapped[uuid.UUID | None]
    kind: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=JobStatus.QUEUED.value)
    priority: Mapped[int] = mapped_column(server_default=text("0"))
    payload: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))  # IDs only
    idempotency_key: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    max_attempts: Mapped[int]
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    locked_by: Mapped[str | None]
    lease_expires_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]
    progress_stage: Mapped[str] = mapped_column(server_default=JobStatus.QUEUED.value)
    progress_percent: Mapped[int] = mapped_column(server_default=text("0"))
    cancel_requested_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]  # safe, fixed text; never input content
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
