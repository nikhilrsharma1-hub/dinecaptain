# DineCaptain runbook

Production: `/opt/dinecaptain/production` on the shared VPS (user `dinecaptain`, ssh alias `dc-vps`), compose project
`dinecaptain`, behind the shared edge proxy. Staging: `/opt/dinecaptain/staging`. Commands below run from the install folder.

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
- **Owner can't sign in:** they use "Forgot password" (needs SMTP); until email is configured, generate the link from
  the queued email: `$DC exec -T db psql -U postgres -d dinecaptain -Atc "select body_text from app.email_outbox where to_email='…' order by created_at desc limit 1"`.
- **Custom domain stuck:** Settings → Your own domain shows what is missing; records must resolve on public DNS.
- **Connector offline:** on the restaurant PC, check it is running (`python3 dcconnector.py --api …`); make a new pair code from Cameras → Site connectors → Pair if its token was revoked.
- **Suspend a restaurant:** `/admin` → Suspend (staff lose access at once; reactivate any time).

## Incidents
1. Check `/api/health` and `$DC ps`. 2. `$DC logs --tail 300 api` for errors. 3. If the last deploy caused it, roll back.
4. If the database is damaged, restore the newest backup into a new database and switch only after the drill passes.
