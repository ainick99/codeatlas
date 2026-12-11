# CodeAtlas Cloud Studio — Build Status

> Living progress log. Scope, rules and the prompt sequence live in
> [`CODEATLAS_BUILD_PLAN.md`](../CODEATLAS_BUILD_PLAN.md). Update this file at the
> end of every milestone and before any long pause or context reset.

**Last updated:** 2026-12-11
**Current state:** Milestone 4 (Prompt 4 — projects, secure ZIP ingestion, job queue) complete,
verified, reviewed and **approved by the owner on 2026-12-11** (decisions in §5 accepted, commit
approved); committed locally. Milestone 5 (analysis model and parser adapters) is next.
**Product features implemented:** accounts, sessions, account recovery, workspaces, members and
roles, as an API ([endpoints](api/README.md)); no product UI yet (Milestone 7).

---

## 1. What exists

| Item | State |
|---|---|
| Repository | Local Git repository on `main`: `f9538ad` (Milestones 0–2) and the Milestone 3 commit; nothing pushed; no remote |
| Product and architecture docs | PRD, system design, data model, threat model, 17 ADRs (all accepted) |
| Web app (`apps/web`) | Next.js 16.5.1 foundation page, health route, typed API client (now covering auth, account and workspace endpoints), unit tests, 7 E2E tests |
| Backend (`apps/backend`) | FastAPI app (health, readiness incl. migration check, request IDs, problem+json documented in OpenAPI, security headers, structured logs); `identity` (Argon2id passwords and policy, server-side sessions, CSRF tokens, rate limits and progressive delays, reset and verification tokens, email outbox, security events); `tenancy` (workspaces, memberships, role matrix); `audit` (append-only events); Alembic migration `0001` with forced row-level security, a last-owner trigger and least-privilege grants; worker delivering the email outbox |
| Analysis library (`analysis`) | Package skeleton (engine arrives in Milestone 5) |
| Infrastructure (`infra/`) | Backend Dockerfile, Compose stack (PostgreSQL 18.7, one-off `migrate`, Mailpit, Caddy, API, worker, tools), Caddyfile |
| Tooling | uv workspace and lockfile; pnpm workspace and lockfile; Ruff, mypy, pytest, import-linter, Prettier, ESLint, Vitest, Playwright, gitleaks config |
| CI | `.github/workflows/ci.yml` (python, web, api-contract, e2e, security jobs; python job now provisions the database roles), validated with actionlint, **not run** (no remote) |
| Developer docs | `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/operations/LOCAL_DEVELOPMENT.md`, `docs/api/README.md`, updated `CLAUDE.md` |

## 2. Environment inventory (updated 2026-12-11)

### Host

| Property | Value |
|---|---|
| OS | Windows 11 Pro 10.0.26300, x64 |
| Shells | Windows PowerShell 5.1 (primary); Git Bash available |
| CPU / RAM | 8 logical CPUs / 15.7 GB |
| Disk C: (system) | NTFS, about 13.9 GB free of 249.3 GB (end of Milestone 3); Docker data lives here: images 22.2 GB, volumes 4.8 GB, build cache 11.1 GB (2.8 GB reclaimable) |
| Disk D: (project) | NTFS, about 175 GB free |
| **Smart App Control** | **Enforcing** (`VerifiedAndReputablePolicyState = 1`): blocks unsigned or low-reputation executables and DLLs (see R15) |
| Windows long paths | `LongPathsEnabled = 0`; repo-local `core.longpaths = true` set |
| Developer Mode | Off |
| Docker | Desktop 29.10.1, Compose v5.8.1, **running** (started during Milestone 2) |

### Tooling

| Tool | Installed | Notes |
|---|---|---|
| Git | 2.53.0.windows.2 | Repo-local `core.autocrlf = false`; `.gitattributes` enforces LF |
| Node.js | **24.14.0** | Still lacks 6 security releases; Node 26 LTS is the CI target |
| pnpm | 12.25.1 | Pinned via `packageManager`; store on `D:\.pnpm-store\v11` |
| Python (native) | 3.14.2 | Used only for Ruff and mypy (Smart App Control) |
| Python (containers) | 3.14.11 | `python:3.14.11-slim` base image |
| uv | 0.13.12 | Native and in the image |
| Microsoft Edge | 158.0.4370.61 (signed) | Used for local Playwright runs |

## 3. Blockers and risks

| # | Issue | Status / handling |
|---|---|---|
| R1 | Docker engine not running | **Resolved:** Docker Desktop started in Milestone 2 |
| R2 | Little free space on C:, where Docker's data lives | Open. Milestone 2 added about 1.3 GB of images (backend 667 MB, PostgreSQL 449 MB, actionlint 102 MB, Caddy 92 MB, gitleaks 77 MB, Mailpit 63 MB). Moving Docker's disk image to D: remains recommended |
| R3 | Node 24.14.0 lacks security releases | Open; owner action (update to Node 26 LTS) |
| R4 | Native Python 3.14.2 behind 3.14.11 | Mitigated: services and tests run on 3.14.11 in containers |
| R5 | Windows long paths | Mitigated: repo-local `core.longpaths = true`; no long-path errors seen |
| R6 | `core.autocrlf = true` | **Resolved:** `.gitattributes` (LF) plus repo-local `core.autocrlf = false`; all 102 files to be committed are LF |
| R7 | Spaces in the project path | Handled: all scripts and Compose paths work; `docker run -v` needs PowerShell with the Windows path |
| R8, R9, R10, R12, R14 | Queue/driver choice, TypeScript pin, symlinks, MinIO, Next.js proxy limits | Resolved in design (Milestone 1) and implemented as designed |
| R11 | No GitHub remote | Open: CI can't run until an approved push |
| R13 | ESLint 10 vs. plugin peer ranges | **Resolved:** ESLint 10.16 lints cleanly; `pnpm install` reports the documented peer warning |
| **R15** | **Smart App Control blocks uv's console-script launchers, SQLAlchemy's compiled extension, psycopg's binary driver and grimp** | **Mitigated:** Python services and tools run in Linux containers ([ADR-0016](architecture/decisions/0016-backend-in-containers-for-development.md)); Ruff and mypy run natively through `python -m` |
| R16 | Starting Docker Desktop also started other local projects' containers (postiz, temporal, supoclip), which occupy ports 8000 and 8080 and use memory | Mitigated: CodeAtlas uses ports 8090/8100/5433 (configurable). Those containers were left untouched |
| R17 | jsdom 31 needs Node.js 24.15+ on the 24.x line; local Node is 24.14.0 | Mitigated: component tests use happy-dom (supports Node ≥ 20) |
| R18 | Next.js sends anonymous telemetry by default | CI disables it; opt-out documented. Local builds in this milestone ran with telemetry enabled |
| R19 | A container run hung for about 3 hours while the machine slept (Docker's VM was suspended), then finished normally | Observed in Milestone 3 during migration autogeneration; no data affected. Long runs are watched and rerun if needed |
| R20 | FastAPI 0.167 keeps included routers unflattened in `app.routes` | **Resolved:** the isolation meta-test reads workspace routes from the OpenAPI document |
| R22 | The machine slept during a test run (as in R19); the run resumed and passed | Observed again in Milestone 4; nothing lost. Long runs are rerun or checked after resuming |
| R21 | Migration `0001` was revised before its first commit, so a database built from an earlier draft no longer matches it | **Resolved locally:** the dev database was recreated. Rule added to DATA_MODEL §9: committed migrations are never edited |

## 4. Execution plan (gated milestones)

| M | Prompt | Deliverable | Exit evidence | Status |
|---|---|---|---|---|
| 0 | 0 | Environment inventory, risks, plan | This file | Done |
| 1 | 1 | PRD, architecture, data model, threat model, ADRs | Diagrams render; links resolve | Done (approved 2026-12-11) |
| 2 | 2 | Monorepo foundation, tooling, Compose, health endpoints, CI | §6 Milestone 2 | Done (committed as `f9538ad` on 2026-12-11) |
| 3 | 3 | Schema and migrations, auth, workspaces, roles, RLS | Isolation, role and session tests pass | Done (approved and committed 2026-12-11) |
| 4 | 4 | Projects, secure ZIP ingestion, PostgreSQL job queue | Adversarial-archive, queue, isolation tests | Done (approved and committed 2026-12-11) |
| 5 | 5 | Analysis model, sandbox, Python then JS/TS adapters | Golden-file tests incl. malformed sources | Next |
| 6 | 6 | Snapshot persistence; tree, search, graph, summary APIs; impact v1 | Graph correctness, pagination, isolation | Pending |
| 7 | 7 | Product UI on real APIs | Component and E2E tests | Pending |
| 8 | 8 | Deterministic documentation; optional AI layer | Mock-provider and no-provider tests | Pending |
| — | — | Stability gate: ZIP-based product works end to end | E2E journey green | — |
| 9–15 | 9–15 | GitHub, teams and billing, security review, quality, deployment prep, release candidate, review | See plan | Pending |

## 5. Decisions

### Approved by the owner on 2026-12-11 (Milestone 4)

The owner reviewed the milestone, asked to continue, approved the commit and chose to move
Docker's disk image to D: right away.

| # | Decision | Outcome |
|---|---|---|
| 1 | Move Docker Desktop's disk image (images, volumes, build cache: about 38 GB) from C: to D:. Done through Docker Desktop's settings; it restarts Docker and the other projects' containers | Approved: move now |
| 2 | In Milestone 4 a snapshot records the archive inventory only; snapshots made now won't gain per-file rows when Milestone 6 adds them (re-upload to get them) | Accept: development data only |
| 3 | Idempotency keys live as long as their upload instead of the 24 hours SYSTEM_DESIGN planned, so a late retry can't create a duplicate | Accept |
| 4 | Archives refused by the sandbox's second line were stored by the API first; they are deleted with the normal 7-day retention | Accept |
| 5 | Commit Milestone 4 | Committed locally; not pushed |

### Implementation choices made in Milestone 4 (within accepted ADRs)

- Uploads are the raw request body (`application/zip`), not multipart: the server counts and hashes
  bytes as they arrive, needs no multipart parser, and browsers still report upload progress.
- The archive rules live in `codeatlas_analysis.archive`, shared by the API's first line and the
  sandbox's second line, so both apply the same checks; the end records are parsed the way
  `zipfile` parses them, so both see the same directory.
- Error codes are lower case like the rest of the API (`archive_unsafe_path`); PRD §9 notes it.
- The S3 blob store waits for Milestone 13 (ADR-0012 sets no date); the local store refuses any
  key not built from IDs.
- Archive expiry and project purges are workspace-scoped jobs, so the worker never needs to scan
  across workspaces outside the queue itself.
- `audit_events.project_id` stays without a foreign key: an append-only log must not be rewritten
  by cascades, and events outlive a purged project.
- The worker's job handlers run every database step in the job's workspace context.

### Approved by the owner on 2026-12-11 (Milestone 3)

The owner approved every recommendation below ("Approve all").

| # | Decision | Where | Approved outcome |
|---|---|---|---|
| 1 | Source of the compromised-password check: the local list (112 long common passwords) and patterns only, a bundled public list, or the Pwned Passwords range API (k-anonymity, no key) | [ADR-0017](architecture/decisions/0017-password-blocklist.md) | Range API behind a setting, off by default, failing open; local checks always on |
| 2 | Every workspace member, viewers included, sees the other members' email addresses | [THREAT_MODEL §7](architecture/THREAT_MODEL.md#7-accepted-and-residual-risks) | Accept for the MVP; revisit with invitations (M10) |
| 3 | Progressive delays and the 100-failure lock let anyone who knows an address delay that user's sign-ins, or after about 23 hours of attempts force a password reset | ADR-0009, THREAT_MODEL T-AUTH-1 | Accept: NIST requires the ceiling; sessions already signed in are unaffected |
| 4 | Local stack only: the API trusts `X-Forwarded-For` from any address, and allows 100 sign-ups per IP per hour | `infra/compose/compose.yaml` | Accept for development; production names the proxy (M13) |
| 5 | Python backend runs in Linux containers during development (still open from Milestone 2) | [ADR-0016](architecture/decisions/0016-backend-in-containers-for-development.md) | Accept |
| 6 | Commit Milestone 3 (33 changed and 51 new files; no `.env`, caches or build output) | — | Committed locally; not pushed |

Sign-up still reveals whether an address is registered; that risk was accepted with the
Milestone 1 threat model and is unchanged.

### Implementation choices made in Milestone 3 (within accepted ADRs)

- Database roles get only what each process does now: the worker can't read workspaces at all
  in this milestone; the API deletes only memberships and failed-sign-in counters. A schema test
  pins the exact grants.
- Progressive delays per ADR-0009, keyed by a hash of the email address rather than the user, so
  unknown addresses behave identically; wrong current passwords count too.
- A wrong current password on password change is `422 incorrect_password`, not `401`, which
  would tell the client its session had ended.
- Every error status of every route is documented in the OpenAPI contract as problem details;
  FastAPI's default validation-error schema, which the API never sends, is removed.
- Tokens: 256-bit random values, only SHA-256 digests stored; reset and verification tokens are
  created by the worker at send time and travel in the URL fragment.
- `migrate` runs `codeatlas.db.setup` (roles, database, migrations) before the API and worker
  start, working from the `postgres` maintenance database.
- Database tests run on a throwaway database per test session and fail instead of skipping in CI.
- E2E tests call the API with `fetch` inside the page, so real browser cookies, `Origin` and
  Fetch Metadata are exercised; a page on `127.0.0.1` plays the cross-site attacker.
- Argon2id at the OWASP minimum (m=19 MiB, t=2, p=1); benchmarking for higher parameters moves
  to Milestone 12.
- Composite foreign keys arrive with the first tenant-owned child tables (Milestone 4).

### Decided in Milestone 2

- First local commit approved and made (`f9538ad`).

### Implementation choices made in Milestone 2 (within accepted ADRs)

- One entry point: root `package.json` scripts (`pnpm check`, `lint:py`, `test:py`, `check:web`, `openapi`).
- `httpx2` instead of `httpx` for the test client: Starlette 1.10 deprecates `httpx` in its
  TestClient.
- Vite's built-in `resolve.tsconfigPaths` instead of `vite-tsconfig-paths` (its `tsconfck`
  dependency is deprecated as unmaintained); happy-dom instead of jsdom (R17).
- `@types/node` 24.19.4: 24.19.5 was younger than pnpm's one-day release-age policy.
- pnpm 12 supply-chain defaults kept: one-day minimum release age, dependency build scripts refused
  unless allowed (none needed).
- Development ports 8090 (edge), 8100 (API), 5433 (PostgreSQL); all bound to 127.0.0.1.
- Pure-Python settings builder `settings_from_values` for tests and tools: pydantic-settings'
  `model_validate` still reads the environment, which a test caught.

### Still pending from earlier milestones

| Decision | Needed by | Recommendation |
|---|---|---|
| License: MIT, Apache-2.0, or all rights reserved | Before publishing | MIT, for a public portfolio repository |
| Node runtime update | Soon (security) | Node 26 LTS |
| Docker disk location or C: space | Before Milestone 4 (larger test fixtures) | Move Docker's disk image to D: |

## 6. Milestone log

### Milestone 4 — Projects, secure ZIP ingestion and the job queue (2026-12-11)

**Built:** the ADR-0017 breached-password check (off by default); projects with soft delete and a
background purge; ZIP uploads streamed under the size limit, hashed, checked on the first line and
stored with their snapshot, job and audit event in one transaction; idempotent replays; the
`codeatlas_analysis` archive reader (both lines of defense), versioned results file and sandbox
entry point; the PostgreSQL job queue (leases, heartbeats, backoff, reaper, fairness, deferral,
cancellation, retry); worker handlers for analysis, archive expiry and purge; project activity and
the workspace audit log; migration `0002` with forced RLS, composite foreign keys and grants. All
file storage lives under `.data/` in the repository, on D:, as the owner asked.

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 |
| Python formatting, lint, types | `ruff format --check`, `ruff check`, `python -m mypy` (strict) | Pass; no issues in 108 source files |
| Module contracts | `lint-imports` (container) | 2 kept, 0 broken (new modules included in the HTTP-free contract) |
| Python tests | `pnpm test:py` (container) | **377 passed** (backend and analysis), none skipped. With `-W error`, branch coverage 89% (measured on the 367 tests before the last 10 storage tests; code that runs only inside the sandbox child process isn't measured) |
| Adversarial archive corpus (AC-6) | `analysis/tests/test_archive.py` | Traversal, absolute, drive-letter, backslash, NUL and control-character paths; symlink, device and FIFO entries; duplicates, file/directory conflicts and overlapping entries; ratio bomb; entry-count, directory-size and hidden-record bombs; lying size headers; encryption; bzip2, LZMA and unknown methods; truncated, padded, prefixed and non-ZIP files; nested archives; ZIP64 end records. Each gets its code from both lines of defense |
| Sandbox | `test_results_and_sandbox.py`, `test_jobs_and_worker.py` | Fixed output names only; isolated `python -I` run with an empty environment; Linux resource limits lowered for good; tampered results refused; no `CODEATLAS_*` variable reaches the child |
| Queue and worker (AC-9) | `test_jobs_and_worker.py` | End-to-end analysis; sandbox refusal; poison archive failing after 3 attempts with backoff; timeout without retry; cancelling queued and running jobs; a crashed worker's job finishing elsewhere after its lease; concurrent claims; per-workspace fairness; archive expiry; purge and its deferral; a tampered job unable to read another workspace's rows |
| Isolation (AC-2) | `test_tenant_isolation.py` | All 17 workspace routes return 404 to outsiders, with real rows of workspace A as targets; 401 everywhere without a session |
| Migrations on the dev database | `pnpm infra:up` | `Running upgrade 0001 -> 0002`; 16 tables; forced RLS on all 7 tenant tables; readiness 200 |
| Web | `pnpm check:web` | Pass |
| API contract | `pnpm openapi` | 34 operations; the upload documents its `application/zip` body, `Idempotency-Key` and error statuses |
| End to end | `playwright test`, Edge | **9 passed**, including an upload analyzed by the real worker and sandbox, and a traversal archive refused with `archive_unsafe_path` |
| Storage on D: | Directory listing | Archive at `.data/blobs/orgs/<workspace>/uploads/<upload>.zip` under `D:\Claude Atlas Studio`; scratch directory empty after use |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found |
| Dependencies | `uv.lock`, `pnpm-lock.yaml` | Unchanged in Milestone 4 (no new dependencies), so the Milestone 3 advisory audits still apply |
| Docs | Link check | 128 relative links resolve |

**Defects found and fixed during the milestone:** `zipfile` walks central-directory records until
the bytes run out, so a small claimed count could hide hundreds of thousands of records (now
counted first); `zipfile` uses ZIP64 records whenever their locator is present and silently cuts
names at NUL bytes (both now mirrored or caught on raw bytes); an `HTTPError` left its response
open in the breach check; SQLAlchemy 2.1's deprecated `DISTINCT ON` form turned into a 500; an
import cycle between audit and tenancy. Each has a test.

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium;
the worker's non-dumpable flag (Linux only, set but untested); the S3 blob store (Milestone 13);
upload speed and memory at the 50 MiB limit through Caddy (Milestone 12); the breached-password
check against the real service (off by default; tested against a local stand-in).

### Milestone 3 — Database, identity, workspaces and tenant isolation (2026-12-11)

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 |
| Python formatting and lint | `uv run ruff format --check .`, `uv run ruff check .` | Pass (104 files) |
| Python types | `uv run python -m mypy` (strict) | No issues in 73 source files |
| Module contracts | `lint-imports` (container) | 2 contracts kept, 0 broken |
| Python tests | `pnpm test:py` (container, Python 3.14.11, PostgreSQL 18.7) | **235 passed**, none skipped; also passes with `-W error`; branch coverage 91% |
| Tenant isolation | `test_tenant_isolation.py` | Every workspace route (listed from the OpenAPI document) returns 404 to outsiders; swapped IDs find nothing; as `codeatlas_app`, the database hides and refuses other workspaces' rows; audit events can't be updated; the last-owner trigger rejects the commit |
| Roles | `test_workspaces_api.py`, `test_permissions.py` | Role matrix for rename, role changes and removals; last-owner `409`; audit events |
| Sessions | `test_auth_api.py`, `test_sign_in_delays.py` | Missing, unknown, malformed, expired, idle, revoked and disabled sessions rejected; CSRF and cross-site matrix; fresh session per sign-in; rate limits, progressive delays and the lock |
| Sensitive fields | `test_sensitive_fields.py` | No response schema exposes a password, hash, secret or token field except `csrf_token`; real bodies contain no hash or session token |
| Schema | `test_schema.py` | Models match migrations; forced RLS on every tenant table; roles not superuser and without `BYPASSRLS`; exact grants; upgrade, downgrade and re-upgrade; setup creates a missing database and is idempotent |
| Migrations on the dev database | `pnpm infra:up` (`migrate` service), then a second run | `Running upgrade -> 0001`; second run changes nothing; database owned by `codeatlas_owner`, 12 tables, no `PUBLIC` access |
| Readiness | `curl http://localhost:8090/api/readyz` | 200: database ok, migrations ok |
| Web | `pnpm check:web` | Prettier, ESLint (0 warnings), `tsc`, Vitest (4 passed), `next build`: pass |
| API contract | `pnpm openapi`, run twice | 22 operations with `Problem` error schemas; the second run produces identical files |
| End to end | `playwright test` with `E2E_BROWSER_CHANNEL=msedge` (Edge 158) | **7 passed**: `__Host-` session cookie works on `http://localhost` and is invisible to scripts; CSRF token required; a cross-site sign-in is refused by Fetch Metadata; password reset and email verification through the worker and Mailpit; smoke tests |
| CI workflow | actionlint 1.7.12 (Docker) | No findings |
| Secrets | gitleaks 8.30.1 `dir` (Docker) | No leaks found |
| Python advisories | pip-audit 2.10.1 on hashed `uv export` (container) | 50 packages, no known vulnerabilities |
| JavaScript advisories | `pnpm audit --audit-level high` | No known vulnerabilities |
| Docs | Link check; Mermaid 12.4.1 render in headless Edge | 124 relative links resolve; 10 of 10 diagrams render |

**Defects found and fixed during the milestone:** rate-limit counts read `tuple.count` instead of
the column (mypy); the digit-sequence check missed runs that wrap from 9 to 0; the migration's
downgrade dropped tables in the wrong order; the OpenAPI contract described FastAPI's default
validation error instead of problem details and listed no other error statuses; a wrong current
password answered `401`; the worker role had the API's grants; progressive delays and the NIST
100-failure ceiling from ADR-0009 were missing; database setup couldn't create a missing database.
Each now has a test.

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium
(CI only); `Secure`/`__Host-` cookies on `http://localhost` in Firefox and Safari; sign-in timing
for unknown accounts (equalized with a dummy hash, not measured); Argon2 benchmarking (M12); SMTP
with STARTTLS and authentication against a real provider (only Mailpit locally); entry points
(`api/__main__`, `asgi`) and the SMTP sender are exercised only by the running stack, not by unit
tests; production configuration (M13).

**Local data:** the development database was recreated during the milestone and holds only
accounts created by the E2E tests (`e2e-…@example.test`).

**Left running for the owner:** the Compose stack (`pnpm infra:down` stops it) and the Next.js dev
server started from the app's preview pane.

### Milestone 2 — Repository foundation (2026-12-11)

**Verification performed (real results):**

| Check | Command | Result |
|---|---|---|
| Python formatting | `uv run ruff format --check .` | Pass (53 files) |
| Python lint | `uv run ruff check .` | Pass |
| Python types | `uv run python -m mypy` (strict) | No issues in 30 source files |
| Module contracts | `lint-imports` (backend container) | 2 contracts kept, 0 broken |
| Python tests | `python -m pytest` (container, Python 3.14.11, PostgreSQL 18.7) | 37 passed, including 3 database tests; also passes with `-W error`; coverage 88% (entry-point modules untested by unit tests, exercised by the running stack) |
| Web formatting | `prettier --check .` | Pass |
| Web lint | `eslint --max-warnings=0 .` (ESLint 10.16) | Pass |
| Web types | `tsc --noEmit` (TypeScript 5.9.3) | Pass |
| Web unit tests | `vitest run` (Vitest 5.1.2, happy-dom) | 4 passed |
| Web build | `next build` (Next.js 16.5.1, Turbopack) | Pass |
| One entry point | `pnpm check` | Exit code 0 |
| Compose stack | `docker compose … up -d --wait` | postgres, mailpit, api, worker, caddy healthy |
| Readiness | `curl http://127.0.0.1:8100/api/readyz` | 200 `ready`, database check ok |
| Edge routing | `curl http://localhost:8090/api/healthz` | 200; Caddy-issued request ID; `nosniff`; no `Server` header |
| Request-ID spoofing | Client sends `X-Request-ID` through the edge | Replaced by the edge's ID |
| Browser | In-app browser on http://localhost:8090 | Page shows "API reachable (version 0.1.0)"; no console errors |
| End to end | `playwright test` with `E2E_BROWSER_CHANNEL=msedge` | 2 passed |
| API contract | `pnpm openapi` | `openapi.json` and `schema.d.ts` generated; type check passes |
| CI workflow | actionlint 1.7.12 (Docker) | No findings |
| Secrets | gitleaks 8.30.1 `dir` (Docker) | No leaks found |
| Python advisories | pip-audit 2.10.1 on hashed `uv export` (container) | No known vulnerabilities |
| JavaScript advisories | `pnpm audit --audit-level high` | No known vulnerabilities |
| Docs | Link check; Mermaid render (mermaid 12.4.1) | All 111 relative links resolve; 10 of 10 diagrams render |
| Commit preview | `git add --dry-run -A` | 102 files; no `.env`, dependencies, caches or build output; LF endings only |

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium
(CI only); native setup on macOS or Linux; Python services natively on Windows (blocked by Smart
App Control); production images and deployment (Milestone 13).

**Left running for the owner:** the Compose stack (`pnpm infra:down` stops it) and the Next.js dev
server started from the app's preview pane.

### Milestone 1 — PRD and architecture (2026-12-11)

PRD, system design, data model, threat model and ADRs 0001–0015, with versions verified against
official sources and a local tree-sitter probe; 10 Mermaid diagrams render; links resolve.
Approved by the owner on 2026-12-11.

### Milestone 0 — Bootstrap and inspect (2026-12-10)

Read-only inspection of the machine and tooling; created this file and `CLAUDE.md`.

## 7. Next actions

1. Owner (recommended): update Node to 26 LTS; move Docker's disk image to D: before Milestone 4
   (13.9 GB left on C:); choose a license before anything is published.
2. Owner: review Milestone 4; decide the items in §5 (including moving Docker's disk image to D:);
   approve committing it.
3. Claude, Milestone 5 (after approval): the language-neutral analysis model; Python and
   JavaScript/TypeScript adapters inside the existing sandbox run; golden-file tests including
   malformed sources; results schema version 2.
