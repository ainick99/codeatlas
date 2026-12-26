"""Sandbox entry point (ADR-0010): ``python -I -m codeatlas_analysis.sandbox``.

The worker starts this in a child process with an empty environment and the archive as the only
input. On Linux the child lowers its own resource limits, hard limits included so they can't be
raised again, before it reads anything. It writes ``progress.json`` while it works and
``results.json`` when it's done, both into the output directory under those fixed names, plus the
bytes of each parsed file as ``contents/<sha256>``, named by the hash of its content (the worker
checks the hash again). No file is ever named after an archive entry.

The child runs the whole pipeline (``engine``): it reads, classifies, parses and resolves, then
writes results schema version 2 (``results``).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from codeatlas_analysis.adapters import adapter_versions
from codeatlas_analysis.archive import ArchiveLimits, ArchiveRejectedError
from codeatlas_analysis.engine import analyze_archive
from codeatlas_analysis.results import build_results, canonical_json, rejected_results

RESULTS_FILE = "results.json"
CONTENTS_DIRECTORY = "contents"  # parsed files' bytes, each named by its SHA-256
PROGRESS_FILE = "progress.json"
OUTPUT_LIMIT_BYTES = 64 * 1024 * 1024
OPEN_FILES_LIMIT = 64
PROGRESS_EVERY = 200


def apply_resource_limits(cpu_seconds: int, memory_bytes: int) -> None:
    """Lower CPU time, address space, output size, open files, processes and core dumps (Linux only:
    Windows development hosts rely on the worker's wall-clock timeout)."""
    if sys.platform != "win32":
        import resource

        wanted = {
            resource.RLIMIT_CORE: 0,
            resource.RLIMIT_CPU: cpu_seconds,
            resource.RLIMIT_AS: memory_bytes,
            resource.RLIMIT_FSIZE: OUTPUT_LIMIT_BYTES,
            resource.RLIMIT_NOFILE: OPEN_FILES_LIMIT,
            resource.RLIMIT_NPROC: 0,  # no new processes or threads: the analysis needs none
        }
        for which, value in wanted.items():
            _, hard = resource.getrlimit(which)
            limit = value if hard == resource.RLIM_INFINITY else min(value, hard)
            resource.setrlimit(which, (limit, limit))


def _write(path: Path, data: Any) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(canonical_json(data))
    temporary.replace(path)


def run(archive: Path, output: Path, limits: ArchiveLimits) -> dict[str, Any]:
    last_reported = 0

    def report(done: int, total: int) -> None:
        nonlocal last_reported
        if done == total or done - last_reported >= PROGRESS_EVERY:
            last_reported = done
            _write(output / PROGRESS_FILE, {"processed": done, "total": total})

    contents = output / CONTENTS_DIRECTORY
    contents.mkdir(exist_ok=True)

    def keep_content(digest: str, data: bytes) -> None:
        # The name is the hash the engine computed while reading: hexadecimal, never a path.
        (contents / digest).write_bytes(data)

    try:
        analysis = analyze_archive(archive, limits, progress=report, content_sink=keep_content)
        results = build_results(analysis)
    except ArchiveRejectedError as exc:
        results = rejected_results(exc, adapter_versions())
    _write(output / RESULTS_FILE, results)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -I -m codeatlas_analysis.sandbox")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limits", required=True, help="ArchiveLimits as a JSON object")
    parser.add_argument("--cpu-seconds", type=int, required=True)
    parser.add_argument("--memory-bytes", type=int, required=True)
    args = parser.parse_args(argv)

    apply_resource_limits(args.cpu_seconds, args.memory_bytes)
    limits = ArchiveLimits.from_dict(json.loads(args.limits))
    run(args.archive, args.output, limits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
