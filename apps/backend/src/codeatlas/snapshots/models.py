"""Analysis snapshots and their contents (DATA_MODEL §4.4).

A snapshot is written once, in the transaction that marks it ready, and never changes after that.
Every child row carries its workspace and points to its parents through composite foreign keys
that include the workspace, so no row can refer into another workspace (ADR-0008). File contents
are stored once per workspace as blobs keyed by their SHA-256 (threat model T-TEN-4).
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from codeatlas.db.base import Base


class SnapshotStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    PARTIAL = "partial"  # result limits reached: some rows were left out
    FAILED = "failed"


class AnalysisSnapshot(Base):
    __tablename__ = "analysis_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ready', 'partial', 'failed')", name="status_allowed"
        ),
        CheckConstraint("octet_length(stats::text) <= 16384", name="stats_size"),
        CheckConstraint(
            "octet_length(adapter_versions::text) <= 4096", name="adapter_versions_size"
        ),
        CheckConstraint("result_digest ~ '^[0-9a-f]{64}$'", name="result_digest_format"),
        CheckConstraint("char_length(analyzer_version) <= 64", name="analyzer_version_length"),
        CheckConstraint("char_length(error_code) <= 64", name="error_code_length"),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "upload_id"],
            ["source_uploads.organization_id", "source_uploads.id"],
            ondelete="CASCADE",
        ),
        Index("ix_analysis_snapshots_project", "organization_id", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID]
    upload_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default=SnapshotStatus.PENDING.value)
    analyzer_version: Mapped[str | None]
    schema_version: Mapped[int | None]
    adapter_versions: Mapped[dict[str, Any] | None]  # parser and grammar versions (ADR-0011)
    stats: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    result_digest: Mapped[str | None]
    error_code: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


def _in_snapshot() -> tuple[UniqueConstraint | ForeignKeyConstraint, ...]:
    """Identity within the workspace, and the snapshot it belongs to (cascade on delete)."""
    return (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "snapshot_id"],
            ["analysis_snapshots.organization_id", "analysis_snapshots.id"],
            ondelete="CASCADE",
        ),
    )


def _organization() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))


class Blob(Base):
    """A file's content, stored once per workspace (deduplication never crosses workspaces)."""

    __tablename__ = "blobs"
    __table_args__ = (
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        CheckConstraint("char_length(storage_key) <= 200", name="storage_key_length"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    sha256: Mapped[str] = mapped_column(primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SnapshotDirectory(Base):
    __tablename__ = "snapshot_directories"
    __table_args__ = (
        *_in_snapshot(),
        UniqueConstraint("snapshot_id", "path"),
        ForeignKeyConstraint(
            ["organization_id", "parent_id"],
            ["snapshot_directories.organization_id", "snapshot_directories.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("depth >= 0", name="depth_nonnegative"),
        Index("ix_snapshot_directories_parent", "snapshot_id", "parent_id", "path"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    parent_id: Mapped[uuid.UUID | None]
    path: Mapped[str]  # "" for the root
    depth: Mapped[int]
    file_count: Mapped[int]  # all files below, at any depth
    loc_code: Mapped[int] = mapped_column(BigInteger)
    symbol_count: Mapped[int]


class SnapshotFile(Base):
    __tablename__ = "snapshot_files"
    __table_args__ = (
        *_in_snapshot(),
        UniqueConstraint("snapshot_id", "path"),
        ForeignKeyConstraint(
            ["organization_id", "directory_id"],
            ["snapshot_directories.organization_id", "snapshot_directories.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "analysis_status IN ('analyzed', 'parse_error', 'skipped_size', 'skipped_binary', "
            "'skipped_ignored', 'skipped_unsupported', 'skipped_not_regular', 'decode_error')",
            name="analysis_status_allowed",
        ),
        CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="content_sha256_format"),
        Index("ix_snapshot_files_directory", "snapshot_id", "directory_id", "name"),
        Index("ix_snapshot_files_content", "organization_id", "content_sha256"),
        Index(
            "ix_snapshot_files_path_trgm",
            "path",
            postgresql_using="gin",
            postgresql_ops={"path": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    directory_id: Mapped[uuid.UUID]
    path: Mapped[str]
    name: Mapped[str]
    extension: Mapped[str]
    language: Mapped[str | None]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    content_sha256: Mapped[str | None]
    has_content: Mapped[bool] = mapped_column(Boolean)  # stored as a blob for the source view
    analysis_status: Mapped[str]
    module_name: Mapped[str | None]
    doc_excerpt: Mapped[str | None]
    loc_code: Mapped[int | None]
    loc_comment: Mapped[int | None]
    loc_blank: Mapped[int | None]
    loc_is_approximate: Mapped[bool] = mapped_column(Boolean)
    symbol_count: Mapped[int]
    complexity_max: Mapped[int | None]
    complexity_total: Mapped[int | None]
    fan_in: Mapped[int]
    fan_out: Mapped[int]


class Symbol(Base):
    __tablename__ = "symbols"
    __table_args__ = (
        *_in_snapshot(),
        UniqueConstraint("snapshot_id", "symbol_key"),
        ForeignKeyConstraint(
            ["organization_id", "file_id"],
            ["snapshot_files.organization_id", "snapshot_files.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "parent_symbol_id"],
            ["symbols.organization_id", "symbols.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("start_line <= end_line", name="range_ordered"),
        Index("ix_symbols_file", "snapshot_id", "file_id", "start_line"),
        Index("ix_symbols_name", "snapshot_id", text("lower(name)"), "id"),
        Index(
            "ix_symbols_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "ix_symbols_qualified_name_trgm",
            "qualified_name",
            postgresql_using="gin",
            postgresql_ops={"qualified_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    file_id: Mapped[uuid.UUID]
    parent_symbol_id: Mapped[uuid.UUID | None]
    symbol_key: Mapped[str]
    kind: Mapped[str]
    name: Mapped[str]
    qualified_name: Mapped[str]
    signature: Mapped[str | None]
    doc_excerpt: Mapped[str | None]
    is_exported: Mapped[bool] = mapped_column(Boolean)
    start_line: Mapped[int]
    start_col: Mapped[int]
    end_line: Mapped[int]
    end_col: Mapped[int]
    complexity: Mapped[int | None]
    complexity_is_approximate: Mapped[bool] = mapped_column(Boolean)
    max_nesting: Mapped[int | None]


class DependencyEdge(Base):
    __tablename__ = "dependency_edges"
    __table_args__ = (
        *_in_snapshot(),
        ForeignKeyConstraint(
            ["organization_id", "source_file_id"],
            ["snapshot_files.organization_id", "snapshot_files.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "target_file_id"],
            ["snapshot_files.organization_id", "snapshot_files.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(resolution = 'resolved') = (target_file_id IS NOT NULL)", name="target_when_resolved"
        ),
        Index("ix_dependency_edges_source", "snapshot_id", "source_file_id"),
        Index("ix_dependency_edges_target", "snapshot_id", "target_file_id"),
        Index("ix_dependency_edges_external", "snapshot_id", "target_external"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    source_file_id: Mapped[uuid.UUID]
    target_file_id: Mapped[uuid.UUID | None]
    target_external: Mapped[str | None]
    kind: Mapped[str]
    specifier: Mapped[str]
    imported_names: Mapped[list[str]] = mapped_column(JSONB)
    resolution: Mapped[str]
    resolution_note: Mapped[str | None]
    line: Mapped[int]
    col: Mapped[int]


class SymbolReference(Base):
    __tablename__ = "symbol_references"
    __table_args__ = (
        *_in_snapshot(),
        ForeignKeyConstraint(
            ["organization_id", "from_symbol_id"],
            ["symbols.organization_id", "symbols.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "to_symbol_id"],
            ["symbols.organization_id", "symbols.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(confidence = 'unresolved') = (to_symbol_id IS NULL)", name="target_unless_unresolved"
        ),
        Index("ix_symbol_references_from", "snapshot_id", "from_symbol_id"),
        Index("ix_symbol_references_to", "snapshot_id", "to_symbol_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    from_symbol_id: Mapped[uuid.UUID]
    to_symbol_id: Mapped[uuid.UUID | None]
    to_name: Mapped[str]
    kind: Mapped[str]
    confidence: Mapped[str]
    line: Mapped[int]
    col: Mapped[int]


class Diagnostic(Base):
    __tablename__ = "diagnostics"
    __table_args__ = (
        *_in_snapshot(),
        ForeignKeyConstraint(
            ["organization_id", "file_id"],
            ["snapshot_files.organization_id", "snapshot_files.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("severity IN ('error', 'warning', 'info')", name="severity_allowed"),
        CheckConstraint("char_length(message) <= 500", name="message_length"),
        Index("ix_diagnostics_snapshot", "snapshot_id", "file_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = _organization()
    snapshot_id: Mapped[uuid.UUID]
    file_id: Mapped[uuid.UUID | None]
    severity: Mapped[str]
    code: Mapped[str]
    message: Mapped[str]
    line: Mapped[int | None]
    col: Mapped[int | None]
