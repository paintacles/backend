# Quotes API

## Overview

The Quotes domain handles assisted-sales inquiries for finished products: **custom text/personalisation**
on specific product variants, and **bulk volume orders** for events, teams, and organizations.
Quotes are quote-driven inquiries, not direct retail checkouts. Customers submit their intent, the
store reviews the request, agrees on custom pricing and lead times via personal email communication,
and fulfills the order manually outside the standard automated retail pipeline.

The frontend uses this domain for:
1. The **"Request Personalisation"** modal on product pages (attaching custom text, color requests,
   or product transfer requests to an exact variant).
2. The **"Request Bulk Quote"** modal or page (requesting volume orders of 20+ units of a product).
3. The **"My Custom & Bulk Quotes"** section in the customer account dashboard.
4. The **"Quotes & Inquiries"** queue in the admin console.

## Base URL

```
/api/v1
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`.
Customer routes are under `/quotes`, and staff routes are under `/admin/quotes`.

## Authentication

- **Customer routes** (`POST /quotes/personalisation`, `POST /quotes/bulk`, `GET /quotes/me`) require a
  valid customer Bearer token (`Authorization: Bearer <access_token>`) verified against an active session.
  A missing, expired, or invalid token returns `401`.
- **Admin routes** (`GET /admin/quotes`, `GET /admin/quotes/*`, `PATCH /admin/quotes/*`) require an active
  admin Bearer token (`Authorization: Bearer <token>`); access attempts without an admin token return `401`
  or `403`.
- Customers can never observe another customer's quotes — requests for unknown IDs read as `404`.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes | `Bearer <token>` |
| `Content-Type` | Yes (POST, PATCH) | `application/json` |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one. |

Customer quote creation routes (`POST /quotes/personalisation`, `POST /quotes/bulk`) are rate-limited to
`10/hour` per customer; exceeding this quota returns `429 rate_limited` with standard retry headers.

## Routes

### POST /quotes/personalisation

Submits an assisted-sales request to personalize an exact variant (e.g., adding text, initials, a year,
or requesting a specific color or product transfer).

**Access:** Customer Bearer token  
**Rate limit:** `10/hour`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `variant_id` | UUID string | Yes | Must exist and belong to an active product | Identifies the exact size, color, and print template. |
| `category` | enum string | Yes | One of: `text_or_graphic`, `specific_color`, `different_product`, `other` | The intent classification. |
| `note` | string | Yes | Min 3; Max 300 characters; whitespace stripped | The customer's text or instructions. |

Example payload:
```json
{
  "variant_id": "8a3e7b1c-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "category": "text_or_graphic",
  "note": "Ada, born 2019. Under the chest illustration."
}
```

**Response**

`201` `application/json`

```json
{
  "id": "c1f8e7d2-6b9e-4c7a-8f12-9e3d4a5b6c7d",
  "status": "pending",
  "category": "text_or_graphic",
  "note": "Ada, born 2019. Under the chest illustration.",
  "variant": {
    "id": "8a3e7b1c-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "sku": "PNTC-TSH-001-NVY-L",
    "title": "Navy / Large",
    "product_id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "product_title": "Little Explorer Hoodie",
    "price_minor": 4500,
    "currency": "USD",
    "attributes": {
      "color": "Navy",
      "size": "L"
    }
  },
  "decline_reason": null,
  "customer_message": null,
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:15:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable unique identifier for the quote request. |
| `status` | enum string | `pending` (under review), `completed` (accepted & handled), or `declined`. |
| `category` | enum string | Selected intent category. |
| `note` | string | Customer instructions submitted with the quote. |
| `variant` | object | Immutable frozen snapshot of the variant at submission time. |
| `variant.id` | UUID string \| null | Reference to the catalog variant (may become null if catalog row is deleted). |
| `variant.sku` | string | SKU frozen at request creation. |
| `variant.title` | string | Variant title frozen at request creation. |
| `variant.product_id` | UUID string \| null | Reference to the product. |
| `variant.product_title` | string | Product title frozen at request creation. |
| `variant.price_minor` | integer | Base retail price at time of request. |
| `variant.currency` | string | Currency code (e.g. USD). |
| `variant.attributes` | object | Attributes dictionary (size, color, etc.). |
| `decline_reason` | string \| null | Non-null only if status is `declined`. |
| `customer_message` | string \| null | Polite explanation for customer if declined. |
| `created_at` | ISO 8601 UTC string | Timestamp when the request was stored. |
| `updated_at` | ISO 8601 UTC string | Timestamp of last modification. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token |
| `404` | Variant or parent product does not exist, or product is archived (`variant_not_found`, `product_not_found`) |
| `409` | Customer already has an open pending quote for this variant (`duplicate_pending_request`) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `variant_not_found` | 404 | `variant_id` | - | Variant does not exist or product is archived. |
| `duplicate_pending_request` | 409 | `variant_id` | - | An open pending personalization quote already exists for this variant. |
| `validation_error` | 422 | First failing field | `errors` | Field failed type or constraint validation. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### POST /quotes/bulk

Submits an assisted-sales request for a bulk volume order ($\ge 20$ units) of a product, or for a design that is not in the catalog yet (a custom design request).

**Access:** Customer Bearer token  
**Rate limit:** `10/hour`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string \| null | One of `product_id` and `custom_design` | Must exist and belong to an active product | The product to order in bulk. Omit it for a custom design request. |
| `custom_design` | boolean | One of the two | Default `false`; `true` means a design that is not in the catalog | With `true`, `product_id` must be absent and `breakdown_notes` must be at least 20 characters. |
| `product_kind` | string \| null | No | Only with `custom_design: true`; 1 to 100 characters, lowercase letters, digits and hyphens | The category handle the customer leans towards (`mugs-x4k9q2`, from `GET /catalog/categories`). A handle that names no visible category is dropped, not refused: the response then has `product_kind: null`. |
| `quantity` | integer | Yes | Minimum `20`; Maximum `10000` | Bulk pricing threshold. |
| `target_delivery_date` | string (YYYY-MM-DD) \| null | No | Must be at least 7 days in future if provided | Customer event or deadline date. |
| `destination_country` | string | Yes | 2-letter ISO 3166-1 alpha-2 code | Destination country for freight estimates. |
| `breakdown_notes` | string | Yes | Min 5 (min 20 for a custom design); Max 1000 characters; whitespace stripped | Size breakdown, color preferences, and notes. For a custom design, the description of the idea. |

Example payload:
```json
{
  "product_id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
  "quantity": 50,
  "target_delivery_date": "2026-11-20",
  "destination_country": "US",
  "breakdown_notes": "10 Small, 20 Medium, 20 Large in Heather Grey. Needed for company winter offsite."
}
```

**Response**

`201` `application/json`

```json
{
  "id": "e4d3c2b1-5a6b-7c8d-9e0f-1a2b3c4d5e6f",
  "status": "pending",
  "product": {
    "id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "title": "Little Explorer Hoodie",
    "slug": "little-explorer-hoodie-a1b2c3",
    "base_price_minor": 4500,
    "currency": "USD"
  },
  "quantity": 50,
  "target_delivery_date": "2026-11-20",
  "destination_country": "US",
  "breakdown_notes": "10 Small, 20 Medium, 20 Large in Heather Grey. Needed for company winter offsite.",
  "decline_reason": null,
  "customer_message": null,
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:15:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable unique identifier for the bulk quote. |
| `status` | enum string | `pending`, `completed`, or `declined`. |
| `product` | object | Immutable frozen snapshot of the product. For a custom design, `id` is null, `title` is `Custom design` (with the category's name in brackets when a kind was kept) and `base_price_minor` is `0`. |
| `quantity` | integer | Total requested volume. |
| `target_delivery_date` | string (YYYY-MM-DD) \| null | Deadline date if specified. |
| `destination_country` | string | 2-letter ISO country code. |
| `breakdown_notes` | string | Size breakdown and event notes. |
| `custom_design` | boolean | `true` for a design that is not in the catalog. |
| `product_kind` | string \| null | The kind the customer named for a custom design; otherwise null. |
| `decline_reason` | string \| null | Present only if declined. |
| `customer_message` | string \| null | Explanation if declined. |
| `created_at` | ISO 8601 UTC string | Submission timestamp. |
| `updated_at` | ISO 8601 UTC string | Update timestamp. |

A customer may have at most 3 custom design requests waiting at once. Custom requests have no product, so the one-pending-per-product rule does not apply to them.

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token |
| `404` | Product does not exist or is archived (`product_not_found`) |
| `409` | Customer already has an open pending bulk quote for this product (`duplicate_pending_request`), or 3 custom design requests waiting (`custom_request_limit`) |
| `422` | Quantity < 20 (`quantity_below_minimum`), delivery date < 7 days (`delivery_date_too_soon`), or schema violation (`validation_error`; for the product-or-custom rules `meta.errors[].type` is `choose_product_or_custom`, `custom_notes_too_short` or `kind_needs_custom`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | `product_id` | - | Product does not exist or is archived. |
| `duplicate_pending_request` | 409 | `product_id` | - | An open pending bulk quote already exists for this product. |
| `custom_request_limit` | 409 | null | `limit` | The customer already has 3 custom design requests waiting. |
| `quantity_below_minimum` | 422 | `quantity` | - | Requested quantity is below the minimum threshold of 20 units. |
| `delivery_date_too_soon` | 422 | `target_delivery_date` | - | Requested delivery date is less than 7 days from today. |
| `validation_error` | 422 | First failing field | `errors` | Field failed type or constraint validation. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### GET /quotes/me

Lists all quote requests submitted by the currently authenticated customer, sorted newest first.

**Access:** Customer Bearer token  
**Rate limit:** `100/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "personalisation": [
    {
      "id": "c1f8e7d2-6b9e-4c7a-8f12-9e3d4a5b6c7d",
      "status": "pending",
      "category": "text_or_graphic",
      "note": "Ada, born 2019. Under the chest illustration.",
      "variant": {
        "id": "8a3e7b1c-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        "sku": "PNTC-TSH-001-NVY-L",
        "title": "Navy / Large",
        "product_id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
        "product_title": "Little Explorer Hoodie",
        "price_minor": 4500,
        "currency": "USD",
        "attributes": { "color": "Navy", "size": "L" }
      },
      "decline_reason": null,
      "customer_message": null,
      "created_at": "2026-10-26T00:15:00Z",
      "updated_at": "2026-10-26T00:15:00Z"
    }
  ],
  "bulk": [
    {
      "id": "e4d3c2b1-5a6b-7c8d-9e0f-1a2b3c4d5e6f",
      "status": "pending",
      "product": {
        "id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
        "title": "Little Explorer Hoodie",
        "slug": "little-explorer-hoodie-a1b2c3",
        "base_price_minor": 4500,
        "currency": "USD"
      },
      "quantity": 50,
      "target_delivery_date": "2026-11-20",
      "destination_country": "US",
      "breakdown_notes": "10 Small, 20 Medium, 20 Large in Heather Grey.",
      "decline_reason": null,
      "customer_message": null,
      "created_at": "2026-10-26T00:15:00Z",
      "updated_at": "2026-10-26T00:15:00Z"
    }
  ]
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### GET /admin/quotes

Lists quotes across the store with pagination, filterable by status (`pending`, `completed`, `declined`)
and type (`all`, `personalisation`, `bulk`). Oldest pending quotes appear first to maintain SLA discipline.

**Access:** Admin Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quote_type` | enum string | No | `all`, `personalisation`, `bulk`; Default `all` | Filter by quote kind. |
| `status` | enum string | No | `pending`, `completed`, `declined`; Default `pending` | Filter by review status. |
| `page` | integer | No | Min 1; Default `1` | 1-indexed page. |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Records per page. |

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "id": "c1f8e7d2-6b9e-4c7a-8f12-9e3d4a5b6c7d",
      "quote_type": "personalisation",
      "status": "pending",
      "customer_id": "3c4d5e6f-7a8b-9c0d-1e2f-3a4b5c6d7e8f",
      "customer_email": "customer@example.com",
      "customer_name": "Ada Lovelace",
      "details": {
        "category": "text_or_graphic",
        "note": "Ada, born 2019. Under the chest illustration.",
        "product_title": "Little Explorer Hoodie",
        "variant_title": "Navy / Large",
        "sku": "PNTC-TSH-001-NVY-L",
        "attributes": { "color": "Navy", "size": "L" }
      },
      "admin_notes": null,
      "decline_reason": null,
      "customer_message": null,
      "handled_by": null,
      "handled_at": null,
      "created_at": "2026-10-26T00:15:00Z",
      "updated_at": "2026-10-26T00:15:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1
}
```

For a `bulk` item, `details` holds `product_id` (null for a custom design, and after the product is deleted), `product_title`, `product_slug`, `custom_design`, `product_kind`, `base_price_minor`, `currency`, `quantity`, `target_delivery_date`, `destination_country` and `breakdown_notes`. A custom design has no product: the console builds it first, then creates the order for the buyer with `POST /admin/orders/bulk`.

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Non-admin token (`forbidden_role`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `forbidden_role` | 403 | null | - | Requires admin role. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### GET /admin/quotes/personalisation/{quote_id}

Retrieves full details of a specific personalisation quote request for admin review.

**Access:** Admin Bearer token  
**Rate limit:** `100/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quote_id` | UUID string | Yes | - | Identifier of the personalisation quote. |

**Response**

`200` `application/json`

```json
{
  "id": "c1f8e7d2-6b9e-4c7a-8f12-9e3d4a5b6c7d",
  "status": "pending",
  "category": "text_or_graphic",
  "note": "Ada, born 2019. Under the chest illustration.",
  "variant": {
    "id": "8a3e7b1c-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "sku": "PNTC-TSH-001-NVY-L",
    "title": "Navy / Large",
    "product_id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "product_title": "Little Explorer Hoodie",
    "price_minor": 4500,
    "currency": "USD",
    "attributes": {
      "color": "Navy",
      "size": "L"
    }
  },
  "decline_reason": null,
  "customer_message": null,
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:15:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Non-admin token (`forbidden_role`) |
| `404` | Quote not found (`quote_not_found`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `forbidden_role` | 403 | null | - | Requires admin role. |
| `quote_not_found` | 404 | `quote_id` | - | Personalisation quote not found. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### PATCH /admin/quotes/personalisation/{quote_id}

Updates the state of a personalisation quote (marking it `completed` or `declined`), records internal
staff notes, and optionally triggers a transactional decline email to the customer.

**Access:** Admin Bearer token  
**Rate limit:** `60/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quote_id` | UUID string | Yes | - | Identifier of the personalisation quote. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status` | enum string | Yes | One of: `completed`, `declined` | Target state. |
| `admin_notes` | string \| null | No | Max 1000 chars | Internal staff memo (e.g. quote price agreed, offline invoice link). |
| `decline_reason` | enum string \| null | Required if status is `declined` | One of: `infeasible`, `content_policy`, `timeline`, `out_of_stock`, `price_rejected`, `unresponsive`, `other` | Reason for rejection. |
| `customer_message` | string \| null | No | Max 500 chars | Explanation presented to customer. |
| `notify_customer` | boolean | No | Default `false` | If true and status is `declined`, sends `quote_declined` email. |

Example payload:
```json
{
  "status": "declined",
  "admin_notes": "Print area on front pocket is too small to fit requested 3 lines cleanly.",
  "decline_reason": "infeasible",
  "customer_message": "The text requested is too long to fit cleanly within the chest print area for this size.",
  "notify_customer": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "c1f8e7d2-6b9e-4c7a-8f12-9e3d4a5b6c7d",
  "status": "declined",
  "category": "text_or_graphic",
  "note": "Ada, born 2019. Under the chest illustration.",
  "variant": {
    "id": "8a3e7b1c-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "sku": "PNTC-TSH-001-NVY-L",
    "title": "Navy / Large",
    "product_id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "product_title": "Little Explorer Hoodie",
    "price_minor": 4500,
    "currency": "USD",
    "attributes": {
      "color": "Navy",
      "size": "L"
    }
  },
  "decline_reason": "infeasible",
  "customer_message": "The text requested is too long to fit cleanly within the chest print area for this size.",
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:20:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Non-admin token (`forbidden_role`) |
| `404` | Quote not found (`quote_not_found`) |
| `409` | Quote has already been resolved (`invalid_quote_transition`) |
| `422` | Decline reason missing when declining (`decline_reason_required`), or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `forbidden_role` | 403 | null | - | Requires admin role. |
| `quote_not_found` | 404 | `quote_id` | - | Quote record does not exist. |
| `invalid_quote_transition` | 409 | `status` | - | Cannot transition a quote that is already completed or declined. |
| `decline_reason_required` | 422 | `decline_reason` | - | `decline_reason` must be provided when status is `declined`. |
| `validation_error` | 422 | First failing field | `errors` | Field failed type or constraint validation. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### GET /admin/quotes/bulk/{quote_id}

Retrieves full details of a specific bulk order quote request for admin review.

**Access:** Admin Bearer token  
**Rate limit:** `100/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quote_id` | UUID string | Yes | - | Identifier of the bulk quote. |

**Response**

`200` `application/json`

```json
{
  "id": "e4d3c2b1-5a6b-7c8d-9e0f-1a2b3c4d5e6f",
  "status": "pending",
  "product": {
    "id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "title": "Little Explorer Hoodie",
    "slug": "little-explorer-hoodie-a1b2c3",
    "base_price_minor": 4500,
    "currency": "USD"
  },
  "quantity": 50,
  "target_delivery_date": "2026-11-20",
  "destination_country": "US",
  "breakdown_notes": "10 Small, 20 Medium, 20 Large in Heather Grey. Needed for company winter offsite.",
  "custom_design": false,
  "product_kind": null,
  "decline_reason": null,
  "customer_message": null,
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:15:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Non-admin token (`forbidden_role`) |
| `404` | Quote not found (`quote_not_found`) |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `forbidden_role` | 403 | null | - | Requires admin role. |
| `quote_not_found` | 404 | `quote_id` | - | Bulk quote not found. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

### PATCH /admin/quotes/bulk/{quote_id}

Updates the state of a bulk order quote (marking it `completed` or `declined`), records internal
staff notes, and optionally triggers a transactional decline email to the customer.

**Access:** Admin Bearer token  
**Rate limit:** `60/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `quote_id` | UUID string | Yes | - | Identifier of the bulk quote. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status` | enum string | Yes | One of: `completed`, `declined` | Target state. |
| `admin_notes` | string \| null | No | Max 1000 chars | Internal staff memo (e.g. quote price agreed, offline invoice link). |
| `decline_reason` | enum string \| null | Required if status is `declined` | One of: `infeasible`, `content_policy`, `timeline`, `out_of_stock`, `price_rejected`, `unresponsive`, `other` | Reason for rejection. |
| `customer_message` | string \| null | No | Max 500 chars | Explanation presented to customer. |
| `notify_customer` | boolean | No | Default `false` | If true and status is `declined`, sends `quote_declined` email. |

Example payload:
```json
{
  "status": "declined",
  "admin_notes": "Required turnaround is 5 days, overseas freight takes 10+ business days.",
  "decline_reason": "timeline",
  "customer_message": "We cannot safely produce and ship 100 units to Australia by next week.",
  "notify_customer": true
}
```

**Response**

`200` `application/json`

```json
{
  "id": "e4d3c2b1-5a6b-7c8d-9e0f-1a2b3c4d5e6f",
  "status": "declined",
  "product": {
    "id": "7f2e1a3b-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
    "title": "Little Explorer Hoodie",
    "slug": "little-explorer-hoodie-a1b2c3",
    "base_price_minor": 4500,
    "currency": "USD"
  },
  "quantity": 50,
  "target_delivery_date": "2026-11-20",
  "destination_country": "US",
  "breakdown_notes": "10 Small, 20 Medium, 20 Large in Heather Grey. Needed for company winter offsite.",
  "decline_reason": "timeline",
  "customer_message": "We cannot safely produce and ship 100 units to Australia by next week.",
  "created_at": "2026-10-26T00:15:00Z",
  "updated_at": "2026-10-26T00:20:00Z"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token |
| `403` | Non-admin token (`forbidden_role`) |
| `404` | Quote not found (`quote_not_found`) |
| `409` | Quote has already been resolved (`invalid_quote_transition`) |
| `422` | Decline reason missing when declining (`decline_reason_required`), or validation error |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `forbidden_role` | 403 | null | - | Requires admin role. |
| `quote_not_found` | 404 | `quote_id` | - | Bulk quote not found. |
| `invalid_quote_transition` | 409 | `status` | - | Cannot transition a quote that is already completed or declined. |
| `decline_reason_required` | 422 | `decline_reason` | - | `decline_reason` must be provided when status is `declined`. |
| `validation_error` | 422 | First failing field | `errors` | Field failed type or constraint validation. |
| `rate_limited` | 429 | null | `limit` | Too many requests. |

## Error Codes

| HTTP Status | Error Code | Description | Trigger Condition |
|---|---|---|---|
| `401` | `session_ended` | Session expired or terminated | Customer token has expired or session was revoked. |
| `401` | `invalid_token` | Missing or invalid auth header | Request omitted Bearer token or token signature is corrupt. |
| `403` | `forbidden_role` | Insufficient permissions | Non-admin token accessed `/admin/quotes/*`. |
| `404` | `variant_not_found` | Variant not found | `variant_id` does not exist or product is archived. |
| `404` | `product_not_found` | Product not found | `product_id` does not exist or product is archived. |
| `404` | `quote_not_found` | Quote record not found | Targeted quote ID does not exist. |
| `409` | `duplicate_pending_request` | Open request exists | Customer already has an active `pending` request for this item. |
| `409` | `invalid_quote_transition` | Conflict state transition | Attempted to modify or resolve an already closed quote. |
| `422` | `quantity_below_minimum` | Quantity below threshold | Bulk order `quantity` is less than 20. |
| `422` | `delivery_date_too_soon` | Target delivery date too soon | `target_delivery_date` is less than 7 days from today. |
| `422` | `decline_reason_required` | Missing decline reason | Attempted to mark quote as declined without specifying a reason. |
| `422` | `validation_error` | Request schema violation | Note exceeds max length, required fields missing, or bad enum value. |
| `429` | `rate_limited` | Rate limit quota reached | Customer exceeded 10 quote requests per hour. |

## Frontend UX Integration Rules & Traps

The frontend team must observe four strict behavioral requirements when integrating quotes:

### Trap 1: The Auth Redirect Wipeout
* **Problem:** An unauthenticated visitor customizes an item, types a detailed note, clicks "Submit",
  and gets redirected to sign in. Reloading the page or losing state wipes their input, causing frustration.
* **Frontend Rule:** When an unauthenticated visitor clicks "Request Quote", the frontend must serialize
  their in-progress draft (`{ quote_type, id, category, note, quantity, breakdown_notes }`) into browser
  `sessionStorage` under key `quotes_pending_draft`. The user is redirected to `/login?return_to=<current_path>`.
  Upon successful login and redirection back, the modal must automatically rehydrate and display the draft.

### Trap 2: Context-Aware Category Placeholders
* **Problem:** Generic placeholder text in the note field leads customers to write confusing essays or
  submit empty requests.
* **Frontend Rule:** When the customer selects a category in the personalization modal, dynamically update
  the helper and placeholder text:
  * `text_or_graphic`: Placeholder: *"e.g. Name: 'Oliver', Year: '2024', centered under illustration"*.
  * `specific_color`: Placeholder: *"e.g. Heather oatmeal or olive green"*.
  * `different_product`: Placeholder: *"e.g. Can you print this artwork on a cotton canvas tote bag or mug?"*.
  * `other`: Placeholder: *"Explain what you have in mind (max 300 characters)"*.

### Trap 3: Bulk Threshold and Timeline Expectations
* **Problem:** Customers attempt to submit small orders (e.g. 5 shirts) through the bulk form, or expect
  large batches delivered within 48 hours.
* **Frontend Rule:**
  1. The quantity input must have `min="20"`. If a user enters `< 20`, display an inline helper:
     *"Bulk discounts and custom runs start at 20 units. For smaller quantities, please order directly from the store."*
  2. If the user picks a delivery date within 14 days, show an informational advisory banner:
     *"Custom batch production and freight shipping typically require 10–14 business days. Expedited rush orders may incur additional carrier fees."*

### Trap 4: Expectation Setting & Copy Restrictions
* **Problem:** Customers confuse quote requests with direct online purchases, expecting instant checkouts.
* **Frontend Rule:**
  1. Primary submission buttons must read **"Request a Quote"** (never "Buy", "Order Now", or "Checkout").
  2. The submission modal must display this explicit notice above the button:
     > *"This is a quote request, not a purchase. Customized and bulk items are quoted individually and cannot be purchased through standard checkout. We will email you with pricing, proofing details, and estimated turnaround within 1–2 business days."*
  3. Per store rules, customer-facing copy must **never** mention "print on demand" or name fulfillment suppliers.

## Changelog

- **2026-10-26**: Initial API contract specification for Personalisation and Bulk Order Quotes.
