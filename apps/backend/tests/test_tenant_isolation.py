"""Tenant isolation (ADR-0008; PRD AC-2): through the API, and directly in PostgreSQL as the
application roles, so a missing filter in application code would still be caught."""

import re
import uuid
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from psycopg import sql

from codeatlas.db.bootstrap import libpq_url

pytestmark = pytest.mark.db

WORKSPACE_PREFIX = "/api/v1/orgs/{workspace_id}"
TENANCY_TABLES = ("organizations", "memberships", "audit_events")

# One valid request body per workspace-scoped route, so the request would succeed for a member:
# the only reason left for refusal is the membership check.
REQUESTS: dict[tuple[str, str], dict[str, Any] | None] = {
    ("GET", "/api/v1/orgs/{workspace_id}"): None,
    ("PATCH", "/api/v1/orgs/{workspace_id}"): {"name": "Taken over"},
    ("GET", "/api/v1/orgs/{workspace_id}/members"): None,
    ("PATCH", "/api/v1/orgs/{workspace_id}/members/{user_id}"): {"role": "viewer"},
    ("DELETE", "/api/v1/orgs/{workspace_id}/members/{user_id}"): None,
}


def workspace_routes(app: FastAPI) -> set[tuple[str, str]]:
    """Workspace-scoped operations, read from the OpenAPI schema: FastAPI 0.167 keeps included
    routers unflattened in ``app.routes``, and every API route is in the schema."""
    return {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(WORKSPACE_PREFIX)
        for method in operations
    }


def test_every_workspace_route_is_covered_by_the_isolation_test(app: FastAPI) -> None:
    """Adding a workspace-scoped route without an isolation case fails here (PRD AC-2)."""
    assert workspace_routes(app) == set(REQUESTS)


@pytest.mark.parametrize(("method", "path"), sorted(REQUESTS))
def test_outsiders_get_404_for_every_workspace_route(
    tenants: Any, admin_engine: Any, method: str, path: str
) -> None:
    url = path.format(workspace_id=tenants.workspace_a, user_id=tenants.user(tenants.bob))

    response = tenants.eve.request(method, url, json=REQUESTS[(method, path)])

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "not_found"
    # Nothing changed for the members of workspace A.
    assert (
        tenants.bob.get(f"/api/v1/orgs/{tenants.workspace_a}").json()["name"] == "Alice's workspace"
    )


def test_unknown_and_foreign_workspaces_look_the_same(tenants: Any) -> None:
    foreign = tenants.eve.get(f"/api/v1/orgs/{tenants.workspace_a}")
    unknown = tenants.eve.get(f"/api/v1/orgs/{uuid.uuid4()}")

    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json()["detail"] == unknown.json()["detail"]


def test_members_of_another_workspace_cant_be_reached_by_swapping_ids(tenants: Any) -> None:
    """Eve owns workspace B; Bob is only in A. Addressing Bob through B finds nobody."""
    url = f"/api/v1/orgs/{tenants.workspace_b}/members/{tenants.user(tenants.bob)}"

    assert tenants.eve.patch(url, json={"role": "owner"}).status_code == 404
    assert tenants.eve.delete(url).status_code == 404
    roles = {
        m["user_id"]: m["role"]
        for m in tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/members").json()
    }
    assert roles[str(tenants.user(tenants.bob))] == "member"


def test_unauthenticated_requests_are_rejected_everywhere(
    app: FastAPI, make_client: Any, tenants: Any
) -> None:
    anonymous = make_client()
    for method, path in [*sorted(REQUESTS), ("GET", "/api/v1/orgs"), ("GET", "/api/v1/me")]:
        url = path.format(workspace_id=tenants.workspace_a, user_id=tenants.user(tenants.bob))
        response = anonymous.request(method, url, json=REQUESTS.get((method, path)))
        assert response.status_code == 401, (method, path)


# ---------------------------------------------------------------- PostgreSQL row-level security


def _connect(url: str) -> psycopg.Connection[tuple[Any, ...]]:
    return psycopg.connect(libpq_url(url))


def _set_context(
    conn: psycopg.Connection[tuple[Any, ...]], user: uuid.UUID | None, org: uuid.UUID | None
) -> None:
    conn.execute(
        "SELECT set_config('app.user_id', %s, true), set_config('app.org_id', %s, true)",
        (str(user) if user else "", str(org) if org else ""),
    )


def test_without_a_context_the_api_role_sees_no_tenant_rows(tenants: Any, database: Any) -> None:
    with _connect(database.app_url) as conn:
        for table in TENANCY_TABLES:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            assert conn.execute(query).fetchone() == (0,), table


def test_the_worker_role_cannot_read_tenancy_tables(database: Any) -> None:
    """The worker only sends email in this milestone; job processing will grant it more."""
    with _connect(database.worker_url) as conn:
        for table in TENANCY_TABLES:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(query)


def test_a_workspace_context_shows_only_that_workspace(tenants: Any, database: Any) -> None:
    with _connect(database.app_url) as conn:
        _set_context(conn, tenants.user(tenants.eve), tenants.workspace_b)
        organizations = {row[0] for row in conn.execute("SELECT id FROM organizations")}
        member_orgs = {
            row[0] for row in conn.execute("SELECT DISTINCT organization_id FROM memberships")
        }
        audit_orgs = {
            row[0] for row in conn.execute("SELECT DISTINCT organization_id FROM audit_events")
        }

    assert organizations == member_orgs == audit_orgs == {tenants.workspace_b}


def test_a_user_context_shows_only_the_users_own_memberships(tenants: Any, database: Any) -> None:
    with _connect(database.app_url) as conn:
        _set_context(conn, tenants.user(tenants.bob), None)
        memberships = {
            (row[0], row[1])
            for row in conn.execute("SELECT organization_id, user_id FROM memberships")
        }

    assert {user for _, user in memberships} == {tenants.user(tenants.bob)}


def test_writes_into_another_workspace_are_refused_by_the_database(
    tenants: Any, database: Any
) -> None:
    with _connect(database.app_url) as conn:
        _set_context(conn, tenants.user(tenants.eve), tenants.workspace_b)
        updated = conn.execute(
            "UPDATE organizations SET name = 'pwned' WHERE id = %s", (tenants.workspace_a,)
        ).rowcount
        deleted = conn.execute(
            "DELETE FROM memberships WHERE organization_id = %s", (tenants.workspace_a,)
        ).rowcount
        assert (updated, deleted) == (0, 0)
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"),
            conn.transaction(),
        ):
            conn.execute(
                "INSERT INTO memberships (organization_id, user_id, role) VALUES (%s, %s, 'owner')",
                (tenants.workspace_a, tenants.user(tenants.eve)),
            )


def test_audit_events_are_append_only_for_the_application(tenants: Any, database: Any) -> None:
    with _connect(database.app_url) as conn:
        _set_context(conn, tenants.user(tenants.alice), tenants.workspace_a)
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege, match=re.escape("audit_events")),
            conn.transaction(),
        ):
            conn.execute("UPDATE audit_events SET action = 'rewritten'")


def test_the_database_refuses_to_leave_a_workspace_without_an_owner(
    tenants: Any, database: Any
) -> None:
    conn = _connect(database.app_url)
    try:
        _set_context(conn, tenants.user(tenants.alice), tenants.workspace_a)
        conn.execute(
            "DELETE FROM memberships WHERE organization_id = %s AND role = 'owner'",
            (tenants.workspace_a,),
        )
        with pytest.raises(psycopg.errors.CheckViolation, match="must keep at least one owner"):
            conn.commit()  # the guard is a deferred constraint trigger: it fires at commit
    finally:
        conn.close()
