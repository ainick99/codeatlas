"""Workspace invitations (ADR-0021): who may invite, what the email holds, and who can accept."""

import re
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from codeatlas.core.config import Settings
from codeatlas.db.bootstrap import libpq_url
from codeatlas.db.session import create_session_factory
from codeatlas.email.sender import InMemoryEmailSender
from codeatlas.identity.outbox import OutboxRun, process_email_outbox
from codeatlas.identity.tokens import token_digest

pytestmark = pytest.mark.db

LINK = re.compile(r"https://localhost/invite#token=([A-Za-z0-9_-]+)")
GUEST = "guest@example.test"

type Deliver = Callable[[], OutboxRun]


@pytest.fixture
def mail() -> InMemoryEmailSender:
    return InMemoryEmailSender()


@pytest.fixture
def deliver(database: Any, db_settings: Settings, mail: InMemoryEmailSender) -> Iterator[Deliver]:
    """Sends the outbox as the worker role."""
    engine = create_engine(database.worker_url, poolclass=NullPool)
    factory = create_session_factory(engine)
    yield lambda: process_email_outbox(factory, mail, db_settings)
    engine.dispose()


@pytest.fixture
def team(tenants: Any, admin_engine: Engine) -> Any:
    """The usual tenants, with confirmed addresses and no sign-up emails waiting."""
    execute(admin_engine, "UPDATE users SET email_verified_at = now()")
    execute(admin_engine, "DELETE FROM email_outbox")
    return tenants


def execute(engine: Engine, statement: str, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def scalars(engine: Engine, query: str) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(text(query)).scalars())


def url(team: Any) -> str:
    return f"/api/v1/orgs/{team.workspace_a}/invitations"


def invite(team: Any, client: Any, email: str = GUEST, role: str = "member") -> Any:
    return client.post(url(team), json={"email": email, "role": role})


def token_for(mail: InMemoryEmailSender, to: str = GUEST) -> str:
    for message in reversed(mail.messages):
        match = LINK.search(str(message.get_content()))
        if message["To"] == to and match:
            return match.group(1)
    raise AssertionError(f"no invitation email for {to}")


def accept(client: Any, token: str) -> Any:
    return client.post("/api/v1/invitations/accept", json={"token": token})


def test_inviting_previewing_and_joining(
    team: Any, make_client: Any, deliver: Deliver, mail: Any, admin_engine: Engine
) -> None:
    created = invite(team, team.dave, "  Guest@Example.test ", "viewer")
    assert created.status_code == 201, created.text
    assert created.json()["email"] == "Guest@Example.test"
    assert created.json()["invited_by"] == "Dave"
    assert deliver().sent == 1
    (message,) = mail.messages
    assert message["To"] == "Guest@Example.test"
    assert "Alice's workspace" not in message.get_content()  # the worker can't read the name
    token = token_for(mail, "Guest@Example.test")
    assert scalars(admin_engine, "SELECT token_hash FROM invitations") == [token_digest(token)]

    guest = make_client()
    guest.sign_up(GUEST)
    preview = guest.post("/api/v1/invitations/preview", json={"token": token})
    assert preview.status_code == 200, preview.text
    assert preview.json()["workspace_name"] == "Alice's workspace"
    assert (preview.json()["role"], preview.json()["invited_by"]) == ("viewer", "Dave")
    assert guest.get(f"/api/v1/orgs/{team.workspace_a}").status_code == 404  # not a member yet

    joined = accept(guest, token)
    assert joined.status_code == 200, joined.text
    assert (joined.json()["id"], joined.json()["role"]) == (str(team.workspace_a), "viewer")
    assert guest.get(f"/api/v1/orgs/{team.workspace_a}").status_code == 200
    assert (
        guest.post(f"/api/v1/orgs/{team.workspace_a}/projects", json={"name": "No"}).status_code
        == 403
    )
    assert accept(guest, token).status_code == 400  # single use
    assert team.dave.get(url(team)).json() == []
    actions = scalars(
        admin_engine,
        "SELECT action FROM audit_events WHERE action LIKE 'member.%' ORDER BY created_at, id",
    )
    assert actions == ["member.invited", "member.joined"]


def test_only_managers_invite_and_only_owners_invite_owners(team: Any) -> None:
    for client in (team.bob, team.carol):
        assert invite(team, client).status_code == 403
        assert client.get(url(team)).status_code == 403
    assert invite(team, team.dave, role="owner").status_code == 403
    owner_invitation = invite(team, team.alice, role="owner")
    assert owner_invitation.status_code == 201
    # An admin can neither replace nor revoke an owner's invitation.
    assert invite(team, team.dave, role="viewer").status_code == 403
    revoke = f"{url(team)}/{owner_invitation.json()['id']}"
    assert team.dave.delete(revoke).status_code == 403
    assert team.alice.delete(revoke).status_code == 204


def test_refused_invitations(team: Any, admin_engine: Engine) -> None:
    member = invite(team, team.alice, "BOB@example.test")
    assert (member.status_code, member.json()["code"]) == (409, "already_member")
    assert invite(team, team.alice, "not an address").status_code == 422
    assert invite(team, team.alice, role="superuser").status_code == 422
    execute(admin_engine, "UPDATE users SET email_verified_at = NULL")
    unverified = invite(team, team.alice)
    assert (unverified.status_code, unverified.json()["code"]) == (409, "email_not_verified")
    assert scalars(admin_engine, "SELECT id FROM invitations") == []


def test_only_the_invited_address_can_accept(team: Any, deliver: Deliver, mail: Any) -> None:
    invite(team, team.alice)
    deliver()
    token = token_for(mail)
    for action in ("preview", "accept"):
        refused = team.eve.post(f"/api/v1/invitations/{action}", json={"token": token})
        assert (refused.status_code, refused.json()["code"]) == (409, "invitation_email_mismatch")
        assert "guest" not in refused.text
        assert (
            team.eve.post(f"/api/v1/invitations/{action}", json={"token": "x" * 43}).status_code
            == 400
        )
    assert team.eve.get(f"/api/v1/orgs/{team.workspace_a}").status_code == 404


def test_expired_replaced_and_revoked_links_stop_working(
    team: Any, make_client: Any, deliver: Deliver, mail: Any, admin_engine: Engine
) -> None:
    guest = make_client()
    guest.sign_up(GUEST)
    execute(admin_engine, "DELETE FROM email_outbox")
    invite(team, team.alice)
    deliver()
    first = token_for(mail)

    renewed = invite(team, team.alice, role="viewer")  # sending again replaces the link
    assert accept(guest, first).status_code == 400
    deliver()
    second = token_for(mail)
    assert second != first
    assert [item["role"] for item in team.alice.get(url(team)).json()] == ["viewer"]

    execute(admin_engine, "UPDATE invitations SET expires_at = now() - interval '1 second'")
    assert accept(guest, second).status_code == 400
    execute(admin_engine, "UPDATE invitations SET expires_at = now() + interval '1 day'")
    assert team.alice.delete(f"{url(team)}/{renewed.json()['id']}").status_code == 204
    assert accept(guest, second).status_code == 400
    assert guest.get(f"/api/v1/orgs/{team.workspace_a}").status_code == 404


def test_an_invitation_dies_with_its_senders_right_to_invite(
    team: Any, make_client: Any, deliver: Deliver, mail: Any
) -> None:
    """A removed admin can't come back through an invitation sent to a second address."""
    invite(team, team.dave)
    deliver()
    guest = make_client()
    guest.sign_up(GUEST)
    dave = f"/api/v1/orgs/{team.workspace_a}/members/{team.user(team.dave)}"
    assert team.alice.patch(dave, json={"role": "member"}).status_code == 200
    assert accept(guest, token_for(mail)).status_code == 400
    assert team.alice.patch(dave, json={"role": "admin"}).status_code == 200
    assert team.alice.delete(dave).status_code == 204
    assert accept(guest, token_for(mail)).status_code == 400


def test_revoked_and_expired_invitations_are_never_emailed(
    team: Any, deliver: Deliver, mail: Any, admin_engine: Engine
) -> None:
    revoked = invite(team, team.alice).json()["id"]
    assert team.alice.delete(f"{url(team)}/{revoked}").status_code == 204
    invite(team, team.alice, "late@example.test")
    execute(admin_engine, "UPDATE invitations SET expires_at = now()")
    run = deliver()
    assert (run.sent, run.skipped) == (0, 1)
    assert mail.messages == []


def test_a_failed_send_is_retried_without_a_usable_token(
    team: Any, deliver: Deliver, mail: Any, admin_engine: Engine
) -> None:
    invite(team, team.alice)
    mail.fail_with = OSError("down")
    assert deliver().retried == 1
    assert scalars(admin_engine, "SELECT token_hash FROM invitations") == [None]


def test_invitations_are_rate_limited_per_address(team: Any) -> None:
    statuses = [invite(team, team.alice).status_code for _ in range(6)]
    assert statuses == [201] * 5 + [429]


def test_the_token_context_shows_one_row_and_changes_none(
    team: Any, deliver: Deliver, mail: Any, database: Any
) -> None:
    invite(team, team.alice)
    invite(team, team.alice, "other@example.test")
    deliver()
    digest = token_digest(token_for(mail)).hex()
    with psycopg.connect(libpq_url(database.app_url)) as conn:
        conn.execute("SELECT set_config('app.invitation_token_hash', %s, true)", (digest,))
        assert conn.execute("SELECT email FROM invitations").fetchall() == [(GUEST,)]
        assert conn.execute("UPDATE invitations SET role = 'owner'").rowcount == 0
        assert conn.execute("DELETE FROM invitations").rowcount == 0
        assert conn.execute("SELECT count(*) FROM memberships").fetchone() == (0,)


def test_accepting_needs_a_signed_in_user(make_client: Any) -> None:
    assert accept(make_client(), str(uuid.uuid4())).status_code == 401
