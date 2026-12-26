"""GitHub integration routes (Milestone 9; threat model T-GH-1 to T-GH-4).

Workspace routes link installations (owners and admins), connect repositories to projects and
ask for imports (members), and show pull requests with their change impact (everyone). Two routes
sit outside a workspace: the authorization callback (a signed-in browser returning from GitHub,
checked by its one-use state) and the webhook receiver (no session: GitHub's HMAC signature is
checked before anything else, and each delivery ID is stored once).
"""

import contextlib
import json
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from codeatlas.api.deps import (
    AppSettings,
    DbSession,
    Identity,
    Meta,
    Workspace,
    enforce_hourly_limit,
)
from codeatlas.api.errors import ApiError, error_responses
from codeatlas.api.routes.jobs import JobOut
from codeatlas.api.routes.snapshots import CaveatOut, DependentOut, FileRefOut
from codeatlas.core.errors import DomainError
from codeatlas.github import service, webhooks
from codeatlas.github.client import GitHubApp
from codeatlas.github.models import (
    GitHubConnection,
    GitHubInstallation,
    GitHubPullRequest,
    GitHubWebhookDelivery,
)
from codeatlas.identity.sessions import authenticate
from codeatlas.projects.service import load_project
from codeatlas.snapshots import queries

router = APIRouter(prefix="/api/v1", tags=["github"])

# Each of these calls GitHub or queues an import that does.
GITHUB_REQUESTS_PER_USER_PER_HOUR = 60


def _limited(access: Workspace, identity: Identity, meta: Meta) -> None:
    enforce_hourly_limit(
        identity, meta, access.user_id, "github:user", GITHUB_REQUESTS_PER_USER_PER_HOUR
    )


Limited = Depends(_limited)
ORG = "/orgs/{workspace_id}"
PROJECT = ORG + "/projects/{project_id}"


def _app(settings: AppSettings) -> GitHubApp:
    service.require_configured(settings)
    return GitHubApp(settings)


# ---------------------------------------------------------------- shapes


class InstallationOut(BaseModel):
    id: uuid.UUID
    installation_id: int
    account_login: str
    account_type: str
    status: str = Field(description="active, suspended or deleted (uninstalled on GitHub).")
    linked_at: datetime

    @classmethod
    def of(cls, row: GitHubInstallation) -> InstallationOut:
        return cls(
            id=row.id,
            installation_id=row.installation_id,
            account_login=row.account_login,
            account_type=row.account_type,
            status=row.status,
            linked_at=row.linked_at,
        )


class GitHubStatusOut(BaseModel):
    configured: bool = Field(description="The deployment has a GitHub App configured.")
    install_url: str | None
    installations: list[InstallationOut]
    can_manage: bool = Field(description="The caller may link and unlink installations.")


class GitHubLinkOut(BaseModel):
    authorize_url: str = Field(description="Send the browser here; GitHub returns to the callback.")


class RepositoryOut(BaseModel):
    id: int
    full_name: str
    default_branch: str
    private: bool


class ConnectionOut(BaseModel):
    id: uuid.UUID
    installation_id: uuid.UUID
    repository_id: int
    full_name: str
    default_branch: str
    private: bool
    sync_default_branch: bool
    analyze_pull_requests: bool
    last_sync_status: str = Field(description="never, queued, syncing, succeeded or failed.")
    last_sync_error: str | None
    last_synced_sha: str | None
    last_synced_at: datetime | None

    @classmethod
    def of(cls, row: GitHubConnection) -> ConnectionOut:
        return cls(
            id=row.id,
            installation_id=row.installation_ref,
            repository_id=row.repository_id,
            full_name=row.full_name,
            default_branch=row.default_branch,
            private=row.private,
            sync_default_branch=row.sync_default_branch,
            analyze_pull_requests=row.analyze_pull_requests,
            last_sync_status=row.last_sync_status,
            last_sync_error=row.last_sync_error,
            last_synced_sha=row.last_synced_sha,
            last_synced_at=row.last_synced_at,
        )


class ProjectGitHubOut(BaseModel):
    connection: ConnectionOut | None


class ConnectIn(BaseModel):
    installation_id: uuid.UUID
    repository_id: int = Field(ge=1)


class ConnectionUpdateIn(BaseModel):
    sync_default_branch: bool | None = None
    analyze_pull_requests: bool | None = None


class ConnectedOut(BaseModel):
    connection: ConnectionOut
    job: JobOut | None


class QueuedOut(BaseModel):
    job: JobOut | None = Field(description="None when the same import is already queued.")


class ChangedFileOut(BaseModel):
    path: str
    status: str
    previous_path: str | None


class PullRequestOut(BaseModel):
    number: int
    title: str
    author_login: str
    state: str = Field(description="open, closed or merged.")
    base_ref: str
    head_ref: str
    head_sha: str
    status: str = Field(description="queued, imported (analysis follows) or failed.")
    error_code: str | None
    snapshot_id: uuid.UUID | None
    changed_files_total: int
    updated_at: datetime

    @classmethod
    def of(cls, row: GitHubPullRequest) -> PullRequestOut:
        return cls(
            number=row.number,
            title=row.title,
            author_login=row.author_login,
            state=row.state,
            base_ref=row.base_ref,
            head_ref=row.head_ref,
            head_sha=row.head_sha,
            status=row.status,
            error_code=row.error_code,
            snapshot_id=row.snapshot_id,
            changed_files_total=row.changed_files_total,
            updated_at=row.updated_at,
        )


class PullRequestListOut(BaseModel):
    items: list[PullRequestOut]


class PullRequestImpactOut(BaseModel):
    pull_request: PullRequestOut
    changed_files: list[ChangedFileOut]
    changed_files_truncated: bool = Field(description="GitHub lists at most 3,000 changed files.")
    snapshot_status: str | None = Field(
        description="The head commit's analysis, when there is one."
    )
    analyzed_files: list[FileRefOut] = Field(description="Changed files found parsed in the head.")
    targets_truncated: bool = Field(description="Impact starts from at most 50 changed files.")
    impact_ready: bool
    dependents: list[DependentOut]
    impact_truncated: bool
    completeness: Literal["complete_for_static_imports", "may_be_incomplete"] | None
    reasons: list[CaveatOut]


# ---------------------------------------------------------------- linking


@router.get(ORG + "/github", responses=error_responses(401, 404))
def get_github(access: Workspace, db: DbSession, settings: AppSettings) -> GitHubStatusOut:
    status = service.get_status(db, access, settings)
    return GitHubStatusOut(
        configured=status.configured,
        install_url=status.install_url,
        installations=[InstallationOut.of(row) for row in status.installations],
        can_manage=status.can_manage,
    )


@router.post(
    ORG + "/github/link", responses=error_responses(401, 403, 404, 409, 429), dependencies=[Limited]
)
def start_link(access: Workspace, db: DbSession, settings: AppSettings) -> GitHubLinkOut:
    """Owners and admins: start GitHub authorization to link the installations you can access."""
    app = _app(settings)
    try:
        url = service.start_linking(db, access, settings, app)
    finally:
        app.close()
    db.commit()
    return GitHubLinkOut(authorize_url=url)


@router.get(service.CALLBACK_PATH.removeprefix("/api/v1"), include_in_schema=True, status_code=303)
def link_callback(
    request: Request,
    db: DbSession,
    settings: AppSettings,
) -> RedirectResponse:
    """GitHub sends the browser back here. Always redirects into the app, with the outcome."""
    params = request.query_params
    state, oauth_code = params.get("state", ""), params.get("code", "")
    auth = authenticate(db, request.cookies.get(settings.session_cookie_name), settings)
    if auth is None:
        return RedirectResponse("/sign-in", status_code=303)
    target = "/app"
    with contextlib.suppress(ValueError):  # back to the workspace the state names, if any
        target = f"/w/{uuid.UUID(state.split('.', 1)[0])}/settings"
    if not state or not oauth_code or len(state) > 200 or len(oauth_code) > 200:
        return RedirectResponse(f"{target}?github=link_failed", status_code=303)
    app = _app(settings)
    try:
        result = service.complete_linking(
            db, auth.user.id, settings, app, state=state, code=oauth_code
        )
    except DomainError as exc:
        db.rollback()
        return RedirectResponse(f"{target}?github={exc.code}", status_code=303)
    finally:
        app.close()
    db.commit()
    return RedirectResponse(f"/w/{result.workspace_id}/settings?github=linked", status_code=303)


@router.delete(
    ORG + "/github/installations/{installation_id}",
    status_code=204,
    responses=error_responses(401, 403, 404),
)
def unlink_installation(installation_id: uuid.UUID, access: Workspace, db: DbSession) -> Response:
    """Forget the installation here. To revoke the app's access, uninstall it on GitHub."""
    service.unlink(db, access, installation_id)
    db.commit()
    return Response(status_code=204)


@router.get(
    ORG + "/github/installations/{installation_id}/repositories",
    responses=error_responses(401, 403, 404, 409, 429, 503),
    dependencies=[Limited],
)
def list_repositories(
    installation_id: uuid.UUID, access: Workspace, db: DbSession, settings: AppSettings
) -> list[RepositoryOut]:
    app = _app(settings)
    try:
        found = service.repositories(db, access, settings, app, installation_id)
    finally:
        app.close()
    return [
        RepositoryOut(
            id=item.id,
            full_name=item.full_name,
            default_branch=item.default_branch,
            private=item.private,
        )
        for item in found
    ]


# ---------------------------------------------------------------- projects


@router.get(PROJECT + "/github", responses=error_responses(401, 404))
def get_project_github(project_id: uuid.UUID, access: Workspace, db: DbSession) -> ProjectGitHubOut:
    project = load_project(db, access, project_id)
    connection = service.connection_for(db, access, project)
    return ProjectGitHubOut(connection=ConnectionOut.of(connection) if connection else None)


@router.put(
    PROJECT + "/github",
    status_code=201,
    responses=error_responses(401, 403, 404, 409, 429, 503),
    dependencies=[Limited],
)
def connect_repository(
    project_id: uuid.UUID, body: ConnectIn, access: Workspace, db: DbSession, settings: AppSettings
) -> ConnectedOut:
    """Import a repository into this project; the first import is queued at once."""
    project = load_project(db, access, project_id)
    app = _app(settings)
    try:
        connection, job = service.connect(
            db,
            access,
            settings,
            app,
            project,
            installation_ref=body.installation_id,
            repository_id=body.repository_id,
        )
    finally:
        app.close()
    db.commit()
    return ConnectedOut(
        connection=ConnectionOut.of(connection), job=JobOut.of(job) if job else None
    )


@router.patch(PROJECT + "/github", responses=error_responses(401, 403, 404, 409))
def update_repository(
    project_id: uuid.UUID, body: ConnectionUpdateIn, access: Workspace, db: DbSession
) -> ConnectionOut:
    project = load_project(db, access, project_id)
    connection = service.update_connection(
        db,
        access,
        project,
        sync_default_branch=body.sync_default_branch,
        analyze_pull_requests=body.analyze_pull_requests,
    )
    db.commit()
    return ConnectionOut.of(connection)


@router.delete(PROJECT + "/github", status_code=204, responses=error_responses(401, 403, 404, 409))
def disconnect_repository(project_id: uuid.UUID, access: Workspace, db: DbSession) -> Response:
    project = load_project(db, access, project_id)
    service.disconnect(db, access, project)
    db.commit()
    return Response(status_code=204)


@router.post(
    PROJECT + "/github/sync",
    status_code=202,
    responses=error_responses(401, 403, 404, 409, 429),
    dependencies=[Limited],
)
def sync_repository(
    project_id: uuid.UUID, access: Workspace, db: DbSession, settings: AppSettings
) -> QueuedOut:
    """Import the default branch's latest commit."""
    project = load_project(db, access, project_id)
    job = service.request_sync(db, access, settings, project)
    db.commit()
    return QueuedOut(job=JobOut.of(job) if job else None)


@router.get(PROJECT + "/pull-requests", responses=error_responses(401, 404))
def list_pull_requests(
    project_id: uuid.UUID, access: Workspace, db: DbSession
) -> PullRequestListOut:
    project = load_project(db, access, project_id)
    rows = service.list_pull_requests(db, access, project)
    return PullRequestListOut(items=[PullRequestOut.of(row) for row in rows])


@router.post(
    PROJECT + "/pull-requests/{number}/analyze",
    status_code=202,
    responses=error_responses(401, 403, 404, 409, 429),
    dependencies=[Limited],
)
def analyze_pull_request(
    project_id: uuid.UUID, number: int, access: Workspace, db: DbSession, settings: AppSettings
) -> QueuedOut:
    if number < 1:
        raise ApiError(422, "validation_error", "Pull request numbers start at 1.")
    project = load_project(db, access, project_id)
    job = service.request_pull_request(db, access, settings, project, number)
    db.commit()
    return QueuedOut(job=JobOut.of(job) if job else None)


@router.get(PROJECT + "/pull-requests/{number}", responses=error_responses(401, 404, 409, 503))
def get_pull_request(
    project_id: uuid.UUID, number: int, access: Workspace, db: DbSession, settings: AppSettings
) -> PullRequestImpactOut:
    """A pull request, its changed files, and the files that depend on them in its head commit
    (static imports only; never "complete")."""
    project = load_project(db, access, project_id)
    queries.limit_queries(db, settings.query_timeout_ms)
    found = service.pull_request_impact(db, access, project, number)
    pull = found.pull_request
    impact = found.impact
    return PullRequestImpactOut(
        pull_request=PullRequestOut.of(pull),
        changed_files=[
            ChangedFileOut(
                path=str(item.get("path")),
                status=str(item.get("status")),
                previous_path=item.get("previous_path"),
            )
            for item in pull.changed_files
        ],
        changed_files_truncated=pull.changed_files_total > len(pull.changed_files),
        snapshot_status=found.snapshot.status if found.snapshot else None,
        analyzed_files=[FileRefOut(id=file_id, path=path) for path, file_id in found.matched_files],
        targets_truncated=found.targets_truncated,
        impact_ready=found.snapshot is not None and found.snapshot.status in queries.EXPLORABLE,
        dependents=[
            DependentOut(
                file=FileRefOut(id=item.file.id, path=item.file.path),
                distance=item.distance,
                via=item.via,
            )
            for item in (impact.dependents if impact else [])
        ],
        impact_truncated=bool(impact and impact.truncated),
        completeness=impact.completeness if impact else None,  # type: ignore[arg-type]
        reasons=[
            CaveatOut(code=item.code, count=item.count)
            for item in (impact.reasons if impact else [])
        ],
    )


# ---------------------------------------------------------------- webhooks


@router.post("/github/webhooks", status_code=202, responses=error_responses(401, 413, 422))
async def receive_webhook(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    event: Annotated[str | None, Header(alias="X-GitHub-Event")] = None,
    delivery: Annotated[str | None, Header(alias="X-GitHub-Delivery")] = None,
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> dict[str, str]:
    """GitHub's deliveries. Signature first, then the delivery is stored once for the worker;
    the answer is quick, as GitHub expects (within 10 seconds)."""
    if settings.github_unavailable_reason is not None or settings.github_webhook_secret is None:
        raise ApiError(404, "not_found", "Not found.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > webhooks.MAX_BODY_BYTES:
            raise ApiError(413, "payload_too_large", "The payload is too large.")
    secret = settings.github_webhook_secret.get_secret_value()
    if not webhooks.signature_valid(secret, bytes(body), signature):
        raise ApiError(401, "signature_invalid", "The signature is missing or invalid.")
    if not webhooks.delivery_id_valid(delivery) or not event:
        raise ApiError(422, "validation_error", "Delivery and event headers are required.")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ApiError(422, "validation_error", "The payload isn't JSON.") from exc
    reduced = webhooks.summarize(event[:64], payload)
    if reduced is None:
        return {"status": "ignored"}
    installation_id, summary = reduced

    def store() -> bool:
        """Insert the delivery; a repeated delivery ID (a replay or a redelivery) is already
        stored. Needs only INSERT: the API can't read deliveries."""
        try:
            # A core INSERT: an ORM insert would read server defaults back (RETURNING).
            db.execute(
                insert(GitHubWebhookDelivery).values(
                    delivery_id=delivery,
                    event=event[:64],
                    installation_id=installation_id,
                    summary=summary,
                )
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            return False
        return True

    stored = await run_in_threadpool(store)
    return {"status": "accepted" if stored else "duplicate"}
