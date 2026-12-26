"""Imports every model so ``Base.metadata`` is complete (migrations, schema checks)."""

from codeatlas.ai.models import AiRequest, AiSettings
from codeatlas.audit.models import AuditEvent
from codeatlas.db.base import Base
from codeatlas.documents.models import Document
from codeatlas.github.models import (
    GitHubConnection,
    GitHubInstallation,
    GitHubLinkState,
    GitHubPullRequest,
    GitHubWebhookDelivery,
)
from codeatlas.identity.models import (
    EmailOutbox,
    EmailVerificationToken,
    PasswordResetToken,
    RateLimitBucket,
    SecurityEvent,
    SignInFailure,
    User,
    UserSession,
)
from codeatlas.ingestion.models import SourceUpload
from codeatlas.jobs.models import Job
from codeatlas.projects.models import Project
from codeatlas.snapshots.models import (
    AnalysisSnapshot,
    Blob,
    DependencyEdge,
    Diagnostic,
    SnapshotDirectory,
    SnapshotFile,
    Symbol,
    SymbolReference,
)
from codeatlas.tenancy.models import Invitation, Membership, Organization

__all__ = [
    "AiRequest",
    "AiSettings",
    "AnalysisSnapshot",
    "AuditEvent",
    "Base",
    "Blob",
    "DependencyEdge",
    "Diagnostic",
    "Document",
    "EmailOutbox",
    "EmailVerificationToken",
    "GitHubConnection",
    "GitHubInstallation",
    "GitHubLinkState",
    "GitHubPullRequest",
    "GitHubWebhookDelivery",
    "Invitation",
    "Job",
    "Membership",
    "Organization",
    "PasswordResetToken",
    "Project",
    "RateLimitBucket",
    "SecurityEvent",
    "SignInFailure",
    "SnapshotDirectory",
    "SnapshotFile",
    "SourceUpload",
    "Symbol",
    "SymbolReference",
    "User",
    "UserSession",
]
