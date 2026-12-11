"""Sign-up, sign-in, sign-out, session, password reset and email verification."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from codeatlas.api.deps import AppSettings, Auth, DbSession, Identity, Meta, SameOrigin
from codeatlas.api.errors import error_responses
from codeatlas.core.config import Settings
from codeatlas.identity import service
from codeatlas.identity.models import User
from codeatlas.identity.tokens import csrf_token

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    email_verified: bool
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> UserOut:
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            email_verified=user.email_verified_at is not None,
            created_at=user.created_at,
        )


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str = Field(description="Send back in the X-CSRF-Token header on unsafe requests.")
    expires_at: datetime


class AcceptedOut(BaseModel):
    status: Literal["accepted"] = "accepted"
    detail: str


class SignUpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)
    display_name: str = Field(max_length=200)
    password: SecretStr = Field(max_length=1024)


class SignInIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)
    password: SecretStr = Field(max_length=1024)


class PasswordForgotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)


class PasswordResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)
    new_password: SecretStr = Field(max_length=1024)


class EmailVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)


def session_out(
    settings: Settings, user: User, session_id: UUID, expires_at: datetime
) -> SessionOut:
    return SessionOut(
        user=UserOut.of(user),
        csrf_token=csrf_token(settings.csrf_secret.get_secret_value(), session_id),
        expires_at=expires_at,
    )


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_absolute_timeout_days * 24 * 60 * 60,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


@router.post(
    "/signup", status_code=201, dependencies=[SameOrigin], responses=error_responses(403, 409, 429)
)
def sign_up(
    body: SignUpIn, response: Response, db: DbSession, identity: Identity, meta: Meta
) -> SessionOut:
    """Create an account and a personal workspace, and sign in."""
    signed_in, _ = service.sign_up(
        db,
        identity,
        email=body.email,
        display_name=body.display_name,
        password=body.password.get_secret_value(),
        meta=meta,
    )
    set_session_cookie(response, identity.settings, signed_in.token)
    return session_out(
        identity.settings, signed_in.user, signed_in.session.id, signed_in.session.expires_at
    )


@router.post("/login", dependencies=[SameOrigin], responses=error_responses(401, 403, 429))
def sign_in(
    body: SignInIn, response: Response, db: DbSession, identity: Identity, meta: Meta
) -> SessionOut:
    signed_in = service.sign_in(
        db, identity, email=body.email, password=body.password.get_secret_value(), meta=meta
    )
    set_session_cookie(response, identity.settings, signed_in.token)
    return session_out(
        identity.settings, signed_in.user, signed_in.session.id, signed_in.session.expires_at
    )


@router.post("/logout", status_code=204, responses=error_responses(401, 403))
def sign_out(
    auth: Auth, response: Response, db: DbSession, settings: AppSettings, meta: Meta
) -> None:
    service.sign_out(db, auth, meta)
    clear_session_cookie(response, settings)


@router.get("/session", responses=error_responses(401))
def current_session(auth: Auth, settings: AppSettings) -> SessionOut:
    """The signed-in user and the CSRF token for this session; 401 when signed out."""
    return session_out(settings, auth.user, auth.session.id, auth.session.expires_at)


@router.post(
    "/password/forgot",
    status_code=202,
    dependencies=[SameOrigin],
    responses=error_responses(403, 429),
)
def forgot_password(
    body: PasswordForgotIn, db: DbSession, identity: Identity, meta: Meta
) -> AcceptedOut:
    """Always the same answer, whether or not the address has an account."""
    service.request_password_reset(db, identity, email=body.email, meta=meta)
    return AcceptedOut(
        detail="If an account exists for this address, we've sent a link to reset the password."
    )


@router.post(
    "/password/reset",
    status_code=204,
    dependencies=[SameOrigin],
    responses=error_responses(400, 403, 429),
)
def reset_password(body: PasswordResetIn, db: DbSession, identity: Identity, meta: Meta) -> None:
    service.reset_password(
        db, identity, token=body.token, new_password=body.new_password.get_secret_value(), meta=meta
    )


@router.post(
    "/email/verify",
    status_code=204,
    dependencies=[SameOrigin],
    responses=error_responses(400, 403, 429),
)
def verify_email(body: EmailVerifyIn, db: DbSession, identity: Identity, meta: Meta) -> None:
    service.verify_email(db, identity, token=body.token, meta=meta)
