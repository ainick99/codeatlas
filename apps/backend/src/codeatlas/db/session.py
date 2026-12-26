"""Sessions and the row-level security context (ADR-0008).

Every transaction carries ``app.user_id`` and ``app.org_id`` as transaction-local settings
(``set_config(..., true)``), which the RLS policies read. The context is stored on the session
and re-applied whenever the session begins a transaction, so a commit in the middle of a request
can't silently drop it. Without a context, policies see no workspace rows at all.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

_CONTEXT_KEY = "codeatlas.rls_context"
_SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :user_id, true), set_config('app.org_id', :org_id, true),"
    " set_config('app.github_installation_id', :github_installation_id, true),"
    " set_config('app.invitation_token_hash', :invitation_token_hash, true)"
)


@dataclass(frozen=True, slots=True)
class RlsContext:
    user_id: UUID | None = None
    org_id: UUID | None = None
    # Only while the worker handles a verified GitHub webhook: lets it find the workspaces linked to
    # that installation (migration 0006), and nothing else across workspaces.
    github_installation_id: int | None = None
    # Only while someone opens an invitation: shows the API the one row with this token hash
    # (migration 0007), before the person is a member of its workspace.
    invitation_token_hash: bytes | None = None


def _apply(connection: Connection, context: RlsContext) -> None:
    connection.execute(
        _SET_CONTEXT,
        {
            "user_id": str(context.user_id) if context.user_id else "",
            "org_id": str(context.org_id) if context.org_id else "",
            "github_installation_id": (
                str(context.github_installation_id) if context.github_installation_id else ""
            ),
            "invitation_token_hash": (
                context.invitation_token_hash.hex() if context.invitation_token_hash else ""
            ),
        },
    )


@event.listens_for(Session, "after_begin")
def _apply_context_on_begin(
    session: Session, _transaction: SessionTransaction, connection: Connection
) -> None:
    context = session.info.get(_CONTEXT_KEY)
    if isinstance(context, RlsContext):
        _apply(connection, context)


def set_rls_context(session: Session, context: RlsContext) -> None:
    """Scope the session to a user and optionally a workspace, now and for later transactions."""
    session.info[_CONTEXT_KEY] = context
    if session.in_transaction():
        _apply(session.connection(), context)


def get_rls_context(session: Session) -> RlsContext:
    context = session.info.get(_CONTEXT_KEY)
    return context if isinstance(context, RlsContext) else RlsContext()


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
