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

### GET /admin/refund-requests

The work queue.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status` | enum string \| null | No | One of: `requested`, `approved`, `rejected`, `cancelled`; Default `"requested"` | Only requests in this status. |
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "payment_id": "550e8400-e29b-41d4-a716-446655440000",
      "amount_minor": 2500,
      "reason": "defect",
      "note": "Print is blurry",
      "status": "requested",
      "decided_at": null,
      "created_at": "2026-10-20T12:00:00Z",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "payment_status": "confirmed",
      "requested_by": "customer:550e8400-e29b-41d4-a716-446655440000",
      "decided_by": null,
      "decision_reason": null,
      "payment_transaction_id": "550e8400-e29b-41d4-a716-446655440000"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].payment_id` | UUID string | Identifier of the payment. |
| `items[].amount_minor` | integer | Amount in minor currency units (cents). |
| `items[].reason` | string | Why the customer asked. |
| `items[].note` | string \| null | Customer note for the reviewer, or null. Untrusted text: escape it on display. |
| `items[].status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `items[].decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].order_id` | UUID string | Identifier of the order. |
| `items[].payment_status` | string | Status of the payment at the provider. |
| `items[].requested_by` | string | Who opened the request. |
| `items[].decided_by` | string \| null | Admin who decided, or null while open. |
| `items[].decision_reason` | string \| null | Reason the admin gave, or null while open. |
| `items[].payment_transaction_id` | UUID string \| null | Identifier of the payment transaction. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/refund-requests/{request_id}/approve

Approves a request and sends the refund to the provider.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `request_id` | UUID string | Yes | - | Identifier of the request. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the request is approved or rejected; kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Photo confirms the print is defective",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry",
  "status": "requested",
  "decided_at": null,
  "created_at": "2026-10-20T12:00:00Z",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "requested_by": "customer:550e8400-e29b-41d4-a716-446655440000",
  "decided_by": null,
  "decision_reason": null,
  "payment_transaction_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `payment_id` | UUID string | Identifier of the payment. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `reason` | string | Why the customer asked. |
| `note` | string \| null | Customer note for the reviewer, or null. Untrusted text: escape it on display. |
| `status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `requested_by` | string | Who opened the request. |
| `decided_by` | string \| null | Admin who decided, or null while open. |
| `decision_reason` | string \| null | Reason the admin gave, or null while open. |
| `payment_transaction_id` | UUID string \| null | Identifier of the payment transaction. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No refund request with this id exists |
| `409` | The refund request was already decided or cancelled; a decision is never made twice; The payment is not captured or is already fully refunded; The amount exceeds what remains refundable on the payment |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider did not answer |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `refund_request_not_found` | 404 | null | - | No refund request with this id exists. |
| `over_refund` | 409 | null | - | The amount exceeds what remains refundable on the payment. |
| `refund_not_allowed` | 409 | null | - | The payment is not captured or is already fully refunded. |
| `refund_request_not_open` | 409 | null | - | The refund request was already decided or cancelled; a decision is never made twice. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `payment_provider_unavailable` | 503 | null | `payment_id` | The provider did not answer. Nothing was changed; try again shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/refund-requests/{request_id}/reject

Declines a request. Same body, same errors (minus the refund ones). **Response** `200` with `status: rejected`. The provider is never contacted.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `request_id` | UUID string | Yes | - | Identifier of the request. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the request is approved or rejected; kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Photo confirms the print is defective",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry",
  "status": "requested",
  "decided_at": null,
  "created_at": "2026-10-20T12:00:00Z",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "requested_by": "customer:550e8400-e29b-41d4-a716-446655440000",
  "decided_by": null,
  "decision_reason": null,
  "payment_transaction_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `payment_id` | UUID string | Identifier of the payment. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `reason` | string | Why the customer asked. |
| `note` | string \| null | Customer note for the reviewer, or null. Untrusted text: escape it on display. |
| `status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `requested_by` | string | Who opened the request. |
| `decided_by` | string \| null | Admin who decided, or null while open. |
| `decision_reason` | string \| null | Reason the admin gave, or null while open. |
| `payment_transaction_id` | UUID string \| null | Identifier of the payment transaction. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No refund request with this id exists |
| `409` | The refund request was already decided or cancelled; a decision is never made twice |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `refund_request_not_found` | 404 | null | - | No refund request with this id exists. |
| `refund_request_not_open` | 409 | null | - | The refund request was already decided or cancelled; a decision is never made twice. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/{payment_id}/refunds

Refunds directly without a customer request (for example a duplicate charge). Same safeguards: it is recorded as a request approved by its own author.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the admin is refunding; kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `amount_minor` | integer | Yes | Greater than 0.0 | Amount in minor currency units (cents). |
| `refund_reason` | string | Yes | Pattern `^(defect\|lost\|preference\|cancel_pre_production)$` | Category of the refund: `defect`, `lost`, `preference` or `cancel_pre_production`. |
| `note` | string \| null | No | Max length 500 | Optional note stored with the refund. |

**Example**

```json
{
  "reason": "Customer reported a defect; confirmed from photo",
  "confirmed": true,
  "amount_minor": 2500,
  "refund_reason": "defect",
  "note": null
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry",
  "status": "requested",
  "decided_at": null,
  "created_at": "2026-10-20T12:00:00Z",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "requested_by": "customer:550e8400-e29b-41d4-a716-446655440000",
  "decided_by": null,
  "decision_reason": null,
  "payment_transaction_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `payment_id` | UUID string | Identifier of the payment. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `reason` | string | Why the customer asked. |
| `note` | string \| null | Customer note for the reviewer, or null. Untrusted text: escape it on display. |
| `status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `requested_by` | string | Who opened the request. |
| `decided_by` | string \| null | Admin who decided, or null while open. |
| `decision_reason` | string \| null | Reason the admin gave, or null while open. |
| `payment_transaction_id` | UUID string \| null | Identifier of the payment transaction. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No payment with this id exists, or it belongs to another customer |
| `409` | The payment is not captured or is already fully refunded; The amount exceeds what remains refundable on the payment; The payment already has the maximum number of refund requests |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider did not answer |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `over_refund` | 409 | null | - | The amount exceeds what remains refundable on the payment. |
| `refund_not_allowed` | 409 | null | - | The payment is not captured or is already fully refunded. |
| `too_many_refund_requests` | 409 | null | - | The payment already has the maximum number of refund requests. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `payment_provider_unavailable` | 503 | null | `payment_id` | The provider did not answer. Nothing was changed; try again shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/orders/{order_id}/offline

Record money received outside the card processor (a bank transfer, cash) for an admin-created order that is waiting for payment. The order is paid exactly as after a card payment: the production hold starts, the invoice is issued and the buyer is told. The amount is always the order total.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | The admin-created order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | What was received and how you know. Kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `method` | string | Yes | `bank_transfer`, `cash` or `other` | How the money arrived. |
| `reference` | string | Yes | 3 to 120 characters, trimmed | The transfer or receipt reference. One reference pays one order: the same reference (any case) on a second order is refused with `409 offline_reference_reused`. |

**Example**

```json
{
  "reason": "Bank transfer arrived in the account",
  "confirmed": true,
  "method": "bank_transfer",
  "reference": "TRF-88231"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "confirmed",
  "amount_minor": 52424,
  "currency": "USD",
  "provider": "offline",
  "provider_ref": "TRF-88231",
  "failure_code": null,
  "created_at": "2026-11-10T12:00:00Z",
  "manual_refunds": []
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier of the payment. |
| `status` | string | `pending`, `requires_action`, `confirmed`, `failed`, `refunded` or `partially_refunded`. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `provider` | string | `offline` for a payment an owner recorded, otherwise the gateway name. |
| `provider_ref` | string \| null | The reference given when the payment was recorded (offline), or the gateway's charge reference. |
| `failure_code` | string \| null | Short machine code when the payment failed, else null. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `manual_refunds[]` | array of object | Refunds on an offline payment that the owner sends by hand: `id` (the refund transaction), `amount_minor`, `status` (`pending` until confirmed, then `succeeded`) and `created_at`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin is not an owner (`owner_required`) |
| `404` | No order with this id exists |
| `409` | The order is not an admin-created order waiting for payment, or a payment (other than a failed card attempt) already exists |
| `422` | `confirmed` was not `true`, or a field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `order_not_found` | 404 | null | - | No order with this id exists. |
| `owner_required` | 403 | null | - | Only an owner can record an offline payment. |
| `offline_payment_not_allowed` | 409 | null | `state` | The order is not an admin-created order waiting for payment, or a payment already exists (recording it twice never makes a second payment). |
| `offline_reference_reused` | 409 | null | - | The reference already paid another order. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/refunds/{transaction_id}/manual-sent

Confirm that you sent the money for a refund on an offline payment. Only now does the payment read as refunded: the payment status, the order status and the credit note change exactly as they do when a card refund settles.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `transaction_id` | UUID string | Yes | - | The refund transaction, from `payments[].manual_refunds[].id` of the admin order detail. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | What you sent and how. Kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `method` | string | Yes | `bank_transfer`, `cash` or `other` | How you returned the money. |
| `reference` | string | Yes | 3 to 120 characters | The transfer or receipt reference. |

**Example**

```json
{
  "reason": "Sent the money back by bank transfer",
  "confirmed": true,
  "method": "bank_transfer",
  "reference": "OUT-5521"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "refunded",
  "amount_minor": 52424,
  "currency": "USD",
  "provider": "offline",
  "provider_ref": "TRF-88231",
  "failure_code": null,
  "created_at": "2026-11-10T12:00:00Z",
  "manual_refunds": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440001",
      "amount_minor": 52424,
      "status": "succeeded",
      "created_at": "2026-11-10T13:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier of the payment. |
| `status` | string | `pending`, `requires_action`, `confirmed`, `failed`, `refunded` or `partially_refunded`. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `provider` | string | `offline` for a payment an owner recorded, otherwise the gateway name. |
| `provider_ref` | string \| null | The reference given when the payment was recorded (offline), or the gateway's charge reference. |
| `failure_code` | string \| null | Short machine code when the payment failed, else null. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `manual_refunds[]` | array of object | Refunds on an offline payment that the owner sends by hand: `id` (the refund transaction), `amount_minor`, `status` (`pending` until confirmed, then `succeeded`) and `created_at`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin is not an owner (`owner_required`) |
| `404` | No refund with this id exists |
| `409` | The transaction is not a manual refund that is still waiting to be sent (it was already confirmed, or it is a card refund) |
| `422` | `confirmed` was not `true`, or a field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `refund_not_found` | 404 | null | - | No refund transaction with this id exists. |
| `owner_required` | 403 | null | - | Only an owner can confirm a manual refund. |
| `manual_refund_not_pending` | 409 | null | `status` | The transaction is not a manual refund that is still waiting to be sent. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /admin/reviews

Query `status` (default `open`; `refunding`, `refunded`, `closed_external`), `kind` (`mismatch`, `duplicate`), `page`, `page_size`.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status` | enum string \| null | No | One of: `open`, `refunding`, `refunded`, `closed_external`; Default `"open"` | Review status: `open` (default, waiting for a decision), `refunding`, `refunded` or `closed_external`. |
| `kind` | enum string \| null | No | One of: `mismatch`, `duplicate` | Only reviews of this kind: `mismatch` (captured money disagrees with the order) or `duplicate` (a second charge for an order already paid). |
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "duplicate",
      "status": "open",
      "why": "Second successful charge for an order that is already paid",
      "payment_id": "550e8400-e29b-41d4-a716-446655440000",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "payment_status": "confirmed",
      "expected_minor": 2500,
      "charged_minor": 2500,
      "charged_currency": "USD",
      "provider_charge_ref": "flw_chg_1234567890",
      "refund_transaction_id": "550e8400-e29b-41d4-a716-446655440000",
      "refund_status": null,
      "decided_by": null,
      "decision_reason": null,
      "decided_at": "2026-10-20T12:00:00Z",
      "resolved_at": "2026-10-20T12:00:00Z",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].kind` | string | mismatch \| duplicate |
| `items[].status` | string | open \| refunding \| refunded \| closed_external |
| `items[].why` | string | What needs a human look. |
| `items[].payment_id` | UUID string | Identifier of the payment. |
| `items[].order_id` | UUID string | Identifier of the order. |
| `items[].payment_status` | string | Status of the payment at the provider. |
| `items[].expected_minor` | integer | what the order's payment should have been |
| `items[].charged_minor` | integer | what the provider says it captured for this charge |
| `items[].charged_currency` | string | Currency the customer was charged in. |
| `items[].provider_charge_ref` | string \| null | The provider's charge id, to match against the provider dashboard. Admin only |
| `items[].refund_transaction_id` | UUID string \| null | Identifier of the refund transaction. |
| `items[].refund_status` | string \| null | Status of the related refund, or null when there is none. |
| `items[].decided_by` | string \| null | Admin who closed the review, or null while open. |
| `items[].decision_reason` | string \| null | Reason given when it was closed, or null. |
| `items[].decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].resolved_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Query `status` (default `open`; `refunding`, `refunded`, `closed_external`), `kind` (`mismatch`, `duplicate`),
`page`, `page_size`. Oldest first. Open reviews also appear in `GET /api/v1/admin/review-queue` as
`payment_under_review` (mismatch) and `duplicate_charge`.

### GET /admin/reviews/{review_id}

One review.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "kind": "duplicate",
  "status": "open",
  "why": "Second successful charge for an order that is already paid",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "expected_minor": 2500,
  "charged_minor": 2500,
  "charged_currency": "USD",
  "provider_charge_ref": "flw_chg_1234567890",
  "refund_transaction_id": "550e8400-e29b-41d4-a716-446655440000",
  "refund_status": null,
  "decided_by": null,
  "decision_reason": null,
  "decided_at": "2026-10-20T12:00:00Z",
  "resolved_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `kind` | string | mismatch \| duplicate |
| `status` | string | open \| refunding \| refunded \| closed_external |
| `why` | string | What needs a human look. |
| `payment_id` | UUID string | Identifier of the payment. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `expected_minor` | integer | what the order's payment should have been |
| `charged_minor` | integer | what the provider says it captured for this charge |
| `charged_currency` | string | Currency the customer was charged in. |
| `provider_charge_ref` | string \| null | The provider's charge id, to match against the provider dashboard. Admin only |
| `refund_transaction_id` | UUID string \| null | Identifier of the refund transaction. |
| `refund_status` | string \| null | Status of the related refund, or null when there is none. |
| `decided_by` | string \| null | Admin who closed the review, or null while open. |
| `decision_reason` | string \| null | Reason given when it was closed, or null. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `resolved_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | - | No review with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/reviews/{review_id}/refund

Body: `{"reason": "...", "confirmed": true}`. The amount is never the caller's to choose: it is exactly what the provider captured. Unknown fields are rejected.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the request is approved or rejected; kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Photo confirms the print is defective",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "kind": "duplicate",
  "status": "open",
  "why": "Second successful charge for an order that is already paid",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "expected_minor": 2500,
  "charged_minor": 2500,
  "charged_currency": "USD",
  "provider_charge_ref": "flw_chg_1234567890",
  "refund_transaction_id": "550e8400-e29b-41d4-a716-446655440000",
  "refund_status": null,
  "decided_by": null,
  "decision_reason": null,
  "decided_at": "2026-10-20T12:00:00Z",
  "resolved_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `kind` | string | mismatch \| duplicate |
| `status` | string | open \| refunding \| refunded \| closed_external |
| `why` | string | What needs a human look. |
| `payment_id` | UUID string | Identifier of the payment. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `expected_minor` | integer | what the order's payment should have been |
| `charged_minor` | integer | what the provider says it captured for this charge |
| `charged_currency` | string | Currency the customer was charged in. |
| `provider_charge_ref` | string \| null | The provider's charge id, to match against the provider dashboard. Admin only |
| `refund_transaction_id` | UUID string \| null | Identifier of the refund transaction. |
| `refund_status` | string \| null | Status of the related refund, or null when there is none. |
| `decided_by` | string \| null | Admin who closed the review, or null while open. |
| `decision_reason` | string \| null | Reason given when it was closed, or null. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `resolved_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `409` | The review was already decided, or a refund is in flight; The provider no longer shows the charge as captured for the flagged amount (`meta.provider_status`: `failed`, `voided`, `not_found`, or `succeeded` with a different amount); Paintacles cannot refund this charge itself (zero amount, or a currency other than the order's) |
| `422` | `confirmed` was not `true`, or the `reason` is too short; A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider did not answer |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | - | No review with this id exists. |
| `charge_not_refundable` | 409 | null | `provider_status` | The provider no longer shows the charge as captured for the flagged amount (`meta.provider_status`: `failed`, `voided`, `not_found`, or `succeeded` with a different amount). Nothing was changed; if the money was already returned, close the review as handled externally. |
| `refund_not_supported` | 409 | null | - | Paintacles cannot refund this charge itself (zero amount, or a currency other than the order's). Refund it in the provider dashboard, then close it externally. |
| `review_not_open` | 409 | null | `status` | The review was already decided, or a refund is in flight. `meta.status` says which. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | null | - | A field failed validation. |
| `payment_provider_unavailable` | 503 | null | `payment_id` | The provider did not answer. Nothing was changed; try again shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

If the provider fails the refund, the review goes back to `open` (the money is still out), an operator alert
(`payments.refund_failed`) is raised, and an admin may decide again; each decision is a separate refund.

### POST /admin/reviews/{review_id}/close-external

Body: `{"reason": "...", "confirmed": true}`. **Response** `200`: the review with `status: closed_external`. A frozen mismatch attempt is released the same way as above. No customer email (we do not know what the customer was told).

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the request is approved or rejected; kept in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Photo confirms the print is defective",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "kind": "duplicate",
  "status": "open",
  "why": "Second successful charge for an order that is already paid",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_status": "confirmed",
  "expected_minor": 2500,
  "charged_minor": 2500,
  "charged_currency": "USD",
  "provider_charge_ref": "flw_chg_1234567890",
  "refund_transaction_id": "550e8400-e29b-41d4-a716-446655440000",
  "refund_status": null,
  "decided_by": null,
  "decision_reason": null,
  "decided_at": "2026-10-20T12:00:00Z",
  "resolved_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `kind` | string | mismatch \| duplicate |
| `status` | string | open \| refunding \| refunded \| closed_external |
| `why` | string | What needs a human look. |
| `payment_id` | UUID string | Identifier of the payment. |
| `order_id` | UUID string | Identifier of the order. |
| `payment_status` | string | Status of the payment at the provider. |
| `expected_minor` | integer | what the order's payment should have been |
| `charged_minor` | integer | what the provider says it captured for this charge |
| `charged_currency` | string | Currency the customer was charged in. |
| `provider_charge_ref` | string \| null | The provider's charge id, to match against the provider dashboard. Admin only |
| `refund_transaction_id` | UUID string \| null | Identifier of the refund transaction. |
| `refund_status` | string \| null | Status of the related refund, or null when there is none. |
| `decided_by` | string \| null | Admin who closed the review, or null while open. |
| `decision_reason` | string \| null | Reason given when it was closed, or null. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `resolved_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `409` | The review was already decided, or a refund is in flight |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | - | No review with this id exists. |
| `review_not_open` | 409 | null | `status` | The review was already decided, or a refund is in flight. `meta.status` says which. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /orders/{order_id}/pay

Starts (or replays) a card charge for an order the caller owns; the order total is charged in the order's currency (USD, EUR, GBP or NGN, fixed at checkout).

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `card` | object \| null | No | - | A new card. Never stored: only `last4`, expiry and a provider token are kept, and only when `save_card` is true. Send exactly one of `card` or `saved_card_id`. |
| `card.number` | string | Yes | - | Card number, digits only. Sent to the provider and never stored or logged. |
| `card.expiry_month` | string | Yes | - | Not in the past |
| `card.expiry_year` | string | Yes | - | Not in the past |
| `card.cvv` | string | Yes | - | Card security code. Sent to the provider and never stored or logged. |
| `saved_card_id` | UUID string \| null | No | - | One-click checkout. See `docs/api/billing.md` |
| `save_card` | boolean | No | Default `false` | Opt in to saving this card for one-click checkout |

**Example**

```json
{
  "card": {
    "number": "4242424242424242",
    "expiry_month": 12,
    "expiry_year": 2030,
    "cvv": "123"
  },
  "saved_card_id": "550e8400-e29b-41d4-a716-446655440000",
  "save_card": false
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "currency": "USD",
  "status": "pending",
  "provider": "flutterwave",
  "attempt": 1,
  "failure_code": "SPRING10",
  "next_action": {},
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | Identifier of the order. |
| `amount_minor` | integer | Minor units (cents). Server computed |
| `currency` | string | ISO 4217 currency code. |
| `status` | string | Payment status; follow the polling guidance in Behavior Notes. |
| `provider` | string | Payment provider handling the charge. |
| `attempt` | integer | Number of the charge attempt for this payment, starting at 1. |
| `failure_code` | string \| null | Present when `status` is `failed`: `declined`, `card_expired`, `card_invalid`, `insufficient_funds`, `rejected`, `abandoned`, `expired`, `review_resolved` (a frozen charge was dealt with; pay again) or another short machine code. Show a generic message; do not parse |
| `next_action` | object \| null | Present when `status` is `requires_action`. See below |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | Unknown, deleted, expired or foreign card |
| `409` | The order is missing, belongs to someone else, or is not awaiting payment; An unpaid order's place in its promotion was given back and is not available any more (the promotion ended, ran out, or the coupon was spent elsewhere); A charge attempt is already in flight for this order (or its outcome is unknown); A provider charge disagrees with our order (amount/currency/reference); The order has used all 5 charge attempts (final, no wait) |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`); A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Provider call failed with an unknown outcome |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `card_not_found` | 404 | `saved_card_id` | - | Unknown, deleted, expired or foreign card. |
| `order_not_payable` | 409 | null | - | The order is missing, belongs to someone else, or is not awaiting payment. |
| `payment_in_progress` | 409 | null | - | A charge attempt is already in flight for this order (or its outcome is unknown). |
| `payment_under_review` | 409 | null | - | A provider charge disagrees with our order (amount/currency/reference). |
| `promotion_hold_lapsed` | 409 | null | - | An unpaid order's place in its promotion was given back and is not available any more (the promotion ended, ran out, or the coupon was spent elsewhere). Nothing was charged; tell the customer the offer is gone and let them cancel and check out again. |
| `too_many_attempts` | 409 | null | - | The order has used all 5 charge attempts. `meta` is empty and no wait applies: the limit never lifts for this order, so do not count down or retry. Tell the customer it cannot be paid and let them cancel it and check out again. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | null | - | A field failed validation. |
| `rate_limited` | 429 | null | - | Slow down |
| `payment_provider_unavailable` | 503 | null | `payment_id` | Provider call failed with an unknown outcome. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

`next_action.type` values:

| `type` | What the frontend does |
|--------|------------------------|
| `redirect_url` | Send the customer to `url` (3DS). When they return, poll `GET /orders/{order_id}` until `status` leaves `requires_action` |
| `requires_pin` | Collect the card PIN, call `POST /{payment_id}/authorize` with `{"type":"pin","pin":"1234"}` |
| `requires_otp` | Collect the one-time code, call authorize with `{"type":"otp","otp":"123456"}` |
| `requires_additional_fields` | Collect a billing address (`fields` lists what is asked), call authorize with `{"type":"avs","address":{...}}` |

Replays are safe: paying a `confirmed` or `requires_action` order again returns the same payment and never charges twice. After `failed`, calling again starts a new attempt (up to 5). Once attempt 5 has failed, every further call returns `409 too_many_attempts` with no `meta`; the order can no longer be paid, so offer to cancel it and check out again. This is not the 429 password lock of the account routes: there is no `retry_after_seconds`.

### POST /{payment_id}/authorize

Submits the PIN, OTP or billing address a payment in `requires_action` is waiting for.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `type` | enum string | Yes | One of: `pin`, `otp`, `avs` | Must match `next_action` (`requires_pin` -> `pin`, `requires_otp` -> `otp`, `requires_additional_fields` -> `avs`) |
| `pin` | string \| null | No | - | Card PIN when the provider asks for it, otherwise omit. |
| `otp` | string \| null | No | - | One-time code when the provider asks for it, otherwise omit. |
| `address` | object (map of string) \| null | No | - | Billing address, required when `type` is `avs`: `line1`, `city`, `state`, `country` (ISO alpha-2) and `postal_code` required, `line2` optional. Otherwise omit. |

**Example**

```json
{
  "type": "pin",
  "pin": "3310",
  "otp": "12345",
  "address": {
    "key": "1 Market Street"
  }
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "currency": "USD",
  "status": "pending",
  "provider": "flutterwave",
  "attempt": 1,
  "failure_code": "SPRING10",
  "next_action": {},
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | Identifier of the order. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `status` | string | Payment status; follow the polling guidance in Behavior Notes. |
| `provider` | string | Payment provider handling the charge. |
| `attempt` | integer | Number of the charge attempt for this payment, starting at 1. |
| `failure_code` | string \| null | Present when `status` is `failed`: `declined`, `card_expired`, `card_invalid`, `insufficient_funds`, `rejected`, `abandoned`, `expired`, `review_resolved` (a frozen charge was dealt with; pay again) or another short machine code. Show a generic message; do not parse |
| `next_action` | object \| null | Present when `status` is `requires_action`. See below |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No payment with this id exists, or it belongs to another customer |
| `409` | The payment is not in `requires_action`, so there is nothing to authorize; The submitted authorization type is not what the provider asked for; The attempt has used all 6 PIN/OTP/AVS submissions (no wait) |
| `422` | The provider refused the submitted PIN/OTP/AVS |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Provider call failed with an unknown outcome |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `authorization_type_mismatch` | 409 | null | `expected` | The submitted authorization type is not what the provider asked for. |
| `payment_not_awaiting_action` | 409 | null | - | The payment is not in `requires_action`, so there is nothing to authorize. |
| `too_many_attempts` | 409 | null | - | The attempt has used all 6 PIN/OTP/AVS submissions. `meta` is empty and no wait applies: no more are accepted for this attempt. Tell the customer it cannot be completed and let them cancel the order and check out again. |
| `authorization_rejected` | 422 | null | - | The provider refused the submitted PIN/OTP/AVS. |
| `payment_provider_unavailable` | 503 | null | `payment_id` | Provider call failed with an unknown outcome. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /orders/{order_id}

Reads the payment for an order; use it to poll after a redirect or an unknown outcome.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "currency": "USD",
  "status": "pending",
  "provider": "flutterwave",
  "attempt": 1,
  "failure_code": "SPRING10",
  "next_action": {},
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | Identifier of the order. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `status` | string | Payment status; follow the polling guidance in Behavior Notes. |
| `provider` | string | Payment provider handling the charge. |
| `attempt` | integer | Number of the charge attempt for this payment, starting at 1. |
| `failure_code` | string \| null | Present when `status` is `failed`: `declined`, `card_expired`, `card_invalid`, `insufficient_funds`, `rejected`, `abandoned`, `expired`, `review_resolved` (a frozen charge was dealt with; pay again) or another short machine code. Show a generic message; do not parse |
| `next_action` | object \| null | Present when `status` is `requires_action`. See below |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No payment with this id exists, or it belongs to another customer |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /{payment_id}/refund-requests

Asks for a refund. This moves no money and never contacts the payment provider: an admin reviews the request and decides.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `amount_minor` | integer | Yes | Greater than 0.0 | Minor units. Must fit what is still refundable, counting refunds in flight and your other open requests |
| `reason` | string | Yes | Pattern `^(defect\|lost)$` | `defect` or `lost`. Either also opens a provider cost-recovery claim when approved. A change of mind is not a reason a customer can file: it answers `422 validation_error`. An admin can still refund one as goodwill (`POST /admin/{payment_id}/refunds` with `preference`). |
| `note` | string \| null | No | Max length 500 | Plain text shown to the reviewer |

**Example**

```json
{
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry"
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry",
  "status": "requested",
  "decided_at": null,
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `payment_id` | UUID string | Identifier of the payment. |
| `amount_minor` | integer | Minor units. Must fit what is still refundable, counting refunds in flight and your other open requests |
| `reason` | string | Why the customer asked. |
| `note` | string \| null | Customer note, or null. |
| `status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No payment with this id exists, or it belongs to another customer |
| `409` | The payment is not captured or is already fully refunded; The amount exceeds what remains refundable on the payment; The payment already has the maximum number of refund requests |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `over_refund` | 409 | null | - | The amount exceeds what remains refundable on the payment. |
| `refund_not_allowed` | 409 | null | - | The payment is not captured or is already fully refunded. |
| `too_many_refund_requests` | 409 | null | - | The payment already has the maximum number of refund requests. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

`status`: `requested` (waiting), `approved` (sent to the provider), `rejected`, `cancelled` (you withdrew it). Approved means the refund was sent; the money and the payment/order status change only when the provider completes it (card refunds take 3 to 15 days). Track completion with `GET /orders/{order_id}` (payment status) and `GET /{payment_id}/transactions`.

A customer can have at most 5 open requests per payment.

**Cancelling a paid order refunds it automatically while it has not gone to print.** `POST /api/v1/orders/{id}/cancel` on a paid order that is still in its production hold (status `paid`) cancels it and refunds everything still refundable at once, with no request and no admin approval. This is the one exception to "an admin approves refunds": the customer's cancel is the intent, it is limited to orders that have not gone to print, and it runs on the same safeguarded path as an admin refund (cap, idempotency, ledger event, credit note). The request is recorded as `approved` by `system:hold-cancel` (reason `cancel_pre_production`), any refund request the customer had open is cancelled, and the customer gets the refund-approved email. Card refunds take 3 to 15 days. If the provider is unreachable at that moment the cancel still succeeds, the order history shows `refund_pending_provider`, and the reconcile sweep finishes the refund. A paid order that is already printing cannot be cancelled by the customer (`409 order_in_production`); a charge captured after an order was cancelled (a late 3DS completion) still opens an ordinary request for an admin.

**Emails.** When an admin approves or rejects a request the customer is emailed (once per decision). The approval email says the refund was sent and card refunds take 3 to 15 days; the rejection email invites a reply. The admin's written reason is internal and never included.

### GET /{payment_id}/refund-requests

Your requests for this payment, newest first. Query `page`, `page_size`. Items have the shape above. The reviewer's reason and identity are internal and not returned.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "payment_id": "550e8400-e29b-41d4-a716-446655440000",
      "amount_minor": 2500,
      "reason": "defect",
      "note": "Print is blurry",
      "status": "requested",
      "decided_at": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].payment_id` | UUID string | Identifier of the payment. |
| `items[].amount_minor` | integer | Amount in minor currency units (cents). |
| `items[].reason` | string | Why the customer asked. |
| `items[].note` | string \| null | Customer note, or null. |
| `items[].status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `items[].decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No payment with this id exists, or it belongs to another customer |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /{payment_id}/refund-requests/{request_id}/cancel

Withdraws an undecided request. **Response** `200` the request with `status: cancelled`.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |
| `request_id` | UUID string | Yes | - | Identifier of the request. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "payment_id": "550e8400-e29b-41d4-a716-446655440000",
  "amount_minor": 2500,
  "reason": "defect",
  "note": "Print is blurry",
  "status": "requested",
  "decided_at": null,
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `payment_id` | UUID string | Identifier of the payment. |
| `amount_minor` | integer | Amount in minor currency units (cents). |
| `reason` | string | Why the customer asked. |
| `note` | string \| null | Customer note, or null. |
| `status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `decided_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No refund request with this id exists |
| `409` | The refund request was already decided or cancelled; a decision is never made twice |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `refund_request_not_found` | 404 | null | - | No refund request with this id exists. |
| `refund_request_not_open` | 409 | null | - | The refund request was already decided or cancelled; a decision is never made twice. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /{payment_id}/transactions

The payment ledger, oldest first.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `payment_id` | UUID string | Yes | - | Identifier of the payment. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "charge",
      "amount_minor": 2500,
      "status": "succeeded",
      "reason": null,
      "reference": "pay_550e8400e29b41d4",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].kind` | string | `charge` or `refund` |
| `items[].amount_minor` | integer | Amount in minor currency units (cents). |
| `items[].status` | string | charge: `initiated`, `requires_action`, `pending`, `succeeded`, `failed`, `mismatch`. refund: `initiated`, `pending`, `succeeded`, `failed` |
| `items[].reason` | string \| null | Refund reason. A refund of a duplicate or mismatched charge reads `duplicate_charge` or `charge_mismatch` |
| `items[].reference` | string \| null | Charge reference |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No payment with this id exists, or it belongs to another customer |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `payment_not_found` | 404 | null | - | No payment with this id exists, or it belongs to another customer. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Query: `page` (default 1, min 1), `page_size` (default 20, 1 to 100). Response: `{items, total, page, page_size, pages}`.

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `unauthenticated` | 401 | Missing or malformed `Authorization` header |
| `token_expired` | 401 | Refresh the token and retry once |
| `invalid_token` | 401 | Re-authenticate |
| `forbidden_role` | 403 | Customer token required |
| `rate_limited` | 429 | Respect `Retry-After` |

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `card_not_found` | 404 | Unknown, deleted, expired or foreign card. | `POST /orders/{order_id}/pay` |
| `order_not_found` | 404 | No order with this id exists. | `POST /admin/orders/{order_id}/offline` |
| `refund_not_found` | 404 | No refund transaction with this id exists. | `POST /admin/refunds/{transaction_id}/manual-sent` |
| `payment_not_found` | 404 | No payment with this id exists, or it belongs to another customer. | `GET /orders/{order_id}`; `GET /{payment_id}/refund-requests`; `GET /{payment_id}/transactions`; `POST /admin/{payment_id}/refunds`; `POST /{payment_id}/authorize`; `POST /{payment_id}/refund-requests` |
| `refund_request_not_found` | 404 | No refund request with this id exists. | `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/refund-requests/{request_id}/reject`; `POST /{payment_id}/refund-requests/{request_id}/cancel` |
| `review_not_found` | 404 | No review with this id exists. | `GET /admin/reviews/{review_id}`; `POST /admin/reviews/{review_id}/close-external`; `POST /admin/reviews/{review_id}/refund` |
| `authorization_type_mismatch` | 409 | The submitted authorization type is not what the provider asked for. | `POST /{payment_id}/authorize` |
| `charge_not_refundable` | 409 | The provider no longer shows the charge as captured for the flagged amount (`meta.provider_status`: `failed`, `voided`, `not_found`, or `succeeded` with a different amount). Nothing was changed; if the money was already returned, close the review as handled externally. | `POST /admin/reviews/{review_id}/refund` |
| `manual_refund_not_pending` | 409 | The transaction is not a manual refund that is still waiting to be sent (`meta.status`). | `POST /admin/refunds/{transaction_id}/manual-sent` |
| `offline_payment_not_allowed` | 409 | The order is not an admin-created order waiting for payment, or a payment already exists (`meta.state`). | `POST /admin/orders/{order_id}/offline` |
| `offline_reference_reused` | 409 | The reference already paid another order. | `POST /admin/orders/{order_id}/offline` |
| `order_not_payable` | 409 | The order is missing, belongs to someone else, or is not awaiting payment. | `POST /orders/{order_id}/pay` |
| `over_refund` | 409 | The amount exceeds what remains refundable on the payment. | `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/{payment_id}/refunds`; `POST /{payment_id}/refund-requests` |
| `payment_in_progress` | 409 | A charge attempt is already in flight for this order (or its outcome is unknown). | `POST /orders/{order_id}/pay` |
| `payment_not_awaiting_action` | 409 | The payment is not in `requires_action`, so there is nothing to authorize. | `POST /{payment_id}/authorize` |
| `payment_under_review` | 409 | A provider charge disagrees with our order (amount/currency/reference). | `POST /orders/{order_id}/pay` |
| `promotion_hold_lapsed` | 409 | An unpaid order's place in its promotion was given back and is not available any more (the promotion ended, ran out, or the coupon was spent elsewhere). Nothing was charged; tell the customer the offer is gone and let them cancel and check out again. | `POST /orders/{order_id}/pay` |
| `refund_not_allowed` | 409 | The payment is not captured or is already fully refunded. | `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/{payment_id}/refunds`; `POST /{payment_id}/refund-requests` |
| `refund_not_supported` | 409 | Paintacles cannot refund this charge itself (zero amount, or a currency other than the order's). Refund it in the provider dashboard, then close it externally. | `POST /admin/reviews/{review_id}/refund` |
| `refund_request_not_open` | 409 | The refund request was already decided or cancelled; a decision is never made twice. | `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/refund-requests/{request_id}/reject`; `POST /{payment_id}/refund-requests/{request_id}/cancel` |
| `review_not_open` | 409 | The review was already decided, or a refund is in flight. `meta.status` says which. | `POST /admin/reviews/{review_id}/close-external`; `POST /admin/reviews/{review_id}/refund` |
| `too_many_attempts` | 409 | The attempt limit: 5 charge attempts per order on pay, 6 PIN/OTP/AVS submissions per attempt on authorize. `meta` is empty and no wait applies, so do not count down. Tell the customer it cannot be completed and let them cancel the order and check out again. | `POST /orders/{order_id}/pay`; `POST /{payment_id}/authorize` |
| `too_many_refund_requests` | 409 | The payment already has the maximum number of refund requests. | `POST /admin/{payment_id}/refunds`; `POST /{payment_id}/refund-requests` |
| `authorization_rejected` | 422 | The provider refused the submitted PIN/OTP/AVS. | `POST /{payment_id}/authorize` |
| `unconfirmed` | 422 | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. | `POST /admin/orders/{order_id}/offline`; `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/refund-requests/{request_id}/reject`; `POST /admin/refunds/{transaction_id}/manual-sent`; `POST /admin/reviews/{review_id}/close-external`; `POST /admin/reviews/{review_id}/refund`; `POST /admin/{payment_id}/refunds` |
| `unsupported_currency` | 422 | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). | `POST /orders/{order_id}/pay` |
| `validation_error` | 422 | A field failed validation. | `POST /admin/orders/{order_id}/offline`; `POST /admin/refunds/{transaction_id}/manual-sent`; `POST /admin/reviews/{review_id}/refund`; `POST /orders/{order_id}/pay` |
| `rate_limited` | 429 | Slow down | `POST /orders/{order_id}/pay` |
| `payment_provider_unavailable` | 503 | The provider did not answer. Nothing was changed; try again shortly. | `POST /admin/refund-requests/{request_id}/approve`; `POST /admin/reviews/{review_id}/refund`; `POST /admin/{payment_id}/refunds`; `POST /orders/{order_id}/pay`; `POST /{payment_id}/authorize` |

## Changelog

### 2026-11-12 (no change-of-mind requests) BREAKING

**Changed**

- `POST /{payment_id}/refund-requests`: `reason` now accepts only `defect` and `lost`. `preference` and `cancel_pre_production` answer `422 validation_error`. Every item is made to order, so once an order is printing a refund for a change of mind would give the customer both the item and the money. A customer who changes their mind cancels for a full refund during the production hold. The admin refund (`POST /admin/{payment_id}/refunds`) still accepts `preference`, and requests already stored with that reason are unchanged.
- Frontend: remove "I changed my mind" from the refund form's reasons.

### 2026-11-10 (offline payments and manual refunds) NON-BREAKING

**Added**

- `POST /admin/orders/{order_id}/offline` and `POST /admin/refunds/{transaction_id}/manual-sent`, both owner only.
- Payments with `provider` `offline`. Approving a refund on one calls no payment provider: see Behavior Notes.
- Recording an offline payment emails every active owner (`admin_bulk_order_paid`, with the method, the reference and who recorded it), and a reference that already paid another order is refused with `409 offline_reference_reused`. The reference is trimmed.

### 2026-10-23 NON-BREAKING

**Changed**
- Docs only, no behavior changed: `409 too_many_attempts` on `POST /orders/{order_id}/pay` and `POST /{payment_id}/authorize` is the attempt limit (5 charge attempts per order, 6 PIN/OTP/AVS submissions per attempt). It carries no `meta`, and no wait ever lifts it. The earlier text described a password lock with `meta.retry_after_seconds`, which belongs to the `429` lock on the account and admin routes.

**Frontend Migration**
- Do not count down on a `too_many_attempts` that has no `meta.retry_after_seconds`. Tell the customer the order cannot be paid and offer to cancel it and check out again.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-21

- New: `409 promotion_hold_lapsed` on pay, for an unpaid order whose offer place was given back and is gone. Nothing is charged.

### 2026-10-16

- Orders may be priced in `USD`, `EUR`, `GBP` or `NGN`; the payment uses the order's currency and
  amount unchanged. `unsupported_currency` now means "not one of those four".
- Cancelling a paid order before it goes to print refunds it automatically (see above).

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

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Admin Routes

Base `/api/v1/payments/admin`. Admin token required (`403 forbidden_role` for customers). Every decision needs `reason` (10 to 1000 chars) AND `confirmed: true`, and writes an order event naming the admin. Decisions are final: a request is decided once.

**Two actions need an owner**, because neither has a customer request or a second person's evidence behind it: `POST /admin/{payment_id}/refunds` (a direct refund) and `POST /admin/reviews/{review_id}/close-external` (attesting a flagged charge was dealt with outside Paintacles). Any other admin gets `403 owner_required`. Approving or rejecting a customer's request and refunding a flagged charge through the provider stay open to every admin. The admin UI should show those two actions to owners only.

**Offline payments and manual refunds.** An owner can record money received outside the card processor for an admin-created order (`POST /admin/orders/{order_id}/offline`). It creates a confirmed payment with `provider` `offline` and no card provider is ever contacted for it, not to charge, not to look it up and not to refund. Approving a refund request (or refunding directly) on such a payment records the decision and emails the staff, but calls no provider: the refund transaction stays `pending` (flagged `manual`, shown under `payments[].manual_refunds` on the admin order detail) and its amount stays reserved against the refund cap. The owner sends the money by hand and confirms it with `POST /admin/refunds/{transaction_id}/manual-sent`; only then does the payment read as `refunded` (or `partially_refunded`), the order become `refunded` and the credit note get issued. The customer's decision email for such a refund says the owner will send the money directly and never mentions a card.

**Free text is untrusted.** `note` (written by a customer), `reason` and `decision_reason` (written by admins), and `requested_by` / `decided_by` are plain text. They are stored and returned as typed, never sanitized or rendered by the API, so the admin UI must escape them when it displays them (render as text, never as HTML).

### Payment review desk (admin)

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

### Payment State Machine

```
pending -> requires_action -> confirmed
pending -> confirmed
pending | requires_action -> failed          (failed attempt; a new attempt restarts at pending)
confirmed -> partially_refunded -> refunded
```
