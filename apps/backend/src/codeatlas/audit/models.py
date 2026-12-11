"""Audit events. Append-only: the application roles may insert and read, never update or delete
(enforced by grants and by the absence of UPDATE/DELETE policies)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("char_length(action) BETWEEN 1 AND 64", name="action_length"),
        CheckConstraint("char_length(target_type) <= 64", name="target_type_length"),
        CheckConstraint("char_length(request_id) <= 64", name="request_id_length"),
        CheckConstraint("octet_length(metadata::text) <= 4096", name="metadata_size"),
        Index("ix_audit_events_organization_id_created_at", "organization_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str]
    target_type: Mapped[str | None]
    target_id: Mapped[uuid.UUID | None]
    # Like target_id, a historical reference without a foreign key: an append-only log must not
    # be rewritten by cascades when a project is purged, and its events outlive the project.
    project_id: Mapped[uuid.UUID | None]
    details: Mapped[dict[str, Any]] = mapped_column("metadata", server_default=text("'{}'::jsonb"))
    request_id: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
