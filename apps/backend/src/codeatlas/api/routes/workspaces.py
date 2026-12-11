"""Workspaces and members. Every route below `/{workspace_id}` is scoped by the Workspace
dependency: non-members get 404, and the database session is pinned to the workspace (RLS)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from codeatlas.api.deps import Auth, DbSession, Identity, Meta, Workspace
from codeatlas.api.errors import error_responses
from codeatlas.core.errors import NotFoundError, RateLimitedError
from codeatlas.identity.models import User
from codeatlas.identity.rate_limit import HOUR_SECONDS
from codeatlas.tenancy import service
from codeatlas.tenancy.models import Organization
from codeatlas.tenancy.permissions import Permission, Role

router = APIRouter(prefix="/api/v1/orgs", tags=["workspaces"])

WORKSPACES_PER_USER_PER_HOUR = 20


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    slug: str
    role: Role = Field(description="The caller's role in this workspace.")
    created_at: datetime

    @classmethod
    def of(cls, workspace: Organization, role: Role) -> WorkspaceOut:
        return cls(
            id=workspace.id,
            name=workspace.name,
            slug=workspace.slug,
            role=role,
            created_at=workspace.created_at,
        )


class WorkspaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)


class MemberOut(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    role: Role
    joined_at: datetime


class MemberRoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


@router.get("", responses=error_responses(401))
def list_workspaces(auth: Auth, db: DbSession) -> list[WorkspaceOut]:
    return [
        WorkspaceOut.of(workspace, role)
        for workspace, role in service.list_workspaces(db, auth.user.id)
    ]


@router.post("", status_code=201, responses=error_responses(401, 403, 429))
def create_workspace(
    body: WorkspaceIn, auth: Auth, db: DbSession, identity: Identity, meta: Meta
) -> WorkspaceOut:
    decision = identity.rate_limiter.hit(
        "workspace_create:user",
        str(auth.user.id),
        limit=WORKSPACES_PER_USER_PER_HOUR,
        window_seconds=HOUR_SECONDS,
    )
    if not decision.allowed:
        identity.events.record("rate_limited:workspace_create", auth.user.id, meta)
        raise RateLimitedError(decision.retry_after_seconds)
    workspace = service.create_workspace(db, owner=auth.user, name=body.name)
    db.commit()
    return WorkspaceOut.of(workspace, Role.OWNER)


@router.get("/{workspace_id}", responses=error_responses(401, 404))
def get_workspace(access: Workspace) -> WorkspaceOut:
    access.require(Permission.WORKSPACE_READ)
    return WorkspaceOut.of(access.organization, access.role)


@router.patch("/{workspace_id}", responses=error_responses(401, 403, 404))
def rename_workspace(body: WorkspaceIn, access: Workspace, db: DbSession) -> WorkspaceOut:
    return WorkspaceOut.of(service.rename_workspace(db, access, body.name), access.role)


@router.get("/{workspace_id}/members", responses=error_responses(401, 404))
def list_members(access: Workspace, db: DbSession) -> list[MemberOut]:
    return [
        MemberOut(
            user_id=member.user_id,
            email=member.email,
            display_name=member.display_name,
            role=member.role,
            joined_at=member.joined_at,
        )
        for member in service.list_members(db, access)
    ]


@router.patch("/{workspace_id}/members/{user_id}", responses=error_responses(401, 403, 404, 409))
def change_member_role(
    user_id: UUID, body: MemberRoleIn, access: Workspace, db: DbSession
) -> MemberOut:
    membership = service.change_member_role(db, access, user_id, body.role)
    user = db.get(User, user_id)
    if user is None:  # pragma: no cover - memberships reference users
        raise NotFoundError("Member not found.")
    return MemberOut(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=Role(membership.role),
        joined_at=membership.created_at,
    )


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=204,
    responses=error_responses(401, 403, 404, 409),
)
def remove_member(user_id: UUID, access: Workspace, db: DbSession) -> None:
    """Remove a member, or leave the workspace when user_id is the caller."""
    service.remove_member(db, access, user_id)
