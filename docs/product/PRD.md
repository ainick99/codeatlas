# CodeAtlas Cloud Studio — Product Requirements Document

| | |
|---|---|
| **Status** | Draft for owner review (Milestone 1) |
| **Date** | 2026-12-11 |
| **Source brief** | [`CODEATLAS_BUILD_PLAN.md`](../../CODEATLAS_BUILD_PLAN.md) |
| **Related** | [System design](../architecture/SYSTEM_DESIGN.md) · [Data model](../architecture/DATA_MODEL.md) · [Threat model](../architecture/THREAT_MODEL.md) · [ADRs](../architecture/decisions/) |

Requirement keywords: **Must** = required for the MVP definition of done; **Should** = planned for
the MVP and dropped only with an explicit decision; **Could** = only if time allows; **Later** =
post-MVP milestone.

---

## 1. Summary

CodeAtlas Cloud Studio turns an unfamiliar repository into an explorable, searchable, explainable
map. A developer uploads a repository as a ZIP archive; CodeAtlas statically analyzes it — without
ever executing it — and produces a file tree, a symbol index, an import/dependency graph, metrics,
complexity hotspots and generated documentation, all scoped to a team workspace.

Every structural fact comes from parsers and the index. An optional AI layer may *explain* those
facts, must cite them, and is off unless a workspace owner turns it on.

## 2. Problem and opportunity

- Engineers joining a team, reviewing a change or auditing a codebase spend days building a mental
  model of the code: where things live, what depends on what, which areas are risky.
- Existing aids are fragmented: IDE navigation needs a working local setup; ad-hoc diagrams go stale;
  AI chat tools answer fluently but without evidence, and may invent symbols or dependencies.
- Opportunity: a hosted, team-shared map built from **verifiable static evidence**, safe to use on
  untrusted or proprietary code, useful in minutes and without an AI key.

## 3. Goals, non-goals and success measures

### Goals

1. Time to first useful map under 5 minutes for a typical small-to-medium repository.
2. Every structural claim in the UI traceable to a file and line range.
3. Safe by default: uploaded code is never executed; workspaces are isolated from each other.
4. Credible engineering: tested, documented, observable, honest about limitations.

### Non-goals for the first release

Taken from the build plan (§1.3) and kept as written:

- Running user code, builds, tests or scripts.
- Claiming complete semantic understanding of any language.
- Supporting every programming language at launch (MVP: Python, JavaScript, TypeScript).
- Collecting real payments (billing is a clearly labeled mock).
- Storing GitHub tokens in plaintext.
- Sending private repository contents to an AI provider without explicit configuration and disclosure.

### Success measures

Product metrics can only be measured once there are users; for the portfolio release they are
demonstrated on reference fixtures.

| Measure | Target | How measured |
|---|---|---|
| Time from upload to overview (reference repository, about 1,000 source files) | ≤ 3 min | Job timings recorded per snapshot (M12) |
| Structural claims in UI backed by a source location | 100% | Every symbol, edge and metric row links to a file and line (tests, M6–M7) |
| Core journeys passing end to end with no AI key configured | 100% | E2E suite runs with AI disabled (M7) |
| Cross-tenant access attempts that succeed in tests | 0 | Isolation test suite (M3 onward) |
| Serious or critical automated accessibility violations on core pages | 0 | axe checks in E2E (M7, M12) |

## 4. Personas

Names are illustrative.

| Persona | Context | Needs | Frustrations today |
|---|---|---|---|
| **Noor — onboarding engineer** (primary) | Joined a team with a large Python/TypeScript codebase. | "Where do I start?", entry points, how modules relate, what a module is for. | Weeks of reading; stale wiki diagrams; setting up a local environment just to navigate. |
| **Dev — tech lead / reviewer** | Reviews changes and owns architecture. | What depends on this file? Where are complexity hotspots? Did a new version add unexpected dependencies? | Impact found in production; no shared, current dependency view. |
| **Morgan — workspace owner / engineering manager** | Administers the team's workspace. | Control who sees which code; know whether code leaves to third parties; predictable cost. | Tools that silently send code to AI vendors; unclear retention. |
| **Riley — consultant or auditor** | Assesses unfamiliar codebases for due diligence on short engagements. | Fast orientation, exportable and reproducible reports, read-only access. | Ad-hoc scripts per engagement; findings that can't be traced to evidence. |
| **Platform operator** (internal) | Runs the service. | Job health, failure reasons, capacity, safe defaults. | Opaque background processing. |

## 5. Primary user journeys

Each journey lists the happy path and the failures it must handle. IDs are referenced by
requirements and tests.

**J1 — First map (Noor).** Sign up → land in a personal workspace → create a project → upload a
ZIP → see validation feedback immediately → watch queued/running progress → open the overview
dashboard with file, symbol, language and dependency counts plus analysis warnings.
*Failures:* archive rejected with a specific reason (size, entry count, unsafe path, encryption,
unsupported compression); analysis failed with an error code and a retry action; partially
analyzed files listed with diagnostics.

**J2 — Orientation.** Overview → file tree → module detail (symbols, imports, importers, metrics)
→ source view at a line → symbol detail (kind, signature, location, parent, references where
supported).

**J3 — Search.** Keyboard shortcut opens symbol search → type a partial name → filter by kind,
language or path → open a result → jump to its source location.

**J4 — Architecture map.** Open the dependency graph at directory level → filter by language or
folder, hide external packages → zoom, pan, select → details panel → expand a directory into
files → highlight the import path between two nodes. The same data is available as an
accessible list view.

**J5 — Impact (MVP-lite, Dev).** Pick a file or symbol → "What depends on this?" → reverse
dependency set with depth, plus a warning when unresolved or dynamic imports make the answer
incomplete → export as Markdown or JSON.

**J6 — Documentation (Riley).** Generate deterministic documentation from the index (summary,
module inventory, dependency overview, symbol index, known limitations) → view → export as
Markdown or JSON. If the workspace has enabled AI: request an explanation of a module → see a
disclosure first → receive text in which every claim cites indexed evidence, labeled as
AI-generated.

**J7 — Re-analysis and history.** Upload a newer version → new snapshot → history lists
snapshots with status, analyzer version and counts → open an older snapshot read-only.
*(Comparing snapshots is Later.)*

**J8 — Account recovery.** Forgot password → same response whether or not the account exists →
email link → set a new password → every existing session is signed out → sign in.

**J9 — Team access (Later, M10).** Invite by email → accept → role-limited access; viewers are
read-only.

## 6. Scope

### 6.1 MVP

| Area | Must | Should | Could |
|---|---|---|---|
| Accounts | Sign up, sign in, sign out, password reset, profile (display name), password change | Email verification (not blocking use), list and revoke own sessions | Account deletion |
| Workspaces | Create, switch, rename; roles owner/admin/member/viewer enforced server-side; member list | Remove member, change role (owner/admin) | — |
| Projects | Create, list, view, rename, delete (async purge) | — | Project description in Markdown (rendered safely) |
| Ingestion | ZIP upload with validation and limits (§9); idempotent submission | Duplicate-content detection with a "reuse existing snapshot" option | — |
| Jobs | Queued/running/succeeded/failed with stage and percent; automatic retry of transient failures; manual retry | Cancel a queued or running job | — |
| Analysis | Python, JavaScript, TypeScript (incl. JSX/TSX): files, modules, symbols, imports/dependencies, diagnostics, metrics; versioned and deterministic | References: Python class bases and decorators, same-module calls by name (labeled approximate) | `.gitignore`-aware filtering |
| Exploration | File tree, source view, module detail, symbol detail, symbol search, overview dashboard | Path search | — |
| Graph | Interactive directory/file dependency graph with filter, zoom, pan, selection, details panel; accessible list view | Path highlight between two nodes | Graph image export |
| Impact | Reverse-dependency set for a file or symbol (single snapshot) | Export of the set | — |
| Documentation | Deterministic documentation with Markdown/JSON export | — | — |
| Activity | Project activity feed (uploads, analyses, documents, membership changes) | Workspace audit log view for owners/admins | — |
| UX quality | Responsive, keyboard accessible; loading, empty, error, permission states | — | Dark mode |

### 6.2 After the MVP (plan §1.2)

Ordered by milestone: optional AI explanations (M8), GitHub App integration and PR impact (M9),
snapshot comparison (M9), invitations, quotas, mock billing and full audit coverage (M10), admin
operations view (after M10, behind a separate platform role), report exports beyond Markdown/JSON,
production deployment (M13).

### 6.3 Explicit exclusions beyond §3

Real-time collaboration, IDE plugins, SSO/SAML, MFA and passkeys (recommended next security
feature), on-premises distribution, languages other than Python/JS/TS, runtime or dynamic analysis.

## 7. Functional requirements

Milestone (M) is where the requirement is first delivered.

### 7.1 Accounts and sessions

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-AUTH-1 | Users sign up with email, display name and password; a personal workspace is created with the user as owner. | Must | 3 |
| FR-AUTH-2 | Password policy follows NIST SP 800-63B (Aug 2025): at least 15 characters (passwords are single-factor here), at least 64 characters accepted (we accept up to 256), no composition rules, rejection of passwords on a blocklist of common or compromised passwords with the reason shown. | Must | 3 |
| FR-AUTH-3 | Sign in issues a new server-side session (HttpOnly, Secure, SameSite=Lax cookie); sign out revokes it server-side. | Must | 3 |
| FR-AUTH-4 | Sessions expire after 72 hours idle and 14 days absolute (configurable). | Must | 3 |
| FR-AUTH-5 | Password reset: request returns the same response for known and unknown emails; single-use link valid 30 minutes; success revokes all sessions of that user. | Must | 3 |
| FR-AUTH-6 | Changing a password requires the current password and revokes all other sessions. | Must | 3 |
| FR-AUTH-7 | Failed sign-ins are rate limited per account and per client IP; responses never reveal which part of the credentials was wrong. | Must | 3 |
| FR-AUTH-8 | Email verification link sent on sign up; status shown in the profile. | Should | 3 |
| FR-AUTH-9 | Users can list their active sessions and revoke them. | Should | 3 |

### 7.2 Workspaces, roles and permissions

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-ORG-1 | A user can belong to several workspaces and switch between them. | Must | 3 |
| FR-ORG-2 | Roles and permissions (enforced by the API, never only by the UI): **viewer** reads everything in the workspace; **member** also creates projects, uploads, runs analyses and generates documents; **admin** also manages members (except owners) and deletes projects; **owner** also manages owners, workspace settings, AI enablement, and deletes the workspace. | Must | 3 |
| FR-ORG-3 | A workspace always keeps at least one owner. | Must | 3 |
| FR-ORG-4 | Requests for resources of a workspace the user doesn't belong to return 404, so existence isn't disclosed; insufficient role returns 403. | Must | 3 |
| FR-ORG-5 | Owners and admins can change roles and remove members. | Should | 3 |

### 7.3 Projects and ingestion

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-PROJ-1 | Create, list, view, rename and delete projects; deletion hides the project at once and purges data and stored files asynchronously within 24 hours. | Must | 4 |
| FR-ING-1 | Upload a ZIP archive with a visible progress bar; limits in §9 are enforced on the server before any data is kept. | Must | 4 |
| FR-ING-2 | Rejected uploads return a stable error code and a human-readable reason (see §9). | Must | 4 |
| FR-ING-3 | Upload requests accept an `Idempotency-Key`; retrying with the same key returns the original result instead of creating a duplicate. | Must | 4 |
| FR-ING-4 | Accepting an upload and creating its analysis job happen atomically. | Must | 4 |
| FR-ING-5 | Uploading content identical to an existing snapshot (same SHA-256 and analyzer version) offers to reuse it. | Should | 4 |

### 7.4 Background jobs

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-JOB-1 | Job states: queued, running, succeeded, failed, cancelled; progress shows a named stage and a percentage that only moves forward. | Must | 4 |
| FR-JOB-2 | Transient failures retry automatically with backoff (default 3 attempts); permanent failures stop with an error code. | Must | 4 |
| FR-JOB-3 | A job abandoned by a crashed worker is picked up again after its lease expires. | Must | 4 |
| FR-JOB-4 | Members can retry a failed job. | Must | 4 |
| FR-JOB-5 | Members can cancel a queued or running job. | Should | 4 |

### 7.5 Analysis

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-ANL-1 | Inventory every archive entry: path, size, language, analysis status (analyzed, skipped and why, parse error). | Must | 5 |
| FR-ANL-2 | Python: module docstrings, classes, functions, methods, module-level assignments, imports (absolute and relative) with source locations. | Must | 5 |
| FR-ANL-3 | JavaScript/TypeScript (incl. JSX/TSX): functions, classes, methods, exported variables, interfaces, type aliases, enums; ES imports/exports, re-exports, `require()` and `import()` with string literals. | Must | 5 |
| FR-ANL-4 | Import resolution to repository files where possible; otherwise classified as standard library, external package, or unresolved — never guessed. | Must | 5 |
| FR-ANL-5 | Metrics: lines (code/comment/blank), symbol counts, cyclomatic complexity per function, fan-in/fan-out. Approximations are labeled as such in the API and UI. | Must | 5 |
| FR-ANL-6 | Diagnostics for parse errors, undecodable files, oversized files and timeouts; a bad file never fails the whole analysis. | Must | 5 |
| FR-ANL-7 | Results carry analyzer, schema and grammar versions; the same input and version produce identical results. | Must | 5 |
| FR-ANL-8 | Approximate references (Python class bases, decorators, same-module calls by name) with a confidence label. | Should | 5 |

### 7.6 Exploration, search and graph

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-EXP-1 | Repository tree with lazy loading of directories. | Must | 6–7 |
| FR-EXP-2 | Source view with line numbers and deep links to a line range; repository content is shown as text, never rendered as HTML. | Must | 6–7 |
| FR-EXP-3 | Module and symbol detail pages with locations, imports, importers and metrics. | Must | 6–7 |
| FR-SRCH-1 | Symbol search by partial or fuzzy name with filters (kind, language, path prefix) and cursor pagination. | Must | 6 |
| FR-GRAPH-1 | Graph API at directory or file level with filters, focus node and depth; versioned response schema; capped size with an explicit `truncated` flag. | Must | 6 |
| FR-GRAPH-2 | Graph UI: zoom, pan, select, filter, details panel; synchronized accessible list view. | Must | 7 |
| FR-IMP-1 | Reverse-dependency set for a file or symbol with depth, marked incomplete when unresolved or dynamic imports are involved. | Must | 6 |
| FR-DASH-1 | Overview dashboard: counts, language breakdown, largest and most complex files, most-depended-on modules, diagnostics summary, analysis status. | Must | 7 |

### 7.7 Documentation, AI and activity

| ID | Requirement | Priority | M |
|---|---|---|---|
| FR-DOC-1 | Deterministic documentation generated only from indexed facts, with a known-limitations section; export as Markdown and JSON. | Must | 8 |
| FR-AI-1 | AI explanations are disabled unless a provider key is configured **and** a workspace owner enables them after a disclosure of what is sent and to whom. | Must (for M8) | 8 |
| FR-AI-2 | Every AI claim cites indexed evidence (file path and line range or symbol); claims with missing or unknown evidence are rejected or flagged; AI output is visibly labeled. | Must (for M8) | 8 |
| FR-AI-3 | Per-workspace token budget and per-request limits; usage recorded without storing prompt or response content in logs. | Must (for M8) | 8 |
| FR-ACT-1 | Project activity feed built from an append-only event log. | Must | 4 |
| FR-ACT-2 | Workspace audit log for owners and admins (sign-in events are kept in a separate per-user security log). | Should | 4 |

## 8. Non-functional requirements

Reference hardware for performance targets: the development machine recorded in
[`BUILD_STATUS.md`](../BUILD_STATUS.md) (8 logical CPUs, 15.7 GB RAM) with PostgreSQL in Docker.
Performance numbers below are targets until measured in Milestone 12; none has been measured yet.

| ID | Category | Requirement |
|---|---|---|
| NFR-PERF-1 | Latency | p95 ≤ 300 ms for list, detail and search endpoints on the reference dataset (≈2,000 files, ≈50,000 symbols). |
| NFR-PERF-2 | Throughput | Reference repository (≈1,000 source files) analyzed in ≤ 3 minutes by one worker. |
| NFR-PERF-3 | Graph | Aggregated graphs up to 500 nodes / 2,000 edges render in under 2 s and stay interactive; API caps responses at 1,500 nodes by default. |
| NFR-SEC-1 | Security baseline | OWASP ASVS 5.0.0 (May 2025) chapters relevant to the MVP are the review checklist in Milestone 11. |
| NFR-SEC-2 | Untrusted input | Uploaded code is never executed. Archives and source are processed in a separate process without application secrets, under time and resource limits (ADR-0010). |
| NFR-SEC-3 | Isolation | Every tenant-owned row carries its workspace ID and is protected by application checks and PostgreSQL row-level security (ADR-0008). |
| NFR-PRIV-1 | Logging | Logs never contain source code, passwords, tokens or AI prompts/responses. |
| NFR-PRIV-2 | AI data egress | No repository content leaves the platform unless FR-AI-1 conditions are met. |
| NFR-PRIV-3 | Retention | Raw archives deleted 7 days after their analysis finishes; latest 10 snapshots kept per project; deleted projects and workspaces purged within 24 hours (backups expire on their own schedule, documented in M13). |
| NFR-REL-1 | Durability | No accepted upload is left without a job, and no job is lost when a worker crashes (transactional enqueue, leases). |
| NFR-REL-2 | Recovery | Abandoned jobs are retried within 2 minutes of lease expiry. |
| NFR-A11Y-1 | Accessibility | WCAG 2.2 AA for core journeys J1–J6; keyboard-only completion of J1–J4; zero serious/critical axe violations on core pages. |
| NFR-COMP-1 | Browsers | Chrome/Edge/Firefox 111+, Safari 16.4+ (the Next.js 16 browser floor); layouts from 360 px to 1920 px wide. |
| NFR-OBS-1 | Observability | Structured JSON logs with request ID, job ID and workspace ID; liveness and readiness endpoints; job counts and durations exposed. |
| NFR-MAINT-1 | Maintainability | Strict type checking (mypy, TypeScript), linting and tests gate every change in CI; major decisions recorded as ADRs. |
| NFR-DET-1 | Determinism | Re-analyzing identical input with the same analyzer version yields the same results digest. |
| NFR-PORT-1 | Portability | Development works on Windows 11 and Linux; production runs Linux containers. |

## 9. Default limits

All limits are configuration values with these defaults. Rejections use the listed codes, which the
API returns in lower case like its other error codes (for example `archive_unsafe_path`).

| Limit | Default | When exceeded |
|---|---|---|
| Upload size (compressed) | 50 MiB | `UPLOAD_TOO_LARGE` |
| Archive entries | 20,000 | `ARCHIVE_TOO_MANY_ENTRIES` |
| Central directory size | 16 MiB | `ARCHIVE_DIRECTORY_TOO_LARGE` |
| Total uncompressed bytes (counted while reading, not trusted from headers) | 512 MiB | `ARCHIVE_TOO_LARGE_UNCOMPRESSED` |
| Single entry uncompressed | 32 MiB | Entry skipped with diagnostic `FILE_TOO_LARGE` |
| Compression ratio of an entry larger than 1 MiB | 200:1 | `ARCHIVE_SUSPICIOUS_RATIO` |
| Path length / depth / segment length | 512 chars / 64 levels / 255 chars | `ARCHIVE_UNSAFE_PATH` |
| Absolute paths, `..` segments, drive letters, NUL or control characters | Not allowed | `ARCHIVE_UNSAFE_PATH` |
| Duplicate normalized paths, overlapping entries | Not allowed | `ARCHIVE_DUPLICATE_ENTRY` |
| Encrypted entries | Not allowed | `ARCHIVE_ENCRYPTED` |
| Compression methods | Stored, Deflate only | `ARCHIVE_UNSUPPORTED_COMPRESSION` |
| Symlinks, devices, other special entries | Never created or followed | Entry skipped with diagnostic `ENTRY_NOT_REGULAR_FILE` |
| Not a ZIP (by signature) or corrupt | — | `ARCHIVE_INVALID` |
| File size parsed for symbols | 1 MiB | Listed, not parsed: `FILE_NOT_PARSED_SIZE` |
| Analysis wall-clock time | 15 min | Job fails with `ANALYSIS_TIMEOUT` |
| Symbols / dependency edges per snapshot | 500,000 / 1,000,000 | Snapshot marked partial with `RESULT_LIMIT_REACHED` |
| Concurrent analyses per workspace | 2 | Further jobs wait in the queue |
| Uploads per user per hour | 20 | HTTP 429 with `Retry-After` |

## 10. Acceptance criteria

Each criterion is verified by automated tests unless marked *manual*. "Fixture" means a
repository archive committed under the tests' fixture folders and clearly labeled as test data.

| ID | Criterion | Covers |
|---|---|---|
| AC-1 | On a clean development setup, an E2E test signs up, creates a project, uploads the demo fixture and reaches the overview with non-zero file, symbol and edge counts within 2 minutes. | J1, FR-AUTH-1, FR-ING-1, FR-DASH-1 |
| AC-2 | For every workspace-scoped endpoint, a user from another workspace gets 404 for existing IDs; a meta-test fails if a new workspace-scoped route lacks this check. | FR-ORG-4, NFR-SEC-3 |
| AC-3 | The role × permission matrix is tested for every mutating endpoint (viewer 403 on all mutations; admins cannot modify owners; the last owner cannot leave or be demoted). | FR-ORG-2/3 |
| AC-4 | Missing, malformed, expired and revoked sessions all get 401; sign out and password reset invalidate sessions server-side. | FR-AUTH-3/4/5/6 |
| AC-5 | No API response schema contains password hashes, token hashes, session identifiers, CSRF secrets or provider keys (schema test plus response-body scan in integration tests). | Plan Prompt 3 |
| AC-6 | Each adversarial archive in the test corpus (traversal, absolute and drive-letter paths, symlink and device entries, duplicates and overlaps, ratio bomb, nested archive, entry-count and directory-size bombs, lying size headers, encryption, unsupported compression, truncated and non-ZIP files) gets its documented code or diagnostic; no file is written under an archive-supplied name; temporary directories are removed afterwards. | FR-ING-1/2, §9 |
| AC-7 | Analysis of language fixtures matches golden files for symbols, imports, edges and metrics exactly; malformed sources yield diagnostics and the job still succeeds. | FR-ANL-1–6 |
| AC-8 | Analyzing the same archive twice gives identical results digests. | FR-ANL-7, NFR-DET-1 |
| AC-9 | Killing a worker mid-job leads to the job completing after lease expiry; a poison archive fails after the maximum attempts with an error code; replaying an `Idempotency-Key` returns the original upload. | FR-JOB-2/3, FR-ING-3 |
| AC-10 | Graph API output for fixtures equals expected nodes and edges; paging through 10,000 symbols returns each exactly once. | FR-GRAPH-1, FR-SRCH-1 |
| AC-11 | Deterministic documentation for a fixture matches a golden Markdown file and includes a known-limitations section; with AI disabled, no AI-labeled content appears anywhere. | FR-DOC-1, FR-AI-1 |
| AC-12 | With a mock provider: uncited or wrongly cited claims are rejected; AI output is labeled; usage events hold token counts and no content. With no key: AI controls show a disabled state that explains why. | FR-AI-1–3 |
| AC-13 | axe reports zero serious/critical violations on landing, sign-in, project list, upload, overview, search, symbol detail and graph list view; a keyboard-only E2E test completes J1–J3. | NFR-A11Y-1 |
| AC-14 | CI secret scanning finds no secrets; `.env` files are ignored by Git. | Plan §3 rule 8 |
| AC-15 | All MVP E2E tests pass with no LLM key configured. | Plan §8 |
| AC-16 | *Manual, M14:* setup instructions followed on a clean Windows machine and in Linux CI produce a working environment. | Plan §8 |

## 11. Product risks

| Risk | Impact | Mitigation |
|---|---|---|
| Breadth of the MVP outruns the time available | Shallow features everywhere | Must/Should/Could priorities; a stability gate before GitHub integration; JS and TS share one adapter |
| Static analysis misses dynamic behavior (dynamic imports, reflection, monkey-patching) | Users over-trust the map | Resolution status on every edge; "may be incomplete" warnings on impact results; documented limitations |
| Large repositories exceed limits | Failed analyses | Clear limits and error codes; partial-result flag; limits configurable per deployment |
| AI explanations look authoritative but are wrong | Loss of trust | Off by default; citations validated; facts and AI text visually separated |
| Users hesitate to upload proprietary code | Adoption | Transparent retention and deletion, no AI egress by default, published threat model |

## 12. Scope review

Reviewing the build plan for scope creep produced these decisions:

1. **Execution-path explanations** (vision) are runtime-sounding; for the MVP they mean *import paths*
   between modules ("A reaches B through X → Y"), shown as a graph path. Call-graph tracing is Later.
2. **Change impact** appears in Prompt 6 and in the advanced list. The MVP gets single-snapshot
   reverse dependencies (FR-IMP-1); commit and pull-request impact stays with GitHub integration (M9).
3. **Three language adapters**: JavaScript and TypeScript share one tree-sitter adapter with two
   grammars, so there are two adapters, not three.
4. **Activity history and audit events** are one append-only event log from Milestone 4, instead of
   two systems.
5. **Email verification**, **session management UI**, **path highlighting** and **cancel** are Should,
   so they can't block the definition of done.
6. **Progress updates** use polling with backoff; WebSockets or server-sent events are Later.
7. **Admin/operations view** is cross-tenant and therefore risky; it waits until after M10, behind a
   separate platform role with auditing.
8. **Exports** are Markdown and JSON only.
9. **Shared packages** (`packages/shared-types`, `packages/ui`) are created only when a second
   consumer exists; API types are generated from the OpenAPI schema into the web app (ADR-0002).

## 13. Open questions and owner decisions

| Question | Proposed answer | Needed by |
|---|---|---|
| Accept the NIST 15-character minimum for passwords (stricter than many consumer sites)? | Yes; it is the current guidance for single-factor passwords. Revisit when MFA arrives. | M3 |
| Should sign-up reveal that an email is already registered? | Accept for the MVP with rate limiting (common SaaS practice); recorded as a residual risk in the threat model. | M3 |
| Default AI model when AI is enabled | `claude-opus-5-5`, configurable; final choice and cost review in M8. | M8 |
| Reference repositories for benchmarks and demos | Pinned open-source repositories with permissive licenses, labeled as demo data. | M12/M14 |

## 14. Glossary

| Term | Meaning |
|---|---|
| Workspace | A tenant; called *organization* in the data model. |
| Project | A codebase tracked in a workspace; has uploads and snapshots. |
| Upload | One submitted ZIP archive. |
| Snapshot | Immutable analysis results for one upload and analyzer version. |
| Module | A source file as a unit of import (a Python module or an ES module). |
| Directory | A folder; the unit of aggregation in the directory-level graph. |
| Symbol | A named definition: class, function, method, variable, interface, type, enum. |
| Dependency edge | An import relationship from a file to a file, an external package, or an unresolved specifier, with its source location and resolution status. |
| Diagnostic | A recorded problem with a file or the analysis (parse error, skipped file, limit reached). |
| Evidence | Indexed facts with locations that AI output must cite. |
