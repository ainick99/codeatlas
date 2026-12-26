"""github repository access and retention

Security review (Milestone 11):

- `github_installations.repository_ids`: the repositories the person who linked an installation can
  access themselves. An installation can cover more, and its token reads all of them, so only these
  may be listed or connected. Existing links start empty and have to be linked again.
- The worker may delete expired rows (DATA_MODEL §8). It gets no more than that: column-level SELECT
  where it had no access, and policies on workspace tables that show it, outside a workspace
  context, only rows that are already past their retention period.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-26 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from codeatlas.db.roles import WORKER_ROLE

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXPIRED = {
    "invitations": "expires_at < now() - interval '30 days'",
    "github_link_states": "expires_at < now() - interval '1 day'",
    "ai_requests": "created_at < now() - interval '90 days'",
}
DELETE_FROM = (
    "password_reset_tokens, email_verification_tokens, email_outbox, user_sessions, "
    "security_events, rate_limit_buckets, sign_in_failures, invitations, github_link_states, "
    "ai_requests, analysis_snapshots"
)
COLUMNS = {
    "user_sessions": "expires_at, revoked_at",
    "security_events": "created_at",
    "rate_limit_buckets": "window_start",
    "sign_in_failures": "last_failure_at, consecutive_failures",
    "github_link_states": "expires_at",
}


def upgrade() -> None:
    op.add_column(
        "github_installations",
        sa.Column(
            "repository_ids",
            postgresql.ARRAY(sa.BigInteger()),
            server_default=sa.text("'{}'::bigint[]"),
            nullable=False,
        ),
    )
    op.execute(f"GRANT DELETE ON {DELETE_FROM} TO {WORKER_ROLE}")
    for table, columns in COLUMNS.items():
        op.execute(f"GRANT SELECT ({columns}) ON {table} TO {WORKER_ROLE}")
    for table, expired in EXPIRED.items():
        for command in ("SELECT", "DELETE"):  # a DELETE with a WHERE clause also needs SELECT
            op.execute(
                f"CREATE POLICY {table}_retention_{command.lower()} ON {table} "
                f"FOR {command} TO {WORKER_ROLE} USING ({expired})"
            )


def downgrade() -> None:
    for table in EXPIRED:
        for command in ("select", "delete"):
            op.execute(f"DROP POLICY {table}_retention_{command} ON {table}")
    for table, columns in COLUMNS.items():
        op.execute(f"REVOKE SELECT ({columns}) ON {table} FROM {WORKER_ROLE}")  # noqa: S608
    op.execute(f"REVOKE DELETE ON {DELETE_FROM} FROM {WORKER_ROLE}")
    op.drop_column("github_installations", "repository_ids")
