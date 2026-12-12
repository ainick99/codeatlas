"""The language-neutral analysis model (ADR-0011; DATA_MODEL §4.4).

Adapters turn one source file's text into a ``FileAnalysis`` without looking at anything else;
the engine adds what needs the whole archive: module names, import resolution, references across
files, fan-in and fan-out, stable keys and limits.

Positions are 1-based lines and 1-based character columns of the file's text after newlines are
normalized to ``\\n``. End positions are exclusive: ``end_col`` is the column just after the last
character.
"""

from dataclasses import dataclass, field
from enum import StrEnum

# Text limits: longer values are clipped with an ellipsis, so results stay bounded and the
# worker can validate them exactly (results.py).
MAX_NAME = 256
MAX_QUALIFIED_NAME = 1024
MAX_SIGNATURE = 512
MAX_DOC = 500
MAX_SPECIFIER = 512
MAX_IMPORT_NAMES = 50
MAX_EXTERNAL = 214  # the longest npm package name
MAX_NOTE = 200
MAX_MESSAGE = 500
MAX_MODULE = 1024

ANALYZED_LANGUAGES = frozenset({"python", "javascript", "typescript"})


class FileStatus(StrEnum):
    ANALYZED = "analyzed"
    PARSE_ERROR = "parse_error"  # the parser reported errors; any results are partial
    SKIPPED_SIZE = "skipped_size"
    SKIPPED_BINARY = "skipped_binary"
    SKIPPED_IGNORED = "skipped_ignored"  # dependency, build or cache folders; generated files
    SKIPPED_UNSUPPORTED = "skipped_unsupported"
    SKIPPED_NOT_REGULAR = "skipped_not_regular"
    DECODE_ERROR = "decode_error"


PARSED_STATUSES = frozenset({FileStatus.ANALYZED, FileStatus.PARSE_ERROR})


class SymbolKind(StrEnum):
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    VARIABLE = "variable"
    CONSTANT = "constant"
    INTERFACE = "interface"
    TYPE_ALIAS = "type_alias"
    ENUM = "enum"
    NAMESPACE = "namespace"


class ImportKind(StrEnum):
    IMPORT = "import"
    FROM_IMPORT = "from_import"
    REEXPORT = "reexport"
    REQUIRE = "require"
    DYNAMIC_IMPORT = "dynamic_import"
    TYPE_ONLY_IMPORT = "type_only_import"
    SIDE_EFFECT_IMPORT = "side_effect_import"


class Resolution(StrEnum):
    RESOLVED = "resolved"  # a file in the archive
    STDLIB = "stdlib"  # the language's standard library or runtime built-ins
    EXTERNAL = "external"  # not in the archive and not standard: assumed to be a package
    UNRESOLVED = "unresolved"  # looked for and not found, or ambiguous; the note says why
    DYNAMIC = "dynamic"  # the specifier isn't a literal, so it can't be resolved statically


class ReferenceKind(StrEnum):
    CALL = "call"
    BASE_CLASS = "base_class"  # Python bases; JavaScript/TypeScript extends and implements
    DECORATOR = "decorator"


class Confidence(StrEnum):
    """References are approximate by design (PRD FR-ANL-8): no static rule here is exact."""

    NAME_MATCH = "name_match"  # a definition with that name in the same file
    IMPORT_MATCH = "import_match"  # a definition with that name in a file the import resolved to
    UNRESOLVED = "unresolved"  # the name is recorded; its definition wasn't found


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class DiagnosticCode(StrEnum):
    FILE_TOO_LARGE = "file_too_large"  # over the archive's per-entry limit: not read
    FILE_NOT_PARSED_SIZE = "file_not_parsed_size"  # over the parse limit: listed, not parsed
    BINARY_CONTENT = "binary_content"
    DECODE_ERROR = "decode_error"
    SYNTAX_ERROR = "syntax_error"
    PARSE_LIMIT = "parse_limit"  # nesting or memory limits of the parser
    ANALYZER_ERROR = "analyzer_error"  # a defect in an adapter; the file is skipped
    MINIFIED_FILE = "minified_file"
    GENERATED_FILE = "generated_file"
    CONFIG_UNREADABLE = "config_unreadable"
    RESULT_LIMIT_REACHED = "result_limit_reached"


@dataclass(slots=True)
class Symbol:
    kind: SymbolKind
    name: str
    qualified_name: str  # within its file: "Class.method", "outer.inner"
    parent: int | None  # index of the enclosing symbol in the same file; parents come first
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    signature: str | None = None
    doc: str | None = None
    exported: bool = False  # module-level symbols only
    complexity: int | None = None  # functions and methods with a body (approximate)
    nesting: int | None = None  # deepest block nesting inside a function or method


@dataclass(frozen=True, slots=True)
class Binding:
    """A name an import makes available: ``local`` is how the importing file refers to it."""

    local: str
    imported: str | None  # the name taken from the target; None binds the module itself


@dataclass(frozen=True, slots=True)
class RawImport:
    kind: ImportKind
    specifier: str  # as written; empty when it isn't a literal
    line: int
    col: int
    names: tuple[str, ...] = ()
    bindings: tuple[Binding, ...] = ()
    level: int = 0  # Python relative imports: the number of leading dots
    literal: bool = True


@dataclass(frozen=True, slots=True)
class RawReference:
    source: int  # index of the symbol the reference is made from
    kind: ReferenceKind
    name: str  # dotted, as written: "helper", "models.Base", "self.save"
    line: int
    col: int


@dataclass(frozen=True, slots=True)
class Diagnostic:
    severity: Severity
    code: DiagnosticCode
    message: str  # fixed text: never source text
    line: int | None = None
    col: int | None = None


@dataclass(frozen=True, slots=True)
class LineCounts:
    code: int
    comment: int
    blank: int
    approximate: bool  # counted from text alone because the file didn't tokenize


@dataclass(slots=True)
class FileAnalysis:
    status: FileStatus  # ANALYZED or PARSE_ERROR
    lines: LineCounts
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[RawImport] = field(default_factory=list)
    references: list[RawReference] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    doc: str | None = None  # the module's docstring or leading documentation comment


def clip(text: str, limit: int) -> str:
    """Bound a value deterministically, marking that it was cut."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def doc_excerpt(doc: str | None) -> str | None:
    """The first paragraph of a docstring or documentation comment, whitespace collapsed."""
    if not doc:
        return None
    paragraph = " ".join(doc.strip().split("\n\n", 1)[0].split())
    return clip(paragraph, MAX_DOC) if paragraph else None
