# Paintacles Billing Domain: Build Plan (Flutterwave v4)

Status: IMPLEMENTED (see Build log at the end). Sandbox validation tasks are pending credentials and network access.
Follows `plan-creator` format and `.agents/references/principles.md`.
Companion: `.agents/skills/flutterwave-settings/SKILL.md` (rewired for Paintacles in this revision).
Conventions: each task names the exact file/function, the gap it closes, and what gets built.
Verification = trace the code. Validation = run it.

---

## 1. Decisions (resolved)

| # | Decision | Resolution |
|---|---|---|
| D1 | Card handling | v4 direct API. The merchant encrypts card fields, so the card number, expiry and CVV pass through our server. Accepted: the card route is in PCI-DSS SAQ D scope. Mitigated by SecretStr models, no persistence, no logging, Sentry body scrub, tight rate limit, and storing only `last4`, expiry and the provider `payment_method_id`. The SAQ D attestation is a business task, not code. |
| D2 | Currency | `USD` only. Rejected at checkout and re-asserted before any provider call. NGN, GHS and per-currency price tables are out of scope. |
| D3 | Saved cards | In scope for easy checkout, via Flutterwave tokenization (`payment_method_id`). Explicit opt-in. Subscriptions and recurring schedules are out of scope. |
| D4 | Runtime | Dual runner stays. Worker mode (taskiq on Redis) and route mode (serverless, secret-guarded `/internal/*` pulls). Webhooks are synchronous in-route in both modes. Emails go through the outbox. The payment reconcile sweep exists in both modes and calls one shared function. |

## 2. What "billing" means here

| Piece | Home | Responsibility |
|---|---|---|
| Flutterwave v4 adapter | `domains/payments/flutterwave/` (new package) | OAuth, AES encryption, customers, payment methods, charges, refunds. Implements the existing `PaymentProvider` port. `providers.py` already says Flutterwave "lands here as a second implementation without touching services". |
| Billing domain | `domains/billing/` (new) | Provider-agnostic records: provider customer mapping, saved cards, invoices, credit notes, receipts. No Flutterwave imports. |

Payments keeps owning charge and refund state. Billing owns the paper trail and saved cards.

## 3. Findings that shaped the plan

1. **Payments are synchronous today.** `payments/service.py: initiate()` treats the charge result as final. Flutterwave cards need `next_action` (3DS redirect, PIN, OTP, AVS) and confirm by webhook. Adds a `REQUIRES_ACTION` state and a webhook-driven confirm path.
2. **Refunds are synchronous today.** `refund()` flips payment and order to `REFUNDED` the moment the provider returns `ok`. Flutterwave card refunds go `new -> pending -> succeeded|failed` over 3 to 15 days. Order and credit note settle only on success.
3. **Currency is client-chosen.** `orders/schemas.py:39` accepts any 3-letter code. Locked to USD (D2).
4. **Amounts.** Flutterwave takes decimal major units. `shared/money.py` uses `float`. Convert with `Decimal` at the adapter edge.
5. **Sentry attaches request bodies by default** (`main.py`), which would ship card data to a third party.
6. **The Flutterwave skill was written for another project ("Calyph-ant")** (Celery, subscriptions, NGN, `FLW_*` env). Rewired in this revision to: v4 server side, USD, saved cards, no subscriptions, `FLUTTERWAVE_*` env, taskiq plus route pull.
7. **Two Flutterwave doc inconsistencies to confirm in sandbox** (task 47): webhook id field (`id` vs `webhook_id`) and signature scheme (HMAC base64 vs plain secret).
8. **No delete endpoint for payment methods** in the local reference. Deleting a saved card is a local soft delete.
9. **Saved-card charge semantics are unverified.** Docs say a `recurring: true` charge on a stored method needs no authorization, but that is described for merchant-initiated charges. Default is to omit the flag and handle any `next_action`; validation task 67 probes the sandbox before one-click is enabled.

## 4. State machines

Payment: `pending -> requires_action -> confirmed | failed`, `pending -> confirmed | failed`,
`confirmed -> partially_refunded -> refunded`. `failed` is terminal for that attempt; a new attempt
increments `Payment.attempt` and uses a new `reference`.

Refund transaction: `pending -> succeeded | failed`. `pending` and `succeeded` count toward the over-refund cap.

Invoice: `issued -> void`. Credit notes are append-only and reference one invoice.

SavedCard: `active -> deleted` (soft, local only).

## 5. Runner design (D4)

| Concern | worker mode (`TASK_RUNNER=worker`) | route mode (`TASK_RUNNER=route`, serverless) |
|---|---|---|
| Flutterwave webhook | `POST /webhooks/flutterwave`, synchronous | same |
| Receipt and credit note email | `ops_service.enqueue("notify.send_email", ...)` in the request transaction, relayed to Redis by `relay_outbox` | same enqueue, executed inline by `run_pulled` on `POST /internal/tasks/pull` |
| Payment and refund reconcile | `sync.reconcile_payments` taskiq task, cron `*/10 * * * *` in `workers/scheduler.py` | `POST /internal/sync/reconcile-payments`, external cron every 10 minutes, `X-Task-Secret` guard |
| Shared code | `workers/tasks/sync.py: run_reconcile_payments(db)` | the identical function |

## 6. Credentials

The sandbox values on your PC are only needed for validation tasks (63 to 75). Do not paste them in chat or commit them.
Put them in this session environment's secrets. `.env.example` receives names only (task 12).
`..._ENCRYPTION_KEYS` is parsed as a comma-separated list; the first key encrypts. Confirm against the dashboard.

---

# Task List: 43 problems -> 77 tasks

## Fix Tasks (43)

### A. Prerequisites in existing code

1. Lock `currency` to USD in `domains/orders/schemas.py: CheckoutRequest.currency`
   Problem: Client may submit any 3-letter currency; provider scope and pricing tables are USD only.
   Fix: Add `SUPPORTED_CURRENCIES = frozenset({"USD"})` to `core/config.py`; reject others with 422 `unsupported_currency`; re-assert in `payments/service.py: initiate()` before any provider call.
   Touches: `core/config.py`, `domains/orders/schemas.py`, `domains/payments/service.py:initiate()`

2. Add `Decimal` conversion helpers in `shared/money.py`
   Problem: `to_major()` returns `float`; Flutterwave takes decimal major units and floats can emit `19.989999`.
   Fix: Add `to_major_decimal(minor, currency) -> Decimal` and `to_minor_from_decimal(amount, currency) -> int` with `CURRENCY_EXPONENT = {"USD": 2}`; raise on unknown currency or fractional minor units.
   Touches: `shared/money.py`

### B. Schema

3. Add `REQUIRES_ACTION` to `PaymentStatus` in `domains/payments/models.py`
   Problem: No state exists for a charge waiting on 3DS, PIN, OTP or AVS.
   Fix: Add enum member `REQUIRES_ACTION = "requires_action"`.
   Touches: `domains/payments/models.py:PaymentStatus`

4. Add `next_action` and `attempt` to `Payment` in `domains/payments/models.py`
   Problem: The pending authorization step and retry count are not persisted, so a reload loses the 3DS URL and a retry cannot get a fresh reference.
   Fix: Add `next_action: JSONB nullable` and `attempt: Integer not null default 1`.
   Touches: `domains/payments/models.py:Payment`

5. Add unique `reference` to `PaymentTransaction` in `domains/payments/models.py`
   Problem: The provider charge reference is the idempotency anchor and webhook join key, but is not stored or unique.
   Fix: Add `reference: String(128) nullable` with unique constraint `uq_payment_tx_reference`.
   Touches: `domains/payments/models.py:PaymentTransaction`

6. Add `fee_minor` to `PaymentTransaction` in `domains/payments/models.py`
   Problem: Flutterwave fees are not recorded, so margin and settlement cannot be reconciled.
   Fix: Add `fee_minor: Integer nullable`, filled from the charge `fees` on confirm.
   Touches: `domains/payments/models.py:PaymentTransaction`

7. Create `ProviderCustomer` in `domains/billing/models.py`
   Problem: Charges need a `cus_...` id; nowhere to store it, so repeat checkouts would create duplicate provider customers.
   Fix: Add `(customer_id FK RESTRICT, provider String(32), provider_customer_id String(128))`; unique `(provider, customer_id)` and `(provider, provider_customer_id)`.
   Touches: `domains/billing/models.py`

8. Create `SavedCard` in `domains/billing/models.py`
   Problem: Easy checkout needs a stored token, and nothing may hold card data.
   Fix: Add `SavedCard(customer_id FK RESTRICT, provider, provider_payment_method_id, last4 String(4), expiry_month, expiry_year, status enum active|deleted, deleted_at nullable)`; unique `(provider, provider_payment_method_id)`; no PAN, CVV or brand-guessing columns.
   Touches: `domains/billing/models.py`

9. Create `Invoice` and `InvoiceLine` in `domains/billing/models.py`
   Problem: No invoice or receipt record exists; the only snapshot is `Order.price_breakdown` JSONB.
   Fix: Add `Invoice(number unique from DB sequence, order_id FK RESTRICT unique, customer_id, currency, subtotal_minor, discount_minor, shipping_minor, tax_minor, total_minor, tax_rule, shipping_rule, status issued|void, issued_at)` and `InvoiceLine(invoice_id FK CASCADE, sku, title, quantity, unit_minor, line_total_minor)`. Integers only. Never hard-deleted.
   Touches: `domains/billing/models.py`

10. Create `CreditNote` in `domains/billing/models.py`
    Problem: Refunds are ledgered in payments only; no customer-facing document and no tax reversal record.
    Fix: Add `CreditNote(number unique from DB sequence, invoice_id FK RESTRICT, payment_transaction_id FK unique, amount_minor, tax_minor, reason, issued_at)`. Append-only.
    Touches: `domains/billing/models.py`

11. Register billing models and generate the Alembic revision
    Problem: Import order for autogenerate is a stated constraint; new models would be invisible to `alembic check`.
    Fix: Import `domains.billing.models` in `alembic/env.py` after payments; run `scripts/mkrevision.sh "billing"`; revision creates invoice/credit-note sequences and adds the `payment_status` value via `ALTER TYPE ... ADD VALUE`.
    Touches: `alembic/env.py`, `alembic/versions/*_billing.py`

### C. Flutterwave adapter (`domains/payments/flutterwave/`)

12. Add Flutterwave settings to `core/config.py` and `.env.example`
    Problem: Credentials, environment switch, URLs and redirect target do not exist; missing values must fail fast like the Printify registry.
    Fix: Read `FLUTTERWAVE_ENV`, `FLUTTERWAVE_<ENV>_CLIENT_ID/CLIENT_SECRET/ENCRYPTION_KEYS/WEBHOOK_SECRET`, `FLUTTERWAVE_REDIRECT_URL`, `PAYMENT_PROVIDER` (`test|flutterwave`, default `test`). Base URLs per SKILL.md. Refuse startup with `PAYMENT_PROVIDER=flutterwave` and any missing value; refuse `TestProvider` when `ENV=production`. `.env.example` gets names and comments only.
    Touches: `core/config.py`, `.env.example`

13. Add `FlutterwaveTokenManager` in `domains/payments/flutterwave/auth.py`
    Problem: v4 tokens last 10 minutes; one per request is slow, and concurrent expiry causes a refresh stampede.
    Fix: Per-process cache; refresh when under 60 seconds remain; `asyncio.Lock` single flight; never log token. Serverless: per-instance cache is accepted, no Redis.
    Touches: `domains/payments/flutterwave/auth.py`

14. Add `FlutterwaveClient` in `domains/payments/flutterwave/client.py`
    Problem: Every v4 POST needs `X-Idempotency-Key` and `X-Trace-Id`; without one choke point some call omits them. Webhook context also has a 60 second budget.
    Fix: Build on `domains/fulfillment/adapters/http.request` conventions (timeouts, `ProviderRateLimited`, `ProviderAuthError`). Bearer, `X-Trace-Id` (uuid4, logged with order and payment ids), caller-supplied required `X-Idempotency-Key` on POST, one 401 refresh-retry, retry 5xx and network errors with the same key up to a `max_attempts` parameter (default 3; the webhook path passes 1). Redact `encrypted_*`, `nonce`, tokens from logs and stored snapshots.
    Touches: `domains/payments/flutterwave/client.py`

15. Add `AESEncryptor` in `domains/payments/flutterwave/crypto.py`
    Problem: v4 card fields and PINs must be AES-256-GCM encrypted with a per-request 12-char alphanumeric nonce.
    Fix: `generate_nonce()`, `encrypt()`, `encrypt_card()`, `encrypt_pin()` per `docs/encryption.md`; key from the first entry of the encryption keys; `secrets` module only; no module-level plaintext.
    Touches: `domains/payments/flutterwave/crypto.py`

16. Extend `ChargeResult` and `PaymentProvider` in `domains/payments/providers.py`
    Problem: `ChargeResult` is `ok: bool`; it cannot express "needs authorization", fees, or pending refunds.
    Fix: Add `status: Literal["succeeded","failed","requires_action"]`, `next_action`, `fee_minor`; keep `ok` computed; add `continue_charge`, `fetch_charge`, `fetch_refund` to the Protocol; refund result gains `status: Literal["pending","succeeded","failed"]`; `TestProvider` returns `succeeded` so current tests pass untouched.
    Touches: `domains/payments/providers.py`

17. Add `ensure_customer()` in `domains/payments/flutterwave/provider.py`
    Problem: Creating a Flutterwave customer per attempt duplicates customers.
    Fix: Look up `ProviderCustomer`; else `POST /customers` (email required; name and phone when present), idempotency key `cust:{customer_id}`; insert the mapping inside the caller's transaction.
    Touches: `domains/payments/flutterwave/provider.py:ensure_customer()`, `domains/billing/repository.py`

18. Add `create_payment_method()` in `domains/payments/flutterwave/provider.py`
    Problem: A new card must become a `pmd_...` id without any plaintext leaving the function.
    Fix: Encrypt with `AESEncryptor`, `POST /payment-methods`, idempotency key `pm:{reference}`; return `(payment_method_id, last4, expiry_month, expiry_year)` derived locally; zero the local references after the call.
    Touches: `domains/payments/flutterwave/provider.py:create_payment_method()`

19. Add `FlutterwaveProvider.charge()` (new card) in `domains/payments/flutterwave/provider.py`
    Problem: No implementation of the card charge exists.
    Fix: `create_payment_method` then `POST /charges` with `reference`, `amount` via `to_major_decimal`, `currency`, `customer_id`, `payment_method_id`, configured `redirect_url`; idempotency key `charge:{reference}`; map `status` and `next_action.type` into `ChargeResult`. Unknown `next_action.type` raises.
    Touches: `domains/payments/flutterwave/provider.py:charge()`

20. Add `FlutterwaveProvider.charge_saved()` in `domains/payments/flutterwave/provider.py`
    Problem: One-click checkout must charge a stored method with no card data.
    Fix: `POST /charges` with the saved `payment_method_id` and `customer_id`, same reference rules, `recurring` omitted by default (controlled by a config flag set only after validation task 67), any `next_action` handled like task 19.
    Touches: `domains/payments/flutterwave/provider.py:charge_saved()`, `core/config.py`

21. Add `FlutterwaveProvider.continue_charge()` in `domains/payments/flutterwave/provider.py`
    Problem: PIN, OTP and AVS need `PUT /charges/{id}` with the matching `authorization.type`.
    Fix: Implement `pin` (encrypted), `otp`, `avs`; idempotency key `auth:{reference}:{step}`; may chain to another `requires_action`.
    Touches: `domains/payments/flutterwave/provider.py:continue_charge()`

22. Add `FlutterwaveProvider.fetch_charge()` in `domains/payments/flutterwave/provider.py`
    Problem: Webhook payloads are not trusted; confirmation needs a provider read.
    Fix: `GET /charges/{id}` returning `ChargeSnapshot(status, amount_minor, currency, reference, fee_minor, raw)` via `to_minor_from_decimal`.
    Touches: `domains/payments/flutterwave/provider.py:fetch_charge()`, `domains/payments/providers.py`

23. Add `FlutterwaveProvider.refund()` in `domains/payments/flutterwave/provider.py`
    Problem: Flutterwave reasons (`duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge`) differ from `RefundReason`.
    Fix: `POST /refunds {charge_id, amount, reason}`; map every Paintacles reason to `requested_by_customer`, original in `meta`; idempotency key `refund:{transaction_id}`; return `pending` unless the response says `succeeded`.
    Touches: `domains/payments/flutterwave/provider.py:refund()`

24. Add `FlutterwaveProvider.fetch_refund()` in `domains/payments/flutterwave/provider.py`
    Problem: A lost `refund.completed` webhook leaves a refund pending forever.
    Fix: `GET /refunds/{id}` returning normalized status (`pending|succeeded|failed`) and amount.
    Touches: `domains/payments/flutterwave/provider.py:fetch_refund()`

25. Select the provider from config in `domains/payments/registry.py` and `service.py`
    Problem: `_provider = TestProvider()` is hardcoded at import.
    Fix: Add `registry.get_provider()` reading `PAYMENT_PROVIDER`; `service.py` resolves lazily; keep `set_provider()` for tests.
    Touches: `domains/payments/registry.py`, `domains/payments/service.py`

### D. Payment service, routes, webhooks, sweeps

26. Add card and pay schemas in `domains/payments/schemas.py`
    Problem: `pay_order` takes no body; card data needs a typed, non-leaking container, and saved-card checkout needs its own shape.
    Fix: `PayOrderRequest` with exactly one of `card: CardInput` or `saved_card_id: UUID` (validator rejects both or neither), plus `save_card: bool = False` (only valid with `card`). `CardInput` uses `SecretStr` for number, cvv, expiry fields with length and digit validation and Luhn; excluded from `repr` and `model_dump`. No `redirect_url` field (open-redirect guard).
    Touches: `domains/payments/schemas.py`

27. Rework `initiate()` to branch on charge status in `domains/payments/service.py`
    Problem: It assumes instant success or failure and always calls `mark_paid` on `ok`.
    Fix: Persist `reference = "{payment.id}-{attempt}"` and flush before the provider call. Choose `charge` vs `charge_saved` (saved card ownership checked first). `succeeded` goes through `apply_charge_event`'s confirm; `requires_action` sets `REQUIRES_ACTION`, stores `next_action`, returns without touching the order; `failed` keeps current behavior and bumps `attempt` next time. Replay on an existing `CONFIRMED` or `REQUIRES_ACTION` payment returns it as is.
    Touches: `domains/payments/service.py:initiate()`

28. Add `POST /payments/{payment_id}/authorize` in `domains/payments/router.py` and `service.continue_authorization()`
    Problem: Customer has no way to submit PIN, OTP or AVS after the first response.
    Fix: Customer-scoped (cross-owner 404), body `{type: pin|otp|avs, ...}` with `SecretStr` secrets, allowed only from `REQUIRES_ACTION`, `@limit("card")` (task 41), result flows through the confirm path or stays `REQUIRES_ACTION`.
    Touches: `domains/payments/router.py`, `domains/payments/service.py`, `domains/payments/schemas.py`

29. Add `apply_charge_event()` (single confirm path) in `domains/payments/service.py`
    Problem: Webhook, 3DS return and sweep must not diverge (principle 3), and the webhook payload is untrusted.
    Fix: Take `SELECT ... FOR UPDATE` on the payment; call `fetch_charge`; require `status == succeeded`, `amount_minor == payment.amount_minor`, `currency == payment.currency`, `reference` matching a stored transaction reference. Mismatch: record a `mismatch` transaction, leave unpaid, create an ops alert row, no `mark_paid`. Match and not yet `CONFIRMED`: set `CONFIRMED`, record `fee_minor`, `orders_service.mark_paid`, `billing_service.issue_invoice`, save the card if flagged, enqueue the receipt, all in one transaction. Already `CONFIRMED`: no-op. Provider `failed`: set `FAILED`, `orders_service.record_failure`.
    Touches: `domains/payments/service.py:apply_charge_event()`

30. Make `refund()` asynchronous in `domains/payments/service.py`
    Problem: Order and payment flip to `REFUNDED` immediately; card refunds take days and can fail.
    Fix: Record a `pending` refund transaction (idempotency key from its id); do not change payment or order status. `repository.refunded_total` takes a `statuses` parameter and the cap counts `pending` plus `succeeded`. If the provider returns `succeeded` synchronously (TestProvider), call the settle path directly.
    Touches: `domains/payments/service.py:refund()`, `domains/payments/repository.py:refunded_total()`

31. Add `apply_refund_event()` and `_settle_refund()` in `domains/payments/service.py`
    Problem: The `refund.completed` event and pending refunds have no handler.
    Fix: Lock the payment, `fetch_refund`, then on `succeeded`: mark the transaction, move payment to `PARTIALLY_REFUNDED` or `REFUNDED`, call `orders_service.mark_refunded` only when fully refunded, open the provider claim for `defect`/`lost`, `issue_credit_note`, enqueue the email. On `failed`: mark transaction `failed` (frees the cap) and raise an ops alert. Idempotent on settled rows.
    Touches: `domains/payments/service.py:apply_refund_event()/_settle_refund()`

32. Add saved-card handling in `domains/billing/service.py`
    Problem: Nothing creates, lists or authorizes saved cards.
    Fix: `save_card(db, customer_id, payment_method_id, last4, expiry)` idempotent on the unique key; `get_usable_card(db, customer_id, card_id)` returns only an `active` card owned by that customer whose provider customer matches, else raises `CardNotFoundError` (404, no oracle); `delete_card` soft deletes. Expired cards (expiry before this month) are not usable.
    Touches: `domains/billing/service.py`, `domains/billing/repository.py`, `domains/billing/errors.py`

33. Add saved-card routes in `domains/billing/router.py`
    Problem: Customers cannot see or remove saved cards.
    Fix: `GET /billing/cards` (paginated, only `active`, returns `id`, `last4`, expiry), `DELETE /billing/cards/{card_id}` (204, customer scoped, local soft delete, audit row). Provider ids never appear in responses.
    Touches: `domains/billing/router.py`, `domains/billing/schemas.py`

34. Add `POST /webhooks/flutterwave` in `domains/webhooks/router.py` and `service.check_flutterwave_signature()`
    Problem: No ingestion route; Flutterwave retries 3 times at 30 minute intervals and times out at 60 seconds.
    Fix: Verify `base64(HMAC-SHA256(raw_body, secret))` against header `flutterwave-signature` with `hmac.compare_digest` before any DB access (401 `bad_webhook_signature`). Dedupe via `ProcessedEvent(provider="flutterwave", event_id=<id or webhook_id>)`. Dispatch `charge.completed` to `apply_charge_event`, `refund.completed` to `apply_refund_event`, record unknown types as not applied. Provider calls inside use `max_attempts=1`. Return 200 on handled, duplicate and unknown; 500 on provider failure so Flutterwave retries. `@limit("webhooks")`.
    Touches: `domains/webhooks/router.py`, `domains/webhooks/service.py`

35. Add `run_reconcile_payments()` and its taskiq schedule (worker mode)
    Problem: Principle "webhooks plus bounded polling, never one alone": a lost webhook leaves a paid customer with a pending order or a refund pending forever.
    Fix: In `workers/tasks/sync.py` add plain async `run_reconcile_payments(db)`: select payments in `PENDING`/`REQUIRES_ACTION` older than 15 minutes with a reference, and refund transactions `pending`, batch 50, `FOR UPDATE SKIP LOCKED`, call `apply_charge_event`/`apply_refund_event`; flag for admin review after 24 hours; failures to `ops_service.record_failure`. Add taskiq task `sync.reconcile_payments` wrapping it and `schedule_by_cron(source, "*/10 * * * *")` in `workers/scheduler.py`.
    Touches: `workers/tasks/sync.py`, `workers/scheduler.py`

36. Add the route-mode mirror `POST /internal/sync/reconcile-payments`
    Problem: Serverless has no scheduler process; the sweep would never run there.
    Fix: In `domains/ops/router.py` add the route modeled on `pull_reconcile` (`_require_pull_secret` first, then call the same `run_reconcile_payments`); document the external cron (every 10 minutes) in `docs/api/ops.md`.
    Touches: `domains/ops/router.py`, `docs/api/ops.md`

### E. Billing domain

37. Add `issue_invoice()` in `domains/billing/service.py`
    Problem: Nothing produces an invoice when an order is paid.
    Fix: Idempotent on `order_id`. Lines from `OrderItem`, totals from `Order.price_breakdown`; assert `sum(lines) - discount + shipping + tax == order.total_minor` else raise `InvoiceMismatchError` (rolls back the confirm). Number from the DB sequence, `INV-{year}-{seq:06d}`.
    Touches: `domains/billing/service.py:issue_invoice()`, `domains/billing/repository.py`

38. Add `issue_credit_note()` in `domains/billing/service.py`
    Problem: Refunds leave no customer-facing document or tax reversal.
    Fix: One credit note per succeeded refund transaction. Pro-rate `tax_minor` from the invoice (`round(amount * invoice.tax / invoice.total)`, remainder on the final note). Invariant: credit notes for an invoice never exceed its total.
    Touches: `domains/billing/service.py:issue_credit_note()`

39. Add invoice routes and mount billing in `main.py`
    Problem: Customers and admins cannot read invoices through the API (principle 1).
    Fix: `GET /billing/invoices`, `GET /billing/invoices/{id}`, `GET /billing/orders/{order_id}/invoice` (customer scoped, cross-owner 404), admin `GET /billing/admin/invoices` and `/credit-notes` (`require_admin`). Lists use `PaginatedResponse`. Mount under `/api/v1` after payments (cards router from task 33 included).
    Touches: `domains/billing/router.py`, `domains/billing/schemas.py`, `main.py`

40. Add receipt and credit-note emails through the outbox in `workers/dispatch.py` and `shared/notify_templates.py`
    Problem: Customers get no receipt; the send must be atomic with the commit and work in both runner modes.
    Fix: Add `order_receipt` and `credit_note_issued` templates (layout from `.agents/skills/email-newsletter/references/layout-receipt.md`). Add `dispatch.enqueue_receipt()` and `enqueue_credit_note()` calling `ops_service.enqueue("notify.send_email", ..., dedupe_key=f"invoice:{id}:receipt")` inside the request transaction. Reuse the existing task name so `workers/runner.py: _LOCAL` and the taskiq relay need no change.
    Touches: `workers/dispatch.py`, `shared/notify_templates.py`

### F. Hardening and docs

41. Add a `card` rate-limit surface in `core/rate_limit.py`
    Problem: `checkout` allows 20 per minute per IP, far too loose for card-testing attacks.
    Fix: Add `"card": "5/minute"` to `LIMITS`; apply to `pay_order` and `authorize`; cap failed attempts per payment at 5 (409 `too_many_attempts`) in `service.initiate()`; cap card request body size.
    Touches: `core/rate_limit.py`, `domains/payments/router.py`, `domains/payments/service.py`

42. Scrub request bodies from Sentry in `main.py`
    Problem: `sentry_sdk.init` defaults attach request bodies, which would ship card data, PIN and OTP to a third party.
    Fix: `max_request_body_size="never"`, `send_default_pii=False`, and a `before_send` dropping `request.data` and any key matching `card|cvv|pin|otp|nonce|encrypted_`.
    Touches: `main.py`

43. Write docs: `docs/api/billing.md`, update `docs/api/payments.md`, `webhooks.md`, `ops.md`, add `docs/billing/spec.md`
    Problem: New states, routes, saved cards, webhook and sweep are undocumented.
    Fix: Use `fastapi-api-documentation` and `domain-spec-documentation`; spec covers the payment, refund, invoice and saved-card state machines, D1 to D4, runner table, and non-goals. Changelog entry per contract change.
    Touches: `docs/api/billing.md`, `docs/api/payments.md`, `docs/api/webhooks.md`, `docs/api/ops.md`, `docs/billing/spec.md`

## Verification Tasks (17)

44. Verify no card data reaches logs, DB, or Sentry
    Check: number, cvv, pin, otp, nonce, `encrypted_*` never appear in `PaymentTransaction.raw`, `ProcessedEvent.raw`, any `log.*` call, `repr` of models, exception messages, or the Sentry event.
    Method: Grep adapter, service, router for `raw=` and `log.`; read `client.py` redaction, `SecretStr` use, `before_send`.

45. Verify webhook guard order
    Check: signature before any DB read or write; bad signature gives 401 with zero rows; dedupe before dispatch; `fetch_charge` before any state change; provider failure returns non-200.
    Method: Read `webhooks/router.py:_ingest` and `service.py` top to bottom.

46. Verify confirm path is the only route to `mark_paid` for card payments
    Check: `orders_service.mark_paid` is called only from `apply_charge_event`; amount, currency, reference compared to stored values; mismatch leaves the order `PENDING_PAYMENT`.
    Method: Grep `mark_paid` across `domains/`.

47. Verify Flutterwave field assumptions against a real sandbox delivery
    Check: webhook id key (`id` vs `webhook_id`), signature scheme (HMAC base64 vs plain secret), `charge.completed` and `refund.completed` fields used by dedupe and lookup.
    Method: Capture one raw sandbox delivery per event into `.flutterwave_raw/` (secrets scrubbed) and compare with the code.

48. Verify idempotency chain
    Check: `reference` flushed before the first provider call; every `X-Idempotency-Key` deterministic from reference or step; a retry reuses both; a new attempt increments `attempt` and uses a new reference.
    Method: Trace `initiate()` and the `client.py` retry loop.

49. Verify refund state discipline
    Check: `refund()` never sets payment or order `REFUNDED` for a pending result; cap counts `pending` plus `succeeded`; order `REFUNDED` and credit note only from `_settle_refund()`.
    Method: Read `refund()`, `refunded_total()`, `_settle_refund()`, and `mark_refunded` callers.

50. Verify provider isolation
    Check: no `flutterwave` import outside `domains/payments/flutterwave/`, `payments/registry.py`, `core/config.py`, and the signature check in `webhooks/service.py`; `domains/billing/` imports no provider code.
    Method: Grep `flutterwave` across `domains/`, `shared/`, `workers/`.

51. Verify authorization on every new route
    Check: pay, authorize, cards, invoice routes use `require_customer` with ownership scoping and 404 (not 403) for other customers' resources; saved card must belong to the caller and match the provider customer; admin billing routes use `require_admin`; webhook is unauthenticated but signature gated; no provider call on a denied request.
    Method: Read each route's dependencies and the first service lines.

52. Verify token manager concurrency and secrecy
    Check: single refresh under concurrent expiry; refresh 60 seconds before expiry; token and client secret absent from logs and exceptions.
    Method: Read `auth.py` lock usage and every log and exception site.

53. Verify invoice atomicity
    Check: `CONFIRMED` payment, `PAID` order, invoice and outbox email row commit in one transaction; `InvoiceMismatchError` rolls back all of it; `order_id` uniqueness makes replays no-ops.
    Method: Trace `apply_charge_event` transaction boundaries and constraints.

54. Verify credit note invariant
    Check: credit notes never exceed invoice total; tax pro-rating ends exactly at invoice tax; one credit note per refund transaction.
    Method: Read `issue_credit_note()` and constraints; hand-compute a 3-way partial refund.

55. Verify migration and import order
    Check: billing models imported after payments in `alembic/env.py`; sequences and enum value in the revision; downgrade drops sequences; `alembic check` shows no drift.
    Method: Read the revision and `env.py`.

56. Verify error and list contracts
    Check: new routes return `{error:{code,message}}` with codes `order_not_payable`, `payment_not_found`, `card_not_found`, `too_many_attempts`, `invoice_not_found`, `unsupported_currency`; lists return `{items,total,page,page_size,pages}`; no bare `HTTPException(detail=str)`.
    Method: Read routers' exception mapping.

57. Verify the reconcile sweep is bounded and safe
    Check: batch limit, `SKIP LOCKED`, 24 hour give-up with admin flag, same code path as the webhook (`apply_charge_event`), no double confirm when a webhook races the sweep.
    Method: Read the sweep query and the row lock in `apply_charge_event()`.

58. Verify dual-runner parity
    Check: `run_reconcile_payments` is the same function object behind the taskiq task and the `/internal` route; the route checks `X-Task-Secret` before any query; emails use the existing `notify.send_email` task name (present in `_LOCAL` and the relay); outbox enqueue happens inside the request transaction; no billing code assumes a live process (no in-memory queues, no background threads).
    Method: Read `workers/tasks/sync.py`, `scheduler.py`, `ops/router.py`, `runner.py`, `dispatch.py`.

59. Verify saved cards never hold card data
    Check: `SavedCard` has only `last4`, expiry and the provider id; saving requires `save_card: true`; `charge_saved` takes no card fields; deleted and expired cards are rejected; responses never expose provider ids.
    Method: Read the model, schemas, `save_card`, `get_usable_card`.

60. Verify serverless time budget
    Check: worst-case webhook latency (single attempt, 10s timeout, one `fetch_charge`) is well under 60 seconds; the route-mode sweep batch of 50 fits the platform function timeout, else the batch is lowered.
    Method: Compute from `TIMEOUT` and attempt counts; read the platform timeout from deploy config.

## Validation Tasks (17)

61. Run migration cycle to validate 3 to 11
    Input: `alembic upgrade head`, `downgrade -1`, `upgrade head` on empty Postgres, then `alembic check` (CI `migrate-check`).
    Expected: clean apply and rollback, no drift, unique indexes and sequences present.
    Validates: 3, 4, 5, 6, 7, 8, 9, 10, 11

62. Add pytest unit tests for pure pieces
    Input: `tests/test_money_decimal.py`, `tests/test_flutterwave_crypto.py` (encrypt/decrypt round trip, nonce length 12), `tests/test_flutterwave_signature.py` (valid, wrong secret, tampered body, missing header), `tests/test_card_schema.py` (Luhn, both/neither of card and saved_card_id, SecretStr not in repr).
    Expected: all pass in CI with no network; boundaries `0`, `1`, max int, unknown currency, fractional minor.
    Validates: 2, 15, 26, 34

63. Sandbox `no_auth&issuer:approved` happy path
    Input: USD checkout, `POST /payments/orders/{id}/pay` with `X-Scenario-Key: scenario:no_auth&issuer:approved`.
    Expected: 201, payment `confirmed`, order `paid`, one invoice equal to the order, one receipt outbox row sent once, `fee_minor` recorded.
    Validates: 19, 27, 29, 37, 40

64. Sandbox 3DS path
    Input: `scenario:auth_3ds&issuer:approved`; follow `next_action`; let `charge.completed` arrive.
    Expected: `requires_action` with stored `next_action`, then `confirmed` by webhook; order paid once; one invoice.
    Validates: 27, 29, 34

65. Sandbox PIN, OTP and AVS paths
    Input: `auth_pin`, `auth_avs` through `POST /payments/{id}/authorize`; wrong then right OTP.
    Expected: each chains to `confirmed`; wrong OTP stays `requires_action`; non-owner gets 404.
    Validates: 21, 28

66. Sandbox declined card and attempt cap
    Input: `no_auth&issuer:insufficient_funds` (not `issuer:declined`: unknown issuers are ignored and approve), retry approved; then 6 failures.
    Expected: first `failed`, order stays `pending_payment`; retry uses a new reference and succeeds; sixth failure attempt returns 409 `too_many_attempts`; no invoice for failed attempts.
    Validates: 27, 41

67. Sandbox saved card flow
    Input: pay with `save_card: true`; list cards; pay a second order with `saved_card_id` (first without `recurring`, record whether `next_action` appears; then with the config flag on); delete the card and retry; use another customer's `saved_card_id`; use an expired card.
    Expected: card saved with last4 and expiry only; second order confirms (record the observed auth behavior and decide the flag default); deleted, expired, foreign cards give 404 and no provider call.
    Validates: 8, 20, 32, 33, 59

68. Webhook replay and tamper
    Input: valid signed `charge.completed`; exact replay; altered amount with the original signature; missing signature header; provider outage during fetch.
    Expected: 200 applied, 200 duplicate, 401, 401, 500 (retryable); one `ProcessedEvent`, one transition, zero rows on 401.
    Validates: 34

69. Amount, currency and reference mismatch
    Input: stub `fetch_charge` to return a different amount, then currency, then reference.
    Expected: payment not confirmed, order unchanged, `mismatch` transaction recorded, ops alert row created.
    Validates: 29

70. Duplicate pay request
    Input: same pay request twice, and twice concurrently from two clients.
    Expected: one payment, one Flutterwave charge, one invoice, one receipt.
    Validates: 27, 48

71. Partial and full refund lifecycle
    Input: refund 40% (`pending`); second refund of 70% while the first pends; deliver `refund.completed`; refund the remainder.
    Expected: second request 409 `over_refund`; after the event: `partially_refunded` and credit note 1; after the final refund: payment and order `refunded`, credit notes sum to invoice total, tax reversals sum to invoice tax, a `defect` reason opens a provider claim.
    Validates: 23, 30, 31, 38

72. Failed refund
    Input: deliver a refund event with `failed` status.
    Expected: transaction `failed`, cap freed, payment unchanged, ops alert, no credit note.
    Validates: 31

73. Lost webhook recovered by the sweep, worker mode
    Input: `TASK_RUNNER=worker` with Redis; create a sandbox payment and a pending refund, suppress webhooks, age rows past 15 minutes, run the taskiq `sync.reconcile_payments` task.
    Expected: payment confirmed and refund settled once each; running the task twice changes nothing; a late webhook after the sweep is a no-op.
    Validates: 24, 35

74. Lost webhook recovered by the sweep, route mode
    Input: `TASK_RUNNER=route`; same setup; `POST /internal/sync/reconcile-payments` with a wrong secret, no secret, then the right one; two concurrent pulls.
    Expected: 401, 401, then the same end state as task 73; the concurrent pair yields one confirm; receipt email executes via `POST /internal/tasks/pull`.
    Validates: 36, 40, 58

75. Token expiry and stampede
    Input: force an expired token and fire 20 concurrent calls; inject one 401; inject a 503 then success.
    Expected: one token fetch; one 401 refresh-retry; 503 retried with the same idempotency key; exhaustion raises a provider error and lands in an ops record, never silently drops.
    Validates: 13, 14

76. Currency and authorization boundaries
    Input: checkout with `EUR`; customer A fetching customer B's invoice, payment and card; a customer calling admin billing routes.
    Expected: 422 `unsupported_currency`; 404, 404, 404; 403.
    Validates: 1, 39, 51

77. Sentry scrub and card rate-limit burst
    Input: force an exception inside `pay_order` with a card body and capture the Sentry event with a test transport; send 10 pay requests in a minute.
    Expected: the event has no body and no card fragments; requests 6 to 10 return 429 with `Retry-After`.
    Validates: 41, 42

---
Total: 43 fixes + 17 verifications + 17 validations = 77 tasks

## Suggested build order

1. Tasks 1 to 11 (one PR: schema and migration).
2. Tasks 12 to 25 (adapter, testable alone in sandbox; run task 47 as soon as one webhook can be captured, it may change tasks 29 and 34).
3. Tasks 26 to 31 (payment flow), then 32 to 34 (saved cards, webhook), then 35 and 36 (both sweeps together, never one without the other).
4. Tasks 37 to 40 (billing), then 41 to 43 (hardening and docs).

## Non-goals

Subscriptions and recurring schedules, mobile money, bank transfer, USSD, payouts and transfers, settlement import, multi-currency pricing, chargeback handling, tax filing and VAT reporting, provider-side payment method deletion (no endpoint), Credential-on-File (needs Flutterwave approval).


---

## Build log (2026-10-14)

Everything in the 77-task list is built and verified except the tasks that need the live
Flutterwave sandbox (47, 63 to 67: they need the network allowlist for
`developersandbox-api.flutterwave.com` / `idp.flutterwave.com` and the sandbox secrets).

Deviations from the plan, and why:

- **Gapless counter instead of DB sequences** (tasks 9, 10, 11): `document_counters` row-locked
  inside the issuing transaction. Sequences leave gaps on rollback; this also runs on SQLite.
- **Extra column** `payments.failure_code` (task 4): needed to show why an attempt failed.
- **No `recurring` flag / config switch** (task 20): omitted entirely until sandbox task 67 shows
  it is safe for customer-present checkout.
- **`PUT /charges` has no idempotency key** (task 21): the API reference defines none; our lock +
  state check covers replays.
- **Ordered locking** (tasks 25, 35): Postgres validation found a sweep/webhook deadlock; every path
  now locks order, then payment, then ledger, and the sweep try-locks per order and commits per item.
- **Sweep also backfills recent invoices** (task 35) and replays `initiated` refunds with the same key.
- **Card rate limit is per customer, 10/min** (task 41), not 5/min per IP: behind a proxy every
  caller can share an IP.
- **Validation errors never echo input** (task 42 and verification 44): FastAPI's default 422 body
  echoes the submitted card. All 422s now use the error envelope.
- **Sentry**: no request bodies, no frame locals, plus a scrub hook (task 42).
- **`Cache-Control: no-store`** on payments and billing responses.
- **Pagination dependency** `core.pagination.pagination` for the new list routes (bad paging is a 422,
  not a 500). Older list routes still build `PaginationParams` by hand and 500 on `page=0`.

Proof: 168 pytest tests on SQLite and on Postgres (`PAINT_TEST_DB_URL`), the 12 `scripts/verify_*.py`
checks, and `scripts/verify_payments_concurrency.py` (10-way confirm race, double pay, concurrent
refunds) against Postgres. CI now runs the suite on Postgres and the concurrency script.

### Addendum: refund approval (principle 9)

Plan task 30 let a customer trigger a provider refund with one call. That breaks the
"refunds need explicit intent, confirmation and an audit trail" constraint, so it was
replaced: customers create a `RefundRequest` (no money moves); an admin approves or rejects
with a reason and `confirmed: true`; only approval creates the refund transaction and calls
the provider. Admins can also refund directly under the same safeguards. Open requests appear
in the admin review queue. Migration `47acf1d876c2_refund_requests`. Everything after approval
(reserved cap, asynchronous settlement, credit note, claims, sweep replay) is unchanged.

Follow-ups delivered with the refund workflow: `refund_approved` / `refund_declined` customer emails
(outbox, one per decision, internal reason never included) and the cancel link
(`orders.service.cancel` on a PAID order, and a charge captured after cancellation, open a
`cancel_pre_production` refund request; still admin-approved).

### Addendum: payment review desk (priority 2) and findings

**Built.** Admin tool to resolve `payment_under_review` (mismatch) and `duplicate_charge` alerts, in the style
of the refund desk. Migration `038363437b0f_payment_reviews`.

- `payment_reviews` table: one row per evidence ledger charge, opened in the same transaction that flags it.
  Statuses `open`, `refunding`, `refunded`, `closed_external`; who, why and when on every decision.
- Two decisions, no "accept as payment" (it would confirm money that does not match the order):
  `refund` (asks the provider first, then refunds the whole captured charge) and `close-external`
  (operator attestation, reason is the evidence). Both need reason plus `confirmed: true`, write an order event naming the admin,
  and are decided one at a time under the order, payment, review lock order.
- `payment_transactions.refund_of_id` marks a refund of a charge that is not the order's paid charge. Those refunds
  are outside the order's refund cap, never change payment or order status, never issue a credit note, and settle through
  the same webhook and sweep paths (checked against the duplicate's charge id, not the paid one).
- A mismatched attempt is released (payment `failed`, `failure_code: review_resolved`, order still `pending_payment`)
  only when the money is dealt with: the refund succeeded, or the review was closed externally.
- Customer email `charge_returned` on a refund decision (outbox, one per decision, generic text).
- Open reviews appear in `GET /api/v1/admin/review-queue` as `payment_under_review` and `duplicate_charge`.
- Tests: `tests/test_payment_reviews.py` (17), plus races in `scripts/verify_payments_concurrency.py` (flagging a
  mismatch from 10 concurrent events and sweeps yields one review and one alert; conflicting decisions on one review
  yield exactly one winner).

**Findings that violated the principles, found while validating, all fixed with tests** (`tests/test_payment_guards.py`,
`tests/test_ops_dead_letter_race.py`):

1. **Customers could read internal order events** (principle 3 and the spec's "reason is internal"): `GET /orders/{id}`
   returned the raw ledger, including `admin:<id>` and the admin's written decision reason on refund rejections, plus
   override and force-fulfil reasons and provider status notes. Customer routes now return an allowlisted projection
   (`orders.schemas.customer_view`); admin routes keep the ledger. An earlier test had asserted the leak and was corrected.
2. **A frozen mismatch could be released by a webhook redelivery** whose provider read later agreed, bypassing the operator
   and contradicting "mismatch rows are evidence and never become succeeded". `_confirm` now refuses mismatch rows.
3. **A refund the provider rejected for good was retried forever** behind a 503 (principle: never infinite blind
   retries). It now fails once, frees the cap and alerts; only 409 and unknown outcomes stay retryable.
4. **Dead-letter upsert was not race safe**: two overlapping sweeps alerting on one stuck item crashed one sweep with
   `uq_dead_letter` (found by looping the concurrency script, 1 failure in 4 runs; 0 in 15 after the fix).

**Observations not changed (decision for you).**
- A customer polling a frozen mismatch sees `requires_action` with its old 3DS link and no hint that it is under review
  (they only learn it from `payment_under_review` on a pay attempt). An `under_review` flag on the payment response would
  make it legible (principle 5); it is a contract change so I did not add it unasked.
- `payment_reviews` has no backfill: evidence flagged before the migration has only its operator alert (billing is unreleased).
- Priority 1 (sandbox validation, tasks 47 and 63 to 67) is still blocked: the `FLUTTERWAVE_*` variables are not set in this environment.

### Addendum: live sandbox check (local)

`scripts/run_flutterwave_sandbox.sh` runs `scripts/verify_flutterwave_sandbox.py`, which drives the real `FlutterwaveProvider`
against the Flutterwave v4 sandbox through each scenario key (approved, 3DS, PIN, AVS, declined), then a fetch, a lookup by
reference, and a refund with its read-back. Scrubbed provider responses are saved to `.flutterwave_raw/` (gitignored): the
task 47 evidence. It is deliberately NOT part of CI. Setup: `cp .env.example .env`, fill the `FLUTTERWAVE_SANDBOX_*` values, then `./scripts/run_flutterwave_sandbox.sh`. `.env` is gitignored.
Not covered: webhooks (needs a public URL: the signature scheme and id field still need one real delivery), PIN/OTP
continuation and saved-card charging (task 67).

### Addendum: webhook questions checked against the repo's v4 docs (task 47, part)

- **Id field**: the prose and sample use top-level `id` (`wbk_...`); the OpenAPI base schema lists `webhook_id` as required.
  The handler accepts either, so this is settled in practice. Event type is `type`, charge id `data.id`, reference `data.reference`.
  `refund.completed` carries the refund as `data` (`id`, `charge_id`, `amount_refunded`, `status`); the docs' base `type` enum omits it,
  but the refund webhook reference defines it, and the handler keys on `data.id`.
- **Signature**: NOT settled by the docs. The prose and first sample say `base64(HMAC-SHA256(raw body, secret hash))` in
  `flutterwave-signature`; the per-language samples compare the header to the plain secret. The handler implements the HMAC and fails closed
  (a wrong guess rejects every delivery, and the sweep then carries payments, so it is safe but degraded). Needs one real delivery:
  point the dashboard webhook at a webhook.site URL, pay once in the sandbox, and compare the `flutterwave-signature` header with
  `base64(HMAC-SHA256(body, your secret hash))`. Do not paste the secret.
- Delivery contract confirmed: any non-200 (including 3xx) is a failure, 60 second timeout, 3 retries 30 minutes apart.
  The handler returns 200 for handled, duplicate and ignored events and non-200 only for a bad signature or a failed provider read.
- Skills: `.claude/skills` is a symlink to `.agents/skills` so Claude Code loads the project skills. `flutterwave-settings/SKILL.md` gained the
  frontmatter it needed to be loadable.

