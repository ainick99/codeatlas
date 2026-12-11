"""Rate limiting in PostgreSQL (ADR-0007, ADR-0009).

Two mechanisms:

- Fixed windows bound attempts per account or IP address over a period. Each hit is one atomic
  upsert in its own transaction, so counts are exact across API processes and survive a failing
  request.
- Progressive delays count consecutive failed sign-ins per email address: from the sixth, the next
  attempt has to wait (30 seconds, doubling up to 15 minutes), and after 100 only a password reset
  unlocks sign-in, the ceiling NIST SP 800-63B sets for consecutive failures.

Keys hold a SHA-256 of the identifier (email or IP), never the identifier itself.
"""

import hashlib
import math
from dataclasses import dataclass

from sqlalchemy import Engine, text

LOGIN_WINDOW_SECONDS = 15 * 60
HOUR_SECONDS = 60 * 60

FREE_FAILURES = 5
FIRST_DELAY_SECONDS = 30
MAX_DELAY_SECONDS = 15 * 60
LOCKOUT_FAILURES = 100

_HIT = text(
    """
    INSERT INTO rate_limit_buckets AS bucket (key, window_start, count)
    VALUES (
        :key,
        to_timestamp(floor(extract(epoch FROM now()) / :window) * :window),
        1
    )
    ON CONFLICT (key) DO UPDATE SET
        count = CASE
            WHEN bucket.window_start = EXCLUDED.window_start THEN bucket.count + 1
            ELSE 1
        END,
        window_start = EXCLUDED.window_start
    RETURNING
        count AS hits,
        ceil(extract(epoch FROM window_start + make_interval(secs => :window) - now()))::int
            AS retry_after
    """
)


_FAILURES = text(
    """
    SELECT consecutive_failures, extract(epoch FROM now() - last_failure_at) AS elapsed
    FROM sign_in_failures
    WHERE account_key = :key
    """
)

_RECORD_FAILURE = text(
    """
    INSERT INTO sign_in_failures AS failure (account_key, consecutive_failures, last_failure_at)
    VALUES (:key, 1, now())
    ON CONFLICT (account_key) DO UPDATE SET
        consecutive_failures = failure.consecutive_failures + 1,
        last_failure_at = now()
    """
)

_CLEAR_FAILURES = text("DELETE FROM sign_in_failures WHERE account_key = :key")


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: int


@dataclass(frozen=True, slots=True)
class FailureDelay:
    locked: bool
    retry_after_seconds: int  # 0: an attempt is allowed now


def failure_delay_seconds(consecutive_failures: int) -> int | None:
    """How long to wait after the last failure before the next attempt; None once locked."""
    if consecutive_failures >= LOCKOUT_FAILURES:
        return None
    if consecutive_failures < FREE_FAILURES:
        return 0
    # Doubles with every further failure: 30 s, 1 min, 2 min, ... up to the cap.
    return min(FIRST_DELAY_SECONDS << (consecutive_failures - FREE_FAILURES), MAX_DELAY_SECONDS)


def _key(identifier: str) -> str:
    return hashlib.sha256(identifier.encode("utf-8")).hexdigest()


class RateLimiter:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def hit(
        self, purpose: str, identifier: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        with self._engine.begin() as connection:
            row = connection.execute(
                _HIT, {"key": f"{purpose}:{_key(identifier)}", "window": window_seconds}
            ).one()
        return RateLimitDecision(
            allowed=row.hits <= limit, retry_after_seconds=max(1, int(row.retry_after))
        )

    def sign_in_delay(self, email_normalized: str) -> FailureDelay:
        """Whether consecutive failures for this address make the next attempt wait."""
        with self._engine.connect() as connection:
            row = connection.execute(_FAILURES, {"key": _key(email_normalized)}).first()
        if row is None:
            return FailureDelay(locked=False, retry_after_seconds=0)
        delay = failure_delay_seconds(row.consecutive_failures)
        if delay is None:
            return FailureDelay(locked=True, retry_after_seconds=0)
        return FailureDelay(
            locked=False, retry_after_seconds=max(0, math.ceil(delay - row.elapsed))
        )

    def record_sign_in_failure(self, email_normalized: str) -> None:
        """Counted in its own transaction, so it survives the failing request."""
        with self._engine.begin() as connection:
            connection.execute(_RECORD_FAILURE, {"key": _key(email_normalized)})

    def clear_sign_in_failures(self, email_normalized: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(_CLEAR_FAILURES, {"key": _key(email_normalized)})
