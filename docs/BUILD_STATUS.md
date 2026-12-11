# CodeAtlas Cloud Studio — Build Status

> Living progress log. Scope, rules and the prompt sequence live in
> [`CODEATLAS_BUILD_PLAN.md`](../CODEATLAS_BUILD_PLAN.md). Update this file at the
> end of every milestone and before any long pause or context reset.

**Last updated:** 2026-12-11
**Current state:** Milestone 2 (Prompt 2 — repository foundation) complete and verified locally.
Awaiting owner approval of [ADR-0016](architecture/decisions/0016-backend-in-containers-for-development.md),
a first local commit, and the start of Milestone 3 (database, identity, tenant isolation).
**Product features implemented:** none yet (foundation only, by design).

---

## 1. What exists

| Item | State |
|---|---|
| Repository | Local Git repository on `main`, **no commits yet**; nothing pushed; no remote |
| Product and architecture docs | PRD, system design, data model, threat model, 16 ADRs (15 accepted, ADR-0016 proposed) |
| Web app (`apps/web`) | Next.js 16.5.1 foundation page, health route, typed API client, unit and E2E tests |
| Backend (`apps/backend`) | FastAPI app (health, readiness, request IDs, problem+json, security headers, structured logs), worker lifecycle skeleton, OpenAPI export |
| Analysis library (`analysis`) | Package skeleton (engine arrives in Milestone 5) |
| Infrastructure (`infra/`) | Backend Dockerfile, Compose stack (PostgreSQL 18.7, Mailpit, Caddy, API, worker, tools), Caddyfile |
| Tooling | uv workspace and lockfile; pnpm workspace and lockfile; Ruff, mypy, pytest, import-linter, Prettier, ESLint, Vitest, Playwright, gitleaks config |
| CI | `.github/workflows/ci.yml` (python, web, api-contract, e2e, security jobs), validated with actionlint, **not run** (no remote) |
| Developer docs | `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/operations/LOCAL_DEVELOPMENT.md`, `docs/api/README.md`, updated `CLAUDE.md` |

## 2. Environment inventory (updated 2026-12-11)

### Host

| Property | Value |
|---|---|
| OS | Windows 11 Pro 10.0.26300, x64 |
| Shells | Windows PowerShell 5.1 (primary); Git Bash available |
| CPU / RAM | 8 logical CPUs / 15.7 GB |
| Disk C: (system) | NTFS, about 15 GB free of 249.3 GB; Docker data (images 20.9 GB, volumes 4.7 GB, build cache 10.5 GB before this milestone) lives here |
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

## 4. Execution plan (gated milestones)

| M | Prompt | Deliverable | Exit evidence | Status |
|---|---|---|---|---|
| 0 | 0 | Environment inventory, risks, plan | This file | Done |
| 1 | 1 | PRD, architecture, data model, threat model, ADRs | Diagrams render; links resolve | Done (approved 2026-12-11) |
| 2 | 2 | Monorepo foundation, tooling, Compose, health endpoints, CI | §6 Milestone 2 | **Done — awaiting approval** |
| 3 | 3 | Schema and migrations, auth, workspaces, roles, RLS | Isolation, role and session tests pass | Next |
| 4 | 4 | Projects, secure ZIP ingestion, PostgreSQL job queue | Adversarial-archive, queue, isolation tests | Pending |
| 5 | 5 | Analysis model, sandbox, Python then JS/TS adapters | Golden-file tests incl. malformed sources | Pending |
| 6 | 6 | Snapshot persistence; tree, search, graph, summary APIs; impact v1 | Graph correctness, pagination, isolation | Pending |
| 7 | 7 | Product UI on real APIs | Component and E2E tests | Pending |
| 8 | 8 | Deterministic documentation; optional AI layer | Mock-provider and no-provider tests | Pending |
| — | — | Stability gate: ZIP-based product works end to end | E2E journey green | — |
| 9–15 | 9–15 | GitHub, teams and billing, security review, quality, deployment prep, release candidate, review | See plan | Pending |

## 5. Decisions

### Awaiting owner approval (Milestone 2)

| Decision | Where | Why |
|---|---|---|
| Python backend runs in Linux containers during development | [ADR-0016](architecture/decisions/0016-backend-in-containers-for-development.md) | Forced by Smart App Control; supersedes ADR-0005's development topology |
| First local commit of the foundation (102 files) | — | Commits need approval |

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

1. Owner: approve ADR-0016 and decide on the first local commit.
2. Owner (recommended): update Node to 26 LTS; consider moving Docker's disk image to D:; choose a
   license before anything is published.
3. Claude, Milestone 3 (after approval): Alembic migrations, database roles and RLS helpers;
   users, sessions, password hashing, CSRF, rate limits, password reset via Mailpit; workspaces,
   memberships and roles; isolation, role, session and response-schema tests.
