# Paintacles Billing Domain: Build Plan (Flutterwave v4)

Status: DRAFT for review. No code changed.
Follows `plan-creator` format and `.agents/references/principles.md`.
Conventions used below: each task names the exact file/function, the gap it
closes, and what gets built. Verification = trace the code. Validation = run it.

---

## 1. What "billing" means here

Two pieces, split along the existing seam (principle 2, "Providers are adapters"):

| Piece | Home | Responsibility |
|---|---|---|
| Flutterwave v4 adapter | `domains/payments/flutterwave/` (new package) | Talks to Flutterwave: OAuth, encryption, customers, payment methods, charges, refunds. Implements the existing `PaymentProvider` port. `providers.py` already says Flutterwave "lands here as a second implementation without touching services". |
| Billing domain | `domains/billing/` (new) | Provider-agnostic money records: provider customer mapping, invoices, invoice lines, credit notes, receipts. No Flutterwave imports. |

Payments keeps owning charge/refund state. Billing owns the paper trail.

## 2. Findings that change the plan

1. **Payments is synchronous today.** `payments/service.py: initiate()` treats the charge result as final (`ok` or not). Flutterwave cards need `next_action` (3DS redirect, PIN, OTP, AVS) and confirm through webhooks. Payment needs a `REQUIRES_ACTION` state and a webhook-driven confirm path.
2. **Refunds are synchronous today.** `refund()` marks the payment and order `REFUNDED` the moment the provider returns `ok`. Flutterwave card refunds go `new -> pending -> succeeded/failed` and take 3 to 15 days. Order must only become `REFUNDED` on the `refund.completed` event.
3. **Currency is client-chosen.** `orders/schemas.py:39` accepts any 3-letter code (default `USD`). Flutterwave scope here is `USD` and `NGN` only. The pricing tables in `orders/pricing.py` are currency-agnostic integers (e.g. `GH: 1500`), so an NGN order would use USD-scale fees. See Decision D2.
4. **Amounts.** Flutterwave takes decimal major units (`"amount": 49.00`). `shared/money.py` uses `float`. The conversion must be `Decimal` at the adapter edge only.
5. **Card data path.** The v4 direct card flow has the merchant encrypt PAN/expiry/CVV with the AES key, so the PAN transits our server. That puts the API in PCI-DSS SAQ D scope and makes Sentry a leak risk (`main.py` enables Sentry, which attaches request bodies by default). See Decision D1.
6. **The Flutterwave skill was written for another project ("Calyph-ant").** It assumes Celery, subscriptions, `FLW_*` env names. Paintacles uses taskiq/outbox (Celery was removed in `4b5fdce`), has no subscriptions, and your env names are `FLUTTERWAVE_<ENV>_*`. This plan follows the skill's API facts and ignores its project-specific parts.
7. **Webhook id field is inconsistent in the Flutterwave docs.** The prose and sample payload use top-level `id`; the OpenAPI schema says `webhook_id`. The dedupe key must accept either and be confirmed against a real sandbox delivery (task 40).
8. **Signature scheme.** The docs show base64(HMAC-SHA256(raw body, secret)) in the `flutterwave-signature` header, but some sample code compares the header to the plain secret. Implement HMAC and confirm in sandbox (task 40).

## 3. Decisions needed before build

| # | Decision | Recommendation |
|---|---|---|
| D1 | Direct card API (PAN passes through our server, PCI SAQ D) vs Flutterwave hosted checkout (PAN never touches us). The local docs mention "Flutterwave standard" but contain no endpoint reference for it, so I could not verify it. | Verify hosted checkout in the Flutterwave dashboard/docs first. If it exists, prefer it and drop tasks 14, 22, 24 and the card parts of 17 and 35. If not, build direct per this plan. |
| D2 | Pricing currency. Keep one pricing currency and reject others, or add per-currency shipping/tax tables. | Reject everything except `USD` for now (task 1 uses a one-element allowlist per environment), add `NGN` tables later. |
| D3 | Saved cards / subscriptions. | Out of scope. Paintacles is one-time POD checkout. Only `payment_method_id` per charge, never stored. |

## 4. State machines

Payment: `pending -> requires_action -> confirmed | failed`, `pending -> confirmed | failed`,
`confirmed -> partially_refunded -> refunded`. `failed` is terminal for that attempt; a new
attempt increments `Payment.attempt` and uses a new `reference`.

Refund transaction: `pending -> succeeded | failed`. Only `succeeded` counts toward settled
refunds; `pending` and `succeeded` both count toward the over-refund cap.

Invoice: `issued -> void`. Credit notes are append-only and reference one invoice.

## 5. Credentials

The sandbox values on your PC are only needed for validation tasks (53 to 63). Do not paste them in chat or commit them.
Put them in this session environment's secrets (I can read the environment docs and walk you through it).
`.env.example` receives the variable names only (task 11). Note `..._ENCRYPTION_KEYS` is plural in your list; task 11
parses it as a comma-separated list and uses the first key, to be confirmed against the dashboard.

---

# Task List: 36 problems -> 65 tasks

## Fix Tasks (36)

### A. Prerequisites in existing code

1. Restrict `currency` to an allowlist in `domains/orders/schemas.py: CheckoutRequest.currency`
   Problem: Client may submit any 3-letter currency; the provider only supports `USD` and `NGN`, and pricing tables are USD-scale.
   Fix: Add `SUPPORTED_CURRENCIES` to `core/config.py` (default `{"USD"}` per D2) and reject others with 422 `unsupported_currency`; re-assert in `payments/service.py: initiate()` before any provider call.
   Touches: `core/config.py`, `domains/orders/schemas.py`, `domains/payments/service.py:initiate()`

2. Add `Decimal` conversion helpers in `shared/money.py`
   Problem: `to_major()` returns `float`; Flutterwave takes decimal major units and floats can emit `19.989999`.
   Fix: Add `to_major_decimal(minor: int, currency: str) -> Decimal` and `to_minor_from_decimal(amount: Decimal, currency: str) -> int` with a `CURRENCY_EXPONENT` table (`USD: 2`, `NGN: 2`), raising on unknown currency or fractional minor units.
   Touches: `shared/money.py`

### B. Schema

3. Add `REQUIRES_ACTION` to `PaymentStatus` in `domains/payments/models.py`
   Problem: No state exists for a charge waiting on 3DS/PIN/OTP/AVS.
   Fix: Add enum member `REQUIRES_ACTION = "requires_action"`.
   Touches: `domains/payments/models.py:PaymentStatus`

4. Add `next_action` and `attempt` columns to `Payment` in `domains/payments/models.py`
   Problem: The pending authorization step and the retry count are not persisted, so a page reload loses the 3DS URL and a retry cannot get a fresh reference.
   Fix: Add `next_action: JSONB nullable` and `attempt: Integer not null default 1`.
   Touches: `domains/payments/models.py:Payment`

5. Add unique `reference` column to `PaymentTransaction` in `domains/payments/models.py`
   Problem: The provider charge reference is the idempotency anchor and the webhook join key, but is not stored or unique.
   Fix: Add `reference: String(128) nullable` with a unique constraint `uq_payment_tx_reference` (nullable so refund rows can omit it).
   Touches: `domains/payments/models.py:PaymentTransaction`

6. Add `fee_minor` column to `PaymentTransaction` in `domains/payments/models.py`
   Problem: Flutterwave fees are not recorded, so margin and settlement cannot be reconciled.
   Fix: Add `fee_minor: Integer nullable`, filled from the charge `fees` on confirm.
   Touches: `domains/payments/models.py:PaymentTransaction`

7. Create `ProviderCustomer` in `domains/billing/models.py`
   Problem: Flutterwave charges need a `cus_...` id; there is nowhere to store the mapping and repeat checkouts would create duplicate provider customers.
   Fix: Add model `(customer_id FK RESTRICT, provider String(32), provider_customer_id String(128))` with unique `(provider, customer_id)` and unique `(provider, provider_customer_id)`.
   Touches: `domains/billing/models.py`

8. Create `Invoice` and `InvoiceLine` in `domains/billing/models.py`
   Problem: No invoice or receipt record exists; the only snapshot is `Order.price_breakdown` JSONB.
   Fix: Add `Invoice(number unique from DB sequence, order_id FK RESTRICT unique, customer_id, currency, subtotal_minor, discount_minor, shipping_minor, tax_minor, total_minor, tax_rule, shipping_rule, status enum issued|void, issued_at)` and `InvoiceLine(invoice_id FK CASCADE, sku, title, quantity, unit_minor, line_total_minor)`. All integers. Never hard-deleted.
   Touches: `domains/billing/models.py`

9. Create `CreditNote` in `domains/billing/models.py`
   Problem: Refunds are ledgered in payments only; there is no customer-facing document and no tax reversal record.
   Fix: Add `CreditNote(number unique from DB sequence, invoice_id FK RESTRICT, payment_transaction_id FK unique, amount_minor, tax_minor, reason, issued_at)`. Append-only.
   Touches: `domains/billing/models.py`

10. Register billing models and generate the Alembic revision
    Problem: Migration autogenerate import order is a stated constraint; new models would be invisible to `alembic check`.
    Fix: Import `domains.billing.models` in `alembic/env.py` after payments, then `scripts/mkrevision.sh "billing"`; the revision creates the invoice/credit-note sequences and the `payment_status` enum value via `ALTER TYPE ... ADD VALUE`.
    Touches: `alembic/env.py`, `alembic/versions/*_billing.py`

### C. Flutterwave adapter (`domains/payments/flutterwave/`)

11. Add Flutterwave settings to `core/config.py` and `.env.example`
    Problem: Credentials, environment switch, base URLs and the redirect target do not exist; a missing key must fail fast like the Printify registry.
    Fix: Read `FLUTTERWAVE_ENV` (`sandbox|production`), select `FLUTTERWAVE_<ENV>_CLIENT_ID/CLIENT_SECRET/ENCRYPTION_KEYS/WEBHOOK_SECRET`, `FLUTTERWAVE_REDIRECT_URL`, `PAYMENT_PROVIDER` (`test|flutterwave`, default `test`). Base URLs: sandbox `https://developersandbox-api.flutterwave.com`, production `https://api.flutterwave.com` (confirm in dashboard). Token URL `https://idp.flutterwave.com/realms/flutterwave/protocol/openid-connect/token`. Refuse to start with `PAYMENT_PROVIDER=flutterwave` and any value missing; refuse `TestProvider` when `ENV=production`. `.env.example` gets names and comments only, no values.
    Touches: `core/config.py`, `.env.example`

12. Add `FlutterwaveTokenManager` in `domains/payments/flutterwave/auth.py`
    Problem: v4 tokens last 10 minutes; fetching one per request is slow and rate-limited, and concurrent expiry causes a refresh stampede.
    Fix: Cache token and expiry, refresh when under 60 seconds remain, guard refresh with an `asyncio.Lock` (single flight), never log the token.
    Touches: `domains/payments/flutterwave/auth.py`

13. Add `FlutterwaveClient` in `domains/payments/flutterwave/client.py`
    Problem: Every v4 POST needs `X-Idempotency-Key` and `X-Trace-Id`; without a single choke point some call will omit them.
    Fix: Wrap `domains/fulfillment/adapters/http.request` conventions (explicit timeout, `ProviderRateLimited`, `ProviderAuthError`). Add Bearer, `X-Trace-Id` (uuid4, logged with order and payment ids), `X-Idempotency-Key` (caller-supplied, required on POST), one 401 refresh-and-retry, retry 5xx and network errors with the same key and a ceiling of 3 attempts. Redact `encrypted_*`, `nonce`, tokens from logs and stored raw snapshots.
    Touches: `domains/payments/flutterwave/client.py`

14. Add `AESEncryptor` in `domains/payments/flutterwave/crypto.py`
    Problem: v4 card fields must be AES-256-GCM encrypted with a per-request 12-char alphanumeric nonce.
    Fix: Implement `generate_nonce()`, `encrypt()`, `encrypt_card()` per `flutterwave_docs/docs/encryption.md`, key from the first entry of `FLUTTERWAVE_<ENV>_ENCRYPTION_KEYS`; `secrets` module only; plaintext never leaves the function scope.
    Touches: `domains/payments/flutterwave/crypto.py`

15. Extend `ChargeResult` and `PaymentProvider` in `domains/payments/providers.py`
    Problem: `ChargeResult` is `ok: bool` only; it cannot express "needs authorization" or carry fees.
    Fix: Add `status: Literal["succeeded","failed","requires_action"]`, `next_action: dict | None`, `fee_minor: int | None`; keep `ok` as a computed property; add `continue_charge(...)` and `fetch_charge(provider_ref)` to the Protocol; update `TestProvider` to return `status="succeeded"` so existing tests pass untouched. Refund result gains `status: Literal["pending","succeeded","failed"]`.
    Touches: `domains/payments/providers.py`

16. Add `ensure_customer()` in `domains/payments/flutterwave/provider.py`
    Problem: Charges need a Flutterwave customer; creating one per attempt duplicates customers.
    Fix: Look up `ProviderCustomer`; else `POST /customers` (email required, name/phone when present) with idempotency key `cust:{customer_id}`; insert the mapping inside the caller's transaction.
    Touches: `domains/payments/flutterwave/provider.py:ensure_customer()`, `domains/billing/repository.py`

17. Add `FlutterwaveProvider.charge()` in `domains/payments/flutterwave/provider.py`
    Problem: No implementation of the card charge sequence exists.
    Fix: `POST /payment-methods` (encrypted fields + nonce), then `POST /charges` with `reference`, `amount` via `to_major_decimal`, `currency`, `customer_id`, `payment_method_id`, server-configured `redirect_url`; idempotency key `charge:{reference}`; map response `status` and `next_action.type` into `ChargeResult`. Unknown `next_action.type` raises, never guesses.
    Touches: `domains/payments/flutterwave/provider.py:charge()`

18. Add `FlutterwaveProvider.continue_charge()` in `domains/payments/flutterwave/provider.py`
    Problem: PIN, OTP and AVS steps need `PUT /charges/{id}` with the matching `authorization.type`.
    Fix: Implement for `pin` (encrypted PIN, shared nonce rule), `otp`, `avs`; idempotency key `auth:{reference}:{step}`; return the new `ChargeResult` (may chain to another `requires_action`).
    Touches: `domains/payments/flutterwave/provider.py:continue_charge()`

19. Add `FlutterwaveProvider.fetch_charge()` in `domains/payments/flutterwave/provider.py`
    Problem: Webhook payloads are not trusted; confirmation needs a provider read.
    Fix: `GET /charges/{id}` returning a normalized `ChargeSnapshot(status, amount_minor, currency, reference, fee_minor, raw)` using `to_minor_from_decimal`.
    Touches: `domains/payments/flutterwave/provider.py:fetch_charge()`, `domains/payments/providers.py`

20. Add `FlutterwaveProvider.refund()` in `domains/payments/flutterwave/provider.py`
    Problem: Flutterwave refund reasons are an enum (`duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge`) that differs from `RefundReason`.
    Fix: `POST /refunds {charge_id, amount, reason}`; map every Paintacles reason to `requested_by_customer` (original reason carried in `meta`); idempotency key `refund:{transaction_id}`; return `status="pending"` unless the response already says `succeeded`.
    Touches: `domains/payments/flutterwave/provider.py:refund()`

21. Select the provider from config in `domains/payments/service.py`
    Problem: `_provider = TestProvider()` is hardcoded at import.
    Fix: Add `payments/registry.py: get_provider()` reading `PAYMENT_PROVIDER`; `service.py` calls it lazily; keep `set_provider()` for tests.
    Touches: `domains/payments/registry.py`, `domains/payments/service.py`

### D. Payment service, routes, webhooks

22. Add card input schema in `domains/payments/schemas.py`
    Problem: `pay_order` takes no body; card data needs a typed, non-leaking container.
    Fix: Add `PayOrderRequest(card: CardInput)` where `CardInput` uses `SecretStr` for `number`, `cvv`, `expiry_month`, `expiry_year`, with length and digit validation and `model_config` that excludes them from `repr` and `model_dump`. No `redirect_url` field: it is server-configured only (open-redirect guard).
    Touches: `domains/payments/schemas.py`

23. Rework `initiate()` to branch on charge status in `domains/payments/service.py`
    Problem: It assumes success or failure instantly and always calls `mark_paid` on `ok`.
    Fix: Persist the `reference` (`{payment.id}-{attempt}`) and flush before the provider call. `succeeded` goes through the shared `_confirm()` (task 25); `requires_action` sets `REQUIRES_ACTION`, stores `next_action`, returns without touching the order; `failed` keeps current behavior and bumps `attempt` on the next call. Replay on an existing `CONFIRMED` or `REQUIRES_ACTION` payment returns it as is.
    Touches: `domains/payments/service.py:initiate()`

24. Add `POST /payments/{payment_id}/authorize` in `domains/payments/router.py` and `service.continue_authorization()`
    Problem: Customer has no way to submit PIN/OTP/AVS after the first charge response.
    Fix: Customer-scoped (cross-owner returns 404), body `{type: pin|otp|avs, ...}` with `SecretStr` secrets, allowed only from `REQUIRES_ACTION`, `@limit` on the card surface (task 34), result flows through `_confirm()` or stays `REQUIRES_ACTION`.
    Touches: `domains/payments/router.py`, `domains/payments/service.py`, `domains/payments/schemas.py`

25. Add `_confirm()` and `apply_charge_event()` in `domains/payments/service.py`
    Problem: There is no single idempotent path from "provider says succeeded" to "order paid", and webhook, return-redirect and sweep must not diverge (principle 3).
    Fix: `apply_charge_event(db, provider_ref, actor)` takes `SELECT ... FOR UPDATE` on the payment, calls `fetch_charge`, and requires `status == succeeded`, `amount_minor == payment.amount_minor`, `currency == payment.currency`, `reference` matching a stored transaction reference. On mismatch: record a `charge` transaction with status `mismatch`, leave the payment unconfirmed, raise an ops alert row (no `mark_paid`). On match and not yet `CONFIRMED`: set `CONFIRMED`, record `fee_minor`, call `orders_service.mark_paid`, then `billing_service.issue_invoice` in the same transaction. Already `CONFIRMED` is a no-op. `failed` charge events set `FAILED` and call `orders_service.record_failure`.
    Touches: `domains/payments/service.py:_confirm()/apply_charge_event()`

26. Make `refund()` asynchronous in `domains/payments/service.py`
    Problem: Order and payment flip to `REFUNDED` immediately; card refunds take days and can fail.
    Fix: Record a `refund` transaction as `pending` (with idempotency key `refund:{transaction_id}`), do not change payment or order status. Count `pending` and `succeeded` refunds toward the over-refund cap by changing `repository.refunded_total` to take a `statuses` parameter. If the provider returns `succeeded` synchronously (TestProvider), call `_settle_refund()` directly.
    Touches: `domains/payments/service.py:refund()`, `domains/payments/repository.py:refunded_total()`

27. Add `apply_refund_event()` and `_settle_refund()` in `domains/payments/service.py`
    Problem: The `refund.completed` webhook has no handler.
    Fix: Look up the pending refund transaction by provider refund id; if `succeeded` set status, move payment to `PARTIALLY_REFUNDED` or `REFUNDED`, call `orders_service.mark_refunded` only when fully refunded, open the provider claim for `defect`/`lost` (existing behavior), call `billing_service.issue_credit_note`. If `failed`, mark the transaction `failed` (frees the cap) and notify ops. Idempotent on already-settled rows.
    Touches: `domains/payments/service.py:apply_refund_event()/_settle_refund()`

28. Add `POST /webhooks/flutterwave` in `domains/webhooks/router.py` and `service.check_flutterwave_signature()`
    Problem: No ingestion route; Flutterwave retries only 3 times at 30 minute intervals and times out at 60 seconds.
    Fix: Verify `base64(HMAC-SHA256(raw_body, FLUTTERWAVE_<ENV>_WEBHOOK_SECRET))` against header `flutterwave-signature` with `hmac.compare_digest` before any DB write (401 `bad_webhook_signature`). Dedupe through `ProcessedEvent(provider="flutterwave", event_id=<id or webhook_id>)`. Dispatch `charge.completed` to `apply_charge_event`, `refund.completed` to `apply_refund_event`, record unknown types as not applied. Return 200 on handled, duplicate or unknown (a non-200 only for signature failure or transient DB error so Flutterwave retries). Use `@limit("webhooks")`.
    Touches: `domains/webhooks/router.py`, `domains/webhooks/service.py`

29. Add `reconcile_payments` sweep in `domains/ops/service.py` and `workers/scheduler.py`
    Problem: Principle "webhooks plus bounded polling, never one alone": a lost webhook leaves a paid customer with a pending order.
    Fix: Every 10 minutes select payments in `PENDING`/`REQUIRES_ACTION` older than 15 minutes with a stored reference, call `apply_charge_event`; give up and flag for admin review after 24 hours. Bounded batch (limit 50), `FOR UPDATE SKIP LOCKED`, runs under both `TASK_RUNNER` modes via the existing outbox/pull pattern.
    Touches: `domains/ops/service.py`, `domains/ops/router.py`, `workers/scheduler.py`, `workers/tasks/sync.py`

### E. Billing domain

30. Add `issue_invoice()` in `domains/billing/service.py`
    Problem: Nothing produces an invoice when an order is paid.
    Fix: Idempotent on `order_id` (unique; returns existing). Build lines from `OrderItem` and totals from `Order.price_breakdown`, assert `sum(lines) - discount + shipping + tax == order.total_minor` or raise `InvoiceMismatchError` (rolls back the confirm, so no silent drift). Number from the DB sequence formatted `INV-{year}-{seq:06d}`.
    Touches: `domains/billing/service.py:issue_invoice()`, `domains/billing/repository.py`

31. Add `issue_credit_note()` in `domains/billing/service.py`
    Problem: Refunds leave no customer-facing document or tax reversal.
    Fix: One credit note per succeeded refund transaction (unique `payment_transaction_id`). Pro-rate `tax_minor` from the invoice (`round(amount * invoice.tax / invoice.total)`, remainder on the final credit note). Invariant: sum of credit notes for an invoice never exceeds its total, else raise.
    Touches: `domains/billing/service.py:issue_credit_note()`

32. Add billing router and mount it in `main.py`
    Problem: Customers and admins cannot read invoices through the API (principle 1).
    Fix: `GET /billing/invoices` and `GET /billing/invoices/{id}` (customer scoped, cross-owner 404), `GET /billing/orders/{order_id}/invoice`, admin `GET /billing/admin/invoices` and `GET /billing/admin/credit-notes`. All lists use `PaginatedResponse`. Mount under `/api/v1` after payments.
    Touches: `domains/billing/router.py`, `domains/billing/schemas.py`, `main.py`

33. Add `order_receipt` and `credit_note_issued` notification templates
    Problem: Customers get no receipt; existing templates cover confirmation and shipping only.
    Fix: Add both events to `shared/notify_templates.py` (receipt layout from `.agents/skills/email-newsletter/references/layout-receipt.md`), trigger after commit via the existing dedupe ledger so each invoice and credit note emails exactly once.
    Touches: `shared/notify_templates.py`, `domains/notify/service.py`, `domains/billing/service.py`

### F. Hardening and docs

34. Add a tight per-surface limit for card routes in `core/rate_limit.py`
    Problem: `checkout` allows 20 per minute per IP, which is far too loose for card-testing attacks on the pay and authorize routes.
    Fix: Add `"card": "5/minute"` to `LIMITS` and use it on `pay_order` and `authorize`; additionally cap failed attempts per payment at 5 (`attempt > 5` returns 409 `too_many_attempts`).
    Touches: `core/rate_limit.py`, `domains/payments/router.py`, `domains/payments/service.py`

35. Scrub request bodies from Sentry in `main.py`
    Problem: `sentry_sdk.init` defaults attach request bodies on errors, which would ship PAN, CVV and PIN to a third party.
    Fix: Set `max_request_body_size="never"`, `send_default_pii=False`, and a `before_send` that drops any `request.data` and any key matching `card|cvv|pin|otp|nonce|encrypted_`.
    Touches: `main.py`

36. Write docs: `docs/api/billing.md`, update `docs/api/payments.md` and `docs/api/webhooks.md`, add `docs/billing/spec.md`
    Problem: Contract and mental model for the new states, routes, and webhook are undocumented.
    Fix: Use the `fastapi-api-documentation` and `domain-spec-documentation` skills; spec covers the payment, refund and invoice state machines, D1 to D3, and non-goals. Add a changelog entry per contract change.
    Touches: `docs/api/billing.md`, `docs/api/payments.md`, `docs/api/webhooks.md`, `docs/billing/spec.md`

## Verification Tasks (14)

37. Verify no card data reaches logs, DB, or Sentry
    Check: `number`, `cvv`, `pin`, `otp`, `nonce`, `encrypted_*` never appear in: `PaymentTransaction.raw`, `ProcessedEvent.raw`, any `log.*` call, `repr` of request models, exception messages, Sentry event.
    Method: Grep adapter, service and router for `raw=`/`log.`; read `client.py` redaction; read `SecretStr` usage in schemas and `before_send`.

38. Verify webhook guard order
    Check: signature check precedes any DB read or write; bad signature returns 401 with zero rows added; dedupe precedes dispatch; dispatch calls `fetch_charge` before any state change.
    Method: Read `webhooks/router.py:_ingest` and `service.py` top to bottom.

39. Verify confirm path is the only route to `mark_paid` for card payments
    Check: `orders_service.mark_paid` is called only from `_confirm()`; amount, currency and reference compared against stored values; mismatch leaves the order `PENDING_PAYMENT`.
    Method: Grep `mark_paid` across `domains/`.

40. Verify Flutterwave field assumptions against a real sandbox delivery
    Check: Webhook id key (`id` vs `webhook_id`), signature scheme (HMAC base64 vs plain secret), `charge.completed` payload fields used by dedupe.
    Method: Capture one raw sandbox webhook into `.printify_raw`-style fixtures (`.flutterwave_raw/`, secrets scrubbed) and compare to code.

41. Verify idempotency chain
    Check: `reference` is flushed before the first provider call; `X-Idempotency-Key` is deterministic from reference/step; a retry after timeout reuses both; a new attempt increments `attempt` and uses a new reference.
    Method: Trace `initiate()` and `client.py` retry loop.

42. Verify refund state discipline
    Check: `refund()` never sets payment or order `REFUNDED` for a pending provider result; cap counts `pending` plus `succeeded`; order `REFUNDED` only from `_settle_refund()`.
    Method: Read `refund()`, `refunded_total()`, `_settle_refund()`, and `orders/service.py:mark_refunded` callers.

43. Verify provider isolation
    Check: No `flutterwave` import outside `domains/payments/flutterwave/`, `domains/payments/registry.py`, `domains/webhooks/service.py` (signature only), `core/config.py`; `domains/billing/` imports no provider code.
    Method: Grep for `flutterwave` across `domains/`, `shared/`, `workers/`.

44. Verify authorization on every new route
    Check: pay/authorize/invoice routes use `require_customer` with ownership scoping and 404 (not 403) for other customers' resources; admin billing routes use `require_admin`; the webhook route is unauthenticated but signature gated; no provider call occurs on a denied request.
    Method: Read each route's dependencies and the first service lines.

45. Verify token manager concurrency and secrecy
    Check: Single refresh under concurrent expiry; refresh at 60 seconds before expiry; token and client secret absent from logs and exceptions.
    Method: Read `auth.py` lock usage and every log/exception site.

46. Verify invoice atomicity
    Check: `CONFIRMED` payment, `PAID` order, and invoice commit in one transaction; `InvoiceMismatchError` rolls back all three; `order_id` uniqueness makes replays no-ops.
    Method: Trace `_confirm()` transaction boundaries and the unique constraint.

47. Verify credit note invariant
    Check: Sum of credit notes never exceeds invoice total; tax pro-rating ends exactly at invoice tax on the final note; one credit note per refund transaction.
    Method: Read `issue_credit_note()` and constraints; hand-compute a 3-way partial refund.

48. Verify migration and import order
    Check: Billing models imported after payments in `alembic/env.py`; sequences and enum value created in the revision; downgrade drops the sequences; `alembic check` shows no drift.
    Method: Read the revision and `env.py`.

49. Verify error and list contracts
    Check: New routes return `{error:{code,message}}` envelopes with codes `order_not_payable`, `payment_not_found`, `too_many_attempts`, `invoice_not_found`, `unsupported_currency`; lists return `{items,total,page,page_size,pages}`; no bare `HTTPException(detail=str)`.
    Method: Read routers' exception mapping.

50. Verify the reconciliation sweep is bounded and safe
    Check: Batch limit, `SKIP LOCKED`, 24 hour give-up with admin flag, same code path as webhook (`apply_charge_event`), no double confirm when a webhook races the sweep.
    Method: Read sweep query and the row lock in `apply_charge_event()`.

## Validation Tasks (15)

51. Run migration cycle to validate 3 to 10
    Input: `alembic upgrade head`, `downgrade -1`, `upgrade head` on empty Postgres, then `alembic check` (CI `migrate-check` job).
    Expected: Clean apply and rollback, no drift, unique indexes and sequences present.
    Validates: 3, 4, 5, 6, 7, 8, 9, 10

52. Add pytest unit tests for pure pieces to validate 2, 14, 28
    Input: `tests/test_money_decimal.py`, `tests/test_flutterwave_crypto.py` (encrypt then decrypt round trip, nonce length 12), `tests/test_flutterwave_signature.py` (valid, wrong secret, tampered body, missing header).
    Expected: All pass in CI; boundaries covered: `0`, `1`, max int, unknown currency, fractional minor.
    Validates: 2, 14, 28

53. Sandbox `no_auth&issuer:approved` happy path to validate 17, 23, 25, 30, 33
    Input: Checkout in `USD`, `POST /payments/orders/{id}/pay` with `X-Scenario-Key: scenario:no_auth&issuer:approved`.
    Expected: 201, payment `confirmed`, order `paid`, one invoice with lines and totals equal to the order, exactly one receipt email, `fee_minor` recorded.
    Validates: 17, 23, 25, 30, 33

54. Sandbox 3DS path to validate 23, 25, 28
    Input: `scenario:auth_3ds&issuer:approved`; follow `next_action.redirect_url`; let the `charge.completed` webhook arrive.
    Expected: Payment `requires_action` with stored `next_action`, then `confirmed` after the webhook; order paid once; one invoice.
    Validates: 23, 25, 28

55. Sandbox PIN, OTP and AVS paths to validate 18, 24
    Input: `auth_pin`, `auth_avs` scenario keys through `POST /payments/{id}/authorize`; wrong then right OTP.
    Expected: Each chains correctly to `confirmed`; wrong OTP leaves `requires_action`; non-owner call returns 404.
    Validates: 18, 24

56. Sandbox declined card to validate 23, 34
    Input: `scenario:no_auth&issuer:declined`, then retry with an approved scenario; then 6 failed attempts.
    Expected: First `failed`, order stays `pending_payment`, retry uses a new reference and succeeds; sixth failure attempt returns 409 `too_many_attempts`; no invoice for failed attempts.
    Validates: 23, 34

57. Webhook replay and tamper to validate 28
    Input: Valid signed `charge.completed`; exact replay; body with altered amount and the original signature; missing signature header.
    Expected: 200 applied, 200 duplicate noop, 401, 401; one `ProcessedEvent`, one state transition, zero rows written on 401.
    Validates: 28

58. Amount and currency mismatch to validate 25
    Input: Stub `fetch_charge` to return a different amount, then a different currency, then a different reference for a signed webhook.
    Expected: Payment not confirmed, order unchanged, `mismatch` transaction recorded, ops alert row created.
    Validates: 25

59. Duplicate pay request to validate 23 and 41
    Input: Same pay request twice (and twice concurrently via two clients).
    Expected: One payment row, one Flutterwave charge (second shows `X-Idempotency-Cache-Hit` or is short-circuited), one invoice, one receipt.
    Validates: 23

60. Partial and full refund lifecycle to validate 20, 26, 27, 31
    Input: Refund 40% (`pending`), attempt a second refund of 70% while the first is pending, deliver `refund.completed`, then refund the remainder.
    Expected: Second request 409 `over_refund`; after the event: payment `partially_refunded`, credit note 1 issued; after the final refund: payment and order `refunded`, credit notes sum to invoice total, tax reversal sums to invoice tax, `defect` reason opens a provider claim.
    Validates: 20, 26, 27, 31

61. Failed refund to validate 27
    Input: Deliver a refund event with `failed` status.
    Expected: Transaction `failed`, cap freed, payment unchanged, ops notified, no credit note.
    Validates: 27

62. Lost webhook recovered by sweep to validate 29
    Input: Create a sandbox payment, suppress the webhook, age the row past 15 minutes, trigger `POST /internal/*` sweep under both `TASK_RUNNER=worker` and `route`.
    Expected: Payment confirmed once in both modes; a race between a late webhook and the sweep yields one confirm.
    Validates: 29

63. Token expiry and stampede to validate 12 and 13
    Input: Force an expired token and fire 20 concurrent calls; inject one 401; inject a 503 then success.
    Expected: One token fetch; one 401 refresh-retry; 503 retried with the same idempotency key; exhaustion raises a provider error and lands in dead letter/ops state, never silently drops.
    Validates: 12, 13

64. Currency and authorization boundaries to validate 1, 32, 44
    Input: Checkout with `EUR`; customer A fetching customer B's invoice and payment; customer calling admin billing routes.
    Expected: 422 `unsupported_currency`; 404, 404; 403.
    Validates: 1, 32, 44

65. Sentry scrub and rate limit burst to validate 34, 35
    Input: Force an exception inside `pay_order` with a card body and capture the Sentry event via a test transport; send 10 pay requests in a minute.
    Expected: Event has no body and no card fragments; requests 6 to 10 return 429 with `Retry-After`.
    Validates: 34, 35

---
Total: 36 fixes + 14 verifications + 15 validations = 65 tasks

## Suggested build order

Gate on D1 first (it can remove tasks 14, 22, 24 and the card parts of 17 and 35). Then 1 to 10 (one PR), 11 to 21 (adapter, sandbox-testable alone), 22 to 29 (payment flow), 30 to 33 (billing), 34 to 36. Run 40 as soon as one sandbox webhook can be captured, since it can change tasks 25 and 28.

## Non-goals

Saved cards and subscriptions, mobile money, bank transfer, USSD, payouts and transfers, settlement import, multi-currency pricing tables (D2), chargeback handling (`chargebacks_*` endpoints exist; separate slice), tax filing/VAT reporting.
