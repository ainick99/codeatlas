"""Activity: a project's feed for every member (PRD FR-ACT-1) and the workspace's audit log for
owners and admins (FR-ACT-2). Newest first, with an opaque cursor for the next page."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from codeatlas.api.deps import DbSession, Workspace
from codeatlas.api.errors import error_responses
from codeatlas.audit import queries
from codeatlas.projects.service import load_project

router = APIRouter(prefix="/api/v1/orgs/{workspace_id}", tags=["activity"])

Limit = Annotated[int, Query(ge=1, le=queries.MAX_PAGE)]
Cursor = Annotated[str | None, Query(max_length=200)]


class EventOut(BaseModel):
    id: UUID
    action: str
    actor_id: UUID | None
    actor_name: str | None
    target_type: str | None
    target_id: UUID | None
    project_id: UUID | None
    details: dict[str, Any]
    created_at: datetime

    @classmethod
    def of(cls, view: queries.EventView) -> EventOut:
        event = view.event
        return cls(
            id=event.id,
            action=event.action,
            actor_id=event.actor_user_id,
            actor_name=view.actor_name,
            target_type=event.target_type,
            target_id=event.target_id,
            project_id=event.project_id,
            details=event.details,
            created_at=event.created_at,
        )


class EventPageOut(BaseModel):
    items: list[EventOut]
    next_cursor: str | None

    @classmethod
    def of(cls, page: queries.EventPage) -> EventPageOut:
        return cls(items=[EventOut.of(view) for view in page.events], next_cursor=page.next_cursor)


@router.get("/projects/{project_id}/activity", responses=error_responses(401, 404, 422))
def project_activity(
    project_id: UUID, access: Workspace, db: DbSession, limit: Limit = 50, cursor: Cursor = None
) -> EventPageOut:
    project = load_project(db, access, project_id)
    return EventPageOut.of(
        queries.list_events(db, access, project_id=project.id, limit=limit, cursor=cursor)
    )


@router.get("/audit-events", responses=error_responses(401, 403, 404, 422))
def audit_events(
    access: Workspace, db: DbSession, limit: Limit = 50, cursor: Cursor = None
) -> EventPageOut:
    return EventPageOut.of(queries.list_events(db, access, limit=limit, cursor=cursor))
