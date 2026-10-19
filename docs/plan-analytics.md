# Build Plan: Promised delivery dates and read-only business insights

Status: planned (2026-10-19). Nothing built yet.
Branch: `indigo/festive-ramanujan-a1175v` (the branch this session is assigned).
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
behavior contract in `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Two parts, built in this order because the second needs the first:

1. **Fix: no promised delivery date exists.** Orders get a promised ship date, a promised delivery
   date and a delivered date, set once and never moved. (tasks 1 to 8)
2. **Insights.** One small `domains/analytics/` that answers five business questions for
   administrators from data the platform already holds. (tasks 9 to 17)

Docs and settings close the work (tasks 18 to 20). The backend receives nothing from the storefront
and sends nothing anywhere. Visitor behavior measurement is the storefront's job and is outside this
backend.

---

## Reconciliation with the merged code

| Idea | What exists | Consequence |
|---|---|---|
| Promised delivery date | None on `Order` or `Fulfillment`. The quote carries `production_days` (largest provider `handling_days` in the cart, nullable) and `hold_minutes`; the paid step sets `fulfillment_release_at`. No transit estimate exists anywhere | Add the dates to `Order`. Ship date = release time + production days. Delivery date = ship date + configured transit days |
| What "fulfilled" means | `orders/service.py: mark_fulfilled` runs when a fulfillment reaches `FULFILLED` or `SHIPPED`. So order status `fulfilled` means printed or shipped, not delivered | The delivery insights cannot use the order's `fulfilled` event. They use a new delivered date |
| Delivered | Fulfillment `DELIVERED` only writes an `ADJUSTMENT` event with meta `{"delivered": true}` and sends the email | Add `Order.delivered_at`, set once in that branch, so no insight has to dig into event JSON |
| Paid time | `OrderEventKind.PAID` event timestamp | Use it as the paid moment |
| Paid orders | `OrderStatus`: `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` | "Paid" is `paid`, `routed`, `fulfilled` |
| Refund reasons | `domains/payments/models.py: RefundReason` | Group refunds by that enum |
| Collections | `domains/catalog/models.py: Collection`, `CollectionMember` | Sales by collection joins order items to members |
| Price breakdown | `Order.price_breakdown` (JSONB) is written at checkout | Production days are saved there at checkout so payment confirmation can read the quoted value |
| Admin reads | `domains/admin/console_router.py`, `current_admin`, `domains/admin/audit.py: record()` | The insights route follows the same pattern |
| Config helpers | `core/config.py: _env_int` and friends | Transit days follow them |
| Migration head | `x7f6e5d4a3b2_reviews.py` (verify with `alembic heads`) | New revision builds on it |

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| D1 | Minimum group size | 10, a constant in code |
| D2 | Default range / longest range | last 90 days / 366 days, grouped by UTC calendar month |
| D3 | Revenue | Not reported. Counts and days only |
| D4 | Where the insight SQL lives | One `domains/analytics/repository.py` that only reads other domains' models |
| D5 | Route | One `GET /api/v1/admin/analytics/insights/{name}` for all five insights |
| D6 | Transit days | `TRANSIT_DAYS_DEFAULT` (default 14, allowed 1 to 90) and optional `TRANSIT_DAYS_BY_COUNTRY` such as `US=7,GB=9` |
| D7 | Unknown production days | No promise: both dates stay empty and the order is left out of `on_time_by_country` |
| D8 | Old orders | No backfill. Orders paid before this release have no promise and are not counted as on time or late |
| D9 | Customer sees the promise | The customer order read shows the promised delivery date as an expected date. Confirm this, because showing a date is a commitment |

## Open questions for the owner

| # | Question | Blocks |
|---|---|---|
| Q1 | What transit days do you want per country, or one number for everyone to start? The 14 day default is a placeholder | task 3 and the promise you show customers |
| Q2 | Do you want customers to see the date (D9), or only staff? | task 7 |
| Q3 | Are `handling_days` filled for your Printify products? If most are empty, most orders will have no promise (D7) | verification 24 |

---

## Part 1: Promised dates and delivered date

1. Add `promised_ship_by`, `promised_delivery_by` and `delivered_at` to `Order` in `domains/orders/models.py`
   Need: the order has nowhere to keep a promise or a delivered moment.
   Build: three nullable `DateTime(timezone=True)` columns, with a comment saying the first two are set once at payment confirmation and `delivered_at` once at first delivery.
   Touches: `domains/orders/models.py: Order`

2. Add migration `y8a7f6e5b4c3_order_promised_dates.py`
   Need: the columns must exist in the database.
   Build: `down_revision = 'x7f6e5d4a3b2'`; add the three nullable columns on `orders`; downgrade drops them. No data backfill.
   Touches: `alembic/versions/y8a7f6e5b4c3_order_promised_dates.py`

3. Add `transit_days(country)` in `core/config.py`
   Need: there is no source of transit time.
   Build: read `TRANSIT_DAYS_DEFAULT` with `_env_int` (default 14, 1 to 90) and parse `TRANSIT_DAYS_BY_COUNTRY` (`US=7,GB=9`, country codes upper-cased, values 1 to 90, a malformed pair ignored with one warning at first use); return the country's value or the default.
   Touches: `core/config.py`

4. Save the quoted production days in `Order.price_breakdown` at checkout
   Need: payment confirmation must read the production days the customer was quoted, not recompute them.
   Build: in `orders/service.py: checkout()` (where `price_breakdown=breakdown.model_dump()` is set, near line 890), ensure the stored breakdown includes `production_days` from the shipping result; add the field to the breakdown model in `domains/orders/pricing.py` if it is not there.
   Touches: `domains/orders/service.py`, `domains/orders/pricing.py`

5. Set the promised dates in `orders/service.py` where `fulfillment_release_at` is set (near line 993)
   Need: the promise must be made once, when the order is paid.
   Build: when `production_days` from the breakdown is not null, set `order.promised_ship_by = release_at + timedelta(days=production_days)` and `order.promised_delivery_by = promised_ship_by + timedelta(days=transit_days(shipping_country))`; leave both null otherwise. Add `promised_ship_by`, `promised_delivery_by`, `production_days` and `transit_days` to the meta of the existing adjustment event written there, so the basis is explainable.
   Touches: `domains/orders/service.py` (confirm payment step)

6. Add `mark_delivered()` in `domains/orders/service.py` and call it from `fulfillment/service.py`
   Need: delivery is only an adjustment event today.
   Build: `mark_delivered(db, order_id, actor)` locks the order, sets `delivered_at = now` only if it is null, and records the same `ADJUSTMENT` event with `{"delivered": True}` as before; in `fulfillment/service.py` replace the `record_adjustment(..., {"delivered": True})` call in the `DELIVERED` branch with `mark_delivered`.
   Touches: `domains/orders/service.py`, `domains/fulfillment/service.py` (near line 446)

7. Add `promised_delivery_by` to the customer order response in `domains/orders/schemas.py`
   Need: customers should see when to expect the order (D9, Q2).
   Build: optional field on the order response model, documented as an expected date, null when no promise was made. Do not expose `promised_ship_by` or the basis meta.
   Touches: `domains/orders/schemas.py`

8. Add the three dates to the admin order detail in `domains/admin/console_schemas.py`
   Need: staff should see the promise and the delivered date on the order.
   Build: add `promised_ship_by`, `promised_delivery_by`, `delivered_at` to `AdminOrderDetail` and fill them in `console_service.py`.
   Touches: `domains/admin/console_schemas.py`, `domains/admin/console_service.py`

## Part 2: Insights

9. Add `InsightName`, `InsightRow` and `InsightResponse` in `domains/analytics/schemas.py`
   Need: the route needs a closed set of names and a response that cannot carry an id or a name.
   Build: `InsightName` enum with `sales_by_collection`, `orders_by_country`, `refunds_by_reason`, `delivery_days_by_country`, `on_time_by_country`; `InsightRow(group: str, month: str, count: int | None, late: int | None, withheld: bool)` (`late` is used only by the on-time insight) and `InsightResponse(name, start, end, items)`; models forbid extra fields. Add an empty `domains/analytics/__init__.py`.
   Touches: `domains/analytics/__init__.py`, `domains/analytics/schemas.py`

10. Add `sales_by_collection()` in `domains/analytics/repository.py`
    Need: seasonal demand per collection.
    Build: read-only query counting distinct paid orders (`paid`, `routed`, `fulfilled`) in the range that contain an item whose product is a member of the collection, grouped by collection slug and UTC month of the paid event. Inspect the order item and `CollectionMember` models first and use their real columns.
    Touches: `domains/analytics/repository.py`

11. Add `orders_by_country()` in `domains/analytics/repository.py`
    Need: where customers are, from the order truth.
    Build: count of paid orders per shipping country code and UTC month. Read only the country field of `Order.shipping_address`.
    Touches: `domains/analytics/repository.py`

12. Add `refunds_by_reason()` in `domains/analytics/repository.py`
    Need: how often and why money goes back.
    Build: count of approved refunds grouped by `RefundReason` and UTC month of the decision within the range.
    Touches: `domains/analytics/repository.py`

13. Add `delivery_days_by_country()` in `domains/analytics/repository.py`
    Need: how long delivery takes.
    Build: for orders whose `delivered_at` falls in the range, the median whole days between the `PAID` event and `delivered_at` per shipping country and UTC month, plus the number of orders behind each median. Compute the median in Python from a bounded list of day differences so SQLite and PostgreSQL agree.
    Touches: `domains/analytics/repository.py`

14. Add `on_time_by_country()` in `domains/analytics/repository.py`
    Need: whether the promise is kept.
    Build: for orders with `delivered_at` in the range and a non-null `promised_delivery_by`, count delivered on or before the promise (`count`) and after it (`late`) per shipping country and UTC month. Orders with no promise are not counted.
    Touches: `domains/analytics/repository.py`

15. Add `compute()` and `withhold_small()` in `domains/analytics/service.py`
    Need: range checks and the minimum group size belong in one place.
    Build: `MIN_GROUP = 10`; `compute(db, name, start, end)` applies the default range, rejects a range over 366 days or an end before its start with the standard validation error, calls the matching repository function, and passes rows through `withhold_small()`, which sets `count` and `late` to `None` and `withheld` true when the underlying record count is below `MIN_GROUP`.
    Touches: `domains/analytics/service.py`

16. Add `GET /admin/analytics/insights/{name}` in `domains/analytics/router.py`
    Need: administrators need one read route.
    Build: `Depends(current_admin)`, `name: InsightName`, optional `start` and `end` dates, `@limit("default")`, call `service.compute`, then `audit.record(db, admin, "analytics.insight_read", target_type="insight", target_id=name.value)`, return `InsightResponse`. No write to any other table.
    Touches: `domains/analytics/router.py`

17. Mount the analytics router in `main.py`
    Need: the route must be reachable under `/api/v1` like every other domain.
    Build: import `router as analytics_router` from `domains.analytics.router` and include it beside the admin routers with the `/api/v1` prefix.
    Touches: `main.py`

## Docs and settings

18. Write `docs/api/analytics.md` and add its row to `docs/api/README.md`
    Need: every domain has a contract doc and a README row.
    Build: the route, parameters, the five insight names with group meanings, the `withheld` rule, error codes (`401`, `403`, `422`), an example response, and the note that orders without a promise are not in `on_time_by_country`.
    Touches: `docs/api/analytics.md`, `docs/api/README.md`

19. Add the new order fields to `docs/api/orders.md` with a changelog entry
    Need: the customer order response gained `promised_delivery_by`.
    Build: document the field, when it is null, and that it is fixed at payment confirmation.
    Touches: `docs/api/orders.md`

20. Add `TRANSIT_DAYS_DEFAULT` and `TRANSIT_DAYS_BY_COUNTRY` to `.env.example`
    Need: operators must see the new settings and what they mean.
    Build: a short section explaining that they set the delivery promise, with an example, and that changing them affects only orders paid afterwards.
    Touches: `.env.example`

---

## Verification tasks (read the code, trace the flow)

21. Verify no insight can return an identifier or personal field
    Check: every repository function selects only a group label, a month and counts or day numbers; no customer, order, address, email or amount column appears in a `select` or in a returned row.
    Method: read each function in `repository.py` and the `InsightRow` model for extra fields.

22. Verify the route is admin only and audited
    Check: an unauthenticated call fails before any query, a customer token fails, and exactly one audit record is written per successful read.
    Method: read `router.py` and `domains/admin/deps.py: current_admin`, then trace `audit.record`.

23. Verify the minimum group size covers all five insights
    Check: every row from every repository function passes through `withhold_small()` and no path returns a count below 10.
    Method: trace `service.compute` for each `InsightName`, including the order counts behind the median and on-time groups.

24. Verify promised dates are set in exactly one place and cannot be changed afterwards
    Check: only the payment confirmation step assigns `promised_ship_by` and `promised_delivery_by`; nothing else writes them; `delivered_at` is assigned only inside `mark_delivered` and only when null. Also check how often `production_days` is present on real quotes (Q3) by reading the sync that fills `handling_days`.
    Method: grep for the three column names across `domains/`, read each hit, and read the sync code that writes `ProviderShippingProfile.handling_days`.

25. Verify "paid" excludes cancelled and refunded orders everywhere
    Check: the status filter in tasks 10, 11, 13 and 14 is `paid`, `routed`, `fulfilled` and nothing else.
    Method: read the `where` clauses and compare with `OrderStatus`.

26. Verify the customer response exposes only the promised delivery date
    Check: `promised_ship_by`, the basis meta and `delivered_at` basis do not appear in the customer order response or in the customer event projection.
    Method: read `orders/schemas.py` and the event allowlist at lines near 292.

## Validation tasks (execute)

27. Seed 9 and then 10 paid orders in one collection and month and call `sales_by_collection`
    Input: the same collection and month with 9 orders, then 10; an admin token.
    Expected: 9 gives `withheld: true` and `count: null`; 10 gives `count: 10` and `withheld: false`.
    Validates: 10, 15, 23

28. Seed mixed order states and call `sales_by_collection` and `orders_by_country`
    Input: orders in `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled`, `refunded` for one collection and country, at least 10 in the counted states.
    Expected: only the `paid`, `routed` and `fulfilled` orders are counted.
    Validates: 10, 11, 25

29. Seed refunds of every reason and call `refunds_by_reason`
    Input: at least 10 approved refunds of each `RefundReason` plus a pending and a rejected refund.
    Expected: four groups, counts equal the approved refunds only.
    Validates: 12, 15

30. Seed delivered orders with known paid and delivered times and call `delivery_days_by_country`
    Input: 10 orders to one country with 4, 5, 5, 5, 6, 6, 6, 7, 8, 9 days between paid and delivered; 3 orders to another.
    Expected: the first country returns a median of 6 days; the second is withheld.
    Validates: 13, 15

31. Seed delivered orders with promises and call `on_time_by_country`
    Input: 12 delivered orders to one country, 9 on or before the promise and 3 after; 5 more delivered orders with no promise; 3 delivered orders to a second country.
    Expected: the first country shows `count: 9` and `late: 3`; the orders without a promise are not counted; the second country is withheld.
    Validates: 14, 15

32. Pay an order and assert the promise
    Input: a quote with `production_days = 5`, hold 60 minutes, destination `US` with `TRANSIT_DAYS_BY_COUNTRY=US=7`, then confirm payment.
    Expected: `promised_ship_by` is the release time plus 5 days, `promised_delivery_by` is that plus 7 days, and the adjustment event meta lists the production days, transit days and both dates.
    Validates: 3, 4, 5

33. Pay an order whose quote had no production days
    Input: a quote with `production_days = null`, then confirm payment.
    Expected: both promised dates are null and the order is not counted in `on_time_by_country` after delivery.
    Validates: 5, 14

34. Replay and change attempts on the dates
    Input: replay the payment confirmation; change `TRANSIT_DAYS_DEFAULT` and call confirm again on a different order; report delivery twice for one order.
    Expected: the replay is refused as an illegal transition and the dates do not move; the first order keeps its dates after the setting changes; `delivered_at` keeps its first value.
    Validates: 5, 6, 24

35. Call the insights route with every refusal case
    Input: no token; a customer token; an unknown name; a range of 400 days; an end before its start.
    Expected: `401`, `403`, `422`, `422`, `422` in the standard error envelope; no audit record for refused calls; one audit record for a successful call.
    Validates: 15, 16, 22

36. Run the migration both ways and the schema check
    Input: `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, then `alembic check`.
    Expected: all succeed, existing orders keep null dates, and no drift is reported.
    Validates: 1, 2

37. Run the insights and promise tests on PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check` and the whole suite on the default database.
    Expected: the same results on both databases, clean lint and format, and every existing test still passing.
    Validates: 1 to 20

---

Total: 20 build tasks + 6 verifications + 11 validations = 37 tasks.
