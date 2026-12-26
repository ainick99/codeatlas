"""AI explanations as the API and the worker use them (PRD FR-AI-1 to 3, J6; ADR-0014).

Conditions, checked when a request is made and again when the job runs: the deployment has a
provider and key (``Settings.ai_unavailable_reason``), a workspace owner enabled AI after
accepting the current disclosure, the module was parsed, and the workspace's monthly token
budget has room. The job reserves its worst case (counted input plus the output cap) under a
per-workspace lock before calling the provider, so concurrent jobs can't overrun the budget, then
records what was used. Usage records hold counts and status only, never content (NFR-PRIV-1).
"""

import logging
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from codeatlas.ai.contracts import (
    EvidencePack,
    GroundedAnswer,
    ProviderRequest,
    ProviderResult,
)
from codeatlas.ai.disclosure import DISCLOSURE_VERSION, Disclosure, disclosure_for
from codeatlas.ai.models import AiRequest, AiRequestStatus, AiSettings
from codeatlas.ai.prompt import PROMPT_VERSION
from codeatlas.ai.providers import ExplanationProvider
from codeatlas.audit.service import record_event
from codeatlas.core.config import Settings
from codeatlas.core.errors import (
    AiBudgetExhaustedError,
    AiDisabledError,
    AiKeyMissingError,
    AiNotConfiguredError,
    AiUnavailableError,
    DisclosureOutdatedError,
    NotExplainableError,
    ValidationFailedError,
)
from codeatlas.documents.content import (
    DOCUMENT_SCHEMA,
    Citation,
    ClaimsBlock,
    bullet_list,
    column,
    location,
    table,
)
from codeatlas.documents.models import Document, DocumentKind
from codeatlas.documents.service import active_job
from codeatlas.jobs import queue
from codeatlas.jobs.models import Job, JobKind
from codeatlas.snapshots import queries
from codeatlas.snapshots.models import AnalysisSnapshot, SnapshotFile
from codeatlas.tenancy.permissions import Permission, has_permission
from codeatlas.tenancy.service import WorkspaceAccess

logger = logging.getLogger(__name__)

AI_JOB_MAX_ATTEMPTS = 2  # SYSTEM_DESIGN §7.3: transient failures only, at most twice
EXPLANATION_GENERATOR = "ai.v1"
PURPOSE = "explain_module"
PARSED = frozenset({"analyzed", "parse_error"})
REASONS = {
    "no_evidence": "cited no evidence",
    "unknown_evidence": "cited evidence that wasn't provided",
    "unsupported_name": "named something its evidence doesn't mention",
    "empty": "was empty",
    "too_long": "was too long",
}


def _unavailable(reason: str) -> AiUnavailableError:
    return {"ai_not_configured": AiNotConfiguredError, "ai_key_missing": AiKeyMissingError}.get(
        reason, AiUnavailableError
    )()


# ---------------------------------------------------------------- budget


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def tokens_used(db: Session, organization_id: uuid.UUID) -> int:
    """This calendar month's tokens (UTC): reservations count until they're settled."""
    used = case(
        (AiRequest.status == AiRequestStatus.RESERVED.value, AiRequest.reserved_tokens),
        else_=AiRequest.input_tokens + AiRequest.output_tokens,
    )
    total = db.scalar(
        select(func.coalesce(func.sum(used), 0)).where(
            AiRequest.organization_id == organization_id,
            AiRequest.created_at >= month_start(),
        )
    )
    return int(total or 0)


def token_budget(row: AiSettings | None, settings: Settings) -> int:
    """The workspace's monthly budget: the deployment's, or an owner's lower limit."""
    if row is not None and row.monthly_token_budget is not None:
        return min(row.monthly_token_budget, settings.ai_monthly_token_budget)
    return settings.ai_monthly_token_budget


# ---------------------------------------------------------------- status and settings


@dataclass(frozen=True, slots=True)
class AiStatus:
    available: bool  # a member could ask for an explanation now
    unavailable_reason: str | None
    provider: str
    model: str | None
    enabled: bool
    accepted_disclosure_version: str | None
    disclosure: Disclosure
    monthly_token_budget: int
    tokens_used: int
    can_manage: bool


def _settings_row(db: Session, organization_id: uuid.UUID) -> AiSettings | None:
    return db.get(AiSettings, organization_id)


def availability(row: AiSettings | None, settings: Settings) -> str | None:
    """Why AI can't run in this workspace, or None."""
    if settings.ai_unavailable_reason is not None:
        return settings.ai_unavailable_reason
    if row is None or not row.enabled:
        return AiDisabledError.code
    if row.disclosure_version != DISCLOSURE_VERSION:
        return DisclosureOutdatedError.code
    return None


def get_status(db: Session, access: WorkspaceAccess, settings: Settings) -> AiStatus:
    access.require(Permission.WORKSPACE_READ)
    row = _settings_row(db, access.organization.id)
    reason = availability(row, settings)
    configured = settings.ai_unavailable_reason is None
    return AiStatus(
        available=reason is None,
        unavailable_reason=reason,
        provider=settings.ai_provider,
        model=settings.ai_model if settings.ai_provider == "anthropic" and configured else None,
        enabled=bool(row and row.enabled),
        accepted_disclosure_version=row.disclosure_version if row else None,
        disclosure=disclosure_for(settings.ai_provider),
        monthly_token_budget=token_budget(row, settings),
        tokens_used=tokens_used(db, access.organization.id),
        can_manage=has_permission(access.role, Permission.AI_MANAGE),
    )


def update_settings(
    db: Session,
    access: WorkspaceAccess,
    settings: Settings,
    *,
    enabled: bool,
    disclosure_version: str | None,
    monthly_token_budget: int | None,
) -> AiStatus:
    """An owner turns AI on (after accepting the current disclosure) or off."""
    access.require(Permission.AI_MANAGE)
    organization_id = access.organization.id
    if enabled:
        if settings.ai_unavailable_reason is not None:
            raise _unavailable(settings.ai_unavailable_reason)
        if disclosure_version != DISCLOSURE_VERSION:
            raise DisclosureOutdatedError(
                "Accept the current disclosure (version "
                f"{DISCLOSURE_VERSION}) to enable AI explanations."
            )
    ceiling = settings.ai_monthly_token_budget
    if monthly_token_budget is not None and monthly_token_budget > ceiling:
        raise ValidationFailedError(
            f"The budget can be at most {ceiling:,} tokens a month.",
            field="monthly_token_budget",
            problems=["above_deployment_budget"],
        )
    row = _settings_row(db, organization_id)
    if row is None:
        # Two owners (or two clicks) may get here at once: the second waits and updates the row.
        db.execute(
            insert(AiSettings).values(organization_id=organization_id).on_conflict_do_nothing()
        )
        row = db.get_one(AiSettings, organization_id)
    was_enabled = row.enabled
    row.enabled = enabled
    row.monthly_token_budget = monthly_token_budget
    row.updated_at = datetime.now(UTC)
    if enabled:
        row.disclosure_version = DISCLOSURE_VERSION
        row.enabled_by = access.user_id
        row.enabled_at = datetime.now(UTC)
    db.flush()
    if enabled != was_enabled:
        record_event(
            db,
            organization_id=organization_id,
            actor_user_id=access.user_id,
            action="ai.enabled" if enabled else "ai.disabled",
            target_type="workspace",
            target_id=organization_id,
            details={
                "provider": settings.ai_provider,
                "disclosure_version": row.disclosure_version,
            },
        )
    return get_status(db, access, settings)


# ---------------------------------------------------------------- requesting an explanation


@dataclass(frozen=True, slots=True)
class ExplanationRequest:
    document: Document | None
    job: Job | None


def requested_model(settings: Settings) -> str:
    return "mock" if settings.ai_provider == "mock" else settings.ai_model


def stored_explanation(
    db: Session, snapshot: AnalysisSnapshot, file_id: uuid.UUID, model: str
) -> Document | None:
    return db.scalar(
        select(Document).where(
            Document.organization_id == snapshot.organization_id,
            Document.snapshot_id == snapshot.id,
            Document.kind == DocumentKind.AI_EXPLANATION.value,
            Document.subject_file_id == file_id,
            Document.prompt_version == PROMPT_VERSION,
            Document.model == model,
        )
    )


def request_explanation(
    db: Session,
    access: WorkspaceAccess,
    settings: Settings,
    snapshot_id: uuid.UUID,
    file_id: uuid.UUID,
) -> ExplanationRequest:
    access.require(Permission.PROJECTS_WRITE)
    organization_id = access.organization.id
    row = _settings_row(db, organization_id)
    reason = availability(row, settings)
    if reason == AiDisabledError.code:
        raise AiDisabledError
    if reason == DisclosureOutdatedError.code:
        raise DisclosureOutdatedError
    if reason is not None:
        raise _unavailable(reason)
    snapshot = queries.load_snapshot(db, access, snapshot_id)
    found = queries.load_file(db, snapshot, file_id)
    if found.analysis_status not in PARSED:
        raise NotExplainableError
    stored = stored_explanation(db, snapshot, found.id, requested_model(settings))
    if stored is not None:
        return ExplanationRequest(stored, None)
    key = {"snapshot_id": str(snapshot.id), "file_id": str(found.id)}
    job = active_job(db, organization_id, JobKind.AI_EXPLAIN, key)
    if job is not None:
        return ExplanationRequest(None, job)
    if tokens_used(db, organization_id) + settings.ai_max_output_tokens > token_budget(
        row, settings
    ):
        raise AiBudgetExhaustedError
    job = queue.enqueue(
        db,
        organization_id=organization_id,
        project_id=snapshot.project_id,
        kind=JobKind.AI_EXPLAIN,
        payload=key,
        max_attempts=AI_JOB_MAX_ATTEMPTS,
        created_by=access.user_id,
    )
    record_event(
        db,
        organization_id=organization_id,
        actor_user_id=access.user_id,
        action="ai.explanation_requested",
        target_type="file",
        target_id=found.id,
        project_id=snapshot.project_id,
        details={"snapshot_id": str(snapshot.id), "provider": settings.ai_provider},
    )
    return ExplanationRequest(None, job)


# ---------------------------------------------------------------- worker side


class ExplanationFailedError(Exception):
    """The job can't produce an explanation; ``transient`` failures may be retried."""

    def __init__(self, code: str, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.transient = transient


@dataclass(frozen=True, slots=True)
class Reservation:
    request_id: uuid.UUID
    input_tokens: int


def check_available(db: Session, organization_id: uuid.UUID, settings: Settings) -> None:
    """Re-checked when the job runs: an owner may have turned AI off since it was requested."""
    reason = availability(_settings_row(db, organization_id), settings)
    if reason is not None:
        raise ExplanationFailedError(reason, "AI explanations are no longer available here.")


def reserve(
    db: Session,
    snapshot: AnalysisSnapshot,
    settings: Settings,
    provider: ExplanationProvider,
    *,
    input_tokens: int,
    user_id: uuid.UUID | None,
    job_id: uuid.UUID,
) -> Reservation:
    """Hold the worst case against the budget, under a per-workspace lock. Commits."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"ai_budget:{snapshot.organization_id}"},
    )
    need = input_tokens + settings.ai_max_output_tokens
    budget = token_budget(_settings_row(db, snapshot.organization_id), settings)
    if tokens_used(db, snapshot.organization_id) + need > budget:
        raise ExplanationFailedError(
            AiBudgetExhaustedError.code, AiBudgetExhaustedError.default_message
        )
    request = AiRequest(
        organization_id=snapshot.organization_id,
        user_id=user_id,
        snapshot_id=snapshot.id,
        job_id=job_id,
        purpose=PURPOSE,
        model=provider.model,
        prompt_version=PROMPT_VERSION,
        reserved_tokens=need,
    )
    db.add(request)
    db.commit()
    return Reservation(request.id, input_tokens)


def settle(
    db: Session,
    reservation: Reservation,
    status: AiRequestStatus,
    *,
    result: ProviderResult | None = None,
    error_code: str | None = None,
    grounded: GroundedAnswer | None = None,
    latency_ms: int | None = None,
) -> None:
    """Record what the request actually used (in the caller's transaction)."""
    request = db.get(AiRequest, reservation.request_id)
    if request is None:  # pragma: no cover - the row was committed by reserve()
        return
    request.status = status.value
    request.error_code = error_code
    request.latency_ms = latency_ms
    request.finished_at = datetime.now(UTC)
    if result is not None:
        request.model = result.model[:100]
        request.input_tokens = result.usage.input_tokens
        request.output_tokens = result.usage.output_tokens
        request.cache_read_tokens = result.usage.cache_read_tokens
    else:  # nothing came back: count the input that was (or would have been) sent
        request.input_tokens = reservation.input_tokens
    if grounded is not None:
        request.claims_accepted = len(grounded.accepted)
        request.claims_rejected = len(grounded.rejected)


def call_provider(
    provider: ExplanationProvider,
    request: ProviderRequest,
    pack: EvidencePack,
    *,
    keep_alive: Any,
    interval: float,
) -> ProviderResult:
    """Run the provider call in a thread and keep the job's lease alive while it runs, so a long
    call can't be picked up by a second worker and sent twice."""
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-provider") as pool:
        future: Future[ProviderResult] = pool.submit(provider.explain, request, pack)
        while True:
            try:
                return future.result(timeout=interval)
            except TimeoutError:
                keep_alive()


def explanation_content(
    pack: EvidencePack, grounded: GroundedAnswer, result: ProviderResult, requested: str
) -> dict[str, Any]:
    cited: dict[str, Any] = {}
    claims: ClaimsBlock = {"type": "claims", "items": []}
    for claim in grounded.accepted:
        evidence: list[Citation] = []
        for item in claim.evidence:
            evidence.append(
                {
                    "id": item.id,
                    "kind": item.kind.value,
                    "label": item.label,
                    "location": location(item.path, item.line_start),
                }
            )
            cited[item.id] = item
        claims["items"].append({"text": claim.text, "evidence": evidence})
    notes = []
    if grounded.rejected:
        counts: dict[str, int] = {}
        for rejected in grounded.rejected:
            counts[rejected.reason] = counts.get(rejected.reason, 0) + 1
        detail = "; ".join(
            f"{n} {REASONS.get(reason, reason)}" for reason, n in sorted(counts.items())
        )
        notes.append(f"{len(grounded.rejected)} statement(s) were removed because they {detail}.")
    if pack.omitted:
        detail = ", ".join(f"{kind}: {n}" for kind, n in sorted(pack.omitted.items()))
        notes.append(f"Some evidence was left out to fit the size limits ({detail}).")
    if pack.redactions:
        notes.append(
            f"{pack.redactions} likely secret(s) were replaced in the code before it was sent."
        )
    notes.append(
        "Statements are checked for citations and names, not for whether they read their "
        "evidence correctly."
    )
    evidence_rows = [
        {
            "id": item.id,
            "kind": item.kind.value,
            "label": item.label,
            "location": location(item.path, item.line_start),
        }
        for item in sorted(cited.values(), key=lambda value: value.id)
    ]
    return {
        "schema": DOCUMENT_SCHEMA,
        "kind": DocumentKind.AI_EXPLANATION.value,
        "generator_version": EXPLANATION_GENERATOR,
        "prompt_version": PROMPT_VERSION,
        "title": f"AI explanation: {pack.subject_path}",
        "label": (
            f"AI-generated by {result.model}. Every statement cites indexed evidence; statements "
            "that didn't were removed. Check what matters against the code."
        ),
        "intro": [],
        "provenance": {
            "requested_model": requested,
            "answered_by": result.model,
            "subject": {"file_id": pack.subject_file_id, "path": pack.subject_path},
        },
        "sections": [
            {"id": "explanation", "title": "Explanation", "blocks": [claims]},
            {
                "id": "limitations",
                "title": "Limitations",
                "blocks": [
                    *(
                        [bullet_list([f"The model noted: {item}" for item in grounded.limitations])]
                        if grounded.limitations
                        else []
                    ),
                    bullet_list(notes),
                ],
            },
            {
                "id": "evidence",
                "title": "Evidence cited",
                "blocks": [
                    table(
                        "Indexed facts and code the statements rely on",
                        [
                            column("id", "ID"),
                            column("kind", "Kind"),
                            column("label", "What"),
                            column("location", "Where"),
                        ],
                        evidence_rows,
                    )
                ],
            },
        ],
    }


def store_explanation(
    db: Session,
    snapshot: AnalysisSnapshot,
    found: SnapshotFile,
    content: dict[str, Any],
    *,
    model: str,
    created_by: uuid.UUID | None,
) -> Document:
    document = Document(
        organization_id=snapshot.organization_id,
        project_id=snapshot.project_id,
        snapshot_id=snapshot.id,
        kind=DocumentKind.AI_EXPLANATION.value,
        title=f"AI explanation: {found.path}"[:300],
        subject_file_id=found.id,
        content=content,
        generator_version=EXPLANATION_GENERATOR,
        prompt_version=PROMPT_VERSION,
        model=model,
        created_by=created_by,
    )
    db.add(document)
    db.flush()
    return document


def elapsed_ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
