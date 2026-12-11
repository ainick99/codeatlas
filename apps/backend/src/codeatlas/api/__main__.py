"""Run the API server: ``codeatlas-api`` (or ``python -m codeatlas.api``)."""

from pathlib import Path

import uvicorn

import codeatlas
import codeatlas_analysis
from codeatlas.core.config import get_settings
from codeatlas.core.logging import configure_logging


def _source_dirs() -> list[str]:
    return [
        str(Path(module.__file__).resolve().parent.parent)
        for module in (codeatlas, codeatlas_analysis)
        if module.__file__ is not None
    ]


def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    uvicorn.run(
        "codeatlas.api.asgi:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.api_reload,
        reload_dirs=_source_dirs() if settings.api_reload else None,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
