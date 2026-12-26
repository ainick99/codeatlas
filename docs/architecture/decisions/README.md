# Architecture decision records

Format and rules: [ADR-0001](0001-record-architecture-decisions.md). ADRs 0001–0015 were proposed
in Milestone 1, ADR-0016 in Milestone 2 and ADR-0017 in Milestone 3; all were **accepted by the
owner on 2026-12-11**. ADRs 0018 and 0019 were proposed in Milestone 7 and accepted on 2026-12-12.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions with verification evidence | Accepted |
| [0002](0002-modular-monolith-monorepo.md) | Modular monolith in a polyglot monorepo; one backend codebase for API and worker | Accepted — deviates from the plan's suggested tree |
| [0003](0003-runtime-and-toolchain-versions.md) | Python 3.14, Node.js 26 LTS (24 supported locally), TypeScript 5.9.3 | Accepted |
| [0004](0004-web-frontend-stack.md) | Next.js 16 App Router, Tailwind CSS 4, shadcn/ui, TanStack Query, generated OpenAPI client | Accepted |
| [0005](0005-same-origin-edge-proxy.md) | Caddy routes `/api/*` and `/*` on one origin in development and production | Accepted |
| [0006](0006-backend-api-sync-data-access.md) | FastAPI with synchronous SQLAlchemy 2.1 and psycopg 3 | Accepted |
| [0007](0007-postgresql-backbone.md) | PostgreSQL 18 for data, jobs, rate limits and search; no Redis in the MVP | Accepted — deviates from the plan's preferred default |
| [0008](0008-tenant-isolation-rls.md) | Layered tenant isolation with forced row-level security | Accepted |
| [0009](0009-authentication-sessions-csrf.md) | Server-side sessions, Argon2id, NIST password policy, synchronizer CSRF tokens | Accepted |
| [0010](0010-sandboxed-untrusted-input.md) | Untrusted archives processed in a secret-free child process, never extracted by name | Accepted |
| [0011](0011-static-analysis-engine.md) | Python `ast` and tree-sitter adapters with a language-neutral, versioned model | Accepted |
| [0012](0012-object-storage.md) | `BlobStore` with local filesystem and S3 implementations; no MinIO | Accepted |
| [0013](0013-graph-visualization.md) | Cytoscape.js plus an accessible list view | Accepted |
| [0014](0014-optional-ai-layer.md) | Optional AI behind a provider interface, off by default, citations validated | Accepted |
| [0015](0015-quality-gates-ci.md) | Quality gates and CI design | Accepted |
| [0016](0016-backend-in-containers-for-development.md) | Python backend runs in Linux containers during development (Smart App Control blocks its native extensions on the dev machine) | Accepted (2026-12-11) — supersedes the development topology in ADR-0005 |
| [0017](0017-password-blocklist.md) | Compromised-password check: local list and patterns always, Pwned Passwords range API behind a setting | Accepted (2026-12-11) — refines the blocklist in ADR-0009; implemented in Milestone 4 |
| [0018](0018-native-html-components.md) | Interface components on native HTML elements (`<dialog>`, `<select>`, an ARIA tree) instead of shadcn/ui on Radix or Base UI | Accepted (2026-12-12) — amends ADR-0004 |
| [0019](0019-graph-layered-layout.md) | Layered graph view from Cytoscape.js's built-in breadthfirst layout instead of ELK | Accepted (2026-12-12) — amends ADR-0013 |
| [0020](0020-github-app-integration.md) | GitHub integration through a read-only GitHub App, commit archives and signed, de-duplicated webhooks | Accepted (2026-12-17) — Milestone 9 |
| [0021](0021-workspace-invitations.md) | Workspace invitations by email, bound to the invited address and to the inviter's rights | Accepted (2026-12-25) — Milestone 10 |
