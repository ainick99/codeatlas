"""Workspace invitations: managed inside the workspace, accepted by the invited person, who isn't a
member yet and proves the invitation with the emailed token (ADR-0021)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from codeatlas.api.deps import Auth, DbSession, Identity, Meta, Workspace
from codeatlas.api.errors import error_responses
from codeatlas.api.routes.workspaces import WorkspaceOut
from codeatlas.core.errors import RateLimitedError
from codeatlas.identity.events import RequestMeta
from codeatlas.identity.rate_limit import HOUR_SECONDS
from codeatlas.identity.service import IdentityDeps
from codeatlas.identity.validation import normalize_email
from codeatlas.tenancy import invitations
from codeatlas.tenancy.permissions import Permission, Role

router = APIRouter(prefix="/api/v1", tags=["invitations"])

INVITATIONS_PER_USER_PER_HOUR = 20
# Across all workspaces, so nobody's mailbox can be flooded through several accounts.
INVITATIONS_PER_ADDRESS_PER_HOUR = 5
TOKEN_USES_PER_USER_PER_HOUR = 30


class InvitationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=300)
    role: Role


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: Role
    invited_by: str | None
    created_at: datetime
    expires_at: datetime


class InvitationTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)


class InvitationPreviewOut(BaseModel):
    workspace_name: str
    role: Role
    invited_by: str
    expires_at: datetime


def _limit(
    identity: IdentityDeps, meta: RequestMeta, user_id: UUID, purpose: str, key: str, limit: int
) -> None:
    decision = identity.rate_limiter.hit(purpose, key, limit=limit, window_seconds=HOUR_SECONDS)
    if not decision.allowed:
        identity.events.record(f"rate_limited:{purpose}", user_id, meta)
        raise RateLimitedError(decision.retry_after_seconds)


@router.get("/orgs/{workspace_id}/invitations", responses=error_responses(401, 403, 404))
def list_invitations(access: Workspace, db: DbSession) -> list[InvitationOut]:
    return [
        InvitationOut.model_validate(record, from_attributes=True)
        for record in invitations.list_invitations(db, access)
    ]


@router.post(
    "/orgs/{workspace_id}/invitations",
    status_code=201,
    responses=error_responses(401, 403, 404, 409, 429),
)
def create_invitation(
    body: InvitationIn, access: Workspace, auth: Auth, db: DbSession, identity: Identity, meta: Meta
) -> InvitationOut:
    """Invite by email, or send an open invitation again with a new link."""
    access.require(Permission.MEMBERS_MANAGE)
    address = normalize_email(body.email)
    user_id = auth.user.id
    _limit(identity, meta, user_id, "invite:user", str(user_id), INVITATIONS_PER_USER_PER_HOUR)
    _limit(identity, meta, user_id, "invite:address", address, INVITATIONS_PER_ADDRESS_PER_HOUR)
    record = invitations.invite(
        db,
        access,
        auth.user,
        email=body.email,
        role=body.role,
        ttl_days=identity.settings.invitation_ttl_days,
    )
    return InvitationOut.model_validate(record, from_attributes=True)


@router.delete(
    "/orgs/{workspace_id}/invitations/{invitation_id}",
    status_code=204,
    responses=error_responses(401, 403, 404),
)
def revoke_invitation(invitation_id: UUID, access: Workspace, db: DbSession) -> None:
    invitations.revoke_invitation(db, access, invitation_id)


@router.post("/invitations/preview", responses=error_responses(400, 401, 403, 409, 429))
def preview_invitation(
    body: InvitationTokenIn, auth: Auth, db: DbSession, identity: Identity, meta: Meta
) -> InvitationPreviewOut:
    """What the signed-in user is about to join. A POST, so the token stays out of URLs and logs."""
    user_id = auth.user.id
    _limit(identity, meta, user_id, "invitation:user", str(user_id), TOKEN_USES_PER_USER_PER_HOUR)
    opened = invitations.open_invitation(db, auth.user, body.token)
    return InvitationPreviewOut(
        workspace_name=opened.workspace.name,
        role=Role(opened.invitation.role),
        invited_by=opened.invited_by,
        expires_at=opened.invitation.expires_at,
    )


@router.post("/invitations/accept", responses=error_responses(400, 401, 403, 409, 429))
def accept_invitation(
    body: InvitationTokenIn, auth: Auth, db: DbSession, identity: Identity, meta: Meta
) -> WorkspaceOut:
    user_id = auth.user.id
    _limit(identity, meta, user_id, "invitation:user", str(user_id), TOKEN_USES_PER_USER_PER_HOUR)
    workspace, role = invitations.accept_invitation(db, auth.user, body.token)
    return WorkspaceOut.of(workspace, role)
