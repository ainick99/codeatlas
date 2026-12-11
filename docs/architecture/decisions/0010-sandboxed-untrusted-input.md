# ADR-0010: Sandboxed processing of untrusted archives and source

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

Every uploaded archive, file name and source file is attacker-controlled. The plan requires
defenses against path traversal, absolute paths, symlinks, decompression bombs, malformed archives
and resource exhaustion; extraction only into isolated temporary storage; and never executing
uploaded code. Parsers (CPython's `ast`, tree-sitter's C runtime) are mature and fuzzed, but they
still run on hostile input.

## Options considered

1. **Parse inside the worker process:** simplest; a parser crash or hang takes the worker down,
   and an exploited parser runs next to database credentials.
2. **Child process per job with an empty environment and resource limits** (chosen for the MVP).
3. **A separate sandbox container per job or a sandbox service** (gVisor, Firecracker, or a
   dedicated container without secrets or network): strongest isolation; more infrastructure.
   Hardening option for Milestones 11 and 13.
4. **Parsers compiled to WebAssembly:** strong isolation inside one process; extra build complexity
   and less mature tooling for Python. Not now.

## Decision

**API (first line, cheap checks)**
- Stream the request body to a private temporary file, counting bytes and stopping at the limit;
  hash it.
- Check the ZIP signature; read the end-of-central-directory records (including ZIP64) ourselves
  and enforce entry-count and directory-size limits **before** `zipfile` parses the directory,
  because CPython's `zipfile` creates a `ZipInfo` object for every entry when it opens an archive.
- Validate entry names, flags (encryption), compression methods (Stored and Deflate only),
  declared sizes and ratios. Reject with stable codes (PRD §9). Only accepted archives are stored.

**Sandbox (second line, authoritative)**
- The worker downloads the archive into a fresh private temporary directory and starts
  `python -I -m codeatlas_analysis.sandbox` with the archive path, the output path and the limits as
  arguments. The child's environment contains only non-secret variables the operating system needs
  (for example `SYSTEMROOT` on Windows); no database URL, keys or tokens.
- The child lowers its own resource limits on Linux (CPU time, address space, file size, open
  files, no core dumps) before reading anything, so the limits can't be raised later. The worker
  enforces a wall-clock timeout on every platform and kills the child on expiry.
- On Linux the worker marks itself non-dumpable, so a same-user child can't read the worker's memory
  or environment through `/proc`.
- **No extraction by name.** The child reads entries from the archive one at a time into memory,
  counting actual decompressed bytes against per-entry and total caps (headers may lie). Repository
  paths exist only as validated logical paths in the results. File contents are written into the
  temporary directory under names derived from their SHA-256, never from the archive.
- Symlinks and special entries are never created or followed; nested archives are never opened.
- Nothing is executed: no imports of repository modules, no package managers, builds, hooks or
  `eval`; configuration files are parsed as data with size limits.
- The child writes one versioned results file. The worker validates it against the schema and the
  size and row caps before persisting, then deletes the temporary directory in a `finally` block.

**Production container hardening (Milestone 13):** non-root user, read-only root filesystem with a
size-capped temporary volume, no added capabilities, `no-new-privileges`, memory and CPU limits.

## Consequences

- A parser crash, hang or memory spike fails one job, not the worker.
- Path traversal, Windows reserved names, case collisions and symlink tricks can't reach the
  filesystem, because no file is ever created under an archive-supplied name (stronger than
  "extract into a temporary directory").
- Residual risk: an exploited memory-safety bug in a C parser runs as the worker's user inside the
  worker container. Mitigated by the empty environment, the non-dumpable parent and one job per
  worker process; the dedicated sandbox container (option 3) removes it and is evaluated in
  Milestone 11.
- Windows development hosts get timeouts but not resource limits; resource-limit tests run in
  Linux CI.

## Verification

- CPython 3.14 `Lib/zipfile/__init__.py` on the development machine: `_RealGetContents` loops over
  the central directory creating a `ZipInfo` per entry; `open()` raises `BadZipFile` for
  "Overlapped entries"; `ZIP_ZSTANDARD = 93` exists (excluded by our method allowlist).
- Sandbox behavior (empty environment, limits, timeouts) is verified by tests in Milestones 4 and 5.
