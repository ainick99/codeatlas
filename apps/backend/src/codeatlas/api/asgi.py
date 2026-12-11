"""ASGI entry point for uvicorn: ``codeatlas.api.asgi:app``."""

from codeatlas.api.app import create_app
from codeatlas.core.config import get_settings
from codeatlas.core.logging import configure_logging

configure_logging(get_settings())
app = create_app()
