"""The GitHub integration as the API uses it (Milestone 9; threat model T-GH-1 to T-GH-4).

Linking: an owner or admin starts a user authorization on GitHub (one-use ``state`` bound to them
and the workspace, PKCE, 10 minutes). The callback exchanges the code for a user token, lists the
app's installations that user can access (GitHub's documented ownership check; the installation
ID GitHub puts on its setup URL can be spoofed and is never trusted), links those to the
workspace and drops the token.

Connecting: a member picks a repository of a linked installation for a project; the app must be
able to read it. Each import fetches the commit's archive through the API (no git, no hooks) and
runs it through the same checks and sandbox as an upload.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.core.errors import (
    GitHubAlreadyConnectedError,
    GitHubInstallationInactiveError,
    GitHubNotConfiguredError,
    GitHubNotConnectedError,
    GitHubRepositoryUnavailableError,
    GitHubUnavailableError,
    InvalidTokenError,
    NotFoundError,
)
from codeatlas.github.client import GitHubApp, GitHubError, Repository, pkce_pair
from codeatlas.github.models import (
    GitHubConnection,
    GitHubInstallation,
    GitHubLinkState,
    GitHubPullRequest,
    InstallationStatus,
    SyncStatus,
)
from codeatlas.jobs import queue
from codeatlas.jobs.models import Job, JobKind
from codeatlas.projects.models import Project
from codeatlas.snapshots import graph, queries
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotFile
from codeatlas.tenancy.permissions import Permission, has_permission
from codeatlas.tenancy.service import WorkspaceAccess, open_workspace

LINK_STATE_TTL = timedelta(minutes=10)
CALLBACK_PATH = "/api/v1/github/callback"
GITHUB_JOB_MAX_ATTEMPTS = 3


def require_configured(settings: Settings) -> None:
    if settings.github_unavailable_reason is not None:
        raise GitHubNotConfiguredError


def callback_url(settings: Settings) -> str:
    return str(settings.public_base_url).rstrip("/") + CALLBACK_PATH


def _github(error: GitHubError) -> Exception:
    """A GitHub failure during an API request, as the domain error the client sees."""
    if error.code in ("github_not_found", "github_forbidden"):
        return GitHubRepositoryUnavailableError()
    return GitHubUnavailableError()


# ---------------------------------------------------------------- status


@dataclass(frozen=True, slots=True)
class GitHubStatus:
    configured: bool
    install_url: str | None
    installations: list[GitHubInstallation]
    can_manage: bool


def get_status(db: Session, access: WorkspaceAccess, settings: Settings) -> GitHubStatus:
    access.require(Permission.WORKSPACE_READ)
    configured = settings.github_unavailable_reason is None
    installations = list(
        db.scalars(
            select(GitHubInstallation)
            .where(GitHubInstallation.organization_id == access.organization.id)
            .order_by(GitHubInstallation.account_login)
        )
    )
    web = str(settings.github_web_url).rstrip("/")
    return GitHubStatus(
        configured=configured,
        install_url=f"{web}/apps/{settings.github_app_slug}/installations/new"
        if configured
        else None,
        installations=installations,
        can_manage=has_permission(access.role, Permission.INTEGRATIONS_MANAGE),
    )


# ---------------------------------------------------------------- linking installations


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def start_linking(db: Session, access: WorkspaceAccess, settings: Settings, app: GitHubApp) -> str:
    """The GitHub authorization URL for this user and workspace."""
    access.require(Permission.INTEGRATIONS_MANAGE)
    require_configured(settings)
    state = f"{access.organization.id}.{secrets.token_urlsafe(32)}"
    verifier, challenge = pkce_pair()
    db.add(
        GitHubLinkState(
            organization_id=access.organization.id,
            user_id=access.user_id,
            state_hash=_hash(state),
            code_verifier=verifier,
            expires_at=datetime.now(UTC) + LINK_STATE_TTL,
        )
    )
    db.flush()
    return app.authorize_url(state, challenge, callback_url(settings))


@dataclass(frozen=True, slots=True)
class LinkResult:
    workspace_id: uuid.UUID
    linked: int


def complete_linking(
    db: Session,
    user_id: uuid.UUID,
    settings: Settings,
    app: GitHubApp,
    *,
    state: str,
    code: str,
) -> LinkResult:
    """Finish an authorization: the state must be this user's, unused and fresh."""
    require_configured(settings)
    org_part = state.split(".", 1)[0]
    try:
        workspace_id = uuid.UUID(org_part)
    except ValueError as exc:
        raise InvalidTokenError("The GitHub authorization link is invalid.") from exc
    access = open_workspace(db, workspace_id, user_id)  # NotFound for non-members
    access.require(Permission.INTEGRATIONS_MANAGE)
    record = db.scalar(
        select(GitHubLinkState)
        .where(
            GitHubLinkState.organization_id == workspace_id,
            GitHubLinkState.state_hash == _hash(state),
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if (
        record is None
        or record.user_id != user_id
        or record.used_at is not None
        or record.expires_at < now
    ):
        raise InvalidTokenError("The GitHub authorization link is invalid, used or expired.")
    record.used_at = now
    # Used up whatever GitHub answers, and no database connection is held while waiting for it.
    db.commit()
    try:
        user_token = app.exchange_code(code, record.code_verifier, callback_url(settings))
        installations = app.user_installations(user_token)
        # GitHub lists an installation to anyone who can access one of its repositories, while the
        # installation's own token reads all of them: remember which ones this user can access.
        accessible = {
            found.id: set()
            if found.suspended
            else {item.id for item in app.user_repositories(user_token, found.id)}
            for found in installations
        }
    except GitHubError as exc:  # the user token is never stored or logged
        raise GitHubUnavailableError from exc
    linked = 0
    for found in installations:
        existing = db.scalar(
            select(GitHubInstallation).where(
                GitHubInstallation.organization_id == workspace_id,
                GitHubInstallation.installation_id == found.id,
            )
        )
        status = InstallationStatus.SUSPENDED if found.suspended else InstallationStatus.ACTIVE
        if existing is None:
            db.add(
                GitHubInstallation(
                    organization_id=workspace_id,
                    installation_id=found.id,
                    account_login=found.account_login,
                    account_type=found.account_type
                    if found.account_type in ("User", "Organization")
                    else "User",
                    status=status.value,
                    linked_by=user_id,
                    repository_ids=sorted(accessible[found.id]),
                )
            )
            linked += 1
        else:
            existing.account_login = found.account_login
            existing.status = status.value
            existing.repository_ids = sorted({*existing.repository_ids, *accessible[found.id]})
            existing.updated_at = now
    record_event(
        db,
        organization_id=workspace_id,
        actor_user_id=user_id,
        action="github.installations_linked",
        target_type="workspace",
        target_id=workspace_id,
        details={"installations": len(installations), "new": linked},
    )
    db.flush()
    return LinkResult(workspace_id, linked)


def _installation(
    db: Session, access: WorkspaceAccess, installation_ref: uuid.UUID
) -> GitHubInstallation:
    found = db.scalar(
        select(GitHubInstallation).where(
            GitHubInstallation.organization_id == access.organization.id,
            GitHubInstallation.id == installation_ref,
        )
    )
    if found is None:
        raise NotFoundError("GitHub installation not found.")
    return found


def unlink(db: Session, access: WorkspaceAccess, installation_ref: uuid.UUID) -> None:
    """Forget an installation here (and its repository connections). Uninstalling the app on
    GitHub is what revokes its access; the response points there."""
    access.require(Permission.INTEGRATIONS_MANAGE)
    found = _installation(db, access, installation_ref)
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="github.installation_unlinked",
        target_type="workspace",
        target_id=access.organization.id,
        details={"installation_id": found.installation_id},
    )
    db.delete(found)
    db.flush()


def repositories(
    db: Session,
    access: WorkspaceAccess,
    settings: Settings,
    app: GitHubApp,
    installation_ref: uuid.UUID,
) -> list[Repository]:
    access.require(Permission.PROJECTS_WRITE)
    require_configured(settings)
    found = _installation(db, access, installation_ref)
    if found.status != InstallationStatus.ACTIVE.value:
        raise GitHubInstallationInactiveError
    db.commit()  # hold no database connection while GitHub answers
    try:
        listed = app.installation_repositories(app.installation_token(found.installation_id))
    except GitHubError as exc:
        raise _github(exc) from exc
    return [item for item in listed if item.id in set(found.repository_ids)]


# ---------------------------------------------------------------- connecting repositories


def connection_for(
    db: Session, access: WorkspaceAccess, project: Project
) -> GitHubConnection | None:
    return db.scalar(
        select(GitHubConnection).where(
            GitHubConnection.organization_id == access.organization.id,
            GitHubConnection.project_id == project.id,
        )
    )


def _enqueue_import(
    db: Session,
    connection: GitHubConnection,
    *,
    created_by: uuid.UUID | None,
    pull_number: int | None = None,
    key: str | None = None,
) -> Job | None:
    """Queue an import; None when the same one (same idempotency key) is already queued."""
    payload: dict[str, Any] = {"connection_id": str(connection.id)}
    if pull_number is not None:
        payload["pull_number"] = pull_number
    try:
        with db.begin_nested():
            return queue.enqueue(
                db,
                organization_id=connection.organization_id,
                project_id=connection.project_id,
                kind=JobKind.GITHUB_IMPORT,
                payload=payload,
                max_attempts=GITHUB_JOB_MAX_ATTEMPTS,
                created_by=created_by,
                idempotency_key=key,
            )
    except IntegrityError:
        return None


def connect(
    db: Session,
    access: WorkspaceAccess,
    settings: Settings,
    app: GitHubApp,
    project: Project,
    *,
    installation_ref: uuid.UUID,
    repository_id: int,
) -> tuple[GitHubConnection, Job | None]:
    access.require(Permission.PROJECTS_WRITE)
    require_configured(settings)
    if connection_for(db, access, project) is not None:
        raise GitHubAlreadyConnectedError
    found = _installation(db, access, installation_ref)
    if found.status != InstallationStatus.ACTIVE.value:
        raise GitHubInstallationInactiveError
    if repository_id not in found.repository_ids:
        raise GitHubRepositoryUnavailableError
    db.commit()  # hold no database connection while GitHub answers
    try:
        repository = app.repository(app.installation_token(found.installation_id), repository_id)
    except GitHubError as exc:
        raise _github(exc) from exc
    connection = GitHubConnection(
        organization_id=access.organization.id,
        project_id=project.id,
        installation_ref=found.id,
        github_installation_id=found.installation_id,
        repository_id=repository.id,
        full_name=repository.full_name,
        default_branch=repository.default_branch,
        private=repository.private,
        last_sync_status=SyncStatus.QUEUED.value,
        created_by=access.user_id,
    )
    db.add(connection)
    db.flush()
    job = _enqueue_import(db, connection, created_by=access.user_id)
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="github.repository_connected",
        target_type="project",
        target_id=project.id,
        project_id=project.id,
        details={"repository_id": repository.id, "private": repository.private},
    )
    return connection, job


def _require_connection(db: Session, access: WorkspaceAccess, project: Project) -> GitHubConnection:
    connection = connection_for(db, access, project)
    if connection is None:
        raise GitHubNotConnectedError
    return connection


def update_connection(
    db: Session,
    access: WorkspaceAccess,
    project: Project,
    *,
    sync_default_branch: bool | None,
    analyze_pull_requests: bool | None,
) -> GitHubConnection:
    access.require(Permission.PROJECTS_WRITE)
    connection = _require_connection(db, access, project)
    if sync_default_branch is not None:
        connection.sync_default_branch = sync_default_branch
    if analyze_pull_requests is not None:
        connection.analyze_pull_requests = analyze_pull_requests
    db.flush()
    return connection


def disconnect(db: Session, access: WorkspaceAccess, project: Project) -> None:
    """Stop importing; snapshots already made stay with the project."""
    access.require(Permission.PROJECTS_WRITE)
    connection = _require_connection(db, access, project)
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="github.repository_disconnected",
        target_type="project",
        target_id=project.id,
        project_id=project.id,
        details={"repository_id": connection.repository_id},
    )
    db.execute(
        delete(GitHubConnection).where(
            GitHubConnection.organization_id == access.organization.id,
            GitHubConnection.id == connection.id,
        )
    )


def request_sync(
    db: Session, access: WorkspaceAccess, settings: Settings, project: Project
) -> Job | None:
    """Import the default branch's latest commit now."""
    access.require(Permission.PROJECTS_WRITE)
    require_configured(settings)
    connection = _require_connection(db, access, project)
    connection.last_sync_status = SyncStatus.QUEUED.value
    return _enqueue_import(db, connection, created_by=access.user_id)


def request_pull_request(
    db: Session, access: WorkspaceAccess, settings: Settings, project: Project, number: int
) -> Job | None:
    """Fetch a pull request's metadata and changed files and analyze its head commit."""
    access.require(Permission.PROJECTS_WRITE)
    require_configured(settings)
    connection = _require_connection(db, access, project)
    return _enqueue_import(db, connection, created_by=access.user_id, pull_number=number)


# ---------------------------------------------------------------- pull requests and impact


def list_pull_requests(
    db: Session, access: WorkspaceAccess, project: Project
) -> list[GitHubPullRequest]:
    access.require(Permission.PROJECTS_READ)
    connection = connection_for(db, access, project)
    if connection is None:
        return []
    return list(
        db.scalars(
            select(GitHubPullRequest)
            .where(
                GitHubPullRequest.organization_id == access.organization.id,
                GitHubPullRequest.connection_id == connection.id,
            )
            .order_by(GitHubPullRequest.updated_at.desc(), GitHubPullRequest.number.desc())
            .limit(100)
        )
    )


@dataclass(slots=True)
class PullRequestImpact:
    pull_request: GitHubPullRequest
    snapshot: AnalysisSnapshot | None
    matched_files: list[tuple[str, uuid.UUID]]  # changed paths found in the snapshot
    impact: graph.Impact | None  # None until the head commit's analysis is ready
    targets_truncated: bool


def pull_request_impact(
    db: Session, access: WorkspaceAccess, project: Project, number: int
) -> PullRequestImpact:
    """A pull request with the files that depend on what it changes, in its head commit."""
    access.require(Permission.PROJECTS_READ)
    connection = _require_connection(db, access, project)
    pull = db.scalar(
        select(GitHubPullRequest).where(
            GitHubPullRequest.organization_id == access.organization.id,
            GitHubPullRequest.connection_id == connection.id,
            GitHubPullRequest.number == number,
        )
    )
    if pull is None:
        raise NotFoundError("Pull request not found.")
    snapshot = db.get(AnalysisSnapshot, pull.snapshot_id) if pull.snapshot_id else None
    if snapshot is None or snapshot.status not in queries.EXPLORABLE:
        return PullRequestImpact(pull, snapshot, [], None, False)
    paths = [
        str(item.get("path")) for item in pull.changed_files if item.get("status") != "removed"
    ]
    rows = db.execute(
        select(SnapshotFile.path, SnapshotFile.id)
        .where(
            SnapshotFile.organization_id == snapshot.organization_id,
            SnapshotFile.snapshot_id == snapshot.id,
            SnapshotFile.path.in_(paths),
            SnapshotFile.analysis_status.in_(queries.PARSED),
        )
        .order_by(SnapshotFile.path)
    ).all()
    matched = [(row.path, row.id) for row in rows]
    targets = matched[: graph.MAX_TARGETS]
    impact = (
        queries.run_bounded(
            lambda: graph.analyze_impact(db, snapshot, file_ids=[file_id for _, file_id in targets])
        )
        if targets
        else None
    )
    return PullRequestImpact(pull, snapshot, matched, impact, len(matched) > len(targets))


def count_pull_requests(db: Session, access: WorkspaceAccess, connection: GitHubConnection) -> int:
    return int(
        db.scalar(
            select(func.count()).where(
                GitHubPullRequest.organization_id == access.organization.id,
                GitHubPullRequest.connection_id == connection.id,
            )
        )
        or 0
    )
