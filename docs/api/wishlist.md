# Wishlist API

## Overview

The wishlist keeps the variants a signed-in customer wants to buy later. The storefront uses it for a
heart button next to add to cart, a wishlist page that also shows saved items that cannot be bought
right now, and a move-to-cart step that makes the customer confirm the exact size and price first.
Saving is by variant, never by product: the size and colour picked is what is kept.

## Base URL

```
/api/v1/wishlist
```

## Authentication

Every route needs a customer Bearer token (`Authorization: Bearer <access_token>`). A missing or
expired token is `401`. A visitor who is not signed in keeps their picks in the browser and sends
them to `POST /merge` after signing in. Another customer's saved item always reads as not found.

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer <token>` |
| `Content-Type` | Yes (POST) | `application/json` |

## Routes

### GET /

Lists the customer's saved variants grouped by product, newest first, including variants that cannot be bought right now, so the customer can still see what they saved.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | Prices are shown in it. Unsupported: `422 unsupported_currency` |
| `page` | integer | No | Min 1; Default `1` | 1-indexed |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Counts saved variants, not groups, so a product's variants can be split across two pages |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "handle": "sunset-over-hills-a1b2c3",
      "title": "Sunset over hills",
      "image_url": "https://example.com/path",
      "variants": [
        {
          "variant_id": "550e8400-e29b-41d4-a716-446655440000",
          "title": "Sunset over hills",
          "options": {
            "key": null
          },
          "availability": "available",
          "unavailable_reason": null,
          "price_minor": 2500,
          "currency": "USD",
          "image_url": "https://example.com/path",
          "saved_at": "2026-10-20T12:00:00Z"
        }
      ]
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
| `items[].handle` | string | Product URL handle; use it to link to the product page. |
| `items[].title` | string | Product title. |
| `items[].image_url` | string \| null | Primary product image, or null when the product has none. |
| `items[].variants` | array of object | The wishlisted variants of this product. |
| `items[].variants[].variant_id` | UUID string | Any variant of a live product, including one that is out of stock. Other fields are rejected. |
| `items[].variants[].title` | string | Variant title. |
| `items[].variants[].options` | object (map of string) | Option name to value, e.g. `{"Size": "18x24"}`. |
| `items[].variants[].availability` | enum string | `available`: can be bought now. `unavailable`: temporarily cannot be bought (out of stock, not priced); it can come back. `removed`: gone for good or hidden (retired, product no longer live); offer only a remove button. |
| `items[].variants[].unavailable_reason` | string \| null | Why it cannot be bought now (the catalog's reason), null when available. |
| `items[].variants[].price_minor` | integer \| null | In `currency`. Null when that currency has no usable rate. |
| `items[].variants[].currency` | string | Prices are shown in it. Unsupported: `422 unsupported_currency` |
| `items[].variants[].image_url` | string \| null | Variant image, or null to fall back to the product image. |
| `items[].variants[].saved_at` | string | UTC timestamp. |
| `total` | integer | Saved variants in all, not groups. |
| `page` | integer | 1-indexed |
| `page_size` | integer | Counts saved variants, not groups, so a product's variants can be split across two pages |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /items

Saves one variant; saving the same variant again is a success so a double tap is harmless.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Any variant of a live product, including one that is out of stock. Other fields are rejected. |

**Example**

```json
{
  "variant_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

**Response**

`201` `application/json` when the variant is newly saved, `200` with the same body (`added: false`) when it was already on the wishlist.

```json
{
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "added": true
}
```

| Field | Type | Notes |
|---|---|---|
| `variant_id` | UUID string | The variant that was saved. |
| `added` | boolean | True when newly saved (`201`), false when it was already on the wishlist (`200`). |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created: the variant is newly saved |
| `200` | The variant was already on the wishlist |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No variant with this id exists |
| `409` | The wishlist is at its cap (`meta.limit`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_not_found` | 404 | `variant_id` | - | No variant with this id exists. |
| `wishlist_full` | 409 | null | `limit` | The wishlist is at its cap (`meta.limit`). Removing an item makes room. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

`added` is false when it was already saved.

### POST /merge

Saves up to 20 variants a visitor picked before signing in; each id gets its own result and one bad id never fails the others.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_ids` | array of UUID string | Yes | Min 1 items; Max 20 items | 1 to 20 ids; duplicates are collapsed |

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
{
  "items": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "added"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | One result per submitted line, in the order sent. |
| `items[].variant_id` | UUID string | Any variant of a live product, including one that is out of stock. Other fields are rejected. |
| `items[].status` | enum string | `added` (saved), `exists` (already on the wishlist), `not_found` (variant unknown or retired), `full` (the wishlist is at its limit). |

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

`status` is `added`, `exists`, `not_found` or `full`.

### DELETE /items/{variant_id}

Removes a saved variant; removing one that is not saved is also a success.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Any variant of a live product, including one that is out of stock. Other fields are rejected. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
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

### GET /items/{variant_id}/cart-preview

Returns the live size, options and price of a saved variant with the token that proves the customer saw them; the storefront shows this as the confirmation step before the item goes to the cart.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Any variant of a live product, including one that is out of stock. Other fields are rejected. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "title": "Sunset over hills",
  "options": {
    "key": "string"
  },
  "price_minor": 2500,
  "currency": "USD",
  "availability": "available",
  "unavailable_reason": null,
  "image_url": "https://example.com/path",
  "spec_token": "eyJhbGciOiJIUzI1NiJ9..."
}
```

| Field | Type | Notes |
|---|---|---|
| `variant_id` | UUID string | Any variant of a live product, including one that is out of stock. Other fields are rejected. |
| `product_title` | string | Product title. |
| `title` | string | Variant title. |
| `options` | object (map of string) | Option name to value, e.g. `{"Size": "18x24"}`. |
| `price_minor` | integer \| null | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `availability` | enum string | `available`, `unavailable` (cannot be bought now) or `removed` (the variant no longer exists). |
| `unavailable_reason` | string \| null | The catalog reason (`out_of_stock`, `not_priced`, `retired`, `not_listed`, `not_active`). Null when available. |
| `image_url` | string \| null | Variant or product image, or null. |
| `spec_token` | string \| null | Present only when `availability` is `available` and the price is known. Valid for 30 minutes (`WISHLIST_SPEC_TOKEN_MINUTES`), for this customer and this variant only. Show `options` and `price_minor` to the customer before sending it back. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | That item is not on your wishlist |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `wishlist_item_not_found` | 404 | null | `variant_id` | That item is not on your wishlist. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

**Request**: optional query `currency` as above.

### POST /items/{variant_id}/move-to-cart

Moves a saved variant to the customer's active cart exactly once, and only with a token from the preview, so a size chosen by mistake is not bought without being seen.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Any variant of a live product, including one that is out of stock. Other fields are rejected. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `spec_token` | string | Yes | Min length 10; Max length 2048 | From `cart-preview` |
| `quantity` | integer | No | Min 1.0; Max 10.0; Default `1` | Number of units. |

**Example**

```json
{
  "spec_token": "eyJhbGciOiJIUzI1NiJ9...",
  "quantity": 1
}
```

**Response**

`200` `application/json`

```json
{
  "cart_id": "550e8400-e29b-41d4-a716-446655440000",
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "quantity": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `cart_id` | UUID string | Identifier of the cart. |
| `variant_id` | UUID string | Any variant of a live product, including one that is out of stock. Other fields are rejected. |
| `quantity` | integer | Number of units. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | That item is not on your wishlist |
| `409` | What the customer confirmed is no longer what is for sale (price or options moved); The variant cannot be bought right now; The requested currency has no fresh exchange rate, so prices cannot be shown in it |
| `422` | Please confirm the item again; The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `wishlist_item_not_found` | 404 | null | `variant_id` | That item is not on your wishlist. |
| `currency_unavailable` | 409 | null | - | The requested currency has no fresh exchange rate, so prices cannot be shown in it. |
| `variant_unavailable` | 409 | null | - | The variant cannot be bought right now. `meta.variant_id` and `meta.reason` say which and why. Remove or replace the line; the cart stays active. |
| `wishlist_spec_changed` | 409 | null | `preview` | What the customer confirmed is no longer what is for sale (price or options moved). `meta.preview` has the same shape as the preview response, with a fresh `spec_token`: show it and ask again. |
| `spec_token_invalid` | 422 | `spec_token` | - | Please confirm the item again. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Optional query `currency`; use the same one as the preview.

The saved item is removed in the same step. If the variant is already in the cart its quantity goes up. A second request for the same item finds nothing and is `404`.

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired` | 401 | Access token expired. Refresh and retry once |
| `token_invalid` | 401 | Token malformed or wrong type |
| `rate_limited` | 429 | Too many requests. Respect `Retry-After` |
| `validation_error` | 422 | A field failed validation |

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `variant_not_found` | 404 | No variant with this id exists. | `POST /items` |
| `wishlist_item_not_found` | 404 | That item is not on your wishlist. | `GET /items/{variant_id}/cart-preview`; `POST /items/{variant_id}/move-to-cart` |
| `currency_unavailable` | 409 | The requested currency has no fresh exchange rate, so prices cannot be shown in it. | `POST /items/{variant_id}/move-to-cart` |
| `variant_unavailable` | 409 | The variant cannot be bought right now. `meta.variant_id` and `meta.reason` say which and why. Remove or replace the line; the cart stays active. | `POST /items/{variant_id}/move-to-cart` |
| `wishlist_full` | 409 | The wishlist is at its cap (`meta.limit`). Removing an item makes room. | `POST /items` |
| `wishlist_spec_changed` | 409 | What the customer confirmed is no longer what is for sale (price or options moved). `meta.preview` has the same shape as the preview response, with a fresh `spec_token`: show it and ask again. | `POST /items/{variant_id}/move-to-cart` |
| `spec_token_invalid` | 422 | Please confirm the item again. | `POST /items/{variant_id}/move-to-cart` |
| `unsupported_currency` | 422 | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). | `GET /`; `GET /items/{variant_id}/cart-preview`; `POST /items/{variant_id}/move-to-cart` |

## Changelog

### 2026-10-23 NON-BREAKING

**Changed**
- `POST /items` now declares the `200` it already returned when the variant was already on the wishlist (`201` when newly saved). The body is the same as before.

**Frontend Migration**
- Regenerate the client. Treat both `200` and `201` as success and read `added` to tell them apart.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22 NON-BREAKING

**Added**
- The whole domain: `GET /wishlist`, `POST /wishlist/items`, `POST /wishlist/merge`, `DELETE /wishlist/items/{variant_id}`, `GET /wishlist/items/{variant_id}/cart-preview`, `POST /wishlist/items/{variant_id}/move-to-cart`.
- The data export in account.md gains a `wishlist` list.

**Frontend Migration**
- Add a save button beside add to cart that calls `POST /items` with the selected variant.
- Add a wishlist page at `/account/wishlist`; move-to-cart must go through the preview and send its `spec_token`.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Weekly email

On Saturdays, customers whose saved items came back in stock get one email, "Back in stock", listing up
to 6 of them with small pictures and a "See all N items" link to `/account/wishlist` when there are
more. Each item links to `/account/wishlist?variant={variant_id}`. The email's unsubscribe link, and
`PATCH /customers/me/email-preferences` with `wishlist_alerts`, switch off this email only. See
notify.md. The storefront must serve `/account/wishlist`.
