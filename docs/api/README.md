# Paintacles API — domain contracts

Base: `/api/v1`. Errors are always `{"error": {"code", "message", "field?", "meta?"}}`.
Lists are always `{items, total, page, page_size, pages}`.
Mutating checkout/payment routes require `Idempotency-Key` semantics (see orders).
Timestamps (`created_at`, `updated_at` and the other `*_at` fields) are ISO 8601 UTC; every stored resource carries `created_at`, and `updated_at` where it can change.

`openapi.json` at the repo root is the machine-readable contract (every route, parameter and schema). It is generated from the code with `python scripts/export_openapi.py`, and a test fails when the committed file is stale. The domain docs below say what the schema cannot: who may call a route, error codes, side effects and rules.

Every domain doc has the same layout: Overview, Base URL, Authentication, Headers, Routes (one `###` section per route with its request, response, status codes and error codes), Error Codes, Changelog, then Behavior Notes. Route paths are relative to the doc's Base URL. A test fails when a route has no section or a section lacks one of those parts.

Two unversioned probes sit outside `/api/v1`: `GET /health` answers `{"status": "ok"}` while the process is up, and `GET /ready` answers `{"status": "ready"}` once it can reach the database, `503 {"status": "not_ready"}` otherwise. Neither needs authentication.

| Domain | Doc |
| --- | --- |
| catalog | [catalog.md](catalog.md) — products, variants, images, artwork, collections, search, recommendations |
| customers | [customers.md](customers.md) — register/login, profile, addresses |
| orders | [orders.md](orders.md) — carts, idempotent checkout, tracking, cancel |
| promotions | [promotions.md](promotions.md): discount codes, the coupons customers hold, the cost floor, admin CRUD, qualified rewards, hidden finds |
| payments | [payments.md](payments.md) — card pay (3DS/PIN/OTP), async refunds with reasons, ledger |
| billing | [billing.md](billing.md) — saved cards, invoices, credit notes |
| inventory | [inventory.md](inventory.md) — provider locations, levels, availability |
| fulfillment | [fulfillment.md](fulfillment.md) — routing, variant maps, cancel |
| webhooks | [webhooks.md](webhooks.md) — provider ingestion, claims, events |
| admin | [admin.md](admin.md) — review queue, overrides, force actions, Printify sync |
| admin-auth | [admin-auth.md](admin-auth.md): invite-only admin accounts, sign-in with authenticator, team, audit log |
| wishlist | [wishlist.md](wishlist.md): saved variants, move to cart with spec confirmation, the weekly back-in-stock email |
| quotes | [quotes.md](quotes.md): assisted-sales requests for custom variant personalisation and bulk volume orders |
| reviews | [reviews.md](reviews.md): verified-buyer reviews and ratings, the 60 day window, the one edit, moderation, store replies |
| analytics | [analytics.md](analytics.md): anonymous insights for admins (sales by collection, orders and refunds, ship and delivery days, visits by device and country) and the public visit beacon |
| account | [account.md](account.md): export all data, delete the account |
| meta | [meta.md](meta.md) — countries (with address rules) and currencies for forms |
| ops | [ops.md](ops.md) — serverless cron surface (task pull + sweeps) |
| notify | [notify.md](notify.md): every email we send, customer email controls, bounce and complaint handling |

## Deployment notes

**Orders, holds, money.** `ORDER_HOLD_MINUTES` (default 60, 0 to 1440) is how long a paid order
waits before it goes to print; customers can cancel for an automatic full refund meanwhile.
`FX_MAX_AGE_HOURS` (72) is how old an admin-set rate may be before its currency is unavailable.
`SHIPPING_MARKUP_PERCENT` (20) is added to Printify's shipping price; `SHIPPING_MAX_AGE_HOURS` (72)
bounds the saved-rates fallback; `SHIPPING_QUOTE_TIMEOUT_SECONDS` (3) and
`SHIPPING_QUOTE_CACHE_SECONDS` (300) govern the live lookup; `FREE_SHIPPING_AT_USD_MINOR` (0 = off).
The app calls `api.printify.com` at quote and checkout time. Run the crons in ops.md, and in
serverless mode hit `/internal/tasks/pull` at least every minute.

**Bulk orders.** An admin can create an order for a buyer (`POST /admin/orders/bulk`). `BULK_MIN_UNITS`
(20, 2 to 1000) is where an order becomes `bulk`; `BULK_MAX_UNITS` (1000, 20 to 10000, never below the
minimum) is the most units in one order. `BULK_COST_TAX_PERCENT` (`US:6,DEFAULT:6`, each 0 to 30, `DEFAULT`
required, a bad value fails at boot) estimates the tax the print provider charges on an order's cost
and is part of the price floor: correct it from `bulk.observed.tax_charged` on real orders.
`BULK_BLOCKED_PRINT_PROVIDER_IDS` (`99`, Printify Choice) lists print providers a bulk order refuses.
`BULK_RETIRE_AFTER_DAYS` (7, 1 to 90) is how long after an order is fulfilled or cancelled its event
product and stored design file addresses are deleted by the daily `retire-event-products` sweep (see
ops.md). `BULK_PAYMENT_REMINDER_DAYS` (3, 1 to 60) is how long an admin-created order may stay unpaid before its buyer gets one reminder email (the daily `bulk-payment-reminders` sweep). Shipping on a bulk order must come from a live provider quote, so the app calls `api.printify.com`
when an admin quotes or creates one, and the print provider must be reachable for the sweep to finish.

**Promotions.** `PROMOTION_MAX_DAYS` (89; 1 to 89) is the longest any promotion may run: every promotion
needs an end date inside it. `CART_ABANDON_DAYS` (30) is how long a cart can sit untouched before the
daily sweep marks it abandoned. `REWARD_SETTLE_DAYS` (30; 0 to 365) is how long after delivery an order
counts toward a reward. `MIN_CHARGE_USD_MINOR` (50) is the least a discounted order's items may come to; `PROMOTION_HOLD_HOURS` (24; 1 to 168) is how long an unpaid order keeps its promotion place; `COMPANY_POSTAL_ADDRESS` is the one-line postal address in promotional email (required in production with Brevo). `CART_REMINDER_HOURS` (48; 1 to 720, always less than `CART_ABANDON_DAYS` in hours) is how long a
cart sits before its owner (if opted in) gets one reminder email. The sweeps are in ops.md.

**Accounts.** `FRONTEND_BASE_URL` is where emailed links point (required, https, outside local and
test; boot fails without it): the storefront must serve `/verify-email`, `/reset-password` and `/cart` (the cart reminder), the first two each reading
a `token` query parameter. `CUSTOMER_ACCESS_MINUTES` (15), `REFRESH_TOKEN_DAYS` (30),
`EMAIL_VERIFY_HOURS` (24) and `PASSWORD_RESET_MINUTES` (60) set the lifetimes.
`REQUIRE_VERIFIED_EMAIL` (default true) makes checkout wait for a confirmed email. The emails go through
the outbox like every other: they need the worker or `/internal/tasks/pull` running. A sent message
keeps its link in the outbox payload until the link expires, so the lifetimes are kept short.

**Environment and startup checks.** `ENV` is `production` (or `prod`), `staging`, `local` (or `dev`,
`development`) or `test`, case-insensitive; anything else stops the app starting, so a typo cannot
quietly switch the production guards off. In `ENV=production` the app **refuses to boot**, listing every
problem at once, when any of these is wrong: `SECRET_KEY` is missing, shorter than 32 characters or still
the `.env.example` placeholder; `DATABASE_URL` is missing or points at localhost; `PRINTIFY_WEBHOOK_SECRET`,
`PRINTIFY_API_TOKEN` or `PRINTIFY_SHOP_ID` is missing; `PRINTFUL_WEBHOOK_SECRET` is missing while
`PRINTFUL_API_TOKEN` is set; any `R2_*` setting is missing (or an R2 URL is not https); neither a worker
Redis (`TASK_BROKER_URL`) nor `TASK_PULL_SECRET` is set, or `TASK_PULL_SECRET` is a placeholder or short;
`CORS_ORIGINS` contains `*`; `ADMIN_ALLOWED_IPS` does not parse; `PAYMENT_PROVIDER` is `test` or
Flutterwave is incomplete; `FLUTTERWAVE_ENV` is `sandbox`; `NOTIFY_PROVIDER` is `test` (or `brevo` without
`BREVO_API_KEY` and `BREVO_SENDER_EMAIL`); `FRONTEND_BASE_URL` is missing or not https; or
`PII_ENCRYPTION_KEYS` is missing. Everywhere else the same problems are logged as warnings
(`boot check (...)`) and the app starts, so a dev box does not need every integration. The worker runs
the same check. `FLUTTERWAVE_ENV` pairs with `ENV`: `sandbox` (or `dev`) with local, staging and test,
`production` (or `prod`) with `ENV=production`; production credentials on any other `ENV` boot with a
warning because they move real money. Email matters more than it looks: sign-up confirmation and password
reset links travel by email, so a silent test sink would lock every new customer out of checkout.
A `.env` beside the project is read at startup (`core/env_file.py`), filling only variables the platform
or the shell did not set. When the environment says `ENV=production` the file is not opened at all, so
deployment variables are the only source there; elsewhere `PAINT_DOTENV=false` turns it off (the test
suite does).

**Request size.** Bodies over 1 MiB are refused before they are read: `413` with the usual envelope,
`error.code: "payload_too_large"` and `error.meta.max_bytes`. Webhooks allow 256 KiB, and a direct artwork
upload (a variant's or a product's) 12 MiB (a 10 MiB file plus framing; bigger files use the upload grant,
which sends them straight to storage). A body that lies about its length, or streams with none, is stopped when it crosses the limit.

**Unhandled errors.** An exception the code did not handle is answered with `500` and the usual
envelope, `error.code: "internal_error"`, and `Cache-Control: no-store`. It passes through the same layers
as every other reply, so it carries the CORS headers and `X-Request-ID` (quote that id when reporting
it). Before this, such a failure was a plain-text `500` without CORS headers, which a browser cannot
read and reports as a lost connection (`fetch` rejects), so a client could not tell a crash from being
offline. Do not retry automatically. A failure of the platform itself (a function timeout or running out
of memory) happens outside the app and can still arrive without the envelope.

**Frontend previews against live data.** `CORS_ORIGINS` is the list of browser origins that may call the
API, and a preview deploy's host changes with every build, so it cannot be listed ahead of time. Setting
`CORS_ALLOW_REGEX=true` and `CORS_ORIGIN_REGEX` to a pattern for the whole origin (matched in full, dots
escaped) admits them as well, in every environment including production. In production the pattern must
start with `https://`, and every boot logs a warning that previews now reach live data (including real
orders and payments, so test with care). A pattern that also matches a stranger's host, or any shared
hosting domain (`pages.dev`, `vercel.app`, `workers.dev`, `netlify.app`, `github.io`, `onrender.com`),
is refused and the app does not start. Example for a Cloudflare Pages project:
`https://[a-z0-9-]+\.your-project\.pages\.dev`.

**Admin console.** `ADMIN_BASE_URL` is where invitation, authenticator and password-reset links point
(default `{FRONTEND_BASE_URL}/admin`). `ADMIN_ACCESS_MINUTES` (15), `ADMIN_SESSION_HOURS` (12) and
`ADMIN_INVITE_HOURS` (72) set the lifetimes. Create the first owner once with
`scripts/create_first_admin.py` (admin-auth.md); everyone else is invited.

**PII encryption.** `PII_ENCRYPTION_KEYS` is a comma-separated key ring of `id:base64-32-byte-key`
entries. The first key encrypts, every key decrypts. Required outside local/test (boot fails
without it). To rotate: prepend a new key, deploy, keep the old key until no row uses it, then remove
it. Losing every key makes stored phones unrecoverable.

**Client IP and rate limits.** Limits are keyed by caller address. The card routes
(`POST /payments/orders/{id}/pay` and `POST /payments/{id}/authorize`) are limited per customer (10 a
minute, one allowance across both routes and every order, not one per URL) and also per caller address
(30 a minute). The per-address limit only counts once `TRUSTED_PROXY_HEADER` is set, because without it
every customer shares the gateway's address. Behind a proxy, CDN or serverless gateway the socket address is
the gateway's, so every caller would share one bucket. Set
`TRUSTED_PROXY_HEADER` to the header your edge writes (`X-Forwarded-For`,
`CF-Connecting-IP`, `X-Real-IP`) and, for a header that appends one entry per
hop, `TRUSTED_PROXY_HOPS` to the number of trusted proxies in front of the app
(default 1). The address is read that many entries from the right, so entries a
client prepended are ignored. It is **off by default** because trusting a
header nobody sets would let any caller choose their own bucket; an unset,
empty or unparseable header falls back to the socket address. On Vercel set
`TRUSTED_PROXY_HEADER=X-Forwarded-For` (Vercel overwrites it with the real client
address, so callers cannot forge it).

**Where rate-limit counters live.** By default in each process's memory. That is
exact on one long-lived server but only approximate on serverless, where every
instance counts on its own and instances come and go (a caller spread across
instances is barely limited). Point the app at Redis and the sensitive surfaces
(`auth`, `checkout`, `card`, `webhooks`) count in Redis, shared by every instance.

**One setting is enough:** set `TASK_BROKER_URL` to your Upstash connection string
(`rediss://default:<password>@<host>:6379` from the database page, **not** the REST
URL or REST token) and the rate limits use it too. `RATE_LIMIT_STORAGE_URI` is only
for pointing the limits at a *different* Redis, or `memory://` to force per-process
counters; when set to a *different* Redis it wins. If it names the same Redis as
`TASK_BROKER_URL` (spelling differences such as host case, a trailing slash or an
omitted `:6379` and `/0` do not count) the two are treated as one. A
`TASK_BROKER_URL` that points at localhost (the `.env.example` default) is ignored
for this, since local memory is already exact. The queue and the limiter still open
their own connections to that Redis (one is async, one is sync, so they cannot share
a pool); that costs an idle connection, not extra commands.
Keys are prefixed `paintacles-rl`, so sharing the queue's database is safe. The app
logs which variable it used (never the URL) at startup.

- The high-volume `default` surface (storefront reads) stays in memory on purpose:
  it blunts abuse and does not need to be exact, and a Redis round trip on every
  read is not worth it. Each limited request on a shared surface costs a few
  Redis commands, which matters for Upstash's command-based pricing.
- Redis trouble does not take the shop down. Connections time out after one
  second, the limiter falls back to per-instance memory, and it goes back to Redis
  by itself once it answers again (it re-probes on a 1s, 2s, 4s ... backoff, capped
  near 32s).
- Pick the Upstash region closest to your Vercel functions: each limited request
  waits for one Redis round trip.
- With no non-local Redis configured nothing changes (all counters in memory). In
  production the app logs a warning at startup saying so.

**Storage.** `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY`, `R2_SECRET_KEY` and
`R2_PUBLIC_BASE`. Add a lifecycle rule expiring the `uploads/` prefix (for
example after one day) as a backstop for abandoned direct uploads. The
account's CopyObject must honor `x-amz-copy-source-if-match` (R2 does): finalize
relies on it to refuse a file swapped after it was checked.

**Resized images.** Product images are resized to WebP at `IMAGE_RENDITION_WIDTHS` (default
`320,640,1024,1600`) by a worker and stored in R2 (needs `R2_*` and `R2_PUBLIC_BASE`). `IMAGE_MAX_SOURCE_BYTES`
(25 MiB) and `IMAGE_MAX_PIXELS` (20 million) bound what is fetched and decoded. Put Printify's mockup host in
`IMAGE_HOST_ALLOWLIST`, or imported mockups are not resized. Pillow is a runtime dependency.

**Artwork and images.** `ARTWORK_MIN_PIXELS` (default 1000) and
`ARTWORK_MAX_PIXELS` (default 30000) bound artwork size. `IMAGE_HOST_ALLOWLIST`
(comma-separated hosts) plus the host of `R2_PUBLIC_BASE` are the only hosts a
product image URL may use; with neither set every image URL is rejected. Printify design files (print artwork) come from a different
host, so the sync checks them against `ARTWORK_HOST_ALLOWLIST` instead (default: Printify's storage bucket,
`pfy-prod-image-storage.s3.us-east-2.amazonaws.com`). A file from any other host is not downloaded; it
is counted in the sync report's `artwork_failed`. Downloads never follow redirects.

## Changelog

### 2026-10-17 (hardening)

Production refuses to boot misconfigured (see Environment and startup checks); request bodies are capped
(`413 payload_too_large`); Printful webhooks now carry their secret as `/webhooks/printful/{token}` (the `?token=` form is refused; repoint the URL in Printful); direct refunds and closing a review as handled
externally are owner-only (`403 owner_required`); the customer payment response no longer has
`provider_ref`; artwork is a product's print files only (per position, product info, never checkout or
fulfillment): `POST /variants/{id}/artwork`, `GET /orders/{id}/artwork` and `variant_id` on upload grants
are gone, grants take `product_id` + `placement`, and direct uploads are 10 MiB (larger files use a grant); card routes are
limited per address as well as per customer; admin catalog writes leave specific audit rows. See
payments.md, catalog.md, webhooks.md.

### 2026-10-16

Multi-currency (USD, EUR, GBP, NGN), carts and price quote, onboarding with a required encrypted phone,
country-validated addresses (`/meta`), Printify live shipping with fallback, a production hold with
automatic refund on cancel, admin currency rates and customer lookup. See each domain's changelog.

### 2026-10-18

Admin accounts (invite-only, authenticator codes, audit log) and the cross-domain console routes. Admin
tokens can no longer be minted by hand. See admin-auth.md and admin.md.

### 2026-10-17 (account controls)

Preferences and marketing consent, email change confirmed through the new address, wrong-password lockout,
data export, account deletion, public cart preview and cart merge for carts built before sign-in. See
customers.md, account.md and orders.md.

### 2026-10-17

Account security: refresh tokens and logout, email confirmation with a welcome email, password
reset. See customers.md (breaking: access tokens are short-lived, clients must refresh).

**Reviews and wishlist.** `REVIEW_WINDOW_DAYS` (60) is how long after delivery a product can be
reviewed; `REVIEW_EDIT_DAYS` (14) how long the customer's single edit is available;
`REVIEW_REQUEST_DELAY_DAYS` (7) when the request email goes out; `REVIEW_REMINDER_DAY` (30, after the
request day and inside the window) when the one reminder goes out; `REVIEW_FILTER_MIN_COUNT` (3) how many
approved reviews a product needs before its rating counts for the search filter.
`WISHLIST_MAX_ITEMS` (100), `WISHLIST_DIGEST_MAX_ITEMS` (6), `WISHLIST_DIGEST_BATCH` (500) and
`WISHLIST_SPEC_TOKEN_MINUTES` (30) tune the wishlist. Run the three new crons in ops.md. Review and
wishlist emails link to `FRONTEND_BASE_URL` and carry unsubscribe links, so set `API_BASE_URL` and
`COMPANY_POSTAL_ADDRESS` in production. Blocked words for review checks live in
`shared/data/blocked_terms.txt`.
