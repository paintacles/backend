# Cron jobs guide

This guide explains the API's scheduled work to someone who has not read the backend. It covers what
runs, when, what each job does, what happens if it stops, and how to tell a healthy result from a
worrying one. The exact request contract for each route is in `docs/api/ops.md`; the machine-readable
list is `jobs.json`.

## 1. What the cron is, and why it exists

Paintacles is a web shop. Besides answering requests from the storefront, the backend has jobs that
must happen on a clock: send the email that was queued a minute ago, release a paid order to print
once its hold has passed, re-check a payment whose webhook never arrived, tidy old data.

A normal server would run a worker process for this. The API is deployed on Vercel, which is
serverless: it only runs while answering a request, so there is no process to keep a worker alive.
Instead the backend exposes **routes** that do one job each, and something outside has to call them
on time. That something is the cron Worker (the `paintacles/cron` repo, a Cloudflare Worker). It is
only a clock: it knows when each route is due and calls it. All the real work happens inside the API.

## 2. How every call works

- **Method and path:** each job is one HTTP request, `POST /internal/...` (or `GET` for the two
  health probes). The list is in section 4 and `jobs.json`.
- **Authentication:** the `/internal/*` routes need the header `X-Task-Secret: <TASK_PULL_SECRET>`.
  It must be the same value the API has in its `TASK_PULL_SECRET` setting. A missing or wrong secret
  is `401`; if the API has no secret configured at all, every `/internal/*` route answers `503`. The
  two probes (`/health`, `/ready`) are public and take no secret.
- **No body:** the requests have no body and no query string.
- **Response:** `200` with a small JSON report of what the run did (counts). The cron does not need
  the body. The numbers are for people (section 5 says what they mean).
- **Rate limit:** 200 calls a minute per route. The cron makes far fewer.
- **Safe to run twice:** every sweep is idempotent. Calling one twice, or two overlapping, does not
  double-send emails or double-charge anything. This is why the cron never retries a failed call:
  the next scheduled call does the work anyway.
- **Failures do not loop:** if one item inside a sweep fails, it is recorded as a "dead letter" (a row
  for an operator to look at) and the rest of the sweep carries on. A sweep returning `200` with a
  non-zero `failed` count is normal and not a reason to retry.
- **Time:** all schedules are in **UTC**.
- **How long calls take:** a sweep runs its work inline inside the request, so a call can take
  seconds. Some are slow by design: resizing images takes a few seconds per image, and the pull may
  run up to 10 tasks. Do not give the call a very short timeout.

### Status codes you can see

| Code | Meaning | What to do |
|---|---|---|
| `200` | The job ran. | Nothing. |
| `401` | `X-Task-Secret` is missing or wrong. | Fix the secret in the cron's settings. Every job will fail until then. |
| `503` | The API has no `TASK_PULL_SECRET`. | Set it on the API. Also what a probe returns if the API cannot reach its database (`/ready`). |
| `429` | Rate limited. | Back off. Should not happen at normal schedules. |
| `500` | Unexpected error in the API. | Look at the API's error reports. The next call tries again. |

## 3. Words used in this guide

- **Sweep:** a job that looks for work that is due or needs repair and does a bounded amount of it per call.
- **Backstop:** a sweep that repeats something the system already does another way, in case that
  other way failed (for example a lost webhook). Backstops are the safety net.
- **Outbox:** a table of work waiting to be done, mostly emails, "release this order" and "answer this
  publish request" tasks. Things that happen in the API (a payment confirmed, an account created)
  write a row here instead of doing the slow work right then. **`/internal/tasks/pull` is what actually runs those rows.**
- **Webhook:** a message another service (the payment provider, the print supplier) sends us when
  something happened. They can be lost or late, so there are sweeps that ask instead.
- **Production hold:** a paid order waits a set time (`ORDER_HOLD_MINUTES`, 60 by default) before it
  is sent to the print supplier, so the customer can cancel for an automatic full refund.
- **Dead letter:** a record of a failed item, kept for an operator. Never retried in a loop.
- **Fulfilment:** getting the product printed and shipped by the print supplier.
- **Reconcile:** compare what we have recorded with what another system says, and fix differences.
- **Rendition:** a resized copy of a product image.

## 4. The jobs at a glance

"If it stops" is the honest consequence of the job not running for a while.

| Job id | Group | Schedule (UTC) | Importance | If it stops |
|---|---|---|---|---|
| `tasks-pull` | Core | every minute | **Critical** | No queued email is sent; paid orders are not released to print on time; products published from the print supplier's dashboard stay locked there; owners are not reminded of waiting gifts; gift recipients' addresses stay on orders past their keep period. |
| `health` | Health | every 5 min | Monitoring | Nothing breaks; you lose the "is the API up" signal. |
| `ready` | Health | every 5 min | Monitoring | Nothing breaks; you lose the "can it reach its database" signal. |
| `release-held-orders` | Orders and fulfilment | every 15 min | **Critical** (backstop) | A lost release task leaves a paid order unprinted. |
| `reconcile-payments` | Payments | every 10 min | **Critical** (backstop) | A lost payment webhook leaves a paid order looking unpaid. |
| `reconcile-fulfillments` | Orders and fulfilment | hourly, at :00 | High (backstop) | Order status stops advancing when a supplier webhook is lost. |
| `retire-event-products` | Orders and fulfilment | daily 05:20 | Medium | Event products and their design file addresses are kept past the days customers were told, so the "we do not keep your designs" promise stops being true. |
| `printify-availability` | Orders and fulfilment | every 15 min | High | Products that can no longer be bought stay on the storefront highlights. |
| `printify-shipping` | Orders and fulfilment | daily 03:00 | Medium | Shipping rate fallback goes stale (only matters when live quotes fail). |
| `image-renditions` | Catalog | every 10 min (backstop) | Medium | New product images stay unresized. |
| `recommendations` | Catalog | at :07 and :37 | Medium | "You may also like" and trending go stale. |
| `promotion-rewards` | Customer messages | at :03, :18, :33, :48 | Medium | Promotion emails, loyalty coupons and lapsed order holds are delayed. |
| `cart-reminders` | Customer messages | at :10 and :40 | Low | Customers stop getting the one cart reminder. |
| `bulk-payment-reminders` | Customer messages | daily 17:40 | Low | Buyers of unpaid admin-created orders get no reminder. |
| `notify-health` | Customer messages | hourly, at :05 | Medium | Failing email goes unnoticed. |
| `abandon-carts` | Customer messages | daily 04:30 | Low | Carts are not marked abandoned, and the gift recipient addresses on them are kept. |
| `review-requests` | Customer messages | daily 09:30 | Low | Review request emails are not sent. |
| `review-aggregates` | Customer messages | daily 04:15 | Low | A wrong rating counter is not repaired. |
| `wishlist-digest` | Customer messages | Saturdays, :20 past each hour 10 to 15 | Low | The weekly back-in-stock email is skipped. |
| `expire-promotions` | Customer messages | daily 04:45 | Low | Ended promotions keep an "active" status (customers already see them as archived). |
| `purge-outbox` | Maintenance | daily 04:00 | Low | Old data piles up, and gift recipient addresses are kept past their 90-day audit period; nothing breaks quickly. |
| `prune-visits` | Maintenance | daily 04:40 | Low | Old visit tallies are kept longer than the retention window. |

**If the cron budget ever has to be cut, keep these three:** `tasks-pull`, `release-held-orders`,
`reconcile-payments`. They are the ones that touch money and orders.

## 5. Each job in detail

For every job: the request is `POST /internal/sync/<id>` unless stated, with `X-Task-Secret`.

### Core

#### `tasks-pull`: run due background tasks
- **Request:** `POST /internal/tasks/pull`. Every minute.
- **What it does:** takes up to 10 due rows from the outbox and runs them right there: sends queued
  emails, releases paid orders whose hold has ended, answers publish requests from the print
  supplier's dashboard (importing the product and confirming the listing), kicks off syncs. Rows that
  are not yet due wait.
  It also runs the per-gift tasks, which have no schedule of their own:
  - `gift.remind_owner`: emails the owners about a gift order still waiting for them a few hours
    after its refund hold ended (outcome `sent`, `noop`, or `skipped` when no owner address could
    be written to). While the order still waits it queues the next reminder a few hours later, up
    to 4 in all (`GIFT_REMINDER_MAX`), then stops.
  - `gift.recipient_check_in`: sends a gift's recipient their one email a day after delivery, then
    moves their address off the order into its 90-day audit record.
  - `gift.forget_recipient_email`: moves a recipient's address that was never used off the order
    (into the same audit record) once its keep period ends. If `tasks-pull` stops, addresses stay on
    orders past that date.
- **Why every minute:** the production hold ends at an exact minute and customers expect emails
  quickly. Calling it less often makes holds end late.
- **Response:** `{"executed": 3, "failed": 0}`. `executed` is how many tasks ran; `failed` how many
  failed and were rescheduled or dead-lettered. `executed: 0` is the normal quiet-minute answer.
- **Worker-mode equivalent:** the outbox relay (`relay_outbox`), which pumps due rows to the queue.
- **Worrying:** `failed` staying above 0 for many minutes, or a `401`/`503`.

### Health

#### `health`: liveness probe
- **Request:** `GET /health`, no secret. Every 5 minutes.
- **What it does:** answers `{"status": "ok"}` while the API process is up. Touches nothing else.
- **Worrying:** any non-200 or a timeout means the API itself is down.

#### `ready`: readiness probe
- **Request:** `GET /ready`, no secret. Every 5 minutes.
- **What it does:** answers only if the API can reach its database.
- **Worrying:** `503` with `health` still fine means the API is up but the database is not
  reachable (credentials, the database host, or its connection limit).

### Orders and fulfilment

#### `release-held-orders`: send held paid orders to print
- **Primary path:** when an order is paid, a "release this order" row goes to the outbox for the end
  of the hold, and `tasks-pull` runs it. **This sweep is the backstop** that releases any order whose
  hold has passed in case that row was lost. Both use the same per-order function, so running both
  never double-sends.
- **Gift orders are skipped.** A paid gift order is never sent automatically: the owner types its
  message into the supplier's dashboard and sends it by hand. A paid gift order still unsent after
  its hold is expected, not a fault of this sweep; `tasks-pull` reminds the owner about it.
- **Response:** `{"examined": N, "released": n, "left_for_admin": n, ...}`: one count per outcome.
- **What it will not do on its own:** an order with an open refund request or payment review, or one
  that no provider can stock, is left for an admin. A failure where nothing was sent retries with
  backoff. A failure where the outcome is unknown (a timeout after the request left) is never
  retried, because a retry could create a second print order; an admin decides.
- **Worrying:** a steadily rising `left_for_admin`, or non-gift orders still held long after their hold.

#### `reconcile-fulfillments`: catch up on fulfilment status
- **What it does:** asks the print supplier about fulfilments that are not finished and advances our
  record when the supplier has moved on without a webhook reaching us.
- **Response:** `{"swept": 4, "advanced": 1, "failed": 0}`. `advanced > 0` just means a webhook was
  missed and this repaired it.
- **Worrying:** `failed` above 0 repeatedly.

#### `retire-event-products`: delete custom designs after the event
- **What it does:** for each admin-created order (bulk or event order) that was fulfilled or
  cancelled at least `BULK_RETIRE_AFTER_DAYS` (7) days ago, deletes its event product here and at the
  print supplier, and empties the design file addresses stored for the order's lines. The order
  itself stays: its item titles, quantities and prices are the record of the sale.
- **Safe to repeat:** an order is done once it has a `retired_at`. A supplier that does not answer
  leaves the product in place and the next run finishes it; a product the supplier no longer has
  counts as done. At most 10 orders a run, oldest first, one failing order never stops the rest.
- **What it leaves alone:** an order with an open refund request or a refund still in flight, a
  product another unfinished order or a cart still uses, and a product that is no longer a draft.
- **Response:** `{"retired": n, "waiting": n, "failed": n}`. `waiting` is orders held back for the
  reasons above and tried again on the next run.
- **Worrying:** `failed` above 0 on several days running (the supplier is refusing or unreachable),
  or `waiting` that never clears. Failures are listed in the admin console's failed jobs under
  `bulk.retire_product`.

#### `printify-availability`: stock and availability check
- **What it does:** re-reads stock for the products checked longest ago, writes stock levels, and
  takes products that can no longer be bought off the storefront highlights.
- **Response:** `{"swept", "flags_changed", "levels_written", "failed", "warnings": [...]}`.
  `warnings` lists products taken off the highlights; they are also saved for the admin console.
- **Worrying:** `failed` above 0 repeatedly.

#### `printify-shipping`: shipping rate refresh
- **What it does:** refreshes the supplier's published shipping rates a few product/provider pairs
  per run, oldest first. These rates are the **fallback** when a live shipping quote is not possible,
  and are only used while younger than `SHIPPING_MAX_AGE_HOURS` (72).
- **Response:** `{"synced": n, "failed": n, "pending": n}`. `pending` are left for the next run.
- **Note:** the supplier's catalog allows 60 calls a minute; hitting that ends the batch quietly.

### Payments

#### `reconcile-payments`: backstop for lost payment messages
- **What it does:** looks for charges and refunds whose outcome we do not know and asks the payment
  provider: charges stuck "initiated" for over 2 minutes or pending over 15 minutes, refunds stuck
  for over 2 minutes, and paid orders from the last 7 days that are missing an invoice. Each item is
  handled on its own, so a bad one does not block the rest.
- **Response:** `{"charges_confirmed", "charges_failed", "charges_waiting", "refunds_settled",
  "refunds_waiting", "invoices_backfilled", "skipped", "errors"}`.
- **Worrying:** `errors` above 0. They become dead letters that an operator must look at (for example
  a charge amount that does not match, or a customer charged twice). Those are money problems.

### Catalog

#### `recommendations`: product recommendations
- **What it does, in order:** counts newly paid orders, folds in refunds and views, rebuilds the
  trending list, recomputes up to 100 "similar products" lists, and runs two daily upkeep steps.
  Each step is bounded and failing one does not stop the rest.
- **Response:** one entry per step, plus `"failed": [...]`. `{"skipped": "another refresh is
  running"}` is normal if two runs overlap; only one works at a time.

#### `image-renditions`: resize product images
- **What it does:** resizes up to 5 images that are still pending (fetch, resize, upload). New images
  are normally resized when added; this is the backstop. Each image takes a few seconds, so this call
  can be slow.
- **Response:** `{"processed": n, "done": n, "retry": n, "failed": n}`. `retry` will be tried again
  (up to 5 times); `failed` means the source can never work (wrong type, too large).

### Customer messages

All of these queue emails through the outbox, so `tasks-pull` must also be running to actually send
them.

#### `cart-reminders`
- **What it does:** for each active cart left alone for `CART_REMINDER_HOURS` (48) and no longer than
  that plus 72 hours, queues the one reminder email (promotional opt-in only, no discount). At most
  100 carts a run; each cart is marked so it never gets a second reminder.
- **Response:** `{"cart_reminders": n}`.

#### `bulk-payment-reminders`
- **What it does:** for each admin-created order (bulk or event order) still waiting for payment
  `BULK_PAYMENT_REMINDER_DAYS` (3) days after it was made, with no payment in progress, queues the
  one reminder email to its buyer with the same pay link. At most 100 orders a run; each order is
  marked so it never gets a second reminder, even when its buyer cannot be mailed.
- **Response:** `{"reminders": n, "skipped": n}`. `skipped` is orders paid or claimed by another run
  in the meantime, buyers who cannot be mailed, and emails the send gate stopped.
- **Worrying:** nothing urgent; a missed day is caught on the next run.

#### `abandon-carts`
- **What it does:** marks carts untouched for `CART_ABANDON_DAYS` (30) as abandoned. The items are
  kept and the cart returns to active when the customer next opens one; its gift details (message,
  recipient name and email) are cleared, so no recipient's address is kept for a cart nobody comes
  back to. An idle cart with no items is not counted or marked abandoned, but its gift details are
  cleared in the same pass.
- **Response:** `{"abandoned": n}`. `n` counts carts marked abandoned, not the empty carts cleared.

#### `review-requests`
- **What it does:** 7 days after delivery, queues the "how was it" email; at day 30, one reminder for
  products still unreviewed and inside their 60-day window. Each order is decided once.
- **Response:** `{"review_requests", "review_reminders", "skipped"}`. `skipped` counts orders decided
  without an email (opted out, deleted account, everything reviewed).

#### `review-aggregates`
- **What it does:** checks every product's rating counters against its approved reviews and rewrites
  any that are wrong.
- **Response:** `{"checked": n, "repaired": n}`. **Anything above 0 repaired is worth a look**: it
  means something wrote a counter wrongly.

#### `wishlist-digest`
- **What it does:** queues the weekly "back in stock" emails for saved items. It only acts on
  **Saturdays between 10:00 and 15:59 UTC**, a bounded batch each hour so a large audience is spread
  over six hours.
- **Response:** `{"wishlist_digests": n}`, or `{"skipped": "not_digest_window"}` outside the window.
  The cron schedule already limits calls to that window; the skip is a safety.

#### `promotion-rewards`
- **What it does:** in one bounded pass: sends promotion announcements, issues loyalty coupons to
  customers who now qualify, hands out hidden finds, sends halfway and 48-hour reminders, and gives
  back the promotion place of orders left unpaid for `PROMOTION_HOLD_HOURS` (24). A large audience is
  reached over several runs.
- **Response:** `{"holds_released", "announced", "loyalty_issued", "eggs_found", "reminders"}`.

#### `expire-promotions`
- **What it does:** marks promotions past their end, and unused coupons past theirs, as expired. Status
  only; customers already see them as archived without waiting for it.
- **Response:** `{"promotions_expired": n, "coupons_expired": n}`.

#### `notify-health`: is outgoing email failing?
- **What it does:** counts emails that failed in the last hour and raises an error-level alert in the
  API's error reporting when the count reaches `NOTIFY_ALERT_THRESHOLD` (5).
- **Response:** `{"failing": n, "threshold": 5, "alert": false}`. `alert: true` means the alert was
  raised: usually a revoked email key or no credits.

### Maintenance

#### `purge-outbox`
- **What it does:** daily clean-up of data that should not be kept: finished outbox rows older than
  14 days (they hold rendered emails, some with live links), anonymous search-term counts older than
  `SEARCH_LOG_RETENTION_DAYS` (90), and read sync warnings older than `SYNC_WARNING_RETENTION_DAYS`
  (180), and gift recipient audit records past their `expires_at` (`GIFT_AUDIT_DAYS`, 90 days after
  the address left the order). Unread warnings and failed rows are never deleted. The gift records are
  a privacy deletion: if this job stops, recipients' addresses are kept longer than the 90 days their
  email promised.
- **Response:** `{"purged", "search_terms_purged", "sync_warnings_purged", "gift_records_purged"}`.

#### `prune-visits`
- **What it does:** deletes anonymous visit tallies older than 26 months, one day at a time.
- **Response:** `{"swept": n}`.

## 6. Reading results

- A job is healthy when it returns `200` on schedule. The counts matter less than the status.
- A `200` with a non-zero `failed` or `errors` is the API telling you an operator should look at the
  dead letters. It is not a reason for the cron to retry.
- A run of `401` or `503` on every job means the secret does not match the API's, or the API has none.
- A run of timeouts or `5xx` on every job means the API (or its database) is down; check `health`
  and `ready`.
- A **missing** run (nothing recorded when one was due) is worse than a failed one: it means the
  cron itself did not run.

## 7. Changing a job

Jobs are defined in the backend and described here, so a change starts in the backend repository.
See `README.md` in this folder for the rules, and for what a cron-side contributor does when the
schedule they need does not exist (open an issue in `paintacles/backend`).
