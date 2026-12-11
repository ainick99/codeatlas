"""Accounts and sessions (PRD FR-AUTH, AC-4; threat model T-AUTH-*)."""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from codeatlas.core.config import Settings

pytestmark = pytest.mark.db

COOKIE = "__Host-codeatlas_session"
OTHER_PASSWORD = "copper-meadow-lantern-orbit-77"

type ClientFactory = Callable[..., Any]


def scalar(engine: Engine, query: str, **params: object) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query), params).scalar()


def without_request_id(body: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in body.items() if key != "request_id"}


def test_sign_up_sets_a_hardened_session_cookie(make_client: ClientFactory) -> None:
    client = make_client()

    response = client.post(
        "/api/v1/auth/signup",
        json={
            "email": "Jane@Example.test",
            "display_name": "Jane",
            "password": "violet-anchor-planet-river-42",
        },
    )

    assert response.status_code == 201
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert attribute.lower() in cookie.lower()
    assert "domain=" not in cookie.lower()
    body = response.json()
    assert body["user"]["email"] == "Jane@Example.test"
    assert body["user"]["email_verified"] is False
    assert len(body["csrf_token"]) >= 40


def test_sign_up_creates_a_personal_workspace_and_queues_verification(
    make_client: ClientFactory, admin_engine: Engine
) -> None:
    client = make_client()
    client.sign_up("owner@example.test", display_name="Olive")

    workspaces = client.get("/api/v1/orgs").json()

    assert [(w["name"], w["role"]) for w in workspaces] == [("Olive's workspace", "owner")]
    assert (
        scalar(admin_engine, "SELECT count(*) FROM email_outbox WHERE kind = 'email_verification'")
        == 1
    )
    assert (
        scalar(admin_engine, "SELECT count(*) FROM audit_events WHERE action = 'workspace.created'")
        == 1
    )


def test_sign_up_rejects_duplicate_addresses_case_insensitively(make_client: ClientFactory) -> None:
    make_client().sign_up("dup@example.test")

    response = make_client().post(
        "/api/v1/auth/signup",
        json={"email": "DUP@example.test", "display_name": "Dup", "password": OTHER_PASSWORD},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


def test_sign_up_rejects_weak_passwords_with_reasons(make_client: ClientFactory) -> None:
    response = make_client().post(
        "/api/v1/auth/signup",
        json={"email": "weak@example.test", "display_name": "Weak", "password": "passwordpassword"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "weak_password"
    assert {error["type"] for error in body["errors"]} == {"common"}


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://localhost"},
    ],
)
def test_sign_up_and_sign_in_reject_cross_site_requests(
    make_client: ClientFactory, headers: dict[str, str]
) -> None:
    client = make_client()
    for path, payload in (
        (
            "/api/v1/auth/signup",
            {"email": "x@example.test", "display_name": "X", "password": OTHER_PASSWORD},
        ),
        ("/api/v1/auth/login", {"email": "x@example.test", "password": OTHER_PASSWORD}),
    ):
        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 403
        assert response.json()["code"] == "cross_site_request"


def test_requests_without_origin_or_fetch_metadata_are_rejected(make_client: ClientFactory) -> None:
    client = make_client()
    client.http.headers.pop("Origin")

    response = client.post(
        "/api/v1/auth/login", json={"email": "x@example.test", "password": "x" * 20}
    )

    assert response.status_code == 403


def test_sign_in_failures_look_identical_for_unknown_accounts(make_client: ClientFactory) -> None:
    make_client().sign_up("known@example.test")

    wrong_password = make_client().sign_in("known@example.test", OTHER_PASSWORD)
    unknown_email = make_client().sign_in("nobody@example.test", OTHER_PASSWORD)

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert without_request_id(wrong_password.json()) == without_request_id(unknown_email.json())
    assert "set-cookie" not in wrong_password.headers


def test_failed_and_successful_sign_ins_are_recorded(
    make_client: ClientFactory, admin_engine: Engine
) -> None:
    make_client().sign_up("events@example.test")
    client = make_client()

    client.sign_in("events@example.test", OTHER_PASSWORD)
    client.sign_in("events@example.test")

    events = scalar(
        admin_engine,
        "SELECT string_agg(event_type, ',' ORDER BY created_at) FROM security_events "
        "WHERE event_type LIKE 'login%'",
    )
    assert events == "login_failed,login_succeeded"


def test_sign_in_is_rate_limited_per_account(
    make_client: ClientFactory, db_settings: Settings
) -> None:
    """The fixed window bounds every attempt on an account, successful ones included. Failed
    attempts also trigger progressive delays (test_sign_in_delays.py)."""
    make_client().sign_up("target@example.test")
    attacker = make_client()

    for _ in range(db_settings.rate_limit_login_per_account):
        assert attacker.sign_in("target@example.test").status_code == 200
    blocked = attacker.sign_in("target@example.test")

    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert 1 <= int(blocked.headers["retry-after"]) <= 15 * 60


def test_signing_in_always_issues_a_fresh_session(make_client: ClientFactory) -> None:
    """Session fixation (T-AUTH-3): a cookie the client already holds is never reused."""
    client = make_client()
    client.sign_up("fixation@example.test")
    before = client.http.cookies.get(COOKIE)

    client.sign_in("fixation@example.test")
    after = client.http.cookies.get(COOKIE)

    assert before
    assert after
    assert before != after


def test_session_endpoint_and_sign_out(make_client: ClientFactory) -> None:
    client = make_client()
    client.sign_up("session@example.test")

    assert client.get("/api/v1/auth/session").status_code == 200
    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    assert client.get("/api/v1/auth/session").status_code == 401


@pytest.mark.parametrize(
    "expire",
    [
        "UPDATE user_sessions SET expires_at = now() - interval '1 minute'",
        "UPDATE user_sessions SET last_seen_at = now() - interval '73 hours'",
        "UPDATE user_sessions SET revoked_at = now()",
        "UPDATE users SET disabled_at = now()",
    ],
    ids=["absolute-expiry", "idle-expiry", "revoked", "user-disabled"],
)
def test_expired_revoked_or_disabled_sessions_are_rejected(
    make_client: ClientFactory, admin_engine: Engine, expire: str
) -> None:
    client = make_client()
    client.sign_up("expire@example.test")
    with admin_engine.begin() as connection:
        connection.execute(text(expire))

    response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@pytest.mark.parametrize("cookie", [None, "", "malformed value!", "A" * 43])
def test_missing_or_unknown_session_cookies_are_rejected(
    make_client: ClientFactory, cookie: str | None
) -> None:
    client = make_client()
    headers = {} if cookie is None else {"Cookie": f"{COOKIE}={cookie}"}

    assert client.get("/api/v1/me", headers=headers).status_code == 401


def test_unsafe_requests_need_the_session_csrf_token(make_client: ClientFactory) -> None:
    alice, bob = make_client(), make_client()
    alice.sign_up("alice-csrf@example.test")
    bob.sign_up("bob-csrf@example.test")
    payload = {"display_name": "Renamed"}

    missing = alice.http.patch("/api/v1/me", json=payload)
    wrong = alice.http.patch("/api/v1/me", json=payload, headers={"X-CSRF-Token": "x" * 43})
    other_session = alice.http.patch(
        "/api/v1/me", json=payload, headers={"X-CSRF-Token": bob.csrf_token or ""}
    )
    cross_site = alice.patch("/api/v1/me", json=payload, headers={"Sec-Fetch-Site": "cross-site"})
    valid = alice.patch("/api/v1/me", json=payload)

    for response in (missing, wrong, other_session):
        assert response.status_code == 403
        assert response.json()["code"] == "csrf_token_invalid"
    assert cross_site.status_code == 403
    assert valid.status_code == 200
    assert valid.json()["display_name"] == "Renamed"


def test_changing_the_password_signs_out_other_sessions_only(make_client: ClientFactory) -> None:
    laptop, phone = make_client(), make_client()
    laptop.sign_up("multi@example.test")
    phone.sign_in("multi@example.test")

    wrong = laptop.post(
        "/api/v1/me/password",
        json={"current_password": OTHER_PASSWORD, "new_password": OTHER_PASSWORD},
    )
    weak = laptop.post(
        "/api/v1/me/password",
        json={
            "current_password": "violet-anchor-planet-river-42",
            "new_password": "passwordpassword",
        },
    )
    changed = laptop.post(
        "/api/v1/me/password",
        json={"current_password": "violet-anchor-planet-river-42", "new_password": OTHER_PASSWORD},
    )

    assert (wrong.status_code, weak.status_code, changed.status_code) == (422, 422, 204)
    assert wrong.json()["code"] == "incorrect_password"
    assert wrong.json()["errors"][0]["location"] == ["body", "current_password"]
    assert weak.json()["code"] == "weak_password"
    assert laptop.get("/api/v1/me").status_code == 200  # a wrong password doesn't sign out
    assert phone.get("/api/v1/me").status_code == 401
    assert make_client().sign_in("multi@example.test", OTHER_PASSWORD).status_code == 200


def test_users_can_list_and_revoke_their_sessions(make_client: ClientFactory) -> None:
    laptop, phone = make_client(), make_client()
    laptop.sign_up("sessions@example.test")
    phone.sign_in("sessions@example.test")

    sessions = laptop.get("/api/v1/me/sessions").json()
    other = next(s for s in sessions if not s["current"])
    current = next(s for s in sessions if s["current"])

    assert len(sessions) == 2
    assert laptop.delete(f"/api/v1/me/sessions/{other['id']}").status_code == 204
    assert phone.get("/api/v1/me").status_code == 401
    assert laptop.delete(f"/api/v1/me/sessions/{other['id']}").status_code == 404
    response = laptop.delete(f"/api/v1/me/sessions/{current['id']}")
    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    assert laptop.get("/api/v1/me").status_code == 401


def test_profile_read_and_update(make_client: ClientFactory) -> None:
    client = make_client()
    client.sign_up("profile@example.test", display_name="Before")

    assert client.get("/api/v1/me").json()["display_name"] == "Before"
    assert (
        client.patch("/api/v1/me", json={"display_name": "  After   Name "}).json()["display_name"]
        == "After Name"
    )
    assert client.patch("/api/v1/me", json={"display_name": "‮evil"}).status_code == 422
    assert (
        client.patch("/api/v1/me", json={"display_name": "x", "role": "owner"}).status_code == 422
    )
