# Local development

These steps were run on Windows 11 (PowerShell 5.1 and Git Bash) on 2026-12-11. They should also
work on macOS and Linux with the `bash` variants, but that hasn't been verified yet; CI (Linux)
will be the first check once the repository is pushed.

## 1. Prerequisites

| Tool | Version used | Notes |
|---|---|---|
| Git | 2.53 | The repository enforces LF line endings through `.gitattributes` |
| Docker Desktop (or Docker Engine) | 29.10 with Compose v5.8 | Runs PostgreSQL, Mailpit, Caddy, the API, the worker and the Python tests |
| Node.js | 26.15 LTS (24+ supported; 26 LTS used in CI) | Keep to the latest LTS release for security fixes (`winget upgrade OpenJS.NodeJS.LTS`) |
| pnpm | 12.25 | The version is pinned in `package.json` (`packageManager`) |
| uv | 0.13.12 | Installs the native Python tools (Ruff, mypy) |
| Python | 3.14 | Found or installed by uv; containers use 3.14.11 |

## 2. First-time setup

PowerShell:

```powershell
Copy-Item .env.example .env
pnpm install
uv sync
pnpm infra:up
```

bash:

```bash
cp .env.example .env
pnpm install
uv sync
pnpm infra:up
```

`.env` holds local-only placeholder values (database role passwords, the CSRF key); they never
leave your machine, and `.env` is ignored by Git. If you created `.env` before Milestone 3, copy it
again from `.env.example`: the stack now needs the `CODEATLAS_DB_*_PASSWORD` and
`CODEATLAS_CSRF_SECRET` variables.

`pnpm infra:up` builds the backend image (`codeatlas-backend:dev`) the first time, then starts
PostgreSQL, runs the one-off `migrate` service, starts Mailpit, the API, the worker and Caddy, and
waits until they're healthy. Check them with:

```powershell
docker compose --env-file .env -f infra/compose/compose.yaml ps
```

Then start the web app and open <http://localhost:8090>:

```powershell
pnpm dev:web
```

The foundation page shows "API reachable (version 0.1.0)" when the browser can reach the API
through Caddy.

## 3. What runs where

| Process | Runs | Why |
|---|---|---|
| Next.js dev server | Natively, on 127.0.0.1:3000 | Fast reloads; Caddy reaches it through `host.docker.internal` |
| API (uvicorn) and worker | Containers, source bind-mounted at `/workspace` | Matches production and CI; required on machines with Smart App Control ([ADR-0016](../architecture/decisions/0016-backend-in-containers-for-development.md)) |
| Python tests, import-linter, OpenAPI export, pip-audit | `backend-tools` container | Same reason |
| Ruff and mypy | Natively, through uv | Fast; not affected by Smart App Control |
| Database setup and migrations (`migrate`) | One-off container before the API and worker start | Creates the database roles, makes `codeatlas_owner` the database owner and upgrades the schema; running it again changes nothing |
| PostgreSQL 18, Mailpit, Caddy | Containers | Infrastructure |

The API reloads when Python files change (polling across the bind mount, so allow a second or
two); the worker doesn't, so restart it after changing code it runs
(`docker compose --env-file .env -f infra/compose/compose.yaml restart worker`). Rebuild the image
after changing Python dependencies: `pnpm infra:up` does it automatically.

### Database roles

| Role | Used by |
|---|---|
| `codeatlas` (`POSTGRES_USER`) | Superuser from the PostgreSQL image; used only by the `migrate` service and by the tests to create throwaway databases |
| `codeatlas_owner` | Owns the database and runs migrations |
| `codeatlas_app` | The API |
| `codeatlas_worker` | The worker |

None of the three CodeAtlas roles is a superuser or can bypass row-level security; each has only
the privileges its process needs ([DATA_MODEL §3.5](../architecture/DATA_MODEL.md#35-database-roles-and-privileges)).

### Migrations

The `migrate` service applies migrations on every `pnpm infra:up`. To run Alembic commands by hand,
use the same container:

```powershell
docker compose --env-file .env -f infra/compose/compose.yaml run --rm --no-deps migrate python -m codeatlas.db.migrate current
```

`upgrade [revision]`, `downgrade <revision>` and `check` (fails if the models and migrations
differ) work the same way. New migrations are written with
`python -m codeatlas.db.migrate revision -m "message"` against a scratch database, then reviewed as
SQL before they're committed.

### Email

The worker sends verification and password-reset emails through Mailpit, which catches everything:
open <http://localhost:8025> to read them. The links point to the configured public URL
(`CODEATLAS_PUBLIC_BASE_URL`); the pages that consume them arrive with the dashboard in a later
milestone.

### File storage

Uploaded archives (`.data/blobs`) and scratch space for upload spooling and sandbox runs
(`.data/work`) live inside the repository, which is on D: on the development machine, so large
temporary files never land on the system drive or in Docker's disk image. `.data/` is ignored by
Git. Scratch directories are removed when each upload or analysis ends, and the worker sweeps any
left behind by a crash. To clear stored archives, stop the stack first
(`pnpm infra:down`), then delete `.data/blobs`.

### Background jobs

The worker claims analysis, archive-expiry and purge jobs from PostgreSQL and runs each analysis in
a sandboxed child process inside its container. Watch it with:

```powershell
docker compose --env-file .env -f infra/compose/compose.yaml logs -f worker
```

It doesn't reload code by itself: restart it after changing anything it runs.

### Sign-up limit

The local stack allows 100 sign-ups per IP address per hour instead of 10, because development and
the end-to-end tests create many accounts from one address. Set
`CODEATLAS_RATE_LIMIT_SIGNUP_PER_IP` in `.env` to change it.

### Optional AI explanations

Off by default (`CODEATLAS_AI_PROVIDER=disabled`): the product works fully without them. To try
the flow without any network requests or cost, set `CODEATLAS_AI_PROVIDER=mock` in `.env` and
restart the API and the worker; then, as a workspace owner, open the workspace's Settings, accept
the disclosure and turn AI explanations on, and use "Explain with AI" on a parsed file. A real
provider needs a key that only the operator sets, and every request costs money: see
[docs/privacy/AI.md](../privacy/AI.md) before you do.

## 4. Ports

All host ports bind to 127.0.0.1 and can be changed in `.env`.

| Port | Service | Variable |
|---|---|---|
| 8090 | Edge proxy (open this in the browser) | `CODEATLAS_EDGE_PORT` |
| 8100 | API, direct (debugging only) | `CODEATLAS_API_DEBUG_PORT` |
| 5433 | PostgreSQL | `CODEATLAS_POSTGRES_PORT` |
| 8025 | Mailpit web UI | `CODEATLAS_MAILPIT_UI_PORT` |
| 1025 | Mailpit SMTP | `CODEATLAS_MAILPIT_SMTP_PORT` |
| 3000 | Next.js dev server (host) | `CODEATLAS_WEB_UPSTREAM` tells Caddy where it is |

## 5. Checks

| Command | Runs |
|---|---|
| `pnpm lint:py` | `ruff format --check`, `ruff check`, `mypy` (strict) |
| `pnpm test:py` | `lint-imports` and `pytest` in the backend container; database tests create, migrate and drop their own throwaway database on the Compose PostgreSQL, so local data is untouched |
| `docker compose --env-file .env -f infra/compose/compose.yaml run --rm --no-deps -e CODEATLAS_UPDATE_GOLDEN=1 backend-tools python -m pytest analysis/tests` | Rewrites the analysis golden files after a deliberate change; review every changed line before committing ([ANALYSIS §7](../architecture/ANALYSIS.md#7-verification)) |
| `pnpm check:web` | `prettier --check`, `eslint --max-warnings=0`, `tsc --noEmit`, `vitest run`, `next build` |
| `pnpm check` | All three |
| `pnpm openapi` | Regenerates `apps/web/openapi.json` and `apps/web/src/lib/api/schema.d.ts`; commit both |
| `pnpm test:e2e` | Playwright against <http://localhost:8090>; needs the stack, and starts the web dev server if it isn't running |

Tests marked `db` need PostgreSQL: `CODEATLAS_TEST_ADMIN_URL` (a superuser URL) and the three
`CODEATLAS_DB_*_PASSWORD` variables, which the `backend-tools` container gets from `.env`. Without
them the tests are skipped, except in CI (`CI` set), where they fail instead.

### End-to-end tests and browsers

The end-to-end tests drive a real browser against the stack through Caddy: the session cookie,
CSRF protection, a cross-site request (from `http://127.0.0.1:8090`, which is another site than
`localhost`), password reset and email verification through the worker and Mailpit's API, the
primary journey through the interface (sign up, create a project, upload, explore every analysis
view) with axe-core accessibility checks in light and dark mode and at phone width, and the
Content Security Policy and repository-content XSS checks.
They need the stack (`pnpm infra:up`); Playwright starts the web dev server itself when nothing
answers on port 3000, and reuses one you already run. Each run creates uniquely named accounts in
the local database.

CI uses Playwright's bundled Chromium. Locally, either use an installed browser:

```powershell
$env:E2E_BROWSER_CHANNEL = "msedge"; pnpm test:e2e
```

or download Playwright's Chromium (about 150–300 MB, stored under your user profile):

```powershell
pnpm --filter @codeatlas/web exec playwright install chromium
```

## 6. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `An Application Control policy has blocked this file` | Windows Smart App Control blocks unsigned executables and DLLs, including uv's console-script launchers and some compiled Python extensions. Use the documented commands (Python tools run as `python -m …` or in containers). |
| `Bind for 127.0.0.1:… failed: port is already allocated` | Another program uses that port. Change the port variable in `.env` and run `pnpm infra:up` again. |
| An upload stays at "Waiting for a worker" | The worker isn't running or runs old code: `docker compose … ps`, then restart the `worker` service after changing backend code. |
| The page says "API unreachable" | Check `docker compose … ps` (the API must be healthy) and that you opened port 8090 (the edge), not 3000. |
| `Cannot connect to the Docker daemon` | Start Docker Desktop. |
| `pnpm infra:up` fails with `set CODEATLAS_DB_OWNER_PASSWORD in .env` (or another variable) | `.env` predates Milestone 3: copy `.env.example` to `.env` again. |
| The API is unhealthy and `/api/readyz` reports `migrations: SchemaOutOfDateError` | The database is behind the code: run `pnpm infra:up`, which runs the `migrate` service. |
| Sign-up answers `429` locally | The sign-up limit for your address is used up for this hour; raise `CODEATLAS_RATE_LIMIT_SIGNUP_PER_IP` in `.env` or wait. |
| A job stays `queued` | The worker isn't running or still runs old code: check `docker compose … ps` and restart the worker. Two analyses per workspace run at once; the rest wait. |
| An upload answers `422` with an `archive_…` code | The archive broke one of the upload rules; the table in [docs/api](../api/README.md#archive-limits-prd-9) lists them. |
| Sign-in answers `429` with `sign_in_locked` | 100 consecutive failed sign-ins for that address: reset the password (the email arrives in Mailpit). Shorter waits (`rate_limited`) end after the `Retry-After` seconds. |
| `pnpm install` reports an unmet `eslint` peer | Expected: `eslint-plugin-import`, `eslint-plugin-jsx-a11y` and `eslint-plugin-react` declare peers only up to ESLint 9, while Next.js documents ESLint 10 support for `eslint-config-next` 16.4+. Linting runs cleanly. |
| pnpm refuses a just-published version | pnpm 12 waits one day (`minimumReleaseAge`) before installing new releases; this is deliberate. |
| `pnpm install` fails with `ERR_PNPM_IGNORED_BUILDS` | A new dependency wants to run an install script. Review it, then allow it explicitly under `allowBuilds` in `pnpm-workspace.yaml`. |

### Reset the local database

This deletes all local data in the Compose PostgreSQL volume; the next `pnpm infra:up` creates
the roles and schema again:

```powershell
docker compose --env-file .env -f infra/compose/compose.yaml down --volumes
```

## 7. Privacy notes

- The GitHub integration stays off until you register your own GitHub App and put its values in
  `.env` ([setup](../integrations/GITHUB.md)). GitHub can't deliver webhooks to `localhost`;
  locally, import commits and analyze pull requests on request instead.

- Next.js sends anonymous telemetry unless `NEXT_TELEMETRY_DISABLED=1` is set; CI sets it.
- `pnpm audit` and `pip-audit` send the list of dependency names and versions to their advisory
  services; no source code is sent.
