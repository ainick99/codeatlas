"""Dependency graph (``graph.v1``) and change impact (``impact.v1``) over a snapshot (PRD
FR-GRAPH-1, FR-IMP-1; SYSTEM_DESIGN §10).

Both are built only from **resolved** file-to-file edges: relationships the analyzer verified
against the archive. Nothing is inferred. Whatever could hide a relationship (unresolved or
dynamic imports, files that didn't parse, rows left out of a partial snapshot, a depth limit, a
size cap) is reported explicitly, so a graph or an impact set is never presented as more complete
than it is.
"""

import posixpath
import uuid
from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased

from codeatlas.core.errors import NotFoundError, ValidationFailedError
from codeatlas.snapshots.models import (
    AnalysisSnapshot,
    DependencyEdge,
    SnapshotFile,
    Symbol,
    SymbolReference,
)

GRAPH_SCHEMA: Final = "graph.v1"
IMPACT_SCHEMA: Final = "impact.v1"
DEFAULT_MAX_NODES = 1500  # PRD NFR-PERF-3
MAX_NODES = 5000
MAX_EDGES = 10_000
DEFAULT_FOCUS_DEPTH = 1
MAX_FOCUS_DEPTH = 5
DEFAULT_IMPACT_DEPTH = 3
MAX_IMPACT_DEPTH = 10
MAX_DEPENDENTS = 5000
MAX_TARGETS = 50
MAX_SYMBOL_REFERENCES = 200
PARSED = ("analyzed", "parse_error")


@dataclass(frozen=True, slots=True)
class Caveat:
    code: str
    count: int


@dataclass(slots=True)
class Node:
    id: str
    kind: str  # "directory", "file" or "external"
    label: str
    path: str | None
    file_id: uuid.UUID | None = None
    language: str | None = None
    status: str | None = None
    languages: dict[str, int] = field(default_factory=dict)
    metrics: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class Edge:
    source: str
    target: str
    weight: int
    resolution: str  # "resolved", or "external"/"stdlib" for external nodes
    kinds: list[str]

    @property
    def id(self) -> str:
        return f"{self.source}->{self.target}"


@dataclass(slots=True)
class Graph:
    snapshot_id: uuid.UUID
    level: str
    focus: str | None
    depth: int | None
    nodes: list[Node]
    edges: list[Edge]
    omitted_nodes: int
    omitted_edges: int
    warnings: list[Caveat]

    @property
    def truncated(self) -> bool:
        return self.omitted_nodes > 0 or self.omitted_edges > 0


@dataclass(frozen=True, slots=True)
class _File:
    id: uuid.UUID
    path: str
    language: str | None
    status: str
    loc_code: int
    symbols: int
    complexity_max: int


def _files(db: Session, snapshot: AnalysisSnapshot) -> dict[uuid.UUID, _File]:
    rows = db.execute(
        select(
            SnapshotFile.id,
            SnapshotFile.path,
            SnapshotFile.language,
            SnapshotFile.analysis_status,
            SnapshotFile.loc_code,
            SnapshotFile.symbol_count,
            SnapshotFile.complexity_max,
        ).where(
            SnapshotFile.organization_id == snapshot.organization_id,
            SnapshotFile.snapshot_id == snapshot.id,
        )
    ).all()
    return {
        row[0]: _File(row[0], row[1], row[2], row[3], row[4] or 0, row[5], row[6] or 0)
        for row in rows
    }


def _edge_scope(snapshot: AnalysisSnapshot) -> tuple[Any, ...]:
    return (
        DependencyEdge.organization_id == snapshot.organization_id,
        DependencyEdge.snapshot_id == snapshot.id,
    )


def snapshot_warnings(db: Session, snapshot: AnalysisSnapshot) -> list[Caveat]:
    """What could hide relationships anywhere in this snapshot."""
    counts = dict(
        db.execute(
            select(DependencyEdge.resolution, func.count())
            .where(
                *_edge_scope(snapshot),
                DependencyEdge.resolution.in_(("unresolved", "dynamic")),
            )
            .group_by(DependencyEdge.resolution)
        ).all()
    )
    failed = db.scalar(
        select(func.count())
        .select_from(SnapshotFile)
        .where(
            SnapshotFile.organization_id == snapshot.organization_id,
            SnapshotFile.snapshot_id == snapshot.id,
            SnapshotFile.analysis_status.in_(("parse_error", "decode_error")),
        )
    )
    dropped = sum((snapshot.stats.get("truncated") or {}).values()) if snapshot.stats else 0
    found = [
        Caveat("unresolved_imports_present", int(counts.get("unresolved", 0))),
        Caveat("dynamic_imports_present", int(counts.get("dynamic", 0))),
        Caveat("files_not_fully_parsed", int(failed or 0)),
        Caveat("snapshot_partial", int(dropped)),
    ]
    return [item for item in found if item.count > 0]


def _directory_id(path: str) -> str:
    return f"dir:{posixpath.dirname(path)}"


def _neighborhood(
    adjacency: dict[str, set[str]], focus: str, depth: int
) -> tuple[set[str], dict[str, int]]:
    distance = {focus: 0}
    queue = deque([focus])
    while queue:
        current = queue.popleft()
        if distance[current] == depth:
            continue
        for neighbor in sorted(adjacency.get(current, ())):
            if neighbor not in distance:
                distance[neighbor] = distance[current] + 1
                queue.append(neighbor)
    return set(distance), distance


def build_graph(
    db: Session,
    snapshot: AnalysisSnapshot,
    *,
    level: str = "directory",
    focus: str | None = None,
    depth: int | None = None,
    include_external: bool = False,
    max_nodes: int = DEFAULT_MAX_NODES,
) -> Graph:
    files = _files(db, snapshot)
    resolutions = ["resolved", *(["external", "stdlib"] if include_external else [])]
    edge_rows = db.execute(
        select(
            DependencyEdge.source_file_id,
            DependencyEdge.target_file_id,
            DependencyEdge.target_external,
            DependencyEdge.resolution,
            DependencyEdge.kind,
            func.count(),
        )
        .where(*_edge_scope(snapshot), DependencyEdge.resolution.in_(resolutions))
        .group_by(
            DependencyEdge.source_file_id,
            DependencyEdge.target_file_id,
            DependencyEdge.target_external,
            DependencyEdge.resolution,
            DependencyEdge.kind,
        )
    ).all()

    def node_for(file: _File) -> str:
        return f"file:{file.path}" if level == "file" else _directory_id(file.path)

    nodes: dict[str, Node] = {}

    def add_file_node(file: _File) -> str:
        key = node_for(file)
        if key not in nodes:
            if level == "file":
                nodes[key] = Node(
                    key,
                    "file",
                    posixpath.basename(file.path),
                    file.path,
                    file_id=file.id,
                    language=file.language,
                    status=file.status,
                    metrics={
                        "loc_code": file.loc_code,
                        "symbols": file.symbols,
                        "complexity_max": file.complexity_max,
                    },
                )
            else:
                folder = posixpath.dirname(file.path)
                nodes[key] = Node(
                    key,
                    "directory",
                    posixpath.basename(folder) or "/",
                    folder,
                    metrics={"files": 0, "loc_code": 0, "internal_edges": 0},
                )
        return key

    for file in sorted(files.values(), key=lambda item: item.path):
        if file.status in PARSED:
            key = add_file_node(file)
            if level == "directory":
                node = nodes[key]
                node.metrics["files"] += 1
                node.metrics["loc_code"] += file.loc_code
                if file.language:
                    node.languages[file.language] = node.languages.get(file.language, 0) + 1

    weights: Counter[tuple[str, str]] = Counter()
    kinds: dict[tuple[str, str], set[str]] = defaultdict(set)
    edge_resolution: dict[tuple[str, str], str] = {}
    hidden_external = 0
    for source_id, target_id, external, resolution, kind, count in edge_rows:
        source = add_file_node(files[source_id])
        if resolution == "resolved" and target_id is not None:
            target = add_file_node(files[target_id])
        else:
            target = f"ext:{external}"
            if target not in nodes:
                nodes[target] = Node(target, "external", external or "?", None, status=resolution)
        if source == target:
            if level == "directory":
                nodes[source].metrics["internal_edges"] += int(count)
            continue
        pair = (source, target)
        weights[pair] += int(count)
        kinds[pair].add(kind)
        edge_resolution[pair] = resolution
    if not include_external:
        hidden_external = int(
            db.scalar(
                select(func.count())
                .select_from(DependencyEdge)
                .where(
                    *_edge_scope(snapshot),
                    DependencyEdge.resolution.in_(("external", "stdlib")),
                )
            )
            or 0
        )

    outgoing: dict[str, set[str]] = defaultdict(set)
    incoming: dict[str, set[str]] = defaultdict(set)
    for source, target in weights:
        outgoing[source].add(target)
        incoming[target].add(source)
    for key, node in nodes.items():
        node.metrics["fan_out"] = len(outgoing.get(key, ()))
        node.metrics["fan_in"] = len(incoming.get(key, ()))

    selected = set(nodes)
    distance: dict[str, int] = {}
    focus_depth: int | None = None
    if focus is not None:
        if focus not in nodes:
            raise ValidationFailedError(
                "The focus node isn't in this graph.", field="focus", problems=["unknown_node"]
            )
        focus_depth = max(1, min(depth or DEFAULT_FOCUS_DEPTH, MAX_FOCUS_DEPTH))
        adjacency: dict[str, set[str]] = defaultdict(set)
        for source, target in weights:
            adjacency[source].add(target)
            adjacency[target].add(source)
        selected, distance = _neighborhood(adjacency, focus, focus_depth)

    def rank(key: str) -> tuple[int, int, str]:
        degree = len(outgoing.get(key, ())) + len(incoming.get(key, ()))
        return (distance.get(key, 0), -degree, key)

    cap = max(1, min(max_nodes, MAX_NODES))
    ordered = sorted(selected, key=rank)
    kept = set(ordered[:cap])
    edges = [
        Edge(
            source,
            target,
            weights[(source, target)],
            edge_resolution[(source, target)],
            sorted(kinds[(source, target)]),
        )
        for source, target in weights
        if source in kept and target in kept
    ]
    selected_edges = sum(
        1 for source, target in weights if source in selected and target in selected
    )
    edges.sort(key=lambda item: (-item.weight, item.id))
    shown = edges[:MAX_EDGES]
    warnings = snapshot_warnings(db, snapshot)
    if hidden_external:
        warnings.append(Caveat("external_imports_hidden", hidden_external))
    return Graph(
        snapshot_id=snapshot.id,
        level=level,
        focus=focus,
        depth=focus_depth,
        nodes=sorted((nodes[key] for key in kept), key=lambda item: item.id),
        edges=sorted(shown, key=lambda item: item.id),
        omitted_nodes=len(selected) - len(kept),
        omitted_edges=selected_edges - len(shown),
        warnings=warnings,
    )


# ---------------------------------------------------------------- impact


@dataclass(frozen=True, slots=True)
class FileRef:
    id: uuid.UUID
    path: str


@dataclass(frozen=True, slots=True)
class Dependent:
    file: FileRef
    distance: int
    via: list[str]  # one shortest path, from this file to an input file


@dataclass(frozen=True, slots=True)
class SymbolUse:
    symbol_id: uuid.UUID
    name: str
    qualified_name: str
    symbol_kind: str
    file: FileRef
    kind: str  # of the reference: call, base_class or decorator
    confidence: str
    line: int


@dataclass(slots=True)
class Impact:
    snapshot_id: uuid.UUID
    targets: list[FileRef]
    symbol_id: uuid.UUID | None
    depth: int
    dependents: list[Dependent]
    truncated: bool
    reasons: list[Caveat]
    symbol_references: list[SymbolUse]

    @property
    def completeness(self) -> str:
        """Never simply "complete": static imports are all this can see."""
        return "may_be_incomplete" if self.reasons else "complete_for_static_imports"


def _references_to(db: Session, snapshot: AnalysisSnapshot, symbol: Symbol) -> list[SymbolUse]:
    source = aliased(Symbol)
    rows = db.execute(
        select(SymbolReference, source, SnapshotFile.path)
        .join(
            source,
            and_(
                source.organization_id == SymbolReference.organization_id,
                source.id == SymbolReference.from_symbol_id,
            ),
        )
        .join(
            SnapshotFile,
            and_(
                SnapshotFile.organization_id == source.organization_id,
                SnapshotFile.id == source.file_id,
            ),
        )
        .where(
            SymbolReference.organization_id == snapshot.organization_id,
            SymbolReference.snapshot_id == snapshot.id,
            SymbolReference.to_symbol_id == symbol.id,
        )
        .order_by(SnapshotFile.path, SymbolReference.line, SymbolReference.id)
        .limit(MAX_SYMBOL_REFERENCES)
    ).all()
    return [
        SymbolUse(
            symbol_id=row[1].id,
            name=row[1].name,
            qualified_name=row[1].qualified_name,
            symbol_kind=row[1].kind,
            file=FileRef(row[1].file_id, row[2]),
            kind=row[0].kind,
            confidence=row[0].confidence,
            line=row[0].line,
        )
        for row in rows
    ]


def analyze_impact(
    db: Session,
    snapshot: AnalysisSnapshot,
    *,
    file_ids: Iterable[uuid.UUID] = (),
    symbol_id: uuid.UUID | None = None,
    depth: int | None = None,
) -> Impact:
    """The files that depend on the given files (or the file of the given symbol), directly or
    through other files, by reverse breadth-first search over resolved edges (SYSTEM_DESIGN
    §10.2). Each dependent carries its distance and one shortest path as evidence."""
    files = _files(db, snapshot)
    wanted = list(dict.fromkeys(file_ids))
    if len(wanted) > MAX_TARGETS:
        raise ValidationFailedError(
            f"At most {MAX_TARGETS} files at a time.", field="file", problems=["too_many"]
        )
    symbol: Symbol | None = None
    if symbol_id is not None:
        symbol = db.scalar(
            select(Symbol).where(
                Symbol.organization_id == snapshot.organization_id,
                Symbol.snapshot_id == snapshot.id,
                Symbol.id == symbol_id,
            )
        )
        if symbol is None:
            raise NotFoundError("Symbol not found in this snapshot.")
        wanted.append(symbol.file_id)
    if not wanted:
        raise ValidationFailedError(
            "Name at least one file or a symbol.", field="file", problems=["missing"]
        )
    for file_id in wanted:
        if file_id not in files:
            raise NotFoundError("File not found in this snapshot.")
    limit = max(1, min(depth or DEFAULT_IMPACT_DEPTH, MAX_IMPACT_DEPTH))

    importers: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for source_id, target_id in db.execute(
        select(DependencyEdge.source_file_id, DependencyEdge.target_file_id)
        .where(*_edge_scope(snapshot), DependencyEdge.resolution == "resolved")
        .distinct()
    ).all():
        if target_id is not None and source_id != target_id:
            importers[target_id].add(source_id)

    def by_path(item: uuid.UUID) -> str:
        return files[item].path

    distance = dict.fromkeys(wanted, 0)
    toward: dict[uuid.UUID, uuid.UUID] = {}
    frontier = sorted(set(wanted), key=by_path)
    cut_by_depth = False
    for level in range(1, limit + 1):
        following: list[uuid.UUID] = []
        for current in frontier:
            for importer in sorted(importers.get(current, ()), key=by_path):
                if importer not in distance:
                    distance[importer] = level
                    toward[importer] = current
                    following.append(importer)
        frontier = following
        if not frontier:
            break
    else:
        cut_by_depth = any(
            importer not in distance
            for current in frontier
            for importer in importers.get(current, ())
        )

    def evidence(item: uuid.UUID) -> list[str]:
        chain = [files[item].path]
        while item in toward:
            item = toward[item]
            chain.append(files[item].path)
        return chain

    found = sorted(
        (item for item, steps in distance.items() if steps > 0),
        key=lambda item: (distance[item], files[item].path),
    )
    dependents = [
        Dependent(FileRef(item, files[item].path), distance[item], evidence(item))
        for item in found[:MAX_DEPENDENTS]
    ]
    reasons = snapshot_warnings(db, snapshot)
    if cut_by_depth:
        reasons.append(Caveat("depth_limit_reached", limit))
    return Impact(
        snapshot_id=snapshot.id,
        targets=[FileRef(item, files[item].path) for item in dict.fromkeys(wanted)],
        symbol_id=symbol.id if symbol is not None else None,
        depth=limit,
        dependents=dependents,
        truncated=len(found) > MAX_DEPENDENTS,
        reasons=reasons,
        symbol_references=_references_to(db, snapshot, symbol) if symbol is not None else [],
    )
