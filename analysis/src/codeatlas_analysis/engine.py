"""The analysis pipeline (SYSTEM_DESIGN §9.1), run inside the sandbox.

1. **Index:** the archive's paths are known before anything is read, so ignored folders
   (including any folder holding a ``pyvenv.cfg``) are settled up front.
2. **Read:** the archive reader hands over each file's bytes as it reads them; only files an
   adapter will parse, and configuration files, are kept, and only up to the parse limit.
3. **Parse and extract:** each file is analyzed the moment it's read and its bytes dropped, so
   memory holds results, not the repository. One bad file never fails the analysis: problems
   become diagnostics and statuses (PRD FR-ANL-6).
4. **Resolve:** import specifiers against the archive's own files and configuration.
5. **Aggregate:** module names, references across files, fan-in and fan-out.

Everything is ordered by path and source position, so the same archive and analyzer version
produce the same results (PRD FR-ANL-7, NFR-DET-1).
"""

import posixpath
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from codeatlas_analysis import classify
from codeatlas_analysis.adapters import adapter_versions, analyze_source
from codeatlas_analysis.archive import (
    MIB,
    ArchiveLimits,
    EntryDiagnostic,
    FileRecord,
    ProgressCallback,
    open_archive,
)
from codeatlas_analysis.model import (
    ANALYZED_LANGUAGES,
    MAX_EXTERNAL,
    MAX_MODULE,
    MAX_NOTE,
    PARSED_STATUSES,
    Binding,
    Confidence,
    Diagnostic,
    DiagnosticCode,
    FileAnalysis,
    FileStatus,
    ImportKind,
    ReferenceKind,
    Resolution,
    Severity,
    SymbolKind,
    clip,
)
from codeatlas_analysis.resolvers import Outcome
from codeatlas_analysis.resolvers.ecmascript import EcmascriptResolver
from codeatlas_analysis.resolvers.python import PythonResolver
from codeatlas_analysis.text import (
    SourceDecodeError,
    approximate_line_counts,
    decode_python,
    decode_utf8,
    split_lines,
)

_RECEIVERS = {"python": ("self", "cls"), "javascript": ("this",), "typescript": ("this",)}


@dataclass(frozen=True, slots=True)
class EngineLimits:
    parse_bytes: int = 1 * MIB  # PRD §9: larger files are listed, not parsed
    max_symbols: int = 500_000  # PRD §9: beyond these the snapshot is partial
    max_edges: int = 1_000_000
    max_references: int = 1_000_000
    max_diagnostics: int = 10_000
    detail_bytes: int = 48 * MIB  # serialized symbols, edges, references and diagnostics
    content_bytes: int = 256 * MIB  # parsed files' contents handed over for the source view


@dataclass(slots=True)
class FileOutcome:
    path: str
    size: int
    sha256: str | None
    language: str | None
    status: FileStatus
    analysis: FileAnalysis | None = None
    diagnostics: list[Diagnostic] = field(default_factory=list)  # about the file as a whole
    module: str | None = None
    fan_in: int = 0
    fan_out: int = 0


@dataclass(frozen=True, slots=True)
class Edge:
    source: int  # file index
    line: int
    col: int
    kind: ImportKind
    specifier: str
    names: tuple[str, ...]
    resolution: Resolution
    target: int | None  # file index, for RESOLVED
    external: str | None
    note: str | None
    bindings: tuple[Binding, ...] = ()


@dataclass(frozen=True, slots=True)
class Reference:
    source: tuple[int, int]  # (file index, symbol index in that file)
    kind: ReferenceKind
    name: str
    line: int
    col: int
    target: tuple[int, int] | None
    confidence: Confidence


@dataclass(slots=True)
class Analysis:
    files: list[FileOutcome]
    directories: int
    total_bytes: int
    edges: list[Edge]
    references: list[Reference]
    adapters: dict[str, dict[str, str]]


def _diagnostic(severity: Severity, code: DiagnosticCode, message: str) -> Diagnostic:
    return Diagnostic(severity, code, message)


def _analyze_file(
    record: FileRecord,
    content: bytes | None,
    environments: frozenset[str],
    limits: EngineLimits,
    archive_limits: ArchiveLimits,
) -> FileOutcome:
    path = record.path
    outcome = FileOutcome(
        path,
        record.size,
        record.sha256,
        classify.language_for(path),
        FileStatus.SKIPPED_UNSUPPORTED,
    )
    language = outcome.language
    if record.diagnostic is EntryDiagnostic.NOT_REGULAR_FILE:
        outcome.status = FileStatus.SKIPPED_NOT_REGULAR
    elif record.diagnostic is EntryDiagnostic.FILE_TOO_LARGE:
        outcome.status = FileStatus.SKIPPED_SIZE
        outcome.diagnostics.append(
            _diagnostic(
                Severity.WARNING,
                DiagnosticCode.FILE_TOO_LARGE,
                f"The file is larger than {archive_limits.max_entry_bytes // MIB} MiB, "
                "so it wasn't read.",
            )
        )
    elif classify.is_ignored(path, environments):
        outcome.status = FileStatus.SKIPPED_IGNORED
    elif language not in ANALYZED_LANGUAGES:
        outcome.status = FileStatus.SKIPPED_UNSUPPORTED
    elif content is None:
        outcome.status = FileStatus.SKIPPED_SIZE
        outcome.diagnostics.append(
            _diagnostic(
                Severity.INFO,
                DiagnosticCode.FILE_NOT_PARSED_SIZE,
                f"The file is larger than {limits.parse_bytes // MIB} MiB, "
                "so it's listed but not parsed.",
            )
        )
    elif classify.is_binary(content):
        outcome.status = FileStatus.SKIPPED_BINARY
        outcome.diagnostics.append(
            _diagnostic(
                Severity.WARNING,
                DiagnosticCode.BINARY_CONTENT,
                "The file contains binary data, so it wasn't parsed.",
            )
        )
    elif classify.looks_minified(path, content):
        outcome.status = FileStatus.SKIPPED_IGNORED
        outcome.diagnostics.append(
            _diagnostic(
                Severity.INFO,
                DiagnosticCode.MINIFIED_FILE,
                "The file looks minified, so it wasn't parsed.",
            )
        )
    elif classify.looks_generated(path, content):
        outcome.status = FileStatus.SKIPPED_IGNORED
        outcome.diagnostics.append(
            _diagnostic(
                Severity.INFO,
                DiagnosticCode.GENERATED_FILE,
                "The file looks generated, so it wasn't parsed.",
            )
        )
    else:
        _parse(outcome, content)
    return outcome


def _parse(outcome: FileOutcome, content: bytes) -> None:
    language = outcome.language or ""
    try:
        text = decode_python(content) if language == "python" else decode_utf8(content)
    except SourceDecodeError:
        outcome.status = FileStatus.DECODE_ERROR
        message = (
            "The file isn't text in the encoding it declares (UTF-8 by default)."
            if language == "python"
            else "The file isn't valid UTF-8 text."
        )
        outcome.diagnostics.append(
            _diagnostic(Severity.ERROR, DiagnosticCode.DECODE_ERROR, message)
        )
        return
    try:
        analysis = analyze_source(language, outcome.path, text)
    except RecursionError, MemoryError:
        analysis = _failed(
            text,
            language,
            DiagnosticCode.PARSE_LIMIT,
            "The file is nested too deeply or is too large for the parser.",
        )
    except Exception:  # an adapter defect must not fail the whole analysis (FR-ANL-6)
        analysis = _failed(
            text,
            language,
            DiagnosticCode.ANALYZER_ERROR,
            "The analyzer failed on this file, so it was skipped.",
        )
    outcome.analysis = analysis
    outcome.status = analysis.status


def _failed(text: str, language: str, code: DiagnosticCode, message: str) -> FileAnalysis:
    prefix = "#" if language == "python" else "//"
    return FileAnalysis(
        status=FileStatus.PARSE_ERROR,
        lines=approximate_line_counts(split_lines(text), prefix),
        diagnostics=[Diagnostic(Severity.ERROR, code, message)],
    )


def _directories(paths: list[str]) -> frozenset[str]:
    folders: set[str] = set()
    for path in paths:
        folder = posixpath.dirname(path)
        while folder and folder not in folders:
            folders.add(folder)
            folder = posixpath.dirname(folder)
    return frozenset(folders)


def _module_name(outcome: FileOutcome, python: PythonResolver) -> str | None:
    if outcome.language == "python":
        return clip(python.module_name(outcome.path), MAX_MODULE)
    if outcome.language in {"javascript", "typescript"}:
        stem = (
            outcome.path.removesuffix(".d.ts")
            if outcome.path.endswith(".d.ts")
            else posixpath.splitext(outcome.path)[0]
        )
        if posixpath.basename(stem) == "index":
            stem = posixpath.dirname(stem) or "index"
        return clip(stem, MAX_MODULE)
    return None


def _bounded(result: Outcome) -> Outcome:
    """Keep every resolver outcome within the results schema, whatever the specifier was:
    package names are clipped, and an empty one (``node:``) can't be classified."""
    if result.resolution not in {Resolution.STDLIB, Resolution.EXTERNAL}:
        return result
    if not result.external:
        return Outcome(
            Resolution.UNRESOLVED,
            note="The specifier names no module or package.",
            names=result.names,
            bindings=result.bindings,
        )
    return replace(result, external=clip(result.external, MAX_EXTERNAL))


def _resolve_edges(
    files: list[FileOutcome], python: PythonResolver, ecmascript: EcmascriptResolver
) -> list[Edge]:
    index = {outcome.path: position for position, outcome in enumerate(files)}
    edges: list[Edge] = []
    for position, outcome in enumerate(files):
        if outcome.analysis is None:
            continue
        resolver = python if outcome.language == "python" else ecmascript
        for raw in outcome.analysis.imports:
            results = [_bounded(result) for result in resolver.resolve(outcome.path, raw)]
            for result in results:
                edges.append(
                    Edge(
                        source=position,
                        line=raw.line,
                        col=raw.col,
                        kind=raw.kind,
                        specifier=raw.specifier,
                        names=raw.names if result.names is None else result.names,
                        resolution=result.resolution,
                        target=None if result.target is None else index[result.target],
                        external=result.external,
                        note=None if result.note is None else clip(result.note, MAX_NOTE),
                        bindings=raw.bindings if result.bindings is None else result.bindings,
                    )
                )
    return edges


def _resolve_references(files: list[FileOutcome], edges: list[Edge]) -> list[Reference]:
    """Approximate references (PRD FR-ANL-8): names are matched to definitions in the same file
    (enclosing scopes first), through ``self``/``cls``/``this`` to the enclosing class, or through
    a resolved import to a definition with that name in the imported file. Calls that match
    nothing are dropped; unmatched bases and decorators are kept as ``unresolved``."""
    definitions: list[dict[str, int]] = []
    for outcome in files:
        defined: dict[str, int] = {}
        for position, symbol in enumerate(outcome.analysis.symbols if outcome.analysis else []):
            defined.setdefault(symbol.qualified_name, position)
        definitions.append(defined)

    imported_names: dict[int, dict[str, tuple[int, str]]] = {}
    imported_modules: dict[int, dict[str, int]] = {}
    for edge in edges:
        if edge.target is None:
            continue
        for binding in edge.bindings:
            if binding.imported is None:
                imported_modules.setdefault(edge.source, {}).setdefault(binding.local, edge.target)
            else:
                imported_names.setdefault(edge.source, {}).setdefault(
                    binding.local, (edge.target, binding.imported)
                )

    references: list[Reference] = []
    for position, outcome in enumerate(files):
        analysis = outcome.analysis
        if analysis is None or not analysis.references:
            continue
        symbols = analysis.symbols
        local = definitions[position]
        receivers = _RECEIVERS.get(outcome.language or "", ())
        names = imported_names.get(position, {})
        modules = imported_modules.get(position, {})
        seen_calls: set[tuple[int, tuple[int, int]]] = set()
        for raw in analysis.references:
            target: tuple[int, int] | None = None
            confidence = Confidence.UNRESOLVED
            head, _, rest = raw.name.partition(".")
            if head in receivers:
                owner = symbols[raw.source].parent
                while owner is not None and symbols[owner].kind is not SymbolKind.CLASS:
                    owner = symbols[owner].parent
                if owner is not None and rest and "." not in rest:
                    found = local.get(f"{symbols[owner].qualified_name}.{rest}")
                    if found is not None:
                        target, confidence = (position, found), Confidence.NAME_MATCH
            else:
                scope = (
                    symbols[raw.source].parent if raw.kind is not ReferenceKind.CALL else raw.source
                )
                found = None
                while scope is not None and found is None:
                    if symbols[scope].kind is not SymbolKind.CLASS:
                        found = local.get(f"{symbols[scope].qualified_name}.{raw.name}")
                    scope = symbols[scope].parent
                if found is None:
                    found = local.get(raw.name)
                if found is not None:
                    target, confidence = (position, found), Confidence.NAME_MATCH
                elif head in names:
                    file, imported = names[head]
                    wanted = f"{imported}.{rest}" if rest else imported
                    match = definitions[file].get(wanted)
                    if match is not None:
                        target, confidence = (file, match), Confidence.IMPORT_MATCH
                else:
                    for prefix in sorted(modules, key=len, reverse=True):
                        if raw.name.startswith(prefix + "."):
                            file = modules[prefix]
                            match = definitions[file].get(raw.name[len(prefix) + 1 :])
                            if match is not None:
                                target, confidence = (file, match), Confidence.IMPORT_MATCH
                            break
            if raw.kind is ReferenceKind.CALL:
                if target is None or target == (position, raw.source):
                    continue
                if (raw.source, target) in seen_calls:
                    continue
                seen_calls.add((raw.source, target))
            references.append(
                Reference(
                    source=(position, raw.source),
                    kind=raw.kind,
                    name=raw.name,
                    line=raw.line,
                    col=raw.col,
                    target=target,
                    confidence=confidence,
                )
            )
    return references


type ContentSink = Callable[[str, bytes], None]


def analyze_archive(
    archive: Path,
    archive_limits: ArchiveLimits,
    limits: EngineLimits | None = None,
    progress: ProgressCallback | None = None,
    content_sink: ContentSink | None = None,
) -> Analysis:
    """Run the whole pipeline on an archive. Raises ``ArchiveRejectedError`` for archives the
    second line of defense refuses.

    ``content_sink`` receives the SHA-256 and bytes of each parsed file (status ``analyzed`` or
    ``parse_error``), once per distinct content, until ``limits.content_bytes`` is used up; the
    sandbox hands them to the worker for the source view."""
    limits = limits or EngineLimits()
    files: list[FileOutcome] = []
    configs: dict[str, bytes] = {}
    handed_over: set[str] = set()
    budget = [limits.content_bytes]
    with open_archive(archive, archive_limits) as reader:
        environments = classify.virtual_environments(reader.paths)

        def keep(path: str) -> bool:
            if classify.is_ignored(path, environments):
                return False
            return classify.language_for(path) in ANALYZED_LANGUAGES or classify.is_config_file(
                path
            )

        def on_file(record: FileRecord, content: bytes | None) -> None:
            if content is not None and classify.is_config_file(record.path):
                configs[record.path] = content
            outcome = _analyze_file(record, content, environments, limits, archive_limits)
            files.append(outcome)
            digest = record.sha256
            if (
                content_sink is not None
                and content is not None
                and digest is not None
                and outcome.status in PARSED_STATUSES
                and digest not in handed_over
                and len(content) <= budget[0]
            ):
                content_sink(digest, content)
                handed_over.add(digest)
                budget[0] -= len(content)

        inventory = reader.read(
            keep=keep, retain_bytes=limits.parse_bytes, on_file=on_file, progress=progress
        )

    paths = [outcome.path for outcome in files]
    # Dependency and build folders are invisible to resolution: a vendored or built copy of a
    # module must not turn an external import into a resolved one, or make it ambiguous.
    # Generated and minified files stay resolvable: the code imports them.
    visible = [path for path in paths if not classify.is_ignored(path, environments)]
    directories = _directories(visible)
    python = PythonResolver(visible, directories)
    ecmascript = EcmascriptResolver(visible, directories, configs)
    for path, problem in sorted(ecmascript.problems.items()):
        outcome = files[paths.index(path)]
        outcome.diagnostics.append(
            _diagnostic(Severity.WARNING, DiagnosticCode.CONFIG_UNREADABLE, problem)
        )

    for outcome in files:
        if outcome.status in {FileStatus.ANALYZED, FileStatus.PARSE_ERROR}:
            outcome.module = _module_name(outcome, python)

    edges = _resolve_edges(files, python, ecmascript)
    sources: dict[int, set[int]] = {}
    targets: dict[int, set[int]] = {}
    for edge in edges:
        if edge.target is not None and edge.target != edge.source:
            targets.setdefault(edge.source, set()).add(edge.target)
            sources.setdefault(edge.target, set()).add(edge.source)
    for position, outcome in enumerate(files):
        outcome.fan_out = len(targets.get(position, ()))
        outcome.fan_in = len(sources.get(position, ()))

    return Analysis(
        files=files,
        directories=inventory.directories,
        total_bytes=inventory.total_bytes,
        edges=edges,
        references=_resolve_references(files, edges),
        adapters=adapter_versions(),
    )
