"""Running the analysis sandbox as a child process (ADR-0010).

The child gets an empty environment (no database URL, keys or tokens), the archive and an output
directory, and lowers its own resource limits on Linux. Here the worker enforces a wall-clock
deadline on every platform, calls back between waits so the job's lease and progress stay fresh
(and a cancellation can stop the child), and kills the child's whole process group when it has to
stop it. The child's output streams are discarded: they could echo untrusted content into logs.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from codeatlas_analysis.archive import ArchiveLimits
from codeatlas_analysis.sandbox import OUTPUT_LIMIT_BYTES, PROGRESS_FILE, RESULTS_FILE

PROGRESS_LIMIT_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Progress:
    processed: int
    total: int


class SandboxTimeoutError(Exception):
    pass


class SandboxCrashedError(Exception):
    def __init__(self, exit_code: int) -> None:
        super().__init__(f"the sandbox exited with code {exit_code}")
        self.exit_code = exit_code


if sys.platform == "win32":

    def sandbox_environment() -> dict[str, str]:
        """Only what Windows needs to start Python: nothing of the worker's."""
        return {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows")}

else:

    def sandbox_environment() -> dict[str, str]:
        """Nothing of the worker's: no database URL, keys or tokens."""
        return {}


def make_worker_undumpable() -> None:
    """On Linux, stop same-user processes (such as the sandbox) from reading this process's memory
    or environment through /proc or ptrace."""
    if sys.platform == "linux":
        import ctypes

        pr_set_dumpable = 4
        ctypes.CDLL(None).prctl(pr_set_dumpable, 0, 0, 0, 0)


def read_progress(output: Path) -> Progress | None:
    try:
        raw = (output / PROGRESS_FILE).read_bytes()[:PROGRESS_LIMIT_BYTES]
        data = json.loads(raw)
        processed, total = data["processed"], data["total"]
    except OSError, ValueError, KeyError, TypeError:
        return None
    if type(processed) is int and type(total) is int and 0 <= processed <= total:
        return Progress(processed, total)
    return None


def _stop(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        process.kill()
    else:  # the whole group, even after a normal exit: nothing the child started may outlive it
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_sandbox(
    archive: Path,
    output: Path,
    limits: ArchiveLimits,
    *,
    timeout_seconds: float,
    memory_bytes: int,
    tick_seconds: float,
    on_tick: Callable[[Progress | None], None],
) -> bytes:
    """Run the sandbox and return its results file. ``on_tick`` may raise to stop the child."""
    output.mkdir()
    command = [
        sys.executable,
        "-I",
        "-m",
        "codeatlas_analysis.sandbox",
        "--archive",
        str(archive),
        "--output",
        str(output),
        "--limits",
        json.dumps(limits.to_dict()),
        "--cpu-seconds",
        str(int(timeout_seconds)),
        "--memory-bytes",
        str(memory_bytes),
    ]
    process = subprocess.Popen(  # noqa: S603 - our interpreter, our module, no shell
        command,
        env=sandbox_environment(),
        cwd=output,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=sys.platform != "win32",
    )
    deadline = time.monotonic() + timeout_seconds
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SandboxTimeoutError
            try:
                process.wait(timeout=min(tick_seconds, remaining))
                break
            except subprocess.TimeoutExpired:
                on_tick(read_progress(output))
    finally:
        _stop(process)
    if process.returncode != 0:
        raise SandboxCrashedError(process.returncode)
    results = output / RESULTS_FILE
    if not results.is_file() or results.stat().st_size > OUTPUT_LIMIT_BYTES:
        raise SandboxCrashedError(process.returncode)
    return results.read_bytes()
