# Paintacles Backend — Build Plan

S blind skeleton → totality of the domain-based architecture.
Stack: FastAPI, SQLAlchemy async, Alembic, taskiq + Redis, PostgreSQL, R2.
Conventions: `.agents/references/principles.md`, `fastapi-backend-architecture`,
`shopify-schema-reference` (design reference only — Paintacles never calls Shopify).

Conventions used below: each build task names the exact file/function,
the gap it closes, and what gets built. Verification = trace the code.
Validation = run it.

---

## Build Tasks (24)

### Foundation

1. Create Alembic foundation in `alembic.ini` + `alembic/env.py` + `alembic/versions/`
   Gap: No migration path exists; schema has nowhere to land.
   Build: Initialize Alembic with async engine, single `Base` import order, autogenerate-ready `env.py`.
   Touches: `alembic.ini`, `alembic/env.py`, `alembic/versions/.keep`

2. Add auth principals and guards in `core/security.py` + `core/dependencies.py`
   Gap: No customer/admin identity; mutating routes cannot enforce `require_customer` / `require_admin`. [auth]
   Build: Add password hashing, JWT issue/verify, and `require_customer` / `require_admin` FastAPI dependencies.
   Touches: `core/security.py:hash_password/verify_password/issue_token`, `core/dependencies.py:require_customer/require_admin`

3. Add edge security in `main.py` + `core/rate_limit.py`
   Gap: No CORS policy, security headers, or rate limits; checkout/webhooks are exposed to brute force and flooding.
   Build: Add CORS allowlist, security headers middleware, per-IP/per-key sliding-window limits (429 with `Retry-After`) on checkout, auth, and webhook routes.
   Touches: `main.py:middleware`, `core/rate_limit.py:limit()`

4. Add observability base in `core/logging.py` + `core/middleware.py` + `main.py`
   Gap: No structured logs, correlation IDs, or readiness signal; failures are undebuggable in production.
   Build: Add JSON request logging with `X-Request-ID` propagation, provider-call correlation IDs, `/health` + `/ready` (DB + Redis checks).
   Touches: `core/logging.py:configure()`, `core/middleware.py:request_id`, `main.py:/ready`

### Catalog, customers, inventory, media

5. Create catalog persistence and contracts in `domains/catalog/models.py` + `schemas.py`
   Gap: `Product`, `Variant`, `Image`, `Collection` have no ORM models or Pydantic I/O separation.
   Build: Add UUID-PK models with slug/SKU uniqueness, enum status, JSONB attributes; separate Create/Update/Response schemas.
   Touches: `domains/catalog/models.py`, `domains/catalog/schemas.py`

6. Build catalog vertical slice in `domains/catalog/repository.py` + `service.py` + `router.py`
   Gap: Catalog router exposes zero endpoints; slug-uniqueness and variant-integrity unenforced.
   Build: Implement CRUD with `selectinload` (no N+1), service-level slug-conflict rejection, paginated list routes.
   Touches: `domains/catalog/repository.py`, `domains/catalog/service.py`, `domains/catalog/router.py`

7. Create customers vertical in `domains/customers/models.py` + `schemas.py` + `repository.py` + `service.py` + `router.py`
   Gap: No `Customer` / `Address` entities; checkout has no owner to scope carts against.
   Build: Add models with unique email, address FK, ownership-checked CRUD routes under `require_customer`.
   Touches: `domains/customers/*` (models, schemas, repository, service, router)

8. Create inventory vertical in `domains/inventory/models.py` + `service.py` + `router.py`
   Gap: No `Location` (= one row per POD provider), `InventoryItem`, `InventoryLevel` to reconcile provider stock.
   Build: Add models plus sync service upserting levels from adapter snapshots with deterministic ordering.
   Touches: `domains/inventory/models.py`, `domains/inventory/service.py:sync_levels()`, `domains/inventory/router.py`

9. Add artwork pipeline in `shared/storage/r2.py` + `domains/catalog/artwork_service.py`
   Gap: No validated, immutable artwork revisions; fulfillment has no frozen snapshot to print from.
   Build: Add R2 put/get with size/type validation, revision-per-upload, `freeze_for_order()` snapshot reference.
   Touches: `shared/storage/r2.py`, `domains/catalog/artwork_service.py:freeze_for_order()`

10. Add public media serving in `shared/storage/public.py` + `domains/catalog/router.py`
    Gap: Storefront has no way to serve product images (public URLs, CORS, upload grants).
    Build: Add R2 public-bucket reads, presigned upload URLs for admin, CORS rules, image→variant association endpoints.
    Touches: `shared/storage/public.py:public_url()/presigned_upload()`, `domains/catalog/router.py:images`

### Money, orders, fulfillment

11. Build pricing engine in `domains/orders/pricing.py`
    Gap: No deterministic price/tax/shipping/ETA computation; checkout has nothing trustworthy to reprice from.
    Build: Add pure function `price(cart, address, catalog_snapshot)` returning minor-unit breakdown (items, discount, tax, shipping, total) + provider-choice rationale.
    Touches: `domains/orders/pricing.py:price()`

12. Create orders vertical in `domains/orders/models.py` + `schemas.py` + `service.py` + `router.py`
    Gap: No `Cart`, `Order`, `OrderItem`, idempotency-key or ledgered adjustment entities; client totals trusted by nothing yet.
    Build: Add models plus `checkout()` that reprices via `pricing.price()`, enforces one-order-per-idempotency-key, emits ledger events, exposes customer order-tracking reads.
    Touches: `domains/orders/models.py`, `domains/orders/service.py:checkout()`, `domains/orders/router.py`

13. Create payments vertical in `domains/payments/models.py` + `service.py` + `router.py`
    Gap: No payment intent/transaction ledger; nothing blocks fulfillment before payment confirmation.
    Build: Add `Payment` with `pending→confirmed→refunded` enum, initiate/verify service, `refund()` requiring a `RefundReason` (`defect`, `lost`, `preference`, `cancel_pre_production`), and `assert_paid()` guard consumed by fulfillment. `preference` refunds settle without provider recovery; `defect`/`lost` refunds open a provider claim (see task 16).
    Touches: `domains/payments/models.py:Payment/RefundReason`, `domains/payments/service.py:initiate()/verify()/refund()/assert_paid()`, `domains/payments/router.py`

14. Create fulfillment vertical in `domains/fulfillment/models.py` + `service.py` + `router.py`
    Gap: No `Fulfillment` entity or `created→routed→fulfilled→shipped→delivered` (+cancelled) state machine.
    Build: Add model with transition guard table; `route()` calls `assert_paid()` then adapter, rejects illegal jumps with 409.
    Touches: `domains/fulfillment/models.py`, `domains/fulfillment/service.py:route()/transition()`

15. Implement POD adapters in `domains/fulfillment/adapters/printify.py` + `printful.py` + `registry.py`
    Gap: `ProviderAdapter` protocol has zero implementations; provider quirks would leak into core.
    Build: Implement both adapters (create/cancel/status/tracking + external-ID mapping), `registry.get(provider)` selector; core imports protocol only.
    Touches: `domains/fulfillment/adapters/printify.py`, `printful.py`, `registry.py:get()`

16. Build webhook ingestion in `domains/webhooks/router.py` + `service.py`
    Gap: No inbound endpoints; provider events cannot reconcile fulfillment/inventory.
    Build: Add per-provider endpoints with signature verification, provider-event-ID dedupe table, idempotent dispatch to fulfillment/inventory services. Add provider-claim intake (`claim_opened`/`claim_approved`/`claim_denied` events with photo evidence refs, 30-day eligibility guard) so `defect`/`lost` refunds from task 13 reconcile against provider recovery instead of silently becoming losses.
    Touches: `domains/webhooks/service.py:ingest()/record_claim()`, `domains/webhooks/router.py`, `domains/webhooks/models.py:ProcessedEvent/ProviderClaim`

17. Create admin operations surface in `domains/admin/router.py` + `service.py`
    Gap: No manual review queue, price overrides, force-fulfill, or cancel-after-route; unsafe actions have no explicit-intent path.
    Build: Add `require_admin` routes for review queue, override (with reason + audit), force-fulfill and post-ship cancel (dual confirmation).
    Touches: `domains/admin/service.py:override()/force_fulfill()`, `domains/admin/router.py`, `main.py:admin mount`

18. Build notifications in `workers/tasks/notify.py` + `shared/notify.py` (SendPulse)
    Gap: Order confirmations, shipping updates, and failure alerts exist nowhere; customers hear nothing.
    Build: Add event→template mapping (confirm, shipped, delivered, failed) behind a vendor port, SendPulse adapter (email now, SMS later without new vendor), exactly-once send per state transition, bounded retries.
    Touches: `shared/notify.py:render()/should_send()/SendPulseAdapter`, `workers/tasks/notify.py:send_notification()`

19. Wire background tasks in `workers/tasks/*.py` (taskiq)
    Gap: Provider sync, webhook retries, notifications run nowhere; no backoff ceiling or dead-letter.
    Build: Add taskiq tasks with `max_retries`, exponential backoff, primitive args only; failures land in dead-letter table. Queue is taskiq + `taskiq-redis` (async-native; Celery deliberately not used).
    Touches: `workers/tasks/sync.py`, `workers/tasks/notify.py`, `workers/taskiq_app.py:scheduler`

### Contracts, audit, harness, docs, CI

20. Enforce list/error contracts in all routers (`domains/*/router.py`, `domains/admin/router.py`)
    Gap: Routers lack `PaginatedResponse` lists and `ErrorResponse` envelopes; status codes inconsistent.
    Build: Wrap every list route in `PaginatedResponse.build()`, every error in `ErrorDetail` codes, 409 on state conflicts.
    Touches: `domains/*/router.py`, `core/errors.py:ErrorDetail`

21. Add append-only audit trail in `shared/audit.py` + `domains/orders/models.py:OrderEvent`
    Gap: Order/payment/fulfillment mutations leave no attributable history for reconciliation.
    Build: Add `AuditEvent` writer called from order/payment/fulfillment/admin services with actor-or-provider-event attribution.
    Touches: `shared/audit.py:record()`, migrations for audit tables

22. Create test harness in `tests/conftest.py` + `tests/factories.py`
    Gap: No test DB, fixtures, or factories; validation tasks have nothing to run on.
    Build: Add async test engine with per-test transactions, factories for customer/product/order/fulfillment, auth-header helpers.
    Touches: `tests/conftest.py:db_session/client`, `tests/factories.py`

23. Write per-domain API docs in `docs/api/*.md`
    Gap: Frontend has no contract reference per domain; changes go unannounced.
    Build: Add one doc per domain (routes, shapes, errors, examples) plus a changelog entry per contract change.
    Touches: `docs/api/catalog.md`, `orders.md`, `payments.md`, `fulfillment.md`, `webhooks.md`, `admin.md`

24. Add CI in `.github/workflows/ci.yml`
    Gap: No automated gate; lint, tests, and migration drift go unchecked on PRs.
    Build: Add pipeline running `ruff check`, `pytest`, and `alembic check` (autogenerate-no-diff) on every PR.
    Touches: `.github/workflows/ci.yml`

---

## Verification Tasks (10)

25. Verify auth fail-closed across mutating routes
    Check: Unauthenticated `POST /api/v1/orders/checkout` → 401; customer A reading customer B order → 403 (not 404); no provider call or DB write on denied requests.
    Method: Trace `require_customer`/`require_admin` injection in each router + service entry asserts.

26. Verify server repricing rejects client totals
    Check: Checkout with tampered `total` returns server-computed total; amounts stored as integers; float totals impossible at schema level.
    Method: Read `domains/orders/service.py:checkout()` + `schemas.py` field types.

27. Verify pricing determinism
    Check: Same cart + address + catalog snapshot → byte-identical breakdown on repeat calls; provider rationale names the winning rule.
    Method: Read `domains/orders/pricing.py:price()` for hidden inputs (clocks, randomness, live provider reads).

28. Verify checkout idempotency
    Check: Same idempotency key twice → same order id, single payment intent, single adapter call.
    Method: Trace key → order lookup → early-return path in `checkout()` and `route()`.

29. Verify webhook dedupe and ordering guards
    Check: Replayed provider event id → acknowledged without re-transition; `delivered`-before-`shipped` rejected; bad signature → 401 before any write.
    Method: Read `domains/webhooks/service.py:ingest()` dedupe + state-machine guard order.

30. Verify fulfillment state machine has no silent jumps
    Check: Every transition in `transition()` is allow-listed; illegal jump raises domain error mapped to 409; cancel-after-ship requires admin path.
    Method: Read transition table + router error mapping.

31. Verify adapter isolation
    Check: Zero imports of provider SDKs outside `domains/fulfillment/adapters/`; services reference `ProviderAdapter` protocol + `registry.get()` only.
    Method: Grep imports for `printify`/`printful` across `domains/` excluding `adapters/`.

32. Verify admin unsafe actions need explicit intent + audit
    Check: Override/force-fulfill/post-ship-cancel reject without reason + confirmation; each writes an audit row with actor id.
    Method: Read `domains/admin/service.py` guard order + `shared/audit.py:record()` call sites.

33. Verify notifications send exactly once per transition
    Check: Re-delivery of the same state event does not resend; template render failures never block the state commit.
    Method: Read `shared/notify.py:should_send()` + task call site (after commit, not before).

34. Verify contract uniformity
    Check: All list endpoints return `{items, total, page, page_size, pages}`; all errors match `ErrorResponse`; no bare `HTTPException(detail=str)`.
    Method: Read each router's response models + exception sites.

---

## Validation Tasks (10)

35. Run migration autogenerate + dry-run to validate tasks 1, 5
    Input: `alembic revision --autogenerate`, `upgrade head`, `downgrade -1`, `upgrade head` on empty DB.
    Expected: Clean apply/rollback, no import-order errors, FK/indexes present.
    Validates: 1, 5

36. Seed and exercise catalog + media path to validate tasks 5–6, 9–10
    Input: Run `scripts/seed.py`; `POST /catalog/products`; duplicate-slug POST; presigned upload → public fetch of an image.
    Expected: 201 → 409 `slug_conflict`; uploaded bytes fetchable at public URL; variant-image link persists.
    Validates: 5, 6, 9, 10

37. Execute duplicate-checkout test to validate tasks 11–13
    Input: Same idempotency key + cart posted twice (second with tampered total and different shipping).
    Expected: Same order id both times; one payment intent; stored total equals server price, not client total.
    Validates: 11, 12, 13

38. Replay provider webhook to validate tasks 14, 16
    Input: Valid signed `shipped` event, exact replay, then out-of-order `delivered` for unshipped fulfillment.
    Expected: 200 applied → 200 deduped-noop → 409 rejected; one audit row per real transition.
    Validates: 14, 16

39. Inject provider failure to validate tasks 15, 19
    Input: Adapter raises timeout on `create_fulfillment_order` with worker running.
    Expected: Bounded retries with backoff, then dead-letter row + `route_failed` state; no duplicate provider orders on recovery.
    Validates: 15, 19

40. Attempt cross-customer access to validate task 2
    Input: Customer A token fetching customer B order, cart, address; admin-only refund as customer.
    Expected: 403s with `forbidden` code; no data leaked in bodies.
    Validates: 2

41. Exercise admin override flow to validate tasks 17, 21
    Input: Admin price override without reason → without confirmation → with both; then read audit trail.
    Expected: 422 → 422 → 200 with ledgered adjustment; audit row carries admin id + reason.
    Validates: 17, 21

42. Assert notification single-send to validate task 18
    Input: Drive order through `paid → routed → shipped`, redelivering each event twice.
    Expected: One message per transition (3 total); redeliveries send nothing.
    Validates: 18

43. Burst rate-limited routes to validate task 3
    Input: 100 rapid checkout attempts + 100 unsigned webhook posts from one IP.
    Expected: 429s with `Retry-After` after threshold; legitimate key-authenticated traffic unaffected; no orders created by floods.
    Validates: 3

44. Run full suite + CI green to validate everything
    Input: `pytest` (auth, money, idempotency, webhook dedupe, state machines, notifications) + `ruff check` + `alembic check`.
    Expected: All pass; coverage over `checkout`, `price`, `route`, `transition`, `ingest`, `override`, `refund`, `record_claim`.
    Validates: 1–24

---

## Amendment A — Serverless dual runner (3)

45. Add `TASK_RUNNER` switch with outbox + pull route in `workers/runner.py` + `workers/taskiq_app.py` + `domains/webhooks/router.py`
    Gap: Taskiq needs a live worker process; serverless deployments have none, so tasks would never run.
    Build: Add `TASK_RUNNER=worker|route` (from `.env`): worker mode runs `taskiq worker` on Redis; route mode persists task intents to an outbox table and secret-guarded `POST /internal/tasks/pull` (external cron) claims due intents (`SELECT … FOR UPDATE SKIP LOCKED`) and executes the same plain async functions inline. Webhook ingestion stays synchronous in-route in both modes. Document timeout/chunking/at-least-once constraints.
    Touches: `workers/runner.py:run()`, `workers/taskiq_app.py:broker`, `domains/webhooks/router.py:pull_tasks`, `alembic/versions/*:task_outbox`, `.env.example:TASK_RUNNER/TASK_PULL_SECRET`

46. Verify pull-route guards and claim semantics
    Check: Missing/wrong pull secret → 401 before any claim; concurrent pulls never double-execute (row lock held through completion or timeout-release); route-mode execution path calls the identical function objects as worker mode.
    Method: Read pull-route guard order + claim query + runner dispatch table.

47. Run both runners against the same workload to validate task 45
    Input: Enqueue sync + notify intents; run once under `TASK_RUNNER=worker`, reset, run again under `TASK_RUNNER=route` via pull endpoint (including a double-pull race).
    Expected: Identical end state both modes; race produces one execution + one noop-claim; failures land in dead-letter in both.
    Validates: 45

---
Total: 25 builds + 11 verifications + 11 validations = 47 tasks

## Later domains

Built after this plan, each with its own plan and spec: wishlist ([spec](wishlist/spec.md)), reviews and ratings ([spec](reviews/spec.md)), and the email preference switches they added (build plan: [plan-wishlist-reviews-email-prefs.md](plan-wishlist-reviews-email-prefs.md); contract: [api/notify.md](api/notify.md)).
