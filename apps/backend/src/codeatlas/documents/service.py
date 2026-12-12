"""Documents as the API and the worker use them (PRD FR-DOC-1, J6; SYSTEM_DESIGN §11).

Members ask for a snapshot's deterministic document; the worker generates it once per snapshot and
generator version (a unique index enforces it), so asking again returns the stored document.
Everyone in the workspace can read documents and export them as Markdown or JSON.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.core.errors import NotFoundError
from codeatlas.documents import generator
from codeatlas.documents.content import render_json, render_markdown
from codeatlas.documents.models import Document, DocumentKind
from codeatlas.jobs import queue
from codeatlas.jobs.models import Job, JobKind, JobStatus
from codeatlas.projects.models import Project
from codeatlas.snapshots import queries
from codeatlas.snapshots.models import AnalysisSnapshot
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import WorkspaceAccess

ACTIVE = (JobStatus.QUEUED.value, JobStatus.RUNNING.value)


@dataclass(frozen=True, slots=True)
class DocumentRequest:
    document: Document | None  # already generated
    job: Job | None  # generation queued or running


def active_job(
    db: Session, organization_id: uuid.UUID, kind: JobKind, key: dict[str, str]
) -> Job | None:
    """A queued or running job of this kind for the same subject (payload fields), if any."""
    statement = select(Job).where(
        Job.organization_id == organization_id,
        Job.kind == kind.value,
        Job.status.in_(ACTIVE),
    )
    for field, value in key.items():
        statement = statement.where(Job.payload[field].astext == value)
    return db.scalar(statement.order_by(Job.created_at.desc()).limit(1))


def deterministic_document(db: Session, snapshot: AnalysisSnapshot) -> Document | None:
    return db.scalar(
        select(Document).where(
            Document.organization_id == snapshot.organization_id,
            Document.snapshot_id == snapshot.id,
            Document.kind == DocumentKind.DETERMINISTIC.value,
            Document.generator_version == generator.GENERATOR_VERSION,
        )
    )


def request_document(
    db: Session, access: WorkspaceAccess, snapshot_id: uuid.UUID, *, settings: Settings
) -> DocumentRequest:
    """The snapshot's deterministic document, or the job that will generate it."""
    access.require(Permission.PROJECTS_WRITE)
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    existing = deterministic_document(db, snapshot)
    if existing is not None:
        return DocumentRequest(existing, None)
    key = {"snapshot_id": str(snapshot.id)}
    job = active_job(db, snapshot.organization_id, JobKind.GENERATE_DOCUMENT, key)
    if job is None:
        job = queue.enqueue(
            db,
            organization_id=snapshot.organization_id,
            project_id=snapshot.project_id,
            kind=JobKind.GENERATE_DOCUMENT,
            payload=key,
            max_attempts=settings.job_max_attempts,
            created_by=access.user_id,
        )
        record_event(
            db,
            organization_id=snapshot.organization_id,
            actor_user_id=access.user_id,
            action="document.requested",
            target_type="snapshot",
            target_id=snapshot.id,
            project_id=snapshot.project_id,
            details={"kind": DocumentKind.DETERMINISTIC.value},
        )
    return DocumentRequest(None, job)


def list_documents(db: Session, access: WorkspaceAccess, snapshot_id: uuid.UUID) -> list[Document]:
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    return list(
        db.scalars(
            select(Document)
            .where(
                Document.organization_id == snapshot.organization_id,
                Document.snapshot_id == snapshot.id,
            )
            .order_by(Document.kind, Document.created_at, Document.id)
        )
    )


def get_document(db: Session, access: WorkspaceAccess, document_id: uuid.UUID) -> Document:
    access.require(Permission.PROJECTS_READ)
    document = db.scalar(
        select(Document)
        .join(
            Project,
            (Project.organization_id == Document.organization_id)
            & (Project.id == Document.project_id),
        )
        .where(
            Document.id == document_id,
            Document.organization_id == access.organization.id,
            Project.deleted_at.is_(None),
        )
    )
    if document is None:
        raise NotFoundError("Document not found.")
    return document


@dataclass(frozen=True, slots=True)
class Export:
    filename: str
    media_type: str
    body: str


def export_document(document: Document, fmt: str) -> Export:
    stem = f"codeatlas-{document.kind.replace('_', '-')}-{document.id}"
    if fmt == "json":
        return Export(f"{stem}.json", "application/json", render_json(document.content))
    return Export(f"{stem}.md", "text/markdown; charset=utf-8", render_markdown(document.content))


# ---------------------------------------------------------------- worker side


def generate_deterministic(
    db: Session, snapshot: AnalysisSnapshot, *, created_by: uuid.UUID | None
) -> Document:
    """Build and store the snapshot's document, or return the one already stored."""
    existing = deterministic_document(db, snapshot)
    if existing is not None:
        return existing
    project = db.get(Project, snapshot.project_id)
    name = project.name if project is not None else "Project"
    content: dict[str, Any] = generator.build_document(generator.collect_facts(db, snapshot, name))
    document = Document(
        organization_id=snapshot.organization_id,
        project_id=snapshot.project_id,
        snapshot_id=snapshot.id,
        kind=DocumentKind.DETERMINISTIC.value,
        title=generator.document_title(name)[:300],
        content=content,
        generator_version=generator.GENERATOR_VERSION,
        created_by=created_by,
    )
    try:
        with db.begin_nested():
            db.add(document)
    except IntegrityError:  # generated concurrently by another job
        stored = deterministic_document(db, snapshot)
        if stored is None:
            raise
        return stored
    return document
