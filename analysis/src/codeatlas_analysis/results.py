"""The versioned results file the sandbox writes and the worker reads (ADR-0010, ADR-0011).

Schema version 2 carries the whole analysis: one object per file, and four tables (symbols,
edges, references, diagnostics) as rows under a fixed list of columns, which keeps the file
compact and maps one-to-one onto the database tables (DATA_MODEL §4.4). Symbols are identified
by a stable key derived from their path, qualified name, kind and ordinal.

The sandbox keeps the file under a byte budget: when the analysis is larger than the limits allow
(PRD §9), rows are dropped from the end of a table, the status becomes ``partial`` and the
summary says how many were dropped.

The worker treats the file as untrusted output of a process that read hostile input:
``parse_results`` accepts only the exact schema, within the limits, with every path re-validated
and every summary count recomputed from the rows, before anything reaches the database. The
digest is computed over the canonical serialization, so the same archive and analyzer version
always produce the same digest (PRD NFR-DET-1).
"""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from codeatlas_analysis import __version__
from codeatlas_analysis.archive import (
    ArchiveError,
    ArchiveLimits,
    ArchiveRejectedError,
    normalize_path,
)
from codeatlas_analysis.engine import Analysis, EngineLimits
from codeatlas_analysis.model import (
    ANALYZED_LANGUAGES,
    MAX_DOC,
    MAX_EXTERNAL,
    MAX_IMPORT_NAMES,
    MAX_MESSAGE,
    MAX_MODULE,
    MAX_NAME,
    MAX_NOTE,
    MAX_QUALIFIED_NAME,
    MAX_SIGNATURE,
    MAX_SPECIFIER,
    PARSED_STATUSES,
    Confidence,
    Diagnostic,
    DiagnosticCode,
    FileStatus,
    ImportKind,
    ReferenceKind,
    Resolution,
    Severity,
    SymbolKind,
)

RESULTS_SCHEMA_VERSION = 2

SYMBOL_COLUMNS = (
    "key",
    "file",
    "parent",
    "kind",
    "name",
    "qualified_name",
    "signature",
    "doc",
    "exported",
    "start_line",
    "start_col",
    "end_line",
    "end_col",
    "complexity",
    "nesting",
)
EDGE_COLUMNS = (
    "file",
    "line",
    "col",
    "kind",
    "specifier",
    "names",
    "resolution",
    "target",
    "external",
    "note",
)
REFERENCE_COLUMNS = ("source", "kind", "name", "line", "col", "target", "confidence")
DIAGNOSTIC_COLUMNS = ("file", "severity", "code", "message", "line", "col")
TABLES = {
    "symbols": SYMBOL_COLUMNS,
    "edges": EDGE_COLUMNS,
    "references": REFERENCE_COLUMNS,
    "diagnostics": DIAGNOSTIC_COLUMNS,
}
FILE_KEYS = frozenset(
    {
        "path",
        "size",
        "sha256",
        "language",
        "status",
        "module",
        "doc",
        "lines",
        "symbols",
        "complexity",
        "fan_in",
        "fan_out",
    }
)
TOP_KEYS = frozenset(
    {"schema_version", "analyzer_version", "adapters", "status", "error", "summary", "files"}
    | set(TABLES)
)
SUMMARY_KEYS = frozenset(
    {
        "files",
        "directories",
        "bytes",
        "statuses",
        "languages",
        "lines",
        "symbols",
        "edges",
        "references",
        "diagnostics",
        "resolutions",
        "truncated",
    }
)

_SHA256 = re.compile(r"[0-9a-f]{64}")
_SYMBOL_KEY = re.compile(r"[0-9a-f]{32}")
_LANGUAGE = re.compile(r"[a-z][a-z0-9_+#-]{0,31}")
_VERSION_TEXT = re.compile(r"[\w.+:-]{1,64}")
_MAX_POSITION = 10_000_000
_MAX_COMPLEXITY = 10_000_000
_MAX_NESTING = 100_000
_MAX_ARCHIVE_MESSAGE = 300
_LIMITS = EngineLimits()  # the sandbox's limits: the worker accepts nothing larger
_ROW_LIMITS = {
    "symbols": _LIMITS.max_symbols,
    "edges": _LIMITS.max_edges,
    "references": _LIMITS.max_references,
    "diagnostics": _LIMITS.max_diagnostics + 1,  # plus the snapshot-level limit notice
}


class InvalidResultsError(Exception):
    """The results file doesn't match the schema or the limits."""


def canonical_json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def symbol_key(path: str, qualified_name: str, kind: str, ordinal: int) -> str:
    material = "\x00".join((path, qualified_name, kind, str(ordinal)))
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def _empty_tables() -> dict[str, Any]:
    return {name: {"columns": list(columns), "rows": []} for name, columns in TABLES.items()}


# ---------------------------------------------------------------- writing (sandbox side)


class _Budget:
    """Rows are kept in order until a table's row limit or the shared byte budget runs out;
    after that every later row of that table is dropped, so parents always precede children."""

    def __init__(self, total: int) -> None:
        self.remaining = total
        self.dropped: Counter[str] = Counter()

    def take(
        self, table: str, rows: list[list[Any]], candidates: list[list[Any]], limit: int
    ) -> None:
        for position, row in enumerate(candidates):
            size = len(canonical_json(row)) + 1
            if len(rows) >= limit or size > self.remaining:
                self.dropped[table] += len(candidates) - position
                return
            rows.append(row)
            self.remaining -= size


def build_results(analysis: Analysis, limits: EngineLimits | None = None) -> dict[str, Any]:
    limits = limits or EngineLimits()
    files: list[dict[str, Any]] = []
    keys: list[list[str]] = []
    symbol_rows: list[list[Any]] = []
    diagnostic_rows: list[list[Any]] = []
    for position, outcome in enumerate(analysis.files):
        details = outcome.analysis
        symbols = details.symbols if details is not None else []
        ordinals: Counter[tuple[str, str]] = Counter()
        file_keys: list[str] = []
        for symbol in symbols:
            ordinal = ordinals[(symbol.qualified_name, symbol.kind)]
            ordinals[(symbol.qualified_name, symbol.kind)] += 1
            file_keys.append(symbol_key(outcome.path, symbol.qualified_name, symbol.kind, ordinal))
        keys.append(file_keys)
        for index, symbol in enumerate(symbols):
            symbol_rows.append(
                [
                    file_keys[index],
                    position,
                    None if symbol.parent is None else file_keys[symbol.parent],
                    symbol.kind.value,
                    symbol.name,
                    symbol.qualified_name,
                    symbol.signature,
                    symbol.doc,
                    symbol.exported,
                    symbol.start_line,
                    symbol.start_col,
                    symbol.end_line,
                    symbol.end_col,
                    symbol.complexity,
                    symbol.nesting,
                ]
            )
        reported: list[Diagnostic] = list(outcome.diagnostics)
        if details is not None:
            reported += details.diagnostics
        diagnostic_rows += [
            [position, item.severity.value, item.code.value, item.message, item.line, item.col]
            for item in reported
        ]
        complexities = [symbol.complexity for symbol in symbols if symbol.complexity is not None]
        lines = None
        if details is not None:
            lines = {
                "code": details.lines.code,
                "comment": details.lines.comment,
                "blank": details.lines.blank,
                "approximate": details.lines.approximate,
            }
        files.append(
            {
                "path": outcome.path,
                "size": outcome.size,
                "sha256": outcome.sha256,
                "language": outcome.language,
                "status": outcome.status.value,
                "module": outcome.module,
                "doc": details.doc if details is not None else None,
                "lines": lines,
                "symbols": len(symbols),
                "complexity": (
                    {"max": max(complexities), "total": sum(complexities)} if complexities else None
                ),
                "fan_in": outcome.fan_in,
                "fan_out": outcome.fan_out,
            }
        )

    edge_rows = [
        [
            edge.source,
            edge.line,
            edge.col,
            edge.kind.value,
            edge.specifier,
            list(edge.names),
            edge.resolution.value,
            edge.target,
            edge.external,
            edge.note,
        ]
        for edge in analysis.edges
    ]

    budget = _Budget(limits.detail_bytes)
    tables: dict[str, list[list[Any]]] = {name: [] for name in TABLES}
    budget.take("diagnostics", tables["diagnostics"], diagnostic_rows, limits.max_diagnostics)
    budget.take("edges", tables["edges"], edge_rows, limits.max_edges)
    budget.take("symbols", tables["symbols"], symbol_rows, limits.max_symbols)
    kept = {row[0] for row in tables["symbols"]}
    reference_rows = []
    for reference in analysis.references:
        source = keys[reference.source[0]][reference.source[1]]
        target = (
            None if reference.target is None else keys[reference.target[0]][reference.target[1]]
        )
        if source not in kept or (target is not None and target not in kept):
            budget.dropped["references"] += 1
            continue
        reference_rows.append(
            [
                source,
                reference.kind.value,
                reference.name,
                reference.line,
                reference.col,
                target,
                reference.confidence.value,
            ]
        )
    budget.take("references", tables["references"], reference_rows, limits.max_references)

    partial = sum(budget.dropped.values()) > 0
    if partial:
        tables["diagnostics"].append(
            [
                None,
                Severity.WARNING.value,
                DiagnosticCode.RESULT_LIMIT_REACHED.value,
                "The analysis reached its result limits, so some rows were left out.",
                None,
                None,
            ]
        )
    document: dict[str, Any] = {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "analyzer_version": __version__,
        "adapters": analysis.adapters,
        "status": "partial" if partial else "ok",
        "error": None,
        "files": files,
    }
    for name, columns in TABLES.items():
        document[name] = {"columns": list(columns), "rows": tables[name]}
    document["summary"] = _summary(
        files,
        analysis.directories,
        analysis.total_bytes,
        {name: tables[name] for name in TABLES},
        {name: budget.dropped[name] for name in TABLES},
    )
    return document


def _summary(
    files: list[dict[str, Any]],
    directories: int,
    total_bytes: int,
    tables: dict[str, list[list[Any]]],
    truncated: dict[str, int],
) -> dict[str, Any]:
    lines = {"code": 0, "comment": 0, "blank": 0}
    for item in files:
        if item["lines"] is not None:
            for key in lines:
                lines[key] += item["lines"][key]
    resolution_column = EDGE_COLUMNS.index("resolution")
    return {
        "files": len(files),
        "directories": directories,
        "bytes": total_bytes,
        "statuses": dict(sorted(Counter(item["status"] for item in files).items())),
        "languages": dict(
            sorted(Counter(item["language"] for item in files if item["language"]).items())
        ),
        "lines": lines,
        "symbols": len(tables["symbols"]),
        "edges": len(tables["edges"]),
        "references": len(tables["references"]),
        "diagnostics": len(tables["diagnostics"]),
        "resolutions": dict(
            sorted(Counter(row[resolution_column] for row in tables["edges"]).items())
        ),
        "truncated": dict(sorted(truncated.items())),
    }


def rejected_results(
    error: ArchiveRejectedError, adapters: dict[str, dict[str, str]]
) -> dict[str, Any]:
    return {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "analyzer_version": __version__,
        "adapters": adapters,
        "status": "rejected",
        "error": {"code": error.code.value, "message": error.message},
        "summary": None,
        "files": [],
        **_empty_tables(),
    }


# ---------------------------------------------------------------- parsing (worker side)


@dataclass(frozen=True, slots=True)
class AnalysisResults:
    status: str  # "ok", "partial" or "rejected"
    analyzer_version: str
    adapters: dict[str, dict[str, str]]
    error_code: ArchiveError | None
    error_message: str | None
    summary: dict[str, Any] | None
    files: list[dict[str, Any]]
    symbols: list[list[Any]]  # rows in SYMBOL_COLUMNS order, and so on
    edges: list[list[Any]]
    references: list[list[Any]]
    diagnostics: list[list[Any]]
    digest: str  # SHA-256 of the canonical serialization

    @property
    def stats(self) -> dict[str, Any]:
        """What the snapshot records (DATA_MODEL: ``stats`` jsonb, bounded)."""
        return dict(self.summary or {})


def _expect(condition: bool, problem: str) -> None:
    if not condition:
        raise InvalidResultsError(problem)


def _int(value: Any, *, minimum: int = 0, maximum: int) -> int:
    _expect(type(value) is int and minimum <= value <= maximum, "an integer is out of range")
    return int(value)


def _text(value: Any, *, maximum: int, minimum: int = 0, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    _expect(isinstance(value, str) and minimum <= len(value) <= maximum, "a bad text value")
    return str(value)


def _choice(value: Any, allowed: type[Any], what: str) -> str:
    _expect(
        isinstance(value, str) and value in {item.value for item in allowed}, f"an unknown {what}"
    )
    return str(value)


def _exact_keys(value: Any, keys: frozenset[str] | set[str], what: str) -> dict[str, Any]:
    _expect(isinstance(value, dict) and set(value) == set(keys), f"{what} has unexpected fields")
    return dict(value)


def _adapters(value: Any) -> dict[str, dict[str, str]]:
    _expect(isinstance(value, dict) and 0 < len(value) <= 8, "bad adapter versions")
    checked: dict[str, dict[str, str]] = {}
    for name, entries in value.items():
        _expect(
            isinstance(name, str) and _VERSION_TEXT.fullmatch(name) is not None, "a bad adapter"
        )
        _expect(isinstance(entries, dict) and 0 < len(entries) <= 16, "bad adapter versions")
        for key, text in entries.items():
            _expect(isinstance(key, str) and _VERSION_TEXT.fullmatch(key) is not None, "a bad key")
            _expect(
                isinstance(text, str) and _VERSION_TEXT.fullmatch(text) is not None, "a bad version"
            )
        checked[name] = dict(entries)
    return checked


def _table(value: Any, name: str) -> list[list[Any]]:
    table = _exact_keys(value, {"columns", "rows"}, f"the {name} table")
    _expect(table["columns"] == list(TABLES[name]), f"the {name} table has other columns")
    rows = table["rows"]
    _expect(isinstance(rows, list) and len(rows) <= _ROW_LIMITS[name], f"too many {name}")
    width = len(TABLES[name])
    for row in rows:
        _expect(isinstance(row, list) and len(row) == width, f"a malformed {name} row")
    return list(rows)


def _parse_file(value: Any, index: int, limits: ArchiveLimits, file_count: int) -> dict[str, Any]:
    item = _exact_keys(value, FILE_KEYS, "a file")
    path = item["path"]
    _expect(isinstance(path, str), "a path isn't text")
    try:
        _expect(normalize_path(path, index, limits) == path, "a path isn't normalized")
    except ArchiveRejectedError as exc:
        raise InvalidResultsError("a path is unsafe") from exc
    size = _int(item["size"], maximum=limits.max_total_bytes)
    status = FileStatus(_choice(item["status"], FileStatus, "file status"))
    digest = item["sha256"]
    if digest is None:
        _expect(
            status in {FileStatus.SKIPPED_NOT_REGULAR, FileStatus.SKIPPED_SIZE},
            "a read file has no digest",
        )
    else:
        _expect(isinstance(digest, str) and _SHA256.fullmatch(digest) is not None, "a bad digest")
        _expect(status is not FileStatus.SKIPPED_NOT_REGULAR, "a special entry has a digest")
        _expect(size <= limits.max_entry_bytes, "a read file is over the entry limit")
    language = item["language"]
    _expect(
        language is None
        or (isinstance(language, str) and _LANGUAGE.fullmatch(language) is not None),
        "a bad language",
    )
    parsed = status in PARSED_STATUSES
    _expect(
        not parsed or language in ANALYZED_LANGUAGES, "a parsed file in an unsupported language"
    )
    _expect(parsed or item["module"] is None, "a module name for an unparsed file")
    _text(item["module"], maximum=MAX_MODULE, minimum=1, optional=True)
    _text(item["doc"], maximum=MAX_DOC, minimum=1, optional=True)
    lines = item["lines"]
    if parsed:
        counts = _exact_keys(lines, {"code", "comment", "blank", "approximate"}, "line counts")
        for key in ("code", "comment", "blank"):
            _int(counts[key], maximum=_MAX_POSITION)
        _expect(isinstance(counts["approximate"], bool), "a bad approximation flag")
    else:
        _expect(lines is None, "line counts for an unparsed file")
    symbol_count = _int(item["symbols"], maximum=_MAX_POSITION)
    _expect(parsed or symbol_count == 0, "symbols for an unparsed file")
    complexity = item["complexity"]
    if complexity is not None:
        measured = _exact_keys(complexity, {"max", "total"}, "complexity")
        highest = _int(measured["max"], minimum=1, maximum=_MAX_COMPLEXITY)
        _expect(
            _int(measured["total"], minimum=1, maximum=_MAX_POSITION * 10) >= highest, "bad totals"
        )
    _int(item["fan_in"], maximum=file_count)
    _int(item["fan_out"], maximum=file_count)
    return item


def _position(row: list[Any], first: int) -> None:
    for offset in range(4):
        _int(row[first + offset], minimum=1, maximum=_MAX_POSITION)
    _expect((row[first], row[first + 1]) <= (row[first + 2], row[first + 3]), "a range ends early")


def _check_symbols(rows: list[list[Any]], files: list[dict[str, Any]]) -> dict[str, int]:
    keys: dict[str, int] = {}
    for row in rows:
        key, file, parent = row[0], row[1], row[2]
        _expect(isinstance(key, str) and _SYMBOL_KEY.fullmatch(key) is not None, "a bad symbol key")
        _expect(key not in keys, "a repeated symbol key")
        _int(file, maximum=len(files) - 1)
        _expect(
            FileStatus(files[file]["status"]) in PARSED_STATUSES, "a symbol in an unparsed file"
        )
        _expect(parent is None or keys.get(parent) == file, "a symbol's parent is missing")
        _choice(row[3], SymbolKind, "symbol kind")
        _text(row[4], minimum=1, maximum=MAX_NAME)
        _text(row[5], minimum=1, maximum=MAX_QUALIFIED_NAME)
        _text(row[6], maximum=MAX_SIGNATURE, optional=True)
        _text(row[7], minimum=1, maximum=MAX_DOC, optional=True)
        _expect(isinstance(row[8], bool), "a bad export flag")
        _position(row, 9)
        _expect(
            row[13] is None or _int(row[13], minimum=1, maximum=_MAX_COMPLEXITY) > 0,
            "bad complexity",
        )
        _expect(row[14] is None or _int(row[14], maximum=_MAX_NESTING) >= 0, "bad nesting")
        keys[key] = file
    return keys


def _check_edges(rows: list[list[Any]], files: list[dict[str, Any]]) -> None:
    for row in rows:
        file = _int(row[0], maximum=len(files) - 1)
        _expect(
            FileStatus(files[file]["status"]) in PARSED_STATUSES, "an edge from an unparsed file"
        )
        _int(row[1], minimum=1, maximum=_MAX_POSITION)
        _int(row[2], minimum=1, maximum=_MAX_POSITION)
        _choice(row[3], ImportKind, "edge kind")
        _text(row[4], maximum=MAX_SPECIFIER)
        names = row[5]
        _expect(isinstance(names, list) and len(names) <= MAX_IMPORT_NAMES, "bad imported names")
        for name in names:
            _text(name, minimum=1, maximum=MAX_NAME)
        resolution = Resolution(_choice(row[6], Resolution, "resolution"))
        target, external = row[7], row[8]
        if resolution is Resolution.RESOLVED:
            _int(target, maximum=len(files) - 1)
        else:
            _expect(target is None, "an unresolved edge has a target")
        if resolution in {Resolution.STDLIB, Resolution.EXTERNAL}:
            _text(external, minimum=1, maximum=MAX_EXTERNAL)
        else:
            _expect(external is None, "an external name on a non-external edge")
        _text(row[9], minimum=1, maximum=MAX_NOTE, optional=True)


def _check_references(rows: list[list[Any]], keys: dict[str, int]) -> None:
    for row in rows:
        _expect(row[0] in keys, "a reference from an unknown symbol")
        _choice(row[1], ReferenceKind, "reference kind")
        _text(row[2], minimum=1, maximum=MAX_SPECIFIER)
        _int(row[3], minimum=1, maximum=_MAX_POSITION)
        _int(row[4], minimum=1, maximum=_MAX_POSITION)
        confidence = Confidence(_choice(row[6], Confidence, "confidence"))
        if confidence is Confidence.UNRESOLVED:
            _expect(row[5] is None, "an unresolved reference has a target")
        else:
            _expect(row[5] in keys, "a reference to an unknown symbol")


def _check_diagnostics(rows: list[list[Any]], files: list[dict[str, Any]]) -> None:
    for row in rows:
        _expect(
            row[0] is None or _int(row[0], maximum=len(files) - 1) >= 0, "a bad diagnostic file"
        )
        _choice(row[1], Severity, "severity")
        _choice(row[2], DiagnosticCode, "diagnostic code")
        _text(row[3], minimum=1, maximum=MAX_MESSAGE)
        line, col = row[4], row[5]
        _expect(line is None or _int(line, minimum=1, maximum=_MAX_POSITION) > 0, "a bad line")
        _expect(
            col is None or (line is not None and _int(col, minimum=1, maximum=_MAX_POSITION) > 0),
            "a bad column",
        )


def parse_results(raw: bytes, limits: ArchiveLimits) -> AnalysisResults:
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InvalidResultsError("the results aren't JSON") from exc
    top = _exact_keys(data, TOP_KEYS, "the results")
    _expect(top["schema_version"] == RESULTS_SCHEMA_VERSION, "an unsupported schema version")
    version = top["analyzer_version"]
    _expect(
        isinstance(version, str) and _VERSION_TEXT.fullmatch(version) is not None,
        "a bad analyzer version",
    )
    adapters = _adapters(top["adapters"])
    tables = {name: _table(top[name], name) for name in TABLES}
    digest = hashlib.sha256(canonical_json(data)).hexdigest()

    if top["status"] == "rejected":
        error = _exact_keys(top["error"], {"code", "message"}, "the error")
        _choice(error["code"], ArchiveError, "error code")
        message = _text(error["message"], maximum=_MAX_ARCHIVE_MESSAGE)
        _expect(top["summary"] is None and top["files"] == [], "a rejection with results")
        _expect(not any(tables.values()), "a rejection with rows")
        return AnalysisResults(
            status="rejected",
            analyzer_version=version,
            adapters=adapters,
            error_code=ArchiveError(error["code"]),
            error_message=message,
            summary=None,
            files=[],
            symbols=[],
            edges=[],
            references=[],
            diagnostics=[],
            digest=digest,
        )

    _expect(top["status"] in {"ok", "partial"} and top["error"] is None, "an unknown status")
    raw_files = top["files"]
    _expect(isinstance(raw_files, list) and len(raw_files) <= limits.max_entries, "too many files")
    files = [
        _parse_file(item, index, limits, len(raw_files))
        for index, item in enumerate(raw_files, start=1)
    ]
    paths = [item["path"] for item in files]
    _expect(paths == sorted(paths) and len(set(paths)) == len(paths), "files aren't sorted")

    keys = _check_symbols(tables["symbols"], files)
    _check_edges(tables["edges"], files)
    _check_references(tables["references"], keys)
    _check_diagnostics(tables["diagnostics"], files)

    summary = _exact_keys(top["summary"], SUMMARY_KEYS, "the summary")
    truncated = summary["truncated"]
    _expect(isinstance(truncated, dict) and set(truncated) == set(TABLES), "bad truncation counts")
    for count in truncated.values():
        _int(count, maximum=_MAX_POSITION * 10)
    total = _int(summary["bytes"], maximum=limits.max_total_bytes)
    directories = _int(summary["directories"], maximum=limits.max_entries * limits.max_path_depth)
    _expect(
        sum(item["size"] for item in files if item["sha256"] is not None) <= total,
        "file sizes exceed the total",
    )
    expected = _summary(files, directories, total, tables, truncated)
    _expect(summary == expected, "the summary doesn't match the rows")
    partial = any(truncated.values())
    _expect((top["status"] == "partial") == partial, "the status doesn't match the truncation")
    return AnalysisResults(
        status=str(top["status"]),
        analyzer_version=version,
        adapters=adapters,
        error_code=None,
        error_message=None,
        summary=summary,
        files=files,
        symbols=tables["symbols"],
        edges=tables["edges"],
        references=tables["references"],
        diagnostics=tables["diagnostics"],
        digest=digest,
    )
