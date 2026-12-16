import itertools

import pytest

from codeatlas.tenancy.permissions import ROLE_PERMISSIONS, Permission, Role, has_permission

P = Permission

# The PRD FR-ORG-2 matrix, written out so a change to the mapping has to change this test too.
EXPECTED: dict[Role, set[Permission]] = {
    Role.VIEWER: {P.WORKSPACE_READ, P.MEMBERS_READ, P.PROJECTS_READ},
    Role.MEMBER: {P.WORKSPACE_READ, P.MEMBERS_READ, P.PROJECTS_READ, P.PROJECTS_WRITE},
    Role.ADMIN: {
        P.WORKSPACE_READ,
        P.MEMBERS_READ,
        P.PROJECTS_READ,
        P.PROJECTS_WRITE,
        P.MEMBERS_MANAGE,
        P.PROJECTS_DELETE,
        P.AUDIT_READ,
        P.INTEGRATIONS_MANAGE,  # link and unlink GitHub (Milestone 9, ADR-0020)
    },
    Role.OWNER: set(Permission),
}


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("permission", list(Permission))
def test_role_permission_matrix(role: Role, permission: Permission) -> None:
    assert has_permission(role, permission) == (permission in EXPECTED[role])


def test_each_role_includes_the_permissions_of_the_one_below() -> None:
    order = [Role.VIEWER, Role.MEMBER, Role.ADMIN, Role.OWNER]
    for lower, higher in itertools.pairwise(order):
        assert ROLE_PERMISSIONS[lower] < ROLE_PERMISSIONS[higher]
