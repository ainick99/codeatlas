"""The API and worker against a real, migrated PostgreSQL (skipped without the test database)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from codeatlas.core.config import Settings
from codeatlas.db.engine import create_db_engine
from codeatlas.worker.__main__ import main as worker_main

pytestmark = pytest.mark.db


def test_readiness_is_ready_with_a_migrated_database(app: Any) -> None:
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/readyz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert [(c["name"], c["status"]) for c in body["checks"]] == [
        ("database", "ok"),
        ("migrations", "ok"),
    ]


def test_connections_use_the_app_role_and_identify_themselves(
    make_settings: Any, database: Any
) -> None:
    settings: Settings = make_settings(database_url=SecretStr(database.app_url))
    engine = create_db_engine(settings, application_name="codeatlas-test")
    try:
        with engine.connect() as connection:
            name, user, version = connection.execute(
                text(
                    "SELECT current_setting('application_name'), current_user,"
                    " current_setting('server_version_num')"
                )
            ).one()
    finally:
        engine.dispose()

    assert (name, user) == ("codeatlas-test", "codeatlas_app")
    assert int(version) >= 180000  # PostgreSQL 18 (ADR-0007)


def test_worker_check_passes_with_a_real_database(
    database: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEATLAS_DATABASE_URL", database.worker_url)
    monkeypatch.setenv("CODEATLAS_CSRF_SECRET", "worker-check-secret-" + "c" * 32)

    assert worker_main(["--check"]) == 0
