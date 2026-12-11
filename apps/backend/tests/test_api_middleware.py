import re

import pytest
from fastapi.testclient import TestClient


def test_generates_a_request_id_when_none_is_sent(client: TestClient) -> None:
    response = client.get("/api/healthz")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_keeps_a_well_formed_request_id_from_the_edge(client: TestClient) -> None:
    request_id = "6f1c2c4e-6f9b-4a8e-9a43-1f2d3c4b5a69"

    response = client.get("/api/healthz", headers={"X-Request-ID": request_id})

    assert response.headers["x-request-id"] == request_id


@pytest.mark.parametrize(
    "bad_id", ["short", "x" * 65, "line\\nbreak", "<script>", "a b c d e f g h"]
)
def test_replaces_malformed_request_ids(client: TestClient, bad_id: str) -> None:
    response = client.get("/api/healthz", headers={"X-Request-ID": bad_id})

    assert response.headers["x-request-id"] != bad_id
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_adds_security_headers(client: TestClient) -> None:
    response = client.get("/api/healthz")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
    assert "server" not in response.headers


def test_rejects_untrusted_host_headers(client: TestClient) -> None:
    response = client.get("/api/healthz", headers={"Host": "evil.example"})

    assert response.status_code == 400
    assert "x-request-id" in response.headers
