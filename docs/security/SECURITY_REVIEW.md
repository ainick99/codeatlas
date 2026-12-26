# Security and reliability review — Milestone 11

| | |
|---|---|
| **Date** | 2026-12-26 |
| **Reviewed** | The working tree at `e0f0b7e` plus Milestone 10 (uncommitted) |
| **Against** | [THREAT_MODEL.md](../architecture/THREAT_MODEL.md); OWASP ASVS 5.0.0 as an area checklist (§5) |
| **By** | Claude (the same assistant that wrote the code), not an independent auditor |

**This is not a clean bill of health.** It is a code review plus tests against a local copy. The risks in §4
remain, nothing was tested in production, and an independent review is advisable before real
customers upload private code.

## 1. Result

12 findings: 2 high, 3 medium, 7 low. All are fixed, with the evidence listed for
each (SR-12 in Milestone 12). No critical finding was made.

## 2. What was done

| Method | Scope | Result |
|---|---|---|
| Code reading | Sign-in, sessions, CSRF, roles, tenancy and RLS, invitations, uploads, worker, sandbox launcher, storage, GitHub, AI, logging, configuration, CI, web links and redirects | Findings below |
| Hostile values | 2,589 requests over the documented API operations (except sign-out, project deletion and password change): NUL, lone surrogates, huge numbers, bad cursors, malformed JSON | 17 server errors before; 0 after |
| Load abuse | 45 MiB anonymous JSON body; 20 to 40 stalled uploads | Service stalled before; unaffected after |
| Python dependencies | pip-audit 2.10.1 | No known vulnerabilities |
| JavaScript dependencies | `pnpm audit` | No known vulnerabilities |
| Secrets | gitleaks 8.30.1, files and all local Git history | None. One history match is the reviewed false positive in `.gitleaksignore`, under another commit ID on the local-only branch `backup/pre-email-rewrite` |
| Static checks | Ruff security rules, mypy strict, ESLint | Clean |

Not read line by line: the archive reader and parsers (covered by the adversarial corpus of
Milestones 4 and 5), the snapshot query and document generators.

## 3. Findings

### High

**SR-01 — Linking GitHub exposed repositories the user can't access.** *Fixed.*
GitHub lists an installation to anyone with access to *one* of its repositories
([documentation](https://docs.github.com/en/rest/apps/installations)). CodeAtlas then listed and imported
with the installation's own token, which reads *all* of them. A collaborator on one repository could
link the organization's installation to their own workspace and import its other private repositories.
Now the linking user's own repository list is recorded, and only those can be listed or connected
(migration `0008`). Several people linking adds up what each can access.
*Evidence:* `test_only_repositories_the_linking_user_can_access_are_offered`, against a fake GitHub.
*Note:* installations linked earlier offer nothing until they're linked again. Repositories already
connected stay connected; review them.

**SR-02 — One account could stall the whole API.** *Fixed.*
Two causes. An upload held a database connection while its body arrived, so 20 stalled uploads held
all 20. And every request took a second connection from the same pool for rate limits, so 20
simultaneous requests deadlocked for 10 seconds. Now uploads release their connection first, side
writes have their own pool, calls to GitHub from the API hold none, and the edge proxy times out slow clients.
*Evidence:* 40 stalled uploads now leave other requests at 0.1 s;
`test_receiving_an_upload_holds_no_database_connection`,
`test_simultaneous_requests_cant_deadlock_the_connection_pool`.

### Medium

**SR-03 — Anonymous requests could send 52 MiB of JSON.** *Fixed.* The framework reads and parses the
body before any check. JSON bodies are now limited to 1 MiB; uploads and webhooks keep their own limits.
*Evidence:* `test_large_json_bodies_are_refused_before_they_are_parsed`.

**SR-04 — The sign-in redirect could leave the site.** *Fixed.* Browsers drop tabs and line breaks in
URLs, so `next=/%09/evil.example` passed the check and led to `evil.example`. With Milestone 10 it could
also have carried an invitation token in the fragment. The target is now resolved as a browser would.
*Evidence:* `safeNext` cases in `lib.test.ts`.

**SR-05 — Promised deletions didn't happen.** *Fixed, except audit events (§4).* Sessions, tokens, security
events (with IP addresses), sent emails, AI usage records and analyses beyond the latest 10 were kept
forever. The worker now deletes them hourly, or after an analysis. Its database rights cover only rows
already past their period. Failed analyses never push out a usable one.
*Evidence:* `test_only_expired_rows_are_deleted`, `test_the_worker_cant_reach_rows_that_havent_expired`,
`test_old_analyses_are_deleted_but_never_for_a_failed_one`.

### Low

| ID | Finding | Status and evidence |
|---|---|---|
| SR-06 | NUL characters and broken Unicode caused server errors (searches, sign-in) | Fixed: `422`. `test_values_that_cant_be_stored_are_the_requests_fault`, `test_nul_characters_in_searches_are_refused` |
| SR-07 | No per-user limit on AI explanations, GitHub requests, analysis retries and new projects | Fixed: 30, 60, 20 and 60 an hour. `test_requests_that_start_work_are_limited_per_user` covers the shared helper through projects |
| SR-08 | Production accepted `forwarded_allow_ips=*` (anyone could choose the address per-IP limits use) and plain-HTTP GitHub URLs | Fixed: refused at startup. `test_config.py` |
| SR-09 | A hijacked parser could start processes that outlive the analysis | Fixed: no new processes; the group is always killed. `test_resource_limits_are_lowered_for_good` (`fork refused`) |
| SR-10 | Simultaneous requests creating a project or AI settings caused server errors | Fixed. `test_two_projects_racing_for_a_name_conflict_cleanly`; AI settings only through the repeated hostile-value run |
| SR-11 | A member removed while their upload was arriving could still complete it | Fixed: checked again. `test_access_lost_while_an_upload_arrives_refuses_it` |
| SR-12 | The threat model said the interface flags invisible and right-to-left characters in file names; it doesn't | Fixed on 2026-12-26: paths, and pull request titles and branches, show such characters as `[U+202E]`. `revealHidden` cases in `lib.test.ts`; component tests; E2E `web-security.spec.ts` checks every view it visits. Not covered: names in exported Markdown, symbol names and source text |

Also verified: the worker's memory and environment can't be read by the sandbox's user
(`test_other_processes_cant_read_the_workers_environment`), listed as untested in T-ANL-3.

## 4. Unresolved risks

| Risk | Severity | Plan |
|---|---|---|
| The sandbox shares the worker's container and network. A memory-corruption exploit in a C parser would run as the worker's user, could reach the network and, in development, read `.env` through the bind mount | Medium | Dedicated container without network or secrets in Milestone 13 (ADR-0010). Required before accepting code from strangers |
| Users can't delete their account, or owners a workspace, although PRD FR-ORG-2 promises the latter | Medium (privacy) | Needs the owner's decision; before launch |
| The GitHub integration and the AI layer have never run against the real services; how a real model reacts to injected text is unknown | Medium | Owner's test (R31, R32) |
| GitHub access is checked when linking: someone who later loses access on GitHub isn't noticed until an admin unlinks | Low | Document; consider re-checking periodically |
| Audit events have no 365-day purge (the application may not delete them, by design) | Low | Maintenance task with Milestone 13 |
| Files stored just before a failed transaction stay on disk without a row (R26) | Low | Sweep with the object storage work in Milestone 13 |
| `style-src 'unsafe-inline'` in the Content Security Policy (R29) | Low | Accepted: scripts are nonce-only, and Next.js and Cytoscape.js need it |
| Knowing someone's email is enough to delay their sign-ins | Low | Accepted ([ADR-0009](../architecture/decisions/0009-authentication-sessions-csrf.md)) |
| No multi-factor authentication | Low for now | After the MVP; reconsider before business customers |
| No general request limit per user; only expensive actions have one | Low | Milestone 12 |
| No HSTS, read-only file systems, backups or restore test: there is no production setup yet | Blocks launch | Milestone 13 |

## 5. ASVS 5.0.0 coverage

Areas were used as a checklist. Individual requirements were **not** verified one by one, so no level is claimed.

| Area | Reviewed | Open points |
|---|---|---|
| Encoding, validation, web frontend security | Yes | Inline styles |
| API and web services | Yes | General rate limit |
| File handling | Yes | Sandbox isolation |
| Authentication, sessions, tokens | Yes | No MFA |
| Authorization | Yes | — |
| Cryptography, secure communication | Partly: password hashing, tokens, webhook signatures | TLS is a deployment matter |
| Configuration, data protection, logging | Yes | Account deletion, audit purge |
| OAuth (GitHub linking) | Yes, against a fake GitHub | Real GitHub |
