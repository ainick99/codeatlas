"""Scratch directories for upload spooling and sandbox runs.

They live under ``work_root`` (``.data/work`` in the repository in development), next to the
blobs rather than in the system's temporary directory, and are removed when the work ends. A
process that dies mid-way can't clean up, so workers also sweep directories older than any job
could run.
"""

import logging
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger("codeatlas.storage.scratch")

PREFIXES = ("upload-", "analysis-", "github-")


@contextmanager
def scratch_directory(root: Path, prefix: str) -> Iterator[Path]:
    if prefix not in PREFIXES:
        msg = f"unknown scratch prefix {prefix!r}"
        raise ValueError(msg)
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=prefix, dir=root))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            logger.warning("scratch directory left behind; the sweep will remove it")


def sweep_stale(root: Path, older_than_seconds: float) -> int:
    """Remove scratch directories untouched for longer than any job can run."""
    if not root.is_dir():
        return 0
    cutoff = time.time() - older_than_seconds
    removed = 0
    for path in root.iterdir():
        if path.is_dir() and path.name.startswith(PREFIXES) and path.stat().st_mtime < cutoff:
            shutil.rmtree(path, ignore_errors=True)
            removed += not path.exists()
    return removed
