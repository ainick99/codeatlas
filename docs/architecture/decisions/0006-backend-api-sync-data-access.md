# ADR-0006: Backend API with synchronous data access

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The plan prefers Python FastAPI with Pydantic validation and OpenAPI documentation. The API is
mostly database-bound CRUD and queries; long work runs in the worker. Development happens on
Windows, production on Linux. Every database transaction must set the row-level security context
([ADR-0008](0008-tenant-isolation-rls.md)).

## Options considered

1. **FastAPI with async SQLAlchemy and asyncpg.** Fully async; a second driver to learn; async
   sessions complicate the worker, which is naturally synchronous.
2. **FastAPI with async SQLAlchemy and psycopg 3 in async mode.** psycopg's documentation states:
   "On Windows, Psycopg is not compatible with the default ProactorEventLoop. Please use a different
   loop, for instance the SelectorEventLoop." Workable, but every entry point on Windows needs loop
   configuration.
3. **FastAPI with synchronous endpoints, SQLAlchemy 2 (sync) and psycopg 3** (chosen). FastAPI runs
   plain `def` endpoints in a thread pool.
4. **Django with Django REST Framework:** batteries included (admin, auth), but heavier, less
   explicit about typing, and not the plan's preference.
5. **Litestar:** comparable to FastAPI; smaller ecosystem.

## Decision

- FastAPI with Pydantic 2 models for every request and response; OpenAPI generated from them.
- Database-bound endpoints are synchronous `def` functions; SQLAlchemy 2.1 (ORM where it helps,
  Core for bulk and reporting queries) over psycopg 3 binary wheels; one transaction per request
  through a unit-of-work dependency that also sets the RLS context.
- Async endpoints are allowed only where no database session is held across awaits (for example
  streaming an upload to disk).
- Alembic manages migrations; Uvicorn serves the app (production process model decided in M13).
- The worker reuses the same services and transactions.

## Consequences

- Identical code paths on Windows and Linux, no event-loop configuration.
- Concurrency per process is bounded by the thread pool and database pool; scale with more
  processes. Long-running work never runs in a request.
- Bulk loading uses psycopg's `COPY` support directly through SQLAlchemy's connection.

## Verification

- psycopg 3 asynchronous operations page, read 2026-12-11.
- PyPI, 2026-12-10: fastapi 0.166.0 (requires Python ≥ 3.11), pydantic 2.14.4,
  pydantic-settings 2.16.4, sqlalchemy 2.1.10, alembic 1.20.1, psycopg 3.3.10 and psycopg-binary
  3.3.10 (wheels for Windows x64 and Linux x86_64 on Python 3.14), uvicorn 0.56.0,
  python-multipart 0.0.34.
