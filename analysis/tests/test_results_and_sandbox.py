"""The sandbox's results file and process (ADR-0010; threat model T-ANL-2 to T-ANL-4)."""

import hashlib
import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from codeatlas_analysis.archive import ArchiveLimits, read_archive
from codeatlas_analysis.results import (
    InvalidResultsError,
    canonical_json,
    inventory_results,
    parse_results,
)
from codeatlas_analysis.sandbox import PROGRESS_FILE, RESULTS_FILE, run

DEFAULTS = ArchiveLimits()


def sample(zips: Any) -> Path:
    entry = zips.Entry
    return Path(
        zips.write(
            zips.build(
                [
                    entry("b.py", b"2"),
                    entry("a.py", b"1"),
                    entry("link", b"x", mode=stat.S_IFLNK | 0o777),
                ]
            ),
            name="archive.zip",
        )
    )


def test_results_parse_back_with_a_stable_digest(zips: Any) -> None:
    path = sample(zips)
    raw = canonical_json(inventory_results(read_archive(path, DEFAULTS)))

    parsed = parse_results(raw, DEFAULTS)

    assert parsed.status == "ok"
    assert [record.path for record in parsed.files] == ["a.py", "b.py", "link"]
    assert parsed.stats == {
        "files": 3,
        "directories": 0,
        "bytes": 2,
        "skipped": {"entry_not_regular_file": 1},
    }
    assert parsed.digest == hashlib.sha256(raw).hexdigest()
    again = canonical_json(inventory_results(read_archive(path, DEFAULTS)))
    assert parse_results(again, DEFAULTS).digest == parsed.digest  # PRD NFR-DET-1


TAMPERING: dict[str, Callable[[dict[str, Any]], None]] = {
    "extra field": lambda r: r.update(extra=1),
    "unknown status": lambda r: r.update(status="maybe"),
    "unsafe path": lambda r: r["files"][0].update(path="../a.py"),
    "unsorted files": lambda r: r["files"].reverse(),
    "bad digest": lambda r: r["files"][0].update(sha256="nothex"),
    "wrong count": lambda r: r["summary"].update(files=99),
    "wrong skipped counts": lambda r: r["summary"].update(skipped={}),
    "size over the entry limit": lambda r: r["files"][0].update(size=DEFAULTS.max_entry_bytes + 1),
    "skipped file with a digest": lambda r: r["files"][2].update(sha256="0" * 64),
    "boolean size": lambda r: r["files"][0].update(size=True),
    "newer schema": lambda r: r.update(schema_version=2),
}


@pytest.mark.parametrize("problem", sorted(TAMPERING))
def test_results_outside_the_schema_are_refused(zips: Any, problem: str) -> None:
    results = inventory_results(read_archive(sample(zips), DEFAULTS))
    TAMPERING[problem](results)

    with pytest.raises(InvalidResultsError):
        parse_results(canonical_json(results), DEFAULTS)


def test_garbage_and_unknown_error_codes_are_refused() -> None:
    rejected = {
        "schema_version": 1,
        "analyzer_version": "0.1.0",
        "status": "rejected",
        "error": {"code": "archive_exploded", "message": "?"},
        "summary": None,
        "files": [],
    }
    with pytest.raises(InvalidResultsError):
        parse_results(b"\xff not json", DEFAULTS)
    with pytest.raises(InvalidResultsError):
        parse_results(canonical_json(rejected), DEFAULTS)


def test_the_sandbox_writes_only_fixed_names(zips: Any, tmp_path: Path) -> None:
    output = tmp_path / "out"
    output.mkdir()

    run(sample(zips), output, DEFAULTS)

    assert sorted(item.name for item in output.iterdir()) == [PROGRESS_FILE, RESULTS_FILE]
    assert json.loads((output / PROGRESS_FILE).read_text()) == {"processed": 3, "total": 3}


def test_a_rejected_archive_produces_a_rejection_result(zips: Any, tmp_path: Path) -> None:
    archive = zips.write(zips.build([zips.Entry("../evil.py", b"x")]), name="archive.zip")

    results = run(archive, tmp_path, DEFAULTS)

    parsed = parse_results((tmp_path / RESULTS_FILE).read_bytes(), DEFAULTS)
    assert results["status"] == parsed.status == "rejected"
    assert parsed.error_code == "archive_unsafe_path"


def minimal_environment() -> dict[str, str]:
    return {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if sys.platform == "win32" else {}


def test_the_command_line_entry_point_runs_isolated(zips: Any, tmp_path: Path) -> None:
    output = tmp_path / "out"
    output.mkdir()
    command = [
        sys.executable,
        "-I",
        "-m",
        "codeatlas_analysis.sandbox",
        "--archive",
        str(sample(zips)),
        "--output",
        str(output),
        "--limits",
        json.dumps(DEFAULTS.to_dict()),
        "--cpu-seconds",
        "60",
        "--memory-bytes",
        str(1024**3),
    ]

    finished = subprocess.run(  # noqa: S603 - our own interpreter and module
        command, env=minimal_environment(), capture_output=True, timeout=60, check=False
    )

    assert finished.returncode == 0, finished.stderr
    assert parse_results((output / RESULTS_FILE).read_bytes(), DEFAULTS).status == "ok"


@pytest.mark.skipif(sys.platform == "win32", reason="resource limits exist on POSIX only")
def test_resource_limits_are_lowered_for_good() -> None:
    script = "\n".join(
        [
            "import resource",
            "from codeatlas_analysis.sandbox import apply_resource_limits",
            "apply_resource_limits(30, 512 * 1024 * 1024)",
            "print(resource.getrlimit(resource.RLIMIT_AS),",
            "      resource.getrlimit(resource.RLIMIT_CPU),",
            "      resource.getrlimit(resource.RLIMIT_CORE))",
            "try:",
            "    resource.setrlimit(resource.RLIMIT_AS, (2**40, 2**40))",
            "except ValueError:",
            "    print('raise refused')",
        ]
    )

    finished = subprocess.run(  # noqa: S603 - our own interpreter
        [sys.executable, "-I", "-c", script],
        env={},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert finished.returncode == 0, finished.stderr
    assert "(536870912, 536870912) (30, 30) (0, 0)" in finished.stdout
    assert "raise refused" in finished.stdout
