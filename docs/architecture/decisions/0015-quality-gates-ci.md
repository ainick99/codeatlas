# ADR-0015: Quality gates and CI

- **Status:** Accepted — approved by the owner on 2026-12-11; tools pinned and verified in
  Milestone 2
- **Date:** 2026-12-11

## Context

The plan requires formatting, linting, type checks, tests and builds after every increment; CI on
GitHub Actions with dependency and security checks; and honesty about what has and hasn't run.
Nothing may be pushed without the owner's approval, so CI can't run until then.

## Decision

| Area | Python (`apps/backend`, `analysis`) | Web (`apps/web`) |
|---|---|---|
| Packages | uv workspace, one lockfile | pnpm workspace, one lockfile |
| Format | Ruff formatter | Prettier |
| Lint | Ruff, including its security (`S`) rules | ESLint flat config with `eslint-config-next` and typescript-eslint |
| Types | mypy in strict mode with the Pydantic plugin | `tsc --noEmit` (TypeScript 5.9) |
| Tests | pytest with coverage; Hypothesis for property tests of path normalization and archive validation | Vitest with Testing Library |
| End to end | — | Playwright with axe-core |
| Architecture | import-linter contracts ([ADR-0002](0002-modular-monolith-monorepo.md)) | — |
| Dependencies | Audit of locked dependencies | Audit of locked dependencies; install scripts restricted to an allowlist |

- **ESLint version:** ESLint 10 if `pnpm install` resolves cleanly; otherwise the 9.39 maintenance
  line. Reason: `eslint-plugin-jsx-a11y` 6.10.2 declares peer support only up to ESLint 9, while the
  Next.js 16 guide says `eslint-config-next` 16.4 and later supports ESLint 10. Settled at install.
- **Type checker:** mypy over ty: ty 1.3.0 is marked stable and is much faster, but mypy's plugin
  support (Pydantic) and maturity matter more here; ty may be added later as an extra fast check.
- **One entry point** runs the same checks locally and in CI (exact form decided in Milestone 2).
- **CI (GitHub Actions):** jobs for backend, analysis, web, end-to-end and container builds;
  PostgreSQL 18 as a service container; least-privilege `permissions`; third-party actions pinned
  to commit SHAs; no secrets exposed to pull requests from forks. Workflows are linted locally (for
  example actionlint through Docker) and run only after the owner approves pushing to GitHub.
- **Secret scanning** runs in CI and as a local check.
- Coverage is reported, not gamed: security-critical modules (identity, tenancy, ingestion, jobs)
  are expected to be thoroughly covered; there's no single global percentage target.

## Consequences

- Every milestone report lists the exact commands run and their real results.
- Until the repository is pushed, "CI" means the same commands run locally; reports must say so.

## Verification

- PyPI, 2026-12-10: ruff 0.17.7, mypy 2.4.1, ty 1.3.0 (Production/Stable), pytest 9.2.0,
  hypothesis 6.170.40, import-linter 2.17.
- npm registry, 2026-12-10: eslint 10.16.0 (`maintenance` tag 9.39.5), typescript-eslint 8.75.0,
  eslint-config-next 16.5.1, eslint-plugin-jsx-a11y 6.10.2 (peer ESLint up to 9),
  eslint-plugin-react-hooks 7.1.1 (peer includes ESLint 10), prettier 3.10.2, vitest 5.1.2,
  @playwright/test 1.65.2, @axe-core/playwright 4.14.1.
- Next.js 16 upgrade guide, "Installation fails after upgrading ESLint" section, read 2026-12-11.
