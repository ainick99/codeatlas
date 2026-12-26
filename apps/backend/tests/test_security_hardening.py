"""Regressions for the security review (docs/security/SECURITY_REVIEW.md)."""

import subprocess
import sys
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from codeatlas.api.app import create_app
from codeatlas.api.middleware import MAX_BODY_BYTES
from codeatlas.api.routes import projects as project_routes
from codeatlas.core.config import Settings
from codeatlas.db.bootstrap import libpq_url
from codeatlas.projects import service as project_service
from codeatlas.storage.scratch import scratch_directory
from codeatlas.worker.retention import delete_expired


def execute(engine: Engine, statement: str, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def scalars(engine: Engine, query: str) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(text(query)).scalars())


# ---------------------------------------------------------------- request bodies and odd values


def test_large_json_bodies_are_refused_before_they_are_parsed(client: Any) -> None:
    url, headers = "/api/v1/auth/login", {"Content-Type": "application/json"}

    def chunks() -> Iterator[bytes]:  # no Content-Length: counted as it arrives
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b" " * 65536

    declared = client.post(url, content=b" " * (MAX_BODY_BYTES + 1), headers=headers)
    streamed = client.post(url, content=chunks(), headers=headers)

    assert (declared.status_code, declared.json()["code"]) == (413, "payload_too_large")
    assert (streamed.status_code, streamed.json()["code"]) == (413, "payload_too_large")


@pytest.mark.db
def test_values_that_cant_be_stored_are_the_requests_fault(tenants: Any, make_client: Any) -> None:
    sign_in = make_client().http.post(
        "/api/v1/auth/login",
        content=b'{"email": "alice@example.test", "password": "\\ud800"}',
        headers={"Content-Type": "application/json"},
    )
    nul = tenants.alice.patch("/api/v1/me", json={"display_name": "a\x00b"})
    cursor = tenants.alice.get(
        f"/api/v1/orgs/{tenants.workspace_a}/audit-events", params={"cursor": "\x00"}
    )

    assert sign_in.status_code == 422, sign_in.text
    assert nul.status_code == 422
    assert cursor.status_code == 422


@pytest.mark.db
def test_nul_characters_in_searches_are_refused(
    tenants: Any, sample_zip: bytes, make_worker: Any
) -> None:
    project = tenants.alice.create_project(tenants.workspace_a)
    done = tenants.alice.upload(tenants.workspace_a, project, sample_zip).json()
    worker = make_worker()
    assert worker.run_job(worker.claim()) == "succeeded"
    base = f"/api/v1/orgs/{tenants.workspace_a}/snapshots/{done['snapshot_id']}"

    for path, name in (("/symbols", "q"), ("/tree", "path"), ("/diagnostics", "code")):
        assert tenants.alice.get(base + path, params={name: "a\x00"}).status_code == 422, path


# ---------------------------------------------------------------- availability


@pytest.mark.db
def test_receiving_an_upload_holds_no_database_connection(
    app: FastAPI, tenants: Any, sample_zip: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body arrives inside the scratch directory's context, as slowly as the client likes."""
    held: list[int] = []

    @contextmanager
    def watched(root: Path, prefix: str) -> Iterator[Path]:
        held.append(app.state.engine.pool.checkedout())
        with scratch_directory(root, prefix) as path:
            yield path

    monkeypatch.setattr(project_routes, "scratch_directory", watched)
    project = tenants.alice.create_project(tenants.workspace_a)

    assert tenants.alice.upload(tenants.workspace_a, project, sample_zip).status_code == 202
    assert held == [0]


@pytest.mark.db
def test_simultaneous_requests_cant_deadlock_the_connection_pool(
    db_settings: Settings, make_client: Any
) -> None:
    """Every request needs a second connection (its rate limit) while it holds the first."""
    small = create_app(db_settings.model_copy(update={"db_pool_size": 1}))  # two with overflow
    client = type(make_client())(small)
    client.sign_up("busy@example.test")
    url = f"/api/v1/orgs/{client.personal_workspace_id()}/projects"
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda n: client.post(url, json={"name": f"P{n}"}), range(6)))
    small.state.engine.dispose()
    small.state.side_engine.dispose()

    assert [answer.status_code for answer in answers] == [201] * 6


@pytest.mark.db
def test_access_lost_while_an_upload_arrives_refuses_it(
    tenants: Any, sample_zip: bytes, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tenants.alice.create_project(tenants.workspace_a)

    @contextmanager
    def removed_meanwhile(root: Path, prefix: str) -> Iterator[Path]:
        execute(
            admin_engine,
            "DELETE FROM memberships WHERE user_id = :user AND organization_id = :org",
            user=tenants.user(tenants.bob),
            org=tenants.workspace_a,
        )
        with scratch_directory(root, prefix) as path:
            yield path

    monkeypatch.setattr(project_routes, "scratch_directory", removed_meanwhile)

    assert tenants.bob.upload(tenants.workspace_a, project, sample_zip).status_code == 404
    assert scalars(admin_engine, "SELECT id FROM source_uploads") == []


@pytest.mark.db
def test_requests_that_start_work_are_limited_per_user(
    tenants: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(project_routes, "PROJECTS_PER_USER_PER_HOUR", 1)
    url = f"/api/v1/orgs/{tenants.workspace_a}/projects"

    assert tenants.alice.post(url, json={"name": "One"}).status_code == 201
    limited = tenants.alice.post(url, json={"name": "Two"})
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
    assert tenants.bob.post(url, json={"name": "Three"}).status_code == 201


@pytest.mark.db
def test_two_projects_racing_for_a_name_conflict_cleanly(
    tenants: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenants.alice.create_project(tenants.workspace_a, "Same")
    monkeypatch.setattr(project_service, "_slug_taken", lambda *_args, **_kwargs: False)

    second = tenants.alice.post(
        f"/api/v1/orgs/{tenants.workspace_a}/projects", json={"name": "Same"}
    )

    assert (second.status_code, second.json()["code"]) == (409, "project_exists")


# ---------------------------------------------------------------- the worker's memory


@pytest.mark.skipif(sys.platform != "linux", reason="uses /proc and prctl")
def test_other_processes_cant_read_the_workers_environment() -> None:
    script = (
        "from codeatlas.worker.sandbox import make_worker_undumpable\n"
        "make_worker_undumpable()\nprint('ready', flush=True)\ninput()\n"
    )
    process = subprocess.Popen(  # noqa: S603 - our own interpreter
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(PermissionError):
            Path(f"/proc/{process.pid}/environ").read_bytes()
    finally:
        process.kill()
        process.communicate()


# ---------------------------------------------------------------- retention


@pytest.mark.db
def test_only_expired_rows_are_deleted(
    tenants: Any, admin_engine: Engine, worker_engine: Engine
) -> None:
    alice, org = tenants.user(tenants.alice), tenants.workspace_a
    for age, email in (("31 days", "old@example.test"), ("29 days", "recent@example.test")):
        execute(
            admin_engine,
            "INSERT INTO invitations (id, organization_id, email, email_normalized, role,"
            " expires_at) VALUES (:id, :org, :email, :email, 'viewer',"
            " now() - cast(:age AS interval))",
            id=uuid.uuid7(),
            org=org,
            email=email,
            age=age,
        )
    execute(
        admin_engine,
        "INSERT INTO sign_in_failures VALUES ('locked', 100, now() - interval '1 year'),"
        " ('stale', 3, now() - interval '31 days'), ('fresh', 3, now())",
    )
    execute(
        admin_engine,
        "UPDATE user_sessions SET revoked_at = now() - interval '31 days' WHERE user_id = :user",
        user=alice,
    )
    execute(admin_engine, "UPDATE email_outbox SET created_at = now() - interval '31 days'")
    execute(admin_engine, "UPDATE email_outbox SET status = 'sent' WHERE user_id = :u", u=alice)

    counts = delete_expired(worker_engine)

    assert counts == {
        "user_sessions": 1,
        "email_outbox": 1,
        "sign_in_failures": 1,
        "invitations": 1,
    }
    assert scalars(admin_engine, "SELECT email FROM invitations") == ["recent@example.test"]
    assert set(scalars(admin_engine, "SELECT account_key FROM sign_in_failures")) == {
        "locked",
        "fresh",
    }
    assert tenants.bob.get("/api/v1/me").status_code == 200  # live sessions are untouched
    assert delete_expired(worker_engine) == {}


@pytest.mark.db
def test_the_worker_cant_reach_rows_that_havent_expired(
    tenants: Any, admin_engine: Engine, database: Any
) -> None:
    execute(
        admin_engine,
        "INSERT INTO invitations (id, organization_id, email, email_normalized, role, expires_at)"
        " VALUES (:id, :org, 'a@example.test', 'a@example.test', 'viewer', now())",
        id=uuid.uuid7(),
        org=tenants.workspace_a,
    )
    with psycopg.connect(libpq_url(database.worker_url)) as conn:
        assert conn.execute("SELECT count(*) FROM invitations").fetchone() == (0,)
        assert conn.execute("DELETE FROM invitations").rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT token_hash FROM user_sessions")


@pytest.mark.db
def test_old_analyses_are_deleted_but_never_for_a_failed_one(
    tenants: Any, sample_zip: bytes, make_worker: Any, admin_engine: Engine, app: FastAPI
) -> None:
    project = tenants.alice.create_project(tenants.workspace_a)
    worker = make_worker(snapshots_per_project=1)

    def analyze() -> str:
        accepted = tenants.alice.upload(tenants.workspace_a, project, sample_zip).json()
        assert worker.run_job(worker.claim()) == "succeeded"
        return str(accepted["snapshot_id"])

    first = analyze()
    failed = tenants.alice.upload(tenants.workspace_a, project, sample_zip).json()
    assert tenants.alice.post(
        f"/api/v1/orgs/{tenants.workspace_a}/jobs/{failed['job']['id']}/cancel"
    ).is_success
    kept = {str(item) for item in scalars(admin_engine, "SELECT id FROM analysis_snapshots")}
    assert kept == {first, failed["snapshot_id"]}

    second = analyze()

    assert [str(i) for i in scalars(admin_engine, "SELECT id FROM analysis_snapshots")] == [second]
    assert "snapshots.pruned" in scalars(admin_engine, "SELECT action FROM audit_events")
    base = f"/api/v1/orgs/{tenants.workspace_a}/snapshots/{second}"
    (symbol,) = tenants.alice.get(base + "/symbols", params={"q": "add"}).json()["items"]
    content = tenants.alice.get(f"{base}/files/{symbol['file']['id']}/content")
    assert content.status_code == 200  # contents still in use are kept
