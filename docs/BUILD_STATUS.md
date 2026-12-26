# CodeAtlas Cloud Studio — Build Status

> Living progress log. Scope, rules and the prompt sequence live in
> [`CODEATLAS_BUILD_PLAN.md`](../CODEATLAS_BUILD_PLAN.md). Update this file at the
> end of every milestone and before any long pause or context reset.

**Last updated:** 2026-12-17
**Current state:** Milestone 9 (Prompt 9 — GitHub integration) **complete, approved and committed
locally** (2026-12-17). Milestones 0–9 are approved and committed; nothing is pushed. The integration is off
until the owner registers a GitHub App ([setup](integrations/GITHUB.md)); it has not been run
against real GitHub.
**Product features implemented:** accounts, sessions, account recovery, workspaces, members and
roles, projects, secure ZIP uploads, background analysis of Python and JavaScript/TypeScript, and
snapshot exploration (tree, module and symbol detail, source view, symbol search, dependency graph,
change impact), deterministic documentation with Markdown and JSON export, and optional AI
explanations of modules (off by default; [privacy, cost and configuration](privacy/AI.md)),
and an optional GitHub integration (repository import, default-branch sync, pull request impact;
off until a GitHub App is registered), as an
API ([endpoints](api/README.md)) and in the browser.

---

## 1. What exists

| Item | State |
|---|---|
| Repository | Local Git repository on `main`: `a298c5e` (Milestones 0–2), `f691469` (Milestone 3), `84b66e5` (Milestone 4), `3ab5050` (Milestone 5) `1d45f5c` (Milestone 6), `52704d5` (Milestone 7) `d288e78` (license, Node 26 notes), `5b37ed5` (Milestone 8), `38686a7` (Milestone 9) and `60f7e1b` (gitleaks false positive); pushed to `github.com/ainick99/codeatlas` (public) on 2026-12-17. Commit emails were changed to the GitHub no-reply address before the first push, so these IDs differ from earlier copies of this file |
| Product and architecture docs | PRD, system design, data model, threat model, 20 ADRs (all accepted) |
| Web app (`apps/web`) | Next.js 16.5.1 product interface: landing page; sign-up, sign-in, password reset and email verification; workspace switcher; projects; ZIP upload with checks and progress; analysis status and history; per-analysis overview, file tree and source view, symbol search and detail, dependency graph (Cytoscape.js) with a list view, change impact, diagnostics. Documentation tab (generate, read, export), "Explain with AI" with a disclosure dialog, workspace settings for AI and GitHub; a project GitHub card (import, sync status and settings, pull requests) and a pull request page with changed files and impact. Nonce-based CSP, typed API client with TanStack Query hooks, 29 unit and component tests, 14 E2E tests |
| Backend (`apps/backend`) | FastAPI app (health, readiness incl. migration check, request IDs, problem+json documented in OpenAPI, security headers, structured logs); `identity` (Argon2id passwords and policy, server-side sessions, CSRF tokens, rate limits and progressive delays, reset and verification tokens, email outbox, security events); `tenancy` (workspaces, memberships, role matrix); `audit` (append-only events); migrations `0001`–`0006` with forced row-level security and least-privilege grants; projects, ingestion, job queue and worker; snapshot persistence and exploration; `documents` (deterministic generator, exports) and `ai` (provider interface with disabled, mock and Anthropic providers, evidence packs, secret redaction, citation validation, budgets); `github` (GitHub App client, linking, repository connections, `github_import` jobs, signed webhooks routed by the worker, pull request impact) |
| Analysis library (`analysis`) | `codeatlas-analysis` 0.2.1 (strips a GitHub archive's single root folder on request): archive reader, language-neutral model, Python (`ast`) and JavaScript/TypeScript (tree-sitter 0.27.0; grammars 0.25.0 and 0.23.2) adapters, resolvers, pipeline, results schema version 2, sandbox entry point ([ANALYSIS](architecture/ANALYSIS.md)) |
| Infrastructure (`infra/`) | Backend Dockerfile, Compose stack (PostgreSQL 18.7, one-off `migrate`, Mailpit, Caddy, API, worker, tools), Caddyfile |
| Tooling | uv workspace and lockfile; pnpm workspace and lockfile; Ruff, mypy, pytest, import-linter, Prettier, ESLint, Vitest, Playwright, gitleaks config |
| CI | `.github/workflows/ci.yml` (python, web, api-contract, e2e, security jobs; python job now provisions the database roles), validated with actionlint; first run started by the push of 2026-12-17 |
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
| Node.js | **26.15.0** LTS | Installed 2026-12-12 with winget (`OpenJS.NodeJS.LTS`, replacing 24.14.0); signed by the OpenJS Foundation; matches `.node-version` and CI |
| pnpm | 12.25.1 | Pinned via `packageManager`; store on `D:\.pnpm-store\v11` |
| Python (native) | 3.14.2 | Used only for Ruff and mypy (Smart App Control) |
| Python (containers) | 3.14.11 | `python:3.14.11-slim` base image |
| uv | 0.13.12 | Native and in the image; CI uses 0.13.17 with CPython 3.14.11 (matching the image), since 0.13.12 offers only up to 3.14.10 |
| Microsoft Edge | 158.0.4370.61 (signed) | Used for local Playwright runs |

## 3. Blockers and risks

| # | Issue | Status / handling |
|---|---|---|
| R1 | Docker engine not running | **Resolved:** Docker Desktop started in Milestone 2 |
| R2 | Little free space on C:, where Docker's data lives | Open. Milestone 2 added about 1.3 GB of images (backend 667 MB, PostgreSQL 449 MB, actionlint 102 MB, Caddy 92 MB, gitleaks 77 MB, Mailpit 63 MB). Moving Docker's disk image to D: remains recommended |
| R3 | Node 24.14.0 lacks security releases | **Resolved 2026-12-12:** Node 26.15.0 LTS (latest, a security release) installed; `pnpm check:web` and all 13 E2E tests pass on it |
| R4 | Native Python 3.14.2 behind 3.14.11 | Mitigated: services and tests run on 3.14.11 in containers |
| R5 | Windows long paths | Mitigated: repo-local `core.longpaths = true`; no long-path errors seen |
| R6 | `core.autocrlf = true` | **Resolved:** `.gitattributes` (LF) plus repo-local `core.autocrlf = false`; all 102 files to be committed are LF |
| R7 | Spaces in the project path | Handled: all scripts and Compose paths work; `docker run -v` needs PowerShell with the Windows path |
| R8, R9, R10, R12, R14 | Queue/driver choice, TypeScript pin, symlinks, MinIO, Next.js proxy limits | Resolved in design (Milestone 1) and implemented as designed |
| R11 | No GitHub remote | **Resolved 2026-12-17:** pushed (owner's approval) to `github.com/ainick99/codeatlas`, public. First CI run: web, API contract and secret scan passed; pip-audit failed on a pypi.org timeout (now retried with a longer timeout) and the golden-file test failed because CI ran Python 3.14.10 while the results record the parser's version (CI now pins 3.14.11, like the image) |
| R13 | ESLint 10 vs. plugin peer ranges | **Resolved:** ESLint 10.16 lints cleanly; `pnpm install` reports the documented peer warning |
| **R15** | **Smart App Control blocks uv's console-script launchers, SQLAlchemy's compiled extension, psycopg's binary driver and grimp** | **Mitigated:** Python services and tools run in Linux containers ([ADR-0016](architecture/decisions/0016-backend-in-containers-for-development.md)); Ruff and mypy run natively through `python -m` |
| R16 | Starting Docker Desktop also started other local projects' containers (postiz, temporal, supoclip), which occupy ports 8000 and 8080 and use memory | Mitigated: CodeAtlas uses ports 8090/8100/5433 (configurable). Those containers were left untouched |
| R17 | jsdom 31 needs Node.js 24.15+ on the 24.x line; local Node was 24.14.0 | Mitigated: component tests use happy-dom (supports Node ≥ 20); local Node is now 26.15.0 |
| R18 | Next.js sends anonymous telemetry by default | CI disables it; opt-out documented. Local builds in this milestone ran with telemetry enabled |
| R19 | A container run hung for about 3 hours while the machine slept (Docker's VM was suspended), then finished normally | Observed in Milestone 3 during migration autogeneration; no data affected. Long runs are watched and rerun if needed |
| R20 | FastAPI 0.167 keeps included routers unflattened in `app.routes` | **Resolved:** the isolation meta-test reads workspace routes from the OpenAPI document |
| R22 | The machine slept during a test run (as in R19); the run resumed and passed | Observed again in Milestone 4; nothing lost. Long runs are rerun or checked after resuming |
| R23 | A crash inside tree-sitter's C code (memory corruption on crafted input) ends the sandbox child, so the whole analysis is retried and then fails, rather than skipping one file | Accepted by the owner on 2026-12-12 (§5): the child is isolated and limited (ADR-0010); isolating each file in its own process would multiply the cost. Revisit with the dedicated sandbox container in Milestone 13 |
| R24 | tree-sitter-typescript 0.23.2 rejects some valid TypeScript (seen: `import()` types in construct signatures of a `.d.ts`) | Mitigated: such files get `parse_error` with the symbols recovered, and the diagnostic names parser limits, not the user's code; documented in ANALYSIS §6. Revisit when a newer grammar is released |
| R25 | Docker Desktop stopped during the Milestone 5 session (no processes left; cause unknown) | Restarted; the stack came back healthy with its data. Docker's disk image is still on C: |
| R26 | If the worker stores a content blob and its transaction then fails, the file stays in storage without a row (an orphan), since storage and database can't commit together | Accepted: contents are deduplicated, so the next analysis of the same file reuses the key; a sweep comes with the object storage work (Milestone 13) |
| R27 | The Python suite grew to about 7 minutes (538 tests), mostly real sandbox runs in the snapshot and isolation tests | Accepted for now; the isolation fixture only analyzes for snapshot routes. Revisit with CI timings in Milestone 12 |
| R28 | The Next.js dev server compiles each route on its first request, and `next build` (run by `pnpm check:web`) shares the `.next` folder, so a dev-server E2E run after a build recompiles every page and can outlast 5-second expectations | **Mitigated in Milestone 8:** local (non-CI) runs wait up to 15 seconds per assertion; CI keeps 5 seconds against the production build |
| R30 | Python start-up inside the containers is slow because the source is read through the Windows bind mount: the worker's health check took about 12 seconds after Milestone 8 (limit 10) | **Mitigated:** `--check` imports only configuration and the database (about 8 seconds), the Anthropic SDK loads only when used, and the development health check allows 30 seconds |
| R31 | The AI layer has not been run against the real Anthropic API: that costs money and needs the owner's key and approval | Accepted (owner, 2026-12-13): no key, no cost. The SDK request shape is tested over a mock transport and typed by mypy; explanation quality, real token counts and cost stay unverified, and the cost figures in privacy/AI.md stay estimates. Revisit if a deployment enables AI |
| R32 | The GitHub integration hasn't been run against real GitHub: it needs the owner to register a GitHub App (free) and, for webhooks, a public URL | Open: tested against a fake GitHub that checks the JWT, PKCE, token permissions and headers; owner steps in [GITHUB.md](integrations/GITHUB.md) |
| R33 | The E2E tests run in parallel against one worker, which takes jobs one at a time, so a test that waits for a job can time out when other tests' analyses are queued ahead of it | Open: seen once in Milestone 9 (documentation test; passed when rerun). Options for Milestone 12: a longer wait for job-backed steps, or two workers in the E2E stack |
| R29 | The Content Security Policy still allows inline styles (`style-src 'unsafe-inline'`): React `style` attributes, Next.js and Cytoscape.js set them | Accepted for now (§5); scripts are nonce-only. Kept after the security review (Milestone 11) |
| R21 | Migration `0001` was revised before its first commit, so a database built from an earlier draft no longer matches it | **Resolved locally:** the dev database was recreated. Rule added to DATA_MODEL §9: committed migrations are never edited |

## 4. Execution plan (gated milestones)

| M | Prompt | Deliverable | Exit evidence | Status |
|---|---|---|---|---|
| 0 | 0 | Environment inventory, risks, plan | This file | Done |
| 1 | 1 | PRD, architecture, data model, threat model, ADRs | Diagrams render; links resolve | Done (approved 2026-12-11) |
| 2 | 2 | Monorepo foundation, tooling, Compose, health endpoints, CI | §6 Milestone 2 | Done (committed as `a298c5e` on 2026-12-11) |
| 3 | 3 | Schema and migrations, auth, workspaces, roles, RLS | Isolation, role and session tests pass | Done (approved and committed 2026-12-11) |
| 4 | 4 | Projects, secure ZIP ingestion, PostgreSQL job queue | Adversarial-archive, queue, isolation tests | Done (approved and committed 2026-12-11) |
| 5 | 5 | Analysis model, sandbox, Python then JS/TS adapters | Golden-file tests incl. malformed sources | Done (approved and committed 2026-12-12) |
| 6 | 6 | Snapshot persistence; tree, search, graph, summary APIs; impact v1 | Graph correctness, pagination, isolation | Done (approved and committed 2026-12-12) |
| 7 | 7 | Product UI on real APIs | Component and E2E tests | Done (approved and committed 2026-12-12) |
| 8 | 8 | Deterministic documentation; optional AI layer | Mock-provider and no-provider tests | Done (approved and committed 2026-12-13) |
| — | — | Stability gate: ZIP-based product works end to end | E2E journey green | Passed (Milestones 7–8 E2E) |
| 9 | 9 | GitHub integration | Authorization, token, webhook, isolation and sync-failure tests | Done (approved and committed 2026-12-17) |
| 10 | 10 | Teams: email invitations and member management (billing postponed, §5) | §6 Milestone 10 | Done (approved 2026-12-25, committed 2026-12-26) |
| 11 | 11 | Security and reliability review, fixes, retention | §6 Milestone 11 | Done (approved 2026-12-26 and committed) |
| 12 | 12 | Quality, accessibility and performance, one task at a time | §6 Milestone 12 | In progress: 1 of 7 tasks done |
| 13–15 | 13–15 | Deployment prep, release candidate, review | See plan | Pending |

## 5. Decisions

### Approved by the owner on 2026-12-26 (Milestone 11)

| # | Decision | Outcome |
|---|---|---|
| 1 | Milestone 11 as built: the [security review](security/SECURITY_REVIEW.md), its fixes, and the deletion of expired data, including analyses beyond the latest 10 per project | Accepted |
| 2 | Amendment to [ADR-0020](architecture/decisions/0020-github-app-integration.md): only repositories the linking user can access are offered | Accepted |

Still open for the owner, before launch: whether and how users can delete their account, and owners a
workspace (security review §4).

### Approved by the owner on 2026-12-25 (Milestone 10)

| # | Decision | Outcome |
|---|---|---|
| 1 | Milestone 10 as built: team invitations and member management, without billing or quotas | Accepted |
| 2 | [ADR-0021](architecture/decisions/0021-workspace-invitations.md): invitations bound to the invited address and to the inviter's rights | Accepted |

### Decided by the owner on 2026-12-20 (before Milestone 10)

| # | Decision | Outcome |
|---|---|---|
| 1 | Postpone billing: no pricing models, plans or billing (mock or real) in the product for now; keep refining the product itself. Teams, invitations, roles and audit from Prompt 10 are not affected by this decision | Billing deferred until the owner reopens it |

### Approved by the owner on 2026-12-17 (Milestone 9)

The owner approved all recommendations and the commit.

| # | Decision | Outcome |
|---|---|---|
| 1 | [ADR-0020](architecture/decisions/0020-github-app-integration.md): a read-only GitHub App (Contents, Metadata, Pull requests), installation tokens never stored, linking through GitHub's user authorization with `state` and PKCE, commit archives instead of `git`, signed and de-duplicated webhooks | Accepted |
| 2 | New backend dependencies: PyJWT 2.15.1 with `cryptography` 51.0.1 (RS256 app JWTs), and `httpx2` for the GitHub client | Accepted |
| 3 | Analyzer 0.2.1: optionally strips an archive's single top-level folder, used only for GitHub imports (`origin = github`); results for uploads are unchanged apart from the version (the golden document was regenerated: version and digest lines only) | Accepted |
| 4 | One narrow row-level security exception: the worker may read installations and connections, and update an installation's status, only for the installation ID set in its transaction, to route webhooks to their workspace | Accepted |
| 5 | New permission `integrations:manage` for owners and admins (link and unlink GitHub); connecting a repository, syncing and analyzing pull requests need `projects:write` (members) | Accepted |
| 6 | Register your own GitHub App and try it with a real repository (free; steps in [GITHUB.md](integrations/GITHUB.md)); keys go only into `.env` | Optional, when convenient |
| 7 | Commit Milestone 9 (includes the two documentation edits recording the deferred AI live check) | Committed locally; not pushed |

### Approved by the owner on 2026-12-13 (Milestone 8)

The owner approved all recommendations and the commit.

| # | Decision | Outcome |
|---|---|---|
| 1 | Server-side refusal fallback on by default (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`): if Claude declines, Anthropic retries on the model it recommends for that refusal category; the explanation names the model that answered. New since ADR-0014 was accepted; `CODEATLAS_AI_REFUSAL_FALLBACK=false` turns it off | Accepted |
| 2 | AI defaults: Claude Opus 5.5 at effort `medium`; input capped at 30,000 tokens (counted before sending), output at 16,000 (thinking included); 1,000,000 tokens per workspace per month. Worst case about $0.44 per explanation, at most about $20 per workspace per month ([cost review](privacy/AI.md#cost)) | Accepted; Sonnet 5.5 only after comparing explanations on real modules |
| 3 | New backend dependency: `anthropic` 2.20.0 (named in ADR-0014), with `jiter` 0.19.0, `docstring-parser` 0.18.0 and `sniffio` 1.3.1 | Accepted |
| 4 | The model cites short local evidence IDs (`S3`, `C1`) that are mapped to stable references (`sym:<uuid>`) when stored, instead of sending the stable IDs themselves | Accepted |
| 5 | Documents are stored and served as typed blocks that the web app renders directly; Markdown is only an export format (with repository text escaped), so no Markdown renderer is added to the web app (T-WEB-2) | Accepted |
| 6 | A live check against the real Claude API: one or two explanations of the demo repository with your key, a few cents | **Deferred by the owner on 2026-12-13: no key, no cost.** The Claude API is billed separately (credits bought in the Claude Console) and isn't needed: the product works with AI off, and the flow is tested with the mock provider. Revisit only if a deployment should offer real AI explanations ([steps](privacy/AI.md#getting-a-key-operator)) |
| 7 | Commit Milestone 8 | Committed locally; not pushed |

### Implementation choices made in Milestone 8 (within accepted ADRs)

- Deterministic documentation (`doc.v1`) has seven sections built only from indexed facts:
  summary, module inventory, dependency overview, size and complexity, symbol index, diagnostics
  and known limitations (generated from skipped files, unresolved and dynamic imports, parse
  errors, result limits and the analyzer versions). Lists are sorted and capped, and every cap
  says how much was left out. It contains no timestamps or IDs, so the same archive gives
  byte-identical Markdown and JSON.
- Documents are generated once per snapshot and generator version, and explanations once per
  snapshot, module, prompt version and requested model (unique indexes); asking again returns them.
- Exports are downloads (`Content-Disposition: attachment`, `nosniff`) rendered from the stored
  content; document locations link back to the file view by path.
- AI availability is re-checked when the job runs, so turning AI off stops queued requests before
  anything is sent. The worker keeps renewing the job's lease during the provider call.
- The evidence JSON escapes `<` and `>` so repository text can't spell out the evidence block's
  closing tag (found by a test while building it).
- A claim that names something in backticks must find it in the evidence it cites: whole paths or
  file names, or the last part of a dotted name as a whole word, never a bare file extension
  (tightened after a test showed a path claim passing on its `.ts` extension).
- The response-schema scan for sensitive field names now allows exactly two named fields that
  count language-model tokens (`AiStatusOut.monthly_token_budget`, `AiStatusOut.tokens_used`).
- Test secrets in the redaction tests are assembled at run time, so the secret scan stays clean
  without an allowlist.

### Decided by the owner on 2026-12-12 (between Milestones 7 and 8)

- **License: MIT**, copyright 2026 Nirjal Prajapati: [`LICENSE`](../LICENSE) at the root, and
  `license = "MIT"` in every `package.json` and `pyproject.toml`.
- **Node.js 26 LTS** installed locally (R3).

### Approved by the owner on 2026-12-12 (Milestone 7)

The owner approved all recommendations and the commit.

| # | Decision | Outcome |
|---|---|---|
| 1 | [ADR-0018](architecture/decisions/0018-native-html-components.md): build the interface on native HTML elements (`<dialog>`, `<select>`, a WAI-ARIA tree) and a few components of our own, instead of shadcn/ui on Radix UI or Base UI as ADR-0004 expected | Accepted |
| 2 | [ADR-0019](architecture/decisions/0019-graph-layered-layout.md): the layered graph view uses Cytoscape.js's built-in `breadthfirst` instead of ELK (`cytoscape-elk` 2.4.0 pins elkjs 0.9; elkjs unpacks to 8.2 MB) | Accepted; revisit with real repositories in Milestone 12 |
| 3 | Content Security Policy: scripts only with a per-response nonce and `'strict-dynamic'`; `object-src`, `base-uri` and `frame-ancestors` `'none'`; styles still allow `'unsafe-inline'` (R29); the development server alone adds `'unsafe-eval'` and `ws:` for fast refresh. Nonces make every page dynamically rendered | Accepted |
| 4 | New dependencies, all pinned exactly: `@tanstack/react-query` 5.108.7, `lucide-react` 1.90.0, `cytoscape` 3.35.1, `cytoscape-fcose` 2.2.0 (all named in ADR-0004 or ADR-0013); development only: `@axe-core/playwright` 4.14.1, `@testing-library/user-event` 14.6.15, `@types/cytoscape-fcose` 2.2.5 | Accepted |
| 5 | Commit Milestone 7 | Committed locally; not pushed |

### Implementation choices made in Milestone 7 (within accepted ADRs)

- The web app holds no secrets and makes no authorization decisions: route guards only redirect
  (a 401 sends the visitor to sign-in with a checked `next` path; only same-site paths are
  followed), and the API enforces every permission. Read-only roles see the reason a control is
  missing instead of a failing button.
- The CSRF token comes from `GET /auth/session`; client middleware attaches it to unsafe requests.
- Password-reset and verification tokens are read from the link's URL fragment, which browsers
  don't send to servers or put in referrers; verification needs a click, so link scanners can't
  use it up.
- Uploads go through `XMLHttpRequest` for progress events, with an `Idempotency-Key` per chosen
  file; the browser checks the extension, size (50 MiB) and ZIP signature first, and the server
  checks everything again.
- Analysis progress: the job is polled with backoff until it ends; the project page polls every 3
  seconds while its latest analysis is pending (there is no endpoint listing a project's jobs).
- Every figure on screen comes from the API; there are no development fixtures in the interface.
  Overview figures use KPI tiles and meter lists in one hue (indigo), checked with the dataviz
  palette validator in light and dark mode.
- The graph library loads only on the graph page; diagrams draw without animation so a layout
  finishes in one step; folders are compound nodes at file level; the list view and the diagram
  share one selection and the URL keeps level, focus and depth.
- The API client looks up `fetch` on every request rather than capturing it once, so tests and
  instrumentation can replace it.

### Approved by the owner on 2026-12-12 (Milestone 6)

The owner approved all recommendations and the commit.

| # | Decision | Outcome |
|---|---|---|
| 1 | Results are bulk-loaded by `COPY` into temporary staging tables, then `INSERT … SELECT`, instead of `COPY` into the tables: PostgreSQL refuses `COPY FROM` into tables with row-level security, which every tenant table forces. DATA_MODEL §7 and SYSTEM_DESIGN updated | Accepted |
| 2 | The source view stores only parsed files' contents (at most 1 MiB each, 256 MiB per analysis); other files answer `available: false` with their status as the reason | Accepted |
| 3 | Snapshot retention (latest 10 per project, NFR-PRIV-3) and an orphaned-blob sweep move to Milestone 11 with the other retention jobs; until then snapshots accumulate (development data only). Blobs are already removed when their last project is purged | Accepted |
| 4 | Hotspots rank files by total complexity × log2(2 + lines of code), labeled approximate | Accepted |
| 5 | Graph and impact warning codes are lower case (`unresolved_imports_present`), like the API's other codes, instead of SYSTEM_DESIGN's upper-case example | Accepted |
| 6 | Commit Milestone 6 | Committed locally; not pushed |

### Implementation choices made in Milestone 6 (within accepted ADRs)

- The sandbox hands parsed files' bytes to the worker as `contents/<sha256>`; the worker never
  opens the archive itself, and checks each content's size and hash before storing it.
- Blob writes and blob cleanup take the same transaction-scoped advisory lock per workspace, so a
  purge can't delete a blob an analysis is about to reuse.
- Exploration reads only finished snapshots (`ready` or `partial`, else 409 `snapshot_not_ready`);
  every list uses an opaque keyset cursor over a unique sort key. Symbol-search cursors carry the
  database's `lower(name)`, not Python's, which differ for some non-ASCII letters.
- Symbol search ranks exact, prefix, substring, qualified-name and trigram (`pg_trgm`, enabled by
  migration `0004`) matches in that order, and labels each hit.
- Graph and impact use resolved edges only; caps, focus depth and impact depth are bounded, and
  search, graph and impact run under a 5-second statement timeout (503 `query_timeout`).
- File content is returned inside JSON as text, decoded the way the analyzer decoded it.
- The flaky Milestone 3 CSRF token test (it tampered with a token's last character by setting it
  to `A`, a no-op once in 64 runs) now always changes the character.

### Approved by the owner on 2026-12-12 (Milestone 5)

The owner approved all recommendations and the commit.

| # | Decision | Outcome |
|---|---|---|
| 1 | Reference confidence values are `name_match`, `import_match` and `unresolved` instead of the planned `exact` and `name_match`: no name-based match is exact, and unmatched bases and decorators stay visible. DATA_MODEL §4.4 updated | Accepted |
| 2 | The hotspot ranking (complexity combined with size) moves from the analyzer to the Milestone 6 query layer; the analyzer records the inputs (complexity, nesting, lines, fan-in and fan-out) | Accepted |
| 3 | A tree-sitter crash fails the whole analysis (R23) instead of one file | Accepted for now; revisit in Milestone 11 |
| 4 | Snapshots made in Milestone 4 keep their schema 1 summary; nothing is backfilled (re-upload to get the new analysis) | Accepted: development data only |
| 5 | Commit Milestone 5 | Committed locally; not pushed |

Docker's disk image move (approved in Milestone 4) is still pending: Docker Desktop's window
didn't accept automated input, so it needs the owner's clicks (Settings → Resources → Advanced →
Disk image location → `D:\DockerDesktopData` → Apply & restart).

### Implementation choices made in Milestone 5 (within ADR-0011)

- Results schema version 2 stores symbols, edges, references and diagnostics as tables of rows
  under fixed column lists: compact, and one-to-one with the Milestone 6 tables. The worker
  recomputes the whole summary from the rows and rejects any mismatch.
- Files are analyzed as they're read and their bytes dropped, so the sandbox's memory holds results,
  not the repository.
- Dependency, build and environment folders are invisible to import resolution, so a vendored or
  built copy can't turn an external import into a resolved one; generated and minified files stay
  resolvable because code imports them.
- Columns are 1-based characters, not bytes; ends are exclusive; decorated definitions start at
  their first decorator.
- Python lists a name assigned several times once (first assignment); module-level `const` in
  JavaScript/TypeScript is `constant`; JSX elements with a capitalized or dotted name count as
  calls (component use).
- Rows over the limits are dropped from the end of each table in a fixed order, so parents always
  precede children and the snapshot is marked `partial`.
- tree-sitter and its grammars are pinned to minor versions and recorded with every snapshot
  (migration `0003`, `adapter_versions`); the analyzer version is the package version (0.2.0).
- Golden files are regenerated only on request (`CODEATLAS_UPDATE_GOLDEN=1`) and reviewed line by
  line; fixture content that `.gitignore` would exclude is added to the archives by the tests.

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

- First local commit approved and made (`a298c5e`).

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
| Docker disk location or C: space | Approved in Milestone 4; still to be done (owner's clicks, see above) | Move Docker's disk image to D: |

## 6. Milestone log

### Milestone 12 — Quality, accessibility and performance (started 2026-12-26)

| # | Task | Status |
|---|---|---|
| 1 | Show hidden and right-to-left characters in repository paths and pull requests (SR-12, the last open finding of Milestone 11) | Done 2026-12-26 |
| 2 | A general request limit per user (security review §4) | Next |
| 3 | Reliable E2E runs on a busy machine: job-backed waits, one worker (R33) | Pending |
| 4 | Measure and fix performance: NFR-PERF-1 to 3, query plans, large repositories (reference dataset needed) | Pending |
| 5 | Accessibility and keyboard journeys, phone layouts (NFR-A11Y-1, AC-13) | Pending |
| 6 | Loading and error states, pagination, useful logs | Pending |
| 7 | Quality report with before and after evidence | Pending |

**Task 1.** Tests first: 15 new unit and component cases, one changed, and the extended `web-security.spec.ts` failed on
the old code (the E2E test against the old production build), then passed. `revealHidden` in
`lib/format.ts` is display only; links and look-ups keep the real path. Names in Hebrew, Persian and
Hindi, and emoji, stay as they are. Checks: Prettier, ESLint, types, 61 unit and component tests, build,
and all 16 E2E tests in one run. The backend suite wasn't rerun: no Python file changed since its last
full run.

### Milestone 11 — Security and reliability review (2026-12-26)

**Report:** [SECURITY_REVIEW.md](security/SECURITY_REVIEW.md). 12 findings (2 high, 3 medium, 7 low);
11 fixed here, the last low one (SR-12) as Milestone 12's first task. High: linking GitHub offered repositories the user can't access
(SR-01), and one account could stall the API (SR-02).

**Built:** migration `0008` (repositories per GitHub installation, least-privilege retention rights);
hourly deletion of expired rows and the latest-10 rule for analyses; body limit, separate pool for
side writes, per-user hourly limits, edge timeouts; stricter production settings; safer redirects.

| Check | Result |
|---|---|
| Backend suite, in parallel shards | 716 of 717 passed; one new test hit the tests' 1-second database connection timeout while five shards ran together, and passed when its file was rerun (34 passed with the AI tests) |
| Ruff, mypy, import contracts | Clean |
| Web: Prettier, ESLint, types, 46 unit and component tests, production build | Pass |
| E2E (Edge, production build, separate stack) | 13 of 16 passed; the other 3 met the 20-an-hour limit on emailed links, used up by the hostile-value runs, and passed after resetting that counter |
| pip-audit, `pnpm audit`, gitleaks | Nothing new (details in the report) |

**Problems met:** repeating the stalled-upload attack after the first fix showed a second cause (nested
connections from one pool), which the first regression test had missed.

**Not done:** see the report's §4. Notably the sandbox still shares the worker's container, and
accounts and workspaces can't be deleted. Orphaned files (R26) and the audit purge moved to Milestone 13.

### Milestone 10 — Team invitations (2026-12-25)

**Built** ([ADR-0021](architecture/decisions/0021-workspace-invitations.md)): migration
`0007` (`invitations` with forced row-level security, outbox columns), invite, renew, revoke,
preview and accept in `codeatlas.tenancy.invitations` with 5 API routes, the invitation email, a
Members card in workspace settings (roles, remove, leave, invite, open invitations) and the
`/invite` page. Also fixed: the overview and documentation pages scrolled sideways on narrow
screens (long paths, the results digest).

| Check | Result |
|---|---|
| Backend suite, in parallel shards in the container | 702 passed (11 new invitation tests, 3 new routes in the cross-tenant matrix); import contracts kept |
| Ruff, mypy (native) | Clean |
| Web: Prettier, ESLint, types, unit and component tests, production build | Pass; 42 tests (6 new) |
| E2E (Edge, production build, a separate stack with its own database) | Full run: 14 of 16 passed, invitations included; the documentation and journey tests timed out with the machine at 100% CPU. Rerun alone: documentation passed, journey timed out again, then passed (57 s) once the other CodeAtlas stack was stopped |

**Not done / limits:** no usage quotas or plan limits (postponed with billing). Expired invitations
stay listed until the retention jobs (Milestone 11). `github.spec.ts` expects GitHub to be off, so it
fails against a stack whose `.env` has a GitHub App configured. gitleaks and pip-audit weren't run
(CI runs them); no dependency was added.

### Milestone 9 — GitHub integration (2026-12-16 to 2026-12-17)

**Verified first:** GitHub's documentation (app JWTs at most 10 minutes; installation tokens one
hour and limitable per request; `X-Hub-Signature-256` with GitHub's published test vector;
redeliveries keep their delivery ID; answer within 10 seconds; setup URL `installation_id` can be
spoofed; zipball redirects; 3,000 files per pull request; user authorization with `state` and
PKCE; `GET /user/installations`). Not stated there, so handled defensively: the archive's
top-level folder name and the exact permission behind the zipball and push events.

**Built:** migration `0006` (four tenant tables with forced row-level security, the webhook
delivery table, `source_uploads.origin` and `commit_sha`, job kind `github_import`, a worker
policy scoped to one installation ID, least-privilege grants); analyzer 0.2.1 (strip a single root
folder on request); `codeatlas.github`: client (app JWT, read-only installation tokens, archive
download with a host allowlist, no token on the redirect and a size cap, user authorization with
PKCE, error mapping incl. rate limits), linking, connections, sync and pull request requests,
`github_import` jobs through the existing archive pipeline, webhook signature check, reduction and
worker routing, pull request impact on read; 14 API routes; settings that keep it off until every
value is set (empty placeholders included); HTTP client logs limited to warnings. Web: GitHub card
in workspace settings (install link, link, installations, unlink), project GitHub card (choose a
repository, sync status in words, settings, import the latest commit, disconnect, pull requests,
analyze one by number), pull request page (changed files, dependents with completeness).
Docs: [GITHUB.md](integrations/GITHUB.md) (owner setup), ADR-0020, threat model §4.10
(T-GH-1 to T-GH-7), data model, system design, API reference, README, `.env.example`.

**Checks:**

| Check | Command | Result |
|---|---|---|
| GitHub tests | pytest `test_github_api.py`, `test_github_webhooks.py` | 35 passed: GitHub's signature test vector; forged, other-user, reused and wrong-code links; viewers and members can't link; read-only token permissions and JWT checked by the fake GitHub; import with root folder stripped and analysis; repeated sync imports nothing; archive redirect to another host refused; no token in any table or log; unsigned and tampered webhooks 401; replay answered `duplicate`; push to other branches ignored; pull request impact; uninstall stops imports; another workspace's installation untouched; RLS shows the worker only the named installation |
| Tenant isolation | pytest `test_tenant_isolation.py` (+ sensitive fields, OpenAPI) | 61 passed; the 12 workspace-scoped GitHub routes added to the cross-tenant matrix |
| Settings | pytest `test_config.py` | 24 passed (GitHub off until every value is set) |
| Component tests | Vitest `components/github` | 7 passed |
| E2E | Playwright `github.spec.ts` (Edge) | Passed: screens explain GitHub is off, linking 409, webhook 404, no request to github.com, no serious accessibility violations |
| API contract | `pnpm openapi` | 11 paths and 14 schemas added; no existing schema changed |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found |
| Doc links | relative Markdown links | 344 checked, none broken |
| Full suite | `pnpm check` | Lint, mypy, import contracts clean; pytest 687 passed, 1 failed (the role-matrix test didn't yet list admins' new `integrations:manage`; fixed, file rerun: 45 passed; the full 10-minute suite was not rerun). Web: format, ESLint, types, 36 unit and component tests, production build pass (after formatting one file) |
| Full E2E | `pnpm test:e2e` (Edge, dev server) | Run 1: 12 passed, 3 timed out right after `next build` (R28: first-visit compiles). Run 2: 14 passed, 1 timed out: the documentation job waited behind other tests' analyses on the single worker (log: queued, then succeeded) (R33). The failed specs rerun together: 4 passed |

**Problems met:** the API role can only insert webhook deliveries, so `ON CONFLICT` with a target
and the ORM's `RETURNING` both failed for lack of `SELECT`; replaced by a core insert that
treats a unique violation as a duplicate. The worker's scratch folders are allow-listed by
prefix; `github-` was added. Lucide no longer ships brand icons, so the GitHub buttons use a
branch icon. Empty `CODEATLAS_GITHUB_*` placeholders failed settings parsing; they now mean
"not configured".

**Not done / limits:** not run against real GitHub (R32). Webhooks need a public URL. Pull request
impact follows at most 50 changed parsed files and only static imports; files the analyzer
doesn't parse aren't followed. Installation tokens are fetched per job, not cached.

### Milestone 8 — Documentation generation and the optional AI layer (2026-12-12 to 2026-12-13)

**Built:** migration `0005` (`documents`, `ai_settings`, `ai_requests`, each with forced row-level
security and least-privilege grants; two new job kinds); `codeatlas.documents`: the deterministic
generator (`doc.v1`, seven sections from indexed facts only, known limitations included), content
as typed blocks, Markdown export with repository text escaped and JSON export with sorted keys,
`generate_document` jobs, four API routes; `codeatlas.ai`: provider-independent contracts,
disabled, mock and Anthropic providers (official SDK, structured output, token counting before
sending, output cap, timeout, SDK retries, refusals as outcomes, optional server-side refusal
fallback, SDK loaded only when used), evidence packs (one module's facts and bounded code
excerpts, secrets redacted), a versioned prompt that treats repository text as data, citation and
name validation, owner opt-in after a versioned disclosure, per-workspace monthly budgets with
worst-case reservations under a lock, usage records without content, `ai_explain` jobs that keep
their lease alive during the provider call, three API routes. Web: a Docs tab (generate, read,
export; locations link to files by path), "Explain with AI" on module pages with the disclosure
before anything is sent, workspace Settings for owners. Docs: [privacy/AI.md](privacy/AI.md)
(privacy, cost review, configuration, getting a key), ADR-0014 implementation and verification,
THREAT_MODEL T-AI-1 to T-AI-5, DATA_MODEL, SYSTEM_DESIGN §11, API README, README,
LOCAL_DEVELOPMENT, `.env.example` (AI disabled by default, key placeholder empty).

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 |
| Python formatting, lint, types | `ruff format --check`, `ruff check`, `python -m mypy` (strict) | Pass; no issues in 150 source files |
| Module contracts | `lint-imports` (container) | 2 kept, 0 broken |
| Python tests | `pnpm test:py` (container) | **630 passed** (538 before this milestone) |
| Golden documentation (AC-11) | `test_documents_api.py` | The `ts_monorepo` fixture's Markdown matches `tests/golden/ts_monorepo_document.md` (205 lines, reviewed by hand); two analyses of one archive give byte-identical Markdown and JSON; no AI content in deterministic documents; viewers read but can't generate; `409` for unfinished analyses; hostile file names and docstrings can't format, link or inject HTML into the Markdown (7 tests) |
| Markdown rendering | `test_document_content.py` | Escaping, line-start markers, code spans, cells, determinism regardless of key order, AI label first (18 tests) |
| AI units | `test_ai_units.py` | Redaction, validation (no evidence, unknown IDs, unsupported names, caps), the evidence JSON keeps repository text inside strings, provider selection, and the Anthropic provider over a mock transport: request body and headers (model, `max_tokens`, `output_config` with schema and effort, no thinking or tools, refusal fallback on or off), refusals, truncation, invalid output, the answering model, error codes (38 tests) |
| AI through the API (AC-12, AC-15) | `test_ai_api.py` (mock provider, socket guard) | Disabled states say why and send nothing; only owners enable, only with the current disclosure, audited; viewers can't ask; a cited, labeled explanation is stored and reused; uncited, wrongly cited, refused, truncated and failed answers store nothing; unsupported statements removed and counted; turning AI off stops queued requests; budgets refused at request and at run time; usage rows hold counts only; neither code, its secret nor evidence appear in logs (22 tests) |
| Isolation and schema | `test_tenant_isolation.py`, `test_schema.py` | The 7 new workspace routes answer `404` to outsiders and `401` without a session; RLS forced on the 3 new tables; grant matrix updated on purpose; migrations roll back and reapply |
| Web | `pnpm check:web` | Prettier, ESLint, TypeScript pass; **29 tests** (was 25); production build includes `/docs` and `/settings` |
| End to end, dev server | `playwright test`, Edge | **14 passed** (was 13), including `documentation.spec.ts`: generate from the UI, read, export, follow a location to its file, AI off explained on the module page and in Settings, axe on four pages |
| End to end, production build | `CI=1 playwright test` (`next start`), Edge | **14 passed** |
| Browser walkthrough | Browser pane, with the mock provider via a temporary Compose override (removed afterwards) | Owner opt-in, disclosure dialog, explanation job, labeled explanation with linked evidence, no console errors; stack restored to AI off |
| API contract | `pnpm openapi` | 8 new schemas, 5 new paths (7 operations); nothing removed or changed |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found (after fake test tokens were assembled at run time) |
| Supply chain | `uv.lock` | `anthropic` 2.20.0 (uploaded 2026-12-10), `jiter` 0.19.0, `docstring-parser` 0.18.0, `sniffio` 1.3.1 added |
| Docs | Link check | 162 relative links and anchors resolve |

**Defects found and fixed during the milestone:** Markdown escaping too broad (backslashes before
every period), then a `|` escaped twice, which would break tables; line-start escaping applied
mid-line; a misleading reason for minified files; "1 import(s)" wording; the evidence JSON let
repository text spell out a fake closing tag; the name check accepted a path because of its `.ts`
extension; the worker's health check exceeded its timeout once the AI code was imported at start
(R30); a document title broke mid-word; usage shown twice in Settings; an upload E2E test whose
60-second poll ran inside a 30-second test limit; fake secrets in tests flagged by gitleaks.
Docker Desktop stopped during a break and was restarted (as in R25); the stack came back healthy.

**Not run or not verified:** the real Anthropic API (R31): nothing has been sent to it, so
explanation quality, real token counts and cost are untested and the cost figures are estimates;
GitHub Actions (no remote); E2E with Playwright's bundled Chromium, Firefox or WebKit; screen
readers; usage-record pruning after 90 days (Milestone 11); per-user rate limits on explanation
requests (Milestone 11).

### Milestone 7 — Frontend product experience (2026-12-12)

**Built (`apps/web`):** landing page (what the product does, how, and what it won't do);
sign-up, sign-in, forgot and reset password, email verification; an app shell with a session
guard, workspace switcher, verification banner and sign-out; the projects list with a create
dialog; the project page with the latest analysis (KPI tiles, files by language), ZIP upload
(drag and drop or a file picker; extension, size and signature checked before sending; upload
progress; job progress with retry and cancel), analysis history and activity; the analysis
explorer: overview (figures, import resolution, file statuses, hotspots, largest and most
depended-on files, external packages, diagnostics, analyzer versions), files (lazy ARIA tree with
keyboard navigation, source view with line links, imports, importers, symbols and diagnostics per
file), symbols (debounced ranked search with filters and match labels, detail with members and
references), graph (Cytoscape.js loaded on demand; folder or file level, two layouts, focus and
depth, external packages, find, keyboard shortcuts, caveats, legend, and a synchronized list
view), impact (file picker, depth, dependents with distances and evidence paths, completeness)
and diagnostics (severity filter, paging); loading, empty, error, not-found and permission states
throughout; a nonce-based Content Security Policy (`src/proxy.ts`). Docs: ADR-0018 and ADR-0019
(proposed), THREAT_MODEL (T-AUTH-2, T-WEB-1, T-WEB-2, T-WEB-3), README, LOCAL_DEVELOPMENT.

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 (before the lucide-react pin change; `pnpm check:web` rerun after it: pass) |
| Python | `pnpm lint:py`, `pnpm test:py` | Ruff and mypy clean (129 files); import contracts 2 kept; **538 passed** (no backend changes) |
| Web static checks and build | `pnpm check:web` | Prettier, ESLint (0 warnings), TypeScript pass; production build succeeds (all pages dynamic, for the nonce) |
| Unit and component tests | `vitest run` | **25 passed** (was 4): archive checks, open-redirect guard, line ranges, older summaries, error messages, meter list, error and permission states, API status, file-tree keyboard model, graph element mapping and list view |
| End to end, dev server | `playwright test`, Edge | **13 passed** (was 9) |
| End to end, production build | `CI=1 playwright test` (`next start`), Edge | **13 passed**; CSP has no `'unsafe-eval'` |
| Primary journey | `journey.spec.ts` | Sign up through the form, create a project in the dialog, a non-ZIP refused before upload, ZIP uploaded and analyzed, then overview, tree by keyboard, source, symbol search and references, graph diagram and list, impact (2 dependents) |
| Accessibility | axe-core, WCAG 2 A/AA | No serious or critical violations on 17 page states, including all six explorer views, the project and workspace pages on a 375-pixel screen in dark mode |
| Responsive layout | `journey.spec.ts` | Nothing wider than a 375-pixel screen on eight pages (wide tables and code scroll in their own boxes) |
| CSP (T-WEB-1) | `web-security.spec.ts` | Nonce on every script, a new nonce per response, `'strict-dynamic'`, `object-src`, `base-uri`, `frame-ancestors` `'none'` |
| Hostile repository content (T-WEB-1, T-WEB-3) | `web-security.spec.ts` | File names, folder names, source, docstrings and import paths carrying `<script>`, `<img onerror>` and `<svg onload>` shown as text on eight views; no script ran, no dialog opened |
| Manual browser walkthrough | Browser pane on <http://localhost:8090> | All screens on a real analyzed upload; graph layouts, selection sync and canvas taps; no console errors |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found |
| Supply chain | `pnpm install --frozen-lockfile` | Lockfile passes pnpm's policies (every version at least a day old; no exceptions) |
| Docs | Link check | 152 relative links and anchors resolve |

**Defects found and fixed during the milestone:** graph nodes piled at the origin and broke after
a selection (layouts now run without animation, randomized and fitted); Enter in the new-project
dialog closed it (focus now goes to the first field); tree items had no accessible names; the
header overflowed phone screens; dark-mode primary buttons had 4.4:1 contrast (now indigo-400,
above 4.5:1); the API client captured `fetch` once, so tests couldn't replace it; the project
page's breadcrumb named the workspace while the explorer's said "Projects"; "1 files"-style
plurals. A release-age exception for `lucide-react` 1.91.0 (published the same day) was added
during the milestone and then removed by pinning 1.90.0.

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium,
Firefox or WebKit (Edge only); screen-reader testing with NVDA or VoiceOver (axe and keyboard tests
only); the graph on snapshots near the PRD §9 limits (Milestone 12); visual review of every state
in light mode on a phone (checked by tests, not by eye).

### Milestone 6 — Search, graph model and impact analysis foundations (2026-12-12)

**Built:** migration `0004` (`pg_trgm`; `blobs`, `snapshot_directories`, `snapshot_files`,
`symbols`, `dependency_edges`, `symbol_references`, `diagnostics`, each with forced row-level
security, composite foreign keys inside the workspace, the indexes of DATA_MODEL §6, read-only
grants for the API and insert grants for the worker); persistence in the worker (contents handed
over by the sandbox, checked and stored once per workspace; all rows written through staging tables
in the transaction that marks the snapshot ready); blob cleanup in the project purge; ten
read-only API routes: snapshot history and summary, lazy tree, module detail, file content, symbol
search and detail, diagnostics, the `graph.v1` dependency graph (directory or file level, focus and
depth, external packages, caps with explicit truncation, warnings) and `impact.v1` change impact
(reverse BFS with distances, shortest-path evidence and completeness reasons); statement timeouts
for expensive queries. Docs: API README (endpoints and exploration rules), DATA_MODEL,
SYSTEM_DESIGN §6 and §10, THREAT_MODEL (T-TEN-4, T-WEB-3, T-API-4), ANALYSIS, README.

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 |
| Python formatting, lint, types | `ruff format --check`, `ruff check`, `python -m mypy` (strict) | Pass; no issues in 129 source files |
| Module contracts | `lint-imports` (container) | 2 kept, 0 broken |
| Python tests | `pnpm test:py` (container) | **538 passed** (510 before this milestone), none skipped |
| Coverage | `pytest --cov --cov-branch` on the snapshot and worker tests | New code 95% branch: routes 99%, persistence 98%, graph and impact 97%, queries 91% |
| Schema | `test_schema.py` | Models and migrations agree; RLS forced on all 7 new tables; grant matrix updated on purpose; migrations roll back and reapply |
| Persistence | `test_a_finished_analysis_is_stored_as_rows` | Row counts per table equal the results summary; every parsed file's content stored |
| Blobs (T-TEN-4) | `test_blobs_are_shared_within_a_workspace_and_removed_with_their_last_project` | Shared within a workspace, separate rows and prefixes across workspaces, removed when their last project is purged |
| Graph (AC-10) | `test_the_file_graph_holds_exactly_the_verified_edges`, directory roll-up, focus, external and cap tests | Exactly the 8 node and 8 edge expectations derived by hand from the monorepo fixture's 9 resolved imports; caps report omitted nodes and edges |
| Pagination (AC-10) | `test_paging_through_10000_symbols_returns_each_exactly_once` | 10,000 symbols in 50 pages, each exactly once |
| Impact (FR-IMP-1) | Impact tests | Distances, shortest paths, depth limits, reasons; a clean snapshot is `complete_for_static_imports` |
| Isolation (AC-2) | `test_tenant_isolation.py` | All 27 workspace routes (10 new) return 404 to outsiders and 401 without a session; the database hides the new tables' rows without a workspace context |
| Timeouts (T-API-4) | `test_slow_queries_are_stopped_and_reported` | A query over the limit becomes `query_timeout` (503) |
| Migrations on the dev database | `python -m codeatlas.db.migrate upgrade` and `check` | `0003 -> 0004` applied; models and schema agree; readiness 200 |
| Web | `pnpm check:web` | Pass |
| API contract | `pnpm openapi` | 44 operations (34 before) |
| End to end | `playwright test`, Edge | **9 passed**; the upload test now also searches, graphs and reads the source of the analyzed snapshot through the edge proxy |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found |
| Dependencies | `uv.lock`, `pnpm-lock.yaml` | Unchanged (no new dependencies) |
| Docs | Link check | 146 relative links and anchors resolve |

**Defects found and fixed during the milestone:** `COPY FROM` is refused by PostgreSQL on tables
with row-level security (found while designing; loading goes through staging tables); Python's and
PostgreSQL's `lower()` disagree for some non-ASCII letters, which could have skipped or repeated
search results across pages; a flaky Milestone 3 token test.

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium;
query latency against NFR-PERF-1 on the reference dataset (Milestone 12); graph and impact on
snapshots near the PRD §9 limits (they load the snapshot's edges into the API process, bounded by
the statement timeout until Milestone 12 measures them); snapshot retention (Milestone 11).

### Milestone 5 — Static analysis engine (2026-12-12)

**Built:** the language-neutral model; classification (languages, ignored folders, binary,
minified and generated files); decoding with PEP 263 and newline normalization; the Python adapter
(`ast` and `tokenize`) and the JavaScript/TypeScript adapter (tree-sitter JavaScript, TypeScript
and TSX grammars), both iterative; Python and JavaScript/TypeScript resolvers (source roots,
relative imports, submodule splitting; extension and `index` probing, `paths`, `baseUrl`, relative
`extends`, workspace packages, Node built-ins); approximate references; line counts, complexity,
nesting, fan-in and fan-out; the pipeline inside the existing sandbox run; results schema version 2
with row limits, a byte budget and strict worker-side validation; snapshots marked `partial` when
limits are reached; migration `0003` (`adapter_versions`); the API exposes the new summary and
versions. Documentation: [ANALYSIS](architecture/ANALYSIS.md) (with parser limitations), and
updates to DATA_MODEL, SYSTEM_DESIGN, THREAT_MODEL, the API README and LOCAL_DEVELOPMENT.

**Verification performed (real results, final state):**

| Check | Command | Result |
|---|---|---|
| One entry point | `pnpm check` | Exit code 0 |
| Python formatting, lint, types | `ruff format --check`, `ruff check`, `python -m mypy` (strict) | Pass; no issues in 124 source files |
| Module contracts | `lint-imports` (container) | 2 kept, 0 broken |
| Python tests | `pnpm test:py` (container) | **510 passed** (377 before this milestone), none skipped |
| Coverage | `pytest --cov --cov-branch` on `analysis/tests` | Analysis package 93% branch (adapters 90% and 96%, resolvers 89% and 97%, engine 95%; the sandbox CLI shows 60% because it runs in a child process coverage doesn't follow) |
| Golden files (AC-7) | `test_*_adapter.py`, `test_engine.py` | 11 adapter fixtures and 2 sample repositories match their golden files; every golden file was reviewed by hand against its source |
| Malformed and pathological input (FR-ANL-6) | Adapter and engine tests | Syntax errors, undecodable files, bad coding cookies, null bytes, binary content, deep nesting, long operator chains, an adapter defect and a parser recursion limit each stay within their file |
| Determinism (AC-8) | `test_the_same_input_gives_the_same_digest` | Identical digests across runs and across reversed ZIP entry order |
| Results validation (T-ANL-4) | `test_results_and_sandbox.py` | 33 kinds of tampered results refused; partial results and the byte budget accepted only when consistent |
| Hostile code (T-ANL-1) | `test_hostile_code_is_parsed_never_run` | Python, `setup.py`, `.pth`, Node.js and `postinstall` code that would leave files when run leaves none |
| Configuration escape (T-ANL-5) | `test_configuration_never_reaches_outside_the_archive` | `extends`, `baseUrl` and `paths` pointing outside are ignored |
| Worker end to end | `test_jobs_and_worker.py` | Real sandbox run records the summary and parser versions; over-limit results make a `partial` snapshot |
| Migrations on the dev database | `pnpm infra:up` | `Running upgrade 0002 -> 0003`; readiness 200 with migrations at head |
| Web | `pnpm check:web` | Pass |
| API contract | `pnpm openapi` | Regenerated; snapshots gain `adapter_versions` |
| End to end | `playwright test`, Edge | **9 passed**; the upload test now asserts symbols from a Python and a TypeScript file and the recorded parser versions |
| Real code | `.data/scratch/corpus.py` in the tools container | CPython 3.14 standard library: 652 files in 20.9 s; `happy-dom`: 1,832 files in 8.4 s; `react-dom`: 38 files in 7.7 s; all results valid (ANALYSIS §7) |
| Secrets | gitleaks 8.30.1 `dir` | No leaks found (after replacing an example key in the API README that matched the generic rule) |
| Python advisories | pip-audit 2.10.1 on `uv export` (container) | No known vulnerabilities in 53 packages, including the three new tree-sitter packages |
| JavaScript dependencies | `pnpm-lock.yaml` | Unchanged (no new JavaScript dependencies) |
| Docs | Link check | 144 relative links and anchors resolve |

**Defects found and fixed during the milestone:** resolution saw ignored folders (a `.venv` copy of
a package would have made its import "resolved", a `build/` copy ambiguous); a `rot13` coding
cookie raised `LookupError` past the decoder; TypeScript method decorators (siblings, not children,
in that grammar) and dotted JSX components were missed; three crafted inputs (`declare module ""`,
`import "node:"`, a 300-character Python module name) could have produced results the worker
rejects, failing the whole analysis; a tuple combined with `|` in an `isinstance` check (accepted by
mypy, rejected at run time); fixture folders that `.gitignore` excludes would never have reached CI;
the parse-error message blamed users' code for parser limits; the system design's failure table
named a nonexistent error code. Each has a test or a doc fix.

**Not run or not verified:** GitHub Actions (no remote); E2E with Playwright's bundled Chromium;
analysis on macOS or native Windows Python (Smart App Control blocks native extensions; the
containers are Linux); performance at the PRD §9 limits (Milestone 12); per-file result rows in the
database (Milestone 6).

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

1. Owner: say when to start Milestone 12's second task.
2. Owner, optional: a GitHub App is configured locally; try the integration with a real repository
   ([steps](integrations/GITHUB.md)); keys go only into `.env`.
3. Owner, when convenient: move Docker's disk image to D:.
4. Claude, on the owner's word: Milestone 12, task 2 (the list is in §6). Nothing since `e0f0b7e` is pushed.
