# Build Plan: Analytics (read-only business insights)

Status: planned (2026-10-19). Nothing built yet.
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
| Refund reasons | `domains/payments/models.py: RefundReason` | Group refunds by that enum |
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
| D6 | Elapsed days | Whole days, reported as a median |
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
   Build: read-only query counting distinct paid orders (`paid`, `routed`, `fulfilled`) in the range that contain an item whose product is a member of the collection, grouped by collection slug and UTC month of the `PAID` event. Inspect the order item and `CollectionMember` models first and use their real columns.
   Touches: `domains/analytics/repository.py`

3. Add `orders_by_country()` in `domains/analytics/repository.py`
   Need: where customers are, from the order truth.
   Build: count of paid orders per shipping country code and UTC month of the `PAID` event. Read only the country field of `Order.shipping_address`.
   Touches: `domains/analytics/repository.py`

4. Add `refunds_by_reason()` in `domains/analytics/repository.py`
   Need: how often and why money goes back.
   Build: count of approved refunds grouped by `RefundReason` and UTC month of the decision within the range.
   Touches: `domains/analytics/repository.py`

5. Add `ship_days_by_country()` in `domains/analytics/repository.py`
   Need: how long before the provider reports an order fulfilled or shipped.
   Build: for paid orders whose first `FULFILLED` event falls in the range, the median whole days between the `PAID` event and that first `FULFILLED` event per shipping country and UTC month, plus the number of orders behind each median. Compute the median in Python from a bounded list of day differences so SQLite and PostgreSQL agree.
   Touches: `domains/analytics/repository.py`

6. Add `delivery_days_by_country()` in `domains/analytics/repository.py`
   Need: how long delivery takes end to end.
   Build: read `ADJUSTMENT` events in the range (index `kind, created_at, id`), keep those whose `meta.get("delivered") is True`, take the earliest per order, and compute the same median as task 5 between the `PAID` event and that moment, per shipping country and UTC month. Orders with no delivered event are absent.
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

10. Write `docs/api/analytics.md` and add its row to `docs/api/README.md`
    Need: every domain has a contract doc and a README row.
    Build: the route, parameters, the five insight names with their group and unit, the `withheld` rule, error codes (`401`, `403`, `422`), an example response, and the note that orders never reported fulfilled or delivered are absent from the matching day insight.
    Touches: `docs/api/analytics.md`, `docs/api/README.md`

---

## Verification tasks (read the code, trace the flow)

11. Verify no insight can return an identifier or personal field
    Check: every repository function selects only a group label, a month and counts or day numbers; no customer, order, address, email or amount column appears in a `select` or in a returned row.
    Method: read each function in `repository.py` and the `InsightRow` model for extra fields.

12. Verify the route is admin only and audited
    Check: an unauthenticated call fails before any query, a customer token fails, and exactly one audit record is written per successful read.
    Method: read `router.py` and `domains/admin/deps.py: current_admin`, then trace `audit.record`.

13. Verify the minimum group size covers all five insights
    Check: every row from every repository function passes through `withhold_small()` and no path returns a count below 10.
    Method: trace `service.compute` for each `InsightName`, including the order counts behind the two medians.

14. Verify "paid" excludes cancelled and refunded orders everywhere
    Check: the status filter in tasks 2, 3, 5 and 6 is `paid`, `routed`, `fulfilled` and nothing else.
    Method: read the `where` clauses and compare with `OrderStatus`.

15. Verify what the order `FULFILLED` and delivered events mean
    Check: the `FULFILLED` event is written when a fulfillment first reaches `FULFILLED` or `SHIPPED`, a repeat may write another, so "first" is taken as the earliest; the delivered note is an `ADJUSTMENT` event with `{"delivered": True}` and a repeated report may write another, so "first" is again the earliest.
    Method: read `orders/service.py: _transition`, `mark_fulfilled`, `record_adjustment` and the fulfillment status update that calls them.

16. Verify nothing outside analytics was changed
    Check: the diff touches only `domains/analytics/`, `main.py` (one import and one include), `docs/api/analytics.md`, `docs/api/README.md` and the tests; no model, migration, setting or other domain file changed.
    Method: `git diff --stat` against the branch base.

## Validation tasks (execute)

17. Seed 9 and then 10 paid orders in one collection and month and call `sales_by_collection`
    Input: the same collection and month with 9 orders, then 10; an admin token.
    Expected: 9 gives `withheld: true` and `count: null`; 10 gives `count: 10` and `withheld: false`.
    Validates: 2, 7, 13

18. Seed mixed order states and call `sales_by_collection` and `orders_by_country`
    Input: orders in `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` for one collection and country, at least 10 in the counted states.
    Expected: only the `paid`, `routed` and `fulfilled` orders are counted.
    Validates: 2, 3, 14

19. Seed refunds of every reason and call `refunds_by_reason`
    Input: at least 10 approved refunds of each `RefundReason` plus a pending and a rejected refund.
    Expected: four groups, counts equal the approved refunds only.
    Validates: 4, 7

20. Seed shipped orders with known times and call `ship_days_by_country`
    Input: 10 orders to one country with 2, 3, 3, 3, 4, 4, 4, 5, 6, 7 days between the paid and first fulfilled events, one of them with a second later `FULFILLED` event; 3 orders to another country.
    Expected: the first country returns a median of 4 days (the repeat does not move it); the second is withheld.
    Validates: 5, 7, 15

21. Seed delivered orders with known times and call `delivery_days_by_country`
    Input: 10 orders to one country with 4, 5, 5, 5, 6, 6, 6, 7, 8, 9 days between paid and the first delivered note, one of them with a repeated delivered note and some unrelated `ADJUSTMENT` events; 3 shipped orders with no delivered note; 3 orders to another country.
    Expected: the first country returns a median of 6 days from the 10 delivered orders only; the undelivered orders are absent; the second country is withheld.
    Validates: 6, 7, 15

22. Call the insights route with every refusal case
    Input: no token; a customer token; an unknown name; a range of 400 days; an end before its start.
    Expected: `401`, `403`, `422`, `422`, `422` in the standard error envelope; no audit record for refused calls; one audit record for a successful call.
    Validates: 7, 8, 12

23. Run the insight tests on PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check` and the whole suite on the default database.
    Expected: the same results on both databases, clean lint and format, and every existing test still passing.
    Validates: 1 to 10

24. Confirm there is no schema change
    Input: `alembic heads` and `alembic check` before and after the build.
    Expected: the same single head, and no drift reported.
    Validates: 16

---

Total: 10 build tasks + 6 verifications + 8 validations = 24 tasks.
