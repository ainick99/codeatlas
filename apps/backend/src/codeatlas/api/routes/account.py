"""The signed-in user's profile, password and sessions."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from codeatlas.api.deps import AppSettings, Auth, DbSession, Identity, Meta
from codeatlas.api.errors import error_responses
from codeatlas.api.routes.auth import AcceptedOut, UserOut, clear_session_cookie
from codeatlas.identity import service

router = APIRouter(prefix="/api/v1/me", tags=["account"])


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(max_length=200)


class PasswordChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr = Field(max_length=1024)
    new_password: SecretStr = Field(max_length=1024)


class SessionInfoOut(BaseModel):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    user_agent: str | None
    current: bool


@router.get("", responses=error_responses(401))
def get_profile(auth: Auth) -> UserOut:
    return UserOut.of(auth.user)


@router.patch("", responses=error_responses(401, 403))
def update_profile(body: ProfileIn, auth: Auth, db: DbSession) -> UserOut:
    return UserOut.of(service.update_profile(db, auth, display_name=body.display_name))


@router.post("/password", status_code=204, responses=error_responses(401, 403, 429))
def change_password(
    body: PasswordChangeIn, auth: Auth, db: DbSession, identity: Identity, meta: Meta
) -> None:
    """Signs out every other session."""
    service.change_password(
        db,
        identity,
        auth,
        current_password=body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
        meta=meta,
    )


@router.post("/email/verification", status_code=202, responses=error_responses(401, 403, 429))
def resend_verification(auth: Auth, db: DbSession, identity: Identity, meta: Meta) -> AcceptedOut:
    service.request_verification_email(db, identity, auth, meta)
    return AcceptedOut(detail="If the address isn't verified yet, a new link is on its way.")


@router.get("/sessions", responses=error_responses(401))
def list_sessions(auth: Auth, db: DbSession, identity: Identity) -> list[SessionInfoOut]:
    return [
        SessionInfoOut(
            id=session.id,
            created_at=session.created_at,
            last_seen_at=session.last_seen_at,
            expires_at=session.expires_at,
            user_agent=session.user_agent,
            current=session.id == auth.session.id,
        )
        for session in service.list_sessions(db, identity, auth)
    ]


@router.delete("/sessions/{session_id}", status_code=204, responses=error_responses(401, 403, 404))
def revoke_session(
    session_id: UUID,
    auth: Auth,
    response: Response,
    db: DbSession,
    identity: Identity,
    settings: AppSettings,
    meta: Meta,
) -> None:
    if service.revoke_own_session(db, identity, auth, session_id, meta):
        clear_session_cookie(response, settings)
