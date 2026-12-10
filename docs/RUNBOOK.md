# DineCaptain runbook

Production: `/opt/dinecaptain/production` on the shared VPS (user `dinecaptain`, ssh alias `dc-vps`), compose project
`dinecaptain`, behind the shared edge proxy. There is no staging copy (removed 2026-12-10): changes are tested with the throwaway test runner, then deployed straight to production from `main`. Commands below run from the install folder.

```bash
DC="docker compose -f docker-compose.prod.yml -f docker-compose.edge.yml --env-file infra/deploy/.env"
```

## Deploy / roll back
- Deploy: `git pull --ff-only origin main && infra/deploy/deploy.sh` (backs up, builds, starts, checks health, rolls back if unhealthy).
- Roll back: `infra/deploy/rollback.sh` (previous release from `infra/deploy/.release.previous`).
- Migrations run when the API starts; they are written to be safe for the previous version.

## Health
- `curl https://app.dinecaptain.com/api/health` → `{"status":"ok","db":"ok"}`.
- `/admin` (platform admins): disk, load, database size; push alerts to admins when disk > 85% or load stays high.
- Logs: `$DC logs --tail 200 api` (JSON lines with request ids; no secrets or camera addresses).

## Backups
- Nightly at 03:00 IST (cron of user `dinecaptain`) and before every deploy: `infra/backup/backup.sh`, gpg-encrypted to
  the public key in `/opt/dinecaptain/backup-keys/public.asc`, kept 14 days in `/opt/dinecaptain/backups/production`.
- The private key is not on the server. Restore drill: copy it in temporarily and run
  `BACKUP_GPG_IDENTITY=/path/key.asc infra/backup/restore-drill.sh </dev/null`, then delete the key file.
- Off-server copies are not set up (owner decision, December 2026).

## Common support tasks
- **Staff member forgot their password:** their manager (or the owner, for a manager) opens Staff → ⋯ → Password
  reset link and sends it to them (copy or WhatsApp). One use, 24 hours, signs them out everywhere else. Refused when
  the account also belongs to another restaurant: then the owner of the account uses Forgot password once email is on,
  or a platform admin helps (below, after checking who they are).
- **Owner can't sign in:** while email is off, "Forgot password" tells them to contact support (`DC_SUPPORT_CONTACT`).
  Confirm it's really them (call the number they signed up with), then `/admin` → Owner reset link, note how you
  checked, and send the link to that confirmed number. It is recorded in the restaurant's audit log. Reset links are
  never logged or kept in the email outbox, so don't look for them there.
- **Custom domain stuck:** Settings → Your own domain shows what is missing; records must resolve on public DNS.
- **Connector offline:** on the restaurant PC, check it is running (`python3 dcconnector.py --api …`); make a new pair code from Cameras → Site connectors → Pair if its token was revoked.
- **Suspend a restaurant:** `/admin` → Suspend (staff lose access at once; reactivate any time).

## Incidents
1. Check `/api/health` and `$DC ps`. 2. `$DC logs --tail 300 api` for errors. 3. If the last deploy caused it, roll back.
4. If the database is damaged, restore the newest backup into a new database and switch only after the drill passes.
