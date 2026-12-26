# CodeAtlas Cloud Studio

Turn an unfamiliar repository into an explorable, searchable map, built from static evidence and
never by running the code.

> **Status: Milestone 10 of 15 — team invitations.** Upload a ZIP or import a repository from
> GitHub, explore it in the browser, generate documentation from the analysis and see what a pull
> request affects. Teams work by email invitation; billing is postponed, and
> deployment arrives in a later milestone. Progress, decisions and verification evidence are tracked in
> [`docs/BUILD_STATUS.md`](docs/BUILD_STATUS.md).

## What the product will do

A developer uploads a repository as a ZIP archive. CodeAtlas parses it in a sandbox (Python,
JavaScript and TypeScript first) and produces a file tree, a searchable symbol index, an
import/dependency graph, metrics and complexity hotspots, and generated documentation, shared
within a team workspace. Every structural fact links back to a file and line. An optional AI layer
can explain the evidence, must cite it, and stays off unless a workspace owner enables it.
Details: [product requirements](docs/product/PRD.md).

## What exists today

| Area | Implemented so far (Milestones 2–9) |
|---|---|
| Web app | Next.js 16 product interface on the real API: landing page, sign-up, sign-in and account recovery; workspace switcher; projects; ZIP upload with checks, progress and analysis status; per-analysis overview, keyboard-navigable file tree and source view, symbol search and detail, interactive dependency graph with an accessible list view, change impact and diagnostics; generated documentation with Markdown and JSON export; optional AI explanations behind a disclosure; loading, empty, error and permission states; a nonce-based Content Security Policy |
| API | FastAPI with health and readiness checks, request IDs, problem+json errors, security headers, structured logs; accounts (sign-up, sign-in, sessions, password change, reset and email verification), workspaces, members, roles and email invitations; projects, ZIP uploads and jobs; snapshot exploration (file tree, module and symbol detail, source view, symbol search, dependency graph and change impact) ([endpoints](docs/api/README.md)) |
| Security | Argon2id passwords with a NIST-style policy, server-side sessions in `HttpOnly` cookies, CSRF tokens plus Fetch Metadata checks, rate limits in PostgreSQL, security and audit events, tenant isolation enforced by the API and by forced row-level security, least-privilege database roles |
| Database | PostgreSQL 18 with Alembic migrations, applied by a one-off `migrate` container |
| Projects and ingestion | Projects, ZIP uploads streamed under a size limit with idempotent retries, two lines of archive checks against traversal, bombs, links, lying headers and malformed archives, archive retention and purges |
| Worker | A PostgreSQL job queue with leases, retries, cancellation and per-workspace fairness; each analysis runs in a sandboxed child process; generates documentation and AI explanations; also sends account emails |
| Documentation and AI | Deterministic documentation built only from indexed facts (golden-file tested, byte-identical for identical input). Optional AI explanations: off by default; a provider interface (disabled, mock, Anthropic Claude); owners opt in after a disclosure; every statement must cite indexed evidence or it is removed; token budgets; no prompts or code in logs ([privacy, cost and configuration](docs/privacy/AI.md)) |
| Analysis library | Static analysis of Python (`ast`) and JavaScript/TypeScript (tree-sitter): symbols, imports resolved against the archive, approximate references, line counts and complexity, with documented limits ([analysis engine](docs/architecture/ANALYSIS.md)) |
| GitHub (optional) | A read-only GitHub App: owners link installations through GitHub's user authorization (state and PKCE), projects import a repository's commits as archives through the same checks and sandbox as uploads, signed and de-duplicated webhooks keep the default branch in step and analyze pull requests, and each pull request shows its changed files and what depends on them. No tokens stored. Off until you register your own app: [setup](docs/integrations/GITHUB.md) |
| Local stack | Docker Compose with PostgreSQL 18, Mailpit, Caddy edge proxy, API and worker |
| Quality gates | Ruff, mypy (strict), pytest (including cross-tenant, role-matrix, session and schema tests), import-linter, Prettier, ESLint, TypeScript, Vitest, Playwright, secret scanning, dependency audits |
| API contract | TypeScript types generated from the API's OpenAPI document, with a drift check in CI |
| CI | GitHub Actions workflow, validated with actionlint; first run started by the first push (2026-12-17) |

Screenshots will be captured from the running product in Milestone 14.

## Architecture

A modular monolith in a polyglot monorepo: a Next.js web app; one Python backend codebase that
runs as an API process and a worker process; a separate static-analysis library; PostgreSQL as the
only stateful service besides object storage; Caddy in front so the browser sees one origin.

- [System design](docs/architecture/SYSTEM_DESIGN.md) · [Data model](docs/architecture/DATA_MODEL.md) · [Threat model](docs/architecture/THREAT_MODEL.md) · [Analysis engine](docs/architecture/ANALYSIS.md)
- [Architecture decision records](docs/architecture/decisions/README.md)

```text
apps/web          Next.js app (TypeScript)
apps/backend      Python package "codeatlas": FastAPI API and background worker
analysis          Python package "codeatlas_analysis": static analysis library
infra/            Docker Compose, Dockerfiles, Caddyfile
docs/             product, architecture, decisions, API, operations
.github/          CI workflow
```

## Quick start

Prerequisites: Git, Docker with Compose v2, Node.js 24 or newer (26 LTS recommended), pnpm 12,
and uv 0.13. Exact steps, Windows notes and troubleshooting are in
[`docs/operations/LOCAL_DEVELOPMENT.md`](docs/operations/LOCAL_DEVELOPMENT.md).

```powershell
Copy-Item .env.example .env
pnpm install
uv sync
pnpm infra:up
pnpm dev:web
```

Then open <http://localhost:8090>: the footer should report "API reachable". Create an account,
create a project and upload a repository as a ZIP archive; when the analysis finishes, choose
"Explore the results". Account emails (verification, password reset) arrive in Mailpit at
<http://localhost:8025>.

## Common commands

| Command | What it does |
|---|---|
| `pnpm infra:up` / `pnpm infra:down` / `pnpm infra:logs` | Start (building the backend image if needed), stop, or follow the Compose stack |
| `pnpm dev:web` | Next.js dev server on 127.0.0.1:3000 (reach it through the edge proxy on :8090) |
| `pnpm lint:py` | Ruff format check, Ruff lint, mypy (strict) — run natively |
| `pnpm test:py` | import-linter contracts and pytest, in the backend container against PostgreSQL |
| `pnpm check:web` | Prettier, ESLint, TypeScript, Vitest and a production build |
| `pnpm check` | All of the above |
| `pnpm openapi` | Regenerate `apps/web/openapi.json` and the TypeScript API types |
| `pnpm test:e2e` | Playwright smoke tests against the running stack (`E2E_BROWSER_CHANNEL=msedge` uses an installed Edge) |

## Configuration

All settings are environment variables; [`.env.example`](.env.example) lists them with
development placeholders. Copy it to `.env`, which Git ignores. Never commit real secrets.

## Known limitations

- Foundation only; see the status note above.
- CI has not run yet; the same checks were run locally (see the build status for results).
- On Windows machines with Smart App Control enabled, the Python backend must run in containers
  ([ADR-0016](docs/architecture/decisions/0016-backend-in-containers-for-development.md)).
- Next.js collects anonymous telemetry by default; set `NEXT_TELEMETRY_DISABLED=1` to opt out (CI
  does).

## Security

See [SECURITY.md](SECURITY.md) for reporting and [the threat model](docs/architecture/THREAT_MODEL.md)
for the design. Uploaded code is never executed.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © 2026 Nirjal Prajapati.
