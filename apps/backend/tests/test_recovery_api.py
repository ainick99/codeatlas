"""Password reset and email verification through the outbox (PRD FR-AUTH-5, FR-AUTH-8;
threat model T-AUTH-5 to T-AUTH-7)."""

import hashlib
import re
from collections.abc import Callable, Iterator
from email.message import EmailMessage
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from codeatlas.core.config import Settings
from codeatlas.db.session import create_session_factory
from codeatlas.email.sender import InMemoryEmailSender
from codeatlas.identity.outbox import OutboxRun, process_email_outbox

pytestmark = pytest.mark.db

NEW_PASSWORD = "copper-meadow-lantern-orbit-77"
TOKEN_IN_LINK = re.compile(
    r"https://localhost/(reset-password|verify-email)#token=([A-Za-z0-9_-]+)"
)

type ClientFactory = Callable[..., Any]


class Outbox:
    """Runs the worker's outbox processing as the worker role, with an in-memory sender."""

    def __init__(self, engine: Engine, settings: Settings) -> None:
        self.sender = InMemoryEmailSender()
        self._factory = create_session_factory(engine)
        self._settings = settings

    def deliver(self, sender: InMemoryEmailSender | None = None) -> OutboxRun:
        return process_email_outbox(self._factory, sender or self.sender, self._settings)

    def token(self, kind: str, to: str) -> str:
        for message in reversed(self.sender.messages):
            match = TOKEN_IN_LINK.search(_body(message))
            if message["To"] == to and match and match.group(1) == kind:
                return match.group(2)
        raise AssertionError(f"no {kind} email for {to}")


def _body(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain",))
    assert part is not None
    return str(part.get_content())


@pytest.fixture
def outbox(database: Any, db_settings: Settings) -> Iterator[Outbox]:
    engine = create_engine(database.worker_url, poolclass=NullPool)
    yield Outbox(engine, db_settings)
    engine.dispose()


def count(engine: Engine, query: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(query)).scalar_one())


def test_reset_request_answers_the_same_for_unknown_addresses(
    make_client: ClientFactory, admin_engine: Engine
) -> None:
    make_client().sign_up("known@example.test")
    client = make_client()

    known = client.post("/api/v1/auth/password/forgot", json={"email": "known@example.test"})
    unknown = client.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.test"})
    invalid = client.post("/api/v1/auth/password/forgot", json={"email": "not an email"})

    assert known.status_code == unknown.status_code == invalid.status_code == 202
    assert known.json() == unknown.json() == invalid.json()
    assert (
        count(admin_engine, "SELECT count(*) FROM email_outbox WHERE kind = 'password_reset'") == 1
    )


def test_full_password_reset_flow(
    make_client: ClientFactory, outbox: Outbox, admin_engine: Engine
) -> None:
    signed_in = make_client()
    signed_in.sign_up("reset@example.test", display_name="Reset Me")
    requester = make_client()
    requester.post("/api/v1/auth/password/forgot", json={"email": "reset@example.test"})

    run = outbox.deliver()
    token = outbox.token("reset-password", "reset@example.test")

    assert run.sent == 2  # the verification email from sign-up and the reset email
    digest = hashlib.sha256(token.encode()).digest()
    with admin_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT token_hash FROM password_reset_tokens")
        ).scalar_one()
    assert bytes(stored) == digest  # only the hash is stored, never the token

    reset = requester.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert reset.status_code == 204
    assert signed_in.get("/api/v1/me").status_code == 401  # every session was signed out
    assert make_client().sign_in("reset@example.test", NEW_PASSWORD).status_code == 200

    reuse = requester.post(
        "/api/v1/auth/password/reset",
        json={"token": token, "new_password": "another-" + NEW_PASSWORD},
    )
    assert reuse.status_code == 400
    assert reuse.json()["code"] == "invalid_token"


def test_reset_tokens_expire_and_are_replaced_by_newer_requests(
    make_client: ClientFactory, outbox: Outbox, admin_engine: Engine
) -> None:
    client = make_client()
    client.sign_up("expiry@example.test")
    client.post("/api/v1/auth/password/forgot", json={"email": "expiry@example.test"})
    outbox.deliver()
    first = outbox.token("reset-password", "expiry@example.test")
    client.post("/api/v1/auth/password/forgot", json={"email": "expiry@example.test"})
    outbox.deliver()
    second = outbox.token("reset-password", "expiry@example.test")

    superseded = client.post(
        "/api/v1/auth/password/reset", json={"token": first, "new_password": NEW_PASSWORD}
    )
    with admin_engine.begin() as connection:
        connection.execute(
            text("UPDATE password_reset_tokens SET expires_at = now() - interval '1 minute'")
        )
    expired = client.post(
        "/api/v1/auth/password/reset", json={"token": second, "new_password": NEW_PASSWORD}
    )

    assert first != second
    assert superseded.status_code == expired.status_code == 400


def test_a_weak_new_password_keeps_the_token_usable(
    make_client: ClientFactory, outbox: Outbox
) -> None:
    client = make_client()
    client.sign_up("weak-reset@example.test")
    client.post("/api/v1/auth/password/forgot", json={"email": "weak-reset@example.test"})
    outbox.deliver()
    token = outbox.token("reset-password", "weak-reset@example.test")

    weak = client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": "passwordpassword"}
    )
    strong = client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    )

    assert weak.status_code == 422
    assert strong.status_code == 204


def test_email_verification_flow(make_client: ClientFactory, outbox: Outbox) -> None:
    client = make_client()
    client.sign_up("verify@example.test")
    outbox.deliver()
    token = outbox.token("verify-email", "verify@example.test")

    assert client.post("/api/v1/auth/email/verify", json={"token": token}).status_code == 204
    assert client.get("/api/v1/me").json()["email_verified"] is True
    assert client.post("/api/v1/auth/email/verify", json={"token": token}).status_code == 400
    # Already verified: a resend request queues nothing new to send.
    assert client.post("/api/v1/me/email/verification").status_code == 202
    assert outbox.deliver().sent == 0


def test_failed_deliveries_are_retried_without_leaving_tokens(
    make_client: ClientFactory, outbox: Outbox, admin_engine: Engine, db_settings: Settings
) -> None:
    make_client().sign_up("flaky@example.test")
    broken = InMemoryEmailSender(fail_with=ConnectionRefusedError("smtp down"))

    run = outbox.deliver(broken)

    assert run.retried == 1
    with admin_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT status, attempts, last_error_code, run_after > now() AS later"
                " FROM email_outbox"
            )
        ).one()
    assert (row.status, row.attempts, row.last_error_code, row.later) == (
        "pending",
        1,
        "ConnectionRefusedError",
        True,
    )
    assert count(admin_engine, "SELECT count(*) FROM email_verification_tokens") == 0

    with admin_engine.begin() as connection:
        connection.execute(
            text("UPDATE email_outbox SET run_after = now(), attempts = :attempts"),
            {"attempts": db_settings.email_max_attempts - 1},
        )
    assert outbox.deliver(broken).failed == 1
    assert count(admin_engine, "SELECT count(*) FROM email_outbox WHERE status = 'failed'") == 1


def test_reset_requests_are_limited_per_address_known_or_not(
    make_client: ClientFactory, admin_engine: Engine, db_settings: Settings
) -> None:
    """Mail bombing (T-MAIL-2), without revealing which addresses have accounts (T-AUTH-5)."""
    make_client().sign_up("bombed@example.test")
    client = make_client()
    limit = db_settings.rate_limit_recovery_per_account

    def statuses(email: str) -> list[int]:
        return [
            client.post("/api/v1/auth/password/forgot", json={"email": email}).status_code
            for _ in range(limit + 1)
        ]

    assert statuses("bombed@example.test") == [202] * limit + [429]
    assert statuses("nobody@example.test") == [202] * limit + [429]
    resets = "SELECT count(*) FROM email_outbox WHERE kind = 'password_reset'"
    assert count(admin_engine, resets) == limit


def test_a_password_reset_lifts_the_sign_in_lock(
    make_client: ClientFactory, outbox: Outbox, admin_engine: Engine
) -> None:
    email = "unlock@example.test"
    make_client().sign_up(email)
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO sign_in_failures (account_key, consecutive_failures, last_failure_at) "
                "VALUES (:key, 100, now())"
            ),
            {"key": hashlib.sha256(email.encode()).hexdigest()},
        )
    client = make_client()
    assert client.sign_in(email).json()["code"] == "sign_in_locked"

    client.post("/api/v1/auth/password/forgot", json={"email": email})
    outbox.deliver()
    token = outbox.token("reset-password", email)
    reset = client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    )

    assert reset.status_code == 204
    assert client.sign_in(email, NEW_PASSWORD).status_code == 200
