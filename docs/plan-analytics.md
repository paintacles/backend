# Build Plan: Read-only business insights

Status: planned (2026-10-19). Nothing built yet.
Branch: `indigo/festive-ramanujan-a1175v` (the branch this session is assigned).
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
behavior contract in `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Scope: one small domain, `domains/analytics/`, that answers six business questions for administrators
from data the platform already holds, plus one nullable column (`Order.delivered_at`) so delivery time
can be measured. The shop makes no delivery promise and predicts no dates: Printify handles shipping,
and insights report what actually happened. The backend receives nothing from the storefront, sends
nothing anywhere, and adds no environment variable, no worker task and no scheduled sweep.

Two parts, in this order because the second needs the first:

1. Delivered date on the order. (tasks 1 to 3)
2. Insights. (tasks 4 to 14)

---

## Reconciliation with the merged code

| Idea | What exists | Consequence |
|---|---|---|
| What "fulfilled" means | `orders/service.py: mark_fulfilled` runs when a fulfillment reaches `FULFILLED` or `SHIPPED`; it writes an order `FULFILLED` event | The `FULFILLED` event timestamp is "the provider reported it fulfilled or shipped": the end of ship days |
| Delivered | Fulfillment `DELIVERED` only writes an `ADJUSTMENT` event with meta `{"delivered": true}` and sends the email | Add `Order.delivered_at`, set once in that branch, so no insight digs into event JSON |
| Paid time | `OrderEventKind.PAID` event timestamp | The start of both elapsed-day measures |
| Paid orders | `OrderStatus`: `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` | "Paid" is `paid`, `routed`, `fulfilled` |
| Refund reasons | `domains/payments/models.py: RefundReason` | Group refunds by that enum |
| Collections | `domains/catalog/models.py: Collection`, `CollectionMember` | Sales by collection joins order items to members |
| Email choices | `domains/notify/models.py: CustomerEmailPreference` stores a row only when the choice differs from the default (`registry.CATEGORY_DEFAULTS`); `notify/service.py: set_category` deletes the row when the choice returns to the default | For the default-on categories (`order_updates`, `reviews`, `wishlist_alerts`) a row with `enabled = false` exists exactly while the customer is unsubscribed, and its `created_at` is the moment they unsubscribed |
| Marketing email | Opt-in, on the customer row; `customers/service.py: _set_marketing` clears `marketing_consent_at` when it is turned off | No date is kept for a marketing unsubscribe, so marketing is not part of the email insight |
| Admin reads | `domains/admin/console_router.py`, `current_admin`, `domains/admin/audit.py: record()` | The insights route follows the same pattern |
| Migration head | `x7f6e5d4a3b2_reviews.py` (verify with `alembic heads`) | New revision builds on it |

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| D1 | Minimum group size | 10, a constant in code |
| D2 | Default range / longest range | last 90 days / 366 days, grouped by UTC calendar month |
| D3 | Revenue | Not reported. Counts and days only |
| D4 | Where the insight SQL lives | One `domains/analytics/repository.py` that only reads other domains' models |
| D5 | Route | One `GET /api/v1/admin/analytics/insights/{name}` for all six insights |
| D6 | Elapsed days | Whole days, reported as a median |
| D7 | Old orders | No backfill. Orders delivered before this release have no `delivered_at` and are not counted in delivery days |
| D8 | Promises | None. No promised date, no transit estimate, nothing shown to customers |
| D9 | Email insight | Customers currently unsubscribed from a default-on category, by month of unsubscribing. A customer who turns the category back on is no longer counted (the preference row is deleted) |

---

## Part 1: Delivered date

1. Add `delivered_at` to `Order` in `domains/orders/models.py`
   Need: delivery is only an event note today, so it cannot be queried simply or safely.
   Build: a nullable `DateTime(timezone=True)` column with a comment saying it is set once, the first time the order is reported delivered.
   Touches: `domains/orders/models.py: Order`

2. Add migration `y8a7f6e5b4c3_order_delivered_at.py`
   Need: the column must exist in the database.
   Build: `down_revision = 'x7f6e5d4a3b2'`; add the nullable column on `orders`; downgrade drops it. No data backfill.
   Touches: `alembic/versions/y8a7f6e5b4c3_order_delivered_at.py`

3. Add `mark_delivered()` in `domains/orders/service.py` and call it from `domains/fulfillment/service.py`
   Need: the delivered moment must be recorded once, in the orders domain.
   Build: `mark_delivered(db, order_id, actor)` locks the order, sets `delivered_at` to now only if it is null, and records the same `ADJUSTMENT` event with `{"delivered": True}` as before; in the `DELIVERED` branch of the fulfillment status update (near line 446) replace the `record_adjustment(..., {"delivered": True})` call with `mark_delivered`.
   Touches: `domains/orders/service.py`, `domains/fulfillment/service.py`

## Part 2: Insights

4. Add `InsightName`, `InsightRow` and `InsightResponse` in `domains/analytics/schemas.py`
   Need: the route needs a closed set of names and a response that cannot carry an id or a name.
   Build: `InsightName` enum with `sales_by_collection`, `orders_by_country`, `refunds_by_reason`, `ship_days_by_country`, `delivery_days_by_country`, `email_unsubscribes_by_category`; `InsightRow(group: str, month: str, count: int | None, withheld: bool)` where `count` is orders, refunds, median days or customers according to the insight; `InsightResponse(name, unit, start, end, items)` with `unit` one of `orders`, `refunds`, `days`, `customers`; models forbid extra fields. Add an empty `domains/analytics/__init__.py`.
   Touches: `domains/analytics/__init__.py`, `domains/analytics/schemas.py`

5. Add `sales_by_collection()` in `domains/analytics/repository.py`
   Need: seasonal demand per collection.
   Build: read-only query counting distinct paid orders (`paid`, `routed`, `fulfilled`) in the range that contain an item whose product is a member of the collection, grouped by collection slug and UTC month of the paid event. Inspect the order item and `CollectionMember` models first and use their real columns.
   Touches: `domains/analytics/repository.py`

6. Add `orders_by_country()` in `domains/analytics/repository.py`
   Need: where customers are, from the order truth.
   Build: count of paid orders per shipping country code and UTC month. Read only the country field of `Order.shipping_address`.
   Touches: `domains/analytics/repository.py`

7. Add `refunds_by_reason()` in `domains/analytics/repository.py`
   Need: how often and why money goes back.
   Build: count of approved refunds grouped by `RefundReason` and UTC month of the decision within the range.
   Touches: `domains/analytics/repository.py`

8. Add `ship_days_by_country()` in `domains/analytics/repository.py`
   Need: how long before the provider reports an order fulfilled or shipped.
   Build: for orders whose `FULFILLED` event falls in the range, the median whole days between the `PAID` event and the first `FULFILLED` event per shipping country and UTC month, plus the number of orders behind each median. Compute the median in Python from a bounded list of day differences so SQLite and PostgreSQL agree.
   Touches: `domains/analytics/repository.py`

9. Add `delivery_days_by_country()` in `domains/analytics/repository.py`
   Need: how long delivery takes end to end.
   Build: same shape as task 8, for orders whose `delivered_at` falls in the range, between the `PAID` event and `delivered_at`. Orders with a null `delivered_at` are not counted.
   Touches: `domains/analytics/repository.py`

10. Add `email_unsubscribes_by_category()` in `domains/analytics/repository.py`
    Need: whether our emails are welcome, so a change that hurts people shows up.
    Build: count rows of `CustomerEmailPreference` where `enabled` is false and `category` is one of `order_updates`, `reviews`, `wishlist_alerts` (read the list from `notify.registry.CATEGORY_DEFAULTS` as the categories whose default is true, so a new default-on category is picked up without a code change here), grouped by category and UTC month of the row's `created_at` within the range. Select only category, month and count; no customer column. Marketing and the mandatory categories are not included.
    Touches: `domains/analytics/repository.py`

11. Add `compute()` and `withhold_small()` in `domains/analytics/service.py`
    Need: range checks and the minimum group size belong in one place.
    Build: `MIN_GROUP = 10`; `compute(db, name, start, end)` applies the default range, rejects a range over 366 days or an end before its start with the standard validation error, calls the matching repository function, and passes rows through `withhold_small()`, which sets `count` to `None` and `withheld` true when the underlying record count is below `MIN_GROUP`.
    Touches: `domains/analytics/service.py`

12. Add `GET /admin/analytics/insights/{name}` in `domains/analytics/router.py`
    Need: administrators need one read route.
    Build: `Depends(current_admin)`, `name: InsightName`, optional `start` and `end` dates, `@limit("default")`, call `service.compute`, then `audit.record(db, admin, "analytics.insight_read", target_type="insight", target_id=name.value)`, return `InsightResponse`. No write to any other table.
    Touches: `domains/analytics/router.py`

13. Mount the analytics router in `main.py`
    Need: the route must be reachable under `/api/v1` like every other domain.
    Build: import `router as analytics_router` from `domains.analytics.router` and include it beside the admin routers with the `/api/v1` prefix.
    Touches: `main.py`

14. Write `docs/api/analytics.md` and add its row to `docs/api/README.md`
    Need: every domain has a contract doc and a README row.
    Build: the route, parameters, the six insight names with their group and unit, the `withheld` rule, error codes (`401`, `403`, `422`), an example response, the note that orders without a delivered date are not in delivery days, and the note that the email insight counts customers who are currently unsubscribed and excludes marketing.
    Touches: `docs/api/analytics.md`, `docs/api/README.md`

---

## Verification tasks (read the code, trace the flow)

15. Verify no insight can return an identifier or personal field
    Check: every repository function selects only a group label, a month and counts or day numbers; no customer, order, address, email or amount column appears in a `select` or in a returned row.
    Method: read each function in `repository.py` and the `InsightRow` model for extra fields.

16. Verify the route is admin only and audited
    Check: an unauthenticated call fails before any query, a customer token fails, and exactly one audit record is written per successful read.
    Method: read `router.py` and `domains/admin/deps.py: current_admin`, then trace `audit.record`.

17. Verify the minimum group size covers all six insights
    Check: every row from every repository function passes through `withhold_small()` and no path returns a count below 10.
    Method: trace `service.compute` for each `InsightName`, including the order counts behind the two medians.

18. Verify `delivered_at` is written in exactly one place and only when null
    Check: only `mark_delivered` assigns `delivered_at`, it does so under the order lock, and a second delivery report leaves it unchanged.
    Method: grep for `delivered_at` across `domains/`, read each hit, then read `mark_delivered`.

19. Verify "paid" excludes cancelled and refunded orders everywhere
    Check: the status filter in tasks 5, 6, 8 and 9 is `paid`, `routed`, `fulfilled` and nothing else.
    Method: read the `where` clauses and compare with `OrderStatus`.

20. Verify what the order `FULFILLED` event means
    Check: it is written once, when a fulfillment first reaches `FULFILLED` or `SHIPPED`, and a repeat does not write a second one that would change "first".
    Method: read `orders/service.py: _transition` and `mark_fulfilled`, and the fulfillment status update that calls it.

21. Verify what a preference row means
    Check: for the default-on categories a row with `enabled = false` exists only while the customer is unsubscribed, it is deleted when they turn the category back on, and `created_at` is set when the row is created and never rewritten.
    Method: read `notify/service.py: set_category`, `registry.CATEGORY_DEFAULTS`, the unsubscribe link handler in `notify/router.py`, and `core/base.py: TimestampMixin`.

## Validation tasks (execute)

22. Seed 9 and then 10 paid orders in one collection and month and call `sales_by_collection`
    Input: the same collection and month with 9 orders, then 10; an admin token.
    Expected: 9 gives `withheld: true` and `count: null`; 10 gives `count: 10` and `withheld: false`.
    Validates: 5, 11, 17

23. Seed mixed order states and call `sales_by_collection` and `orders_by_country`
    Input: orders in `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` for one collection and country, at least 10 in the counted states.
    Expected: only the `paid`, `routed` and `fulfilled` orders are counted.
    Validates: 5, 6, 19

24. Seed refunds of every reason and call `refunds_by_reason`
    Input: at least 10 approved refunds of each `RefundReason` plus a pending and a rejected refund.
    Expected: four groups, counts equal the approved refunds only.
    Validates: 7, 11

25. Seed shipped orders with known times and call `ship_days_by_country`
    Input: 10 orders to one country with 2, 3, 3, 3, 4, 4, 4, 5, 6, 7 days between the paid and fulfilled events; 3 orders to another.
    Expected: the first country returns a median of 4 days; the second is withheld.
    Validates: 8, 11

26. Seed delivered orders with known times and call `delivery_days_by_country`
    Input: 10 orders to one country with 4, 5, 5, 5, 6, 6, 6, 7, 8, 9 days between paid and `delivered_at`; 3 more orders delivered before the column existed (null `delivered_at`); 3 orders to another country.
    Expected: the first country returns a median of 6 days from the 10 dated orders only; the second is withheld.
    Validates: 9, 11

27. Seed unsubscribes and call `email_unsubscribes_by_category`
    Input: 10 customers who unsubscribed from `wishlist_alerts` in the month, 4 from `reviews`, 1 who unsubscribed from `order_updates` and then turned it back on, 12 who turned `marketing` on and off.
    Expected: `wishlist_alerts` shows 10; `reviews` is withheld; `order_updates` has no row for the customer who turned it back on; marketing does not appear; no customer field in the body.
    Validates: 10, 11, 15, 21

28. Report delivery twice for one order
    Input: move a fulfillment to `DELIVERED`, then send the same delivered update again.
    Expected: `delivered_at` keeps its first value; the second report does not change it or fail.
    Validates: 3, 18

29. Call the insights route with every refusal case
    Input: no token; a customer token; an unknown name; a range of 400 days; an end before its start.
    Expected: `401`, `403`, `422`, `422`, `422` in the standard error envelope; no audit record for refused calls; one audit record for a successful call.
    Validates: 11, 12, 16

30. Run the migration both ways and the schema check
    Input: `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, then `alembic check`.
    Expected: all succeed, existing orders keep a null `delivered_at`, and no drift is reported.
    Validates: 1, 2

31. Run the insight tests on PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check` and the whole suite on the default database.
    Expected: the same results on both databases, clean lint and format, and every existing test still passing.
    Validates: 1 to 14

---

Total: 14 build tasks + 7 verifications + 10 validations = 31 tasks.
