"""PostgreSQL roles (ADR-0008, DATA_MODEL §3).

- ``codeatlas_owner`` owns the schema and runs migrations.
- ``codeatlas_app`` is used by the API; ``codeatlas_worker`` by the worker. Neither owns tables
  nor has BYPASSRLS, so row-level security always applies to them.

Policies and grants refer to these names, so they are fixed.
"""

OWNER_ROLE = "codeatlas_owner"
APP_ROLE = "codeatlas_app"
WORKER_ROLE = "codeatlas_worker"
APPLICATION_ROLES = (APP_ROLE, WORKER_ROLE)
ALL_ROLES = (OWNER_ROLE, *APPLICATION_ROLES)
