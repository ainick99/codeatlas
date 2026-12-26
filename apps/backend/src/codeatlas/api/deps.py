"""Request dependencies: database session, authentication, CSRF and workspace scoping.

Order of checks for an authenticated request (SYSTEM_DESIGN §5): session cookie -> (unsafe
methods) Fetch Metadata / Origin and the CSRF token -> row-level security context for the user ->
(workspace routes) membership, then workspace context.
"""

from collections.abc import Iterator
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, Path, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from codeatlas.api.errors import ApiError
from codeatlas.core.config import Settings
from codeatlas.core.errors import RateLimitedError
from codeatlas.core.request_context import request_id_var
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.identity.events import RequestMeta
from codeatlas.identity.rate_limit import HOUR_SECONDS
from codeatlas.identity.service import IdentityDeps
from codeatlas.identity.sessions import Authenticated, authenticate, touch_session
from codeatlas.identity.tokens import csrf_token_matches
from codeatlas.storage.blobs import BlobStore
from codeatlas.tenancy.service import WorkspaceAccess, open_workspace

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = "X-CSRF-Token"


def get_app_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


AppSettings = Annotated[Settings, Depends(get_app_settings)]


def get_identity(request: Request) -> IdentityDeps:
    return cast(IdentityDeps, request.app.state.identity)


Identity = Annotated[IdentityDeps, Depends(get_identity)]


def get_blobs(request: Request) -> BlobStore:
    return cast(BlobStore, request.app.state.blobs)


Blobs = Annotated[BlobStore, Depends(get_blobs)]


def get_db(request: Request) -> Iterator[Session]:
    """One session per request; anything not committed by the handler is rolled back."""
    factory = cast(sessionmaker[Session], request.app.state.session_factory)
    with factory() as session:
        yield session


DbSession = Annotated[Session, Depends(get_db)]


def get_request_meta(request: Request) -> RequestMeta:
    client = request.client
    return RequestMeta.build(
        ip=client.host if client else None,
        user_agent=request.headers.get("user-agent"),
        request_id=request_id_var.get(),
    )


Meta = Annotated[RequestMeta, Depends(get_request_meta)]


def require_same_origin(request: Request, settings: AppSettings) -> None:
    """CSRF defense for unsafe methods: Fetch Metadata with the mandatory Origin fallback
    (OWASP). Also protects sign-in and sign-up against login CSRF."""
    if request.method in SAFE_METHODS:
        return
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        if site == "same-origin":
            return
    elif request.headers.get("origin") == settings.public_origin:
        return
    raise ApiError(403, "cross_site_request", "Cross-site requests are not allowed.")


SameOrigin = Depends(require_same_origin)


def get_auth(request: Request, db: DbSession, settings: AppSettings) -> Authenticated:
    auth = authenticate(db, request.cookies.get(settings.session_cookie_name), settings)
    if auth is None:
        raise ApiError(401, "unauthenticated", "Sign in to continue.")
    if request.method not in SAFE_METHODS:
        require_same_origin(request, settings)
        if not csrf_token_matches(
            settings.csrf_secret.get_secret_value(),
            auth.session.id,
            request.headers.get(CSRF_HEADER),
        ):
            raise ApiError(403, "csrf_token_invalid", "The CSRF token is missing or invalid.")
    set_rls_context(db, RlsContext(user_id=auth.user.id))
    touch_session(cast(Engine, request.app.state.side_engine), auth.session)
    return auth


Auth = Annotated[Authenticated, Depends(get_auth)]


def get_workspace_access(
    workspace_id: Annotated[UUID, Path()], auth: Auth, db: DbSession
) -> WorkspaceAccess:
    """Membership check; 404 for workspaces the caller doesn't belong to (PRD FR-ORG-4)."""
    return open_workspace(db, workspace_id, auth.user.id)


Workspace = Annotated[WorkspaceAccess, Depends(get_workspace_access)]


def enforce_hourly_limit(
    identity: IdentityDeps,
    meta: RequestMeta,
    user_id: UUID,
    purpose: str,
    limit: int,
    *,
    key: str | None = None,
) -> None:
    """At most ``limit`` requests an hour for a purpose: per user, unless ``key`` is given."""
    decision = identity.rate_limiter.hit(
        purpose, key or str(user_id), limit=limit, window_seconds=HOUR_SECONDS
    )
    if not decision.allowed:
        identity.events.record(f"rate_limited:{purpose}", user_id, meta)
        raise RateLimitedError(decision.retry_after_seconds)
