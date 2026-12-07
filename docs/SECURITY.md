# DineCaptain security controls

Detailed review: [SECURITY_REVIEW.md](SECURITY_REVIEW.md).

| Area | Control |
|---|---|
| Tenant isolation | Forced Postgres RLS on every tenant table; a restrictive branch policy; cross-tenant lookups only via narrow security-definer functions; tests try guessed IDs across restaurants. |
| Sessions | HttpOnly secure cookies, CSRF header on writes, idle and absolute expiry, "sign out everywhere" and per-device sign-out; staff lose access the moment their membership or restaurant is disabled. |
| Passwords | Argon2; at least 10 characters with a strength check; reset links by email expire after 30 minutes; links a manager or platform admin hands over expire after 24 hours; every reset is single-use, cancels earlier links and signs out all devices. Managers reset only their own restaurant's staff (the owner also managers), never the owner, and never an account that also belongs to another restaurant; owner links come only from a platform admin and are audited. Without SMTP a live server makes no email reset links and never logs email contents; delivered reset emails keep no link. |
| Guests | Opaque table tokens; a short-lived session token per visit, removed when the table closes; tables can require staff to open them; rate limits on public endpoints. |
| Uploads | Logos and dish photos: re-encoded in the browser, checked by file signature server-side, 256 KB cap, served with their exact type, `nosniff` and `default-src 'none'`. Camera pictures: JPEG only, 600 KB cap, only from the camera's own connector. |
| Cameras | Camera addresses sealed at rest and never returned to browsers; SSRF checks on addresses; connectors use revocable tokens (hash stored) and one-time pairing codes; media access by short-lived signed tokens. |
| Web | Strict CSP (`script-src 'self'`), frame-ancestors none, microphone allowed only for the app itself (voice ordering), no third-party scripts. |
| Push | Only browser push services are contacted; payloads encrypted per RFC 8291; dead subscriptions removed. |
| Money | Server-calculated totals, immutable issued bills, idempotent payments and refunds, audited discounts and voids. |
| Platform admins | Allowed by email in server settings; actions audited in the restaurant's own log; no access to camera pictures by default. |
| Backups | Encrypted to a public key; the private key is kept off the server; restore drill verified. |

Known gaps: email (SMTP) not configured; off-server backups and an outside uptime monitor are not set up; payment
provider and WhatsApp not connected; legal pages are drafts pending legal review.
