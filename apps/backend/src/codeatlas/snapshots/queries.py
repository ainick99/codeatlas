"""Reading snapshots (PRD FR-EXP-1 to 3, FR-SRCH-1, FR-DASH-1 data): history, summary, the file
tree, module and symbol detail, file content, symbol search and diagnostics.

Every query is filtered by the caller's workspace and snapshot as well as by row-level security,
and every list is paged with an opaque keyset cursor over a unique sort key, so pages are stable
and each row appears exactly once (PRD AC-10). Exploration needs a finished snapshot (``ready``
or ``partial``); detail lists are capped and say when they were cut.
"""

import base64
import binascii
import json
import posixpath
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    desc,
    func,
    literal,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, aliased

from codeatlas.core.errors import (
    NotFoundError,
    QueryTimeoutError,
    SnapshotNotReadyError,
    ValidationFailedError,
)
from codeatlas.projects.models import Project
from codeatlas.snapshots.models import (
    AnalysisSnapshot,
    DependencyEdge,
    Diagnostic,
    SnapshotDirectory,
    SnapshotFile,
    SnapshotStatus,
    Symbol,
    SymbolReference,
)
from codeatlas.storage.blobs import BlobNotFoundError, BlobStore, content_key
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess
from codeatlas_analysis.engine import EngineLimits
from codeatlas_analysis.text import SourceDecodeError, decode_python, decode_utf8, split_lines

MAX_PAGE = 200
EXPLORABLE = frozenset({SnapshotStatus.READY.value, SnapshotStatus.PARTIAL.value})
PARSED = ("analyzed", "parse_error")
TOP = 10
DETAIL_SYMBOLS = 2000
DETAIL_EDGES = 1000
DETAIL_IMPORTERS = 500
DETAIL_DIAGNOSTICS = 200
DETAIL_REFERENCES = 500
MAX_QUERY = 200

# ---------------------------------------------------------------- cursors and timeouts


def encode_cursor(values: Sequence[Any]) -> str:
    raw = json.dumps([str(value) if isinstance(value, uuid.UUID) else value for value in values])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, size: int) -> list[Any]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error) as exc:
        raise _bad_cursor() from exc
    if not isinstance(values, list) or len(values) != size:
        raise _bad_cursor()
    return values


def _bad_cursor() -> ValidationFailedError:
    return ValidationFailedError(
        "The cursor is invalid.", field="cursor", problems=["invalid_cursor"]
    )


def _uuid(value: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise _bad_cursor() from exc


def limit_queries(db: Session, timeout_ms: int) -> None:
    """Bound the rest of this transaction's queries (threat model T-API-4)."""
    db.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))


def is_timeout(error: OperationalError) -> bool:
    return getattr(error.orig, "sqlstate", None) == "57014"  # query_canceled


def run_bounded[T](action: Callable[[], T]) -> T:
    """Turn a statement timeout into a domain error the API reports as 503."""
    try:
        result = action()
    except OperationalError as exc:
        if is_timeout(exc):
            raise QueryTimeoutError from exc
        raise
    return result


# ---------------------------------------------------------------- snapshots


def load_snapshot(
    db: Session, access: WorkspaceAccess, snapshot_id: uuid.UUID, *, explorable: bool = True
) -> AnalysisSnapshot:
    """A snapshot of a live project in the caller's workspace; 404 otherwise, and 409 when its
    results are needed but its analysis hasn't succeeded."""
    access.require(Permission.PROJECTS_READ)
    snapshot = db.scalar(
        select(AnalysisSnapshot)
        .join(
            Project,
            and_(
                Project.organization_id == AnalysisSnapshot.organization_id,
                Project.id == AnalysisSnapshot.project_id,
            ),
        )
        .where(
            AnalysisSnapshot.id == snapshot_id,
            AnalysisSnapshot.organization_id == access.organization.id,
            Project.deleted_at.is_(None),
        )
    )
    if snapshot is None:
        raise NotFoundError("Snapshot not found.")
    if explorable and snapshot.status not in EXPLORABLE:
        raise SnapshotNotReadyError
    return snapshot


@dataclass(frozen=True, slots=True)
class SnapshotPage:
    snapshots: list[AnalysisSnapshot]
    next_cursor: str | None


def list_snapshots(
    db: Session,
    access: WorkspaceAccess,
    project_id: uuid.UUID,
    *,
    limit: int = 50,
    cursor: str | None = None,
) -> SnapshotPage:
    """A project's analysis history, newest first."""
    access.require(Permission.PROJECTS_READ)
    query = select(AnalysisSnapshot).where(
        AnalysisSnapshot.organization_id == access.organization.id,
        AnalysisSnapshot.project_id == project_id,
    )
    if cursor:
        created, identifier = decode_cursor(cursor, 2)
        try:
            moment = datetime.fromisoformat(str(created))
        except ValueError as exc:
            raise _bad_cursor() from exc
        query = query.where(
            tuple_(AnalysisSnapshot.created_at, AnalysisSnapshot.id) < (moment, _uuid(identifier))
        )
    size = max(1, min(limit, MAX_PAGE))
    rows = list(
        db.scalars(
            query.order_by(AnalysisSnapshot.created_at.desc(), AnalysisSnapshot.id.desc()).limit(
                size + 1
            )
        )
    )
    page = rows[:size]
    following = None
    if len(rows) > size and page:
        following = encode_cursor([page[-1].created_at.isoformat(), page[-1].id])
    return SnapshotPage(page, following)


@dataclass(frozen=True, slots=True)
class FileRank:
    id: uuid.UUID
    path: str
    language: str | None
    value: float


@dataclass(frozen=True, slots=True)
class Summary:
    largest: list[FileRank]
    most_complex: list[FileRank]
    hotspots: list[FileRank]
    most_depended_on: list[FileRank]
    diagnostics: list[tuple[str, str, int]]  # severity, code, count
    external_packages: list[tuple[str, str, int]]  # name, resolution, edges


def hotspot_score() -> ColumnElement[Any]:
    """Total complexity weighted by size: complexity_total * log2(2 + code lines). Labeled
    approximate wherever it's shown (both inputs are approximate)."""
    return SnapshotFile.complexity_total * (
        func.ln(2 + func.coalesce(SnapshotFile.loc_code, 0)) / func.ln(2)
    )


def summarize(db: Session, snapshot: AnalysisSnapshot) -> Summary:
    """The overview dashboard's lists (PRD FR-DASH-1)."""
    scope = (
        SnapshotFile.organization_id == snapshot.organization_id,
        SnapshotFile.snapshot_id == snapshot.id,
    )

    def ranked(value: Any, *extra: ColumnElement[bool]) -> list[FileRank]:
        rows = db.execute(
            select(SnapshotFile.id, SnapshotFile.path, SnapshotFile.language, value.label("value"))
            .where(*scope, value.is_not(None), value > 0, *extra)
            .order_by(desc("value"), SnapshotFile.path)
            .limit(TOP)
        ).all()
        return [FileRank(row.id, row.path, row.language, float(row.value)) for row in rows]

    diagnostics = db.execute(
        select(Diagnostic.severity, Diagnostic.code, func.count())
        .where(
            Diagnostic.organization_id == snapshot.organization_id,
            Diagnostic.snapshot_id == snapshot.id,
        )
        .group_by(Diagnostic.severity, Diagnostic.code)
        .order_by(func.count().desc(), Diagnostic.code)
    ).all()
    packages = db.execute(
        select(DependencyEdge.target_external, DependencyEdge.resolution, func.count())
        .where(
            DependencyEdge.organization_id == snapshot.organization_id,
            DependencyEdge.snapshot_id == snapshot.id,
            DependencyEdge.target_external.is_not(None),
        )
        .group_by(DependencyEdge.target_external, DependencyEdge.resolution)
        .order_by(func.count().desc(), DependencyEdge.target_external)
        .limit(20)
    ).all()
    return Summary(
        largest=ranked(SnapshotFile.loc_code),
        most_complex=ranked(SnapshotFile.complexity_max),
        hotspots=ranked(hotspot_score()),
        most_depended_on=ranked(SnapshotFile.fan_in),
        diagnostics=[(row[0], row[1], int(row[2])) for row in diagnostics],
        external_packages=[(str(row[0]), row[1], int(row[2])) for row in packages],
    )


# ---------------------------------------------------------------- tree


@dataclass(frozen=True, slots=True)
class TreeEntry:
    kind: str  # "directory" or "file"
    id: uuid.UUID
    name: str
    path: str
    directory: SnapshotDirectory | None = None
    file: SnapshotFile | None = None


@dataclass(frozen=True, slots=True)
class TreePage:
    directory: SnapshotDirectory
    entries: list[TreeEntry]
    next_cursor: str | None


def normalize_path(path: str | None) -> str:
    return (path or "").strip("/")


def tree(
    db: Session,
    snapshot: AnalysisSnapshot,
    path: str | None,
    *,
    limit: int = 100,
    cursor: str | None = None,
) -> TreePage:
    """One folder's children, folders first, each group by name (lazy loading, FR-EXP-1)."""
    folder_path = normalize_path(path)
    folder = db.scalar(
        select(SnapshotDirectory).where(
            SnapshotDirectory.organization_id == snapshot.organization_id,
            SnapshotDirectory.snapshot_id == snapshot.id,
            SnapshotDirectory.path == folder_path,
        )
    )
    if folder is None:
        raise NotFoundError("Folder not found in this snapshot.")
    size = max(1, min(limit, MAX_PAGE))
    group, after = 0, ""
    if cursor:
        group_value, after_value = decode_cursor(cursor, 2)
        if group_value not in (0, 1) or not isinstance(after_value, str):
            raise _bad_cursor()
        group, after = int(group_value), after_value

    entries: list[TreeEntry] = []
    if group == 0:
        folders = db.scalars(
            select(SnapshotDirectory)
            .where(
                SnapshotDirectory.organization_id == snapshot.organization_id,
                SnapshotDirectory.snapshot_id == snapshot.id,
                SnapshotDirectory.parent_id == folder.id,
                SnapshotDirectory.path > (posixpath.join(folder_path, after) if after else ""),
            )
            .order_by(SnapshotDirectory.path)
            .limit(size + 1)
        )
        entries += [
            TreeEntry(
                "directory", item.id, posixpath.basename(item.path), item.path, directory=item
            )
            for item in folders
        ]
    remaining = size + 1 - len(entries)
    if remaining > 0:
        files = db.scalars(
            select(SnapshotFile)
            .where(
                SnapshotFile.organization_id == snapshot.organization_id,
                SnapshotFile.snapshot_id == snapshot.id,
                SnapshotFile.directory_id == folder.id,
                SnapshotFile.name > (after if group == 1 else ""),
            )
            .order_by(SnapshotFile.name)
            .limit(remaining)
        )
        entries += [TreeEntry("file", item.id, item.name, item.path, file=item) for item in files]
    page = entries[:size]
    following = None
    if len(entries) > size and page:
        last = page[-1]
        following = encode_cursor([0 if last.kind == "directory" else 1, last.name])
    return TreePage(folder, page, following)


# ---------------------------------------------------------------- files


def load_file(db: Session, snapshot: AnalysisSnapshot, file_id: uuid.UUID) -> SnapshotFile:
    found = db.scalar(
        select(SnapshotFile).where(
            SnapshotFile.organization_id == snapshot.organization_id,
            SnapshotFile.snapshot_id == snapshot.id,
            SnapshotFile.id == file_id,
        )
    )
    if found is None:
        raise NotFoundError("File not found in this snapshot.")
    return found


@dataclass(frozen=True, slots=True)
class EdgeView:
    edge: DependencyEdge
    source_path: str
    target_path: str | None


@dataclass(slots=True)
class FileDetail:
    file: SnapshotFile
    symbols: list[Symbol]
    symbols_truncated: bool
    imports: list[EdgeView]
    imports_truncated: bool
    importers: list[EdgeView]
    importers_total: int
    diagnostics: list[Diagnostic]
    diagnostics_truncated: bool


def _edges(
    db: Session, snapshot: AnalysisSnapshot, condition: ColumnElement[bool], limit: int
) -> list[EdgeView]:
    source = aliased(SnapshotFile)
    target = aliased(SnapshotFile)
    rows = db.execute(
        select(DependencyEdge, source.path, target.path)
        .join(
            source,
            and_(
                source.organization_id == DependencyEdge.organization_id,
                source.id == DependencyEdge.source_file_id,
            ),
        )
        .outerjoin(
            target,
            and_(
                target.organization_id == DependencyEdge.organization_id,
                target.id == DependencyEdge.target_file_id,
            ),
        )
        .where(
            DependencyEdge.organization_id == snapshot.organization_id,
            DependencyEdge.snapshot_id == snapshot.id,
            condition,
        )
        .order_by(source.path, DependencyEdge.line, DependencyEdge.col, DependencyEdge.id)
        .limit(limit)
    ).all()
    return [EdgeView(row[0], row[1], row[2]) for row in rows]


def file_detail(db: Session, snapshot: AnalysisSnapshot, file_id: uuid.UUID) -> FileDetail:
    """A module: its symbols, imports, importers and diagnostics (FR-EXP-3)."""
    found = load_file(db, snapshot, file_id)
    symbols = list(
        db.scalars(
            select(Symbol)
            .where(
                Symbol.organization_id == snapshot.organization_id,
                Symbol.snapshot_id == snapshot.id,
                Symbol.file_id == found.id,
            )
            .order_by(Symbol.start_line, Symbol.start_col, Symbol.id)
            .limit(DETAIL_SYMBOLS + 1)
        )
    )
    imports = _edges(db, snapshot, DependencyEdge.source_file_id == found.id, DETAIL_EDGES + 1)
    importers = _edges(
        db, snapshot, DependencyEdge.target_file_id == found.id, DETAIL_IMPORTERS + 1
    )
    importers_total = db.scalar(
        select(func.count())
        .select_from(DependencyEdge)
        .where(
            DependencyEdge.organization_id == snapshot.organization_id,
            DependencyEdge.snapshot_id == snapshot.id,
            DependencyEdge.target_file_id == found.id,
        )
    )
    diagnostics = list(
        db.scalars(
            select(Diagnostic)
            .where(
                Diagnostic.organization_id == snapshot.organization_id,
                Diagnostic.snapshot_id == snapshot.id,
                Diagnostic.file_id == found.id,
            )
            .order_by(Diagnostic.line.nulls_first(), Diagnostic.id)
            .limit(DETAIL_DIAGNOSTICS + 1)
        )
    )
    return FileDetail(
        file=found,
        symbols=symbols[:DETAIL_SYMBOLS],
        symbols_truncated=len(symbols) > DETAIL_SYMBOLS,
        imports=imports[:DETAIL_EDGES],
        imports_truncated=len(imports) > DETAIL_EDGES,
        importers=importers[:DETAIL_IMPORTERS],
        importers_total=int(importers_total or 0),
        diagnostics=diagnostics[:DETAIL_DIAGNOSTICS],
        diagnostics_truncated=len(diagnostics) > DETAIL_DIAGNOSTICS,
    )


@dataclass(frozen=True, slots=True)
class FileContent:
    file: SnapshotFile
    available: bool
    reason: str | None  # why the text isn't available
    text: str | None
    line_count: int | None


def file_content(
    db: Session, blobs: BlobStore, snapshot: AnalysisSnapshot, file_id: uuid.UUID
) -> FileContent:
    """A parsed file's text, decoded the way the analyzer decoded it, for the source view. It's
    returned inside JSON, never as a document of its own (threat model T-WEB-3)."""
    found = load_file(db, snapshot, file_id)
    if not found.has_content or found.content_sha256 is None:
        reason = found.analysis_status if found.analysis_status not in PARSED else "not_stored"
        return FileContent(found, False, reason, None, None)
    try:
        data = blobs.read_bytes(
            content_key(snapshot.organization_id, found.content_sha256),
            EngineLimits().parse_bytes,
        )
    except BlobNotFoundError, ValueError:
        return FileContent(found, False, "not_stored", None, None)
    try:
        decoded = decode_python(data) if found.language == "python" else decode_utf8(data)
    except SourceDecodeError:
        return FileContent(found, False, "decode_error", None, None)
    return FileContent(found, True, None, decoded, len(split_lines(decoded)))


# ---------------------------------------------------------------- symbols


@dataclass(frozen=True, slots=True)
class SymbolHit:
    symbol: Symbol
    file_path: str
    language: str | None
    match: str  # how the query matched


@dataclass(frozen=True, slots=True)
class SymbolPage:
    items: list[SymbolHit]
    next_cursor: str | None


MATCHES = ("exact", "prefix", "substring", "qualified", "fuzzy", "all")


@dataclass(frozen=True, slots=True)
class SymbolFilters:
    query: str | None = None
    kinds: tuple[str, ...] = ()
    language: str | None = None
    path_prefix: str | None = None
    file_id: uuid.UUID | None = None
    exported: bool | None = None


def search_symbols(
    db: Session,
    snapshot: AnalysisSnapshot,
    filters: SymbolFilters,
    *,
    limit: int = 50,
    cursor: str | None = None,
) -> SymbolPage:
    """Partial or fuzzy name search with filters (FR-SRCH-1). Results come in match order: exact
    name, name prefix, name substring, qualified-name substring, then similar names (trigram
    similarity, for queries of three characters or more); within each, by name and ID."""
    lowered = func.lower(Symbol.name)
    conditions: list[ColumnElement[bool]] = [
        Symbol.organization_id == snapshot.organization_id,
        Symbol.snapshot_id == snapshot.id,
    ]
    if filters.kinds:
        conditions.append(Symbol.kind.in_(filters.kinds))
    if filters.language:
        conditions.append(SnapshotFile.language == filters.language)
    if filters.path_prefix:
        conditions.append(
            SnapshotFile.path.startswith(normalize_path(filters.path_prefix), autoescape=True)
        )
    if filters.file_id is not None:
        conditions.append(Symbol.file_id == filters.file_id)
    if filters.exported is not None:
        conditions.append(Symbol.is_exported.is_(filters.exported))

    query_text = (filters.query or "").strip()[:MAX_QUERY]
    if query_text:
        needle = query_text.lower()
        matched: ColumnElement[Any] = case(
            (lowered == needle, 0),
            (lowered.startswith(needle, autoescape=True), 1),
            (Symbol.name.icontains(query_text, autoescape=True), 2),
            (Symbol.qualified_name.icontains(query_text, autoescape=True), 3),
            else_=4,
        )
        alternatives = [
            Symbol.name.icontains(query_text, autoescape=True),
            Symbol.qualified_name.icontains(query_text, autoescape=True),
        ]
        if len(query_text) >= 3:
            alternatives.append(Symbol.name.op("%")(query_text))
        conditions.append(or_(*alternatives))
    else:
        matched = literal(5)

    query = (
        select(
            Symbol,
            SnapshotFile.path,
            SnapshotFile.language,
            matched.label("matched"),
            lowered.label("lowered"),
        )
        .join(
            SnapshotFile,
            and_(
                SnapshotFile.organization_id == Symbol.organization_id,
                SnapshotFile.id == Symbol.file_id,
            ),
        )
        .where(*conditions)
    )
    if cursor:
        rank, name, identifier = decode_cursor(cursor, 3)
        if not isinstance(rank, int) or not isinstance(name, str):
            raise _bad_cursor()
        query = query.where(tuple_(matched, lowered, Symbol.id) > (rank, name, _uuid(identifier)))
    size = max(1, min(limit, MAX_PAGE))
    rows = db.execute(query.order_by(matched, lowered, Symbol.id).limit(size + 1)).all()
    hits = [SymbolHit(row[0], row[1], row[2], MATCHES[int(row[3])]) for row in rows[:size]]
    following = None
    if len(rows) > size and hits:
        last = rows[size - 1]
        # The database's lower(), not Python's: they differ for some non-ASCII letters.
        following = encode_cursor([int(last[3]), last[4], last[0].id])
    return SymbolPage(hits, following)


def load_symbol(db: Session, snapshot: AnalysisSnapshot, symbol_id: uuid.UUID) -> Symbol:
    found = db.scalar(
        select(Symbol).where(
            Symbol.organization_id == snapshot.organization_id,
            Symbol.snapshot_id == snapshot.id,
            Symbol.id == symbol_id,
        )
    )
    if found is None:
        raise NotFoundError("Symbol not found in this snapshot.")
    return found


@dataclass(frozen=True, slots=True)
class ReferenceView:
    reference: SymbolReference
    symbol: Symbol | None  # the other end, when it's known
    file_path: str | None


@dataclass(slots=True)
class SymbolDetail:
    symbol: Symbol
    file: SnapshotFile
    parent: Symbol | None
    children: list[Symbol]
    children_truncated: bool
    outgoing: list[ReferenceView] = field(default_factory=list)
    outgoing_truncated: bool = False
    incoming: list[ReferenceView] = field(default_factory=list)
    incoming_total: int = 0


def _references(
    db: Session,
    snapshot: AnalysisSnapshot,
    condition: ColumnElement[bool],
    other_end: Any,
    limit: int,
) -> list[ReferenceView]:
    other = aliased(Symbol)
    other_file = aliased(SnapshotFile)
    rows = db.execute(
        select(SymbolReference, other, other_file.path)
        .outerjoin(
            other,
            and_(other.organization_id == SymbolReference.organization_id, other.id == other_end),
        )
        .outerjoin(
            other_file,
            and_(
                other_file.organization_id == other.organization_id, other_file.id == other.file_id
            ),
        )
        .where(
            SymbolReference.organization_id == snapshot.organization_id,
            SymbolReference.snapshot_id == snapshot.id,
            condition,
        )
        .order_by(SymbolReference.line, SymbolReference.col, SymbolReference.id)
        .limit(limit)
    ).all()
    return [ReferenceView(row[0], row[1], row[2]) for row in rows]


def symbol_detail(db: Session, snapshot: AnalysisSnapshot, symbol_id: uuid.UUID) -> SymbolDetail:
    """A symbol, where it lives, what it contains, and its approximate references (FR-EXP-3)."""
    found = load_symbol(db, snapshot, symbol_id)
    owner = load_file(db, snapshot, found.file_id)
    parent = (
        load_symbol(db, snapshot, found.parent_symbol_id)
        if found.parent_symbol_id is not None
        else None
    )
    children = list(
        db.scalars(
            select(Symbol)
            .where(
                Symbol.organization_id == snapshot.organization_id,
                Symbol.snapshot_id == snapshot.id,
                Symbol.parent_symbol_id == found.id,
            )
            .order_by(Symbol.start_line, Symbol.start_col, Symbol.id)
            .limit(DETAIL_SYMBOLS + 1)
        )
    )
    outgoing = _references(
        db,
        snapshot,
        SymbolReference.from_symbol_id == found.id,
        SymbolReference.to_symbol_id,
        DETAIL_REFERENCES + 1,
    )
    incoming = _references(
        db,
        snapshot,
        SymbolReference.to_symbol_id == found.id,
        SymbolReference.from_symbol_id,
        DETAIL_REFERENCES,
    )
    incoming_total = db.scalar(
        select(func.count())
        .select_from(SymbolReference)
        .where(
            SymbolReference.organization_id == snapshot.organization_id,
            SymbolReference.snapshot_id == snapshot.id,
            SymbolReference.to_symbol_id == found.id,
        )
    )
    return SymbolDetail(
        symbol=found,
        file=owner,
        parent=parent,
        children=children[:DETAIL_SYMBOLS],
        children_truncated=len(children) > DETAIL_SYMBOLS,
        outgoing=outgoing[:DETAIL_REFERENCES],
        outgoing_truncated=len(outgoing) > DETAIL_REFERENCES,
        incoming=incoming,
        incoming_total=int(incoming_total or 0),
    )


# ---------------------------------------------------------------- diagnostics


@dataclass(frozen=True, slots=True)
class DiagnosticView:
    diagnostic: Diagnostic
    file_path: str | None


@dataclass(frozen=True, slots=True)
class DiagnosticPage:
    items: list[DiagnosticView]
    next_cursor: str | None


def list_diagnostics(
    db: Session,
    snapshot: AnalysisSnapshot,
    *,
    severity: str | None = None,
    code: str | None = None,
    file_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> DiagnosticPage:
    """In analysis order (by file, then position), filtered by severity, code or file."""
    query = (
        select(Diagnostic, SnapshotFile.path)
        .outerjoin(
            SnapshotFile,
            and_(
                SnapshotFile.organization_id == Diagnostic.organization_id,
                SnapshotFile.id == Diagnostic.file_id,
            ),
        )
        .where(
            Diagnostic.organization_id == snapshot.organization_id,
            Diagnostic.snapshot_id == snapshot.id,
        )
    )
    if severity:
        query = query.where(Diagnostic.severity == severity)
    if code:
        query = query.where(Diagnostic.code == code)
    if file_id is not None:
        query = query.where(Diagnostic.file_id == file_id)
    if cursor:
        (identifier,) = decode_cursor(cursor, 1)
        query = query.where(Diagnostic.id > _uuid(identifier))
    size = max(1, min(limit, MAX_PAGE))
    rows = db.execute(query.order_by(Diagnostic.id).limit(size + 1)).all()
    items = [DiagnosticView(row[0], row[1]) for row in rows[:size]]
    following = encode_cursor([items[-1].diagnostic.id]) if len(rows) > size and items else None
    return DiagnosticPage(items, following)
