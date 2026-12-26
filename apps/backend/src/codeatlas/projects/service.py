"""Projects (PRD FR-PROJ-1). Every function works inside the caller's workspace: the access
object carries the membership, and row-level security scopes every query to it.

Deleting a project hides it at once, cancels its jobs and enqueues a purge, which removes its rows
and stored archives in the background.
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.clock import utcnow
from codeatlas.core.config import Settings
from codeatlas.core.errors import NotFoundError, ProjectExistsError, ValidationFailedError
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.jobs.queue import enqueue
from codeatlas.projects.models import Project
from codeatlas.snapshots.models import AnalysisSnapshot
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess, clean_workspace_name

MAX_DESCRIPTION = 500


@dataclass(frozen=True, slots=True)
class ProjectView:
    project: Project
    latest_snapshot: AnalysisSnapshot | None


def project_slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:64].strip("-")
    return slug or "project"


def clean_description(raw: str | None) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    if len(text) > MAX_DESCRIPTION or any(
        unicodedata.category(char) == "Cc" and char not in "\n\t" for char in text
    ):
        raise ValidationFailedError(
            f"Enter a description of at most {MAX_DESCRIPTION} characters.",
            field="description",
            problems=["invalid_description"],
        )
    return text


def load_project(db: Session, access: WorkspaceAccess, project_id: uuid.UUID) -> Project:
    """A live project of the caller's workspace; 404 for anything else, deleted ones included."""
    project = db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.organization_id == access.organization.id,
            Project.deleted_at.is_(None),
        )
    )
    if project is None:
        raise NotFoundError("Project not found.")
    return project


def _latest_snapshots(
    db: Session, organization_id: uuid.UUID, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, AnalysisSnapshot]:
    if not project_ids:
        return {}
    rows = db.scalars(
        select(AnalysisSnapshot)
        .where(
            AnalysisSnapshot.organization_id == organization_id,
            AnalysisSnapshot.project_id.in_(project_ids),
        )
        .order_by(AnalysisSnapshot.project_id, AnalysisSnapshot.created_at.desc())
        .ext(distinct_on(AnalysisSnapshot.project_id))
    )
    return {snapshot.project_id: snapshot for snapshot in rows}


def list_projects(db: Session, access: WorkspaceAccess) -> list[ProjectView]:
    access.require(Permission.PROJECTS_READ)
    projects = list(
        db.scalars(
            select(Project)
            .where(Project.organization_id == access.organization.id, Project.deleted_at.is_(None))
            .order_by(Project.name, Project.id)
        )
    )
    latest = _latest_snapshots(db, access.organization.id, [project.id for project in projects])
    return [ProjectView(project, latest.get(project.id)) for project in projects]


def get_project(db: Session, access: WorkspaceAccess, project_id: uuid.UUID) -> ProjectView:
    access.require(Permission.PROJECTS_READ)
    project = load_project(db, access, project_id)
    latest = _latest_snapshots(db, access.organization.id, [project.id])
    return ProjectView(project, latest.get(project.id))


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ProjectExistsError from exc


def _slug_taken(db: Session, access: WorkspaceAccess, slug: str, but: uuid.UUID | None) -> bool:
    query = select(Project.id).where(
        Project.organization_id == access.organization.id,
        Project.slug == slug,
        Project.deleted_at.is_(None),
    )
    if but is not None:
        query = query.where(Project.id != but)
    return db.scalar(query) is not None


def create_project(
    db: Session, access: WorkspaceAccess, *, name: str, description: str | None
) -> ProjectView:
    access.require(Permission.PROJECTS_WRITE)
    clean_name = clean_workspace_name(name)
    slug = project_slug(clean_name)
    if _slug_taken(db, access, slug, but=None):
        raise ProjectExistsError
    project = Project(
        organization_id=access.organization.id,
        name=clean_name,
        slug=slug,
        description=clean_description(description),
        created_by=access.user_id,
    )
    db.add(project)
    try:
        db.flush()
    except IntegrityError as exc:  # a concurrent request took the name
        db.rollback()
        raise ProjectExistsError from exc
    record_event(
        db,
        organization_id=access.organization.id,
        actor_user_id=access.user_id,
        action="project.created",
        target_type="project",
        target_id=project.id,
        project_id=project.id,
        details={"name": clean_name},
    )
    _commit_unique(db)
    return ProjectView(project, None)


def update_project(
    db: Session,
    access: WorkspaceAccess,
    project_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None = None,
    change_description: bool = False,
) -> ProjectView:
    access.require(Permission.PROJECTS_WRITE)
    project = load_project(db, access, project_id)
    if name is not None:
        clean_name = clean_workspace_name(name)
        slug = project_slug(clean_name)
        if _slug_taken(db, access, slug, but=project.id):
            raise ProjectExistsError
        if clean_name != project.name:
            record_event(
                db,
                organization_id=access.organization.id,
                actor_user_id=access.user_id,
                action="project.renamed",
                target_type="project",
                target_id=project.id,
                project_id=project.id,
                details={"from": project.name, "to": clean_name},
            )
        project.name, project.slug = clean_name, slug
    if change_description:
        project.description = clean_description(description)
    _commit_unique(db)
    return get_project(db, access, project.id)


def delete_project(
    db: Session, access: WorkspaceAccess, project_id: uuid.UUID, *, settings: Settings
) -> None:
    """Hide the project now; its rows and archives are purged by a background job."""
    access.require(Permission.PROJECTS_DELETE)
    project = load_project(db, access, project_id)
    now = utcnow()
    project.deleted_at = now
    in_project = (Job.organization_id == project.organization_id) & (Job.project_id == project.id)
    db.execute(
        update(Job)
        .where(in_project, Job.status == JobStatus.QUEUED.value)
        .values(status=JobStatus.CANCELLED.value, progress_stage="cancelled", finished_at=now)
    )
    db.execute(
        update(Job)
        .where(in_project, Job.status == JobStatus.RUNNING.value)
        .values(cancel_requested_at=now)
    )
    # The purge job must outlive the project's rows, so it refers to the project in its payload.
    enqueue(
        db,
        organization_id=project.organization_id,
        kind=JobKind.PURGE_PROJECT,
        payload={"project_id": str(project.id)},
        max_attempts=settings.job_max_attempts,
        created_by=access.user_id,
        idempotency_key=f"purge:{project.id}",
    )
    record_event(
        db,
        organization_id=project.organization_id,
        actor_user_id=access.user_id,
        action="project.deleted",
        target_type="project",
        target_id=project.id,
        project_id=project.id,
        details={"name": project.name},
    )
    db.commit()
