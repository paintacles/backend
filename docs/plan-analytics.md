# Build Plan: Analytics (gateway to Umami, server events, business insights)

Status: planned (2026-10-19). Nothing built yet.
Branch: `indigo/festive-ramanujan-a1175v` (the branch this session is assigned).
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
behavior contract in `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Umami is already running elsewhere and is not built or managed here. This repository only needs its
address and website id as environment variables, and sends events to it.

Four slices, each finished (code, tests, docs) before the next starts:

1. Foundation: settings, boot checks, event catalog, Umami adapter, test fake. (tasks 1 to 7)
2. Gateway: the public route the storefront calls. (tasks 8 to 12)
3. Server events: facts raised by orders, fulfillment, payments, reviews and notify. (tasks 13 to 19)
4. Business insights: admin read-only summaries from data other domains already own. (tasks 20 to 29)

Docs and env (tasks 30 to 32) close each slice they belong to, then are completed at the end.
Slices 1 to 3 are the core. Slice 4 is read-only and can ship later without affecting the others.

No database migration is needed: the domain is stateless (spec: Statelessness). No scheduled sweep is
needed, so nothing is added to `workers/scheduler.py` or the `/internal` mirror.

---

## Reconciliation with the merged code

| Idea | What exists | Consequence |
|---|---|---|
| Caller address | `core/rate_limit.py: client_ip()` reads `TRUSTED_PROXY_HEADER` and `TRUSTED_PROXY_HOPS` | Reuse it for the address forwarded to Umami. Without the header every visitor would look like the gateway, so the boot check requires it when analytics is on |
| Device label | `shared/useragent.py: device_label()` | Not used. Umami derives device class from the browser identification we forward |
| Search words | `catalog` keeps anonymous daily `SearchTerm` counts and a `SearchInsightsResponse` | Reused as the only home of search words. Umami gets only a result bucket |
| Product views | `POST /catalog/products/{id}/view` feeds recommendations | Untouched. Analytics never feeds recommendations (spec: Non-Goals) |
| Reliable async work | `domains/ops/service.py: enqueue()` writes the outbox in the caller's transaction, `workers/dispatch.py` is the pattern | Server events use `enqueue("analytics.forward", ...)` the same way emails do |
| Tasks | `workers/tasks/notify.py` (retry labelled task), `workers/runner.py` (route-mode execution) | New `workers/tasks/analytics.py` follows the notify task |
| Admin reads | `domains/admin/console_router.py`, `current_admin`, `audit.record()` | The insights route follows the same pattern and records each read |
| Config and boot | `core/config.py` helpers (`_env_int`), `core/boot.py: problems()` | New settings and boot problems follow them. Production refuses a half-configured analytics |
| HTTP client | `httpx2` with explicit timeouts in `domains/fulfillment/adapters/http.py` | Analytics gets its own small client. It does not import from the fulfillment adapters (domains stay separate) |
| Test doubles | `tests/flutterwave_fake.py`, `tests/fake_r2.py` | New `tests/umami_fake.py` in the same style |

---

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| D1 | One Umami website for the storefront | `UMAMI_WEBSITE_ID` is a single id |
| D2 | Analytics is off until configured | `ANALYTICS_ENABLED` defaults to `false`; when `true`, production refuses to boot without the Umami settings |
| D3 | Browser events | Forwarded after the response, 3 second timeout, never retried, dropped on failure |
| D4 | Server events | Queued with the business change inside a savepoint, retried by the worker, then a dead letter |
| D5 | Gateway responses | `204` on accept or silent drop, `422` on a catalog violation, `413` over 2 KB, `429` over the rate limit |
| D6 | Privacy signals | `Sec-GPC: 1` or `DNT: 1` discards the event and still answers `204` |
| D7 | Rate limit | 120 per minute per caller address, kept in memory (not shared), because it blunts abuse and is not meant to be exact |
| D8 | Minimum group size for insights | 10, settable from 5 to 1000 |
| D9 | Insights | Computed on demand, never stored, admin only, each read audit logged |
| D10 | Country and device | Derived by Umami from the forwarded address and browser identification. This API stores neither |

## Open questions for the owner

These do not block slices 1 and 2. Each blocks the task named.

| # | Question | Blocks |
|---|---|---|
| Q1 | Does the running Umami keep region or city as well as country? The spec wants country level only. If it keeps finer geography, either accept that for the Umami deployment or decide how the forwarded address should be coarsened | task 40, 56 |
| Q2 | Is there a stored promised delivery date on the order or fulfillment? `order_delivered.on_time` and the delivery performance insight need one | tasks 16, 22 |
| Q3 | What are the storefront page routes? The path template list in task 3 must match them | tasks 3, 36 |
| Q4 | Does the order carry a gift flag or a ship-to name different from the buyer? A "gift share" insight needs it. It is out of this plan until answered | none |

---

## Slice 1: Foundation

1. Add `analytics_enabled()`, `umami_settings()` and `analytics_min_group()` in `core/config.py`
   Need: nothing reads the Umami address, website id, hostname, timeout or switch yet.
   Build: add `ANALYTICS_ENABLED` (default `false`), `UMAMI_URL` (https, trailing slash removed), `UMAMI_WEBSITE_ID` (UUID), `UMAMI_HOSTNAME`, `ANALYTICS_TIMEOUT_SECONDS` (`_env_int`, default 3, 1 to 10), `ANALYTICS_MIN_GROUP` (`_env_int`, default 10, 5 to 1000), returned as a frozen `UmamiSettings` dataclass like `FlutterwaveSettings`.
   Touches: `core/config.py`

2. Add analytics problems to `core/boot.py: problems()`
   Need: production must not start with analytics on and no destination, or with a proxy header unset (every visitor would get the gateway's country).
   Build: when `ANALYTICS_ENABLED` is true, report each missing or invalid value among `UMAMI_URL` (must be https and not loopback), `UMAMI_WEBSITE_ID` (UUID), `UMAMI_HOSTNAME`, and `TRUSTED_PROXY_HEADER`. Names only, never values.
   Touches: `core/boot.py: problems()`

3. Add the event catalog and reducers in `domains/analytics/allowlist.py`
   Need: the closed list of events, keys and values must exist once in code, mirroring the spec table.
   Build: `BROWSER_EVENTS` and `SERVER_EVENTS` mapping name to key to allowed values (or the slug rule `^[a-z0-9][a-z0-9-]{0,79}$`); `PATH_TEMPLATES` for the storefront pages (home, `/products/{slug}`, `/collections/{slug}`, search, cart, checkout steps, wishlist, `/account/*`, `/orders/:id`); `reduce_path()` (drops query and fragment, maps to a template, `/other` for no match or an `@`); `reduce_referrer()` (external hostname only). Empty `__init__.py` alongside.
   Touches: `domains/analytics/__init__.py`, `domains/analytics/allowlist.py`

4. Add `BrowserEvent` in `domains/analytics/schemas.py`
   Need: the gateway body must be a closed shape, not a free dictionary.
   Build: Pydantic model with `extra="forbid"`, `name`, optional `path`, optional `referrer`, and `data: dict[str, str]`, with a validator that checks `name`, each key and each value against `BROWSER_EVENTS`, requires `path` for `pageview`, and caps the body at the catalog limits.
   Touches: `domains/analytics/schemas.py`

5. Add `UmamiClient` in `domains/analytics/umami_client.py`
   Need: one adapter owns the Umami call so it can be swapped (principle 2) and so the payload is built in one place.
   Build: `UmamiClient.send(event, *, user_agent, address)` that POSTs to `{UMAMI_URL}/api/send` with `type`, `payload` (`website`, `hostname`, `url`, `referrer`, `name`, `data`) and the forwarded `User-Agent` and `X-Forwarded-For` headers; explicit `httpx2.Timeout`; any transport or non-2xx result raises `UmamiError`; nothing is logged beyond event name and status.
   Touches: `domains/analytics/umami_client.py`, `domains/analytics/errors.py`

6. Add a fake Umami in `tests/umami_fake.py`
   Need: tests must assert on exactly what would leave the building without a network.
   Build: an `httpx2.MockTransport` recorder that stores each request's URL, headers and JSON, with switches for 500 and timeout, plus a pytest fixture that installs it.
   Touches: `tests/umami_fake.py`, `tests/conftest.py`

7. Add `scripts/verify_umami.py`
   Need: a way to send one of each event to the owner's real Umami and see country level results, as `scripts/verify_notify.py` does for email.
   Build: reads the same env vars, sends every catalog event once with fixed harmless values, prints the Umami response status, never prints the website id in full.
   Touches: `scripts/verify_umami.py`

## Slice 2: Gateway

8. Add the `analytics` surface in `core/rate_limit.py`
   Need: the public route needs its own ceiling, not the 200 per minute default.
   Build: add `"analytics": "120/minute"` to the rate table keyed by `client_ip`, leave it out of `SHARED_SURFACES`.
   Touches: `core/rate_limit.py`

9. Limit the body of `POST /analytics/events` to 2 KB
   Need: a public route must not accept large bodies.
   Build: reject a request whose `Content-Length` or read size exceeds 2048 bytes with the standard `413` envelope, using a per-path limit in `BodyLimitMiddleware` if it supports one, otherwise a size check at the top of the handler.
   Touches: `core/middleware.py: BodyLimitMiddleware` or `domains/analytics/router.py`

10. Add `accept_browser_event()` in `domains/analytics/service.py`
    Need: the rules (disabled, privacy signals, reduction, forward) belong in a service, not the route.
    Build: return without forwarding when analytics is disabled or `Sec-GPC`/`DNT` is `1`; otherwise reduce `path` and `referrer`, build the forward call from the validated event plus the caller's `User-Agent` and `client_ip(request)`, and return a callable for the background task. Swallow `UmamiError` there with one warning log line (no address, no agent).
    Touches: `domains/analytics/service.py`

11. Add `POST /analytics/events` in `domains/analytics/router.py`
    Need: the storefront needs one public route.
    Build: `@router.post("/analytics/events", status_code=204)` decorated with `@limit("analytics")`, taking `BrowserEvent`, handing the forward to `BackgroundTasks`, returning `Response(status_code=204)`. No auth dependency, no database dependency.
    Touches: `domains/analytics/router.py`

12. Mount `analytics_router` in `main.py`
    Need: the route must be reachable under `/api/v1` like every other domain.
    Build: import and `app.include_router(analytics_router, prefix="/api/v1")` beside the other domain routers.
    Touches: `main.py`

## Slice 3: Server events

13. Add `record_server_event()` in `domains/analytics/events.py`
    Need: producers need one safe call that cannot hurt their transaction.
    Build: validate name and data against `SERVER_EVENTS`; return at once when analytics is disabled; open `db.begin_nested()` (a savepoint) and call `ops_service.enqueue(db, "analytics.forward", {name, data}, dedupe_key=...)` inside it; catch every exception, roll back only the savepoint, log one warning, return `False`.
    Touches: `domains/analytics/events.py`

14. Add the `analytics.forward` task in `workers/tasks/analytics.py`
    Need: queued server events must reach Umami, with bounded retries.
    Build: `forward_event(name, data)` labelled `retry_on_error` like `notify.send_email`, calling `UmamiClient.send` with the configured hostname and a fixed server-event URL (`/server/<name>`); a permanent refusal is recorded with `ops_service.record_failure("analytics.forward", ...)`. Register it wherever `notify.send_email` is registered for both worker mode and route-pull mode (`workers/runner.py`).
    Touches: `workers/tasks/analytics.py`, `workers/runner.py`, `workers/taskiq_app.py`

15. Raise `order_paid` in `domains/orders/service.py` beside `dispatch.enqueue_order_confirmation`
    Need: a sale should count exactly when payment confirmation commits.
    Build: after the confirmation enqueue, call `record_server_event(db, "order_paid", {"items": bucket(item_count), "collection": slug_or_mixed}, dedupe_key=f"order:{order.id}:paid")`. Bucket helper lives in `domains/analytics/allowlist.py`.
    Touches: `domains/orders/service.py` (near line 1013), `domains/analytics/allowlist.py`

16. Raise `order_delivered` in `domains/fulfillment/service.py` beside `dispatch.enqueue_order_delivered`
    Need: on-time delivery is the main care metric for a seasonal shop. Blocked by Q2.
    Build: call `record_server_event(db, "order_delivered", {"on_time": "yes" | "no"}, dedupe_key=f"order:{id}:delivered")`, comparing the delivery time with the stored promised date. If Q2 shows no promised date exists, skip this task and the matching insight, and say so in the spec Changelog.
    Touches: `domains/fulfillment/service.py` (near line 495)

17. Raise `refund_issued` in `domains/payments/service.py` beside `dispatch.enqueue_refund_decision`
    Need: refund reasons are a care metric. Only a refund decided in the customer's favor counts.
    Build: call `record_server_event(db, "refund_issued", {"reason": refund.reason.value}, dedupe_key=f"refund:{refund.id}")` on the approved path only.
    Touches: `domains/payments/service.py` (near line 853)

18. Raise `review_submitted` in `domains/reviews/service.py: submit()` and `submit_bulk()`
    Need: review volume and rating spread feed the care view.
    Build: after the review row is flushed, call `record_server_event(db, "review_submitted", {"rating": str(rating)}, dedupe_key=f"review:{review.id}:submitted")`, once per review in the bulk path.
    Touches: `domains/reviews/service.py`

19. Raise `email_unsubscribed` in `domains/notify/service.py: set_category()`
    Need: unsubscribe rate guards against nudges that hurt people.
    Build: when a category moves from enabled to disabled, call `record_server_event(db, "email_unsubscribed", {"category": category}, dedupe_key=f"unsub:{customer_id}:{category}:{day}")`. The dedupe key uses the customer id only inside the outbox key; the event data stays category only.
    Touches: `domains/notify/service.py: set_category()`

## Slice 4: Business insights

20. Add `suppress_small()` in `domains/analytics/insights.py`
    Need: no insight row may single out a customer.
    Build: a function taking rows with a `count`, returning them with `count` replaced by `withheld: true` when below `analytics_min_group()`, and a response model `InsightResult(items, withheld_groups)`.
    Touches: `domains/analytics/insights.py`, `domains/analytics/schemas.py`

21. Add `sales_by_collection_month()` in `domains/orders/repository.py`
    Need: seasonal demand per collection, from the order truth.
    Build: paid orders grouped by collection slug and calendar month in a date range; counts only, no amounts.
    Touches: `domains/orders/repository.py`

22. Add `delivery_performance()` in `domains/fulfillment/repository.py`
    Need: delivered on time per country and provider. Blocked by Q2.
    Build: counts of delivered fulfillments by shipping country, provider and on-time flag within a range, using the stored promised date.
    Touches: `domains/fulfillment/repository.py`

23. Add `stage_durations()` in `domains/fulfillment/repository.py`
    Need: where time goes between paid, printed and delivered.
    Build: median days per stage (hold, production, shipping) by provider and country, from existing fulfillment timestamps.
    Touches: `domains/fulfillment/repository.py`

24. Add `refund_counts_by_reason()` in `domains/payments/repository.py`
    Need: refund rate by reason, as a care metric.
    Build: counts per `RefundReason` and month, plus total paid orders for the same range for the rate.
    Touches: `domains/payments/repository.py`

25. Add `email_health_by_category()` in `domains/notify/repository.py`
    Need: unsubscribe, bounce and complaint rates per email category.
    Build: counts of sent, bounced, complained and unsubscribed per category and week from the existing delivery ledger and preference rows. Counts only.
    Touches: `domains/notify/repository.py`

26. Add `repeat_customers_by_season()` in `domains/orders/repository.py`
    Need: do families return the next season.
    Build: for each season (year and collection season), count customers who paid in that season and in an earlier one, counts only; no customer id leaves the query.
    Touches: `domains/orders/repository.py`

27. Add `checkout_funnel_by_country()` in `domains/orders/repository.py`
    Need: carts, checkouts started and paid orders by shipping country, from the order truth (device is not available here).
    Build: three counts per country and week from carts, orders created and orders paid.
    Touches: `domains/orders/repository.py`

28. Add `GET /admin/analytics/insights/{name}` in `domains/analytics/admin_router.py`
    Need: administrators need one read route over all insights.
    Build: `Depends(current_admin)`, `name` from a fixed set, optional `from`, `to`, `group_by` validated per insight, calls the matching function in `insights.py` through `suppress_small`, and `audit.record(db, admin, "analytics.insight_read", target_type="insight", target_id=name)`. Read only.
    Touches: `domains/analytics/admin_router.py`, `domains/analytics/insights.py`

29. Mount `admin_router` for analytics in `main.py`
    Need: the admin route must be reachable under `/api/v1`.
    Build: import as `analytics_admin_router` and include it beside the other admin routers.
    Touches: `main.py`

## Docs and environment

30. Write `docs/api/analytics.md`
    Need: the storefront developer needs the gateway contract and examples.
    Build: route, headers the browser sends by itself (`Sec-GPC`, `DNT`), body shape, the catalog table, path reduction examples, error codes (`422`, `413`, `429`), the rule "send nothing the catalog does not list", and the admin insights routes with their parameters.
    Touches: `docs/api/analytics.md`

31. Add the analytics row to `docs/api/README.md`
    Need: every domain is listed there.
    Build: one table row linking `analytics.md`.
    Touches: `docs/api/README.md`

32. Add an Analytics section to `.env.example`
    Need: operators must see every new variable.
    Build: `ANALYTICS_ENABLED`, `UMAMI_URL`, `UMAMI_WEBSITE_ID`, `UMAMI_HOSTNAME`, `ANALYTICS_TIMEOUT_SECONDS`, `ANALYTICS_MIN_GROUP`, with a note that `TRUSTED_PROXY_HEADER` is required when analytics is on, and add them to the "required in production" header list conditionally.
    Touches: `.env.example`

---

## Verification tasks (read the code, trace the flow)

33. Verify no value outside the catalog can reach Umami
    Check: every field in the forwarded payload comes from a validated `BrowserEvent` or a configured setting; no raw header, query or body field is copied through.
    Method: trace `router.py` to `service.accept_browser_event()` to `UmamiClient.send()` and list each key placed in the payload.

34. Verify the forwarded address is the trusted one
    Check: the `X-Forwarded-For` sent to Umami is exactly `client_ip(request)`, never a value the caller put in the body or an untrusted header.
    Method: read `core/rate_limit.py: client_ip()` and the line in `umami_client.py` that sets the header.

35. Verify fail open at every producer
    Check: in tasks 15 to 19 an exception inside `record_server_event` cannot roll back or abort the surrounding transaction.
    Method: read `events.py` for the savepoint and the catch-all, then read each producer call site for anything outside the helper that could raise.

36. Verify path reduction covers every storefront route
    Check: order, account, checkout and token style paths never leave the API unreduced. Needs Q3.
    Method: compare `PATH_TEMPLATES` with the storefront route list and walk `reduce_path()` for each, including a path with a query string and a path with `@`.

37. Verify the disabled state is inert
    Check: with `ANALYTICS_ENABLED=false` the gateway forwards nothing, no outbox row is queued, and no Umami setting is read.
    Method: read `service.accept_browser_event()` and `record_server_event()` for the early return and any settings access before it.

38. Verify logging carries no personal detail
    Check: no analytics log line contains an address, a browser identification, a full path with its query, a body, or a website id.
    Method: grep `domains/analytics` and `workers/tasks/analytics.py` for `log.` calls and read each message.

39. Verify the insights route is admin only, audited and suppressed
    Check: the route requires `current_admin`, writes an audit row, and every insight passes through `suppress_small`; no insight returns an id, name, email or amount.
    Method: read `admin_router.py` and each repository function from tasks 21 to 27.

40. Verify the Umami `/api/send` contract against the deployed version
    Check: the field names, the `User-Agent` and `X-Forwarded-For` handling, the stored geography (Q1), and the session salt rotation match the owner's Umami release.
    Method: read the Umami release notes or source for the deployed version, then use `scripts/verify_umami.py` (task 7) with the owner.

## Validation tasks (execute)

41. Call `POST /api/v1/analytics/events` with a valid `pageview` and assert the forwarded request
    Input: `{"name": "pageview", "path": "/products/mug-sunrise?utm=x"}`, a `User-Agent` header, `TRUSTED_PROXY_HEADER` set to a test header carrying `203.0.113.7`.
    Expected: `204`; `tests/umami_fake.py` recorded one request with URL `/products/mug-sunrise`, the same agent, `X-Forwarded-For: 203.0.113.7`, and no other keys.
    Validates: 3, 4, 5, 10, 11, 33, 34

42. Call the gateway with each catalog violation
    Input: unknown name; extra top-level key; extra data key; value outside a closed set; slug of 81 characters; `data` containing an `@`; `email` as a key; `order_id` as a key; empty body.
    Expected: `422` with the standard envelope each time; the fake recorded nothing.
    Validates: 3, 4, 33

43. Run a path reduction table test
    Input: `/`, `/products/a-b`, `/products/a-b?x=1#y`, `/orders/3f2a...` (a UUID), `/orders/PT-1042`, `/account/addresses`, `/checkout/payment`, `/a@b.com`, `/unknown/thing`.
    Expected: `/`, `/products/a-b`, `/products/a-b`, `/orders/:id`, `/orders/:id`, `/account/*`, `/checkout/payment`, `/other`, `/other`.
    Validates: 3, 36

44. Send events with privacy signals
    Input: a valid event with `Sec-GPC: 1`, another with `DNT: 1`.
    Expected: `204` both times; the fake recorded nothing.
    Validates: 10

45. Send events with analytics disabled
    Input: `ANALYTICS_ENABLED=false`, a valid browser event, then a paid order through checkout.
    Expected: `204`; the fake recorded nothing; the outbox has no `analytics.forward` row.
    Validates: 1, 10, 13, 37

46. Make Umami fail and assert the shopper never sees it
    Input: the fake returns `500`, then times out, for a valid browser event.
    Expected: `204` both times within the configured timeout bound; one warning logged; no exception reaches the client.
    Validates: 5, 10, 11

47. Exceed the rate limit
    Input: 121 valid events from one address within a minute.
    Expected: the first 120 return `204`; the 121st returns `429` with code `rate_limited`.
    Validates: 8, 11

48. Send an oversized body
    Input: a body of 3000 bytes.
    Expected: `413` with the standard envelope; the fake recorded nothing.
    Validates: 9

49. Pay for an order and assert exactly one server event is queued
    Input: a normal checkout through payment confirmation with analytics enabled.
    Expected: one outbox row `analytics.forward` with `order_paid` and keys `items` and `collection` only; no amount, id or email anywhere in the payload.
    Validates: 13, 14, 15, 35

50. Roll back a payment confirmation and assert no event exists
    Input: force the payment confirmation transaction to roll back after the producer call.
    Expected: no `analytics.forward` row.
    Validates: 13, 15

51. Inject a producer failure
    Input: make `ops_service.enqueue` raise inside `record_server_event` during order confirmation.
    Expected: the order is still confirmed and committed; the confirmation email row still exists; one warning logged.
    Validates: 13, 35

52. Replay the same server event and run the worker task against a failing Umami
    Input: enqueue the same dedupe key twice; run `forward_event` with the fake returning `500` until retries are exhausted.
    Expected: one outbox row for the key; after the bounds, a dead letter named `analytics.forward`; no effect on other tasks.
    Validates: 13, 14

53. Assert each other producer queues the right event and nothing more
    Input: deliver an order (on time and late), approve a refund for each reason, submit a review (single and bulk of 3), turn off one email category.
    Expected: `order_delivered` with `on_time` matching, `refund_issued` with its reason, 1 and 3 `review_submitted` with only `rating`, one `email_unsubscribed` with only `category`; none for denied refunds.
    Validates: 16, 17, 18, 19

54. Run the insights suppression test
    Input: seed a group of 9 and a group of 10 paid orders for the same collection and month; call the insight as an admin.
    Expected: the 10 group shows its count; the 9 group shows `withheld: true` and no number; an unauthenticated call returns `401`; a customer token returns `403`; one audit row `analytics.insight_read` per admin call.
    Validates: 20, 21, 28, 39

55. Run each insight against seeded data on both SQLite and PostgreSQL
    Input: a fixed set of orders, fulfillments, refunds, deliveries and emails; run tasks 21 to 27 under the default test database and under `PAINT_TEST_DB_URL` pointing at PostgreSQL.
    Expected: the same counts on both; no query returns a customer id, name, email or amount.
    Validates: 21, 22, 23, 24, 25, 26, 27

56. Run `scripts/verify_umami.py` against the owner's Umami with the owner watching the dashboard
    Input: one of every catalog event from a test address.
    Expected: every event appears with the right name and data; the location shows country only (Q1); no address, id or amount appears anywhere in the event details.
    Validates: 5, 7, 40

57. Run the boot check tests
    Input: production environment with `ANALYTICS_ENABLED=true` and, in turn, each of `UMAMI_URL` (missing, `http://`, loopback), `UMAMI_WEBSITE_ID` (missing, not a UUID), `UMAMI_HOSTNAME` (missing), `TRUSTED_PROXY_HEADER` (missing) removed; then everything set.
    Expected: each case lists exactly its own problem by variable name without printing a value; the complete case passes; with `ANALYTICS_ENABLED=false` none of these is checked.
    Validates: 1, 2

58. Run a guard test over the whole event catalog
    Input: iterate `BROWSER_EVENTS` and `SERVER_EVENTS`; fail if any key name is in a forbidden set (`email`, `name`, `address`, `phone`, `order`, `customer`, `amount`, `currency`, `token`, `ip`, `query`, `text`) or any value set is open ended (not a closed list or the slug rule).
    Expected: passes now, and fails if someone adds a free text field later.
    Validates: 3, 33

59. Run `ruff check`, `ruff format --check` and the full test suite
    Input: the repository at the end of each slice.
    Expected: clean lint and format, and every existing test still passing alongside the new ones.
    Validates: 1 to 32

---

Total: 32 build tasks + 8 verifications + 19 validations = 59 tasks.
