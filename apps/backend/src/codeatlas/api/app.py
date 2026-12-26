"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from codeatlas import __version__
from codeatlas.api.errors import document_error_responses, install_error_handlers
from codeatlas.api.middleware import BodyLimitMiddleware, RequestContextMiddleware
from codeatlas.api.routes import (
    account,
    activity,
    ai,
    auth,
    documents,
    github,
    health,
    invitations,
    jobs,
    projects,
    snapshots,
    workspaces,
)
from codeatlas.core.config import Settings, get_settings
from codeatlas.db.engine import create_db_engine
from codeatlas.db.migrate import head_revision
from codeatlas.db.session import create_session_factory
from codeatlas.identity.breach import PwnedPasswordsChecker
from codeatlas.identity.events import SecurityEventRecorder
from codeatlas.identity.passwords import PasswordHasher
from codeatlas.identity.rate_limit import RateLimiter
from codeatlas.identity.service import IdentityDeps
from codeatlas.storage.blobs import LocalFilesystemBlobStore


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_db_engine(settings, application_name="codeatlas-api")
    # Rate limits, security events and session activity commit on their own while the request holds
    # a connection. Taking that second one from the same pool would deadlock under load: requests
    # holding every connection, each waiting for one more.
    side_engine = create_db_engine(settings, application_name="codeatlas-api-side")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()
        side_engine.dispose()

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
    app.state.side_engine = side_engine
    app.state.session_factory = create_session_factory(engine)
    app.state.identity = IdentityDeps(
        settings=settings,
        hasher=PasswordHasher.from_settings(settings),
        rate_limiter=RateLimiter(side_engine),
        events=SecurityEventRecorder(side_engine),
        breach_checker=PwnedPasswordsChecker.from_settings(settings),
    )
    app.state.expected_schema_revision = head_revision()
    app.state.blobs = LocalFilesystemBlobStore.from_settings(settings)

    install_error_handlers(app)
    for module in (
        health,
        auth,
        account,
        workspaces,
        projects,
        jobs,
        activity,
        snapshots,
        documents,
        ai,
        github,
        invitations,
    ):
        app.include_router(module.router)
    document_error_responses(app)

    # Middleware added last runs first: request context wraps everything, including host checks.
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.trusted_hosts))
    app.add_middleware(RequestContextMiddleware)
    return app
