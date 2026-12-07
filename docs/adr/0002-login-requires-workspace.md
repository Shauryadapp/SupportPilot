# ADR 0002: Login is scoped to a workspace

**Status:** Accepted

## Context
Users are global (one email, one password) but can belong to several tenants through
`memberships`, which stores the role per tenant. `memberships` is protected by
Row-Level Security (ADR 0001), so it returns no rows until a tenant is set for the
transaction. At login we do not yet know the tenant, which creates a chicken-and-egg
problem: we need the membership to issue a token, and we need the tenant to read it.

## Decision
`POST /api/v1/auth/login` takes **email, password and workspace slug**.

1. Look up the user and the tenant in the global tables (`users`, `tenants`), which
   are not under Row-Level Security.
2. Verify the password. If the email is unknown, verify against a dummy hash anyway
   so response time does not reveal whether the account exists.
3. Open a tenant-scoped session for the tenant found in step 1 and read the user's
   membership. No membership means the login fails.
4. Issue a JWT carrying the user id, tenant id and role for that workspace.

Every failure (wrong email, wrong password, unknown workspace, not a member) returns
the same `401` with the same message, so callers cannot probe which part was wrong.

## Consequences
**Pros:** keeps Row-Level Security strict (no bypass role or special-case policy),
matches how workspace products such as Slack behave, and each token is bound to
exactly one tenant.

**Cons:** users must know their workspace slug, and switching workspace means
signing in again (or a future token-exchange endpoint).

## Alternatives considered
- **A SECURITY DEFINER function that lists a user's memberships without tenant
  context:** convenient, but it is a deliberate hole in the isolation model.
- **Two-step login (authenticate, list workspaces, then exchange for a tenant
  token):** better UX for multi-workspace users, but more moving parts. A good
  later addition.
- **Resolving the tenant from a subdomain (`acme.example.com`):** the same idea as
  the slug and compatible with this design; it needs DNS setup.
