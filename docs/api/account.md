# Account Data API

## Overview

The Account domain holds the two privacy routes: download everything the shop keeps about the signed-in customer, and delete the account. The storefront shows them on the account settings page. Both ask for the password again, so a borrowed or stolen session cannot take the data or close the account, and wrong answers count toward the lockout described in `docs/api/customers.md`.

## Base URL

```
/api/v1/customers/me
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

2 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`).

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /export

Returns everything the shop keeps about the account as one downloadable JSON file, after the password is re-checked, and emails the owner that the data was downloaded.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `password` | string | Yes | Min length 1; Max length 128 | The account's current password. |

**Example**

```json
{
  "password": "correct horse battery staple"
}
```

**Response**

`200` `application/json`

```json
{
  "exported_at": "2026-10-20T12:00:00+00:00",
  "profile": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "email": "customer@example.com",
    "phone": "+14155550123",
    "birthday_month": 4
  },
  "addresses": [],
  "orders": [],
  "payments": [],
  "refund_requests": [],
  "invoices": [],
  "coupons": [],
  "saved_cards": [
    {
      "last4": "4242",
      "expiry_month": 12,
      "expiry_year": 2030
    }
  ],
  "wishlist": [],
  "reviews": [],
  "signed_in_devices": [],
  "staff_access_to_personal_data": []
}
```

The body is one JSON document, sent as a file download (`Content-Disposition: attachment; filename="paintacles-account-data.json"`, `Cache-Control: no-store`). Call it with `fetch` (it is a POST, so a plain link will not do) and save the response body.

| Field | Type | Notes |
|---|---|---|
| `exported_at` | ISO 8601 UTC string | When the export was made. |
| `profile` | object | Identity and settings, with the phone and birthday month in clear. |
| `email_preferences` | object | The email categories and whether each is on. |
| `addresses` | array of object | Saved addresses. |
| `orders` | array of object | Orders as the customer sees them: no routing or pricing internals. |
| `payments` | array of object | Amounts, statuses and dates. |
| `refund_requests` | array of object | Amounts, statuses and dates. |
| `invoices` | array of object | Invoices issued to the customer. |
| `coupons` | array of object | The customer's coupons, archived ones included: wording, value, expiry, status. |
| `saved_cards` | array of object | Last four digits and expiry only, never a card number. |
| `wishlist` | array of object | Saved variants. |
| `reviews` | array of object | Product, stars, title, text, status and dates. |
| `signed_in_devices` | array of object | Label, address and times of each signed-in device. |
| `staff_access_to_personal_data` | array of object | When staff looked at the phone number: the field and the time, not who. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The password is wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | The password is wrong. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /deletion

Permanently deletes the account after the password is re-checked, keeping only the order, payment and invoice records the law requires, stripped of contact details.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `password` | string | Yes | Min length 1; Max length 128 | The account's current password. |
| `confirm` | boolean | Yes | - | Must be `true`. Show a clear warning and a confirm step first; deletion cannot be undone. |

**Example**

```json
{
  "password": "correct horse battery staple",
  "confirm": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Account deleted |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The password is wrong |
| `409` | An order is paid and not yet delivered, was delivered in the last 30 days (the defect window), or has an open refund request |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | The password is wrong. |
| `account_has_open_orders` | 409 | null | `order_numbers` | An order is paid and not yet delivered, was delivered in the last 30 days (the defect window), or has an open refund request. `meta.order_numbers` lists them; show them and ask the customer to try again once they are settled. Unpaid orders are cancelled automatically. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

What happens: the email, name, phone, password, addresses, carts, sessions and emailed tokens are removed; saved cards are deleted and their tokens dropped; the shipping address on every past order keeps only its country and province; a gift's message, recipient name and recipient email on every past order are erased (and any audit record of that email); the birthday month is cleared; the email address becomes an unusable placeholder, so the same address can register again. **Orders, payments, invoices and the coupons the customer held stay**, without contact details, because tax and accounting records must keep their owner. Reviews stay with the name replaced by "Verified buyer". The saved wishlist is removed. A closing email goes to the old address. On success the session is over (the next request is `401 session_ended`): send the customer to the home page and clear the stored tokens.

## Error Codes

Every error response uses one envelope:

```json
{
  "error": {
    "code": "invoice_not_found",
    "message": "Human-readable text; do not parse it",
    "field": null,
    "meta": null
  }
}
```

`code` is the stable machine-readable value to switch on. `field` names the offending request field when one applies. `meta` carries extra structured data for some codes and is documented per code.

### Domain-Wide Codes

These can appear on any route in this domain that has the matching **Access** requirement.

| Code | HTTP | When |
|---|---|---|
| `unauthenticated` | 401 | No `Authorization: Bearer` header, or it is malformed. |
| `token_expired` | 401 | Access token expired. Refresh it and retry once. |
| `invalid_token` | 401 | Token malformed, revoked or of the wrong type. Sign in again. |
| `session_ended` | 401 | The session behind the token ended (logout, password change, disabled account). Sign in again. |
| `forbidden_role` | 403 | The token is valid but belongs to the wrong kind of user for this route. |
| `validation_error` | 422 | A path, query or body value failed validation. `field` is the first failing field; `meta.errors` lists every failure as `{field, type, message}`. The submitted value is never echoed back. |
| `payload_too_large` | 413 | The request body is over the size limit for the route. |
| `rate_limited` | 429 | Too many requests. Wait for the number of seconds in the `Retry-After` header, then retry. `meta.limit` names the limit hit. |

An unexpected server failure returns `500`. Its body is not guaranteed to use the envelope, so do not parse it and do not retry automatically; report the `X-Request-ID`.

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `invalid_credentials` | 401 | The password is wrong. | `POST /deletion`; `POST /export` |
| `account_has_open_orders` | 409 | An order is paid and not yet delivered, was delivered in the last 30 days (the defect window), or has an open refund request. `meta.order_numbers` lists them; show them and ask the customer to try again once they are settled. Unpaid orders are cancelled automatically. | `POST /deletion` |
| `too_many_attempts` | 429 | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. | `POST /deletion`; `POST /export` |

## Changelog

### 2026-10-23 (deleting an account erases gift details) NON-BREAKING

**Changed**
- Deleting the account also erases the gift message, the recipient's name and the recipient's email
  on every past order, and any audit record of that email. They describe someone who is not the
  customer. The request and response are unchanged.

**Frontend Migration**
- None required. If the deletion warning lists what is removed, add the gifts' messages and recipients.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22

- The export includes a `reviews` list (product, stars, title, text, status, dates); deletion keeps each review but replaces the name with "Verified buyer" and removes the customer's open review requests.
- The export includes a `wishlist` list; deletion removes the saved items.

### 2026-10-20

- The export includes `profile.birthday_month`; deletion clears it.

### 2026-10-17

- New: `POST /customers/me/export` and `POST /customers/me/deletion`.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Two privacy routes. Both ask for the password again (a borrowed or stolen session cannot take the data
or close the account), count wrong answers toward the lockout in customers.md, and email the owner.

### Export

Call it with `fetch` (it is a POST, so a plain link will not do) and save the response body as a file.
It holds everything we keep about the account: `profile` (the phone and the birthday month in clear), `addresses`, `orders` (as
the customer sees them: no routing or pricing internals), `payments` and `refund_requests` (amounts,
statuses, dates), `invoices`, `coupons` (the customer's coupons, archived ones included: wording, value, expiry, status), `saved_cards` (last four digits and expiry only, never a card number)
`signed_in_devices` (label, address, times) and `staff_access_to_personal_data` (when staff looked at the phone number: the field and the time, not who).
The owner is emailed "your data was downloaded".

### Deletion

Show a clear warning and a confirm step first; it cannot be undone. On success the session is over
(the next request is `401 session_ended`): send the customer to the home page and clear the stored tokens.

What happens: the email, name, phone, password, addresses, carts, sessions and emailed tokens are
removed; saved cards are deleted and their tokens dropped; the shipping address on every past order
keeps only its country and province; a gift's message, recipient name and recipient email on every past order are erased; the birthday month is cleared; the email address becomes an unusable placeholder (so the same
address can register again). **Orders, payments, invoices and the coupons the customer held stay**, without contact details, because
tax and accounting records must keep their owner. A closing email goes to the old address.

Deletion is refused with `409 account_has_open_orders` (`meta.order_numbers`) while any order is paid
and not yet delivered, was delivered in the last 30 days (the defect window), or has an open refund
request. Show those order numbers and tell the customer to try again once they are settled. Unpaid
orders are cancelled automatically.
