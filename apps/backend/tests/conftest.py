"""Shared fixtures.

Database tests run against a throwaway database created per test session through
CODEATLAS_TEST_ADMIN_URL (set in the backend-tools container and in CI) and migrated to head.
The application connects as codeatlas_app, so row-level security applies exactly as in
production. Tables are truncated after each test. Without the admin URL, database tests are
skipped (and reported as skipped).
"""

import io
import itertools
import logging
import os
import uuid
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from codeatlas.api.app import create_app
from codeatlas.core.config import Environment, Settings, get_settings, settings_from_values
from codeatlas.db import bootstrap, migrate
from codeatlas.db.roles import APP_ROLE, OWNER_ROLE, WORKER_ROLE

# Nothing listens on port 1, so connections fail fast without touching a real database.
UNREACHABLE_DATABASE_URL = (
    "postgresql+psycopg://codeatlas_app:not-a-real-secret@127.0.0.1:1/codeatlas"
)
TEST_CSRF_SECRET = "test-only-csrf-secret-" + "0" * 32
PUBLIC_ORIGIN = "https://localhost"
STRONG_PASSWORD = "violet-anchor-planet-river-42"

type SettingsFactory = Callable[..., Settings]


@pytest.fixture
def make_settings(tmp_path: Path) -> SettingsFactory:
    """Settings from explicit values only, so the developer's environment can't leak in.

    Argon2 runs with tiny parameters to keep tests fast; production refuses them. Blobs and
    scratch files go to the test's own temporary directory, never the repository's .data.
    """

    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": Environment.TEST,
            "database_url": SecretStr(UNREACHABLE_DATABASE_URL),
            "db_connect_timeout_seconds": 1,
            "csrf_secret": SecretStr(TEST_CSRF_SECRET),
            "public_base_url": PUBLIC_ORIGIN,
            "password_hash_time_cost": 1,
            "password_hash_memory_kib": 64,
            "blob_store_root": tmp_path / "blobs",
            "work_root": tmp_path / "work",
        }
        values.update(overrides)
        return settings_from_values(values)

    return factory


@pytest.fixture
def unreachable_database_url() -> str:
    return UNREACHABLE_DATABASE_URL


@pytest.fixture
def settings(make_settings: SettingsFactory) -> Settings:
    return make_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url="http://localhost") as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _isolate_global_state() -> Iterator[None]:
    """Undo logging configuration and cached settings changed by entry-point tests."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    root.handlers[:] = handlers
    root.setLevel(level)


# ------------------------------------------------------------------ database


@dataclass(frozen=True, slots=True)
class ScratchDatabase:
    name: str
    admin_url: str  # superuser on this database: bypasses RLS, for fixtures and assertions
    owner_url: str
    app_url: str
    worker_url: str


def _role_passwords() -> dict[str, str]:
    names = {
        OWNER_ROLE: "CODEATLAS_DB_OWNER_PASSWORD",
        APP_ROLE: "CODEATLAS_DB_APP_PASSWORD",
        WORKER_ROLE: "CODEATLAS_DB_WORKER_PASSWORD",
    }
    missing = [variable for variable in names.values() if not os.environ.get(variable)]
    if missing:
        pytest.fail(f"database tests need {', '.join(missing)} (see .env.example)")
    return {role: os.environ[variable] for role, variable in names.items()}


@pytest.fixture(scope="session")
def test_database() -> Iterator[ScratchDatabase]:
    admin_url = os.environ.get("CODEATLAS_TEST_ADMIN_URL")
    if not admin_url:
        reason = "CODEATLAS_TEST_ADMIN_URL is not set; run tests with `pnpm test:py`"
        if os.environ.get("CI"):
            pytest.fail(reason)  # CI must never pass by skipping the database tests
        pytest.skip(reason)
    passwords = _role_passwords()
    name = f"codeatlas_test_{uuid.uuid4().hex[:10]}"
    base = make_url(admin_url)

    def url_for(role: str) -> str:
        return base.set(username=role, password=passwords[role], database=name).render_as_string(
            hide_password=False
        )

    bootstrap.ensure_roles(
        admin_url, [bootstrap.RoleLogin(role, password) for role, password in passwords.items()]
    )
    bootstrap.ensure_database(admin_url, name)
    try:
        migrate.upgrade(url_for(OWNER_ROLE))
        yield ScratchDatabase(
            name=name,
            admin_url=base.set(database=name).render_as_string(hide_password=False),
            owner_url=url_for(OWNER_ROLE),
            app_url=url_for(APP_ROLE),
            worker_url=url_for(WORKER_ROLE),
        )
    finally:
        bootstrap.drop_database(admin_url, name)


@pytest.fixture
def database(test_database: ScratchDatabase) -> Iterator[ScratchDatabase]:
    """The session database, emptied after each test."""
    yield test_database
    with psycopg.connect(bootstrap.libpq_url(test_database.admin_url), autocommit=True) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
            )
        ]
        conn.execute(
            sql.SQL("TRUNCATE {} CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(table) for table in tables)
            )
        )


@pytest.fixture
def admin_engine(database: ScratchDatabase) -> Iterator[Engine]:
    """Superuser engine on the test database (bypasses RLS)."""
    engine = create_engine(database.admin_url, poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def db_settings(make_settings: SettingsFactory, database: ScratchDatabase) -> Settings:
    return make_settings(database_url=SecretStr(database.app_url))


@pytest.fixture
def app(db_settings: Settings) -> Iterator[FastAPI]:
    application = create_app(db_settings)
    yield application
    application.state.engine.dispose()
    application.state.side_engine.dispose()


# ------------------------------------------------------------------ API clients

_client_addresses = (f"198.51.100.{n}" for n in itertools.cycle(range(1, 255)))


class ApiClient:
    """A browser-like client: keeps the session cookie and sends Origin and the CSRF token."""

    def __init__(self, application: FastAPI, *, ip: str | None = None) -> None:
        self.http = TestClient(
            application,
            base_url=PUBLIC_ORIGIN,
            headers={"Origin": PUBLIC_ORIGIN},
            client=(ip or next(_client_addresses), 50000),
        )
        self.csrf_token: str | None = None
        self.user_id: uuid.UUID | None = None
        self.email: str | None = None

    def request(self, method: str, url: str, **kwargs: Any) -> httpx2.Response:
        headers = dict(kwargs.pop("headers", None) or {})
        if self.csrf_token and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.http.request(method, url, headers=headers, **kwargs)

    def get(self, url: str, **kwargs: Any) -> httpx2.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx2.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> httpx2.Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> httpx2.Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx2.Response:
        return self.request("DELETE", url, **kwargs)

    def _remember(self, response: httpx2.Response) -> dict[str, Any]:
        body: dict[str, Any] = response.json()
        self.csrf_token = body["csrf_token"]
        self.user_id = uuid.UUID(body["user"]["id"])
        self.email = body["user"]["email"]
        return body

    def sign_up(
        self, email: str, *, display_name: str = "Test User", password: str = STRONG_PASSWORD
    ) -> dict[str, Any]:
        response = self.post(
            "/api/v1/auth/signup",
            json={"email": email, "display_name": display_name, "password": password},
        )
        assert response.status_code == 201, response.text
        return self._remember(response)

    def sign_in(self, email: str, password: str = STRONG_PASSWORD) -> httpx2.Response:
        response = self.post("/api/v1/auth/login", json={"email": email, "password": password})
        if response.status_code == 200:
            self._remember(response)
        return response

    def personal_workspace_id(self) -> uuid.UUID:
        workspaces = self.get("/api/v1/orgs").json()
        return uuid.UUID(workspaces[0]["id"])

    def create_project(self, workspace_id: uuid.UUID, name: str = "Demo") -> uuid.UUID:
        response = self.post(f"/api/v1/orgs/{workspace_id}/projects", json={"name": name})
        assert response.status_code == 201, response.text
        return uuid.UUID(response.json()["id"])

    def upload(
        self,
        workspace_id: uuid.UUID,
        project_id: uuid.UUID,
        content: bytes,
        *,
        key: str | None = None,
        content_type: str = "application/zip",
        filename: str = "repo.zip",
    ) -> httpx2.Response:
        headers = {"Content-Type": content_type}
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.post(
            f"/api/v1/orgs/{workspace_id}/projects/{project_id}/uploads",
            params={"filename": filename},
            content=content,
            headers=headers,
        )


type ClientFactory = Callable[..., ApiClient]


@pytest.fixture
def make_client(app: FastAPI) -> Iterator[ClientFactory]:
    clients: list[ApiClient] = []

    def factory(*, ip: str | None = None) -> ApiClient:
        api_client = ApiClient(app, ip=ip)
        clients.append(api_client)
        return api_client

    yield factory
    for api_client in clients:
        api_client.http.close()


def add_member(engine: Engine, workspace_id: uuid.UUID, user_id: uuid.UUID, role: str) -> None:
    """Adds a membership directly; test_invitations_api.py covers joining by invitation."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO memberships (organization_id, user_id, role) "
                "VALUES (:workspace, :user, :role)"
            ),
            {"workspace": workspace_id, "user": user_id, "role": role},
        )


@dataclass(frozen=True, slots=True)
class Tenants:
    """Workspace A (alice owner, dave admin, bob member, carol viewer) and B (eve owner)."""

    alice: ApiClient
    dave: ApiClient
    bob: ApiClient
    carol: ApiClient
    eve: ApiClient
    workspace_a: uuid.UUID
    workspace_b: uuid.UUID

    def user(self, client: ApiClient) -> uuid.UUID:
        assert client.user_id is not None
        return client.user_id


@pytest.fixture
def tenants(make_client: ClientFactory, admin_engine: Engine) -> Tenants:
    clients = {name: make_client() for name in ("alice", "dave", "bob", "carol", "eve")}
    for name, api_client in clients.items():
        api_client.sign_up(f"{name}@example.test", display_name=name.title())
    workspace_a = clients["alice"].personal_workspace_id()
    workspace_b = clients["eve"].personal_workspace_id()
    for name, role in (("dave", "admin"), ("bob", "member"), ("carol", "viewer")):
        user_id = clients[name].user_id
        assert user_id is not None
        add_member(admin_engine, workspace_a, user_id, role)
    return Tenants(workspace_a=workspace_a, workspace_b=workspace_b, **clients)


# ------------------------------------------------------------------ archives and the worker


def zip_bytes(entries: dict[str, bytes]) -> bytes:
    """A small, deterministic ZIP archive (test data built in memory, never committed)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


SAMPLE_REPOSITORY = {
    "repo/README.md": b"# Sample\n",
    "repo/src/app.py": b"print('hello')\n",
    "repo/src/util.py": b"def add(a, b):\n    return a + b\n",
}


@pytest.fixture
def sample_zip() -> bytes:
    return zip_bytes(SAMPLE_REPOSITORY)


@pytest.fixture
def worker_engine(database: ScratchDatabase) -> Iterator[Engine]:
    engine = create_engine(database.worker_url, poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def make_worker(
    app: FastAPI, make_settings: SettingsFactory, worker_engine: Engine, database: ScratchDatabase
) -> Callable[..., Any]:
    """A worker connected as the worker role, sharing the app's blob store and scratch root."""
    from codeatlas.email.sender import InMemoryEmailSender
    from codeatlas.worker.runner import Worker

    def factory(worker_id: str | None = None, **overrides: Any) -> Worker:
        settings = make_settings(database_url=SecretStr(database.worker_url), **overrides)
        return Worker(
            settings,
            worker_engine,
            sender=InMemoryEmailSender(),
            blobs=app.state.blobs,
            worker_id=worker_id,
        )

    return factory


# ---------------------------------------------------------------- analyzed fixture repositories

REPOSITORIES = (
    Path(__file__).resolve().parents[3] / "analysis" / "tests" / "fixtures" / "repositories"
)
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def deterministic_zip(files: dict[str, bytes]) -> bytes:
    """A ZIP with fixed timestamps and order, so the same files give the same archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])
    return buffer.getvalue()


@pytest.fixture
def repository_zip() -> Callable[[str], bytes]:
    """An analysis fixture repository (analysis/tests/fixtures/repositories/<name>) as a ZIP."""

    def build(name: str) -> bytes:
        root = REPOSITORIES / name
        return deterministic_zip(
            {
                path.relative_to(root).as_posix(): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            }
        )

    return build


@dataclass(frozen=True)
class AnalyzedSnapshot:
    workspace: uuid.UUID
    project: str
    snapshot: str
    client: ApiClient

    @property
    def base(self) -> str:
        return f"/api/v1/orgs/{self.workspace}/snapshots/{self.snapshot}"

    def get(self, suffix: str = "", **params: Any) -> Any:
        response = self.client.get(self.base + suffix, params=params)
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def analyze_archive(tenants: Tenants, make_worker: Any) -> Callable[..., AnalyzedSnapshot]:
    """Upload an archive to a new project in workspace A (or B for eve) and run its analysis."""

    def run(content: bytes, name: str, *, owner: str = "alice") -> AnalyzedSnapshot:
        client: ApiClient = getattr(tenants, owner)
        workspace = tenants.workspace_a if owner == "alice" else tenants.workspace_b
        project = client.create_project(workspace, name)
        accepted = client.upload(workspace, project, content)
        assert accepted.status_code == 202, accepted.text
        worker = make_worker()
        job = worker.claim()
        assert job is not None
        assert worker.run_job(job) == "succeeded"
        return AnalyzedSnapshot(workspace, str(project), accepted.json()["snapshot_id"], client)

    return run


@pytest.fixture
def make_zip() -> Callable[[dict[str, bytes]], bytes]:
    return deterministic_zip
