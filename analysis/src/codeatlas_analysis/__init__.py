"""CodeAtlas static analysis library.

- ``archive``: safe reading of untrusted ZIP archives (ADR-0010).
- ``model``: the language-neutral analysis model; ``classify``: what each entry is.
- ``adapters``: Python (``ast``) and JavaScript/TypeScript (tree-sitter) parsers (ADR-0011).
- ``resolvers``: import resolution against the archive's own files and configuration.
- ``engine``: the pipeline; ``results``: the versioned results file; ``sandbox``: the child
  process entry point.

This package must never import the backend, a web framework or a database driver; an
import-linter contract in the root pyproject.toml enforces that.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("codeatlas-analysis")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
