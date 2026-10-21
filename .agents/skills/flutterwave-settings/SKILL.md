---
name: flutterwave-settings
description: Flutterwave v4 card payments for Paintacles (server-side card handling, USD, EUR, GBP and NGN, saved cards, no subscriptions, taskiq worker and serverless route-pull modes). Use when touching domains/payments/flutterwave, payment webhooks, refunds, the reconcile sweep, or Flutterwave settings and sandbox testing.
---

# SKILL: Flutterwave Settings (Paintacles)

## Scope

Flutterwave **v4** direct API for the Paintacles `payments` and `billing` domains.

- Method: card only, processed on our server (the merchant encrypts card fields; see Card Data Handling).
- Currencies: `USD`, `EUR`, `GBP` and `NGN` (`SUPPORTED_CURRENCIES` in `core/config.py`). USD is the base:
  catalog prices are USD, and the other three are derived from the USD price with an admin-set rate
  (`shared/fx.py`), offered only while that rate is younger than `FX_MAX_AGE_HOURS`. The order's
  currency is fixed at checkout and the charge, the confirm check and any refund are all in it.
  Anything else is rejected before a provider call (`unsupported_currency`, 422).
- Flows: one-time checkout and **saved cards for easy checkout** (tokenization via `payment_method_id`).
- NOT in scope: subscriptions, recurring billing schedules, mobile money, bank transfer, USSD, payouts, transfers, chargebacks.

Flutterwave is an **adapter** behind the `PaymentProvider` port in `domains/payments/providers.py`
(principle 2). Core code never imports it. Allowed import sites: `domains/payments/flutterwave/`,
`domains/payments/registry.py`, `core/config.py`, and the signature check in `domains/webhooks/service.py`.

Architecture reference: `docs/billing-plan.md`. Principles: `.agents/references/principles.md`.

---

## Reference Files

Local docs are the source of truth. Never invent API shapes; read these first.
Refresh with `python fetch_flutterwave_docs.py`.

| Topic | Local path (under `flutterwave_docs/`) |
|---|---|
| Card flow, auth models, tokenization | `docs/card.md` |
| Encryption (AES-GCM) | `docs/encryption.md` |
| OAuth2 | `docs/authentication.md` |
| Webhooks | `docs/webhooks.md` |
| Idempotency | `docs/idempotency.md` |
| Refunds | `docs/refunds.md`, `reference/refunds_post.md`, `reference/refunds_get.md` |
| Errors | `docs/common-errors.md` |
| Sandbox scenarios | `docs/testing.md` |
| Customers | `reference/customers_create.md`, `reference/customers_get.md` |
| Payment methods | `reference/payment_methods_post.md`, `reference/payment_methods_get.md`, `reference/payment_methods_list.md` |
| Charges | `reference/charges_post.md`, `reference/charges_put.md`, `reference/charges_get.md` |
| Webhook payload shapes | `reference/refund_completed_webhook.md` |

There is no delete or update endpoint for payment methods in the local reference.
Deleting a saved card is local only (soft delete); we simply stop using the id.

---

## Environments and Credentials

| Environment | Base URL |
|---|---|
| Sandbox | `https://developersandbox-api.flutterwave.com` |
| Production | `https://api.flutterwave.com` (confirm in dashboard before go-live) |

Token endpoint (both): `https://idp.flutterwave.com/realms/flutterwave/protocol/openid-connect/token`

Env vars (names only here, never values; real values live in environment secrets):

```
PAYMENT_PROVIDER=test|flutterwave        # default test; test is refused when ENV=production
FLUTTERWAVE_ENV=sandbox|production
FLUTTERWAVE_REDIRECT_URL=                # OPTIONAL 3DS return URL, sent only when set; never client supplied
FLUTTERWAVE_SANDBOX_CLIENT_ID=
FLUTTERWAVE_SANDBOX_CLIENT_SECRET=
FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS=     # comma separated, first key is used to encrypt
FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET=
FLUTTERWAVE_PRODUCTION_CLIENT_ID=
FLUTTERWAVE_PRODUCTION_CLIENT_SECRET=
FLUTTERWAVE_PRODUCTION_ENCRYPTION_KEYS=
FLUTTERWAVE_PRODUCTION_WEBHOOK_SECRET=
```

Selection is by `FLUTTERWAVE_ENV`. With `PAYMENT_PROVIDER=flutterwave`, any missing value for the
selected environment must fail startup (same fail-fast rule as the Printify registry).

---

## Authentication

OAuth 2.0 client credentials. No static key. Tokens last **10 minutes**.

- One `FlutterwaveTokenManager` per process: cache token, refresh when under 60 seconds remain,
  single-flight with an `asyncio.Lock`.
- Serverless note: instances are short lived, so the cache is per instance and cold starts fetch a
  fresh token. That is acceptable; do not add Redis for it.
- On `401`, refresh once and retry once. Never log tokens or the client secret.

Headers on every request:

```
Authorization: Bearer {token}
Content-Type: application/json
X-Trace-Id: {uuid4, logged with order_id and payment_id}
X-Idempotency-Key: {deterministic key, required on every POST}
```

---

## Card Data Handling (server side, PCI)

In v4 the **merchant encrypts** card fields with the AES key from the dashboard, so the card number,
expiry and CVV reach our server in plaintext before encryption. This is a deliberate decision:
Paintacles is in PCI-DSS SAQ D scope for the card route. Required controls:

- Card fields are `SecretStr` in request models, excluded from `repr`/`model_dump`.
- Never persisted, never logged, never in `PaymentTransaction.raw`, `ProcessedEvent.raw`, exceptions,
  or Sentry (`max_request_body_size="never"`, `before_send` scrub).
- Plaintext lives only inside `AESEncryptor.encrypt_card()` scope; no module-level or cached copies.
- Only these derived values may be stored: `last4`, `expiry_month`, `expiry_year`, and the provider
  `payment_method_id`. Brand only if returned by the provider.
- Card routes get their own tight rate limit and a per-payment attempt cap.

Encryption is AES-256-GCM. The 12 character alphanumeric `nonce` is generated per payment method
creation, shared by every field of that call, and sent in plaintext. See `docs/encryption.md`.

```python
class AESEncryptor:
    def __init__(self, encryption_key: str) -> None:
        self.aes_key = base64.b64decode(encryption_key)

    @staticmethod
    def generate_nonce(length: int = 12) -> str:
        chars = string.ascii_letters + string.digits
        return "".join(secrets.choice(chars) for _ in range(length))

    def encrypt(self, plain_text: str, nonce: str) -> str:
        cipher = AESGCM(self.aes_key).encrypt(nonce.encode(), plain_text.encode(), None)
        return base64.b64encode(cipher).decode()
```

`422 CLIENT_ENCRYPTION_ERROR` means a field was encrypted wrongly.

---

## Money

Flutterwave amounts are **decimal major units** (`49.00`). Paintacles stores integer minor units.
Convert only at the adapter edge with `Decimal` (`shared/money.py: to_major_decimal`,
`to_minor_from_decimal`). Never pass a `float`. The webhook/fetch comparison converts the provider
amount back to minor units and compares integers.

All four supported currencies have 2 decimal places (`CURRENCY_EXPONENT` in `shared/money.py`).
Adding a currency means adding it to `SUPPORTED_CURRENCIES` (`core/config.py`), `CURRENCY_EXPONENT`
and the symbol table in `shared/money.py`, and giving it an admin-set rate (`shared/fx.py`). Get the
exponent right: a zero-decimal currency recorded with 2 decimals is charged 100 times too much.

---

## Payment Flow (one time)

State is ours: `pending -> requires_action -> confirmed | failed`.

1. **Customer.** The service passes the stored `ProviderCustomer` id (if any); otherwise the adapter
   creates one (`POST /customers`, key `cust:{customer_id}`) and the service stores the mapping.
   A `409` here is an operator problem (duplicate email at the provider), not retried.
2. **Reference first.** `reference = "{payment.id}-{attempt}"`, flushed to the DB **before** any
   provider call. A failed attempt increments `attempt`, giving a fresh reference.
3. **Payment method.** `POST /payment-methods` with encrypted card + nonce (new card), or reuse a saved
   `payment_method_id` (no card data).
4. **Charge.** `POST /charges` with `reference`, `amount`, `currency=<the order's currency>`, `customer_id`,
   `payment_method_id`, `redirect_url` only if configured. Idempotency key `charge:{reference}`.
5. **Branch on `next_action`** (always read it, never guess; an unknown type raises):

| `next_action.type` | Result |
|---|---|
| `redirect_url` | Payment `requires_action`; return the URL; confirmation arrives by webhook |
| `requires_additional_fields` | AVS: customer submits address to `POST /payments/{id}/authorize`, we `PUT /charges/{id}` |
| `requires_pin` | PIN (encrypted) via authorize, then possibly `requires_otp` |
| `requires_otp` | OTP via authorize |
| absent | No auth needed; still confirm through the fetch-and-confirm path |

6. **Confirm** (the only path to `orders_service.mark_paid`): `apply_charge_event()` takes the order
   then payment row locks (one global lock order, see `docs/billing/spec.md`), calls `GET /charges/{id}`, and requires `status == succeeded`, amount, currency and `reference`
   to match our stored values. A mismatch records a `mismatch` transaction, leaves the order unpaid,
   and raises an ops alert. Success sets `CONFIRMED`, records `fee_minor`, marks the order paid and
   issues the invoice in the same transaction.

The webhook, the 3DS return, and the reconcile sweep all call the same `apply_charge_event()`.

---

## Saved Cards (tokenization, no subscriptions)

Goal: faster repeat checkout. Flutterwave tokenization: store the `payment_method_id`, never the card.

- Saving is **explicit opt-in** (`save_card: true`, default false). Principle 9.
- On a confirmed charge with `save_card`, create `SavedCard(customer_id, provider, payment_method_id,
  last4, expiry_month, expiry_year)`. Unique on `(provider, payment_method_id)`.
- Checkout with a saved card sends `saved_card_id`, never card data. Ownership is enforced: the card
  must belong to the authenticated customer and to the same provider customer id, else `404`.
- Charging a saved method: `recurring: true` is NOT sent. That flag is documented for
  merchant-initiated recurring charges ("bypass authorization flows"); a customer-present checkout
  may still be stepped up by the issuer, so we omit it and handle any `next_action`.
  Validation task 67 records what the sandbox does; only then consider enabling the flag.
- Deleting a card is a local soft delete (no provider endpoint). The id is never charged again.
- Credential-on-File (`cof`) needs Flutterwave approval and is not used.

---

## Refunds

- **Never automatic.** A customer only creates a `RefundRequest`; an admin approval (reason + `confirmed: true`) is the only thing that calls `POST /refunds`. Direct admin refunds use the same safeguards. See `docs/billing/spec.md`.
- `POST /refunds {charge_id, amount, reason}`; amount in decimal major units of the charge's currency; idempotency key
  `refund:{transaction_id}`.
- Flutterwave reasons are `duplicate | fraudulent | requested_by_customer | expired_uncaptured_charge`.
  Map every Paintacles `RefundReason` to `requested_by_customer` and carry the original in `meta`.
- Refunds are **asynchronous**: `new -> pending -> succeeded | failed`; cards take 3 to 15 days.
  Record the refund transaction as `pending`. Payment becomes `PARTIALLY_REFUNDED`/`REFUNDED`, the order
  `REFUNDED`, and the credit note is issued only when the refund **succeeds** (`refund.completed` webhook
  or the sweep via `GET /refunds/{id}`).
- Over-refund cap counts `pending` plus `succeeded`. A `failed` refund frees its amount.
- A provider rejection (4xx other than 409, or an unknown charge) is a **failed refund**, never retried; only 409 and unknown outcomes (timeouts) are retried with the same key.
- **Payment reviews**: a duplicate or mismatched charge is returned with `POST /refunds` against THAT charge id and its captured amount (not the order's paid charge). The ledger row carries `refund_of_id`, so it stays out of the order's cap and credit notes, and `refund.completed` is checked against the duplicate's charge id. Always `GET /charges/{id}` first and refund only if it is still `succeeded` for the flagged amount. See `docs/billing/spec.md`.

---

## Webhooks

Route: `POST /api/v1/webhooks/flutterwave`, rate limit surface `webhooks`.

1. Read the **raw** body bytes.
2. Verify `base64(HMAC-SHA256(raw_body, FLUTTERWAVE_<ENV>_WEBHOOK_SECRET))` equals header
   `flutterwave-signature` using `hmac.compare_digest`. Failure is `401` before any DB access.
   The v4 docs contradict themselves: the prose and the first sample use this HMAC; the
   per-language samples further down compare the header to the plain secret. We implement the
   HMAC (it authenticates the body, and fails closed). Capture ONE real delivery (webhook.site,
   see `docs/webhooks.md`) and confirm before go-live; billing-plan task 47.
3. Dedupe on `ProcessedEvent(provider="flutterwave", event_id=<id>)`. The docs use top-level `id`
   (e.g. `wbk_...`) in the prose and sample, and `webhook_id` (required) in the OpenAPI schema; we
   accept either. The event type is `type` (not `event`), the charge id is `data.id` and our
   reference is `data.reference`; for `refund.completed`, `data` is the refund (`id`, `charge_id`,
   `amount_refunded`, `status`). Payloads only LOCATE records; truth is the provider read.
4. Dispatch: `charge.completed` -> `apply_charge_event`, `refund.completed` -> `apply_refund_event`.
   Unknown types are recorded, not applied.
5. Return `200` for handled, duplicate and unknown events. Return non-200 only for a bad signature or a
   transient failure, so Flutterwave retries (3 attempts, 30 minutes apart, 60 second timeout).

Payload fields are never trusted. The handler re-queries the provider (`fetch_charge`) first.

---

## Workers: dual runner (taskiq and router pull)

Paintacles runs two ways, switched by `TASK_RUNNER` (see `docs/plan.md` Amendment A):

- `worker`: taskiq on Redis. `workers/scheduler.py` schedules crons; `relay_outbox` pumps due outbox rows.
- `route`: serverless. No process stays alive. External cron calls secret-guarded `POST /internal/*`
  routes (`X-Task-Secret` = `TASK_PULL_SECRET`) that run the **same plain async functions** inline.

Rules for everything billing adds:

1. **Webhooks stay synchronous in the route** in both modes (no broker). Keep the handler inside the
   60 second window: provider calls from the webhook use a single attempt and a short timeout; on
   provider failure return `500` so Flutterwave retries and the sweep is the backstop.
2. **Emails go through the outbox**, same as `workers/dispatch.py`: call `ops_service.enqueue(
   "notify.send_email", payload, dedupe_key=...)` inside the request transaction. The existing task name
   works in both modes (relay in worker mode, `run_pulled` in route mode), so no new `_LOCAL` entry.
3. **Reconcile is a shared function** `run_reconcile_payments(db)` in `workers/tasks/sync.py`:
   - worker mode: taskiq task + `schedule_by_cron(source, "*/10 * * * *")` in `workers/scheduler.py`
   - route mode: `POST /internal/sync/reconcile-payments` in `domains/ops/router.py`, hit by an
     external cron every 10 minutes
   Both call the identical function object.
4. Task functions take primitives only and open their own session. Bounded batch (50),
   `FOR UPDATE SKIP LOCKED`, row lock again inside `apply_charge_event`, so a sweep racing a webhook
   yields exactly one confirm.
5. Idempotency everywhere: reconcile and webhook may both apply the same event; the second is a no-op.
6. Give up after 24 hours without a terminal state and flag the payment for admin review. Never loop
   blindly, never drop silently (dead letter via `ops_service.record_failure`).

Pending refunds are polled by the same sweep (`GET /refunds/{id}`).

---

## Idempotency

- Every POST carries `X-Idempotency-Key`. Keys are deterministic from our own ids so a retry after a
  timeout reuses the same key: `cust:{customer_id}`, `pm:{reference}`, `charge:{reference}`,
  `auth:{reference}:{step}`, `refund:{transaction_id}`.
- Same key returns the original response (`X-Idempotency-Cache-Hit: true`).
- Retry on network errors and 5xx with the same key, ceiling 3 attempts (1 in webhook context).
- `reference` is stored before the call. Business-level idempotency lives in our DB first.

---

## Errors

| Code | Meaning | Action |
|---|---|---|
| `422 CLIENT_ENCRYPTION_ERROR` | Card fields malformed | Do not retry; surface a generic card error |
| `401` | Token expired | Refresh once, retry once |
| `409` | Idempotency conflict (same key, different body) | Bug in key derivation; alert |
| `400` | Bad request shape | Do not retry |
| `429` | Rate limited | Honor `Retry-After` via `ProviderRateLimited` |

Always log the `X-Trace-Id` you sent. Error bodies shown to customers are generic; provider detail
stays in logs.

---

## Testing (sandbox)

`X-Scenario-Key` header selects behavior (full list in `docs/testing.md`):

```
scenario:no_auth&issuer:approved
scenario:auth_3ds&issuer:approved
scenario:auth_pin&issuer:approved
scenario:auth_avs&issuer:approved
scenario:no_auth&issuer:insufficient_funds   # or do_not_honor, expired_card, ...
```

The `issuer:` value must be one listed in `flutterwave_docs/docs/testing.md`. An unknown value (for example
`issuer:declined`) is silently ignored and the charge is APPROVED.

Only send this header when `FLUTTERWAVE_ENV=sandbox`. It is injected from
`FLUTTERWAVE_SANDBOX_SCENARIO_KEY` by the HTTP client and ignored in production (the loader forces none, and the HTTP client also refuses to send it unless the environment is sandbox);
a request can never choose its own scenario.
Unit tests (HMAC, AES round trip, Decimal money) run in CI with no network. Sandbox tests need the
sandbox secrets and run manually or in a gated job.

---

## Go-live Checklist

- [ ] `PAYMENT_PROVIDER=flutterwave`, `FLUTTERWAVE_ENV=production`, all production values set, startup passes
- [ ] `TestProvider` refused in production
- [ ] Currency allowlist (USD, EUR, GBP, NGN) enforced at checkout and in `initiate()`; charge, confirm and refund all use the order's currency
- [ ] Flutterwave account confirmed as enabled for card charges in each currency offered (a currency the account is not enabled for fails at the provider, not here)
- [ ] Every offered currency exercised in the sandbox (charge, confirm, refund) and its FX rate fresh
- [ ] `AESEncryptor` uses the first production encryption key; round trip tested
- [ ] Token manager refreshes at T-60s, single flight
- [ ] Every POST has `X-Idempotency-Key` and `X-Trace-Id`
- [ ] `reference` flushed before the first provider call
- [ ] Webhook verifies `flutterwave-signature` before any DB access; dedupes; responds within 60s
- [ ] `apply_charge_event` re-queries the charge and compares amount, currency, reference
- [ ] `mark_paid` reachable only from the confirm path
- [ ] Refund order/payment/credit note settle only on refund success; cap counts pending
- [ ] Saved cards: opt-in, last4/expiry/pmd only, ownership enforced, local soft delete
- [ ] No card data in logs, DB raw columns, or Sentry (verified)
- [ ] Reconcile sweep scheduled in worker mode and mirrored at `/internal/sync/reconcile-payments`
- [ ] External cron configured for serverless deploys, `TASK_PULL_SECRET` set
- [ ] PCI-DSS SAQ D attestation completed by the business
- [ ] All sandbox scenario keys exercised
