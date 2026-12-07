# Implementation plan

Full reasoning, risks and open decisions are in the planning doc shared in the project thread. Summary:

| Phase | Scope | Exit gate |
| --- | --- | --- |
| 0 Design first | Design system, clickable prototype of 5 key screens, ADRs, SAI review | Product owner signs off the prototypes |
| 1 Foundation | Monorepo, CI, Docker Compose, Postgres, Redis, FastAPI; signup/login/reset/logout; tenants, roles, row-level security; default workspace URL | Cross-tenant isolation tests pass |
| 2 Restaurant setup | Resumable onboarding, floor editor, tables, staff invites, shifts, assignments, menu builder | Demo restaurant set up entirely in the UI |
| 3 Live operations | Guest QR PWA, waiter PWA, station KDS, orders with idempotency + outbox, unified tasks, escalation, realtime + push | QR order reaches the right station and waiter |
| 4 Checkout + E-Operator | Bills, splits, cash + gateway sandbox, refunds, shift close, table reset, briefings, owner reports | Full dining session passes end to end |
| 5 Cameras + vision | Media ingress, camera registry, connector, mapping studio, occupancy, raised hand, camera health | Precision, recall and latency measured on fixtures |
| 6 Production deploy | Staging on the VPS, base and custom domains, on-demand TLS, backups, restore drill, security review, load test | Restore drill and load test pass |
| 7 Expansion | Staff entry/exit, kitchen pass, hygiene/safety, inventory, POS adapters, multi-outlet | Each module validated on site |

## Phase 0 checklist

- [x] Design tokens, light and dark, with automated contrast checks
- [x] White-label brand derivation with AA guarantee (unit tested)
- [x] Clickable prototype: E-Operator, live floor, guest app, waiter app, kitchen display, service flow
- [x] Shared simulation: item-level routing, task state machine, escalation (30 s reminder, 60 s backup, 120 s captain)
- [x] Playwright end-to-end flow (guest → kitchen → waiter) and axe accessibility scans on every screen, phone and desktop
- [x] ADR 0001 (stack and data layer), SAI reuse review
- [x] Product owner sign-off on the look (2026-12-03: "Continue to create")

## Phase 1 checklist

- [x] FastAPI service with typed errors, request IDs, JSON logs, health check, OpenAPI at `/api/docs` (not in production)
- [x] Postgres schema via Alembic: users, sessions, resets, profiles, tenants, domains, outlets, memberships, branding, onboarding, invites, audit log, email outbox
- [x] Row-level security on every tenant table, forced, with the API connecting as `dc_app` (no owner rights, no `BYPASSRLS`)
- [x] Sign-up creates the restaurant in one transaction: tenant, default address `{slug}.{base domain}`, first outlet, owner, branding, 12 onboarding steps
- [x] Login, logout, sign out everywhere, forgot and reset password, change password, profile ([ADR 0002](adr/0002-sessions.md))
- [x] Staff invites by email (and shareable link), accept as new or existing user, roles, deactivate and restore
- [x] Onboarding: restaurant profile, brand and look (with live guest-app preview and contrast guard), invite team; later steps visible and marked by phase
- [x] Web app: sign-up, sign-in, recovery, invite acceptance, restaurant picker, overview, setup, staff, settings; light and dark; phone and desktop
- [x] Tests: 36 API tests (auth, sessions, CSRF, rate limits, invites, roles, cross-tenant isolation through the API and directly in SQL as `dc_app`), browser end-to-end on desktop and phone with axe checks in light and dark
- [x] Docker Compose (Postgres, API, Caddy) with a smoke test in CI
- [ ] Redis (arrives with live operations in phase 3; not needed yet)


## Phase 2 checklist

- [x] Migration `0002_setup`: sections, tables, kitchen stations, menu (categories, items, modifier groups and options), immutable published menu versions, shifts, section assignments; all with forced row-level security and tenant-scoped foreign keys
- [x] Floor plan editor: sections, bulk table generation (T01, T02… continuing the numbering), drag and drop with snap, keyboard movement, rename, seats, shape, rotate, move between sections; layout autosaves
- [x] Each table has an opaque QR token that resolves without a tenant context and can be rotated (printing the codes is the "Apps" step in a later phase)
- [x] Kitchen stations, with per-dish routing and a warning for dishes without a station
- [x] Menu builder: categories (ordered), dishes with price in integer paise, GST rate, veg/egg/non-veg mark, declared allergens, prep time, options and add-ons, sold-out switch (managers and chefs)
- [x] Spreadsheet import (paste from Excel/Sheets or a .csv file) into the draft, with a preview and row-level problems
- [x] Publish: freezes the draft into a numbered snapshot; later edits show as unpublished changes
- [x] Shifts (overnight supported) and who covers each section: waiter, backup, captain, with role checks
- [x] Setup steps for floors, menu and kitchen can only be marked done once tables, a published menu and a station really exist
- [x] Tests: 46 API tests (10 new, including cross-restaurant isolation for every new table), 16 unit tests (money parsing, CSV parsing), 10 browser runs on desktop and phone with axe in light and dark
- [ ] Menu import from PDF or photo (needs a document-extraction service; spreadsheet import covers the same data today)
- [ ] Opening hours editor, per-table (rather than per-section) waiter assignment, staff phone and employee ID

## Phase 3: live operations (done)

- [x] Migration 0003: dining sessions (one open per table), hashed guest tokens, orders with idempotency keys, order lines as price/name snapshots, tasks with escalation level, task events. RLS on every table.
- [x] Guest flow at `/t/<qr token>`: scan, browse the published menu, options, basket, place order, live progress, service requests, running bill. No account or install.
- [x] Prices, tax and names are computed on the server from the published menu; the client only sends ids and quantities.
- [x] Sold out is live state (not part of a published version) and reaches guests and waiters at once.
- [x] Kitchen display at `/kds`: tickets per station, allergy banner, timers against prep target, start / ready per dish or per ticket, all-day counts.
- [x] Waiter app at `/staff`: task inbox with timers, "I'm on it" / done, tables, take an order at the table, sound and vibration on new tasks.
- [x] Routing and escalation: a task goes to the section's primary waiter for the running shift; 30 s reminder, 60 s backup added, 120 s captain added. Nobody assigned means the whole floor sees it. Leads always see everything.
- [x] Live floor at `/app/live` for owners, managers and captains: room map by state, open tasks, table detail, cancel a dish with a reason, close a table (guest phones are cut off, a reset task is created).
- [x] Realtime: writes call `pg_notify` in their transaction; one listener per API process fans out to server-sent event streams per restaurant. Streams carry hints only; clients refetch through authorised endpoints, and fall back to a 20 s poll.
- [x] Tests: 8 API tests (pricing, idempotency, validation, kitchen to table, routing and escalation, close, isolation, events) and a browser test of the whole flow across four devices, on desktop and phone, with axe checks.

Known limits, on purpose for now:

- Table QR codes are static. Someone who photographed one could open a visit remotely. Mitigations today: closing a table cuts off every phone, a new visit needs an explicit tap, and managers can rotate a table's QR. A "confirm first order" switch is planned with the expansion phase.
- Rate limits and the event hub are per API process. Both move to Redis when the API runs more than one process (pg_notify already reaches every process).

## Phase 4: checkout and E-Operator (done)

- [x] Migration 0004: bills, payments, refunds, cashier (till) shifts. RLS on every table. Money is integer paise throughout.
- [x] Bills are frozen when issued: lines, tax per line and totals are stored, and the invoice number (`INV-000001`, per outlet, no gaps from races) is assigned then. Ordering stops once a bill is issued; cancelling the bill (owner or manager, with a reason, only before any payment) reopens the table.
- [x] Discounts by percent or amount (owner or manager, with a reason), spread across lines so GST is charged on the discounted value and the parts always add up.
- [x] Payments: cash, UPI and card are recorded by staff after their own terminal confirms; any number of part payments; tips are kept apart from sales. Every payment carries an idempotency key, so a double tap or a retry never charges twice.
- [x] Online payment from the guest's phone through a built-in test gateway: equal split by people, optional tip, hosted pay page, signed webhook (HMAC-SHA256), duplicate and wrong-amount events rejected. An in-progress payment holds its share for 15 minutes so two people can't both pay the same part.
- [x] Refunds (bill part and tip part separately, with a reason) reopen the balance. Closing a table that still owes money needs a lead and a reason and is written to the audit log.
- [x] Cashier desk at `/app/billing`, printable receipt at `/receipt/<bill>`, till shifts with opening float, expected cash, count and difference; the closing report is stored as it was.
- [x] Daily report at `/app/reports`: sales and tips by method, bills, discounts, refunds, sales by hour, most ordered dishes, kitchen and response times. Built from recorded payments and confirmed orders only.
- [x] E-Operator at `/app/operator`: a briefing, five fixed questions and a 24 hour timeline. Every sentence is built by rules from records and names its source. No language model is involved, and it never says something happened unless a person confirmed it in the app.
- [x] Tests: 9 more API tests (rounding, split payments, unpaid close, webhook signature / duplicate / mismatch, refund and void, till and report, isolation, E-Operator) and two more browser flows (split bill paid online plus cash through to the till and report; declined payment), with axe checks in light and dark.

Known limits, on purpose for now:

- **No real money moves yet.** The test gateway is clearly labelled as test mode and is switched off when `DC_ENV=production`. A real provider (for example Razorpay or Cashfree) plugs in behind the same payment and webhook code once the restaurant's merchant account and keys exist. That needs the owner's account, so it is an open decision.
- Card and UPI at the desk are recorded by hand after the restaurant's own terminal confirms. Terminal integration depends on the provider chosen.
- Receipts print through the browser. Direct thermal printer support (ESC/POS) is planned with the expansion phase.
- E-Operator reads app records only. Camera signals join in phase 5.
- The rules for what E-Operator flags (targets, thresholds) are fixed in code. An editor for house rules is planned with the expansion phase.

## Phase 5: cameras (done, not yet proven on real cameras)

- [x] Migration 0005: vision workers, cameras, table areas, camera events and the latest reading per table. RLS on every table.
- [x] Camera registry at `/app/cameras`. Stream addresses are checked before saving (RTSP only; loopback, link-local, cloud metadata and other internal addresses refused; private addresses only for an on-site worker), stored encrypted, and never sent back to a browser.
- [x] Vision worker (`services/vision`, a separate program): pulls its cameras, reads them, and sends only structured readings (table, kind, confidence, time). No video passes through the API. It only makes outbound calls, so it can run on a small computer inside the restaurant with nothing opened to the internet. Each worker signs in with its own revocable token, shown once and stored as a hash.
- [x] Table areas at `/app/cameras/<camera>`: a manager asks for a still picture, marks where each table's guests sit, checks the areas against what the camera reports, and confirms. Until then readings are recorded but nothing is sent to staff. Changing an area pauses the camera until it is confirmed again. A table belongs to one camera.
- [x] Rules: a raised hand held for most of two seconds, at 60% confidence or more, becomes a "call waiter" task marked as coming from a camera, with its confidence. Guests seated for 45 seconds at a table nobody has opened become a "greet" task. Both are de-duplicated against open tasks and cooled down. Late or future-dated readings are dropped.
- [x] Cameras never open, close or bill a table. A paid table the camera has seen empty for three minutes is offered to staff as "looks empty", and a person closes it.
- [x] Camera health: live, slow, frozen picture, black picture, can't connect, offline. A silent camera makes its tables "unknown", never "empty".
- [x] Privacy: no faces, no identity, no recordings. One still picture per camera is kept, only when a manager asks for it, and is replaced by the next.
- [x] E-Operator reports camera problems and uses camera wording ("the camera saw what looks like…").
- [x] Tests: 8 API tests (address validation, token handling, isolation, rules, dedupe, staleness), 18 worker tests (tracking, seating, raised hand, health, reconnect, replay end to end), and a browser test that runs the real worker on a drawn clip from "add camera" through to the task on the waiter's phone, with axe checks.

Known limits, stated plainly:

- **Detection has not been tested on real footage or a real camera.** The table and raised-hand rules are measured on scripted scenes (see `docs/VISION_EVAL.md`), which test the logic, not a pose model's accuracy in a real dining room. Treat the feature as a pilot until it has been measured on recorded footage from the actual restaurant.
- The pose model adapter (`--detector onnx`) is experimental: it was written against the published RTMPose/RTMO output format but could not be run here, because model downloads were not reachable from the build environment.
- Reading RTSP uses OpenCV and is unit-tested only with files. Reconnect, codecs and recorder quirks need a real camera.
- No live video in the browser; a still picture on request is used for drawing areas. Live view (MediaMTX/WebRTC) is left for the deployment phase.
- Tracking is a simple overlap tracker, enough for seated people. Crowded aisles may need ByteTrack.
- Thresholds are fixed in code and will need tuning per site and camera angle.
- Restaurants are responsible for CCTV signage and consent under local law; the product should show a notice to that effect before go-live.

## Phase 6: production deployment (prepared, not yet run on the server)

- [x] Custom domains: an owner requests a domain, gets the two DNS records to add, and it goes live only when a TXT record proves ownership and the name points at the platform. A pending request reserves nothing; a proven hostname belongs to one restaurant.
- [x] HTTPS on demand: the web server asks the API before requesting a certificate, so certificates exist only for live restaurant addresses. The ask endpoint is closed from outside.
- [x] Production stack (`docker-compose.prod.yml`): pinned images, database with no route out and no published port, API as non-root on a read-only filesystem, memory limits, log rotation, restart policy, secrets from an owner-only environment file. Required secrets missing means it refuses to start.
- [x] The API refuses unsafe production settings (non-secure cookies, http address, default keys).
- [x] `infra/deploy`: read-only preflight, deploy (backup first, health check, automatic return to the previous version), rollback.
- [x] `infra/backup`: encrypted backups (the server holds only the public key), off-server copy, pruning, restore with guards, and a restore drill that checks completeness and row-level security.
- [x] Security review with fixes: `docs/SECURITY_REVIEW.md`. Weekly dependency audit in CI.
- [x] Load test: `docs/LOAD_TEST.md`.
- [x] CI: the production stack is started on a throwaway machine and checked over HTTPS; the backup and restore drill run on every change.
- [x] Behind a shared proxy (`docker-compose.edge.yml`, `infra/caddy/Caddyfile.edge`): for a server whose ports 80/443 already belong to another Caddy. DineCaptain publishes no ports, the proxy issues certificates after asking DineCaptain, guests keep their own address for rate limits, and the API has a private name of its own so a shared network can't route to another project's `api`. CI job `stack-edge` proves it against a stand-in proxy with another site on it.
- [x] `infra/deploy/.env.production.example` is now in git (a `.gitignore` rule had kept it out).
- [ ] Run on the real server: needs the owner's go-ahead, server access, the base domain, SMTP and an off-server backup location. Steps are in `docs/DEPLOY.md`.

Known limits:

- Nothing here has touched the real server, real DNS, Let's Encrypt or real SMTP yet.
- The load numbers come from the build sandbox, not the server.
- Monitoring is a health endpoint, structured logs and container restarts. Dashboards and alerting are not set up.
- Live camera video in the browser (MediaMTX) is still not built; table areas use a still picture.

## Phase 7: expansion, first module: inventory (done)

- [x] Migration 0007: suppliers, ingredients, recipe lines and a stock ledger that is only ever added to. RLS on every table.
- [x] Stock is kept in grams, millilitres or pieces; screens read and accept kilograms and litres.
- [x] A confirmed order takes its recipes' ingredients off the shelf, once, however often the request is retried. A dish cancelled before the kitchen starts gives them back; once cooking has started it does not.
- [x] A dish goes off the menu by itself when an ingredient can't cover one more serving, and comes back when a delivery or a count shows enough. This is separate from the manual "sold out" switch, so neither overwrites the other. It can be switched off per ingredient.
- [x] Stock figures never refuse an order. If more is used than the records held, the figure goes negative and the screen asks for a count.
- [x] Deliveries (with supplier and cost), waste (a reason is required) and counts, by managers and the kitchen. Setup (ingredients, recipes, suppliers) is for managers.
- [x] Inventory at `/app/inventory`: stock with low/out/needs-a-count states and seven-day usage and waste, recipes per dish, history, suppliers. The kitchen display links to it.
- [x] E-Operator reports what is out, which dishes are off the menu because of it, and what is running low.
- [x] Tests: 6 API tests (use, retry, sell out and return, cancel, waste, count, negative stock, manual switch, roles, isolation, E-Operator wording) and a browser flow from "add ingredient" through a guest order to the dish leaving and returning on the guest's phone, with axe checks.

Known limits:

- Recipes are per dish. Modifier options ("extra paneer") don't change what is used yet.
- No purchase orders, no stock valuation or food-cost report yet; deliveries record what was paid.
- One stock room per restaurant. Per-outlet stock comes with multi-outlet.

Still to come in this phase, each needing something from outside: more camera modules (staff entry and exit, kitchen pass, hygiene) need real camera footage to validate; POS and delivery-partner adapters need vendor accounts; multi-outlet is self-contained and can be built next.

## Restaurant addresses and QR kit (done)

- [x] Migration 0008: renamable included address (old names stay live as `former` and are never reused), custom-domain mode (`cname` / `apex`), shared DNS-steps token, stored DNS diagnosis, and `tenants.table_access`.
- [x] Included address: the owner can change `<name>.<base domain>` in Settings. The old address keeps its certificate and the web app sends visitors on to the new one (`/public/host`), so printed codes never break. Reserved names (app, edge, staging, www, ...) are refused; at most 5 renames are kept.
- [x] Own domains: a subdomain by CNAME or a bare domain by A record (when the server's IPv4 is configured). Records show the short name DNS panels want (`order`, `_dc-verify.order`, `@`) and the full name. Steps for GoDaddy, Hostinger, Cloudflare, BigRock and Namecheap. The check explains the usual mistakes in plain words: domain typed twice in the TXT name, Cloudflare proxy on, CNAME to the wrong target, A record instead of CNAME, a parking page's address left behind. Pending domains are re-checked in the background about once a minute for a week.
- [x] "Send to your web person": a link (WhatsApp or copy) that shows only the records and a check button, no account. It dies when the domain is removed.
- [x] QR kit at `/app/qr`: branded table cards (restaurant name and colour, "Scan to order", table name), print views for 4 cards per A4 or folded tent cards (`/app/qr/print`, "Save as PDF" for a print shop), PNG and SVG per code, and "Replace" to retire one table's code. Codes always carry the included address. Codes are drawn in the browser (`qrcode-generator`, MIT); nothing is sent anywhere.
- [x] Restaurant code: one code for the door, counter or social media, opening `/menu`, a browse-only menu for that address. Ordering still needs a table's code.
- [x] Table access (owner's choice at `/app/qr`): "Staff open the table first" means a scanned code joins only a visit staff opened (a photographed code can't start one from outside); the guest's phone waits and opens the menu by itself when staff do. "Guests start by scanning" is the earlier behaviour and stays the default.
- [x] Setup step 10 ("QR codes and links") is live once tables exist.
- [x] Tests: 10 API tests (rename and redirect, reserved names and limits, bare domain, diagnosis hints, shared steps, background re-check, table access, QR kit, public menu), QR unit tests, and two browser flows (kit, staff-opened table, replace code, browse-only menu, print views; rename with redirect, guided DNS steps, shared link), with axe checks.

Known limits:

- In "staff open the table" mode, someone holding a photo of the code can still join a visit while that table is open. Replacing the code (one click) stops that copy.
- No email when a domain goes live by itself; the owner sees it in Settings.
- The public-suffix list for short DNS names covers the common multi-part suffixes (co.in, co.uk, ...), not every one; the full name is always shown too.
- Logos aren't stored yet, so cards use the restaurant's monogram and colour.


## Growth phase 1: membership and takeaway (done)

From the Customer Intelligence, Loyalty & Growth addendum (rev 1.1), phases 1–2.

- [x] Migration 0009: `customers`, `customer_consents` (append-only), `customer_challenges`, `member_tokens`; a takeaway order is a visit with no table (`dining_sessions.kind = 'takeaway'` with pickup code, time, state and contact), so orders, kitchen tickets, bills and payments are unchanged. RLS on every new table.
- [x] Optional membership at `/rewards` and from a closable card on the table app: name, mobile, optional birthday, and a separate unticked WhatsApp-offers box (wording and version recorded). The number is confirmed before anything private is shown: the guest's screen shows a 6-digit code, staff check the number on the guest's phone and type number + code ("Confirm a member", waiter/captain/manager/cashier). WhatsApp-code confirmation is added with the WhatsApp phase. A challenge signs in only the phone that started it, once.
- [x] Members see their visits, change details, switch offers off (a new consent entry), sign out, or delete their details. A visit is added only by the member's own tap at the table, or by ordering takeaway while signed in. Cameras are never used to recognise anyone.
- [x] Customers at `/app/customers` (owner, manager): search, groups (new, repeat, 5+ visits, not seen 30 days, birthday in 14 days, offers on), detail with consent history, CSV export (owner only, audit-logged, formula-safe), deletion for privacy requests. Settings for rewards and takeaway live here.
- [x] Takeaway at `/order`: the restaurant's own link, the same menu, a pickup time (as soon as ready, or a 15-minute slot today, after the owner's lead time), name and mobile. No delivery fields anywhere. The customer gets `/pickup/<link>` with a 4-digit pickup code and live progress.
- [x] The kitchen sees "Takeaway 4821 · Ravi · pickup 7:30". When the last dish is ready the order becomes ready to collect (no waiter task). The counter queue at `/app/takeaway`: accept, mark ready, take payment at the billing desk, hand over against the pickup code (paid first), cancel with a reason (leads, cashier). Billing desk, receipts, payments and E-Operator label takeaway orders.
- [x] QR codes page: takeaway and rewards links with their own QR downloads.
- [x] Tests: 5 API tests (staff confirmation and roles, privacy and isolation, CSV safety, takeaway through kitchen and bill, cancel, member visit linking, settings roles) and two browser flows (takeaway from phone to hand-over; join rewards and staff confirmation), with axe checks.

Known limits:
- Takeaway is paid at the counter; online prepayment joins with the real payment provider.
- No pickup-ready message yet (WhatsApp phase). The pickup page updates itself every 10 seconds.
- One outlet: takeaway goes to the first outlet until multi-outlet is built.

## Growth phase 2: offers and loyalty points (done)

Addendum phase 3 ("Offers & loyalty").

- [x] Migration 0010: `offers` + `offer_versions` (each publish or live edit freezes a version; issued rewards keep theirs), `customer_rewards` (one entitlement per member: available → reserved on a bill → redeemed when paid), `loyalty_programs`, `reward_definitions` (what points buy), and the append-only `loyalty_transactions` ledger. A bill earns once and a reward is redeemed once (unique indexes). RLS on every table.
- [x] Offer builder at `/app/offers` in three steps (reward, who and when, review with a guest-card preview): free dish, amount off, percentage off (with a cap), buy X get Y, bonus points; audience (all, new on joining, returning, not seen 30 days, birthday week), dine-in/takeaway/both, minimum order, start/end dates, straight away or from the next visit, days to use, per-member and total limits. Lifecycle: draft, active (or scheduled), paused, ended, archived. The list shows issued, used and still-to-use counts and warns before editing a live offer.
- [x] Points programme: on spend (before tax, after discounts) or per paid visit, minimum spend, modes, optional expiry after N days without earning. Catalogue of rewards bought with points; points are held while the reward is unused and spent only when the bill is paid.
- [x] Rewards are bill discounts, so GST follows the discounted value (a free dish's line pays no tax). They never combine with a manual discount (either way round). Applied by the member from the bill tab on their phone, or by staff at the billing desk, only for the member linked to that visit; taken off again before payment.
- [x] Settlement: paying the bill redeems the reward and earns points; a refund that reopens the bill reverses that bill's points and puts the reward back on the bill (points rewards give their points back until paid again); paying again re-earns once; voiding releases the reward. Retries and duplicate webhooks can't double-count.
- [x] "New member" offers are issued on joining. Members claim other offers and spend points on `/rewards`, see expiry and terms, and their points history.
- [x] Owners and managers can correct a member's points with a reason (ledger + audit log; can't go below zero).
- [x] Tests: 5 API tests (builder rules and versions; welcome reward on the bill with tax on the discounted value and points on paid spend; refund reversal, re-pay, void release, ledger order; points catalogue, held points, item-must-be-ordered, other members, adjustments and roles; percent cap, buy-X-get-Y, take-off, isolation) and a browser flow (build and publish in the builder, points on, join, welcome reward used on the bill from the guest's phone), with axe checks.

Known limits:
- A reward applies to one bill; split bills share it on the one bill.
- Expiry of a reward is checked when it's used or listed (no background job needed); points expiry is written lazily on the member's next activity.

## Growth phase 3: referrals, feedback, WhatsApp messaging, dashboard (done)

Addendum phases 4–6.

- [x] Migration 0011: `referral_codes`, `referral_events`, `feedback`, `communication_channels`, `message_templates`, `automation_rules`, `campaigns`, `message_deliveries`. RLS on every table; background work and the provider webhook use narrow security-definer lookups.
- [x] Referrals: each member gets a personal code and link (`/rewards?ref=CODE`) to share themselves (WhatsApp share or copy; no contact access). A friend who joins through it is attributed once (never to themselves). Both get the owner's chosen offers only after the friend's first qualifying paid order (minimum set by the owner); a refund on that bill withdraws the rewards not yet used.
- [x] Feedback: private food and service ratings plus a comment, from the table app after paying, the takeaway page after collecting, or a member's visit list. The Google review link is offered to everyone the same way afterwards, whatever the rating, and never rewarded. A rating of 2 or less is a complaint: a follow-up task at the table, listed under Growth → Feedback until a manager records what was done.
- [x] WhatsApp only (no SMS or email to customers): the restaurant's own WhatsApp Business connection, credentials sealed and never returned to a browser. Test mode records messages without sending, for trying the flows; the Meta Cloud API adapter sends approved templates (not yet run against a live account).
- [x] Every message is a delivery row with a dedupe key (each occasion sends at most once) and its real status. Marketing re-checks consent at send time, waits out quiet hours (21:00–09:00 restaurant time) and is capped at 2 per member per 7 days. A disconnected channel keeps work queued with the reason and retries; nothing is marked sent unless the provider accepted it; failures back off and stop after 5 tries. Signed webhook statuses (sent → delivered → read, never backwards) and STOP replies (consent off at once, queued offers dropped).
- [x] Automations the owner switches on: welcome on joining; takeaway order received and ready; thank-you with feedback after a member's visit; birthday; reward about to expire; "we miss you" after 30 days. Campaigns: a marketing template to a member group with consent, now or scheduled, with the reach shown first; cancellable while scheduled.
- [x] Growth (`/app/growth`): overview counted from records (members, returning members and their sales, rewards issued/used, referral visits, messages and opt-outs, feedback averages and open complaints, takeaway), messages, feedback and referrals. E-Operator adds: takeaway orders ready, WhatsApp unavailable with N queued, open complaints, birthdays next week (how many consented), unused welcome rewards.
- [x] Tests: 7 API tests (referral once after a paid qualifying order, refund withdrawal, no self-referral; private feedback, neutral identical review link, complaint task, resolve, roles; messaging consent, dedupe, frequency cap, disconnected queue, campaign template rules, opt-out; quiet hours and template variables; Meta payload shape, unapproved templates never sent, signed webhook statuses out of order, STOP; dashboard counts; briefing lines) and a browser flow (rate after paying with the review link, follow-up, test-mode WhatsApp log, overview), with axe checks.

Known limits:
- Meta templates must be created and approved in Meta's own tools; DineCaptain stores their names and marks them approved by hand. The Meta adapter is unverified until a real WhatsApp Business account is connected.
- Joining is still confirmed by staff; confirming by a WhatsApp code needs the same live account.

## Camera ladder, site connector and live view (done, not yet run on real cameras)

Modelled on SAI's S0–S3 tiers (read from SAI's docs; nothing in SAI changed).

- [x] S0 change watcher (`dcvision/s0.py`): per-table-area change scores on a 160×90 grey picture against an adaptive background; lighting changes re-baseline; seated tables rechecked about once a second; a 20-second sentinel on quiet cameras.
- [x] S1 YOLOX person detector (`dcvision/detectors.py`, Apache-2.0 weights, ONNX on CPU with a fixed thread budget): letterbox, decode, NMS; coordinates returned as shares of the original frame. The pose model runs only for people inside a table area and only when raised hands are on (`LadderDetector`).
- [x] Stage figures per camera in the heartbeat (`stages`), shown on the Cameras page.
- [x] Migration 0012: `site_connectors` (revocable token, hash stored, RLS); cameras with source "connector" (the local address goes only to its connector); `relay_status`, `stages`.
- [x] Media layer: MediaMTX 1.21.0 (`--profile media`), every publish and read decided by `/api/internal/media-auth` against an HMAC token bound to one camera path, one action and a short expiry (connector publish 15 min, worker and live view 10 min). The cloud worker reads relayed cameras inside the private network. Live view is HLS through the site's own address (`/media/`), managers and captains only, audited.
- [x] Site connector (`services/connector/dcconnector.py`): standard-library Python plus ffmpeg; polls its config, relays each camera with `-c copy`, reports relay status. No AI, outbound only.
- [x] Cameras page: site connectors panel (add with a one-time token, revoke), "Through a site connector" camera source, relay status, "Watch live" (hls.js, or native HLS on Safari), ladder figures.
- [x] Tests: 7 vision ladder tests (S0 run/rest decisions, lighting, quiet-camera savings, YOLOX decode and NMS, a synthetic ONNX model, pose only at tables); 4 API tests (tokens bound to path/action/time, media-auth decisions, connector config only for its own cameras with the worker reading the relay and never the local address, stage figures, revoke; live links by role and tenant); a browser flow (connector token, relayed camera, heartbeat, revoke) with axe checks.

Known limits:
- YOLOX and the pose model have not been run on real weights or footage yet; a benchmark needs the official weights downloaded.
- Connectors at restaurants can publish only once the media server's RTSP(S) port is opened on the host firewall and `MEDIA_PUBLISH_URL` is set. Until then relaying works only inside the server (tested), and live view needs a relayed camera.

## Launch features (done, 2026-12-04)

- [x] Restaurant logo (migration 0013): uploaded in Branding, re-encoded on the device to at most 512 px, stored in the database (≤256 KB, PNG/JPEG/WebP checked by signature), served publicly with its exact type and a long cache; shown in the guest app, on QR cards and on bills.
- [x] Kitchen tickets (KOT) on receipt printers: print one ticket, or auto-print each new ticket once per device and station; 58 mm, 80 mm or A4. Bills get the same paper choice. A USB/network receipt printer installed as a normal printer works; Chrome with `--kiosk-printing` prints without the dialog.
- [x] Reception (migration 0014): bookings (a table held for a time, overlap refused), walk-in waiting list with quoted wait, "table ready" via a WhatsApp link from the host's own phone, seating opens the table's dining session.
- [x] Staff push notifications (migration 0015): Web Push (RFC 8291/8292) written on `cryptography`; tasks and escalations queue in the same transaction and the scheduler sends within seconds; only browser push services are contacted; dead subscriptions are removed. Needs `DC_VAPID_PRIVATE_KEY`. iPhone: add to Home Screen first (manifest added).
- [x] Platform admin (migration 0016): `/admin` for `DC_PLATFORM_ADMINS` emails: every restaurant's set-up and 7-day activity, suspend or reactivate (staff of a suspended restaurant lose access at once).
- [x] Branches (migration 0017): a restrictive row-level policy scopes branch tables to the session's branch (`app.outlet_id`); owners can view all branches but must pick one to change anything; staff work in their assigned branches; add a branch, copy a menu (stations, dishes, options) into it. Customers, loyalty, offers and stock are shared.
- [x] Voice ordering for waiters: the browser turns speech into text; dishes and quantities (English or Hindi numbers, misheard names) are matched to the menu on the phone.
- [x] Server health (migration 0018): disk, load and database size on `/admin`; push alert to platform admins when the disk passes 85% or load stays high.

Known limits: menu import from PDF/photo, online payments and off-server backups are deliberately left out for now (owner decision 2026-12-04). Inventory is shared across branches.

## Gap closing (done, 2026-12-04, second round)

From the gap analysis against the blueprint and growth addendum (email, payment gateway and WhatsApp excluded by owner decision):

- [x] Floor: split a bill by dish (equal and custom-amount splits already existed); tables held until cleared (owner-set hold, 0 = off) at guest scan, reception and seating; late-food push to kitchen staff; serve tasks already mark food served.
- [x] Staff: on duty / on break / off (only on-duty staff get new tasks; the backup takes over), hand a task to someone else from the live floor, Hindi on the waiter app and kitchen display.
- [x] Owner settings: escalation timings, late-food grace and table hold (migration 0019); weekly opening hours per branch.
- [x] Guest: dish photos and Hindi dish names (migration 0020), Hindi/English menu switch, online booking page `/reserve` (owner switch, respects opening hours, rate-limited).
- [x] Owner tools: period report (turns, time at table, service speed by request, kitchen timing and late share, bookings, branches side by side), incidents log (migration 0021), E-Operator answers on bookings, duty and incidents.
- [x] Platform: terms and privacy pages (drafts for legal review), confirm password on sign-up, signed-in devices, features by restaurant type (migration 0022), data export, closing a restaurant, per-restaurant app name/colour/icon, setup steps for billing, E-Operator and go live with a readiness checklist.
- [x] Cameras, SAI Connector style (migration 0023): one-time pairing codes, pictures over HTTPS from the connector (no open port), cloud worker reads them, near-live view and camera wall.
- [x] Docs: ARCHITECTURE, API, RUNBOOK, SECURITY.

Corrections to the gap analysis found while building: equal/custom bill splits, person tracking in the vision worker, member self-deletion and customer export already existed.

Still not done: P1/P2 camera modules (entry/exit, waiter visits, food pass, safety, hygiene) need real footage to build and validate; stock per branch; native app for locked-screen alerts.

## Password reset without email (done, 2026-12-07)

Found in the gap check: with email off, nobody could recover a forgotten password, and "Forgot password" still made a
reset link that a live server wrote to its log.

- [x] Managers make a one-time reset link (24 hours) for their staff from Staff → ⋯ → Password reset link, to copy or
  send on WhatsApp; the owner also for managers. Never for the owner, never for yourself, never for an account that
  also belongs to another restaurant (migration 0024: `app.user_other_tenants`). Audited.
- [x] Platform admins make an owner's reset link from `/admin` with a note of how they checked who it is; audited in
  that restaurant's log (`app.tenant_owner`).
- [x] With email off on a live server, Forgot password makes no link and tells staff to ask their manager and owners
  to contact support (`DC_SUPPORT_CONTACT`). Staff invites say "Send this link" instead of claiming an email was sent.
- [x] A live server without SMTP never logs email contents; a delivered reset email keeps no link in the outbox, and
  migration 0024 removed the ones already there.
- [x] Tests: 6 API tests (hand-over and sign-out, who may reset whom, shared accounts refused, owner link by platform
  admin with audit, live server without email, no link kept after delivery) and a browser flow (manager to waiter).

