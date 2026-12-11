"""Security events (sign-ins, resets, password changes) and request metadata."""

import ipaddress
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session

from codeatlas.identity.models import SecurityEvent


@dataclass(frozen=True, slots=True)
class RequestMeta:
    ip_address: str | None = None
    user_agent: str | None = None
    request_id: str | None = None

    @classmethod
    def build(
        cls, *, ip: str | None, user_agent: str | None, request_id: str | None
    ) -> RequestMeta:
        return cls(
            ip_address=_clean_ip(ip),
            user_agent=user_agent[:256] if user_agent else None,
            request_id=request_id[:64] if request_id else None,
        )


def _clean_ip(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _values(event_type: str, user_id: UUID | None, meta: RequestMeta) -> dict[str, object]:
    return {
        "event_type": event_type,
        "user_id": user_id,
        "ip_address": meta.ip_address,
        "user_agent": meta.user_agent,
        "request_id": meta.request_id,
    }


def add_security_event(
    session: Session, event_type: str, user_id: UUID | None, meta: RequestMeta
) -> None:
    """Record an event in the caller's transaction (it commits or rolls back with the change)."""
    session.add(SecurityEvent(**_values(event_type, user_id, meta)))


class SecurityEventRecorder:
    """Records events in their own transaction, so failures are kept even if the request fails."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, event_type: str, user_id: UUID | None, meta: RequestMeta) -> None:
        with self._engine.begin() as connection:
            connection.execute(insert(SecurityEvent).values(**_values(event_type, user_id, meta)))
