"""Documents: generate a snapshot's deterministic documentation, read it, export it (PRD FR-DOC-1,
J6; SYSTEM_DESIGN §11). AI explanations are documents too, labeled by kind (ADR-0014).

Exports are downloads (``Content-Disposition: attachment``) of text the server renders from the
stored content; repository strings in Markdown are escaped (threat model T-WEB-2, T-WEB-3).
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from codeatlas.api.deps import AppSettings, DbSession, Workspace
from codeatlas.api.errors import error_responses
from codeatlas.api.routes.jobs import JobOut
from codeatlas.documents import service
from codeatlas.documents.models import Document

router = APIRouter(prefix="/api/v1/orgs/{workspace_id}", tags=["documents"])


class DocumentSummaryOut(BaseModel):
    id: UUID
    snapshot_id: UUID
    project_id: UUID
    kind: str = Field(description="deterministic, or ai_explanation (AI-generated, labeled).")
    title: str
    subject_file_id: UUID | None = Field(description="The module an AI explanation is about.")
    generator_version: str
    prompt_version: str | None
    model: str | None = Field(description="Only for AI explanations.")
    created_at: datetime

    @classmethod
    def of(cls, document: Document) -> DocumentSummaryOut:
        return cls(
            id=document.id,
            snapshot_id=document.snapshot_id,
            project_id=document.project_id,
            kind=document.kind,
            title=document.title,
            subject_file_id=document.subject_file_id,
            generator_version=document.generator_version,
            prompt_version=document.prompt_version,
            model=document.model,
            created_at=document.created_at,
        )


class DocumentOut(DocumentSummaryOut):
    content: dict[str, Any] = Field(
        description="Schema codeatlas.document.v1: title, label, intro and sections of typed "
        "blocks (paragraph, facts, table, list); cells are values or {path, line} locations."
    )

    @classmethod
    def of(cls, document: Document) -> DocumentOut:
        return cls(**DocumentSummaryOut.of(document).model_dump(), content=document.content)


class DocumentRequestOut(BaseModel):
    document: DocumentSummaryOut | None = Field(description="Set when it was already generated.")
    job: JobOut | None = Field(description="Set when generation was queued or is running.")


class DocumentListOut(BaseModel):
    items: list[DocumentSummaryOut]


@router.post(
    "/snapshots/{snapshot_id}/documents",
    status_code=202,
    responses=error_responses(401, 403, 404, 409),
)
def request_document(
    snapshot_id: UUID, access: Workspace, db: DbSession, settings: AppSettings, response: Response
) -> DocumentRequestOut:
    """Generate the snapshot's deterministic documentation. Answers 200 with the document when it
    already exists, 202 with the job otherwise; asking again while it runs returns the same job."""
    result = service.request_document(db, access, snapshot_id, settings=settings)
    db.commit()
    if result.document is not None:
        response.status_code = 200
        return DocumentRequestOut(document=DocumentSummaryOut.of(result.document), job=None)
    if result.job is None:  # pragma: no cover - request_document returns one or the other
        raise RuntimeError("no document and no job")
    return DocumentRequestOut(document=None, job=JobOut.of(result.job))


@router.get("/snapshots/{snapshot_id}/documents", responses=error_responses(401, 404, 409))
def list_documents(snapshot_id: UUID, access: Workspace, db: DbSession) -> DocumentListOut:
    """The snapshot's documents: deterministic first, then AI explanations."""
    documents = service.list_documents(db, access, snapshot_id)
    return DocumentListOut(items=[DocumentSummaryOut.of(item) for item in documents])


@router.get("/documents/{document_id}", responses=error_responses(401, 404))
def get_document(document_id: UUID, access: Workspace, db: DbSession) -> DocumentOut:
    return DocumentOut.of(service.get_document(db, access, document_id))


@router.get(
    "/documents/{document_id}/export",
    responses={
        **error_responses(401, 404, 422),
        200: {
            "description": "The document as a download.",
            "content": {"text/markdown": {}, "application/json": {}},
        },
    },
    response_class=Response,
)
async def export_document(
    document_id: UUID,
    access: Workspace,
    db: DbSession,
    format: Annotated[Literal["md", "json"], Query()] = "md",
) -> Response:
    """Download as Markdown (repository text escaped) or JSON (sorted keys). Same document,
    same bytes."""
    document = await run_in_threadpool(service.get_document, db, access, document_id)
    exported = service.export_document(document, format)
    return Response(
        content=exported.body.encode("utf-8"),
        media_type=exported.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "Cache-Control": "private, no-store",
        },
    )
