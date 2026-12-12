"""The optional AI layer's records (DATA_MODEL §4.5; ADR-0014).

``ai_settings`` holds a workspace owner's opt-in: AI runs only when the deployment has a provider
configured **and** an owner enabled it after accepting the current disclosure (PRD FR-AI-1).
``ai_requests`` records usage for budgets and audits: token counts, status and timing, never the
prompt or the answer (FR-AI-3, NFR-PRIV-1). A request first reserves its worst-case tokens, then
records what was actually used, so concurrent jobs can't overrun the budget.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class AiSettings(Base):
    __tablename__ = "ai_settings"
    __table_args__ = (
        CheckConstraint("char_length(disclosure_version) <= 32", name="disclosure_version_length"),
        CheckConstraint(
            "NOT enabled OR (disclosure_version IS NOT NULL AND enabled_at IS NOT NULL)",
            name="enabled_after_disclosure",
        ),
        CheckConstraint(
            "monthly_token_budget IS NULL OR monthly_token_budget BETWEEN 0 AND 1000000000",
            name="budget_range",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(server_default=text("false"))
    disclosure_version: Mapped[str | None]
    enabled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    enabled_at: Mapped[datetime | None]
    monthly_token_budget: Mapped[int | None]  # null: the deployment's default
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AiRequestStatus(StrEnum):
    RESERVED = "reserved"  # tokens held while the provider call runs
    SUCCEEDED = "succeeded"
    REFUSED = "refused"  # the provider declined
    REJECTED = "rejected"  # the answer failed validation (no supported claims)
    PROVIDER_ERROR = "provider_error"
    TRUNCATED = "truncated"  # the answer hit the output cap


class AiRequest(Base):
    __tablename__ = "ai_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('reserved', 'succeeded', 'refused', 'rejected', 'provider_error',"
            " 'truncated')",
            name="status_allowed",
        ),
        CheckConstraint("purpose IN ('explain_module')", name="purpose_allowed"),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cache_read_tokens >= 0"
            " AND reserved_tokens >= 0",
            name="tokens_nonnegative",
        ),
        CheckConstraint("claims_accepted >= 0 AND claims_rejected >= 0", name="claims_nonnegative"),
        CheckConstraint("char_length(model) <= 100", name="model_length"),
        CheckConstraint("char_length(prompt_version) <= 32", name="prompt_version_length"),
        CheckConstraint("char_length(error_code) <= 64", name="error_code_length"),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "snapshot_id"],
            ["analysis_snapshots.organization_id", "analysis_snapshots.id"],
            ondelete="CASCADE",
        ),
        Index("ix_ai_requests_month", "organization_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    snapshot_id: Mapped[uuid.UUID]
    job_id: Mapped[uuid.UUID | None]
    purpose: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=AiRequestStatus.RESERVED.value)
    reserved_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    input_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    claims_accepted: Mapped[int] = mapped_column(server_default=text("0"))
    claims_rejected: Mapped[int] = mapped_column(server_default=text("0"))
    error_code: Mapped[str | None]
    latency_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
