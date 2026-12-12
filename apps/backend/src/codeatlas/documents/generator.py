"""Deterministic documentation (PRD FR-DOC-1; SYSTEM_DESIGN §11).

Every statement comes from the snapshot's indexed facts; nothing is inferred, summarized by a model
or measured at generation time. ``collect_facts`` reads the facts (inside the job's workspace
context); ``build_document`` is a pure function of them, so the same snapshot and generator version
always give the same content and byte-identical exports. Lists are sorted by stable keys and capped,
and every cap says how much was left out.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased

from codeatlas.documents.content import (
    DOCUMENT_SCHEMA,
    Block,
    Cell,
    Section,
    bullet_list,
    column,
    facts,
    location,
    paragraph,
    table,
)
from codeatlas.snapshots import queries
from codeatlas.snapshots.models import (
    AnalysisSnapshot,
    DependencyEdge,
    Diagnostic,
    SnapshotDirectory,
    SnapshotFile,
    SnapshotStatus,
    Symbol,
)

GENERATOR_VERSION = "doc.v1"

MAX_MODULES = 1000
MAX_DIRECTORIES = 200
MAX_DIRECTORY_DEPTH = 2
MAX_SYMBOLS = 2000
MAX_DIRECTORY_LINKS = 50
MAX_DIAGNOSTICS = 50
MAX_EXAMPLES = 20
MAX_TEXT = 160

PARSED = frozenset({"analyzed", "parse_error"})
STATUS_LABELS = {
    "analyzed": "analyzed",
    "parse_error": "parsed with errors",
    "skipped_size": "skipped: too large",
    "skipped_binary": "skipped: binary",
    "skipped_ignored": "skipped: dependency, build or generated code (including minified files)",
    "skipped_unsupported": "skipped: language not supported",
    "skipped_not_regular": "skipped: not a regular file",
    "decode_error": "skipped: not valid text",
}


# ---------------------------------------------------------------- facts


@dataclass(frozen=True, slots=True)
class ModuleFact:
    path: str
    language: str | None
    status: str
    loc_code: int | None
    symbols: int
    fan_in: int
    fan_out: int
    doc: str | None


@dataclass(frozen=True, slots=True)
class DirectoryFact:
    path: str
    files: int
    loc_code: int
    symbols: int


@dataclass(frozen=True, slots=True)
class SymbolFact:
    qualified_name: str
    kind: str
    path: str
    line: int
    exported: bool
    signature: str | None


@dataclass(frozen=True, slots=True)
class ImportFact:
    path: str
    line: int
    specifier: str
    note: str | None


@dataclass(frozen=True, slots=True)
class DiagnosticFact:
    severity: str
    code: str
    message: str
    path: str | None
    line: int | None


@dataclass(frozen=True, slots=True)
class RankFact:
    path: str
    value: float


@dataclass(slots=True)
class DocumentFacts:
    """Everything the generator may say, read from one snapshot."""

    project_name: str
    snapshot_status: str
    analyzer_version: str | None
    results_digest: str | None
    adapters: dict[str, Any]
    stats: dict[str, Any]
    language_lines: dict[str, int]
    modules: list[ModuleFact]
    module_total: int
    directories: list[DirectoryFact]
    directory_total: int
    symbols: list[SymbolFact]
    symbol_total: int
    directory_links: list[tuple[str, str, int]]
    directory_link_total: int
    most_depended_on: list[RankFact]
    largest: list[RankFact]
    most_complex: list[RankFact]
    hotspots: list[RankFact]
    external_packages: list[tuple[str, str, int]]
    diagnostic_counts: list[tuple[str, str, int]]
    diagnostics: list[DiagnosticFact]
    diagnostic_total: int
    skipped: list[tuple[str, str]]  # path, status
    unresolved: list[ImportFact]
    unresolved_total: int
    dynamic_total: int


def _first_line(text: str | None) -> str | None:
    if not text:
        return None
    line = text.strip().splitlines()[0].strip() if text.strip() else ""
    if not line:
        return None
    return line if len(line) <= MAX_TEXT else line[: MAX_TEXT - 1].rstrip() + "…"


def _short(text: str | None) -> str | None:
    if text is None:
        return None
    flat = " ".join(text.split())
    return flat if len(flat) <= MAX_TEXT else flat[: MAX_TEXT - 1].rstrip() + "…"


def _ranks(items: list[queries.FileRank]) -> list[RankFact]:
    return [RankFact(item.path, item.value) for item in items]


def collect_facts(db: Session, snapshot: AnalysisSnapshot, project_name: str) -> DocumentFacts:
    """Read the facts for one finished snapshot. Run inside the snapshot's workspace context."""
    org, snap = snapshot.organization_id, snapshot.id
    in_files = (SnapshotFile.organization_id == org, SnapshotFile.snapshot_id == snap)
    parsed = SnapshotFile.analysis_status.in_(PARSED)

    def count(statement: Any) -> int:
        return int(db.scalar(statement) or 0)

    language_lines = {
        str(language): int(lines or 0)
        for language, lines in db.execute(
            select(SnapshotFile.language, func.sum(SnapshotFile.loc_code))
            .where(*in_files, SnapshotFile.language.is_not(None))
            .group_by(SnapshotFile.language)
        ).all()
    }
    modules = [
        ModuleFact(
            path=row.path,
            language=row.language,
            status=row.analysis_status,
            loc_code=row.loc_code,
            symbols=row.symbol_count,
            fan_in=row.fan_in,
            fan_out=row.fan_out,
            doc=_first_line(row.doc_excerpt),
        )
        for row in db.execute(
            select(SnapshotFile)
            .where(*in_files, parsed)
            .order_by(SnapshotFile.path)
            .limit(MAX_MODULES)
        ).scalars()
    ]
    in_directories = (
        SnapshotDirectory.organization_id == org,
        SnapshotDirectory.snapshot_id == snap,
        SnapshotDirectory.depth.between(1, MAX_DIRECTORY_DEPTH),
    )
    directories = [
        DirectoryFact(row.path, row.file_count, int(row.loc_code), row.symbol_count)
        for row in db.execute(
            select(SnapshotDirectory)
            .where(*in_directories)
            .order_by(SnapshotDirectory.path)
            .limit(MAX_DIRECTORIES)
        ).scalars()
    ]
    in_symbols = (Symbol.organization_id == org, Symbol.snapshot_id == snap)
    symbols = [
        SymbolFact(
            row.qualified_name, row.kind, row.path, row.start_line, row.is_exported, row.signature
        )
        for row in db.execute(
            select(
                Symbol.qualified_name,
                Symbol.kind,
                SnapshotFile.path,
                Symbol.start_line,
                Symbol.is_exported,
                Symbol.signature,
            )
            .join(
                SnapshotFile,
                and_(
                    SnapshotFile.organization_id == Symbol.organization_id,
                    SnapshotFile.id == Symbol.file_id,
                ),
            )
            .where(*in_symbols)
            .order_by(SnapshotFile.path, Symbol.start_line, Symbol.start_col, Symbol.qualified_name)
            .limit(MAX_SYMBOLS)
        ).all()
    ]

    # Folder-to-folder imports: resolved edges between files in different folders.
    source = aliased(SnapshotFile)
    target = aliased(SnapshotFile)
    source_dir = aliased(SnapshotDirectory)
    target_dir = aliased(SnapshotDirectory)
    links = (
        select(source_dir.path.label("source"), target_dir.path.label("target"), func.count())
        .select_from(DependencyEdge)
        .join(
            source,
            and_(
                source.organization_id == DependencyEdge.organization_id,
                source.id == DependencyEdge.source_file_id,
            ),
        )
        .join(
            target,
            and_(
                target.organization_id == DependencyEdge.organization_id,
                target.id == DependencyEdge.target_file_id,
            ),
        )
        .join(
            source_dir,
            and_(
                source_dir.organization_id == source.organization_id,
                source_dir.id == source.directory_id,
            ),
        )
        .join(
            target_dir,
            and_(
                target_dir.organization_id == target.organization_id,
                target_dir.id == target.directory_id,
            ),
        )
        .where(
            DependencyEdge.organization_id == org,
            DependencyEdge.snapshot_id == snap,
            DependencyEdge.resolution == "resolved",
            source_dir.id != target_dir.id,
        )
        .group_by(source_dir.path, target_dir.path)
    )
    link_rows = db.execute(
        links.order_by(func.count().desc(), source_dir.path, target_dir.path).limit(
            MAX_DIRECTORY_LINKS
        )
    ).all()
    link_total = count(select(func.count()).select_from(links.subquery()))

    edge_file = aliased(SnapshotFile)
    in_edges = (DependencyEdge.organization_id == org, DependencyEdge.snapshot_id == snap)
    unresolved_query = (
        select(
            edge_file.path,
            DependencyEdge.line,
            DependencyEdge.specifier,
            DependencyEdge.resolution_note,
        )
        .join(
            edge_file,
            and_(
                edge_file.organization_id == DependencyEdge.organization_id,
                edge_file.id == DependencyEdge.source_file_id,
            ),
        )
        .where(*in_edges, DependencyEdge.resolution == "unresolved")
    )
    unresolved = [
        ImportFact(row.path, row.line, row.specifier, _short(row.resolution_note))
        for row in db.execute(
            unresolved_query.order_by(
                edge_file.path, DependencyEdge.line, DependencyEdge.specifier
            ).limit(MAX_EXAMPLES)
        ).all()
    ]

    diagnostic_file = aliased(SnapshotFile)
    in_diagnostics = (Diagnostic.organization_id == org, Diagnostic.snapshot_id == snap)
    diagnostics = [
        DiagnosticFact(row.severity, row.code, _short(row.message) or "", row.path, row.line)
        for row in db.execute(
            select(
                Diagnostic.severity,
                Diagnostic.code,
                Diagnostic.message,
                diagnostic_file.path,
                Diagnostic.line,
            )
            .outerjoin(
                diagnostic_file,
                and_(
                    diagnostic_file.organization_id == Diagnostic.organization_id,
                    diagnostic_file.id == Diagnostic.file_id,
                ),
            )
            .where(*in_diagnostics)
            .order_by(
                diagnostic_file.path.nulls_first(),
                Diagnostic.line.nulls_first(),
                Diagnostic.code,
                Diagnostic.message,
            )
            .limit(MAX_DIAGNOSTICS)
        ).all()
    ]
    summary = queries.summarize(db, snapshot)
    return DocumentFacts(
        project_name=project_name,
        snapshot_status=snapshot.status,
        analyzer_version=snapshot.analyzer_version,
        results_digest=snapshot.result_digest,
        adapters=dict(snapshot.adapter_versions or {}),
        stats=dict(snapshot.stats or {}),
        language_lines=language_lines,
        modules=modules,
        module_total=count(select(func.count()).where(*in_files, parsed)),
        directories=directories,
        directory_total=count(select(func.count()).where(*in_directories)),
        symbols=symbols,
        symbol_total=count(select(func.count()).where(*in_symbols)),
        directory_links=[(row[0], row[1], int(row[2])) for row in link_rows],
        directory_link_total=link_total,
        most_depended_on=_ranks(summary.most_depended_on),
        largest=_ranks(summary.largest),
        most_complex=_ranks(summary.most_complex),
        hotspots=_ranks(summary.hotspots),
        external_packages=summary.external_packages,
        diagnostic_counts=summary.diagnostics,
        diagnostics=diagnostics,
        diagnostic_total=count(select(func.count()).where(*in_diagnostics)),
        skipped=[
            (row.path, row.analysis_status)
            for row in db.execute(
                select(SnapshotFile.path, SnapshotFile.analysis_status)
                .where(*in_files, SnapshotFile.analysis_status.not_in(PARSED))
                .order_by(SnapshotFile.path)
                .limit(MAX_EXAMPLES)
            ).all()
        ],
        unresolved=unresolved,
        unresolved_total=count(
            select(func.count()).where(*in_edges, DependencyEdge.resolution == "unresolved")
        ),
        dynamic_total=count(
            select(func.count()).where(*in_edges, DependencyEdge.resolution == "dynamic")
        ),
    )


# ---------------------------------------------------------------- building


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else (many or one + 's')}"


def _int(value: Any) -> int:
    return int(value) if isinstance(value, int | float) else 0


def _summary(facts_: DocumentFacts) -> Section:
    stats = facts_.stats
    lines = stats.get("lines") or {}
    statuses: dict[str, int] = {str(k): _int(v) for k, v in (stats.get("statuses") or {}).items()}
    languages: dict[str, int] = {str(k): _int(v) for k, v in (stats.get("languages") or {}).items()}
    resolutions: dict[str, int] = {
        str(k): _int(v) for k, v in (stats.get("resolutions") or {}).items()
    }
    parsed = sum(statuses.get(status, 0) for status in PARSED)
    complete = facts_.snapshot_status == SnapshotStatus.READY.value
    blocks: list[Block] = [
        paragraph(
            "This document was generated from the static analysis of the uploaded archive. Every "
            "figure and list below comes from the analysis index: the code was parsed, never run, "
            "and nothing was summarized or inferred by a language model."
        ),
        facts(
            [
                ("Files", _int(stats.get("files"))),
                ("Files parsed", parsed),
                ("Folders", _int(stats.get("directories"))),
                ("Lines of code", _int(lines.get("code"))),
                ("Comment lines", _int(lines.get("comment"))),
                ("Symbols", _int(stats.get("symbols"))),
                ("Import statements", _int(stats.get("edges"))),
                ("Imports resolved to files in the archive", resolutions.get("resolved", 0)),
                ("Analysis", "complete" if complete else "partial: result limits were reached"),
            ]
        ),
    ]
    language_rows: list[dict[str, Cell]] = [
        {"language": language, "files": files, "loc": facts_.language_lines.get(language, 0)}
        for language, files in sorted(languages.items(), key=lambda item: (-item[1], item[0]))
    ]
    blocks.append(
        table(
            "Files by language",
            [
                column("language", "Language"),
                column("files", "Files", right=True),
                column("loc", "Lines of code", right=True),
            ],
            language_rows,
            empty="No file had a recognized language.",
        )
    )
    return {"id": "summary", "title": "Project summary", "blocks": blocks}


def _modules(facts_: DocumentFacts) -> Section:
    directory_rows: list[dict[str, Cell]] = [
        {
            "path": location(item.path),
            "files": item.files,
            "loc": item.loc_code,
            "symbols": item.symbols,
        }
        for item in facts_.directories
    ]
    module_rows: list[dict[str, Cell]] = [
        {
            "path": location(item.path),
            "language": item.language,
            "loc": item.loc_code,
            "symbols": item.symbols,
            "fan_in": item.fan_in,
            "fan_out": item.fan_out,
            "doc": item.doc
            if item.status == "analyzed"
            else "Parsed with errors: facts may be partial.",
        }
        for item in facts_.modules
    ]
    return {
        "id": "modules",
        "title": "Module inventory",
        "blocks": [
            paragraph(
                "Each parsed source file is a module. Imported by and Imports count the files "
                "connected by resolved imports. The description is the module's own documentation "
                "comment or docstring, quoted, when it has one."
            ),
            table(
                f"Folders (up to {MAX_DIRECTORY_DEPTH} levels deep)",
                [
                    column("path", "Folder"),
                    column("files", "Files", right=True),
                    column("loc", "Lines of code", right=True),
                    column("symbols", "Symbols", right=True),
                ],
                directory_rows,
                total=facts_.directory_total,
                empty="All files are at the top level.",
            ),
            table(
                "Modules",
                [
                    column("path", "Module"),
                    column("language", "Language"),
                    column("loc", "Lines of code", right=True),
                    column("symbols", "Symbols", right=True),
                    column("fan_in", "Imported by", right=True),
                    column("fan_out", "Imports", right=True),
                    column("doc", "Description"),
                ],
                module_rows,
                total=facts_.module_total,
                empty="No file could be parsed.",
            ),
        ],
    }


def _ranked(caption: str, label: str, items: list[RankFact], *, decimals: bool = False) -> Block:
    rows: list[dict[str, Cell]] = [
        {"path": location(item.path), "value": item.value if decimals else int(item.value)}
        for item in items
    ]
    return table(caption, [column("path", "File"), column("value", label, right=True)], rows)


def _dependencies(facts_: DocumentFacts) -> Section:
    resolutions: dict[str, int] = {
        str(k): _int(v) for k, v in (facts_.stats.get("resolutions") or {}).items()
    }
    names = {
        "resolved": "Resolved to a file in the archive",
        "stdlib": "Standard library or runtime",
        "external": "External package",
        "unresolved": "Not resolved",
        "dynamic": "Dynamic (not a literal)",
    }
    link_rows: list[dict[str, Cell]] = [
        {
            "source": location(source or "(top level)"),
            "target": location(target or "(top level)"),
            "imports": n,
        }
        for source, target, n in facts_.directory_links
    ]
    package_rows: list[dict[str, Cell]] = [
        {"name": name, "kind": "standard library" if kind == "stdlib" else "external", "imports": n}
        for name, kind, n in facts_.external_packages
    ]
    return {
        "id": "dependencies",
        "title": "Dependency overview",
        "blocks": [
            facts(
                (names.get(kind, kind), resolutions.get(kind, 0))
                for kind in ("resolved", "stdlib", "external", "unresolved", "dynamic")
            ),
            table(
                "Imports between folders (resolved imports only)",
                [
                    column("source", "From folder"),
                    column("target", "To folder"),
                    column("imports", "Imports", right=True),
                ],
                link_rows,
                total=facts_.directory_link_total,
                empty="No resolved import crosses a folder boundary.",
            ),
            _ranked("Most depended-on files", "Imported by", facts_.most_depended_on),
            table(
                "Packages imported from outside the archive",
                [
                    column("name", "Package"),
                    column("kind", "Kind"),
                    column("imports", "Imports", right=True),
                ],
                package_rows,
                empty="No imports of packages outside the archive.",
            ),
        ],
    }


def _hotspots(facts_: DocumentFacts) -> Section:
    return {
        "id": "hotspots",
        "title": "Size and complexity",
        "blocks": [
            paragraph(
                "Complexity is approximate cyclomatic complexity counted from the syntax tree. The "
                "hotspot score is total complexity multiplied by log2(2 + lines of code); it is a "
                "starting point for review, not a measure of quality."
            ),
            _ranked("Largest files", "Lines of code", facts_.largest),
            _ranked("Most complex functions, by file", "Highest complexity", facts_.most_complex),
            _ranked("Hotspots (approximate)", "Score", facts_.hotspots, decimals=True),
        ],
    }


def _symbols(facts_: DocumentFacts) -> Section:
    rows: list[dict[str, Cell]] = [
        {
            "name": item.qualified_name,
            "kind": item.kind.replace("_", " "),
            "location": location(item.path, item.line),
            "exported": "yes" if item.exported else "no",
            "signature": _short(item.signature),
        }
        for item in facts_.symbols
    ]
    return {
        "id": "symbols",
        "title": "Symbol index",
        "blocks": [
            table(
                "Symbols in file order",
                [
                    column("name", "Symbol"),
                    column("kind", "Kind"),
                    column("location", "Defined at"),
                    column("exported", "Exported"),
                    column("signature", "Signature"),
                ],
                rows,
                total=facts_.symbol_total,
                empty="No symbols were found.",
            )
        ],
    }


def _diagnostics(facts_: DocumentFacts) -> Section:
    count_rows: list[dict[str, Cell]] = [
        {"severity": severity, "code": code, "count": n}
        for severity, code, n in sorted(facts_.diagnostic_counts, key=lambda row: (row[0], row[1]))
    ]
    rows: list[dict[str, Cell]] = [
        {
            "severity": item.severity,
            "code": item.code,
            "location": location(item.path, item.line) if item.path else None,
            "message": item.message,
        }
        for item in facts_.diagnostics
    ]
    return {
        "id": "diagnostics",
        "title": "Diagnostics",
        "blocks": [
            paragraph(
                "Diagnostics are what the analyzer reported while parsing: syntax errors, limits "
                "it reached and imports it could not follow. They are not lint results."
            ),
            table(
                "Diagnostics by code",
                [
                    column("severity", "Severity"),
                    column("code", "Code"),
                    column("count", "Count", right=True),
                ],
                count_rows,
                empty="The analyzer reported nothing.",
            ),
            table(
                "Diagnostics in file order",
                [
                    column("severity", "Severity"),
                    column("code", "Code"),
                    column("location", "Where"),
                    column("message", "Message"),
                ],
                rows,
                total=facts_.diagnostic_total,
                empty="The analyzer reported nothing.",
            ),
        ],
    }


def _limitations(facts_: DocumentFacts) -> Section:
    stats = facts_.stats
    statuses: dict[str, int] = {str(k): _int(v) for k, v in (stats.get("statuses") or {}).items()}
    not_parsed = {status: n for status, n in sorted(statuses.items()) if status not in PARSED}
    points = [
        "The code was analyzed statically and never run, so behavior that only exists at run time "
        "(reflection, monkey-patching, dependency injection, generated code, configuration) is not "
        "in this document.",
        "References between symbols are approximate: they are matched by name and import, without "
        "type checking.",
        "Complexity and line counts are approximate where the language adapter says so.",
    ]
    if facts_.dynamic_total:
        points.append(
            f"{_plural(facts_.dynamic_total, 'import')} with a computed specifier could not be "
            "followed."
        )
    if facts_.unresolved_total:
        points.append(
            f"{_plural(facts_.unresolved_total, 'import')} could not be resolved to a file or "
            "package, so dependency lists and impact may be incomplete."
        )
    parse_errors = statuses.get("parse_error", 0)
    if parse_errors:
        points.append(
            f"{_plural(parse_errors, 'file')} had syntax the parser could not read completely."
        )
    if not_parsed:
        detail = "; ".join(f"{STATUS_LABELS.get(s, s)}: {n:,}" for s, n in not_parsed.items())
        total = sum(not_parsed.values())
        points.append(f"{_plural(total, 'file was', 'files were')} not parsed ({detail}).")
    truncated = {str(k): _int(v) for k, v in (stats.get("truncated") or {}).items() if _int(v)}
    if facts_.snapshot_status != SnapshotStatus.READY.value or truncated:
        detail = ", ".join(f"{kind}: {n:,} left out" for kind, n in sorted(truncated.items()))
        points.append(
            "The analysis reached its result limits, so some rows were left out"
            + (f" ({detail})." if detail else ".")
        )
    for name, count_, total in (
        ("modules", len(facts_.modules), facts_.module_total),
        ("symbols", len(facts_.symbols), facts_.symbol_total),
        ("diagnostics", len(facts_.diagnostics), facts_.diagnostic_total),
    ):
        if total > count_:
            points.append(f"This document lists {count_:,} of {total:,} {name}.")
    skipped_rows: list[dict[str, Cell]] = [
        {"path": location(path), "status": STATUS_LABELS.get(status, status)}
        for path, status in facts_.skipped
    ]
    unresolved_rows: list[dict[str, Cell]] = [
        {"location": location(item.path, item.line), "specifier": item.specifier, "note": item.note}
        for item in facts_.unresolved
    ]
    adapter_rows: list[dict[str, Cell]] = [
        {
            "language": language,
            "versions": ", ".join(f"{key} {value}" for key, value in sorted(versions.items()))
            if isinstance(versions, dict)
            else str(versions),
        }
        for language, versions in sorted(facts_.adapters.items())
    ]
    return {
        "id": "limitations",
        "title": "Known limitations",
        "blocks": [
            bullet_list(points),
            table(
                "Files that were not parsed",
                [column("path", "File"), column("status", "Reason")],
                skipped_rows,
                total=sum(not_parsed.values()),
                empty="Every file was parsed.",
            ),
            table(
                "Imports that could not be resolved",
                [
                    column("location", "Where"),
                    column("specifier", "Import"),
                    column("note", "Why"),
                ],
                unresolved_rows,
                total=facts_.unresolved_total,
                empty="Every import was resolved.",
            ),
            facts(
                [
                    ("Analyzer version", facts_.analyzer_version),
                    ("Results digest (SHA-256)", facts_.results_digest),
                    ("Document generator", GENERATOR_VERSION),
                ]
            ),
            table(
                "Parsers",
                [column("language", "Adapter"), column("versions", "Versions")],
                adapter_rows,
            ),
        ],
    }


def build_document(facts_: DocumentFacts) -> dict[str, Any]:
    """The document content (a JSON object) for the facts: a pure function."""
    return {
        "schema": DOCUMENT_SCHEMA,
        "kind": "deterministic",
        "generator_version": GENERATOR_VERSION,
        "title": document_title(facts_.project_name),
        "label": None,
        "intro": [],
        "sections": [
            _summary(facts_),
            _modules(facts_),
            _dependencies(facts_),
            _hotspots(facts_),
            _symbols(facts_),
            _diagnostics(facts_),
            _limitations(facts_),
        ],
    }


def document_title(project_name: str) -> str:
    return f"{project_name}: technical overview"
