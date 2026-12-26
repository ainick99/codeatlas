"""Email outbox: requests enqueue a row; the worker creates the token and sends the message.

Raw tokens therefore exist only in the worker's memory and in the email
(never in the database), and API response times don't depend on SMTP (threat model T-AUTH-5).
Each row is claimed with FOR UPDATE SKIP LOCKED. Token creation and sending happen inside a
savepoint, so a failed send leaves no usable token behind while the retry bookkeeping commits.
"""

from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from codeatlas.core.clock import utcnow
from codeatlas.core.config import Settings
from codeatlas.db.session import RlsContext, set_rls_context
from codeatlas.email.sender import DELIVERY_ERRORS, EmailSender
from codeatlas.identity.models import (
    EmailKind,
    EmailOutbox,
    EmailStatus,
    EmailVerificationToken,
    PasswordResetToken,
    User,
)
from codeatlas.identity.tokens import new_token
from codeatlas.tenancy.models import Invitation

RETRY_BACKOFF_SECONDS = (30, 120, 480, 1800)


def enqueue_email(db: Session, user_id: UUID, kind: EmailKind) -> None:
    db.add(EmailOutbox(user_id=user_id, kind=kind.value))


@dataclass(frozen=True, slots=True)
class OutboxRun:
    sent: int = 0
    skipped: int = 0
    retried: int = 0
    failed: int = 0

    @property
    def processed(self) -> int:
        return self.sent + self.skipped + self.retried + self.failed


def _link(settings: Settings, path: str, token: str) -> str:
    # The token sits in the URL fragment, which browsers never send to servers or in Referer.
    return f"{str(settings.public_base_url).rstrip('/')}/{path}#token={token}"


def _password_reset_message(db: Session, user: User, settings: Settings) -> EmailMessage:
    now = utcnow()
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw, digest = new_token()
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=digest,
            expires_at=now + timedelta(minutes=settings.password_reset_ttl_minutes),
        )
    )
    db.flush()
    message = EmailMessage()
    message["Subject"] = "Reset your CodeAtlas password"
    message.set_content(
        f"Hi {user.display_name},\n\n"
        "Someone asked to reset the password for your CodeAtlas account. To choose a new "
        f"password, open this link within {settings.password_reset_ttl_minutes} minutes:\n\n"
        f"{_link(settings, 'reset-password', raw)}\n\n"
        "If you didn't ask for this, ignore this email; your password stays the same.\n"
    )
    return message


def _verification_message(db: Session, user: User, settings: Settings) -> EmailMessage:
    now = utcnow()
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw, digest = new_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            email_normalized=user.email_normalized,
            token_hash=digest,
            expires_at=now + timedelta(hours=settings.email_verification_ttl_hours),
        )
    )
    db.flush()
    message = EmailMessage()
    message["Subject"] = "Confirm your email address for CodeAtlas"
    message.set_content(
        f"Hi {user.display_name},\n\n"
        "Confirm the email address for your CodeAtlas account by opening this link within "
        f"{settings.email_verification_ttl_hours} hours:\n\n"
        f"{_link(settings, 'verify-email', raw)}\n\n"
        "If you didn't create an account, ignore this email.\n"
    )
    return message


def _open_invitation(db: Session, item: EmailOutbox) -> Invitation | None:
    """The invitation to send, read inside its own workspace's row-level security context."""
    set_rls_context(db, RlsContext(org_id=item.invitation_workspace_id))
    return db.scalar(
        select(Invitation).where(
            Invitation.id == item.invitation_id, Invitation.expires_at > utcnow()
        )
    )


def _invitation_message(
    db: Session, inviter: User, invitation: Invitation, settings: Settings
) -> EmailMessage:
    raw, invitation.token_hash = new_token()
    db.flush()
    message = EmailMessage()
    message["Subject"] = "You're invited to a CodeAtlas workspace"
    # The worker can't read workspace names (it never needs to know who belongs where); the
    # page behind the link shows the name.
    message.set_content(
        f"Hi,\n\n{inviter.display_name} ({inviter.email}) invited you to a CodeAtlas workspace as "
        f"{'an' if invitation.role in ('owner', 'admin') else 'a'} {invitation.role}. To see the "
        "invitation and accept it, open this link and sign in, or create an account, with this "
        "email address:\n\n"
        f"{_link(settings, 'invite', raw)}\n\n"
        f"The link works until {invitation.expires_at:%d %B %Y}. If you don't know the sender, "
        "ignore this email.\n"
    )
    return message


def _process_one(
    session_factory: sessionmaker[Session], sender: EmailSender, settings: Settings
) -> str | None:
    with session_factory() as db, db.begin():
        item = db.scalars(
            select(EmailOutbox)
            .where(EmailOutbox.status == EmailStatus.PENDING, EmailOutbox.run_after <= utcnow())
            .order_by(EmailOutbox.run_after, EmailOutbox.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if item is None:
            return None
        user = db.get(User, item.user_id)
        if (
            user is None
            or user.disabled_at is not None
            or (item.kind == EmailKind.EMAIL_VERIFICATION and user.email_verified_at is not None)
        ):
            item.status = EmailStatus.SKIPPED
            return "skipped"
        invitation = None
        if item.kind == EmailKind.WORKSPACE_INVITATION:
            invitation = _open_invitation(db, item)
            if invitation is None:
                item.status = EmailStatus.SKIPPED
                return "skipped"
        item.attempts += 1
        try:
            with db.begin_nested():
                if invitation is not None:
                    message = _invitation_message(db, user, invitation, settings)
                elif item.kind == EmailKind.PASSWORD_RESET:
                    message = _password_reset_message(db, user, settings)
                else:
                    message = _verification_message(db, user, settings)
                message["From"] = settings.smtp_from
                message["To"] = user.email if invitation is None else invitation.email
                sender.send(message)
        except DELIVERY_ERRORS as exc:
            item.last_error_code = type(exc).__name__[:64]
            if item.attempts >= settings.email_max_attempts:
                item.status = EmailStatus.FAILED
                return "failed"
            delay = RETRY_BACKOFF_SECONDS[min(item.attempts, len(RETRY_BACKOFF_SECONDS)) - 1]
            item.run_after = utcnow() + timedelta(seconds=delay)
            return "retried"
        item.status = EmailStatus.SENT
        item.sent_at = utcnow()
        item.last_error_code = None
        return "sent"


def process_email_outbox(
    session_factory: sessionmaker[Session],
    sender: EmailSender,
    settings: Settings,
    *,
    limit: int = 20,
) -> OutboxRun:
    """Send up to ``limit`` due emails, one transaction each."""
    counts = {"sent": 0, "skipped": 0, "retried": 0, "failed": 0}
    for _ in range(limit):
        outcome = _process_one(session_factory, sender, settings)
        if outcome is None:
            break
        counts[outcome] += 1
    return OutboxRun(**counts)
