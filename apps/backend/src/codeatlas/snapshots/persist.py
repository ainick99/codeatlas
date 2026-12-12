"""Persisting an analysis (DATA_MODEL §4.4 and §7): file contents as blobs, then the snapshot's
rows, in the transaction that marks the snapshot ready.

- **Bulk loading.** PostgreSQL refuses ``COPY FROM`` into tables with row-level security, and
  every tenant table forces it. Rows are therefore copied into a temporary staging table (no RLS,
  dropped at commit) and moved with one ``INSERT … SELECT``, so the policy still checks every row
  against the job's workspace.
- **Blobs.** The sandbox hands over parsed files' bytes named by their SHA-256. Each is checked
  again (size and hash) before it's stored under the workspace's prefix, once per workspace
  (deduplication never crosses workspaces: threat model T-TEN-4). A transaction-scoped advisory
  lock per workspace keeps blob writes and blob cleanup from interleaving.

Callers run this inside the job's workspace-scoped session; nothing commits here.
"""

import hashlib
import posixpath
import uuid
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from psycopg import Connection, sql
from psycopg.types.json import Jsonb
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from codeatlas.snapshots.models import Blob
from codeatlas.storage.blobs import BlobStore, content_key
from codeatlas_analysis.classify import extension
from codeatlas_analysis.engine import EngineLimits
from codeatlas_analysis.model import PARSED_STATUSES
from codeatlas_analysis.results import AnalysisResults

PARSED = frozenset(status.value for status in PARSED_STATUSES)
MAX_CONTENT_BYTES = EngineLimits().parse_bytes
_BLOB_LOCK_SPACE = 4801  # advisory-lock namespace: one lock per workspace's blobs
_CHUNK = 5000

DIRECTORY_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "parent_id",
    "path",
    "depth",
    "file_count",
    "loc_code",
    "symbol_count",
)
FILE_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "directory_id",
    "path",
    "name",
    "extension",
    "language",
    "size_bytes",
    "content_sha256",
    "has_content",
    "analysis_status",
    "module_name",
    "doc_excerpt",
    "loc_code",
    "loc_comment",
    "loc_blank",
    "loc_is_approximate",
    "symbol_count",
    "complexity_max",
    "complexity_total",
    "fan_in",
    "fan_out",
)
SYMBOL_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "file_id",
    "parent_symbol_id",
    "symbol_key",
    "kind",
    "name",
    "qualified_name",
    "signature",
    "doc_excerpt",
    "is_exported",
    "start_line",
    "start_col",
    "end_line",
    "end_col",
    "complexity",
    "complexity_is_approximate",
    "max_nesting",
)
EDGE_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "source_file_id",
    "target_file_id",
    "target_external",
    "kind",
    "specifier",
    "imported_names",
    "resolution",
    "resolution_note",
    "line",
    "col",
)
REFERENCE_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "from_symbol_id",
    "to_symbol_id",
    "to_name",
    "kind",
    "confidence",
    "line",
    "col",
)
DIAGNOSTIC_COLUMNS = (
    "id",
    "organization_id",
    "snapshot_id",
    "file_id",
    "severity",
    "code",
    "message",
    "line",
    "col",
)


def lock_workspace_blobs(db: Session, organization_id: uuid.UUID) -> None:
    """Held until the transaction ends; taken by blob writes and blob cleanup alike."""
    key = int.from_bytes(organization_id.bytes[:4], "big", signed=True)
    db.execute(
        text("SELECT pg_advisory_xact_lock(:space, :key)"),
        {"space": _BLOB_LOCK_SPACE, "key": key},
    )


def _chunks[T](items: Sequence[T]) -> Iterable[Sequence[T]]:
    for start in range(0, len(items), _CHUNK):
        yield items[start : start + _CHUNK]


def store_contents(
    db: Session,
    blobs: BlobStore,
    organization_id: uuid.UUID,
    contents: Path,
    results: AnalysisResults,
) -> set[str]:
    """Store the contents the sandbox handed over; return the hashes now available as blobs.
    Call with the workspace's blob lock held (``lock_workspace_blobs``)."""
    wanted = sorted(
        {item["sha256"] for item in results.files if item["status"] in PARSED and item["sha256"]}
    )
    existing: set[str] = set()
    for chunk in _chunks(wanted):
        existing.update(
            db.scalars(
                select(Blob.sha256).where(
                    Blob.organization_id == organization_id, Blob.sha256.in_(chunk)
                )
            )
        )
    stored: set[str] = set()
    new_rows: list[dict[str, Any]] = []
    for digest in wanted:
        key = content_key(organization_id, digest)
        if digest in existing and blobs.exists(key):
            stored.add(digest)
            continue
        source = contents / digest  # a validated 64-character hexadecimal name
        if not source.is_file() or source.stat().st_size > MAX_CONTENT_BYTES:
            continue  # not handed over (content budget) or not what it should be
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            continue
        blobs.put_file(key, source)
        stored.add(digest)
        if digest not in existing:
            new_rows.append(
                {
                    "organization_id": organization_id,
                    "sha256": digest,
                    "size_bytes": source.stat().st_size,
                    "storage_key": key,
                }
            )
    for chunk in _chunks(new_rows):
        db.execute(pg_insert(Blob).values(list(chunk)).on_conflict_do_nothing())
    return stored


def _copy_rows(
    connection: Connection[Any], table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]
) -> None:
    """COPY into a temporary staging table, then INSERT … SELECT so row-level security checks
    every row (COPY FROM itself isn't allowed on tables with row-level security)."""
    staging = sql.Identifier(f"staging_{table}")
    target = sql.Identifier(table)
    names = sql.SQL(", ").join(sql.Identifier(column) for column in columns)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE TEMPORARY TABLE {} (LIKE {}) ON COMMIT DROP").format(staging, target)
        )
        with cursor.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(staging, names)) as copy:
            for row in rows:
                copy.write_row(row)
        cursor.execute(
            sql.SQL("INSERT INTO {} ({}) SELECT {} FROM {}").format(target, names, names, staging)
        )
        cursor.execute(sql.SQL("DROP TABLE {}").format(staging))


def _directories(
    files: list[dict[str, Any]],
) -> tuple[dict[str, uuid.UUID], list[tuple[Any, ...]]]:
    """Every folder that holds a file, at any depth, with totals for everything below it."""
    totals: dict[str, list[int]] = {"": [0, 0, 0]}  # files, code lines, symbols
    for item in files:
        lines = item["lines"]["code"] if item["lines"] else 0
        folder = posixpath.dirname(item["path"])
        while True:
            entry = totals.setdefault(folder, [0, 0, 0])
            entry[0] += 1
            entry[1] += lines
            entry[2] += item["symbols"]
            if not folder:
                break
            folder = posixpath.dirname(folder)
    ids = {path: uuid.uuid7() for path in sorted(totals)}
    rows = [
        (
            ids[path],
            None if not path else ids[posixpath.dirname(path)],
            path,
            0 if not path else path.count("/") + 1,
            *totals[path],
        )
        for path in sorted(totals)
    ]
    return ids, rows


def persist_snapshot(
    db: Session,
    *,
    organization_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    results: AnalysisResults,
    stored: set[str],
) -> None:
    """Insert the snapshot's rows in dependency order: directories, files, symbols, edges,
    references, diagnostics."""
    connection = db.connection().connection.driver_connection
    assert isinstance(connection, Connection)  # noqa: S101 - psycopg is the only driver
    scope = (organization_id, snapshot_id)
    files = results.files

    directory_ids, directory_rows = _directories(files)
    _copy_rows(
        connection,
        "snapshot_directories",
        DIRECTORY_COLUMNS,
        ((row[0], *scope, *row[1:]) for row in directory_rows),
    )

    file_ids = [uuid.uuid7() for _ in files]
    file_rows = []
    for position, item in enumerate(files):
        path: str = item["path"]
        lines = item["lines"]
        complexity = item["complexity"]
        digest = item["sha256"]
        file_rows.append(
            (
                file_ids[position],
                *scope,
                directory_ids[posixpath.dirname(path)],
                path,
                posixpath.basename(path),
                extension(path),
                item["language"],
                item["size"],
                digest,
                digest is not None and item["status"] in PARSED and digest in stored,
                item["status"],
                item["module"],
                item["doc"],
                lines["code"] if lines else None,
                lines["comment"] if lines else None,
                lines["blank"] if lines else None,
                bool(lines and lines["approximate"]),
                item["symbols"],
                complexity["max"] if complexity else None,
                complexity["total"] if complexity else None,
                item["fan_in"],
                item["fan_out"],
            )
        )
    _copy_rows(connection, "snapshot_files", FILE_COLUMNS, file_rows)

    symbol_ids = {row[0]: uuid.uuid7() for row in results.symbols}
    _copy_rows(
        connection,
        "symbols",
        SYMBOL_COLUMNS,
        (
            (
                symbol_ids[key],
                *scope,
                file_ids[file],
                None if parent is None else symbol_ids[parent],
                key,
                kind,
                name,
                qualified,
                signature,
                doc,
                exported,
                start_line,
                start_col,
                end_line,
                end_col,
                complexity,
                complexity is not None,  # decision-point counting is always approximate
                nesting,
            )
            for (
                key,
                file,
                parent,
                kind,
                name,
                qualified,
                signature,
                doc,
                exported,
                start_line,
                start_col,
                end_line,
                end_col,
                complexity,
                nesting,
            ) in results.symbols
        ),
    )
    _copy_rows(
        connection,
        "dependency_edges",
        EDGE_COLUMNS,
        (
            (
                uuid.uuid7(),
                *scope,
                file_ids[file],
                None if target is None else file_ids[target],
                external,
                kind,
                specifier,
                Jsonb(names),
                resolution,
                note,
                line,
                col,
            )
            for file, line, col, kind, specifier, names, resolution, target, external, note in (
                results.edges
            )
        ),
    )
    _copy_rows(
        connection,
        "symbol_references",
        REFERENCE_COLUMNS,
        (
            (
                uuid.uuid7(),
                *scope,
                symbol_ids[source],
                None if target is None else symbol_ids[target],
                name,
                kind,
                confidence,
                line,
                col,
            )
            for source, kind, name, line, col, target, confidence in results.references
        ),
    )
    _copy_rows(
        connection,
        "diagnostics",
        DIAGNOSTIC_COLUMNS,
        (
            (
                uuid.uuid7(),
                *scope,
                None if file is None else file_ids[file],
                severity,
                code,
                message,
                line,
                col,
            )
            for file, severity, code, message, line, col in results.diagnostics
        ),
    )
