# Inventory API

## Overview

The Inventory domain keeps one location row per print provider (Printify, Printful) and the latest stock level the shop knows for each SKU at each provider. The storefront reads availability here; the per-provider levels are an admin diagnostic, and admin tooling and provider webhooks write the snapshots. Levels are synced snapshots, never live provider reads, so a number can be a little behind the provider.

## Base URL

```
/api/v1/inventory
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

2 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist. 2 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### GET /locations

Lists the provider locations (one per provider, created on first read) so stock levels can be attributed to a provider.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "provider": "printify",
    "display_name": "Printify",
    "external_ref": null,
    "created_at": "2026-10-20T12:00:00Z",
    "updated_at": "2026-10-20T12:00:00Z"
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].id` | UUID string | Stable identifier. |
| `[].provider` | string | `printify` or `printful`. |
| `[].display_name` | string | Human-readable provider name. |
| `[].external_ref` | string \| null | The provider's own identifier for this location, or null when the provider has none. |
| `[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `[].updated_at` | ISO 8601 UTC string | UTC timestamp. |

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

### POST /sync

Admin: writes a snapshot of stock levels for one provider, creating or updating a level per SKU and returning how many rows were touched.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `provider` | string | Yes | Pattern `^(printify\|printful)$` | Which provider the snapshot is for: `printify` or `printful`. |
| `levels` | array of object | Yes | Max 5000 items | The full list of `{sku, quantity}` to write (up to 5000 per call). |
| `levels[].sku` | string | Yes | Min length 1; Max length 128 | The variant SKU the quantity belongs to. |
| `levels[].quantity` | integer | Yes | Min 0.0 | Units available at the provider. Zero marks the SKU out of stock there. |

**Example**

```json
{
  "provider": "printify",
  "levels": [
    {
      "sku": "POSTER-18X24",
      "quantity": 12
    }
  ]
}
```

**Response**

`200` `application/json`

```json
{
  "touched": 2
}
```

| Field | Type | Notes |
|---|---|---|
| `touched` | integer | Number of level rows created or updated. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The provider has no inventory location row yet |
| `422` | The provider name is not one of the known providers |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `location_missing` | 409 | null | - | The provider has no inventory location row yet. |
| `unknown_provider` | 422 | null | - | The provider name is not one of the known providers. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /availability/{sku}

Returns the total units available for a SKU across providers, with the per-provider split; an unknown SKU reads as zero.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `sku` | string | Yes | - | Stock keeping unit of the variant. |

**Response**

`200` `application/json`

```json
{
  "sku": "POSTER-18X24",
  "total": 12,
  "by_provider": {
    "printify": 12
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `sku` | string | The SKU asked about, echoed back. |
| `total` | integer | Units available summed across all providers (zero for an unknown SKU). |
| `by_provider` | object (map of integer) | Units per provider name, e.g. `{"printify": 12}`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /levels/{sku}

Admin: lists the per-provider stock level rows for a SKU, with the time each snapshot was written, so staff can see where stock sits and how fresh the sync is.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `sku` | string | Yes | - | Stock keeping unit of the variant. |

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
      "sku": "POSTER-18X24",
      "provider": "printify",
      "quantity": 12,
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
| `items[].sku` | string | The SKU. |
| `items[].provider` | string | Provider the level is for. |
| `items[].quantity` | integer | Units available at that provider when last synced. |
| `items[].updated_at` | ISO 8601 UTC string | When this level was last written (UTC). |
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

`page` and `page_size` follow the standard bounds (`page_size` at most 100).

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
| `location_missing` | 409 | The provider has no inventory location row yet. | `POST /sync` |
| `unknown_provider` | 422 | The provider name is not one of the known providers. | `POST /sync` |

## Changelog

### 2026-10-20 BREAKING

**Changed**
- Inventory `GET /levels/{sku}`: now requires an admin access token. It was public.

**Frontend Migration**
- The storefront must not call `GET /inventory/levels/{sku}`; it now answers `401` without a token and `403` for a customer token. Use `GET /inventory/availability/{sku}` or the `available` flag on catalog and cart responses.
- Admin screens call it with the admin Bearer token.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

One location row per provider (`printify`, `printful`). Levels are synced
snapshots (webhooks + bounded polling), never live reads. Availability and
locations are public; levels and sync require an admin.
