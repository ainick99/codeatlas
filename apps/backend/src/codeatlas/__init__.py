"""CodeAtlas Cloud Studio backend: HTTP API (``codeatlas.api``) and background worker
(``codeatlas.worker``) sharing one codebase (docs/architecture/decisions/0002)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("codeatlas-backend")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
