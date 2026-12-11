# ADR-0016: Run the Python backend in Linux containers during development

- **Status:** Accepted — approved by the owner on 2026-12-11 (proposed in Milestone 2).
  Supersedes the development topology in [ADR-0005](0005-same-origin-edge-proxy.md).
- **Date:** 2026-12-11

## Context

ADR-0005 planned to run uvicorn and the worker natively on the Windows host, with only
infrastructure in Docker. While setting up Milestone 2, the development machine turned out to have
**Smart App Control in enforcing mode** (`HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy`,
`VerifiedAndReputablePolicyState = 1`). It blocks unsigned or low-reputation executables and DLLs.
Measured on 2026-12-11:

| Component | Result |
|---|---|
| Console-script launchers uv generates in `.venv\Scripts` (`mypy.exe`, `pytest.exe`, `uvicorn.exe`, `codeatlas-*.exe`, …) | Blocked (all `NotSigned`) |
| SQLAlchemy 2.1 compiled extension `_immutabledict_cy` | Blocked; `DISABLE_SQLALCHEMY_CEXT_RUNTIME` doesn't avoid the import |
| psycopg binary implementation | Not loadable; the pure-Python fallback needs a system `libpq`, which isn't installed |
| import-linter's Rust extension (`grimp._rustgrimp`) | Blocked |
| `python.exe`, `ruff.exe` (signed), pydantic-core, mypy's compiled modules | Allowed |
| Node.js native modules (Rolldown, Next.js SWC), Microsoft Edge | Allowed |

Smart App Control has no per-application allowlist. Turning it off would weaken a security control
on the owner's machine, which is the owner's decision, not a build step.

## Options considered

1. **Ask the owner to turn off Smart App Control.** Restores native development; trades away a
   platform security control.
2. **Run the backend in WSL 2.** Works, but adds a second environment to install and maintain,
   with slow file access to the Windows checkout.
3. **Run the backend in Docker containers with the source bind-mounted** (chosen). Docker is
   already required for PostgreSQL and Caddy, and Linux containers match production and CI.
4. **Pure-Python fallbacks** (deleting compiled extensions, installing a system libpq): fragile
   and undone by every reinstall.

## Decision

- An image `codeatlas-backend:dev` (`infra/docker/backend.Dockerfile`, Python 3.14.11, uv 0.13.12)
  holds the locked dependencies in `/opt/venv`. The repository is bind-mounted at `/workspace`,
  and workspace packages are installed in editable mode, so code changes apply without rebuilding.
- The Compose stack runs `api` (uvicorn with polling reload), `worker`, `postgres`, `mailpit` and
  `caddy`. Caddy routes `/api/*` to the `api` service on the Compose network and everything else
  to the Next.js dev server on the host.
- One-off Python tooling (pytest, import-linter, OpenAPI export, pip-audit) runs through the
  `backend-tools` service; `pnpm test:py` and `pnpm openapi` wrap it.
- Ruff and mypy keep running natively, because they're allowed and fast; they don't import the
  blocked extensions.
- Development ports default to 8090 (edge), 8100 (API debug), 5433 (PostgreSQL), because 8000 and
  8080 were already used by other local containers. All are configurable in `.env` and bound to
  127.0.0.1.
- Local end-to-end tests may use the installed, Microsoft-signed Edge
  (`E2E_BROWSER_CHANNEL=msedge`) instead of downloading Playwright's Chromium build; CI uses the
  bundled Chromium.
- On machines without such restrictions, the backend can still run natively
  (`uv run python -m codeatlas.api`); the containers are the supported default.

## Consequences

- Docker is required for backend development and Python tests.
- The image must be rebuilt when `uv.lock` changes (`pnpm infra:up` rebuilds automatically).
- Development now matches production and CI more closely (Linux, Python 3.14.11).
- Native Python on this machine is only used for Ruff and mypy (Python 3.14.2).
- File-change detection across the Windows bind mount uses polling, which is slower than native
  file events but reliable.

## Verification

- 2026-12-11: image built; `lint-imports` (2 contracts kept) and 37 pytest tests passed in the
  container against PostgreSQL 18.7, with all warnings treated as errors; the stack came up
  healthy; the page served through Caddy reached the API; two Playwright smoke tests passed in
  Edge.
