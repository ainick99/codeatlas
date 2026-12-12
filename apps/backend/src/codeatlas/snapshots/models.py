"""Analysis snapshots. In Milestone 4 a snapshot records the authoritative archive inventory
(counts, bytes, skipped entries); per-file rows, symbols and edges arrive in Milestones 5 and 6."""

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


class SnapshotStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    PARTIAL = "partial"  # result limits reached: some rows were left out
    FAILED = "failed"


class AnalysisSnapshot(Base):
    __tablename__ = "analysis_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ready', 'partial', 'failed')", name="status_allowed"
        ),
        CheckConstraint("octet_length(stats::text) <= 16384", name="stats_size"),
        CheckConstraint(
            "octet_length(adapter_versions::text) <= 4096", name="adapter_versions_size"
        ),
        CheckConstraint("result_digest ~ '^[0-9a-f]{64}$'", name="result_digest_format"),
        CheckConstraint("char_length(analyzer_version) <= 64", name="analyzer_version_length"),
        CheckConstraint("char_length(error_code) <= 64", name="error_code_length"),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "upload_id"],
            ["source_uploads.organization_id", "source_uploads.id"],
            ondelete="CASCADE",
        ),
        Index("ix_analysis_snapshots_project", "organization_id", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID]
    upload_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default=SnapshotStatus.PENDING.value)
    analyzer_version: Mapped[str | None]
    schema_version: Mapped[int | None]
    adapter_versions: Mapped[dict[str, Any] | None]  # parser and grammar versions (ADR-0011)
    stats: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    result_digest: Mapped[str | None]
    error_code: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
