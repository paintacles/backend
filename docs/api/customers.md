# Customers API

## Overview

The Customers domain covers a shopper's account: sign-up, sign-in with refreshable tokens, signed-in devices, email confirmation, password reset, profile and preferences, email controls, email change, onboarding and saved addresses. The storefront uses it for every signed-in screen. Register, login, refresh, email confirmation and password reset are public behind the 10-per-minute auth limit; everything else needs a customer token, and another customer's address always reads as not found.

## Base URL

```
/api/v1/customers
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

18 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`). 7 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /register

Creates an account and signs the customer in, sending one email that both welcomes them and carries the confirmation link.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |
| `password` | string | Yes | Min length 12; Max length 128 | At least 12 characters. |
| `phone` | string | Yes | Max length 40 | A real international number with a leading `+` and its country code (see Phone). Spaces, dashes, dots and brackets are accepted and removed. Required; stored encrypted and used as the default phone for every address and order. |
| `first_name` | string | Yes | Min length 1; Max length 120 | Given name. Trimmed; blank is refused. |
| `last_name` | string | Yes | Min length 1; Max length 120 | Family name. Trimmed; blank is refused. |
| `preferred_currency` | string | No | Min length 3; Max length 3; Default `"USD"` | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | No | Default `false` | Opt in to promotional email. Off unless set; the time of consent is kept. |

**Example**

```json
{
  "email": "customer@example.com",
  "password": "correct horse battery staple",
  "phone": "+14155550123",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "preferred_currency": "USD",
  "marketing_emails": false
}
```

**Response**

`201` `application/json`

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiJ9...",
  "expires_in": 900,
  "customer": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "email": "customer@example.com",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "phone": "+14155550123",
    "preferred_currency": "USD",
    "marketing_emails": false,
    "email_verified": true,
    "created_at": "2026-10-20T12:00:00Z",
    "updated_at": "2026-10-20T12:00:00Z",
    "onboarding": {
      "has_address": true,
      "email_verified": true,
      "complete": true
    },
    "birthday_month": 7,
    "birthday_can_change_after": null,
    "birthday_notice": "We use your birthday month only to send you a reward in that month."
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `token` | string | Access token. Send as `Authorization: Bearer <token>`. Lasts 15 minutes by default. |
| `refresh_token` | string | Refresh token, valid 30 days from its last use. Store it; every refresh returns a new one. |
| `expires_in` | integer | Seconds until `token` expires. |
| `customer` | object | The signed-in customer's profile. |
| `customer.id` | UUID string | Stable identifier. |
| `customer.email` | string | Email address. |
| `customer.first_name` | string \| null | Given name. |
| `customer.last_name` | string \| null | Family name. |
| `customer.phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `customer.preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `customer.marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `customer.email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `customer.created_at` | ISO 8601 UTC string | UTC timestamp. |
| `customer.updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `customer.onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `customer.onboarding.has_address` | boolean | True once the customer has a saved address. |
| `customer.onboarding.email_verified` | boolean | True once the email is confirmed. |
| `customer.onboarding.complete` | boolean | True when setup is finished. |
| `customer.birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `customer.birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `customer.birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `409` | An account already uses this email (registration), or another account now uses the new address (email change) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `email_taken` | 409 | null | - | An account already uses this email (registration), or another account now uses the new address (email change). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /login

Signs a customer in with email and password and returns their tokens and profile; every failure answers the same `401` so it never reveals which emails have accounts.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |
| `password` | string | Yes | Min length 1; Max length 128 | The account password. |

**Example**

```json
{
  "email": "customer@example.com",
  "password": "correct horse battery staple"
}
```

**Response**

`200` `application/json`

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiJ9...",
  "expires_in": 900,
  "customer": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "email": "customer@example.com",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "phone": "+14155550123",
    "preferred_currency": "USD",
    "marketing_emails": false,
    "email_verified": true,
    "created_at": "2026-10-20T12:00:00Z",
    "updated_at": "2026-10-20T12:00:00Z",
    "onboarding": {
      "has_address": true,
      "email_verified": true,
      "complete": true
    },
    "birthday_month": 7,
    "birthday_can_change_after": null,
    "birthday_notice": "We use your birthday month only to send you a reward in that month."
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `token` | string | Access token. Send as `Authorization: Bearer <token>`. Lasts 15 minutes by default. |
| `refresh_token` | string | Refresh token, valid 30 days from its last use. Store it; every refresh returns a new one. |
| `expires_in` | integer | Seconds until `token` expires. |
| `customer` | object | The signed-in customer's profile. |
| `customer.id` | UUID string | Stable identifier. |
| `customer.email` | string | Email address. |
| `customer.first_name` | string \| null | Given name. |
| `customer.last_name` | string \| null | Family name. |
| `customer.phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `customer.preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `customer.marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `customer.email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `customer.created_at` | ISO 8601 UTC string | UTC timestamp. |
| `customer.updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `customer.onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `customer.onboarding.has_address` | boolean | True once the customer has a saved address. |
| `customer.onboarding.email_verified` | boolean | True once the email is confirmed. |
| `customer.onboarding.complete` | boolean | True when setup is finished. |
| `customer.birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `customer.birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `customer.birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Five wrong passwords within 15 minutes pause the account for 15 minutes and email its owner. While paused, sign-in answers the same `401 invalid_credentials` even for the right password, so it never reveals which accounts exist; a password reset lifts the pause at once. Signing in with an unknown email takes as long as with a wrong password.

### POST /refresh

Trade the refresh token for a new access token and a new refresh token.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `refresh_token` | string | Yes | Min length 20; Max length 200 | The refresh token from the last sign-in or refresh. |

**Example**

```json
{
  "refresh_token": "q8Zr0yK3mV1xT7bN5cL2wJ9dH4sF6gA"
}
```

**Response**

`200` `application/json`

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiJ9...",
  "expires_in": 900
}
```

| Field | Type | Notes |
|---|---|---|
| `token` | string | New access token. |
| `refresh_token` | string | New refresh token. The one just used is dead: replace the stored one. |
| `expires_in` | integer | Seconds until `token` expires. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The refresh token is unknown, already used, expired or revoked |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_refresh_token` | 401 | null | - | The refresh token is unknown, already used, expired or revoked. Send the admin to the login page. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Call this once on `401 token_expired` and replace both stored tokens with the response; every refresh returns a new refresh token and the old one stops working. Serialize refreshes: two at once with the same token make one fail with `401 invalid_refresh_token` (re-read the stored tokens and retry). A refresh token used again after it was replaced is treated as stolen and ends the session.

### POST /logout

End this session: its access and refresh tokens stop working at once.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /me/sessions

The devices signed in to this account, most recently used first.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "device": "Chrome on Windows",
    "ip_address": "203.0.113.7",
    "created_at": "2026-10-20T12:00:00Z",
    "last_used_at": "2026-10-20T12:00:00Z",
    "current": true
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].id` | UUID string | Stable identifier. |
| `[].device` | string \| null | Short label such as "Chrome on Windows"; the raw User-Agent is never stored. Null when unknown. |
| `[].ip_address` | string \| null | Where the device last signed in or refreshed from; null when unknown. |
| `[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `[].last_used_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `[].current` | boolean | True for the device making this request. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /me/sessions/{session_id}

Sign one device out; its tokens stop working at once.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `session_id` | UUID string | Yes | - | Identifier of the session. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No signed-in device with this id belongs to the caller (unknown, already ended, or someone else's) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `session_not_found` | 404 | null | - | No signed-in device with this id belongs to the caller (unknown, already ended, or someone else's). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /me/sessions

Sign out every device except this one.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /logout-all

End every session of this account, including this one.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /verify-email

Spend the link from the confirmation email.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the emailed link. Single use. |

**Example**

```json
{
  "token": "q8Zr0yK3mV1xT7bN5cL2wJ9dH4sF6gA"
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `400` | The emailed link is invalid, already used or expired |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_or_expired_token` | 400 | null | - | The emailed link is invalid, already used or expired. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The link points at `{FRONTEND_BASE_URL}/verify-email?token=...`; build that page, read `token` from the URL and call this route. The link is single use and stops working if the email changes or a new link is requested.

### POST /me/verify-email/resend

Sends the email confirmation link again; a quiet no-op when the address is already confirmed, and limited to one a minute.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `resend_too_soon` | 429 | null | `retry_after_seconds` | A message was sent a moment ago. `meta.retry_after_seconds` says how long to wait. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /password/forgot

Always 204, whether or not the address has an account.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |

**Example**

```json
{
  "email": "customer@example.com"
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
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

Always answers `204`, whether or not the address has an account, so it cannot be used to find out who has one. If it does, it gets a reset email valid 60 minutes and single use, linking to `{FRONTEND_BASE_URL}/reset-password?token=...`. Asking again within a minute of the last request sends nothing.

### POST /password/reset

Choose a new password with the emailed token.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the reset link (valid 60 minutes, single use). |
| `new_password` | string | Yes | Min length 12; Max length 128 | At least 12 characters. |

**Example**

```json
{
  "token": "q8Zr0yK3mV1xT7bN5cL2wJ9dH4sF6gA",
  "new_password": "a brand new long passphrase"
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `400` | The emailed link is invalid, already used or expired |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_or_expired_token` | 400 | null | - | The emailed link is invalid, already used or expired. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A successful reset signs out every device, confirms the email address, emails a "password changed" notice, and does not sign the customer in: send them to the login page.

### GET /me

Returns the signed-in customer's profile, including onboarding progress and the birthday-month rules.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "marketing_emails": false,
  "email_verified": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z",
  "onboarding": {
    "has_address": true,
    "email_verified": true,
    "complete": true
  },
  "birthday_month": 7,
  "birthday_can_change_after": null,
  "birthday_notice": "We use your birthday month only to send you a reward in that month."
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `onboarding.has_address` | boolean | True once the customer has a saved address. |
| `onboarding.email_verified` | boolean | True once the email is confirmed. |
| `onboarding.complete` | boolean | True when setup is finished. |
| `birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /me

Updates the customer's first name, last name and phone; any other field is rejected with `422`.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `first_name` | string \| null | No | Max length 120 | Given name. |
| `last_name` | string \| null | No | Max length 120 | Family name. |
| `phone` | string \| null | No | Max length 40 | A valid international number with a leading `+` (see Phone). Replaces the stored phone; it cannot be removed. |

**Example**

```json
{
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "marketing_emails": false,
  "email_verified": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z",
  "onboarding": {
    "has_address": true,
    "email_verified": true,
    "complete": true
  },
  "birthday_month": 7,
  "birthday_can_change_after": null,
  "birthday_notice": "We use your birthday month only to send you a reward in that month."
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `onboarding.has_address` | boolean | True once the customer has a saved address. |
| `onboarding.email_verified` | boolean | True once the email is confirmed. |
| `onboarding.complete` | boolean | True when setup is finished. |
| `birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /me/preferences

Currency used when a request names none, the promotional-email opt-in and the birthday month (used only for a reward in that month; once set it changes once a year).

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `preferred_currency` | string \| null | No | Min length 3; Max length 3 | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean \| null | No | - | Opt in (`true`) or out (`false`) of promotional email; omit to leave unchanged. |
| `birthday_month` | integer \| null | No | Min 1.0; Max 12.0 | 1 to 12. Sending null clears it; leaving it out changes nothing. Once set it can be changed once a year (409 `birthday_locked`), clearing is always allowed. |

**Example**

```json
{
  "preferred_currency": "USD",
  "marketing_emails": true,
  "birthday_month": 1.0
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "marketing_emails": false,
  "email_verified": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z",
  "onboarding": {
    "has_address": true,
    "email_verified": true,
    "complete": true
  },
  "birthday_month": 7,
  "birthday_can_change_after": null,
  "birthday_notice": "We use your birthday month only to send you a reward in that month."
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `onboarding.has_address` | boolean | True once the customer has a saved address. |
| `onboarding.email_verified` | boolean | True once the email is confirmed. |
| `onboarding.complete` | boolean | True when setup is finished. |
| `birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `409` | The birthday month was set less than a year ago and cannot be changed yet |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `birthday_locked` | 409 | `birthday_month` | `can_change_after` | The birthday month was set less than a year ago and cannot be changed yet. `meta.can_change_after` says when. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The birthday month can be changed once a year; a change inside the year is `409 birthday_locked`. Clearing (`null`) is always allowed but does not reset the clock. Setting the same month again is a no-op. Deleting the account clears it.

### GET /me/email-preferences

Which optional emails this account receives, and which are always sent.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "order_updates": true,
  "marketing": false,
  "reviews": true,
  "wishlist_alerts": true,
  "always_sent": [
    "receipts",
    "refunds",
    "account_security"
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `order_updates` | boolean | Shipping and delivery updates. On until the customer switches it off. |
| `marketing` | boolean | Promotional email. Off until the customer opts in. |
| `reviews` | boolean | Review requests and reminders. |
| `wishlist_alerts` | boolean | The weekly back-in-stock email for saved items. |
| `always_sent` | array of string | Categories that cannot be switched off (receipts and refunds; sign-in and password mail). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /me/email-preferences

Switch optional emails on or off.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_updates` | boolean \| null | No | - | Send `false` to switch off shipping updates; omit to leave unchanged. |
| `marketing` | boolean \| null | No | - | Promotional email on or off. |
| `reviews` | boolean \| null | No | - | Review emails on or off. |
| `wishlist_alerts` | boolean \| null | No | - | Back-in-stock email on or off. |

**Example**

```json
{
  "order_updates": true,
  "marketing": true,
  "reviews": true,
  "wishlist_alerts": true
}
```

**Response**

`200` `application/json`

```json
{
  "order_updates": true,
  "marketing": false,
  "reviews": true,
  "wishlist_alerts": true,
  "always_sent": [
    "receipts",
    "refunds",
    "account_security"
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `order_updates` | boolean | Shipping and delivery updates. On until the customer switches it off. |
| `marketing` | boolean | Promotional email. Off until the customer opts in. |
| `reviews` | boolean | Review requests and reminders. |
| `wishlist_alerts` | boolean | The weekly back-in-stock email for saved items. |
| `always_sent` | array of string | Categories that cannot be switched off (receipts and refunds; sign-in and password mail). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /me/email

Ask to change the email.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `new_email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | The address to move to. A link is sent there; the email changes only when it is opened. |
| `password` | string | Yes | Min length 1; Max length 128 | The current password. |

**Example**

```json
{
  "new_email": "new.address@example.com",
  "password": "correct horse battery staple"
}
```

**Response**

`202` `application/json`

```json
{
  "pending_email": "new.address@example.com"
}
```

| Field | Type | Notes |
|---|---|---|
| `pending_email` | string | The address the link was sent to. The account email does not change until that link is opened. |

**Status Codes**

| Code | When |
|---|---|
| `202` | Accepted for processing |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The password is wrong |
| `409` | An account already uses this email (registration), or another account now uses the new address (email change) |
| `422` | The new address is the same as the current one |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | The password is wrong. |
| `email_taken` | 409 | `new_email` | - | An account already uses this email (registration), or another account now uses the new address (email change). |
| `email_unchanged` | 422 | `new_email` | - | The new address is the same as the current one. |
| `resend_too_soon` | 429 | null | `retry_after_seconds` | A message was sent a moment ago. `meta.retry_after_seconds` says how long to wait. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The email does not change when asked. A link valid 24 hours (one per minute) goes to the new address and the old address is warned. Build `{FRONTEND_BASE_URL}/confirm-email-change?token=...` to call `POST /confirm-email-change`. `GET /me` keeps showing the old email until then, so show "check <new address> to confirm" yourself from `pending_email`.

### POST /confirm-email-change

Spend the link sent to the new address; the account's email changes now.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the emailed link. Single use. |

**Example**

```json
{
  "token": "q8Zr0yK3mV1xT7bN5cL2wJ9dH4sF6gA"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "marketing_emails": false,
  "email_verified": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z",
  "onboarding": {
    "has_address": true,
    "email_verified": true,
    "complete": true
  },
  "birthday_month": 7,
  "birthday_can_change_after": null,
  "birthday_notice": "We use your birthday month only to send you a reward in that month."
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `onboarding.has_address` | boolean | True once the customer has a saved address. |
| `onboarding.email_verified` | boolean | True once the email is confirmed. |
| `onboarding.complete` | boolean | True when setup is finished. |
| `birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `400` | The emailed link is invalid, already used or expired |
| `409` | An account already uses this email (registration), or another account now uses the new address (email change) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_or_expired_token` | 400 | null | - | The emailed link is invalid, already used or expired. |
| `email_taken` | 409 | null | - | An account already uses this email (registration), or another account now uses the new address (email change). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /me/password

Changes the password after re-checking the current one, signs out every other device, and keeps this one signed in.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `current_password` | string | Yes | Min length 1; Max length 128 | The current password. |
| `new_password` | string | Yes | Min length 12; Max length 128 | At least 12 characters. |

**Example**

```json
{
  "current_password": "correct horse battery staple",
  "new_password": "a brand new long passphrase"
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The current password is wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | The current password is wrong. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /me/onboarding

The first (default) address; safe to repeat.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `address` | object | Yes | - | The first address; it becomes the default. |
| `address.label` | string \| null | No | Max length 60 | Optional nickname such as "Home" or "Work". |
| `address.first_name` | string | Yes | Min length 1; Max length 120 | Given name. |
| `address.last_name` | string | Yes | Min length 1; Max length 120 | Family name. |
| `address.line1` | string | Yes | Min length 1; Max length 255 | Street address, first line. |
| `address.line2` | string \| null | No | Max length 255 | Apartment, suite or similar; null when none. |
| `address.city` | string | Yes | Min length 1; Max length 120 | City or town. |
| `address.country` | string | Yes | Min length 2; Max length 3 | country first: the province and postal code rules depend on it |
| `address.province` | string \| null | No | Max length 120 | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `address.postal_code` | string | No | Max length 20; Default `""` | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `address.phone` | string \| null | No | Max length 40 | Recipient phone, a valid international number with a leading `+`; defaults to the account phone. |
| `address.is_default` | boolean | No | Default `false` | True for the address pre-selected at checkout. Only one address is the default. |

**Example**

```json
{
  "address": {
    "label": "Home",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "line1": "1 Market Street",
    "line2": "Apt 4",
    "city": "San Francisco",
    "country": "US",
    "province": "CA",
    "postal_code": "94103",
    "phone": "+14155550123",
    "is_default": false
  }
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "marketing_emails": false,
  "email_verified": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z",
  "onboarding": {
    "has_address": true,
    "email_verified": true,
    "complete": true
  },
  "birthday_month": 7,
  "birthday_can_change_after": null,
  "birthday_notice": "We use your birthday month only to send you a reward in that month."
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The customer's phone in international format, or null when none is stored. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `marketing_emails` | boolean | True when the customer opted in to promotional email. |
| `email_verified` | boolean | False until the confirmation link is opened. Checkout answers `409 email_not_verified` until then. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `onboarding` | object | Setup progress: `{has_address, email_verified, complete}`. |
| `onboarding.has_address` | boolean | True once the customer has a saved address. |
| `onboarding.email_verified` | boolean | True once the email is confirmed. |
| `onboarding.complete` | boolean | True when setup is finished. |
| `birthday_month` | integer \| null | Month only (1 to 12), never a day or year; null when not set. |
| `birthday_can_change_after` | ISO 8601 UTC string \| null | When the birthday month may next be changed; null means now. |
| `birthday_notice` | string | Wording to show next to the birthday field, as is. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); The account behind the token no longer exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `account_gone` | 401 | null | - | The account behind the token no longer exists. Sign in again. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Saves the first address and makes it the default; safe to repeat. Checkout also accepts a different address inline, so this one is only the default.

### POST /me/addresses

Saves a new address after validating it against the country's rules.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `label` | string \| null | No | Max length 60 | Optional nickname such as "Home" or "Work". |
| `first_name` | string | Yes | Min length 1; Max length 120 | Given name. |
| `last_name` | string | Yes | Min length 1; Max length 120 | Family name. |
| `line1` | string | Yes | Min length 1; Max length 255 | Street address, first line. |
| `line2` | string \| null | No | Max length 255 | Apartment, suite or similar; null when none. |
| `city` | string | Yes | Min length 1; Max length 120 | City or town. |
| `country` | string | Yes | Min length 2; Max length 3 | country first: the province and postal code rules depend on it |
| `province` | string \| null | No | Max length 120 | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `postal_code` | string | No | Max length 20; Default `""` | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `phone` | string \| null | No | Max length 40 | Recipient phone, a valid international number with a leading `+`; defaults to the account phone. |
| `is_default` | boolean | No | Default `false` | True for the address pre-selected at checkout. Only one address is the default. |

**Example**

```json
{
  "label": "Home",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "line1": "1 Market Street",
  "line2": "Apt 4",
  "city": "San Francisco",
  "country": "US",
  "province": "CA",
  "postal_code": "94103",
  "phone": "+14155550123",
  "is_default": false
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "label": "Home",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "line1": "1 Market Street",
  "line2": "Apt 4",
  "city": "San Francisco",
  "province": "CA",
  "postal_code": "94103",
  "country": "US",
  "phone": "+14155550123",
  "is_default": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `label` | string \| null | Optional nickname such as "Home" or "Work". |
| `first_name` | string | Given name. |
| `last_name` | string | Family name. |
| `line1` | string | Street address, first line. |
| `line2` | string \| null | Apartment, suite or similar; null when none. |
| `city` | string | City or town. |
| `province` | string \| null | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `postal_code` | string | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `country` | string | ISO 3166-1 alpha-2 country code. |
| `phone` | string \| null | Recipient phone; null when none. |
| `is_default` | boolean | True for the address pre-selected at checkout. Only one address is the default. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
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

A 422 key the UI on `error.meta.errors[]` (`{field, type, message}`): `unsupported_country` (`country`), `invalid_postal_code` (`postal_code`), `province_required` / `invalid_province` (`province`), `invalid_phone` (`phone`). Get the country list and each country's rules from `GET /api/v1/meta/countries` and build the form from it.

### GET /me/addresses

Lists the customer's saved addresses, oldest first.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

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
      "customer_id": "550e8400-e29b-41d4-a716-446655440000",
      "label": "Home",
      "first_name": "Ada",
      "last_name": "Lovelace",
      "line1": "1 Market Street",
      "line2": "Apt 4",
      "city": "San Francisco",
      "province": "CA",
      "postal_code": "94103",
      "country": "US",
      "phone": "+14155550123",
      "is_default": true,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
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
| `items[].customer_id` | UUID string | Identifier of the customer. |
| `items[].label` | string \| null | Optional nickname such as "Home" or "Work". |
| `items[].first_name` | string | Given name. |
| `items[].last_name` | string | Family name. |
| `items[].line1` | string | Street address, first line. |
| `items[].line2` | string \| null | Apartment, suite or similar; null when none. |
| `items[].city` | string | City or town. |
| `items[].province` | string \| null | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `items[].postal_code` | string | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `items[].country` | string | ISO 3166-1 alpha-2 country code. |
| `items[].phone` | string \| null | Recipient phone; null when none. |
| `items[].is_default` | boolean | True for the address pre-selected at checkout. Only one address is the default. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /me/addresses/{address_id}

Edits a saved address, re-checking the whole address against its country's rules; setting `is_default` switches the default atomically.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `address_id` | UUID string | Yes | - | Identifier of the address. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `label` | string \| null | No | Max length 60 | Optional nickname such as "Home" or "Work". |
| `first_name` | string \| null | No | Min length 1; Max length 120 | Given name. |
| `last_name` | string \| null | No | Min length 1; Max length 120 | Family name. |
| `line1` | string \| null | No | Min length 1; Max length 255 | Street address, first line. |
| `line2` | string \| null | No | Max length 255 | Apartment, suite or similar; null when none. |
| `city` | string \| null | No | Min length 1; Max length 120 | City or town. |
| `province` | string \| null | No | Max length 120 | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `postal_code` | string \| null | No | Max length 20 | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `country` | string \| null | No | Min length 2; Max length 3 | ISO 3166-1 alpha-2 country code. |
| `phone` | string \| null | No | Max length 40 | Recipient phone, a valid international number with a leading `+`. |
| `is_default` | boolean \| null | No | - | True for the address pre-selected at checkout. Only one address is the default. |

**Example**

```json
{
  "label": "Home",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "line1": "1 Market Street",
  "line2": "Apt 4",
  "city": "San Francisco",
  "province": "CA",
  "postal_code": "94103",
  "country": "US",
  "phone": "+14155550123",
  "is_default": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "label": "Home",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "line1": "1 Market Street",
  "line2": "Apt 4",
  "city": "San Francisco",
  "province": "CA",
  "postal_code": "94103",
  "country": "US",
  "phone": "+14155550123",
  "is_default": true,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `label` | string \| null | Optional nickname such as "Home" or "Work". |
| `first_name` | string | Given name. |
| `last_name` | string | Family name. |
| `line1` | string | Street address, first line. |
| `line2` | string \| null | Apartment, suite or similar; null when none. |
| `city` | string | City or town. |
| `province` | string \| null | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `postal_code` | string | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `country` | string | ISO 3166-1 alpha-2 country code. |
| `phone` | string \| null | Recipient phone; null when none. |
| `is_default` | boolean | True for the address pre-selected at checkout. Only one address is the default. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No address with this id exists for the caller |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `address_not_found` | 404 | null | - | No address with this id exists for the caller. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /me/addresses/{address_id}

Deletes a saved address.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `address_id` | UUID string | Yes | - | Identifier of the address. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No address with this id exists for the caller |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `address_not_found` | 404 | null | - | No address with this id exists for the caller. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /agent-tokens

Issues a fine-grained Personal Access Token (PAT) for an AI shopping agent. The plaintext token (`pnt_agent_...`) is returned once and never stored.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | string | Yes | Min length 1; Max length 120 | Label describing the agent (e.g. "Claude Shopping Bot"). |
| `scopes` | string[] | No | Default `[]` | Requested permissions (e.g. `["checkout:pay"]`). Dependent scopes are auto-expanded. |
| `max_spend_per_order_minor` | integer | No | Min 1 | Maximum amount (minor units) per individual order. |
| `max_lifetime_spend_minor` | integer | No | Min 1 | Maximum cumulative spend across token lifetime. |
| `expires_in_days` | integer | No | Min 1; Max 365 | Token lifetime in days. If omitted, token does not expire until revoked. |

**Response**

`201 Created`

```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "name": "Claude Shopping Bot",
  "token_prefix": "pnt_ab12cd",
  "token": "pnt_agent_a1b2c3d4e5f6...",
  "scopes": [
    "addresses:read",
    "cart:read",
    "cart:write",
    "catalog:read",
    "checkout:create",
    "checkout:pay",
    "quotes:read"
  ],
  "max_spend_per_order_minor": 5000,
  "max_lifetime_spend_minor": 15000,
  "spent_so_far_minor": 0,
  "expires_at": "2026-12-06T07:00:00Z",
  "created_at": "2026-11-06T07:00:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `201` | Token issued successfully |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /agent-tokens/scopes

Lists all available agent scopes, short human-readable descriptions, categories, and implied prerequisite dependencies.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

None.

**Response**

`200 OK`

```json
[
  {
    "scope": "catalog:read",
    "name": "Catalog Read",
    "description": "Browse products, variants, pricing, specifications, and categories",
    "category": "Catalog",
    "implied_by": []
  },
  {
    "scope": "cart:write",
    "name": "Cart Write",
    "description": "Add, modify, and remove cart items, promo codes, and gift packaging",
    "category": "Cart & Wishlist",
    "implied_by": [
      "cart:read",
      "catalog:read"
    ]
  }
]
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /agent-tokens

Lists all active and revoked agent tokens for the signed-in customer.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

None.

**Response**

`200 OK`

```json
[
  {
    "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "name": "Claude Shopping Bot",
    "token_prefix": "pnt_ab12cd",
    "scopes": [
      "catalog:read",
      "cart:read",
      "cart:write"
    ],
    "max_spend_per_order_minor": 5000,
    "max_lifetime_spend_minor": 15000,
    "spent_so_far_minor": 0,
    "expires_at": "2026-12-06T07:00:00Z",
    "revoked_at": null,
    "last_used_at": "2026-11-06T07:15:00Z",
    "created_at": "2026-11-06T07:00:00Z"
  }
]
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /agent-tokens/{token_id}

Selectively updates an active agent token's label, granted scopes, or spending caps without rotating its secret.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token_id` | UUID string | Yes | - | Identifier of the agent token to update. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | string | No | Min length 1; Max length 120 | Updated label for the agent token. |
| `scopes` | array of strings | No | Valid `AgentScope` values | Updated list of requested scopes; auto-expands prerequisites. |
| `max_spend_per_order_minor` | integer | No | `>= 1` | Per-order spending limit in USD cents. |
| `max_lifetime_spend_minor` | integer | No | `>= 1` | Total lifetime spending cap in USD cents. |

```json
{
  "name": "Updated Shopping Bot",
  "scopes": [
    "catalog:read",
    "cart:write",
    "checkout:create"
  ],
  "max_spend_per_order_minor": 6000,
  "max_lifetime_spend_minor": 20000
}
```

**Response**

`200 OK`

```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "name": "Updated Shopping Bot",
  "token_prefix": "pnt_ab12cd",
  "scopes": [
    "addresses:read",
    "cart:read",
    "cart:write",
    "catalog:read",
    "checkout:create",
    "quotes:read"
  ],
  "max_spend_per_order_minor": 6000,
  "max_lifetime_spend_minor": 20000,
  "spent_so_far_minor": 0,
  "expires_at": "2026-12-06T07:00:00Z",
  "revoked_at": null,
  "last_used_at": "2026-11-06T07:15:00Z",
  "created_at": "2026-11-06T07:00:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Token updated successfully |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No active agent token with this id exists for the caller |
| `422` | Request validation failed (`validation_error` or `invalid_spend_caps`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `agent_token_not_found` | 404 | null | null | No active token found for caller |
| `invalid_spend_caps` | 422 | null | null | Per-order cap exceeds lifetime cap |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /agent-tokens/{token_id}

Instantly revokes an agent token. Subsequent calls with this token return `401 Unauthorized`.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token_id` | UUID string | Yes | - | Identifier of the agent token to revoke. |

**Response**

`204 No Content`

**Status Codes**

| Code | When |
|---|---|
| `204` | Token revoked successfully |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No agent token with this id exists for the caller |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `agent_token_not_found` | 404 | null | - | No agent token with this id exists for the caller. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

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
| `invalid_or_expired_token` | 400 | The emailed link is invalid, already used or expired. | `POST /confirm-email-change`; `POST /password/reset`; `POST /verify-email` |
| `account_gone` | 401 | The account behind the token no longer exists. Sign in again. | `GET /me`; `GET /me/email-preferences`; `PATCH /me`; `PATCH /me/email-preferences`; `PATCH /me/preferences`; `POST /me/onboarding`; `POST /me/verify-email/resend` |
| `invalid_credentials` | 401 | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. | `POST /login`; `POST /me/email`; `POST /me/password` |
| `invalid_refresh_token` | 401 | The refresh token is unknown, already used, expired or revoked. Send the admin to the login page. | `POST /refresh` |
| `address_not_found` | 404 | No address with this id exists for the caller. | `DELETE /me/addresses/{address_id}`; `PATCH /me/addresses/{address_id}` |
| `session_not_found` | 404 | No signed-in device with this id belongs to the caller (unknown, already ended, or someone else's). | `DELETE /me/sessions/{session_id}` |
| `birthday_locked` | 409 | The birthday month was set less than a year ago and cannot be changed yet. `meta.can_change_after` says when. | `PATCH /me/preferences` |
| `email_taken` | 409 | An account already uses this email (registration), or another account now uses the new address (email change). | `POST /confirm-email-change`; `POST /me/email`; `POST /register` |
| `email_unchanged` | 422 | The new address is the same as the current one. | `POST /me/email` |
| `resend_too_soon` | 429 | A message was sent a moment ago. `meta.retry_after_seconds` says how long to wait. | `POST /me/email`; `POST /me/verify-email/resend` |
| `too_many_attempts` | 429 | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. | `POST /me/email`; `POST /me/password` |

## Changelog

### 2026-10-24 BREAKING

- `first_name` and `last_name` are **required** on `POST /register` (1 to 120 characters after
  trimming). Existing accounts keep `null` names; the profile and `PATCH /me` are unchanged.
- `phone` is validated as a real number, not only by shape. Numbers that were 8 to 15 digits but
  do not exist in any country's plan (for example `+12345678`) now fail with `invalid_phone` on
  `POST /register`, `PATCH /me` and the address routes.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22 (email choices)

- `GET` and `PATCH /me/email-preferences` carry `reviews` and `wishlist_alerts`, both on by default (notify.md).

### 2026-10-20 (birthday month)

- New: `birthday_month` on `PATCH /me/preferences`; the profile gains `birthday_month`,
  `birthday_can_change_after` and `birthday_notice`. `409 birthday_locked`.

### 2026-10-17 (email controls)

- New: `GET` and `PATCH /me/email-preferences`. Shipped and delivered emails can now be switched off.

### 2026-10-17 (devices)

- New: `GET /me/sessions`, `DELETE /me/sessions/{id}`, `DELETE /me/sessions` (signed-in device list).

### 2026-10-17 (account controls) BREAKING

- `PATCH /me` no longer takes `email` or `preferred_currency` (it rejects them): use `POST /me/email`
  (needs the password, confirmed through the new address) and `PATCH /me/preferences`.
- Profile adds `marketing_emails`. Register takes `marketing_emails` (default false).
- New: `POST /me/export`, `POST /me/deletion` (account.md), wrong-password lockout (`429 too_many_attempts`
  on re-confirmation routes).

### 2026-10-17 BREAKING

- Sign-in responses add `refresh_token` and `expires_in`; the access token now lives 15 minutes
  (was 60), so clients must refresh. Customer tokens are tied to a session: logout, a password
  change and a password reset end it immediately (`401 session_ended`).
- New: `POST /refresh`, `/logout`, `/logout-all`, `/verify-email`, `/me/verify-email/resend`,
  `/password/forgot`, `/password/reset`.
- Registration sends a welcome email with the confirmation link. `email_verified` on the profile and
  in `onboarding`; `onboarding.complete` now also needs a confirmed email. Checkout needs a
  confirmed email (`409 email_not_verified`).
- Changing the password signs out the other devices and emails a notice. Changing the email clears
  confirmation and emails both addresses.

### 2026-10-16 BREAKING

- `phone` is **required** on `POST /register` (international format). `phone` is stored encrypted.
- `country` is validated against the registry (`GET /meta/countries`), not just two letters;
  lowercase is accepted. `postal_code` and `province` are validated per country.
- New: `preferred_currency`, `onboarding` on the profile, `POST /me/onboarding`.
- `customer` in auth responses and `GET /me` is the profile (adds `onboarding`).
- Emails are case-insensitive.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Register, login, refresh, email confirmation and password reset are public behind the 10/min
auth ceiling. Everything else needs a customer token; address reads are owner-scoped
(cross-owner → 404).

### Signing in: access and refresh tokens

`token` is a short-lived access token (`expires_in` seconds, 15 minutes by default). Send it as
`Authorization: Bearer <token>`. `refresh_token` lasts 30 days from its last use. What to do:

1. Keep both. On any `401` with `error.code` `token_expired`, call `POST /customers/refresh` once with the
   refresh token, **replace both stored tokens with the response** (every refresh returns a new refresh token,
   and the old one stops working), then retry the request. Do the same proactively shortly before
   `expires_in` runs out so a customer on the 3DS page never gets bounced.
2. Serialize refreshes: if several requests hit `token_expired` together, send one refresh and let the
   others wait for its result. Two refreshes with the same token at once make one of them fail with
   `401 invalid_refresh_token`; if that happens just re-read the stored tokens and retry. A refresh
   token used again **later** after it was replaced is treated as stolen and ends the session.
3. `401 session_ended` means the session was ended (logout, password change or reset, a stolen token
   detected). Do not refresh; send the customer to sign in.
4. `401 invalid_refresh_token` means the same: sign in again.
5. `POST /logout` ends the session at once (the access token stops working immediately, not
   when it expires). Clear both tokens locally after calling it.

### Signed-in devices

Every sign-in (sign-up, login) is one session, and `GET /me/sessions` lists the live ones as a
device list: `device` is a short label such as "Chrome on Windows" or "Safari on iPhone" (the raw
User-Agent is never stored), `ip_address` is where it last signed in or refreshed from,
`last_used_at` moves forward each time the device refreshes (so it is accurate to about
`expires_in`, not to the second), and `current` marks the device making the request. Show a "Sign out"
button per row (`DELETE /me/sessions/{id}`; the device's tokens stop working immediately) and a
"Sign out of all other devices" button (`DELETE /me/sessions`). Revoking the `current` row is a logout.
Sessions that are logged out, revoked or idle past 30 days drop off the list. A customer who sees a
device they do not recognise should also be offered a password change, which signs out all others.

### Wrong passwords and lockout

Five wrong passwords within 15 minutes pause the account for 15 minutes and email its owner. While
paused, **sign-in answers the same `401 invalid_credentials` even for the right password** (so it never
reveals which accounts exist); the owner's email says what happened, and a password reset lifts the
pause at once. Everywhere the password is asked again while signed in (change password, change email,
export, delete) a paused account answers `429 too_many_attempts` with `meta.retry_after_seconds`.
Signing in with an unknown email takes as long as with a wrong password.

### Changing the password and the email

Both ask for the current password. The password change signs out every other device, emails a notice,
and keeps this device signed in. The email does **not** change when asked: `POST /me/email` sends a link
to the new address (valid 24 hours, one per minute) and warns the old address. Build a page at
`{FRONTEND_BASE_URL}/confirm-email-change?token=...` that calls `POST /confirm-email-change`; on
success the email is the new one and is confirmed. The old address is told it changed. `GET /me`
keeps showing the old email until then, so show "check new@x to confirm" yourself using the
`pending_email` from the 202.

### Preferences

`preferred_currency` is the currency used when a request names none. `marketing_emails` is the opt-in
for promotional email: off unless the customer turns it on (at sign-up with `marketing_emails: true` in
the register body, or `PATCH /me/preferences`), and the time of consent is kept. Order, shipping,
receipt and account-security emails are not promotional. Receipts, refunds and account-security emails are
always sent; shipping updates (`order_updates`) are on until the customer switches them off with
`PATCH /me/email-preferences` or an unsubscribe link (notify.md).

#### Birthday month

`birthday_month` (1 to 12) is collected on the account profile and used for **one thing**: a reward in
that month. Show `birthday_notice` next to the field (the profile returns the wording). Only the month
is stored, never a day or a year.

- `PATCH /me/preferences {"birthday_month": 7}` sets it; `null` clears it; leaving it out changes
  nothing. Setting the same month again is a no-op.
- It can be **changed once a year**. A change inside the year is `409 birthday_locked` with
  `meta.can_change_after`. The profile's `birthday_can_change_after` says when it next can change
  (`null`: now). Clearing is always allowed, but it does not reset the clock, so clearing and setting
  again does not get around the limit.
- Deleting the account clears it. The data export includes it.

### Email confirmation and the welcome email

Registering sends **one** email that both welcomes the customer and carries the confirmation link
(valid 24 hours). `GET /me` has `email_verified`, and `onboarding` has `{has_address, email_verified,
complete}`. **Checkout answers `409 email_not_verified` until the address is confirmed**, so show a
"confirm your email" banner with a resend button (`POST /me/verify-email/resend`, at most one a
minute) when `email_verified` is false. Browsing, carts and quotes need no confirmation.

The link points at your storefront: `{FRONTEND_BASE_URL}/verify-email?token=...`. Build that page: read
`token` from the URL, call `POST /customers/verify-email`, then show success or "link expired,
send a new one". The link is single-use, and stops working if the email address is changed or a new
link is requested. The email changes only through `POST /me/email` and the link it sends to the new
address (see "Changing the password and the email"). Opening that link sets the new email and marks it
confirmed, so `email_verified` is true again with no second step. The old address gets a heads-up when
the change is requested and again when it completes.

### Forgotten password

`POST /customers/password/forgot` with the email always answers `204` (so it cannot be used to find out
who has an account). If the address has an account it gets a reset email, valid 60 minutes and
single-use, linking to `{FRONTEND_BASE_URL}/reset-password?token=...`. That page calls
`POST /customers/password/reset` with `{token, new_password}`. A successful reset signs out every device,
confirms the email address, emails a "password changed" notice, and does **not** sign the customer
in: send them to the login page. Asking again within a minute of the last request sends nothing.

### Email

Emails are case-insensitive: stored and compared lowercase. `Jane@x.com` and `jane@x.com` are the
same account.

### Phone

Required at registration, in international format: a leading `+`, the country code, then the
number (at most 15 digits in all). It must be a number the country's numbering plan actually has
(checked with libphonenumber), so right-length guesses such as `+1 123 456 7890` or
`+999 1234 5678` are refused with `invalid_phone`. Spaces, dashes, dots and brackets are accepted
and removed: `+1 (415) 555-0100` is stored `+14155550100`. Letters and extensions are refused. It is
stored encrypted, saved once, and used as the default phone of every address and order, so the
customer is not asked again. It cannot be removed, only replaced.

### Preferred currency

`preferred_currency` (`USD`, `EUR`, `GBP`, `NGN`; default `USD`) is the currency carts, quotes and
checkout use when the request does not name one.

### Onboarding

`GET /me` returns `onboarding: {has_address, complete}` (the phone comes with registration). Send new customers
through a setup step until `complete`, then use `POST /me/onboarding` to save the first address. Checkout also accepts a different address inline, so the setup address is only the default.

### Addresses and validation errors

`AddressCreate`: `first_name`, `last_name`, `line1`, `line2?`, `city`, `country`, `province?`,
`postal_code`, `phone?`, `label?`, `is_default?`. `country` is a 2-letter code (case-insensitive,
stored uppercase) and must be one the shop ships to: **get the list, with each country's postal-code
and state rules, from `GET /meta/countries`** and build the form from it.

A 422 uses the standard envelope; key the UI on `error.meta.errors[]` (`{field, type, message}`):

| `type` | Field | Meaning |
|---|---|---|
| `unsupported_country` | `country` | Not a country we ship to |
| `invalid_postal_code` | `postal_code` | Wrong format for the country (or missing where required) |
| `province_required` | `province` | The country needs a state/province (US, CA, AU) |
| `invalid_province` | `province` | Not a valid state/province code for the country |
| `invalid_phone` | `phone` | Not a valid international number (no `+` and country code, letters, an extension, or a length or leading digits the country does not use) |
| `unsupported_currency` | `preferred_currency` | |

Editing an address re-checks it as a whole: changing only the country can fail on the stored postal
code (`error.code` is then the type above and `error.field` the field to fix).
