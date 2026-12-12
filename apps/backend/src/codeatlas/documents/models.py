"""Generated documents (DATA_MODEL §4.5; SYSTEM_DESIGN §11).

A document belongs to one analysis snapshot and is written once by the worker. Deterministic
documents are built only from the snapshot's indexed facts; AI explanations are a separate kind,
always stored with the model and prompt version that produced them, and never mixed into
deterministic content (ADR-0014). The structured content is stored as JSON; Markdown and JSON
exports are rendered from it on request, deterministically.
"""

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

MAX_CONTENT_BYTES = 4 * 1024 * 1024


class DocumentKind(StrEnum):
    DETERMINISTIC = "deterministic"
    AI_EXPLANATION = "ai_explanation"


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("kind IN ('deterministic', 'ai_explanation')", name="kind_allowed"),
        CheckConstraint("char_length(title) <= 300", name="title_length"),
        CheckConstraint("char_length(generator_version) <= 32", name="generator_version_length"),
        CheckConstraint(f"octet_length(content::text) <= {MAX_CONTENT_BYTES}", name="content_size"),
        # AI output always names its model and prompt version and the module it explains.
        CheckConstraint(
            "kind <> 'ai_explanation' OR (model IS NOT NULL AND prompt_version IS NOT NULL"
            " AND subject_file_id IS NOT NULL)",
            name="ai_provenance",
        ),
        CheckConstraint(
            "kind <> 'deterministic' OR (model IS NULL AND prompt_version IS NULL)",
            name="deterministic_has_no_model",
        ),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "snapshot_id"],
            ["analysis_snapshots.organization_id", "analysis_snapshots.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "subject_file_id"],
            ["snapshot_files.organization_id", "snapshot_files.id"],
            ondelete="CASCADE",
        ),
        # The same inputs give the same document, so each is generated once.
        Index(
            "ux_documents_deterministic",
            "snapshot_id",
            "generator_version",
            unique=True,
            postgresql_where=text("kind = 'deterministic'"),
        ),
        Index(
            "ux_documents_ai_explanation",
            "snapshot_id",
            "subject_file_id",
            "prompt_version",
            "model",
            unique=True,
            postgresql_where=text("kind = 'ai_explanation'"),
        ),
        Index("ix_documents_snapshot", "organization_id", "snapshot_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID]
    snapshot_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    title: Mapped[str]
    subject_file_id: Mapped[uuid.UUID | None]
    content: Mapped[dict[str, Any]]
    generator_version: Mapped[str]
    prompt_version: Mapped[str | None]
    model: Mapped[str | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
