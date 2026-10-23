# Admin Accounts API

## Overview

The Admin Accounts domain handles who may use the admin console: invite-only accounts, sign-in with a password (plus an authenticator code for admins who switch the authenticator on), short-lived sessions, and the owner-managed team with its audit log. The admin console uses it for sign-in, the opt-in authenticator, device and backup-code management, accepting invitations, and the team screens. Roles are `owner` (everything, plus the team and the audit log) and `admin` (everything else); every administrative action is attributed to a person and recorded in an append-only log.

## Base URL

```
/api/v1/admin
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

19 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`); 8 of them are limited to the owner role. Admin requests can also be refused by the network allowlist. 5 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /auth/login

Password, plus the current authenticator code (or an unused backup code) when the authenticator is on, in one call.

**Access:** Public (no token)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string | Yes | Min length 3; Max length 320; Pattern `^[^\s@]+@[^\s@]+\.[^\s@]+$` | Email address. |
| `password` | string | Yes | Min length 1; Max length 128 | The admin's password. |
| `code` | string \| null | No | Min length 6; Max length 16 | Only for an admin with the authenticator on: the current authenticator code, or one of their single-use backup codes. Ignored when the authenticator is off. |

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
    "mfa_enabled": false,
    "last_login_at": "2026-10-20T12:00:00Z",
    "created_at": "2026-10-20T12:00:00Z"
  },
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
| `admin.status` | string | `active` or `disabled`. |
| `admin.mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
| `admin.last_login_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `admin.created_at` | ISO 8601 UTC string | UTC timestamp. |
| `backup_codes_remaining` | integer | How many unused backup codes are left (always 0 while the authenticator is off). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose (`invalid_credentials`); or the password was right and the authenticator is on but no code was sent (`mfa_required`) |
| `403` | The request came from an address outside the admin network allowlist |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_credentials` | 401 | null | - | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. |
| `mfa_required` | 401 | null | - | The password was right and the authenticator is on, but no `code` was sent. Ask for the code (or a backup code) and send the same email and password with it. Not counted as a failed attempt. |
| `network_not_allowed` | 403 | null | - | The request came from an address outside the admin network allowlist. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Sign-in is two steps for an admin with the authenticator on (`mfa_enabled`): send email and password; a right password answers `401 mfa_required`; then send email, password and `code`: the 6-digit authenticator code, or one of the backup codes (`xxxxx-xxxxx`, case and dashes optional). A wrong code answers `401 invalid_credentials`. `mfa_required` only ever follows a right password on an unlocked account, so it reveals nothing to someone who does not know the password. A code works once. With the authenticator off the password alone signs in, and a code sent anyway is ignored. Five wrong answers (password or code) inside 15 minutes lock the account for 15 minutes; an owner (or the first-admin script) can unlock it, and a password reset clears it. A sign-in from a device and network not seen before emails "new sign-in" (the very first sign-in does not). Access tokens last 15 minutes and a session 12 idle hours: handle `401 token_expired` by refreshing and `401 session_ended` by sending the admin to the login page.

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
  "mfa_enabled": false,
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
| `status` | string | `active` or `disabled`. |
| `mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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

Spend an invitation: choose a name and password, then sign in with them. The authenticator is optional and switched on later from the profile.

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
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "name": "Ada Lovelace",
  "role": "admin",
  "status": "active",
  "mfa_enabled": false,
  "last_login_at": null,
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `name` | string | Display name chosen when the invitation was accepted. |
| `role` | string | `owner` or `admin`, from the invitation. |
| `status` | string | Always `active` for a new account. |
| `mfa_enabled` | boolean | Always `false` for a new account. |
| `last_login_at` | ISO 8601 UTC string \| null | `null` until the first sign-in. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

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

The invitation email links to `{ADMIN_BASE_URL}/accept-invite?token=...` (valid 72 hours, once); build that page. The account is active at once: send the admin to the login page to sign in with the email and the new password.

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

A new set of single-use recovery codes (the old ones stop working). Only while the authenticator is on.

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
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); wrong password or code (`invalid_credentials`) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The authenticator is off, so there are no backup codes (`mfa_not_enabled`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded or too many wrong answers (`rate_limited`, `too_many_attempts`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `mfa_not_enabled` | 409 | null | - | The authenticator is off: there are no backup codes. Checked before the password, so it never counts toward the lockout. |
| `invalid_credentials` | 401 | null | - | Wrong password or code. Counts toward the sign-in lockout. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong answers in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /auth/mfa/enrol

Start switching the authenticator on: returns a new secret to add to an authenticator app. Nothing changes at sign-in until `POST /auth/mfa/confirm` proves a code from it.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `password` | string | Yes | Min length 1; Max length 128 | The admin's password. |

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
  "email": "customer@example.com",
  "totp_secret": "JBSWY3DPEHPK3PXP",
  "otpauth_uri": "otpauth://totp/Paintacles%20Admin:customer%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Paintacles%20Admin&algorithm=SHA1&digits=6&period=30"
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
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); wrong password or code (`invalid_credentials`) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The authenticator is already on (`mfa_already_enabled`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded or too many wrong answers (`rate_limited`, `too_many_attempts`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `mfa_already_enabled` | 409 | null | - | The authenticator is already on. Switch it off first to move to a new app. |
| `invalid_credentials` | 401 | null | - | Wrong password or code. Counts toward the sign-in lockout. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong answers in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Calling it again before confirming replaces the pending secret, so an admin who lost the QR code just starts over. A pending secret is never asked for at sign-in.

### POST /auth/mfa/confirm

Prove a code from the new authenticator. The authenticator is on from this moment: sign-in asks for a code as well as the password. Returns the backup codes.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `code` | string | Yes | Min length 6; Max length 7 | The current 6-digit code from the app set up with `POST /auth/mfa/enrol`. |

**Example**

```json
{
  "code": "123456"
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
| `backup_codes` | array of string | Ten single-use codes in the form `xxxxx-xxxxx`, shown once. Each signs in once in place of an authenticator code. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); wrong password or code (`invalid_credentials`) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The authenticator is already on (`mfa_already_enabled`), or no setup was started (`mfa_not_started`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded or too many wrong answers (`rate_limited`, `too_many_attempts`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `mfa_already_enabled` | 409 | null | - | The authenticator is already on. |
| `mfa_not_started` | 409 | null | - | No setup is pending: call `POST /auth/mfa/enrol` first. |
| `invalid_credentials` | 401 | null | - | Wrong password or code. Counts toward the sign-in lockout. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong answers in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The admin is emailed that the authenticator was switched on.

### POST /auth/mfa/disable

Switch the authenticator off. Needs the password and a second factor. Backup codes are deleted and the admin's other sessions end; this one stays.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `password` | string | Yes | Min length 1; Max length 128 | The admin's password. |
| `code` | string | Yes | Min length 6; Max length 16 | Current authenticator code, or one of the admin's single-use backup codes. |

**Example**

```json
{
  "password": "correct horse battery staple",
  "code": "123456"
}
```

**Response**

`204` No content.

**Status Codes**

| Code | When |
|---|---|
| `204` | Switched off |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes); wrong password or code (`invalid_credentials`) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The authenticator is already off (`mfa_not_enabled`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded or too many wrong answers (`rate_limited`, `too_many_attempts`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `mfa_not_enabled` | 409 | null | - | The authenticator is already off. |
| `invalid_credentials` | 401 | null | - | Wrong password or code. Counts toward the sign-in lockout. |
| `too_many_attempts` | 429 | null | `retry_after_seconds` | Too many wrong answers in a short time. `meta.retry_after_seconds` says how long the lock lasts. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The admin is emailed that the authenticator was switched off. From then on the password alone signs in.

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
      "mfa_enabled": false,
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
| `admins[].status` | string | `active` or `disabled`. |
| `admins[].mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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
  "mfa_enabled": false,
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
| `status` | string | `active` or `disabled`. |
| `mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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
  "mfa_enabled": false,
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
| `status` | string | `active` or `disabled`. |
| `mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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
  "mfa_enabled": false,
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
| `status` | string | `active` or `disabled`. |
| `mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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

Switch their authenticator off and sign them out (for an admin who lost it). Their backup codes are deleted and they are emailed; they sign in with their password and can set the authenticator up again from their profile.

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
  "mfa_enabled": false,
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
| `status` | string | `active` or `disabled`. |
| `mfa_enabled` | boolean | The authenticator is on: sign-in asks for a code as well as the password. |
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
| `invalid_or_expired_token` | 400 | The emailed link is invalid, already used or expired. | `POST /auth/accept-invite`; `POST /auth/password/reset` |
| `invalid_credentials` | 401 | Unknown email, wrong password, wrong authenticator code, a disabled account and a locked one all answer the same way, on purpose. | `POST /auth/backup-codes`; `POST /auth/login`; `POST /auth/mfa/confirm`; `POST /auth/mfa/disable`; `POST /auth/mfa/enrol`; `POST /auth/password` |
| `invalid_refresh_token` | 401 | The refresh token is unknown, already used, expired or revoked. Send the admin to the login page. | `POST /auth/refresh` |
| `mfa_required` | 401 | The password was right and the authenticator is on, but no code was sent: ask for it. | `POST /auth/login` |
| `network_not_allowed` | 403 | The request came from an address outside the admin network allowlist. | `POST /auth/login` |
| `owner_required` | 403 | Only an admin with the owner role may do this. | `POST /team/invites` |
| `invite_not_found` | 404 | No such pending invitation. | `POST /team/invites/{invite_id}/revoke` |
| `session_not_found` | 404 | No signed-in device with this id belongs to the caller (unknown, already ended, or someone else's). | `DELETE /auth/sessions/{session_id}` |
| `admin_disabled` | 409 | The admin is disabled; enable them first. | `POST /team/admins/{admin_id}/reset-mfa` |
| `admin_exists` | 409 | That email already has an admin account. | `POST /auth/accept-invite`; `POST /team/invites` |
| `last_owner` | 409 | The change would leave the console without an active owner. | `POST /team/admins/{admin_id}/disable`; `POST /team/admins/{admin_id}/role` |
| `mfa_already_enabled` | 409 | The authenticator is already on. | `POST /auth/mfa/confirm`; `POST /auth/mfa/enrol` |
| `mfa_not_enabled` | 409 | The authenticator is off. | `POST /auth/backup-codes`; `POST /auth/mfa/disable` |
| `mfa_not_started` | 409 | No authenticator setup is pending. | `POST /auth/mfa/confirm` |
| `self_change` | 409 | An owner cannot change their own role or disable themselves. | `POST /team/admins/{admin_id}/disable`; `POST /team/admins/{admin_id}/role` |
| `unconfirmed` | 422 | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. | `POST /team/invites`; `POST /team/invites/{invite_id}/revoke` |
| `too_many_attempts` | 429 | Too many wrong passwords in a short time. `meta.retry_after_seconds` says how long the lock lasts. | `POST /auth/backup-codes`; `POST /auth/mfa/confirm`; `POST /auth/mfa/disable`; `POST /auth/mfa/enrol`; `POST /auth/password` |

## Changelog

### 2026-10-22 BREAKING

**Changed**
- The authenticator is optional. A new account signs in with email and password; the admin switches the authenticator on from their profile (`POST /auth/mfa/enrol`, then `POST /auth/mfa/confirm`) and off again (`POST /auth/mfa/disable`). Only a confirmed authenticator is asked for at sign-in.
- `POST /auth/login`: `code` is optional and only read when the authenticator is on. For such an admin a right password without a code answers `401 mfa_required` (a second step, not a failed attempt). The response no longer has `backup_codes`; they come from `POST /auth/mfa/confirm`.
- `POST /auth/accept-invite` returns the new admin's profile (`201`), not an authenticator secret.
- Every admin profile gains `mfa_enabled`. The `pending_mfa` status is gone: accounts are `active` or `disabled`.
- `POST /team/admins/{admin_id}/reset-mfa` switches the admin's authenticator off (they sign in with their password) instead of emailing a re-enrolment link.
- `POST /auth/backup-codes` answers `409 mfa_not_enabled` while the authenticator is off.

**Removed**
- `POST /auth/mfa-setup` and the `{ADMIN_BASE_URL}/mfa-setup` page. Links already sent stop working.

**Frontend Migration**
- Profile: show `mfa_enabled`; offer "turn on" (password, then QR code from `otpauth_uri` plus `totp_secret` as text, then a code, then show the backup codes once) and "turn off" (password plus a code or backup code).
- Login: ask for email and password only. On `401 mfa_required`, ask for the authenticator or backup code (a dialog) and send email, password and `code` again. A wrong code is `401 invalid_credentials`.
- Accept-invite: after `201`, go to the login page; there is no secret to show.
- Delete the `/mfa-setup` page.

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
They sign in with a password, plus an authenticator-app code if they switched the authenticator on
from their profile, hold short-lived sessions, and every
administrative action is attributed to a person and recorded in an append-only audit log. Roles:
`owner` (everything, plus the team and the audit log) and `admin` (everything else).

### Sign-in

The authenticator is **optional**. With it off, the password alone signs in. With it on (`mfa_enabled`),
sign-in is two steps: a right password answers `401 mfa_required`, and the same request again with `code`
signs in. `code` is the 6-digit code from the authenticator app, or one of your **backup codes**
(`xxxxx-xxxxx`, case and dashes optional). A code works **once** (the app shows a new one
every 30 seconds). Unknown email, wrong password, wrong code, a disabled account and a locked one all
answer `401 invalid_credentials`; `mfa_required` only follows a right password on an unlocked account
and does not count as a failed attempt. Five wrong answers (password or code) inside 15 minutes lock the
account for 15 minutes; an owner (or the script, below) can unlock it, and a password reset clears it.

Access tokens last 15 minutes, a session 12 idle hours; handle `401 token_expired` by refreshing and
`401 session_ended` by sending the admin to the login page, exactly like customers (customers.md). Every
admin route checks the session on each request, so disabling an admin, signing them out or changing
their password ends their access at once.

### Backup codes, devices and alerts

- Switching the authenticator on (`POST /auth/mfa/confirm`) returns 10 single-use backup codes (stored only
  as hashes, shown once; sign-in reports `backup_codes_remaining`). A backup code signs in without the app,
  counts toward the same lockout when wrong, and emails the admin "a backup code was used". Regenerate with
  `POST /auth/backup-codes`. Switching the authenticator off, or an owner reset, deletes the codes.
- Switching the authenticator on or off emails the admin.
- `GET /auth/sessions` lists where the admin is signed in; `DELETE /auth/sessions/{id}` signs a device out.
- A sign-in from a device and network (/24 IPv4, /48 IPv6) not seen before emails "new sign-in". The very
  first sign-in does not.
- **Every successful state-changing request** (anything but GET/HEAD/OPTIONS) from an admin adds an audit
  row `action: "request"`, `target_type: "route"`, `meta: {method, route, params}` (route as a template such
  as `/api/v1/admin/team/admins/{admin_id}/disable`; never the request body). Services still add their own,
  more specific rows (`invite_created`, ...), so one action can leave two rows.
- `ADMIN_ALLOWED_IPS` (comma-separated IPs or CIDRs, unset = open) restricts every admin route, including
  sign-in and password recovery, to those networks: `403 network_not_allowed`. With it unset, an admin
  without the authenticator is protected by their password alone. The caller address follows
  `TRUSTED_PROXY_HEADER` / `TRUSTED_PROXY_HOPS` as for rate limits; a bad entry stops the app starting.

### Accepting an invitation

The invitation email links to `{ADMIN_BASE_URL}/accept-invite?token=...` (valid 72 hours, once; build that
page). The admin chooses a name and a password (14+ characters); the account is active at once and signs in
with them. The authenticator is set up later from the profile (`POST /auth/mfa/enrol`, then
`POST /auth/mfa/confirm`): render `otpauth_uri` as a QR code and also show `totp_secret` as text, because
both are shown once. If an owner resets someone's authenticator it is simply switched off; they sign in
with their password. Password recovery uses `{ADMIN_BASE_URL}/reset-password?token=...`.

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
`ADMIN_BOOTSTRAP_PASSWORD` for provisioning and unset it afterwards), then creates the owner, who signs in
with the email and password and can switch the authenticator on from their profile. `--email` and `--name`
answer their questions up front; without a terminal and without both flags it exits with an error instead
of waiting for input. It refuses to run when any admin exists. Recovery for anyone: `--reset-mfa EMAIL`
switches their authenticator off (signs them out), `--unlock EMAIL` lifts a lockout. Everyone else is invited from the console.
