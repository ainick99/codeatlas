# ADR-0003: Runtime and toolchain versions

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The project starts in December 2026 and should run on supported runtimes for its whole life as a
portfolio piece, while every library it depends on must actually support those runtimes. The plan
forbids assuming versions; the facts below were checked on 2026-12-10 and 2026-12-11.

## Verified facts

| Topic | Fact | Source |
|---|---|---|
| Python lifecycle | 3.13 security-only (EOL 2029-10); **3.14** bugfix (released 2025-10-07, EOL 2030-10); 3.15 bugfix (released 2026-10-09, EOL 2031-10) | `peps.python.org/api/release-cycle.json` |
| Python wheels | pydantic-core 2.50.5, psycopg-binary 3.3.10, argon2-cffi-bindings 26.2.0, tree-sitter 0.27.0 and the JavaScript/TypeScript grammars publish wheels for Windows x64 and Linux x86_64 on both 3.14 and 3.15 | PyPI JSON API |
| Python images | `python:3.14.11-slim` and `python:3.15.3-slim` exist | Docker Hub API |
| Node.js lifecycle | 24 "Krypton" in maintenance since 2026-10-20, EOL 2028-04-30; **26 "Lithium"** LTS since 2026-10-28, maintenance from 2027-10-20, EOL 2029-04-30 | `github.com/nodejs/Release` schedule |
| Node.js on the dev machine | 24.14.0; six security releases have shipped since (latest 24.24.0) | `nodejs.org/dist/index.json`, M0 inventory |
| Next.js requirements | Node.js ≥ 20.9.0; TypeScript ≥ 5.1.0 | Next.js 16 upgrade guide |
| TypeScript | Latest is 7.0.2; latest 6.0.x is 6.0.3; latest 5.9.x is 5.9.3 | npm registry |
| TypeScript peer ranges | typescript-eslint 8.75.0 and eslint-config-next 16.5.1: `>=4.8.4 <6.1.0`; openapi-typescript 7.13.0: `^5.x` | npm registry |

## Options considered

- **Python:** 3.14 (installed locally, a year of ecosystem maturity) or 3.15 (newer, one more year
  of support, all checked wheels exist).
- **Node.js:** 24 (installed, maintenance) or 26 (active LTS).
- **TypeScript:** 7.0 (newest, native compiler) breaks the lint toolchain's declared range; 6.0
  satisfies the lint tools but not openapi-typescript; 5.9 satisfies all of them.

## Decision

- **Python 3.14**, latest patch, for development, CI and containers (`requires-python` limited to
  3.14). Python 3.15 is added as an extra CI job before any switch (Milestone 12).
- **Node.js 26 LTS** for CI and production images. Local development is supported on Node.js 24
  or newer; the owner is advised to update the local installation because 24.14.0 lacks security
  fixes.
- **TypeScript 5.9.3**, pinned: the newest release inside every tool's declared range. Upgrade
  when typescript-eslint, eslint-config-next and openapi-typescript declare support for 6.x or 7.x.
- **PostgreSQL** version: see [ADR-0007](0007-postgresql-backbone.md).

## Consequences

- The web app doesn't use the newest TypeScript compiler; type checking is slower than TS 7 would
  be, but the toolchain is consistent and installs without peer conflicts.
- Local Node.js (24) and CI Node.js (26) differ until the owner updates; both meet Next.js's
  minimum, and CI is the reference.
- The Python version may be raised to 3.15 later with little risk, since the compiled
  dependencies already ship 3.15 wheels.
