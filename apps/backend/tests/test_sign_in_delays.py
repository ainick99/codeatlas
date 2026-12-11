"""Progressive delays and the lock after consecutive failed sign-ins (ADR-0009; threat model
T-AUTH-1 and T-AUTH-5). NIST SP 800-63B allows at most 100 consecutive failures per account."""

import hashlib
from typing import Any

import pytest
from sqlalchemy import Engine, text

from codeatlas.identity.rate_limit import (
    FIRST_DELAY_SECONDS,
    FREE_FAILURES,
    LOCKOUT_FAILURES,
    failure_delay_seconds,
)

WRONG_PASSWORD = "not-the-password-at-all-0"
NEW_PASSWORD = "copper-meadow-lantern-orbit-77"


def account_key(email: str) -> str:
    return hashlib.sha256(email.encode("utf-8")).hexdigest()


def failures(engine: Engine, email: str) -> int | None:
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT consecutive_failures FROM sign_in_failures WHERE account_key = :key"),
            {"key": account_key(email)},
        ).scalar_one_or_none()


def set_failures(engine: Engine, email: str, count: int, *, seconds_ago: int = 0) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO sign_in_failures (account_key, consecutive_failures, last_failure_at)
                VALUES (:key, :count, now() - make_interval(secs => :ago))
                ON CONFLICT (account_key) DO UPDATE SET
                    consecutive_failures = EXCLUDED.consecutive_failures,
                    last_failure_at = EXCLUDED.last_failure_at
                """
            ),
            {"key": account_key(email), "count": count, "ago": seconds_ago},
        )


@pytest.mark.parametrize(
    ("consecutive", "delay"),
    [(0, 0), (4, 0), (5, 30), (6, 60), (9, 480), (10, 900), (99, 900), (100, None), (250, None)],
)
def test_the_delay_doubles_to_fifteen_minutes_and_locks_at_one_hundred(
    consecutive: int, delay: int | None
) -> None:
    assert failure_delay_seconds(consecutive) == delay


@pytest.mark.db
@pytest.mark.parametrize("registered", [True, False])
def test_consecutive_failures_make_the_next_attempt_wait(
    make_client: Any, admin_engine: Engine, registered: bool
) -> None:
    """Unknown addresses get exactly the same answers until a password could be right."""
    email = "delayed@example.test"
    if registered:
        make_client().sign_up(email)
    client = make_client()

    statuses = [client.sign_in(email, WRONG_PASSWORD).status_code for _ in range(FREE_FAILURES)]
    delayed = client.sign_in(email)  # even the right password has to wait

    assert statuses == [401] * FREE_FAILURES
    assert delayed.status_code == 429
    assert delayed.json()["code"] == "rate_limited"
    assert FIRST_DELAY_SECONDS - 2 <= int(delayed.headers["retry-after"]) <= FIRST_DELAY_SECONDS
    assert failures(admin_engine, email) == FREE_FAILURES  # a delayed attempt isn't checked

    set_failures(admin_engine, email, FREE_FAILURES, seconds_ago=FIRST_DELAY_SECONDS)
    after_waiting = client.sign_in(email)

    if registered:
        assert after_waiting.status_code == 200
        assert failures(admin_engine, email) is None  # success clears the count
    else:
        assert after_waiting.status_code == 401
        assert failures(admin_engine, email) == FREE_FAILURES + 1


@pytest.mark.db
@pytest.mark.parametrize("registered", [True, False])
def test_one_hundred_consecutive_failures_lock_sign_in(
    make_client: Any, admin_engine: Engine, registered: bool
) -> None:
    email = "locked@example.test"
    if registered:
        make_client().sign_up(email)
    set_failures(admin_engine, email, LOCKOUT_FAILURES, seconds_ago=24 * 60 * 60)

    locked = make_client().sign_in(email)

    assert locked.status_code == 429
    assert locked.json()["code"] == "sign_in_locked"
    assert "retry-after" not in locked.headers  # waiting doesn't help: only a reset does


@pytest.mark.db
def test_wrong_current_passwords_count_toward_the_same_limit(make_client: Any) -> None:
    client = make_client()
    client.sign_up("changer@example.test")

    def change(current: str) -> int:
        body = {"current_password": current, "new_password": NEW_PASSWORD}
        return int(client.post("/api/v1/me/password", json=body).status_code)

    statuses = [change(WRONG_PASSWORD) for _ in range(FREE_FAILURES)]

    assert statuses == [422] * FREE_FAILURES
    assert change("violet-anchor-planet-river-42") == 429
    assert client.sign_in("changer@example.test").status_code == 429
