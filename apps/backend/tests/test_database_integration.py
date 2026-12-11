"""Tests against a real PostgreSQL (the Compose service locally, a service container in CI).

They are skipped, and reported as skipped, when CODEATLAS_TEST_DATABASE_URL is not set.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from codeatlas.api.app import create_app
from codeatlas.core.config import Settings
from codeatlas.db.engine import create_db_engine
from codeatlas.worker.__main__ import main as worker_main

type SettingsFactory = Callable[..., Settings]

pytestmark = pytest.mark.db


def test_readiness_is_ready_with_a_real_database(
    make_settings: SettingsFactory, database_url: str
) -> None:
    app = create_app(make_settings(database_url=SecretStr(database_url)))

    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/readyz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert [(check["name"], check["status"], check["error_type"]) for check in body["checks"]] == [
        ("database", "ok", None)
    ]


def test_connections_identify_the_application(
    make_settings: SettingsFactory, database_url: str
) -> None:
    engine = create_db_engine(
        make_settings(database_url=SecretStr(database_url)), application_name="codeatlas-test"
    )
    try:
        with engine.connect() as connection:
            name = connection.execute(
                text("SELECT current_setting('application_name')")
            ).scalar_one()
            version = connection.execute(text("SHOW server_version_num")).scalar_one()
    finally:
        engine.dispose()

    assert name == "codeatlas-test"
    assert int(version) >= 180000  # PostgreSQL 18 (ADR-0007)


def test_worker_check_passes_with_a_real_database(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEATLAS_DATABASE_URL", database_url)

    assert worker_main(["--check"]) == 0
