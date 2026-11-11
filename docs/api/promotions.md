# Promotions API

## Overview

The Promotions domain is the discount system: the codes an admin defines, the coupons customers hold, and the rules that decide what a code is worth in a cart. The admin console manages promotions and issues coupons; the storefront lists a customer's coupons and applies codes through the cart (`PUT /api/v1/orders/carts/{cart_id}/promotion`, see `docs/api/orders.md`). Every promotion ends, there is no stacking, and a discount never takes an item below what it costs to make.

## Base URL

```
/api/v1
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

1 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`). 10 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /admin/promotions

A new promotion, as a draft (nothing applies until it is activated).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `kind` | enum string | Yes | One of: `percent`, `fixed_amount` | `percent` (takes `percent_bp`, optionally `max_discount_usd_minor`) or `fixed_amount` (takes `amount_usd_minor`; USD, converted to the order's currency at the shop's rate). |
| `percent_bp` | integer \| null | No | Min 1.0; Max 10000.0 | 1500 means 15% |
| `amount_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `scope` | enum string | No | One of: `order`, `collections`, `products`; Default `"order"` | `order` (everything), `collections` or `products` (then `scope_ids` names them). A collection covers the products it shows, pinned or by rule, minus its exclusions. |
| `scope_ids` | array of UUID string | No | Max 100 items | Collection or product ids when `scope` is not `order`; they must exist. |
| `name` | string | Yes | Min length 1; Max length 120 | Your own label; the customer never sees it. |
| `title` | string | Yes | Min length 1; Max length 120 | What the customer reads as the offer's name. |
| `description` | string \| null | No | Max length 500 | What the customer reads as the offer's detail. |
| `code` | string \| null | No | Max length 40 | 3 to 32 letters, digits, `-` or `_`; stored upper case; unique. Required for `public` promotions. |
| `audience` | enum string | Yes | One of: `public`, `qualified`, `loyalty`, `egg`, `personal` | `public`, `personal`, `qualified`, `loyalty` or `egg`. Cannot be changed after creation. |
| `starts_at` | ISO 8601 UTC string \| null | No | - | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | Yes | - | Required. The promotion always ends. |
| `total_cap` | integer \| null | No | Min 1.0; Max 10000000.0 | Most orders that may use the promotion in total; optional. Unpaid and paid orders both count. |
| `per_customer_cap` | integer | No | Min 1.0; Max 1000.0; Default `1` | Most uses per customer. Defaults to 1. |
| `qualification` | object \| null | No | - | Admin only. Who qualifies (required for qualified and loyalty; optional for an egg, where none means "anyone who enters the code"; not allowed for public and personal). |
| `qualification.match` | enum string | No | One of: `all`, `any`; Default `"all"` | `all` (every rule must hold) or `any` (one is enough). |
| `qualification.rules` | array of object | Yes | Min 1 items; Max 5 items | 1 to 5 rules from a closed list: `orders_count`, `orders_in_window`, `lifetime_spend`, `bulk_orders_count`, `birthday_month`, `purchased_product`, `purchased_collection`. Customers never see these. |
| `max_discoveries` | integer \| null | No | Min 1.0; Max 1000.0 | Eggs only: how many customers may discover it (1 to 1000). |
| `send_email` | boolean | No | Default `false` | The tick on the create form: email the customers it applies to when the promotion is activated, and remind those who have not used it halfway through and 48 hours before the end (public and qualified only). Unticked, nobody is mailed. |

**Example**

```json
{
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "starts_at": "2026-11-01T00:00:00Z",
  "ends_at": "2026-11-30T23:59:59Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "qualification": null,
  "max_discoveries": null,
  "send_email": false
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "status": "active",
  "state": "live",
  "activated_at": "2026-10-20T12:00:00Z",
  "qualification": null,
  "max_discoveries": null,
  "send_email": false,
  "announced_at": "2026-10-20T12:00:00Z",
  "max_window_days": 89,
  "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `name` | string | The admin's own label. |
| `title` | string | Customer-facing name. |
| `description` | string \| null | Customer-facing detail; null when none. |
| `code` | string \| null | The code; null when the audience has none. |
| `audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `kind` | string | `percent` or `fixed_amount`. |
| `percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `scope` | string | `order`, `collections` or `products`. |
| `scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `total_cap` | integer \| null | Overall use limit; null for none. |
| `per_customer_cap` | integer | Uses allowed per customer. |
| `status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `created_by` | string | The admin who created it. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | Another promotion already uses this code |
| `422` | Some collections or products named in `scope_ids` do not exist; The promotion window is longer than the maximum allowed (`max_window_days`); The end date is already in the past; A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_code_taken` | 409 | `code` | - | Another promotion already uses this code. |
| `promotion_ended` | 422 | null | - | The end date is already in the past. |
| `promotion_scope_unknown` | 422 | `scope_ids` | `ids` | Some collections or products named in `scope_ids` do not exist. |
| `promotion_ttl_too_long` | 422 | null | - | The promotion window is longer than the maximum allowed (`max_window_days`). |
| `validation_error` | 422 | null | - | A field failed validation. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A new promotion is always a **draft**. `ends_at` is required and must be under 90 days after `starts_at` (`PROMOTION_MAX_DAYS`); `starts_at` defaults to now; times need a UTC offset (`Z`). Unknown fields are refused with `422`, including `audience` on an edit. `min_subtotal_usd_minor` is judged on the whole order's items before any discount. Promotions are never deleted, only archived.

### GET /admin/promotions

Newest first.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `state` | enum string \| null | No | One of: `draft`, `active`, `expired`, `archived` | Only promotions in this stored status: `draft`, `active`, `expired` or `archived`. |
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
      "name": "Autumn sale",
      "title": "10% off",
      "description": "Ten percent off your order",
      "code": "AUTUMN10",
      "audience": "public",
      "kind": "percent",
      "percent_bp": 1000,
      "amount_usd_minor": null,
      "max_discount_usd_minor": 2000,
      "min_subtotal_usd_minor": 5000,
      "scope": "order",
      "scope_ids": [],
      "starts_at": "2026-10-20T12:00:00Z",
      "ends_at": "2026-10-20T12:00:00Z",
      "total_cap": 500,
      "per_customer_cap": 1,
      "status": "active",
      "state": "live",
      "activated_at": "2026-10-20T12:00:00Z",
      "qualification": null,
      "max_discoveries": null,
      "send_email": false,
      "announced_at": "2026-10-20T12:00:00Z",
      "max_window_days": 89,
      "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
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
| `items[].name` | string | The admin's own label. |
| `items[].title` | string | Customer-facing name. |
| `items[].description` | string \| null | Customer-facing detail; null when none. |
| `items[].code` | string \| null | The code; null when the audience has none. |
| `items[].audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `items[].kind` | string | `percent` or `fixed_amount`. |
| `items[].percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `items[].amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].scope` | string | `order`, `collections` or `products`. |
| `items[].scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `items[].starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].total_cap` | integer \| null | Overall use limit; null for none. |
| `items[].per_customer_cap` | integer | Uses allowed per customer. |
| `items[].status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `items[].state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `items[].activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `items[].qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `items[].max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `items[].send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `items[].announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `items[].max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `items[].created_by` | string | The admin who created it. |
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

### GET /admin/promotions/{promotion_id}

Admin: returns one promotion with its terms, state and caps.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "status": "active",
  "state": "live",
  "activated_at": "2026-10-20T12:00:00Z",
  "qualification": null,
  "max_discoveries": null,
  "send_email": false,
  "announced_at": "2026-10-20T12:00:00Z",
  "max_window_days": 89,
  "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `name` | string | The admin's own label. |
| `title` | string | Customer-facing name. |
| `description` | string \| null | Customer-facing detail; null when none. |
| `code` | string \| null | The code; null when the audience has none. |
| `audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `kind` | string | `percent` or `fixed_amount`. |
| `percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `scope` | string | `order`, `collections` or `products`. |
| `scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `total_cap` | integer \| null | Overall use limit; null for none. |
| `per_customer_cap` | integer | Uses allowed per customer. |
| `status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `created_by` | string | The admin who created it. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /admin/promotions/{promotion_id}

Edit a promotion.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | string \| null | No | Min length 1; Max length 120 | Editable while active. |
| `title` | string \| null | No | Min length 1; Max length 120 | Editable while active. |
| `description` | string \| null | No | Max length 500 | Editable while active. |
| `code` | string \| null | No | Max length 40 | Draft only. |
| `kind` | enum string \| null | No | One of: `percent`, `fixed_amount` | Draft only. |
| `percent_bp` | integer \| null | No | Min 1.0; Max 10000.0 | Draft only. 1 to 10000. |
| `amount_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | No | Min 1.0; Max 100000000.0 | Amount in minor currency units (cents). |
| `scope` | enum string \| null | No | One of: `order`, `collections`, `products` | Draft only. |
| `scope_ids` | array of UUID string \| null | No | Max 100 items | Draft only. |
| `starts_at` | ISO 8601 UTC string \| null | No | - | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string \| null | No | - | UTC timestamp. |
| `total_cap` | integer \| null | No | Min 1.0; Max 10000000.0 | Editable while active, but never below the number already used. |
| `per_customer_cap` | integer \| null | No | Min 1.0; Max 1000.0 | Editable while active. |
| `qualification` | object \| null | No | - | Draft only. The audience itself cannot change: make a new promotion instead. |
| `qualification.match` | enum string | No | One of: `all`, `any`; Default `"all"` | `all` (every rule must hold) or `any` (one is enough). |
| `qualification.rules` | array of object | Yes | Min 1 items; Max 5 items | 1 to 5 rules from a closed list: `orders_count`, `orders_in_window`, `lifetime_spend`, `bulk_orders_count`, `birthday_month`, `purchased_product`, `purchased_collection`. Customers never see these. |
| `max_discoveries` | integer \| null | No | Min 1.0; Max 1000.0 | Draft only. |
| `send_email` | boolean \| null | No | - | Draft only. |

**Example**

```json
{
  "name": "Sunset over hills",
  "title": "15% off",
  "description": "Ten percent off posters",
  "code": "SPRING10",
  "kind": "percent",
  "percent_bp": 1.0,
  "amount_usd_minor": 2500,
  "max_discount_usd_minor": 2500,
  "min_subtotal_usd_minor": 2500,
  "scope": "order",
  "scope_ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 1.0,
  "per_customer_cap": 1,
  "qualification": {
    "match": "all",
    "rules": [
      {
        "type": "orders_count",
        "min": 3
      }
    ]
  },
  "max_discoveries": 1.0,
  "send_email": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "status": "active",
  "state": "live",
  "activated_at": "2026-10-20T12:00:00Z",
  "qualification": null,
  "max_discoveries": null,
  "send_email": false,
  "announced_at": "2026-10-20T12:00:00Z",
  "max_window_days": 89,
  "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `name` | string | The admin's own label. |
| `title` | string | Customer-facing name. |
| `description` | string \| null | Customer-facing detail; null when none. |
| `code` | string \| null | The code; null when the audience has none. |
| `audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `kind` | string | `percent` or `fixed_amount`. |
| `percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `scope` | string | `order`, `collections` or `products`. |
| `scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `total_cap` | integer \| null | Overall use limit; null for none. |
| `per_customer_cap` | integer | Uses allowed per customer. |
| `status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `created_by` | string | The admin who created it. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists |
| `409` | Another promotion already uses this code; These fields can only be changed while the promotion is a draft; The promotion's current state does not allow this change |
| `422` | The terms do not add up (for example a percent promotion with a fixed amount); Some collections or products named in `scope_ids` do not exist; The promotion window is longer than the maximum allowed (`max_window_days`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `promotion_code_taken` | 409 | `code` | - | Another promotion already uses this code. |
| `promotion_locked` | 409 | null | `fields` | These fields can only be changed while the promotion is a draft. `meta.fields` lists them. |
| `promotion_state` | 409 | null | `status` | The promotion's current state does not allow this change. |
| `promotion_scope_unknown` | 422 | `scope_ids` | `ids` | Some collections or products named in `scope_ids` do not exist. |
| `promotion_terms_invalid` | 422 | null | - | The terms do not add up (for example a percent promotion with a fixed amount). |
| `promotion_ttl_too_long` | 422 | null | - | The promotion window is longer than the maximum allowed (`max_window_days`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

While a promotion is a draft anything can change except its audience. Once active only `name`, `title`, `description`, `ends_at`, `total_cap` and `per_customer_cap` can; asking to change the deal answers `409 promotion_locked` (`meta.fields`) and changes nothing. An ended or archived promotion cannot be edited. The window is always measured from `starts_at`, so editing cannot stretch it.

### POST /admin/promotions/{promotion_id}/activate

Make a draft usable (from its start time).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "status": "active",
  "state": "live",
  "activated_at": "2026-10-20T12:00:00Z",
  "qualification": null,
  "max_discoveries": null,
  "send_email": false,
  "announced_at": "2026-10-20T12:00:00Z",
  "max_window_days": 89,
  "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `name` | string | The admin's own label. |
| `title` | string | Customer-facing name. |
| `description` | string \| null | Customer-facing detail; null when none. |
| `code` | string \| null | The code; null when the audience has none. |
| `audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `kind` | string | `percent` or `fixed_amount`. |
| `percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `scope` | string | `order`, `collections` or `products`. |
| `scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `total_cap` | integer \| null | Overall use limit; null for none. |
| `per_customer_cap` | integer | Uses allowed per customer. |
| `status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `created_by` | string | The admin who created it. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists |
| `409` | The promotion's current state does not allow this change |
| `422` | The end date is already in the past |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `promotion_state` | 409 | null | `status` | The promotion's current state does not allow this change. |
| `promotion_ended` | 422 | null | - | The end date is already in the past. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/promotions/{promotion_id}/archive

Stop a promotion for good.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Autumn sale",
  "title": "10% off",
  "description": "Ten percent off your order",
  "code": "AUTUMN10",
  "audience": "public",
  "kind": "percent",
  "percent_bp": 1000,
  "amount_usd_minor": null,
  "max_discount_usd_minor": 2000,
  "min_subtotal_usd_minor": 5000,
  "scope": "order",
  "scope_ids": [],
  "starts_at": "2026-10-20T12:00:00Z",
  "ends_at": "2026-10-20T12:00:00Z",
  "total_cap": 500,
  "per_customer_cap": 1,
  "status": "active",
  "state": "live",
  "activated_at": "2026-10-20T12:00:00Z",
  "qualification": null,
  "max_discoveries": null,
  "send_email": false,
  "announced_at": "2026-10-20T12:00:00Z",
  "max_window_days": 89,
  "created_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `name` | string | The admin's own label. |
| `title` | string | Customer-facing name. |
| `description` | string \| null | Customer-facing detail; null when none. |
| `code` | string \| null | The code; null when the audience has none. |
| `audience` | string | `public`, `personal`, `qualified`, `loyalty` or `egg`. |
| `kind` | string | `percent` or `fixed_amount`. |
| `percent_bp` | integer \| null | Percent in basis points (1500 is 15%); null for fixed amounts. |
| `amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `max_discount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `min_subtotal_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `scope` | string | `order`, `collections` or `products`. |
| `scope_ids` | array of UUID string | Collection or product ids the promotion covers; empty for `order`. |
| `starts_at` | ISO 8601 UTC string | UTC timestamp. |
| `ends_at` | ISO 8601 UTC string | UTC timestamp. |
| `total_cap` | integer \| null | Overall use limit; null for none. |
| `per_customer_cap` | integer | Uses allowed per customer. |
| `status` | string | What is stored: `draft`, `active`, `expired` or `archived`. A daily sweep moves `active` to `expired` after the end. Use `state` for what it is right now. |
| `state` | string | `draft`, `scheduled` (active, not started), `live`, `expired` or `archived`. |
| `activated_at` | ISO 8601 UTC string \| null | When an admin activated it; null while draft. |
| `qualification` | object \| null | The `qualified` audience's rule set; null otherwise. Admin only. |
| `max_discoveries` | integer \| null | For `egg` promotions, how many customers may find it (1 to 1000); null otherwise. |
| `send_email` | boolean | Whether an announcement email goes out when it goes live. |
| `announced_at` | ISO 8601 UTC string \| null | When the announcement email finished sending; null until then. |
| `max_window_days` | integer | The longest a promotion may run right now (`PROMOTION_MAX_DAYS`, never more than 89). |
| `created_by` | string | The admin who created it. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists |
| `409` | The promotion's current state does not allow this change |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `promotion_state` | 409 | null | `status` | The promotion's current state does not allow this change. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /admin/promotions/{promotion_id}/audience

How many hold it, how many orders have used it (paid), have it unpaid, or released it.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

**Response**

`200` `application/json`

```json
{
  "promotion_id": "550e8400-e29b-41d4-a716-446655440000",
  "audience": "qualified",
  "state": "live",
  "qualifying_now": 240,
  "emailable": 1,
  "discovered": 1,
  "discoveries_left": null,
  "granted": 12,
  "unused": 7,
  "held": 1,
  "redeemed": 4,
  "released": 0,
  "as_of": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `promotion_id` | UUID string | Identifier of the promotion. |
| `audience` | string | The promotion's audience. |
| `state` | string | The promotion's state right now. |
| `qualifying_now` | integer \| null | How many customers meet the rule today; null when there is no rule. |
| `emailable` | integer \| null | Of those, how many have agreed to promotional email (the ones an announcement can reach). |
| `discovered` | integer \| null | Eggs: discoveries made and left. |
| `discoveries_left` | integer \| null | For an egg, how many finds remain; null otherwise. |
| `granted` | integer | Coupons issued. |
| `unused` | integer | Coupons issued and not yet used. |
| `held` | integer | Unpaid orders that carry the offer. |
| `redeemed` | integer | Orders that paid with it since it went live. |
| `released` | integer | Orders cancelled before paying, which gave the place back. |
| `as_of` | ISO 8601 UTC string | When these numbers were counted. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Works on a draft too, so you can see how many customers qualify before activating. `emailable` (how many of those opted in to promotional email) and, for eggs, `discovered` are included when they apply.

### GET /admin/promotions/{promotion_id}/grants

Admin: lists the coupons issued from a promotion, with who issued each and why.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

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
      "promotion_id": "550e8400-e29b-41d4-a716-446655440000",
      "customer_id": "550e8400-e29b-41d4-a716-446655440000",
      "source": "issued",
      "reason": "Win-back offer after support case 1042",
      "issued_by": "admin:550e8400-e29b-41d4-a716-446655440000",
      "status": "available",
      "expires_at": "2026-10-20T12:00:00Z",
      "used_order_id": null,
      "revoked_at": null,
      "revoked_by": null,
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
| `items[].promotion_id` | UUID string | Identifier of the promotion. |
| `items[].customer_id` | UUID string | Identifier of the customer. |
| `items[].source` | string | How the coupon came to be: `issued` (by an admin), `claimed`, `reward` or `egg`. |
| `items[].reason` | string \| null | The admin's reason. Never shown to the customer. |
| `items[].issued_by` | string | Who issued it. |
| `items[].status` | string | `available`, `used`, `expired` or `revoked`. |
| `items[].expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].used_order_id` | UUID string \| null | The order that used it; null if unused. |
| `items[].revoked_at` | ISO 8601 UTC string \| null | When it was withdrawn; null if not revoked. |
| `items[].revoked_by` | string \| null | The admin who withdrew it; null if not revoked. |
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
| `404` | No promotion with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/promotions/{promotion_id}/grants

Give one customer a coupon from a personal promotion, with the reason you reviewed them (kept for the admin, never shown to the customer).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | Identifier of the customer. |
| `reason` | string | Yes | Min length 3; Max length 500 | Why the coupon is issued. Saved with the coupon and the audit log; never shown to the customer. |
| `ttl_days` | integer \| null | No | Min 1.0; Max 89.0 | Defaults to the rest of the promotion |

**Example**

```json
{
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "reason": "Win-back offer after support case 1042",
  "ttl_days": 1.0
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "promotion_id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "source": "issued",
  "reason": "Win-back offer after support case 1042",
  "issued_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "status": "available",
  "expires_at": "2026-10-20T12:00:00Z",
  "used_order_id": null,
  "revoked_at": null,
  "revoked_by": null,
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `promotion_id` | UUID string | Identifier of the promotion. |
| `customer_id` | UUID string | Identifier of the customer. |
| `source` | string | How the coupon came to be: `issued` (by an admin), `claimed`, `reward` or `egg`. |
| `reason` | string \| null | The admin's reason. Never shown to the customer. |
| `issued_by` | string | Who issued it. |
| `status` | string | `available`, `used`, `expired` or `revoked`. |
| `expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `used_order_id` | UUID string \| null | The order that used it; null if unused. |
| `revoked_at` | ISO 8601 UTC string \| null | When it was withdrawn; null if not revoked. |
| `revoked_by` | string \| null | The admin who withdrew it; null if not revoked. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No promotion with this id exists; No customer with this id exists |
| `409` | The promotion's current state does not allow this change; This customer already holds a coupon from this promotion |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `customer_not_found` | 404 | `customer_id` | - | No customer with this id exists. |
| `promotion_not_found` | 404 | null | - | No promotion with this id exists. |
| `coupon_exists` | 409 | null | - | This customer already holds a coupon from this promotion. |
| `promotion_state` | 409 | null | `status` | The promotion's current state does not allow this change. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Gives one customer a coupon from a **personal** promotion (live, not draft). The coupon lasts `ttl_days` (1 to 89; default the configured limit) and never past the promotion's own end. A customer holds one coupon per promotion. Win-back offers are issued this way, by an admin after review, never automatically.

### POST /admin/promotions/{promotion_id}/grants/{grant_id}/revoke

Withdraw a coupon its holder has not used.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `promotion_id` | UUID string | Yes | - | Identifier of the promotion. |
| `grant_id` | UUID string | Yes | - | Identifier of the grant. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 3; Max length 500 | Why the coupon is withdrawn. Saved with the audit log. |

**Example**

```json
{
  "reason": "Issued to the wrong customer"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "promotion_id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "source": "issued",
  "reason": "Win-back offer after support case 1042",
  "issued_by": "admin:550e8400-e29b-41d4-a716-446655440000",
  "status": "available",
  "expires_at": "2026-10-20T12:00:00Z",
  "used_order_id": null,
  "revoked_at": null,
  "revoked_by": null,
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `promotion_id` | UUID string | Identifier of the promotion. |
| `customer_id` | UUID string | Identifier of the customer. |
| `source` | string | How the coupon came to be: `issued` (by an admin), `claimed`, `reward` or `egg`. |
| `reason` | string \| null | The admin's reason. Never shown to the customer. |
| `issued_by` | string | Who issued it. |
| `status` | string | `available`, `used`, `expired` or `revoked`. |
| `expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `used_order_id` | UUID string \| null | The order that used it; null if unused. |
| `revoked_at` | ISO 8601 UTC string \| null | When it was withdrawn; null if not revoked. |
| `revoked_by` | string \| null | The admin who withdrew it; null if not revoked. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No coupon with this id exists |
| `409` | Only an unused coupon can be revoked |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `coupon_not_found` | 404 | null | - | No coupon with this id exists. |
| `coupon_state` | 409 | null | `status` | Only an unused coupon can be revoked. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /customers/me/coupons

The signed-in customer's coupons, newest first.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `state` | enum string \| null | No | One of: `available`, `used`, `archived` | Only coupons in this state: `available`, `used` or `archived` (expired or withdrawn). Omit for all. |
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
      "code": "THANKYOU10",
      "title": "Thank you",
      "description": "Ten percent off your next order",
      "value": {
        "kind": "percent",
        "percent_bp": 1000,
        "amount_usd_minor": null
      },
      "expires_at": "2026-10-20T12:00:00Z",
      "status": "available",
      "archived_reason": null,
      "received_at": "2026-10-20T12:00:00Z"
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
| `items[].code` | string \| null | The code to apply to the cart; null when the coupon needs none shown. |
| `items[].title` | string | The offer's name. |
| `items[].description` | string \| null | The offer's detail; null when none. |
| `items[].value` | object | What the coupon is worth. |
| `items[].value.kind` | enum string | `percent` or `fixed_amount`. |
| `items[].value.percent_bp` | integer \| null | Basis points for percent coupons (1000 is 10%); null for fixed amounts. |
| `items[].value.amount_usd_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].status` | enum string | `available`, `used` or `archived` (expired or withdrawn; never deleted). |
| `items[].archived_reason` | enum string \| null | `expired` or `withdrawn` when archived, else null. |
| `items[].received_at` | ISO 8601 UTC string | UTC timestamp. |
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

**Notes**

Coupons that ran out or were withdrawn are `archived` and stay on the list; they are never deleted. `expires_at` is the earlier of the coupon's own expiry and the promotion's end. Nothing here says why the customer holds a coupon or who else does. To use one, show `code` and let the customer apply it to the cart.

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
| `coupon_not_found` | 404 | No coupon with this id exists. | `POST /admin/promotions/{promotion_id}/grants/{grant_id}/revoke` |
| `customer_not_found` | 404 | No customer with this id exists. | `POST /admin/promotions/{promotion_id}/grants` |
| `promotion_not_found` | 404 | No promotion with this id exists. | `GET /admin/promotions/{promotion_id}`; `GET /admin/promotions/{promotion_id}/audience`; `GET /admin/promotions/{promotion_id}/grants`; `PATCH /admin/promotions/{promotion_id}`; `POST /admin/promotions/{promotion_id}/activate`; `POST /admin/promotions/{promotion_id}/archive`; `POST /admin/promotions/{promotion_id}/grants` |
| `coupon_exists` | 409 | This customer already holds a coupon from this promotion. | `POST /admin/promotions/{promotion_id}/grants` |
| `coupon_state` | 409 | Only an unused coupon can be revoked. | `POST /admin/promotions/{promotion_id}/grants/{grant_id}/revoke` |
| `promotion_code_taken` | 409 | Another promotion already uses this code. | `PATCH /admin/promotions/{promotion_id}`; `POST /admin/promotions` |
| `promotion_locked` | 409 | These fields can only be changed while the promotion is a draft. `meta.fields` lists them. | `PATCH /admin/promotions/{promotion_id}` |
| `promotion_state` | 409 | The promotion's current state does not allow this change. | `PATCH /admin/promotions/{promotion_id}`; `POST /admin/promotions/{promotion_id}/activate`; `POST /admin/promotions/{promotion_id}/archive`; `POST /admin/promotions/{promotion_id}/grants` |
| `promotion_ended` | 422 | The end date is already in the past. | `POST /admin/promotions`; `POST /admin/promotions/{promotion_id}/activate` |
| `promotion_scope_unknown` | 422 | Some collections or products named in `scope_ids` do not exist. | `PATCH /admin/promotions/{promotion_id}`; `POST /admin/promotions` |
| `promotion_terms_invalid` | 422 | The terms do not add up (for example a percent promotion with a fixed amount). | `PATCH /admin/promotions/{promotion_id}` |
| `promotion_ttl_too_long` | 422 | The promotion window is longer than the maximum allowed (`max_window_days`). | `PATCH /admin/promotions/{promotion_id}`; `POST /admin/promotions` |
| `validation_error` | 422 | A field failed validation. | `POST /admin/promotions` |

## Changelog

### 2026-11-10 (bulk orders count) NON-BREAKING

**Added**

- Qualification rule `bulk_orders_count` (`min` 1 to 100), valid for `loyalty` promotions. Admin-created bulk orders no longer count toward `orders_count`, `orders_in_window` or `lifetime_spend`.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-21

- New: a minimum charge on discounted orders (`MIN_CHARGE_USD_MINOR`).
- New: unpaid orders give their promotion place back after `PROMOTION_HOLD_HOURS`; paying takes it
  again or answers `409 promotion_hold_lapsed` (payments.md). The rewards sweep reports `holds_released`.
- Changed: the announcement goes out when a promotion is activated, not when it starts, and says when it starts.
- Changed: the flag is named `send_email` (it was `announce`), a plain boolean tick on create (default `false`, no hidden
  default per audience); reminders no longer wait for the announcement.
- Changed: promotional email has one footer with the postal address, the reason and the way out.

### 2026-10-20

- New: `qualified`, `loyalty` and `egg` audiences; `qualification`, `max_discoveries` and `send_email`
  on create and edit; `emailable`, `discovered` and `discoveries_left` on the audience numbers.
- New: `birthday_month` on the customer profile (customers.md).
- New: four promotional emails (notify.md) and the `sync.promotion_rewards` sweep.
- Changed: `PATCH /admin/promotions/{id}` refuses unknown fields.

### 2026-10-19

- New: promotions and coupons (this page). Cart and quote gain `promotion` and `discount_minor`,
  order items gain `discount_minor`, and the order's `price_breakdown` gains `promotion` and
  `discount_limited`.
- New: `PUT`/`DELETE /orders/carts/{id}/promotion`, `GET /customers/me/coupons`.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Discount codes an admin defines, the coupons customers hold, and how a code reaches the cart, the
quote and the order. Nothing is hardcoded: every promotion is a row an admin creates, and every
promotion **ends**.

Applying a code lives with the cart (`PUT /orders/carts/{id}/promotion`, orders.md). This page
covers the admin side, the customer's coupon list and the rules.

### The rules that always hold

- **A promotion always ends.** `ends_at` is required, and `ends_at - starts_at` must be **under
  90 days** (`PROMOTION_MAX_DAYS`, default 89, never more). The same check runs on every edit, always
  measured from `starts_at`, so editing cannot stretch a window. The database refuses a window of 90
  days or more as well.
- **One promotion per order.** A cart holds at most one code. There is no stacking.
- **Caps.** `per_customer_cap` defaults to **1** when unset. `total_cap` is optional. Unpaid and paid
  orders both count against the caps (see "Redemptions").
- **Never a loss, never a free sale.** Only item lines are discounted (never shipping or tax) and no
  discounted line is sold for less than it costs us to make. A line we cannot cost is not discounted.
  When this trims a discount the customer sees `discount_limited: true` and a fixed notice: the cost
  itself is never sent.
- **A minimum charge.** Whatever a line costs, the items of an order never come to less than
  `MIN_CHARGE_USD_MINOR` (default 50, i.e. $0.50, converted to the order's currency) after a
  discount, so no sale reaches zero and none falls under what the card processor will charge. Set it
  to your processor's minimum. A discount that would break it is cut back (`discount_limited`), and
  an order already under the minimum gets none.
- **Nothing is deleted.** Promotions are archived, never deleted (there is no `DELETE`). Coupons
  customers hold and orders that used them stay on record forever; the foreign keys refuse a delete.
- **Codes cannot be probed.** A code that does not work for the customer is always the same answer,
  `422 code_invalid`, whatever the reason (unknown, not started, ended, used up, not theirs).

### Audiences

| `audience` | Who can use it |
|---|---|
| `public` | Anyone who has the code |
| `personal` | Only a customer an admin issued a coupon to. The code does nothing for anyone else |
| `qualified` | One shared code that works for every customer who meets a `qualification` (below) |
| `loyalty` | A coupon issued automatically to each customer who earned it (milestones, frequency, birthday month). The code works for that customer only |
| `egg` | A hidden find: a coupon a customer discovers, with a hard limit on how many can (`max_discoveries`, 1 to 1000). The code works for those who found it only |

The audience of a promotion cannot be changed after it is created: make a new one.

### Qualification

`qualification` is `{"match": "all" | "any", "rules": [...]}` with 1 to 5 rules from a closed list.
There is no free-form expression. **Customers never see a qualification**: not in a coupon, an email,
an error or any response. The only customer-facing words are the promotion's own `title` and
`description`, so the rules cannot be read off the platform and played.

| `type` | Fields | True when |
|---|---|---|
| `orders_count` | `min` (1 to 1000) | at least `min` settled orders (a milestone) |
| `orders_in_window` | `min` (2 to 100), `days` (1 to 365) | at least `min` settled orders delivered in the last `days` days (frequency) |
| `lifetime_spend` | `min_usd_minor` (100 and up) | settled orders add up to at least this, in USD |
| `bulk_orders_count` | `min` (1 to 100) | at least `min` settled admin-created bulk orders (an organizer who comes back) |
| `birthday_month` | none | it is the customer's birthday month (customers.md) |
| `purchased_product` | `product_id` | a settled order contains that product |
| `purchased_collection` | `collection_id` | a settled order contains a product the collection shows |

Admin-created **bulk orders** (20 or more units, set up by the shop for a buyer) do not count toward `orders_count`, `orders_in_window` or `lifetime_spend`: one 100 unit order would otherwise read as a single order and its whole value. They are counted only by `bulk_orders_count`. What the reward for them is stays a promotion setting.

A **settled** order is one that was delivered at least `REWARD_SETTLE_DAYS` ago (default 30, 0 to 365)
and has never had a refund of any amount. A reward is issued after an order settles, never on payment,
so a customer cannot buy, claim and ask for a refund. Spend is counted in USD from the amount the
customer paid (`orders.total_usd_minor`, converted back with the rate frozen on the order, rounded
down), so the currency a customer pays in does not change what they qualify for.

Rules by audience:

- `loyalty`: a qualification is required and may only use `orders_count`, `orders_in_window`,
  `lifetime_spend`, `bulk_orders_count` and `birthday_month`. Rewards are for loyal customers; a single purchase is not
  loyalty (use an egg). Win-back is not automated: an admin issues it after review (a `personal`
  coupon).
- `qualified`: a qualification is required.
- `egg`: `max_discoveries` is required. A qualification is optional: with one, customers find the
  egg by meeting it; without one, anyone who enters the code finds it.
- `public` and `personal`: no qualification.

### Hidden finds (eggs)

A customer discovers an egg when they meet its rule (found by the sweep, below) or when they enter its
code at the cart and meet the rule. The first `max_discoveries` customers get it; after that it
is silent: the code is `422 code_invalid`, no email goes out, and nothing says it ever existed. The
count is taken under a lock on the promotion, so two customers cannot both take the last place.
Finding one sends a promotional email ("a hidden find") that names only what was found and, when
tied to a product or collection, where. Like every coupon it lasts until the promotion ends, never
longer than the window limit.

### Emails

All four are promotional mail (`marketing_emails` opt-in, unsubscribe link and one-click header, never
to a suppressed address; notify.md) and are sent **at most once per customer, promotion and stage**.
A customer who has not opted in is never mailed, never recorded, and still has the coupon in their
account.

| Template | When | To |
|---|---|---|
| `promotion_announcement` | once, when the promotion is activated and `send_email` is ticked (before it starts if it starts later: the email says when). Never for a draft, which can still change | everyone who qualifies and opted in, sent in batches. For `public` and `qualified` promotions only |
| `reward_issued` | the moment a loyalty coupon is issued | that customer |
| `egg_discovered` | the moment a hidden find is made | that customer |
| `promotion_reminder` | halfway through the window, and 48 hours before the end (only the halfway one when the window is under 96 hours) | customers it applies to who have not used it: `public` and `qualified` promotions with `send_email` ticked, and holders of an unused coupon (loyalty, egg and personal), who need no `send_email`. A sweep that was down sends one, not two |

`send_email` is a tick on the create form (a boolean, default `false`): ticked, the promotion emails the
customers it applies to when it is activated and reminds those who have not used it; unticked, nobody
is mailed about it. It can be changed while the promotion is a draft and is locked once it is active.
It applies to `public` and `qualified` promotions. Reminders are not incentives to hurry: the wording
is neutral and no code is made to expire sooner.

Every promotional email (these four and the cart reminder, orders.md) ends with the same footer: the
sender's postal address (`COMPANY_POSTAL_ADDRESS`), why the customer receives it, and a "Stop these
emails" link. Production with `NOTIFY_PROVIDER=brevo` refuses to boot without the address.

### Admin routes

All need an admin session; all changes are audited.

#### `PromotionCreate`

```json
{"name": "Autumn sale", "title": "10% off", "description": "Ten percent off your order",
 "code": "AUTUMN10", "audience": "public",
 "kind": "percent", "percent_bp": 1000,
 "max_discount_usd_minor": 2000, "min_subtotal_usd_minor": 5000,
 "scope": "order", "scope_ids": [],
 "starts_at": "2026-11-01T00:00:00Z", "ends_at": "2026-11-30T23:59:59Z",
 "total_cap": 500, "per_customer_cap": 1,
 "qualification": null, "max_discoveries": null, "send_email": false}
```

- `name` is yours; `title` and `description` are what the customer reads.
- `code`: 3 to 32 letters, digits, `-` or `_`; stored upper case; unique.
- `kind: percent` takes `percent_bp` (1 to 10000; 1500 is 15%) and optionally `max_discount_usd_minor`.
  `kind: fixed_amount` takes `amount_usd_minor`. Fixed amounts are USD and convert to the order's
  currency with the shop's rate.
- `scope`: `order` (everything), `collections` or `products` (then `scope_ids` names them; they must
  exist). A collection covers the products it shows, pinned or by rule, minus its exclusions.
- `min_subtotal_usd_minor` is judged on the whole order's items, before any discount.
- `starts_at` defaults to now. Times need a UTC offset (`Z`).
- `ends_at` is required.
- `qualification`, `max_discoveries` and `send_email`: see "Qualification", "Hidden finds" and "Emails".
  Unknown fields are refused (`422`), including `audience` on an edit.

#### Editing

While a promotion is a **draft**, anything can change except its audience. Once it is **active** only
`name`, `title`, `description`, `ends_at`, `total_cap` and `per_customer_cap` can: asking to change
the deal (`code`, `kind`, `percent_bp`, `amount_usd_minor`, the limits, `scope`, `scope_ids`,
`starts_at`, `qualification`, `max_discoveries`, `send_email`)
is `409 promotion_locked` and nothing changes. An ended or archived promotion cannot be edited.
`total_cap` cannot go below the number already used.

#### Promotion fields you get back

`state` says what it is right now: `draft`, `scheduled` (active, not started), `live`, `expired`,
`archived`. `status` is what is stored (the daily sweep moves `active` to `expired` after the end).

#### Audience numbers

`GET /admin/promotions/{id}/audience`:

```json
{"promotion_id": "…", "audience": "qualified", "state": "live",
 "qualifying_now": 240, "emailable": 180, "discovered": null, "discoveries_left": null,
 "granted": 12, "unused": 7, "held": 1, "redeemed": 4, "released": 0,
 "as_of": "2026-11-03T09:00:00Z"}
```

`granted` / `unused` count coupons issued and not yet used. `held` is orders that carry the offer but
are unpaid, `redeemed` orders that paid with it, `released` orders cancelled before paying.
Works on a **draft** too, so you can see how many customers qualify **before** activating, and again
after. `qualifying_now` is how many customers meet the rule today (`null` when there is no rule),
`emailable` how many of those opted in to promotional email (for a `public` code, everyone who has).
For an egg, `discovered` and `discoveries_left` count the finds. `redeemed` is how many orders paid
with it since it went live.

#### Issuing a coupon

`POST /admin/promotions/{id}/grants` gives one customer a coupon from a **personal** promotion (live,
not draft). `reason` is for you: it is saved with the coupon and in the audit log and is **never
shown to the customer**. The coupon lasts `ttl_days` (1 to 89; default the configured limit) and
never past the promotion's own end. A customer holds one coupon per promotion. Win-back offers are
issued this way, by an admin after review, never automatically.

`POST …/revoke` withdraws a coupon its holder has not used. Used, expired and already withdrawn
coupons cannot be revoked (409 `coupon_state`).

### Redemptions

A redemption follows its order:

| Order | Redemption | Coupon |
|---|---|---|
| Created at checkout (unpaid) | `held` (counts against the caps) | `used` |
| Paid | `consumed` | stays `used` |
| Cancelled **before** payment | `released` (the place is free again) | back to `available` (or `expired` if it ran out meanwhile) |
| Refunded or cancelled **after** payment | stays `consumed` | stays `used` |

A failed payment attempt leaves the order payable, so it keeps its offer. A refund never gives an
offer back: otherwise a customer could buy, refund and reuse it.

Caps are checked when the code is applied and again, under a lock on the promotion, at checkout, so
concurrent checkouts cannot overshoot.

**Holds lapse.** An unpaid order keeps its place for `PROMOTION_HOLD_HOURS` (default 24, 1 to 168).
After that the sweep gives the place back (`held` becomes `released`, the coupon returns to
`available`), so abandoned checkouts cannot use up a small `total_cap`. Orders with a payment in
flight keep theirs. The order itself is untouched and can still be paid:

- When the customer pays (`POST /payments/orders/{id}/pay`) the place is taken again if one is free,
  **before** any charge. If it is not (the promotion ended or ran out, or the coupon was used on
  another order) the answer is `409 promotion_hold_lapsed` and nothing is charged: the client tells
  the customer the offer is no longer available and offers to cancel the order and check out again.
- If a payment lands anyway (a payment that was already in flight), the price the customer was
  promised is honoured and the redemption becomes `consumed`.

### The customer's coupons

`GET /customers/me/coupons?state=&page=&page_size=` (customer): `state` is `available`, `used` or
`archived`.

```json
{"items": [{"id": "…", "code": "THANKYOU10", "title": "Thank you", "description": "…",
            "value": {"kind": "percent", "percent_bp": 1000, "amount_usd_minor": null},
            "expires_at": "2026-12-01T00:00:00Z", "status": "available",
            "archived_reason": null, "received_at": "2026-11-03T09:00:00Z"}],
 "total": 1, "page": 1, "page_size": 20, "pages": 1}
```

- Coupons that ran out or were withdrawn are `archived` (`archived_reason`: `expired` or
  `withdrawn`). They are **never deleted**; the list keeps them.
- `expires_at` is the earlier of the coupon's own expiry and the promotion's end.
- Nothing here says why the customer holds a coupon or who else does.
- To use one, show `code` and let the customer apply it to the cart.

### What the customer sees on the cart, quote and order

Cart and quote carry `promotion` and `discount_minor` (orders.md):

```json
"promotion": {"code": "AUTUMN10", "title": "10% off", "applied": true, "discount_minor": 500,
              "discount_limited": false, "notice": null, "issue": null, "min_subtotal_minor": null}
```

- `discount_limited: true` comes with a fixed `notice`: "This offer has a maximum saving on some items
  in your cart. Your discount has been adjusted." Show it as is.
- `applied: false` means the cart still has the code but it no longer works. `issue` says why:
  `code_invalid` (ended, used up, withdrawn…), `no_eligible_items` or `min_subtotal`. The discount is
  then 0, which changes the total, so checkout answers `409 price_changed` until the customer
  confirms the new total.
- The order freezes the discount: `price_breakdown.discount_minor`, `price_breakdown.promotion`
  (`code`, `title`, `discount_by_sku`) and `items[].discount_minor`. Editing a promotion later never
  changes an order that already has it.

### Audit actions

| `action` | `target_type` | `meta` |
|---|---|---|
| `promotion_created` | promotion | `name`, `audience`, `kind`, `ends_at` |
| `promotion_updated` | promotion | `changes` (`{field: [before, after]}`, including `qualification`, `max_discoveries` and `send_email`); not written when nothing changed |
| `promotion_activated` | promotion | |
| `promotion_archived` | promotion | |
| `promotion_granted` | promotion | `customer_id`, `grant_id`, `reason`, `expires_at` |
| `promotion_grant_revoked` | promotion | `grant_id`, `customer_id`, `reason` |

### Operations

`PROMOTION_MAX_DAYS` (default 89, 1 to 89) is the longest a promotion may run. `REWARD_SETTLE_DAYS`
(default 30, 0 to 365) is how long after delivery an order counts toward a reward.
`MIN_CHARGE_USD_MINOR` (50) and `PROMOTION_HOLD_HOURS` (24) are described under "The rules that always hold" and "Redemptions". Every 15 minutes
a sweep (`sync.promotion_rewards`, mirror `POST /internal/sync/promotion-rewards`, ops.md) sends
announcements, issues loyalty coupons, hands out hidden finds and sends reminders. It is bounded,
idempotent and safe to run twice. A daily sweep
(`sync.expire_promotions`, mirror `POST /internal/sync/expire-promotions`, ops.md) marks ended
promotions and unused coupons `expired`; it changes status only and deletes nothing.
Code attempts are limited to 20 per minute per customer.
