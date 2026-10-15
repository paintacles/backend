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

**What gets printed is frozen at checkout.** When the order is created, each
line records the provider variant id and the print-file URLs from the variant
mapping (`order_print_files`), and the latest uploaded artwork for the variant.
Routing uses those: editing the mapping or uploading new artwork later never
changes what an order already sold will print. Uploaded artwork takes precedence
over mapped files, with fresh 24-hour download URLs signed at routing time from
the immutable storage key.

Only what was **missing** at checkout can be supplied afterwards. A paid order
whose line had no mapping for the order's provider, or no print files, would
otherwise be unfulfillable, so the live mapping may fill in exactly the missing
part (never override what was frozen) and the order is then routed. A line that
is still missing something is refused (409 `unroutable`) and nothing is sent to
the provider. Each routing records the source per line in the fulfillment's
`raw.files_source`: `snapshot` (frozen uploaded artwork), `map_snapshot` (mapping
as it was at checkout), `map_completed` (frozen, with a missing part supplied
later) or `map_legacy` (an order placed before snapshots existed, which can only
use the live mapping). A variant must have a mapping with print files (or the
`test` provider) before its product can be published; see catalog.md.
