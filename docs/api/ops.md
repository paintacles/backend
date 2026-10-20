# Ops — `/internal` (unversioned)

Serverless cron surface. Every route needs `X-Task-Secret: $TASK_PULL_SECRET`
(401 without it, 503 when unconfigured). These mirror the worker-mode taskiq
crons 1:1 — same run functions, inline execution.

| Worker cron | Serverless route | Schedule |
|---|---|---|
| `sync.reconcile_fulfillments` hourly | `POST /internal/tasks/pull` (queued rows) + `POST /internal/sync/reconcile-fulfillments` | hourly |
| `sync.printify_availability` every 15 min | `POST /internal/sync/printify-availability` | `*/15 * * * *` |
| `sync.reconcile_payments` every 10 min | `POST /internal/sync/reconcile-payments` | `*/10 * * * *` |
| `sync.release_held_orders` every 15 min (backstop) | `POST /internal/sync/release-held-orders` | `*/15 * * * *` |
| `sync.printify_shipping` daily | `POST /internal/sync/printify-shipping` | `0 3 * * *` |
| `sync.purge_outbox` daily | `POST /internal/sync/purge-outbox` | `0 4 * * *` |
| `sync.abandon_carts` daily | `POST /internal/sync/abandon-carts` | `30 4 * * *` |
| `sync.expire_promotions` daily | `POST /internal/sync/expire-promotions` | `45 4 * * *` |
| `sync.cart_reminders` every 30 min | `POST /internal/sync/cart-reminders` | `10,40 * * * *` |
| `sync.wishlist_digest` hourly, acts only Saturday 10:00 to 15:59 UTC | `POST /internal/sync/wishlist-digest` (call hourly) | `20 10-15 * * 6` |
| `sync.review_requests` daily | `POST /internal/sync/review-requests` | `30 9 * * *` |
| `sync.review_aggregates` daily | `POST /internal/sync/review-aggregates` | `15 4 * * *` |
| `sync.prune_visits` daily | `POST /internal/sync/prune-visits` | `40 4 * * *` |
| `sync.promotion_rewards` every 15 min | `POST /internal/sync/promotion-rewards` | `3,18,33,48 * * * *` |
| `sync.notify_health` hourly | `POST /internal/sync/notify-health` | `5 * * * *` |
| `catalog.image_renditions` every 10 min (backstop) | `POST /internal/sync/image-renditions` | `*/10 * * * *` |
| `catalog.recommendations_refresh` twice an hour | `POST /internal/sync/recommendations` | `7,37 * * * *` |

Example (cron-job.org / GitHub Actions / systemd — any external cron):

```bash
curl -XPOST https://YOUR_API/internal/sync/printify-availability \
  -H "X-Task-Secret: $TASK_PULL_SECRET"
```

Responses are the sweep reports (`{swept, flags_changed, levels_written,
failed, warnings}` / `{swept, advanced, failed}`). `warnings` lists the products the availability sweep took off the
store highlights because they could no longer be bought (each is also saved to the sync warnings log, admin.md). Per-item failures dead-letter to
`dead_letters`; rows never 500-loop the cron.

## Review emails and rating repair

`POST /internal/sync/review-requests` sends the one request email for orders delivered at least
`REVIEW_REQUEST_DELAY_DAYS` (7) ago and the one reminder at `REVIEW_REMINDER_DAY` (30), only for products
still unreviewed and inside their window. Each order is decided once, whether or not an email went out
(opted out, deleted account, everything reviewed). Report: `{review_requests, review_reminders, skipped}`.
`POST /internal/sync/review-aggregates` compares every product's rating counters with its approved
reviews and rewrites any that differ. Report: `{checked, repaired}`; anything above 0 repaired is worth a look.
Both are safe to run twice.
`POST /internal/sync/prune-visits` deletes anonymous analytics visit tallies from before the first of the
month 26 months back, one day at a time. Report: `{swept}` (tallies deleted); safe to run twice.

## Abandoned carts

`POST /internal/sync/abandon-carts` (worker mode: `sync.abandon_carts`, cron `30 4 * * *`; both run
`workers.tasks.sync.run_abandon_carts`) marks active carts with items that were last touched more
than `CART_ABANDON_DAYS` (default 30, 1 to 365) ago as `abandoned`. Report: `{abandoned}`. Nothing
is deleted and `updated_at` keeps the customer's last touch. The customer's next `POST /orders/carts`
reactivates the latest abandoned cart with its items.

## Expired promotions

`POST /internal/sync/expire-promotions` (worker mode: `sync.expire_promotions`, cron `45 4 * * *`; both run
`workers.tasks.sync.run_expire_promotions`) marks active promotions past their end `expired` and unused
coupons past theirs `expired`. Report: `{promotions_expired, coupons_expired}`. It changes status
only: nothing is deleted, and customers already see these as archived without waiting for it.

## Cart reminders

`POST /internal/sync/cart-reminders` (worker mode: `sync.cart_reminders`, cron `10,40 * * * *`; both
run `workers.tasks.sync.run_cart_reminders`) queues the one reminder email for each active cart that
has been untouched for `CART_REMINDER_HOURS` (default 48, 1 to 720, and always less than
`CART_ABANDON_DAYS` in hours) and not longer than that plus 72 hours. Report: `{cart_reminders}`.
Bounded to 100 carts a run and safe to run twice: the cart records `reminded_at`, taken with one
conditional update just before the email is queued (nothing is locked while carts are priced, and a
cart the customer touched in the meantime is skipped). Only emails actually queued are counted in
the report; a customer who cannot be mailed (suppressed address) is still marked, so the cart does
not come back every run. The email goes through the outbox, so the worker or `/internal/tasks/pull`
must be running.

## Promotion rewards

`POST /internal/sync/promotion-rewards` (worker mode: `sync.promotion_rewards`, cron
`3,18,33,48 * * * *`; both run `workers.tasks.sync.run_promotion_rewards`) does, in one bounded pass:
sends announcements of promotions that asked for one (a batch at a time), issues loyalty coupons to
customers who now qualify, hands out hidden finds to customers who met their rule, and sends
halfway and 48-hour reminders, and gives back the promotion places of orders left unpaid for
`PROMOTION_HOLD_HOURS` (promotions.md). Report: `{holds_released, announced, loyalty_issued, eggs_found, reminders}`. Safe to
run twice: a coupon and each email are recorded once per customer and stage. A large audience is
reached over several runs. `REWARD_SETTLE_DAYS` (default 30, 0 to 365) is how long after delivery an
order counts toward a reward. The emails go through the outbox, so the worker or `/internal/tasks/pull`
must be running.

## Payment reconcile sweep

`POST /internal/sync/reconcile-payments` (worker mode: taskiq task
`sync.reconcile_payments`, cron `*/10 * * * *`; both run
`workers.tasks.sync.run_reconcile_payments`). It is the backstop for lost
webhooks and unknown outcomes:

- charge attempts `initiated` > 2 min (looked up by reference; `abandoned` and
  failed after 10 min if the provider never saw them), `pending` /
  `requires_action` > 15 min (re-read from the provider; `requires_action`
  expires after 24 h);
- refunds `initiated` (the POST is replayed with the same idempotency key) or
  `pending` > 2 min (re-read);
- recently paid orders (last 7 days) missing an invoice.

Each item is locked per order with SKIP LOCKED and committed on its own, so a
sweep never blocks a webhook for long and a failing item is dead-lettered
(`payments.reconcile_*`) while the rest continue. Response:
`{charges_confirmed, charges_failed, charges_waiting, refunds_settled,
refunds_waiting, invoices_backfilled, skipped, errors}`.

Operator alerts (dead letters, task `payments.<kind>`): `charge_mismatch`,
`paid_order_not_payable` (refund needed), `invoice_failed`, `refund_failed`,
`refund_mismatch`, `credit_note_failed`, `customer_mapping_conflict`,
`duplicate_charge` (the customer was charged twice for one order; the duplicate attempt is recorded with status `duplicate`).

A `charge_mismatch` freezes that attempt (ledger status `mismatch`, evidence on the row) and
blocks new attempts on the order (`payment_under_review`) until an operator resolves it. Both
`charge_mismatch` and `duplicate_charge` open a **payment review** (`docs/api/payments.md`, payment
review desk): the operator refunds the captured charge through Paintacles or closes it as handled
externally. A refund the provider fails raises `refund_failed` and reopens the review.

Dead letters are upserted by (task, key) and safe under concurrent sweeps: an overlapping sweep
updates the row (attempts + 1) instead of failing.

## Production hold: how paid orders reach print

When payment is confirmed the order gets a `fulfillment_release_at` and a `fulfillment.release_order`
outbox row scheduled for that time (written in the payment's transaction, so a rolled-back payment
schedules nothing). The release itself:

- **Primary path:** the outbox row. In worker mode the relay (every minute) pumps due rows to
  taskiq; in serverless mode `POST /internal/tasks/pull` runs them. **Hit `/internal/tasks/pull`
  at least once a minute** or holds will end late.
- **Backstop:** `POST /internal/sync/release-held-orders` (or the taskiq cron) releases any order
  whose time has passed, in case a task was lost. Both call the same locked per-order function,
  so a second run on an already released or cancelled order does nothing.
- **What it will not do automatically:** an order with an open refund request or payment review, or
  whose routing rationale says no provider holds stock, is left for an admin (review queue).
  A failure where nothing was sent (missing provider ids, rate limited) retries with backoff
  (10 min, 20 min, ... capped at 6 h; dead letter `fulfillment.auto_release`). A failure whose
  outcome is unknown (a timeout after the request left) is **never** retried automatically,
  because a retry could create a second Printify order: the order is left for an admin
  (dead letter `fulfillment.auto_release_ambiguous`, review-queue item).

## Printify shipping rates

`sync.printify_shipping` refreshes Printify's published shipping rates for the products we sell,
a few `(blueprint, print provider)` pairs per run, least recently synced first (catalog calls are
limited to 60 a minute). These rates are the **fallback** when Printify cannot be asked for a live
quote, and are only used while younger than `SHIPPING_MAX_AGE_HOURS`. Importing a new product queues
one sync for it. Failures dead-letter as `shipping.sync` and rate limiting ends the batch quietly.

## Outbox and search-count retention

`sync.purge_outbox` is the daily clean-up of data that should not be kept. It deletes finished (`done`)
outbox rows older than 14 days, and the anonymous per-day search term counts older than
`SEARCH_LOG_RETENTION_DAYS` (default 90, 1 to 730), and sync warnings that were marked read more than
`SYNC_WARNING_RETENTION_DAYS` ago (default 180, 1 to 3650; unread warnings are never deleted). Its report is
`{"purged": n, "search_terms_purged": n, "sync_warnings_purged": n}`.
Outbox rows: They hold the rendered
emails, some with live links (confirm email, reset password) until those expire. Failed rows and dead
letters are left for an operator. When a customer deletes their account their finished email rows are
removed at once.

## Recommendations refresh

`catalog.recommendations_refresh` keeps product recommendations current (catalog.md, Recommendations). One run,
in order, each step bounded and safe to repeat:

1. **count**: newly paid orders, oldest first, up to 500. An order counts 24 hours after payment, and only if it
   is still paid, routed or fulfilled, so a quick cancel or refund never counts. A bookmark (`cursor_at`,
   `cursor_id`) moves in the same transaction as the counters, so no order is counted twice or lost.
2. **refunds**: approved refunds, oldest decision first, up to 500 a batch, are folded into each product's refund
   rate, once each (a second bookmark, `refund_cursor_at`/`refund_cursor_id`). A refund decided after the sale
   settled and before the count step has reached that sale waits, and the refunds behind it with it, so none is
   skipped. Products whose rate changed are re-judged at once.
3. **views**: the day's anonymous view counts are folded into the counters and deleted.
4. **trending**: the trending list is rebuilt when sales or views changed it, at most once an hour.
5. **similar**: up to 100 lists are recomputed: products with none, then those whose title or tags changed, then
   the longest unrefreshed (every list is rechecked about monthly, as a safety net). A recomputed product is also
   pushed into the lists of the products most like it, so a new product appears beside its neighbours at once. A
   list that takes more than 3 seconds to compute is stored empty (`slow` in the report). It reads
   the search index.
6. **guard**: once a day, the catalog's average refund rate is recomputed and every product with sales or refunds is
   re-judged against it, which also lets flags lift as evidence fades (catalog.md, Refund guard).
7. **prune**: once a day, counters untouched for two years are deleted.

Only one run works at a time: a run that finds another holding the bookmark returns
`{"skipped": "another refresh is running"}` at once, so the worker schedule and the serverless route can both
be on. An admin can force this work for a group of products (`POST /catalog/recommendations/refresh`, catalog.md): small
groups are rebuilt at once and large ones are put at the front of step 5's queue.

A step that fails is recorded as a dead letter (`catalog.recommendations_refresh`, key = the step name)
and shown under `failed` in the report; the other steps still run, and the next run tries again.
`GET /catalog/recommendations/status` (admin) shows how far orders are counted and what is waiting.

## Resized product images

Adding or importing images queues one `catalog.image_renditions` run (primary path); the */10 sweep is the
backstop. A run resizes up to 5 pending images (fetch, Pillow, upload to R2) and queues another run while any
are left. A transient failure (source 5xx or timeout, R2 trouble) is retried by later runs up to 5 times; a
source that can never work (wrong type, too large, host not allowed) is marked failed once. Failures show on the
image row (`rendition_status`, `rendition_error`), and `POST /catalog/products/{id}/images/renditions` resets
a product's images. In serverless mode each run resizes inline, so the pull request that executes it takes a
few seconds per image.

