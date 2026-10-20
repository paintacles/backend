# Build Plan: Analytics (read-only business insights)

Status: built (2026-10-19) on branch `indigo/analytics-build`; see "Build notes" at the end for where the build differs from the text below.
The fulfilled-then-shipped bug found while checking the event path is fixed separately in PR 17, not here.
Branch: `indigo/festive-ramanujan-a1175v` (the branch this session is assigned).
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
behavior contract in `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Scope: plug one read-only domain, `domains/analytics/`, into the repo as it is. It answers five
business questions for administrators from data the platform already records. The only existing file
it touches is `main.py` (one router include), plus the docs index. No migration, no new column, no
setting, no worker task, no outbound call, no change to any other domain.

---

## Reconciliation with the merged code

| Idea | What exists | Consequence |
|---|---|---|
| Paid orders | `OrderStatus`: `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` | "Paid" is `paid`, `routed`, `fulfilled` |
| Paid time | `OrderEvent` of kind `PAID` (append-only ledger, indexed on `kind, created_at, id`) | Start of both elapsed-day measures |
| Shipped time | `orders/service.py: mark_fulfilled` runs when a fulfillment reaches `FULFILLED` or `SHIPPED` and writes an order `FULFILLED` event | The first `FULFILLED` event is "the provider reported it fulfilled or shipped" |
| Delivered time | `fulfillment/service.py` on `DELIVERED` calls `record_adjustment(..., {"delivered": True})`, an `ADJUSTMENT` event with that meta | The earliest `ADJUSTMENT` event whose meta has `delivered` true is the first delivery report. No column is needed. The ledger never changes, so the answer is stable |
| Refund reasons | `domains/payments/models.py: RefundRequest` (`status`, `decided_at`, `reason` as a plain `String(32)`) and the `RefundReason` enum | Count `APPROVED` requests by `decided_at`, grouped by `reason`. A stored reason outside the four enum values is left out of the result |
| Partial refunds | `payments/service.py` moves the order to `REFUNDED` only when the refunded total reaches the payment amount | A partially refunded order stays `paid`, `routed` or `fulfilled`, so it still counts as a sale and also appears in `refunds_by_reason` |
| Collection link | `OrderItem.variant_id` is nullable and `ON DELETE SET NULL`; the join runs item, variant, product, `CollectionMember` | Items whose variant was deleted cannot reach a collection and are not counted in `sales_by_collection` (an accepted undercount, recorded in the spec) |
| Collections | `domains/catalog/models.py: Collection`, `CollectionMember` | Sales by collection joins order items to members |
| Admin reads | `domains/admin/console_router.py`, `current_admin`, `domains/admin/audit.py: record()` | The insights route follows the same pattern |
| Errors, limits | `core/errors.py` envelope, `core/rate_limit.py: limit()` | Reuse. The route uses the `default` surface |

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| D1 | Minimum group size | 10, a constant in code |
| D2 | Default range / longest range | last 90 days / 366 days, grouped by UTC calendar month |
| D3 | Revenue | Not reported. Counts and days only |
| D4 | Where the insight SQL lives | One `domains/analytics/repository.py` that only reads other domains' models |
| D5 | Route | One `GET /api/v1/admin/analytics/insights/{name}` for all five insights |
| D6 | Elapsed days | Each order's elapsed time is the number of complete 24-hour blocks between two events (floor of the time difference). The median of an even count is the mean of the two middle values, rounded half up to a whole day |
| D9 | Month of a day insight | The UTC month of the shipped or delivered event, not of the paid event |
| D10 | First event | Found across the whole ledger for each order, then kept only if it falls in the range. Never the first event inside the range |
| D7 | Delivery moment | Read from the existing ledger, filtered in Python on `meta["delivered"] is True` over the bounded range, so it behaves the same on SQLite and PostgreSQL |
| D8 | Promises | None. No promised date, no transit estimate |

---

## Build tasks

1. Add `InsightName`, `InsightRow` and `InsightResponse` in `domains/analytics/schemas.py`
   Need: the route needs a closed set of names and a response that cannot carry an id or a name.
   Build: `InsightName` enum with `sales_by_collection`, `orders_by_country`, `refunds_by_reason`, `ship_days_by_country`, `delivery_days_by_country`; `InsightRow(group: str, month: str, count: int | None, withheld: bool)` where `count` is orders, refunds or median days according to the insight; `InsightResponse(name, unit, start, end, items)` with `unit` one of `orders`, `refunds`, `days`; models forbid extra fields. Add an empty `domains/analytics/__init__.py`.
   Touches: `domains/analytics/__init__.py`, `domains/analytics/schemas.py`

2. Add `sales_by_collection()` in `domains/analytics/repository.py`
   Need: seasonal demand per collection.
   Build: read-only query counting distinct paid orders (`paid`, `routed`, `fulfilled`) in the range that contain an item whose variant's product is a member of the collection, grouped by collection slug and UTC month of the `PAID` event. Join item, variant, product, `CollectionMember`. Items with a null `variant_id` are skipped (accepted undercount). An order in two collections is counted once in each.
   Touches: `domains/analytics/repository.py`

3. Add `orders_by_country()` in `domains/analytics/repository.py`
   Need: where customers are, from the order truth.
   Build: count of paid orders per shipping country code and UTC month of the `PAID` event. Read only the country field of `Order.shipping_address`.
   Touches: `domains/analytics/repository.py`

4. Add `refunds_by_reason()` in `domains/analytics/repository.py`
   Need: how often and why money goes back.
   Build: count of `RefundRequest` rows with status `APPROVED`, grouped by `reason` (one of the four `RefundReason` values; any other stored value is excluded) and UTC month of `decided_at` within the range. A refund of an order that was later refunded in full still counts here.
   Touches: `domains/analytics/repository.py`

5. Add `ship_days_by_country()` in `domains/analytics/repository.py`
   Need: how long before the provider reports an order fulfilled or shipped.
   Build: take each paid order's earliest `FULFILLED` event over the whole ledger (not only inside the range), keep the orders whose earliest event falls in the range, and compute the median (D6) of the days between the `PAID` event and that event per shipping country and UTC month of that event (D9), plus the number of orders behind each median. The paid event may fall before the range. Compute the median in Python from a bounded list of day differences so SQLite and PostgreSQL agree.
   Touches: `domains/analytics/repository.py`

6. Add `delivery_days_by_country()` in `domains/analytics/repository.py`
   Need: how long delivery takes end to end.
   Build: read `ADJUSTMENT` events (index `kind, created_at, id`), keep those whose `meta.get("delivered") is True`, take the earliest per order over the whole ledger, keep the orders whose earliest delivered event falls in the range, and compute the same median as task 5 between the `PAID` event and that moment, per shipping country and UTC month of the delivered event. Reading earlier events than the range start is required: a first report before the range must not be replaced by a repeat inside it. Orders with no delivered event are absent. Row volume is bounded by orders delivered in the range plus the earlier delivered notes of those same orders.
   Touches: `domains/analytics/repository.py`

7. Add `compute()` and `withhold_small()` in `domains/analytics/service.py`
   Need: range checks and the minimum group size belong in one place.
   Build: `MIN_GROUP = 10`; `compute(db, name, start, end)` applies the default range, rejects a range over 366 days or an end before its start with the standard validation error, calls the matching repository function, and passes rows through `withhold_small()`, which sets `count` to `None` and `withheld` true when the underlying record count is below `MIN_GROUP`.
   Touches: `domains/analytics/service.py`

8. Add `GET /admin/analytics/insights/{name}` in `domains/analytics/router.py`
   Need: administrators need one read route.
   Build: `Depends(current_admin)`, `name: InsightName`, optional `start` and `end` dates, `@limit("default")`, call `service.compute`, then `audit.record(db, admin, "analytics.insight_read", target_type="insight", target_id=name.value)`, return `InsightResponse`. No write to any other table.
   Touches: `domains/analytics/router.py`

9. Mount the analytics router in `main.py`
   Need: the route must be reachable under `/api/v1` like every other domain.
   Build: import `router as analytics_router` from `domains.analytics.router` and include it beside the admin routers with the `/api/v1` prefix. This is the only edit to existing code.
   Touches: `main.py`

10. Add the analytics tests in `tests/test_analytics.py` and `tests/analytics_support.py`
    Need: validation tasks 17 to 22 need real seed data and assertions, and no other task writes them.
    Build: seeding helpers in `tests/analytics_support.py` (orders in each status with `PAID`, `FULFILLED` and delivered `ADJUSTMENT` events at chosen times, collections with members, approved, requested and rejected `RefundRequest` rows, admin and customer tokens), following the existing `*_support.py` pattern. `tests/test_analytics.py` holds one test per validation task 17 to 22, plus a case where the first delivered or fulfilled event is before the range start and a repeat is inside it (the order must be measured to the first event or be absent from the range), and a case with a deleted variant.
    Touches: `tests/test_analytics.py`, `tests/analytics_support.py`

11. Write `docs/api/analytics.md` and add its row to `docs/api/README.md`
    Need: every domain has a contract doc and a README row.
    Build: the route, parameters, the five insight names with their group and unit, the `withheld` rule, error codes (`401`, `403`, `422`), an example response, and the note that orders never reported fulfilled or delivered are absent from the matching day insight.
    Touches: `docs/api/analytics.md`, `docs/api/README.md`

---

## Verification tasks (read the code, trace the flow)

12. Verify no insight can return an identifier or personal field
    Check: every repository function selects only a group label, a month and counts or day numbers; no customer, order, address, email or amount column appears in a `select` or in a returned row.
    Method: read each function in `repository.py` and the `InsightRow` model for extra fields.

13. Verify the route is admin only and audited
    Check: an unauthenticated call fails before any query, a customer token fails, and exactly one audit record is written per successful read.
    Method: read `router.py` and `domains/admin/deps.py: current_admin`, then trace `audit.record`.

14. Verify the minimum group size covers all five insights
    Check: every row from every repository function passes through `withhold_small()` and no path returns a count below 10.
    Method: trace `service.compute` for each `InsightName`, including the order counts behind the two medians.

15. Verify "paid" excludes cancelled and refunded orders everywhere
    Check: the status filter in tasks 2, 3, 5 and 6 is `paid`, `routed`, `fulfilled` and nothing else.
    Method: read the `where` clauses and compare with `OrderStatus`.

16. Verify what the order `FULFILLED` and delivered events mean
    Check: the `FULFILLED` event is written when a fulfillment first reaches `FULFILLED` or `SHIPPED`, the order transition table (`FULFILLED` to `FULFILLED` is illegal) and the fulfillment table mean a repeat is not expected through the app, but a manual admin adjustment could add one, so "first" is still taken as the earliest; the delivered note is an `ADJUSTMENT` event with `{"delivered": True}` and a repeat is not expected (a delivered fulfillment has no way out) but "first" is again the earliest, taken over the whole ledger and not only inside the requested range.
    Method: read `orders/service.py: _transition`, `mark_fulfilled`, `record_adjustment` and the fulfillment status update that calls them.

17. Verify nothing outside analytics was changed
    Check: the diff touches only `domains/analytics/`, `main.py` (one import and one include), `docs/api/analytics.md`, `docs/api/README.md` and the tests; no model, migration, setting or other domain file changed.
    Method: `git diff --stat` against the branch base.

## Validation tasks (execute)

18. Seed 9 and then 10 paid orders in one collection and month and call `sales_by_collection`
    Input: the same collection and month with 9 orders, then 10; an admin token.
    Expected: 9 gives `withheld: true` and `count: null`; 10 gives `count: 10` and `withheld: false`.
    Validates: 2, 7, 14

19. Seed mixed order states and call `sales_by_collection` and `orders_by_country`
    Input: orders in `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` for one collection and country, at least 10 in the counted states.
    Expected: only the `paid`, `routed` and `fulfilled` orders are counted.
    Validates: 2, 3, 15

20. Seed refunds of every reason and call `refunds_by_reason`
    Input: at least 10 approved refunds of each `RefundReason` plus a pending and a rejected refund.
    Expected: four groups, counts equal the approved refunds only.
    Validates: 4, 7

21. Seed shipped orders with known times and call `ship_days_by_country`
    Input: 10 orders to one country with 2, 3, 3, 3, 4, 4, 4, 5, 6, 7 days between the paid and first fulfilled events, one of them with a second later `FULFILLED` event; one more order whose first `FULFILLED` event is before the range start with a repeat inside it; 3 orders to another country.
    Expected: the first country returns a median of 4 days (the repeat does not move it); the order whose first event is before the range is not counted; the second is withheld.
    Validates: 5, 7, 16

22. Seed delivered orders with known times and call `delivery_days_by_country`
    Input: 10 orders to one country with 4, 5, 5, 5, 6, 6, 6, 7, 8, 9 days between paid and the first delivered note, one of them with a repeated delivered note and some unrelated `ADJUSTMENT` events; one order whose first delivered note is before the range start with a repeat inside it; 3 shipped orders with no delivered note; 3 orders to another country.
    Expected: the first country returns a median of 6 days from the 10 delivered orders only; the undelivered orders and the order first delivered before the range are absent; the second country is withheld.
    Validates: 6, 7, 16

23. Call the insights route with every refusal case
    Input: no token; a customer token; an unknown name; a range of 400 days; an end before its start.
    Expected: `401`, `403`, `422`, `422`, `422` in the standard error envelope; no audit record for refused calls; one audit record for a successful call.
    Validates: 7, 8, 13

24. Run the insight tests on PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check` and the whole suite on the default database.
    Expected: the same results on both databases, clean lint and format, and every existing test still passing.
    Validates: 1 to 11

25. Confirm there is no schema change
    Input: `alembic heads` and `alembic check` before and after the build.
    Expected: the same single head, and no drift reported.
    Validates: 17

---

Total: 11 build tasks + 6 verifications + 8 validations = 25 tasks.

---

## Build notes

Differences found while building, all in the direction of the spec:

- Collection membership is not only `CollectionMember`. A collection can be smart (a rule, less
  exclusions, plus pinned products). `sales_by_collection` reuses `catalog.service.membership_clause`,
  the definition the storefront reads use, so a smart collection counts what a shopper sees in it.
- The collection group label is the collection handle (`<slug>-<uid>`), not the slug: slugs are not
  unique, so two collections could otherwise merge into one row.
- The domain also has `domains/analytics/errors.py` (`InvalidRangeError`), kept out of the service so
  the router, not the service, picks the HTTP code, as the other domains do.
- The tests reuse the seeding helpers in `tests/recommendation_support.py`.

## Verification results

Run after the build, by reading the code and by the tests in `tests/test_analytics.py`.

| Task | Result |
|---|---|
| 12 No identifier or personal field | Every reader selects a group label, a moment and a count or day number. The address is read through the `country` key only. The response models forbid extra fields, and a test checks the exact keys and that a seeded name and street never appear |
| 13 Admin only and audited | `current_admin` runs before the query. A test shows `401`, `403` and `422` refusals write no audit row and a good read writes exactly one |
| 14 Minimum group size on all insights | Every reader's samples pass through `withhold_small`, which sums the records (orders behind a median, visits behind a tally) before showing a number |
| 15 Paid excludes cancelled and refunded | All readers filter on `PAID_STATES` (paid, routed, fulfilled). A test seeds every status and counts only those three |
| 16 Meaning of the fulfilled and delivered events | Read in `orders/service.py` and `fulfillment/service.py`. A repeat is not expected through the app, but the first event is still taken over the whole ledger, and tests break if that rule is removed. Reading it also found the fulfilled-then-shipped bug, fixed in this PR |
| 17 Nothing outside analytics changed | The release 1 diff touched `domains/analytics/`, `main.py` (one import, one include), the docs and the tests. No model, migration or setting |
| 25 No schema change | `alembic heads` showed one head and `alembic check` no drift before release 2 added its own table |
