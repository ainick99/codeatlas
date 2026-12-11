import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from codeatlas import __version__


def test_healthz_reports_ok_and_version(client: TestClient) -> None:
    response = client.get("/api/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_readyz_is_not_ready_when_the_database_is_unreachable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_ping(_engine: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("password=hunter2 refused"))

    monkeypatch.setattr("codeatlas.api.routes.health.ping_database", failing_ping)

    response = client.get("/api/readyz")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"][0]["name"] == "database"
    assert body["checks"][0]["status"] == "error"
    assert body["checks"][0]["error_type"] == "OperationalError"
    # Only the error type is exposed, never driver messages that can hold connection details.
    assert "hunter2" not in response.text


def test_readyz_is_ready_when_the_database_answers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codeatlas.api.routes.health.ping_database", lambda _engine: None)

    response = client.get("/api/readyz")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
