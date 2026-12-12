"""Snapshots: history, summary, tree, files, symbols, diagnostics, dependency graph and change
impact (PRD FR-EXP-1 to 3, FR-SRCH-1, FR-GRAPH-1, FR-IMP-1; SYSTEM_DESIGN §8 and §10).

Every route is scoped to the caller's workspace and open to all its members (viewers included).
Exploration needs a finished snapshot (409 ``snapshot_not_ready`` otherwise). Approximate values
say so in their fields; graph and impact responses carry a schema version and explicit warnings.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from codeatlas.api.deps import AppSettings, Blobs, DbSession, Workspace
from codeatlas.api.errors import error_responses
from codeatlas.api.routes.projects import SnapshotOut
from codeatlas.projects.service import load_project
from codeatlas.snapshots import graph as graphs
from codeatlas.snapshots import queries
from codeatlas.snapshots.models import (
    DependencyEdge,
    Diagnostic,
    SnapshotDirectory,
    SnapshotFile,
    Symbol,
)

router = APIRouter(prefix="/api/v1/orgs/{workspace_id}", tags=["snapshots"])

Limit = Annotated[int, Query(ge=1, le=queries.MAX_PAGE)]
Cursor = Annotated[str | None, Query(max_length=500)]
SymbolKindName = Literal[
    "class",
    "function",
    "method",
    "variable",
    "constant",
    "interface",
    "type_alias",
    "enum",
    "namespace",
]
READ_ERRORS = error_responses(401, 404, 409, 422)
BOUNDED_ERRORS = error_responses(401, 404, 409, 422, 503)

# ---------------------------------------------------------------- shared shapes


class FileRefOut(BaseModel):
    id: uuid.UUID
    path: str


class SnapshotPageOut(BaseModel):
    items: list[SnapshotOut]
    next_cursor: str | None


class FileRankOut(BaseModel):
    id: uuid.UUID
    path: str
    language: str | None
    value: float


class DiagnosticCountOut(BaseModel):
    severity: str
    code: str
    count: int


class PackageOut(BaseModel):
    name: str
    resolution: str = Field(description="stdlib or external.")
    edges: int


class SummaryOut(BaseModel):
    largest: list[FileRankOut] = Field(description="By lines of code.")
    most_complex: list[FileRankOut] = Field(
        description="By the highest function complexity (approximate)."
    )
    hotspots: list[FileRankOut] = Field(
        description="By total complexity * log2(2 + lines of code); approximate."
    )
    most_depended_on: list[FileRankOut] = Field(description="By fan-in (files importing it).")
    diagnostics: list[DiagnosticCountOut]
    external_packages: list[PackageOut]


class SnapshotDetailOut(BaseModel):
    snapshot: SnapshotOut
    summary: SummaryOut | None = Field(description="Null until the analysis has succeeded.")


class LinesOut(BaseModel):
    code: int
    comment: int
    blank: int
    approximate: bool


class ComplexityOut(BaseModel):
    max: int
    total: int
    approximate: Literal[True] = True


class FileOut(BaseModel):
    id: uuid.UUID
    path: str
    name: str
    extension: str
    language: str | None
    status: str
    size_bytes: int
    content_sha256: str | None
    has_content: bool
    module_name: str | None
    doc_excerpt: str | None
    lines: LinesOut | None
    symbol_count: int
    complexity: ComplexityOut | None
    fan_in: int
    fan_out: int

    @classmethod
    def of(cls, item: SnapshotFile) -> FileOut:
        lines = None
        if item.loc_code is not None:
            lines = LinesOut(
                code=item.loc_code,
                comment=item.loc_comment or 0,
                blank=item.loc_blank or 0,
                approximate=item.loc_is_approximate,
            )
        complexity = None
        if item.complexity_max is not None and item.complexity_total is not None:
            complexity = ComplexityOut(max=item.complexity_max, total=item.complexity_total)
        return cls(
            id=item.id,
            path=item.path,
            name=item.name,
            extension=item.extension,
            language=item.language,
            status=item.analysis_status,
            size_bytes=item.size_bytes,
            content_sha256=item.content_sha256,
            has_content=item.has_content,
            module_name=item.module_name,
            doc_excerpt=item.doc_excerpt,
            lines=lines,
            symbol_count=item.symbol_count,
            complexity=complexity,
            fan_in=item.fan_in,
            fan_out=item.fan_out,
        )


class SymbolOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    kind: str
    name: str
    qualified_name: str
    signature: str | None
    doc_excerpt: str | None
    is_exported: bool
    start_line: int
    start_col: int
    end_line: int
    end_col: int = Field(description="Columns are 1-based characters; the end is exclusive.")
    complexity: int | None
    complexity_is_approximate: bool
    max_nesting: int | None

    @classmethod
    def of(cls, item: Symbol) -> SymbolOut:
        return cls(
            id=item.id,
            parent_id=item.parent_symbol_id,
            kind=item.kind,
            name=item.name,
            qualified_name=item.qualified_name,
            signature=item.signature,
            doc_excerpt=item.doc_excerpt,
            is_exported=item.is_exported,
            start_line=item.start_line,
            start_col=item.start_col,
            end_line=item.end_line,
            end_col=item.end_col,
            complexity=item.complexity,
            complexity_is_approximate=item.complexity_is_approximate,
            max_nesting=item.max_nesting,
        )


class EdgeOut(BaseModel):
    id: uuid.UUID
    kind: str
    specifier: str
    imported_names: list[str]
    resolution: str = Field(description="resolved, stdlib, external, unresolved or dynamic.")
    resolution_note: str | None
    line: int
    col: int
    source: FileRefOut
    target: FileRefOut | None
    target_external: str | None

    @classmethod
    def of(cls, view: queries.EdgeView) -> EdgeOut:
        edge: DependencyEdge = view.edge
        target = None
        if edge.target_file_id is not None and view.target_path is not None:
            target = FileRefOut(id=edge.target_file_id, path=view.target_path)
        return cls(
            id=edge.id,
            kind=edge.kind,
            specifier=edge.specifier,
            imported_names=list(edge.imported_names),
            resolution=edge.resolution,
            resolution_note=edge.resolution_note,
            line=edge.line,
            col=edge.col,
            source=FileRefOut(id=edge.source_file_id, path=view.source_path),
            target=target,
            target_external=edge.target_external,
        )


class DiagnosticOut(BaseModel):
    id: uuid.UUID
    severity: str
    code: str
    message: str
    line: int | None
    col: int | None
    file: FileRefOut | None

    @classmethod
    def of(cls, item: Diagnostic, path: str | None) -> DiagnosticOut:
        owner = None
        if item.file_id is not None and path is not None:
            owner = FileRefOut(id=item.file_id, path=path)
        return cls(
            id=item.id,
            severity=item.severity,
            code=item.code,
            message=item.message,
            line=item.line,
            col=item.col,
            file=owner,
        )


# ---------------------------------------------------------------- history and summary


@router.get("/projects/{project_id}/snapshots", responses=error_responses(401, 404, 422))
def list_snapshots(
    project_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> SnapshotPageOut:
    project = load_project(db, access, project_id)
    page = queries.list_snapshots(db, access, project.id, limit=limit, cursor=cursor)
    return SnapshotPageOut(
        items=[SnapshotOut.of(item) for item in page.snapshots], next_cursor=page.next_cursor
    )


def _ranks(items: list[queries.FileRank]) -> list[FileRankOut]:
    return [
        FileRankOut(id=item.id, path=item.path, language=item.language, value=item.value)
        for item in items
    ]


@router.get("/snapshots/{snapshot_id}", responses=error_responses(401, 404))
def get_snapshot(snapshot_id: uuid.UUID, access: Workspace, db: DbSession) -> SnapshotDetailOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id, explorable=False)
    summary = None
    if snapshot.status in queries.EXPLORABLE:
        found = queries.summarize(db, snapshot)
        summary = SummaryOut(
            largest=_ranks(found.largest),
            most_complex=_ranks(found.most_complex),
            hotspots=_ranks(found.hotspots),
            most_depended_on=_ranks(found.most_depended_on),
            diagnostics=[
                DiagnosticCountOut(severity=severity, code=code, count=count)
                for severity, code, count in found.diagnostics
            ],
            external_packages=[
                PackageOut(name=name, resolution=resolution, edges=edges)
                for name, resolution, edges in found.external_packages
            ],
        )
    return SnapshotDetailOut(snapshot=SnapshotOut.of(snapshot), summary=summary)


# ---------------------------------------------------------------- tree and files


class DirectoryOut(BaseModel):
    id: uuid.UUID
    path: str = Field(description='"" for the root.')
    file_count: int = Field(description="Files at any depth below this folder.")
    loc_code: int
    symbol_count: int

    @classmethod
    def of(cls, item: SnapshotDirectory) -> DirectoryOut:
        return cls(
            id=item.id,
            path=item.path,
            file_count=item.file_count,
            loc_code=item.loc_code,
            symbol_count=item.symbol_count,
        )


class TreeEntryOut(BaseModel):
    kind: Literal["directory", "file"]
    id: uuid.UUID
    name: str
    path: str
    directory: DirectoryOut | None
    file: FileOut | None


class TreeOut(BaseModel):
    directory: DirectoryOut
    entries: list[TreeEntryOut] = Field(description="Folders first, then files, each by name.")
    next_cursor: str | None


@router.get("/snapshots/{snapshot_id}/tree", responses=READ_ERRORS)
def get_tree(
    snapshot_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    path: Annotated[str, Query(max_length=1024)] = "",
    limit: Annotated[int, Query(ge=1, le=queries.MAX_PAGE)] = 100,
    cursor: Cursor = None,
) -> TreeOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    page = queries.tree(db, snapshot, path, limit=limit, cursor=cursor)
    return TreeOut(
        directory=DirectoryOut.of(page.directory),
        entries=[
            TreeEntryOut(
                kind="directory" if entry.kind == "directory" else "file",
                id=entry.id,
                name=entry.name,
                path=entry.path,
                directory=DirectoryOut.of(entry.directory) if entry.directory else None,
                file=FileOut.of(entry.file) if entry.file else None,
            )
            for entry in page.entries
        ],
        next_cursor=page.next_cursor,
    )


class FileDetailOut(BaseModel):
    file: FileOut
    symbols: list[SymbolOut]
    symbols_truncated: bool
    imports: list[EdgeOut]
    imports_truncated: bool
    importers: list[EdgeOut]
    importers_total: int
    diagnostics: list[DiagnosticOut]
    diagnostics_truncated: bool


@router.get("/snapshots/{snapshot_id}/files/{file_id}", responses=READ_ERRORS)
def get_file(
    snapshot_id: uuid.UUID, file_id: uuid.UUID, access: Workspace, db: DbSession
) -> FileDetailOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    detail = queries.file_detail(db, snapshot, file_id)
    path = detail.file.path
    return FileDetailOut(
        file=FileOut.of(detail.file),
        symbols=[SymbolOut.of(item) for item in detail.symbols],
        symbols_truncated=detail.symbols_truncated,
        imports=[EdgeOut.of(item) for item in detail.imports],
        imports_truncated=detail.imports_truncated,
        importers=[EdgeOut.of(item) for item in detail.importers],
        importers_total=detail.importers_total,
        diagnostics=[DiagnosticOut.of(item, path) for item in detail.diagnostics],
        diagnostics_truncated=detail.diagnostics_truncated,
    )


class FileContentOut(BaseModel):
    file_id: uuid.UUID
    path: str
    language: str | None
    available: bool
    reason: str | None = Field(
        description="Why the text isn't available: the file's status, or not_stored."
    )
    text: str | None = Field(
        description="The file's text with newlines normalized; display it as text, never as markup."
    )
    line_count: int | None


@router.get("/snapshots/{snapshot_id}/files/{file_id}/content", responses=READ_ERRORS)
def get_file_content(
    snapshot_id: uuid.UUID, file_id: uuid.UUID, access: Workspace, db: DbSession, blobs: Blobs
) -> FileContentOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    content = queries.file_content(db, blobs, snapshot, file_id)
    return FileContentOut(
        file_id=content.file.id,
        path=content.file.path,
        language=content.file.language,
        available=content.available,
        reason=content.reason,
        text=content.text,
        line_count=content.line_count,
    )


# ---------------------------------------------------------------- symbols


class SymbolFileOut(BaseModel):
    id: uuid.UUID
    path: str
    language: str | None


class SymbolHitOut(SymbolOut):
    file: SymbolFileOut
    match: str = Field(
        description="exact, prefix, substring, qualified or fuzzy; all without a query."
    )


class SymbolPageOut(BaseModel):
    items: list[SymbolHitOut]
    next_cursor: str | None


@router.get("/snapshots/{snapshot_id}/symbols", responses=BOUNDED_ERRORS)
def search_symbols(
    snapshot_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    settings: AppSettings,
    q: Annotated[str | None, Query(max_length=queries.MAX_QUERY)] = None,
    kind: Annotated[list[SymbolKindName] | None, Query(max_length=9)] = None,
    language: Annotated[str | None, Query(max_length=32)] = None,
    path_prefix: Annotated[str | None, Query(max_length=1024)] = None,
    file: uuid.UUID | None = None,
    exported: bool | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> SymbolPageOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    queries.limit_queries(db, settings.query_timeout_ms)
    filters = queries.SymbolFilters(
        query=q,
        kinds=tuple(kind or ()),
        language=language,
        path_prefix=path_prefix,
        file_id=file,
        exported=exported,
    )
    page: queries.SymbolPage = queries.run_bounded(
        lambda: queries.search_symbols(db, snapshot, filters, limit=limit, cursor=cursor)
    )
    items = []
    for hit in page.items:
        base = SymbolOut.of(hit.symbol).model_dump()
        owner = SymbolFileOut(id=hit.symbol.file_id, path=hit.file_path, language=hit.language)
        items.append(SymbolHitOut(**base, file=owner, match=hit.match))
    return SymbolPageOut(items=items, next_cursor=page.next_cursor)


class SymbolRefOut(BaseModel):
    id: uuid.UUID
    name: str
    qualified_name: str
    kind: str
    file: FileRefOut


class ReferenceOut(BaseModel):
    id: uuid.UUID
    kind: str = Field(description="call, base_class or decorator.")
    name: str = Field(description="The name as written in the source.")
    confidence: str = Field(description="name_match, import_match or unresolved.")
    line: int
    col: int
    symbol: SymbolRefOut | None = Field(description="The other end, when it was matched.")


def _reference(view: queries.ReferenceView) -> ReferenceOut:
    other = None
    if view.symbol is not None and view.file_path is not None:
        other = SymbolRefOut(
            id=view.symbol.id,
            name=view.symbol.name,
            qualified_name=view.symbol.qualified_name,
            kind=view.symbol.kind,
            file=FileRefOut(id=view.symbol.file_id, path=view.file_path),
        )
    reference = view.reference
    return ReferenceOut(
        id=reference.id,
        kind=reference.kind,
        name=reference.to_name,
        confidence=reference.confidence,
        line=reference.line,
        col=reference.col,
        symbol=other,
    )


class SymbolDetailOut(BaseModel):
    symbol: SymbolOut
    file: FileRefOut
    parent: SymbolOut | None
    children: list[SymbolOut]
    children_truncated: bool
    references_out: list[ReferenceOut] = Field(description="What this symbol refers to.")
    references_out_truncated: bool
    references_in: list[ReferenceOut] = Field(description="What refers to this symbol.")
    references_in_total: int
    references_are_approximate: Literal[True] = True


@router.get("/snapshots/{snapshot_id}/symbols/{symbol_id}", responses=READ_ERRORS)
def get_symbol(
    snapshot_id: uuid.UUID, symbol_id: uuid.UUID, access: Workspace, db: DbSession
) -> SymbolDetailOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    detail = queries.symbol_detail(db, snapshot, symbol_id)
    return SymbolDetailOut(
        symbol=SymbolOut.of(detail.symbol),
        file=FileRefOut(id=detail.file.id, path=detail.file.path),
        parent=SymbolOut.of(detail.parent) if detail.parent else None,
        children=[SymbolOut.of(item) for item in detail.children],
        children_truncated=detail.children_truncated,
        references_out=[_reference(item) for item in detail.outgoing],
        references_out_truncated=detail.outgoing_truncated,
        references_in=[_reference(item) for item in detail.incoming],
        references_in_total=detail.incoming_total,
    )


# ---------------------------------------------------------------- diagnostics


class DiagnosticPageOut(BaseModel):
    items: list[DiagnosticOut]
    next_cursor: str | None


@router.get("/snapshots/{snapshot_id}/diagnostics", responses=READ_ERRORS)
def list_diagnostics(
    snapshot_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    severity: Literal["error", "warning", "info"] | None = None,
    code: Annotated[str | None, Query(max_length=64)] = None,
    file: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> DiagnosticPageOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    page = queries.list_diagnostics(
        db, snapshot, severity=severity, code=code, file_id=file, limit=limit, cursor=cursor
    )
    return DiagnosticPageOut(
        items=[DiagnosticOut.of(item.diagnostic, item.file_path) for item in page.items],
        next_cursor=page.next_cursor,
    )


# ---------------------------------------------------------------- graph and impact


class CaveatOut(BaseModel):
    code: str = Field(
        description=(
            "unresolved_imports_present, dynamic_imports_present, files_not_fully_parsed, "
            "snapshot_partial, external_imports_hidden or depth_limit_reached."
        )
    )
    count: int


class NodeOut(BaseModel):
    id: str = Field(description='"dir:<path>", "file:<path>" or "ext:<package>".')
    kind: Literal["directory", "file", "external"]
    label: str
    path: str | None
    file_id: uuid.UUID | None
    language: str | None
    status: str | None = Field(description="File status; stdlib or external for packages.")
    languages: dict[str, int]
    metrics: dict[str, int]


class GraphEdgeOut(BaseModel):
    id: str
    source: str
    target: str
    kind: Literal["imports"] = "imports"
    import_kinds: list[str]
    weight: int = Field(description="Import statements between the two nodes.")
    resolution: str


class GraphCountsOut(BaseModel):
    nodes: int
    edges: int
    omitted_nodes: int
    omitted_edges: int


class GraphOut(BaseModel):
    schema_version: Literal["graph.v1"] = graphs.GRAPH_SCHEMA
    snapshot_id: uuid.UUID
    level: Literal["directory", "file"]
    focus: str | None
    depth: int | None
    nodes: list[NodeOut]
    edges: list[GraphEdgeOut]
    counts: GraphCountsOut
    truncated: bool
    warnings: list[CaveatOut]


def _node_kind(kind: str) -> Literal["directory", "file", "external"]:
    if kind == "directory":
        return "directory"
    return "file" if kind == "file" else "external"


@router.get("/snapshots/{snapshot_id}/graph", responses=BOUNDED_ERRORS)
def get_graph(
    snapshot_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    settings: AppSettings,
    level: Literal["directory", "file"] = "directory",
    focus: Annotated[str | None, Query(max_length=1100)] = None,
    depth: Annotated[int | None, Query(ge=1, le=graphs.MAX_FOCUS_DEPTH)] = None,
    include_external: bool = False,
    max_nodes: Annotated[int, Query(ge=1, le=graphs.MAX_NODES)] = graphs.DEFAULT_MAX_NODES,
) -> GraphOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    queries.limit_queries(db, settings.query_timeout_ms)
    built: graphs.Graph = queries.run_bounded(
        lambda: graphs.build_graph(
            db,
            snapshot,
            level=level,
            focus=focus,
            depth=depth,
            include_external=include_external,
            max_nodes=max_nodes,
        )
    )
    return GraphOut(
        snapshot_id=built.snapshot_id,
        level=level,
        focus=built.focus,
        depth=built.depth,
        nodes=[
            NodeOut(
                id=node.id,
                kind=_node_kind(node.kind),
                label=node.label,
                path=node.path,
                file_id=node.file_id,
                language=node.language,
                status=node.status,
                languages=node.languages,
                metrics=node.metrics,
            )
            for node in built.nodes
        ],
        edges=[
            GraphEdgeOut(
                id=edge.id,
                source=edge.source,
                target=edge.target,
                import_kinds=edge.kinds,
                weight=edge.weight,
                resolution=edge.resolution,
            )
            for edge in built.edges
        ],
        counts=GraphCountsOut(
            nodes=len(built.nodes),
            edges=len(built.edges),
            omitted_nodes=built.omitted_nodes,
            omitted_edges=built.omitted_edges,
        ),
        truncated=built.truncated,
        warnings=[CaveatOut(code=item.code, count=item.count) for item in built.warnings],
    )


class DependentOut(BaseModel):
    file: FileRefOut
    distance: int = Field(description="Import steps from this file to an input file.")
    via: list[str] = Field(description="One shortest path, from this file to an input file.")


class SymbolUseOut(BaseModel):
    symbol: SymbolRefOut
    kind: str
    confidence: str
    line: int


class ImpactOut(BaseModel):
    schema_version: Literal["impact.v1"] = graphs.IMPACT_SCHEMA
    snapshot_id: uuid.UUID
    granularity: Literal["file"] = Field(
        "file", description="Dependents are files; symbol-level references are listed separately."
    )
    targets: list[FileRefOut]
    symbol_id: uuid.UUID | None
    depth: int
    dependents: list[DependentOut]
    truncated: bool
    completeness: Literal["complete_for_static_imports", "may_be_incomplete"]
    reasons: list[CaveatOut]
    symbol_references: list[SymbolUseOut] = Field(
        description="Approximate references to the input symbol, when one was given."
    )


@router.get("/snapshots/{snapshot_id}/impact", responses=BOUNDED_ERRORS)
def get_impact(
    snapshot_id: uuid.UUID,
    access: Workspace,
    db: DbSession,
    settings: AppSettings,
    file: Annotated[list[uuid.UUID] | None, Query(max_length=graphs.MAX_TARGETS)] = None,
    symbol: uuid.UUID | None = None,
    depth: Annotated[int | None, Query(ge=1, le=graphs.MAX_IMPACT_DEPTH)] = None,
) -> ImpactOut:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    queries.limit_queries(db, settings.query_timeout_ms)
    found: graphs.Impact = queries.run_bounded(
        lambda: graphs.analyze_impact(
            db, snapshot, file_ids=file or (), symbol_id=symbol, depth=depth
        )
    )
    return ImpactOut(
        snapshot_id=found.snapshot_id,
        targets=[FileRefOut(id=item.id, path=item.path) for item in found.targets],
        symbol_id=found.symbol_id,
        depth=found.depth,
        dependents=[
            DependentOut(
                file=FileRefOut(id=item.file.id, path=item.file.path),
                distance=item.distance,
                via=item.via,
            )
            for item in found.dependents
        ],
        truncated=found.truncated,
        completeness="may_be_incomplete"
        if found.completeness == "may_be_incomplete"
        else "complete_for_static_imports",
        reasons=[CaveatOut(code=item.code, count=item.count) for item in found.reasons],
        symbol_references=[
            SymbolUseOut(
                symbol=SymbolRefOut(
                    id=use.symbol_id,
                    name=use.name,
                    qualified_name=use.qualified_name,
                    kind=use.symbol_kind,
                    file=FileRefOut(id=use.file.id, path=use.file.path),
                ),
                kind=use.kind,
                confidence=use.confidence,
                line=use.line,
            )
            for use in found.symbol_references
        ],
    )
