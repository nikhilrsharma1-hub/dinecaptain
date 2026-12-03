# ADR 0001: Stack and data layer

**Status:** Proposed (awaiting product owner confirmation) · 2026-12-02

## Context

The blueprint names both Supabase (Auth, RLS, storage) and a FastAPI backend with its own auth middleware and a
service role. If the API talks to the database with a service role, row-level security is bypassed and tenant
isolation depends only on hand-written checks. Self-hosting Supabase on the same CPU-only VPS as video decode
and inference also adds roughly ten containers.

## Decision

- **Frontend:** React 19 + TypeScript + Vite + Tailwind + Radix-style primitives, one app serving all roles and hosts, with host-specific PWA manifests.
- **API:** FastAPI + Pydantic v2, versioned under `/api/v1`, OpenAPI generated.
- **Database:** PostgreSQL 16 owned by the API. Every request runs in a transaction that sets `app.tenant_id` and `app.user_id`; RLS policies read those settings. The API connects as a non-owner role without `BYPASSRLS`, so a missing check in code is still blocked by the database.
- **Auth:** Owned by the API: Argon2id password hashes in a restricted schema, server-side sessions in HTTP-only cookies, CSRF protection. (Token details superseded by [ADR 0002](0002-sessions.md).)
- **Queue:** Postgres transactional outbox (in use for email from phase 1), Redis for worker dispatch and timers when live operations arrive (phase 3).
- **Files:** S3-compatible object storage (MinIO on the VPS initially), tenant-prefixed private paths, signed URLs.
- **Money:** Integer minor units (paise) everywhere; server computes all totals.

## Consequences

- One auth system and one source of truth for isolation, testable with plain SQL tests.
- Smaller footprint on the VPS than self-hosted Supabase.
- We build signup, reset and session management ourselves (well-trodden, and covered by the blueprint's acceptance tests).
- Supabase can still be adopted later for managed Postgres without changing the isolation model.
