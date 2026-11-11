# Catalog API

## Overview

The Catalog domain holds what the shop sells: products with variants, images and print artwork, collections (manual and rule-based), store highlights, recommendations, and search. The storefront reads it to show products and answer searches; the admin console writes it. Reads are role-aware: the public sees only active products in the storefront view, while admins see everything including provider and sync detail. Products and collections are addressed in public URLs by a handle, `<slug>-<uid>`.

## Base URL

```
/api/v1/catalog
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

2 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`). 37 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist. 14 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### GET /highlights

The (up to 8) products the store features, in order.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "position": 0,
      "curated": true,
      "product": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "slug": "sunset-over-hills",
        "uid": "k3x9q2m7",
        "handle": "sunset-over-hills-k3x9q2m7",
        "title": "Sunset over hills",
        "description": "A calm evening landscape printed on matte poster paper.",
        "status": "active",
        "metafields": {
          "tags": [
            "landscape",
            "poster"
          ]
        },
        "variants": [
          null
        ],
        "images": [
          null
        ],
        "has_artwork": true,
        "artwork": [
          null
        ],
        "artwork_missing_placements": [],
        "rating_avg": 4.7,
        "rating_count": 12,
        "created_at": "2026-10-20T12:00:00Z",
        "updated_at": "2026-10-20T12:00:00Z"
      }
    }
  ],
  "curated_count": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The highlighted products in display order. |
| `items[].position` | integer | the spot in the list as shown, 0 first |
| `items[].curated` | boolean | false: filled in from what is trending because a pick was unavailable |
| `items[].product` | object | The product, in the storefront view (admins see the full view). |
| `curated_count` | integer | How many items are admin picks (the rest were filled in from what is trending). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unsupported_currency` | 422 | null | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /highlights/curated

The admin's raw picks, first spot first, each marked live or not (not live: the public list skips it).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "position": 0,
    "product_id": "550e8400-e29b-41d4-a716-446655440000",
    "handle": "sunset-over-hills-k3x9q2m7",
    "title": "Sunset over hills",
    "status": "active",
    "live": true
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].position` | integer | The spot, 0 first. |
| `[].product_id` | UUID string | Identifier of the product. |
| `[].handle` | string | The product's public handle. |
| `[].title` | string | The product's name. |
| `[].status` | string | The product's status. |
| `[].live` | boolean | buyable right now; false means the public list skips it |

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

### PUT /highlights

Replace the whole list (up to 8 products, first spot first; an empty list clears it).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_ids` | array of UUID string | Yes | Max 8 items | The complete list, first spot first (at most 8). Replaces what was there; an empty list clears it. Each product must be live. |

**Example**

```json
{
  "product_ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ]
}
```

**Response**

`200` `application/json`

```json
[
  {
    "position": 0,
    "product_id": "550e8400-e29b-41d4-a716-446655440000",
    "handle": "sunset-over-hills-k3x9q2m7",
    "title": "Sunset over hills",
    "status": "active",
    "live": true
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].position` | integer | The spot, 0 first. |
| `[].product_id` | UUID string | Identifier of the product. |
| `[].handle` | string | The product's public handle. |
| `[].title` | string | The product's name. |
| `[].status` | string | The product's status. |
| `[].live` | boolean | buyable right now; false means the public list skips it |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | A product id in the list does not exist; A product in the list is not live (active), so it cannot be a highlight |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `highlight_not_active` | 422 | null | - | A product in the list is not live (active), so it cannot be a highlight. `meta.product_ids` names the offenders. |
| `highlight_unknown_product` | 422 | null | - | A product id in the list does not exist. `meta.product_ids` names the offenders. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /products/{product_id}/recommendations

Products to show beside this one: pinned by an admin, bought with it, alike in title and tags, then what is trending, then what is new, so the list is never empty.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `limit` | integer | No | Min 1; Max 24; Default `8` | How many products to return (see the default and maximum in Constraints). |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "reason": {
        "source": "bought_together",
        "times": 14
      },
      "product": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "slug": "sunset-over-hills",
        "uid": "k3x9q2m7",
        "handle": "sunset-over-hills-k3x9q2m7",
        "title": "Sunset over hills",
        "description": "A calm evening landscape printed on matte poster paper.",
        "status": "active",
        "metafields": {
          "tags": [
            "landscape",
            "poster"
          ]
        },
        "variants": [
          null
        ],
        "images": [
          null
        ],
        "has_artwork": true,
        "artwork": [
          null
        ],
        "artwork_missing_placements": [],
        "rating_avg": 4.7,
        "rating_count": 12,
        "created_at": "2026-10-20T12:00:00Z",
        "updated_at": "2026-10-20T12:00:00Z"
      }
    }
  ],
  "personalized": false
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | Suggested products with the reason for each. |
| `items[].reason` | object | Why a product is suggested, in terms a person can read: `pinned` (an admin chose it), `bought_together` (customers bought it with this, `times` is how often), `similar` (alike in title and tags), `trending` (selling and viewed lately), `new` (the newest products). |
| `items[].reason.source` | enum string | `pinned` (an admin chose it), `bought_together`, `similar` (alike in title and tags), `trending` or `new`. |
| `items[].reason.times` | integer \| null | For `bought_together`, how often customers bought them together; null otherwise. |
| `items[].product` | object | The suggested product, in the storefront view. |
| `personalized` | boolean | Account picks only: whether they are built from the customer's own purchases (true) or are the general list because there is no history yet (false). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /recommendations/trending

What is selling and being looked at lately (the home page).

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `limit` | integer | No | Min 1; Max 24; Default `8` | How many products to return (see the default and maximum in Constraints). |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "reason": {
        "source": "bought_together",
        "times": 14
      },
      "product": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "slug": "sunset-over-hills",
        "uid": "k3x9q2m7",
        "handle": "sunset-over-hills-k3x9q2m7",
        "title": "Sunset over hills",
        "description": "A calm evening landscape printed on matte poster paper.",
        "status": "active",
        "metafields": {
          "tags": [
            "landscape",
            "poster"
          ]
        },
        "variants": [
          null
        ],
        "images": [
          null
        ],
        "has_artwork": true,
        "artwork": [
          null
        ],
        "artwork_missing_placements": [],
        "rating_avg": 4.7,
        "rating_count": 12,
        "created_at": "2026-10-20T12:00:00Z",
        "updated_at": "2026-10-20T12:00:00Z"
      }
    }
  ],
  "personalized": false
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | Suggested products with the reason for each. |
| `items[].reason` | object | Why a product is suggested, in terms a person can read: `pinned` (an admin chose it), `bought_together` (customers bought it with this, `times` is how often), `similar` (alike in title and tags), `trending` (selling and viewed lately), `new` (the newest products). |
| `items[].reason.source` | enum string | `pinned` (an admin chose it), `bought_together`, `similar` (alike in title and tags), `trending` or `new`. |
| `items[].reason.times` | integer \| null | For `bought_together`, how often customers bought them together; null otherwise. |
| `items[].product` | object | The suggested product, in the storefront view. |
| `personalized` | boolean | Account picks only: whether they are built from the customer's own purchases (true) or are the general list because there is no history yet (false). |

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

### GET /recommendations/cart

Products that go with what is in the caller's active cart, never what is already in it.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `limit` | integer | No | Min 1; Max 24; Default `8` | How many products to return (1 to 24, default 8). |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "reason": {
        "source": "bought_together",
        "times": 14
      },
      "product": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "slug": "sunset-over-hills",
        "uid": "k3x9q2m7",
        "handle": "sunset-over-hills-k3x9q2m7",
        "title": "Sunset over hills",
        "description": "A calm evening landscape printed on matte poster paper.",
        "status": "active",
        "metafields": {
          "tags": [
            "landscape",
            "poster"
          ]
        },
        "variants": [
          null
        ],
        "images": [
          null
        ],
        "has_artwork": true,
        "artwork": [
          null
        ],
        "artwork_missing_placements": [],
        "rating_avg": 4.7,
        "rating_count": 12,
        "created_at": "2026-10-20T12:00:00Z",
        "updated_at": "2026-10-20T12:00:00Z"
      }
    }
  ],
  "personalized": false
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | Suggested products with the reason for each. |
| `items[].reason` | object | Why a product is suggested, in terms a person can read: `pinned` (an admin chose it), `bought_together` (customers bought it with this, `times` is how often), `similar` (alike in title and tags), `trending` (selling and viewed lately), `new` (the newest products). |
| `items[].reason.source` | enum string | `pinned` (an admin chose it), `bought_together`, `similar` (alike in title and tags), `trending` or `new`. |
| `items[].reason.times` | integer \| null | For `bought_together`, how often customers bought them together; null otherwise. |
| `items[].product` | object | The suggested product, in the storefront view. |
| `personalized` | boolean | Account picks only: whether they are built from the customer's own purchases (true) or are the general list because there is no history yet (false). |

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

### GET /recommendations/me

Picks for the caller from what they have bought, never what they already own.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `limit` | integer | No | Min 1; Max 24; Default `8` | How many products to return (1 to 24, default 8). |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "reason": {
        "source": "bought_together",
        "times": 14
      },
      "product": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "slug": "sunset-over-hills",
        "uid": "k3x9q2m7",
        "handle": "sunset-over-hills-k3x9q2m7",
        "title": "Sunset over hills",
        "description": "A calm evening landscape printed on matte poster paper.",
        "status": "active",
        "metafields": {
          "tags": [
            "landscape",
            "poster"
          ]
        },
        "variants": [
          null
        ],
        "images": [
          null
        ],
        "has_artwork": true,
        "artwork": [
          null
        ],
        "artwork_missing_placements": [],
        "rating_avg": 4.7,
        "rating_count": 12,
        "created_at": "2026-10-20T12:00:00Z",
        "updated_at": "2026-10-20T12:00:00Z"
      }
    }
  ],
  "personalized": false
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | Suggested products with the reason for each. |
| `items[].reason` | object | Why a product is suggested, in terms a person can read: `pinned` (an admin chose it), `bought_together` (customers bought it with this, `times` is how often), `similar` (alike in title and tags), `trending` (selling and viewed lately), `new` (the newest products). |
| `items[].reason.source` | enum string | `pinned` (an admin chose it), `bought_together`, `similar` (alike in title and tags), `trending` or `new`. |
| `items[].reason.times` | integer \| null | For `bought_together`, how often customers bought them together; null otherwise. |
| `items[].product` | object | The suggested product, in the storefront view. |
| `personalized` | boolean | Account picks only: whether they are built from the customer's own purchases (true) or are the general list because there is no history yet (false). |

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

### POST /products/{product_id}/view

Tell us a product page was viewed.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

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

### GET /products/{product_id}/recommendation-overrides

The products pinned to, or excluded from, this product's recommendations (admin).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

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
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "related_id": "550e8400-e29b-41d4-a716-446655440000",
      "slug": "forest-trail",
      "title": "Forest trail",
      "action": "pin",
      "position": 0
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
| `items[].product_id` | UUID string | Identifier of the product. |
| `items[].related_id` | UUID string | Identifier of the related. |
| `items[].slug` | string | The related product's slug. |
| `items[].title` | string | The related product's name. |
| `items[].action` | enum string | `pin` (always recommend, first) or `exclude` (never recommend). |
| `items[].position` | integer | Order among the pins, 0 first. |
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
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/recommendation-overrides

Pin a product so it always leads this product's recommendations, or exclude it so it is never shown there.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `related_id` | UUID string | Yes | - | Identifier of the related. |
| `action` | enum string | Yes | One of: `pin`, `exclude` | `pin` or `exclude`. |

**Example**

```json
{
  "related_id": "550e8400-e29b-41d4-a716-446655440000",
  "action": "pin"
}
```

**Response**

`201` `application/json` when the override is added, `200` with the same body when it replaced the other action (a pin switched to an exclusion, or back) or was already so.

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "related_id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "forest-trail",
  "title": "Forest trail",
  "action": "pin",
  "position": 0
}
```

| Field | Type | Notes |
|---|---|---|
| `product_id` | UUID string | Identifier of the product. |
| `related_id` | UUID string | Identifier of the related. |
| `slug` | string | The related product's slug. |
| `title` | string | The related product's name. |
| `action` | enum string | `pin` (always recommend, first) or `exclude` (never recommend). |
| `position` | integer | Order among the pins, 0 first. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created: the override was added |
| `200` | The override replaced the other action on that product, or was already so; nothing changes the second time |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | A product cannot be recommended on its own page |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `recommendation_self` | 422 | null | - | A product cannot be recommended on its own page. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /products/{product_id}/recommendation-overrides/order

Set the order the pinned products lead in.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `related_ids` | array of UUID string | Yes | Max 100 items | Every pinned product exactly once, in the order they should lead. |

**Example**

```json
{
  "related_ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ]
}
```

**Response**

`200` `application/json`

```json
[
  {
    "product_id": "550e8400-e29b-41d4-a716-446655440000",
    "related_id": "550e8400-e29b-41d4-a716-446655440000",
    "slug": "forest-trail",
    "title": "Forest trail",
    "action": "pin",
    "position": 0
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].product_id` | UUID string | Identifier of the product. |
| `[].related_id` | UUID string | Identifier of the related. |
| `[].slug` | string | The related product's slug. |
| `[].title` | string | The related product's name. |
| `[].action` | enum string | `pin` (always recommend, first) or `exclude` (never recommend). |
| `[].position` | integer | Order among the pins, 0 first. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The submitted order must list every pinned product exactly once; nothing changed |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `pin_order_mismatch` | 422 | null | - | The submitted order must list every pinned product exactly once; nothing changed. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /products/{product_id}/recommendation-overrides/{related_id}

Admin: removes one pin or exclusion so the product returns to being recommended by the automatic rules.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |
| `related_id` | UUID string | Yes | - | Identifier of the related. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No such recommendation override exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `override_not_found` | 404 | null | - | No such recommendation override exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /recommendations/refresh

Refresh recommendations now for a group of products: one product, a list, a collection, a tag, anything a collection rule can match, or all (with `confirm`).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `scope` | enum string | Yes | One of: `product`, `products`, `collection`, `tag`, `rule`, `all` | `product`, `products`, `collection`, `tag`, `rule` or `all` (needs `confirm`). Send exactly the matching target field. |
| `product_id` | UUID string \| null | No | - | Identifier of the product. |
| `product_ids` | array of UUID string \| null | No | Min 1 items; Max 100 items | For `products`: 1 to 100 product ids. |
| `collection_id` | UUID string \| null | No | - | Identifier of the collection. |
| `tag` | string \| null | No | Min length 1; Max length 100 | For `tag`: the tag. |
| `rule` | object \| null | No | - | Membership computed from product data: `all` conditions, or `any` of them. |
| `rule.match` | enum string | No | One of: `all`, `any`; Default `"all"` | `all` (every condition must hold) or `any`. |
| `rule.conditions` | array of object | Yes | Min 1 items; Max 10 items | 1 to 10 tests a product must pass. |
| `rule.conditions[].field` | enum string | Yes | One of: `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale`, `available` | `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale` or `available`. |
| `rule.conditions[].op` | enum string | Yes | One of: `contains`, `not_contains`, `equals`, `not_equals`, `starts_with`, `gte`, `lte`, `is` | Which comparison: text fields take `contains`, `not_contains`, `equals`, `starts_with` (`tag` takes `equals`/`not_equals`, `option` takes `equals`); numbers take `gte`/`lte`; booleans take `is`. |
| `rule.conditions[].value` | string \| integer \| boolean | Yes | - | Text (1 to 100 characters), an integer, or true/false, depending on `field`. |
| `rule.conditions[].name` | string \| null | No | Min length 1; Max length 100 | The option name; required for `option` conditions and not allowed otherwise. |
| `confirm` | boolean | No | Default `false` | Required (`true`) for `all`. |
| `count_orders` | boolean | No | Default `false` | Also count newly paid orders now instead of at the next scheduled run. |
| `trending` | boolean | No | Default `false` | Also rebuild the trending list now. |

**Example**

```json
{
  "scope": "product",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_ids": null,
  "collection_id": null,
  "tag": null,
  "rule": null,
  "confirm": false,
  "count_orders": false,
  "trending": false
}
```

**Response**

`200` `application/json` when the lists were rebuilt during the request (`mode` is `inline`, or `none` when nothing in the scope is live). `202` with the same body when the scope was larger than 25 live products and was put at the front of the scheduled refresh (`mode` is `queued`, `queued` says how many).

```json
{
  "scope": "product",
  "matched": 1,
  "mode": "inline",
  "recomputed": 0,
  "pushed": 0,
  "slow": 0,
  "queued": 0,
  "orders": null,
  "trending": null
}
```

| Field | Type | Notes |
|---|---|---|
| `scope` | string | The scope that was refreshed. |
| `matched` | integer | live products in the scope |
| `mode` | enum string | `inline` (rebuilt during the request), `queued` (put at the front of the scheduled refresh), `none` or `skipped`. |
| `recomputed` | integer | inline: lists rebuilt during this request |
| `pushed` | integer | inline: neighbour lists that gained one of them |
| `slow` | integer | inline: lists that timed out and were stored empty |
| `queued` | integer | queued: lists put at the front of the scheduled refresh |
| `orders` | object \| null | count_orders: what was counted, or why not |
| `trending` | object \| null | trending: what was rebuilt, or why not |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success: rebuilt during the request, or nothing in the scope is live |
| `202` | Accepted: the scope is larger than 25 live products and was queued for the scheduled refresh |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one); No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`): the scope names the wrong target field, or `all` was sent without `confirm: true` (there is no `409` on this route) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | No category with this id or handle exists. | `DELETE /categories/{category_id}`; `DELETE /categories/{category_id}/images/{slot}`; `GET /categories/handle/{handle}`; `GET /categories/{category_id}`; `PATCH /categories/{category_id}`; `PATCH /products/{product_id}`; `POST /categories/{category_id}/products/publish`; `PUT /categories/{category_id}/images/{slot}` |
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /recommendations/status

How current recommendations are: how far orders are counted, when trending was last rebuilt, and how many live products still have no similar list (admin).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "counted_through": "2026-10-20T12:00:00Z",
  "uncounted_orders": 1,
  "trending_built_at": "2026-10-20T12:00:00Z",
  "trending_stale": false,
  "trending_listed": 20,
  "live_products": 120,
  "live_products_with_similar": 118,
  "oldest_similar": "2026-10-20T12:00:00Z",
  "products_with_sales_or_views": 80,
  "pairs": 340,
  "held_back_products": 1,
  "refund_rate_average": 1.5,
  "refunds_counted_through": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `counted_through` | ISO 8601 UTC string \| null | Orders up to this time have been counted; null if none yet. |
| `uncounted_orders` | integer | settled paid orders waiting to be counted (capped at 1000) |
| `trending_built_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `trending_stale` | boolean | True when the trending list is older than it should be. |
| `trending_listed` | integer | Products on the trending list. |
| `live_products` | integer | Live products. |
| `live_products_with_similar` | integer | Live products that have a similar-products list. |
| `oldest_similar` | ISO 8601 UTC string \| null | When the stalest similar list was built; null if none. |
| `products_with_sales_or_views` | integer | Products with counters. |
| `pairs` | integer | Bought-together pairs known. |
| `held_back_products` | integer | kept out of recommendations for a high refund rate |
| `refund_rate_average` | number | the catalog average that "unusually high" is measured against |
| `refunds_counted_through` | ISO 8601 UTC string \| null | Refund decisions up to this time are folded in; null if none yet. |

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

### GET /recommendations/quality

Products with refunds, worst first by refund rate (admin).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `held_back` | boolean \| null | No | - | `true` lists only products held back from recommendations for a high refund rate; `false` only the others; omit for all. |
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
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "handle": "sunset-over-hills-k3x9q2m7",
      "title": "Sunset over hills",
      "status": "active",
      "units": 1.5,
      "refunded": 1.5,
      "raw_rate": 1.5,
      "rate": 1.5,
      "held_back": false
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1,
  "average_rate": 0.03,
  "thresholds": {
    "min_units": 20,
    "min_rate": 0.1,
    "multiple_of_average": 3
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].product_id` | UUID string | Identifier of the product. |
| `items[].handle` | string | The product's public handle. |
| `items[].title` | string | The product's name. |
| `items[].status` | string | The product's status. |
| `items[].units` | number | sold, faded with a 90 day half-life |
| `items[].refunded` | number | refunded unit-equivalents (reason weighted), same fading |
| `items[].raw_rate` | number | refunded / units |
| `items[].rate` | number | smoothed toward the catalog average; this is what is judged |
| `items[].held_back` | boolean | True when the product is kept out of recommendations for a high refund rate. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |
| `average_rate` | number | The catalog-wide refund rate that "unusually high" is measured against. |
| `thresholds` | object | When a product is held back: all three at once. |
| `thresholds.min_units` | integer | Minimum (faded) units sold before a product can be flagged. |
| `thresholds.min_rate` | number | Minimum refunded share of sales. |
| `thresholds.multiple_of_average` | integer | And at least this many times the catalog average. |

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

### GET /products/{product_id}/quality

One product's refund rate and where the refunds come from over the last `days` days: by reason, and by variant with units sold beside them (admin).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `days` | integer | No | Min 7; Max 365; Default `180` | Look-back window in days, 7 to 365 (default 180). |

**Response**

`200` `application/json`

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "units": 40.5,
  "refunded": 3.0,
  "raw_rate": 0.074,
  "rate": 0.05,
  "held_back": false,
  "average_rate": 0.03,
  "thresholds": {
    "min_units": 20,
    "min_rate": 0.1,
    "multiple_of_average": 3
  },
  "days": 180,
  "by_reason": [
    {
      "key": "defect",
      "refunds": 2,
      "units": 2.0
    }
  ],
  "by_variant": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "title": "18x24",
      "sold": 30,
      "refunded": 2.0
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `product_id` | UUID string | Identifier of the product. |
| `handle` | string | The product's public handle. |
| `title` | string | The product's name. |
| `units` | number | Units sold, faded over time. |
| `refunded` | number | Refunded unit-equivalents, reason weighted. |
| `raw_rate` | number | Refunded share of sales before smoothing. |
| `rate` | number | Smoothed toward the catalog average; this is the rate judged. |
| `held_back` | boolean | True when held back. |
| `average_rate` | number | The catalog-wide refund rate. |
| `thresholds` | object | When a product is held back: all three at once. |
| `thresholds.min_units` | integer | Minimum (faded) units sold before a product can be flagged. |
| `thresholds.min_rate` | number | Minimum refunded share of sales. |
| `thresholds.multiple_of_average` | integer | And at least this many times the catalog average. |
| `days` | integer | Look-back window in days, 7 to 365 (default 180). |
| `by_reason` | array of object | Approved refunds per reason. |
| `by_reason[].key` | string | The refund reason (`defect`, `lost`, `preference`, `cancel_pre_production`). |
| `by_reason[].refunds` | integer | approved refund requests |
| `by_reason[].units` | number | refunded unit-equivalents (not reason weighted) |
| `by_variant` | array of object | Sales and refunds per variant, worst first. |
| `by_variant[].variant_id` | UUID string \| null | Identifier of the variant. |
| `by_variant[].title` | string | The variant's name. |
| `by_variant[].sold` | integer | Units sold. |
| `by_variant[].refunded` | number | Refunded unit-equivalents. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products

Admin: creates a draft product, optionally with its first variants.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slug` | string | Yes | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | Plain words for the URL, lower case with hyphens. Does not have to be unique; the public handle adds a unique `uid`. |
| `title` | string | Yes | Min length 1; Max length 255 | Product name. |
| `description` | string \| null | No | Max length 20000 | Up to 20,000 characters; newlines are allowed. |
| `metafields` | object | No | - | Free-form object (up to 16 KiB). The reserved keys `provider`, `sync`, `images_meta`, `version` and `owner_tags` are refused; owner tags are set on edit through the `owner_tags` field. |
| `variants` | array of object | No | Max 100 items | Initial variants (up to 100). SKUs are globally unique. |
| `variants[].sku` | string | Yes | Min length 1; Max length 128 | Stock keeping unit, globally unique and immutable. |
| `variants[].title` | string | Yes | Min length 1; Max length 255 | Variant name, e.g. `Large / Blue`. |
| `variants[].price_minor` | integer | Yes | Min 1.0; Max 2147483647.0 | Price in minor units of USD, 1 to 2147483647. |
| `variants[].compare_at_minor` | integer \| null | No | Min 0.0; Max 2147483647.0 | Optional "was" price; must be at least `price_minor`. |
| `variants[].attributes` | object | No | - | Free-form object (up to 4 KiB), e.g. `{"Size": "L", "listed": true}`. Sync-owned keys (`provider`, `provider_variant_id`, `provider_enabled`, `provider_available`, `provider_price_minor`, `cost_minor`, `grams`, `express_eligible`, `economy_eligible`) are refused. |
| `variants[].position` | integer | No | Min 0.0; Max 10000.0; Default `0` | Order among the product's variants, 0 to 10000; unique per product. |

**Example**

```json
{
  "slug": "sunset-over-hills",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0
    }
  ]
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once; the part of the handle that identifies the product. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Product name. |
| `description` | string \| null | Plain text; may contain newlines. Null when none. |
| `status` | string | `draft`, `active` or `archived`. |
| `metafields` | object | Free-form object, including `tags`, `options` and the size guide for imported products. Admins see all of it. |
| `variants` | array of object | The product's variants. |
| `variants[].id` | UUID string | Stable identifier. |
| `variants[].product_id` | UUID string | Identifier of the product. |
| `variants[].sku` | string | Stock keeping unit. Immutable. |
| `variants[].title` | string | Variant name. |
| `variants[].price_minor` | integer | Price in minor units of USD. |
| `variants[].compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `variants[].attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `variants[].position` | integer | Order among the product's variants, 0 first. |
| `variants[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `variants[].updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `images` | array of object | Mockup images (not the print files). |
| `images[].id` | UUID string | Stable identifier. |
| `images[].product_id` | UUID string | Identifier of the product. |
| `images[].variant_id` | UUID string \| null | Identifier of the variant. |
| `images[].url` | string | The original image. |
| `images[].alt` | string \| null | Alternative text; null when none. |
| `images[].position` | integer | Order among the product's images, 0 first. |
| `images[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `images[].width` | integer \| null | Pixel width of the original; null if unknown. |
| `images[].height` | integer \| null | Pixel height of the original; null if unknown. |
| `images[].renditions` | array of object | Resized WebP copies, smallest first, filled in shortly after the image is added. Use them for `srcset` and fall back to `url` while the list is empty. |
| `images[].renditions[].width` | integer | Pixel width. |
| `images[].renditions[].height` | integer | Pixel height. |
| `images[].renditions[].url` | string | Address of this size. |
| `images[].thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `has_artwork` | boolean | True when the product has at least one print file. Admin views only. |
| `artwork` | array of object | The current print file per position. Admin views only. |
| `artwork[].id` | UUID string | Stable identifier. |
| `artwork[].placement` | string | Print position, e.g. `front`. |
| `artwork[].source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `artwork[].content_type` | string | MIME type of the file. |
| `artwork[].byte_size` | integer | File size in bytes. |
| `artwork[].sha256` | string | Content hash of the file. |
| `artwork[].width_px` | integer \| null | Pixel width; null for PDFs. |
| `artwork[].height_px` | integer \| null | Pixel height; null for PDFs. |
| `artwork[].storage_key` | string | Where the file lives in storage. |
| `artwork[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `artwork[].url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |
| `artwork_missing_placements` | array of string | Print positions Printify has a design on that we hold no file for. Admin views only. |
| `rating_avg` | number \| null | Average of approved reviews; null until one is approved. |
| `rating_count` | integer | Number of approved reviews. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | A variant SKU or position collides with another variant of the product (including two in one request) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_conflict` | 409 | null | - | A variant SKU or position collides with another variant of the product (including two in one request). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Every admin write in this domain is recorded in the audit log with the admin, the target and the field names changed (never values). SKUs are globally unique and variant positions are unique per product; a collision is `409 variant_conflict`, including two variants with the same SKU in one request.

### GET /products

`artwork=missing|present` (admin only) filters by whether the product has any print file.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `artwork` | enum string \| null | No | One of: `present`, `missing` | Admin only. `missing` keeps products with no print file at all; `present` keeps products with at least one. A non-admin sending it gets `403 admin_required`. |
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "slug": "sunset-over-hills",
      "uid": "k3x9q2m7",
      "handle": "sunset-over-hills-k3x9q2m7",
      "title": "Sunset over hills",
      "description": "A calm evening landscape printed on matte poster paper.",
      "status": "active",
      "metafields": {
        "tags": [
          "landscape",
          "poster"
        ]
      },
      "variants": [
        {
          "id": null,
          "product_id": null,
          "sku": "POSTER-18X24",
          "title": "18x24",
          "price_minor": 2500,
          "compare_at_minor": null,
          "attributes": {
            "Size": "18x24",
            "listed": true
          },
          "position": 0,
          "created_at": null,
          "updated_at": null
        }
      ],
      "images": [
        {
          "id": null,
          "product_id": null,
          "variant_id": null,
          "url": "https://cdn.example.com/products/sunset-front.jpg",
          "alt": "Poster showing a sunset over rolling hills",
          "position": 0,
          "created_at": null,
          "width": 2400,
          "height": 3200,
          "renditions": [
            {
              "width": 480,
              "height": 640,
              "url": "https://cdn.example.com/products/sunset-front-480.webp"
            }
          ],
          "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
        }
      ],
      "has_artwork": true,
      "artwork": [
        {
          "id": null,
          "placement": "front",
          "source": "own",
          "content_type": "image/png",
          "byte_size": 4200000,
          "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          "width_px": 4500,
          "height_px": 5400,
          "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
          "created_at": null,
          "url": null
        }
      ],
      "artwork_missing_placements": [],
      "rating_avg": 4.7,
      "rating_count": 12,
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
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `403` | The filter is only available to admins |
| `422` | A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `admin_required` | 403 | null | - | The filter is only available to admins. |
| `validation_error` | 422 | null | - | A field failed validation. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /search

Search products by words, with filters, sorting and optional facet counts.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `q` | string \| null | No | Max length 200 | The words to search for (up to 200 characters, cleaned and cut at 100). Supports `"phrases"`, `-exclusions`, `or`, prefixes and synonyms. Omit to list products newest first. |
| `tag` | array of string | No | Default `[]` | Repeat the parameter (up to 4); the product must have every tag given. |
| `option` | array of string | No | Default `[]` | Repeat the parameter (up to 3) as `Name:Value`, e.g. `Size:Large`; a buyable variant must have that option value. Names are canonical (`Color`, `Size`); an older spelling such as `Colors:Red` is read as `Color:Red`. |
| `type` | string \| null | No | Max length 120 | Keeps one category: its `handle` (the uid decides, so an old slug works) or its slug; `t_shirts` style slugs from the old product types still work. A value that names no category matches nothing, it is not an error. Categories are listed by `GET /categories`. |
| `colour` | array of string | No | Default `[]`; up to 4; each one of `black`, `white`, `grey`, `navy`, `blue`, `purple`, `pink`, `red`, `orange`, `yellow`, `green`, `brown`, `natural` | Repeat the parameter; keeps products with a buyable variant in **any** of these colour families. |
| `collection` | UUID \| null | No | - | Search within one collection (pinned members and rule matches, less exclusions). With no `q` and `sort=relevance`, results keep the collection's own order. An unknown id is `404 collection_not_found`. |
| `min_price` | integer \| null | No | Min 0; Max 2147483647 | Lowest price in the asked `currency`, in minor units, judged on the cheapest buyable variant. |
| `max_price` | integer \| null | No | Min 0; Max 2147483647 | Highest price in the asked `currency`, in minor units, judged on the cheapest buyable variant. |
| `on_sale` | boolean \| null | No | - | `true` keeps products with a buyable variant whose compare-at price is above its price; `false` the others. |
| `available` | boolean \| null | No | - | `true` keeps products with at least one variant that can be bought now; `false` the others. |
| `min_rating` | number \| null | No | Min 1; Max 5 | 1 to 5. Keeps products whose approved-review average is at least this, counting only products with at least 3 approved reviews. |
| `sort` | enum string | No | One of: `relevance`, `newest`, `price_asc`, `price_desc`, `rating`; Default `"relevance"` | `relevance` (default), `newest`, `price_asc`, `price_desc` or `rating`. Products with no buyable price sort last; for `rating`, products without enough reviews sort last. |
| `facets` | boolean | No | Default `false` | `true` adds `facets` counted over everything matched, not just this page. |
| `status` | enum string \| null | No | One of: `draft`, `active`, `archived` | Admin only: list products in this status (`draft`, `active`, `archived`) instead of live ones. A non-admin gets `403 admin_required`. |
| `count` | boolean | No | Default `true` | `false` keeps this call out of the anonymous search count (see Notes). Send it when the same words are searched again with another filter, sort or refresh. It never changes the results and never raises the count. |
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "slug": "sunset-over-hills",
      "uid": "k3x9q2m7",
      "handle": "sunset-over-hills-k3x9q2m7",
      "title": "Sunset over hills",
      "description": "A calm evening landscape printed on matte poster paper.",
      "status": "active",
      "metafields": {
        "tags": [
          "landscape",
          "poster"
        ]
      },
      "variants": [
        {
          "id": null,
          "product_id": null,
          "sku": "POSTER-18X24",
          "title": "18x24",
          "price_minor": 2500,
          "compare_at_minor": null,
          "attributes": {
            "Size": "18x24",
            "listed": true
          },
          "position": 0,
          "created_at": null,
          "updated_at": null
        }
      ],
      "images": [
        {
          "id": null,
          "product_id": null,
          "variant_id": null,
          "url": "https://cdn.example.com/products/sunset-front.jpg",
          "alt": "Poster showing a sunset over rolling hills",
          "position": 0,
          "created_at": null,
          "width": 2400,
          "height": 3200,
          "renditions": [
            {
              "width": 480,
              "height": 640,
              "url": "https://cdn.example.com/products/sunset-front-480.webp"
            }
          ],
          "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
        }
      ],
      "has_artwork": true,
      "artwork": [
        {
          "id": null,
          "placement": "front",
          "source": "own",
          "content_type": "image/png",
          "byte_size": 4200000,
          "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          "width_px": 4500,
          "height_px": 5400,
          "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
          "created_at": null,
          "url": null
        }
      ],
      "artwork_missing_placements": [],
      "rating_avg": 4.7,
      "rating_count": 12,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1,
  "query": "sunset poster",
  "sort": "relevance",
  "fuzzy": false,
  "suggestion": null,
  "facets": null
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |
| `query` | string | The cleaned query that was run. |
| `sort` | string | `relevance` (default), `newest`, `price_asc`, `price_desc` or `rating`. Products with no buyable price sort last; for `rating`, products without enough reviews sort last. |
| `fuzzy` | boolean | True when nothing matched exactly and these are the close matches (typo tolerance). |
| `suggestion` | string \| null | The corrected query when it is clear what was meant; null otherwise. |
| `facets` | object \| null | `true` adds `facets` counted over everything matched, not just this page. |
| `facets.categories` | array of `{handle, name, count, size_label}` | Products per category, busiest first. Counted **without** the `type` filter, so every category shows what choosing it would give. Only categories customers may browse are listed: not hidden ones and not "Others". Pass `handle` as `type`; `size_label` is what to call the size filter once that category is picked. |
| `facets.colour_families` | array of `{value, count}` | Products with a buyable variant per colour family. Counted **without** the `colour` filter. |
| `facets.options` | object | Option name to its values with product counts, counted **with** every filter, so after `type=mugs` it lists mug sizes only. |
| `items[].category` | object \| null | The product's category (`id`, `uid`, `slug`, `handle`, `name`) in the storefront view; null when its category is hidden or is "Others". The admin view always names the category and adds `category_source`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `403` | The filter is only available to admins |
| `404` | `collection` names no collection (`collection_not_found`) |
| `422` | The requested currency has no fresh exchange rate, so prices cannot be shown in it; The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `admin_required` | 403 | null | - | The filter is only available to admins. |
| `collection_not_found` | 404 | null | - | `collection` names no collection. |
| `currency_unavailable` | 422 | null | - | The requested currency has no fresh exchange rate, so prices cannot be shown in it. |
| `invalid_category_words` | 422 | An entry in `words` or `exclude_words` is not one word of letters and digits, there are more than 60, or a word is in both lists. | `PATCH /categories/{category_id}`; `POST /categories` |
| `invalid_order` | 422 | `category_ids` must list every category except "Others" exactly once; nothing changed. `meta` has `missing`, `unexpected` and `repeated`. | `PUT /categories/order` |
| `invalid_search_filter` | 422 | null | - | The search filters are not valid: too many tags, options or colours, an `option` that is not `Name:Value`, an unknown colour family, a blank tag, or `min_price` above `max_price`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Full-text search that runs in the database. Words are matched in the title (weighted most), tags, then description. If nothing matches exactly the close matches are returned with `fuzzy: true` and, when it is clear what was meant, a corrected `suggestion`. A currency with no fresh exchange rate prices nothing: price filters are refused with `422 currency_unavailable`. Each first-page public search adds one to an anonymous (day, term) count; nothing about the searcher is stored. The count cannot tell a new search from the same words searched again with another filter, sort or refresh, so a client sends `count=false` for those: one shopper refining a search then counts once. Debounce as-you-type calls.

### GET /suggest

As-you-type suggestions: live products whose title or tags contain the text, with their first picture and "from" price, and popular searches that start with it. With no text, the most searched terms.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `q` | string | No | Max length 200; Default `""` | The text typed so far. Empty: popular searches only (what a search box shows before typing). One character: nothing. |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code for `products[].price_from_minor`. |

**Response**

`200` `application/json`

```json
{
  "query": "sun",
  "currency": "USD",
  "queries": [
    "sunset poster"
  ],
  "products": [
    {
      "title": "Sunset over hills",
      "slug": "sunset-over-hills",
      "handle": "sunset-over-hills-k3x9q2m7",
      "category": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "uid": "k3x9q2m7",
        "slug": "wall-art",
        "handle": "wall-art-k3x9q2m7",
        "name": "Wall Art"
      },
      "image": {
        "url": "https://cdn.example.com/products/sunset-front.jpg",
        "alt": "Poster showing a sunset over rolling hills",
        "position": 0,
        "width": 2400,
        "height": 3200,
        "renditions": [
          {
            "width": 480,
            "height": 640,
            "url": "https://cdn.example.com/products/sunset-front-480.webp"
          }
        ],
        "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw==",
        "variant_ids": []
      },
      "price_from_minor": 2500
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `query` | string | The text asked about, cleaned the same way as `GET /search` (Unicode normalized, control characters and extra spaces removed, cut at 100 characters), so it can differ from what was typed. A client that matches a response to the text it sent compares against the cleaned text. |
| `currency` | string | The currency `products[].price_from_minor` is in. |
| `queries` | array of string | Up to 5 popular searches that start with the text; with no text, the 5 most searched. |
| `products` | array of object | Up to 8 live products whose title or tags contain the text. Empty for an empty or one-character `q`. |
| `products[].title` | string | Product name. |
| `products[].slug` | string | Plain words for the URL. |
| `products[].handle` | string | Canonical public path segment. |
| `products[].category` | object \| null | The product's category (`id`, `uid`, `slug`, `handle`, `name`); null when it is hidden or "Others". |
| `products[].image` | object \| null | The first storefront picture (same shape as a product's `images[]`); null when it has none. |
| `products[].price_from_minor` | integer \| null | The cheapest buyable price in `currency`, as on the product page; null when nothing can be bought or the currency has no fresh rate. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `422` | Request validation failed (`validation_error`), or an unsupported `currency` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Nothing is counted or remembered. A past search is offered only after 5 or more searches that mostly found results, with or without text typed. Debounce as-you-type calls.

### GET /search/insights

What shoppers search for and what does not give them what they asked for, over the last `days` (admin): words that match nothing, words that match only sold-out designs, words that match only by a typo, and a total per day.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `days` | integer | No | Min 1; Max 730; Default `30` | Look-back window in days, 1 to 730 (default 30). |
| `limit` | integer | No | Min 1; Max 200; Default `50` | Terms per list, 1 to 200 (default 50). |
| `min_count` | integer | No | Min 1; Max 1000; Default `2` | Terms searched fewer times than this are left out, so a one-off query is never shown (default 2). |

**Response**

`200` `application/json`

```json
{
  "days": 30,
  "min_count": 2,
  "searches": 420,
  "zero_result_searches": 18,
  "near_miss_searches": 9,
  "unavailable_searches": 14,
  "distinct_terms": 96,
  "top": [
    {
      "term": "sunset poster",
      "searches": 34,
      "zero_results": 0,
      "near_misses": 0,
      "unavailable": 0
    }
  ],
  "zero_results": [
    {
      "term": "neon sign",
      "searches": 6,
      "zero_results": 6,
      "near_misses": 0,
      "unavailable": 0
    }
  ],
  "near_misses": [
    {
      "term": "hodie",
      "searches": 4,
      "zero_results": 0,
      "near_misses": 4,
      "unavailable": 0
    }
  ],
  "unavailable": [
    {
      "term": "gather round blanket",
      "searches": 8,
      "zero_results": 0,
      "near_misses": 0,
      "unavailable": 8
    }
  ],
  "daily": [
    {
      "day": "2026-10-24",
      "searches": 17,
      "zero_results": 1,
      "near_misses": 0,
      "unavailable": 2
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `days` | integer | Look-back window in days, 1 to 730 (default 30). |
| `min_count` | integer | Terms searched fewer times than this are left out, so a one-off query is never shown (default 2). |
| `searches` | integer | All counted searches in the window, including terms below the threshold. |
| `zero_result_searches` | integer | Searches whose words matched nothing, not even close matches. |
| `near_miss_searches` | integer | Searches that had only close matches (typos, or words the catalog does not use). |
| `unavailable_searches` | integer | Searches that matched products, none of which can be bought now. |
| `distinct_terms` | integer | Different terms searched. |
| `top` | array of object | Most searched terms. |
| `top[].term` | string | The cleaned term (words only, lower case). |
| `top[].searches` | integer | How many times it was searched. |
| `top[].zero_results` | integer | How many of those matched nothing. |
| `top[].near_misses` | integer | How many of those had only close matches. |
| `top[].unavailable` | integer | How many of those matched only products that cannot be bought now. |
| `zero_results` | array of object | Terms that matched nothing most often (same fields as `top[]`). |
| `near_misses` | array of object | Terms that had only close matches most often (same fields). |
| `unavailable` | array of object | Terms that matched only sold-out products most often (same fields). |
| `daily` | array of object | One entry per day of the window, oldest first, days with no searches included. |
| `daily[].day` | string (date) | The day (UTC). |
| `daily[].searches` | integer | All counted searches that day, every term included. |
| `daily[].zero_results`, `daily[].near_misses`, `daily[].unavailable` | integer | How many of them went each way. |

A search is in at most one of the three outcomes; the rest found what was asked for. Counts made before 2026-10-24 have no `near_misses` or `unavailable` (they read 0), and their `zero_results` also includes searches that a filter emptied.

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

### GET /products/handle/{handle}

Returns a product by its public handle; admins get the full record, everyone else only an active product in the storefront view.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `handle` | string | Yes | - | The public handle `<slug>-<uid>`. Only the uid (the text after the last hyphen) identifies the product; the slug in front is ignored. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `invalid_search_filter` | 422 | null | - | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The 404 carries what a "this page does not exist" view needs: `error.meta.search_query` (the handle's words without the uid, ready for the search box; null when no words are left) and `error.meta.related` (the first 8 results of that search, storefront view, live products only). Drafts and archived items answer exactly like a missing one. The response's `handle` is canonical: when it differs from the path you asked for, redirect the visitor (301) to it. The API itself never redirects.

### GET /products/handle/{handle}/storefront

Customer-safe view: options/size_guide/variants/images only.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `handle` | string | Yes | - | The public handle `<slug>-<uid>`. Only the uid identifies the product. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "a1b2c3",
  "handle": "sunset-over-hills-a1b2c3",
  "title": "Sunset over hills",
  "description": "A framed print.",
  "status": "active",
  "rating_avg": 4.8,
  "rating_count": 12,
  "options": [
    {
      "name": "Size",
      "values": [
        {
          "title": "18x24"
        }
      ]
    }
  ],
  "size_guide": null,
  "currency": "USD",
  "available": true,
  "price_from_minor": 2500,
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "options": {
        "Size": "18x24"
      },
      "position": 1,
      "is_default": true,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "images": [
    {
      "url": "https://cdn.example.com/p/1.jpg",
      "alt": "Front view",
      "position": 1,
      "width": 1200,
      "height": 1600,
      "renditions": [],
      "thumbhash": null,
      "variant_ids": [
        "550e8400-e29b-41d4-a716-446655440000"
      ]
    }
  ]
}
```

The customer-safe view of an active product: no provider ids, cost or sync internals.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Product slug. Mutable; use `handle` or `id` for links. |
| `uid` | string | Short unique suffix of the handle. |
| `handle` | string | URL handle, `<slug>-<uid>`. |
| `title` | string | Product title. |
| `description` | string \| null | Plain text; null when none. Section and bullet breaks are `\n`, so render with `white-space: pre-line` or split on newlines. |
| `status` | string | Always `active` here. |
| `rating_avg` | number \| null | Average review rating; null with no reviews. |
| `rating_count` | integer | Number of approved reviews. |
| `options` | array of object | Option groups `{name, values: [{title, ...}]}`; only values a listed variant still uses. |
| `size_guide` | object \| null | Size guide, when the product has one. |
| `currency` | string | Currency of every price in this response. |
| `available` | boolean | True when at least one variant can be bought now. |
| `price_from_minor` | integer \| null | Lowest price among available variants; null when none is available. |
| `variants` | array of object | Listed variants, ordered by `position`: `{id, sku, title, price_minor, compare_at_minor, options, position, is_default, available, unavailable_reason}`. `price_minor` is null when the currency has no fresh rate. |
| `variants[].is_default` | boolean | True for the variant the supplier marks as the product's primary one. At most one listed variant has it; none when the primary variant is not listed (or the product is hand-made). Open the product on it and take the card picture from the pictures whose `variant_ids` contain it; fall back to the first buyable variant when it is false everywhere or the primary one cannot be bought. It does not move `position`. |
| `images` | array of object | Images ordered by `position`: `{url, alt, position, width, height, renditions, thumbhash, variant_ids}`. Every picture the product has is listed, with no cap. |
| `images[].alt` | string \| null | Descriptive alternative text for SEO and screen readers (e.g. `"{Product Title} - Front View | Paintacles"`). Generated automatically on import/sync and sanitized so internal supplier mockup IDs are never exposed. |
| `images[].variant_ids` | array of UUID string | The listed variants the picture is for. A colour's picture lists every size of that colour. Empty means the picture is shared: show it for every variant. To show one colour's gallery, keep the images whose `variant_ids` is empty or contains the selected variant's `id`. A picture made only for variants that are no longer listed is left out. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `invalid_search_filter` | 422 | null | - | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /products/{product_id}

Returns a product by id; admins get the full record, everyone else only an active product in the storefront view.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /products/{product_id}

Admin: edits a product's slug, title, description, metafields or product type; only the fields sent change.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slug` | string \| null | No | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | New words for the URL; the uid keeps every old link working. |
| `title` | string \| null | No | Min length 1; Max length 255 | New name. |
| `description` | string \| null | No | Max length 20000 | Send `null` to clear it; omit to leave it. Newlines are allowed. |
| `metafields` | object \| null | No | - | Top-level merge: keys sent are set, a key sent as `null` is deleted, keys omitted are kept. The reserved keys `provider`, `sync`, `images_meta`, `version` and `owner_tags` are refused; validation runs on the keys sent, not on the merged result. |
| `category_id` | UUID string \| null | No | - | Place the product in this category by hand. A hand-placed product stays where the owner put it through every sync and every change to the words (`category_source: "manual"`); an explicit `null` hands it back to the word lists (`"auto"`). Omit to leave it. An unknown id is `404 category_not_found`. |
| `owner_tags` | array of string \| null | No | Up to 20; each 1 to 40 characters | The owner's own tags, kept apart from the supplier's `tags` (which every sync rewrites). They are read as clues together with the blueprint title, so tagging a product `mug` puts it in the category that lists the word `mug`. They never create a category. Replaces the whole list; `[]` clears it. |

**Example**

```json
{
  "slug": null,
  "title": "Sunset over the hills",
  "description": null,
  "metafields": {
    "tags": [
      "landscape"
    ]
  }
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once; the part of the handle that identifies the product. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Product name. |
| `description` | string \| null | Plain text; may contain newlines. Null when none. |
| `category` | object \| null | The product's category (`id`, `uid`, `slug`, `handle`, `name`): "Others" when nothing else claims it. |
| `category_source` | enum string | `auto` (placed by the category word lists) or `manual` (placed by the owner). |
| `status` | string | `draft`, `active` or `archived`. |
| `metafields` | object | Free-form object, including `tags`, `options` and the size guide for imported products. Admins see all of it. |
| `variants` | array of object | The product's variants. |
| `variants[].id` | UUID string | Stable identifier. |
| `variants[].product_id` | UUID string | Identifier of the product. |
| `variants[].sku` | string | Stock keeping unit. Immutable. |
| `variants[].title` | string | Variant name. |
| `variants[].price_minor` | integer | Price in minor units of USD. |
| `variants[].compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `variants[].attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `variants[].position` | integer | Order among the product's variants, 0 first. |
| `variants[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `variants[].updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `images` | array of object | Mockup images (not the print files). |
| `images[].id` | UUID string | Stable identifier. |
| `images[].product_id` | UUID string | Identifier of the product. |
| `images[].variant_id` | UUID string \| null | Identifier of the variant. |
| `images[].url` | string | The original image. |
| `images[].alt` | string \| null | Alternative text; null when none. |
| `images[].position` | integer | Order among the product's images, 0 first. |
| `images[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `images[].width` | integer \| null | Pixel width of the original; null if unknown. |
| `images[].height` | integer \| null | Pixel height of the original; null if unknown. |
| `images[].renditions` | array of object | Resized WebP copies, smallest first, filled in shortly after the image is added. Use them for `srcset` and fall back to `url` while the list is empty. |
| `images[].renditions[].width` | integer | Pixel width. |
| `images[].renditions[].height` | integer | Pixel height. |
| `images[].renditions[].url` | string | Address of this size. |
| `images[].thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `has_artwork` | boolean | True when the product has at least one print file. Admin views only. |
| `artwork` | array of object | The current print file per position. Admin views only. |
| `artwork[].id` | UUID string | Stable identifier. |
| `artwork[].placement` | string | Print position, e.g. `front`. |
| `artwork[].source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `artwork[].content_type` | string | MIME type of the file. |
| `artwork[].byte_size` | integer | File size in bytes. |
| `artwork[].sha256` | string | Content hash of the file. |
| `artwork[].width_px` | integer \| null | Pixel width; null for PDFs. |
| `artwork[].height_px` | integer \| null | Pixel height; null for PDFs. |
| `artwork[].storage_key` | string | Where the file lives in storage. |
| `artwork[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `artwork[].url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |
| `artwork_missing_placements` | array of string | Print positions Printify has a design on that we hold no file for. Admin views only. |
| `rating_avg` | number \| null | Average of approved reviews; null until one is approved. |
| `rating_count` | integer | Number of approved reviews. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists, or `category_id` names no category |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `category_not_found` | 404 | null | - | `category_id` names no category. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/bulk-publish

Take multiple draft products live (or all draft products if `product_ids` is omitted or empty). Each product passes through the same readiness checks as publishing one product (`POST /products/{product_id}/publish`). A product that fails the checks is skipped with its reasons; valid products are committed and taken live individually. With `dry_run: true`, readiness is evaluated without saving changes.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_ids` | array of UUID string | No | Default `[]` | Products to publish. If empty or omitted, publishes all draft products. |
| `dry_run` | boolean | No | Default `false` | Report what would be published; write nothing. |

**Example**

```json
{
  "product_ids": ["550e8400-e29b-41d4-a716-446655440000"],
  "dry_run": false
}
```

**Response**

`200` `application/json`

```json
{
  "dry_run": false,
  "published": 1,
  "skipped": []
}
```

| Field | Type | Notes |
|---|---|---|
| `dry_run` | boolean | Whether this was only a preview. |
| `published` | integer | Products published (or that would be). |
| `skipped` | array of object | Drafts that failed the publish checks. |
| `skipped[].id` | UUID string | The product. |
| `skipped[].title` | string | Its title. |
| `skipped[].reasons` | array of string | What is missing, as in `product_not_sellable`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role |
| `422` | Request body validation error (`validation_error`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/bulk/channels

Bulk update an external distribution channel publishing flag (e.g. `pinterest`, `google`) across multiple products. Updates `Product.metafields["channels"][channel]` atomically without mutating other metafield keys.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_ids` | array of UUID string | Yes | Min 1, Max 500 | Product IDs to update. |
| `channel` | string | Yes | 1 to 64 chars | Distribution channel name (e.g. `"pinterest"`). |
| `enabled` | boolean | Yes | - | Whether publishing to this channel is enabled. |

**Example**

```json
{
  "product_ids": ["550e8400-e29b-41d4-a716-446655440000"],
  "channel": "pinterest",
  "enabled": true
}
```

**Response**

`200` `application/json`

```json
{
  "channel": "pinterest",
  "enabled": true,
  "updated": 1,
  "skipped": []
}
```

| Field | Type | Notes |
|---|---|---|
| `channel` | string | Channel that was modified. |
| `enabled` | boolean | New flag value. |
| `updated` | integer | Number of products successfully updated. |
| `skipped` | array of UUID string | Product IDs that could not be found. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role |
| `422` | Request body validation error (`validation_error`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/publish

Admin: makes a draft product live, after checking that every variant that would be sold can be fulfilled and does not lose money.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once; the part of the handle that identifies the product. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Product name. |
| `description` | string \| null | Plain text; may contain newlines. Null when none. |
| `status` | string | `draft`, `active` or `archived`. |
| `metafields` | object | Free-form object, including `tags`, `options` and the size guide for imported products. Admins see all of it. |
| `variants` | array of object | The product's variants. |
| `variants[].id` | UUID string | Stable identifier. |
| `variants[].product_id` | UUID string | Identifier of the product. |
| `variants[].sku` | string | Stock keeping unit. Immutable. |
| `variants[].title` | string | Variant name. |
| `variants[].price_minor` | integer | Price in minor units of USD. |
| `variants[].compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `variants[].attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `variants[].position` | integer | Order among the product's variants, 0 first. |
| `variants[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `variants[].updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `images` | array of object | Mockup images (not the print files). |
| `images[].id` | UUID string | Stable identifier. |
| `images[].product_id` | UUID string | Identifier of the product. |
| `images[].variant_id` | UUID string \| null | Identifier of the variant. |
| `images[].url` | string | The original image. |
| `images[].alt` | string \| null | Alternative text; null when none. |
| `images[].position` | integer | Order among the product's images, 0 first. |
| `images[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `images[].width` | integer \| null | Pixel width of the original; null if unknown. |
| `images[].height` | integer \| null | Pixel height of the original; null if unknown. |
| `images[].renditions` | array of object | Resized WebP copies, smallest first, filled in shortly after the image is added. Use them for `srcset` and fall back to `url` while the list is empty. |
| `images[].renditions[].width` | integer | Pixel width. |
| `images[].renditions[].height` | integer | Pixel height. |
| `images[].renditions[].url` | string | Address of this size. |
| `images[].thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `has_artwork` | boolean | True when the product has at least one print file. Admin views only. |
| `artwork` | array of object | The current print file per position. Admin views only. |
| `artwork[].id` | UUID string | Stable identifier. |
| `artwork[].placement` | string | Print position, e.g. `front`. |
| `artwork[].source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `artwork[].content_type` | string | MIME type of the file. |
| `artwork[].byte_size` | integer | File size in bytes. |
| `artwork[].sha256` | string | Content hash of the file. |
| `artwork[].width_px` | integer \| null | Pixel width; null for PDFs. |
| `artwork[].height_px` | integer \| null | Pixel height; null for PDFs. |
| `artwork[].storage_key` | string | Where the file lives in storage. |
| `artwork[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `artwork[].url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |
| `artwork_missing_placements` | array of string | Print positions Printify has a design on that we hold no file for. Admin views only. |
| `rating_avg` | number \| null | Average of approved reviews; null until one is approved. |
| `rating_count` | integer | Number of approved reviews. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed); Publishing or listing is refused because something would be sold that cannot be fulfilled or loses money |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `product_not_sellable` | 409 | null | `reasons` | Publishing or listing is refused because something would be sold that cannot be fulfilled or loses money. `meta.reasons` lists what is missing: no sellable variant, a missing provider mapping or print files, or a price at or below known cost. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/archive

Archive a product (terminal).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json` (optional)

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `remove_from_highlights` | boolean | No | Default `false` | Send `true` to take the product off the store highlights and archive it in one step. |

**Example**

```json
{
  "remove_from_highlights": false
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills",
  "uid": "k3x9q2m7",
  "handle": "sunset-over-hills-k3x9q2m7",
  "title": "Sunset over hills",
  "description": "A calm evening landscape printed on matte poster paper.",
  "status": "active",
  "metafields": {
    "tags": [
      "landscape",
      "poster"
    ]
  },
  "variants": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "18x24",
      "price_minor": 2500,
      "compare_at_minor": null,
      "attributes": {
        "Size": "18x24",
        "listed": true
      },
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "updated_at": "2026-10-20T12:00:00Z"
    }
  ],
  "images": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "url": "https://cdn.example.com/products/sunset-front.jpg",
      "alt": "Poster showing a sunset over rolling hills",
      "position": 0,
      "created_at": "2026-10-20T12:00:00Z",
      "width": 2400,
      "height": 3200,
      "renditions": [
        {
          "width": 480,
          "height": 640,
          "url": "https://cdn.example.com/products/sunset-front-480.webp"
        }
      ],
      "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
    }
  ],
  "has_artwork": true,
  "artwork": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "placement": "front",
      "source": "own",
      "content_type": "image/png",
      "byte_size": 4200000,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "width_px": 4500,
      "height_px": 5400,
      "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
      "created_at": "2026-10-20T12:00:00Z",
      "url": "https://example.com/path"
    }
  ],
  "artwork_missing_placements": [],
  "rating_avg": 4.7,
  "rating_count": 12,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once; the part of the handle that identifies the product. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Product name. |
| `description` | string \| null | Plain text; may contain newlines. Null when none. |
| `status` | string | `draft`, `active` or `archived`. |
| `metafields` | object | Free-form object, including `tags`, `options` and the size guide for imported products. Admins see all of it. |
| `variants` | array of object | The product's variants. |
| `variants[].id` | UUID string | Stable identifier. |
| `variants[].product_id` | UUID string | Identifier of the product. |
| `variants[].sku` | string | Stock keeping unit. Immutable. |
| `variants[].title` | string | Variant name. |
| `variants[].price_minor` | integer | Price in minor units of USD. |
| `variants[].compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `variants[].attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `variants[].position` | integer | Order among the product's variants, 0 first. |
| `variants[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `variants[].updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `images` | array of object | Mockup images (not the print files). |
| `images[].id` | UUID string | Stable identifier. |
| `images[].product_id` | UUID string | Identifier of the product. |
| `images[].variant_id` | UUID string \| null | Identifier of the variant. |
| `images[].url` | string | The original image. |
| `images[].alt` | string \| null | Alternative text; null when none. |
| `images[].position` | integer | Order among the product's images, 0 first. |
| `images[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `images[].width` | integer \| null | Pixel width of the original; null if unknown. |
| `images[].height` | integer \| null | Pixel height of the original; null if unknown. |
| `images[].renditions` | array of object | Resized WebP copies, smallest first, filled in shortly after the image is added. Use them for `srcset` and fall back to `url` while the list is empty. |
| `images[].renditions[].width` | integer | Pixel width. |
| `images[].renditions[].height` | integer | Pixel height. |
| `images[].renditions[].url` | string | Address of this size. |
| `images[].thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `has_artwork` | boolean | True when the product has at least one print file. Admin views only. |
| `artwork` | array of object | The current print file per position. Admin views only. |
| `artwork[].id` | UUID string | Stable identifier. |
| `artwork[].placement` | string | Print position, e.g. `front`. |
| `artwork[].source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `artwork[].content_type` | string | MIME type of the file. |
| `artwork[].byte_size` | integer | File size in bytes. |
| `artwork[].sha256` | string | Content hash of the file. |
| `artwork[].width_px` | integer \| null | Pixel width; null for PDFs. |
| `artwork[].height_px` | integer \| null | Pixel height; null for PDFs. |
| `artwork[].storage_key` | string | Where the file lives in storage. |
| `artwork[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `artwork[].url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |
| `artwork_missing_placements` | array of string | Print positions Printify has a design on that we hold no file for. Admin views only. |
| `rating_avg` | number \| null | Average of approved reviews; null until one is approved. |
| `rating_count` | integer | Number of approved reviews. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed); The product is one of the store highlights (`meta.position` is its spot, 0 first) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `product_in_highlights` | 409 | null | `position` | The product is one of the store highlights (`meta.position` is its spot, 0 first). Ask the admin, then repeat with `remove_from_highlights: true`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /products/{product_id}

Admin: deletes a draft product that was never published.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/images

Admin: attaches an image (a mockup) to a product, optionally to one of its variants.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `url` | string | Yes | Min length 1; Max length 2048 | https URL without credentials whose host is allowed (`R2_PUBLIC_BASE` plus `IMAGE_HOST_ALLOWLIST`). With neither configured every URL is refused. |
| `alt` | string \| null | No | Max length 255 | Alternative text for screen readers. |
| `variant_id` | UUID string \| null | No | - | Attach the image to one variant of this product; null for the whole product. |
| `position` | integer | No | Min 0.0; Max 2147483647.0; Default `0` | Order among the product's images, 0 first. |

**Example**

```json
{
  "url": "https://cdn.example.com/products/sunset-front.jpg",
  "alt": "Poster showing a sunset over rolling hills",
  "variant_id": null,
  "position": 0
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "url": "https://cdn.example.com/products/sunset-front.jpg",
  "alt": "Poster showing a sunset over rolling hills",
  "position": 0,
  "created_at": "2026-10-20T12:00:00Z",
  "width": 2400,
  "height": 3200,
  "renditions": [
    {
      "width": 480,
      "height": 640,
      "url": "https://cdn.example.com/products/sunset-front-480.webp"
    }
  ],
  "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | Identifier of the product. |
| `variant_id` | UUID string \| null | Identifier of the variant. |
| `url` | string | The original image. |
| `alt` | string \| null | Alternative text; null when none. |
| `position` | integer | Order among the product's images, 0 first. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `width` | integer \| null | Pixel width of the original; null if unknown. |
| `height` | integer \| null | Pixel height of the original; null if unknown. |
| `renditions` | array of object | Resized WebP copies, smallest first, filled in shortly after the image is added. Use them for `srcset` and fall back to `url` while the list is empty. |
| `renditions[].width` | integer | Pixel width. |
| `renditions[].height` | integer | Pixel height. |
| `renditions[].url` | string | Address of this size. |
| `thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The image is linked to a variant that does not belong to this product |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `image_variant_mismatch` | 422 | null | - | The image is linked to a variant that does not belong to this product. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/images/upload

Admin: upload a raw image file directly to a product's gallery. The file is validated as untrusted bytes (magic bytes, size ceiling, and pixel bounds), deposited in R2 under `images/catalog/`, and queued for responsive WebP renditions and ThumbHash generation.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `multipart/form-data`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `file` | binary file | Yes | Max 25 MiB; PNG, JPEG, WebP | The raw image file to upload. |
| `alt` | string \| null | No | Max length 255 | Alternative text for screen readers. |
| `position` | integer | No | Min 0; Max 2147483647; Default `0` | Order among the product's images, 0 first. |
| `variant_id` | UUID string \| null | No | - | Attach the image to one variant of this product; null for the whole product. |

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "variant_id": null,
  "url": "https://cdn.example.com/images/catalog/f2894177ad934307058192da4bf240d8b7a891023464e5ab4939d127285c931b.jpg",
  "alt": "Back angle shot",
  "position": 0,
  "created_at": "2026-10-20T12:00:00Z",
  "width": null,
  "height": null,
  "renditions": [],
  "thumbhash": null
}
```

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token |
| `403` | Token is not an admin token, or the admin lacks the role |
| `404` | No product with this id exists |
| `422` | Invalid image type/dimensions, file too large, variant mismatch, or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |
| `503` | Storage unavailable (`storage_unavailable`) |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id exists. |
| `image_variant_mismatch` | 422 | null | - | The image is linked to a variant that does not belong to this product. |
| `file_too_large` | 422 | null | - | The uploaded file exceeds the maximum size ceiling. |
| `image_rejected` | 422 | null | - | The image bytes could not be decoded, have an unsupported format, or exceed pixel limits. |
| `validation_error` | 422 | First failing field | `errors` | Form field constraint failure. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### PATCH /products/{product_id}/images/{image_id}

Admin: update a product image's alt text, display position, or attached variant. Custom alt text edited here is preserved across Printify catalog synchronizations without being overwritten.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |
| `image_id` | UUID string | Yes | - | Identifier of the image to update. |

Headers:

| Name | Value | Required | Notes |
|---|---|---|---|
| `Content-Type` | `application/json` | Yes | - |

Body:

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `alt` | string \| null | No | Max length 255 | Descriptive alternative text for SEO and screen readers. Pass null or blank string to clear. |
| `position` | integer \| null | No | Min 0; Max 2147483647 | Display order among the product's images, 0 first. |
| `variant_id` | UUID string \| null | No | - | Link to a variant of this product; null to make it shared across all variants. |

Example body:

```json
{
  "alt": "Front view of handmade ceramic mug on wooden table",
  "position": 0,
  "variant_id": null
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "variant_id": null,
  "url": "https://cdn.example.com/images/catalog/f2894177ad934307058192da4bf240d8b7a891023464e5ab4939d127285c931b.jpg",
  "alt": "Front view of handmade ceramic mug on wooden table",
  "position": 0,
  "created_at": "2026-10-20T12:00:00Z",
  "width": 2400,
  "height": 1600,
  "renditions": [
    {
      "width": 320,
      "height": 213,
      "url": "https://cdn.example.com/renditions/ab12/320.webp"
    }
  ],
  "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Token is not an admin token, or the admin lacks the role |
| `404` | No product with `product_id` exists, or no image with `image_id` belongs to this product |
| `422` | The linked variant does not belong to this product, or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id exists. |
| `product_image_not_found` | 404 | null | - | No image with this id belongs to this product. |
| `image_variant_mismatch` | 422 | null | - | The image is linked to a variant that does not belong to this product. |
| `validation_error` | 422 | First failing field | `errors` | Field constraint failure. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### POST /products/{product_id}/images/renditions

Rebuild the resized copies of every image of a product (for example after changing the configured widths, or to retry images that failed).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Response**

`202` `application/json`

```json
{
  "queued": 3
}
```

| Field | Type | Notes |
|---|---|---|
| `queued` | integer | Number of images queued for rebuilding. |

**Status Codes**

| Code | When |
|---|---|
| `202` | Accepted for processing |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/variants

Admin: adds a variant to a product; on a live product it starts unlisted so nobody can buy it before it can be fulfilled.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `sku` | string | Yes | Min length 1; Max length 128 | Stock keeping unit of the variant. |
| `title` | string | Yes | Min length 1; Max length 255 | Variant name. |
| `price_minor` | integer | Yes | Min 1.0; Max 2147483647.0 | Amount in minor currency units (cents). |
| `compare_at_minor` | integer \| null | No | Min 0.0; Max 2147483647.0 | Amount in minor currency units (cents). |
| `attributes` | object | No | - | Free-form object (up to 4 KiB). Sync-owned keys are refused. |
| `position` | integer \| null | No | Min 0.0; Max 10000.0 | Defaults to the end. |

**Example**

```json
{
  "sku": "POSTER-24X36",
  "title": "24x36",
  "price_minor": 3500,
  "compare_at_minor": null,
  "attributes": {
    "Size": "24x36"
  },
  "position": null
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "sku": "POSTER-18X24",
  "title": "18x24",
  "price_minor": 2500,
  "compare_at_minor": null,
  "attributes": {
    "Size": "18x24",
    "listed": true
  },
  "position": 0,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | Identifier of the product. |
| `sku` | string | Stock keeping unit. Immutable. |
| `title` | string | Variant name. |
| `price_minor` | integer | Price in minor units of USD. |
| `compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `position` | integer | Order among the product's variants, 0 first. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The product is archived and can no longer be edited; A variant SKU or position collides with another variant of the product (including two in one request) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `product_archived` | 409 | null | - | The product is archived and can no longer be edited. |
| `variant_conflict` | 409 | null | - | A variant SKU or position collides with another variant of the product (including two in one request). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /products/{product_id}/variants/order

Set the complete display order.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_ids` | array of UUID string | Yes | Min 1 items; Max 100 items | Every variant id of the product exactly once, in the new order. |

**Example**

```json
{
  "variant_ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ]
}
```

**Response**

`200` `application/json`

```json
[
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "product_id": "550e8400-e29b-41d4-a716-446655440000",
    "sku": "POSTER-18X24",
    "title": "18x24",
    "price_minor": 2500,
    "compare_at_minor": null,
    "attributes": {
      "Size": "18x24",
      "listed": true
    },
    "position": 0,
    "created_at": "2026-10-20T12:00:00Z",
    "updated_at": "2026-10-20T12:00:00Z"
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].id` | UUID string | Stable identifier. |
| `[].product_id` | UUID string | Identifier of the product. |
| `[].sku` | string | Stock keeping unit. Immutable. |
| `[].title` | string | Variant name. |
| `[].price_minor` | integer | Price in minor units of USD. |
| `[].compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `[].attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `[].position` | integer | Order among the product's variants, 0 first. |
| `[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `[].updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The product is archived and can no longer be edited |
| `422` | `variant_ids` must list every variant of the product exactly once |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `product_archived` | 409 | null | - | The product is archived and can no longer be edited. |
| `variant_order_mismatch` | 422 | null | - | `variant_ids` must list every variant of the product exactly once. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /variants/{variant_id}

Admin: edits a variant's title, price, compare-at price, attributes or position; price changes on a live product need a reason and confirmation.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Identifier of the variant. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `title` | string \| null | No | Min length 1; Max length 255 | Refused for Printify-linked variants (`provider_owned_field`); sync overwrites it. |
| `price_minor` | integer \| null | No | Min 1.0; Max 2147483647.0 | On a live product needs `reason` and `confirmed: true`; refused while `sync.manage_price` is on. |
| `compare_at_minor` | integer \| null | No | Min 0.0; Max 2147483647.0 | Send `null` to clear it. Must stay at least `price_minor`. |
| `attributes` | object \| null | No | - | Top-level merge: keys sent are set, a `null` value deletes the key. `{"listed": false}` withdraws a live variant; `{"listed": true}` lists it again after the publish checks. |
| `position` | integer \| null | No | Min 0.0; Max 10000.0 | New position, 0 to 10000. |
| `reason` | string \| null | No | Min length 10; Max length 1000 | Required with a price change on a live product (10 to 1000 characters). Recorded in the price history. |
| `confirmed` | boolean | No | Default `false` | Required (`true`) with a price change on a live product. |
| `allow_below_cost` | boolean | No | Default `false` | Send `true` to accept a price at or below the known production cost. |
| `remove_from_highlights` | boolean | No | Default `false` | Send `true` to take the product off the store highlights when unlisting its variant would otherwise be refused. |

**Example**

```json
{
  "title": null,
  "price_minor": 2700,
  "compare_at_minor": null,
  "attributes": null,
  "position": null,
  "reason": "Printify raised the production cost",
  "confirmed": true,
  "allow_below_cost": false,
  "remove_from_highlights": false
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "sku": "POSTER-18X24",
  "title": "18x24",
  "price_minor": 2500,
  "compare_at_minor": null,
  "attributes": {
    "Size": "18x24",
    "listed": true
  },
  "position": 0,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | Identifier of the product. |
| `sku` | string | Stock keeping unit. Immutable. |
| `title` | string | Variant name. |
| `price_minor` | integer | Price in minor units of USD. |
| `compare_at_minor` | integer \| null | Optional "was" price; null when none. |
| `attributes` | object | Free-form object. Includes `listed` and, for Printify variants, sync-owned keys visible to admins only. |
| `position` | integer | Order among the product's variants, 0 first. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No variant with this id exists |
| `409` | The product is archived and can no longer be edited; A variant SKU or position collides with another variant of the product (including two in one request); Publishing or listing is refused because something would be sold that cannot be fulfilled or loses money; The product is one of the store highlights (`meta.position` is its spot, 0 first) |
| `422` | The field is written by provider sync, so an edit here would be overwritten; `confirmed` was not `true`, or the `reason` is too short; The price is at or below the provider's production cost; resend with `allow_below_cost: true` to confirm it is intended; The variant would end up in an invalid state (for example a compare-at price below the price) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_not_found` | 404 | null | - | No variant with this id exists. |
| `product_archived` | 409 | null | - | The product is archived and can no longer be edited. |
| `product_in_highlights` | 409 | null | `position` | The product is one of the store highlights (`meta.position` is its spot, 0 first). Ask the admin, then repeat with `remove_from_highlights: true`. |
| `product_not_sellable` | 409 | null | `reasons` | Publishing or listing is refused because something would be sold that cannot be fulfilled or loses money. `meta.reasons` lists what is missing: no sellable variant, a missing provider mapping or print files, or a price at or below known cost. |
| `variant_conflict` | 409 | null | - | A variant SKU or position collides with another variant of the product (including two in one request). |
| `below_cost` | 422 | null | - | The price is at or below the provider's production cost; resend with `allow_below_cost: true` to confirm it is intended. |
| `invalid_variant` | 422 | null | - | The variant would end up in an invalid state (for example a compare-at price below the price). |
| `provider_owned_field` | 422 | `(varies)` | - | The field is written by provider sync, so an edit here would be overwritten. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A variant added to a live product starts unlisted; listing it (`attributes.listed: true`) runs the publish checks for that variant. Every price or compare-at change appends an audit row readable through `price-history`.

### DELETE /variants/{variant_id}

Admin: deletes a variant of a draft product; variants of live products are withdrawn instead.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Identifier of the variant. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No variant with this id exists |
| `409` | Only variants of draft products can be deleted |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_not_found` | 404 | null | - | No variant with this id exists. |
| `variant_not_deletable` | 409 | null | - | Only variants of draft products can be deleted. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /variants/{variant_id}/price-history

Who changed this variant's price, when, why, and from what to what.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Identifier of the variant. |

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
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "old_price_minor": 2500,
      "new_price_minor": 2500,
      "old_compare_at_minor": 2500,
      "new_compare_at_minor": 2500,
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "reason": "Printify raised the production cost",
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
| `items[].variant_id` | UUID string \| null | Identifier of the variant. |
| `items[].product_id` | UUID string \| null | Identifier of the product. |
| `items[].sku` | string | Stock keeping unit of the variant. |
| `items[].old_price_minor` | integer | Amount in minor currency units (cents). |
| `items[].new_price_minor` | integer | Amount in minor currency units (cents). |
| `items[].old_compare_at_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].new_compare_at_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `items[].reason` | string \| null | The reason given for the change; null for sync-driven changes. |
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
| `404` | No variant with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_not_found` | 404 | null | - | No variant with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /products/{product_id}/artwork

Set the print file for one position (front, back, ...) of a product.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `placement` | string | Yes | Pattern `^[a-z0-9_]{1,32}$` | Print position the file is for, `[a-z0-9_]{1,32}` (for example `front`, `back`, `neck_label`). |

Body: `multipart/form-data`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `file` | string | Yes | - | The print file (png, jpeg, webp, tiff or pdf), up to 10 MiB. Larger files use an upload grant. |

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "placement": "front",
  "source": "own",
  "content_type": "image/png",
  "byte_size": 4200000,
  "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "width_px": 4500,
  "height_px": 5400,
  "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
  "created_at": "2026-10-20T12:00:00Z",
  "url": "https://example.com/path"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `placement` | string | Print position the file is for, `[a-z0-9_]{1,32}` (for example `front`, `back`, `neck_label`). |
| `source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `content_type` | string | MIME type of the file. |
| `byte_size` | integer | File size in bytes. |
| `sha256` | string | Content hash of the file. |
| `width_px` | integer \| null | Pixel width; null for PDFs. |
| `height_px` | integer \| null | Pixel height; null for PDFs. |
| `storage_key` | string | Where the file lives in storage. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `413` | The uploaded file or body is over the size limit |
| `422` | The print file failed a check (type, size, dimensions or content) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Object storage could not be reached |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `payload_too_large` | 413 | null | - | The uploaded file or body is over the size limit. |
| `artwork_rejected` | 422 | null | - | The print file failed a check (type, size, dimensions or content). The message says which. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. Nothing was saved; retry shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Artwork is a product's print files, one current file per print position. It belongs to the product, never to a variant, and is product information only: checkout does not freeze it and fulfillment never sends it to a provider. Rasters must be at least `ARTWORK_MIN_PIXELS` (default 1000) on the shortest side and at most `ARTWORK_MAX_PIXELS` (default 30000) on the longest; the file's leading bytes must match its declared type. A request body over 12 MiB is refused with `413 payload_too_large` before it is read. The newest upload per position is current and a Printify sync never replaces it.

### POST /collections

Admin: creates a collection, manual (members added by hand) or smart (members chosen by a rule).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slug` | string | Yes | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | Plain words for the URL. |
| `title` | string | Yes | Min length 1; Max length 255 | Collection name. |
| `rule` | object \| null | No | - | Set: members are chosen by the rule (smart). Absent: members are added by hand (manual). |
| `rule.match` | enum string | No | One of: `all`, `any`; Default `"all"` | `all` (every condition must hold) or `any`. |
| `rule.conditions` | array of object | Yes | Min 1 items; Max 10 items | 1 to 10 tests a product must pass. |
| `rule.conditions[].field` | enum string | Yes | One of: `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale`, `available` | `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale` or `available`. |
| `rule.conditions[].op` | enum string | Yes | One of: `contains`, `not_contains`, `equals`, `not_equals`, `starts_with`, `gte`, `lte`, `is` | Which comparison: text fields take `contains`, `not_contains`, `equals`, `starts_with` (`tag` takes `equals`/`not_equals`, `option` takes `equals`); numbers take `gte`/`lte`; booleans take `is`. |
| `rule.conditions[].value` | string \| integer \| boolean | Yes | - | Text (1 to 100 characters), an integer, or true/false, depending on `field`. |
| `rule.conditions[].name` | string \| null | No | Min length 1; Max length 100 | The option name; required for `option` conditions and not allowed otherwise. |

**Example**

```json
{
  "slug": "spring-posters",
  "title": "Spring posters",
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  }
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "spring-posters",
  "uid": "p4t8w6n2",
  "handle": "spring-posters-p4t8w6n2",
  "title": "Spring posters",
  "kind": "smart",
  "smart": true,
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  },
  "member_count": 0,
  "exclusion_count": 0,
  "product_count": 0,
  "banner": null,
  "card": null,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Collection name. |
| `kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `smart` | boolean | True when the collection has a rule. |
| `rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `member_count` | integer | Pinned members only; rule matches are not counted. |
| `exclusion_count` | integer | Products the rule is told never to show. |
| `product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count; admins count every status. |
| `banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `card` | object \| null | The tile picture, or null. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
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

### GET /collections

Lists collections with their pictures and product counts. The public sees only collections that show at least one active product, so `total` and `pages` count what the public can see; an admin token lists every collection, empty ones included.

**Access:** Public (no token)  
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
      "slug": "spring-posters",
      "uid": "p4t8w6n2",
      "handle": "spring-posters-p4t8w6n2",
      "title": "Spring posters",
      "kind": "smart",
      "smart": true,
      "rule": {
        "match": "all",
        "conditions": [
          {
            "field": "tag",
            "op": "equals",
            "value": "spring"
          }
        ]
      },
      "member_count": 0,
      "exclusion_count": 0,
      "product_count": 0,
      "banner": null,
      "card": null,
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
| `items[].slug` | string | Plain words for the URL. |
| `items[].uid` | string | Eight-character id minted once. |
| `items[].handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `items[].title` | string | Collection name. |
| `items[].kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `items[].smart` | boolean | True when the collection has a rule. |
| `items[].rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `items[].member_count` | integer | Pinned members only; rule matches are not counted. |
| `items[].exclusion_count` | integer | Products the rule is told never to show. |
| `items[].product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count (so it is at least 1 on every public item); admins count every status. |
| `items[].banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `items[].banner.slot` | enum string | `banner` or `card`. |
| `items[].banner.url` | string | The original image. |
| `items[].banner.alt` | string \| null | Alternative text; null when none. |
| `items[].banner.width` | integer \| null | Pixel width; null if unknown. |
| `items[].banner.height` | integer \| null | Pixel height; null if unknown. |
| `items[].banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `items[].banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `items[].banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `items[].card` | object \| null | The tile picture, or null. |
| `items[].card.slot` | enum string | `banner` or `card`. |
| `items[].card.url` | string | The original image. |
| `items[].card.alt` | string \| null | Alternative text; null when none. |
| `items[].card.width` | integer \| null | Pixel width; null if unknown. |
| `items[].card.height` | integer \| null | Pixel height; null if unknown. |
| `items[].card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `items[].card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `items[].card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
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
| `422` | A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | null | - | A field failed validation. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /collections/handle/{handle}

Returns a collection by its public handle. A collection with no active product is `404 collection_not_found` to the public; an admin token reads it anyway.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `handle` | string | Yes | - | The public handle `<slug>-<uid>`. Only the uid identifies the collection. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "spring-posters",
  "uid": "p4t8w6n2",
  "handle": "spring-posters-p4t8w6n2",
  "title": "Spring posters",
  "kind": "smart",
  "smart": true,
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  },
  "member_count": 0,
  "exclusion_count": 0,
  "product_count": 0,
  "banner": null,
  "card": null,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once. |
| `handle` | string | The public handle `<slug>-<uid>`. Only the uid identifies the collection. |
| `title` | string | Collection name. |
| `kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `smart` | boolean | True when the collection has a rule. |
| `rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `member_count` | integer | Pinned members only; rule matches are not counted. |
| `exclusion_count` | integer | Products the rule is told never to show. |
| `product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count; admins count every status. |
| `banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `card` | object \| null | The tile picture, or null. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No collection with this id or handle exists |
| `422` | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `invalid_search_filter` | 422 | null | - | The search filters are not valid: too many tags or options, an `option` that is not `Name:Value`, a blank tag, or `min_price` above `max_price`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /collections/{collection_id}

Returns a collection by id. A collection with no active product is `404 collection_not_found` to the public; an admin token reads it anyway.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "spring-posters",
  "uid": "p4t8w6n2",
  "handle": "spring-posters-p4t8w6n2",
  "title": "Spring posters",
  "kind": "smart",
  "smart": true,
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  },
  "member_count": 0,
  "exclusion_count": 0,
  "product_count": 0,
  "banner": null,
  "card": null,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Collection name. |
| `kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `smart` | boolean | True when the collection has a rule. |
| `rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `member_count` | integer | Pinned members only; rule matches are not counted. |
| `exclusion_count` | integer | Products the rule is told never to show. |
| `product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count; admins count every status. |
| `banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `card` | object \| null | The tile picture, or null. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /collections/{collection_id}/products

The collection's products.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |
| `currency` | string | No | Default `"USD"` | ISO 4217 currency code. |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "slug": "sunset-over-hills",
      "uid": "k3x9q2m7",
      "handle": "sunset-over-hills-k3x9q2m7",
      "title": "Sunset over hills",
      "description": "A calm evening landscape printed on matte poster paper.",
      "status": "active",
      "metafields": {
        "tags": [
          "landscape",
          "poster"
        ]
      },
      "variants": [
        {
          "id": null,
          "product_id": null,
          "sku": "POSTER-18X24",
          "title": "18x24",
          "price_minor": 2500,
          "compare_at_minor": null,
          "attributes": {
            "Size": "18x24",
            "listed": true
          },
          "position": 0,
          "created_at": null,
          "updated_at": null
        }
      ],
      "images": [
        {
          "id": null,
          "product_id": null,
          "variant_id": null,
          "url": "https://cdn.example.com/products/sunset-front.jpg",
          "alt": "Poster showing a sunset over rolling hills",
          "position": 0,
          "created_at": null,
          "width": 2400,
          "height": 3200,
          "renditions": [
            {
              "width": 480,
              "height": 640,
              "url": "https://cdn.example.com/products/sunset-front-480.webp"
            }
          ],
          "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="
        }
      ],
      "has_artwork": true,
      "artwork": [
        {
          "id": null,
          "placement": "front",
          "source": "own",
          "content_type": "image/png",
          "byte_size": 4200000,
          "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          "width_px": 4500,
          "height_px": 5400,
          "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
          "created_at": null,
          "url": null
        }
      ],
      "artwork_missing_placements": [],
      "rating_avg": 4.7,
      "rating_count": 12,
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
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No collection with this id exists, or, for the public, it has no active product |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id exists. To the public, a collection with no active product reads the same. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /collections/{collection_id}/products

Pin a product to a collection (a rule-driven one becomes a hybrid).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | The product to pin. |
| `position` | integer \| null | No | Min 0.0; Max 10000.0 | Where to put it; absent means after the current last. |

**Example**

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "position": null
}
```

**Response**

`201` `application/json` when the product is newly pinned, `200` with the same body when it was already pinned (nothing changes and nothing is audited).

```json
{
  "collection_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "position": 0
}
```

| Field | Type | Notes |
|---|---|---|
| `collection_id` | UUID string | Identifier of the collection. |
| `product_id` | UUID string | Identifier of the product. |
| `position` | integer | Order among the pinned members, 0 first. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created: the product is newly pinned |
| `200` | The product was already pinned to the collection |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists; No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The product is excluded from this collection; remove the exclusion before pinning it |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `product_is_excluded` | 409 | null | - | The product is excluded from this collection; remove the exclusion before pinning it. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /collections/{collection_id}/products/{product_id}

Admin: unpins a product from a collection; the product itself is untouched.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists; The product is not pinned to this collection |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `member_not_found` | 404 | null | - | The product is not pinned to this collection. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /collections/{collection_id}/products/order

Set the complete order of the pinned members.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_ids` | array of UUID string | Yes | Min 1 items; Max 5000 items | Every pinned member exactly once, in the new order. |

**Example**

```json
{
  "product_ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ]
}
```

**Response**

`200` `application/json`

```json
[
  {
    "collection_id": "550e8400-e29b-41d4-a716-446655440000",
    "product_id": "550e8400-e29b-41d4-a716-446655440000",
    "position": 0
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].collection_id` | UUID string | Identifier of the collection. |
| `[].product_id` | UUID string | Identifier of the product. |
| `[].position` | integer | Order among the pinned members, 0 first. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists |
| `422` | `product_ids` must list every pinned member of the collection exactly once |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `member_order_mismatch` | 422 | null | - | `product_ids` must list every pinned member of the collection exactly once. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /collections/{collection_id}/exclusions

Never show a product in a rule-driven collection, whatever its rule matches.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Example**

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

**Response**

`201` `application/json` when the product is newly excluded, `200` with the same body when it was already excluded (nothing changes and nothing is audited).

```json
{
  "collection_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "forest-trail",
  "title": "Forest trail"
}
```

| Field | Type | Notes |
|---|---|---|
| `collection_id` | UUID string | Identifier of the collection. |
| `product_id` | UUID string | Identifier of the product. |
| `slug` | string | The excluded product's slug. |
| `title` | string | The excluded product's name. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created: the product is newly excluded |
| `200` | The product was already excluded from the collection |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists; No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | A manual collection has no rule to exclude a product from; unpin the product instead; The product is pinned to this collection; unpin it before excluding it |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `collection_has_no_rule` | 409 | null | - | A manual collection has no rule to exclude a product from; unpin the product instead. |
| `product_is_pinned` | 409 | null | - | The product is pinned to this collection; unpin it before excluding it. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /collections/{collection_id}/exclusions

The products this collection's rule is told never to show (admin).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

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
      "collection_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "slug": "forest-trail",
      "title": "Forest trail"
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
| `items[].collection_id` | UUID string | Identifier of the collection. |
| `items[].product_id` | UUID string | Identifier of the product. |
| `items[].slug` | string | The excluded product's slug. |
| `items[].title` | string | The excluded product's name. |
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
| `404` | No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /collections/{collection_id}/exclusions/{product_id}

Let the rule show this product again (if it matches).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |
| `product_id` | UUID string | Yes | - | Identifier of the product. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists; The product is not excluded from this collection |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `exclusion_not_found` | 404 | null | - | The product is not excluded from this collection. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /collections/{collection_id}

Rename, re-slug, or change the rule (null removes it).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slug` | string \| null | No | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | New words for the URL. |
| `title` | string \| null | No | Min length 1; Max length 255 | New name. |
| `rule` | object \| null | No | - | Absent keeps the rule, an object sets or replaces it, `null` removes it. A change that would add or drop live products needs `confirm: true`. |
| `rule.match` | enum string | No | One of: `all`, `any`; Default `"all"` | `all` (every condition must hold) or `any`. |
| `rule.conditions` | array of object | Yes | Min 1 items; Max 10 items | 1 to 10 tests a product must pass. |
| `rule.conditions[].field` | enum string | Yes | One of: `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale`, `available` | `title`, `tag`, `option`, `price_minor`, `age_days`, `on_sale` or `available`. |
| `rule.conditions[].op` | enum string | Yes | One of: `contains`, `not_contains`, `equals`, `not_equals`, `starts_with`, `gte`, `lte`, `is` | Which comparison: text fields take `contains`, `not_contains`, `equals`, `starts_with` (`tag` takes `equals`/`not_equals`, `option` takes `equals`); numbers take `gte`/`lte`; booleans take `is`. |
| `rule.conditions[].value` | string \| integer \| boolean | Yes | - | Text (1 to 100 characters), an integer, or true/false, depending on `field`. |
| `rule.conditions[].name` | string \| null | No | Min length 1; Max length 100 | The option name; required for `option` conditions and not allowed otherwise. |
| `confirm` | boolean | No | Default `false` | Send `true` to accept a rule change that adds or drops live products (the refusal reports the numbers). |
| `pin_current_matches` | boolean | No | Default `false` | With `rule: null`, pin today's matches as members so nothing disappears. |

**Example**

```json
{
  "slug": null,
  "title": "Spring posters 2027",
  "rule": null,
  "confirm": false,
  "pin_current_matches": false
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "spring-posters",
  "uid": "p4t8w6n2",
  "handle": "spring-posters-p4t8w6n2",
  "title": "Spring posters",
  "kind": "smart",
  "smart": true,
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  },
  "member_count": 0,
  "exclusion_count": 0,
  "product_count": 0,
  "banner": null,
  "card": null,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Collection name. |
| `kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `smart` | boolean | True when the collection has a rule. |
| `rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `member_count` | integer | Pinned members only; rule matches are not counted. |
| `exclusion_count` | integer | Products the rule is told never to show. |
| `product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count; admins count every status. |
| `banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `card` | object \| null | The tile picture, or null. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists |
| `409` | A rule change would add or drop live products and was not confirmed |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `category_in_use` | 409 | Products still belong to the category and `confirm` was not `true`; `meta.product_count` is how many. | `DELETE /categories/{category_id}` |
| `category_protected` | 409 | The change breaks a rule of the fallback category "Others": it cannot be deleted, shown to customers or given words. | `DELETE /categories/{category_id}`; `PATCH /categories/{category_id}` |
| `collection_change_unconfirmed` | 409 | null | - | A rule change would add or drop live products and was not confirmed. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A rule change that would add or drop live products is refused with `409 collection_change_unconfirmed` (the message reports the numbers) until repeated with `confirm: true`.

### DELETE /collections/{collection_id}

Delete the collection and its pinned members; the products are untouched.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /collections/{collection_id}/images/{slot}

Set or replace the collection's `banner` (its own page) or `card` (the tile on the home and collections pages).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture on the collection page) or `card` (the tile on the home page and the collection list). |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `url` | string | Yes | Min length 1; Max length 2048 | https URL on the image host allowlist (same rule as product images). |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text, 1 to 255 characters, not blank. |

**Example**

```json
{
  "url": "https://cdn.example.com/collections/spring-card.jpg",
  "alt": "Rolling spring hills at sunrise"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "spring-posters",
  "uid": "p4t8w6n2",
  "handle": "spring-posters-p4t8w6n2",
  "title": "Spring posters",
  "kind": "smart",
  "smart": true,
  "rule": {
    "match": "all",
    "conditions": [
      {
        "field": "tag",
        "op": "equals",
        "value": "spring"
      }
    ]
  },
  "member_count": 0,
  "exclusion_count": 0,
  "product_count": 0,
  "banner": null,
  "card": null,
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `slug` | string | Plain words for the URL. |
| `uid` | string | Eight-character id minted once. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment |
| `title` | string | Collection name. |
| `kind` | enum string | `manual` (no rule), `smart` (a rule and no pinned members) or `hybrid` (a rule plus pinned members, shown first). |
| `smart` | boolean | True when the collection has a rule. |
| `rule` | object \| null | The rule for smart and hybrid collections; null for manual ones. |
| `member_count` | integer | Pinned members only; rule matches are not counted. |
| `exclusion_count` | integer | Products the rule is told never to show. |
| `product_count` | integer | Products the collection really shows: pinned members plus rule matches, less exclusions. For the public, only active products count; admins count every status. |
| `banner` | object \| null | The wide picture, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `card` | object \| null | The tile picture, or null. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (the first product's picture, used when no card was set). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /collections/{collection_id}/images/{slot}/upload

Admin: upload a raw image file directly for the collection's `banner` or `card`. Validates untrusted bytes, deposits the original in R2 under `images/catalog/`, and queues WebP rendition generation. Answers with the whole collection.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture on the collection page) or `card` (the tile on the home page and collections list). |

Body: `multipart/form-data`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `file` | binary file | Yes | Max 25 MiB; PNG, JPEG, WebP | The raw image file to upload. |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text for screen readers, not blank. |

**Response**

`200` `application/json`

Answers with the updated `CollectionResponse` object.

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Token is not an admin token, or the admin lacks the role |
| `404` | No collection with this id exists |
| `422` | Invalid image type/dimensions, file too large, blank alt, or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |
| `503` | Storage unavailable (`storage_unavailable`) |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `file_too_large` | 422 | null | - | The uploaded file exceeds the maximum size ceiling. |
| `image_rejected` | 422 | null | - | The image bytes could not be decoded, have an unsupported format, or exceed pixel limits. |
| `validation_error` | 422 | First failing field | `errors` | Alt text is blank, too long, or field validation failed. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### DELETE /collections/{collection_id}/images/{slot}

Clear a slot, so its fallback applies again (card: the first product's picture; banner: the card).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `collection_id` | UUID string | Yes | - | Identifier of the collection. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` or `card`. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No collection with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `collection_not_found` | 404 | null | - | No collection with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /categories

The categories in the owner's order. Customers get the visible ones that hold at least one live product; an admin gets every category, hidden ones and "Others" included, with every product counted.

**Access:** Public (no token). An admin token returns the owner's view.  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `page` | integer | No | Min 1; Default `1` | 1-indexed page number. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Items per page. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "uid": "k3x9q2m7",
      "slug": "mugs",
      "handle": "mugs-k3x9q2m7",
      "name": "Mugs",
      "size_label": "Capacity",
      "available": true,
      "product_count": 12,
      "banner": null,
      "card": null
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
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |
| `items[]` | object | A customer sees the public shape (`available`, `product_count` of live products, no `words`); an admin sees the owner's shape (`words`, `exclude_words`, `position`, `visible`, `is_fallback`, every product counted). See `GET /categories/handle/{handle}` and `GET /categories/{category_id}` for the fields. |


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

### GET /categories/page

The banner and card of the "all categories" page itself.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

No parameters.

**Response**

`200` `application/json`

```json
{
  "banner": null,
  "card": null
}
```

| Field | Type | Notes |
|---|---|---|
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |

The banner falls back to the card; with neither, both are `null` (the page has no product to borrow a picture from) and the page shows a plain heading.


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

### PUT /categories/page/images/{slot}

Set or replace the `banner` (top of the all-categories page) or `card` (its tile, for example on the home page).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture at the top of the page) or `card` (the tile). |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `url` | string | Yes | Min length 1; Max length 2048 | https URL on the image host allowlist (same rule as product images). |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text, 1 to 255 characters, not blank. |

**Example**

```json
{
  "url": "https://cdn.example.com/categories/mugs-card.jpg",
  "alt": "A row of ceramic mugs"
}
```

**Response**

`200` `application/json`

```json
{
  "banner": null,
  "card": null
}
```

| Field | Type | Notes |
|---|---|---|
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |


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

### POST /categories/page/images/{slot}/upload

Admin: upload a raw image file directly for the `banner` or `card` of the all-categories page. Validates untrusted bytes, deposits the original in R2 under `images/catalog/`, and queues WebP rendition generation. Answers with `CategoriesPageResponse`.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (top of all-categories page) or `card` (its tile). |

Body: `multipart/form-data`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `file` | binary file | Yes | Max 25 MiB; PNG, JPEG, WebP | The raw image file to upload. |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text for screen readers, not blank. |

**Response**

`200` `application/json`

Answers with the updated `CategoriesPageResponse` object.

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Token is not an admin token, or the admin lacks the role |
| `422` | Invalid image type/dimensions, file too large, blank alt, or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |
| `503` | Storage unavailable (`storage_unavailable`) |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `file_too_large` | 422 | null | - | The uploaded file exceeds the maximum size ceiling. |
| `image_rejected` | 422 | null | - | The image bytes could not be decoded, have an unsupported format, or exceed pixel limits. |
| `validation_error` | 422 | First failing field | `errors` | Alt text is blank, too long, or field validation failed. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### DELETE /categories/page/images/{slot}

Clear a slot of the all-categories page. Clearing an empty slot is fine.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture at the top of the page) or `card` (the tile). |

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

### PUT /categories/order

Set the order of the categories. Send every category except "Others" (which always stays last) exactly once. Where a product could belong to two categories the first wins, so automatically placed products are matched again.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_ids` | array of UUID string | Yes | Max 200 items | The complete new order, first to last. |

**Example**

```json
{
  "category_ids": ["550e8400-e29b-41d4-a716-446655440000", "6ba7b810-9dad-11d1-80b4-00c04fd430c8"]
}
```

**Response**

`200` `application/json`

```json
[
  {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "uid": "k3x9q2m7",
    "slug": "mugs",
    "handle": "mugs-k3x9q2m7",
    "name": "Mugs",
    "words": ["mug", "tumbler"],
    "exclude_words": [],
    "position": 3,
    "visible": true,
    "is_fallback": false,
    "size_label": "Capacity",
    "product_count": 12,
    "banner": null,
    "card": null,
    "created_at": "2026-10-24T12:00:00Z",
    "updated_at": "2026-10-24T12:00:00Z"
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[]` | array of object | Every category in the new order, "Others" last. Each has the fields of `GET /categories/{category_id}`. |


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
| `invalid_order` | 422 | null | `missing`, `unexpected`, `repeated` | `category_ids` must list every category except "Others" exactly once; nothing changed. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /categories/words

The words found in the catalog's blueprint titles and tags, most common first, each with the category that already holds it: the list to pick a category's words from.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

No parameters.

**Response**

`200` `application/json`

```json
[
  {
    "word": "ceramic",
    "product_count": 14,
    "category_id": null,
    "category_name": null
  },
  {
    "word": "mug",
    "product_count": 12,
    "category_id": "550e8400-e29b-41d4-a716-446655440000",
    "category_name": "Mugs"
  }
]
```

| Field | Type | Notes |
|---|---|---|
| `[].word` | string | A word, lowercase. |
| `[].product_count` | integer | Products whose blueprint title or tags contain it. |
| `[].category_id` | UUID string \| null | The category that already holds the word (the first in the order); null when none does. |
| `[].category_name` | string \| null | Its name. |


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

### GET /categories/explain

Where a blueprint title (and tags) would land, and why: a test box for the word lists.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `title` | string | No | Max length 300; Default `""` | A supplier blueprint title, such as `Ceramic Mug 11oz`. |
| `tag` | array of string | No | Up to 20; Default `[]` | Repeat the parameter for each tag. |

**Response**

`200` `application/json`

```json
{
  "category": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "uid": "k3x9q2m7",
    "slug": "mugs",
    "handle": "mugs-k3x9q2m7",
    "name": "Mugs"
  },
  "is_fallback": false,
  "matches": [
    {
      "category": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "uid": "k3x9q2m7",
        "slug": "mugs",
        "handle": "mugs-k3x9q2m7",
        "name": "Mugs"
      },
      "words": ["mug"]
    }
  ],
  "excluded": []
}
```

| Field | Type | Notes |
|---|---|---|
| `category` | object | The category chosen: the first match, or "Others" when nothing matched. `id`, `uid`, `slug`, `handle`, `name`. |
| `is_fallback` | boolean | True when nothing matched and "Others" was chosen. |
| `matches` | array of object | Every category that would take it (a word among the clues and none of its excluded words), in the owner's order; the first is the one chosen. |
| `matches[].category` | object | The category. |
| `matches[].words` | array of string | Which of its words matched. |
| `excluded` | array of object | Categories a word matched but an excluded word turned away, in the owner's order. Empty when no exclusion played a part. |
| `excluded[].category` | object | The category that was ruled out. |
| `excluded[].words` | array of string | Which of its words matched. |
| `excluded[].excluded_by` | array of string | Which of its excluded words were among the clues. |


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

### POST /categories/reclassify

Match every automatically placed product again with the current words and order. With `dry_run` nothing is written and the report says what would move. Products the owner placed by hand are never read or moved.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `dry_run` | boolean | No | Default `false` | Report only; write nothing. |

**Response**

`200` `application/json`

```json
{
  "dry_run": true,
  "moved": 14,
  "unchanged": 90,
  "to_fallback": 2,
  "from_fallback": 9
}
```

| Field | Type | Notes |
|---|---|---|
| `dry_run` | boolean | Whether this was only a preview. |
| `moved` | integer | Products that changed (or would change) category. |
| `unchanged` | integer | Products already in the right place. |
| `to_fallback` | integer | Of the moved: products that now sit in "Others". |
| `from_fallback` | integer | Of the moved: products that found a category out of "Others". |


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

### GET /categories/handle/{handle}

A category by its public handle. Only the uid at the end of the handle decides, so a link with an old slug still opens the category, and `handle` in the answer is the current one (redirect to it). A hidden category, or one with no live product, answers `available: false` with its name and pictures so the page can show the "unavailable" card.

**Access:** Public (no token). An admin token returns the owner's view, "Others" included.  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `handle` | string | Yes | - | `<slug>-<uid>`; the uid decides. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "uid": "k3x9q2m7",
  "slug": "mugs",
  "handle": "mugs-k3x9q2m7",
  "name": "Mugs",
  "size_label": "Capacity",
  "available": true,
  "product_count": 12,
  "banner": null,
  "card": null
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `uid` | string | Eight-character id minted once. |
| `slug` | string | Plain words for the URL. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment. |
| `name` | string | Category name. |
| `size_label` | string | What the shop's size filter is called for this category. |
| `available` | boolean | False when the owner hid the category or it has no live product: show the "unavailable" card, not a product list. |
| `product_count` | integer | Live products in it; 0 when `available` is false. |
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |

To list the category's products use `GET /search?type=<handle>`. When `available` is false do not list products: show the card and send the visitor to the all-categories page. An admin gets the owner's shape (see `GET /categories/{category_id}`).


**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `404` | No category with this handle exists ("Others" does not exist for customers); `meta` carries `search_query` and `related` products as for unknown product handles |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /categories

Create a category. It goes after the existing ones, and automatically placed products that match its words move into it.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | string | Yes | Min length 1; Max length 80 | Shown to customers. |
| `slug` | string \| null | No | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | Words in the URL. Taken from the name when absent. Not unique: the uid identifies the category. |
| `words` | array of string | No | Up to 60; Default `[]` | One word per entry, normalized to lowercase letters and digits (`T-Shirt` is stored as `tshirt`). A word also matches its plain plural (`mug` matches `mugs`) but never a longer word (`smug`, `muggler`). |
| `exclude_words` | array of string | No | Up to 60; Default `[]` | Words that keep a product out of this category even when one of `words` matches: a canvas tote bag has the word `canvas` but is not wall art, so Wall Art excludes `tote`. Same form as `words`, and a plain plural counts as the same word. A product turned away goes to the next category in the order that takes it, or to "Others". The same word cannot be in both lists (`422 invalid_category_words`, `field` `exclude_words`). |
| `size_label` | string | No | Min length 1; Max length 32; Default `"Size"` | What the shop's size filter is called here. |
| `visible` | boolean | No | Default `true` | False hides the category page from customers. |

**Example**

```json
{
  "name": "Mugs",
  "words": ["mug", "tumbler"],
  "size_label": "Capacity"
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "uid": "k3x9q2m7",
  "slug": "mugs",
  "handle": "mugs-k3x9q2m7",
  "name": "Mugs",
  "words": ["mug", "tumbler"],
  "exclude_words": [],
  "position": 3,
  "visible": true,
  "is_fallback": false,
  "size_label": "Capacity",
  "product_count": 12,
  "banner": null,
  "card": null,
  "created_at": "2026-10-24T12:00:00Z",
  "updated_at": "2026-10-24T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `uid` | string | Eight-character id minted once and never edited; it is what identifies the category in a link. |
| `slug` | string | Plain words for the URL; free to change. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment. |
| `name` | string | Category name. |
| `words` | array of string | The words that put a product here (lowercase, one word each). Empty for "Others". |
| `exclude_words` | array of string | Words that keep a product out even when one of its `words` matches (lowercase, one word each). Empty for "Others". |
| `position` | integer | Place in the owner's order; where two categories could both claim a product, the lower one wins. "Others" is always last. |
| `visible` | boolean | False: customers get the "unavailable" card instead of the category page, and it is not offered as a filter. The products in it are not affected. Always false for "Others". |
| `is_fallback` | boolean | True for the one category named "Others", which holds every product nothing else claims. |
| `size_label` | string | What the shop's size filter is called for this category (`Size`, or `Capacity` for mugs). |
| `product_count` | integer | Products in it, every status. |
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |


**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_category_words` | 422 | `words` or `exclude_words` | - | An entry is not one word of letters and digits (empty, several words, too long), there are more than 60, or a word is in both lists (`field` is then `exclude_words`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /categories/{category_id}

One category in the owner's view, whatever its visibility.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "uid": "k3x9q2m7",
  "slug": "mugs",
  "handle": "mugs-k3x9q2m7",
  "name": "Mugs",
  "words": ["mug", "tumbler"],
  "exclude_words": [],
  "position": 3,
  "visible": true,
  "is_fallback": false,
  "size_label": "Capacity",
  "product_count": 12,
  "banner": null,
  "card": null,
  "created_at": "2026-10-24T12:00:00Z",
  "updated_at": "2026-10-24T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `uid` | string | Eight-character id minted once and never edited; it is what identifies the category in a link. |
| `slug` | string | Plain words for the URL; free to change. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment. |
| `name` | string | Category name. |
| `words` | array of string | The words that put a product here (lowercase, one word each). Empty for "Others". |
| `exclude_words` | array of string | Words that keep a product out even when one of its `words` matches (lowercase, one word each). Empty for "Others". |
| `position` | integer | Place in the owner's order; where two categories could both claim a product, the lower one wins. "Others" is always last. |
| `visible` | boolean | False: customers get the "unavailable" card instead of the category page, and it is not offered as a filter. The products in it are not affected. Always false for "Others". |
| `is_fallback` | boolean | True for the one category named "Others", which holds every product nothing else claims. |
| `size_label` | string | What the shop's size filter is called for this category (`Size`, or `Capacity` for mugs). |
| `product_count` | integer | Products in it, every status. |
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |


**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /categories/{category_id}

Rename, re-slug, change the words, the excluded words or the size label, or show or hide the category. Only the fields sent change. A new slug never breaks old links (the uid decides). Hiding a category changes nothing about its products or its pictures. Changing `words` or `exclude_words` matches the automatically placed products again; hand-placed products stay where they are.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |

Body: `application/json`. Send at least one field; none may be null.

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | string | No | Min length 1; Max length 80 | New name. |
| `slug` | string | No | Min length 1; Max length 255; Pattern `^[a-z0-9]+(?:-[a-z0-9]+)*$` | New words for the URL. |
| `words` | array of string | No | Up to 60 | The complete new list of words (see `POST /categories`). "Others" must stay empty. |
| `exclude_words` | array of string | No | Up to 60 | The complete new list of excluded words (see `POST /categories`); `[]` clears it. Checked against `words` as they will be stored, so a word sent in one list cannot be in the other. "Others" must stay empty. |
| `size_label` | string | No | Min length 1; Max length 32 | New label for the size filter. |
| `visible` | boolean | No | - | False shows customers the "unavailable" card instead of the page. "Others" cannot be made visible. |

**Example**

```json
{
  "visible": false
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "uid": "k3x9q2m7",
  "slug": "mugs",
  "handle": "mugs-k3x9q2m7",
  "name": "Mugs",
  "words": ["mug", "tumbler"],
  "exclude_words": [],
  "position": 3,
  "visible": true,
  "is_fallback": false,
  "size_label": "Capacity",
  "product_count": 12,
  "banner": null,
  "card": null,
  "created_at": "2026-10-24T12:00:00Z",
  "updated_at": "2026-10-24T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `uid` | string | Eight-character id minted once and never edited; it is what identifies the category in a link. |
| `slug` | string | Plain words for the URL; free to change. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment. |
| `name` | string | Category name. |
| `words` | array of string | The words that put a product here (lowercase, one word each). Empty for "Others". |
| `exclude_words` | array of string | Words that keep a product out even when one of its `words` matches (lowercase, one word each). Empty for "Others". |
| `position` | integer | Place in the owner's order; where two categories could both claim a product, the lower one wins. "Others" is always last. |
| `visible` | boolean | False: customers get the "unavailable" card instead of the category page, and it is not offered as a filter. The products in it are not affected. Always false for "Others". |
| `is_fallback` | boolean | True for the one category named "Others", which holds every product nothing else claims. |
| `size_label` | string | What the shop's size filter is called for this category (`Size`, or `Capacity` for mugs). |
| `product_count` | integer | Products in it, every status. |
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |


**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `409` | The change breaks a rule of "Others" (`category_protected`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `category_protected` | 409 | null | - | The change breaks a rule of the fallback category "Others": it cannot be deleted, shown to customers or given words. |
| `invalid_category_words` | 422 | `words` or `exclude_words` | - | An entry is not one word of letters and digits (empty, several words, too long), there are more than 60, or a word is in both lists (`field` is then `exclude_words`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /categories/{category_id}

Delete a category and its pictures. If products belong to it the answer is `409 category_in_use` with their number until the request is repeated with `confirm=true`. They then go to `move_to`, or are matched again against the remaining categories (a hand-placed product too, since the place the owner chose is gone); whatever matches nothing lands in "Others". "Others" itself cannot be deleted.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `confirm` | boolean | No | Default `false` | Required when products belong to the category. |
| `move_to` | UUID string \| null | No | - | Move the products to this category instead of matching them again. They stay as they were placed there. An unknown id is `404 category_not_found`. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `409` | "Others" cannot be deleted (`category_protected`), or products still belong to the category (`category_in_use`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `category_protected` | 409 | null | - | The change breaks a rule of the fallback category "Others": it cannot be deleted, shown to customers or given words. |
| `category_in_use` | 409 | null | `product_count` | Products still belong to the category and `confirm` was not `true`. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /categories/{category_id}/images/{slot}

Set or replace the category's `banner` (its own page) or `card` (its tile). Works the same while the category is hidden, and hiding never removes a picture. Answers with the whole category.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture at the top of the page) or `card` (the tile). |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `url` | string | Yes | Min length 1; Max length 2048 | https URL on the image host allowlist (same rule as product images). |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text, 1 to 255 characters, not blank. |

**Example**

```json
{
  "url": "https://cdn.example.com/categories/mugs-card.jpg",
  "alt": "A row of ceramic mugs"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "uid": "k3x9q2m7",
  "slug": "mugs",
  "handle": "mugs-k3x9q2m7",
  "name": "Mugs",
  "words": ["mug", "tumbler"],
  "exclude_words": [],
  "position": 3,
  "visible": true,
  "is_fallback": false,
  "size_label": "Capacity",
  "product_count": 12,
  "banner": null,
  "card": null,
  "created_at": "2026-10-24T12:00:00Z",
  "updated_at": "2026-10-24T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `uid` | string | Eight-character id minted once and never edited; it is what identifies the category in a link. |
| `slug` | string | Plain words for the URL; free to change. |
| `handle` | string | `<slug>-<uid>`, the canonical public path segment. |
| `name` | string | Category name. |
| `words` | array of string | The words that put a product here (lowercase, one word each). Empty for "Others". |
| `exclude_words` | array of string | Words that keep a product out even when one of its `words` matches (lowercase, one word each). Empty for "Others". |
| `position` | integer | Place in the owner's order; where two categories could both claim a product, the lower one wins. "Others" is always last. |
| `visible` | boolean | False: customers get the "unavailable" card instead of the category page, and it is not offered as a filter. The products in it are not affected. Always false for "Others". |
| `is_fallback` | boolean | True for the one category named "Others", which holds every product nothing else claims. |
| `size_label` | string | What the shop's size filter is called for this category (`Size`, or `Capacity` for mugs). |
| `product_count` | integer | Products in it, every status. |
| `banner` | object \| null | The wide picture for the category's page, or null when there is nothing to show. |
| `banner.slot` | enum string | `banner` or `card`. |
| `banner.url` | string | The original image. |
| `banner.alt` | string \| null | Alternative text; null when none. |
| `banner.width` | integer \| null | Pixel width; null if unknown. |
| `banner.height` | integer \| null | Pixel height; null if unknown. |
| `banner.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `banner.renditions[].width` | integer | Pixel width. |
| `banner.renditions[].height` | integer | Pixel height. |
| `banner.renditions[].url` | string | Address of this size. |
| `banner.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `banner.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `card` | object \| null | The tile picture, or null when there is nothing to show. |
| `card.slot` | enum string | `banner` or `card`. |
| `card.url` | string | The original image. |
| `card.alt` | string \| null | Alternative text; null when none. |
| `card.width` | integer \| null | Pixel width; null if unknown. |
| `card.height` | integer \| null | Pixel height; null if unknown. |
| `card.renditions` | array of object | Resized copies, filled in shortly after the image is set; show `url` until then. |
| `card.renditions[].width` | integer | Pixel width. |
| `card.renditions[].height` | integer | Pixel height. |
| `card.renditions[].url` | string | Address of this size. |
| `card.thumbhash` | string \| null | Base64 ThumbHash: a tiny blurred preview of the picture, to show while the real image loads. `null` until the image is resized. See "Placeholder (`thumbhash`)". |
| `card.source` | enum string | `own` (set for this slot), `card` (a banner that falls back to the card picture) or `product` (a card that falls back to a live product's picture). |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |


**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /categories/{category_id}/images/{slot}/upload

Admin: upload a raw image file directly for the category's `banner` or `card`. Validates untrusted bytes, deposits the original in R2 under `images/catalog/`, and queues WebP rendition generation. Answers with the whole category.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (its own page) or `card` (its tile). |

Body: `multipart/form-data`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `file` | binary file | Yes | Max 25 MiB; PNG, JPEG, WebP | The raw image file to upload. |
| `alt` | string | Yes | Min length 1; Max length 255 | Required alternative text for screen readers, not blank. |

**Response**

`200` `application/json`

Answers with the updated `CategoryResponse` object.

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Token is not an admin token, or the admin lacks the role |
| `404` | No category with this id exists |
| `422` | Invalid image type/dimensions, file too large, blank alt, or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |
| `503` | Storage unavailable (`storage_unavailable`) |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `file_too_large` | 422 | null | - | The uploaded file exceeds the maximum size ceiling. |
| `image_rejected` | 422 | null | - | The image bytes could not be decoded, have an unsupported format, or exceed pixel limits. |
| `validation_error` | 422 | First failing field | `errors` | Alt text is blank, too long, or field validation failed. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### DELETE /categories/{category_id}/images/{slot}

Clear a slot, so its fallback applies again (card: a live product's picture; banner: the card). Clearing an empty slot is fine.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |
| `slot` | enum string | Yes | One of: `banner`, `card` | `banner` (the wide picture at the top of the page) or `card` (the tile). |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /categories/{category_id}/products/publish

Take the category's draft products live, each through the same checks as publishing one product (`POST /products/{product_id}/publish`). A product that fails them is skipped, with its reasons, and the rest are published. With `dry_run` nothing is written. This is separate from whether the category itself is visible. There is no matching "hide all": a live product can only be archived, and archiving is final.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `category_id` | UUID string | Yes | - | Identifier of the category. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `dry_run` | boolean | No | Default `false` | Report what would be published; write nothing. |

**Example**

```json
{
  "dry_run": true
}
```

**Response**

`200` `application/json`

```json
{
  "dry_run": true,
  "published": 3,
  "skipped": [
    {
      "id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
      "title": "Unmapped Mug",
      "reasons": ["no provider mapping with print files for: SKU-1"]
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `dry_run` | boolean | Whether this was only a preview. |
| `published` | integer | Products published (or that would be). |
| `skipped` | array of object | Drafts that failed the publish checks. |
| `skipped[].id` | UUID string | The product. |
| `skipped[].title` | string | Its title. |
| `skipped[].reasons` | array of string | What is missing, as in `product_not_sellable`. |


**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No category with this id or handle exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `category_not_found` | 404 | null | - | No category with this id or handle exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /media/upload-grant

Signed PUT URL so a browser can send a large print file straight to storage, for one print position (`placement`) of a product (`product_id`).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | Identifier of the product. |
| `placement` | string | Yes | Pattern `^[a-z0-9_]{1,32}$` | Print position, `[a-z0-9_]{1,32}`. |
| `content_type` | string | Yes | Min length 1; Max length 128 | MIME type of the file to upload; the PUT must send the same `Content-Type`. |
| `filename` | string | Yes | Min length 1; Max length 255 | informational only, not stored |

**Example**

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "placement": "front",
  "content_type": "image/png",
  "filename": "sunset-front.png"
}
```

**Response**

`200` `application/json`

```json
{
  "grant_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "placement": "front",
  "storage_key": "uploads/550e8400-e29b-41d4-a716-446655440000.png",
  "upload_url": "https://storage.example.com/uploads/550e8400...?X-Amz-Signature=...",
  "expires_at": "2026-10-20T12:00:00Z",
  "max_bytes": 104857600
}
```

| Field | Type | Notes |
|---|---|---|
| `grant_id` | UUID string | Identifier of the grant. |
| `product_id` | UUID string | Identifier of the product. |
| `placement` | string | The print position. |
| `storage_key` | string | Where the file will be staged. |
| `upload_url` | string | Signed PUT URL, valid 15 minutes. Send the file here directly. |
| `expires_at` | ISO 8601 UTC string | finalize deadline; the signed URL itself lapses sooner |
| `max_bytes` | integer | Largest file accepted (100 MiB). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The print file failed a check (type, size, dimensions or content); A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Object storage could not be reached |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `artwork_rejected` | 422 | null | - | The print file failed a check (type, size, dimensions or content). The message says which. |
| `validation_error` | 422 | null | - | A field failed validation. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. Nothing was saved; retry shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Step 1 of 3 for files up to 100 MiB: get a signed PUT URL (valid 15 minutes), PUT the file straight to storage with the same `Content-Type`, then call finalize. Abandoned grants are expired, and their objects deleted, whenever a new grant is issued.

### POST /media/upload-grant/{grant_id}/finalize

Inspect an uploaded object and register it as the product's newest file at the grant's print position.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `grant_id` | UUID string | Yes | - | Identifier of the grant. |

**Response**

`201` `application/json` when a new revision of the print file was created, `200` with the same body when the grant was already finalized or the bytes are already that position's current file.

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "placement": "front",
  "source": "own",
  "content_type": "image/png",
  "byte_size": 4200000,
  "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "width_px": 4500,
  "height_px": 5400,
  "storage_key": "artworks/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.png",
  "created_at": "2026-10-20T12:00:00Z",
  "url": "https://example.com/path"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `placement` | string | Print position, e.g. `front`. |
| `source` | string | "admin" (uploaded here) or "printify" (fetched by sync) |
| `content_type` | string | MIME type of the file. |
| `byte_size` | integer | File size in bytes. |
| `sha256` | string | Content hash of the file. |
| `width_px` | integer \| null | Pixel width; null for PDFs. |
| `height_px` | integer \| null | Pixel height; null for PDFs. |
| `storage_key` | string | Where the file lives in storage. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `url` | string \| null | Short-lived signed link to the print file; None when storage is not configured. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created: a new revision of the print file was registered |
| `200` | The grant was already finalized, or the bytes are already that position's current file |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No upload grant with this id exists |
| `409` | The grant already reached a terminal state without producing artwork; Finalize was called before the bytes reached storage |
| `410` | The upload grant expired before it was finalized; request a new one |
| `422` | The print file failed a check (type, size, dimensions or content) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Object storage could not be reached |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `grant_not_found` | 404 | null | - | No upload grant with this id exists. |
| `grant_rejected` | 409 | null | - | The grant already reached a terminal state without producing artwork. |
| `upload_missing` | 409 | null | - | Finalize was called before the bytes reached storage. |
| `grant_expired` | 410 | null | - | The upload grant expired before it was finalized; request a new one. |
| `artwork_rejected` | 422 | null | - | The print file failed a check (type, size, dimensions or content). The message says which. |
| `storage_unavailable` | 503 | null | - | Object storage could not be reached. Nothing was saved; retry shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Step 3 of 3. Reads the stored object back and only then trusts it (size, signature against the declared type, pixel size, SHA-256), then registers it as the product's newest file at the grant's position. Idempotent, and must happen within an hour of the grant. A file that fails inspection is deleted and the grant becomes final (`grant_rejected` on any further call).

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
| `admin_required` | 403 | The filter is only available to admins. | `GET /products`; `GET /search` |
| `collection_not_found` | 404 | No collection with this id or handle exists. | `DELETE /collections/{collection_id}`; `DELETE /collections/{collection_id}/exclusions/{product_id}`; `DELETE /collections/{collection_id}/images/{slot}`; `DELETE /collections/{collection_id}/products/{product_id}`; `GET /collections/handle/{handle}`; `GET /collections/{collection_id}`; `GET /collections/{collection_id}/exclusions`; `GET /collections/{collection_id}/products`; `PATCH /collections/{collection_id}`; `POST /collections/{collection_id}/exclusions`; `POST /collections/{collection_id}/products`; `POST /recommendations/refresh`; `PUT /collections/{collection_id}/images/{slot}`; `PUT /collections/{collection_id}/products/order` |
| `exclusion_not_found` | 404 | The product is not excluded from this collection. | `DELETE /collections/{collection_id}/exclusions/{product_id}` |
| `grant_not_found` | 404 | No upload grant with this id exists. | `POST /media/upload-grant/{grant_id}/finalize` |
| `member_not_found` | 404 | The product is not pinned to this collection. | `DELETE /collections/{collection_id}/products/{product_id}` |
| `override_not_found` | 404 | No such recommendation override exists. | `DELETE /products/{product_id}/recommendation-overrides/{related_id}` |
| `product_image_not_found` | 404 | No image with this id belongs to this product. | `PATCH /products/{product_id}/images/{image_id}` |
| `product_not_found` | 404 | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). | `DELETE /products/{product_id}`; `GET /products/handle/{handle}`; `GET /products/handle/{handle}/storefront`; `GET /products/{product_id}`; `GET /products/{product_id}/quality`; `GET /products/{product_id}/recommendation-overrides`; `GET /products/{product_id}/recommendations`; `PATCH /products/{product_id}`; `PATCH /products/{product_id}/images/{image_id}`; `POST /collections/{collection_id}/exclusions`; `POST /collections/{collection_id}/products`; `POST /media/upload-grant`; `POST /products/{product_id}/archive`; `POST /products/{product_id}/artwork`; `POST /products/{product_id}/images`; `POST /products/{product_id}/images/renditions`; `POST /products/{product_id}/publish`; `POST /products/{product_id}/recommendation-overrides`; `POST /products/{product_id}/variants`; `POST /recommendations/refresh`; `PUT /products/{product_id}/recommendation-overrides/order`; `PUT /products/{product_id}/variants/order` |
| `variant_not_found` | 404 | No variant with this id exists. | `DELETE /variants/{variant_id}`; `GET /variants/{variant_id}/price-history`; `PATCH /variants/{variant_id}` |
| `collection_change_unconfirmed` | 409 | A rule change would add or drop live products and was not confirmed. | `PATCH /collections/{collection_id}` |
| `collection_has_no_rule` | 409 | A manual collection has no rule to exclude a product from; unpin the product instead. | `POST /collections/{collection_id}/exclusions` |
| `grant_rejected` | 409 | The grant already reached a terminal state without producing artwork. | `POST /media/upload-grant/{grant_id}/finalize` |
| `illegal_transition` | 409 | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). | `DELETE /products/{product_id}`; `POST /products/{product_id}/archive`; `POST /products/{product_id}/publish` |
| `product_archived` | 409 | The product is archived and can no longer be edited. | `PATCH /variants/{variant_id}`; `POST /products/{product_id}/variants`; `PUT /products/{product_id}/variants/order` |
| `product_in_highlights` | 409 | The product is one of the store highlights (`meta.position` is its spot, 0 first). Ask the admin, then repeat with `remove_from_highlights: true`. | `PATCH /variants/{variant_id}`; `POST /products/{product_id}/archive` |
| `product_is_excluded` | 409 | The product is excluded from this collection; remove the exclusion before pinning it. | `POST /collections/{collection_id}/products` |
| `product_is_pinned` | 409 | The product is pinned to this collection; unpin it before excluding it. | `POST /collections/{collection_id}/exclusions` |
| `product_not_sellable` | 409 | Publishing or listing is refused because something would be sold that cannot be fulfilled or loses money. `meta.reasons` lists what is missing: no sellable variant, a missing provider mapping or print files, or a price at or below known cost. | `PATCH /variants/{variant_id}`; `POST /products/{product_id}/publish` |
| `upload_missing` | 409 | Finalize was called before the bytes reached storage. | `POST /media/upload-grant/{grant_id}/finalize` |
| `variant_conflict` | 409 | A variant SKU or position collides with another variant of the product (including two in one request). | `PATCH /variants/{variant_id}`; `POST /products`; `POST /products/{product_id}/variants` |
| `variant_not_deletable` | 409 | Only variants of draft products can be deleted. | `DELETE /variants/{variant_id}` |
| `grant_expired` | 410 | The upload grant expired before it was finalized; request a new one. | `POST /media/upload-grant/{grant_id}/finalize` |
| `payload_too_large` | 413 | The uploaded file or body is over the size limit. | `POST /products/{product_id}/artwork` |
| `artwork_rejected` | 422 | The print file failed a check (type, size, dimensions or content). The message says which. | `POST /media/upload-grant`; `POST /media/upload-grant/{grant_id}/finalize`; `POST /products/{product_id}/artwork` |
| `below_cost` | 422 | The price is at or below the provider's production cost; resend with `allow_below_cost: true` to confirm it is intended. | `PATCH /variants/{variant_id}` |
| `currency_unavailable` | 422 | The requested currency has no fresh exchange rate, so prices cannot be shown in it. | `GET /search` |
| `highlight_not_active` | 422 | A product in the list is not live (active), so it cannot be a highlight. `meta.product_ids` names the offenders. | `PUT /highlights` |
| `highlight_unknown_product` | 422 | A product id in the list does not exist. `meta.product_ids` names the offenders. | `PUT /highlights` |
| `image_variant_mismatch` | 422 | The image is linked to a variant that does not belong to this product. | `PATCH /products/{product_id}/images/{image_id}`; `POST /products/{product_id}/images` |
| `invalid_search_filter` | 422 | The search filters are not valid: too many tags, options or colours, an `option` that is not `Name:Value`, an unknown colour family, a blank tag, or `min_price` above `max_price`. | `GET /collections/handle/{handle}`; `GET /products/handle/{handle}`; `GET /products/handle/{handle}/storefront`; `GET /search` |
| `invalid_variant` | 422 | The variant would end up in an invalid state (for example a compare-at price below the price). | `PATCH /variants/{variant_id}` |
| `member_order_mismatch` | 422 | `product_ids` must list every pinned member of the collection exactly once. | `PUT /collections/{collection_id}/products/order` |
| `pin_order_mismatch` | 422 | The submitted order must list every pinned product exactly once; nothing changed. | `PUT /products/{product_id}/recommendation-overrides/order` |
| `provider_owned_field` | 422 | The field is written by provider sync, so an edit here would be overwritten. | `PATCH /variants/{variant_id}` |
| `recommendation_self` | 422 | A product cannot be recommended on its own page. | `POST /products/{product_id}/recommendation-overrides` |
| `unconfirmed` | 422 | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. | `PATCH /variants/{variant_id}` |
| `unsupported_currency` | 422 | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). | `GET /highlights` |
| `validation_error` | 422 | A field failed validation. | `GET /collections`; `GET /products`; `POST /media/upload-grant` |
| `variant_order_mismatch` | 422 | `variant_ids` must list every variant of the product exactly once. | `PUT /products/{product_id}/variants/order` |
| `storage_unavailable` | 503 | Object storage could not be reached. Nothing was saved; retry shortly. | `POST /media/upload-grant`; `POST /media/upload-grant/{grant_id}/finalize`; `POST /products/{product_id}/artwork` |

## Changelog

### 2026-11-11 (category excluded words) NON-BREAKING

**Added**
- `exclude_words` on categories: words that keep a product out of a category even when one of its `words` matches. Accepted by `POST /categories` and `PATCH /categories/{category_id}` (default `[]`), and returned wherever the owner's category shape is. An excluded word always wins; a word cannot be in both lists; "Others" takes none. Changing either list matches the automatically placed products again.
- `excluded` on `GET /categories/explain`: the categories a word matched but an excluded word turned away.

**Changed**
- `matches` on `GET /categories/explain` now lists only categories that would take the product.
- `invalid_category_words` names `exclude_words` as its `field` when that list is the problem.

### 2026-10-30 (direct image uploads) NON-BREAKING

**Added**
- `POST /collections/{collection_id}/images/{slot}/upload`: Upload raw collection banner or card image directly via multipart/form-data. Stores raw image in Cloudflare R2 and triggers background generation of responsive WebP renditions and base64 ThumbHash placeholders.
- `POST /categories/{category_id}/images/{slot}/upload`: Upload raw category banner or card image directly via multipart/form-data.
- `POST /categories/page/images/{slot}/upload`: Upload raw all-categories hub page banner or card image directly via multipart/form-data.
- `POST /products/{product_id}/images/upload`: Upload raw product gallery image directly via multipart/form-data.
- Old superseded R2 source images and renditions are queued for deletion when an image is replaced or removed.

### 2026-10-25 (supplier image edits) NON-BREAKING

**Changed**
- A catalog refresh updates a supplier mockup in place when its picture changes, removes a mockup the supplier dropped, and collapses duplicate mockup rows left by older syncs. The gallery therefore has one row per supplier mockup, and a changed picture gets new rendition URLs.
- `product:updated` webhooks queue a refresh, so a changed primary variant or mockup reaches the storefront without a manual refresh.
- An empty supplier image list is refused rather than allowed to empty the gallery, and a product the supplier deleted keeps its last gallery until it is restored.

**Frontend Migration**
- None required. Keep product JSON caching brief: the image list is what carries the new rendition URLs.

**Deploy**
- Run migration `f0a1b2c3d4e5` (nullable `product_images.source_url`) before the new code serves traffic.

### 2026-10-24 (unmet demand in search insights) NON-BREAKING

**Added**
- `GET /catalog/search/insights` returns `near_misses` and `unavailable` lists (terms that had only close matches, and terms whose matches cannot be bought now), the totals `near_miss_searches` and `unavailable_searches`, and `daily`, one entry per day of the window. Every term object has `near_misses` and `unavailable` beside `zero_results`.
- Migration `e8c1a4b7d9f2` adds `near_misses` and `unavailable` to `search_terms` (default 0). Run it before the new code serves traffic: the insights route reads the columns.

**Changed**
- `zero_results` now means the words alone matched nothing. Before, a search that a filter emptied (a price range, a tag, a category) was counted as finding nothing although its words matched products, and a typo that got close matches was kept out. Days counted before the change keep the old meaning. `/suggest` reads the same count, so a term is no longer held back from suggestions by searches a filter emptied.

### 2026-10-24 (search count flag) NON-BREAKING

**Added**
- `GET /catalog/search` takes `count` (boolean, default `true`). `count=false` keeps the call out of the anonymous (day, term) search count and changes nothing else. Send it when the same words are searched again with another filter, sort or refresh, so one shopper's refinements do not count as separate searches and push a term toward the 5 searches `/suggest` needs to offer it.

**Documented**
- `GET /catalog/suggest` `query` is the cleaned text (the same cleaning as `GET /search`), not the raw input.

### 2026-10-24 (primary variant)

**Added**
- Each storefront variant carries `is_default`: true for the variant the supplier marks as the product's primary one.

**Fixed**
- Choosing another primary variant at the supplier now reaches the catalog on the next refresh. Before, the old variant kept the flag, and a refresh that changed nothing else was skipped as "unchanged". One refresh per product moves it.

### 2026-10-24 (categories replace product types) BREAKING

**Added**
- Categories: groups the owner manages (name, slug, the words that put a product there, an order, a visible switch, a banner and a card picture), plus the same two pictures for the all-categories page. Products belong to one automatically; the owner can place a product by hand. Routes: `GET /categories`, `GET /categories/page`, `GET /categories/handle/{handle}`, and for the admin `POST /categories`, `GET`/`PATCH`/`DELETE /categories/{category_id}`, `PUT /categories/order`, `PUT`/`DELETE /categories/{category_id}/images/{slot}`, `PUT`/`DELETE /categories/page/images/{slot}`, `GET /categories/words`, `GET /categories/explain`, `POST /categories/reclassify` and `POST /categories/{category_id}/products/publish`.
- One category, "Others", always exists. It holds every product nothing else claims, is never shown to customers and cannot be deleted.
- `PATCH /products/{product_id}` takes `category_id` (place by hand, or `null` to hand it back) and `owner_tags` (the owner's own tags, read as clues).
- Products carry `category` (and the admin view `category_source`).

**Changed**
- `product_type` and `product_type_source` are gone from every product view, `GET /search` items and `GET /suggest`; use `category` and `category_source`. `PATCH /products/{product_id}` no longer takes `product_type`.
- `GET /search?type=` takes a category `handle` (or a slug; the old `t_shirts` and `wall_art` spellings still resolve) instead of the fixed list of types. A value that names no category matches nothing. `facets.types` is now `facets.categories` (`{handle, name, count}`, visible categories only).
- The types the code knew became the first categories (Hoodies, Sweatshirts, T-Shirts, Mugs, Blankets, Wall Art, Ornaments). Products of the old type `other`, and products that matched nothing, are in "Others".

**Frontend Migration**
- Regenerate the client. Replace the fixed list of types with `GET /categories`. Build links with `handle` and let the uid decide: if the handle you opened differs from the one returned, redirect to the returned one.
- When `GET /categories/handle/{handle}` answers `available: false`, show the "unavailable" card with a countdown to the all-categories page, not an error page. The category's products are still on sale elsewhere.
- Read the shop's size filter title from `size_label`, not from the type.

### 2026-10-23 (product types, colour families, collection search) NON-BREAKING

**Added**
- Products have a `product_type` (`hoodies`, `sweatshirts`, `t_shirts`, `mugs`, `blankets`, `wall_art`, `ornaments`, `other`), read on every sync from the supplier blueprint's title. The admin view also returns `product_type_source` (`auto` or `manual`). `PATCH /products/{product_id}` takes `product_type` to override it, or `null` to hand it back to the sync.
- `GET /search` takes `type`, `colour` (repeatable colour families, matched as OR) and `collection` (search within one collection, in its own order when there are no words). `facets` adds `types` and `colour_families`, each counted without its own filter.
- `GET /suggest` returns `currency`, and each product's `product_type`, first `image` and `price_from_minor`. It takes `currency`. With an empty `q` it returns the most searched terms.

**Changed**
- Option names are canonical: whatever the blank calls them ("Comfort Colors® Colors", "Clothing sizes"), products, variants and facets now say `Color` and `Size`. Search `option` filters and smart-collection rules saved with an older spelling are read the canonical way, so they keep matching. Existing rows are renamed by the migration; colour families are filled from stored hex codes; product types fill in on the next sync of each product.

**Frontend Migration**
- Regenerate the client. Show option names from the API as they are; do not match on the old names.
- `items[].product_type` is null for products not yet synced with a blueprint: treat null as "no type".

### 2026-10-23 (success codes of five routes) NON-BREAKING

**Changed**
- `openapi.json` and this document now declare the success codes these routes already returned. The bodies are the same as before.
  - `POST /recommendations/refresh` answers `202` when the scope is larger than 25 live products and is queued (`200` otherwise).
  - `POST /products/{product_id}/recommendation-overrides` answers `200` when the override replaced the other action or was already so (`201` when it is added).
  - `POST /collections/{collection_id}/products` and `POST /collections/{collection_id}/exclusions` answer `200` when the product was already pinned or excluded (`201` when it is added).
  - `POST /media/upload-grant/{grant_id}/finalize` answers `201` when a new revision of the print file was created (`200` when the grant was already finalized or the bytes are already that position's current file).
- The refresh `422` for `scope: all` without `confirm: true` is spelled out. There is no `409` on that route.

**Frontend Migration**
- Regenerate the client. Treat every `2xx` as success on these routes: the code only says whether something new was created, queued or already so.

### 2026-10-22 (empty collections) NON-BREAKING

**Added**
- `product_count` on every collection response: the products the collection really shows, rule matches included.

**Changed**
- `GET /collections` leaves out collections with no active product for the public; `GET /collections/{collection_id}`, `GET /collections/handle/{handle}` and `GET /collections/{collection_id}/products` answer `404 collection_not_found` for them. Admin tokens still see every collection and its (possibly empty) product list.

**Frontend Migration**
- Do not build links to collections from your own lists; use `GET /collections`. A saved link to a collection that has emptied now reads as not found, so handle that 404. Use `product_count` for "N products" labels instead of `member_count`.

### 2026-10-22 (images per variant) NON-BREAKING

**Added**
- `variant_ids` (array of UUID string) on every image in the storefront view (`PublicImage`). It lists the listed variants the picture is for; empty means the picture is shared. Existing products carry empty lists, so every picture is shared, until their next catalog refresh.

**Changed**
- A product no longer keeps at most 30 pictures from the supplier: every picture is imported on the next refresh.

**Frontend Migration**
- Regenerate the client. To show only the selected colour's pictures, keep the images whose `variant_ids` is empty or includes the selected variant's `id`, and return to the first picture when the list changes.

### 2026-10-21 (image previews) NON-BREAKING

**Added**
- `thumbhash` (string or `null`) on every product image (`images[]` on admin and storefront reads, and the `POST /products/{id}/images` response) and on collection `banner` and `card`: a base64 ThumbHash blurred preview to show while the real image loads. See "Placeholder (`thumbhash`)".

**Frontend Migration**
- Regenerate the client. Add the field to image types as nullable. Show the placeholder while `thumbhash` is set and the image loads; fall back to a flat colour when it is `null`. Existing pictures are filled in over the sweeps after the release.

### 2026-10-21 NON-BREAKING

**Changed**
- Product reads are now typed in `openapi.json`. A caller without an admin token gets the storefront view, schema `PublicProductResponse` (with `PublicVariant`, `PublicImage`, `PublicOption`); an admin gets `ProductResponse`. The routes whose response is one or the other (`GET /products`, `GET /products/{product_id}`, `GET /products/handle/{handle}`, `GET /collections/{collection_id}/products`, `GET /search`, the highlights and the recommendation lists) are documented as that union; `GET /products/handle/{handle}/storefront` is always `PublicProductResponse`.
- `GET /search` `facets` is typed (`SearchFacets`: `total`, `tags`, `options`, `price_minor`, `on_sale`, `available`).
- In the storefront view, an option group is `{name, type, values}` and a value is `{id, title, hex}`. For options added by hand `type` is `""` and `id` and `hex` are `null` (before, those keys were missing), and a variant's `options` values are always strings. Any other keys on an option are no longer passed through.
- `size_guide` is still an open object: it is the supplier's own chart, passed through, so its shape is theirs.

**Frontend Migration**
- Regenerate the client. Treat `id` and `hex` on an option value as nullable. A caller that only ever reads signed out can narrow the union to `PublicProductResponse` (the fields `currency`, `available` and `price_from_minor` are only on that member; `metafields` and `created_at` only on the admin member).

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22 (ratings) NON-BREAKING

- Product responses (public and storefront) carry `rating_avg` (number \| null, null until a review is approved) and `rating_count` (integer). Read the reviews themselves from reviews.md.
- `GET /catalog/search` accepts `min_rating` and `sort=rating`; `GET /catalog/products` accepts `min_rating`.
- Nothing in the catalog API writes a rating; `rating_avg` and `rating_count` are computed from approved reviews.

### 2026-10-20

- New: collection `banner` and `card` pictures (`PUT`/`DELETE /collections/{id}/images/{slot}`); store highlights
  (`GET /highlights`, `GET /highlights/curated`, `PUT /highlights`); archiving a highlighted product answers
  409 `product_in_highlights`, and so does unlisting any of its variants; `POST /products/{id}/archive` and
  `PATCH /variants/{id}` take an optional `remove_from_highlights`. Sync reports gain `warnings`.

### 2026-10-19

- New: `width`, `height` and `renditions` on every image; `POST /products/{id}/images/renditions`.

### 2026-10-17

- New: `has_artwork`, `artwork[]`, `artwork_missing_placements[]` on admin product responses;
  `GET /products?artwork=missing|present`; `POST /products/{id}/artwork`. Printify import and
  refresh now fetch the design files (reports gain `artwork_fetched` and `artwork_failed`).
- The first refresh after deploy re-syncs every Printify product once (the artwork ids joined the
  content hash), which also backfills their artwork.

### 2026-10-16

- Added `currency`, `compare_at_minor`, `unavailable_reason` per variant, and `available`,
  `price_from_minor`, `currency` per product in the public view; added `?currency=`.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Products, variants, images, artwork snapshots, collections, search, recommendations.

**Visibility.** Reads are role-aware. Admins see every product in full,
including `metafields`. Everyone else sees **only active products**, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
Drafts and archived products do not exist for the public: by id or handle they
return the same 404 `product_not_found` as an unknown product, and the list's
`total` does not count them. All writes need the admin role (401 without a
token, 403 for non-admins).

### Handles: `<slug>-<uid>`

Products and collections are addressed in public URLs by a **handle**, for example
`/products/blue-mug-k3x9q2m7`. Every product and collection has two fields for it:

- `uid`: 8 random characters (`2-9` and `a-z` without `i l o`), always at least one digit and
  one letter. It is minted once, can never be sent or changed through the API, and is the only
  part that identifies the item.
- `slug`: plain words for people and search engines. Admins can change it (`PATCH /products/{id}`
  or `/collections/{id}`), and it does **not** have to be unique: two products may share one.
- `handle`: `slug` + `-` + `uid`, the canonical public path segment. It is in every product and
  collection response, in the storefront view, and in search suggestions.

How a handle is read: the uid is the text after the last hyphen. The slug in front of it is
ignored, so `old-name-k3x9q2m7`, `anything-k3x9q2m7` and `k3x9q2m7` all return the same item. The
response's `handle` is the canonical one: **when it differs from the path you asked for, the
storefront should redirect the visitor** (a 301 for search engines) to the canonical URL. The
API itself never redirects, so the storefront decides how.

When there is no match (no uid, a mistyped uid, or a uid nobody has), the answer is `404`
(`product_not_found` or `collection_not_found`) and the visitor should land on a "this page does
not exist, but here are related products" view. The error already carries what that view needs:

- `error.meta.search_query`: the handle's words without the uid or anything that looks like a
  mistyped one, e.g. `blue mug` for `blue-mug`, `blue-mug-k3x9q2m7` or `blue-mug-k3x9q2`.
  Put it in the search box. `null` when no words are left (a bare uid).
- `error.meta.related`: the first 8 results of that search, in the storefront view and the
  requested `?currency=`: live products only, the same ranking, typo tolerance and synonyms as
  `GET /search`. Empty when nothing matches. Showing them needs no second request.

The lookup is not counted as a search, so dead links do not distort the search insights.
Drafts and archived items answer exactly like a missing one (same `meta`, and they are never in
`related`), so nothing unpublished is revealed.

Imported (Printify) products get their slug from the title, with no suffix.

### Products

`page >= 1`, `1 <= page_size <= 100`; anything else is a 422 envelope.

#### Create and edit rules

Every write on this page by an admin (products, variants, images, collections, artwork, upload grants) is
recorded in the admin audit log (`GET /admin/team/audit-log`, owners) with the admin, the target and what
changed (field names, never values; a price change also carries its `reason`). A request that fails, or
an edit that changes nothing, leaves no row.

- Variant positions are unique per product and SKUs are globally unique, both
  409 `variant_conflict` (including two variants with the same SKU in one
  request, and a lost race on either key).
- `description` is at most 20,000 characters (create and edit). Printify sync stores its own
  cleaned plain text: HTML is stripped, the size-guide table is removed, and paragraph and
  bullet breaks are kept as `\n`, so clients must render line breaks rather than assume one line.
- An image's `position` is `0 .. 2147483647`.
- `price_minor` is an integer in minor units, `1 .. 2147483647`.
  `compare_at_minor` is optional and must be `>= price_minor`. `position` is
  `0 .. 10000`.
- `metafields` may not contain the reserved keys `provider`, `sync`, `images_meta`,
  `version` (Printify sync) or `owner_tags` (set those through the `owner_tags` field
  instead), and the object sent is capped at 16 KiB serialized. These checks run on the
  object in the request, before the merge: stored keys outside that set are never
  re-validated, so a client that round-trips stored metafields must strip the reserved keys
  and need strip nothing else. The merged result is not measured again. Variant
  `attributes` may not contain the sync-owned keys `provider`,
  `provider_variant_id`, `provider_enabled`, `provider_available`,
  `provider_price_minor`, `cost_minor`, `grams`, `express_eligible`,
  `economy_eligible`, and are capped at 4 KiB. Violations are 422.
- `PATCH` semantics: `metafields` is a top-level merge. Keys you send are set,
  keys you omit are kept (so sync-written options, size guide and tags survive
  an unrelated edit), and a key sent as `null` is deleted. `description: null`
  clears the description; omitting `description` leaves it alone.
- Image `url` must be `https` without credentials and its host must be in the
  allowlist: the host of `R2_PUBLIC_BASE` plus the comma-separated
  `IMAGE_HOST_ALLOWLIST`. **With neither configured, every image URL is
  rejected** (fail closed). Max length 2048.

#### Status machine and the publish gate

`draft → active | archived`, `active → archived`; archived is terminal. Status
changes take a row lock, so a concurrent publish and archive cannot both win.

Publishing (`→ active`) is refused with 409 `product_not_sellable` unless:

1. at least one variant is **sellable** (listed, reported available by the
   provider, price `>= 1`), and
2. every sellable variant has a provider mapping (`PUT /fulfillment/variant-map`)
   with print files, except mappings for the `test` provider, and
3. no sellable variant is priced at or below its known production cost
   (`cost_minor`, recorded by Printify sync).

The error's `meta.reasons` lists what is missing. A refused publish changes
nothing.

Archive (`POST /products/{id}/archive`) is not gated by the publish rules, but a product that is one of
the [store highlights](#store-highlights) is refused with 409 `product_in_highlights` (`error.meta.position`
is its spot, 0 first). The UI should ask the admin, then repeat the call with the optional body
`{"remove_from_highlights": true}`, which takes it off the highlights and archives it in one step (the other
highlights keep their spots). Without a body the call behaves as before for any product that is not highlighted.

### Variants

- **SKU is identity** and cannot be changed. `position` defaults to the end;
  reordering swaps safely (send every variant id once).
- **Only fields you send change.** `attributes` is a top-level merge (a `null`
  value deletes the key); `compare_at_minor: null` clears it. Sync-owned
  attribute keys are rejected, as on create.
- **Withdraw a live variant** with `{"attributes": {"listed": false}}`. Deleting
  is only for variants of draft products, because orders and history refer to
  live ones.
- **A variant added to a live product starts unlisted**, so customers cannot buy
  it before it can be fulfilled. Listing it (`{"attributes": {"listed": true}}`)
  runs the publish checks for that variant (mapping with print files, not below
  cost) and returns 409 `product_not_sellable` with `meta.reasons` if it is not
  ready.
- **Price edits are deliberate.** On a product that is live, changing
  `price_minor` needs `reason` (10 to 1000 characters) and `confirmed: true`,
  otherwise 422 `unconfirmed`. A price at or below the variant's known
  production cost is refused with 422 `below_cost` unless the request also
  sends `allow_below_cost: true`. `compare_at_minor` must stay `>= price_minor`.
  Every price or compare-at change appends an audit row (actor, reason, old and
  new values), readable through `price-history`.
- **Provider-owned fields.** For a variant linked to Printify, `title` is
  overwritten by sync and is refused (422 `provider_owned_field`); so is
  `price_minor` while `sync.manage_price` is on.

### Storefront view and the sellable rule

The public view lists only **listed** variants (not retired by the provider,
not hidden locally) and tells you which of them can be bought right now:

```json
{"id": "…", "title": "…", "currency": "USD", "available": false, "price_from_minor": null,
 "variants": [{"id": "…", "sku": "…", "price_minor": 2500, "compare_at_minor": null,
  "options": {"Size": "S"}, "position": 0, "available": false,
  "unavailable_reason": "out_of_stock"}], "options": [...]}
```

`available` is the same rule cart and checkout enforce (see orders.md): a
variant with `available: false` is shown but cannot be carted or bought.
`options` contain only values some listed variant still uses.

### Artwork

Artwork is a **product's print files**, one current file per print position (`front`, `back`,
`neck_label`, ...). It belongs to the product, never to a variant, and it is product information
only: checkout does not freeze it and fulfillment never sends it to a provider (what gets printed is
the variant's provider mapping, see fulfillment.md).

There is no variant artwork and no per-order artwork: `POST /variants/{id}/artwork`,
`GET /orders/{id}/artwork` and `variant_id` on a grant were removed. A grant issued for a variant
before that is refused at finalize (`409 grant_rejected`, the staged file is deleted); ask for a new
one with `product_id`. Rows written under the old model stay in the database, unread.

#### Product artwork (the print file, not the mockup)

Admin product responses carry the actual design files alongside the mockup `images`:

- `has_artwork` (bool): the product has at least one print file.
- `artwork[]`: the current file per print position: `placement` (`front`, `back`, ...), `source`
  (`admin` or `printify`), `content_type`, `byte_size`, `sha256`, `width_px`/`height_px`, and `url`, a
  signed link that lasts one hour (`null` if storage is not configured).
- `artwork_missing_placements[]`: positions Printify has a design on that we hold no file for.

Never present on the storefront views: print files stay private.

Filter the admin list with `GET /products?artwork=missing` (no print file at all) or `artwork=present`.
A product with only some of its positions has `has_artwork: true` and a non-empty `artwork_missing_placements`.

Where the files come from:

- **Printify sync.** The product JSON from Printify lists the design file placed on each print
  position (`print_areas[].placeholders[].images[]`, with its own download URL). Import and refresh
  fetch these into our storage. A product whose designs differ per variant (light art on dark
  shirts) keeps the file used by the most variants for each position. A download that fails is
  reported (`artwork_failed`) and retried on the next refresh; it never fails the sync. When Printify
  swaps the design file, the new file becomes current.
- **Admin upload** (`POST /products/{id}/artwork?placement=`, files up to 10 MiB; bigger ones use an
  upload grant, see "Large files" below). The newest upload per position is current, and a Printify
  sync never replaces an admin upload. History is kept as revisions.

#### What an upload must satisfy

- Type: png / jpeg / webp / tiff / pdf, at most 100 MiB. **A direct upload through the API
  (`POST /products/{id}/artwork`) is limited to 10 MiB**: a larger file gets `422 artwork_rejected`
  whose message points to the upload grant below, and a request body over 12 MiB is refused with
  `413 payload_too_large` before it is read. Files up to 100 MiB go through an upload grant, which
  never passes through the API. The file's leading bytes must match its declared type (a renamed
  executable is rejected).
- `placement` is `[a-z0-9_]{1,32}` and is required.
- **Print size.** Raster images are measured from their file header and must be
  at least `ARTWORK_MIN_PIXELS` (default 1000) on the shortest side and at most
  `ARTWORK_MAX_PIXELS` (default 30000) on the longest; an unreadable header is
  refused. The stored asset reports `width_px` and `height_px`. PDFs have no
  pixel size (both null) and are not size-checked.
- The direct upload is read with a hard cap, so an oversize file is rejected
  without being buffered.

**Revisions are per product and position.** Each position has its own revision history. The
stored object is content-addressed and shared, so identical bytes uploaded for another product, or
for another position of the same product, create that position's own asset row pointing at the same
object. Uploading the bytes that are already a position's current file returns the existing asset
(idempotent). Uploading older bytes again creates a new revision and becomes the current file.

#### Large files: grant, upload, finalize

1. `POST /media/upload-grant` with `{product_id, placement, content_type, filename}` returns a
   signed PUT URL (valid for 15 minutes) and a `grant_id`. The browser must send the same
   `Content-Type` it asked for.
2. The browser PUTs the file straight to storage.
3. `POST /media/upload-grant/{grant_id}/finalize` reads the stored object back
   and only then trusts it: size, signature against the declared type, pixel
   size, and a SHA-256 hash, all pinned to the object's ETag. The validated
   object is copied to its immutable `artworks/{sha256}.{ext}` key (the copy
   fails if the object was replaced after it was checked) and registered as the
   product's newest file at the grant's position, with `source: "admin"`, so a Printify sync never
   replaces it. The staging object is deleted. The response is the same product artwork object the
   direct upload returns.

Finalize is idempotent and must happen within an hour of the grant.
`upload_missing` (409) means nothing has been uploaded yet; the grant stays
pending, so upload and retry. A file that fails inspection is deleted and the
grant becomes final (`grant_rejected` on any further call); ask for a new one.
Abandoned grants are expired, and their objects deleted, a few at a time
whenever a new grant is issued. Set a bucket lifecycle rule on the `uploads/`
prefix (for example one day) as a backstop for anything left behind.

`storage_unavailable` (503) means the storage backend is misconfigured or
failing; its message is generic and never names configuration or backend
errors. `artwork_rejected` (422) always means the upload itself is unacceptable.

### Collections

#### Pictures: `banner` and `card`

A collection has two picture slots. The `banner` is the wide picture at the top of the collection's own page.
The `card` is the tile picture for the home page and the `/collections` list. Collection responses carry both as
`banner` and `card` (each an object or `null`):

```json
{"slot": "card", "url": "https://...", "alt": "Rolling waves", "width": 2400, "height": 1200,
 "renditions": [{"width": 320, "height": 160, "url": "https://..."}],
 "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw==", "source": "own"}
```

- `PUT /collections/{id}/images/{slot}` with `{url, alt}` sets or replaces one slot (`slot` is `banner` or
  `card`). `alt` is required (1 to 255 characters, not blank) because it is what screen readers say. `url` must be
  https on the image host allowlist, the same rule as product images. The response is the whole collection.
- `DELETE /collections/{id}/images/{slot}` clears a slot, and the fallback below applies again.
- Pictures are resized by the same worker sweep as product images. Right after a set, `renditions` is empty,
  `thumbhash` is `null` and `width`/`height` are `null`: show `url` until they fill in, then build `srcset` as for products (see
  "Resized images"). Replacing a picture starts the resizing over.
- **Fallbacks**, so a page is rarely bare. `source` says which one applied: `own` (set for that slot), `card` (a
  banner with none of its own uses the card picture) and `product` (a card with none of its own uses the first
  picture of the collection's first live product, in the order shoppers see the collection). Only active products
  lend a picture. With no picture of its own and no product with a picture, the field is `null`.
- Deleting a collection deletes its pictures.

#### Kinds

A collection has **pinned members** (products added by hand, in `position` order),
optionally a **rule**, and, when it has a rule, **exclusions** (products the rule must never
show). The response reports which of three kinds it is:

| `kind` | Shape | Products shown |
|---|---|---|
| `manual` | no rule | the pinned members, by `position` |
| `smart` | a rule, no pinned members | the products the rule matches, newest first |
| `hybrid` | a rule plus pinned members | pinned members first (by `position`), then the rule's matches, newest first. A product that is both appears once, in the pinned part |

Whatever the kind, a collection shows **its pinned members, plus what its rule matches, less
its exclusions**. `member_count` counts pinned members and `exclusion_count` counts
exclusions; exclusions never change `kind`.

`smart: true` means "has a rule" (smart or hybrid). `member_count` counts pinned members
only. Pinning a product on a rule-driven collection makes it a hybrid; unpinning the last
one makes it smart again. Unpinning a product the rule still matches does not hide it: exclude
it to do that.

**Empty collections are hidden from customers.** The public list leaves out a collection that
shows no active product, and its detail, by-handle and products reads answer
`404 collection_not_found` (the same as an unknown one). A rule-driven collection counts its rule matches, so a smart
collection with matches is visible even though `member_count` is 0. `product_count` is the real
number of products shown (active only for the public, every status for an admin). It is a
point-in-time count: a collection can appear or disappear as products are published or archived.
The products read decides the same way from its own `total`, so a page past the end of a
collection that has products is still `200` with an empty page. Admin tokens read an empty
collection and its empty product list.

Product reads follow the same visibility as everywhere else: the public sees only active
products in the storefront view, admins see every product in full, and the `total` never
counts what the caller cannot see.

#### Editing

`PATCH /collections/{id}` takes any of `slug`, `title`, `rule`, plus `confirm` and
`pin_current_matches`; at least one of slug, title or rule is required. Slugs are mutable
(not unique, see Handles below). Changing it never breaks a link: the uid in the handle is
what identifies the collection.

`rule` has three states: absent leaves the rule alone, an object sets or replaces it, and an
explicit `null` removes it (so the collection becomes manual, keeping only its pinned
members).

A rule change that would make **live** (active) products appear or disappear is refused with
`409 collection_change_unconfirmed` until it is repeated with `"confirm": true`. The refusal
changes nothing and reports the effect in `error.meta`:

```json
{"kind_from": "smart", "kind_to": "manual", "products_added": 0, "products_removed": 12}
```

Drafts and archived products are not counted, and products already pinned are not counted
(they show either way). A change that alters nothing live, such as one that only touches
drafts, applies without `confirm`.

To switch a smart collection to manual **without losing anything**, send
`{"rule": null, "pin_current_matches": true}`. Every product the rule matches today (drafts
included) is pinned as a member, in the order the collection showed them, so the listing is
identical before and after and no `confirm` is needed. It is only valid together with
`"rule": null`. To go back, set a rule again; the pinned products stay pinned (a hybrid).

#### Ordering

`POST /collections/{id}/products` without `position` appends after the last member. `PUT
/collections/{id}/products/order` sets the whole order: `product_ids` must list every pinned
member exactly once, else `422 member_order_mismatch` and nothing changes. Products a rule
adds are not members and always follow the pinned ones.

#### Exclusions

`POST /collections/{id}/exclusions` with `{"product_id": ...}` stops a rule from showing that
product, whatever it matches, for the public and for admins alike. It holds when the product
is later published or retitled. `DELETE .../exclusions/{product_id}` lets the rule show it
again (if it still matches).

- A collection with **no rule** has nothing to exclude from: `409 collection_has_no_rule`.
  Unpin the product instead.
- A product is **pinned, excluded, or neither**, never both. Excluding a pinned product is
  `409 product_is_pinned`; pinning an excluded one is `409 product_is_excluded`. Undo one
  first.
- Exclusions survive rule changes. Removing a rule leaves them in place (inert), so putting a
  rule back restores the same collection. `pin_current_matches` does not pin excluded
  products, since they were not showing.
- Excluded products are not counted in the `collection_change_unconfirmed` numbers, which
  only count what shoppers would see appear or disappear.

#### Deleting

Its handle stops resolving (404, with the search hint described above); the slug itself is free to use again.
Its slug can be reused.

#### Rules

A rule is `{"match": "all" | "any", "conditions": [...]}` with 1 to 10 conditions, each
`{field, op, value}` (plus `name` for `option`):

| field | ops | value |
|---|---|---|
| `title` | `contains`, `not_contains`, `equals`, `starts_with` (case-insensitive) | text, 1 to 100 chars |
| `tag` | `equals`, `not_equals` (case-insensitive, against `metafields.tags`) | text, 1 to 100 chars |
| `option` | `equals` (case-insensitive value; `name` is the option, matched exactly, e.g. `Size`) | text, 1 to 100 chars |
| `price_minor` | `gte`, `lte` (the product's lowest sellable variant) | integer `0 .. 2147483647` |
| `age_days` | `lte` (new arrivals), `gte` (older than) | integer `0 .. 3650`, days since created |
| `on_sale` | `is` | `true` / `false`: a sellable variant has a compare-at price above its price |
| `available` | `is` | `true` / `false`: at least one variant can be bought now |

"Sellable" is the same rule the storefront and checkout use: listed, not retired by the
provider, in stock at the provider, and priced at 1 or more. `option`, `price_minor`,
`on_sale` and `available` look only at sellable variants. `name` is required for `option`
and rejected elsewhere. Anything else is a 422. Rules written before the newer fields still
mean what they did.

The database evaluates the rule and pages the result, so reading a smart collection costs
the same however large the catalog is, and membership is always current (nothing is stored).
A stored rule that no longer validates matches nothing.

### Categories

Collections are curated by hand; a category is filled automatically. It is a way to browse by kind of
product ("Mugs", "Hoodies") and **never** decides whether a product can be seen or bought.

- **Words.** The owner picks the words that mean a category (`GET /categories/words` lists the words found in
  the catalog). A product belongs to the first category, in the owner's order, with a word among its clues.
  Clues are the words of the supplier's blueprint title, the supplier's tags and the owner's own tags
  (`owner_tags`). The product's own title is not a clue: it names the design, not the blank.
- **Whole words only.** `mug` matches `mug` and `mugs` (a word and its plain plural are the same word) but not
  `smug` or `muggler`. Hyphens are kept both ways: "T-shirt" gives `t`, `shirt` and `tshirt`.
- **"Others".** A product nothing claims sits in "Others", which only the admin can see. It is still for sale
  everywhere; the admin finds the products in it (`GET /search?type=<its handle>&status=...`), then tags them or
  places them by hand.
- **Order.** Where two categories could both claim a product the first wins ("Hooded Sweatshirt" is a hoodie
  when Hoodies comes before Sweatshirts). Reordering, editing words, adding a category and deleting one place
  the automatic products again. A product placed by hand (`category_source: "manual"`) is never moved by any
  of that, nor by a sync.
- **Visibility.** `visible: false` only means customers cannot open the category's page: they get
  `available: false` (see `GET /categories/handle/{handle}`) and the category is not offered as a filter.
  Its products, its pictures and what the owner can do with it do not change.
- **Handles.** A category's public path is `<slug>-<uid>`. Only the uid decides, so renaming the slug never
  breaks a saved link: the old handle still answers, with the current `handle` in the body.
- **Pictures.** Like a collection, a category has a `banner` and a `card`; the all-categories page has its own
  pair (`GET /categories/page`). Same fallbacks (card: a live product's picture; banner: the card), same
  resizing and `thumbhash`. Only deleting a category deletes its pictures.
- **Deleting.** A category that still holds products is deleted only with `confirm=true`; its products then go
  to `move_to` or are matched again, and land in "Others" if nothing claims them. "Others" cannot be deleted.
- **Publishing a category's drafts.** `POST /categories/{id}/products/publish` publishes the draft products of
  a category one by one through the normal publish checks and reports the ones it skipped. There is no
  "hide all" because a live product can only be archived, which is final.

### Store highlights

The (at most 8) products the store features in its highlight spots. An admin picks them; the public list is
always safe to render.

- **Replace whole.** `PUT` replaces the list atomically; an empty list clears it. A refused call changes nothing.
  Only `active` products can be highlighted. The limit of 8 is also enforced by the database.
- **Public read.** `GET /highlights` returns the picks in order, each `{position, curated: true, product}`. A pick
  that cannot be bought right now (sold out, no sellable variant, withdrawn) is skipped on every read, and the
  gap is filled from what is trending (the same list as `/recommendations/trending`, never a product already
  shown) with `curated: false`, so the list is not short of live products. `curated_count` is how many are real
  picks. With no picks at all the list is simply what is trending or new. `position` is the spot in the list as
  shown (0 first). Anonymous reads are cacheable for 5 minutes (`Cache-Control: public, max-age=300`); admin reads
  are `private, no-store`.
- **Admin list.** `GET /highlights/curated` shows the stored picks, each with `live` (buyable now). A pick with
  `live: false` is hidden from the public until it can be bought again.
- **Switching it off from our side.** An admin cannot turn a highlighted product off without it being deliberate.
  Two actions are refused with 409 `product_in_highlights` (`error.meta.position` is its spot, 0 first) until the
  product is off the list: archiving it ("Status machine and the publish gate"), and unlisting **any of its variants**
  with `PATCH /variants/{id}` `{"attributes": {"listed": false}}`. Both take the optional `remove_from_highlights:
  true`, which takes the product off the list and does the action in one step; a refusal changes nothing. The
  provider sync is different: it is authoritative, so it is never blocked. It removes the product and logs a warning
  (below). A highlight replacement and an archive
  at the same moment cannot leave an archived product highlighted.
- **Provider sync.** Printify sync never archives a product; it can leave it with no sellable variant (all variants
  retired, out of stock, or the product deleted at the provider). When a sync (availability or content, one product
  or the sweep) leaves a highlighted product unbuyable, it is **removed from the highlights** and a warning is
  logged (see admin.md, "Sync warnings"). The removal happens in the same transaction as the sync. If the product
  comes back, it is not re-added: an admin picks again. The sync report gains `warnings`: a list of
  `{id, kind: "highlight_removed", product_id, product_title, position, message}` (empty when nothing was removed);
  the availability sweep result has the same list.

### Recommendations

Products to show beside a product, in a cart, on an account and on the home page. They come from what customers
bought together, from products alike in title and tags, and from what is selling lately, and each one says why it
is there. A background refresh (ops.md) does the heavy work, so reads are a few keyed lookups.

Every list is `{"items": [{"reason": {"source", "times"?}, "product": ...}], "personalized": bool}`, the product in
the same storefront view (and `currency`) as the product list. `source` says why:

| `source` | Meaning |
|---|---|
| `pinned` | An admin pinned it on this product |
| `bought_together` | Customers bought it in the same order; `times` is how often |
| `similar` | Alike in title and tags |
| `trending` | Selling and being viewed lately |
| `new` | The newest products; the last resort, so a list is never empty |

Ranking. Bought-together and similar evidence is blended into one score (a purchase signal counts 1.0, similar
wording 0.4) and added up across the products asked about, so with two things in a cart, something that goes with
both ranks above something that goes with one. Pinned products lead, and trending then new fill what is left.

- **Bought together** needs 3 co-purchases (ever) and is scored by how strongly the two sell together against
  how often each sells at all (cosine), so a best seller that is in everyone's order is not a partner for
  everything.
- **Counters fade.** A pair's weight halves every 90 days and trending halves every 7, so last year's habit does
  not outrank this month's, and a pair whose faded weight drops below 1 is no longer suggested.
- **Only products that can be bought right now** are returned, checked against the live catalog on every read: a
  product that sells out or is withdrawn disappears at once, whatever the age of the lists.
- Excluded products never appear; the product itself and (for cart and account) what is already in the cart or
  owned never appear. Overrides apply to a product's own page only.
- A sale counts 24 hours after payment and only if still a sale, once per order however many of a product it holds
  (an order is capped at 10 distinct products). Refunds after that feed the refund guard below, not the scores.
- **Products with a high refund rate are left out** (see Refund guard). They stay on sale.

What an admin can do. Any signed-in admin can: pin a product so it always leads another product's recommendations,
exclude a product so it never appears there, switch a pin to an exclusion or back, remove an override, reorder the
pins in place, list a product's overrides, read the recommendations of a product that is not yet published (with the
full admin product view), read `/catalog/recommendations/status`, and force a refresh for a group of products. Every
change is audited (`recommendation_pinned`, `recommendation_excluded`, `recommendation_override_removed`,
`recommendation_pins_reordered`, `recommendations_refreshed`). Overrides apply to that product's own page only, and a
pinned product still has to be buyable to be shown. An admin cannot change the scoring, thresholds or half-lives (they
are code), or recommend a product on the home page or in carts.

Pins are ordered by `position`: a new pin goes to the end, and `PUT .../recommendation-overrides/order` sets the whole
order (every pinned product exactly once, else 422 `pin_order_mismatch` and nothing changes). Changes to one product's
pins are applied one after the other, so pins added at the same moment never share a place.

#### Refund guard

A product that customers keep getting refunds for stops being recommended: it is dropped from product pages, carts,
account picks and trending. It is **never hidden from sale, search or its own page**, and an admin pin still shows
it. This is advice for shoppers, not a verdict on the product; the list below is for people to look at.

How the rate is worked out:

- Refunds are recorded per payment (an amount and a reason), not per line, so each approved refund is turned into a
  **share of its order** (amount over order total, at most 1) and spread over that order's products: a full refund
  counts against every product in it, a 40% refund counts 0.4 of each unit. That is exact for a one-product order and
  an approximation for a mixed one.
- The reason scales it: `defect` and `lost` count in full, `preference` counts half, and `cancel_pre_production`
  not at all (nothing was made, so it says nothing about the product). A reason this list does not know counts in full.
- A refund counts once, when it is decided after the sale had settled (24 hours after payment; a refund inside that
  window is covered by the normal sale rule) and after the sale itself has been counted. Both sales and refunds
  fade with a 90 day half-life, and a refund fades from the day of the sale it refunds, so it cancels exactly what that
  sale added.
- The rate is `refunded / sold`, **smoothed toward the catalog average** (as if each product had ten more sales at
  the average), so one refund on two sales does not condemn a product. The catalog average is recomputed once a day.

A product is held back only when **all three** hold: it has sold at least `REFUND_GUARD_MIN_UNITS` (default 10,
faded), its smoothed rate is at least `REFUND_GUARD_MIN_PERCENT` (default 15) percent, and the rate is at least
`REFUND_GUARD_MULTIPLE` (default 3) times the catalog average. The last test means a shop where everything is
refunded often holds nothing back: it is about products that are unusual for this catalog. Flags are judged when a
product's sales or refunds change and again every day, so a flag lifts by itself when sales outweigh the refunds or
when the evidence fades. The rate is only as good as the data: until real orders show how the settings behave,
treat the defaults as a starting point and tune them.

`GET /catalog/recommendations/quality` (admin) lists products with refunds, worst smoothed rate first, with
`units` (sold, faded), `refunded` (reason-weighted refunded units), `raw_rate`, `rate` (smoothed, the one judged),
`held_back`, plus the catalog `average_rate` and the active `thresholds` (`{min_units, min_rate, multiple_of_average}`: a product is held back only when it clears all three). `held_back=true` or `false` filters it.
`GET /catalog/products/{id}/quality` shows one product's picture over the last `days` days, with refunds by reason
(count and refunded units) and by variant with units sold beside them, because a defect usually traces to one size,
colour or print before it shows on the whole product. It returns the same numbers as the list row plus `average_rate`, `thresholds`, `days`, `by_reason` (`{key, refunds, units}`: approved refund requests and refunded units, not reason weighted) and `by_variant` (`{variant_id, title, sold, refunded}`, worst first). `GET /catalog/recommendations/status` reports
`held_back_products`, `refund_rate_average` and `refunds_counted_through`.

#### Forcing a refresh

The refresh normally runs by itself (see Freshness). `POST /catalog/recommendations/refresh` makes it happen now for
a group of products, for example after a bulk edit of tags or when one product's list looks wrong.

```json
{"scope": "tag", "tag": "mugs", "trending": true}
```

| `scope` | Needs | Covers |
|---|---|---|
| `product` | `product_id` | One product |
| `products` | `product_ids` (1 to 100) | A list of products |
| `collection` | `collection_id` | Everything shown in the collection: pinned products, plus what its rule matches, less its exclusions |
| `tag` | `tag` | Everything with that tag (case-insensitive) |
| `rule` | `rule` | Everything a collection rule matches: title, tag, option, price, age, on sale, available, combined with all or any |
| `all` | `confirm: true` | Every live product |

Exactly the field its scope names is allowed, anything else is a 422. Unknown products and collections are 404 (an
unknown id is never treated as an empty scope). Only live products have similar lists, so only they count toward
`matched`.

- **A small scope** (up to 25 live products) is rebuilt during the request (`mode: "inline"`, 200): each list is
  recomputed whether or not anything changed, and pushed into its neighbours' lists. `recomputed`, `pushed` and
  `slow` (lists that exceeded the 3 second limit and were stored empty) say what happened.
- **A larger scope** goes to the front of the scheduled refresh's queue (`mode: "queued"`, 202, `queued` = how many).
  The scheduled run works through it 100 lists at a time, twice an hour, so `all` on a large catalog takes a while.
  Nothing is lost if it is interrupted: what is not yet done stays at the front.
- `mode: "none"` means nothing in the scope is live.
- `count_orders: true` also counts newly paid orders now, and `trending: true` rebuilds the trending list now even
  within its hour. These are global, not per product (orders are counted once, for everyone), and they still honor the
  24-hour settling window. If a scheduled refresh is running at that moment they are skipped with
  `{"skipped": "another refresh is running"}` rather than waiting.

Rebuilds of similar lists take turns, so a forced refresh that overlaps a scheduled batch waits for it to finish (a
few seconds) instead of racing it. The call is audited as `recommendations_refreshed` (scope, how many matched, the
mode) when it did something.

Freshness. The refresh runs twice an hour. A sale appears in lists within about a day and an hour (it counts 24
hours after payment, then the next run). A new or retitled product gets its similar list on the next run and is
pushed into the lists of the products most like it at the same time; every list is fully rechecked about monthly,
so a product that stopped being alike lingers in a neighbour's list for at most that long. A list that mentions a
product that has since been deleted or hidden simply omits it. Public responses are cacheable for 5 minutes
(`Cache-Control: public, max-age=300`); admin, cart and account responses are `private, no-store`.

What is stored. Counters about products (sales, pairs bought together, views, similar lists) and nothing about
customers: no list says who bought what. Account picks are worked out from the caller's own orders when asked and not
kept. The view beacon records one view in five (counted as five) against the product and the day, reads nothing about
the viewer, and ignores unknown and unpublished products; views only nudge trending, and a product's views count for
at most 1000 a day.

`GET /catalog/recommendations/status` returns `counted_through` (paid orders up to this time are counted),
`uncounted_orders` (waiting, capped at 1000), `trending_built_at`, `trending_stale`, `trending_listed`,
`live_products`, `live_products_with_similar`, `oldest_similar`, `products_with_sales_or_views` and `pairs`.

### Audit trail

Every catalog write by an admin (recommendation overrides included) leaves one row in the admin audit log, in the same transaction as the
write, naming the acting admin (id and email). A refused or no-op call (a 409 awaiting `confirm` on a collection rule change, a 404, a
repeat that changes nothing) leaves none. `target` is the row's `target_type` and `target_id`; `meta` holds
the extra fields shown.

| Action | Target | Meta |
|---|---|---|
| `product_created` | product | `slug` |
| `product_updated` | product | `fields` (the fields sent) |
| `product_published` | product | |
| `product_archived` | product | `removed_from_highlights`, `highlight_position` (only when the archive took it off the highlights) |
| `product_deleted` | product | |
| `product_image_added` | product | `image_id`, `url` |
| `image_renditions_rebuilt` | product | `queued` |
| `variant_added` | variant | `product_id`, `sku` |
| `variant_updated` | variant | `fields`, `reason`, `removed_from_highlights` and `highlight_position` (only when the change took the product off the highlights) |
| `variants_reordered` | product | |
| `variant_deleted` | variant | |
| `product_artwork_uploaded` | product | `placement`, `content_type`, `bytes` |
| `artwork_upload_granted` | product | `grant_id`, `content_type`, `placement` |
| `artwork_upload_finalized` | product | `asset_id`, `placement`, `created` |
| `collection_created` | collection | `slug` |
| `collection_updated` | collection | `changed` (slug, title, rule), `kind` (after the change), `slug`, `pinned_matches` (when `pin_current_matches` was used) |
| `collection_deleted` | collection | `slug` |
| `collection_product_added` | collection | `product_id` |
| `collection_product_removed` | collection | `product_id` |
| `collection_products_reordered` | collection | `count` |
| `collection_product_excluded` | collection | `product_id` |
| `collection_exclusion_removed` | collection | `product_id` |
| `collection_image_set` | collection | `slot`, `alt` |
| `collection_image_removed` | collection | `slot` (only when the slot had a picture) |
| `highlights_replaced` | none | `before`, `after` (product ids in order) |
| `recommendation_pinned` | product | `related_id` |
| `recommendation_excluded` | product | `related_id` |
| `recommendation_override_removed` | product | `related_id`, `was` (`pin` or `exclude`) |
| `recommendation_pins_reordered` | product | `count` |
| `recommendations_refreshed` | product, collection or none | `scope`, `matched`, `mode`, `tag`, `counted_orders`, `trending` |

Search records nothing in the audit log: it is a read, and the anonymous term counts are described under Search.

### Search

Full-text product search that runs in the database (PostgreSQL full text and trigrams): no search service to
run, nothing to keep in sync. It is public and role-aware like the product list: shoppers see live products in
the storefront view, admins also see the rest (`status=`).

Search and suggest use the default read limit (200 a minute per address); clients should debounce as-you-type calls.

#### Query

`q` is cleaned (Unicode normalized, control characters and extra spaces removed, cut at 100 characters). What
it understands:

- **Stemming and accents:** `tees` finds Tee, `cafe` finds Café. Case does not matter.
- **Operators:** `"blue mug"` is a phrase, `-poster` excludes, `poster or mug` widens.
  An exclusion means exactly that word: its synonyms are not excluded as well.
- **Prefix:** the last word also matches as a prefix, so `blue hoo` finds Blue Hoodie while typing.
- **Synonyms:** `tee`, `t-shirt` and `tshirt` search together, `sweatshirt` finds `crewneck`, and so on. The
  groups are in `domains/catalog/search_synonyms.py`; a test rejects a term in two groups.
- **Typos:** if nothing matches exactly, the close matches are returned with `fuzzy: true` and, when it is
  clear what was meant, `suggestion` (`hodie` gives `hoodie`). Exclusions and filters still apply.
- It never errors on odd input (`"`, `-`, `(`, quotes, SQL): it is text.

Words are matched in the title (weighted most), tags, then description. Ties go to an exact title, then a title
that starts with the query, then products that can be bought, are on sale, or are newer.

Without `q` the endpoint lists products, newest first, so filters work on their own.

#### Filters, sort, facets

| Parameter | Meaning |
|---|---|
| `tag` (up to 4) | The product has every tag given |
| `option=Size:Large` (up to 3) | A buyable variant has that option value |
| `min_price`, `max_price` | In the `currency` asked for, in its minor units, on the cheapest buyable variant. A bound includes a product exactly when the price shown for it is inside |
| `on_sale`, `available` | `true` or `false`, same meaning as the collection rules |
| `min_rating` | 1 to 5. Keeps products whose average of approved reviews is at least that, but only products with at least 3 approved reviews (`REVIEW_FILTER_MIN_COUNT`); a product with fewer reviews has no rating for this purpose |
| `sort` | `relevance` (default), `newest`, `price_asc`, `price_desc`, `rating`. Products with no buyable price sort last; `rating` puts the best average first, and products without enough reviews last |
| `facets=true` | Add `facets` counted over **everything matched**, not just the page |
| `count=false` | Do not add this call to the anonymous search count (see What is remembered) |
| `page`, `page_size`, `currency` | As on the product list |

Filters are the smart-collection rule compiler, so "tag = summer" means the same here and in a collection.

A currency with no fresh rate prices and sells nothing, like the rest of the storefront: price filters are refused
(422 `currency_unavailable`), `available=true` finds nothing, and the price facet is empty.

Facets: `tags` (top 20), `options` (per option name, top 12 values; values that differ only by case count as one),
`price_minor` (`min`, `max` of the buyable prices, in the asked currency), `on_sale` and `available` counts, and
`total`.

Errors: 422 `invalid_search_filter` (too many filters, `option` not `Name:Value`, blank tag, `min_price` above
`max_price`), 403 `admin_required` for `status` from a non-admin.

#### What is remembered

Each first-page public search adds one to a count for **(day, term)**, and to one more count when it did not give
the shopper what they asked for (see How a search is judged). That is all that is stored: no account, address, device, session, filters, results or time of day, so a row cannot
be traced to a person or joined into one person's history. Admin searches, further pages, suggestions and empty
queries are not counted. The term is words only (operators and punctuation dropped, lower case, at most 8 words and
64 characters). A query that looks like personal data (contains `@`, a link, or a run of five or more digits) or a
sentence is not stored at all, and a failed count never fails the search. The daily purge deletes days older than
`SEARCH_LOG_RETENTION_DAYS` (default 90).

Because nothing identifies the searcher, every first-page call with words is one search, whatever else it carries:
the same words with another filter or sort, a refresh, or a prefetch each add one. That would make one shopper's
refinements look like several searches, and `/suggest` offers a term once it has 5 searches. A client therefore sends
`count=false` when it repeats words it has already searched, and leaves `count` out for a new search. The flag only
lowers the count, so a client cannot use it to add searches it did not make. Anyone can still call the route directly
and repeat a term; the threshold and the personal-data check are the guard for that, not the flag.

#### How a search is judged

Each counted search is judged on its words alone, as a public shopper sees them (live products). The shopper's own
refinements (a price range, a tag, an option, a colour, a category, a collection, "in stock", "on sale", a rating) are
left out, because they can empty a search whose words the catalog serves well. A search is then in one bucket:

| Bucket | Meaning |
|---|---|
| `zero_results` | The words match nothing, not even as a typo. |
| `near_misses` | Only close matches (the typo fallback) came back: `fuzzy: true`, or a word the catalog does not use. |
| `unavailable` | Products match exactly, but none has a variant that can be bought now. They are still shown to the shopper. |
| none | Something that can be bought matched. |

The extra lookups run only for counted searches, and a failure in them never fails the search.

`GET /catalog/search/insights` (admin) returns the top terms and the terms in each bucket over the last `days`
(default 30), plus a total per day. `top` and each bucket list hold `{term, searches, zero_results, near_misses,
unavailable}`. Terms searched fewer than `min_count` times (default 2) are left out of every list, so a one-off query is never
shown. The totals (`searches`, `zero_result_searches`, `near_miss_searches`, `unavailable_searches`, `distinct_terms`)
and the `daily` entries include them, but name no term. `/suggest` offers a past search only after 5 or more searches,
mostly finding results.

#### Operating it

Migration `d81a3c5e7f20` enables `pg_trgm` and `unaccent` (trusted extensions: a database owner can create them), adds
two stored generated columns on `products` (`search_vector`, `search_text`) with GIN indexes, and the
`search_terms` table. The columns follow the product by themselves: there is nothing to reindex when a product
changes. Adding them rewrites `products` once. They are not on the ORM model;
`alembic/env.py` leaves them out of autogenerate. `domains/catalog/search_index.py` holds the SQL, shared by the
migration and the Postgres test schema.

### Currency on storefront reads

Every public product read (`GET /products`, `/products/{id}`, `/products/handle/{handle}`,
`/products/handle/{handle}/storefront`, collection products) takes `?currency=USD|EUR|GBP|NGN`
(default `USD`; anything else is `422 unsupported_currency`, `field: currency`). Admin reads are
always the USD base.

- Non-USD prices are the USD price times an admin-set rate, **rounded up**, so `price_minor` and
  `compare_at_minor` are already in the asked-for currency. The cart, quote and order use the same
  conversion: the price shown here times the quantity is the line total.
- A currency without a fresh rate still returns `200`, with every variant `available: false` and
  `unavailable_reason: "currency_unavailable"` (and `price_minor: null`). Check
  `GET /meta/currencies` to offer only available currencies.
- Product-level `available` (any variant can be bought) and `price_from_minor` (the lowest
  available variant price, or `null`) let list pages show "from $X" and "sold out" without
  scanning variants.
- `unavailable_reason` is one of `not_listed`, `retired`, `out_of_stock`, `not_priced`,
  `currency_unavailable`; it is `null` when `available` is true. Same rule as cart and checkout.

### Supplier mockup changes

A product's gallery has one row per supplier mockup. A refresh updates a row in place when the
supplier changes its picture, removes a row when the supplier drops the mockup, and collapses
duplicates left by older syncs. The old R2 copy and its resized versions are deleted after the change
commits, unless another image still uses them. Once a row records its supplier source, that picture is
not downloaded again unless the source changes. An empty supplier image list is refused, and a product
the supplier deleted keeps its last gallery until it is restored.

### Resized images (`renditions`)

Every image in a product response (`images[]`, on admin and storefront reads) carries the original and
web-sized copies:

```json
{"url": "https://…/front.jpg", "alt": "Classic Ceramic Mug - Front View | Paintacles", "position": 0, "width": 2400, "height": 1600,
 "renditions": [{"width": 320, "height": 213, "url": "https://cdn…/renditions/ab12…/320.webp"},
                {"width": 640, "height": 427, "url": "…/640.webp"},
                {"width": 1024, "height": 683, "url": "…/1024.webp"},
                {"width": 1600, "height": 1067, "url": "…/1600.webp"}],
 "thumbhash": "3wcCDIJ3j8pzpqh1eXRwb/mJlw=="}
```

- Renditions are **WebP**, smallest first, never enlarged (an 800 px original gets 320, 640 and an 800 px
  copy), with orientation applied and EXIF/GPS removed. Widths are configured with `IMAGE_RENDITION_WIDTHS`.
- They are made shortly after an image is added or imported (a worker run, within seconds to a couple of
  minutes; a backstop sweep runs every 10 minutes). On customer-facing storefront reads, `url` points to the primary (largest) WebP rendition hosted on R2 once ready; until then `renditions` is `[]` and `width`/`height`
  are `null`: use `url`. An image that cannot be resized (not PNG/JPEG/WebP, too large, host not allowed) simply
  stays that way; `url` always works.
- Build `srcset` from them and pick `sizes` for your layout:
  `srcset = renditions.map(r => `${r.url} ${r.width}w`).join(", ")`, and use `width`/`height` (or the
  rendition's) as the intrinsic size so the page does not jump while loading.
- Rendition URLs are content-addressed and served with `Cache-Control: public, max-age=31536000, immutable`.
  A changed source gets new URLs, so never cache the product JSON for as long.
- The source host must be on `IMAGE_HOST_ALLOWLIST` (or be the R2 public host). **Add Printify's mockup
  host there**, or imported mockups stay unresized.

### Placeholder (`thumbhash`)

Every product image and every collection `banner`/`card` also carries `thumbhash`: a [ThumbHash](https://evanw.github.io/thumbhash/),
a blurred preview of the picture packed into about 25 bytes and sent as base64 text. Show it while the real image loads.

- It is made from the smallest rendition in the same worker run as the renditions, so a new picture reads
  `null` until that run finishes. It may stay `null` if the preview could not be made (the picture itself is
  fine: use `url`). Never treat `null` as an error; show a flat colour block instead.
- Decode it in the browser with the [`thumbhash`](https://www.npmjs.com/package/thumbhash) package:
  `thumbHashToDataURL(Uint8Array.from(atob(image.thumbhash), c => c.charCodeAt(0)))` returns a small PNG
  data URL. Use it as the `src` (or CSS background) of the placeholder, scale it up to the image's box, and
  fade it out once the real `<img>` has loaded.
- The hash includes the picture's shape, so the placeholder matches the final aspect ratio even before
  `width`/`height` are known. It describes the picture and never changes until the picture is replaced,
  which clears it and starts the resizing over.
- Pictures added before this field existed are filled in over the next sweeps after the release; until then
  they read `null`.
