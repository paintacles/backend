# Admin — `/api/v1/admin`

Human-in-the-loop operations. Every write needs a reason (≥ 10 chars) AND
`confirmed: true`, an admin session (sign in at `/admin/auth/login`, see admin-auth.md), and writes an
actor-attributed record (order event, ledger row or the admin audit log). There is no quiet admin path.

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
| POST | `/sync/printify/import` | `{printify_product_id, reason, confirmed, mirror_images?}` | 200 report (`variants_imported`, `skipped_disabled`, `images_imported/mirrored`, `artwork_fetched`, `artwork_failed`) | 404 `printify_product_not_found`, 409 `sync_conflict`, 422 `provider_payload_invalid`/`unconfirmed`, 503 `provider_unconfigured` |
| POST | `/sync/printify/products/{id}/refresh` | `{reason, confirmed, mirror_images?}` | 200 report (`variants_updated/added/retired`, `images_reconciled`, `artwork_fetched`, `artwork_failed`) | 404, 409 `sync_conflict` (a new variant's SKU is taken), 422 `provider_payload_invalid`/`sync_not_linked`/`unconfirmed`, 503 |
| POST | `/sync/printify/products/{id}/availability` | `{reason, confirmed}` | 200 report (`flags_changed`, `levels_written`) — no content writes | 404, 422, 503 |

Every sync report also carries `warnings`: what the sync did that an admin should know about (empty most of the
time). Today there is one kind, `highlight_removed`: a product on the store highlights (catalog.md, "Store
highlights") could no longer be bought after the sync, so it was taken off them. Each entry is
`{id, kind, product_id, product_title, position, message}`, and it is also saved to the log below.

`mirror_images: true` copies new mockups to R2 (slow); default keeps the
Printify source URL with `images_meta` tracking what came from where.

Import and refresh also fetch the design (print) files Printify placed on each print position
into our storage. `artwork_fetched` is the number of files stored; `artwork_failed` lists the
placements whose download failed (they stay flagged in `artwork_missing_placements` on the product
and are retried on the next refresh; the sync itself still succeeds). Both keys are absent when
the sync did not try (a refresh that found nothing changed and nothing missing, or a
provider-deleted product). A placement an admin uploaded to is never replaced. See catalog.md.

## Sync warnings

A log of what provider syncs did that needs attention, kept with read/unread so a team can work through it. Written
by the sync itself in the same transaction as the change it describes. Reading it needs the admin role; marking
entries read does not need a reason (it only moves the unread badge) but is audited.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| GET | `/sync-warnings?unread=&kind=&page=&page_size=` | none | 200 paginated, newest first | 401/403, 422 |
| GET | `/sync-warnings/unread-count` | none | 200 `{unread}` | 401/403 |
| POST | `/sync-warnings/{id}/read` | none | 200 the warning | 401/403, 404 `warning_not_found` |
| POST | `/sync-warnings/read` | `{ids: [...]}` (1 to 200) or `{all: true}`, exactly one | 200 `{marked}` | 401/403, 422 |

A warning is `{id, kind, source, product_id, product_title, message, details, created_at, read_at, read_by, unread}`.
`source` is the sync that raised it (`availability_sync` or `content_sync`). `product_id` becomes `null` if the product
is later deleted; `product_title` is a copy kept for that case. For `highlight_removed`, `details` holds the `position`
the product had and its `status`. `unread=true` lists only unread entries, `unread=false` only read ones, and `kind`
narrows to one sort of warning.

Marking is safe to repeat: an entry already read keeps its first `read_at` and `read_by`, unknown ids in a bulk call
are ignored, and `marked` counts only the entries that changed. Each call that changed something is audited as
`sync_warnings_marked_read` (`count`, and `all: true` for a mark-all). Read entries are deleted after
`SYNC_WARNING_RETENTION_DAYS` (default 180); **unread entries are never deleted** (ops.md).

## Currency rates

Non-USD prices are the USD price times a rate an admin sets. A currency with no rate, or one older
than `FX_MAX_AGE_HOURS` (72), is unavailable: its products read `currency_unavailable` and checkout
refuses it. Every change is audited with its reason.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| PUT | `/currency-rates/{currency}` | `{per_usd, round_step_minor?, reason, confirmed, allow_large_change?}` (`EUR`, `GBP`, `NGN`; `per_usd` is units of that currency per 1 USD, as a decimal string; `round_step_minor` is the smallest price step prices round up to, e.g. 50 for 0.50 EUR) | 200 rate | 409 `rate_change_too_large` (more than 25% from the previous rate unless `allow_large_change`), 422 `unsupported_currency`/`unconfirmed`/short reason |
| GET | `/currency-rates` | none | 200 `{rates, missing, recent_changes}`. `rates` holds `{currency, per_usd, round_step_minor, set_at, age_hours, fresh}` (`fresh` is false once `age_hours` passes `FX_MAX_AGE_HOURS`, and that currency stops being offered); `missing` lists supported currencies with no rate yet; `recent_changes` holds `{currency, old_per_usd (null for the first rate), new_per_usd, actor, reason, created_at}` | 403 |

## Customers (support)

| Method | Path | Success | Errors |
|---|---|---|---|
| GET | `/customers?email=&page=&page_size=` | 200 paginated, email prefix search. Item: `{id, email, first_name, last_name, phone_masked (like +234••••5678), preferred_currency, created_at}` | 403 |
| GET | `/customers/{id}` | 200 `{id, email, first_name, last_name, phone, preferred_currency, created_at, addresses: [{id, label, first_name, last_name, line1, line2, city, province, postal_code, country, phone, is_default}]}` with the **full decrypted phone**. Each read is written to the customer access log (admin, time, field) | 404 `customer_not_found`, 403 |

## Held and failed releases

`held` review items are paid orders waiting out their production hold (informational: they release
on their own). `auto_release` is an order whose automatic release was skipped or failed and needs a
person; `auto_release_ambiguous` is one whose provider outcome is unknown (never retried
automatically, check the provider before routing by hand); `shipping_underquoted` is an order where
Printify charged more shipping than we quoted. See ops.md.

## Console: orders, customers, dashboard, background jobs

Read routes need any admin; writes are reasoned + confirmed and audited.

| Method | Path | Body / query | Success | Errors |
|---|---|---|---|---|
| GET | `/orders` | `status_filter`, `email` (prefix), `number` (prefix), `since`, `until`, `page`, `page_size` | 200 paginated `{id, order_number, status, currency, total_minor, customer_id, customer_email, fulfillment_release_at, created_at}` | 422 `invalid_status` |
| GET | `/orders/{id}` | none | 200 everything: provider, full price breakdown, items with cost, the whole event ledger with actors, payments, refund requests, shipment, invoice number, and the recipient's phone (**that read is logged** against the customer) | 404 `order_not_found` |

Order detail fields: `items` hold `{sku, title, quantity, unit_minor, cost_minor, cost_currency}` (the cost fields are null until the provider cost is known); `payments` hold `{id, status, amount_minor, currency, provider, provider_ref (the gateway's reference, null before a charge exists), failure_code, created_at}`; `refund_requests` hold `{id, payment_id, amount_minor, reason, status, requested_by, decided_by, created_at}`; `shipment` is `{status, provider, provider_order_id, carrier, tracking_number, tracking_url}` or null before routing; `invoice_number` is null until an invoice exists.
| POST | `/orders/{id}/cancel` | `{reason, confirmed}` | 200 `{order_id, status}`. Unpaid or paid-and-not-yet-printing; a paid one is refunded in full automatically (same as the customer's cancel) | 404, 409 `order_in_production` (use the fulfillment cancel), 422 `unconfirmed` |
| POST | `/customers/{id}/sign-out` | `{reason, confirmed}` | 204. Ends every session | 404 `customer_not_found` |
| POST | `/customers/{id}/unlock` | `{reason, confirmed}` | 204. Lifts the wrong-password pause | 404 |
| POST | `/customers/{id}/confirm-email` | `{reason, confirmed}` | 204. Marks the email confirmed so they can check out | 404 |
| GET | `/dashboard?days=30` | `days` 1 to 365 | 200 `{window_days (the days used), orders_by_status, paid_total_minor_by_currency, new_customers, held_orders, paid_awaiting_release, open_refund_requests, open_payment_reviews, dead_letters, pending_tasks}` | 422 `invalid_days` |
| GET | `/ops/dead-letters?task=&page=` | none | 200 paginated `{id, task_name, dedupe_key, attempts, last_error, ...}` (payloads are never shown) | n/a |
| GET | `/ops/outbox` | none | 200 `{by_status, oldest_pending_at}` (a growing `pending` with an old `oldest_pending_at` means the worker or pull cron is not running) | n/a |
| POST | `/ops/dead-letters/{id}/dismiss` | `{reason, confirmed}` | 204 | 404 |
| POST | `/ops/dead-letters/{id}/replay` | `{reason, confirmed}` | 204. Queues a failed email again | 404, 409 `replay_unavailable`, 422 |
| GET | `/notify/suppressions?email=&page=` | none | 200 paginated `{id, email, reason, created_at}` | n/a |
| POST | `/notify/suppressions/{id}/lift` | `{reason, confirmed}` | 204. Allows mail to the address again | 404 `suppression_not_found`, 422 |

What an admin can do where, in one place: **catalog** (catalog.md: products, variants, artwork, collections,
Printify import/refresh), **orders** (above, plus override-total, force-fulfilled, cancel-after-route),
**fulfillment** (route, cancel, variant map), **payments** (refund requests, direct refunds, payment
reviews: payments.md; direct refunds and closing a review as handled externally are owner-only), **billing** (invoices and credit notes), **inventory** (sync), **webhooks** (claims
and processed events), **customers** (lookup with phone, the support actions above), **FX** (currency
rates), **team** (admin-auth.md), **ops** (dead letters, queue health, review queue).

### Changelog 2026-10-18

- New console routes above. Every admin route now needs a live admin session (admin-auth.md).

