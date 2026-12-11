"""CodeAtlas static analysis library.

Milestone 2 ships the package skeleton only. The language-neutral model, the Python and
JavaScript/TypeScript adapters and the sandbox entry point arrive in Milestone 5
(docs/architecture/decisions/0011-static-analysis-engine.md).

This package must never import the backend, a web framework or a database driver; an
import-linter contract in the root pyproject.toml enforces that.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("codeatlas-analysis")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
