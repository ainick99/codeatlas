# ADR-0007: PostgreSQL for data, jobs, rate limits and search (no Redis in the MVP)

- **Status:** Accepted — approved by the owner on 2026-12-11. **Deviates from the plan's preferred
  default** ("Redis plus a background worker").
- **Date:** 2026-12-11

## Context

The MVP needs: a relational system of record; background jobs with visible status, progress,
retries and crash recovery; rate limiting for authentication endpoints; and fuzzy symbol search.
The plan suggests Redis plus a worker but also says: "If a preferred technology creates unnecessary
complexity, propose a simpler alternative before adopting it." Development happens on Windows.

## Options considered

| Option | Strengths | Weaknesses |
|---|---|---|
| Redis + Celery | Mature, feature-rich | Celery's FAQ: Windows "no longer supported" since 4.x; a second store holding job state that must agree with PostgreSQL |
| Redis + RQ, Dramatiq or Huey | Simpler than Celery | Still a second store and dual writes; RQ's PyPI classifiers list macOS, POSIX and Unix only |
| Procrastinate (PostgreSQL-based) | PostgreSQL 13+, sync and async APIs, documentation includes a page on running on Windows | Async-first worker; its own schema and migrations next to Alembic; progress and status still need our own tables |
| **Custom PostgreSQL queue** (chosen) | Transactional enqueue with the data that caused the job; status and progress in the tables the UI reads; Windows-native; no extra service | We own its correctness |

For search: PostgreSQL `pg_trgm` trigram indexes versus a separate engine (Elasticsearch,
OpenSearch, Meilisearch). Symbol and path search over at most a few hundred thousand rows per
snapshot fits trigram indexes; a separate engine adds operations and synchronization work.

For the database version: PostgreSQL 18 (current minor 18.7, released 2025-09-25, supported until
2030-11-14) versus 19 (first release 2026-11-19).

## Decision

- **PostgreSQL 18** is the only stateful service besides object storage. It holds domain data, the
  job queue, authentication rate-limit counters and the search indexes.
- **Job queue:** a `jobs` table claimed with `FOR UPDATE SKIP LOCKED`, leases with heartbeats, a
  reaper for expired leases, exponential backoff with jitter, maximum attempts, idempotency keys,
  cancellation flags and per-workspace concurrency limits (design in
  [SYSTEM_DESIGN §7](../SYSTEM_DESIGN.md#7-background-jobs)). The module exposes a small interface
  so it could later be replaced by Procrastinate or a broker without touching job handlers.
- **Rate limiting:** atomic upserts on `rate_limit_buckets` for sign-in, sign-up, reset and other
  email-triggering endpoints. General read endpoints rely on per-process limits and quotas.
- **Search:** `pg_trgm` GIN indexes on symbol names, qualified names and file paths.
- **Redis or Valkey** is not part of the MVP. It may be added behind the rate-limiter or cache
  interfaces if measurements in Milestone 12 show a need.
- PostgreSQL 19 is reconsidered in Milestone 13, once managed providers offer it and it has had
  minor releases.

## Consequences

- An accepted upload and its job commit together: no lost or orphaned jobs.
- One stateful service to run, back up and restore; cheaper hosting.
- Queue correctness is our responsibility: concurrent claims, lease expiry, retries, idempotency
  and cancellation each get dedicated tests in Milestone 4.
- Idle workers poll every two seconds (one cheap query each); `LISTEN/NOTIFY` can reduce latency
  later.
- Progress updates reach the browser by polling, not push.

## Verification

- Celery FAQ ("Does Celery support Windows?"), read 2026-12-11.
- PyPI, 2026-12-10: rq 3.1.0 classifiers; procrastinate 3.12.0; celery 5.7.0; dramatiq 2.2.1;
  huey 3.5.4.
- Procrastinate documentation home page, read 2026-12-11.
- PostgreSQL versioning policy page, read 2026-12-11 (supported: 19, 18, 17, 16, 15).
- Docker Hub, 2026-12-10: `postgres:18.7` and `postgres:19.0` tags exist.
