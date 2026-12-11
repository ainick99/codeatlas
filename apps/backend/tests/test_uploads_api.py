"""Upload intake through the API (PRD FR-ING-1 to FR-ING-5, AC-6, AC-9; ADR-0010 first line)."""

import hashlib
import io
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db


def count(engine: Engine, query: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(query)).scalar_one())


def leftovers(app: FastAPI) -> list[Path]:
    """Scratch directories still on disk: there should never be any once a request is done."""
    root: Path = app.state.settings.work_root
    return list(root.iterdir()) if root.exists() else []


def test_an_accepted_upload_is_stored_with_its_job_in_one_go(
    app: FastAPI, tenants: Any, sample_zip: bytes, admin_engine: Engine
) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Intake")

    response = tenants.bob.upload(
        tenants.workspace_a, project_id, sample_zip, filename="..\\x/repo.zip"
    )

    assert response.status_code == 202, response.text
    body = response.json()
    upload, job = body["upload"], body["job"]
    assert upload["sha256"] == hashlib.sha256(sample_zip).hexdigest()
    assert (upload["status"], upload["entry_count"], upload["size_bytes"]) == (
        "accepted",
        3,
        len(sample_zip),
    )
    assert upload["original_filename"] == "repo.zip"  # display name only, last segment
    assert (job["kind"], job["status"], job["upload_id"], job["snapshot_id"]) == (
        "analyze_upload",
        "queued",
        upload["id"],
        body["snapshot_id"],
    )
    assert body["identical_snapshot_id"] is None
    key = f"orgs/{tenants.workspace_a}/uploads/{upload['id']}.zip"
    assert app.state.blobs.exists(key)
    assert (
        count(admin_engine, "SELECT count(*) FROM analysis_snapshots WHERE status = 'pending'") == 1
    )
    assert (
        count(admin_engine, "SELECT count(*) FROM audit_events WHERE action = 'upload.accepted'")
        == 1
    )
    assert leftovers(app) == []  # the spooled copy is gone


def build(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED  # ZipInfo defaults to Stored
            archive.writestr(info, data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (build({"../escape.py": b"x"}), "archive_unsafe_path"),
        (build({"/etc/passwd": b"x"}), "archive_unsafe_path"),
        (b"%PDF-1.7 not a zip at all", "archive_invalid"),
        (build({"zeros.bin": bytes(4 * 1024 * 1024)}), "archive_suspicious_ratio"),
    ],
)
def test_rejected_archives_are_never_stored(
    app: FastAPI, tenants: Any, admin_engine: Engine, content: bytes, code: str
) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Hostile")

    response = tenants.bob.upload(tenants.workspace_a, project_id, content)

    assert response.status_code == 422
    assert response.json()["code"] == code
    assert count(admin_engine, "SELECT count(*) FROM source_uploads") == 0
    assert count(admin_engine, "SELECT count(*) FROM jobs") == 0
    rejected = "SELECT count(*) FROM audit_events WHERE action = 'upload.rejected'"
    assert count(admin_engine, rejected) == 1
    blobs = Path(app.state.blobs.root)
    assert not blobs.exists() or not any(blobs.rglob("*.zip"))
    assert leftovers(app) == []


def test_uploads_over_the_size_limit_are_refused(
    app: FastAPI,
    tenants: Any,
    sample_zip: bytes,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Big")
    small = app.state.settings.model_copy(update={"upload_max_bytes": 1024})
    monkeypatch.setattr(app.state, "settings", small)
    big = sample_zip + bytes(2048)

    declared = tenants.bob.upload(tenants.workspace_a, project_id, big)
    # A chunked body has no Content-Length: the limit is enforced on the bytes as they arrive.
    streamed = tenants.bob.upload(tenants.workspace_a, project_id, iter([big[:600], big[600:]]))

    assert declared.status_code == streamed.status_code == 413
    assert declared.json()["code"] == streamed.json()["code"] == "upload_too_large"
    assert count(admin_engine, "SELECT count(*) FROM source_uploads") == 0
    assert leftovers(app) == []


def test_uploads_to_unknown_projects_are_not_found(tenants: Any, sample_zip: bytes) -> None:
    response = tenants.bob.upload(tenants.workspace_a, uuid.uuid4(), sample_zip)

    assert response.status_code == 404


def test_unsupported_media_types_are_refused(tenants: Any, sample_zip: bytes) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Typed")

    response = tenants.bob.upload(
        tenants.workspace_a, project_id, sample_zip, content_type="text/plain"
    )

    assert response.status_code == 415
    assert response.json()["code"] == "unsupported_media_type"


def test_replaying_an_idempotency_key_returns_the_original_upload(
    tenants: Any, sample_zip: bytes, admin_engine: Engine
) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Replay")
    key = str(uuid.uuid4())

    first = tenants.bob.upload(tenants.workspace_a, project_id, sample_zip, key=key)
    again = tenants.bob.upload(tenants.workspace_a, project_id, sample_zip, key=key)
    other = tenants.bob.upload(tenants.workspace_a, project_id, sample_zip + b"\x00", key=key)

    assert first.status_code == again.status_code == 202
    assert again.json()["upload"]["id"] == first.json()["upload"]["id"]
    assert again.json()["job"]["id"] == first.json()["job"]["id"]
    assert count(admin_engine, "SELECT count(*) FROM source_uploads") == 1
    assert count(admin_engine, "SELECT count(*) FROM jobs") == 1
    assert other.status_code == 422
    assert other.json()["code"] == "idempotency_key_reused"


def test_viewers_cannot_upload(tenants: Any, sample_zip: bytes) -> None:
    project_id = tenants.alice.create_project(tenants.workspace_a, "Read only")

    assert tenants.carol.upload(tenants.workspace_a, project_id, sample_zip).status_code == 403


def test_uploads_are_rate_limited_per_user(
    app: FastAPI, tenants: Any, sample_zip: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = tenants.bob.create_project(tenants.workspace_a, "Flood")
    settings = app.state.settings.model_copy(update={"rate_limit_uploads_per_user": 2})
    monkeypatch.setattr(app.state, "settings", settings)

    statuses = [
        tenants.bob.upload(tenants.workspace_a, project_id, sample_zip).status_code
        for _ in range(3)
    ]

    assert statuses == [202, 202, 429]


def test_an_identical_earlier_analysis_is_offered(
    tenants: Any, sample_zip: bytes, admin_engine: Engine
) -> None:
    from codeatlas_analysis import __version__

    project_id = tenants.bob.create_project(tenants.workspace_a, "Twice")
    first = tenants.bob.upload(tenants.workspace_a, project_id, sample_zip).json()
    with admin_engine.begin() as connection:  # as if the worker had finished the first analysis
        connection.execute(
            text(
                "UPDATE analysis_snapshots SET status = 'ready', analyzer_version = :version "
                "WHERE id = :id"
            ),
            {"version": __version__, "id": first["snapshot_id"]},
        )

    second = tenants.bob.upload(tenants.workspace_a, project_id, sample_zip).json()

    assert second["identical_snapshot_id"] == first["snapshot_id"]
