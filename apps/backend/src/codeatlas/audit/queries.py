"""Reading audit events: a project's activity feed (PRD FR-ACT-1) and the workspace's audit log
(FR-ACT-2), newest first with an opaque keyset cursor, so pages stay stable as events arrive."""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from codeatlas.audit.models import AuditEvent
from codeatlas.core.errors import ValidationFailedError
from codeatlas.identity.models import User
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess

MAX_PAGE = 200


@dataclass(frozen=True, slots=True)
class EventView:
    event: AuditEvent
    actor_name: str | None


@dataclass(frozen=True, slots=True)
class EventPage:
    events: list[EventView]
    next_cursor: str | None


def _encode_cursor(event: AuditEvent) -> str:
    raw = json.dumps({"t": event.created_at.isoformat(), "i": str(event.id)}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
        return datetime.fromisoformat(data["t"]), UUID(data["i"])
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise ValidationFailedError(
            "The cursor is invalid.", field="cursor", problems=["invalid_cursor"]
        ) from exc


def list_events(
    db: Session,
    access: WorkspaceAccess,
    *,
    project_id: UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> EventPage:
    """Newest first. A project's activity feed is open to every member; the whole workspace's
    log needs AUDIT_READ (owners and admins)."""
    access.require(Permission.PROJECTS_READ if project_id else Permission.AUDIT_READ)
    query = (
        select(AuditEvent, User.display_name)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(AuditEvent.organization_id == access.organization.id)
    )
    if project_id is not None:
        query = query.where(AuditEvent.project_id == project_id)
    if cursor:
        created_at, event_id = _decode_cursor(cursor)
        query = query.where(tuple_(AuditEvent.created_at, AuditEvent.id) < (created_at, event_id))
    size = max(1, min(limit, MAX_PAGE))
    rows = db.execute(
        query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(size + 1)
    ).all()
    events = [EventView(row.AuditEvent, row.display_name) for row in rows[:size]]
    more = len(rows) > size
    return EventPage(events, _encode_cursor(events[-1].event) if more and events else None)
