# Pre-launch security review — Classroom Assistant API

*An honest, self-conducted security review of an MCP server + REST API before it was opened to real classrooms.*

> **What this is.** A security review I ran on my own project as its developer — not an independent third-party penetration test. It documents what I checked, what I found, and what I fixed. I've written it the way I'd want a reviewer to write it: specific about method, honest about limits.

## The system under review

[Classroom Assistant API](https://github.com/HaikuKiko/classroom-assistant-api) is an **MCP server and FastAPI web API** that lets AI assistants (ChatGPT, Claude) work inside a teacher's own account — making grammar quizzes, GPS language tours, and saving marked student writing.

Security-relevant design:

- **Supabase (Postgres + Auth)** with per-user data access enforced by **Postgres Row-Level Security (RLS)**.
- **OAuth 2.1** sign-in; every call acts *as that teacher* using their own token. The service holds no master key.
- **Role-based access**: admins, teachers and guest teachers may use the tools; students and switched-off accounts may not.

Stack: Python 3.13, FastAPI, the MCP Python SDK, Pydantic, Supabase, Render.

## Why I ran it

Before these tools touch real student data in live classes, I wanted to stress-test the part most likely to cause real harm if it's wrong: **authorization** — can one teacher ever reach another teacher's data? — along with authentication, database privileges, input handling, and rate limiting.

## Scope & method

Everything below was done **non-destructively** (no data deleted, no real user data read, nothing hammered):

1. **Application code review** — the REST routes, the MCP tools, and the shared data-access and validation layer.
2. **Authorization review** — every table's RLS status, and the policy definitions behind each product area (quizzes, tours, writing, classes).
3. **Database privilege audit** — which database functions are callable by *anonymous* vs *signed-in* users, and the body of each sensitive one.
4. **Automated linting** — the database provider's built-in security advisor.
5. **Input-validation and rate-limit review** — the typed request schemas and the layered limits.

**Out of scope for this pass:** live-traffic/denial-of-service testing, dependency CVE scanning, and runtime probing of the deployed service (security headers, CORS). Those are sensible next steps.

## What held up well

- **Tenant isolation is enforced in the database, not just the app.** RLS is enabled on *every* table, with ownership tied to the signed-in user's id. The application code deliberately carries no ad-hoc ownership checks — it relies on the database as the single source of truth, and the database backs that up.
- **Privileged operations are guarded server-side.** Role changes and organization management check for an admin caller inside the database function itself, so a signed-in non-admin cannot escalate.
- **Input is validated before anything is stored** — lengths, numeric ranges, enumerations and cross-field rules, with clear, fixable error messages rather than stack traces.
- **Rate limiting is layered** — per IP address, per user, and per-role daily write caps.

## Findings

| Area | Finding | Severity | Status |
| --- | --- | --- | --- |
| Database privileges | A maintenance function was callable unauthenticated and could delete stored data | High | **Fixed** |
| Database privileges | A helper function exposed an aggregate count to unauthenticated callers | Low | **Fixed** |
| Authorization (RLS) | A policy could over-expose certain columns to a user class during a live session | Medium | **Scheduled** |
| Authentication | Auth validation is cached briefly, so revocation has a short lag | Low | Accepted / monitoring |
| Account security | Breached-password protection was disabled | Low | Recommended |
| Input handling | Object identifiers aren't type-constrained as UUIDs at the API boundary | Low | Recommended |

### Resolved

**Unauthenticated maintenance function (High).** A database function intended to be run only by a scheduled cleanup job had been granted execute permission to anonymous callers, and it could delete stored writing data. I found it through the database security linter and confirmed it by reading the function's definition and its grants — I did not trigger it. It was a privilege-grant mistake, not a logic flaw. Fixed by restricting execution to the backend service role:

```sql
revoke execute on function <cleanup_function>(integer) from public, anon, authenticated;
grant  execute on function <cleanup_function>(integer) to service_role;
```

(I also recommend an internal admin guard inside the function as defence in depth.)

**Over-exposed count function (Low).** A helper that returned an aggregate count was callable without signing in. Fixed by gating it to admins — it now returns zero to everyone else — matching a pattern already used for a sibling function, so the admin dashboard keeps working with no permission errors.

### Scheduled

**Row-level-security column exposure (Medium).** I identified an RLS policy that, during a live activity, could expose certain columns to a class of users beyond what's intended. A correct fix spans **both** the database and the client, so it's scheduled as a coordinated change rather than a hot-patch that would risk breaking a live feature. I'm withholding the specifics here while the fix is pending.

### Recommended hardening (low risk)

- Shorten or re-validate the brief cache window on auth checks so token/role revocation takes effect faster.
- Enable breached-password protection in the auth provider (one setting).
- Constrain object identifiers to a UUID type at the API boundary — defence in depth; the database already bounds access regardless.

## Honest limitations

- **This is a developer self-review, not an independent audit.** A fresh pair of eyes would likely find more; that's the nature of reviewing your own work.
- **No runtime probing.** I read code and database configuration directly, which is thorough for *authorization* logic but is not a substitute for testing the deployed service under real traffic.
- A shared internal toolkit (auth, data-access, rate-limiting) was reviewed through its contract and tests rather than line-by-line here.

## Takeaway

For a multi-tenant teacher tool, the failure that matters most is one teacher seeing another's data. That path was closed **by design** — enforced in the database and confirmed in its policies — which is the result I most wanted to verify. The single most serious issue I found, an unauthenticated function that could delete data, was a permission-grant slip rather than a design flaw, and it's now fixed. The remaining items are hardening and one scheduled policy change.

---

*Reviewed by Gregory Ball · December 2026. Method: code review, RLS policy review, database security linting, and a function-privilege audit, all non-destructive.*
