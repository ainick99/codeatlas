"""Recording audit events. Callers pass identifiers and small facts only: never secrets, tokens
or repository content (threat model T-DATA-1)."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from codeatlas.audit.models import AuditEvent
from codeatlas.core.request_context import request_id_var


def record_event(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    target_type: str | None = None,
    target_id: UUID | None = None,
    project_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditEvent(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            project_id=project_id,
            details=details or {},
            request_id=request_id_var.get(),
        )
    )
