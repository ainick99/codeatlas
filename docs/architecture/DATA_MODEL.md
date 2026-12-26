# CodeAtlas Cloud Studio — Data Model

| | |
|---|---|
| **Status** | Identity and tenancy tables implemented in Milestone 3 (migration `0001`); projects, uploads, jobs and snapshots in Milestone 4 (`0002`); the other tables are the plan for Milestones 5–8 |
| **Date** | 2026-12-11 |
| **Related** | [System design](SYSTEM_DESIGN.md) · [Threat model](THREAT_MODEL.md) · [ADR-0008 tenant isolation](decisions/0008-tenant-isolation-rls.md) |

This is the logical model. Column lists show the columns that matter for behavior, integrity and
security; migrations in each milestone are the exact definition and must keep this document in
sync.

---

## 1. Conventions

| Topic | Rule |
|---|---|
| Primary keys | UUIDv7 generated in the application (`uuid.uuid7()` is in the Python 3.14 standard library, checked locally). Time-ordered keys keep B-tree inserts local. They reveal creation time, which is acceptable for these resources. |
| Time | `timestamptz`, stored in UTC; `created_at` on every table, `updated_at` where rows change |
| Names | snake_case tables and columns; plural table names |
| Enumerations | `text` columns with `CHECK` constraints (easier to evolve than PostgreSQL enum types) |
| JSON | `jsonb` only for bounded, non-queried metadata (statistics, adapter versions); never for data that needs constraints |
| Text limits | Every free-text column has a length `CHECK`; analysis text (signatures, docstring excerpts) is truncated by the sandbox before it reaches the database |
| Soft delete | `deleted_at` on workspaces and projects only; everything else is deleted for real by purge jobs |
| Tenancy | Every workspace-owned table has `organization_id uuid NOT NULL` (see §3) |

## 2. Entity overview

### 2.1 Identity, tenancy, projects, jobs and audit

```mermaid
erDiagram
    USERS ||--o{ USER_SESSIONS : "signs in with"
    USERS ||--o{ PASSWORD_RESET_TOKENS : "requests"
    USERS ||--o{ EMAIL_VERIFICATION_TOKENS : "verifies with"
    USERS ||--o{ SECURITY_EVENTS : "subject of"
    USERS ||--o{ EMAIL_OUTBOX : "receives"
    USERS ||--o{ MEMBERSHIPS : "holds"
    ORGANIZATIONS ||--o{ MEMBERSHIPS : "grants"
    ORGANIZATIONS ||--o{ PROJECTS : "owns"
    ORGANIZATIONS ||--o{ AUDIT_EVENTS : "records"
    ORGANIZATIONS ||--o| AI_SETTINGS : "configures"
    PROJECTS ||--o{ SOURCE_UPLOADS : "receives"
    PROJECTS ||--o{ JOBS : "runs"
    PROJECTS ||--o{ ANALYSIS_SNAPSHOTS : "has"
    SOURCE_UPLOADS ||--o| ANALYSIS_SNAPSHOTS : "produces"
    JOBS ||--o| ANALYSIS_SNAPSHOTS : "builds"

    USERS {
        uuid id PK
        text email_normalized UK
        text display_name
        text password_hash "never returned"
        timestamptz email_verified_at
    }
    USER_SESSIONS {
        uuid id PK
        uuid user_id FK
        bytea token_hash UK "SHA-256 of cookie value"
        timestamptz expires_at
        timestamptz revoked_at
    }
    ORGANIZATIONS {
        uuid id PK
        text name
        text slug UK
        timestamptz deleted_at
    }
    MEMBERSHIPS {
        uuid organization_id PK, FK
        uuid user_id PK, FK
        text role "owner admin member viewer"
    }
    PROJECTS {
        uuid id PK
        uuid organization_id FK
        text name
        text slug
        timestamptz deleted_at
    }
    SOURCE_UPLOADS {
        uuid id PK
        uuid organization_id FK
        uuid project_id FK
        text sha256
        text status
        text storage_key
    }
    JOBS {
        uuid id PK
        uuid organization_id FK
        text kind
        text status
        int attempts
        timestamptz lease_expires_at
    }
    ANALYSIS_SNAPSHOTS {
        uuid id PK
        uuid organization_id FK
        uuid project_id FK
        text status
        text analyzer_version
        text result_digest
    }
    AUDIT_EVENTS {
        uuid id PK
        uuid organization_id FK
        uuid actor_user_id FK
        text action
        uuid project_id FK
    }
```

### 2.2 Analysis snapshot

```mermaid
erDiagram
    ANALYSIS_SNAPSHOTS ||--o{ SNAPSHOT_DIRECTORIES : "groups files into"
    ANALYSIS_SNAPSHOTS ||--o{ SNAPSHOT_FILES : "inventories"
    SNAPSHOT_DIRECTORIES ||--o{ SNAPSHOT_FILES : "contains"
    SNAPSHOT_FILES ||--o{ SYMBOLS : "defines"
    SNAPSHOT_FILES ||--o{ DEPENDENCY_EDGES : "imports from"
    SNAPSHOT_FILES |o--o{ DEPENDENCY_EDGES : "is the target of"
    SYMBOLS ||--o{ SYMBOL_REFERENCES : "refers from"
    SNAPSHOT_FILES ||--o{ DIAGNOSTICS : "reports"
    ANALYSIS_SNAPSHOTS ||--o{ DOCUMENTS : "is documented by"
    BLOBS ||--o{ SNAPSHOT_FILES : "stores content of"

    SNAPSHOT_FILES {
        uuid id PK
        uuid organization_id FK
        uuid snapshot_id FK
        text path "normalized logical path"
        text language
        text analysis_status
        text content_sha256 FK
    }
    SYMBOLS {
        uuid id PK
        uuid organization_id FK
        uuid snapshot_id FK
        uuid file_id FK
        uuid parent_symbol_id FK
        text kind
        text qualified_name
        int start_line
        int end_line
    }
    DEPENDENCY_EDGES {
        uuid id PK
        uuid organization_id FK
        uuid snapshot_id FK
        uuid source_file_id FK
        uuid target_file_id FK "null unless resolved"
        text specifier
        text resolution
        int line
    }
    BLOBS {
        uuid organization_id PK
        text sha256 PK
        bigint size_bytes
        text storage_key
    }
```

## 3. Tenant scoping

### 3.1 Table categories

| Category | Tables | Isolation mechanism |
|---|---|---|
| **Global, user-owned** | `users`, `user_sessions`, `password_reset_tokens`, `email_verification_tokens`, `security_events`, `email_outbox` | Accessed only by `identity` code paths keyed by the authenticated user ID or a token hash; never listed across users |
| **Global, system** | `rate_limit_buckets`, `sign_in_failures`, Alembic version table | No user-facing reads |
| **Tenant root** | `organizations` | RLS: visible when it is the current workspace or the current user is a member |
| **Tenant-owned** | `memberships`, `projects`, `source_uploads`, `jobs`, `analysis_snapshots`, `snapshot_directories`, `snapshot_files`, `symbols`, `dependency_edges`, `symbol_references`, `diagnostics`, `documents`, `blobs`, `ai_settings`, `ai_requests`, `audit_events`, `invitations`, GitHub tables; later `usage_counters` | `organization_id NOT NULL`, composite foreign keys, RLS enabled **and forced** |

### 3.2 Enforcement layers

1. The API resolves the workspace from the URL, checks membership and role, and only then opens a
   transaction that sets `app.org_id` and `app.user_id` with `set_config(name, value, true)`
   (transaction-local, so pooled connections can't leak context).
2. Repository functions take a workspace context object and always filter by `organization_id`;
   there is no "get by ID" without it.
3. Row-level security policies on every tenant-owned table compare `organization_id` with the
   transaction's `app.org_id`. Without a context, no rows are visible or writable (fail closed).
4. The application roles (`codeatlas_app`, `codeatlas_worker`) don't own the tables and don't have
   `BYPASSRLS`; `FORCE ROW LEVEL SECURITY` also covers the owner role used for migrations.

The context functions and policies as implemented in migration `0001`
(`apps/backend/src/codeatlas/db/migrations/versions/0001_identity_and_tenancy.py`):

```sql
-- NULL when unset, so every comparison below is false: no context means no rows (fail closed).
CREATE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE PARALLEL SAFE
AS $$ SELECT nullif(pg_catalog.current_setting('app.user_id', true), '')::uuid $$;
CREATE FUNCTION app_org_id() RETURNS uuid LANGUAGE sql STABLE PARALLEL SAFE
AS $$ SELECT nullif(pg_catalog.current_setting('app.org_id', true), '')::uuid $$;

-- organizations, memberships and audit_events: ENABLE and FORCE ROW LEVEL SECURITY, then one
-- policy per command. Reads may also use the user context; writes need the workspace context.
CREATE POLICY organizations_select ON organizations FOR SELECT USING (
    id = app_org_id()
    OR EXISTS (SELECT 1 FROM memberships AS m
               WHERE m.organization_id = organizations.id AND m.user_id = app_user_id()));
CREATE POLICY organizations_insert ON organizations FOR INSERT WITH CHECK (id = app_org_id());
CREATE POLICY organizations_update ON organizations FOR UPDATE
    USING (id = app_org_id()) WITH CHECK (id = app_org_id());
CREATE POLICY organizations_delete ON organizations FOR DELETE USING (id = app_org_id());

CREATE POLICY memberships_select ON memberships FOR SELECT
    USING (organization_id = app_org_id() OR user_id = app_user_id());
-- memberships_insert, _update and _delete: organization_id = app_org_id()

CREATE POLICY audit_events_select ON audit_events FOR SELECT
    USING (organization_id = app_org_id());
CREATE POLICY audit_events_insert ON audit_events FOR INSERT
    WITH CHECK (organization_id = app_org_id());   -- no UPDATE or DELETE policy, and no grant
```

The user context (`app.user_id`) is set for every authenticated request, so a user can list their
own workspaces; the workspace context (`app.org_id`) is set only after the membership check of a
workspace route. Creating a workspace sets the new workspace's ID as context before inserting it.

Migration `0002` gives `projects`, `source_uploads` and `analysis_snapshots` one policy each,
`USING (organization_id = app_org_id()) WITH CHECK (organization_id = app_org_id())`, created by a
`tenant_isolation(table)` helper defined in the migration itself. Jobs differ: the worker claims
across workspaces with a policy limited to the worker role, then runs each job in transactions
whose `app.org_id` is the job's `organization_id`, so every other table stays scoped (a test hands
the worker a job whose payload names another workspace's upload and checks it finds nothing):

```sql
CREATE POLICY jobs_tenant_isolation ON jobs TO codeatlas_app
    USING (organization_id = app_org_id()) WITH CHECK (organization_id = app_org_id());
CREATE POLICY jobs_worker_queue ON jobs TO codeatlas_worker
    USING (true) WITH CHECK (true);
```

### 3.3 Composite foreign keys

Parents expose `UNIQUE (organization_id, id)` and children reference both columns, so a row can
never point to a parent in another workspace even through an application bug:

```sql
ALTER TABLE projects ADD CONSTRAINT projects_org_id_key UNIQUE (organization_id, id);
ALTER TABLE source_uploads ADD CONSTRAINT source_uploads_project_fk
    FOREIGN KEY (organization_id, project_id) REFERENCES projects (organization_id, id);
```

The same pattern links snapshots to projects, files to snapshots, symbols and edges to files, and
documents to snapshots.

### 3.4 Automated checks

Implemented in Milestone 3 (`apps/backend/tests/`):

- `test_schema.py` lists every table with an `organization_id` column and fails unless RLS is
  enabled and forced and at least one policy exists; it also checks that the models match the
  migrations, that no application role is a superuser or has `BYPASSRLS`, the exact grants of
  each role (§3.5), and that the migration rolls back and reapplies cleanly.
- `test_tenant_isolation.py` connects as `codeatlas_app` and asserts that without a context no
  tenant rows are visible, that a workspace context shows only that workspace, that updates and
  deletes of another workspace's rows affect nothing, that inserts with a foreign
  `organization_id` fail, that audit events can't be updated, and that the last-owner trigger
  rejects a commit that leaves a workspace without an owner.
- The same file reads every workspace-scoped route from the OpenAPI document, fails if a route has
  no isolation case, and checks that an outsider gets `404` on each (PRD AC-2).

### 3.5 Database roles and privileges

| Role | Used by | Attributes | Privileges |
|---|---|---|---|
| `codeatlas_owner` | Migrations (the `migrate` service) | Login, no superuser, no `BYPASSRLS` | Owns the database, schema objects and tables; `FORCE ROW LEVEL SECURITY` applies to it too |
| `codeatlas_app` | API | Login, no superuser, no `BYPASSRLS` | `users`, `user_sessions`, `rate_limit_buckets`, `organizations`, `projects`, `source_uploads`, `analysis_snapshots`, `jobs`: `SELECT, INSERT, UPDATE` · `memberships`, `sign_in_failures`: also `DELETE` · reset and verification tokens: `SELECT, UPDATE` · `email_outbox`, `security_events`, `audit_events`: `SELECT, INSERT` · `invitations`: `SELECT, INSERT, UPDATE, DELETE` |
| `codeatlas_worker` | Worker | Login, no superuser, no `BYPASSRLS` | `users`: `SELECT` · `email_outbox`: `SELECT, UPDATE` · reset and verification tokens: `SELECT, INSERT, UPDATE` · `jobs`: `SELECT, INSERT, UPDATE` · `source_uploads`, `analysis_snapshots`: `SELECT, UPDATE` · `projects`: `SELECT, DELETE` (the purge; its children go by cascade) · `audit_events`: `SELECT, INSERT` · `invitations`: `SELECT, UPDATE` (stores the token's hash while sending) |

Both application roles can read `alembic_version` (for the readiness check), connect and create
temporary tables, and nothing else: they can't create objects in the schema, and `PUBLIC` has no
privileges on the database. `SELECT` accompanies `INSERT` because the ORM reads server defaults
back with `RETURNING`. Privileges follow what each process does in the current milestone; a
migration grants more together with the feature that needs it (for example `DELETE` for the
retention jobs, or the project tables for the worker in Milestone 4), and the grant test has to
change with it.

Locally, the PostgreSQL superuser from the container image is used only by the one-off `migrate`
service, which creates the three roles, makes `codeatlas_owner` the database owner and runs the
migrations, and by the test suite to create a throwaway database per run.

## 4. Entity catalog

### 4.1 Identity (global)

| Table | Key columns | Constraints and notes |
|---|---|---|
| `users` | `id`, `email` (as entered), `email_normalized` (trimmed, lowercased), `display_name`, `password_hash` (Argon2id encoded string), `password_changed_at`, `email_verified_at`, `last_login_at`, `disabled_at`, `created_at`, `updated_at` | `UNIQUE (email_normalized)`; `password_hash` has no response schema |
| `user_sessions` | `id`, `user_id`, `token_hash` (SHA-256 of the cookie value), `created_at`, `last_seen_at`, `expires_at` (absolute), `revoked_at`, `user_agent` (truncated) | `UNIQUE (token_hash)`; idle expiry derived from `last_seen_at`; `last_seen_at` updated at most once a minute |
| `password_reset_tokens` | `id`, `user_id`, `token_hash`, `created_at`, `expires_at` (30 min), `used_at` | Single use; creating a new token invalidates older unused ones |
| `email_verification_tokens` | `id`, `user_id`, `email_normalized`, `token_hash`, `expires_at` (24 h), `used_at` | Bound to the email address being verified |
| `security_events` | `id`, `user_id` (nullable for unknown accounts), `event_type`, `ip_address`, `user_agent`, `request_id`, `created_at` | Sign-in success and failure, resets, password changes, session revocations; 90-day retention |
| `email_outbox` | `id`, `user_id`, `kind` (`password_reset`, `email_verification`, `workspace_invitation`), `invitation_workspace_id` and `invitation_id` (invitations only; `user_id` is then the inviter), `status` (`pending`, `sent`, `skipped`, `failed`), `attempts`, `run_after`, `last_error_code`, `created_at`, `sent_at` | Holds no tokens: the worker creates the token while sending, so raw tokens exist only in memory and in the email. The worker claims one row per transaction with `FOR UPDATE SKIP LOCKED`; failed deliveries are retried after 30 s, 2 min, 8 min and 30 min, and marked `failed` after 5 attempts. Emails for disabled users, verification emails for verified addresses and expired invitations are `skipped`; revoking an invitation deletes its unsent email |
| `rate_limit_buckets` | `key` (purpose plus SHA-256 of the identifier), `window_start`, `count` | Fixed windows; one atomic upsert per attempt; keys contain hashes, not raw emails or IPs |
| `sign_in_failures` | `account_key` (SHA-256 of the normalized email), `consecutive_failures`, `last_failure_at` | Progressive delays ([ADR-0009](decisions/0009-authentication-sessions-csrf.md)): from the fifth consecutive failure the next attempt waits 30 s, doubling up to 15 min; at 100 (the NIST SP 800-63B ceiling) sign-in is locked until a password reset. Keyed by address whether or not it has an account, so delays reveal nothing; deleted on a successful sign-in, password change or reset |

The CSRF token is not stored: it is an HMAC of the session ID under a server key ([ADR-0009](decisions/0009-authentication-sessions-csrf.md)).

### 4.2 Tenancy

| Table | Key columns | Constraints and notes |
|---|---|---|
| `organizations` | `id`, `name`, `slug`, `created_by`, `created_at`, `updated_at`, `deleted_at` | `UNIQUE (slug)`; soft delete then purge |
| `memberships` | `organization_id`, `user_id`, `role`, `created_at`, `updated_at` | `PRIMARY KEY (organization_id, user_id)`; `role IN ('owner','admin','member','viewer')`; last-owner rule enforced in the service and by a deferred constraint trigger |

### 4.3 Projects, uploads and jobs

| Table | Key columns | Constraints and notes |
|---|---|---|
| `projects` | `id`, `organization_id`, `name`, `slug`, `description` (≤ 500), `created_by`, `created_at`, `updated_at`, `deleted_at` | `UNIQUE (organization_id, slug) WHERE deleted_at IS NULL`, so a deleted project frees its name at once; `UNIQUE (organization_id, id)` |
| `source_uploads` | `id`, `organization_id`, `project_id`, `uploaded_by`, `original_filename` (display only, last segment, no control characters, ≤ 255), `size_bytes`, `sha256`, `storage_key`, `entry_count`, `status` (`accepted`, `analyzed`, `rejected`, `expired`), `rejection_code`, `idempotency_key`, `archive_expires_at`, `created_at` | Holds accepted archives only: archives refused by the API leave an `upload.rejected` audit event and nothing else; `rejected` marks archives the sandbox refused. `UNIQUE (organization_id, idempotency_key)`: keys live as long as the upload, and reusing one for different content is refused; `storage_key` built from IDs only |
| `jobs` | `id`, `organization_id`, `project_id` (null for jobs that outlive their project's rows, such as its purge), `kind` (`analyze_upload`, `purge_project`, `expire_archive`), `status`, `priority`, `payload` (IDs only, ≤ 2 KB), `idempotency_key`, `attempts`, `max_attempts`, `run_after`, `locked_by`, `lease_expires_at`, `heartbeat_at`, `progress_stage`, `progress_percent`, `cancel_requested_at`, `error_code`, `error_message` (fixed text), `created_by`, `created_at`, `started_at`, `finished_at` | `UNIQUE (organization_id, kind, idempotency_key)`; `progress_percent BETWEEN 0 AND 100`; partial indexes on `run_after` (queued), `organization_id` (running) and `lease_expires_at` (running) |

### 4.4 Analysis snapshots

Snapshots are immutable once `status = 'ready'`. All child rows are inserted in the transaction that
marks the snapshot ready.

| Table | Key columns | Constraints and notes |
|---|---|---|
| `analysis_snapshots` | `id`, `organization_id`, `project_id`, `upload_id`, `status` (`pending`, `ready`, `partial`, `failed`), `analyzer_version`, `schema_version`, `adapter_versions` (jsonb ≤ 4 KB: parser, grammar and Python versions), `stats` (jsonb ≤ 16 KB), `result_digest`, `error_code`, `created_at`, `finished_at` | `UNIQUE (organization_id, id)`. `stats` holds the results summary ([ANALYSIS §4](ANALYSIS.md#4-results-file-schema-version-2)); snapshots made before schema version 2 hold the Milestone 4 inventory (files, directories, bytes, skipped entries by reason). `partial` means result limits were reached. The per-file tables below arrive with snapshot persistence (Milestone 6). The job that builds a snapshot names it in its payload |
| `snapshot_directories` | `id`, `organization_id`, `snapshot_id`, `path`, `parent_id`, `depth`, `file_count`, `loc_code`, `symbol_count` (totals for everything below the folder) | `UNIQUE (snapshot_id, path)`; root directory has `path = ''` |
| `snapshot_files` | `id`, `organization_id`, `snapshot_id`, `directory_id`, `path`, `name`, `extension`, `language`, `size_bytes`, `content_sha256`, `has_content` (the content is stored as a blob for the source view: parsed files only), `analysis_status` (`analyzed`, `parse_error`, `skipped_size`, `skipped_binary`, `skipped_ignored`, `skipped_unsupported`, `skipped_not_regular`, `decode_error`), `module_name` (dotted Python name or path-based ES module name), `doc_excerpt` (≤ 500: module docstring or leading documentation comment), `loc_code`, `loc_comment`, `loc_blank`, `loc_is_approximate`, `symbol_count`, `complexity_max`, `complexity_total`, `fan_in`, `fan_out` | `UNIQUE (snapshot_id, path)`; path is the validated logical path, never a filesystem path |
| `symbols` | `id`, `organization_id`, `snapshot_id`, `file_id`, `parent_symbol_id`, `symbol_key` (deterministic), `kind` (`class`, `function`, `method`, `variable`, `constant`, `interface`, `type_alias`, `enum`, `namespace`), `name`, `qualified_name`, `signature` (≤ 512), `doc_excerpt` (≤ 500), `is_exported`, `start_line`, `start_col`, `end_line`, `end_col` (1-based characters, end exclusive), `complexity`, `complexity_is_approximate`, `max_nesting` | `UNIQUE (snapshot_id, symbol_key)`; `start_line <= end_line`. Definitions: [ANALYSIS §3](ANALYSIS.md#3-what-is-extracted) |
| `dependency_edges` | `id`, `organization_id`, `snapshot_id`, `source_file_id`, `target_file_id` (nullable), `target_external` (nullable package or module name), `kind` (`import`, `from_import`, `reexport`, `require`, `dynamic_import`, `type_only_import`, `side_effect_import`), `specifier` (≤ 512), `imported_names` (bounded jsonb list), `resolution` (`resolved`, `stdlib`, `external`, `unresolved`, `dynamic`), `resolution_note`, `line`, `col` | `CHECK` that `resolved` rows have `target_file_id` and others don't |
| `symbol_references` | `id`, `organization_id`, `snapshot_id`, `from_symbol_id`, `to_symbol_id` (nullable), `to_name`, `kind` (`call`, `base_class`, `decorator`), `confidence` (`name_match`, `import_match`, `unresolved`), `line`, `col` | Approximate by design (PRD FR-ANL-8): every row carries its confidence, and `unresolved` rows have no `to_symbol_id`. Milestone 5 replaced the planned `exact` value: no name-based match is exact |
| `diagnostics` | `id`, `organization_id`, `snapshot_id`, `file_id` (nullable), `severity`, `code` ([ANALYSIS §2](ANALYSIS.md#2-file-statuses)), `message` (≤ 500, no source text), `line`, `col` | Capped per snapshot; overflow recorded in `stats` |
| `blobs` | `organization_id`, `sha256`, `size_bytes`, `storage_key`, `created_at` | `PRIMARY KEY (organization_id, sha256)`: deduplication happens within a workspace only, so one workspace can't learn whether another holds a file |

### 4.5 Documents and AI

| Table | Key columns | Constraints and notes |
|---|---|---|
| `documents` | `id`, `organization_id`, `project_id`, `snapshot_id`, `kind` (`deterministic`, `ai_explanation`), `title`, `subject_file_id` (the module an explanation is about), `content` (jsonb, at most 4 MiB: typed blocks; citations live inside AI content), `generator_version`, `prompt_version`, `model`, `created_by`, `created_at` | AI explanations require `model`, `prompt_version` and `subject_file_id`; deterministic rows have neither model nor prompt version; unique per snapshot and generator version (deterministic) and per snapshot, module, prompt version and model (AI). Written by the worker, read by the API (migration 0005) |
| `ai_settings` | `organization_id` (PK), `enabled`, `disclosure_version`, `enabled_by`, `enabled_at`, `monthly_token_budget` (null: the deployment default; owners can only lower it), `updated_at` | Enabled only with a disclosure version; changed only by owners through the API; enabling and disabling write audit events. The model is a deployment setting, not a workspace one |
| `ai_requests` | `id`, `organization_id`, `user_id`, `snapshot_id`, `job_id`, `purpose` (`explain_module`), `model` (the one that answered), `prompt_version`, `status` (`reserved`, `succeeded`, `refused`, `rejected`, `provider_error`, `truncated`), `reserved_tokens`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `claims_accepted`, `claims_rejected`, `error_code`, `latency_ms`, `created_at`, `finished_at` | No prompt, evidence or response content. A `reserved` row counts its reserved tokens against the month's budget until it is settled. Written by the worker; 90-day retention (Milestone 11) |

### 4.6 Audit and activity

| Table | Key columns | Constraints and notes |
|---|---|---|
| `audit_events` | `id`, `organization_id`, `actor_user_id` (nullable for system actions), `action` (for example `project.created`, `upload.rejected`, `member.role_changed`, `ai.enabled`), `target_type`, `target_id`, `project_id` (nullable, for the activity feed), `metadata` (bounded jsonb, no secrets, no source text), `request_id`, `created_at` | Append-only: application roles have `INSERT` and `SELECT` only; retention purge runs through a separate maintenance path. `project_id`, like `target_id`, is a historical reference without a foreign key: cascades must not rewrite the log, and events outlive a purged project. Recorded so far: `workspace.created`, `workspace.renamed`, `member.role_changed`, `member.removed`, `member.left`, `member.invited`, `invitation.revoked`, `member.joined`, `project.created`, `project.renamed`, `project.deleted`, `project.purged`, `upload.accepted`, `upload.rejected`, `upload.expired`, `analysis.succeeded`, `analysis.failed`, `analysis.cancelled`, `job.cancel_requested`, `job.retried` |

### 4.7 Later milestones

| Milestone | Tables |
|---|---|
| M9 GitHub (implemented, migration 0006, [ADR-0020](decisions/0020-github-app-integration.md)) | Tenant-owned: `github_installations` (installation ID, account, status active/suspended/deleted, the repositories the people who linked it can access; unique per workspace), `github_connections` (one repository per project; sync settings and status, last synced commit), `github_pull_requests` (metadata, changed file paths, head commit, its snapshot), `github_link_states` (hashed `state` and PKCE verifier, single use, 10 minutes). Not tenant data: `github_webhook_deliveries` (`delivery_id` primary key for replay protection, reduced summary, 7-day retention; the API may only insert). `source_uploads` gains `origin` (upload/github) and `commit_sha`. The worker's webhook routing may read installations and connections, and update an installation's status, only for the installation ID in `app.github_installation_id`. No tokens are stored |
| M10 Teams (implemented, migration 0007, [ADR-0021](decisions/0021-workspace-invitations.md)) | Tenant-owned: `invitations` (address, role, SHA-256 of the token once the email is sent, inviter, expiry; one per workspace and address; deleted when accepted or revoked). The API may read the single row whose hash is in `app.invitation_token_hash`, because its recipient isn't a member yet |
| Billing (postponed, 2026-12-20) | `usage_counters` (per workspace and month), `billing_events` (mock provider, idempotent by event ID) |

## 5. Integrity rules

- Composite foreign keys as in §3.3 on every parent–child pair inside a workspace.
- `ON DELETE CASCADE` from snapshots to their child rows, so purges are one statement per snapshot.
- Snapshot immutability: application code never updates child rows of a `ready` snapshot; a test
  checks that the snapshot repositories expose no update operations for them.
- Check constraints for enumerations, text lengths, line ranges and percentages.
- At least one owner per workspace: service-level check plus a deferred constraint trigger.

## 6. Indexes and query patterns

| Query | Index |
|---|---|
| Find session by cookie | `user_sessions (token_hash)` unique |
| List a user's workspaces | `memberships (user_id)` |
| List projects | `projects (organization_id, created_at DESC) WHERE deleted_at IS NULL` |
| Claim a job | partial `jobs (priority DESC, run_after) WHERE status = 'queued'` |
| Running jobs per workspace (fairness) | partial `jobs (organization_id) WHERE status = 'running'` |
| Reap expired leases | partial `jobs (lease_expires_at) WHERE status = 'running'` |
| Snapshot history | `analysis_snapshots (organization_id, project_id, created_at DESC)` |
| Tree listing | `snapshot_directories (snapshot_id, parent_id)`, `snapshot_files (snapshot_id, directory_id, name)` |
| File by path | `snapshot_files (snapshot_id, path)` unique |
| Symbol search (fuzzy) | GIN trigram on `symbols (name)` and `symbols (qualified_name)` with `snapshot_id` filter; requires the `pg_trgm` extension |
| Path search | GIN trigram on `snapshot_files (path)` |
| Symbols of a file | `symbols (snapshot_id, file_id, start_line)` |
| Symbol listing by name (keyset) | `symbols (snapshot_id, lower(name), id)` |
| Blob reuse and cleanup | `snapshot_files (organization_id, content_sha256)` |
| Outgoing and incoming edges | `dependency_edges (snapshot_id, source_file_id)`, `dependency_edges (snapshot_id, target_file_id)` |
| External packages | `dependency_edges (snapshot_id, target_external)` |
| Activity feed | `audit_events (organization_id, project_id, created_at DESC)` |

Cursor pagination always sorts by a unique key (for example `(name, id)`), so pages are stable.
Search inputs are passed as bound parameters with `%` and `_` escaped before `LIKE`/`ILIKE` use.

## 7. Volume estimates and bulk loading

These are estimates to be replaced by measurements in Milestone 12.

| Reference repository | Files | Symbols | Edges | Rows per snapshot |
|---|---|---|---|---|
| Small (demo) | 100 | 2,000 | 800 | ≈ 3,000 |
| Medium (reference) | 2,000 | 50,000 | 20,000 | ≈ 75,000 |
| Limit (§9 of the PRD) | 20,000 | 500,000 | 1,000,000 | ≈ 1.5 million |

- Results are loaded in one transaction, in dependency order (directories, files, symbols, edges,
  references, diagnostics). PostgreSQL refuses `COPY FROM` into tables with row-level security,
  so each table's rows are copied into a temporary staging table (no RLS, dropped at commit) and
  moved with one `INSERT … SELECT`, which the policy checks row by row (Milestone 6).
- Trigram indexes are the largest per-row cost; their size is measured in Milestone 12.
- Future options if volumes grow: hash partitioning by `snapshot_id`; reusing per-file analysis
  across snapshots keyed by content hash and analyzer version.

## 8. Retention and deletion

The hourly deletions run outside any workspace context. Migration `0008` gives the worker `DELETE` on
those tables, column-level `SELECT` where it had none, and policies on workspace tables that show it
only rows already past their period.

| Data | Retention (default) | Mechanism |
|---|---|---|
| Raw archives in object storage | Deleted 7 days after the analysis finishes (succeeded, failed or cancelled); archives rejected by the API are never stored | An `expire_archive` job per upload, scheduled when its analysis settles |
| File content blobs | While any snapshot in the workspace references them | Removed by `purge_project` once no remaining snapshot in the workspace uses them (Milestone 6), under a per-workspace advisory lock shared with blob writes; snapshot retention does the same |
| Snapshots | Latest 10 per project | Deleted after a newer analysis succeeds, with the contents only they used (`prune_snapshots`, Milestone 11); failed ones older than the oldest kept go too |
| Deleted projects and workspaces | Hidden immediately; a project's rows and archives are purged by a `purge_project` job right away, after its running jobs stop (well within 24 hours); workspace deletion arrives later | `purge_project` (Milestone 4), `purge_workspace` jobs |
| Sessions | Rows deleted 30 days after expiry or revocation | The worker, hourly (`codeatlas.worker.retention`) |
| Reset and verification tokens | Deleted 7 days after expiry or use | The worker, hourly (`codeatlas.worker.retention`) |
| Rate-limit buckets | Deleted after their window | The worker, hourly (`codeatlas.worker.retention`) |
| Failed sign-in counters | Deleted on a successful sign-in, password change or reset, or 30 days after the last failure; a locked address stays locked | Application, then the worker, hourly |
| Security events | 90 days | The worker, hourly (`codeatlas.worker.retention`) |
| Audit events | 365 days | Not implemented: needs a maintenance path outside the application roles (Milestone 13) |
| Invitations | 30 days after expiry | The worker, hourly |
| GitHub link states | 1 day after expiry | The worker, hourly |
| AI usage records | 90 days | The worker, hourly (`codeatlas.worker.retention`) |
| Email outbox | 30 days after sent or failed | The worker, hourly (`codeatlas.worker.retention`) |
| Backups | Per backup policy (Milestone 13) | Deleted data remains in backups until they expire; documented for users |

## 9. Migrations

- Alembic with a linear history (`apps/backend/src/codeatlas/db/migrations/`), driven from code by
  `codeatlas.db.migrate`; every migration is reviewed as SQL before it is applied.
- A committed migration is never edited: fixes go into a new migration. (`0001` was revised
  before its first commit; a local database built from an earlier draft has to be recreated.)
- Migrations run as `codeatlas_owner`; the application roles can't run DDL. The `migrate` service
  of the local stack runs `python -m codeatlas.db.setup` before the API and worker start: it
  creates or updates the roles, creates the database if it's missing (working from the
  `postgres` maintenance database), makes `codeatlas_owner` its owner and upgrades to head.
  Running it again changes nothing.
- Hand-written SQL (functions, policies, triggers, grants) lives in the migration next to the
  generated table definitions, and the downgrade removes it in dependency order; a test applies,
  rolls back and reapplies every migration on a throwaway database.
- Tenant-owned tables get their policy from a `tenant_isolation(table)` helper defined inside the
  migration that creates them (so an old migration never changes when a helper does), plus a
  `UNIQUE (organization_id, id)` and composite foreign keys declared on the models; the schema
  test in §3.4 fails for any table with an `organization_id` and no forced policy. Migration
  `0001` writes the policies of its three tables by hand.
- Production changes follow expand-and-contract so the previous release keeps working during a
  deployment; rollback strategy is documented in Milestone 13.

## 10. Data classification

| Class | Examples | Handling |
|---|---|---|
| Secret | Password hashes, token hashes, session and CSRF keys, SMTP credentials, AI provider key | Never in API responses or logs; keys only in environment or secret store |
| Customer confidential | Archives, file contents, symbol names, docstrings, analysis results, AI outputs | Workspace-scoped with RLS; retention limits; provider-side encryption at rest in production |
| Personal data | Email addresses, display names, IP addresses and user agents in security events | Minimal collection, retention limits, shown only to the user concerned |
| Internal | Job metadata, metrics, request IDs | Identifiers only |
