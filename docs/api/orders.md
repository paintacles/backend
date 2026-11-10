# Orders API

## Overview

The Orders domain covers the path from cart to order: carts (browser preview and server carts), discount codes, a price quote, idempotent checkout, order tracking and cancel. Flow: cart, quote, checkout, pay, short production hold, print, ship. Totals are always computed by the server in minor units; the client never sends a total as an input, only the total the customer confirmed as a guard.

## Base URL

```
/api/v1/orders
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

16 route(s) need a customer access token (`Authorization: Bearer <access_token>` from `POST /api/v1/customers/login` or `/register`). 1 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `Idempotency-Key` | Conditional | Required on `POST /checkout`: a unique key per checkout attempt (a UUID is fine). A missing key is `400 idempotency_key_required`; replaying the same key returns the order it created, before any price check. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /carts

The active cart, created when there is none (never a second one).

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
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

**Notes**

Returns the active cart, creating one only if there is none (never a second). A cart the abandoned-cart sweep marked abandoned comes back with its items instead of an empty one.

### POST /cart-preview

Price and check a cart kept in the browser, no sign-in needed.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `items` | array of object | Yes | Min 1 items; Max 50 items | The browser-held cart: `{variant_id, quantity}` lines (1 to 50). |
| `items[].variant_id` | UUID string | Yes | - | Identifier of the variant. |
| `items[].quantity` | integer | Yes | Min 1.0; Max 99.0 | Number of units. |
| `currency` | string | No | Min length 3; Max length 3; Pattern `^[A-Za-z]{3}$`; Default `"USD"` | ISO 4217 currency code. |

**Example**

```json
{
  "items": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1
    }
  ],
  "currency": "USD"
}
```

**Response**

`200` `application/json`

```json
{
  "currency": "USD",
  "items": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500
}
```

| Field | Type | Notes |
|---|---|---|
| `currency` | string | ISO 4217 currency code. |
| `items` | array of object | Each line priced and checked. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].sku` | string \| null | Stock keeping unit of the variant. |
| `items[].title` | string \| null | Product and variant title; null if unknown. |
| `items[].unit_minor` | integer \| null | Price of one unit in minor currency units. |
| `items[].line_total_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when not available. |
| `has_unavailable` | boolean | True when any line cannot be bought now. |
| `subtotal_minor` | integer | Sum of available lines, without shipping. |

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
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

There is no guest checkout and no server cart without an account. While signed out, keep the cart in the browser as `{variant_id, quantity}` lines and show it with this route, which prices and checks lines exactly like the real cart (same currency conversion, same availability rule). Shipping is not included.

### POST /carts/merge

Right after sign-in or sign-up: fold the cart the browser kept into the account's cart.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `items` | array of object | Yes | Min 1 items; Max 50 items | The browser-held cart to fold into the account cart (1 to 50 lines). |
| `items[].variant_id` | UUID string | Yes | - | Identifier of the variant. |
| `items[].quantity` | integer | Yes | Min 1.0; Max 99.0 | Number of units. |

**Example**

```json
{
  "items": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1
    }
  ]
}
```

**Response**

`200` `application/json`

```json
{
  "cart": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "customer_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "active",
    "currency": "USD",
    "items": [
      {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "variant_id": "550e8400-e29b-41d4-a716-446655440000",
        "quantity": 1,
        "created_at": "2026-10-20T12:00:00Z",
        "sku": "POSTER-18X24",
        "title": "Sunset over hills, 18x24",
        "unit_minor": 2500,
        "line_total_minor": 2500,
        "available": true,
        "unavailable_reason": null
      }
    ],
    "has_unavailable": false,
    "subtotal_minor": 2500,
    "promotion": null,
    "discount_minor": 0,
    "changes": [],
    "gift": {
      "is_gift": true,
      "message": "Happy birthday, Tolu!",
      "recipient_name": "Tolu",
      "recipient_email": "tolu@example.com"
    },
    "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
    "created_at": "2026-10-20T12:00:00Z",
    "updated_at": "2026-10-20T12:00:00Z"
  },
  "skipped": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "reason": "out_of_stock"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `cart` | object | The account cart after the merge. |
| `cart.id` | UUID string | Stable identifier. |
| `cart.customer_id` | UUID string | Identifier of the customer. |
| `cart.status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `cart.currency` | string | The currency every amount in this response is in. |
| `cart.items` | array of object | The cart lines. |
| `cart.items[].id` | UUID string | Stable identifier. |
| `cart.items[].variant_id` | UUID string | Identifier of the variant. |
| `cart.items[].quantity` | integer | Number of units. |
| `cart.items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `cart.items[].sku` | string \| null | SKU of the variant. |
| `cart.items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `cart.items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `cart.items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `cart.items[].available` | boolean | False when the line cannot be bought now. |
| `cart.items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `cart.has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `cart.subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `cart.promotion` | object \| null | The discount code on the cart, or null. |
| `cart.promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `cart.promotion.title` | string | Name to show the customer. |
| `cart.promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `cart.promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `cart.promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `cart.promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `cart.promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `cart.promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `cart.discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `cart.changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `cart.changes[].item_id` | UUID string | Identifier of the item. |
| `cart.changes[].variant_id` | UUID string | Identifier of the variant. |
| `cart.changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `cart.changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `cart.changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `cart.gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `cart.gift.is_gift` | boolean | Whether the order is a gift. |
| `cart.gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `cart.gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `cart.gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `cart.gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `cart.created_at` | ISO 8601 UTC string | UTC timestamp. |
| `cart.updated_at` | ISO 8601 UTC string | UTC timestamp. |
| `skipped` | array of object | Lines that could not be added, each with a `reason`. Tell the customer; do not retry them. |
| `skipped[].variant_id` | UUID string | Identifier of the variant. |
| `skipped[].reason` | string | Why the line was left out, e.g. `retired` or `out_of_stock`. |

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

**Notes**

Call right after sign-in or sign-up with the stored browser cart, then clear it from the browser and show the returned `cart`. Merging is safe to repeat: a variant already in the cart keeps the larger quantity, never the sum.

### GET /carts/active

Returns the customer's active cart, priced in the chosen currency, or `404` when there is none.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /carts/{cart_id}

Returns one of the customer's carts, priced in the chosen currency and judged by the same rules checkout applies.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /carts/{cart_id}/items

Adds a variant to the cart, or raises its quantity if it is already there (capped at 99).

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | - | Identifier of the variant. |
| `quantity` | integer | Yes | Min 1.0; Max 99.0 | Number of units. |

**Example**

```json
{
  "variant_id": "550e8400-e29b-41d4-a716-446655440000",
  "quantity": 1
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `409` | The cart was already checked out; start or fetch the active cart; The variant cannot be bought right now; The requested currency has no fresh exchange rate, so prices cannot be shown in it |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `currency_unavailable` | 409 | null | - | The requested currency has no fresh exchange rate, so prices cannot be shown in it. |
| `variant_unavailable` | 409 | null | - | The variant cannot be bought right now. `meta.variant_id` and `meta.reason` say which and why. Remove or replace the line; the cart stays active. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PATCH /carts/{cart_id}/items/{item_id}

Sets a cart line's quantity; raising it re-checks availability.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |
| `item_id` | UUID string | Yes | - | Identifier of the item. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quantity` | integer | Yes | Min 1.0; Max 99.0 | Number of units. |

**Example**

```json
{
  "quantity": 1
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart; The cart has no line with this id |
| `409` | The cart was already checked out; start or fetch the active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_item_not_found` | 404 | null | - | The cart has no line with this id. |
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /carts/{cart_id}/items/{item_id}

Remove a line; returns the cart as it now stands.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |
| `item_id` | UUID string | Yes | - | Identifier of the item. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart; The cart has no line with this id |
| `409` | The cart was already checked out; start or fetch the active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_item_not_found` | 404 | null | - | The cart has no line with this id. |
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /carts/{cart_id}/acknowledge

The customer has seen the cart as it is now (its `changes`): remember these prices and availability so the same change is not reported again.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `409` | The cart was already checked out; start or fetch the active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Reading a cart never clears `changes`. Show them, then call this when the customer dismisses the notice or goes on to checkout; it stores the current prices and availability as the new baseline. This is information, not a price lock: checkout always charges the live price.

### PUT /carts/{cart_id}/promotion

Apply a discount code to the cart.

**Access:** Customer Bearer token  
**Rate limit:** `20/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `code` | string | Yes | Min length 1; Max length 40 | The discount code the customer typed (case-insensitive). |

**Example**

```json
{
  "code": "SPRING10"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `409` | The cart was already checked out; start or fetch the active cart; A valid code that this cart cannot use |
| `422` | The code does not work for this customer; The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `promotion_not_applicable` | 409 | null | `min_subtotal_minor`, `reason` | A valid code that this cart cannot use. `meta.reason` is `no_eligible_items` or `min_subtotal` (with `meta.min_subtotal_minor`). |
| `code_invalid` | 422 | `code` | - | The code does not work for this customer. It is deliberately the same answer for every reason, so codes cannot be probed. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### DELETE /carts/{cart_id}/promotion

Take the discount code off the cart (a no-op when there is none).

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "active",
  "currency": "USD",
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "quantity": 1,
      "created_at": "2026-10-20T12:00:00Z",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "available": true,
      "unavailable_reason": null
    }
  ],
  "has_unavailable": false,
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "changes": [],
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com"
  },
  "gift_notice": "Everything in this cart is sent together as one gift, to one address.",
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `customer_id` | UUID string | Identifier of the customer. |
| `status` | string | `active`, `converted` (checked out) or `abandoned` (untouched for `CART_ABANDON_DAYS`; it comes back with its items when the customer returns). |
| `currency` | string | The currency every amount in this response is in. |
| `items` | array of object | The cart lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string | Identifier of the variant. |
| `items[].quantity` | integer | Number of units. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].sku` | string \| null | SKU of the variant. |
| `items[].title` | string \| null | Product and variant title; null if the variant is gone. |
| `items[].unit_minor` | integer \| null | Price of one unit in the cart's currency. |
| `items[].line_total_minor` | integer \| null | `quantity * unit_minor`. |
| `items[].available` | boolean | False when the line cannot be bought now. |
| `items[].unavailable_reason` | string \| null | Why, when `available` is false (for example `out_of_stock` or `retired`). |
| `has_unavailable` | boolean | True when any line cannot be bought now; checkout would refuse with `variant_unavailable`. |
| `subtotal_minor` | integer | Sum of available lines before the discount, in the cart's currency. |
| `promotion` | object \| null | The discount code on the cart, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the code takes off `subtotal_minor`. |
| `changes` | array of object | Lines that differ from what the customer last saw; empty once acknowledged. |
| `changes[].item_id` | UUID string | Identifier of the item. |
| `changes[].variant_id` | UUID string | Identifier of the variant. |
| `changes[].kind` | enum string | `price_up` or `price_down` (the unit price is not the one last seen), `unavailable` (could be bought, cannot now), `back_available` (could not be bought, can now). |
| `changes[].was_minor` | integer \| null | Amount in minor currency units (cents). |
| `changes[].now_minor` | integer \| null | Amount in minor currency units (cents). |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email as typed (lowercased), or null. Only the cart's owner reads it; it is dropped from the cart at checkout. |
| `gift_notice` | string \| null | A sentence to show in the cart when `gift.is_gift` is true (the message is one per order, so the whole cart is the gift). Null otherwise. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart |
| `409` | The cart was already checked out; start or fetch the active cart |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_converted` | 409 | null | - | The cart was already checked out; start or fetch the active cart. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### PUT /carts/{cart_id}/gift

Make the order a gift, or not, and set what the card should say. The whole gift is replaced each time: send everything you want kept. Gifting never changes a price, a quote or a total.

**Access:** Customer Bearer token  
**Rate limit:** `20/minute` (per customer, across all gift edits)

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | Identifier of the cart. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string \| null | No | - | ISO 4217 currency code, for the cart in the response. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `is_gift` | boolean | Yes | - | False clears every other field; sending a message, name or email with `is_gift: false` is a `422`. |
| `message` | string \| null | No | Max length 200, counted after cleaning | The card message. Control, zero-width and direction-override characters are removed, line breaks are kept (at most one blank line in a row), and blank means none. |
| `recipient_name` | string \| null | No | Max length 80 | Who it is for. Cleaned the same way, on one line. |
| `recipient_email` | string \| null | No | Max length 320; must look like an email | Optional. Lowercased. Without it there is simply no recipient email; checkout never requires one. |

**Example**

```json
{
  "is_gift": true,
  "message": "Happy birthday, Tolu!",
  "recipient_name": "Tolu",
  "recipient_email": "tolu@example.com"
}
```

**Response**

`200` `application/json`

The cart, exactly as `GET /carts/{cart_id}` returns it, with `gift` set. See that route for every field.

| Field | Type | Notes |
|---|---|---|
| `gift` | object | The saved gift details. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The message as saved (after cleaning). Show this, not what was typed. |
| `gift.recipient_name` | string \| null | As saved. |
| `gift.recipient_email` | string \| null | As saved, lowercased. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Saved |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller |
| `409` | The cart was already checked out |
| `422` | A field failed validation, or gift details were sent with `is_gift: false` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller. |
| `cart_converted` | 409 | null | - | The cart was already checked out; the gift on its order cannot be edited here. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /quote

The price of this cart for this destination, before an order exists.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | The cart to price. |
| `address_id` | UUID string \| null | No | - | A saved address to ship to. Send this or `destination`. |
| `destination` | object \| null | No | - | Just enough to price shipping before an address exists. Send this or `address_id`. |
| `destination.country` | string | Yes | Min length 2; Max length 3 | ISO 3166-1 alpha-2 country the order ships to. |
| `destination.province` | string \| null | No | Max length 120 | State or province code where the country needs one. |
| `destination.postal_code` | string | No | Max length 20; Default `""` | Postal code, if known. |
| `currency` | string \| null | No | Min length 3; Max length 3; Pattern `^[A-Za-z]{3}$` | Defaults to the customer's preferred currency. |

**Example**

```json
{
  "cart_id": "550e8400-e29b-41d4-a716-446655440000",
  "destination": {
    "country": "US",
    "province": "CA",
    "postal_code": "94103"
  },
  "currency": "USD"
}
```

**Response**

`200` `application/json`

```json
{
  "currency": "USD",
  "lines": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "quantity": 1,
      "unit_minor": 2500,
      "line_total_minor": 2500,
      "discount_minor": 0
    }
  ],
  "subtotal_minor": 2500,
  "promotion": null,
  "discount_minor": 0,
  "shipping_minor": 500,
  "shipping_label": "Standard shipping to US",
  "tax_minor": 0,
  "total_minor": 3000,
  "production_days": 5,
  "hold_minutes": 60,
  "fx": null,
  "unavailable": []
}
```

| Field | Type | Notes |
|---|---|---|
| `currency` | string | ISO 4217 currency code. |
| `lines` | array of object | The priced cart lines. |
| `lines[].variant_id` | UUID string | Identifier of the variant. |
| `lines[].sku` | string | Stock keeping unit of the variant. |
| `lines[].title` | string | Product and variant title. |
| `lines[].quantity` | integer | Number of units. |
| `lines[].unit_minor` | integer | Price of one unit in minor currency units. |
| `lines[].line_total_minor` | integer | Amount in minor currency units (cents). |
| `lines[].discount_minor` | integer | Share of the discount on this line. |
| `subtotal_minor` | integer | Sum of the lines before discount and shipping. |
| `promotion` | object \| null | The discount code applied, or null. |
| `promotion.code` | string \| null | The code that was applied; null for automatic offers. |
| `promotion.title` | string | Name to show the customer. |
| `promotion.applied` | boolean | False when the offer is on the cart but currently takes nothing off. |
| `promotion.discount_minor` | integer | Amount in minor currency units (cents). |
| `promotion.discount_limited` | boolean | True when the cost floor held the discount back. Show `notice`; the floor itself is never revealed. |
| `promotion.notice` | string \| null | Fixed wording to show when `discount_limited` is true. |
| `promotion.issue` | string \| null | Why a promotion that was applied no longer counts: code_invalid, no_eligible_items, min_subtotal. Set only when `applied` is false. |
| `promotion.min_subtotal_minor` | integer \| null | Amount in minor currency units (cents). |
| `discount_minor` | integer | What the discount takes off. |
| `shipping_minor` | integer | Printify's price for this cart and address plus the shop's markup. |
| `shipping_label` | string | Plain label for the shipping price, e.g. `Standard shipping to NG`. |
| `tax_minor` | integer | Tax included in the total. |
| `total_minor` | integer | The amount to charge. Pass it to checkout as `expected_total_minor`. |
| `production_days` | integer \| null | Printify's production time when known, else null; it does not include transit. |
| `hold_minutes` | integer | How long a paid order waits before it goes to print; the customer can cancel for a full refund meanwhile. |
| `fx` | object \| null | The rate used for non-USD currencies; null for USD. |
| `unavailable` | array of object | Lines left out of the totals, and why. |
| `unavailable[].variant_id` | UUID string | Identifier of the variant. |
| `unavailable[].reason` | string | Why the line is left out, e.g. `out_of_stock`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart; No address with this id exists for the caller |
| `422` | Printify does not ship these items to that country; The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Shipping cannot be priced right now (Printify unreachable and no recent rates) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `address_not_found` | 404 | null | - | No address with this id exists for the caller. |
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `destination_not_served` | 422 | `(varies)` | - | Printify does not ship these items to that country. Ask for another address. `field` is `destination.country` on quote and `shipping_address.country` on checkout. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `shipping_unavailable` | 503 | null | - | Shipping cannot be priced right now (Printify unreachable and no recent rates). No order was created; retry shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Call it whenever the cart, destination or currency changes. It uses the same pricing code as checkout, so the numbers match the order, and it writes nothing. Shipping is Printify's own price for this cart and address plus the shop's markup, asked live and remembered for 5 minutes so the preview and checkout agree; if Printify cannot be reached its published rates are used while they are recent, otherwise the answer is `503 shipping_unavailable`.

### POST /checkout

Turns a cart into an unpaid order at the live price, provided the customer confirmed the live total; the order is then paid through the Payments domain.

**Access:** Customer Bearer token  
**Rate limit:** `20/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `Idempotency-Key` | string | Yes | - | Required on `POST /checkout`: a unique key per checkout attempt (a UUID is fine). A missing key is `400 idempotency_key_required`; replaying the same key returns the order it created, before any price check. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `cart_id` | UUID string | Yes | - | The cart to check out. |
| `address_id` | UUID string \| null | No | - | A saved address. Send exactly one of this or `shipping_address`. |
| `shipping_address` | object \| null | No | - | A new address (same shape and rules as `POST /customers/me/addresses`). Send exactly one of this or `address_id`. |
| `shipping_address.label` | string \| null | No | Max length 60 | Optional nickname such as "Home" or "Work". |
| `shipping_address.first_name` | string | Yes | Min length 1; Max length 120 | Given name. |
| `shipping_address.last_name` | string | Yes | Min length 1; Max length 120 | Family name. |
| `shipping_address.line1` | string | Yes | Min length 1; Max length 255 | Street address, first line. |
| `shipping_address.line2` | string \| null | No | Max length 255 | Apartment, suite or similar; null when none. |
| `shipping_address.city` | string | Yes | Min length 1; Max length 120 | City or town. |
| `shipping_address.country` | string | Yes | Min length 2; Max length 3 | country first: the province and postal code rules depend on it |
| `shipping_address.province` | string \| null | No | Max length 120 | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `shipping_address.postal_code` | string | No | Max length 20; Default `""` | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `shipping_address.phone` | string \| null | No | Max length 40 | Recipient phone, a valid international number with a leading `+`; defaults to the account phone. |
| `shipping_address.is_default` | boolean | No | Default `false` | True for the address pre-selected at checkout. Only one address is the default. |
| `save_address` | boolean | No | Default `false` | Also save the inline address. Only valid with `shipping_address`. |
| `currency` | string \| null | No | Min length 3; Max length 3; Pattern `^[A-Za-z]{3}$` | Defaults to the customer's preferred currency; fixed on the order together with the rate used. |
| `expected_total_minor` | integer | Yes | Min 0.0 | The total the customer confirmed (the last quote's `total_minor`). A guard, not an input: if the server's total differs, nothing is created and the answer is `409 price_changed`. |

**Example**

```json
{
  "cart_id": "550e8400-e29b-41d4-a716-446655440000",
  "address_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "save_address": false,
  "currency": "USD",
  "expected_total_minor": 3000
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending_payment",
  "total_minor": 3000,
  "currency": "USD",
  "provider": null,
  "shipping_address": {
    "first_name": "Ada",
    "last_name": "Lovelace",
    "line1": "1 Market Street",
    "line2": null,
    "city": "San Francisco",
    "province": "CA",
    "postal_code": "94103",
    "country": "US",
    "phone": "+14155550123"
  },
  "price_breakdown": {
    "lines": [
      {
        "sku": "POSTER-18X24",
        "quantity": 1,
        "unit_minor": 2500,
        "line_total_minor": 2500
      }
    ],
    "subtotal_minor": 2500,
    "discount_minor": 0,
    "discount_reason": null,
    "shipping_minor": 500,
    "shipping_rule": "provider quote",
    "tax_minor": 0,
    "tax_rule": "US 0.0%",
    "total_minor": 3000,
    "currency": "USD",
    "fx": null,
    "promotion": null,
    "discount_limited": false
  },
  "fulfillment_release_at": null,
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "t***@example.com"
  },
  "fulfillment": null,
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "quantity": 1,
      "unit_minor": 2500,
      "discount_minor": 0
    }
  ],
  "events": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "created",
      "amount_minor": 3000,
      "actor": "customer:550e8400-e29b-41d4-a716-446655440000",
      "meta": {},
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_number` | string | Human-readable order number. |
| `customer_id` | UUID string | The customer who owns the order. |
| `status` | string | `pending_payment`, `paid`, `routed` (in production), `fulfilled` (shipped), `cancelled` or `refunded`. |
| `total_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `provider` | string \| null | Always null for customers; routing is internal. |
| `shipping_address` | object | The delivery address frozen at checkout; `phone` is included for the order's own customer. |
| `price_breakdown` | object | How the total was computed, frozen at checkout (`subtotal_minor`, `discount_minor`, `shipping_minor`, `shipping_rule`, `tax_minor`, `tax_rule`, `total_minor`, `currency`, `fx`). |
| `fulfillment_release_at` | ISO 8601 UTC string \| null | UTC time the production hold ends and the order goes to print; the last moment to cancel for an automatic refund. Null while unpaid. |
| `kind` | string | `standard`, or `bulk` for an order the shop set up for you with 20 or more units. |
| `bulk` | object \| null | Only on a `bulk` order that cost less than the same items at regular prices: `regular_subtotal_minor` (the items at regular prices, in the order's currency) and `you_save_minor` (the difference). Null otherwise. Cost, shipping, supplier and everything else about how the price was set are never returned. |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email, always masked (`t***@example.com`); null when none was given. |
| `fulfillment` | object \| null | `{status, carrier, tracking_number, tracking_url}` once the order is sent to print, else null. |
| `fulfillment.status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. |
| `fulfillment.carrier` | string \| null | Carrier name; null until the provider ships. |
| `fulfillment.tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `fulfillment.tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `items` | array of object | The order lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string \| null | The variant bought; null if it has since been deleted. |
| `items[].sku` | string | Stock keeping unit of the variant. |
| `items[].title` | string | Product and variant title at the time of purchase. |
| `items[].quantity` | integer | Number of units. |
| `items[].unit_minor` | integer | Price of one unit in minor currency units. |
| `items[].discount_minor` | integer | Share of the order discount attributed to this line. |
| `events` | array of object | The customer-visible history (a projection; internal detail is removed). |
| `events[].id` | UUID string | Stable identifier. |
| `events[].kind` | string | `created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded` or `adjustment`. |
| `events[].amount_minor` | integer \| null | Amount in minor currency units (cents). |
| `events[].actor` | string | What caused it, in a customer-safe form (no admin identities). |
| `events[].meta` | object | Customer-safe detail; the keys depend on `kind`. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `400` | The `Idempotency-Key` header is missing |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No cart with this id belongs to the caller, or there is no active cart; No address with this id exists for the caller |
| `409` | The cart is empty or was already converted; The account's email is not confirmed yet; The total the customer confirmed is not what the server computes now |
| `422` | Printify does not ship these items to that country; The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Shipping cannot be priced right now (Printify unreachable and no recent rates) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `idempotency_key_required` | 400 | null | - | The `Idempotency-Key` header is missing. |
| `address_not_found` | 404 | null | - | No address with this id exists for the caller. |
| `cart_not_found` | 404 | null | - | No cart with this id belongs to the caller, or there is no active cart. |
| `cart_unusable` | 409 | null | - | The cart is empty or was already converted. |
| `email_not_verified` | 409 | `email` | - | The account's email is not confirmed yet. Show the confirm-email prompt; the cart is kept. |
| `price_changed` | 409 | null | `currency`, `quote`, `total_minor` | The total the customer confirmed is not what the server computes now. `meta.total_minor`, `meta.currency` and `meta.quote` carry the fresh numbers so you can show them without another request; let the customer confirm and send checkout again. |
| `destination_not_served` | 422 | `(varies)` | - | Printify does not ship these items to that country. Ask for another address. `field` is `destination.country` on quote and `shipping_address.country` on checkout. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `shipping_unavailable` | 503 | null | - | Shipping cannot be priced right now (Printify unreachable and no recent rates). No order was created; retry shortly. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Checkout needs a confirmed email (`409 email_not_verified` otherwise). The currency is fixed on the order together with the rate used (`price_breakdown.fx`). After payment the order waits out a production hold (`hold_minutes` in the quote); show "You have until {fulfillment_release_at} to cancel for a full refund" with a cancel button until then.

### GET /

Lists the customer's orders, newest first, with tracking once an order has shipped.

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
      "order_number": "PT-1001",
      "customer_id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "paid",
      "total_minor": 3000,
      "currency": "USD",
      "provider": null,
      "shipping_address": {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "line1": "1 Market Street",
        "line2": null,
        "city": "San Francisco",
        "province": "CA",
        "postal_code": "94103",
        "country": "US",
        "phone": "+14155550123"
      },
      "price_breakdown": {
        "lines": [
          {
            "sku": "POSTER-18X24",
            "quantity": 1,
            "unit_minor": 2500,
            "line_total_minor": 2500
          }
        ],
        "subtotal_minor": 2500,
        "discount_minor": 0,
        "discount_reason": null,
        "shipping_minor": 500,
        "shipping_rule": "provider quote",
        "tax_minor": 0,
        "tax_rule": "US 0.0%",
        "total_minor": 3000,
        "currency": "USD",
        "fx": null,
        "promotion": null,
        "discount_limited": false
      },
      "fulfillment_release_at": "2026-10-20T13:00:00Z",
      "gift": {
        "is_gift": true,
        "message": "Happy birthday, Tolu!",
        "recipient_name": "Tolu",
        "recipient_email": "t***@example.com"
      },
      "fulfillment": null,
      "items": [
        {
          "id": "550e8400-e29b-41d4-a716-446655440000",
          "variant_id": "550e8400-e29b-41d4-a716-446655440000",
          "sku": "POSTER-18X24",
          "title": "Sunset over hills, 18x24",
          "quantity": 1,
          "unit_minor": 2500,
          "discount_minor": 0
        }
      ],
      "events": [
        {
          "id": "550e8400-e29b-41d4-a716-446655440000",
          "kind": "paid",
          "amount_minor": 3000,
          "actor": "system",
          "meta": {},
          "created_at": "2026-10-20T12:00:00Z"
        }
      ],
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
| `items[].order_number` | string | Human-readable order number. |
| `items[].customer_id` | UUID string | The customer who owns the order. |
| `items[].status` | string | `pending_payment`, `paid`, `routed` (in production), `fulfilled` (shipped), `cancelled` or `refunded`. |
| `items[].total_minor` | integer | Amount in minor currency units (cents). |
| `items[].currency` | string | ISO 4217 currency code. |
| `items[].provider` | string \| null | Always null for customers; routing is internal. |
| `items[].shipping_address` | object | The delivery address frozen at checkout; `phone` is included for the order's own customer. |
| `items[].price_breakdown` | object | How the total was computed, frozen at checkout (`subtotal_minor`, `discount_minor`, `shipping_minor`, `shipping_rule`, `tax_minor`, `tax_rule`, `total_minor`, `currency`, `fx`). |
| `items[].fulfillment_release_at` | ISO 8601 UTC string \| null | UTC time the production hold ends and the order goes to print; the last moment to cancel for an automatic refund. Null while unpaid. |
| `items[].kind` | string | `standard`, or `bulk` for an order the shop set up for you with 20 or more units. |
| `items[].bulk` | object \| null | Only on a `bulk` order that cost less than the same items at regular prices: `regular_subtotal_minor` (the items at regular prices, in the order's currency) and `you_save_minor` (the difference). Null otherwise. Cost, shipping, supplier and everything else about how the price was set are never returned. |
| `items[].gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `items[].gift.is_gift` | boolean | Whether the order is a gift. |
| `items[].gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `items[].gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `items[].gift.recipient_email` | string \| null | The recipient's email, always masked (`t***@example.com`); null when none was given. |
| `items[].fulfillment` | object \| null | `{status, carrier, tracking_number, tracking_url}` once the order is sent to print, else null. |
| `items[].fulfillment.status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. |
| `items[].fulfillment.carrier` | string \| null | Carrier name; null until the provider ships. |
| `items[].fulfillment.tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `items[].fulfillment.tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `items[].items` | array of object | The order lines. |
| `items[].items[].id` | UUID string | Stable identifier. |
| `items[].items[].variant_id` | UUID string \| null | The variant bought; null if it has since been deleted. |
| `items[].items[].sku` | string | Stock keeping unit of the variant. |
| `items[].items[].title` | string | Product and variant title at the time of purchase. |
| `items[].items[].quantity` | integer | Number of units. |
| `items[].items[].unit_minor` | integer | Price of one unit in minor currency units. |
| `items[].items[].discount_minor` | integer | Share of the order discount attributed to this line. |
| `items[].events` | array of object | The customer-visible history (a projection; internal detail is removed). |
| `items[].events[].id` | UUID string | Stable identifier. |
| `items[].events[].kind` | string | `created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded` or `adjustment`. |
| `items[].events[].amount_minor` | integer \| null | Amount in minor currency units (cents). |
| `items[].events[].actor` | string | What caused it, in a customer-safe form (no admin identities). |
| `items[].events[].meta` | object | Customer-safe detail; the keys depend on `kind`. |
| `items[].events[].created_at` | ISO 8601 UTC string | UTC timestamp. |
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

### GET /{order_id}

Returns one of the customer's orders with its items, price breakdown, tracking and customer-facing event history.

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
  "order_number": "PT-1001",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "paid",
  "total_minor": 3000,
  "currency": "USD",
  "provider": null,
  "shipping_address": {
    "first_name": "Ada",
    "last_name": "Lovelace",
    "line1": "1 Market Street",
    "line2": null,
    "city": "San Francisco",
    "province": "CA",
    "postal_code": "94103",
    "country": "US",
    "phone": "+14155550123"
  },
  "price_breakdown": {
    "lines": [
      {
        "sku": "POSTER-18X24",
        "quantity": 1,
        "unit_minor": 2500,
        "line_total_minor": 2500
      }
    ],
    "subtotal_minor": 2500,
    "discount_minor": 0,
    "discount_reason": null,
    "shipping_minor": 500,
    "shipping_rule": "provider quote",
    "tax_minor": 0,
    "tax_rule": "US 0.0%",
    "total_minor": 3000,
    "currency": "USD",
    "fx": null,
    "promotion": null,
    "discount_limited": false
  },
  "fulfillment_release_at": "2026-10-20T13:00:00Z",
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "t***@example.com"
  },
  "fulfillment": null,
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "quantity": 1,
      "unit_minor": 2500,
      "discount_minor": 0
    }
  ],
  "events": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "paid",
      "amount_minor": 3000,
      "actor": "system",
      "meta": {},
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_number` | string | Human-readable order number. |
| `customer_id` | UUID string | The customer who owns the order. |
| `status` | string | `pending_payment`, `paid`, `routed` (in production), `fulfilled` (shipped), `cancelled` or `refunded`. |
| `total_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `provider` | string \| null | Always null for customers; routing is internal. |
| `shipping_address` | object | The delivery address frozen at checkout; `phone` is included for the order's own customer. |
| `price_breakdown` | object | How the total was computed, frozen at checkout (`subtotal_minor`, `discount_minor`, `shipping_minor`, `shipping_rule`, `tax_minor`, `tax_rule`, `total_minor`, `currency`, `fx`). |
| `fulfillment_release_at` | ISO 8601 UTC string \| null | UTC time the production hold ends and the order goes to print; the last moment to cancel for an automatic refund. Null while unpaid. |
| `kind` | string | `standard`, or `bulk` for an order the shop set up for you with 20 or more units. |
| `bulk` | object \| null | Only on a `bulk` order that cost less than the same items at regular prices: `regular_subtotal_minor` (the items at regular prices, in the order's currency) and `you_save_minor` (the difference). Null otherwise. Cost, shipping, supplier and everything else about how the price was set are never returned. |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email, always masked (`t***@example.com`); null when none was given. |
| `fulfillment` | object \| null | `{status, carrier, tracking_number, tracking_url}` once the order is sent to print, else null. |
| `fulfillment.status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. |
| `fulfillment.carrier` | string \| null | Carrier name; null until the provider ships. |
| `fulfillment.tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `fulfillment.tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `items` | array of object | The order lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string \| null | The variant bought; null if it has since been deleted. |
| `items[].sku` | string | Stock keeping unit of the variant. |
| `items[].title` | string | Product and variant title at the time of purchase. |
| `items[].quantity` | integer | Number of units. |
| `items[].unit_minor` | integer | Price of one unit in minor currency units. |
| `items[].discount_minor` | integer | Share of the order discount attributed to this line. |
| `events` | array of object | The customer-visible history (a projection; internal detail is removed). |
| `events[].id` | UUID string | Stable identifier. |
| `events[].kind` | string | `created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded` or `adjustment`. |
| `events[].amount_minor` | integer \| null | Amount in minor currency units (cents). |
| `events[].actor` | string | What caused it, in a customer-safe form (no admin identities). |
| `events[].meta` | object | Customer-safe detail; the keys depend on `kind`. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No order with this id exists, or it belongs to another customer |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `order_not_found` | 404 | null | - | No order with this id exists, or it belongs to another customer. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /{order_id}/cancel

Cancel until the order goes to print.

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
  "order_number": "PT-1001",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "paid",
  "total_minor": 3000,
  "currency": "USD",
  "provider": null,
  "shipping_address": {
    "first_name": "Ada",
    "last_name": "Lovelace",
    "line1": "1 Market Street",
    "line2": null,
    "city": "San Francisco",
    "province": "CA",
    "postal_code": "94103",
    "country": "US",
    "phone": "+14155550123"
  },
  "price_breakdown": {
    "lines": [
      {
        "sku": "POSTER-18X24",
        "quantity": 1,
        "unit_minor": 2500,
        "line_total_minor": 2500
      }
    ],
    "subtotal_minor": 2500,
    "discount_minor": 0,
    "discount_reason": null,
    "shipping_minor": 500,
    "shipping_rule": "provider quote",
    "tax_minor": 0,
    "tax_rule": "US 0.0%",
    "total_minor": 3000,
    "currency": "USD",
    "fx": null,
    "promotion": null,
    "discount_limited": false
  },
  "fulfillment_release_at": "2026-10-20T13:00:00Z",
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "t***@example.com"
  },
  "fulfillment": null,
  "items": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "variant_id": "550e8400-e29b-41d4-a716-446655440000",
      "sku": "POSTER-18X24",
      "title": "Sunset over hills, 18x24",
      "quantity": 1,
      "unit_minor": 2500,
      "discount_minor": 0
    }
  ],
  "events": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "kind": "paid",
      "amount_minor": 3000,
      "actor": "system",
      "meta": {},
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "created_at": "2026-10-20T12:00:00Z",
  "updated_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_number` | string | Human-readable order number. |
| `customer_id` | UUID string | The customer who owns the order. |
| `status` | string | `pending_payment`, `paid`, `routed` (in production), `fulfilled` (shipped), `cancelled` or `refunded`. |
| `total_minor` | integer | Amount in minor currency units (cents). |
| `currency` | string | ISO 4217 currency code. |
| `provider` | string \| null | Always null for customers; routing is internal. |
| `shipping_address` | object | The delivery address frozen at checkout; `phone` is included for the order's own customer. |
| `price_breakdown` | object | How the total was computed, frozen at checkout (`subtotal_minor`, `discount_minor`, `shipping_minor`, `shipping_rule`, `tax_minor`, `tax_rule`, `total_minor`, `currency`, `fx`). |
| `fulfillment_release_at` | ISO 8601 UTC string \| null | UTC time the production hold ends and the order goes to print; the last moment to cancel for an automatic refund. Null while unpaid. |
| `kind` | string | `standard`, or `bulk` for an order the shop set up for you with 20 or more units. |
| `bulk` | object \| null | Only on a `bulk` order that cost less than the same items at regular prices: `regular_subtotal_minor` (the items at regular prices, in the order's currency) and `you_save_minor` (the difference). Null otherwise. Cost, shipping, supplier and everything else about how the price was set are never returned. |
| `gift` | object | The gift details. Present on every cart and order; `is_gift` is false when it is not a gift. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message, at most 200 characters, cleaned of control characters. May contain line breaks. |
| `gift.recipient_name` | string \| null | Who the gift is for, at most 80 characters. |
| `gift.recipient_email` | string \| null | The recipient's email, always masked (`t***@example.com`); null when none was given. |
| `fulfillment` | object \| null | `{status, carrier, tracking_number, tracking_url}` once the order is sent to print, else null. |
| `fulfillment.status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. |
| `fulfillment.carrier` | string \| null | Carrier name; null until the provider ships. |
| `fulfillment.tracking_number` | string \| null | Carrier tracking number; null until the provider ships. |
| `fulfillment.tracking_url` | string \| null | Carrier tracking page; null until the provider ships. |
| `items` | array of object | The order lines. |
| `items[].id` | UUID string | Stable identifier. |
| `items[].variant_id` | UUID string \| null | The variant bought; null if it has since been deleted. |
| `items[].sku` | string | Stock keeping unit of the variant. |
| `items[].title` | string | Product and variant title at the time of purchase. |
| `items[].quantity` | integer | Number of units. |
| `items[].unit_minor` | integer | Price of one unit in minor currency units. |
| `items[].discount_minor` | integer | Share of the order discount attributed to this line. |
| `events` | array of object | The customer-visible history (a projection; internal detail is removed). |
| `events[].id` | UUID string | Stable identifier. |
| `events[].kind` | string | `created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded` or `adjustment`. |
| `events[].amount_minor` | integer \| null | Amount in minor currency units (cents). |
| `events[].actor` | string | What caused it, in a customer-safe form (no admin identities). |
| `events[].meta` | object | Customer-safe detail; the keys depend on `kind`. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `updated_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No order with this id exists, or it belongs to another customer |
| `409` | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`); The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `order_not_found` | 404 | null | - | No order with this id exists, or it belongs to another customer. |
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `order_in_production` | 409 | null | `status` | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Works on an unpaid order (cancelled, nothing charged) and, until the order goes to print, on a paid one: it is cancelled and the whole payment is refunded automatically, with no request and no approval. Card refunds take 3 to 15 days to reach the customer. If the payment provider is briefly unreachable the cancel still succeeds and the refund completes shortly after (the history shows `refund_pending_provider`). A paid order already printing answers `409 order_in_production`.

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
| `idempotency_key_required` | 400 | The `Idempotency-Key` header is missing. | `POST /checkout` |
| `address_not_found` | 404 | No address with this id exists for the caller. | `POST /checkout`; `POST /quote` |
| `cart_item_not_found` | 404 | The cart has no line with this id. | `DELETE /carts/{cart_id}/items/{item_id}`; `PATCH /carts/{cart_id}/items/{item_id}` |
| `cart_not_found` | 404 | No cart with this id belongs to the caller, or there is no active cart. | `DELETE /carts/{cart_id}/items/{item_id}`; `DELETE /carts/{cart_id}/promotion`; `GET /carts/active`; `GET /carts/{cart_id}`; `PATCH /carts/{cart_id}/items/{item_id}`; `POST /carts/{cart_id}/acknowledge`; `POST /carts/{cart_id}/items`; `POST /checkout`; `POST /quote`; `PUT /carts/{cart_id}/gift`; `PUT /carts/{cart_id}/promotion` |
| `order_not_found` | 404 | No order with this id exists, or it belongs to another customer. | `GET /{order_id}`; `POST /{order_id}/cancel` |
| `cart_converted` | 409 | The cart was already checked out; start or fetch the active cart. | `DELETE /carts/{cart_id}/items/{item_id}`; `DELETE /carts/{cart_id}/promotion`; `PATCH /carts/{cart_id}/items/{item_id}`; `POST /carts/{cart_id}/acknowledge`; `POST /carts/{cart_id}/items`; `PUT /carts/{cart_id}/gift`; `PUT /carts/{cart_id}/promotion` |
| `cart_unusable` | 409 | The cart is empty or was already converted. | `POST /checkout` |
| `currency_unavailable` | 409 | The requested currency has no fresh exchange rate, so prices cannot be shown in it. | `POST /carts/{cart_id}/items` |
| `email_not_verified` | 409 | The account's email is not confirmed yet. Show the confirm-email prompt; the cart is kept. | `POST /checkout` |
| `illegal_transition` | 409 | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). | `POST /{order_id}/cancel` |
| `order_in_production` | 409 | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`). | `POST /{order_id}/cancel` |
| `price_changed` | 409 | The total the customer confirmed is not what the server computes now. `meta.total_minor`, `meta.currency` and `meta.quote` carry the fresh numbers so you can show them without another request; let the customer confirm and send checkout again. | `POST /checkout` |
| `promotion_not_applicable` | 409 | A valid code that this cart cannot use. `meta.reason` is `no_eligible_items` or `min_subtotal` (with `meta.min_subtotal_minor`). | `PUT /carts/{cart_id}/promotion` |
| `variant_unavailable` | 409 | The variant cannot be bought right now. `meta.variant_id` and `meta.reason` say which and why. Remove or replace the line; the cart stays active. | `POST /carts/{cart_id}/items` |
| `code_invalid` | 422 | The code does not work for this customer. It is deliberately the same answer for every reason, so codes cannot be probed. | `PUT /carts/{cart_id}/promotion` |
| `destination_not_served` | 422 | Printify does not ship these items to that country. Ask for another address. `field` is `destination.country` on quote and `shipping_address.country` on checkout. | `POST /checkout`; `POST /quote` |
| `unsupported_currency` | 422 | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). | `DELETE /carts/{cart_id}/items/{item_id}`; `DELETE /carts/{cart_id}/promotion`; `GET /carts/active`; `GET /carts/{cart_id}`; `PATCH /carts/{cart_id}/items/{item_id}`; `POST /cart-preview`; `POST /carts`; `POST /carts/merge`; `POST /carts/{cart_id}/acknowledge`; `POST /carts/{cart_id}/items`; `POST /checkout`; `POST /quote`; `PUT /carts/{cart_id}/promotion` |
| `shipping_unavailable` | 503 | Shipping cannot be priced right now (Printify unreachable and no recent rates). No order was created; retry shortly. | `POST /checkout`; `POST /quote` |

## Changelog

### 2026-11-10 (bulk and event orders) NON-BREAKING

**Added**

- `kind` (`standard` or `bulk`) and `bulk` (`regular_subtotal_minor`, `you_save_minor`) on every order the API returns. Both are always safe to ignore: an order bought from a cart is `standard` with `bulk` null.

### 2026-10-23 (gift details do not outlive their use) NON-BREAKING

**Changed**
- The recipient's email is now dropped `GIFT_EMAIL_KEEP_DAYS` (default 90) after the order is
  **placed**, not after it is paid, so an order that is never paid does not keep it either.
- An idle cart with no items is not marked `abandoned` (it stays `active`), but its gift details
  are cleared like those of an abandoned cart.
- Deleting the customer's account erases the gift message, the recipient's name and email on every
  past order, and any audit record of the address. `gift.is_gift` stays as it was. See account.md.
- Responses are unchanged.

**Frontend Migration**
- None required. A gift set on a cart that was left empty and idle must be set up again.

### 2026-10-22 (gift recipient audit record) NON-BREAKING

**Changed**
- A gift recipient's email address is no longer deleted outright when it leaves the order: it is
  kept encrypted in an audit record for `GIFT_AUDIT_DAYS` (default 90), then deleted. Responses are
  unchanged.

**Frontend Migration**
- Update the gift form's note on the recipient's email: the address is kept for 90 days as a record
  and then deleted (it is still only used for the one check-in email).

### 2026-10-22 (abandoned carts drop the gift) NON-BREAKING

**Changed**
- A cart the abandoned-cart sweep marks `abandoned` loses its gift details (message, recipient name
  and email), not only the recipient's email. When it comes back it has `gift.is_gift` false.

**Frontend Migration**
- None required. A customer who still wants the order as a gift sets it up again with
  `PUT /carts/{cart_id}/gift`.

### 2026-10-21 (gift orders wait for the owner) NON-BREAKING

- A paid gift order keeps its refund hold but is not sent to print automatically; the customer can
  cancel for a full refund until it is. See "After checkout: the production hold".

### 2026-10-21 (gifts) NON-BREAKING

**Added**
- `PUT /carts/{cart_id}/gift`. Carts and orders (checkout, list, get, cancel) gain a `gift` object
  (`is_gift`, `message`, `recipient_name`, `recipient_email`). It never changes a price.

**Frontend Migration**
- None required. Existing carts and orders return `gift.is_gift: false`.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-21 (coupons in the cart)

- Documented: the cart page and the slide-in cart panel also fetch the customer's coupons and offer to apply them. No API shape changed.

### 2026-10-20 (cart reminder)

- New: a cart reminder email (`cart_reminder`) and the `CART_REMINDER_HOURS` setting. No API shape changed.

### 2026-10-19 (discount codes)

- New: `PUT`/`DELETE /carts/{id}/promotion`. Cart and quote responses gain `promotion` and
  `discount_minor`; quote lines and order items gain `discount_minor`; the order's `price_breakdown`
  gains `promotion` and `discount_limited`. See promotions.md.

### 2026-10-19 BREAKING

- Checkout: `expected_total_minor` is **required** (422 without it). `409 price_changed` now carries the
  whole fresh `quote` in `meta.quote`.
- Cart responses have `changes` (`price_up`, `price_down`, `unavailable`, `back_available`); new
  `POST /carts/{id}/acknowledge` clears them.
- Carts untouched for `CART_ABANDON_DAYS` (30) become `abandoned`; `POST /carts` brings the latest one
  back with its items.

**Frontend Migration**
- Send the last quote's `total_minor` as `expected_total_minor` on every checkout.
- On `price_changed`, show `meta.quote`, let the customer confirm and resubmit with
  `meta.total_minor`.
- Show `changes` on the cart and call `acknowledge` once the customer has seen them.

### 2026-10-17

- New: `POST /cart-preview` (public) and `POST /carts/merge` for carts built before sign-in.

### 2026-10-16 BREAKING

- Checkout: `address_id` is optional (use `shipping_address` for a one-off address); `currency` is
  optional (customer preference); new `expected_total_minor`, `save_address`; new errors
  `price_changed`, `currency_unavailable`, `destination_not_served`,
  `shipping_unavailable`; `variant_unavailable` now carries `meta.reason`.
- New: `GET /carts/active`, `GET /carts/{id}`, `PATCH`/`DELETE` cart items, `POST /quote`;
  `POST /carts` returns the existing active cart instead of creating another.
- Carts and orders are priced in `USD`, `EUR`, `GBP` or `NGN`.
- Paid orders wait out a production hold; `fulfillment_release_at` and `fulfillment` added to the
  order; cancelling a paid order before print now **refunds automatically** (it used to open a
  refund request); `order_in_production` replaces `illegal_transition` once printing.
- Checkout needs a confirmed email address (`409 email_not_verified`).
- Customer order JSON no longer includes the routing provider, its rationale or shipping-pricing
  internals; `provider` is `null`.
- Shipping is Printify's price (live, with a saved-rates fallback) plus a markup, not a flat table.
- The "order confirmed" email is sent when payment is confirmed, not at checkout, and now shows the
  total as money ("$25.00") and the hold.

### 2026-10-14 (follow-up) BREAKING for clients that read internal events

**Changed**
- `events` on every customer order response is now the projection above. Previously it returned the raw
  ledger, which exposed `admin:<id>` actors and the admin's written reason on refund decisions, override
  reasons and provider status notes.

**Frontend Migration**
- Render the timeline from `kind` and `created_at`. Do not depend on `actor` or on `meta` keys other than
  the allowlisted keys above. Treat `actor` of `staff` or `system` as display text only.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Orders the shop sets up for you

The shop can create an order on a buyer's behalf for a gathering (a reunion, a team, an event). It appears in the buyer's own orders like any other, in `pending_payment`, and the buyer pays it at its normal order page (the storefront's `/orders/{order_id}`) while signed in as that customer. From 20 units it has `kind` `bulk`; `bulk.you_save_minor` is the saving against buying the same items one at a time at regular prices, shown only when positive. The products made for such an order are custom to it and are not kept: the product and the stored design files are deleted `BULK_RETIRE_AFTER_DAYS` (7) days after the order is fulfilled or cancelled. The order keeps its item titles, SKUs, quantities and prices, so it reads exactly the same afterwards; an item's `variant_id` may then be null.

### Introduction

Carts, a price preview, idempotent checkout, order tracking and cancel. Totals are
server-computed (minor units); the client never sends a total as an input. `Idempotency-Key`
header is required on checkout: missing key is 400, replay returns the same order.

Flow: **cart → quote → checkout → pay → short hold → print → ship**.

### Before sign-in: the browser keeps the cart

There is no guest checkout, and no server cart without an account. So until the customer signs in,
keep the cart in the browser (`localStorage`) as a list of `{variant_id, quantity}`:

1. **While signed out**, show it with `POST /orders/cart-preview` (public): the same prices, the same
   currency conversion and the same availability rule as the real cart, so a sold-out or retired line is
   already struck out. Product pages still read from `/catalog` as before. Shipping needs an address, so it
   is not in the preview.
2. **Checkout needs an account**: send the customer to sign in or register (a new account must also confirm
   its email before it can check out, see customers.md).
3. **Right after sign-in or sign-up**, call `POST /orders/carts/merge` with the stored list, then **clear it
   from the browser** and show the returned `cart`. Anything that cannot be bought now comes back in
   `skipped` with a `reason` (`retired`, `out_of_stock`, ...): tell the customer, do not retry it.
   Merging is safe to repeat (a variant already in the cart keeps the larger quantity, never the sum),
   so a double submit or a retry after a dropped response changes nothing.
4. From then on the server cart is the truth; stop writing to `localStorage`.

### Currency

`currency` is `USD`, `EUR`, `GBP` or `NGN`. When omitted it is the customer's `preferred_currency`.
USD is the base price; other currencies are the USD price times an admin-set rate, rounded up, and
are offered only while that rate is fresh (`GET /meta/currencies` says which are available). A
currency without a fresh rate answers `409 currency_unavailable`. The order's currency is fixed at
checkout, together with the rate used (`price_breakdown.fx`).

### Cart

Every cart response prices each line in the chosen currency and judges it by the rule checkout
applies, so nothing surprising waits at checkout:

```json
{"id": "…", "status": "active", "currency": "EUR", "has_unavailable": true, "subtotal_minor": 3700,
 "items": [{"id": "…", "variant_id": "…", "quantity": 2, "sku": "T-1", "title": "M",
            "unit_minor": 1850, "line_total_minor": 3700,
            "available": false, "unavailable_reason": "out_of_stock"}]}
```

`unavailable_reason`: `not_active`, `not_listed`, `retired`, `out_of_stock`, `not_priced`,
`currency_unavailable`. Unavailable lines are not in `subtotal_minor`; show them struck out and
let the customer remove them. They cannot be added, increased or checked out. A line that stops
being sellable is **kept**, never removed behind the customer's back.

#### Discount codes

`PUT /carts/{id}/promotion` puts a discount code on the cart (promotions.md has the rules). The cart
then carries `promotion` and `discount_minor`; `subtotal_minor` stays the price of the items before the
discount, so the discounted items total is `subtotal_minor - discount_minor`. Shipping and tax are
never discounted. The same fields are on the quote, with `discount_minor` per line.

The code is checked again on every read and at checkout. If it stops working (it ended, was used up,
was withdrawn) the cart keeps it but shows `promotion.applied: false` with an `issue`, the discount
becomes 0, and checkout answers `409 price_changed` until the customer confirms the new total.
`promotion.discount_limited: true` comes with a fixed `notice` to show as is.

#### The customer's coupons in the cart

Both places the cart is shown, **the cart page and the slide-in cart panel**, also fetch the
customer's coupons: `GET /customers/me/coupons?state=available` (customers.md, promotions.md). Show
them as a short "Your coupons" list under the items, each with its `title`, `value` and `expires_at`,
and a button that applies it with `PUT /carts/{id}/promotion {code}` using the coupon's `code`. A
coupon the customer has already applied is shown as applied (compare with `cart.promotion.code`) and
can be removed with `DELETE /carts/{id}/promotion`.

- Fetch again whenever the cart changes (an item added, removed or changed) and after applying or
  removing a code, because a coupon that does not fit the new cart answers `409
  promotion_not_applicable` (`meta.reason`: `no_eligible_items` or `min_subtotal`). Say so next to the
  coupon in plain words ("This coupon does not apply to the items in your cart", "Add more to use
  this coupon") and keep it in the list: it may fit later.
- A coupon is only ever listed for the signed-in customer, never for anyone else. If there are none,
  show nothing, not an empty box. The customer can still type a code by hand.
- Do not show why a customer holds a coupon or how to get more. The API does not say, and the cart
  should not guess.
- A code a customer received but does not hold as a coupon (a shared code from an email) is typed in
  by hand; once applied it appears in the list from then on.

#### What changed since the customer looked

The cart remembers, per line, the price and availability the customer last saw. `changes` lists
every line that differs now:

```json
"changes": [
  {"item_id": "…", "variant_id": "…", "kind": "price_up", "was_minor": 1850, "now_minor": 2100},
  {"item_id": "…", "variant_id": "…", "kind": "unavailable", "was_minor": 1850, "now_minor": null}
]
```

| `kind` | Meaning |
|---|---|
| `price_up` / `price_down` | The unit price is not the one last seen (a price edit or a currency rate move). `was_minor` and `now_minor` are unit prices in the cart's currency |
| `unavailable` | The line could be bought when last seen and cannot now (`items[].unavailable_reason` says why) |
| `back_available` | The line could not be bought when last seen and can now |

- Reading the cart never clears `changes`. Show them, then call
  `POST /orders/carts/{id}/acknowledge` (the customer dismissed the notice or went on to
  checkout). It stores the current prices and availability as the new baseline.
- Adding the same variant again or changing a quantity does **not** reset a line's baseline, so a
  pending change cannot be hidden by editing the cart.
- Prices are compared only in the currency they were seen in. After the customer switches
  currency, the first price change in the new currency is reported once they have acknowledged
  the cart in it; until then the checkout guard below is what protects them.
- This is information, not a price lock. **Checkout always charges the live price**, and refuses
  to create an order unless the customer confirmed the live total (next sections).

#### Abandoned carts

An active cart with items that nobody has touched for `CART_ABANDON_DAYS` (default 30) is marked
`abandoned` by a daily sweep. Its items are kept; its gift details (message, recipient name and
email) are dropped. The next `POST /carts` returns that cart, active again, with its items and
`gift.is_gift` false: a customer who still wants it as a gift sets the gift up again with
`PUT /carts/{cart_id}/gift`. An idle cart with no items stays `active`, but loses its gift details
in the same sweep. A converted cart is never touched. (Operators: ops.md.)

#### Cart reminder email

A customer who agreed to promotional email (`marketing_emails`, customers.md) gets **one** reminder
when a cart has sat untouched for `CART_REMINDER_HOURS` (default 48). It lists up to three items and
counts the rest, at **today's** prices in the customer's currency (USD when their own has no rate),
and says the total is before shipping and tax. It offers nothing: no discount, no countdown. It is
not sent for an empty cart, one with nothing left to buy, a converted or abandoned cart, or when the
customer has ordered since they last touched the cart.

- **Once per idle period.** Touching the cart again starts a new one, so a cart that is left alone a
  second time is reminded a second time.
- **No weekly limit.** Someone who shops two or three times a week gets a reminder for each cart
  they leave.
- A sweep that was down still sends it for up to 72 hours after the 48 are up, not later.
- The button links to `{FRONTEND_BASE_URL}/cart`: the storefront must serve that path.
- Like every promotional email it ends with the footer described in notify.md (postal address, why the
  customer receives it, a "Stop these emails" link).
- The reminder never changes `updated_at` (it says when the customer last touched the cart).

### Gifts

Any order can be sent as a gift. There is one gift message per order (the print provider takes
one per parcel), so the whole cart is the gift. Set it on the cart with `PUT /carts/{cart_id}/gift`;
checkout copies it onto the order and nothing else about checkout changes. The price, quote and
`expected_total_minor` are the same with or without a gift.

What the UI should do:

- Hint under the message box: the recipient is not told who the gift is from unless the message
  says so, so the sender should sign it (for example "Love, Ada") if they want to be known.
- When `gift.is_gift` is true, show `gift_notice` in the cart: everything in it is sent together
  as one gift, to one address. Use the address of the person who should receive it.

- The message is free text from a customer that staff and a stranger will read. It is cleaned on
  the way in (control, zero-width and direction-override characters removed), limited to 200
  characters after cleaning, and rate limited. Escape it when you render it; do not insert it as HTML.
- Only the order's own customer and staff can read it.
- The recipient's email is optional and is personal data about someone who is not our customer.
  The cart returns it to its owner as typed. An order returns it masked (`t***@example.com`), also
  to staff. It is dropped from the cart at checkout, and when the cart is abandoned (with the rest of
  the gift details). It stays encrypted on the order only until the recipient has been written to,
  and leaves the order at once if the order is cancelled or refunded; if neither happens it leaves
  `GIFT_EMAIL_KEEP_DAYS` (default 90) after the order is placed, paid or not. When it leaves the order it is
  kept, encrypted, in an audit record for `GIFT_AUDIT_DAYS` (default 90) and then deleted; nothing
  writes to it from there and no route returns it. If the customer deletes their account, the
  message, the recipient's name and email and the audit record go with it. Tell the customer this
  where they type it.
- The gift is never sent to the print provider; the owner enters the message by hand.

### Quote (price preview)

Call it whenever the cart, destination or currency changes. It uses the same pricing code as
checkout, so the numbers match the order.

```json
{"currency": "NGN", "lines": [{"variant_id": "…", "sku": "T-1", "title": "M", "quantity": 2,
  "unit_minor": 3000000, "line_total_minor": 6000000}], "subtotal_minor": 6000000,
 "shipping_minor": 1400000, "shipping_label": "Standard shipping to NG", "tax_minor": 450000,
 "total_minor": 7850000, "production_days": 10, "hold_minutes": 60,
 "fx": {"per_usd": "1500.00000000"}, "unavailable": []}
```

- Shipping is **Printify's own price for this cart and address**, plus the shop's markup, in the
  chosen currency. It is asked of Printify live (and remembered for 5 minutes so the preview and
  checkout agree). If Printify cannot be reached, Printify's published rates are used while they
  are recent; otherwise the call answers `503 shipping_unavailable`: show "try again" and retry.
- `422 destination_not_served` (`field: destination.country`): Printify does not ship these items
  there. Ask for another address.
- `production_days` is Printify's production time when known (else `null`); it does not include
  transit. `unavailable` lists lines left out of the totals and why.
- Pass the quoted `total_minor` to checkout as `expected_total_minor` (required).

### Checkout

Where it ships: exactly one of `address_id` (a saved address) or `shipping_address` (the same shape
as `POST /customers/me/addresses`, validated with the same country rules). `save_address: true`
also saves an inline address. The recipient phone is the address's own, else the account's.

`expected_total_minor` is **required**: the total the customer confirmed (the last quote's
`total_minor`). It is a guard, not an input. If the server's total differs (a price, the rate,
shipping or an applied offer changed since the quote) nothing is created and the answer is
`409 price_changed`. `meta` carries the fresh `total_minor`, the `currency` and the whole new
`quote` (the same shape as `POST /quote`), so the new numbers can be shown without another request.
Let the customer confirm the new total and send checkout again with it. A missing
`expected_total_minor` is `422` (`field: body.expected_total_minor`) and creates nothing.

Replaying a checkout with the same `Idempotency-Key` returns the order that key created, before
any price check, so a retry after a dropped response never turns into `price_changed`.

#### Checkout errors

| Status | Code | Meaning / what to show |
|---|---|---|
| 400 | `idempotency_key_required` | Send `Idempotency-Key` |
| 404 | `cart_not_found`, `address_not_found` | |
| 409 | `email_not_verified` | `field: email`: the account's email is not confirmed yet. Show the confirm-email banner (customers.md); the cart is kept |
| 409 | `cart_unusable` | Cart already converted or empty |
| 409 | `variant_unavailable` | `meta.variant_id`, `meta.reason`: remove or replace that line. The cart stays active |
| 409 | `currency_unavailable` | The currency has no fresh rate: offer another |
| 409 | `price_changed` | `meta.total_minor`, `meta.currency`, `meta.quote`: show the new total and let the customer confirm it |
| 422 | `unsupported_currency` | |
| 422 | `destination_not_served` | `field: shipping_address.country` |
| 422 | `validation_error` | Address/body problems; see `meta.errors[].type` in customers.md |
| 503 | `shipping_unavailable` | Retry shortly. No order was created |

### After checkout: the production hold

Paying an order does not send it to print immediately. It waits for a **hold** (60 minutes by
default; `hold_minutes` in the quote). During the hold the customer can cancel and is refunded in
full automatically. Then the order goes to print and can no longer be cancelled.

What the frontend should show after payment succeeds:

1. "Payment received. You have until **{fulfillment_release_at}** to cancel for a full refund."
   (`fulfillment_release_at` is UTC ISO on the order; show a countdown.) The same is in the
   confirmation email.
2. A **Cancel order** button until that time, calling `POST /orders/{id}/cancel`.
3. After that time (or when `status` is `routed`), hide the button. A cancel attempt answers
   `409 order_in_production`.
4. Later states: `routed` (in production), `fulfilled` (shipped; `fulfillment.tracking_number`,
   `tracking_url`, `carrier` appear on the order and in the list), delivered is in the events.

`fulfillment_release_at` is `null` while unpaid (and if an admin must release it by hand).

**Gift orders** (`gift.is_gift`) differ after the hold. The hold is the same and is still the
automatic-refund window, but the order does not then go to print by itself: we add the gift
message to it by hand first, which can take some time. So for a gift order:

- Keep the **Cancel order** button until `status` is `routed`, not until `fulfillment_release_at`.
  Cancelling a gift order that has not been sent yet still refunds in full automatically.
- After `fulfillment_release_at`, say "We are preparing your gift" instead of "going to print".
- The confirmation email says the same (see Emails).

#### Cancel

`POST /{id}/cancel` works on an unpaid order and, until the order goes to print, on a paid one:

- unpaid: cancelled, nothing charged;
- paid and not yet printing: cancelled **and the whole payment is refunded automatically** (no
  request, no approval). Card refunds take 3 to 15 days to reach the customer (the same text is
  in the email). If the payment provider is briefly unreachable the cancel still succeeds and the
  refund completes shortly after (the order history shows `refund_pending_provider`);
- paid and already printing: `409 order_in_production`.

Order machine: `pending_payment → paid → routed → fulfilled`, with `cancelled`/`refunded` exits.
Events are append-only and actor-attributed.

### Order response notes

- `provider`, the routing rationale and how shipping was priced are internal and are not returned
  to customers (`provider` is `null`). `price_breakdown` has `subtotal_minor`, `shipping_minor`,
  `shipping_rule` (a plain label), `tax_minor`, `total_minor`, `currency`, and `fx` for non-USD.
- `shipping_address.phone` is the recipient phone, returned to the order's own customer only.
- `fulfillment` is `{status, carrier, tracking_number, tracking_url}` once the order is sent to
  print, else `null`.

### Events (customer view)

The ledger behind an order is append-only and records who did what and why, including admin
identities, written decision reasons and provider detail. Customers receive a projection of it:

| Field | What the customer sees |
|---|---|
| `actor` | Their own `customer:<id>` for their actions; `staff` for any admin; `system` for providers, webhooks, sweeps and automatic actions. Admin ids are never returned |
| `meta` | Empty for status events (`created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded`). For `adjustment` events only an allowlist is shown: `production_hold_until` (the release time), `refund_pending_provider`, `refund_requested` (+ `amount_minor`, `reason`), `refund_request_cancelled`, `refund_approved` (+ `amount_minor`), `refund_rejected`, `delivered`, `fulfillment_cancelled` |

Every other `adjustment` (admin overrides, forced fulfillment, claims, provider status notes, early
release, payment reviews) is omitted from the customer view. The allowlist fails closed.

### Emails

| When | Email |
|---|---|
| Payment confirmed | "Payment received": total, the hold and its end time, how to cancel. For a gift order it also says the message is added by hand, and that cancelling stays possible until the order is on its way |
| Receipt issued | Receipt (payments.md / billing.md) |
| Cancelled | Cancellation notice; for a paid order, that the full payment is being refunded automatically |
| Shipped | Carrier, tracking number and a tracking link |
| Delivered | Delivery notice |
| A gift is delivered | The sender gets the normal delivery notice. The recipient, if the sender gave an email, gets one note about 24 hours later asking if the gift arrived (notify.md); nothing else is ever sent to them |
| A cart left alone for 48 hours | One reminder, promotional opt-in only (see "Cart reminder email") |

Nothing is emailed when an order is merely created at checkout.
