"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from codeatlas import __version__
from codeatlas.api.errors import install_error_handlers
from codeatlas.api.middleware import RequestContextMiddleware
from codeatlas.api.routes import health
from codeatlas.core.config import Settings, get_settings
from codeatlas.db.engine import create_db_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_db_engine(settings, application_name="codeatlas-api")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(
        title="CodeAtlas Cloud Studio API",
        version=__version__,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs" if settings.is_development else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine

    install_error_handlers(app)
    app.include_router(health.router)

    # Middleware added last runs first: request context wraps everything, including host checks.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.trusted_hosts))
    app.add_middleware(RequestContextMiddleware)
    return app
