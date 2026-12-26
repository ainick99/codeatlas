"""Deleting rows past their retention period (DATA_MODEL §8; threat model T-DATA-4).

Runs outside any workspace context: on workspace tables the worker's policies (migration 0008) show
it only rows that have already expired, so nothing else could be deleted here even by mistake.
Archives and old analyses are removed by the jobs that know their files.
"""

from sqlalchemy import Engine, text

from codeatlas.identity.rate_limit import LOCKOUT_FAILURES

EXPIRED: dict[str, str] = {
    "user_sessions": "least(expires_at, revoked_at) < now() - interval '30 days'",
    "password_reset_tokens": "least(expires_at, used_at) < now() - interval '7 days'",
    "email_verification_tokens": "least(expires_at, used_at) < now() - interval '7 days'",
    "email_outbox": "status <> 'pending' AND created_at < now() - interval '30 days'",
    "security_events": "created_at < now() - interval '90 days'",
    "rate_limit_buckets": "window_start < now() - interval '1 day'",  # the longest window: 1 hour
    # A locked address stays locked until its password is reset (ADR-0009).
    "sign_in_failures": "last_failure_at < now() - interval '30 days'"
    f" AND consecutive_failures < {LOCKOUT_FAILURES}",
    "invitations": "expires_at < now() - interval '30 days'",
    "github_link_states": "expires_at < now() - interval '1 day'",
    "ai_requests": "created_at < now() - interval '90 days'",
}


def delete_expired(engine: Engine) -> dict[str, int]:
    """Delete expired rows, one transaction per table; returns the counts that aren't zero."""
    counts = {}
    for table, expired in EXPIRED.items():
        with engine.begin() as connection:
            result = connection.execute(
                text(f"DELETE FROM {table} WHERE {expired}")  # noqa: S608 - constants above
            )
        if result.rowcount:
            counts[table] = result.rowcount
    return counts
