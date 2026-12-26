"""Projects and uploads (PRD FR-PROJ-1, FR-ING-1 to FR-ING-5). Every route is scoped by the
Workspace dependency: non-members get 404 and the session is pinned to the workspace (RLS).

Uploads are the archive itself as the request body (``application/zip``), not a multipart form:
the body is streamed into a scratch file, counted and hashed as it arrives, and refused as soon as
it passes the size limit.
"""

import hashlib
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from codeatlas.api.deps import (
    AppSettings,
    Blobs,
    DbSession,
    Identity,
    Meta,
    Workspace,
    enforce_hourly_limit,
)
from codeatlas.api.errors import error_responses
from codeatlas.api.routes.jobs import JobOut
from codeatlas.core.errors import (
    UnsupportedMediaTypeError,
    UploadTooLargeError,
)
from codeatlas.ingestion import service as ingestion
from codeatlas.ingestion.models import SourceUpload
from codeatlas.projects import service
from codeatlas.projects.service import ProjectView
from codeatlas.snapshots.models import AnalysisSnapshot
from codeatlas.storage.scratch import scratch_directory
from codeatlas.tenancy.permissions import Permission
from codeatlas.tenancy.service import open_workspace

router = APIRouter(prefix="/api/v1/orgs/{workspace_id}/projects", tags=["projects"])

UPLOAD_MEDIA_TYPES = frozenset(
    {"application/zip", "application/x-zip-compressed", "application/octet-stream"}
)
PROJECTS_PER_USER_PER_HOUR = 60
IDEMPOTENCY_KEY = r"^[\x21-\x7e]{1,255}$"  # printable ASCII, as clients generate them


class SnapshotOut(BaseModel):
    id: UUID
    upload_id: UUID
    status: str = Field(description="pending, ready, partial or failed.")
    analyzer_version: str | None
    adapter_versions: dict[str, Any] | None = Field(
        description="Parser and grammar versions that produced the snapshot."
    )
    stats: dict[str, Any] = Field(
        description=(
            "Results summary (schema version 2): files, directories, bytes, files by status and "
            "by language, line counts, symbol, edge, reference and diagnostic counts, edges by "
            "resolution, and rows left out when limits were reached. Snapshots from schema "
            "version 1 hold files, directories, bytes and skipped entries by reason."
        )
    )
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, snapshot: AnalysisSnapshot) -> SnapshotOut:
        return cls(
            id=snapshot.id,
            upload_id=snapshot.upload_id,
            status=snapshot.status,
            analyzer_version=snapshot.analyzer_version,
            adapter_versions=snapshot.adapter_versions,
            stats=snapshot.stats,
            error_code=snapshot.error_code,
            created_at=snapshot.created_at,
            finished_at=snapshot.finished_at,
        )


class ProjectOut(BaseModel):
    id: UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    latest_snapshot: SnapshotOut | None

    @classmethod
    def of(cls, view: ProjectView) -> ProjectOut:
        project = view.project
        return cls(
            id=project.id,
            name=project.name,
            slug=project.slug,
            description=project.description,
            created_at=project.created_at,
            updated_at=project.updated_at,
            latest_snapshot=SnapshotOut.of(view.latest_snapshot) if view.latest_snapshot else None,
        )


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=1000)


class ProjectPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)


class UploadOut(BaseModel):
    id: UUID
    project_id: UUID
    original_filename: str
    size_bytes: int
    sha256: str
    entry_count: int
    status: str = Field(description="accepted, analyzed, rejected or expired.")
    rejection_code: str | None
    created_at: datetime
    archive_expires_at: datetime | None

    @classmethod
    def of(cls, upload: SourceUpload) -> UploadOut:
        return cls(
            id=upload.id,
            project_id=upload.project_id,
            original_filename=upload.original_filename,
            size_bytes=upload.size_bytes,
            sha256=upload.sha256,
            entry_count=upload.entry_count,
            status=upload.status,
            rejection_code=upload.rejection_code,
            created_at=upload.created_at,
            archive_expires_at=upload.archive_expires_at,
        )


class UploadAcceptedOut(BaseModel):
    upload: UploadOut
    job: JobOut
    snapshot_id: UUID
    identical_snapshot_id: UUID | None = Field(
        description="An earlier ready snapshot of the same content, which the client may offer to "
        "use instead (the new analysis can then be cancelled)."
    )


@router.get("", responses=error_responses(401, 404))
def list_projects(access: Workspace, db: DbSession) -> list[ProjectOut]:
    return [ProjectOut.of(view) for view in service.list_projects(db, access)]


@router.post("", status_code=201, responses=error_responses(401, 403, 404, 409, 429))
def create_project(
    body: ProjectIn, access: Workspace, db: DbSession, identity: Identity, meta: Meta
) -> ProjectOut:
    enforce_hourly_limit(
        identity, meta, access.user_id, "project_create:user", PROJECTS_PER_USER_PER_HOUR
    )
    return ProjectOut.of(
        service.create_project(db, access, name=body.name, description=body.description)
    )


@router.get("/{project_id}", responses=error_responses(401, 404))
def get_project(project_id: UUID, access: Workspace, db: DbSession) -> ProjectOut:
    return ProjectOut.of(service.get_project(db, access, project_id))


@router.patch("/{project_id}", responses=error_responses(401, 403, 404, 409))
def update_project(
    project_id: UUID, body: ProjectPatchIn, access: Workspace, db: DbSession
) -> ProjectOut:
    view = service.update_project(
        db,
        access,
        project_id,
        name=body.name,
        description=body.description,
        change_description="description" in body.model_fields_set,
    )
    return ProjectOut.of(view)


@router.delete("/{project_id}", status_code=204, responses=error_responses(401, 403, 404))
def delete_project(
    project_id: UUID, access: Workspace, db: DbSession, settings: AppSettings
) -> None:
    service.delete_project(db, access, project_id, settings=settings)


@router.get("/{project_id}/uploads", responses=error_responses(401, 404))
def list_uploads(project_id: UUID, access: Workspace, db: DbSession) -> list[UploadOut]:
    project = service.load_project(db, access, project_id)
    return [UploadOut.of(upload) for upload in ingestion.list_uploads(db, access, project)]


def _limit_uploads(identity: Identity, access: Workspace, meta: Meta, limit: int) -> None:
    enforce_hourly_limit(identity, meta, access.user_id, "upload:user", limit)


@router.post(
    "/{project_id}/uploads",
    status_code=202,
    responses=error_responses(401, 403, 404, 413, 415, 429, 503),
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_archive(
    project_id: UUID,
    request: Request,
    access: Workspace,
    db: DbSession,
    identity: Identity,
    settings: AppSettings,
    blobs: Blobs,
    meta: Meta,
    filename: Annotated[str | None, Query(max_length=255)] = None,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY)
    ] = None,
) -> UploadAcceptedOut:
    """Upload a ZIP archive as the request body. Retrying with the same ``Idempotency-Key``
    returns the original upload instead of creating another (FR-ING-3)."""
    access.require(Permission.PROJECTS_WRITE)
    project = await run_in_threadpool(service.load_project, db, access, project_id)
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type not in UPLOAD_MEDIA_TYPES:
        raise UnsupportedMediaTypeError
    await run_in_threadpool(
        _limit_uploads, identity, access, meta, settings.rate_limit_uploads_per_user
    )
    limit = settings.upload_max_bytes
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise UploadTooLargeError(f"Uploads are limited to {limit // (1024 * 1024)} MiB.")

    # Return the database connection to the pool: receiving the body takes as long as the client
    # likes, and a few stalled uploads would otherwise hold every connection.
    await run_in_threadpool(db.commit)
    with scratch_directory(settings.work_root.resolve(), "upload-") as scratch:
        archive = scratch / "upload.zip"
        digest = hashlib.sha256()
        size = 0
        with archive.open("wb") as handle:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise UploadTooLargeError(
                        f"Uploads are limited to {limit // (1024 * 1024)} MiB."
                    )
                digest.update(chunk)
                handle.write(chunk)
        # Checked again: access or the project may be gone by the time the body has arrived.
        access = await run_in_threadpool(open_workspace, db, access.organization.id, access.user_id)
        project = await run_in_threadpool(service.load_project, db, access, project_id)
        accepted = await run_in_threadpool(
            ingestion.accept_upload,
            db,
            access,
            project,
            archive=archive,
            size_bytes=size,
            sha256=digest.hexdigest(),
            filename=filename,
            idempotency_key=idempotency_key,
            settings=settings,
            blobs=blobs,
        )
    return UploadAcceptedOut(
        upload=UploadOut.of(accepted.upload),
        job=JobOut.of(accepted.job),
        snapshot_id=accepted.snapshot.id,
        identical_snapshot_id=accepted.identical_snapshot_id,
    )
