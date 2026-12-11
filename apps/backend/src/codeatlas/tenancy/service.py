"""Workspaces and memberships.

The caller must have set the row-level security context (codeatlas.db.session) before these
functions run: a user context for listing, a workspace context for anything inside a workspace.
Permission rules are enforced here, not only by the API's route guards.
"""

import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.errors import (
    LastOwnerError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.identity.models import User
from codeatlas.tenancy.models import Membership, Organization
from codeatlas.tenancy.permissions import Permission, Role, has_permission


@dataclass(frozen=True, slots=True)
class WorkspaceAccess:
    """The caller's membership in the workspace the request is scoped to."""

    organization: Organization
    user_id: uuid.UUID
    role: Role

    def require(self, permission: Permission) -> None:
        if not has_permission(self.role, permission):
            raise PermissionDeniedError


@dataclass(frozen=True, slots=True)
class MemberRecord:
    user_id: uuid.UUID
    email: str
    display_name: str
    role: Role
    joined_at: datetime


def slugify(name: str) -> str:
    """URL-friendly slug with a random suffix, so workspaces can share a name."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:48].strip("-")
    return f"{base or 'workspace'}-{secrets.token_hex(3)}"


def clean_workspace_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not 1 <= len(name) <= 100 or any(
        unicodedata.category(char).startswith("C") for char in name
    ):
        raise ValidationFailedError(
            "Enter a name of 1 to 100 visible characters.", field="name", problems=["invalid_name"]
        )
    return name


def create_workspace(db: Session, *, owner: User, name: str) -> Organization:
    """Create a workspace with the given user as its owner. Doesn't commit."""
    workspace_id = uuid.uuid7()
    set_rls_context(db, RlsContext(user_id=owner.id, org_id=workspace_id))
    workspace = Organization(
        id=workspace_id, name=clean_workspace_name(name), slug=slugify(name), created_by=owner.id
    )
    db.add(workspace)
    db.flush()
    db.add(Membership(organization_id=workspace_id, user_id=owner.id, role=Role.OWNER))
    record_event(
        db,
        organization_id=workspace_id,
        actor_user_id=owner.id,
        action="workspace.created",
        target_type="workspace",
        target_id=workspace_id,
    )
    db.flush()
    return workspace


def list_workspaces(db: Session, user_id: uuid.UUID) -> list[tuple[Organization, Role]]:
    rows = db.execute(
        select(Organization, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user_id, Organization.deleted_at.is_(None))
        .order_by(func.lower(Organization.name), Organization.id)
    ).all()
    return [(row.Organization, Role(row.role)) for row in rows]


def open_workspace(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> WorkspaceAccess:
    """Check membership and scope the session to the workspace.

    Raises NotFoundError for non-members as well as for unknown workspaces, so the response never
    reveals that another tenant's workspace exists (PRD FR-ORG-4).
    """
    set_rls_context(db, RlsContext(user_id=user_id))
    row = db.execute(
        select(Organization, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(
            Organization.id == workspace_id,
            Organization.deleted_at.is_(None),
            Membership.user_id == user_id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Workspace not found.")
    set_rls_context(db, RlsContext(user_id=user_id, org_id=workspace_id))
    return WorkspaceAccess(organization=row.Organization, user_id=user_id, role=Role(row.role))


def rename_workspace(db: Session, access: WorkspaceAccess, name: str) -> Organization:
    access.require(Permission.WORKSPACE_UPDATE)
    workspace = access.organization
    old_name, workspace.name = workspace.name, clean_workspace_name(name)
    record_event(
        db,
        organization_id=workspace.id,
        actor_user_id=access.user_id,
        action="workspace.renamed",
        target_type="workspace",
        target_id=workspace.id,
        details={"from": old_name, "to": workspace.name},
    )
    db.commit()
    return workspace


def list_members(db: Session, access: WorkspaceAccess) -> list[MemberRecord]:
    access.require(Permission.MEMBERS_READ)
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == access.organization.id)
        .order_by(func.lower(User.display_name), User.id)
    ).all()
    return [
        MemberRecord(
            user_id=row.User.id,
            email=row.User.email,
            display_name=row.User.display_name,
            role=Role(row.Membership.role),
            joined_at=row.Membership.created_at,
        )
        for row in rows
    ]


def _membership(db: Session, access: WorkspaceAccess, user_id: uuid.UUID) -> Membership:
    membership = db.get(Membership, (access.organization.id, user_id))
    if membership is None:
        raise NotFoundError("Member not found.")
    return membership


def _other_owner_exists(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    count = db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(
            Membership.organization_id == workspace_id,
            Membership.role == Role.OWNER,
            Membership.user_id != user_id,
        )
    )
    return bool(count)


def change_member_role(
    db: Session, access: WorkspaceAccess, user_id: uuid.UUID, new_role: Role
) -> Membership:
    """Admins manage members and admins; only owners can grant or remove the owner role."""
    access.require(Permission.MEMBERS_MANAGE)
    membership = _membership(db, access, user_id)
    current = Role(membership.role)
    if Role.OWNER in (current, new_role):
        access.require(Permission.OWNERS_MANAGE)
    if current == new_role:
        return membership
    if current == Role.OWNER and not _other_owner_exists(db, access.organization.id, user_id):
        raise LastOwnerError
    membership.role = new_role
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="member.role_changed",
        target_type="user",
        target_id=user_id,
        details={"from": current.value, "to": new_role.value},
    )
    db.commit()
    return membership


def remove_member(db: Session, access: WorkspaceAccess, user_id: uuid.UUID) -> None:
    """Members may leave; removing someone else needs members:manage (owners: owners:manage)."""
    leaving = user_id == access.user_id
    if not leaving:
        access.require(Permission.MEMBERS_MANAGE)
    membership = _membership(db, access, user_id)
    role = Role(membership.role)
    if role == Role.OWNER:
        if not leaving:
            access.require(Permission.OWNERS_MANAGE)
        if not _other_owner_exists(db, access.organization.id, user_id):
            raise LastOwnerError
    db.delete(membership)
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="member.left" if leaving else "member.removed",
        target_type="user",
        target_id=user_id,
        details={"role": role.value},
    )
    db.commit()
