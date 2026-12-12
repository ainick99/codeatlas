"""Stage 1: what each archive entry is, and whether its content is analyzed (ADR-0011).

Everything here works on validated logical paths and on bytes already in memory; nothing touches
the filesystem. Skips are reported by status (and, where a file might surprise the user, by an
informational diagnostic), so counts never silently exclude anything.
"""

import posixpath
import re
from collections.abc import Iterable

ANALYZED_EXTENSIONS = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescript",
}

# Shown in the file tree so users see what a skipped file is; not analyzed.
DISPLAY_EXTENSIONS = {
    ".c": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cs": "csharp",
    ".css": "css",
    ".go": "go",
    ".h": "c",
    ".hpp": "cpp",
    ".htm": "html",
    ".html": "html",
    ".java": "java",
    ".json": "json",
    ".kt": "kotlin",
    ".md": "markdown",
    ".php": "php",
    ".rb": "ruby",
    ".rs": "rust",
    ".rst": "restructuredtext",
    ".scss": "scss",
    ".sh": "shell",
    ".sql": "sql",
    ".svelte": "svelte",
    ".swift": "swift",
    ".toml": "toml",
    ".txt": "text",
    ".vue": "vue",
    ".xml": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
}

# Dependency, build-output, cache and version-control folders, at any depth.
IGNORED_DIRECTORIES = frozenset(
    {
        ".cache",
        ".git",
        ".hg",
        ".mypy_cache",
        ".next",
        ".nox",
        ".nuxt",
        ".pnpm-store",
        ".pytest_cache",
        ".ruff_cache",
        ".svelte-kit",
        ".svn",
        ".tox",
        ".turbo",
        ".venv",
        ".yarn",
        "__pycache__",
        "bower_components",
        "build",
        "coverage",
        "dist",
        "node_modules",
        "site-packages",
        "vendor",
        "venv",
    }
)

CONFIG_FILE_NAMES = frozenset({"package.json", "tsconfig.json", "jsconfig.json"})
_TSCONFIG_VARIANT = re.compile(r"tsconfig\.[\w.-]+\.json")

_MINIFIED_NAME = re.compile(r".*(?:[.-]min|\.bundle|\.chunk)\.[mc]?js", re.IGNORECASE)
_GENERATED_NAME = re.compile(r".*_pb2(?:_grpc)?\.pyi?")
_GENERATED_MARKERS = (b"@generated", b"DO NOT EDIT")
_BINARY_PROBE = 8192
_MINIFIED_MIN_BYTES = 4096
_MINIFIED_AVERAGE_LINE = 250
_MINIFIED_LONGEST_LINE = 10_000


def extension(path: str) -> str:
    name = posixpath.basename(path)
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def language_for(path: str) -> str | None:
    suffix = extension(path)
    return ANALYZED_EXTENSIONS.get(suffix) or DISPLAY_EXTENSIONS.get(suffix)


def is_config_file(path: str) -> bool:
    name = posixpath.basename(path)
    return name in CONFIG_FILE_NAMES or _TSCONFIG_VARIANT.fullmatch(name) is not None


def virtual_environments(paths: Iterable[str]) -> frozenset[str]:
    """Folders holding a ``pyvenv.cfg``: Python virtual environments, whatever their name."""
    return frozenset(
        posixpath.dirname(path) for path in paths if posixpath.basename(path) == "pyvenv.cfg"
    )


def is_ignored(path: str, environments: frozenset[str]) -> bool:
    folders = path.split("/")[:-1]
    if any(folder in IGNORED_DIRECTORIES for folder in folders):
        return True
    return any("/".join(folders[:depth]) in environments for depth in range(len(folders) + 1))


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:_BINARY_PROBE]


def looks_minified(path: str, data: bytes) -> bool:
    """By name (``app.min.js``, ``vendor.bundle.js``) or by line length: minified code packs a
    whole program into a few very long lines."""
    if _MINIFIED_NAME.fullmatch(posixpath.basename(path)):
        return True
    if language_for(path) not in {"javascript", "typescript"} or len(data) < _MINIFIED_MIN_BYTES:
        return False
    lines = data.split(b"\n")
    average = len(data) / len(lines)
    return average > _MINIFIED_AVERAGE_LINE or max(map(len, lines)) > _MINIFIED_LONGEST_LINE


def looks_generated(path: str, data: bytes) -> bool:
    """Protocol Buffers output by name, or the common markers in the first kilobyte."""
    if _GENERATED_NAME.fullmatch(posixpath.basename(path)):
        return True
    head = data[:1024]
    return any(marker in head for marker in _GENERATED_MARKERS)
