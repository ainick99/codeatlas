"""Source uploads: accepted archives. Rejected ones are never stored; they leave an audit event."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class UploadStatus(StrEnum):
    ACCEPTED = "accepted"  # stored; waiting for or under analysis
    ANALYZED = "analyzed"
    REJECTED = "rejected"  # refused by the sandbox's second-line checks
    EXPIRED = "expired"  # archive deleted after its retention period


class SourceUpload(Base):
    __tablename__ = "source_uploads"
    __table_args__ = (
        CheckConstraint(
            "status IN ('accepted', 'analyzed', 'rejected', 'expired')", name="status_allowed"
        ),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("entry_count >= 0", name="entry_count_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("char_length(original_filename) BETWEEN 1 AND 255", name="filename_length"),
        CheckConstraint(
            "char_length(idempotency_key) BETWEEN 1 AND 255", name="idempotency_key_length"
        ),
        CheckConstraint("char_length(rejection_code) <= 64", name="rejection_code_length"),
        CheckConstraint("origin IN ('upload', 'github')", name="origin_allowed"),
        CheckConstraint("commit_sha ~ '^[0-9a-f]{40,64}$'", name="commit_sha_format"),
        CheckConstraint("origin <> 'github' OR commit_sha IS NOT NULL", name="github_has_commit"),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        Index("ix_source_uploads_project", "organization_id", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID]
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    original_filename: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str]
    storage_key: Mapped[str]  # built from IDs only (ADR-0012)
    entry_count: Mapped[int]
    status: Mapped[str] = mapped_column(server_default=UploadStatus.ACCEPTED.value)
    rejection_code: Mapped[str | None]
    idempotency_key: Mapped[str | None]
    archive_expires_at: Mapped[datetime | None]
    # "github": imported from a connected repository at this commit (Milestone 9). GitHub's
    # archives wrap everything in one "owner-repo-sha" folder, which the analysis strips.
    origin: Mapped[str] = mapped_column(server_default="upload")
    commit_sha: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
