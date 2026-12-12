# ADR 0003: Verify membership and role in the database on every request

**Status:** Accepted

## Context
Access tokens are signed JWTs that carry the user id, tenant id and role, and they
stay valid for 30 minutes. If endpoints trusted the token alone, a member who is
removed or demoted would keep their old access until the token expired, and a role
claim could be stale.

## Decision
Protected endpoints use the `ActiveMember` dependency. After the token signature is
verified, it reads the user's membership inside the tenant-scoped session
(Row-Level Security applies) and uses **the role stored in the database**, not the
role inside the token. No membership means `401`. Role gates (`require_roles`) are
built on top of it, so they also use the stored role.

## Consequences
**Pros:** removing or demoting a member takes effect on their next request, and a
forged or outdated role claim has no effect. This is covered by tests
(`test_removed_member_loses_access_immediately`,
`test_role_comes_from_the_database_not_the_token`).

**Cons:** one extra indexed lookup per request. At this scale that is negligible, and
it can be cached briefly in Redis later if profiling ever shows it matters.

## Alternatives considered
- **Trust the token until it expires:** fastest, but removal is delayed by up to the
  token lifetime.
- **Very short-lived tokens with refresh tokens:** reduces the window but does not
  close it, and adds complexity. It can be combined with this decision later.
- **A token denylist:** needs shared state and bookkeeping, and is more machinery than
  a single membership lookup.
