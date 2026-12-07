# DineCaptain API overview

All routes are under `/api/v1`, JSON in and out (except the connector picture upload, which is `image/jpeg`).
Errors look like `{"error": {"code", "message", "fields", "request_id"}}`. In non-production installs the full
OpenAPI document is at `/api/openapi.json` and browsable at `/api/docs`.

| Group | Main routes | Who |
|---|---|---|
| Auth | `POST /auth/signup`, `/auth/login`, `/auth/logout`, `/auth/forgot` (says whether email is on), `/auth/reset`, `GET /auth/me`, `POST /auth/switch`, `POST /auth/branch`, `GET/DELETE /auth/sessions` | everyone |
| Restaurant | `GET/PATCH /tenant`, `/tenant/branding`, `PUT/DELETE /tenant/branding/logo`, `PUT /tenant/features`, `GET/PUT /tenant/service-rules`, `GET /tenant/export`, `POST /tenant/close` | owner / managers |
| Branches | `GET/POST /outlets`, `PATCH /outlets/{id}` (incl. opening hours), `POST /outlets/{id}/copy-menu` | owner / managers |
| Setup | `GET/PATCH /onboarding`, `GET /onboarding/readiness` | managers |
| Floor | `/floor`, `/sections`, `/tables/bulk`, `/tables/{id}/qr`, `/stations` | managers |
| Menu | `/menu`, `/menu/categories`, `/menu/items`, `PUT/DELETE /menu/items/{id}/photo`, `POST /menu/publish` | managers |
| Staff | `/staff`, `/staff/invites` (returns the link and whether it was emailed), `POST /staff/{id}/reset-link`, `PUT /staff/availability`, `PUT /staff/{id}/availability`, `/shifts` | managers / leads / self |
| Live floor | `GET /ops/board`, `/ops/events` (SSE), `POST /ops/tables/{id}/seat`, `/ops/orders`, `/ops/tasks/{id}/ack|done|reassign`, `/ops/sessions/{id}/close` | floor staff |
| Kitchen | `GET /kds/tickets`, `POST /kds/items/{id}`, `POST /kds/tickets/{id}` | kitchen |
| Billing | `GET /billing`, `POST /sessions/{id}/bill`, `/bills/{id}/payments`, `/payments/{id}/refund`, `/bills/{id}/receipt`, `/cashier/shift/*` | desk |
| Reports | `GET /reports/daily`, `GET /reports/range` | managers |
| Reception | `GET /reception`, `POST /reception/bookings`, `/reception/waitlist`, `PATCH /reception/{id}`, `POST /reception/{id}/seat`, `PUT /reception/online` | floor / desk |
| Incidents | `GET/POST /incidents`, `POST /incidents/{id}/resolve` | team / leads |
| E-Operator | `GET /operator/briefing`, `/operator/timeline`, `POST /operator/ask` | leads |
| Push | `GET /push/config`, `POST /push/subscriptions`, `/push/unsubscribe`, `/push/test` | staff |
| Cameras | `/cameras`, `/vision/workers`, `/vision/connectors`, `POST /vision/connectors/{id}/pair-code`, `GET /cameras/{id}/frame`, `GET /cameras/{id}/live` | leads |
| Connector | `POST /connector/pair`, `GET /connector/config`, `POST /connector/heartbeat`, `POST /connector/frames/{camera}` | site connector (bearer) |
| Worker | `GET /vision/config`, `GET /vision/frames/{camera}`, `POST /vision/heartbeat`, `/vision/observations` | vision worker (bearer) |
| Guest | `POST /guest/session`, `GET /guest/state`, `/guest/menu`, `POST /guest/orders`, `/guest/requests`, `/guest/payments` | table guests |
| Growth | `/customers`, `/offers`, `/loyalty`, `/takeaway`, `/growth/*`, `/public/members/*` | managers / members |
| Public | `/public/menu`, `/public/booking`, `POST /public/bookings`, `/public/logo/{t}`, `/public/dish/{i}`, `/public/manifest.webmanifest`, `/public/tenant`, `/public/host` | anyone |
| Platform | `GET /admin/tenants`, `POST /admin/tenants/{id}/status`, `POST /admin/tenants/{id}/owner-reset-link`, `GET /admin/health` | platform admins |
