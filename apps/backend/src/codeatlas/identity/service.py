"""Account flows: sign-up, sign-in, sign-out, password change and reset, email verification.

Every function receives an open session and commits its own unit of work. Failures that must be
remembered even when the request fails (rate-limit hits, failed sign-ins) are written by the
SecurityEventRecorder in a separate transaction.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from codeatlas.core.clock import utcnow
from codeatlas.core.config import Settings
from codeatlas.core.errors import (
    EmailTakenError,
    IncorrectPasswordError,
    InvalidCredentialsError,
    InvalidTokenError,
    NotFoundError,
    RateLimitedError,
    SignInLockedError,
    ValidationFailedError,
    WeakPasswordError,
)
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.identity.breach import BreachChecker
from codeatlas.identity.events import RequestMeta, SecurityEventRecorder, add_security_event
from codeatlas.identity.models import (
    EmailKind,
    EmailVerificationToken,
    PasswordResetToken,
    User,
    UserSession,
)
from codeatlas.identity.outbox import enqueue_email
from codeatlas.identity.passwords import (
    PROBLEM_MESSAGES,
    PasswordHasher,
    PasswordProblem,
    normalize_password,
    password_problems,
)
from codeatlas.identity.rate_limit import HOUR_SECONDS, LOGIN_WINDOW_SECONDS, RateLimiter
from codeatlas.identity.sessions import (
    Authenticated,
    active_sessions,
    revoke_session,
    revoke_user_sessions,
    start_session,
)
from codeatlas.identity.tokens import looks_like_token, token_digest
from codeatlas.identity.validation import clean_display_name, normalize_email
from codeatlas.tenancy.models import Organization
from codeatlas.tenancy.service import create_workspace


@dataclass(frozen=True, slots=True)
class IdentityDeps:
    settings: Settings
    hasher: PasswordHasher
    rate_limiter: RateLimiter
    events: SecurityEventRecorder
    breach_checker: BreachChecker | None = None  # ADR-0017; None when the check is off


@dataclass(frozen=True, slots=True)
class SignedIn:
    user: User
    session: UserSession
    token: str  # raw cookie value; never stored


def _enforce_limit(
    deps: IdentityDeps,
    purpose: str,
    identifier: str | None,
    limit: int,
    window_seconds: int,
    meta: RequestMeta,
    user_id: UUID | None = None,
) -> None:
    if not identifier:
        return
    decision = deps.rate_limiter.hit(
        purpose, identifier, limit=limit, window_seconds=window_seconds
    )
    if not decision.allowed:
        deps.events.record(f"rate_limited:{purpose}"[:64], user_id, meta)
        raise RateLimitedError(decision.retry_after_seconds)


def _enforce_failure_delay(
    deps: IdentityDeps, email_normalized: str, meta: RequestMeta, user_id: UUID | None = None
) -> None:
    """Progressive delays after consecutive failed sign-ins (ADR-0009)."""
    delay = deps.rate_limiter.sign_in_delay(email_normalized)
    if delay.locked:
        deps.events.record("sign_in_locked", user_id, meta)
        raise SignInLockedError
    if delay.retry_after_seconds > 0:
        deps.events.record("rate_limited:sign_in_delay", user_id, meta)
        raise RateLimitedError(delay.retry_after_seconds)


def _check_password(
    password: str, *, email: str, display_name: str, field: str = "password"
) -> None:
    problems = password_problems(password, email=email, display_name=display_name)
    if problems:
        raise WeakPasswordError(
            " ".join(PROBLEM_MESSAGES[problem] for problem in problems),
            field=field,
            problems=[problem.value for problem in problems],
        )


def _check_breach(
    deps: IdentityDeps,
    password: str,
    meta: RequestMeta,
    *,
    field: str,
    user_id: UUID | None = None,
) -> None:
    """Reject passwords from known breaches (ADR-0017); fails open when the service is down."""
    if deps.breach_checker is None:
        return
    breached = deps.breach_checker.is_breached(normalize_password(password))
    if breached is None:
        deps.events.record("password_breach_check_unavailable", user_id, meta)
    elif breached:
        raise WeakPasswordError(
            PROBLEM_MESSAGES[PasswordProblem.BREACHED],
            field=field,
            problems=[PasswordProblem.BREACHED.value],
        )


def sign_up(
    db: Session,
    deps: IdentityDeps,
    *,
    email: str,
    display_name: str,
    password: str,
    meta: RequestMeta,
) -> tuple[SignedIn, Organization]:
    """Create an account with a personal workspace, and sign it in."""
    settings = deps.settings
    _enforce_limit(
        deps, "signup:ip", meta.ip_address, settings.rate_limit_signup_per_ip, HOUR_SECONDS, meta
    )
    normalized = normalize_email(email)
    name = clean_display_name(display_name)
    _check_password(password, email=normalized, display_name=name)
    if db.scalar(select(User.id).where(User.email_normalized == normalized)) is not None:
        raise EmailTakenError
    _check_breach(deps, password, meta, field="password")
    user = User(
        email=email.strip(),
        email_normalized=normalized,
        display_name=name,
        password_hash=deps.hasher.hash(password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # a concurrent sign-up with the same address won
        db.rollback()
        raise EmailTakenError from exc
    set_rls_context(db, RlsContext(user_id=user.id))
    workspace = create_workspace(db, owner=user, name=f"{name[:88]}'s workspace")
    token, session = start_session(db, user, settings, user_agent=meta.user_agent)
    enqueue_email(db, user.id, EmailKind.EMAIL_VERIFICATION)
    add_security_event(db, "signup", user.id, meta)
    db.commit()
    return SignedIn(user=user, session=session, token=token), workspace


def sign_in(
    db: Session, deps: IdentityDeps, *, email: str, password: str, meta: RequestMeta
) -> SignedIn:
    settings = deps.settings
    _enforce_limit(
        deps,
        "login:ip",
        meta.ip_address,
        settings.rate_limit_login_per_ip,
        LOGIN_WINDOW_SECONDS,
        meta,
    )
    try:
        normalized: str | None = normalize_email(email)
    except ValidationFailedError:
        normalized = None
    _enforce_limit(
        deps,
        "login:account",
        normalized,
        settings.rate_limit_login_per_account,
        LOGIN_WINDOW_SECONDS,
        meta,
    )

    if normalized is None:
        deps.hasher.burn_time(password)
        deps.events.record("login_failed", None, meta)
        raise InvalidCredentialsError
    # Delays and the lock depend on the address only, so unknown addresses behave the same.
    _enforce_failure_delay(deps, normalized, meta)

    user = db.scalar(select(User).where(User.email_normalized == normalized))
    if user is None or user.disabled_at is not None:
        deps.hasher.burn_time(password)
        deps.rate_limiter.record_sign_in_failure(normalized)
        deps.events.record("login_failed", user.id if user else None, meta)
        raise InvalidCredentialsError
    if not deps.hasher.verify(user.password_hash, password):
        deps.rate_limiter.record_sign_in_failure(normalized)
        deps.events.record("login_failed", user.id, meta)
        raise InvalidCredentialsError
    deps.rate_limiter.clear_sign_in_failures(normalized)

    if deps.hasher.needs_rehash(user.password_hash):
        user.password_hash = deps.hasher.hash(password)
    user.last_login_at = utcnow()
    token, session = start_session(db, user, settings, user_agent=meta.user_agent)
    add_security_event(db, "login_succeeded", user.id, meta)
    db.commit()
    return SignedIn(user=user, session=session, token=token)


def sign_out(db: Session, auth: Authenticated, meta: RequestMeta) -> None:
    revoke_session(db, auth.session.id)
    add_security_event(db, "logout", auth.user.id, meta)
    db.commit()


def change_password(
    db: Session,
    deps: IdentityDeps,
    auth: Authenticated,
    *,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
) -> None:
    """Requires the current password; signs out every other session."""
    user = auth.user
    _enforce_limit(
        deps,
        "password_change:user",
        str(user.id),
        deps.settings.rate_limit_login_per_account,
        LOGIN_WINDOW_SECONDS,
        meta,
        user.id,
    )
    # Re-entering the password is an authentication attempt too: same delays and lock.
    _enforce_failure_delay(deps, user.email_normalized, meta, user.id)
    if not deps.hasher.verify(user.password_hash, current_password):
        deps.rate_limiter.record_sign_in_failure(user.email_normalized)
        deps.events.record("password_change_failed", user.id, meta)
        raise IncorrectPasswordError
    deps.rate_limiter.clear_sign_in_failures(user.email_normalized)
    _check_password(
        new_password,
        email=user.email_normalized,
        display_name=user.display_name,
        field="new_password",
    )
    _check_breach(deps, new_password, meta, field="new_password", user_id=user.id)
    user.password_hash = deps.hasher.hash(new_password)
    user.password_changed_at = utcnow()
    revoke_user_sessions(db, user.id, keep=auth.session.id)
    add_security_event(db, "password_changed", user.id, meta)
    db.commit()


def request_password_reset(
    db: Session, deps: IdentityDeps, *, email: str, meta: RequestMeta
) -> None:
    """Same outcome for known and unknown addresses; the email is sent by the worker."""
    settings = deps.settings
    _enforce_limit(
        deps,
        "recovery:ip",
        meta.ip_address,
        settings.rate_limit_recovery_per_ip,
        HOUR_SECONDS,
        meta,
    )
    try:
        normalized: str | None = normalize_email(email)
    except ValidationFailedError:
        normalized = None
    _enforce_limit(
        deps,
        "recovery:account",
        normalized,
        settings.rate_limit_recovery_per_account,
        HOUR_SECONDS,
        meta,
    )
    user = (
        db.scalar(select(User).where(User.email_normalized == normalized)) if normalized else None
    )
    if user is None or user.disabled_at is not None:
        deps.events.record("password_reset_requested_unknown", None, meta)
        return
    enqueue_email(db, user.id, EmailKind.PASSWORD_RESET)
    add_security_event(db, "password_reset_requested", user.id, meta)
    db.commit()


def reset_password(
    db: Session, deps: IdentityDeps, *, token: str, new_password: str, meta: RequestMeta
) -> None:
    """Single-use token; on success every session of the user is revoked."""
    _enforce_limit(
        deps,
        "token:ip",
        meta.ip_address,
        deps.settings.rate_limit_token_redemptions_per_ip,
        HOUR_SECONDS,
        meta,
    )
    if not looks_like_token(token):
        raise InvalidTokenError
    record = db.scalars(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_digest(token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > utcnow(),
        )
        .with_for_update()
    ).first()
    user = db.get(User, record.user_id) if record else None
    if record is None or user is None or user.disabled_at is not None:
        deps.events.record("password_reset_invalid_token", None, meta)
        raise InvalidTokenError
    _check_password(
        new_password,
        email=user.email_normalized,
        display_name=user.display_name,
        field="new_password",
    )
    _check_breach(deps, new_password, meta, field="new_password", user_id=user.id)
    record.used_at = utcnow()
    user.password_hash = deps.hasher.hash(new_password)
    user.password_changed_at = utcnow()
    revoke_user_sessions(db, user.id)
    add_security_event(db, "password_reset_completed", user.id, meta)
    db.commit()
    # Proving control of the mailbox lifts the delays and the lock on sign-in.
    deps.rate_limiter.clear_sign_in_failures(user.email_normalized)


def verify_email(db: Session, deps: IdentityDeps, *, token: str, meta: RequestMeta) -> None:
    _enforce_limit(
        deps,
        "token:ip",
        meta.ip_address,
        deps.settings.rate_limit_token_redemptions_per_ip,
        HOUR_SECONDS,
        meta,
    )
    if not looks_like_token(token):
        raise InvalidTokenError
    record = db.scalars(
        select(EmailVerificationToken)
        .where(
            EmailVerificationToken.token_hash == token_digest(token),
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > utcnow(),
        )
        .with_for_update()
    ).first()
    user = db.get(User, record.user_id) if record else None
    if record is None or user is None or record.email_normalized != user.email_normalized:
        raise InvalidTokenError
    record.used_at = utcnow()
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    add_security_event(db, "email_verified", user.id, meta)
    db.commit()


def request_verification_email(
    db: Session, deps: IdentityDeps, auth: Authenticated, meta: RequestMeta
) -> None:
    user = auth.user
    _enforce_limit(
        deps,
        "verification:user",
        str(user.id),
        deps.settings.rate_limit_recovery_per_account,
        HOUR_SECONDS,
        meta,
        user.id,
    )
    if user.email_verified_at is None:
        enqueue_email(db, user.id, EmailKind.EMAIL_VERIFICATION)
        db.commit()


def update_profile(db: Session, auth: Authenticated, *, display_name: str) -> User:
    auth.user.display_name = clean_display_name(display_name)
    db.commit()
    return auth.user


def list_sessions(db: Session, deps: IdentityDeps, auth: Authenticated) -> list[UserSession]:
    return active_sessions(db, auth.user.id, deps.settings)


def revoke_own_session(
    db: Session, deps: IdentityDeps, auth: Authenticated, session_id: UUID, meta: RequestMeta
) -> bool:
    """Revoke one of the caller's sessions. Returns True if it was the current one."""
    owned = {session.id for session in active_sessions(db, auth.user.id, deps.settings)}
    if session_id not in owned:
        raise NotFoundError("Session not found.")
    db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.user_id == auth.user.id)
        .values(revoked_at=utcnow())
    )
    add_security_event(db, "session_revoked", auth.user.id, meta)
    db.commit()
    return session_id == auth.session.id
