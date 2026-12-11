"""Projects and activity (PRD FR-PROJ-1, FR-ACT-1, FR-ACT-2) and their role matrix (AC-3)."""

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db


def projects_url(tenants: Any) -> str:
    return f"/api/v1/orgs/{tenants.workspace_a}/projects"


def scalar(engine: Engine, query: str, **params: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query), params).scalar_one()


def test_create_list_read_and_rename(tenants: Any) -> None:
    url = projects_url(tenants)

    created = tenants.bob.post(url, json={"name": "  Billing   API ", "description": "Payments"})
    project = created.json()
    listed = [p["name"] for p in tenants.carol.get(url).json()]  # viewers read
    renamed = tenants.bob.patch(f"{url}/{project['id']}", json={"name": "Billing"})
    cleared = tenants.bob.patch(f"{url}/{project['id']}", json={"description": None})

    assert created.status_code == 201
    assert (project["name"], project["slug"], project["description"]) == (
        "Billing API",
        "billing-api",
        "Payments",
    )
    assert project["latest_snapshot"] is None
    assert listed == ["Billing API"]
    assert (renamed.json()["name"], renamed.json()["slug"]) == ("Billing", "billing")
    assert cleared.json()["description"] is None
    assert cleared.json()["name"] == "Billing"  # untouched fields stay


@pytest.mark.parametrize(
    ("actor", "create", "rename", "delete"),
    [
        ("alice", 201, 200, 204),  # owner
        ("dave", 201, 200, 204),  # admin
        ("bob", 201, 200, 403),  # member: writes, doesn't delete
        ("carol", 403, 403, 403),  # viewer: reads only
    ],
)
def test_project_role_matrix(
    tenants: Any, actor: str, create: int, rename: int, delete: int
) -> None:
    client = getattr(tenants, actor)
    url = projects_url(tenants)
    existing = tenants.alice.create_project(tenants.workspace_a, f"Owned by alice {actor}")

    assert client.post(url, json={"name": f"New {actor}"}).status_code == create
    assert (
        client.patch(f"{url}/{existing}", json={"name": f"Renamed {actor}"}).status_code == rename
    )
    assert client.delete(f"{url}/{existing}").status_code == delete


def test_names_are_validated_and_unique_per_workspace(tenants: Any) -> None:
    url = projects_url(tenants)
    tenants.alice.create_project(tenants.workspace_a, "Mobile App")

    duplicate = tenants.alice.post(url, json={"name": "mobile  app"})
    elsewhere = tenants.eve.post(
        f"/api/v1/orgs/{tenants.workspace_b}/projects", json={"name": "Mobile App"}
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "project_exists"
    assert elsewhere.status_code == 201  # slugs are unique per workspace only
    assert tenants.alice.post(url, json={"name": ""}).status_code == 422
    assert tenants.alice.post(url, json={"name": "x", "owner": "me"}).status_code == 422
    assert tenants.alice.post(url, json={"name": "y", "description": "a\x00b"}).status_code == 422


def test_deleting_hides_the_project_cancels_its_work_and_queues_a_purge(
    tenants: Any, sample_zip: bytes, admin_engine: Engine
) -> None:
    url = projects_url(tenants)
    project_id = tenants.alice.create_project(tenants.workspace_a, "Doomed")
    job_id = tenants.alice.upload(tenants.workspace_a, project_id, sample_zip).json()["job"]["id"]

    assert tenants.dave.delete(f"{url}/{project_id}").status_code == 204

    assert tenants.alice.get(f"{url}/{project_id}").status_code == 404
    assert tenants.alice.get(url).json() == []
    job = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{job_id}").json()
    assert job["status"] == "cancelled"
    purge = scalar(
        admin_engine,
        "SELECT payload->>'project_id' FROM jobs "
        "WHERE kind = 'purge_project' AND status = 'queued'",
    )
    assert purge == str(project_id)
    # The name is free again at once; the old rows wait for the purge.
    assert tenants.alice.post(url, json={"name": "Doomed"}).status_code == 201


def test_unknown_projects_are_not_found(tenants: Any) -> None:
    url = f"{projects_url(tenants)}/{uuid.uuid4()}"

    assert tenants.alice.get(url).status_code == 404
    assert tenants.alice.patch(url, json={"name": "x"}).status_code == 404
    assert tenants.alice.delete(url).status_code == 404


# ---------------------------------------------------------------- activity and audit log


def test_project_activity_is_open_to_members_and_pages_cleanly(tenants: Any) -> None:
    url = projects_url(tenants)
    project_id = tenants.alice.create_project(tenants.workspace_a, "Busy")
    for index in range(7):
        tenants.alice.patch(f"{url}/{project_id}", json={"name": f"Busy {index}"})
    feed = f"{url}/{project_id}/activity"

    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = tenants.carol.get(feed, params=params).json()  # a viewer
        seen.extend(event["id"] for event in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    actions = [e["action"] for e in tenants.carol.get(feed, params={"limit": 200}).json()["items"]]
    assert len(seen) == len(set(seen)) == 8  # every event exactly once
    assert actions == ["project.renamed"] * 7 + ["project.created"]
    first = tenants.carol.get(feed).json()["items"][0]
    assert (first["actor_name"], first["details"]["to"]) == ("Alice", "Busy 6")


def test_the_workspace_audit_log_is_for_owners_and_admins(tenants: Any) -> None:
    url = f"/api/v1/orgs/{tenants.workspace_a}/audit-events"
    tenants.alice.create_project(tenants.workspace_a, "Audited")

    assert tenants.alice.get(url).status_code == 200
    assert tenants.dave.get(url).status_code == 200
    assert tenants.bob.get(url).status_code == 403
    assert tenants.carol.get(url).status_code == 403
    actions = {event["action"] for event in tenants.dave.get(url).json()["items"]}
    assert {"workspace.created", "project.created"} <= actions


@pytest.mark.parametrize("cursor", ["garbage", "eyJ0IjoiMjAyNiJ9", "a" * 200])
def test_invalid_cursors_are_rejected(tenants: Any, cursor: str) -> None:
    response = tenants.alice.get(
        f"/api/v1/orgs/{tenants.workspace_a}/audit-events", params={"cursor": cursor}
    )

    assert response.status_code == 422
