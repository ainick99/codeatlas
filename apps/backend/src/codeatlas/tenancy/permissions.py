"""Roles and permissions (PRD FR-ORG-2), checked on the server for every request.

Deny by default: a role has exactly the permissions listed here."""

from collections.abc import Mapping
from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class Permission(StrEnum):
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_UPDATE = "workspace:update"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    OWNERS_MANAGE = "owners:manage"
    AUDIT_READ = "audit:read"
    PROJECTS_READ = "projects:read"
    PROJECTS_WRITE = "projects:write"
    PROJECTS_DELETE = "projects:delete"
    AI_MANAGE = "ai:manage"
    INTEGRATIONS_MANAGE = "integrations:manage"  # link GitHub installations


_VIEWER = frozenset({Permission.WORKSPACE_READ, Permission.MEMBERS_READ, Permission.PROJECTS_READ})
_MEMBER = _VIEWER | {Permission.PROJECTS_WRITE}
_ADMIN = _MEMBER | {
    Permission.MEMBERS_MANAGE,
    Permission.PROJECTS_DELETE,
    Permission.AUDIT_READ,
    Permission.INTEGRATIONS_MANAGE,
}
_OWNER = _ADMIN | {Permission.WORKSPACE_UPDATE, Permission.OWNERS_MANAGE, Permission.AI_MANAGE}

ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.VIEWER: _VIEWER,
    Role.MEMBER: _MEMBER,
    Role.ADMIN: _ADMIN,
    Role.OWNER: _OWNER,
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
