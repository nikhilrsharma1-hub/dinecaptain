# ADR 0002: Opaque server-side sessions instead of JWTs

**Status:** Accepted · 2026-12-03

## Context

ADR 0001 sketched short-lived access tokens with rotating refresh tokens. In practice every API request already
opens a database transaction to set the tenant context for row-level security, so a session lookup costs
nothing extra. JWTs would add key management and refresh rotation, and still need a server-side list to make
"sign out everywhere", password reset and staff deactivation take effect immediately.

## Decision

- A session is a random 256-bit token in an `HttpOnly`, `SameSite=Lax` cookie (`dc_session`, `Secure` in production).
  The database stores only its SHA-256 hash (`auth.sessions.token_hash`), so a database leak cannot be replayed.
- Sessions expire after 14 days, or after 3 days without use. Each one remembers the restaurant it is working in
  (`active_tenant_id`); the membership is re-checked on every request, so a deactivated person loses access at once.
- CSRF: synchronizer token. A second random token is issued in a readable cookie (`dc_csrf`) and its hash stored on the
  session; every write must echo it in `X-CSRF-Token`. Writes must also be `application/json`, which a cross-site
  HTML form cannot send.
- Password reset and invite tokens are single-use, stored hashed, and travel in the URL fragment (`#token=`) so they
  never reach server logs or `Referer` headers. A reset revokes every session; a password change revokes all others.
- Login errors are identical for unknown email and wrong password, and an unknown email still runs one Argon2
  verification so timing does not reveal accounts. Forgot-password always answers 202.
- Rate limits (per IP and per email) on sign-up, login, forgot, reset and invite acceptance. Phase 1 keeps them in
  process memory, which is correct for the single API process we deploy first; they move to Redis when the API scales out.

## Consequences

- Revocation is immediate and simple to test. No signing keys to rotate.
- Every request does one indexed lookup on `auth.sessions` (already inside the RLS transaction).
- Native mobile clients, if ever needed, can use the same opaque token as a bearer header.
