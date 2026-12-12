"""snapshot adapter versions

Analysis snapshots record the parser and grammar versions that produced them (ADR-0011,
PRD FR-ANL-7), next to the analyzer and results-schema versions.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analysis_snapshots",
        sa.Column("adapter_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_analysis_snapshots_adapter_versions_size"),
        "analysis_snapshots",
        "octet_length(adapter_versions::text) <= 4096",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_analysis_snapshots_adapter_versions_size"), "analysis_snapshots", type_="check"
    )
    op.drop_column("analysis_snapshots", "adapter_versions")
