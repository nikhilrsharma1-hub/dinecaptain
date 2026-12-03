# Security review (phase 6, 2026-12-03)

A review of the application and the production setup before first deployment. It is a self-review by the team that
wrote the code, with automated checks. It is not an independent penetration test; arrange one before handling real
payments.

## Fixed in this phase

| Finding | Risk | Fix |
| --- | --- | --- |
| Known vulnerabilities in pinned packages: `starlette`, `cryptography`, `aiosmtplib` (API), `react-router` (web), `vitest`/`postcss` (build tools) | High (several rated high by their advisories) | Upgraded to patched versions. `pip-audit` and `pnpm audit` now report none. A weekly CI job repeats the audit. |
| Production could start with unsafe settings (non-secure cookies, an http address, the test gateway's default signing secret) | High | The API refuses to start outside development unless cookies are secure, the public address is https, the camera key is real, and the gateway secret is not the default. |
| The payment webhook stayed reachable with online payments switched off, where its signing secret may be empty | Medium | Webhook and test pay pages return 404 unless online payments are on. |
| A pending custom-domain request reserved the hostname, so anyone could block a restaurant from connecting its own domain | Medium | Only a hostname proven through DNS is exclusive. Pending requests reserve nothing. |
| HTTPS certificates on demand could be requested for any hostname pointed at the server | Medium | The web server asks the API first; only live restaurant addresses are approved. The ask endpoint is not reachable from outside. |
| Restaurant lookup by hostname had no rate limit (could be used to list restaurants) | Low | 60 lookups a minute per address. |
| Rate limiter memory grew with every new caller address | Low | Old entries are dropped once the table is large. |
| No content security policy; no request size limit | Low | CSP that allows only the app's own scripts, HSTS in production, 2 MB body limit at the web server. Browser tests now run under the same CSP. |

## Checked and found sound

- **Tenant isolation.** Every tenant table has forced row-level security; the API's database role cannot bypass it. Covered by isolation tests per phase, and re-checked on restored backups by the restore drill.
- **Sessions.** Opaque random tokens stored hashed, HttpOnly + SameSite=Lax cookies, CSRF token on every write, JSON-only writes, sign-out-everywhere, sessions revoked on password change.
- **Passwords.** Argon2id; common and weak passwords refused; reset and invite tokens are single-use, expire, and are stored hashed. Sign-in and reset do not reveal whether an account exists.
- **Every endpoint that needs no sign-in** was listed and reviewed: sign-up/sign-in/reset (rate limited), guest endpoints (need a table's QR session; ordering and requests rate limited), worker endpoints (need a 256-bit worker token), health, public config.
- **Money.** Integer paise, totals computed on the server, idempotency keys on orders and payments, webhook verified by signature and checked against our own record.
- **Cameras.** Stream addresses validated against internal targets, encrypted at rest, never returned to browsers; worker tokens stored hashed and revocable.
- **Containers.** API runs as a non-root user on a read-only filesystem with all capabilities dropped; the database has no route to the internet and no published port; secrets come from an environment file with owner-only permissions.
- **Secrets in the repository.** None. Development defaults are labelled and refused in production.

## Open, accepted for now

| Item | Why it is acceptable now | When to revisit |
| --- | --- | --- |
| Rate limits live in the API's memory | One API process in the first deployment | Before running more than one API process (move to Redis) |
| Table QR codes are static | Closing a table cuts off every phone; managers can rotate a QR | With the expansion phase ("confirm first order") |
| A domain that is live stays live if its DNS later changes | It simply stops resolving here; certificates stop renewing | Add a daily DNS re-check when custom domains are in real use |
| A domain proven by one restaurant cannot be claimed by another, even if ownership changes hands | Rare; support can revoke the old mapping | When there is a support process |
| No two-factor sign-in for owners | Not in the blueprint's first release | Before real payments |
| No independent penetration test | Pre-launch | Before real payments or more than a pilot |
| Email not configured means password resets cannot be delivered | Deployment checklist requires SMTP | At deployment |
