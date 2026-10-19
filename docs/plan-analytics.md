# Build Plan: Analytics (read-only business insights)

Status: planned (2026-10-19). Nothing built yet.
Branch: `indigo/festive-ramanujan-a1175v` (the branch this session is assigned).
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
behavior contract in `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Scope: one small domain, `domains/analytics/`, that answers five business questions for administrators
from data the platform already holds. It receives nothing from the storefront, sends nothing anywhere,
adds no environment variable, no migration, no worker task and no scheduled sweep. Visitor behavior
measurement is the storefront's job and is outside this backend.

---

## Reconciliation with the merged code

| Idea | What exists | Consequence |
|---|---|---|
| Paid orders | `domains/orders/models.py: OrderStatus` has `paid`, `routed`, `fulfilled`, `cancelled`, `refunded`; `OrderEventKind` has `paid` and `fulfilled` with timestamps | "Paid" is `paid`, `routed`, `fulfilled`. Delivery days come from the `paid` and `fulfilled` events |
| Refund reasons | `domains/payments/models.py: RefundReason` (`defect`, `lost`, `preference`, `cancel_pre_production`) | Group refunds by that enum |
| Collections | `domains/catalog/models.py: Collection`, `CollectionMember` | Sales by collection joins order items to collection members |
| Email choices | `domains/notify/models.py: CustomerEmailPreference` (sparse per customer and category), marketing consent on the customer row | Opt outs are disabled preference rows, plus marketing from the customer row |
| Promised delivery date | None stored on orders or fulfillments | No on-time insight. Median days paid to fulfilled stands in |
| Admin reads | `domains/admin/console_router.py`, `current_admin`, `domains/admin/audit.py: record()` | The insights route follows the same pattern |
| Pagination, errors | `core/errors.py` envelope, `core/rate_limit.py: limit()` | Reuse. The route uses the `default` surface |

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| D1 | Minimum group size | 10, a constant in code (no setting) |
| D2 | Default range / longest range | last 90 days / 366 days, grouped by UTC calendar month |
| D3 | Revenue | Not reported. Counts and days only |
| D4 | Where the SQL lives | One `domains/analytics/repository.py` that only reads other domains' models |
| D5 | Route | One `GET /api/v1/admin/analytics/insights/{name}` for all five insights |

---

## Build tasks

1. Add `InsightName`, `InsightRow` and `InsightResponse` in `domains/analytics/schemas.py`
   Need: the route needs a closed set of names and a response that cannot carry an id or a name.
   Build: `InsightName` enum with `sales_by_collection`, `orders_by_country`, `refunds_by_reason`, `delivery_days_by_country`, `email_opt_outs`; `InsightRow(group: str, month: str, count: int | None, withheld: bool)` and `InsightResponse(name, start, end, items)`; both models forbid extra fields. Add an empty `domains/analytics/__init__.py`.
   Touches: `domains/analytics/__init__.py`, `domains/analytics/schemas.py`

2. Add `sales_by_collection()` in `domains/analytics/repository.py`
   Need: seasonal demand per collection.
   Build: read-only query counting distinct paid orders (`paid`, `routed`, `fulfilled`) in the range that contain an item whose product is a member of the collection, grouped by collection slug and UTC month of the paid event. Inspect the order item and `CollectionMember` models first and use their real columns.
   Touches: `domains/analytics/repository.py`

3. Add `orders_by_country()` in `domains/analytics/repository.py`
   Need: where customers are, from the order truth.
   Build: count of paid orders per shipping country code and UTC month. Inspect where the order stores its shipping country (column or address JSON) and read that one field only.
   Touches: `domains/analytics/repository.py`

4. Add `refunds_by_reason()` in `domains/analytics/repository.py`
   Need: how often and why money goes back.
   Build: count of refunds that were approved, grouped by `RefundReason` and UTC month of the decision, within the range.
   Touches: `domains/analytics/repository.py`

5. Add `delivery_days_by_country()` in `domains/analytics/repository.py`
   Need: how long delivery takes, since no promised date exists.
   Build: for orders whose `fulfilled` event falls in the range, the median whole days between the `paid` event and the `fulfilled` event per shipping country and UTC month, plus the number of orders behind each median. Compute the median in Python from a bounded list of day differences so it behaves the same on SQLite and PostgreSQL.
   Touches: `domains/analytics/repository.py`

6. Add `email_opt_outs()` in `domains/analytics/repository.py`
   Need: whether emails are welcome, by category.
   Build: count of customers whose preference row for a category is disabled with its change date in the range, per category and UTC month; add the `marketing` category from the customer row's consent change if it records a change date, otherwise omit it and say so in `docs/api/analytics.md`. Counts only, no customer column selected.
   Touches: `domains/analytics/repository.py`

7. Add `compute()` and `withhold_small()` in `domains/analytics/service.py`
   Need: range checks and the minimum group size belong in one place.
   Build: `MIN_GROUP = 10`; `compute(db, name, start, end)` applies the default range, rejects a range over 366 days or an end before its start with the standard validation error, calls the matching repository function, and passes rows through `withhold_small()`, which replaces `count` with `None` and sets `withheld` when the underlying record count is below `MIN_GROUP`.
   Touches: `domains/analytics/service.py`

8. Add `GET /admin/analytics/insights/{name}` in `domains/analytics/router.py`
   Need: administrators need one read route.
   Build: `Depends(current_admin)`, `name: InsightName`, optional `start` and `end` dates, `@limit("default")`, call `service.compute`, then `audit.record(db, admin, "analytics.insight_read", target_type="insight", target_id=name.value)`, return `InsightResponse`. No write to any other table.
   Touches: `domains/analytics/router.py`

9. Mount the analytics router in `main.py`
   Need: the route must be reachable under `/api/v1` like every other domain.
   Build: import `router as analytics_router` from `domains.analytics.router` and include it beside the admin routers with the `/api/v1` prefix.
   Touches: `main.py`

10. Write `docs/api/analytics.md` and add its row to `docs/api/README.md`
    Need: every domain has a contract doc and a README row.
    Build: the route, parameters, the five insight names with group meanings, the `withheld` rule, error codes (`401`, `403`, `422`), an example response, and the omissions (no revenue, no on-time, marketing note from task 6).
    Touches: `docs/api/analytics.md`, `docs/api/README.md`

---

## Verification tasks (read the code, trace the flow)

11. Verify no insight can return an identifier or personal field
    Check: every repository function selects only a group label, a month and a count or a day number; no customer, order, address, email or amount column appears in a `select` or in a returned row.
    Method: read each function in `repository.py` and the `InsightRow` model for extra fields.

12. Verify the route is admin only and audited
    Check: an unauthenticated call fails before any query, a customer token fails, and exactly one audit record is written per successful read.
    Method: read `router.py` and `domains/admin/deps.py: current_admin`, then trace `audit.record`.

13. Verify the minimum group size covers all five insights
    Check: every row from every repository function passes through `withhold_small()` and no path returns a count below 10.
    Method: trace `service.compute` for each `InsightName`, including the median insight's order count.

14. Verify "paid" excludes cancelled and refunded orders everywhere
    Check: the status filter in tasks 2, 3 and 5 is `paid`, `routed`, `fulfilled` and nothing else.
    Method: read the three `where` clauses and compare with `OrderStatus`.

## Validation tasks (execute)

15. Seed 9 and then 10 paid orders in one collection and month and call `sales_by_collection`
    Input: the same collection and month with 9 orders, then 10; an admin token.
    Expected: 9 gives `withheld: true` and `count: null`; 10 gives `count: 10` and `withheld: false`.
    Validates: 2, 7, 13

16. Seed mixed order states and call `sales_by_collection` and `orders_by_country`
    Input: orders in `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` for one collection and country, at least 10 in the counted states.
    Expected: only the `paid`, `routed` and `fulfilled` orders are counted.
    Validates: 2, 3, 14

17. Seed refunds of every reason and call `refunds_by_reason`
    Input: at least 10 approved refunds of each `RefundReason` plus a pending and a rejected refund.
    Expected: four groups, counts equal the approved refunds only.
    Validates: 4, 7

18. Seed fulfilled orders with known paid and fulfilled times and call `delivery_days_by_country`
    Input: 10 orders to one country with 4, 5, 5, 5, 6, 6, 6, 7, 8, 9 days between events; 3 orders to another.
    Expected: the first country returns a median of 6 days (the middle of the sorted list is between 6 and 6); the second is withheld.
    Validates: 5, 7

19. Seed opt outs and call `email_opt_outs`
    Input: 10 customers who turned off `wishlist_alerts` in the month and 4 who turned off `reviews`.
    Expected: `wishlist_alerts` shows 10, `reviews` is withheld; no customer field in the body.
    Validates: 6, 7, 11

20. Call the route with every refusal case
    Input: no token; a customer token; an unknown name; a range of 400 days; an end before its start.
    Expected: `401`, `403`, `422`, `422`, `422` in the standard error envelope; no audit record for refused calls; one audit record for a successful call.
    Validates: 7, 8, 12

21. Run the insights against PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check` and the whole suite on the default database.
    Expected: the same results on both databases, clean lint and format, and every existing test still passing.
    Validates: 1 to 10

---

Total: 10 build tasks + 4 verifications + 7 validations = 21 tasks.
