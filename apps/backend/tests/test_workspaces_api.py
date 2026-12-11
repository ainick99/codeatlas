"""Workspaces, members and the role matrix, enforced by the API (PRD FR-ORG-*, AC-3)."""

from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db

ORGS = "/api/v1/orgs"


def audit_actions(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text("SELECT action FROM audit_events ORDER BY created_at, id")
            ).scalars()
        )


def test_create_list_get_and_rename(make_client: Any, admin_engine: Engine) -> None:
    client = make_client()
    client.sign_up("creator@example.test", display_name="Creator")

    created = client.post(ORGS, json={"name": "  Acme   Platform "})
    workspace = created.json()

    assert created.status_code == 201
    assert workspace["name"] == "Acme Platform"
    assert workspace["role"] == "owner"
    assert workspace["slug"].startswith("acme-platform-")
    assert {w["name"] for w in client.get(ORGS).json()} == {"Acme Platform", "Creator's workspace"}

    renamed = client.patch(f"{ORGS}/{workspace['id']}", json={"name": "Acme"})

    assert renamed.status_code == 200
    assert client.get(f"{ORGS}/{workspace['id']}").json()["name"] == "Acme"
    assert audit_actions(admin_engine)[-1] == "workspace.renamed"


def test_lists_show_only_the_callers_workspaces(tenants: Any) -> None:
    def names(client: Any) -> set[str]:
        return {w["name"] for w in client.get(ORGS).json()}

    assert names(tenants.alice) == {"Alice's workspace"}
    assert names(tenants.bob) == {"Bob's workspace", "Alice's workspace"}
    assert names(tenants.eve) == {"Eve's workspace"}


def test_every_role_can_read_the_workspace_and_its_members(tenants: Any) -> None:
    for client in (tenants.alice, tenants.dave, tenants.bob, tenants.carol):
        assert client.get(f"{ORGS}/{tenants.workspace_a}").status_code == 200
        members = client.get(f"{ORGS}/{tenants.workspace_a}/members").json()
        assert {m["role"] for m in members} == {"owner", "admin", "member", "viewer"}


@pytest.mark.parametrize(
    ("actor", "allowed"), [("alice", True), ("dave", False), ("bob", False), ("carol", False)]
)
def test_only_owners_rename_the_workspace(tenants: Any, actor: str, allowed: bool) -> None:
    response = getattr(tenants, actor).patch(f"{ORGS}/{tenants.workspace_a}", json={"name": "New"})

    assert response.status_code == (200 if allowed else 403)


@pytest.mark.parametrize(
    ("actor", "target", "new_role", "status"),
    [
        ("carol", "bob", "admin", 403),  # viewer can't manage members
        ("bob", "carol", "member", 403),  # member can't manage members
        ("dave", "bob", "admin", 200),  # admin promotes a member
        ("dave", "carol", "member", 200),  # admin promotes a viewer
        ("dave", "alice", "admin", 403),  # admin can't demote an owner
        ("dave", "bob", "owner", 403),  # admin can't grant ownership
        ("alice", "dave", "owner", 200),  # owner grants ownership
        ("alice", "alice", "admin", 409),  # the only owner can't step down
    ],
)
def test_role_changes_follow_the_matrix(
    tenants: Any, actor: str, target: str, new_role: str, status: int
) -> None:
    target_id = tenants.user(getattr(tenants, target))

    response = getattr(tenants, actor).patch(
        f"{ORGS}/{tenants.workspace_a}/members/{target_id}", json={"role": new_role}
    )

    assert response.status_code == status
    if status == 200:
        assert response.json()["role"] == new_role
    if status == 409:
        assert response.json()["code"] == "last_owner"


def test_ownership_can_be_handed_over(tenants: Any, admin_engine: Engine) -> None:
    url = f"{ORGS}/{tenants.workspace_a}/members"
    tenants.alice.patch(f"{url}/{tenants.user(tenants.dave)}", json={"role": "owner"})

    demoted = tenants.alice.patch(f"{url}/{tenants.user(tenants.alice)}", json={"role": "member"})

    assert demoted.status_code == 200
    assert audit_actions(admin_engine)[-2:] == ["member.role_changed", "member.role_changed"]


@pytest.mark.parametrize(
    ("actor", "target", "status"),
    [
        ("carol", "bob", 403),  # viewer can't remove others
        ("bob", "carol", 403),  # member can't remove others
        ("dave", "bob", 204),  # admin removes a member
        ("dave", "alice", 403),  # admin can't remove an owner
        ("bob", "bob", 204),  # anyone can leave
        ("carol", "carol", 204),
        ("alice", "alice", 409),  # the only owner can't leave
    ],
)
def test_member_removal_follows_the_matrix(
    tenants: Any, actor: str, target: str, status: int
) -> None:
    target_id = tenants.user(getattr(tenants, target))

    response = getattr(tenants, actor).delete(f"{ORGS}/{tenants.workspace_a}/members/{target_id}")

    assert response.status_code == status


def test_removed_members_lose_access_immediately(tenants: Any, admin_engine: Engine) -> None:
    tenants.dave.delete(f"{ORGS}/{tenants.workspace_a}/members/{tenants.user(tenants.bob)}")

    assert tenants.bob.get(f"{ORGS}/{tenants.workspace_a}").status_code == 404
    assert audit_actions(admin_engine)[-1] == "member.removed"


def test_unknown_members_are_not_found(tenants: Any) -> None:
    outsider = tenants.user(tenants.eve)

    response = tenants.alice.patch(
        f"{ORGS}/{tenants.workspace_a}/members/{outsider}", json={"role": "viewer"}
    )

    assert response.status_code == 404


def test_workspace_input_is_validated(make_client: Any) -> None:
    client = make_client()
    client.sign_up("validate@example.test")

    assert client.post(ORGS, json={"name": ""}).status_code == 422
    assert client.post(ORGS, json={"name": "ok", "owner_id": "x"}).status_code == 422
    assert (
        client.patch(
            f"{ORGS}/{client.personal_workspace_id()}/members/{client.user_id}",
            json={"role": "god"},
        ).status_code
        == 422
    )
