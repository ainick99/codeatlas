# ADR-0008: Layered tenant isolation with row-level security

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The plan's fifth principle: every organization-owned record and query must be scoped to the
authenticated tenant, with automated isolation tests. The product stores customers' source code,
so a single missing `WHERE organization_id = …` would be a serious incident.

## Options considered

1. **Application-level scoping only:** simplest; one forgotten filter leaks data.
2. **Application scoping plus PostgreSQL row-level security (RLS) as defense in depth** (chosen).
3. **Schema per tenant:** strong separation; migrations multiply with tenants; connection routing
   per schema.
4. **Database per tenant:** strongest separation; heavy operations and cost for a small SaaS.

## Decision

Five layers, each sufficient to stop the common mistakes of the others:

1. **Routing:** workspace ID in every workspace-scoped URL (`/api/v1/orgs/{org}/...`).
2. **Authorization:** a dependency loads the caller's membership and role from the database on
   every request; non-members get 404, insufficient roles 403; permissions are checked against an
   explicit role-to-permission table, deny by default.
3. **Repositories:** data access functions require a workspace context and always filter by
   `organization_id`; no unscoped "get by ID" exists for tenant tables.
4. **Schema:** `organization_id NOT NULL` on every tenant-owned table; composite foreign keys
   `(organization_id, parent_id) → parent (organization_id, id)` so rows can't reference another
   workspace's parents.
5. **RLS:** enabled and forced on every tenant-owned table; policies compare `organization_id` with
   the transaction-local `app.org_id` setting (set with `set_config(..., true)`); application roles
   are not table owners and lack `BYPASSRLS`; with no context set, nothing is visible (fail closed).
   The worker role has an extra policy on `jobs` only, to claim work across workspaces.

Object storage keys are prefixed with the workspace ID and built only from server-side IDs.

## Consequences

- Isolation survives a forgotten filter, a wrong join or a bug in a new endpoint.
- Every migration that adds a tenant table must add its policy; a helper and a schema test make
  that automatic and checked.
- Tests must connect as the application role (not a superuser) or RLS is silently bypassed; the
  test setup enforces this.
- RLS adds predicates to queries; indexes include `organization_id` where plans need it.
  Performance is measured in Milestones 6 and 12.
- Policy details (memberships across workspaces, organization visibility, worker claims) are
  sketched in [DATA_MODEL §3](../DATA_MODEL.md#3-tenant-scoping) and finalized with tests in
  Milestone 3.
