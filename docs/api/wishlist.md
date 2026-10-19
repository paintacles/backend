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

**Request**

| Query | Type | Default | Notes |
|-------|------|---------|-------|
| `currency` | string | the customer's preferred currency | Prices are shown in it. Unsupported: `422 unsupported_currency` |
| `page` | integer | 1 | 1-indexed |
| `page_size` | integer | 20 (max 100) | Counts saved variants, not groups, so a product's variants can be split across two pages |

**Response**

```json
{
  "items": [
    {
      "product_id": "uuid",
      "handle": "sunset-tee-ab12cd",
      "title": "Sunset Tee",
      "image_url": "https://cdn.example.com/a.jpg",
      "variants": [
        {
          "variant_id": "uuid",
          "title": "M / Navy",
          "options": {"Size": "M", "Colour": "Navy"},
          "availability": "unavailable",
          "unavailable_reason": "out_of_stock",
          "price_minor": 2900,
          "currency": "USD",
          "image_url": "https://cdn.example.com/a-navy.jpg",
          "saved_at": "2026-10-20T10:30:00+00:00"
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
|-------|------|-------|
| `availability` | enum string | `available`: can be bought now. `unavailable`: temporarily cannot be bought (out of stock, not priced); it can come back. `removed`: gone for good or hidden (retired, product no longer live); offer only a remove button. |
| `unavailable_reason` | string \| null | The catalog reason (`out_of_stock`, `not_priced`, `retired`, `not_listed`, `not_active`). Null when available. |
| `price_minor` | integer \| null | In `currency`. Null when that currency has no usable rate. |
| `total` | integer | Saved variants in all, not groups. |

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | Always, an empty wishlist is `items: []` |
| `401 Unauthorized` | Not signed in |
| `422 Unprocessable Entity` | Bad `page`, `page_size` or `currency` |

**Error Codes**: `unsupported_currency` (422, `field: currency`), `validation_error` (422).

### POST /items

Saves one variant; saving the same variant again is a success so a double tap is harmless.

**Request**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `variant_id` | UUID string | Yes | Any variant of a live product, including one that is out of stock. Other fields are rejected. |

```json
{"variant_id": "550e8400-e29b-41d4-a716-446655440000"}
```

**Response**

```json
{"variant_id": "550e8400-e29b-41d4-a716-446655440000", "added": true}
```

`added` is false when it was already saved.

**Status Codes**

| Code | When |
|------|------|
| `201 Created` | Newly saved |
| `200 OK` | Already saved |
| `404 Not Found` | The variant does not exist, is retired, or its product is not live |
| `409 Conflict` | The wishlist is full |
| `422 Unprocessable Entity` | Malformed body |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|------|------|---------|--------|------|
| `variant_not_found` | 404 | `variant_id` | none | Unknown, retired, or not live |
| `wishlist_full` | 409 | null | `limit` | At the cap (100 by default). Removing one makes room |

### POST /merge

Saves up to 20 variants a visitor picked before signing in; each id gets its own result and one bad id never fails the others.

**Request**

| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `variant_ids` | array of UUID | Yes | 1 to 20 ids; duplicates are collapsed |

**Response**

```json
{"items": [{"variant_id": "uuid", "status": "added"}, {"variant_id": "uuid", "status": "not_found"}]}
```

`status` is `added`, `exists`, `not_found` or `full`.

**Status Codes**: `200 OK`, `401`, `422` (more than 20 ids, or none).

**Error Codes**: `validation_error` (422).

### DELETE /items/{variant_id}

Removes a saved variant; removing one that is not saved is also a success.

**Status Codes**

| Code | When |
|------|------|
| `204 No Content` | Removed, or was not there |
| `401 Unauthorized` | Not signed in |
| `422 Unprocessable Entity` | `variant_id` is not a UUID |

**Error Codes**: `validation_error` (422).

### GET /items/{variant_id}/cart-preview

Returns the live size, options and price of a saved variant with the token that proves the customer saw them; the storefront shows this as the confirmation step before the item goes to the cart.

**Request**: optional query `currency` as above.

**Response**

```json
{
  "variant_id": "uuid",
  "product_title": "Sunset Tee",
  "title": "M / Navy",
  "options": {"Size": "M", "Colour": "Navy"},
  "price_minor": 2900,
  "currency": "USD",
  "availability": "available",
  "unavailable_reason": null,
  "image_url": "https://cdn.example.com/a-navy.jpg",
  "spec_token": "eyJ...signature"
}
```

| Field | Type | Notes |
|-------|------|-------|
| `spec_token` | string \| null | Present only when `availability` is `available` and the price is known. Valid for 30 minutes (`WISHLIST_SPEC_TOKEN_MINUTES`), for this customer and this variant only. Show `options` and `price_minor` to the customer before sending it back. |

**Status Codes**: `200 OK`, `401`, `404 wishlist_item_not_found` (not saved, or someone else's), `422 unsupported_currency`.

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|------|------|---------|--------|------|
| `wishlist_item_not_found` | 404 | null | `variant_id` | Not on this customer's wishlist |
| `unsupported_currency` | 422 | `currency` | none | Unknown currency |

### POST /items/{variant_id}/move-to-cart

Moves a saved variant to the customer's active cart exactly once, and only with a token from the preview, so a size chosen by mistake is not bought without being seen.

**Request**

| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `spec_token` | string | Yes | From `cart-preview` |
| `quantity` | integer | No | 1 to 10, default 1 |

Optional query `currency`; use the same one as the preview.

```json
{"spec_token": "eyJ...signature", "quantity": 2}
```

**Response**

```json
{"cart_id": "uuid", "variant_id": "uuid", "quantity": 2}
```

The saved item is removed in the same step. If the variant is already in the cart its quantity goes up. A second request for the same item finds nothing and is `404`.

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | Moved |
| `401 Unauthorized` | Not signed in |
| `404 Not Found` | Not saved (including a repeat of a move that already worked) |
| `409 Conflict` | The options or price changed since the preview, or the variant cannot be bought now |
| `422 Unprocessable Entity` | Token missing, forged, expired, or from another variant; unsupported currency |

**Error Codes**

| Code | HTTP | `field` | `meta` | When |
|------|------|---------|--------|------|
| `wishlist_item_not_found` | 404 | null | `variant_id` | Not saved |
| `spec_token_invalid` | 422 | `spec_token` | none | Forged, expired, or issued for something else. Fetch the preview again |
| `wishlist_spec_changed` | 409 | null | `preview` (same shape as the preview response, with a fresh `spec_token`) | What the customer confirmed is no longer true. Show `meta.preview` and ask again |
| `variant_unavailable` | 409 | null | `variant_id`, `reason` | Cannot be bought now |
| `currency_unavailable` | 409 | null | `variant_id`, `reason` | The chosen currency has no usable rate |

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired` | 401 | Access token expired. Refresh and retry once |
| `token_invalid` | 401 | Token malformed or wrong type |
| `rate_limited` | 429 | Too many requests. Respect `Retry-After` |
| `validation_error` | 422 | A field failed validation |

## Weekly email

On Saturdays, customers whose saved items came back in stock get one email, "Back in stock", listing up
to 6 of them with small pictures and a "See all N items" link to `/account/wishlist` when there are
more. Each item links to `/account/wishlist?variant={variant_id}`. The email's unsubscribe link, and
`PATCH /customers/me/email-preferences` with `wishlist_alerts`, switch off this email only. See
notify.md. The storefront must serve `/account/wishlist`.

## Changelog

### 2026-10-22 NON-BREAKING

**Added**
- The whole domain: `GET /wishlist`, `POST /wishlist/items`, `POST /wishlist/merge`, `DELETE /wishlist/items/{variant_id}`, `GET /wishlist/items/{variant_id}/cart-preview`, `POST /wishlist/items/{variant_id}/move-to-cart`.
- The data export in account.md gains a `wishlist` list.

**Frontend Migration**
- Add a save button beside add to cart that calls `POST /items` with the selected variant.
- Add a wishlist page at `/account/wishlist`; move-to-cart must go through the preview and send its `spec_token`.
