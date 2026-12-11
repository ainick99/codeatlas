# CodeAtlas Cloud Studio --- Claude Code Master Build Plan

> **Purpose:** Give Claude Code this file as the single source of truth
> for planning, building, testing, documenting, and preparing a
> portfolio-grade SaaS product.
>
> **Working rule:** Claude Code does the implementation work. The
> project owner makes product decisions, reviews important changes, and
> approves risky actions. Do not claim a feature works until it has been
> implemented and verified.

------------------------------------------------------------------------

## 0. Product vision

Build **CodeAtlas Cloud Studio**, a polished, multi-tenant SaaS platform
that turns an unfamiliar software repository into an explorable,
searchable, explainable map.

A developer connects or uploads a repository. CodeAtlas analyzes its
structure and produces: - an interactive architecture map of folders,
modules, symbols, and dependencies; - searchable symbol and
cross-reference indexes; - code metrics and complexity hotspots; -
understandable explanations of modules and execution paths; - generated
technical documentation; - change-impact reports for a proposed commit
or pull request; - team workspaces, projects, roles, and audit history.

The product should feel like a credible early-stage developer-tools
company, not a tutorial app.

### Product principles

1.  **Evidence before AI claims.** Structural facts must come from
    parsers, analyzers, Git metadata, or repository data. AI may explain
    evidence, but must not invent symbols, dependencies, test results,
    or metrics.
2.  **Safe by default.** Never execute repository code on the
    application server. Treat repositories, filenames, comments, README
    files, and model outputs as untrusted input. Avoid shell
    interpolation and path traversal.
3.  **Useful without an LLM key.** Core indexing, dependency analysis,
    metrics, search, and graph generation must work without a paid AI
    provider. AI explanations are an optional provider-backed feature.
4.  **Incremental, observable processing.** Long-running analysis runs
    in background jobs with status, progress, retry behavior, and useful
    error messages.
5.  **Tenant isolation.** Every organization-owned record and query must
    be scoped to the authenticated tenant. Add automated isolation
    tests.
6.  **Build in verified increments.** Small changes, automated tests,
    linting, type checks, migrations, and documented decisions. Do not
    generate the entire product in one giant code dump.

------------------------------------------------------------------------

## 1. Product scope

### 1.1 MVP --- must work end to end

-   Sign up, sign in, sign out, password reset flow, and user profile.
-   Organizations/workspaces and membership roles: owner, admin, member,
    viewer.
-   Create a project and add a repository through a ZIP upload. Keep the
    initial ingestion path simple and reliable.
-   Validate ZIP contents, enforce size/file-count limits, reject path
    traversal and dangerous archive entries, and never extract outside a
    dedicated temporary directory.
-   Background analysis job with queued/running/succeeded/failed states
    and progress.
-   Initial language support: Python and JavaScript/TypeScript. Design
    parser adapters so more languages can be added.
-   File tree, module list, symbol index, import/dependency graph, and
    searchable code symbols.
-   Metrics: file count, symbol count, dependency counts, and complexity
    indicators where supported. Label estimates and unsupported cases
    honestly.
-   Interactive graph with filtering, zoom, pan, selection, and a
    details panel.
-   Module and symbol detail pages with source locations and links back
    to files.
-   Repository overview dashboard.
-   Generated documentation based on indexed evidence. LLM generation
    must be optional and clearly labeled.
-   Project activity and analysis history.
-   Responsive, accessible UI with loading, empty, error, and success
    states.

### 1.2 Advanced product capabilities --- implement after MVP is stable

-   GitHub OAuth / App integration and repository synchronization, with
    least-privilege scopes.
-   Commit and pull-request change-impact analysis.
-   Compare analysis snapshots between revisions.
-   Team invitations and role management.
-   AI-assisted explanations using a provider abstraction; include a
    deterministic no-LLM fallback.
-   Usage quotas and a billing integration boundary. Implement a clearly
    marked mock billing mode first; never pretend real payments are
    being processed.
-   Audit events for important account, organization, and project
    actions.
-   Admin/operations view for job health and platform usage.
-   Export architecture reports as Markdown and JSON.
-   Production deployment pipeline, monitoring hooks, backups guidance,
    and operational runbooks.

### 1.3 Explicit non-goals for the first release

-   Running arbitrary user code, builds, tests, or scripts.
-   Claiming complete semantic understanding of every language.
-   Supporting every programming language at launch.
-   Real payment collection before the product, legal requirements, and
    provider setup are reviewed.
-   Storing GitHub tokens in plaintext.
-   Sending private repository contents to an AI provider without
    explicit user configuration and disclosure.

------------------------------------------------------------------------

## 2. Suggested technical direction

Choose a maintainable stack that Claude can verify against current
stable documentation. Do not blindly assume package versions or APIs.

Preferred default: - **Frontend:** Next.js with TypeScript, App Router,
a consistent component system, accessible UI primitives, and a graph
visualization library. - **Backend API:** Python FastAPI with Pydantic
validation and OpenAPI documentation. - **Analysis engine:** Python
packages/adapters for Python AST and JavaScript/TypeScript parsing. Use
established parsers; verify compatibility before choosing. -
**Database:** PostgreSQL with migrations. - **Queue/cache:** Redis plus
a background worker. - **Object storage:** S3-compatible interface;
local development may use a local storage adapter or MinIO. -
**Authentication:** secure session or token strategy with hashed
passwords, secure cookies where applicable, CSRF protections where
applicable, rate limits, and account recovery. - **Testing:** backend
unit/integration tests, frontend component tests, end-to-end browser
tests, and security-focused tests. - **Dev environment:** Docker Compose
for local dependencies; keep app processes runnable locally too. -
**CI:** GitHub Actions for formatting, linting, type checks, tests,
dependency/security checks, and build. - **Observability:** structured
logs, request IDs, job IDs, health/readiness endpoints, and error
reporting hooks.

Claude must compare options briefly, verify current stable versions from
official documentation when internet access is available, and record the
final choice in `docs/architecture/decisions/`. If a preferred
technology creates unnecessary complexity, propose a simpler alternative
before adopting it.

### Architecture boundaries

Use a monorepo unless there is a compelling reason not to:

``` text
codeatlas-cloud-studio/
  apps/
    web/                 # Next.js frontend
    api/                 # FastAPI application
    worker/              # background analysis worker
  packages/
    shared-types/        # shared API/schema types if practical
    ui/                  # reusable UI components if practical
  analysis/
    core/                # language-neutral analysis model
    adapters/
      python/
      javascript/
      typescript/
  infra/
    docker/
    compose/
    ci/
  docs/
    product/
    architecture/
      decisions/
    api/
    security/
    operations/
  scripts/
  tests/
  .github/workflows/
  .env.example
  README.md
  CONTRIBUTING.md
  SECURITY.md
  LICENSE
```

This is a target, not a mandate. Refine it after architecture analysis.
Avoid premature microservices.

------------------------------------------------------------------------

## 3. Engineering rules Claude must follow

1.  Start by inspecting the repository and existing files. Never
    overwrite or delete user work without asking.
2.  If the directory is empty, initialize the project cleanly. If it is
    not empty, explain what exists and adapt.
3.  Before implementation, produce a concise plan, architecture, risks,
    milestones, and acceptance criteria.
4.  Ask the owner only when a decision materially affects product
    direction, cost, security, data handling, or an irreversible action.
    Otherwise choose a sensible default and document it.
5.  Work in small, reviewable increments. After each increment, run the
    relevant formatter, linter, type checker, tests, and build.
6.  Never fabricate command output, test results, screenshots,
    deployments, integrations, or completion status.
7.  Do not suppress errors merely to make tests pass. Fix the underlying
    issue or explain the limitation.
8.  Do not hardcode secrets. Add placeholders to `.env.example`; ensure
    real `.env` files are ignored by Git.
9.  Validate all API inputs and all uploaded files. Apply authorization
    checks on the server, not just in the UI.
10. Use parameterized database queries/ORM protections. Prevent SQL
    injection, XSS, CSRF, SSRF, path traversal, insecure direct object
    references, and unsafe deserialization.
11. Do not run untrusted repository code. Parsing and static analysis
    only.
12. Add tests for tenant isolation, role permissions, upload validation,
    archive traversal, malformed source files, job retries, and access
    control.
13. Keep dependencies minimal. Explain why each major dependency is
    needed.
14. Keep documentation synchronized with behavior. Add architecture
    decision records for important choices.
15. Use clear commit-sized milestones. Do not commit, push, publish,
    deploy, incur paid usage, or modify external services unless the
    owner explicitly approves.
16. When context is running low, update `docs/BUILD_STATUS.md` with
    completed work, current state, failing checks, next steps, and
    important decisions so work can resume safely.
17. Never state "production ready" based only on a successful local
    build. Use a readiness checklist and identify remaining operational
    work.

------------------------------------------------------------------------

## 4. Required project documents

Create and maintain: - `README.md` --- product overview, screenshots
placeholders, features, stack, local setup, tests, environment
variables, limitations. - `docs/product/PRD.md` --- personas, problems,
user journeys, MVP, non-goals, acceptance criteria. -
`docs/architecture/SYSTEM_DESIGN.md` --- components, boundaries, data
flow, deployment topology. - `docs/architecture/DATA_MODEL.md` ---
entities, relationships, tenant scoping, indexes, retention. -
`docs/architecture/THREAT_MODEL.md` --- assets, trust boundaries,
threats, mitigations, residual risks. - `docs/architecture/decisions/`
--- concise ADRs for major decisions. - `docs/api/` --- API conventions
and generated API reference instructions. -
`docs/operations/LOCAL_DEVELOPMENT.md` --- exact local commands. -
`docs/operations/DEPLOYMENT.md` --- deployment procedure and rollback. -
`docs/operations/BACKUP_RESTORE.md` --- backup and restore procedure. -
`docs/BUILD_STATUS.md` --- current progress and next actions. -
`SECURITY.md` --- responsible disclosure and security expectations. -
`CONTRIBUTING.md` --- development workflow and quality gates. -
`.env.example` --- variable names and safe placeholder values only.

------------------------------------------------------------------------

# 5. The prompt sequence

**Important:** Give Claude Code the prompts below in order. The prompts
are also saved here so this file can be used as the build playbook.
Claude should not jump ahead while foundational work is failing.

## Prompt 0 --- Bootstrap and inspect

``` text
Read the complete CODEATLAS_BUILD_PLAN.md before doing anything else. Treat it as the product and engineering brief.

Inspect the current working directory, Git status, installed runtimes, and available tooling. Do not overwrite or delete existing work. If this file has a different name, locate the supplied build-plan file and read it.

First report:
1. What already exists.
2. Whether this is an existing project or an empty directory.
3. Runtime/tool versions and any blockers.
4. A proposed first milestone.

If the directory is empty, prepare to initialize the monorepo. Do not start implementing product features yet. Create a concise execution plan and ask only for decisions that truly require my input. Do not run destructive commands, publish, push, deploy, or incur paid services.
```

## Prompt 1 --- Product requirements and architecture

``` text
Using CODEATLAS_BUILD_PLAN.md as the source of truth, write the detailed PRD and system architecture.

Define personas, primary user journeys, MVP scope, non-goals, functional requirements, non-functional requirements, measurable acceptance criteria, trust boundaries, failure modes, and risks.

Compare the proposed stack with practical alternatives. Verify current stable versions and official setup guidance if web access is available. Do not invent compatibility claims. Choose a modular monolith / monorepo unless a stronger reason exists.

Produce:
- docs/product/PRD.md
- docs/architecture/SYSTEM_DESIGN.md
- docs/architecture/DATA_MODEL.md
- docs/architecture/THREAT_MODEL.md
- initial ADRs in docs/architecture/decisions/

Include Mermaid diagrams for system context, container/component architecture, repository analysis flow, and tenant-aware data relationships. Review the plan for scope creep and security problems. Stop and summarize the decisions before coding.
```

## Prompt 2 --- Repository foundation and developer experience

``` text
Implement the approved repository foundation only.

Set up the monorepo, frontend, API, worker, analysis package, formatting, linting, type checking, test frameworks, environment configuration, Docker Compose, health endpoints, and CI workflow.

Create .env.example with placeholders only. Ensure secrets and local data are ignored by Git. Add a useful README and exact local-development instructions.

Run all available checks. Fix failures. Do not add fake feature screens or pretend integrations exist. Record commands and actual results in docs/BUILD_STATUS.md. Stop with a concise report.
```

## Prompt 3 --- Database, identity, and tenant isolation

``` text
Implement the database schema, migrations, authentication, organizations, memberships, roles, and authorization boundaries.

Use secure password hashing and safe session handling. Enforce tenant ownership on the server for every organization/project resource. Add rate limiting and account recovery foundations where appropriate.

Write tests proving:
- users cannot access another tenant's records by changing IDs;
- role permissions are enforced server-side;
- unauthenticated requests are rejected;
- invalid or expired sessions are rejected;
- sensitive fields are never returned accidentally.

Do not build the full dashboard yet. Run migrations and all relevant tests. Document the data model and security choices. Report any security-sensitive decision that needs my approval.
```

## Prompt 4 --- Project and repository ingestion

``` text
Implement workspace project creation and secure ZIP repository ingestion.

Requirements:
- enforce upload size, file count, and allowed file policies;
- defend against path traversal, absolute paths, symlinks, decompression bombs, malformed archives, and archive resource exhaustion;
- extract only into isolated temporary storage with safe cleanup;
- store project metadata and ingestion status;
- never execute uploaded code, package scripts, build commands, or repository hooks;
- create a background analysis job and expose truthful progress/status;
- handle retries and duplicate submissions safely.

Add adversarial tests for malicious ZIP files and tenant isolation. Document limits and failure states. Do not connect GitHub yet.
```

## Prompt 5 --- Static analysis engine

``` text
Build the language-neutral analysis model and parser-adapter architecture.

Implement Python first, then JavaScript/TypeScript if the first adapter is stable. Extract files, modules, imports, symbols, definitions, references where supported, source locations, and parse errors. Calculate only metrics that can be supported by the parser and clearly identify approximations.

Do not execute repository code. Handle large files, invalid encodings, syntax errors, generated/vendor folders, and unsupported languages safely. Make analysis deterministic and versioned.

Add representative fixtures and tests, including malformed source and edge cases. Document parser limitations. Do not invent dependencies or symbol relationships.
```

## Prompt 6 --- Search, graph model, and impact analysis foundations

``` text
Implement the persistence and query layer for analysis snapshots, files, symbols, imports, dependencies, metrics, and parser diagnostics.

Build APIs for repository tree, symbol search, symbol detail, module detail, dependency graph, and analysis summary. Add pagination, filtering, authorization, and tenant scoping.

Define a versioned graph response schema. Add a first-pass change-impact algorithm based on verified dependency relationships. Mark uncertain or incomplete relationships explicitly. Add tests for graph correctness, query isolation, and large-result pagination.
```

## Prompt 7 --- Frontend product experience

``` text
Build the frontend as a polished developer-tools SaaS product, not a generic admin template.

Implement:
- landing page and product navigation;
- authentication screens;
- workspace switcher;
- project list and project creation;
- ZIP upload with clear validation and progress;
- project overview dashboard;
- repository file tree;
- symbol search and detail;
- interactive dependency/architecture graph;
- metrics and analysis history;
- useful empty, loading, error, and permission states.

Use accessible components, keyboard navigation, responsive layouts, consistent typography, and restrained visual design. Connect screens to real APIs. Do not fill the interface with fabricated metrics or fake data outside clearly marked development fixtures.

Add component tests and end-to-end tests for the primary user journey. Run frontend checks and fix failures.
```

## Prompt 8 --- Documentation generation and optional AI layer

``` text
Implement evidence-grounded documentation generation.

First create deterministic documentation from indexed facts: project summary, module inventory, dependency overview, symbols, and known limitations.

Then add an optional LLM provider interface with:
- provider-independent request/response contracts;
- explicit configuration and disabled state when no key exists;
- timeouts, retries with limits, token/cost safeguards, and logging that avoids leaking source code;
- clear user disclosure before private code is sent to an external provider;
- prompts that require citations to indexed file paths and symbol locations;
- validation that rejects unsupported claims or missing evidence where feasible.

The product must remain useful with no AI key configured. Never hardcode a provider key. Add tests using a mock provider and a no-provider mode. Document privacy implications and configuration.
```

## Prompt 9 --- GitHub integration

``` text
Design and implement GitHub integration only after the ZIP-based product is stable.

Use the least-privilege OAuth or GitHub App approach appropriate to the feature. Verify current official GitHub documentation and required permissions. Protect tokens at rest, support revocation, validate webhook signatures, prevent replay, and avoid logging credentials.

Implement repository connection, sync status, safe clone/fetch strategy, commit snapshot creation, and pull-request metadata/change-impact workflow. Do not execute repository workflows or code. Add tests for authorization, token handling, webhook validation, tenant isolation, and sync failures.

If secrets or external app registration are required, stop and give me exact setup instructions. Do not ask me to paste secrets into chat or commit them.
```

## Prompt 10 --- Team collaboration, quotas, and mock billing

``` text
Implement team invitations, membership management, role changes, audit events, usage accounting, and plan limits.

Create a billing-provider abstraction and a clearly labeled mock billing mode for portfolio demonstrations. Do not collect real payments or imply that a payment succeeded. Design webhook handling defensively for a future real provider, but leave real billing disabled until explicitly approved and configured.

Test invitation expiry, role permissions, quota enforcement, duplicate events, audit coverage, and tenant isolation. Document which billing behavior is simulated.
```

## Prompt 11 --- Security and reliability hardening

``` text
Perform a security and reliability review against docs/architecture/THREAT_MODEL.md.

Inspect authentication, authorization, tenant boundaries, uploads, archive extraction, path handling, database access, API validation, XSS/CSRF/SSRF risks, secrets, logs, background jobs, dependencies, rate limits, and AI-provider data handling.

Add or improve tests. Run dependency and static security checks available in this environment. Review error handling, timeouts, retries, resource limits, cleanup, and backup assumptions.

Do not claim a clean security audit merely because automated tools pass. Produce docs/security/SECURITY_REVIEW.md with findings, severity, evidence, fixes, and unresolved risks. Fix critical/high findings before proceeding.
```

## Prompt 12 --- Quality, accessibility, and performance

``` text
Run a full quality pass.

Check:
- formatting, lint, type checks, unit/integration/e2e tests;
- production builds;
- accessibility and keyboard navigation;
- responsive behavior;
- query performance and database indexes;
- large repository handling and job resource limits;
- frontend loading and error states;
- API pagination and rate limiting;
- observability and useful logs.

Use realistic test fixtures. Do not invent benchmark numbers. If performance tests cannot run here, provide reproducible instructions and mark them not run. Fix issues and record before/after evidence.
```

## Prompt 13 --- Deployment and CI/CD

``` text
Prepare deployment without publishing anything yet.

Create production-oriented container definitions where appropriate, environment-variable documentation, CI checks, health/readiness probes, migration procedure, deployment instructions, rollback plan, backup/restore guidance, and monitoring hooks.

Review CORS, cookies, TLS assumptions, secrets, storage permissions, database access, and worker scaling. Keep development and production settings separate.

Identify suitable low-cost hosting options, but verify current pricing/limits from official sources if researching them. Do not create accounts, purchase services, expose the local machine, or deploy without my explicit approval. Test the production build locally and report actual results.
```

## Prompt 14 --- Portfolio polish and release candidate

``` text
Prepare CodeAtlas Cloud Studio as a portfolio-quality release candidate.

Complete:
- polished landing page with accurate claims;
- product screenshots captured from the actual running app, if available;
- architecture and data-flow diagrams;
- setup guide and demo dataset clearly labeled as demo data;
- API documentation;
- feature matrix distinguishing implemented, partial, and planned features;
- known limitations and security notes;
- demo walkthrough;
- sample project analysis that can be reproduced;
- contribution guide and license review.

Run the full test/build suite. Inspect the Git diff for accidental secrets, generated junk, unrelated changes, and misleading claims. Do not publish or push without approval.

Create docs/RELEASE_CHECKLIST.md and update README.md and docs/BUILD_STATUS.md. Give me a final honest assessment of what works, what remains, and what evidence supports each claim.
```

## Prompt 15 --- Independent engineering review

``` text
Act as a skeptical senior engineer reviewing this project for a technical hiring panel.

Do not merely praise it. Inspect the implementation and identify:
- weak architecture or unnecessary complexity;
- security and tenant-isolation weaknesses;
- missing tests and unverified claims;
- poor abstractions or duplicated logic;
- UX problems;
- performance bottlenecks;
- incomplete features disguised as complete;
- operational risks and deployment gaps.

Rank findings by severity and impact. Fix issues that can be safely fixed, add regression tests, and document anything that remains. Then produce docs/PORTFOLIO_REVIEW.md with evidence, trade-offs, and a prioritized next-iteration plan.
```

------------------------------------------------------------------------

# 6. Useful Claude Code commands

Run these from the project root in PowerShell. Check the installed
Claude Code version's help if a command or flag differs.

``` powershell
# Start Claude Code in the project directory
claude

# Start with the project instructions loaded
claude
```

Inside Claude Code, use:

``` text
/init
```

Then give Claude this instruction:

``` text
Read CODEATLAS_BUILD_PLAN.md completely. Follow Prompt 0 first. Treat the prompt sequence as gated milestones. Do not execute every prompt at once. After each milestone, run checks, update docs/BUILD_STATUS.md, summarize evidence and wait for my approval before the next milestone.
```

Useful commands inside Claude Code (availability can vary by version): -
`/help` --- show available commands. - `/status` --- inspect
session/account/context status if supported. - `/clear` --- start a
fresh context when appropriate; first save progress to
`docs/BUILD_STATUS.md`. - `/compact` --- compact context when supported;
verify that key decisions and next steps remain available. - `/cost` ---
inspect session cost/usage if supported by the installed version. -
`/init` --- create or refresh project-level Claude instructions.

Do not assume these commands expose weekly subscription usage. Check the
current Claude account usage page for the authoritative weekly limit.

------------------------------------------------------------------------

# 7. Recommended operating procedure

1.  Create a new folder named `CodeAtlasCloudStudio`.
2.  Save this file in that folder as `CODEATLAS_BUILD_PLAN.md`.
3.  Open PowerShell in that folder.
4.  Start Claude Code with `claude`.
5.  Run `/init` if appropriate, then give it the Prompt 0 instruction
    from Section 6.
6.  Review the plan and approve the stack and architecture before
    implementation.
7.  Give one numbered prompt at a time. Do not paste all prompts as one
    request.
8.  At the end of each milestone, require Claude to show:
    -   files created/changed;
    -   commands actually run;
    -   test/build results;
    -   known issues and security implications;
    -   next milestone and decisions needed.
9.  Ask Claude to update `docs/BUILD_STATUS.md` before ending a long
    session.
10. Commit locally at sensible milestones if you are comfortable with
    Git. Review the diff first. Do not push publicly until secrets,
    licenses, and personal data have been checked.

### PowerShell starter commands

``` powershell
New-Item -ItemType Directory -Force CodeAtlasCloudStudio
Set-Location CodeAtlasCloudStudio
# Save CODEATLAS_BUILD_PLAN.md in this directory, then:
claude
```

If you already created the folder, do not create a nested duplicate.
Open PowerShell in the existing project folder instead.

------------------------------------------------------------------------

# 8. Definition of done

The project is a credible portfolio release candidate only when:

-   a new user can sign up and create a workspace;
-   a user can create a project and upload a safe ZIP repository;
-   the background job processes supported Python and
    JavaScript/TypeScript examples;
-   the UI shows real files, symbols, dependencies, metrics, and
    analysis status;
-   graph and search results correspond to parser/index data;
-   generated documentation distinguishes facts from AI explanations;
-   tenant and role isolation tests pass;
-   malicious archive tests pass;
-   the product works without an LLM key;
-   setup instructions work on a clean machine;
-   CI runs the agreed quality gates;
-   known limitations and deployment risks are documented;
-   no secrets or private repository contents are accidentally
    committed.

**Final instruction to Claude:** Be ambitious about product quality and
conservative about claims. Build a real, testable system in stages. If
something cannot be verified, say so and provide the next concrete step.
