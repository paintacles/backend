# Admin — `/api/v1/admin`

Human-in-the-loop operations. Every write needs a reason (≥ 10 chars) AND
`confirmed: true`, the admin role, and writes an actor-attributed order
event. There is no quiet admin path.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| GET | `/review-queue` | none | 200 `{items: [{kind, order_id?, product_id?, detail}]}` kinds: `stale_unpaid`, `paid_unrouted`, `refund_requested`, `payment_under_review`, `duplicate_charge`, `open_claim`, `fulfillment_created`, `price_drift`, `below_cost`, `held`, `auto_release`, `auto_release_ambiguous`, `shipping_underquoted`, `queue_truncated` (the payment kinds are decided in `docs/api/payments.md`) | 403 |
| POST | `/orders/{id}/override-total` | `{new_total_minor, reason, confirmed}` (pending-payment orders only) | 200 repriced order + adjustment event | 404, 409 `override_not_allowed`, 422 `unconfirmed`/short reason |
| POST | `/orders/{id}/force-fulfilled` | `{reason, confirmed}` (routed/shipped only) | 200 fulfilled + events | 404, 409 `illegal_transition`, 422 `unconfirmed` |
| POST | `/orders/{id}/cancel-after-route` | `{reason, confirmed}` | 200 cancelled fulfillment + event | 404, 409 `cancel_not_allowed`/`provider_cancel_failed`, 422 `unconfirmed` |

## Printify sync

Import once, then refresh on schedule/event. Every call needs `reason`
(≥ 10 chars) + `confirmed: true`. Reports return
`{product_id, slug, report}` with change counts — identical payloads report
`unchanged: true` with (almost) no writes. Retail `price_minor` never
follows the provider unless `sync.manage_price` is set; provider price is
always recorded as `provider_price_minor` (drift surfaces in `price_drift`
review items). `print_files` and local `listed`/title/status are never
touched by sync.

**Catalog money signals.** `price_drift` (retail differs from the provider's
price) and `below_cost` (retail is at or under the provider's production cost, so
every sale loses money) scan every non-archived product, not just the newest.
Each kind shows at most 200 items, newest first; if there are more, one
`queue_truncated` item says how many were left out. Every sync report also
carries `below_cost`, the number of listed variants currently priced at or
below cost, so a provider cost rise is visible the moment it is synced.

Sync validates a payload before writing anything, so a rejected sync leaves
the catalog exactly as it was. Enabled variants must have a positive price and
a non-empty, unique SKU (a missing provider price would otherwise import as a
free variant). A product the provider reports as deleted
(`is_deleted: true`) has every variant retired and its stock zeroed; if the
provider restores it, the next refresh re-enables them. A change of print
provider, blueprint, visibility or lock state counts as a content change.
Availability sync writes a level for every mapped SKU, so a variant that
goes dark immediately reads as zero stock.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| POST | `/sync/printify/import` | `{printify_product_id, reason, confirmed, mirror_images?}` | 200 report (`variants_imported`, `skipped_disabled`, `images_imported/mirrored`) | 404 `printify_product_not_found`, 409 `sync_conflict`, 422 `provider_payload_invalid`/`unconfirmed`, 503 `provider_unconfigured` |
| POST | `/sync/printify/products/{id}/refresh` | `{reason, confirmed, mirror_images?}` | 200 report (`variants_updated/added/retired`, `images_reconciled`) | 404, 409 `sync_conflict` (a new variant's SKU is taken), 422 `provider_payload_invalid`/`sync_not_linked`/`unconfirmed`, 503 |
| POST | `/sync/printify/products/{id}/availability` | `{reason, confirmed}` | 200 report (`flags_changed`, `levels_written`) — no content writes | 404, 422, 503 |

`mirror_images: true` copies new mockups to R2 (slow); default keeps the
Printify source URL with `images_meta` tracking what came from where.

## Currency rates

Non-USD prices are the USD price times a rate an admin sets. A currency with no rate, or one older
than `FX_MAX_AGE_HOURS` (72), is unavailable: its products read `currency_unavailable` and checkout
refuses it. Every change is audited with its reason.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| PUT | `/currency-rates/{currency}` | `{per_usd, round_step_minor?, reason, confirmed, allow_large_change?}` (`EUR`, `GBP`, `NGN`; `per_usd` is units of that currency per 1 USD, as a decimal string; `round_step_minor` is the smallest price step prices round up to, e.g. 50 for 0.50 EUR) | 200 rate | 409 `rate_change_too_large` (more than 25% from the previous rate unless `allow_large_change`), 422 `unsupported_currency`/`unconfirmed`/short reason |
| GET | `/currency-rates` | none | 200 rates with age and recent changes | 403 |

## Customers (support)

| Method | Path | Success | Errors |
|---|---|---|---|
| GET | `/customers?email=&page=&page_size=` | 200 paginated, email prefix search, phone masked (`+234••••5678`) | 403 |
| GET | `/customers/{id}` | 200 profile with the **full decrypted phone**. Each read is written to the customer access log (admin, time, field) | 404 `customer_not_found`, 403 |

## Held and failed releases

`held` review items are paid orders waiting out their production hold (informational: they release
on their own). `auto_release` is an order whose automatic release was skipped or failed and needs a
person; `auto_release_ambiguous` is one whose provider outcome is unknown (never retried
automatically, check the provider before routing by hand); `shipping_underquoted` is an order where
Printify charged more shipping than we quoted. See ops.md.
