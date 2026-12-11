"""The versioned results file the sandbox writes and the worker reads (ADR-0010).

The worker treats the file as untrusted output of a process that read hostile input:
``parse_results`` accepts only the exact schema, within the limits, with every path re-validated,
before anything reaches the database. Results are serialized canonically, so the same archive and
analyzer version always produce the same digest (PRD NFR-DET-1).
"""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from codeatlas_analysis import __version__
from codeatlas_analysis.archive import (
    ArchiveError,
    ArchiveLimits,
    ArchiveRejectedError,
    EntryDiagnostic,
    FileRecord,
    Inventory,
    normalize_path,
)

RESULTS_SCHEMA_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_MESSAGE = 300


class InvalidResultsError(Exception):
    """The results file doesn't match the schema or the limits."""


@dataclass(frozen=True, slots=True)
class ArchiveResults:
    status: str  # "ok" or "rejected"
    analyzer_version: str
    error_code: ArchiveError | None
    error_message: str | None
    files: list[FileRecord]
    directories: int
    total_bytes: int
    skipped: dict[str, int]
    digest: str  # SHA-256 of the canonical serialization

    @property
    def stats(self) -> dict[str, Any]:
        return {
            "files": len(self.files),
            "directories": self.directories,
            "bytes": self.total_bytes,
            "skipped": dict(self.skipped),
        }


def canonical_json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _skipped(files: list[FileRecord]) -> dict[str, int]:
    counts = Counter(record.diagnostic.value for record in files if record.diagnostic is not None)
    return dict(sorted(counts.items()))


def inventory_results(inventory: Inventory) -> dict[str, Any]:
    return {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "analyzer_version": __version__,
        "status": "ok",
        "error": None,
        "summary": {
            "files": len(inventory.files),
            "directories": inventory.directories,
            "bytes": inventory.total_bytes,
            "skipped": _skipped(inventory.files),
        },
        "files": [
            {
                "path": record.path,
                "size": record.size,
                "sha256": record.sha256,
                "diagnostic": record.diagnostic.value if record.diagnostic else None,
            }
            for record in inventory.files
        ],
    }


def rejected_results(error: ArchiveRejectedError) -> dict[str, Any]:
    return {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "analyzer_version": __version__,
        "status": "rejected",
        "error": {"code": error.code.value, "message": error.message},
        "summary": None,
        "files": [],
    }


# ---------------------------------------------------------------- parsing (worker side)


def _expect(condition: bool, problem: str) -> None:
    if not condition:
        raise InvalidResultsError(problem)


def _int(value: Any, *, maximum: int) -> int:
    _expect(type(value) is int and 0 <= value <= maximum, "an integer is out of range")
    return int(value)


def _exact_keys(value: Any, keys: set[str], what: str) -> dict[str, Any]:
    _expect(isinstance(value, dict) and set(value) == keys, f"{what} has unexpected fields")
    return dict(value)


def _parse_file(value: Any, index: int, limits: ArchiveLimits) -> FileRecord:
    item = _exact_keys(value, {"path", "size", "sha256", "diagnostic"}, "a file")
    path = item["path"]
    _expect(isinstance(path, str), "a path isn't text")
    try:
        _expect(normalize_path(path, index, limits) == path, "a path isn't normalized")
    except ArchiveRejectedError as exc:
        raise InvalidResultsError("a path is unsafe") from exc
    size = _int(item["size"], maximum=limits.max_total_bytes)
    digest = item["sha256"]
    diagnostic = item["diagnostic"]
    if diagnostic is None:
        _expect(isinstance(digest, str) and _SHA256.fullmatch(digest) is not None, "a bad digest")
        _expect(size <= limits.max_entry_bytes, "a read file is over the entry limit")
        return FileRecord(path, size, digest, None)
    _expect(diagnostic in set(EntryDiagnostic), "an unknown diagnostic")
    _expect(digest is None, "a skipped file has a digest")
    return FileRecord(path, size, None, EntryDiagnostic(diagnostic))


def parse_results(raw: bytes, limits: ArchiveLimits) -> ArchiveResults:
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidResultsError("the results aren't JSON") from exc
    top = _exact_keys(
        data,
        {"schema_version", "analyzer_version", "status", "error", "summary", "files"},
        "the results",
    )
    _expect(top["schema_version"] == RESULTS_SCHEMA_VERSION, "an unsupported schema version")
    version = top["analyzer_version"]
    _expect(isinstance(version, str) and 0 < len(version) <= 64, "a bad analyzer version")
    digest = hashlib.sha256(canonical_json(data)).hexdigest()

    if top["status"] == "rejected":
        error = _exact_keys(top["error"], {"code", "message"}, "the error")
        _expect(error["code"] in set(ArchiveError), "an unknown error code")
        message = error["message"]
        _expect(isinstance(message, str) and len(message) <= _MAX_MESSAGE, "a bad error message")
        _expect(top["summary"] is None and top["files"] == [], "a rejection with results")
        return ArchiveResults(
            status="rejected",
            analyzer_version=version,
            error_code=ArchiveError(error["code"]),
            error_message=message,
            files=[],
            directories=0,
            total_bytes=0,
            skipped={},
            digest=digest,
        )

    _expect(top["status"] == "ok" and top["error"] is None, "an unknown status")
    summary = _exact_keys(top["summary"], {"files", "directories", "bytes", "skipped"}, "summary")
    raw_files = top["files"]
    _expect(isinstance(raw_files, list) and len(raw_files) <= limits.max_entries, "too many files")
    files = [_parse_file(item, index, limits) for index, item in enumerate(raw_files, start=1)]
    paths = [record.path for record in files]
    _expect(paths == sorted(paths) and len(set(paths)) == len(paths), "files aren't sorted")
    total = _int(summary["bytes"], maximum=limits.max_total_bytes)
    _expect(_int(summary["files"], maximum=limits.max_entries) == len(files), "a wrong count")
    _expect(summary["skipped"] == _skipped(files), "wrong skipped counts")
    _expect(
        sum(record.size for record in files if record.diagnostic is None) <= total,
        "file sizes exceed the total",
    )
    return ArchiveResults(
        status="ok",
        analyzer_version=version,
        error_code=None,
        error_message=None,
        files=files,
        directories=_int(
            summary["directories"], maximum=limits.max_entries * limits.max_path_depth
        ),
        total_bytes=total,
        skipped=dict(summary["skipped"]),
        digest=digest,
    )
