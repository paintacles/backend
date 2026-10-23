# Fulfillment API

## Overview

The Fulfillment domain sends paid orders to the print provider and tracks them until delivery. The storefront reads an order's fulfillment for tracking; admins route, cancel and map variants to provider products. Nothing is sent to a provider before the order is paid and its production hold has elapsed, and what is printed is frozen at checkout.

## Base URL

```
/api/v1/fulfillment
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

1 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`). 3 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /orders/{order_id}/route

Admin: sends a paid order to its print provider now, which is idempotent per order; inside the production hold it needs `confirm_early_release=true`.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `confirm_early_release` | boolean | No | Default `false` | Send `true` to route an order that is still in its production hold, releasing it now. Without it a held order is refused with `409 hold_active`. It has no effect on a gift order inside its refund hold (`409 gift_hold_active`). |

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "provider": "printify",
  "provider_order_id": "5a9c8f2e1d",
  "status": "shipped",
  "tracking_number": "1Z999AA10123456784",
  "tracking_url": "https://carrier.example/track/1Z999AA10123456784",
  "carrier": "UPS",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | The order this fulfillment belongs to. |
| `provider` | string | `printify`, `printful` or `test`. |
| `provider_order_id` | string | The provider's id for the order, for support requests. |
| `status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. Moves forward only; `cancelled` is final. |
| `tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `carrier` | string \| null | Carrier name; null until the provider ships. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No order with this id exists, or it belongs to another customer |
| `409` | The order is still inside its production hold; The order is not in a state that can be routed to a provider; The order has no confirmed payment, so it cannot be routed; The order cannot be sent to the provider (a variant has no provider mapping, provider references or print files) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `order_not_found` | 404 | null | - | No order with this id exists, or it belongs to another customer. |
| `hold_active` | 409 | null | `release_at` | The order is still inside its production hold. `meta.release_at` is when it releases on its own; resend with `confirm_early_release=true` to release it now. |
| `gift_hold_active` | 409 | null | `release_at` | A gift order is still inside its refund hold, which cannot be cut short: `confirm_early_release` does not apply. `meta.release_at` is when the owner can send it; do not offer an early release. |
| `order_not_paid` | 409 | null | - | The order has no confirmed payment, so it cannot be routed. |
| `route_not_allowed` | 409 | null | - | The order is not in a state that can be routed to a provider. |
| `unroutable` | 409 | null | - | The order cannot be sent to the provider (a variant has no provider mapping, provider references or print files). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

On success the fulfillment is created and reconciled with the provider immediately. Missing variant mappings, print files or provider references block routing with `409 unroutable` and the order stays paid. Releasing inside the hold is recorded on the order as `hold_bypassed_by`.

### POST /orders/{order_id}/cancel

Admin: cancels an order's fulfillment at the provider while it has not shipped.

**Access:** Admin Bearer token (any role)  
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
  "provider": "printify",
  "provider_order_id": "5a9c8f2e1d",
  "status": "shipped",
  "tracking_number": "1Z999AA10123456784",
  "tracking_url": "https://carrier.example/track/1Z999AA10123456784",
  "carrier": "UPS",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | The order this fulfillment belongs to. |
| `provider` | string | `printify`, `printful` or `test`. |
| `provider_order_id` | string | The provider's id for the order, for support requests. |
| `status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. Moves forward only; `cancelled` is final. |
| `tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `carrier` | string \| null | Carrier name; null until the provider ships. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | The order has no fulfillment yet (it has not been routed to the provider) |
| `409` | The fulfillment can no longer be cancelled (it is already shipped, delivered or cancelled); The provider refused or could not cancel the order |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `fulfillment_not_found` | 404 | null | - | The order has no fulfillment yet (it has not been routed to the provider). |
| `cancel_not_allowed` | 409 | null | - | The fulfillment can no longer be cancelled (it is already shipped, delivered or cancelled). |
| `provider_cancel_failed` | 409 | null | - | The provider refused or could not cancel the order. Nothing was changed locally. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /orders/{order_id}

Returns the fulfillment of one of the caller's own orders, including tracking once the provider ships.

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
  "provider": "printify",
  "provider_order_id": "5a9c8f2e1d",
  "status": "shipped",
  "tracking_number": "1Z999AA10123456784",
  "tracking_url": "https://carrier.example/track/1Z999AA10123456784",
  "carrier": "UPS",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_id` | UUID string | The order this fulfillment belongs to. |
| `provider` | string | `printify`, `printful` or `test`. |
| `provider_order_id` | string | The provider's id for the order, for support requests. |
| `status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. Moves forward only; `cancelled` is final. |
| `tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `carrier` | string \| null | Carrier name; null until the provider ships. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No order with this id exists, or it belongs to another customer; The order has no fulfillment yet (it has not been routed to the provider) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `fulfillment_not_found` | 404 | null | - | The order has no fulfillment yet (it has not been routed to the provider). |
| `order_not_found` | 404 | null | - | No order with this id exists, or it belongs to another customer. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /variant-map

Admin: creates or replaces the mapping from one variant to its provider product and print files.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | The catalog variant being mapped. |
| `provider` | string | Yes | Pattern `^(printify\|printful\|test)$` | `printify`, `printful` or `test` (the test provider needs no print files). |
| `provider_variant_id` | string | Yes | Min length 1; Max length 255 | The provider's own variant id. |
| `print_files` | object | No | - | Map of print position to file URL, e.g. `{"front": "https://..."}`. Frozen onto each order line at checkout. |
| `provider_refs` | object \| null | No | - | Adapter ids (`product_id`, `blueprint_id`, `print_provider_id`, `print_positions`). Omit to keep what the Printify sync recorded. |

**Example**

```json
{
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "provider": "printify",
  "provider_variant_id": "17887",
  "print_files": {
    "front": "https://files.example/art-front.png"
  },
  "provider_refs": {
    "product_id": "5d39b4",
    "blueprint_id": 706,
    "print_provider_id": 99,
    "print_positions": [
      "front"
    ]
  }
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "provider": "printify",
  "provider_variant_id": "17887",
  "print_files": {
    "front": "https://files.example/art-front.png"
  },
  "provider_refs": {
    "product_id": "5d39b4",
    "blueprint_id": 706,
    "print_provider_id": 99,
    "print_positions": [
      "front"
    ]
  },
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `variant_id` | UUID string | The catalog variant. |
| `provider` | string | `printify`, `printful` or `test`. |
| `provider_variant_id` | string | The provider's own variant id. |
| `print_files` | object | Map of print position to file URL. |
| `provider_refs` | object | Adapter ids recorded by the Printify sync; empty until the product is imported or refreshed. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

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
| `fulfillment_not_found` | 404 | The order has no fulfillment yet (it has not been routed to the provider). | `GET /orders/{order_id}`; `POST /orders/{order_id}/cancel` |
| `order_not_found` | 404 | No order with this id exists, or it belongs to another customer. | `GET /orders/{order_id}`; `POST /orders/{order_id}/route` |
| `cancel_not_allowed` | 409 | The fulfillment can no longer be cancelled (it is already shipped, delivered or cancelled). | `POST /orders/{order_id}/cancel` |
| `hold_active` | 409 | The order is still inside its production hold. `meta.release_at` is when it releases on its own; resend with `confirm_early_release=true` to release it now. | `POST /orders/{order_id}/route` |
| `gift_hold_active` | 409 | A gift order is still inside its refund hold, which cannot be cut short: `confirm_early_release` does not apply. `meta.release_at` is when the owner can send it. | `POST /orders/{order_id}/route` |
| `order_not_paid` | 409 | The order has no confirmed payment, so it cannot be routed. | `POST /orders/{order_id}/route` |
| `provider_cancel_failed` | 409 | The provider refused or could not cancel the order. Nothing was changed locally. | `POST /orders/{order_id}/cancel` |
| `route_not_allowed` | 409 | The order is not in a state that can be routed to a provider. | `POST /orders/{order_id}/route` |
| `unroutable` | 409 | The order cannot be sent to the provider (a variant has no provider mapping, provider references or print files). | `POST /orders/{order_id}/route` |

## Changelog

### 2026-10-22 (gift hold code) BREAKING

**Changed**
- `POST /orders/{order_id}/route` on a gift order inside its refund hold now answers
  `409 gift_hold_active` (with `meta.release_at`) instead of `409 hold_active`, with or without
  `confirm_early_release`. `hold_active` now always means an early release is possible.

**Frontend Migration**
- Handle `gift_hold_active`: show when the order can be sent (`meta.release_at`) and do not offer
  "release early". Keep offering the early release for `hold_active`.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Provider executions gated on confirmed payment (`assert_paid`: no payment,
no provider call, no partial rows). Routing is idempotent per order.
Provider quirks live in adapters; core only speaks the port.

Fulfillment machine: `created → routed → fulfilled → shipped → delivered`
(`cancelled` terminal). Provider reports only move along the allow-list;
unknown or out-of-order states are recorded with raw payloads, never
applied. Tracking implies at least `shipped`. Missing variant mappings and
missing print files block routing loudly (409 `unroutable`).

**What gets printed is frozen at checkout.** When the order is created, each
line records the provider variant id and the print-file URLs from the variant
mapping (`order_print_files`). Routing uses those: editing the mapping later never
changes what an order already sold will print. Product artwork (catalog.md) is
product information only and is never read here or at checkout.

Only what was **missing** at checkout can be supplied afterwards. A paid order
whose line had no mapping for the order's provider, or no print files, would
otherwise be unfulfillable, so the live mapping may fill in exactly the missing
part (never override what was frozen) and the order is then routed. A line that
is still missing something is refused (409 `unroutable`) and nothing is sent to
the provider. Each routing records the source per line in the fulfillment's
`raw.files_source`: `map_snapshot` (mapping
as it was at checkout), `map_completed` (frozen, with a missing part supplied
later) or `map_live` (nothing was frozen at checkout, so the live mapping supplies it; it can only
use the live mapping). A variant must have a mapping with print files (or the
`test` provider) before its product can be published; see catalog.md.

### Provider refs (Printify order lines)

Printify accepts an order line only in a documented shape: with print files,
`print_provider_id` + `blueprint_id` + `variant_id` + `print_areas{position: url}`;
without them, `product_id` + `variant_id`. The mapping therefore carries
`provider_refs` (`product_id`, `blueprint_id`, `print_provider_id`, `print_positions`).
The Printify sync writes them on import and on every refresh (never touching
`print_files`), checkout freezes them onto each order line with the print files, and
the files map onto `print_positions` in order. A line whose refs are missing or do not
fit its files is refused before any request is sent (409 `unroutable`, the message
names the line and what is missing) and the order stays paid.

A mapping gets its `provider_refs` when its product is imported or refreshed
(`POST /admin/sync/printify/products/{id}/refresh`); without them routing is refused with
409 `unroutable`.

### Production hold

A paid order is not routed until `fulfillment_release_at` (set when payment is confirmed; 60
minutes by default). The release is automatic (see ops.md). `POST /orders/{id}/route` by an admin
before that time answers `409 hold_active` with `meta.release_at`; send
`?confirm_early_release=true` to release it anyway, which is recorded on the order as
`hold_bypassed_by`. An order whose automatic release was handed to a person has no release time and is routed by hand.

**Gift orders** (`is_gift`) keep the same hold, which is the customer's refund window, but are never
released automatically: after the hold they wait for the owner, who types the gift message into
Printify and then calls this route. Inside the hold a gift order cannot be released early at all:
`409 gift_hold_active` (with `meta.release_at`), with or without `confirm_early_release=true`, so a
client can tell it apart from `hold_active` and not offer an early release. An automatic actor is refused with
`409 gift_needs_owner`. The owner sending it is recorded on the order as `gift_sent_by`. The
customer can still cancel for an automatic full refund until the order is routed.

`Fulfillment.raw.shipping` keeps what we quoted for shipping next to what Printify actually
charged; when Printify charged more, an operator alert `shipping.underquoted` is raised.
