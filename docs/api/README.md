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
empty or unparseable header falls back to the socket address.

**Storage.** `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY`, `R2_SECRET_KEY` and
`R2_PUBLIC_BASE`. Add a lifecycle rule expiring the `uploads/` prefix (for
example after one day) as a backstop for abandoned direct uploads. The
account's CopyObject must honor `x-amz-copy-source-if-match` (R2 does): finalize
relies on it to refuse a file swapped after it was checked.

**Artwork and images.** `ARTWORK_MIN_PIXELS` (default 1000) and
`ARTWORK_MAX_PIXELS` (default 30000) bound artwork size. `IMAGE_HOST_ALLOWLIST`
(comma-separated hosts) plus the host of `R2_PUBLIC_BASE` are the only hosts a
product image URL may use; with neither set every image URL is rejected.
