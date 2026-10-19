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

Starts (or replays) a card charge for an order the caller owns; the order total is charged in the order's currency (USD, EUR, GBP or NGN, fixed at checkout).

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
| `failure_code` | string \| null | Present when `status` is `failed`: `declined`, `card_expired`, `card_invalid`, `insufficient_funds`, `rejected`, `abandoned`, `expired`, `review_resolved` (a frozen charge was dealt with; pay again) or another short machine code. Show a generic message; do not parse |
| `next_action` | object \| null | Present when `status` is `requires_action`. See below |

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
| `409 Conflict` | Order not payable, attempt already in flight, attempt limit reached, payment under review, or the order's offer lapsed (`promotion_hold_lapsed`) |
| `422 Unprocessable Entity` | Invalid body (`validation_error`) or an order currency we do not support (`unsupported_currency`) |
| `429 Too Many Requests` | 10 requests per minute per customer on card routes. `Retry-After` is set |
| `503 Service Unavailable` | The payment provider did not answer; outcome unknown |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|------|------|---------|--------|------|
| `order_not_payable` | 409 | null | | Order missing, not yours, or not awaiting payment |
| `promotion_hold_lapsed` | 409 | null | | The order's offer sat unpaid past `PROMOTION_HOLD_HOURS`, its place was given back and is not available any more (promotions.md). Nothing was charged. Tell the customer the offer is gone and let them cancel the order and check out again |
| `payment_in_progress` | 409 | null | | An attempt is already running. Wait, then read `GET /orders/{order_id}` |
| `too_many_attempts` | 409 | null | | 5 failed attempts. Contact support or create a new order |
| `payment_under_review` | 409 | null | | The provider's charge disagreed with the order (amount, currency or reference). Money may have moved, so retries are blocked until support resolves it. Show a contact-support message |
| `card_not_found` | 404 | `saved_card_id` | | Saved card unusable |
| `unsupported_currency` | 422 | `currency` | | Order currency is not one of USD, EUR, GBP, NGN |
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

### POST /{payment_id}/refund-requests

Asks for a refund. This moves no money and never contacts the payment provider: an admin reviews the request and decides.

**Request**

Body: `application/json`. Unknown fields are rejected.

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `amount_minor` | integer | Yes | `> 0` | Minor units. Must fit what is still refundable, counting refunds in flight and your other open requests |
| `reason` | enum string | Yes | `defect`, `lost`, `preference`, `cancel_pre_production` | `defect`/`lost` also open a provider cost-recovery claim when approved |
| `note` | string | No | max 500 chars | Plain text for the reviewer (what is wrong). Untrusted: the API returns it as typed and the admin UI must escape it on display |

**Response** `201`

```json
{"id": "uuid", "payment_id": "uuid", "amount_minor": 1000, "reason": "defect",
 "note": "Print is blurry", "status": "requested", "decided_at": null,
 "created_at": "2026-10-14T10:30:00Z"}
```

`status`: `requested` (waiting), `approved` (sent to the provider), `rejected`, `cancelled` (you withdrew it). Approved means the refund was sent; the money and the payment/order status change only when the provider completes it (card refunds take 3 to 15 days). Track completion with `GET /orders/{order_id}` (payment status) and `GET /{payment_id}/transactions`.

A customer can have at most 5 open requests per payment.

**Cancelling a paid order refunds it automatically while it has not gone to print.** `POST /api/v1/orders/{id}/cancel` on a paid order that is still in its production hold (status `paid`) cancels it and refunds everything still refundable at once, with no request and no admin approval. This is the one exception to "an admin approves refunds": the customer's cancel is the intent, it is limited to orders that have not gone to print, and it runs on the same safeguarded path as an admin refund (cap, idempotency, ledger event, credit note). The request is recorded as `approved` by `system:hold-cancel` (reason `cancel_pre_production`), any refund request the customer had open is cancelled, and the customer gets the refund-approved email. Card refunds take 3 to 15 days. If the provider is unreachable at that moment the cancel still succeeds, the order history shows `refund_pending_provider`, and the reconcile sweep finishes the refund. A paid order that is already printing cannot be cancelled by the customer (`409 order_in_production`); a charge captured after an order was cancelled (a late 3DS completion) still opens an ordinary request for an admin.

**Emails.** When an admin approves or rejects a request the customer is emailed (once per decision). The approval email says the refund was sent and card refunds take 3 to 15 days; the rejection email invites a reply. The admin's written reason is internal and never included.

**Status Codes**: `201`, `401`, `403`, `404 payment_not_found`, `409` (`refund_not_allowed`: payment not captured or already fully refunded; `over_refund`: amount exceeds what remains; `too_many_refund_requests`), `422 validation_error`.

### GET /{payment_id}/refund-requests

Your requests for this payment, newest first. Query `page`, `page_size`. Items have the shape above. The reviewer's reason and identity are internal and not returned. **Errors**: `404 payment_not_found`.

### POST /{payment_id}/refund-requests/{request_id}/cancel

Withdraws an undecided request. **Response** `200` the request with `status: cancelled`. **Errors**: `404 refund_request_not_found` (unknown, not yours, or wrong payment), `409 refund_request_not_open` (already approved, rejected or cancelled).

## Admin Routes

Base `/api/v1/payments/admin`. Admin token required (`403 forbidden_role` for customers). Every decision needs `reason` (10 to 1000 chars) AND `confirmed: true`, and writes an order event naming the admin. Decisions are final: a request is decided once.

**Two actions need an owner**, because neither has a customer request or a second person's evidence behind it: `POST /admin/{payment_id}/refunds` (a direct refund) and `POST /admin/reviews/{review_id}/close-external` (attesting a flagged charge was dealt with outside Paintacles). Any other admin gets `403 owner_required`. Approving or rejecting a customer's request and refunding a flagged charge through the provider stay open to every admin. The admin UI should show those two actions to owners only.

**Free text is untrusted.** `note` (written by a customer), `reason` and `decision_reason` (written by admins), and `requested_by` / `decided_by` are plain text. They are stored and returned as typed, never sanitized or rendered by the API, so the admin UI must escape them when it displays them (render as text, never as HTML).

### GET /admin/refund-requests

The work queue. Query `status` (`requested` by default; `approved`, `rejected`, `cancelled`), `page`, `page_size`. Oldest first. Item (`AdminRefundRequest`): the customer fields plus `order_id`, `payment_status`, `requested_by`, `decided_by`, `decision_reason`, `payment_transaction_id`. Open requests also appear in `GET /api/v1/admin/review-queue` with `kind: refund_requested`.

### POST /admin/refund-requests/{request_id}/approve

Approves a request and sends the refund to the provider.

Body: `{"reason": "...", "confirmed": true}`. The amount cannot be changed. The cap is re-checked at approval against refunds already in flight, so an approval can fail with `409 over_refund` even if the ask was valid (reject it or approve a smaller new request).

**Response** `200`: `AdminRefundRequest` with `status: approved`. `payment_status` is usually still `confirmed`: the refund is `pending` at the provider. **Errors**: `422 unconfirmed` / `validation_error`, `404 refund_request_not_found`, `409 refund_request_not_open` / `refund_not_allowed` / `over_refund`, `503 payment_provider_unavailable` (the provider's answer is unknown; the approval is recorded and the refund is retried automatically, do not approve again). A refund the provider refuses outright (rejected, or an unknown charge) is not retried: it becomes a failed refund, the amount is freed, and an operator alert (`payments.refund_failed`) is raised; the response is still `200`/`201` because the decision stands, and an admin may refund again.

### POST /admin/refund-requests/{request_id}/reject

Declines a request. Same body, same errors (minus the refund ones). **Response** `200` with `status: rejected`. The provider is never contacted.

### POST /admin/{payment_id}/refunds

Refunds directly without a customer request (for example a duplicate charge). Same safeguards: it is recorded as a request approved by its own author.

Body: `{"amount_minor": 1000, "refund_reason": "lost", "note": null, "reason": "...", "confirmed": true}`. **Response** `201` `AdminRefundRequest` (`status: approved`). **Errors**: as approve, plus `404 payment_not_found` and `403 owner_required` (owners only).

## Payment review desk (admin)

Some charges the provider captured must not count as an order's payment: a **mismatch** (the amount,
currency or reference disagrees with the order; the attempt is frozen and the customer cannot retry,
`payment_under_review`) and a **duplicate** (a second successful charge on an order that is already paid).
Each opens one *payment review* when it is flagged, together with the operator alert
(`payments.charge_mismatch` / `payments.duplicate_charge`). A review is an admin decision with the same
safeguards as the refund desk: admin token, `reason` (10 to 1000 chars) AND `confirmed: true`, an order event
naming the admin, and an in-order lock so two admins cannot both decide.

There are two decisions and deliberately no "accept it as the payment": confirming money that does not match
the order would mark it paid for the wrong amount. A mismatch is resolved by returning the money and letting
the customer pay again.

| Decision | What happens |
|----------|--------------|
| `refund` | Paintacles asks the provider for the charge first (it must still be captured for exactly the flagged amount), then refunds that charge in full. Settles later (days for cards) |
| `close-external` | The operator attests the money was already dealt with outside Paintacles (for example a refund in the provider dashboard). Nothing is sent to the provider. The `reason` must say what was done: it is the only evidence |

Review item (`AdminPaymentReview`):

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID | |
| `kind` | `mismatch` \| `duplicate` | |
| `status` | `open` \| `refunding` \| `refunded` \| `closed_external` | `refunded` and `closed_external` are final |
| `why` | string | What disagreed, in plain language |
| `payment_id`, `order_id`, `payment_status` | | The order's payment is untouched by a duplicate; a mismatch leaves it `pending` or `requires_action` until resolved |
| `expected_minor` | integer | What the order's payment should have been |
| `charged_minor`, `charged_currency` | integer, string | What the provider says it captured for this charge |
| `provider_charge_ref` | string \| null | The provider's charge id, to match against the provider dashboard. Admin only |
| `refund_transaction_id`, `refund_status` | UUID \| null, string \| null | The current refund and its ledger status (`initiated`, `pending`, `succeeded`, `failed`) |
| `decided_by`, `decision_reason`, `decided_at`, `resolved_at`, `created_at` | | Who decided, why and when |

### GET /admin/reviews

Query `status` (default `open`; `refunding`, `refunded`, `closed_external`), `kind` (`mismatch`, `duplicate`),
`page`, `page_size`. Oldest first. Open reviews also appear in `GET /api/v1/admin/review-queue` as
`payment_under_review` (mismatch) and `duplicate_charge`. **Errors**: `422 validation_error` for a bad status, kind or paging.

### GET /admin/reviews/{review_id}

One review. **Errors**: `404 review_not_found`.

### POST /admin/reviews/{review_id}/refund

Body: `{"reason": "...", "confirmed": true}`. The amount is never the caller's to choose: it is exactly what the
provider captured. Unknown fields are rejected.

**Response** `200`: the review with `status: refunding` (usually) and `refund_status: pending`. A provider that
answers synchronously gives `status: refunded`. When the provider completes the refund (webhook or sweep) the review
becomes `refunded`. For a **mismatch** the customer's attempt then counts as failed (`failure_code`
`review_resolved`, order still `pending_payment`) and they may pay again; until then retries stay blocked.
For a **duplicate** nothing about the order's payment, its refund cap, its invoice or its credit notes changes: this
money was never part of them. The customer is emailed once per decision (a generic notice: no reason, no provider ids).

If the provider fails the refund, the review goes back to `open` (the money is still out), an operator alert
(`payments.refund_failed`) is raised, and an admin may decide again; each decision is a separate refund.

**Errors**

| Code | HTTP | When |
|------|------|------|
| `unconfirmed` | 422 | `confirmed` is not `true` |
| `validation_error` | 422 | Reason missing or shorter than 10 chars, unknown field |
| `review_not_found` | 404 | Unknown review |
| `review_not_open` | 409 | Already decided, or a refund is in flight. `meta.status` says which |
| `charge_not_refundable` | 409 | The provider no longer shows the charge as captured for the flagged amount (`meta.provider_status`: `failed`, `voided`, `not_found`, or `succeeded` with a different amount). Nothing was changed; if it was already returned, close the review as external |
| `refund_not_supported` | 409 | Paintacles cannot refund this charge itself (zero amount, or a currency other than the order's). Refund it in the provider dashboard, then close externally |
| `payment_provider_unavailable` | 503 | Either the provider could not be asked first (nothing was recorded, retry freely) or it did not answer the refund (the decision is recorded and the sweep retries it, do not decide again). Read `message` and re-read the review |

### POST /admin/reviews/{review_id}/close-external

Body: `{"reason": "...", "confirmed": true}`. **Response** `200`: the review with `status: closed_external`. A frozen
mismatch attempt is released the same way as above. No customer email (we do not know what the customer was told).
**Errors**: as above (`422`, `404`, `409 review_not_open`), plus `403 owner_required` (owners only).

### GET /{payment_id}/transactions

The payment ledger, oldest first.

Query: `page` (default 1, min 1), `page_size` (default 20, 1 to 100). Response: `{items, total, page, page_size, pages}`.

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID string | |
| `kind` | enum string | `charge` or `refund` |
| `amount_minor` | integer | |
| `status` | string | charge: `initiated`, `requires_action`, `pending`, `succeeded`, `failed`, `mismatch`. refund: `initiated`, `pending`, `succeeded`, `failed` |
| `reason` | string \| null | Refund reason. A refund of a duplicate or mismatched charge reads `duplicate_charge` or `charge_mismatch` |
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

### 2026-10-21

- New: `409 promotion_hold_lapsed` on pay, for an unpaid order whose offer place was given back and is gone. Nothing is charged.

### 2026-10-14 (review desk) NON-BREAKING

**Added**
- Payment review desk: `GET /admin/reviews`, `GET /admin/reviews/{review_id}`, `POST /admin/reviews/{review_id}/refund`, `POST /admin/reviews/{review_id}/close-external`; error codes `review_not_found`, `review_not_open`, `charge_not_refundable`, `refund_not_supported`.
- `failure_code` `review_resolved`; ledger refund `reason` values `duplicate_charge` and `charge_mismatch`.
- Open reviews appear in `GET /api/v1/admin/review-queue` (`payment_under_review`, `duplicate_charge`).

**Frontend Migration**
- Admin: build a screen on `GET /admin/reviews` with Refund and Close-externally actions (reason plus a confirm checkbox, like the refund desk). Show `charged_minor` against `expected_minor` and `provider_charge_ref`.
- Customer: a `failed` payment with `failure_code: review_resolved` means "we returned an unexpected charge, you can pay again".

---

### 2026-10-14 (hardening) NON-BREAKING

**Changed**
- A refund the provider rejects for good no longer replays forever behind a `503`; it fails once and raises an alert (see approve above).
- A charge frozen as a mismatch can no longer be released by a later webhook that happens to agree; only an operator decision releases it.
- The customer order timeline no longer exposes admin identities or decision reasons (see `docs/api/orders.md`).

---

### 2026-10-14 (follow-up) NON-BREAKING

**Added**
- A charge captured after the order was cancelled opens a refund request automatically; it still needs admin approval.
- Customers are emailed when a refund request is approved or rejected.

**Frontend Migration**
- After `POST /orders/{id}/cancel` on a paid order, show "refund on its way, card refunds take 3 to 15 days" (2026-10-16: it is automatic now; earlier this showed "refund requested").

---

### 2026-10-14 BREAKING

**Changed**
- `POST /orders/{order_id}/pay`: now requires a JSON body (`card` or `saved_card_id`). Previously no body. Response gained `attempt`, `failure_code`, `next_action`.
- **Removed** `POST /{payment_id}/refund`: a customer could trigger a refund with one call. Refunds now need a request and an admin approval (below). Card refunds are asynchronous: approval sends the refund; `status` changes when the provider completes it.
- Validation errors (`422`) everywhere now use the error envelope (`code: validation_error`, `meta.errors[]`) and never echo request input. Previously FastAPI's `{"detail": [...]}`.

**Added**
- Refund workflow: `POST /{payment_id}/refund-requests`, `GET /{payment_id}/refund-requests`, `POST /{payment_id}/refund-requests/{request_id}/cancel`; admin `GET /admin/refund-requests`, `POST /admin/refund-requests/{request_id}/approve`, `.../reject`, `POST /admin/{payment_id}/refunds`; error codes `refund_request_not_found`, `refund_request_not_open`, `too_many_refund_requests`, `unconfirmed`.
- `POST /{payment_id}/authorize`; payment status `requires_action`; error codes `payment_in_progress`, `payment_under_review`, `too_many_attempts`, `card_not_found`, `unsupported_currency`, `authorization_type_mismatch`, `authorization_rejected`, `payment_provider_unavailable`.
- `reference` and `created_at` on ledger rows; `Retry-After` on `429`.

**Frontend Migration**
- Send a `card` (or `saved_card_id`) body on every pay call and handle all five `status` values, not only `confirmed`.
- For `requires_action` follow `next_action`, then poll `GET /orders/{order_id}`.
- Treat `503 payment_provider_unavailable` as "unknown": poll, do not blindly retry.
- Read validation failures from `error.meta.errors[]` instead of `detail`.
- Refund UI: replace "Refund" with "Request a refund" (`POST /{payment_id}/refund-requests`), show the request `status`, and "refund pending" until the payment status changes. Build an admin screen on `GET /admin/refund-requests` with approve/reject (reason plus a confirm checkbox).

---

### Before 2026-10-14

Synchronous test provider only: `POST /orders/{id}/pay` took no body and returned `confirmed`.

### 2026-10-16

- Orders may be priced in `USD`, `EUR`, `GBP` or `NGN`; the payment uses the order's currency and
  amount unchanged. `unsupported_currency` now means "not one of those four".
- Cancelling a paid order before it goes to print refunds it automatically (see above).
