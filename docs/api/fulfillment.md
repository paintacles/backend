# Fulfillment — `/api/v1/fulfillment`

Provider executions gated on confirmed payment (`assert_paid` — no payment,
no provider call, no partial rows). Routing is idempotent per order.
Provider quirks live in adapters; core only speaks the port.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/orders/{id}/route?confirm_early_release=` | admin | — | 201 fulfillment (reconciled immediately) | 404 `order_not_found`, 409 `route_not_allowed`/`order_not_paid`/`unroutable`/`hold_active` |
| POST | `/orders/{id}/cancel` | admin | — | 200 cancelled (pre-ship only) | 404 `fulfillment_not_found`, 409 `cancel_not_allowed`, 409 `provider_cancel_failed` |
| GET | `/orders/{id}` | customer (owner) | — | 200 `{id, order_id, provider, provider_order_id, status, tracking_number, tracking_url, carrier, created_at, updated_at}`. Tracking fields and `carrier` are null until the provider ships | 404 |
| PUT | `/variant-map` | admin | `{variant_id, provider, provider_variant_id, print_files, provider_refs?}` | 200 mapping (upsert; `provider_refs` is kept unless sent) | 403 |

Fulfillment machine: `created → routed → fulfilled → shipped → delivered`
(`cancelled` terminal). Provider reports only move along the allow-list;
unknown or out-of-order states are recorded with raw payloads, never
applied. Tracking implies at least `shipped`. Missing variant mappings and
missing print files block routing loudly (409 `unroutable`).

**What gets printed is frozen at checkout.** When the order is created, each
line records the provider variant id and the print-file URLs from the variant
mapping (`order_print_files`). Routing uses those: editing the mapping later never
changes what an order already sold will print. Product artwork (catalog.md) is
product information only and is never read here or at checkout.

Only what was **missing** at checkout can be supplied afterwards. A paid order
whose line had no mapping for the order's provider, or no print files, would
otherwise be unfulfillable, so the live mapping may fill in exactly the missing
part (never override what was frozen) and the order is then routed. A line that
is still missing something is refused (409 `unroutable`) and nothing is sent to
the provider. Each routing records the source per line in the fulfillment's
`raw.files_source`: `map_snapshot` (mapping
as it was at checkout), `map_completed` (frozen, with a missing part supplied
later) or `map_live` (nothing was frozen at checkout, so the live mapping supplies it; it can only
use the live mapping). A variant must have a mapping with print files (or the
`test` provider) before its product can be published; see catalog.md.

## Provider refs (Printify order lines)

Printify accepts an order line only in a documented shape: with print files,
`print_provider_id` + `blueprint_id` + `variant_id` + `print_areas{position: url}`;
without them, `product_id` + `variant_id`. The mapping therefore carries
`provider_refs` (`product_id`, `blueprint_id`, `print_provider_id`, `print_positions`).
The Printify sync writes them on import and on every refresh (never touching
`print_files`), checkout freezes them onto each order line with the print files, and
the files map onto `print_positions` in order. A line whose refs are missing or do not
fit its files is refused before any request is sent (409 `unroutable`, the message
names the line and what is missing) and the order stays paid.

A mapping gets its `provider_refs` when its product is imported or refreshed
(`POST /admin/sync/printify/products/{id}/refresh`); without them routing is refused with
409 `unroutable`.

## Production hold

A paid order is not routed until `fulfillment_release_at` (set when payment is confirmed; 60
minutes by default). The release is automatic (see ops.md). `POST /orders/{id}/route` by an admin
before that time answers `409 hold_active` with `meta.release_at`; send
`?confirm_early_release=true` to release it anyway, which is recorded on the order as
`hold_bypassed_by`. An order whose automatic release was handed to a person has no release time and is routed by hand.

`Fulfillment.raw.shipping` keeps what we quoted for shipping next to what Printify actually
charged; when Printify charged more, an operator alert `shipping.underquoted` is raised.
