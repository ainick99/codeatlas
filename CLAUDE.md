# CLAUDE.md — CodeAtlas Cloud Studio

## Sources of truth

- `CODEATLAS_BUILD_PLAN.md`: product brief, engineering rules (§3) and the gated prompt
  sequence (Prompts 0–15). Re-read the relevant prompt before starting a milestone.
- `docs/BUILD_STATUS.md`: current milestone, environment, risks, decisions, next actions.
  Read it first in every new session. Update it at the end of each milestone and before
  context runs low.
- `docs/product/PRD.md` and `docs/architecture/` (`SYSTEM_DESIGN.md`, `DATA_MODEL.md`,
  `THREAT_MODEL.md`, `decisions/`): the agreed product scope and architecture. Implementation must
  follow accepted ADRs; a change of direction needs a new ADR, not a silent deviation.

## Working agreement

- Milestones are gated: finish one prompt, run its checks, update `docs/BUILD_STATUS.md`,
  summarize the evidence, then stop and wait for the owner's approval before the next prompt.
- Never commit, push, publish, deploy, create external accounts or incur paid usage without
  the owner's explicit approval.
- Never fabricate command output, test results or completion status; report failures as failures.
- Never execute code from uploaded or analyzed repositories: static analysis only.
- Evidence before AI claims; the product must stay useful with no LLM key configured.

## Commands

- `pnpm infra:up` / `pnpm infra:down`: Compose stack (PostgreSQL, Mailpit, API, worker, Caddy);
  `up` first runs the one-off `migrate` service (database roles + Alembic migrations). Mailpit UI:
  http://localhost:8025.
- `pnpm dev:web`: Next.js on 127.0.0.1:3000; open the app through Caddy at http://localhost:8090.
- `pnpm lint:py` (Ruff, mypy, native) · `pnpm test:py` (import-linter + pytest in the container) ·
  `pnpm check:web` · `pnpm check` (everything) · `pnpm openapi` (regenerate API contract + TS types) ·
  `pnpm test:e2e` (needs the stack; starts the web dev server itself if none is running).
- Database tests create and drop their own throwaway database; never point them at real data.
- Archives, blobs and scratch files go under `.data/` in the repository (on D:), never the system
  drive or temp folders (owner's instruction, 2026-12-11). The worker doesn't auto-reload: restart
  it after changing code it runs.
- Details: `docs/operations/LOCAL_DEVELOPMENT.md`.

## Environment notes (Windows host)

- Windows 11; PowerShell 5.1 is the primary shell, Git Bash is also available.
- **Smart App Control is enforcing.** It blocks uv's `.venv\Scripts\*.exe` launchers and some
  compiled Python extensions (SQLAlchemy, psycopg-binary, grimp). Run Python services, tests and
  tools in the `backend-tools`/`api` containers (ADR-0016); natively use only `uv run ruff ...`
  and `uv run python -m mypy`. Never invoke `.venv\Scripts\*.exe` directly.
- Docker Desktop must be running; starting it also starts other projects' containers that occupy
  ports 8000 and 8080, which is why CodeAtlas uses 8090 (edge), 8100 (API), 5433 (PostgreSQL).
- The project path contains spaces (`D:\Claude Atlas Studio`): always quote paths. For
  `docker run -v`, use PowerShell with the Windows path (Git Bash mangles `path:path` arguments).
- Keep scripts cross-platform (pnpm scripts, uv, Python). No `make`.
- Git for Windows sets `core.autocrlf=true`; the repository enforces LF via `.gitattributes`.
- Drive C: is low on free space (Docker's disk image lives there); avoid large downloads to C:.
- Local E2E: `E2E_BROWSER_CHANNEL=msedge` uses the installed, signed Edge.
