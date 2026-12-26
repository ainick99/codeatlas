"""GitHub integration records (Milestone 9; threat model T-GH-1 to T-GH-4).

No GitHub token is stored: installation tokens are requested for each job and expire after an
hour; a user's token is used once, during linking, to prove which installations they can access,
and then discarded. The app's private key, client secret and webhook secret live only in server
configuration.

- ``github_installations``: an installation of the CodeAtlas GitHub App, linked to a workspace
  after a member proved they can access it.
- ``github_connections``: a project that imports one repository of a linked installation.
- ``github_pull_requests``: a pull request's metadata, changed files and the analysis of its head.
- ``github_link_states``: one-use, short-lived OAuth ``state`` values with their PKCE verifiers.
- ``github_webhook_deliveries``: verified deliveries waiting for the worker, unique by GitHub's
  delivery ID so a replayed or redelivered event is processed once. Not workspace data: it holds
  only the fields CodeAtlas acts on.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


def _organization() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))


class InstallationStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"  # suspended on GitHub: no tokens can be issued
    DELETED = "deleted"  # uninstalled on GitHub (access revoked)


class GitHubInstallation(Base):
    __tablename__ = "github_installations"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended', 'deleted')", name="status_allowed"),
        CheckConstraint("char_length(account_login) <= 100", name="account_login_length"),
        CheckConstraint("account_type IN ('User', 'Organization')", name="account_type_allowed"),
        CheckConstraint("installation_id > 0", name="installation_id_positive"),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "installation_id"),
        Index("ix_github_installations_installation", "installation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = _organization()
    installation_id: Mapped[int] = mapped_column(BigInteger)
    account_login: Mapped[str]
    account_type: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=InstallationStatus.ACTIVE.value)
    linked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Repositories the people who linked it can access themselves; the installation may cover more.
    repository_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), server_default=text("'{}'::bigint[]")
    )
    linked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SyncStatus(StrEnum):
    NEVER = "never"
    QUEUED = "queued"
    SYNCING = "syncing"
    SUCCEEDED = "succeeded"  # the archive was imported; its analysis follows as a separate job
    FAILED = "failed"


class GitHubConnection(Base):
    __tablename__ = "github_connections"
    __table_args__ = (
        CheckConstraint(
            "last_sync_status IN ('never', 'queued', 'syncing', 'succeeded', 'failed')",
            name="sync_status_allowed",
        ),
        CheckConstraint("char_length(full_name) <= 200", name="full_name_length"),
        CheckConstraint("char_length(default_branch) <= 255", name="default_branch_length"),
        CheckConstraint("last_synced_sha ~ '^[0-9a-f]{40,64}$'", name="sha_format"),
        CheckConstraint("char_length(last_sync_error) <= 64", name="sync_error_length"),
        CheckConstraint("repository_id > 0", name="repository_id_positive"),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "project_id"),  # one repository per project
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "installation_ref"],
            ["github_installations.organization_id", "github_installations.id"],
            ondelete="CASCADE",
        ),
        Index("ix_github_connections_github", "github_installation_id", "repository_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = _organization()
    project_id: Mapped[uuid.UUID]
    installation_ref: Mapped[uuid.UUID]
    github_installation_id: Mapped[int] = mapped_column(BigInteger)  # for webhook routing
    repository_id: Mapped[int] = mapped_column(BigInteger)
    full_name: Mapped[str]
    default_branch: Mapped[str]
    private: Mapped[bool] = mapped_column(Boolean)
    sync_default_branch: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    analyze_pull_requests: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_sync_status: Mapped[str] = mapped_column(server_default=SyncStatus.NEVER.value)
    last_sync_error: Mapped[str | None]
    last_synced_sha: Mapped[str | None]
    last_synced_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PullRequestStatus(StrEnum):
    QUEUED = "queued"
    IMPORTED = "imported"  # files listed and head archive stored; analysis is running
    FAILED = "failed"


class GitHubPullRequest(Base):
    __tablename__ = "github_pull_requests"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'imported', 'failed')", name="status_allowed"),
        CheckConstraint("state IN ('open', 'closed', 'merged')", name="state_allowed"),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint("char_length(title) <= 300", name="title_length"),
        CheckConstraint("char_length(author_login) <= 100", name="author_length"),
        CheckConstraint(
            "char_length(base_ref) <= 255 AND char_length(head_ref) <= 255", name="refs"
        ),
        CheckConstraint("head_sha ~ '^[0-9a-f]{40,64}$'", name="head_sha_format"),
        CheckConstraint("char_length(error_code) <= 64", name="error_code_length"),
        CheckConstraint("octet_length(changed_files::text) <= 1048576", name="changed_files_size"),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("connection_id", "number"),
        ForeignKeyConstraint(
            ["organization_id", "connection_id"],
            ["github_connections.organization_id", "github_connections.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "snapshot_id"],
            ["analysis_snapshots.organization_id", "analysis_snapshots.id"],
            ondelete="SET NULL (snapshot_id)",  # never null the workspace column
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = _organization()
    connection_id: Mapped[uuid.UUID]
    number: Mapped[int]
    title: Mapped[str]
    author_login: Mapped[str]
    state: Mapped[str]
    base_ref: Mapped[str]
    head_ref: Mapped[str]
    head_sha: Mapped[str]
    # [{"path", "status", "previous_path"}], at most 3,000 (GitHub's own cap)
    changed_files: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    changed_files_total: Mapped[int] = mapped_column(server_default=text("0"))
    status: Mapped[str] = mapped_column(server_default=PullRequestStatus.QUEUED.value)
    error_code: Mapped[str | None]
    snapshot_id: Mapped[uuid.UUID | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class GitHubLinkState(Base):
    __tablename__ = "github_link_states"
    __table_args__ = (
        CheckConstraint("state_hash ~ '^[0-9a-f]{64}$'", name="state_hash_format"),
        CheckConstraint("char_length(code_verifier) BETWEEN 43 AND 128", name="verifier_length"),
        UniqueConstraint("state_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = _organization()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    state_hash: Mapped[str]  # SHA-256 of the state; the state itself is only in the browser
    code_verifier: Mapped[str]  # PKCE; useless without the one-time code and the client secret
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class GitHubWebhookDelivery(Base):
    __tablename__ = "github_webhook_deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processed', 'ignored', 'failed')", name="status_allowed"
        ),
        CheckConstraint("char_length(delivery_id) BETWEEN 1 AND 64", name="delivery_id_length"),
        CheckConstraint("char_length(event) <= 64", name="event_length"),
        CheckConstraint("octet_length(summary::text) <= 16384", name="summary_size"),
        Index(
            "ix_github_webhook_deliveries_pending",
            "received_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    delivery_id: Mapped[str] = mapped_column(primary_key=True)  # GitHub's X-GitHub-Delivery
    event: Mapped[str]
    installation_id: Mapped[int | None] = mapped_column(BigInteger)
    summary: Mapped[dict[str, Any]]  # only the fields acted on; never the full payload
    status: Mapped[str] = mapped_column(server_default=DeliveryStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None]
