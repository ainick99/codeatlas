# ADR-0002: Modular monolith in a polyglot monorepo

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The build plan proposes a monorepo with `apps/web`, `apps/api`, `apps/worker`,
`packages/shared-types`, `packages/ui`, `analysis/core` and per-language adapters, and asks to avoid
premature microservices and to refine the layout after analysis. The API and the worker share
almost everything: database models, configuration, storage, job definitions and domain services.
The analysis engine, by contrast, must stay independent of the database and the web layer so that
it can run in a sandbox and be tested as pure functions.

## Options considered

1. **Plan layout as written:** separate `apps/api` and `apps/worker` Python projects plus shared
   packages. Two Python apps would need a third shared package for models and services, adding
   packaging overhead without a deployment benefit, since both would ship together anyway.
2. **One backend codebase with two process types, plus a separate analysis library** (chosen).
3. **Microservices** per domain: network boundaries, distributed transactions and more
   infrastructure for a product that one person builds and operates. Rejected.
4. **Several repositories:** coordination overhead across web, backend and analysis changes.
   Rejected.

## Decision

```text
apps/web            Next.js app (TypeScript), pnpm workspace member
apps/backend        Python package "codeatlas": FastAPI app (api process) and job runner (worker process)
analysis            Python package "codeatlas_analysis": model, adapters, resolvers, metrics, sandbox CLI
infra/compose       Docker Compose for PostgreSQL, Mailpit and Caddy
infra/docker        Dockerfiles
infra/caddy         Caddyfile
docs/               product, architecture (+ decisions), api, security, operations
scripts/            cross-platform helper scripts in Python
.github/workflows   CI definitions
```

- JavaScript uses a pnpm workspace; Python uses a uv workspace with `apps/backend` and `analysis`
  as members and one lockfile.
- `packages/shared-types` is replaced by TypeScript types generated from the API's OpenAPI document
  inside `apps/web`; `packages/ui` is not created until a second frontend needs shared components.
  Both can be added later without moving existing code.
- Module boundaries are enforced with import-linter contracts in CI: `codeatlas_analysis` may not
  import `codeatlas`; only `codeatlas.api` contains HTTP code; domain modules may not import
  `codeatlas.api`.

## Consequences

- One container image serves both the `api` and `worker` commands, so they can't drift apart in
  version.
- Shared code needs no internal package publishing.
- Boundaries depend on tooling discipline (import-linter, reviews) rather than network separation.
- The worker can be scaled independently because it is a separate process, even though it shares
  the codebase.
- Deviation from the plan's suggested tree (`apps/api` + `apps/worker`); needs owner approval.

## Verification

- pnpm 12.25.1 and uv 0.13.12 are installed on the development machine (Milestone 0 inventory).
  Workspace behavior is exercised in Milestone 2.
- import-linter 2.17 is on PyPI (checked 2026-12-10).
