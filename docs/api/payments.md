# Payments API

## Overview

The Payments domain charges an order with a card and refunds it afterwards. The frontend uses it to start a payment, complete any extra bank step (3DS redirect, PIN, OTP, address check), poll for the final result, and request refunds. The amount always comes from the order total; the client never sends an amount, currency, reference or redirect URL. Card payments confirm asynchronously, so a successful `POST` can return `requires_action` or `pending`: always read `status`.

See `docs/billing/spec.md` for the domain model and `docs/api/billing.md` for invoices and saved cards.

## Base URL

```
/api/v1/payments
```

All routes are relative to this base.

## Authentication

Every route requires `Authorization: Bearer <customer token>`. Another customer's payment or order reads as `404`, never `403`. Admin tokens get `403 forbidden_role`. Missing, malformed or expired tokens return `401` (`unauthenticated`, `invalid_token`, `token_expired`).

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer <token>` |
| `Content-Type` | Yes (POST) | `application/json` |

## Routes

### POST /orders/{order_id}/pay

Starts (or replays) a card charge for an order the caller owns; the order total is charged in USD.

**Request**

Body: `application/json`. Unknown fields are rejected (`422`). Provide exactly one of `card` or `saved_card_id`.

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `card` | object | One of | See below | A new card. Never stored; only `last4`, expiry and a provider token are kept, and only if `save_card` is true |
| `card.number` | string | Yes | 12 to 19 digits, Luhn valid; spaces and dashes allowed | |
| `card.expiry_month` | string | Yes | `01` to `12` | Not in the past |
| `card.expiry_year` | string | Yes | 2 or 4 digits | Not in the past |
| `card.cvv` | string | Yes | 3 or 4 digits | |
| `saved_card_id` | UUID string | One of | Must be one of the caller's active, unexpired saved cards | One-click checkout. See `docs/api/billing.md` |
| `save_card` | boolean | No | Default `false`. Only valid with `card` | Explicit opt-in to save the card after a successful payment |

**Example**

```json
{
  "card": {"number": "4242424242424242", "expiry_month": "09", "expiry_year": "2030", "cvv": "123"},
  "save_card": true
}
```

**Response**

```json
{
  "id": "uuid",
  "order_id": "uuid",
  "amount_minor": 10697,
  "currency": "USD",
  "status": "requires_action",
  "provider": "flutterwave",
  "provider_ref": null,
  "attempt": 1,
  "failure_code": null,
  "next_action": {"type": "redirect_url", "url": "https://bank.example/3ds?token=..."},
  "created_at": "2026-10-14T10:30:00Z",
  "updated_at": "2026-10-14T10:30:00Z"
}
```

| Field | Type | Notes |
|-------|------|-------|
| `status` | enum string | `pending`, `requires_action`, `confirmed`, `failed`, `partially_refunded`, `refunded`. Switch on this |
| `amount_minor` | integer | Minor units (cents). Server computed |
| `attempt` | integer | 1 to 5. A new attempt starts after a failed one |
| `failure_code` | string \| null | Present when `status` is `failed`: `declined`, `card_expired`, `card_invalid`, `insufficient_funds`, `rejected`, `abandoned`, `expired` or another short machine code. Show a generic message; do not parse |
| `next_action` | object \| null | Present when `status` is `requires_action`. See below |
| `provider_ref` | string \| null | Set once confirmed. Opaque |

`next_action.type` values:

| `type` | What the frontend does |
|--------|------------------------|
| `redirect_url` | Send the customer to `url` (3DS). When they return, poll `GET /orders/{order_id}` until `status` leaves `requires_action` |
| `requires_pin` | Collect the card PIN, call `POST /{payment_id}/authorize` with `{"type":"pin","pin":"1234"}` |
| `requires_otp` | Collect the one-time code, call authorize with `{"type":"otp","otp":"123456"}` |
| `requires_additional_fields` | Collect a billing address (`fields` lists what is asked), call authorize with `{"type":"avs","address":{...}}` |

Replays are safe: paying a `confirmed` or `requires_action` order again returns the same payment and never charges twice. After `failed`, calling again starts a new attempt (up to 5).

**Status Codes**

| Code | When |
|------|------|
| `201 Created` | A payment record is returned. Read `status`; `failed` and `pending` are `201` too |
| `401 Unauthorized` | Missing, expired or invalid token |
| `403 Forbidden` | Not a customer token |
| `404 Not Found` | `saved_card_id` is unknown, deleted, expired or not yours |
| `409 Conflict` | Order not payable, attempt already in flight, attempt limit reached, or payment under review |
| `422 Unprocessable Entity` | Invalid body (`validation_error`) or order currency not USD (`unsupported_currency`) |
| `429 Too Many Requests` | 10 requests per minute per customer on card routes. `Retry-After` is set |
| `503 Service Unavailable` | The payment provider did not answer; outcome unknown |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|------|------|---------|--------|------|
| `order_not_payable` | 409 | null | | Order missing, not yours, or not awaiting payment |
| `payment_in_progress` | 409 | null | | An attempt is already running. Wait, then read `GET /orders/{order_id}` |
| `too_many_attempts` | 409 | null | | 5 failed attempts. Contact support or create a new order |
| `payment_under_review` | 409 | null | | The provider's charge disagreed with the order (amount, currency or reference). Money may have moved, so retries are blocked until support resolves it. Show a contact-support message |
| `card_not_found` | 404 | `saved_card_id` | | Saved card unusable |
| `unsupported_currency` | 422 | `currency` | | Order currency is not USD |
| `validation_error` | 422 | first failing field | `errors[]` with `field`, `type`, `message` | Body invalid. The response never echoes what you sent |
| `payment_provider_unavailable` | 503 | null | `payment_id` | Do not retry immediately: the charge may have happened. Poll `GET /orders/{order_id}`; the system reconciles within minutes |
| `rate_limited` | 429 | null | `limit` | Slow down |

### POST /{payment_id}/authorize

Submits the PIN, OTP or billing address a payment in `requires_action` is waiting for.

**Request**

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `type` | enum string | Yes | `pin`, `otp`, `avs` | Must match `next_action` (`requires_pin` -> `pin`, `requires_otp` -> `otp`, `requires_additional_fields` -> `avs`) |
| `pin` | string | If `pin` | 4 or 6 digits | |
| `otp` | string | If `otp` | 4 to 8 digits | |
| `address` | object | If `avs` | `line1`, `city`, `state`, `country` (ISO alpha-2), `postal_code` required; `line2` optional | |

**Response**: a payment object (same shape as above). A PIN can lead to another step (`requires_otp`), so read `status` and `next_action` again.

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | Processed. Payment may be `confirmed`, `requires_action` (next step), `pending` or `failed` |
| `401`, `403`, `404` | Auth failure; payment unknown or not yours |
| `409 Conflict` | Not awaiting action, wrong authorization type, or too many submissions |
| `422 Unprocessable Entity` | Body invalid, or the bank rejected the value (`authorization_rejected`; the payment stays `requires_action`, try again) |
| `429`, `503` | As above |

**Error Codes**

| Code | HTTP | `meta` | When |
|------|------|--------|------|
| `payment_not_awaiting_action` | 409 | | Payment is not in `requires_action` |
| `authorization_type_mismatch` | 409 | `expected`: `pin` \| `otp` \| `avs` \| null | Wrong `type` for the pending step |
| `authorization_rejected` | 422 | | The bank refused the PIN/OTP/address |
| `too_many_attempts` | 409 | | More than 6 submissions for this attempt |

### GET /orders/{order_id}

Reads the payment for an order; use it to poll after a redirect or an unknown outcome.

**Response**: a payment object. **Errors**: `404 payment_not_found` (no payment yet, or not yours).

### POST /{payment_id}/refund

Requests a refund; card refunds are asynchronous, so the payment does not change until the provider confirms.

**Request**

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `amount_minor` | integer | Yes | `> 0` | Minor units |
| `reason` | enum string | Yes | `defect`, `lost`, `preference`, `cancel_pre_production` | `defect`/`lost` also open a provider cost-recovery claim |

**Response**: the payment object. After a successful request the payment is usually still `confirmed`; the refund is `pending` in `GET /{payment_id}/transactions`. When the provider completes it (card refunds take 3 to 15 days) the payment becomes `partially_refunded` or `refunded`, the order becomes `refunded` once fully refunded, and a credit note is issued.

The cap counts refunds still in flight: while a refund is pending, its amount cannot be requested again.

**Status Codes**: `200`, `401`, `403`, `404 payment_not_found`, `409` (`refund_not_allowed` payment not refundable; `over_refund` amount exceeds what remains), `422` (invalid body), `503 payment_provider_unavailable` (the refund request is durable and is retried automatically; do not resubmit).

### GET /{payment_id}/transactions

The payment ledger, oldest first.

Query: `page` (default 1, min 1), `page_size` (default 20, 1 to 100). Response: `{items, total, page, page_size, pages}`.

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID string | |
| `kind` | enum string | `charge` or `refund` |
| `amount_minor` | integer | |
| `status` | string | charge: `initiated`, `requires_action`, `pending`, `succeeded`, `failed`, `mismatch`. refund: `initiated`, `pending`, `succeeded`, `failed` |
| `reason` | string \| null | Refund reason |
| `reference` | string \| null | Charge reference |
| `created_at` | ISO 8601 UTC | |

**Errors**: `404 payment_not_found`, `422 validation_error` for bad paging.

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `unauthenticated` | 401 | Missing or malformed `Authorization` header |
| `token_expired` | 401 | Refresh the token and retry once |
| `invalid_token` | 401 | Re-authenticate |
| `forbidden_role` | 403 | Customer token required |
| `rate_limited` | 429 | Respect `Retry-After` |

## Payment State Machine

```
pending -> requires_action -> confirmed
pending -> confirmed
pending | requires_action -> failed          (failed attempt; a new attempt restarts at pending)
confirmed -> partially_refunded -> refunded
```

## Changelog

### 2026-10-14 BREAKING

**Changed**
- `POST /orders/{order_id}/pay`: now requires a JSON body (`card` or `saved_card_id`). Previously no body. Response gained `attempt`, `failure_code`, `next_action`.
- `POST /{payment_id}/refund`: card refunds are asynchronous. The response no longer implies the refund finished; `status` changes later.
- Validation errors (`422`) everywhere now use the error envelope (`code: validation_error`, `meta.errors[]`) and never echo request input. Previously FastAPI's `{"detail": [...]}`.

**Added**
- `POST /{payment_id}/authorize`; payment status `requires_action`; error codes `payment_in_progress`, `payment_under_review`, `too_many_attempts`, `card_not_found`, `unsupported_currency`, `authorization_type_mismatch`, `authorization_rejected`, `payment_provider_unavailable`.
- `reference` and `created_at` on ledger rows; `Retry-After` on `429`.

**Frontend Migration**
- Send a `card` (or `saved_card_id`) body on every pay call and handle all five `status` values, not only `confirmed`.
- For `requires_action` follow `next_action`, then poll `GET /orders/{order_id}`.
- Treat `503 payment_provider_unavailable` as "unknown": poll, do not blindly retry.
- Read validation failures from `error.meta.errors[]` instead of `detail`.
- Refund UI: show "refund pending" until the payment status changes.

---

### Before 2026-10-14

Synchronous test provider only: `POST /orders/{id}/pay` took no body and returned `confirmed`.
