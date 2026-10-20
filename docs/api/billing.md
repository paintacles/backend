# Billing API

## Overview

The Billing domain holds the paper trail of money: saved cards for one-click checkout, invoices (receipts) issued when an order is paid, and credit notes issued when a refund completes. The frontend uses it to list and remove saved cards and to show invoices. Everything is customer scoped; money is in integer minor units (USD cents).

See `docs/api/payments.md` for charging and refunding.

## Base URL

```
/api/v1/billing
```

## Authentication

Customer routes require `Authorization: Bearer <customer token>`; another customer's resource reads as `404`. Routes under `/admin` require an admin token (`403 forbidden_role` otherwise). Unauthenticated requests return `401`.

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer <token>` |

## Routes

### GET /cards

Lists the caller's active saved cards, newest first.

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
      "last4": "4242",
      "expiry_month": 12,
      "expiry_year": 2030,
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
| `items[].id` | UUID string | Pass as `saved_card_id` when paying |
| `items[].last4` | string | Last four digits of the card number. The full number is never returned. |
| `items[].expiry_month` | integer | 1 to 12 |
| `items[].expiry_year` | integer | 4 digits |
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

Query: `page` (default 1), `page_size` (default 20, max 100). Response `{items, total, page, page_size, pages}`:

Card numbers, tokens and provider ids are never returned. Expired cards still list; paying with one returns `404 card_not_found`. Cards are only saved when the customer passes `save_card: true` on a successful payment.

### DELETE /cards/{card_id}

Removes a saved card so it can no longer be used; idempotent (a second call also returns `204`).

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `card_id` | UUID string | Yes | - | Identifier of the card. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | Unknown, deleted, expired or foreign card |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `card_not_found` | 404 | null | - | Unknown, deleted, expired or foreign card. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /invoices

Lists the caller's invoices, newest first. Same paging as above.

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
      "number": "INV-2026-000042",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "currency": "USD",
      "subtotal_minor": 2500,
      "discount_minor": 0,
      "shipping_minor": 500,
      "tax_minor": 0,
      "total_minor": 3000,
      "tax_rule": "GH 15.0%",
      "shipping_rule": "provider quote",
      "status": "issued",
      "issued_at": "2026-10-20T12:00:00Z",
      "lines": [
        {
          "position": 1,
          "sku": "POSTER-18X24",
          "title": "Sunset over hills",
          "quantity": 1,
          "unit_minor": 2500,
          "line_total_minor": 2500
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
| `items[].id` | UUID string | Stable identifier. |
| `items[].number` | string | `INV-<year>-<6 digits>`, numbered without gaps within each year. |
| `items[].order_id` | UUID string | One invoice per order |
| `items[].currency` | string | ISO 4217 code of the invoice (the customer was charged in USD). |
| `items[].subtotal_minor` | integer | Sum of the lines before discount, shipping and tax. |
| `items[].discount_minor` | integer | Discount applied to the order. |
| `items[].shipping_minor` | integer | Shipping charged. |
| `items[].tax_minor` | integer | Tax included. `total_minor = subtotal_minor - discount_minor + shipping_minor + tax_minor`, always. |
| `items[].total_minor` | integer | Amount charged, in minor units of `currency`. |
| `items[].tax_rule` | string | Plain-language rule that produced `tax_minor`, e.g. `GH 15.0%`. Display as-is. |
| `items[].shipping_rule` | string | Plain-language rule that produced `shipping_minor`, e.g. `provider quote`. Display as-is. |
| `items[].status` | string | `issued` (valid) or `void`. |
| `items[].issued_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].lines` | array of object | The order lines as they were when the payment was confirmed, ordered by `position`. |
| `items[].lines[].position` | integer | 1-based order of the line on the invoice. |
| `items[].lines[].sku` | string | SKU of the variant bought. |
| `items[].lines[].title` | string | Product and variant title at the time of purchase. |
| `items[].lines[].quantity` | integer | Units bought. |
| `items[].lines[].unit_minor` | integer | Price of one unit in minor units. |
| `items[].lines[].line_total_minor` | integer | `quantity * unit_minor`. |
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

An invoice is a snapshot of the order at payment time and never changes. It is issued right after a payment is confirmed; for a short window after payment it may not exist yet (`404`), so retry briefly.

### GET /invoices/{invoice_id}

One invoice.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `invoice_id` | UUID string | Yes | - | Identifier of the invoice. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "number": "INV-2026-000042",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "currency": "USD",
  "subtotal_minor": 2500,
  "discount_minor": 0,
  "shipping_minor": 500,
  "tax_minor": 0,
  "total_minor": 3000,
  "tax_rule": "GH 15.0%",
  "shipping_rule": "provider quote",
  "status": "issued",
  "issued_at": "2026-10-20T12:00:00Z",
  "lines": [
    {
      "position": 1,
      "sku": "POSTER-18X24",
      "title": "Sunset over hills",
      "quantity": 1,
      "unit_minor": 2500,
      "line_total_minor": 2500
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `number` | string | `INV-<year>-<6 digits>`, numbered without gaps within each year. |
| `order_id` | UUID string | One invoice per order |
| `currency` | string | ISO 4217 code of the invoice (the customer was charged in USD). |
| `subtotal_minor` | integer | Sum of the lines before discount, shipping and tax. |
| `discount_minor` | integer | Discount applied to the order. |
| `shipping_minor` | integer | Shipping charged. |
| `tax_minor` | integer | Tax included. `total_minor = subtotal_minor - discount_minor + shipping_minor + tax_minor`, always. |
| `total_minor` | integer | Amount charged, in minor units of `currency`. |
| `tax_rule` | string | Plain-language rule that produced `tax_minor`, e.g. `GH 15.0%`. Display as-is. |
| `shipping_rule` | string | Plain-language rule that produced `shipping_minor`, e.g. `provider quote`. Display as-is. |
| `status` | string | `issued` (valid) or `void`. |
| `issued_at` | ISO 8601 UTC string | UTC timestamp. |
| `lines` | array of object | The order lines as they were when the payment was confirmed, ordered by `position`. |
| `lines[].position` | integer | 1-based order of the line on the invoice. |
| `lines[].sku` | string | SKU of the variant bought. |
| `lines[].title` | string | Product and variant title at the time of purchase. |
| `lines[].quantity` | integer | Units bought. |
| `lines[].unit_minor` | integer | Price of one unit in minor units. |
| `lines[].line_total_minor` | integer | `quantity * unit_minor`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No invoice with this id exists for the caller, or the order has no invoice yet (it is issued a moment after the payment is confirmed; retry briefly) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invoice_not_found` | 404 | null | - | No invoice with this id exists for the caller, or the order has no invoice yet (it is issued a moment after the payment is confirmed; retry briefly). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

An invoice is a snapshot of the order at payment time and never changes.

### GET /orders/{order_id}/invoice

The invoice for an order.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | One invoice per order |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "number": "INV-2026-000042",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "currency": "USD",
  "subtotal_minor": 2500,
  "discount_minor": 0,
  "shipping_minor": 500,
  "tax_minor": 0,
  "total_minor": 3000,
  "tax_rule": "GH 15.0%",
  "shipping_rule": "provider quote",
  "status": "issued",
  "issued_at": "2026-10-20T12:00:00Z",
  "lines": [
    {
      "position": 1,
      "sku": "POSTER-18X24",
      "title": "Sunset over hills",
      "quantity": 1,
      "unit_minor": 2500,
      "line_total_minor": 2500
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `number` | string | `INV-<year>-<6 digits>`, numbered without gaps within each year. |
| `order_id` | UUID string | One invoice per order |
| `currency` | string | ISO 4217 code of the invoice (the customer was charged in USD). |
| `subtotal_minor` | integer | Sum of the lines before discount, shipping and tax. |
| `discount_minor` | integer | Discount applied to the order. |
| `shipping_minor` | integer | Shipping charged. |
| `tax_minor` | integer | Tax included. `total_minor = subtotal_minor - discount_minor + shipping_minor + tax_minor`, always. |
| `total_minor` | integer | Amount charged, in minor units of `currency`. |
| `tax_rule` | string | Plain-language rule that produced `tax_minor`, e.g. `GH 15.0%`. Display as-is. |
| `shipping_rule` | string | Plain-language rule that produced `shipping_minor`, e.g. `provider quote`. Display as-is. |
| `status` | string | `issued` (valid) or `void`. |
| `issued_at` | ISO 8601 UTC string | UTC timestamp. |
| `lines` | array of object | The order lines as they were when the payment was confirmed, ordered by `position`. |
| `lines[].position` | integer | 1-based order of the line on the invoice. |
| `lines[].sku` | string | SKU of the variant bought. |
| `lines[].title` | string | Product and variant title at the time of purchase. |
| `lines[].quantity` | integer | Units bought. |
| `lines[].unit_minor` | integer | Price of one unit in minor units. |
| `lines[].line_total_minor` | integer | `quantity * unit_minor`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No invoice with this id exists for the caller, or the order has no invoice yet (it is issued a moment after the payment is confirmed; retry briefly) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invoice_not_found` | 404 | null | - | No invoice with this id exists for the caller, or the order has no invoice yet (it is issued a moment after the payment is confirmed; retry briefly). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

An invoice is a snapshot of the order at payment time and never changes.

### GET /admin/invoices

Admin: all invoices, paged.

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
      "number": "INV-2026-000042",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "currency": "USD",
      "subtotal_minor": 2500,
      "discount_minor": 0,
      "shipping_minor": 500,
      "tax_minor": 0,
      "total_minor": 3000,
      "tax_rule": "GH 15.0%",
      "shipping_rule": "provider quote",
      "status": "issued",
      "issued_at": "2026-10-20T12:00:00Z",
      "lines": [
        {
          "position": 1,
          "sku": "POSTER-18X24",
          "title": "Sunset over hills",
          "quantity": 1,
          "unit_minor": 2500,
          "line_total_minor": 2500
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
| `items[].id` | UUID string | Stable identifier. |
| `items[].number` | string | `INV-<year>-<6 digits>`, numbered without gaps within each year. |
| `items[].order_id` | UUID string | One invoice per order |
| `items[].currency` | string | ISO 4217 code of the invoice (the customer was charged in USD). |
| `items[].subtotal_minor` | integer | Sum of the lines before discount, shipping and tax. |
| `items[].discount_minor` | integer | Discount applied to the order. |
| `items[].shipping_minor` | integer | Shipping charged. |
| `items[].tax_minor` | integer | Tax included. `total_minor = subtotal_minor - discount_minor + shipping_minor + tax_minor`, always. |
| `items[].total_minor` | integer | Amount charged, in minor units of `currency`. |
| `items[].tax_rule` | string | Plain-language rule that produced `tax_minor`, e.g. `GH 15.0%`. Display as-is. |
| `items[].shipping_rule` | string | Plain-language rule that produced `shipping_minor`, e.g. `provider quote`. Display as-is. |
| `items[].status` | string | `issued` (valid) or `void`. |
| `items[].issued_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].lines` | array of object | The order lines as they were when the payment was confirmed, ordered by `position`. |
| `items[].lines[].position` | integer | 1-based order of the line on the invoice. |
| `items[].lines[].sku` | string | SKU of the variant bought. |
| `items[].lines[].title` | string | Product and variant title at the time of purchase. |
| `items[].lines[].quantity` | integer | Units bought. |
| `items[].lines[].unit_minor` | integer | Price of one unit in minor units. |
| `items[].lines[].line_total_minor` | integer | `quantity * unit_minor`. |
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

An invoice is a snapshot of the order at payment time and never changes.

### GET /admin/credit-notes

Admin: all credit notes, paged. Item fields: `id`, `number` (`CN-<year>-<6 digits>`), `invoice_id`, `amount_minor`, `tax_minor` (the tax included in the refunded amount), `reason`, `issued_at`.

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
      "number": "CN-2026-000007",
      "invoice_id": "550e8400-e29b-41d4-a716-446655440000",
      "amount_minor": 2500,
      "tax_minor": 0,
      "reason": "defect",
      "issued_at": "2026-10-20T12:00:00Z"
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
| `items[].number` | string | `CN-<year>-<6 digits>`. |
| `items[].invoice_id` | UUID string | Identifier of the invoice. |
| `items[].amount_minor` | integer | Amount in minor currency units (cents). |
| `items[].tax_minor` | integer | Amount in minor currency units (cents). |
| `items[].reason` | string | Why the credit note was issued (the refund reason, for example `defect`). |
| `items[].issued_at` | ISO 8601 UTC string | UTC timestamp. |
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

| Code | HTTP | When |
|------|------|------|
| `card_not_found` | 404 | Saved card unknown or not yours |
| `invoice_not_found` | 404 | Invoice unknown or not yours |
| `validation_error` | 422 | Bad `page` / `page_size` |
| `unauthenticated`, `token_expired`, `invalid_token` | 401 | Authentication |
| `forbidden_role` | 403 | Wrong role |
| `rate_limited` | 429 | Respect `Retry-After` |

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `card_not_found` | 404 | Unknown, deleted, expired or foreign card. | `DELETE /cards/{card_id}` |
| `invoice_not_found` | 404 | No invoice with this id exists for the caller, or the order has no invoice yet (it is issued a moment after the payment is confirmed; retry briefly). | `GET /invoices/{invoice_id}`; `GET /orders/{order_id}/invoice` |

## Changelog

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-14 NON-BREAKING

**Added**
- New domain: `GET /cards`, `DELETE /cards/{card_id}`, `GET /invoices`, `GET /invoices/{invoice_id}`, `GET /orders/{order_id}/invoice`, `GET /admin/invoices`, `GET /admin/credit-notes`.

**Frontend Migration**
- Add a "Pay with saved card" option using `GET /cards` and `saved_card_id` on pay.
- Show the invoice link on paid orders via `GET /orders/{order_id}/invoice`.
