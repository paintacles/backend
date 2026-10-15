# Fulfillment — `/api/v1/fulfillment`

Provider executions gated on confirmed payment (`assert_paid` — no payment,
no provider call, no partial rows). Routing is idempotent per order.
Provider quirks live in adapters; core only speaks the port.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/orders/{id}/route` | admin | — | 201 fulfillment (reconciled immediately) | 404 `order_not_found`, 409 `route_not_allowed`/`order_not_paid`/`unroutable` |
| POST | `/orders/{id}/cancel` | admin | — | 200 cancelled (pre-ship only) | 404 `fulfillment_not_found`, 409 `cancel_not_allowed`, 409 `provider_cancel_failed` |
| GET | `/orders/{id}` | customer (owner) | — | 200 fulfillment + tracking | 404 |
| PUT | `/variant-map` | admin | `{variant_id, provider, provider_variant_id, print_files}` | 200 mapping (upsert) | 403 |

Fulfillment machine: `created → routed → fulfilled → shipped → delivered`
(`cancelled` terminal). Provider reports only move along the allow-list;
unknown or out-of-order states are recorded with raw payloads, never
applied. Tracking implies at least `shipped`. Missing variant mappings and
missing print files block routing loudly (409 `unroutable`).

**What gets printed.** The artwork frozen onto each order line at checkout is
what the provider receives, with fresh 24-hour download URLs signed at routing
time from the immutable storage key. Replacing a variant's artwork or editing
its `print_files` later never changes an order already sold. A line that never
had artwork falls back to the mapping's `print_files`. Each routing records
which source was used per line in the fulfillment's `raw.files_source`
(`snapshot` or `map`). A variant must have a mapping with print files (or the
`test` provider) before its product can be published; see catalog.md.
