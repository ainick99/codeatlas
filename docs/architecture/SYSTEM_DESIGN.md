# CodeAtlas Cloud Studio — System Design

| | |
|---|---|
| **Status** | Draft for owner review (Milestone 1) |
| **Date** | 2026-12-11 |
| **Related** | [PRD](../product/PRD.md) · [Data model](DATA_MODEL.md) · [Threat model](THREAT_MODEL.md) · [Analysis engine](ANALYSIS.md) · [ADRs](decisions/) |

This document describes the target architecture for the MVP and the boundaries that later
milestones extend. Decisions with alternatives and trade-offs live in the ADRs; this document
links to them instead of repeating them.

---

## 1. Architecture at a glance

- **Modular monolith, polyglot monorepo** ([ADR-0002](decisions/0002-modular-monolith-monorepo.md)).
  Three deployable process types: **web** (Next.js), **api** (FastAPI) and **worker** (Python), the
  last two built from one backend codebase. Static analysis is a separate Python library that the
  worker runs in a sandboxed child process.
- **PostgreSQL is the only stateful service** besides object storage: system of record, job queue,
  rate-limit counters and symbol search ([ADR-0007](decisions/0007-postgresql-backbone.md)).
- **Same origin for UI and API**: an edge reverse proxy routes `/api/*` to the API and everything
  else to the web app, so cookies stay first-party and uploads never pass through Next.js
  ([ADR-0005](decisions/0005-same-origin-edge-proxy.md)).
- **Untrusted input never runs**: archives are read entry by entry in a child process that holds no
  secrets and runs under time and resource limits; nothing is written to disk under a name taken
  from the archive ([ADR-0010](decisions/0010-sandboxed-untrusted-input.md)).
- **Tenant isolation in layers**: authorization checks, workspace-scoped queries, composite foreign
  keys and PostgreSQL row-level security ([ADR-0008](decisions/0008-tenant-isolation-rls.md)).
- **Evidence first**: every structural fact carries its source location; the optional AI layer may
  only explain cited evidence ([ADR-0014](decisions/0014-optional-ai-layer.md)).

## 2. System context

```mermaid
flowchart LR
    dev["Developer<br/>(member or viewer)"]
    owner["Workspace owner or admin"]
    op["Platform operator"]
    sys["CodeAtlas Cloud Studio<br/>web, API, worker, analysis sandbox"]
    smtp["Email delivery<br/>SMTP provider; Mailpit in development"]
    s3[("Object storage<br/>S3-compatible; local disk in development")]
    llm["LLM provider<br/>optional, off by default"]
    gh["GitHub<br/>optional read-only GitHub App"]
    err["Error reporting<br/>optional"]

    dev -->|"HTTPS: upload, explore, search"| sys
    owner -->|"HTTPS: members, AI opt-in"| sys
    op -->|"logs, health, job metrics"| sys
    sys -->|"reset and verification email"| smtp
    sys -->|"archives and file contents"| s3
    sys -.->|"cited evidence excerpts, after opt-in"| llm
    sys -.->|"commit archives and pull request metadata through the API"| gh
    gh -.->|"signed webhooks"| sys
    sys -.->|"exceptions without source code"| err
```

Dotted lines are optional or future integrations. In the MVP the only external dependencies are
email delivery and object storage.

## 3. Containers

```mermaid
flowchart TB
    browser["Browser"]
    subgraph edge["Edge"]
        caddy["Caddy reverse proxy<br/>TLS, request size limit, security headers"]
    end
    subgraph app["Application processes"]
        web["web: Next.js 16<br/>UI only, never proxies API traffic"]
        api["api: FastAPI<br/>auth, workspaces, projects, uploads, queries"]
        worker["worker: Python<br/>claims jobs, persists results, sends email"]
        sandbox["analysis sandbox<br/>child process per job, no secrets, limits"]
    end
    subgraph data["State"]
        pg[("PostgreSQL 18<br/>data, jobs, rate limits, search")]
        blob[("Object storage<br/>archives, file blobs")]
    end
    mail["SMTP server or Mailpit"]
    llm["LLM provider, optional"]

    browser -->|"HTTPS"| caddy
    caddy -->|"/*"| web
    caddy -->|"/api/*"| api
    api -->|"SQL with RLS context"| pg
    api -->|"store accepted archive"| blob
    worker -->|"claim jobs, bulk insert"| pg
    worker -->|"read archive, write blobs"| blob
    worker -->|"spawn with archive path and limits"| sandbox
    sandbox -->|"results file"| worker
    worker -->|"queued email"| mail
    worker -.->|"explanation jobs after opt-in"| llm
```

| Container | Responsibility | Scales by | Notes |
|---|---|---|---|
| Caddy | TLS termination, routing, request-size cap, security headers, request IDs | One instance is enough for the MVP | Same routing in development and production |
| web | Server-rendered marketing pages; client-rendered app screens | Stateless replicas | Talks to the API from the browser only; holds no secrets |
| api | HTTP API, authentication, authorization, validation, quick archive checks | Stateless replicas | Synchronous SQLAlchemy in FastAPI's thread pool ([ADR-0006](decisions/0006-backend-api-sync-data-access.md)) |
| worker | Job execution: analysis, persistence, documents, email, purges, AI jobs | Replicas; `SKIP LOCKED` claims | One job at a time per process by default |
| analysis sandbox | Reads the archive, parses, resolves, measures; writes one results file | One child per analysis job | Environment emptied; time, memory and file-size limits on Linux |
| PostgreSQL | All relational state, queue, counters, trigram search | Vertical; read replicas later | Row-level security on tenant tables |
| Object storage | Raw archives (short retention) and file contents by hash | Provider-managed | Keys prefixed by workspace ID |

## 4. Backend components

```mermaid
flowchart LR
    subgraph http["codeatlas.api"]
        routers["routers and schemas"]
        guards["dependencies: session, CSRF,<br/>workspace context, permissions"]
    end
    subgraph domain["domain modules"]
        identity["identity"]
        tenancy["tenancy"]
        projects["projects"]
        ingestion["ingestion"]
        snapshots["snapshots<br/>queries, graph, impact"]
        documents["documents"]
        ai["ai"]
        audit["audit"]
    end
    subgraph platform["platform"]
        db["db: engine, unit of work, RLS context"]
        jobs["jobs: queue, leases, retries"]
        storage["storage: BlobStore"]
        email["email: outbox, SMTP"]
        core["config, logging, errors"]
    end
    workerproc["codeatlas.worker<br/>job handlers"]
    lib["codeatlas_analysis<br/>separate package, pure functions"]

    routers --> guards
    routers --> identity & tenancy & projects & ingestion & snapshots & documents
    workerproc --> ingestion & snapshots & documents & ai & email
    identity & tenancy & projects & ingestion & snapshots & documents & ai & audit --> db
    ingestion --> storage & jobs
    documents --> jobs
    workerproc -->|"spawns sandbox CLI"| lib
```

| Module | Owns | Must not |
|---|---|---|
| `api` | HTTP concerns: routing, request/response schemas, dependencies, error mapping | Contain business rules or SQL |
| `identity` | Users, passwords, sessions, reset and verification tokens, security events | Know about projects |
| `tenancy` | Workspaces, memberships, roles, permission checks | Bypass the workspace context |
| `projects` | Projects and their lifecycle (including asynchronous purge) | Read analysis tables directly |
| `ingestion` | Upload streaming, archive pre-validation, upload records, enqueueing analysis | Extract archives (the sandbox does) |
| `snapshots` | Persisting analysis results; tree, symbol, graph, impact and summary queries | Parse source code |
| `documents` | Deterministic documentation; storing AI-assisted documents | Call an LLM directly (goes through `ai`) |
| `ai` | Provider interface, disabled/mock/Anthropic providers, evidence packs, citation validation | Run outside a job; log prompt content |
| `audit` | Append-only workspace event log; activity feed queries | Allow updates or deletes from request paths |
| `jobs` | Queue table access, claiming, leases, heartbeats, retries, cancellation | Know job-specific logic |
| `storage` | `BlobStore` interface; local-filesystem and S3 implementations | Accept keys built from user input |
| `codeatlas_analysis` | Language-neutral model, adapters, resolvers, metrics, sandbox CLI | Import `codeatlas`, open network connections or touch the database |

Module boundaries are enforced with import-linter contracts in CI ([ADR-0015](decisions/0015-quality-gates-ci.md)).

## 5. Request pipeline

```mermaid
flowchart TD
    a["Request reaches Caddy"] --> b["Size limit, request ID, route /api/*"]
    b --> c["FastAPI middleware: logging context, trusted hosts, security headers"]
    c --> d{"Public route?"}
    d -- "yes: sign up, sign in, reset" --> pub["Origin / Fetch Metadata check, rate limit"]
    pub --> handler
    d -- no --> e{"Valid session cookie?"}
    e -- no --> e401["401 problem+json"]
    e -- yes --> f{"Unsafe method?"}
    f -- yes --> g{"CSRF token and Origin / Fetch Metadata valid?"}
    g -- no --> g403["403 problem+json"]
    g -- yes --> h
    f -- no --> h{"Workspace-scoped route?"}
    h -- no --> tx1["Transaction with app.user_id"]
    h -- yes --> i{"Member of the workspace?"}
    i -- no --> i404["404 problem+json"]
    i -- yes --> j{"Role grants the permission?"}
    j -- no --> j403["403 problem+json"]
    j -- yes --> tx2["Transaction with app.user_id and app.org_id"]
    tx1 --> handler["Handler using workspace-scoped repositories"]
    tx2 --> handler
    handler --> resp["Explicit response model, then JSON"]
```

- The API is the only authority for authentication and authorization; the web app's redirects are
  convenience only.
- Unknown workspace, or a workspace the user isn't a member of, returns **404** so existence isn't
  disclosed; a member with an insufficient role gets **403**.
- `app.org_id` and `app.user_id` are set with `set_config(..., true)` so they last for one
  transaction only; row-level security policies read them ([DATA_MODEL §3](DATA_MODEL.md#3-tenant-scoping)).

## 6. Repository analysis flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant API as API
    participant DB as PostgreSQL
    participant S as Object storage
    participant W as Worker
    participant X as Analysis sandbox

    U->>API: POST uploads (ZIP, Idempotency-Key)
    API->>API: Stream to temp file under byte limit and hash it
    API->>API: Check signature, pre-read end of central directory, validate entries
    alt archive rejected
        API-->>U: 422 problem+json with error code
    else archive accepted
        API->>S: Put archive under the workspace prefix
        API->>DB: One transaction: upload, pending snapshot, queued job, audit event
        API-->>U: 202 Accepted with upload, snapshot and job IDs
    end
    loop until the job finishes
        U->>API: GET job (polling with backoff)
        API-->>U: State, stage, percent
    end
    W->>DB: Claim next job with FOR UPDATE SKIP LOCKED and a lease
    W->>S: Download archive into a private temp directory
    W->>X: Spawn child with archive path, limits and an empty environment
    X->>X: Read entries in memory, classify, parse, resolve, measure
    X-->>W: Versioned results file and exit status
    Note over W,DB: Heartbeats extend the lease while the child runs
    W->>W: Validate results schema and size bounds
    W->>S: Store file contents as blobs keyed by SHA-256
    W->>DB: One transaction: COPY rows, snapshot ready, job succeeded, audit event
    W->>W: Delete the temp directory
```

Key properties:

1. **Atomic enqueue.** The upload row, snapshot placeholder and job are committed together, so an
   accepted upload can't lose its job and a job can't point to a missing upload.
2. **Two-stage validation.** The API rejects obviously bad archives cheaply (signature, size,
   entry count and central-directory size read from the end records before `zipfile` builds its
   entry list, names, flags, methods, ratios). The sandbox enforces everything again with actual
   byte counts, because headers can lie.
3. **No extraction by name.** The sandbox reads each entry into memory with bounded reads.
   Repository paths are validated *logical* paths in the database; contents are stored by hash.
   Zip-slip, reserved Windows names and case-insensitive collisions therefore can't touch the
   filesystem.
4. **All-or-nothing persistence.** Result rows are written with `COPY` inside one transaction that
   also marks the snapshot ready; a crash leaves no partial snapshot.
5. **Determinism.** The sandbox sorts its traversal, assigns stable symbol keys and writes canonical
   JSON; the worker stores a SHA-256 digest of the results with the snapshot.

Milestones 4 to 6 implement this flow: the sandbox reads every entry with counted bytes,
classifies, parses and resolves it, and writes results schema version 2 ([ANALYSIS](ANALYSIS.md))
and the parsed files' bytes named by their SHA-256. The worker validates the results, checks each
content's size and hash again, stores contents as blobs once per workspace, and writes the
snapshot's rows (through staging tables, since `COPY FROM` isn't allowed with row-level security)
in the transaction that marks the snapshot ready or `partial`.

## 7. Background jobs

### 7.1 Lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: enqueued with its cause in one transaction
    queued --> running: claimed with SKIP LOCKED and a lease
    running --> succeeded: handler finished
    running --> queued: transient error and attempts left
    running --> queued: lease expired after a crash
    running --> failed: permanent error or attempts exhausted
    queued --> cancelled: cancel requested
    running --> cancelled: cancel seen at a checkpoint
    failed --> queued: manual retry
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
```

### 7.2 Queue mechanics ([ADR-0007](decisions/0007-postgresql-backbone.md))

- **Claim:** a worker selects the oldest runnable job with `FOR UPDATE SKIP LOCKED`, sets
  `status = 'running'`, increments `attempts`, and sets `lease_expires_at = now() + 60 s`. Database
  time is used everywhere, so worker clocks don't matter.
- **Heartbeat:** every 20 s the worker extends the lease and records progress (stage, percent).
- **Recovery:** a periodic reaper re-queues running jobs whose lease expired; this counts as an
  attempt, so a job that crashes workers repeatedly ends as failed (poison-job protection).
- **Retry:** transient errors (database or storage unavailable, timeouts talking to providers) are
  retried with exponential backoff and jitter (30 s, 2 min, 8 min by default). Deterministic
  failures (invalid archive, analysis timeout, resource limit) fail immediately.
- **Fairness:** the claim query skips workspaces already running their concurrency limit (2 by
  default). The check is best-effort under races; it protects shared capacity, not correctness.
- **Wake-up:** workers poll every 2 s when idle; `LISTEN/NOTIFY` can cut latency later without
  changing semantics.
- **Cancellation:** sets `cancel_requested_at`; handlers check it between stages and kill the
  sandbox child if needed.
- **Idempotency:** `(organization_id, kind, idempotency_key)` is unique, so duplicate submissions
  return the existing job.

The claim statement as implemented in `codeatlas.jobs.queue` (Milestone 4). A lease-expired job
is requeued at once, as attempt n + 1, and fails with `worker_lost` when its attempts are used up;
a purge waiting for running jobs is put back without using an attempt:

```sql
UPDATE jobs
SET status = 'running', attempts = attempts + 1, locked_by = :worker_id,
    lease_expires_at = now() + interval '60 seconds', started_at = coalesce(started_at, now())
WHERE id = (
    SELECT j.id
    FROM jobs AS j
    WHERE j.status = 'queued' AND j.run_after <= now()
      AND (SELECT count(*) FROM jobs AS r
           WHERE r.organization_id = j.organization_id AND r.status = 'running') < :per_org_limit
    ORDER BY j.priority DESC, j.run_after, j.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING *;
```

### 7.3 Job kinds

| Kind | Scope | Retries | Notes |
|---|---|---|---|
| `analyze_upload` | workspace | transient only | Runs the sandbox; persists the snapshot |
| `generate_document` | workspace | transient only | Deterministic; quick |
| `ai_explain` | workspace | transient only, max 2 | Only when AI is enabled (M8) |
| `purge_project`, `purge_workspace` | workspace | yes | Deletes rows and blobs after soft delete |
| `expire_archive` | workspace | yes | One per upload, 7 days after its analysis |
| retention | system | hourly, not a queued job | Expired sessions, tokens, events, emails, invitations and usage records ([DATA_MODEL §8](DATA_MODEL.md#8-retention-and-deletion)) |
| email delivery | per user | yes, max 5 | Separate `email_outbox` table processed by the same worker loop, because most emails belong to users, not workspaces; an invitation is read in its own workspace's context ([ADR-0021](decisions/0021-workspace-invitations.md)) |

## 8. API design

| Convention | Rule |
|---|---|
| Base path | `/api/v1`; breaking changes need `/api/v2` |
| Format | JSON with snake_case fields; timestamps in RFC 3339 UTC; IDs are UUIDv7 strings |
| Errors | RFC 9457 `application/problem+json` with extra fields `code` (stable machine code), `request_id` and, for validation, `errors[]` |
| Pagination | Cursor based: `limit` (default 50, max 200) and opaque `cursor`; responses carry `next_cursor` |
| Idempotency | `Idempotency-Key` header on upload creation: replaying a key returns the original upload; reusing it for different content is refused. Keys belong to the workspace and live as long as the upload (Milestone 4 replaced the planned 24-hour window, which would have let a late retry create a duplicate) |
| Rate limiting | `429` with `Retry-After` |
| Versioned payloads | Graph and impact responses carry `schema_version` (`graph.v1`, `impact.v1`) |
| OpenAPI | Generated by FastAPI; the web app's TypeScript types are generated from it and CI fails on drift |
| Inputs | Pydantic models that forbid unknown fields (no mass assignment) |
| Outputs | Explicit response models only; sensitive fields have no response schema at all |

Main MVP endpoints (all under `/api/v1`; `{org}` is the workspace ID). Auth, account and
workspace endpoints exist since Milestone 3 and are described in [docs/api](../api/README.md):

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/session`, `POST /auth/password/forgot`, `POST /auth/password/reset`, `POST /auth/email/verify` |
| Account | `GET /me`, `PATCH /me`, `POST /me/password`, `POST /me/email/verification`, `GET /me/sessions`, `DELETE /me/sessions/{id}` |
| Workspaces | `GET /orgs`, `POST /orgs`, `GET/PATCH /orgs/{org}`, `GET /orgs/{org}/members`, `PATCH/DELETE /orgs/{org}/members/{user}` |
| Projects | `GET/POST /orgs/{org}/projects`, `GET/PATCH/DELETE /orgs/{org}/projects/{project}` |
| Uploads and jobs | `POST/GET /orgs/{org}/projects/{project}/uploads`, `GET /orgs/{org}/jobs/{job}`, `POST /orgs/{org}/jobs/{job}/retry`, `POST /orgs/{org}/jobs/{job}/cancel` |
| Snapshots | `GET /orgs/{org}/projects/{project}/snapshots`, `GET /orgs/{org}/snapshots/{snap}` (summary and metrics) |
| Exploration | `GET /orgs/{org}/snapshots/{snap}/tree?path=`, `.../files/{file}`, `.../files/{file}/content`, `.../symbols?q=&kind=&language=&path_prefix=&cursor=`, `.../symbols/{symbol}`, `.../diagnostics` |
| Graph and impact | `GET .../snapshots/{snap}/graph?level=directory\|file&focus=&depth=&include_external=`, `GET .../snapshots/{snap}/impact?file=\|symbol=&depth=` |
| Documents | `POST`/`GET /orgs/{org}/snapshots/{snap}/documents`, `GET /orgs/{org}/documents/{doc}`, `GET /orgs/{org}/documents/{doc}/export?format=md\|json` |
| AI (optional) | `GET`/`PUT /orgs/{org}/ai`, `POST /orgs/{org}/snapshots/{snap}/files/{file}/explanations` |
| Activity | `GET /orgs/{org}/projects/{project}/activity`, `GET /orgs/{org}/audit-events` |
| Operations | `GET /api/healthz` (liveness), `GET /api/readyz` (database, migrations at head, storage) |

File content is returned as JSON text with its language and line count, never as a raw document
with a sniffable content type ([THREAT_MODEL](THREAT_MODEL.md), T-WEB-3).

## 9. Analysis engine ([ADR-0011](decisions/0011-static-analysis-engine.md))

### 9.1 Pipeline

| Stage | What happens | Bounded by |
|---|---|---|
| 1. Index | Validate and normalize every entry path (POSIX separators, NFC, no `..`, no absolute or drive paths); classify by extension; apply ignore rules (`node_modules`, `.git`, `dist`, `build`, `.next`, `coverage`, virtual environments, caches, minified bundles) | Entry count, path rules |
| 2. Read | Read regular files with bounded reads; SHA-256; binary detection; decode (UTF-8 with BOM, PEP 263 cookies for Python) | Per-entry and total byte caps, ratio check |
| 3. Parse | Python: stdlib `ast`. JavaScript/JSX: tree-sitter JavaScript grammar. TypeScript/TSX: tree-sitter TypeScript and TSX grammars | 1 MiB parse limit per file; iterative tree walks (no recursion limits) |
| 4. Extract | Symbols with ranges, imports and exports, approximate references, per-function cyclomatic complexity, line counts | Result caps per snapshot |
| 5. Resolve | Map import specifiers to repository files; otherwise standard library, external package or unresolved, with a reason | Resolution never reads outside the archive |
| 6. Aggregate | Fan-in and fan-out, directory roll-ups, hotspot inputs | — |
| 7. Emit | Canonical JSON (sorted, no timestamps), schema version, analyzer and grammar versions, digest | Results-file size cap checked by the worker |

### 9.2 Adapter contract

As implemented in Milestone 5 (`codeatlas_analysis.adapters` and `.resolvers`):

```python
# Each adapter module has NAME and VERSION (recorded with every snapshot) and a pure function
# of newline-normalized text, with no I/O. Python:
def analyze(text: str) -> FileAnalysis: ...


# JavaScript/TypeScript; grammar is "javascript", "typescript" or "tsx":
def analyze(text: str, grammar: str) -> FileAnalysis: ...


# EcmascriptResolver(paths, directories, configs) has the same resolve method.
class PythonResolver:
    def __init__(self, paths: Iterable[str], directories: frozenset[str]) -> None: ...

    # One import becomes one or more edges.
    def resolve(self, source: str, raw: RawImport) -> list[Outcome]: ...
```

Adapters are pure functions of their input, which makes golden-file tests straightforward and
keeps all I/O in the sandbox driver. Adding a language means adding an adapter, a resolver and
fixtures; the storage and API layers don't change.

### 9.3 Honesty rules

- Every dependency edge stores its `resolution` (`resolved`, `stdlib`, `external`, `unresolved`,
  `dynamic`) and the specifier text and line it came from.
- Metrics computed from approximations (cyclomatic complexity, approximate references) are labeled
  `approximate` in the API and UI.
- Files that are skipped or failed are listed with the reason; counts never silently exclude them.

## 10. Graph and impact

### 10.1 Graph response (`graph.v1`)

```json
{
  "schema_version": "graph.v1",
  "snapshot_id": "01939a6e-4c1b-7c3a-9a54-2f0d3f5b8e11",
  "level": "directory",
  "nodes": [
    {"id": "dir:src/api", "kind": "directory", "label": "api", "path": "src/api",
     "languages": {"python": 12}, "metrics": {"files": 12, "loc_code": 1840, "fan_in": 4, "fan_out": 7}}
  ],
  "edges": [
    {"id": "dir:src/api->dir:src/core", "source": "dir:src/api", "target": "dir:src/core",
     "kind": "imports", "weight": 23, "resolution": "resolved"}
  ],
  "counts": {"nodes": 41, "edges": 120, "omitted_nodes": 0},
  "truncated": false,
  "warnings": [{"code": "unresolved_imports_present", "count": 6}]
}
```

- Levels: `directory` (default; file edges rolled up with `weight` = number of file-level edges)
  and `file`. External packages appear as `external` nodes only when requested.
- `focus` and `depth` return a neighborhood instead of the whole graph.
- Only resolved file-to-file edges are drawn: relationships the analyzer verified. Warnings
  (lower case like the API's codes) name what could hide others: `unresolved_imports_present`,
  `dynamic_imports_present`, `files_not_fully_parsed`, `snapshot_partial` and
  `external_imports_hidden`. File nodes carry their status, so partly parsed files are visible.
- Responses are capped (1,500 nodes by default, 5,000 at most, and 10,000 edges); nodes are kept
  by distance from the focus, then degree. `truncated`, `omitted_nodes` and `omitted_edges` say
  what was cut.
  The UI shows this instead of pretending the graph is complete.

### 10.2 Impact analysis v1 (`impact.v1`)

1. Input: one or more files, or a symbol (mapped to its file; symbol-level precision needs
   references, which are partial in the MVP, so the response states `granularity: "file"`).
2. Reverse breadth-first search over resolved file-to-file edges, default depth 3, maximum 10.
3. Each dependent carries its distance and one shortest path (`via`) as evidence; ties are broken
   by path, so results are deterministic. For a symbol, its approximate references are listed too.
4. `completeness` is `may_be_incomplete` with reasons when the snapshot contains unresolved or
   dynamic imports, files that didn't fully parse or left-out rows, or when the depth limit cut the
   search (`depth_limit_reached`); otherwise `complete_for_static_imports`. It is never reported
   as simply "complete".

**GitHub (Milestone 9, [ADR-0020](decisions/0020-github-app-integration.md)).** A `github_import`
job requests a read-only installation token, resolves the commit (the default branch's head, or a
pull request's head with its changed files), downloads the commit archive and stores it as a
`source_uploads` row with `origin = github`; the usual `analyze_upload` job follows. Signed
webhooks are stored by the API and routed by the worker (`route_github_deliveries`, every poll):
pushes to the default branch and opened or updated pull requests enqueue imports, keyed by commit
so repeats do nothing; installation events update the installation's status. Pull request impact
is computed on read from the head commit's graph, like the impact view.

## 11. Documentation generation

- **Deterministic generator** (Milestone 8, first part): templates filled only from indexed facts —
  project summary, language breakdown, directory and module inventory, dependency overview, most
  connected and most complex modules, symbol index, diagnostics, and a known-limitations section
  generated from the snapshot's skipped files and unresolved imports. Same snapshot and generator
  version give byte-identical Markdown. Implemented in Milestone 8 (`codeatlas.documents`,
  generator `doc.v1`): a `generate_document` job stores the content as typed blocks (paragraph,
  facts, table, list), once per snapshot and generator version; the web app renders the blocks
  directly (no Markdown-to-HTML step), and exports render Markdown with repository text escaped,
  or JSON with sorted keys. A golden-file test pins the output.
- **AI-assisted sections** (optional, [ADR-0014](decisions/0014-optional-ai-layer.md)): produced by
  `ai_explain` jobs from an evidence pack (selected symbols, signatures, imports and bounded code
  excerpts with IDs). The model must return structured output in which every claim lists evidence
  IDs; the server rejects claims citing unknown evidence. AI sections are stored separately from
  facts and labeled in every export.

## 12. Frontend

| Concern | Approach |
|---|---|
| Routing | App Router. Public: `/`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/verify-email`. App: `/app/[workspace]/projects`, `/app/[workspace]/projects/[project]` with `files`, `search`, `graph`, `symbols/[id]`, `modules/[id]`, `documents`, `history`, `activity`; `/app/[workspace]/settings`; `/account` |
| Rendering | Marketing pages are server-rendered or static; app screens are client components that fetch from the API through the same origin |
| Server state | TanStack Query; query keys include workspace and snapshot IDs; filters live in the URL so views are shareable |
| API client | `openapi-fetch` with types generated by `openapi-typescript` from the API's OpenAPI document |
| Auth | `GET /api/v1/auth/session` on load; 401 sends the user to `/login?next=` (relative paths only); the CSRF token is kept in memory and sent as `X-CSRF-Token` |
| Components | Tailwind CSS v4 with shadcn/ui components on accessible primitives; lucide icons |
| Code view | Text rendered as React elements with line anchors; syntax colors come from tokenization, never from injected HTML |
| Graph | Cytoscape.js canvas plus a synchronized list view ([ADR-0013](decisions/0013-graph-visualization.md)) |
| States | Every data view has loading, empty, error, permission-denied and partial-result states |
| Next.js specifics | No `proxy.ts` on API paths (Next.js buffers proxied bodies only up to `proxyClientMaxBodySize`, 10 MB by default); `next lint` no longer exists in Next.js 16, so linting runs through the ESLint CLI |

## 13. Deployment topology

```mermaid
flowchart LR
    subgraph dev["Development: Windows 11 host"]
        direction TB
        dweb["next dev on 127.0.0.1:3000"]
        subgraph dc["Docker Compose: Linux containers, source bind-mounted"]
            dcaddy["caddy, published on :8090"]
            dmigrate["migrate: roles and migrations, runs once"]
            dapi["api: uvicorn, debug port :8100"]
            dworker["worker"]
            dpg[("postgres:18.7, port :5433")]
            dmail["mailpit, UI on :8025"]
        end
        dfs[(".data/ blob directory, from Milestone 4")]
        dcaddy -->|"/* via host.docker.internal"| dweb
        dcaddy -->|"/api/*"| dapi
        dmigrate --> dpg
        dapi --> dpg
        dapi --> dfs
        dworker --> dpg
        dworker --> dfs
        dworker --> dmail
    end
    subgraph prod["Production: one VM or a container platform"]
        direction TB
        pcaddy["caddy with automatic TLS"]
        pweb["web container"]
        papi["api containers"]
        pworker["worker containers"]
        ppg[("managed PostgreSQL 18")]
        ps3[("S3-compatible bucket")]
        psmtp["SMTP provider"]
        pcaddy --> pweb
        pcaddy --> papi
        papi --> ppg
        papi --> ps3
        pworker --> ppg
        pworker --> ps3
        pworker --> psmtp
    end
```

- Development runs the Next.js dev server natively and the Python services (API, worker and test
  tooling) in Linux containers with the source bind-mounted, so code changes apply without
  rebuilds. The containers are needed because Windows Smart App Control on the development machine
  blocks the backend's compiled dependencies ([ADR-0016](decisions/0016-backend-in-containers-for-development.md)).
  Host ports bind to 127.0.0.1 and are configurable in `.env`. A one-off `migrate` container
  creates the database roles and applies migrations before the API and worker start.
- Production runs everything as Linux containers built from the same code, with non-root users
  and read-only root filesystems where practical.
- Hosting is chosen in Milestone 13 after checking current prices and limits; nothing is deployed
  without approval.

## 14. Configuration, secrets and environments

- Settings come from environment variables prefixed `CODEATLAS_`, parsed by pydantic-settings and
  validated at startup (fail fast). `.env.example` lists names with safe placeholders only.
- Three profiles: `development`, `test`, `production`. Production refuses to start with debug mode,
  non-`Secure` cookies, wildcard hosts, a missing or placeholder secret, SMTP without STARTTLS,
  Argon2 parameters below the OWASP minimum, or the local blob store when more than one host is
  configured.
- Secrets (database passwords, session and CSRF keys, SMTP credentials, AI provider key) come from
  the environment or the platform's secret store, never from the repository, and never reach the
  browser or the analysis sandbox.
- File storage: `CODEATLAS_BLOB_STORE_ROOT` and `CODEATLAS_WORK_ROOT`, relative to the working
  directory (the repository in development). Production uses object storage (Milestone 13).
- Database roles: `codeatlas_owner` runs migrations; `codeatlas_app` (API) and `codeatlas_worker`
  have data privileges only, limited to what each process does, and are subject to row-level
  security ([DATA_MODEL §3.5](DATA_MODEL.md#35-database-roles-and-privileges)).

## 15. Observability

| Signal | Implementation |
|---|---|
| Logs | Structured JSON: timestamp, level, event, `request_id`, `job_id`, `org_id`, `user_id` (IDs only), route, status, duration. Never source code, tokens, passwords or AI content |
| Request IDs | Generated at Caddy (or the API if absent), returned in `X-Request-ID` and in every error body |
| Health | `/api/healthz` (process up), `/api/readyz` (database reachable, migrations at head, blob store writable) |
| Job metrics | Counts by state, queue age, attempt counts, durations per kind; exposed by an operator endpoint and logs (Prometheus format is Could, M12–M13) |
| Errors | Optional error-reporting SDK enabled by DSN; request bodies and local variables scrubbed |
| Audit | Workspace events in `audit_events`; authentication events in `security_events` ([DATA_MODEL](DATA_MODEL.md)) |

## 16. Failure modes

| Failure | Detected by | System behavior | User sees |
|---|---|---|---|
| PostgreSQL unavailable | Connection errors, readiness | API answers 503; workers back off | "Temporarily unavailable, try again" |
| Object storage unavailable | Put/get errors | Upload answers 503 and commits nothing; jobs retry | Retry prompt |
| Worker crashes mid-job | Lease expiry | Reaper re-queues the job; the uncommitted transaction left no rows | Job resumes |
| Sandbox exceeds time or memory | Timeout, exit status | Timeout: the job fails without retry (`analysis_timeout`). Memory or a crash: the child exits abnormally and the job is retried (`analysis_crashed`) until its attempts run out | Error with code and limits |
| One file fails to parse | Adapter diagnostic | Analysis continues | Diagnostics list |
| Results exceed caps | Worker validation | Snapshot stored as partial with `RESULT_LIMIT_REACHED` | Partial-result banner |
| Temp disk full | `OSError` | Transient failure, retried later; logged for operators | Delayed result |
| Duplicate submission | Idempotency key or content hash | Existing upload or job returned | The original upload |
| Email delivery fails | SMTP error | Outbox retries with backoff, then marks failed and logs a security event | Can request again |
| LLM error, timeout or refusal | SDK error, stop reason | AI job fails with a fixed code (`ai_provider_*`, `ai_timeout`, `ai_refused`, `ai_truncated`, `ai_answer_rejected`); transient ones retried once; nothing invented in its place | Explanation unavailable, with the reason |
| Migrations not applied | Readiness check | API reports not ready | — |
| Client clocks skewed | — | All leases and expiries use database time | — |

## 17. Performance and scaling

- Bulk inserts use PostgreSQL `COPY` through psycopg into staging tables, then `INSERT … SELECT`
  (row-level security forbids `COPY FROM` into the tables themselves); indexes support every list
  and search query;
  trigram indexes back fuzzy symbol and path search ([DATA_MODEL §6](DATA_MODEL.md#6-indexes-and-query-patterns)).
- All list endpoints paginate; graph and impact responses are capped; statement timeouts bound
  expensive queries.
- API and worker scale horizontally; the database scales vertically first. If analysis tables
  grow large, options are hash partitioning by snapshot and reusing per-file results across
  snapshots by content hash (both Later).
- No performance figure in this document has been measured yet; Milestone 12 records measurements.

## 18. Technology summary

Versions were read from the npm registry, PyPI, Docker Hub and official release pages on
2026-12-10 and 2026-12-11. Exact pins are set in lockfiles in Milestone 2.

| Layer | Choice | Latest checked | ADR |
|---|---|---|---|
| Runtimes | Python 3.14; Node.js 26 LTS (24 LTS also supported) | python:3.14.11-slim; node 26.15.0 / 24.24.0 | [0003](decisions/0003-runtime-and-toolchain-versions.md) |
| Web | Next.js (App Router), React | 16.5.1, 19.3.1 | [0004](decisions/0004-web-frontend-stack.md) |
| Web language | TypeScript, pinned below 6 for tool compatibility | 5.9.3 (latest is 7.0.2) | [0003](decisions/0003-runtime-and-toolchain-versions.md) |
| UI | Tailwind CSS, shadcn CLI, TanStack Query, openapi-typescript, openapi-fetch | 4.3.5, 4.24.1, 5.108.7, 7.13.0, 0.17.0 | [0004](decisions/0004-web-frontend-stack.md) |
| Graph | Cytoscape.js with fcose and ELK layouts | 3.35.1 | [0013](decisions/0013-graph-visualization.md) |
| Edge | Caddy | 2.11.9 image | [0005](decisions/0005-same-origin-edge-proxy.md) |
| API | FastAPI, Pydantic, pydantic-settings, Uvicorn | 0.166.0, 2.14.4, 2.16.4, 0.56.0 | [0006](decisions/0006-backend-api-sync-data-access.md) |
| Data access | SQLAlchemy, Alembic, psycopg | 2.1.10, 1.20.1, 3.3.10 | [0006](decisions/0006-backend-api-sync-data-access.md) |
| Database | PostgreSQL | 18.7 (19.0 released 2026-11-19) | [0007](decisions/0007-postgresql-backbone.md) |
| Passwords | argon2-cffi (Argon2id) | 25.1.0 | [0009](decisions/0009-authentication-sessions-csrf.md) |
| Parsing | Python `ast`; tree-sitter with JavaScript and TypeScript grammars | 0.27.0, 0.25.0, 0.23.2 | [0011](decisions/0011-static-analysis-engine.md) |
| Storage | Local filesystem; S3 via boto3; moto in tests | 1.44.22, 5.2.7 | [0012](decisions/0012-object-storage.md) |
| AI (optional) | Anthropic Python SDK | 2.20.0 | [0014](decisions/0014-optional-ai-layer.md) |
| Dev email | Mailpit | v1.34.1 image | [0009](decisions/0009-authentication-sessions-csrf.md) |
| Quality | uv, Ruff, mypy, pytest, Hypothesis, import-linter; ESLint, Prettier, Vitest, Playwright, axe-core | 0.13.12, 0.17.7, 2.4.1, 9.2.0, 6.170.40, 2.17; 10.16.0 (or 9.39.5), 3.10.2, 5.1.2, 1.65.2, 4.14.1 | [0015](decisions/0015-quality-gates-ci.md) |

## 19. To verify in later milestones

| Item | Milestone |
|---|---|
| ~~ESLint 10 vs. 9~~ Resolved in Milestone 2: ESLint 10.16 runs cleanly with `eslint-config-next` 16.5.1; three plugins still declare peers only up to ESLint 9 (documented warning) | 2 |
| ~~`Secure` and `__Host-` cookies on `http://localhost`~~ Verified in Milestone 3 for Chromium (Microsoft Edge) by the end-to-end tests; Firefox and Safari not checked yet | 3 |
| ~~Row-level security policy details~~ Written and tested in Milestone 3 ([DATA_MODEL §3.2](DATA_MODEL.md#32-enforcement-layers)); their performance on large analysis tables remains | 3, 6 |
| ~~tree-sitter cancellation options for pathological inputs~~ Not needed in Milestone 5: parsed files are capped at 1 MiB, pathological inputs (deep nesting, long operator chains, garbage) parse in well under a second in the tests, and the worker's wall-clock timeout bounds the whole run | 5 |
| Upload streaming through Caddy and FastAPI at the 50 MiB limit | 4 |
| Anthropic API details (model, structured outputs, refusal handling, data retention terms) against live documentation | 8 |
| ~~GitHub App permissions, webhook validation, archive download API~~ Verified against GitHub's documentation in Milestone 9 ([ADR-0020](decisions/0020-github-app-integration.md)); not yet exercised against a real GitHub App (needs the owner's registration) | 9 |
| Hosting options, prices and PostgreSQL 19 availability | 13 |
