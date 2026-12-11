"""Server-side sessions (ADR-0009): opaque cookie token, SHA-256 at rest, idle and absolute
expiry, revocation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from codeatlas.core.config import Settings
from codeatlas.identity.models import User, UserSession
from codeatlas.identity.tokens import looks_like_token, new_token, token_digest

TOUCH_INTERVAL = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Authenticated:
    user: User
    session: UserSession


def utcnow() -> datetime:
    return datetime.now(UTC)


def start_session(
    db: Session, user: User, settings: Settings, *, user_agent: str | None
) -> tuple[str, UserSession]:
    """Create a session row and return the raw token for the cookie."""
    raw, digest = new_token()
    now = utcnow()
    session = UserSession(
        user_id=user.id,
        token_hash=digest,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=settings.session_absolute_timeout_days),
        user_agent=user_agent,
    )
    db.add(session)
    db.flush()
    return raw, session


def authenticate(db: Session, raw_token: str | None, settings: Settings) -> Authenticated | None:
    """Resolve a cookie value to an active session and an enabled user, or None."""
    if not looks_like_token(raw_token):
        return None
    now = utcnow()
    row = db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == token_digest(raw_token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            UserSession.last_seen_at > now - timedelta(hours=settings.session_idle_timeout_hours),
            User.disabled_at.is_(None),
        )
    ).one_or_none()
    if row is None:
        return None
    return Authenticated(user=row.User, session=row.UserSession)


def touch_session(engine: Engine, session: UserSession) -> None:
    """Extend the idle timeout, at most once a minute, outside the request's transaction."""
    now = utcnow()
    if now - session.last_seen_at < TOUCH_INTERVAL:
        return
    with engine.begin() as connection:
        connection.execute(
            update(UserSession)
            .where(UserSession.id == session.id, UserSession.revoked_at.is_(None))
            .values(last_seen_at=now)
        )


def revoke_session(db: Session, session_id: UUID) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def revoke_user_sessions(db: Session, user_id: UUID, *, keep: UUID | None = None) -> None:
    """Revoke every active session of a user, optionally keeping one (the current)."""
    statement = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    if keep is not None:
        statement = statement.where(UserSession.id != keep)
    db.execute(statement)


def active_sessions(db: Session, user_id: UUID, settings: Settings) -> list[UserSession]:
    now = utcnow()
    return list(
        db.scalars(
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
                UserSession.last_seen_at
                > now - timedelta(hours=settings.session_idle_timeout_hours),
            )
            .order_by(UserSession.last_seen_at.desc())
        )
    )
