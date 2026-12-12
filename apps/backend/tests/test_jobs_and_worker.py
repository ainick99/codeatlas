"""The job queue and the worker (PRD FR-JOB-1 to FR-JOB-5, AC-9; ADR-0007, ADR-0010; threat model
T-TEN-5, T-ANL-3). The analysis runs in the real sandbox child process."""

import io
import json
import os
import struct
import subprocess
import sys
import zipfile
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from codeatlas.db.bootstrap import libpq_url
from codeatlas.jobs import queue
from codeatlas.jobs.models import JobStatus
from codeatlas.worker import jobs as worker_jobs
from codeatlas.worker.sandbox import SandboxCrashedError, SandboxTimeoutError, sandbox_environment
from codeatlas_analysis.archive import ArchiveLimits
from codeatlas_analysis.engine import EngineLimits, analyze_archive
from codeatlas_analysis.results import build_results, canonical_json

pytestmark = pytest.mark.db

type WorkerFactory = Callable[..., Any]


def row(engine: Engine, query: str, **params: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query), params).one()


def value(engine: Engine, query: str, **params: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query), params).scalar_one()


def make_due(engine: Engine, job_id: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET run_after = now() WHERE id = :id"), {"id": job_id})


def upload(tenants: Any, content: bytes, name: str = "Analyzed") -> dict[str, Any]:
    project_id = tenants.alice.create_project(tenants.workspace_a, name)
    response = tenants.alice.upload(tenants.workspace_a, project_id, content)
    assert response.status_code == 202, response.text
    body: dict[str, Any] = response.json()
    body["project_id"] = str(project_id)
    return body


def run_next(worker: Any) -> str:
    job = worker.claim()
    assert job is not None, "nothing to claim"
    outcome: str = worker.run_job(job)
    return outcome


def test_results_over_the_limits_make_a_partial_snapshot(
    tenants: Any,
    sample_zip: bytes,
    make_worker: WorkerFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sandbox drops rows beyond its limits (PRD §9: RESULT_LIMIT_REACHED); the snapshot is
    then marked partial rather than ready."""

    def limited_sandbox(archive: Any, output: Any, limits: ArchiveLimits, **_: Any) -> bytes:
        analysis = analyze_archive(archive, limits)
        return canonical_json(build_results(analysis, EngineLimits(max_symbols=0)))

    monkeypatch.setattr(worker_jobs, "run_sandbox", limited_sandbox)
    body = upload(tenants, sample_zip)

    assert run_next(make_worker()) == "succeeded"

    project = tenants.alice.get(
        f"/api/v1/orgs/{tenants.workspace_a}/projects/{body['project_id']}"
    ).json()
    snapshot = project["latest_snapshot"]
    assert snapshot["status"] == "partial"
    assert snapshot["stats"]["truncated"]["symbols"] == 1


def lying_zip() -> bytes:
    """Passes the API's checks; the sandbox's counted read refuses it (headers that lie)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        info = zipfile.ZipInfo("data.bin", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, os.urandom(2000))
    data = bytearray(buffer.getvalue())
    directory = data.rfind(b"PK\x01\x02")
    struct.pack_into("<L", data, directory + 24, 10)  # the directory claims 10 bytes
    struct.pack_into("<L", data, 22, 10)  # and so does the local header
    return bytes(data)


# ---------------------------------------------------------------- end to end


def test_an_upload_is_analyzed_end_to_end(
    app: FastAPI, tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)
    worker = make_worker()

    assert run_next(worker) == "succeeded"

    job = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}").json()
    project = tenants.alice.get(
        f"/api/v1/orgs/{tenants.workspace_a}/projects/{body['project_id']}"
    ).json()
    snapshot = project["latest_snapshot"]
    assert (job["status"], job["progress_percent"], job["attempts"]) == ("succeeded", 100, 1)
    assert snapshot["status"] == "ready"
    assert snapshot["stats"] == {
        "files": 3,
        "directories": 2,
        "bytes": 56,
        "statuses": {"analyzed": 2, "skipped_unsupported": 1},
        "languages": {"markdown": 1, "python": 2},
        "lines": {"code": 3, "comment": 0, "blank": 0},
        "symbols": 1,
        "edges": 0,
        "references": 0,
        "diagnostics": 0,
        "resolutions": {},
        "truncated": {"diagnostics": 0, "edges": 0, "references": 0, "symbols": 0},
    }
    assert snapshot["analyzer_version"]
    assert sorted(snapshot["adapter_versions"]) == ["ecmascript", "python"]
    uploaded = row(
        admin_engine, "SELECT status, archive_expires_at - now() AS left FROM source_uploads"
    )
    assert uploaded.status == "analyzed"
    assert 6.9 * 86400 < uploaded.left.total_seconds() <= 7 * 86400  # NFR-PRIV-3
    expiry = row(
        admin_engine,
        "SELECT status, run_after - now() AS wait FROM jobs WHERE kind = 'expire_archive'",
    )
    assert expiry.status == "queued"
    assert expiry.wait.total_seconds() > 6.9 * 86400
    actions = value(
        admin_engine,
        "SELECT string_agg(action, ',' ORDER BY created_at) FROM audit_events "
        "WHERE project_id IS NOT NULL",
    )
    assert actions == "project.created,upload.accepted,analysis.succeeded"
    assert list(app.state.settings.work_root.iterdir()) == []  # AC-6: scratch space removed


def test_an_archive_refused_by_the_sandbox_fails_for_good(
    tenants: Any, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, lying_zip())

    assert run_next(make_worker()) == "failed"

    job = row(
        admin_engine, "SELECT status, error_code, attempts FROM jobs WHERE kind = 'analyze_upload'"
    )
    assert (job.status, job.error_code, job.attempts) == ("failed", "archive_invalid", 1)
    uploaded = row(admin_engine, "SELECT status, rejection_code FROM source_uploads")
    assert (uploaded.status, uploaded.rejection_code) == ("rejected", "archive_invalid")
    assert value(admin_engine, "SELECT status FROM analysis_snapshots") == "failed"
    retry = tenants.alice.post(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}/retry")
    assert retry.status_code == 409  # the same bytes would fail the same way


def test_a_poison_archive_fails_after_its_attempts(
    tenants: Any,
    sample_zip: bytes,
    make_worker: WorkerFactory,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-9: a child that keeps crashing is retried with backoff, then fails with a code."""

    def crash(*_args: object, **_kwargs: object) -> bytes:
        raise SandboxCrashedError(-9)

    monkeypatch.setattr("codeatlas.worker.jobs.run_sandbox", crash)
    body = upload(tenants, sample_zip)
    worker = make_worker()
    job_id = body["job"]["id"]

    outcomes = [run_next(worker)]
    waited = row(
        admin_engine, "SELECT run_after - now() AS wait, status FROM jobs WHERE id = :id", id=job_id
    )
    for _ in range(2):
        make_due(admin_engine, job_id)
        outcomes.append(run_next(worker))

    assert outcomes == ["retrying", "retrying", "failed"]
    assert waited.status == "queued"
    assert 20 < waited.wait.total_seconds() <= 36  # 30 s ± 20 %
    job = row(
        admin_engine, "SELECT status, error_code, attempts FROM jobs WHERE id = :id", id=job_id
    )
    assert (job.status, job.error_code, job.attempts) == ("failed", "analysis_crashed", 3)
    assert value(admin_engine, "SELECT status FROM source_uploads") == "accepted"

    retried = tenants.alice.post(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{job_id}/retry")
    assert retried.status_code == 200  # a crash isn't the archive's fault
    assert (retried.json()["status"], retried.json()["attempts"]) == ("queued", 0)
    assert value(admin_engine, "SELECT status FROM analysis_snapshots") == "pending"


def test_a_timeout_fails_without_retrying(
    tenants: Any,
    sample_zip: bytes,
    make_worker: WorkerFactory,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def too_slow(*_args: object, **_kwargs: object) -> bytes:
        raise SandboxTimeoutError

    monkeypatch.setattr("codeatlas.worker.jobs.run_sandbox", too_slow)
    upload(tenants, sample_zip)

    assert run_next(make_worker()) == "failed"
    assert value(admin_engine, "SELECT error_code FROM jobs WHERE kind = 'analyze_upload'") == (
        "analysis_timeout"
    )


# ---------------------------------------------------------------- cancellation and recovery


def test_cancelling_a_queued_job_settles_it_at_once(
    tenants: Any, sample_zip: bytes, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)

    cancelled = tenants.bob.post(
        f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}/cancel"
    )

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    snapshot = row(admin_engine, "SELECT status, error_code FROM analysis_snapshots")
    assert (snapshot.status, snapshot.error_code) == ("failed", "cancelled")
    assert (
        tenants.carol.post(  # viewers can't cancel
            f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}/cancel"
        ).status_code
        == 403
    )
    again = tenants.bob.post(f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}/cancel")
    assert again.status_code == 409


def test_cancelling_a_running_job_stops_it_at_the_next_heartbeat(
    tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)
    worker = make_worker()
    job = worker.claim()
    url = f"/api/v1/orgs/{tenants.workspace_a}/jobs/{body['job']['id']}"

    requested = tenants.bob.post(f"{url}/cancel").json()
    outcome = worker.run_job(job)

    assert (requested["status"], requested["cancel_requested"]) == ("running", True)
    assert outcome == "cancelled"
    assert tenants.bob.get(url).json()["status"] == "cancelled"
    assert value(admin_engine, "SELECT error_code FROM analysis_snapshots") == "cancelled"


def test_a_crashed_workers_job_finishes_elsewhere_after_its_lease(
    tenants: Any,
    sample_zip: bytes,
    make_worker: WorkerFactory,
    admin_engine: Engine,
    worker_engine: Engine,
) -> None:
    """AC-9: killing a worker mid-job leads to the job completing after lease expiry."""
    upload(tenants, sample_zip)
    crashed, healthy = make_worker(worker_id="worker-a"), make_worker(worker_id="worker-b")
    abandoned = crashed.claim()  # worker A dies right here
    with admin_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET lease_expires_at = now() - interval '1 second'"))

    assert healthy.reap_expired() == 1
    requeued = row(
        admin_engine,
        "SELECT status, error_code, locked_by FROM jobs WHERE id = :id",
        id=abandoned.id,
    )
    assert (requeued.status, requeued.error_code, requeued.locked_by) == (
        "queued",
        "worker_lost",
        None,
    )
    resumed = healthy.claim()
    assert (resumed.id, resumed.attempts) == (abandoned.id, 2)
    assert healthy.run_job(resumed) == "succeeded"
    with pytest.raises(queue.LeaseLostError), worker_engine.begin() as connection:
        queue.finish(connection, abandoned, worker="worker-a", status=JobStatus.FAILED)


def test_heartbeats_extend_the_lease_and_progress_only_moves_forward(
    tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, worker_engine: Engine
) -> None:
    upload(tenants, sample_zip)
    worker = make_worker()
    job = worker.claim()

    def beat(percent: int) -> Any:
        with worker_engine.begin() as connection:
            queue.heartbeat(
                connection,
                job,
                worker=worker.worker_id,
                lease_seconds=60,
                stage="analyzing",
                percent=percent,
            )
            return connection.execute(
                text(
                    "SELECT progress_percent, lease_expires_at - now() AS left "
                    "FROM jobs WHERE id = :id"
                ),
                {"id": job.id},
            ).one()

    assert beat(50).progress_percent == 50
    assert beat(20).progress_percent == 50
    assert beat(150).progress_percent == 99  # 100 is reserved for success
    assert beat(60).left.total_seconds() > 55
    with pytest.raises(queue.LeaseLostError), worker_engine.begin() as connection:
        queue.heartbeat(
            connection, job, worker="someone-else", lease_seconds=60, stage="x", percent=1
        )


# ---------------------------------------------------------------- claiming


def test_concurrent_claims_never_take_the_same_job(
    tenants: Any, sample_zip: bytes, database: Any
) -> None:
    first, second = upload(tenants, sample_zip, "One"), upload(tenants, sample_zip, "Two")
    with (
        psycopg.connect(libpq_url(database.worker_url)) as one,
        psycopg.connect(libpq_url(database.worker_url)) as two,
    ):
        claim = (
            "UPDATE jobs SET status = 'running', locked_by = %s WHERE id = ("
            "SELECT id FROM jobs WHERE status = 'queued' ORDER BY run_after, id "
            "LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id"
        )
        taken_one = one.execute(claim, ("one",)).fetchone()  # still uncommitted
        taken_two = two.execute(claim, ("two",)).fetchone()
    assert taken_one is not None
    assert taken_two is not None
    assert {str(taken_one[0]), str(taken_two[0])} == {first["job"]["id"], second["job"]["id"]}


def test_a_workspace_at_its_limit_waits_while_others_run(
    tenants: Any, sample_zip: bytes, make_worker: WorkerFactory
) -> None:
    a1, a2 = upload(tenants, sample_zip, "A1"), upload(tenants, sample_zip, "A2")
    eve_project = tenants.eve.create_project(tenants.workspace_b, "B1")
    b1 = tenants.eve.upload(tenants.workspace_b, eve_project, sample_zip).json()
    worker = make_worker(jobs_per_workspace=1)

    claimed = [worker.claim(), worker.claim(), worker.claim()]

    assert [str(job.id) if job else None for job in claimed] == [
        a1["job"]["id"],
        b1["job"]["id"],  # A is at its limit, so B goes next
        None,
    ]
    assert a2  # still queued


def test_the_api_sees_its_workspaces_jobs_and_the_worker_sees_the_queue(
    tenants: Any, sample_zip: bytes, database: Any
) -> None:
    upload(tenants, sample_zip)
    eve_project = tenants.eve.create_project(tenants.workspace_b, "B")
    tenants.eve.upload(tenants.workspace_b, eve_project, sample_zip)

    with psycopg.connect(libpq_url(database.app_url)) as api:
        api.execute("SELECT set_config('app.org_id', %s, true)", (str(tenants.workspace_b),))
        api_count = api.execute("SELECT count(*) FROM jobs").fetchone()
    with psycopg.connect(libpq_url(database.worker_url)) as worker:
        worker_count = worker.execute("SELECT count(*) FROM jobs").fetchone()

    assert api_count == (1,)
    assert worker_count == (2,)


# ---------------------------------------------------------------- retention, purge, isolation


def test_archives_expire_after_their_retention_period(
    app: FastAPI, tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)
    worker = make_worker()
    run_next(worker)
    expiry_id = value(admin_engine, "SELECT id FROM jobs WHERE kind = 'expire_archive'")
    make_due(admin_engine, expiry_id)

    assert run_next(worker) == "succeeded"

    key = f"orgs/{tenants.workspace_a}/uploads/{body['upload']['id']}.zip"
    assert not app.state.blobs.exists(key)
    assert value(admin_engine, "SELECT status FROM source_uploads") == "expired"


def test_a_deleted_project_is_purged_with_its_archives(
    app: FastAPI, tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)
    key = f"orgs/{tenants.workspace_a}/uploads/{body['upload']['id']}.zip"
    deleted = tenants.alice.delete(
        f"/api/v1/orgs/{tenants.workspace_a}/projects/{body['project_id']}"
    )

    assert deleted.status_code == 204
    assert run_next(make_worker()) == "succeeded"  # the analysis was cancelled: only the purge runs

    for table in ("projects", "source_uploads", "analysis_snapshots"):
        assert value(admin_engine, f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608
    assert value(admin_engine, "SELECT count(*) FROM jobs") == 1  # the purge job itself
    assert not app.state.blobs.exists(key)
    assert (
        value(admin_engine, "SELECT count(*) FROM audit_events WHERE action = 'project.purged'")
        == 1
    )


def test_a_purge_waits_for_running_jobs_without_using_attempts(
    tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    body = upload(tenants, sample_zip)
    busy = make_worker(worker_id="busy").claim()  # the analysis is running
    tenants.alice.delete(f"/api/v1/orgs/{tenants.workspace_a}/projects/{body['project_id']}")

    assert run_next(make_worker(worker_id="purger")) == "deferred"

    purge = row(
        admin_engine,
        "SELECT status, attempts, progress_stage, run_after > now() AS later FROM jobs "
        "WHERE kind = 'purge_project'",
    )
    assert (purge.status, purge.attempts, purge.progress_stage, purge.later) == (
        "queued",
        0,
        "waiting",
        True,
    )
    assert busy is not None


def test_a_job_never_reaches_another_workspaces_rows(
    tenants: Any, sample_zip: bytes, make_worker: WorkerFactory, admin_engine: Engine
) -> None:
    """T-TEN-5: a job of workspace B whose payload names workspace A's upload finds nothing."""
    victim = upload(tenants, sample_zip)
    with admin_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'cancelled'"))  # keep A's own job aside
        connection.execute(
            text(
                "INSERT INTO jobs (id, organization_id, kind, payload, max_attempts) "
                "VALUES (uuidv7(), :org, 'analyze_upload', CAST(:payload AS jsonb), 1)"
            ),
            {
                "org": tenants.workspace_b,
                "payload": json.dumps(
                    {"upload_id": victim["upload"]["id"], "snapshot_id": victim["snapshot_id"]}
                ),
            },
        )

    assert run_next(make_worker()) == "failed"

    tampered = row(
        admin_engine,
        "SELECT error_code FROM jobs WHERE organization_id = :org",
        org=tenants.workspace_b,
    )
    assert tampered.error_code == "upload_missing"
    assert value(admin_engine, "SELECT status FROM source_uploads") == "accepted"
    assert value(admin_engine, "SELECT status FROM analysis_snapshots") == "pending"


def test_the_sandbox_child_sees_none_of_the_workers_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-ANL-3: no database URL, keys or tokens reach the child."""
    monkeypatch.setenv("CODEATLAS_CSRF_SECRET", "must-not-leak-" + "x" * 32)
    script = "import json, os; print(json.dumps(dict(os.environ)))"

    finished = subprocess.run(  # noqa: S603 - our own interpreter
        [sys.executable, "-I", "-c", script],
        env=sandbox_environment(),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    seen = json.loads(finished.stdout)
    assert not [name for name in seen if name.startswith("CODEATLAS_")]
    assert "must-not-leak" not in finished.stdout
