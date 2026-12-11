# Contributing

## Workflow

- Work is delivered in the gated milestones of [`CODEATLAS_BUILD_PLAN.md`](CODEATLAS_BUILD_PLAN.md).
  Each milestone ends with its checks run, [`docs/BUILD_STATUS.md`](docs/BUILD_STATUS.md) updated
  with the commands and real results, and an approval before the next one starts.
- Significant decisions are recorded as [architecture decision records](docs/architecture/decisions/README.md).
  An accepted ADR isn't rewritten; a change of direction is a new ADR that supersedes it.
- Keep documentation in step with behavior in the same change.

## Quality gates

Run `pnpm check` before proposing a change. It runs:

- **Python:** `ruff format --check`, `ruff check` (including security rules), `mypy` in strict
  mode, import-linter module contracts, and pytest (including database tests) in the backend
  container.
- **Web:** Prettier, ESLint (`--max-warnings=0`), `tsc --noEmit`, Vitest, and `next build`.

If you change the API, run `pnpm openapi` and commit the regenerated `apps/web/openapi.json` and
`apps/web/src/lib/api/schema.d.ts`; CI fails when they drift from the code.

CI (`.github/workflows/ci.yml`) runs the same gates plus end-to-end tests, secret scanning
(gitleaks) and dependency audits (pip-audit, pnpm audit).

## Rules that are never relaxed

- Never execute code from uploaded or analyzed repositories; analysis is static only.
- Never commit secrets. `.env` is ignored; `.env.example` holds placeholders only.
- Every workspace-owned query is scoped to the workspace, and every new workspace-scoped endpoint
  gets an isolation test ([ADR-0008](docs/architecture/decisions/0008-tenant-isolation-rls.md)).
- Don't suppress a failing check to make it pass; fix the cause or document the limitation.
- Report results honestly: say what ran, what passed, what failed and what wasn't run.

## Dependencies

- Add dependencies sparingly, with a reason in the change description.
- Python dependencies are locked in `uv.lock`, JavaScript in `pnpm-lock.yaml`; both are committed.
- pnpm refuses dependency install scripts unless they're allowed under `allowBuilds` in
  `pnpm-workspace.yaml`, and waits a day before installing newly published versions.
- Third-party GitHub Actions are pinned to commit SHAs.

## Commits

Small, focused commits with imperative subject lines (for example "Add readiness check for
PostgreSQL"). Nothing is pushed without the project owner's approval.
