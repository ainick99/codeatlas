"""Workspace invitations (ADR-0021).

A row exists only while an invitation is open: accepting or revoking deletes it, and the audit log
keeps the history. The worker creates the token when it sends the email, so the database only ever
holds its SHA-256. Accepting needs the emailed token *and* an account with the invited address.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.clock import utcnow
from codeatlas.core.errors import (
    AlreadyMemberError,
    EmailNotVerifiedError,
    InvalidTokenError,
    InvitationEmailMismatchError,
    NotFoundError,
)
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.identity.models import EmailKind, EmailOutbox, User
from codeatlas.identity.tokens import looks_like_token, token_digest
from codeatlas.identity.validation import normalize_email
from codeatlas.tenancy.models import Invitation, Membership, Organization
from codeatlas.tenancy.permissions import Permission, Role, has_permission
from codeatlas.tenancy.service import WorkspaceAccess


@dataclass(frozen=True, slots=True)
class InvitationRecord:
    id: uuid.UUID
    email: str
    role: Role
    invited_by: str | None  # display name
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class OpenInvitation:
    """An invitation its recipient may accept, in a session scoped to the inviting workspace."""

    invitation: Invitation
    workspace: Organization
    invited_by: str


def _record(invitation: Invitation, invited_by: str | None) -> InvitationRecord:
    return InvitationRecord(
        id=invitation.id,
        email=invitation.email,
        role=Role(invitation.role),
        invited_by=invited_by,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


def _may_invite(inviter_role: Role, invited_role: Role) -> bool:
    """The rule for changing roles: admins manage members; only owners hand out ownership."""
    return has_permission(inviter_role, Permission.MEMBERS_MANAGE) and (
        invited_role != Role.OWNER or has_permission(inviter_role, Permission.OWNERS_MANAGE)
    )


def list_invitations(db: Session, access: WorkspaceAccess) -> list[InvitationRecord]:
    access.require(Permission.MEMBERS_MANAGE)
    rows = db.execute(
        select(Invitation, User.display_name)
        .outerjoin(User, User.id == Invitation.invited_by)
        .where(Invitation.organization_id == access.organization.id)
        .order_by(Invitation.created_at.desc(), Invitation.id)
    ).all()
    return [_record(row.Invitation, row.display_name) for row in rows]


def invite(
    db: Session, access: WorkspaceAccess, inviter: User, *, email: str, role: Role, ttl_days: int
) -> InvitationRecord:
    """Invite an address, or renew its open invitation: new role, expiry and link."""
    access.require(Permission.MEMBERS_MANAGE)
    if inviter.email_verified_at is None:
        raise EmailNotVerifiedError
    workspace_id = access.organization.id
    normalized = normalize_email(email)
    replaced = db.scalar(
        select(Invitation.role).where(
            Invitation.organization_id == workspace_id, Invitation.email_normalized == normalized
        )
    )
    if Role.OWNER in (role, replaced):
        access.require(Permission.OWNERS_MANAGE)
    if db.scalar(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == workspace_id, User.email_normalized == normalized)
    ):
        raise AlreadyMemberError
    values = {
        "email": email.strip(),
        "role": role.value,
        "invited_by": inviter.id,
        "token_hash": None,  # an earlier link stops working now, not when the new email is sent
        "created_at": func.now(),
        "expires_at": utcnow() + timedelta(days=ttl_days),
    }
    invitation = db.scalars(
        insert(Invitation)
        .values(organization_id=workspace_id, email_normalized=normalized, **values)
        .on_conflict_do_update(index_elements=["organization_id", "email_normalized"], set_=values)
        .returning(Invitation),
        execution_options={"populate_existing": True},
    ).one()
    db.add(
        EmailOutbox(
            user_id=inviter.id,
            kind=EmailKind.WORKSPACE_INVITATION.value,
            invitation_workspace_id=workspace_id,
            invitation_id=invitation.id,
        )
    )
    record_event(
        db,
        organization_id=workspace_id,
        actor_user_id=inviter.id,
        action="member.invited",
        target_type="invitation",
        target_id=invitation.id,
        details={"email": invitation.email, "role": role.value},
    )
    db.commit()
    return _record(invitation, inviter.display_name)


def revoke_invitation(db: Session, access: WorkspaceAccess, invitation_id: uuid.UUID) -> None:
    access.require(Permission.MEMBERS_MANAGE)
    invitation = db.scalar(
        select(Invitation).where(
            Invitation.organization_id == access.organization.id, Invitation.id == invitation_id
        )
    )
    if invitation is None:
        raise NotFoundError("Invitation not found.")
    if invitation.role == Role.OWNER:
        access.require(Permission.OWNERS_MANAGE)
    db.delete(invitation)
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="invitation.revoked",
        target_type="invitation",
        target_id=invitation.id,
        details={"email": invitation.email, "role": invitation.role},
    )
    db.commit()


def open_invitation(db: Session, user: User, token: str) -> OpenInvitation:
    """Find and lock the invitation a token belongs to, and scope the session to its workspace.

    The recipient isn't a member yet, so the first look-up runs under a row-level security context
    that shows only the row with this token's hash (migration 0007).
    """
    if not looks_like_token(token):
        raise InvalidTokenError
    digest = token_digest(token)
    set_rls_context(db, RlsContext(user_id=user.id, invitation_token_hash=digest))
    found = db.execute(
        select(Invitation.id, Invitation.organization_id, Invitation.email_normalized).where(
            Invitation.token_hash == digest, Invitation.expires_at > utcnow()
        )
    ).one_or_none()
    if found is None:
        raise InvalidTokenError
    if found.email_normalized != user.email_normalized:
        raise InvitationEmailMismatchError
    set_rls_context(db, RlsContext(user_id=user.id, org_id=found.organization_id))
    row = db.execute(
        select(Invitation, Organization, Membership.role, User.display_name)
        .join(Organization, Organization.id == Invitation.organization_id)
        # An invitation is only as good as its sender: it stops working when they leave the
        # workspace or lose the right to invite.
        .join(
            Membership,
            (Membership.organization_id == Invitation.organization_id)
            & (Membership.user_id == Invitation.invited_by),
        )
        .join(User, User.id == Invitation.invited_by)
        .where(
            Invitation.id == found.id,
            Invitation.token_hash == digest,
            Organization.deleted_at.is_(None),
        )
        .with_for_update(of=Invitation)
    ).one_or_none()
    if row is None or not _may_invite(Role(row.role), Role(row.Invitation.role)):
        raise InvalidTokenError
    return OpenInvitation(row.Invitation, row.Organization, row.display_name)


def accept_invitation(db: Session, user: User, token: str) -> tuple[Organization, Role]:
    """Join the workspace with the invited role; the invitation is used up."""
    opened = open_invitation(db, user, token)
    workspace_id = opened.workspace.id
    membership = db.get(Membership, (workspace_id, user.id))
    if membership is None:
        membership = Membership(
            organization_id=workspace_id, user_id=user.id, role=opened.invitation.role
        )
        db.add(membership)
        record_event(
            db,
            organization_id=workspace_id,
            actor_user_id=user.id,
            action="member.joined",
            target_type="user",
            target_id=user.id,
            details={"role": membership.role, "invitation_id": str(opened.invitation.id)},
        )
    db.delete(opened.invitation)
    db.commit()
    return opened.workspace, Role(membership.role)
