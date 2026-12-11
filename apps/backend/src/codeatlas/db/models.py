"""Imports every model so ``Base.metadata`` is complete (migrations, schema checks)."""

from codeatlas.audit.models import AuditEvent
from codeatlas.db.base import Base
from codeatlas.identity.models import (
    EmailOutbox,
    EmailVerificationToken,
    PasswordResetToken,
    RateLimitBucket,
    SecurityEvent,
    User,
    UserSession,
)
from codeatlas.tenancy.models import Membership, Organization

__all__ = [
    "AuditEvent",
    "Base",
    "EmailOutbox",
    "EmailVerificationToken",
    "Membership",
    "Organization",
    "PasswordResetToken",
    "RateLimitBucket",
    "SecurityEvent",
    "User",
    "UserSession",
]
