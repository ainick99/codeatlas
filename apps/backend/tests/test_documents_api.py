"""Deterministic documentation (PRD FR-DOC-1, J6, AC-11): generated once per snapshot from indexed
facts, readable by every member, exported as escaped Markdown or JSON, identical for identical
input, and never mixed with AI output."""

import json
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.db

GOLDEN = Path(__file__).parent / "golden" / "ts_monorepo_document.md"
UPDATE_GOLDEN = os.environ.get("CODEATLAS_UPDATE_GOLDEN") == "1"


def generate(analyzed: Any, make_worker: Any) -> dict[str, Any]:
    """Ask for the document, run the job, and return the stored document."""
    base = f"/api/v1/orgs/{analyzed.workspace}/snapshots/{analyzed.snapshot}/documents"
    queued = analyzed.client.post(base)
    assert queued.status_code == 202, queued.text
    assert queued.json()["document"] is None
    assert queued.json()["job"]["kind"] == "generate_document"
    worker = make_worker()
    job = worker.claim()
    assert job is not None
    assert worker.run_job(job) == "succeeded"
    ready = analyzed.client.post(base)
    assert ready.status_code == 200, ready.text
    document_id = ready.json()["document"]["id"]
    response = analyzed.client.get(f"/api/v1/orgs/{analyzed.workspace}/documents/{document_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def export(analyzed: Any, document_id: str, fmt: str) -> Any:
    response = analyzed.client.get(
        f"/api/v1/orgs/{analyzed.workspace}/documents/{document_id}/export",
        params={"format": fmt},
    )
    assert response.status_code == 200, response.text
    return response


def test_the_document_matches_the_golden_file(
    analyze_archive: Any, repository_zip: Any, make_worker: Any, tenants: Any
) -> None:
    analyzed = analyze_archive(repository_zip("ts_monorepo"), "Monorepo")
    document = generate(analyzed, make_worker)

    assert document["kind"] == "deterministic"
    assert document["model"] is None
    assert document["prompt_version"] is None
    assert [section["id"] for section in document["content"]["sections"]] == [
        "summary",
        "modules",
        "dependencies",
        "hotspots",
        "symbols",
        "diagnostics",
        "limitations",
    ]
    markdown = export(analyzed, document["id"], "md")
    assert markdown.headers["content-type"] == "text/markdown; charset=utf-8"
    assert markdown.headers["content-disposition"].startswith("attachment; filename=")
    assert markdown.headers["x-content-type-options"] == "nosniff"
    if UPDATE_GOLDEN:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(markdown.text, encoding="utf-8", newline="\n")
    assert markdown.text == GOLDEN.read_text(encoding="utf-8")
    assert "## Known limitations" in markdown.text

    exported = export(analyzed, document["id"], "json")
    assert json.loads(exported.text) == document["content"]


def test_the_same_archive_gives_byte_identical_documents(
    analyze_archive: Any, repository_zip: Any, make_worker: Any, tenants: Any
) -> None:
    """Two analyses of one archive in the same project: different rows, same document."""
    first = analyze_archive(repository_zip("ts_monorepo"), "Twice")
    again = first.client.upload(first.workspace, first.project, repository_zip("ts_monorepo"))
    assert again.status_code == 202, again.text
    worker = make_worker()
    job = worker.claim()
    assert job is not None
    assert worker.run_job(job) == "succeeded"
    second = replace(first, snapshot=again.json()["snapshot_id"])
    assert second.snapshot != first.snapshot
    one, two = generate(first, make_worker), generate(second, make_worker)

    assert one["id"] != two["id"]
    assert export(first, one["id"], "md").content == export(second, two["id"], "md").content
    assert export(first, one["id"], "json").content == export(second, two["id"], "json").content


def test_asking_twice_while_it_runs_returns_the_same_job(
    analyze_archive: Any, repository_zip: Any, make_worker: Any, tenants: Any
) -> None:
    analyzed = analyze_archive(repository_zip("ts_monorepo"), "Monorepo")
    base = f"/api/v1/orgs/{analyzed.workspace}/snapshots/{analyzed.snapshot}/documents"
    first, again = analyzed.client.post(base), analyzed.client.post(base)

    assert first.status_code == again.status_code == 202
    assert first.json()["job"]["id"] == again.json()["job"]["id"]
    assert analyzed.client.get(base).json()["items"] == []


def test_viewers_read_documents_but_cant_generate_them(
    analyze_archive: Any, repository_zip: Any, make_worker: Any, tenants: Any
) -> None:
    analyzed = analyze_archive(repository_zip("ts_monorepo"), "Monorepo")
    document = generate(analyzed, make_worker)
    base = f"/api/v1/orgs/{analyzed.workspace}"

    refused = tenants.carol.post(f"{base}/snapshots/{analyzed.snapshot}/documents")
    listed = tenants.carol.get(f"{base}/snapshots/{analyzed.snapshot}/documents")
    read = tenants.carol.get(f"{base}/documents/{document['id']}/export")

    assert refused.status_code == 403
    assert [item["id"] for item in listed.json()["items"]] == [document["id"]]
    assert read.status_code == 200


def test_a_snapshot_without_results_has_no_documentation(tenants: Any, repository_zip: Any) -> None:
    project = tenants.alice.create_project(tenants.workspace_a, "Pending")
    accepted = tenants.alice.upload(tenants.workspace_a, project, repository_zip("ts_monorepo"))
    snapshot = accepted.json()["snapshot_id"]

    response = tenants.alice.post(
        f"/api/v1/orgs/{tenants.workspace_a}/snapshots/{snapshot}/documents"
    )

    assert response.status_code == 409
    assert response.json()["code"] == "snapshot_not_ready"


def test_repository_text_cant_format_or_inject_into_the_markdown(
    analyze_archive: Any, make_worker: Any, make_zip: Any
) -> None:
    hostile = '"""<img src=x onerror=alert(1)> [click](javascript:alert(1)) **bold** | pipe"""\n'
    archive = make_zip(
        {
            "src/<script>alert(1)</script>.py": b"def ok():\n    return 1\n",
            "src/notes|table.py": hostile.encode() + b"def f():\n    pass\n",
            "src/`tick`.py": b"import missing_module_x\n",
        }
    )
    analyzed = analyze_archive(archive, "Hostile")
    markdown = export(analyzed, generate(analyzed, make_worker)["id"], "md").text

    # Paths are code spans, which Markdown shows literally; everywhere else <, [ and | are escaped.
    outside_code = re.sub(r"(`+).+?\1", "", markdown)
    assert not re.search(r"(?<!\\)<(script|img)", outside_code)
    assert not re.search(r"(?<!\\)\]\(javascript:", outside_code)
    assert "`src/<script>alert(1)<`" in markdown
    assert "\\<img src=x onerror=alert(1)\\>" in markdown
    assert "``src/`tick`.py``" in markdown
    (row,) = [line for line in markdown.splitlines() if "\\*\\*bold" in line]  # Modules
    assert row.count("|") - row.count("\\|") == 8  # 7 columns: the pipes in text are escaped
    assert "\\\\|" not in row  # and escaped once, not twice


def test_with_ai_disabled_nothing_ai_generated_appears(
    analyze_archive: Any, repository_zip: Any, make_worker: Any, tenants: Any
) -> None:
    """AC-11: deterministic documentation never contains AI output, and no AI document exists."""
    analyzed = analyze_archive(repository_zip("ts_monorepo"), "Monorepo")
    document = generate(analyzed, make_worker)
    listed = analyzed.client.get(
        f"/api/v1/orgs/{analyzed.workspace}/snapshots/{analyzed.snapshot}/documents"
    ).json()["items"]

    assert {item["kind"] for item in listed} == {"deterministic"}
    assert document["content"]["label"] is None
    assert "AI-generated" not in json.dumps(document["content"])
