"""Tenant isolation (ADR-0008; PRD AC-2): through the API, and directly in PostgreSQL as the
application roles, so a missing filter in application code would still be caught."""

import re
import uuid
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from psycopg import sql

from codeatlas.db.bootstrap import libpq_url

pytestmark = pytest.mark.db

WORKSPACE_PREFIX = "/api/v1/orgs/{workspace_id}"
TENANT_TABLES = (
    "organizations",
    "memberships",
    "audit_events",
    "projects",
    "source_uploads",
    "analysis_snapshots",
    "jobs",
    "blobs",
    "snapshot_directories",
    "snapshot_files",
    "symbols",
    "dependency_edges",
    "symbol_references",
    "diagnostics",
    "documents",
    "ai_settings",
    "ai_requests",
    "github_installations",
    "github_connections",
    "github_pull_requests",
    "github_link_states",
    "invitations",
)

ORG = "/api/v1/orgs/{workspace_id}"
PROJECT = ORG + "/projects/{project_id}"
JOB = ORG + "/jobs/{job_id}"
SNAPSHOT = ORG + "/snapshots/{snapshot_id}"
DOCUMENT = ORG + "/documents/{document_id}"
ZIP_BODY = "sample zip"  # replaced by the sample archive at run time

# One valid request per workspace-scoped route, aimed at real rows of workspace A, so it would
# succeed for a member: the only reason left for refusal is the membership check.
REQUESTS: dict[tuple[str, str], dict[str, Any]] = {
    ("GET", ORG): {},
    ("PATCH", ORG): {"json": {"name": "Taken over"}},
    ("GET", ORG + "/members"): {},
    ("PATCH", ORG + "/members/{user_id}"): {"json": {"role": "viewer"}},
    ("DELETE", ORG + "/members/{user_id}"): {},
    ("GET", ORG + "/invitations"): {},
    ("POST", ORG + "/invitations"): {"json": {"email": "new@example.test", "role": "viewer"}},
    ("DELETE", ORG + "/invitations/{invitation_id}"): {},
    ("GET", ORG + "/projects"): {},
    ("POST", ORG + "/projects"): {"json": {"name": "Intruder"}},
    ("GET", PROJECT): {},
    ("PATCH", PROJECT): {"json": {"name": "Renamed"}},
    ("DELETE", PROJECT): {},
    ("GET", PROJECT + "/uploads"): {},
    ("POST", PROJECT + "/uploads"): {
        "content": ZIP_BODY,
        "headers": {"Content-Type": "application/zip"},
    },
    ("GET", PROJECT + "/activity"): {},
    ("GET", JOB): {},
    ("POST", JOB + "/cancel"): {},
    ("POST", JOB + "/retry"): {},
    ("GET", ORG + "/audit-events"): {},
    ("GET", PROJECT + "/snapshots"): {},
    ("GET", SNAPSHOT): {},
    ("GET", SNAPSHOT + "/tree"): {},
    ("GET", SNAPSHOT + "/files/{file_id}"): {},
    ("GET", SNAPSHOT + "/files/{file_id}/content"): {},
    ("GET", SNAPSHOT + "/symbols"): {"params": {"q": "add"}},
    ("GET", SNAPSHOT + "/symbols/{symbol_id}"): {},
    ("GET", SNAPSHOT + "/diagnostics"): {},
    ("GET", SNAPSHOT + "/graph"): {"params": {"level": "file"}},
    ("GET", SNAPSHOT + "/impact"): {"params": {"file": "{file_id}"}},
    ("POST", SNAPSHOT + "/documents"): {},
    ("GET", SNAPSHOT + "/documents"): {},
    ("GET", DOCUMENT): {},
    ("GET", DOCUMENT + "/export"): {"params": {"format": "md"}},
    ("GET", ORG + "/ai"): {},
    ("PUT", ORG + "/ai"): {"json": {"enabled": False}},
    ("POST", SNAPSHOT + "/files/{file_id}/explanations"): {},
    # GitHub (Milestone 9): membership is checked before anything about GitHub, so placeholder
    # installation IDs and numbers are enough to prove outsiders get 404.
    ("GET", ORG + "/github"): {},
    ("POST", ORG + "/github/link"): {},
    ("DELETE", ORG + "/github/installations/{installation_id}"): {},
    ("GET", ORG + "/github/installations/{installation_id}/repositories"): {},
    ("GET", PROJECT + "/github"): {},
    ("PUT", PROJECT + "/github"): {
        "json": {"installation_id": str(uuid.UUID(int=1)), "repository_id": 1}
    },
    ("PATCH", PROJECT + "/github"): {"json": {"sync_default_branch": False}},
    ("DELETE", PROJECT + "/github"): {},
    ("POST", PROJECT + "/github/sync"): {},
    ("GET", PROJECT + "/pull-requests"): {},
    ("GET", PROJECT + "/pull-requests/{number}"): {},
    ("POST", PROJECT + "/pull-requests/{number}/analyze"): {},
}


@dataclass(frozen=True)
class WorkspaceRows:
    project_id: uuid.UUID
    job_id: uuid.UUID
    snapshot_id: uuid.UUID
    file_id: uuid.UUID
    symbol_id: uuid.UUID
    document_id: uuid.UUID


UNANALYZED = uuid.UUID(int=0)  # stands in when the route under test needs no snapshot


def _needs_snapshot(request: pytest.FixtureRequest) -> bool:
    callspec = getattr(request.node, "callspec", None)
    path = callspec.params.get("path") if callspec is not None else None
    return path is None or "{snapshot_id}" in path or "{document_id}" in path


@pytest.fixture
def rows_a(
    request: pytest.FixtureRequest, tenants: Any, sample_zip: bytes, make_worker: Any
) -> WorkspaceRows:
    """In workspace A: an analyzed snapshot with a file and a symbol (only for tests that reach
    snapshot routes: analyzing takes a few seconds), then a project whose analysis job is still
    queued (created last, so the worker can't have picked it up)."""
    snapshot_id = file_id = symbol_id = document_id = UNANALYZED
    if _needs_snapshot(request):
        snapshot_id, file_id, symbol_id, document_id = _analyzed_snapshot(
            tenants, sample_zip, make_worker
        )
    project_id = tenants.alice.create_project(tenants.workspace_a, "Secret project")
    accepted = tenants.alice.upload(tenants.workspace_a, project_id, sample_zip)
    assert accepted.status_code == 202, accepted.text
    return WorkspaceRows(
        project_id,
        uuid.UUID(accepted.json()["job"]["id"]),
        snapshot_id,
        file_id,
        symbol_id,
        document_id,
    )


def _analyzed_snapshot(
    tenants: Any, sample_zip: bytes, make_worker: Any
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    analyzed = tenants.alice.create_project(tenants.workspace_a, "Analyzed project")
    done = tenants.alice.upload(tenants.workspace_a, analyzed, sample_zip)
    assert done.status_code == 202, done.text
    worker = make_worker()
    job = worker.claim()
    assert job is not None
    assert worker.run_job(job) == "succeeded"
    snapshot_id = done.json()["snapshot_id"]
    base = f"/api/v1/orgs/{tenants.workspace_a}/snapshots/{snapshot_id}"
    (symbol,) = tenants.alice.get(base + "/symbols", params={"q": "add"}).json()["items"]
    queued = tenants.alice.post(base + "/documents")
    assert queued.status_code == 202, queued.text
    job = worker.claim()
    assert job is not None
    assert worker.run_job(job) == "succeeded"
    generated = tenants.alice.post(base + "/documents")
    assert generated.status_code == 200, generated.text
    return (
        uuid.UUID(snapshot_id),
        uuid.UUID(symbol["file"]["id"]),
        uuid.UUID(symbol["id"]),
        uuid.UUID(generated.json()["document"]["id"]),
    )


def request_for(
    tenants: Any, rows: WorkspaceRows, sample_zip: bytes, method: str, path: str
) -> tuple[str, dict[str, Any]]:
    names = {
        "workspace_id": tenants.workspace_a,
        "user_id": tenants.user(tenants.bob),
        "project_id": rows.project_id,
        "job_id": rows.job_id,
        "snapshot_id": rows.snapshot_id,
        "file_id": rows.file_id,
        "symbol_id": rows.symbol_id,
        "document_id": rows.document_id,
        "installation_id": uuid.UUID(int=1),
        "invitation_id": uuid.UUID(int=1),
        "number": 1,
    }
    url = path.format(**names)
    kwargs = dict(REQUESTS[(method, path)])
    if "params" in kwargs:
        kwargs["params"] = {key: value.format(**names) for key, value in kwargs["params"].items()}
    if kwargs.get("content") == ZIP_BODY:
        kwargs["content"] = sample_zip
    return url, kwargs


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
    tenants: Any, rows_a: WorkspaceRows, sample_zip: bytes, method: str, path: str
) -> None:
    url, kwargs = request_for(tenants, rows_a, sample_zip, method, path)

    response = tenants.eve.request(method, url, **kwargs)

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "not_found"
    # Nothing changed for the members of workspace A.
    workspace = tenants.bob.get(f"/api/v1/orgs/{tenants.workspace_a}").json()
    project = tenants.bob.get(f"/api/v1/orgs/{tenants.workspace_a}/projects/{rows_a.project_id}")
    job = tenants.bob.get(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{rows_a.job_id}").json()
    assert workspace["name"] == "Alice's workspace"
    assert project.json()["name"] == "Secret project"
    assert job["status"] == "queued"
    assert not job["cancel_requested"]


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
    make_client: Any, tenants: Any, rows_a: WorkspaceRows, sample_zip: bytes
) -> None:
    anonymous = make_client()
    for method, path in sorted(REQUESTS):
        url, kwargs = request_for(tenants, rows_a, sample_zip, method, path)
        assert anonymous.request(method, url, **kwargs).status_code == 401, (method, path)
    for path in ("/api/v1/orgs", "/api/v1/me"):
        assert anonymous.get(path).status_code == 401, path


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
        for table in TENANT_TABLES:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            assert conn.execute(query).fetchone() == (0,), table


def test_the_worker_role_cannot_read_workspaces_or_memberships(database: Any) -> None:
    """The worker never needs to know who belongs where."""
    with _connect(database.worker_url) as conn:
        for table in ("organizations", "memberships"):
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(query)


def test_without_a_job_context_the_worker_sees_no_tenant_rows(tenants: Any, database: Any) -> None:
    """Outside a job's workspace context, only the queue itself is visible to the worker."""
    with _connect(database.worker_url) as conn:
        for table in ("audit_events", "projects", "source_uploads", "analysis_snapshots"):
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            assert conn.execute(query).fetchone() == (0,), table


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
