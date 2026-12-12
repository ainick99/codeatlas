"""Sensitive fields are never returned (PRD AC-5; threat model T-API-2)."""

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from codeatlas.api.app import create_app
from codeatlas.core.config import Settings

SENSITIVE_NAME = re.compile(r"password|hash|secret|token", re.IGNORECASE)
INTENDED = {
    "csrf_token",  # returned on purpose: the client must echo it in X-CSRF-Token
    # Language-model token counts (ADR-0014), not credentials; named schema by schema.
    "AiStatusOut.monthly_token_budget",
    "AiStatusOut.tokens_used",
}


def _refs(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            yield ref.rsplit("/", 1)[-1]
        for value in node.values():
            yield from _refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _refs(value)


def response_schemas(openapi: dict[str, Any]) -> set[str]:
    """Every component schema reachable from any response."""
    components = openapi["components"]["schemas"]
    pending = [
        name
        for operations in openapi["paths"].values()
        for operation in operations.values()
        for name in _refs(operation.get("responses", {}))
    ]
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending.extend(_refs(components[name]))
    return seen


def test_no_response_schema_has_a_sensitive_field(settings: Settings) -> None:
    openapi = create_app(settings).openapi()
    schemas = openapi["components"]["schemas"]

    exposed = [
        f"{name}.{field}"
        for name in response_schemas(openapi)
        for field in schemas[name].get("properties", {})
        if SENSITIVE_NAME.search(field)
        and field not in INTENDED
        and f"{name}.{field}" not in INTENDED
    ]

    assert "SessionOut" in response_schemas(openapi)  # the check really walks the responses
    assert exposed == []


@pytest.mark.db
def test_response_bodies_never_contain_hashes_or_the_session_token(
    app: FastAPI, make_client: Any, admin_engine: Engine
) -> None:
    client = make_client()
    signup = client.post(
        "/api/v1/auth/signup",
        json={
            "email": "secrets@example.test",
            "display_name": "S",
            "password": "violet-anchor-planet-river-42",
        },
    )
    session_token = signup.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
    client.csrf_token = signup.json()["csrf_token"]
    workspace = client.get("/api/v1/orgs").json()[0]["id"]
    responses = [
        signup,
        client.sign_in("secrets@example.test", "violet-anchor-planet-river-42"),
        client.get("/api/v1/auth/session"),
        client.get("/api/v1/me"),
        client.get("/api/v1/me/sessions"),
        client.get("/api/v1/orgs"),
        client.get(f"/api/v1/orgs/{workspace}/members"),
    ]
    with admin_engine.connect() as connection:
        password_hash = connection.execute(text("SELECT password_hash FROM users")).scalar_one()
        token_hashes = [
            bytes(h).hex()
            for h in connection.execute(text("SELECT token_hash FROM user_sessions")).scalars()
        ]

    for response in responses:
        assert response.status_code in {200, 201}, response.text
        assert password_hash not in response.text
        assert "$argon2" not in response.text
        assert session_token not in response.text
        assert not any(token_hash in response.text for token_hash in token_hashes)
