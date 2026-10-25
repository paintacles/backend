# Webhooks API

## Overview

The Webhooks domain receives events posted by providers (Printify, Printful, Flutterwave, Brevo) and lets admins review the provider claims and the ingest ledger. The provider routes are called by those services, not by the storefront; they are documented so operators can configure and debug them. Every event is checked (signature or shared secret), de-duplicated, and confirmed against the provider before it changes anything.

## Base URL

```
/api/v1/webhooks
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

3 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist. 5 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /printful/{token}

Receives Printful order events at a URL that carries a shared secret, since Printful signs nothing.

**Access:** Provider call, authenticated by the shared secret in the URL  
**Rate limit:** `60/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | - | The shared secret (`PRINTFUL_WEBHOOK_SECRET`). Redacted in logs and error reports. |

Body: the raw JSON event posted by Printful (at most 256 KiB). Printful signs nothing, so the URL carries a shared secret as the `token` path segment (several comma-separated values may overlap during a rotation).

**Response**

`202` `application/json`

```json
{
  "applied": true,
  "note": "applied"
}
```

The acknowledgement is deliberately small; providers retry anything that is not a success.

| Field | Type | Notes |
|---|---|---|
| `applied` | boolean | True when the event changed something; false for duplicates, unrecognized and quarantined events. |
| `note` | string | Why: `applied`, `duplicate acknowledged`, `quarantined`, `unrecognized` and similar. |

**Status Codes**

| Code | When |
|---|---|
| `202` | Accepted (applied, duplicate, quarantined or unrecognized) |
| `400` | The body is not valid JSON, or not a JSON object |
| `401` | The webhook signature or shared secret is missing or wrong |
| `404` | The provider name is not one of the known providers |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_webhook_body` | 400 | null | - | The body is not valid JSON, or not a JSON object. |
| `bad_webhook_signature` | 401 | null | - | The webhook signature or shared secret is missing or wrong. |
| `unknown_provider` | 404 | null | - | The provider name is not one of the known providers. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A tokenless `POST /api/v1/webhooks/printful` exists for development when no secret is set; with a secret configured it is a `401` like any wrong token.

### POST /test

Development and test only: ingests an event in the test provider's shape.

**Access:** Public; development and test environments only  
**Rate limit:** `60/minute`

**Request**

Body: a JSON event in the test provider's shape. Available in development and test only; it answers 404 in production.

**Response**

`202` `application/json`

```json
{
  "applied": true,
  "note": "applied"
}
```

The acknowledgement is deliberately small; providers retry anything that is not a success.

| Field | Type | Notes |
|---|---|---|
| `applied` | boolean | True when the event changed something; false for duplicates, unrecognized and quarantined events. |
| `note` | string | Why: `applied`, `duplicate acknowledged`, `quarantined`, `unrecognized` and similar. |

**Status Codes**

| Code | When |
|---|---|
| `202` | Accepted |
| `400` | The body is not valid JSON, or not a JSON object |
| `401` | The webhook signature or shared secret is missing or wrong |
| `404` | The provider name is not one of the known providers |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_webhook_body` | 400 | null | - | The body is not valid JSON, or not a JSON object. |
| `bad_webhook_signature` | 401 | null | - | The webhook signature or shared secret is missing or wrong. |
| `unknown_provider` | 404 | null | - | The provider name is not one of the known providers. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /printify

Receives Printify order and product events, verifies their signature, and applies them to fulfillment and the catalog.

**Access:** Provider call, authenticated by the `X-Pfy-Signature` HMAC  
**Rate limit:** `60/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Pfy-Signature` | string | Yes | - | HMAC-SHA256 of the raw body with `PRINTIFY_WEBHOOK_SECRET`. A missing or wrong value is `401 bad_webhook_signature`. |

Body: the raw JSON event posted by Printify (not a frontend contract; at most 256 KiB). Each event is stored up to 16 KiB; a larger body is kept as `{truncated, bytes, sha256}`.

**Response**

`202` `application/json`

```json
{
  "applied": true,
  "note": "applied"
}
```

The acknowledgement is deliberately small; providers retry anything that is not a success.

| Field | Type | Notes |
|---|---|---|
| `applied` | boolean | True when the event changed something; false for duplicates, unrecognized and quarantined events. |
| `note` | string | Why: `applied`, `duplicate acknowledged`, `quarantined`, `unrecognized` and similar. |

**Status Codes**

| Code | When |
|---|---|
| `202` | Accepted (applied, duplicate, quarantined or unrecognized) |
| `400` | The body is not valid JSON, or not a JSON object |
| `401` | The webhook signature or shared secret is missing or wrong |
| `404` | The provider name is not one of the known providers |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_webhook_body` | 400 | null | - | The body is not valid JSON, or not a JSON object. |
| `bad_webhook_signature` | 401 | null | - | The webhook signature or shared secret is missing or wrong. |
| `unknown_provider` | 404 | null | - | The provider name is not one of the known providers. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Product events (`product:publish:*`) carry no order. `started` queues Printify's
publish handshake and answers `202` at once (per Printify's channel contract,
publishing locks the listing until the channel reports the outcome, and mirroring a
new product can take longer than Printify waits for a webhook answer). One
`sync.printify_publish` outbox row is queued per product, however many deliveries
arrive; the task runner (`/internal/tasks/pull` every minute, or the worker relay)
mirrors the product into the storefront — a product not present yet is imported
(content + availability + artwork in one pass) — then activates it locally (through
the catalog's own sellability gates) and confirms the publish to Printify with the
storefront listing reference (`{id, handle}`), usually within a minute or two. A product that cannot be mirrored
(import rejected, e.g. a bad or colliding payload) or is not sellable, or archived
locally, is refused to Printify with `publishing_failed.json` and a reason, and a
`publish_handshake` sync warning is raised for admin action. An unexpected error of
ours during the handshake is treated the same way (logged with its traceback, partial
writes rolled back, `publishing_failed.json` with `channel error: <ExceptionType>`, a
warning). A Printify or network failure in the task decides nothing: the task is
queued again after 1, 2, 4 and 8 minutes (or Printify's `Retry-After`) and
dead-letters after the fifth attempt. `succeeded` and `updated` each queue a
refresh of the linked product (one per delivery); every other product topic is only
recorded. `updated` is the event Printify sends for an edit to an already-published
product, so a changed default variant, mockup or placement reaches the storefront.

A redelivery that arrives while the first delivery of the same event is still being
processed answers `202` with `"note": "duplicate acknowledged"`, like any other
duplicate (it used to collide with the first on the event's unique key and answer
`500`; Printify blocks a webhook after three failed deliveries).

### POST /brevo/{token}

Receives Brevo delivery events (bounces, spam complaints, blocks) and turns them into email suppressions.

**Access:** Provider call, authenticated by the shared secret in the URL  
**Rate limit:** `60/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | - | The shared secret (`BREVO_WEBHOOK_SECRET`). Redacted in logs and error reports. |

Body: one Brevo event object, or an array of up to 100 (at most 256 KiB). Brevo does not sign, so the URL carries a shared secret as the `token` path segment. See `docs/api/notify.md`.

**Response**

`200` `application/json`

```json
{
  "applied": 1,
  "received": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `applied` | integer | How many events changed something (a new suppression, for instance). |
| `received` | integer | How many events the request carried. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Handled, duplicate or ignored |
| `400` | The body is not valid JSON, or not a JSON object |
| `401` | The webhook signature or shared secret is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_webhook_body` | 400 | null | - | The body is not valid JSON, or not a JSON object. |
| `bad_webhook_signature` | 401 | null | - | The webhook signature or shared secret is missing or wrong. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A tokenless `POST /api/v1/webhooks/brevo` exists for development when no secret is set; with a secret configured it is a `401` like any wrong token.

### POST /flutterwave

Receives Flutterwave `charge.completed` and `refund.completed` events and answers `200` for anything handled, duplicate or ignored so Flutterwave only retries when a retry is wanted.

**Access:** Provider call, authenticated by the `flutterwave-signature` HMAC  
**Rate limit:** `60/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `flutterwave-signature` | string | Yes | - | Base64 HMAC-SHA256 of the raw body with the Flutterwave webhook secret, compared in constant time. A missing or wrong value is `401 bad_webhook_signature`. |

Body: the raw JSON event posted by Flutterwave (`charge.completed`, `refund.completed`; at most 256 KiB). The payload only locates our records: status, amount, currency and reference are re-read from Flutterwave.

**Response**

`200` `application/json`

```json
{
  "applied": true,
  "note": "applied"
}
```

The acknowledgement is deliberately small; providers retry anything that is not a success.

| Field | Type | Notes |
|---|---|---|
| `applied` | boolean | True when the event changed something; false for duplicates, unrecognized and quarantined events. |
| `note` | string | Why: `applied`, `duplicate acknowledged`, `quarantined`, `unrecognized` and similar. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Handled, duplicate or ignored |
| `400` | The body is not valid JSON, or not a JSON object |
| `401` | The webhook signature or shared secret is missing or wrong |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused; The confirming read from the provider failed |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_webhook_body` | 400 | null | - | The body is not valid JSON, or not a JSON object. |
| `bad_webhook_signature` | 401 | null | - | The webhook signature or shared secret is missing or wrong. |
| `provider_unavailable` | 503 | null | - | The confirming read from the provider failed. Nothing was recorded, so the provider's retry is processed. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Dedupe uses the event's `webhook_id` (or `id`); a replay answers `{applied: false, note: "duplicate acknowledged"}`. A disagreement between the payload and the fresh provider read is never confirmed: it opens a payment review for an admin. The reconcile sweep (`docs/api/ops.md`) is the backstop for lost webhooks.

### GET /claims

Admin: lists provider claims (defect or lost) that opened automatically on matching refunds, newest first.

**Access:** Admin Bearer token (any role)  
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
      "provider": "printify",
      "provider_order_id": "550e8400-e29b-41d4-a716-446655440000",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "defect",
      "status": "opened",
      "evidence": {
        "ticket": "PF-1042"
      },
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
| `items[].provider` | string | Provider the claim was opened with. |
| `items[].provider_order_id` | string \| null | The provider's order id, or null if unknown. |
| `items[].order_id` | UUID string | Identifier of the order. |
| `items[].kind` | string | `defect` or `lost`. |
| `items[].status` | string | `opened`, `approved` or `denied`. |
| `items[].evidence` | object | References for the provider ticket (photos, notes). Free-form object. |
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

### POST /claims/{claim_id}/status

Admin: records the provider's decision on a claim; a claim can be decided once.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `claim_id` | UUID string | Yes | - | Identifier of the claim. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status` | string | Yes | Pattern `^(approved\|denied)$` | The provider's decision: `approved` or `denied`. |

**Example**

```json
{
  "status": "approved"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "provider": "printify",
  "provider_order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "kind": "defect",
  "status": "opened",
  "evidence": {
    "ticket": "PF-1042"
  },
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `provider` | string | Provider the claim was opened with. |
| `provider_order_id` | string \| null | The provider's order id, or null if unknown. |
| `order_id` | UUID string | Identifier of the order. |
| `kind` | string | `defect` or `lost`. |
| `status` | string | `opened`, `approved` or `denied`. |
| `evidence` | object | References for the provider ticket (photos, notes). Free-form object. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No provider claim with this id exists |
| `409` | The claim was already decided; a decision is final |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `claim_not_found` | 404 | null | - | No provider claim with this id exists. |
| `claim_transition_invalid` | 409 | null | - | The claim was already decided; a decision is final. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /events

Admin: lists the ingest ledger of processed provider events, newest first.

**Access:** Admin Bearer token (any role)  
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
      "provider": "printify",
      "event_id": "evt_5a9c8f2e",
      "applied": true,
      "note": "applied",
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
| `items[].provider` | string | Provider that sent the event. |
| `items[].event_id` | string | Identifier of the event. |
| `items[].applied` | boolean | True when the event changed something. |
| `items[].note` | string \| null | Why it was or was not applied. |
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
| `validation_error` | 422 | A path, query or body value failed validation. `field` is the first failing field; `meta.errors` lists every failure as `{field, type, message}`. The submitted value is never echoed back. |
| `payload_too_large` | 413 | The request body is over the size limit for the route. |
| `rate_limited` | 429 | Too many requests. Wait for the number of seconds in the `Retry-After` header, then retry. `meta.limit` names the limit hit. |

An unexpected server failure returns `500`. Its body is not guaranteed to use the envelope, so do not parse it and do not retry automatically; report the `X-Request-ID`.

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `bad_webhook_body` | 400 | The body is not valid JSON, or not a JSON object. | `POST /brevo/{token}`; `POST /flutterwave`; `POST /printful/{token}`; `POST /printify`; `POST /test` |
| `bad_webhook_signature` | 401 | The webhook signature or shared secret is missing or wrong. | `POST /brevo/{token}`; `POST /flutterwave`; `POST /printful/{token}`; `POST /printify`; `POST /test` |
| `claim_not_found` | 404 | No provider claim with this id exists. | `POST /claims/{claim_id}/status` |
| `unknown_provider` | 404 | The provider name is not one of the known providers. | `POST /printful/{token}`; `POST /printify`; `POST /test` |
| `claim_transition_invalid` | 409 | The claim was already decided; a decision is final. | `POST /claims/{claim_id}/status` |
| `provider_unavailable` | 503 | The confirming read from the provider failed. Nothing was recorded, so the provider's retry is processed. | `POST /flutterwave` |
| `provider_unconfigured` | 503 | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. | `POST /brevo/{token}`; `POST /flutterwave`; `POST /printful/{token}`; `POST /printify`; `POST /test` |

## Changelog

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 0000 Changelog

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Inbound provider posts. Printify deliveries verify `X-Pfy-Signature`
(HMAC-SHA256 of the raw body) against `PRINTIFY_WEBHOOK_SECRET`. Printful signs
nothing, so its URL carries a shared secret (`/printful/<PRINTFUL_WEBHOOK_SECRET>`, a path segment, never a query string; several comma separated values may overlap during a rotation; logs and error reports redact it).
In production an unset secret refuses the request (503) and the app does not boot without
it; outside production an unset secret leaves the endpoint open. Every
provider additionally goes through fetch-and-confirm (re-read the order
from the provider API; mismatches quarantine). All endpoints return 202
with `{applied, note}`, because providers retry webhooks, so nothing 500-loops.

Each event is stored with its body up to 16 KiB; a larger body is kept as `{truncated, bytes, sha256}` (dedupe and processing
use the parsed event, not the stored copy). A request body over 256 KiB is refused with `413 payload_too_large`.

Claims (`defect`/`lost`) open automatically on matching refunds and carry
evidence refs for the provider ticket.

Printify product events (`product:*`) carry no order. `started` closes
Printify's publish handshake the way the channel contract requires: publish locks
the listing until this channel reports the outcome. The webhook answers `202` at
once and queues one `sync.printify_publish` outbox row per product (dedupe key
`printify-publish:<printify product id>`); the task runner does the rest. Unknown
product → mirrored (imported, content + availability + artwork), then activated through
the storefront's sellability gates and confirmed with `publishing_succeeded.json`
storefront `{id, handle}`. Known product → content-refreshed first (unchanged
content hash short-circuits; the refresh also repairs store-side state an older
import left behind, notably provider maps whose print files were never wired),
then activated the same way. Not mirrorable (import rejected) / not refreshable
(refresh rejected) / not sellable / archived locally →
`publishing_failed.json` with a reason, plus a `publish_handshake` sync warning
so an admin sees the refusal. An unexpected error of ours (a bug, a bad local state)
is refused the same way with reason `channel error: <ExceptionType>`, after its
partial writes are rolled back. A Printify/network failure decides nothing: the task
re-queues itself with backoff (1, 2, 4, 8 minutes, or Printify's `Retry-After`) and
dead-letters after five attempts. A redelivery that loses the race to record the
event answers `202 duplicate acknowledged`, never `500`.
`succeeded` and `updated` enqueue a `sync.printify_refresh` outbox row for the linked
local product (executed by the route pull / worker relay; no-op when the hash matches).
`updated` is the event Printify sends for an edit to an already-published product, so a
changed default variant, mockup or placement reaches the storefront. All other product
topics record-only.

### Flutterwave (payments)

`POST /api/v1/webhooks/flutterwave` receives `charge.completed` and
`refund.completed`. Flutterwave counts anything other than `200` as a failure
and retries (3 times, 30 minutes apart, 60 second timeout), so this route
answers `200` for handled, duplicate, unknown and ignored events and a
non-200 only when a retry is wanted.

- Signature: header `flutterwave-signature` must equal
  `base64(HMAC-SHA256(raw body, FLUTTERWAVE_<ENV>_WEBHOOK_SECRET))`, compared
  in constant time before anything is read or written. `401 bad_webhook_signature`
  on mismatch; `503 provider_unconfigured` if the secret is not set (fail closed).
- Dedupe: `webhook_id` (or `id`) in `processed_events`; replays answer
  `{applied:false, note:"duplicate acknowledged"}`.
- The payload only locates our records. Status, amount, currency and
  reference come from a fresh provider read; a disagreement is never confirmed
  (a `mismatch` ledger row, a `payments.charge_mismatch` dead letter and a
  payment review for an admin are created instead). A redelivery whose read later agrees
  does not release a frozen mismatch; only an admin decision does.
- `503 provider_unavailable` when that provider read fails: nothing is
  recorded, so Flutterwave's retry is processed. The reconcile sweep
  (`docs/api/ops.md`) is the backstop for lost webhooks.

##### 2026-10-14 NON-BREAKING

**Added**: `POST /flutterwave`. **Changed**: nothing for existing providers.
