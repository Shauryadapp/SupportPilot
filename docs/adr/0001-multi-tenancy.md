# ADR 0001: Multi-tenancy strategy

**Status:** Accepted

## Context
SupportPilot serves many companies (tenants) from one platform. Each tenant's
tickets, API keys and members must stay strictly isolated from every other tenant.
A cross-tenant data leak would be a critical security incident.

## Decision
Use **one shared database and one shared schema**. Every tenant-owned table
(`memberships`, `api_keys`, `tickets`, and later documents, conversations, etc.)
carries a `tenant_id` column. Isolation is enforced in two layers:

1. **Application layer:** queries always run inside a tenant-scoped session.
2. **Database layer:** PostgreSQL Row-Level Security (RLS) policies compare
   `tenant_id` with `app.tenant_id`, a setting that is set per transaction
   (`set_config(..., true)`, equivalent to `SET LOCAL`). If the setting is missing,
   no rows are visible.

The application connects as a non-owner, non-superuser role (`app_user`), because
superusers and `BYPASSRLS` roles ignore policies. Migrations run as a separate
privileged role.

`users` and `tenants` are global tables. A user can belong to several tenants
through `memberships`, which stores the role per tenant.

## Consequences
**Pros:** cheap to operate, simple migrations (one schema), scales to many small
tenants, and a forgotten filter cannot leak data.

**Cons:** every request must set the tenant context correctly, noisy-neighbour
risk on a shared database, and per-tenant backup/restore is harder.

## Alternatives considered
- **Database per tenant:** strongest isolation, but operationally expensive and
  hard to migrate at scale.
- **Schema per tenant:** good isolation, but migrations must run once per schema
  and connection handling gets complicated.

## Verification
`tests/test_tenant_isolation.py` proves that tenants cannot read or write each
other's rows and that a missing tenant context returns nothing.
