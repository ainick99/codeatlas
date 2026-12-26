"""workspace invitations

Invitations (Milestone 10, ADR-0021) and the outbox columns that point to them. `invitations` has
forced row-level security with one narrow exception: accepting happens before the person is a
member, so the API may read the single row whose token hash it set in the transaction.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-25 22:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from codeatlas.db.roles import APP_ROLE, WORKER_ROLE

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_EMAIL_KINDS = ("password_reset", "email_verification")
EMAIL_KINDS = (*OLD_EMAIL_KINDS, "workspace_invitation")

STATEMENTS = (
    """
    CREATE FUNCTION app_invitation_token_hash() RETURNS bytea LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT pg_catalog.decode(
        nullif(pg_catalog.current_setting('app.invitation_token_hash', true), ''), 'hex') $$
    """,
    "ALTER TABLE invitations ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE invitations FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY invitations_tenant_isolation ON invitations
    USING (organization_id = app_org_id()) WITH CHECK (organization_id = app_org_id())
    """,
    f"""
    CREATE POLICY invitations_token_read ON invitations
    FOR SELECT TO {APP_ROLE} USING (token_hash = app_invitation_token_hash())
    """,
    f"GRANT SELECT, INSERT, UPDATE, DELETE ON invitations TO {APP_ROLE}",
    # The worker stores the token's hash while it sends the email.
    f"GRANT SELECT, UPDATE ON invitations TO {WORKER_ROLE}",
)


def _replace_email_kinds(kinds: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{kind}'" for kind in kinds)
    op.drop_constraint(op.f("ck_email_outbox_kind_allowed"), "email_outbox", type_="check")
    op.create_check_constraint(
        op.f("ck_email_outbox_kind_allowed"), "email_outbox", f"kind IN ({allowed})"
    )


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("email_normalized", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=True),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "char_length(email) BETWEEN 3 AND 254", name=op.f("ck_invitations_email_length")
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_invitations_token_hash_length")
        ),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member', 'viewer')",
            name=op.f("ck_invitations_role_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_invitations_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_invitations_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.UniqueConstraint(
            "organization_id",
            "email_normalized",
            name=op.f("uq_invitations_organization_id_email_normalized"),
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_invitations_organization_id_id")
        ),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invitations_token_hash")),
    )
    op.add_column("email_outbox", sa.Column("invitation_workspace_id", sa.Uuid(), nullable=True))
    op.add_column("email_outbox", sa.Column("invitation_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_email_outbox_invitation_id"), "email_outbox", ["invitation_id"], unique=False
    )
    op.create_foreign_key(
        "fk_email_outbox_invitation",
        "email_outbox",
        "invitations",
        ["invitation_workspace_id", "invitation_id"],
        ["organization_id", "id"],
        ondelete="CASCADE",
    )
    _replace_email_kinds(EMAIL_KINDS)
    op.create_check_constraint(
        op.f("ck_email_outbox_invitation_present"),
        "email_outbox",
        "num_nonnulls(invitation_workspace_id, invitation_id)"
        " = CASE WHEN kind = 'workspace_invitation' THEN 2 ELSE 0 END",
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DELETE FROM email_outbox WHERE kind = 'workspace_invitation'")
    op.drop_constraint(op.f("ck_email_outbox_invitation_present"), "email_outbox", type_="check")
    _replace_email_kinds(OLD_EMAIL_KINDS)
    op.drop_constraint("fk_email_outbox_invitation", "email_outbox", type_="foreignkey")
    op.drop_index(op.f("ix_email_outbox_invitation_id"), table_name="email_outbox")
    op.drop_column("email_outbox", "invitation_id")
    op.drop_column("email_outbox", "invitation_workspace_id")
    op.drop_table("invitations")
    op.execute("DROP FUNCTION app_invitation_token_hash()")
