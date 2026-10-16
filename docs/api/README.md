# Paintacles API — domain contracts

Base: `/api/v1`. Errors are always `{"error": {"code", "message", "field?", "meta?"}}`.
Lists are always `{items, total, page, page_size, pages}`.
Mutating checkout/payment routes require `Idempotency-Key` semantics (see orders).

| Domain | Doc |
|---|---|
| catalog | [catalog.md](catalog.md) — products, variants, images, artwork, collections |
| customers | [customers.md](customers.md) — register/login, profile, addresses |
| orders | [orders.md](orders.md) — carts, idempotent checkout, tracking, cancel |
| payments | [payments.md](payments.md) — card pay (3DS/PIN/OTP), async refunds with reasons, ledger |
| billing | [billing.md](billing.md) — saved cards, invoices, credit notes |
| inventory | [inventory.md](inventory.md) — provider locations, levels, availability |
| fulfillment | [fulfillment.md](fulfillment.md) — routing, variant maps, cancel |
| webhooks | [webhooks.md](webhooks.md) — provider ingestion, claims, events |
| admin | [admin.md](admin.md) — review queue, overrides, force actions, Printify sync |
| ops | [ops.md](ops.md) — serverless cron surface (task pull + sweeps) |

## Deployment notes

**Client IP and rate limits.** Limits are keyed by caller address (per customer
on card routes). Behind a proxy, CDN or serverless gateway the socket address is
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

**Artwork and images.** `ARTWORK_MIN_PIXELS` (default 1000) and
`ARTWORK_MAX_PIXELS` (default 30000) bound artwork size. `IMAGE_HOST_ALLOWLIST`
(comma-separated hosts) plus the host of `R2_PUBLIC_BASE` are the only hosts a
product image URL may use; with neither set every image URL is rejected.
