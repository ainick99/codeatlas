"""Identity tables. These are global (not workspace-owned) and have no row-level security; only
the identity code paths touch them, keyed by the authenticated user or a token hash
(DATA_MODEL §3.1)."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("char_length(email) BETWEEN 3 AND 254", name="email_length"),
        CheckConstraint("char_length(display_name) BETWEEN 1 AND 100", name="display_name_length"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    email: Mapped[str]
    email_normalized: Mapped[str] = mapped_column(unique=True)
    display_name: Mapped[str]
    password_hash: Mapped[str]
    password_changed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    email_verified_at: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    disabled_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class UserSession(Base):
    """A signed-in browser. Only the SHA-256 of the cookie value is stored."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("char_length(user_agent) <= 256", name="user_agent_length"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    user_agent: Mapped[str | None]


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"
    __table_args__ = (CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    email_normalized: Mapped[str]
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class EmailKind(StrEnum):
    PASSWORD_RESET = "password_reset"  # noqa: S105 - an email kind, not a password
    EMAIL_VERIFICATION = "email_verification"
    WORKSPACE_INVITATION = "workspace_invitation"


class EmailStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"


class EmailOutbox(Base):
    """Emails waiting to be sent by the worker.

    Rows hold no tokens: the worker creates the token at send time, so a raw token only ever
    exists in memory and in the email itself. For an invitation, ``user_id`` is the inviter and the
    recipient's address stays on the invitation; deleting that deletes the unsent email too.
    """

    __tablename__ = "email_outbox"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('password_reset', 'email_verification', 'workspace_invitation')",
            name="kind_allowed",
        ),
        CheckConstraint(
            "num_nonnulls(invitation_workspace_id, invitation_id)"
            " = CASE WHEN kind = 'workspace_invitation' THEN 2 ELSE 0 END",
            name="invitation_present",
        ),
        ForeignKeyConstraint(
            ["invitation_workspace_id", "invitation_id"],
            ["invitations.organization_id", "invitations.id"],
            name="fk_email_outbox_invitation",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'skipped', 'failed')", name="status_allowed"
        ),
        CheckConstraint("char_length(last_error_code) <= 64", name="error_code_length"),
        Index("ix_email_outbox_pending", "run_after", postgresql_where=text("status = 'pending'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=EmailStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(server_default="0")
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    last_error_code: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]
    invitation_workspace_id: Mapped[uuid.UUID | None]
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(index=True)


class SecurityEvent(Base):
    """Authentication events per user (sign-ins, resets, password changes); 90-day retention."""

    __tablename__ = "security_events"
    __table_args__ = (
        CheckConstraint("char_length(event_type) <= 64", name="event_type_length"),
        CheckConstraint("char_length(ip_address) <= 45", name="ip_address_length"),
        CheckConstraint("char_length(user_agent) <= 256", name="user_agent_length"),
        CheckConstraint("char_length(request_id) <= 64", name="request_id_length"),
        Index("ix_security_events_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    event_type: Mapped[str]
    ip_address: Mapped[str | None]
    user_agent: Mapped[str | None]
    request_id: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RateLimitBucket(Base):
    """Fixed-window counters. Keys contain a hash of the identifier, never the raw email or IP."""

    __tablename__ = "rate_limit_buckets"

    key: Mapped[str] = mapped_column(primary_key=True)
    window_start: Mapped[datetime]
    count: Mapped[int]


class SignInFailure(Base):
    """Consecutive failed sign-ins per email address, whether or not it has an account, so the
    delays they cause reveal nothing about which addresses are registered. The key is a SHA-256 of
    the normalized address; a successful sign-in or password reset deletes the row."""

    __tablename__ = "sign_in_failures"
    __table_args__ = (
        CheckConstraint("consecutive_failures > 0", name="consecutive_failures_positive"),
    )

    account_key: Mapped[str] = mapped_column(primary_key=True)
    consecutive_failures: Mapped[int]
    last_failure_at: Mapped[datetime]
