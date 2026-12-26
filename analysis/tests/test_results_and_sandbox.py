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

from codeatlas_analysis.archive import ArchiveLimits
from codeatlas_analysis.engine import analyze_archive
from codeatlas_analysis.results import (
    RESULTS_SCHEMA_VERSION,
    TABLES,
    InvalidResultsError,
    build_results,
    canonical_json,
    parse_results,
)
from codeatlas_analysis.sandbox import CONTENTS_DIRECTORY, PROGRESS_FILE, RESULTS_FILE, run

DEFAULTS = ArchiveLimits()


def sample(zips: Any) -> Path:
    entry = zips.Entry
    return Path(
        zips.write(
            zips.build(
                [
                    entry(
                        "b.py",
                        b"import a\n\n\nclass B(a.A):\n    def run(self):\n        return a.go()\n",
                    ),
                    entry("a.py", b"class A:\n    pass\n\n\ndef go():\n    return 1\n"),
                    entry("link", b"x", mode=stat.S_IFLNK | 0o777),
                    entry("broken.py", b"def (:\n"),
                ]
            ),
            name="archive.zip",
        )
    )


def results_of(zips: Any) -> dict[str, Any]:
    return build_results(analyze_archive(sample(zips), DEFAULTS))


def test_results_parse_back_with_a_stable_digest(zips: Any) -> None:
    raw = canonical_json(results_of(zips))

    parsed = parse_results(raw, DEFAULTS)

    assert parsed.status == "ok"
    assert [item["path"] for item in parsed.files] == ["a.py", "b.py", "broken.py", "link"]
    assert parsed.stats["statuses"] == {"analyzed": 2, "parse_error": 1, "skipped_not_regular": 1}
    assert (parsed.stats["symbols"], parsed.stats["edges"], parsed.stats["references"]) == (4, 1, 2)
    assert parsed.digest == hashlib.sha256(raw).hexdigest()
    assert parse_results(canonical_json(results_of(zips)), DEFAULTS).digest == parsed.digest


def symbols(results: dict[str, Any]) -> list[list[Any]]:
    rows: list[list[Any]] = results["symbols"]["rows"]
    return rows


TAMPERING: dict[str, Callable[[dict[str, Any]], None]] = {
    "extra field": lambda r: r.update(extra=1),
    "unknown status": lambda r: r.update(status="maybe"),
    "partial without truncation": lambda r: r.update(status="partial"),
    "older schema": lambda r: r.update(schema_version=1),
    "bad adapters": lambda r: r.update(adapters={"python": {"adapter": "1 2"}}),
    "unsafe path": lambda r: r["files"][0].update(path="../a.py"),
    "unsorted files": lambda r: r["files"].reverse(),
    "bad digest": lambda r: r["files"][0].update(sha256="nothex"),
    "special entry with a digest": lambda r: r["files"][3].update(sha256="0" * 64),
    "size over the entry limit": lambda r: r["files"][0].update(size=DEFAULTS.max_entry_bytes + 1),
    "boolean size": lambda r: r["files"][0].update(size=True),
    "unknown file status": lambda r: r["files"][0].update(status="fine"),
    "parsed file without lines": lambda r: r["files"][0].update(lines=None),
    "lines for a skipped file": lambda r: r["files"][3].update(
        lines={"code": 1, "comment": 0, "blank": 0, "approximate": False}
    ),
    "unsupported language parsed": lambda r: r["files"][0].update(language="cobol"),
    "fan-in beyond the file count": lambda r: r["files"][0].update(fan_in=99),
    "other columns": lambda r: r["symbols"].update(columns=["key"]),
    "short row": lambda r: symbols(r)[0].pop(),
    "repeated symbol key": lambda r: symbols(r).append(list(symbols(r)[0])),
    "unknown parent": lambda r: symbols(r)[1].__setitem__(2, "f" * 32),
    "symbol in a skipped file": lambda r: symbols(r)[0].__setitem__(1, 3),
    "unknown symbol kind": lambda r: symbols(r)[0].__setitem__(3, "widget"),
    "range ending early": lambda r: symbols(r)[0].__setitem__(11, 0),
    "oversized signature": lambda r: symbols(r)[0].__setitem__(6, "x" * 600),
    "resolved edge without a target": lambda r: r["edges"]["rows"][0].__setitem__(7, None),
    "external name on a resolved edge": lambda r: r["edges"]["rows"][0].__setitem__(8, "pkg"),
    "edge to a missing file": lambda r: r["edges"]["rows"][0].__setitem__(7, 99),
    "reference from nowhere": lambda r: r["references"]["rows"][0].__setitem__(0, "0" * 32),
    "unresolved reference with a target": lambda r: r["references"]["rows"][0].__setitem__(
        6, "unresolved"
    ),
    "unknown diagnostic code": lambda r: r["diagnostics"]["rows"][0].__setitem__(2, "oops"),
    "column without a line": lambda r: r["diagnostics"]["rows"][0].__setitem__(4, None),
    "summary that lies": lambda r: r["summary"].update(symbols=999),
    "statuses that lie": lambda r: r["summary"].update(statuses={}),
}


@pytest.mark.parametrize("problem", sorted(TAMPERING))
def test_results_outside_the_schema_are_refused(zips: Any, problem: str) -> None:
    results = results_of(zips)
    TAMPERING[problem](results)

    with pytest.raises(InvalidResultsError):
        parse_results(canonical_json(results), DEFAULTS)


def test_garbage_and_unknown_error_codes_are_refused() -> None:
    tables = {name: {"columns": list(columns), "rows": []} for name, columns in TABLES.items()}
    rejected: dict[str, Any] = {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "analyzer_version": "0.2.0",
        "adapters": {"python": {"adapter": "1"}},
        "status": "rejected",
        "error": {"code": "archive_exploded", "message": "?"},
        "summary": None,
        "files": [],
        **tables,
    }
    with pytest.raises(InvalidResultsError):
        parse_results(b"\xff not json", DEFAULTS)
    with pytest.raises(InvalidResultsError):
        parse_results(b"[" * 100_000, DEFAULTS)
    with pytest.raises(InvalidResultsError):
        parse_results(canonical_json(rejected), DEFAULTS)


def test_the_sandbox_writes_only_fixed_names(zips: Any, tmp_path: Path) -> None:
    output = tmp_path / "out"
    output.mkdir()

    run(sample(zips), output, DEFAULTS)

    assert sorted(item.name for item in output.iterdir()) == [
        CONTENTS_DIRECTORY,
        PROGRESS_FILE,
        RESULTS_FILE,
    ]
    # Parsed files' bytes, each named by the SHA-256 of its content: never by an archive name.
    contents = sorted((output / CONTENTS_DIRECTORY).iterdir())
    assert len(contents) == 3  # a.py, b.py and broken.py; the link isn't read
    for item in contents:
        assert hashlib.sha256(item.read_bytes()).hexdigest() == item.name
    assert json.loads((output / PROGRESS_FILE).read_text()) == {"processed": 4, "total": 4}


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
            "import os",
            "try:",
            "    os.fork()",
            "except BlockingIOError:",
            "    print('fork refused')",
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
    assert "fork refused" in finished.stdout
