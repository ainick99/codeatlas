import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from codeatlas import __version__
from codeatlas.db.migrate import head_revision


def test_healthz_reports_ok_and_version(client: TestClient) -> None:
    response = client.get("/api/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_readyz_is_not_ready_when_the_database_is_unreachable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(_engine: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("password=hunter2 refused"))

    monkeypatch.setattr("codeatlas.api.routes.health.ping_database", failing)
    monkeypatch.setattr("codeatlas.api.routes.health.schema_revision", failing)

    response = client.get("/api/readyz")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert [(c["name"], c["status"], c["error_type"]) for c in body["checks"]] == [
        ("database", "error", "OperationalError"),
        ("migrations", "error", "OperationalError"),
    ]
    # Only error types are exposed, never driver messages that can hold connection details.
    assert "hunter2" not in response.text


def test_readyz_is_not_ready_when_migrations_are_behind(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codeatlas.api.routes.health.ping_database", lambda _engine: None)
    monkeypatch.setattr("codeatlas.api.routes.health.schema_revision", lambda _engine: "0000")

    response = client.get("/api/readyz")

    assert response.status_code == 503
    assert response.json()["checks"][1] == {
        "name": "migrations",
        "status": "error",
        "duration_ms": response.json()["checks"][1]["duration_ms"],
        "error_type": "SchemaOutOfDateError",
    }


def test_readyz_is_ready_when_the_database_answers_at_head(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codeatlas.api.routes.health.ping_database", lambda _engine: None)
    monkeypatch.setattr(
        "codeatlas.api.routes.health.schema_revision", lambda _engine: head_revision()
    )

    response = client.get("/api/readyz")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
