# Admin Accounts API

## Overview

The Admin Accounts domain handles who may use the admin console: invite-only accounts, sign-in with a password and an authenticator code, short-lived sessions, and the owner-managed team with its audit log. The admin console uses it for sign-in, device and backup-code management, accepting invitations, and the team screens. Roles are `owner` (everything, plus the team and the audit log) and `admin` (everything else); every administrative action is attributed to a person and recorded in an append-only log.

## Base URL

```
/api/v1/admin
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

16 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`); 8 of them are limited to the owner role. Admin requests can also be refused by the network allowlist. 6 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /auth/login

Password plus the current authenticator code (or an unused backup code), in one call.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |
| `password` | string | Yes | Min length 1; Max length 128 | The admin's password. |
| `code` | string | Yes | Min length 6; Max length 16 | Authenticator code, or one of your single-use backup codes |

**Example**

```json
{
  "email": "customer@example.com",
  "password": "correct horse battery staple",
  "code": "123456"
}
```

**Response**

`200` `application/json`

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiJ9...",
  "expires_in": 900,
  "admin": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "email": "customer@example.com",
    "name": "Ada Lovelace",
    "role": "owner",
    "status": "active",
    "last_login_at": "2026-10-20T12:00:00Z",
    "created_at": "2026-10-20T12:00:00Z"
  },
  "backup_codes": [
    "k3m9x-p2q7r",
    "a8d4f-z6t1w"
  ],
  "backup_codes_remaining": 10
}
```

| Field | Type | Notes |
|---|---|---|
| `token` | string | Access token (JWT). Send as `Authorization: Bearer <token>`. Lasts 15 minutes. |
| `refresh_token` | string | Opaque refresh token for `POST /auth/refresh`. Single use; a session ends after 12 idle hours. |
| `expires_in` | integer | Seconds until `token` expires. |
| `admin` | object | The signed-in admin's profile. |
| `admin.id` | UUID string | Stable identifier. |
| `admin.email` | string | Email address. |
| `admin.name` | string | Display name chosen when the invitation was accepted. |
| `admin.role` | string | `owner` or `admin`. |
| `admin.status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `admin.last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `admin.created_at` | ISO 8601 UTC string | UTC timestamp. |
| `backup_codes` | array of string | Ten single-use backup codes, shown once, only on the sign-in that switches the account on. Later sign-ins return an empty list. |
| `backup_codes_remaining` | integer | How many unused backup codes are left. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose |
| `403` | The request came from an address outside the admin network allowlist |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. |
| `network_not_allowed` | 403 | null | - | The request came from an address outside the admin network allowlist. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

`code` is the 6-digit authenticator code, or one of the backup codes (`xxxxx-xxxxx`, case and dashes optional). A code works once. Five wrong answers (password or code) inside 15 minutes lock the account for 15 minutes; an owner (or the first-admin script) can unlock it, and a password reset clears it. A sign-in from a device and network not seen before emails "new sign-in" (the very first sign-in does not). Access tokens last 15 minutes and a session 12 idle hours: handle `401 token_expired` by refreshing and `401 session_ended` by sending the admin to the login page.

### POST /auth/refresh

Trades a refresh token for a new access token and a new refresh token; the old refresh token stops working.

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
  "refresh_token": "eyJhbGciOiJIUzI1NiJ9..."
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
| `token` | string | New access token. Lasts 15 minutes. |
| `refresh_token` | string | New refresh token; the one just used is dead. |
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

### GET /auth/me

Returns the signed-in admin's own profile.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "owner",
  "status": "active",
  "last_login_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`. |
| `status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /auth/logout

Ends the current session; its tokens stop working at once.

**Access:** Admin Bearer token (any role)  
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
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /auth/logout-all

Ends every session of the signed-in admin, on all devices.

**Access:** Admin Bearer token (any role)  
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
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /auth/accept-invite

Spend an invitation: choose a name and password.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the invitation link (valid 72 hours, once). |
| `name` | string | Yes | Min length 1; Max length 120 | Display name for the new admin. |
| `password` | string | Yes | Min length 14; Max length 128 | New password, at least 14 characters. |

**Example**

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "name": "Ada Lovelace",
  "password": "correct horse battery staple"
}
```

**Response**

`201` `application/json`

```json
{
  "email": "customer@example.com",
  "totp_secret": "JBSWY3DPEHPK3PXP",
  "otpauth_uri": "otpauth://totp/Paintacles:ada@example.com?secret=JBSWY3DPEHPK3PXP&issuer=Paintacles"
}
```

| Field | Type | Notes |
|---|---|---|
| `email` | string | Email address. |
| `totp_secret` | string | Authenticator secret, shown once. Show it as text next to the QR code. |
| `otpauth_uri` | string | `otpauth://` URI, shown once. Render it as a QR code. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `400` | The emailed link is invalid, already used or expired |
| `409` | That email already has an admin account |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_or_expired_token` | 400 | null | - | The emailed link is invalid, already used or expired. |
| `admin_exists` | 409 | null | - | That email already has an admin account. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The invitation email links to `{ADMIN_BASE_URL}/accept-invite?token=...` (valid 72 hours, once); build that page. Render `otpauth_uri` as a QR code and also show `totp_secret` as text, because both are shown once. The account stays `pending_mfa` until the admin signs in with a valid code from that secret.

### POST /auth/mfa-setup

After an owner reset the authenticator: the emailed link plus the password give a new secret (shown once).

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the authenticator-reset link. |
| `password` | string | Yes | Min length 1; Max length 128 | The admin's current password. |

**Example**

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
  "password": "correct horse battery staple"
}
```

**Response**

`200` `application/json`

```json
{
  "email": "customer@example.com",
  "totp_secret": "JBSWY3DPEHPK3PXP",
  "otpauth_uri": "otpauth://totp/Paintacles:ada@example.com?secret=JBSWY3DPEHPK3PXP&issuer=Paintacles"
}
```

| Field | Type | Notes |
|---|---|---|
| `email` | string | Email address. |
| `totp_secret` | string | Authenticator secret, shown once. Show it as text next to the QR code. |
| `otpauth_uri` | string | `otpauth://` URI, shown once. Render it as a QR code. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `400` | The emailed link is invalid, already used or expired |
| `401` | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_or_expired_token` | 400 | null | - | The emailed link is invalid, already used or expired. |
| `invalid_credentials` | 401 | null | - | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Used when an owner reset the admin's authenticator: the emailed link goes to `{ADMIN_BASE_URL}/mfa-setup?token=...`, which asks for the password and calls this route for a new secret.

### POST /auth/password/forgot

Always 204, whether or not the address is an admin.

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

Always answers `204`, whether or not the email has an account, so it cannot be used to find out. Recovery links go to `{ADMIN_BASE_URL}/reset-password?token=...`.

### POST /auth/password/reset

Sets a new password from the emailed recovery link; every session of that admin ends.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | Min length 20; Max length 200 | The `token` query parameter of the recovery link. |
| `new_password` | string | Yes | Min length 14; Max length 128 | New password, at least 14 characters. |

**Example**

```json
{
  "token": "eyJhbGciOiJIUzI1NiJ9...",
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

### POST /auth/password

Change your own password; your other sessions end, this one stays.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `current_password` | string | Yes | Min length 1; Max length 128 | The current password. |
| `new_password` | string | Yes | Min length 14; Max length 128 | New password, at least 14 characters. |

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
| `403` | Token is not an admin token, or the admin lacks the role or network access |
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

### POST /auth/backup-codes

A new set of single-use recovery codes (the old ones stop working).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `password` | string | Yes | Min length 1; Max length 128 | The admin's password. |
| `code` | string | Yes | Min length 6; Max length 7 | Current authenticator code |

**Example**

```json
{
  "password": "correct horse battery staple",
  "code": "SPRING1"
}
```

**Response**

`200` `application/json`

```json
{
  "backup_codes": [
    "k3m9x-p2q7r",
    "a8d4f-z6t1w"
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `backup_codes` | array of string | Ten new single-use codes in the form `xxxxx-xxxxx`, shown once. All older codes stop working. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /auth/sessions

Where you are signed in, most recently used first.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "device": "Chrome on macOS",
    "ip_address": "1 Market Street",
    "created_at": "2026-10-20T12:00:00Z",
    "last_used_at": "2026-10-20T12:00:00Z",
    "current": false
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].id` | UUID string | Stable identifier. |
| `[].device` | string \| null | Device label from the browser, or null. |
| `[].ip_address` | string \| null | Network address the session was last seen from, or null. |
| `[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `[].last_used_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `[].current` | boolean | True for the session making this request. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /auth/sessions/{session_id}

Sign one device out at once.

**Access:** Admin Bearer token (any role)  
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
| `403` | Token is not an admin token, or the admin lacks the role or network access |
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

### GET /team

Lists the console's admins and its pending invitations; every admin can read it.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "admins": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "email": "customer@example.com",
      "name": "Ada Lovelace",
      "role": "owner",
      "status": "active",
      "last_login_at": "2026-10-20T12:00:00Z",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "invites": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "email": "customer@example.com",
      "role": "admin",
      "expires_at": "2026-10-20T12:00:00Z",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `admins` | array of object | Every admin account (the profile shape of `GET /auth/me`). |
| `admins[].id` | UUID string | Stable identifier. |
| `admins[].email` | string | Email address. |
| `admins[].name` | string | Display name chosen when the invitation was accepted. |
| `admins[].role` | string | `owner` or `admin`. |
| `admins[].status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `admins[].last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `admins[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `invites` | array of object | Pending invitations. |
| `invites[].id` | UUID string | Stable identifier. |
| `invites[].email` | string | Email address. |
| `invites[].role` | string \| null | Role the invitee will get: `owner` or `admin`. |
| `invites[].expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `invites[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/invites

Invite someone by email.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |
| `role` | enum string | No | One of: `owner`, `admin`; Default `"admin"` | Role to grant. Defaults to `admin`. |

**Example**

```json
{
  "reason": "New support hire starting Monday",
  "confirmed": true,
  "email": "customer@example.com",
  "role": "admin"
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "role": "admin",
  "expires_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `role` | string \| null | Role the invitee will get: `owner` or `admin`. |
| `expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access; Only an admin with the owner role may do this |
| `409` | That email already has an admin account |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `owner_required` | 403 | null | - | Only an admin with the owner role may do this. |
| `admin_exists` | 409 | `email` | - | That email already has an admin account. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/invites/{invite_id}/revoke

Owner: cancels a pending invitation so its link no longer works.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `invite_id` | UUID string | Yes | - | Identifier of the invite. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No such pending invitation |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invite_not_found` | 404 | null | - | No such pending invitation. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/admins/{admin_id}/role

Owner: changes another admin's role between `admin` and `owner`.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `admin_id` | UUID string | Yes | - | Identifier of the admin. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `role` | enum string | Yes | One of: `owner`, `admin` | The new role. |

**Example**

```json
{
  "reason": "Promoting to run payroll approvals",
  "confirmed": true,
  "role": "owner"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "owner",
  "status": "active",
  "last_login_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`. |
| `status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | An owner cannot change their own role or disable themselves; The change would leave the console without an active owner |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `last_owner` | 409 | null | - | The change would leave the console without an active owner. |
| `self_change` | 409 | null | - | An owner cannot change their own role or disable themselves. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/admins/{admin_id}/disable

Stops sign-in and ends their sessions immediately.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `admin_id` | UUID string | Yes | - | Identifier of the admin. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "owner",
  "status": "active",
  "last_login_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`. |
| `status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | An owner cannot change their own role or disable themselves; The change would leave the console without an active owner |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `last_owner` | 409 | null | - | The change would leave the console without an active owner. |
| `self_change` | 409 | null | - | An owner cannot change their own role or disable themselves. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/admins/{admin_id}/enable

Owner: re-enables a disabled admin so they can sign in again.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `admin_id` | UUID string | Yes | - | Identifier of the admin. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "owner",
  "status": "active",
  "last_login_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`. |
| `status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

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

### POST /team/admins/{admin_id}/reset-mfa

Invalidate their authenticator and sign them out; they get an email link to set up a new one.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `admin_id` | UUID string | Yes | - | Identifier of the admin. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "owner",
  "status": "active",
  "last_login_at": "2026-10-20T12:00:00Z",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`. |
| `status` | string | `pending_mfa` (invited, authenticator not confirmed yet), `active` or `disabled`. |
| `last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The admin is disabled; enable them first |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `admin_disabled` | 409 | null | - | The admin is disabled; enable them first. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /team/admins/{admin_id}/sign-out

Owner: ends every session of another admin.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `admin_id` | UUID string | Yes | - | Identifier of the admin. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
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

### GET /team/audit-log

Owner: pages through the append-only audit log, newest first, optionally filtered by action or admin.

**Access:** Admin Bearer token with the owner role  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `action` | string \| null | No | - | Only entries with this action name, for example `image_renditions_rebuilt`. |
| `admin_id` | UUID string \| null | No | - | Identifier of the admin. |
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
      "admin_id": "550e8400-e29b-41d4-a716-446655440000",
      "admin_email": "customer@example.com",
      "action": "request",
      "target_type": "route",
      "target_id": "550e8400-e29b-41d4-a716-446655440000",
      "meta": {
        "method": "POST",
        "route": "/api/v1/admin/team/admins/{admin_id}/disable",
        "params": {
          "admin_id": "550e8400-e29b-41d4-a716-446655440000"
        }
      },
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
| `items[].admin_id` | UUID string \| null | Identifier of the admin. |
| `items[].admin_email` | string | Who acted. |
| `items[].action` | string | What happened, e.g. `request` or `invite_created`. |
| `items[].target_type` | string \| null | Kind of thing acted on, e.g. `route` or `admin`; null for none. |
| `items[].target_id` | string \| null | Identifier of the target. |
| `items[].meta` | object | Extra detail. For `request` rows it is `{method, route, params}` (the route as a template; never the request body). |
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
| `network_not_allowed` | 403 | The admin request came from outside the allowed network (`ADMIN_ALLOWED_IPS`). |
| `owner_required` | 403 | The route is limited to admins with the owner role. |
| `validation_error` | 422 | A path, query or body value failed validation. `field` is the first failing field; `meta.errors` lists every failure as `{field, type, message}`. The submitted value is never echoed back. |
| `payload_too_large` | 413 | The request body is over the size limit for the route. |
| `rate_limited` | 429 | Too many requests. Wait for the number of seconds in the `Retry-After` header, then retry. `meta.limit` names the limit hit. |

An unexpected server failure returns `500`. Its body is not guaranteed to use the envelope, so do not parse it and do not retry automatically; report the `X-Request-ID`.

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `invalid_or_expired_token` | 400 | The emailed link is invalid, already used or expired. | `POST /auth/accept-invite`; `POST /auth/mfa-setup`; `POST /auth/password/reset` |
| `invalid_credentials` | 401 | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. | `POST /auth/backup-codes`; `POST /auth/login`; `POST /auth/mfa-setup`; `POST /auth/password` |
| `invalid_refresh_token` | 401 | The refresh token is unknown, already used, expired or revoked. Send the admin to the login page. | `POST /auth/refresh` |
| `network_not_allowed` | 403 | The request came from an address outside the admin network allowlist. | `POST /auth/login` |
| `owner_required` | 403 | Only an admin with the owner role may do this. | `POST /team/invites` |
| `invite_not_found` | 404 | No such pending invitation. | `POST /team/invites/{invite_id}/revoke` |
| `session_not_found` | 404 | No signed-in device with this id belongs to the caller (unknown, already ended, or someone else's). | `DELETE /auth/sessions/{session_id}` |
| `admin_disabled` | 409 | The admin is disabled; enable them first. | `POST /team/admins/{admin_id}/reset-mfa` |
| `admin_exists` | 409 | That email already has an admin account. | `POST /auth/accept-invite`; `POST /team/invites` |
| `last_owner` | 409 | The change would leave the console without an active owner. | `POST /team/admins/{admin_id}/disable`; `POST /team/admins/{admin_id}/role` |
| `self_change` | 409 | An owner cannot change their own role or disable themselves. | `POST /team/admins/{admin_id}/disable`; `POST /team/admins/{admin_id}/role` |
| `unconfirmed` | 422 | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. | `POST /team/invites`; `POST /team/invites/{invite_id}/revoke` |
| `too_many_attempts` | 429 | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. | `POST /auth/backup-codes`; `POST /auth/mfa-setup`; `POST /auth/password` |

## Changelog

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-19

- New: backup codes, `GET/DELETE /auth/sessions`, new-device and backup-code emails, audit rows for every
  successful admin write, optional `ADMIN_ALLOWED_IPS`.
- `AdminLogin.code` now also accepts a backup code (up to 16 characters). The login response gains
  `backup_codes` and `backup_codes_remaining`.

### 2026-10-18

- New: invite-only admin accounts with authenticator codes, sessions, a team API and an audit log.
- **BREAKING:** admin tokens are no longer minted by hand. An admin route now answers `401 session_ended`
  to any token that does not belong to a live admin session (anything not obtained from `/admin/auth/login`).

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Admins exist **by invitation only** (the very first one is created with a script, see the end).
They sign in with a password **and** an authenticator-app code, hold short-lived sessions, and every
administrative action is attributed to a person and recorded in an append-only audit log. Roles:
`owner` (everything, plus the team and the audit log) and `admin` (everything else).

### Sign-in

`code` is the 6-digit code from the authenticator app, or one of your **backup codes**
(`xxxxx-xxxxx`, case and dashes optional). A code works **once** (the app shows a new one
every 30 seconds). Unknown email, wrong password, wrong code, a disabled account and a locked one all
answer `401 invalid_credentials`. Five wrong answers (password or code) inside 15 minutes lock the
account for 15 minutes; an owner (or the script, below) can unlock it, and a password reset clears it.

Access tokens last 15 minutes, a session 12 idle hours; handle `401 token_expired` by refreshing and
`401 session_ended` by sending the admin to the login page, exactly like customers (customers.md). Every
admin route checks the session on each request, so disabling an admin, signing them out or changing
their password ends their access at once.

### Backup codes, devices and alerts

- The sign-in that switches the account on returns 10 single-use `backup_codes` (stored only as hashes,
  shown once; later sign-ins return `[]` and `backup_codes_remaining`). A backup code signs in without the
  app, counts toward the same lockout when wrong, and emails the admin "a backup code was used".
  Regenerate with `POST /auth/backup-codes`. Resetting the authenticator deletes the codes.
- `GET /auth/sessions` lists where the admin is signed in; `DELETE /auth/sessions/{id}` signs a device out.
- A sign-in from a device and network (/24 IPv4, /48 IPv6) not seen before emails "new sign-in". The very
  first sign-in does not.
- **Every successful state-changing request** (anything but GET/HEAD/OPTIONS) from an admin adds an audit
  row `action: "request"`, `target_type: "route"`, `meta: {method, route, params}` (route as a template such
  as `/api/v1/admin/team/admins/{admin_id}/disable`; never the request body). Services still add their own,
  more specific rows (`invite_created`, ...), so one action can leave two rows.
- `ADMIN_ALLOWED_IPS` (comma-separated IPs or CIDRs, unset = open) restricts every admin route, including
  sign-in and password recovery, to those networks: `403 network_not_allowed`. The caller address follows
  `TRUSTED_PROXY_HEADER` / `TRUSTED_PROXY_HOPS` as for rate limits; a bad entry stops the app starting.

### Accepting an invitation

The invitation email links to `{ADMIN_BASE_URL}/accept-invite?token=...` (valid 72 hours, once; build that
page). The admin chooses a name and a password (14+ characters), and the response shows the authenticator
secret and an `otpauth://` URI **once**: render the URI as a QR code and also show the secret as text.
The account stays `pending_mfa` until the admin signs in with a valid code from that secret, which switches
it on. If an owner resets someone's authenticator the email link goes to `{ADMIN_BASE_URL}/mfa-setup?token=...`;
that page asks for the password and calls `POST /auth/mfa-setup` for a new secret. Password recovery uses
`{ADMIN_BASE_URL}/reset-password?token=...`.

### The team (owners change it; every admin can read it)

Rules that keep the console reachable: you cannot disable or change the role of **yourself**, and the
last active owner can never be disabled or demoted. Reasons are required (10+ characters) and stored in the
audit log with the action. The audit log has no edit or delete path. It records invitations, sign-ins, role
and status changes, authenticator and password resets, customer support actions and order cancellations
made from the console (other admin writes keep their own ledgers: order events, refund decisions, catalog
history).

### Creating the first owner

There is no signup and no invitation without an existing admin, so whoever holds the database runs:

```
.venv/bin/python scripts/create_first_admin.py
```

In a terminal it asks for the email, the name and a password (14+ characters; or set
`ADMIN_BOOTSTRAP_PASSWORD` for provisioning and unset it afterwards), then prints the authenticator secret
**once**. `--email` and `--name` answer their questions up front; without a terminal and without both flags it
exits with an error instead of waiting for input. It refuses to run when any admin exists. Recovery
for the same person: `--reset-mfa EMAIL` prints a new secret (signs them out), `--unlock EMAIL` lifts a
lockout. Everyone else is invited from the console.
