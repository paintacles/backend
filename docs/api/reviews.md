# Reviews API

## Overview

Reviews let a verified buyer rate and describe a product they received. The storefront uses this domain
for the "write a review" prompts after delivery, the customer's own review list, the review section on
a product page, and the moderation screens in the admin console. Only people who bought the product,
and only for 60 days after it was delivered, can review it. Every review is checked before it is shown,
and only approved reviews are public or counted in a product's average.

## Base URL

```
/api/v1
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs. Customer and visitor routes are under `/reviews`, staff routes under `/admin/reviews`.

## Authentication

Customer routes need a customer Bearer token (`Authorization: Bearer <access_token>`); a missing or
expired token is `401`. `GET /products/{handle}` is public. Admin routes need an admin Bearer token and
return `401`/`403` otherwise. Another customer's order, product window or review always reads as not
found.

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes (all but `GET /products/{handle}`) | `Bearer <token>` |
| `Content-Type` | Yes (POST, PATCH, PUT) | `application/json` |

Writes (`POST /`, `POST /bulk`, `PATCH /{id}`) are limited to 10 a minute per customer; over the limit
is `429 rate_limited` with `Retry-After`.

## Routes

### GET /admin/reviews

The moderation queue: pending reviews first (oldest waiting at the top), then the rest newest first. Every review is here whatever its status.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status_filter` | enum string \| null | No | One of: `pending`, `approved`, `rejected`, `hidden` | Only reviews in this status. |
| `flagged` | boolean \| null | No | - | True: only reviews the link or blocked-word check marked |
| `product_id` | UUID string \| null | No | - | The window is found from the delivery; the order is never sent |
| `source` | enum string \| null | No | One of: `customer`, `admin_entered` | Only customer-written or admin-entered reviews. |
| `bulk_checkout` | boolean \| null | No | - | Only reviews of bulk-checkout orders when true. |
| `since` | ISO 8601 UTC string \| null | No | - | On `submitted_at` |
| `until` | ISO 8601 UTC string \| null | No | - | On `submitted_at` |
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
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_title": "Sunset over hills",
      "customer_id": "550e8400-e29b-41d4-a716-446655440000",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "order_number": "PT-1001",
      "author_name": "Ada L.",
      "rating": 1,
      "title": "Sunset over hills",
      "body": "Sharp colours and the paper feels great.",
      "status": "pending",
      "source": "customer",
      "bulk_checkout": true,
      "flag_reasons": [],
      "submitted_at": "2026-10-20T12:00:00Z",
      "edit_count": 1,
      "moderated_at": "2026-10-20T12:00:00Z",
      "moderated_by": null,
      "store_reply": null,
      "store_reply_at": "2026-10-20T12:00:00Z",
      "store_reply_by": null,
      "anonymized": true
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
| `items[].product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `items[].product_title` | string | Title of the reviewed product. |
| `items[].customer_id` | UUID string | Identifier of the customer. |
| `items[].order_id` | UUID string | Identifier of the order. |
| `items[].order_number` | string | Number of the order the review was written for. |
| `items[].author_name` | string | Name shown with the review (first name and last initial). |
| `items[].rating` | integer | Star rating, 1 to 5. |
| `items[].title` | string \| null | Optional headline, or null. |
| `items[].body` | string | Review text. |
| `items[].status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `items[].source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `items[].bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `items[].flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `items[].submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].edit_count` | integer | Number of times the customer edited the review. |
| `items[].moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].moderated_by` | string \| null | Admin who last moderated it, or null. |
| `items[].store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `items[].store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `items[].anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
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

### GET /admin/reviews/{review_id}

One review with its full history.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "author_name": "Ada L.",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "source": "customer",
  "bulk_checkout": true,
  "flag_reasons": [],
  "submitted_at": "2026-10-20T12:00:00Z",
  "edit_count": 1,
  "moderated_at": "2026-10-20T12:00:00Z",
  "moderated_by": null,
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z",
  "store_reply_by": null,
  "anonymized": true,
  "events": [
    {
      "kind": "status",
      "from_status": "pending",
      "to_status": "approved",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "note": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Title of the reviewed product. |
| `customer_id` | UUID string | Identifier of the customer. |
| `order_id` | UUID string | Identifier of the order. |
| `order_number` | string | Number of the order the review was written for. |
| `author_name` | string | Name shown with the review (first name and last initial). |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Optional headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `edit_count` | integer | Number of times the customer edited the review. |
| `moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `moderated_by` | string \| null | Admin who last moderated it, or null. |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
| `events` | array of object | The append-only history of the order, oldest first. |
| `events[].kind` | string | `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`. The history is append-only, oldest first. |
| `events[].from_status` | string \| null | Status before the event, or null. |
| `events[].to_status` | string \| null | Status after the event, or null. |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].note` | string \| null | Note the admin left, or null. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | `id` | No review with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /admin/reviews/{review_id}/moderate

Moves a review to another status; the history keeps who and why.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `to_status` | enum string | Yes | One of: `approved`, `rejected`, `hidden`, `pending` | The status to move the review to. |
| `note` | string \| null | No | Max length 500 | Optional note kept in the review history. |

**Example**

```json
{
  "to_status": "approved",
  "note": "Checked, nothing wrong"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "author_name": "Ada L.",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "source": "customer",
  "bulk_checkout": true,
  "flag_reasons": [],
  "submitted_at": "2026-10-20T12:00:00Z",
  "edit_count": 1,
  "moderated_at": "2026-10-20T12:00:00Z",
  "moderated_by": null,
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z",
  "store_reply_by": null,
  "anonymized": true,
  "events": [
    {
      "kind": "status",
      "from_status": "pending",
      "to_status": "approved",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "note": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Title of the reviewed product. |
| `customer_id` | UUID string | Identifier of the customer. |
| `order_id` | UUID string | Identifier of the order. |
| `order_number` | string | Number of the order the review was written for. |
| `author_name` | string | Name shown with the review (first name and last initial). |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Optional headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `edit_count` | integer | Number of times the customer edited the review. |
| `moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `moderated_by` | string \| null | Admin who last moderated it, or null. |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
| `events` | array of object | The append-only history of the order, oldest first. |
| `events[].kind` | string | `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`. The history is append-only, oldest first. |
| `events[].from_status` | string \| null | Status before the event, or null. |
| `events[].to_status` | string \| null | Status after the event, or null. |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].note` | string \| null | Note the admin left, or null. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `409` | The review's current status cannot move to the requested one (`meta.from` and `meta.to` name the two statuses) |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | `id` | No review with this id exists. |
| `review_invalid_transition` | 409 | null | `from`, `to` | The review's current status cannot move to the requested one (`meta.from` and `meta.to` name the two statuses). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

**Request**: `{"to_status": "approved" | "rejected" | "hidden" | "pending", "note": "optional, up to 500 chars"}`

Allowed moves: `pending` to `approved` or `rejected`; `approved` to `hidden` or `pending`; `rejected` to
`approved` or `pending`; `hidden` to `approved`. Only `approved` reviews are public and counted.

### PUT /admin/reviews/{review_id}/reply

Sets or removes the shop's public answer (1 to 1000 chars), shown under the review once it is public. `PUT` returns the detail view (`200`); `DELETE` returns `204`. `404 review_not_found`.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `text` | string | Yes | Min length 1; Max length 1000 | The public store reply. Replaces any earlier reply. |

**Example**

```json
{
  "text": "Thank you, we are glad you like it."
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "author_name": "Ada L.",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "source": "customer",
  "bulk_checkout": true,
  "flag_reasons": [],
  "submitted_at": "2026-10-20T12:00:00Z",
  "edit_count": 1,
  "moderated_at": "2026-10-20T12:00:00Z",
  "moderated_by": null,
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z",
  "store_reply_by": null,
  "anonymized": true,
  "events": [
    {
      "kind": "status",
      "from_status": "pending",
      "to_status": "approved",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "note": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Title of the reviewed product. |
| `customer_id` | UUID string | Identifier of the customer. |
| `order_id` | UUID string | Identifier of the order. |
| `order_number` | string | Number of the order the review was written for. |
| `author_name` | string | Name shown with the review (first name and last initial). |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Optional headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `edit_count` | integer | Number of times the customer edited the review. |
| `moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `moderated_by` | string \| null | Admin who last moderated it, or null. |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
| `events` | array of object | The append-only history of the order, oldest first. |
| `events[].kind` | string | `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`. The history is append-only, oldest first. |
| `events[].from_status` | string \| null | Status before the event, or null. |
| `events[].to_status` | string \| null | Status after the event, or null. |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].note` | string \| null | Note the admin left, or null. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | `id` | No review with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Sets or removes the shop's public answer (1 to 1000 chars), shown under the review once it is public.
`PUT` returns the detail view (`200`); `DELETE` returns `204`. `404 review_not_found`.

### DELETE /admin/reviews/{review_id}/reply

Sets or removes the shop's public answer (1 to 1000 chars), shown under the review once it is public. `PUT` returns the detail view (`200`); `DELETE` returns `204`. `404 review_not_found`.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | `id` | No review with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Sets or removes the shop's public answer (1 to 1000 chars), shown under the review once it is public.
`PUT` returns the detail view (`200`); `DELETE` returns `204`. `404 review_not_found`.

### PATCH /admin/reviews/{review_id}

Corrects stars, title or text at any time. Needs `note` (3 to 500 chars). It does not use up the customer's own edit and does not change the status; an approved review keeps counting under its corrected stars.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `rating` | integer \| null | No | Min 1.0; Max 5.0 | New rating; leave out to keep the current one. |
| `title` | string \| null | No | Max length 120 | New headline; leave out to keep the current one. |
| `body` | string \| null | No | Min length 10; Max length 2000 | New text; leave out to keep the current one. |
| `note` | string | Yes | Min length 3; Max length 500 | Why the review was edited; kept in the review history. |

**Example**

```json
{
  "rating": 1.0,
  "title": "Sunset over hills",
  "body": "stringstri",
  "note": "Removed a phone number from the text"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "author_name": "Ada L.",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "source": "customer",
  "bulk_checkout": true,
  "flag_reasons": [],
  "submitted_at": "2026-10-20T12:00:00Z",
  "edit_count": 1,
  "moderated_at": "2026-10-20T12:00:00Z",
  "moderated_by": null,
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z",
  "store_reply_by": null,
  "anonymized": true,
  "events": [
    {
      "kind": "status",
      "from_status": "pending",
      "to_status": "approved",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "note": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Title of the reviewed product. |
| `customer_id` | UUID string | Identifier of the customer. |
| `order_id` | UUID string | Identifier of the order. |
| `order_number` | string | Number of the order the review was written for. |
| `author_name` | string | Name shown with the review (first name and last initial). |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Optional headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `edit_count` | integer | Number of times the customer edited the review. |
| `moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `moderated_by` | string \| null | Admin who last moderated it, or null. |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
| `events` | array of object | The append-only history of the order, oldest first. |
| `events[].kind` | string | `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`. The history is append-only, oldest first. |
| `events[].from_status` | string \| null | Status before the event, or null. |
| `events[].to_status` | string \| null | Status after the event, or null. |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].note` | string \| null | Note the admin left, or null. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No review with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | `id` | No review with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

**Request**: `{"rating"?, "title"?, "body"?, "note": "customer asked by email"}`. **Response**: detail view.

### POST /admin/reviews/inject

Records a review the customer sent by email, tied to a real delivered order item.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_item_id` | UUID string | Yes | - | Must be a delivered, not cancelled or refunded item of a live account |
| `rating` | integer | Yes | Min 1.0; Max 5.0 | Same limits as `POST /` |
| `title` | string \| null | No | Max length 120 | Same limits as `POST /` |
| `body` | string | Yes | Min length 10; Max length 2000 | Same limits as `POST /` |
| `status` | enum string | No | One of: `approved`, `pending`; Default `"approved"` | Whether the entered review is public at once (`approved`) or waits in moderation (`pending`). |
| `note` | string | Yes | Min length 3; Max length 500 | 3 to 500 chars: where the email came from |
| `customer_consented` | boolean | Yes | - | The admin confirms the customer agreed to publish it under their name. Anything else is `422` |

**Example**

```json
{
  "order_item_id": "550e8400-e29b-41d4-a716-446655440000",
  "rating": 1.0,
  "title": "Sunset over hills",
  "body": "stringstri",
  "status": "approved",
  "note": "Customer sent this review by email",
  "customer_consented": true
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "PT-1001",
  "author_name": "Ada L.",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "source": "customer",
  "bulk_checkout": true,
  "flag_reasons": [],
  "submitted_at": "2026-10-20T12:00:00Z",
  "edit_count": 1,
  "moderated_at": "2026-10-20T12:00:00Z",
  "moderated_by": null,
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z",
  "store_reply_by": null,
  "anonymized": true,
  "events": [
    {
      "kind": "status",
      "from_status": "pending",
      "to_status": "approved",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "note": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Title of the reviewed product. |
| `customer_id` | UUID string | Identifier of the customer. |
| `order_id` | UUID string | Identifier of the order. |
| `order_number` | string | Number of the order the review was written for. |
| `author_name` | string | Name shown with the review (first name and last initial). |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Optional headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending` (in moderation), `approved` (public), `rejected` or `hidden` (not public). |
| `source` | enum string | `customer` (written by the buyer) or `admin_entered` (injected by staff). |
| `bulk_checkout` | boolean | True when the order was a bulk checkout; such reviews are flagged for extra moderation. |
| `flag_reasons` | array of string | Any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`. Flags only help the moderator and never decide. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `edit_count` | integer | Number of times the customer edited the review. |
| `moderated_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `moderated_by` | string \| null | Admin who last moderated it, or null. |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `store_reply_by` | string \| null | Admin who wrote the store reply, or null when there is none. |
| `anonymized` | boolean | True after the author deleted their account; the name is no longer shown. |
| `events` | array of object | The append-only history of the order, oldest first. |
| `events[].kind` | string | `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`. The history is append-only, oldest first. |
| `events[].from_status` | string \| null | Status before the event, or null. |
| `events[].to_status` | string \| null | Status after the event, or null. |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].note` | string \| null | Note the admin left, or null. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No such order item |
| `409` | The order has not been delivered; The order was cancelled or refunded; The account was deleted; The customer already reviewed this product |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `inject_order_item_not_found` | 404 | null | - | No such order item |
| `inject_customer_deleted` | 409 | null | - | The account was deleted |
| `inject_order_not_delivered` | 409 | null | - | The order has not been delivered |
| `inject_order_not_eligible` | 409 | null | - | The order was cancelled or refunded |
| `inject_review_exists` | 409 | null | - | The customer already reviewed this product |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The 60 day window does not apply. The review has `source: "admin_entered"`, the customer is told by email (that notice is always sent), and they cannot write another review of that product.

### GET /reviews/requests

Lists the products the customer can still review, grouped by order, so the storefront can show what is waiting and how long is left.

**Access:** Customer Bearer token  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `page` | integer | No | Min 1; Default `1` | 1-indexed |
| `page_size` | integer | No | Min 1; Max 100; Default `20` | Counts products, not orders; an order can continue on the next page |

**Pagination**

This route returns a page of results. Send `page` (1-indexed) and `page_size` (default 20, max 100); a larger `page_size` is rejected with `422 validation_error`. `total` counts every matching record, not just this page, and `pages` is computed by the server: use it, do not derive it.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "order_number": "PT-1001",
      "bulk_checkout": true,
      "items": [
        {
          "product_id": "550e8400-e29b-41d4-a716-446655440000",
          "product_handle": "sunset-over-hills-a1b2c3",
          "product_title": "Sunset over hills",
          "image_url": "https://example.com/path",
          "expires_at": "2026-10-20T12:00:00Z",
          "days_left": 1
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
| `items[].order_id` | UUID string | Identifier of the order. |
| `items[].order_number` | string | Number of the delivered order. |
| `items[].bulk_checkout` | boolean | True when the order was a bulk checkout. |
| `items[].items` | array of object | The products on the order that can still be reviewed. |
| `items[].items[].product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `items[].items[].product_handle` | string | Product URL handle. |
| `items[].items[].product_title` | string | Product title. |
| `items[].items[].image_url` | string \| null | Product image, or null. |
| `items[].items[].expires_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].items[].days_left` | integer | Days remaining in the review window for this item. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed |
| `page_size` | integer | Counts products, not orders; an order can continue on the next page |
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

Products already reviewed, orders that were cancelled or refunded, and products whose 60 days have
passed are not listed. `days_left` is whole days, rounded down; use `expires_at` for the exact time.
`bulk_checkout` is true when the order held more than one product.

A product appears once in an order, however many lines of the order held it: two sizes of one shirt
are one entry. `total` and `page_size` count those entries, and `days_left` and `expires_at` are those
of the line whose window closes last. The same product bought in two orders is listed under each
order until it is reviewed, because a review covers the product and then clears every entry for it.

### GET /reviews/mine

Lists the customer's own reviews in every status, newest first, with what they can still do.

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
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_title": "Sunset over hills",
      "product_handle": "sunset-over-hills-a1b2c3",
      "rating": 1,
      "title": "Sunset over hills",
      "body": "Sharp colours and the paper feels great.",
      "status": "pending",
      "bulk_checkout": true,
      "submitted_at": "2026-10-20T12:00:00Z",
      "can_edit": true,
      "edit_used": true,
      "edit_until": "2026-10-20T12:00:00Z",
      "store_reply": null,
      "store_reply_at": "2026-10-20T12:00:00Z"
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
| `items[].product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `items[].product_title` | string | Product title. |
| `items[].product_handle` | string | Product URL handle. |
| `items[].rating` | integer | Star rating, 1 to 5. |
| `items[].title` | string \| null | Headline, or null. |
| `items[].body` | string | Review text. |
| `items[].status` | enum string | `pending`, `approved`, `rejected` or `hidden`. |
| `items[].bulk_checkout` | boolean | True when the order was a bulk checkout. |
| `items[].submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].can_edit` | boolean | The one edit: allowed while `can_edit`. `edit_used` says why it stopped, `edit_until` when. |
| `items[].edit_used` | boolean | True once the edit was spent. After that, tell the customer to contact support |
| `items[].edit_until` | ISO 8601 UTC string | 14 days after submitting |
| `items[].store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `items[].store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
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

**Request**: the same `page` and `page_size` as above.

### POST /reviews

Creates one review for a product from a delivered order; it starts `pending` and the customer gets a thank-you email.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `product_id` | UUID string | Yes | - | The window is found from the delivery; the order is never sent |
| `rating` | integer | Yes | Min 1.0; Max 5.0 | Star rating, 1 to 5. |
| `title` | string \| null | No | Max length 120 | Optional headline. |
| `body` | string | Yes | Min length 10; Max length 2000 | Review text. |

**Example**

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "rating": 1.0,
  "title": "Sunset over hills",
  "body": "stringstri"
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "product_handle": "sunset-over-hills-a1b2c3",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "bulk_checkout": true,
  "submitted_at": "2026-10-20T12:00:00Z",
  "can_edit": true,
  "edit_used": true,
  "edit_until": "2026-10-20T12:00:00Z",
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Product title. |
| `product_handle` | string | Product URL handle. |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending`, `approved`, `rejected` or `hidden`. |
| `bulk_checkout` | boolean | True when the order was a bulk checkout. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `can_edit` | boolean | The one edit: allowed while `can_edit`. `edit_used` says why it stopped, `edit_until` when. |
| `edit_used` | boolean | True once the edit was spent. After that, tell the customer to contact support |
| `edit_until` | ISO 8601 UTC string | 14 days after submitting |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `201` | Created |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | Nothing to review here: no delivered order contains this product for this customer |
| `409` | The customer already reviewed this product (one per customer per product, however many times it was bought); The latest delivery of this product was more than 60 days ago; The order was cancelled or refunded |
| `422` | A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_target_not_found` | 404 | null | - | Nothing to review here: no delivered order contains this product for this customer |
| `review_exists` | 409 | null | - | The customer already reviewed this product (one per customer per product, however many times it was bought) |
| `review_order_not_eligible` | 409 | null | - | The order was cancelled or refunded |
| `review_window_closed` | 409 | null | - | The latest delivery of this product was more than 60 days ago |
| `validation_error` | 422 | null | - | A field failed validation. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Any other key (for example `photos`) is `422`. Reviews have no photos.

The name shown with the review is the first name and the first letter of the last name ("Ada L."), or
"Verified buyer" when the customer has no name. Reviews that contain a link or a blocked word are still
accepted as `pending`; they are only marked for a closer look by staff, and the customer is not told.

### POST /reviews/bulk

Reviews several products of one order in one call; each is stored as its own review, and one failing does not stop the others.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |
| `reviews` | array of object | Yes | Min 1 items; Max 20 items | Each entry has the fields of `POST /`. A product may appear once: a repeat is `422` |
| `reviews[].product_id` | UUID string | Yes | - | The window is found from the delivery; the order is never sent |
| `reviews[].rating` | integer | Yes | Min 1.0; Max 5.0 | Star rating, 1 to 5. |
| `reviews[].title` | string \| null | No | Max length 120 | Optional headline. |
| `reviews[].body` | string | Yes | Min length 10; Max length 2000 | Review text. |

**Example**

```json
{
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "reviews": [
    {
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "rating": 1.0,
      "title": "Sunset over hills",
      "body": "stringstri"
    }
  ]
}
```

**Response**

`200` `application/json`

```json
{
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "items": [
    {
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "result": "created",
      "review": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "product_id": "550e8400-e29b-41d4-a716-446655440000",
        "product_title": "Sunset over hills",
        "product_handle": "sunset-over-hills-a1b2c3",
        "rating": 1,
        "title": "Sunset over hills",
        "body": "Sharp colours and the paper feels great.",
        "status": "pending",
        "bulk_checkout": true,
        "submitted_at": "2026-10-20T12:00:00Z",
        "can_edit": true,
        "edit_used": true,
        "edit_until": "2026-10-20T12:00:00Z",
        "store_reply": null,
        "store_reply_at": "2026-10-20T12:00:00Z"
      }
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `order_id` | UUID string | Identifier of the order. |
| `items` | array of object | One result per submitted review, in the order sent. |
| `items[].product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `items[].result` | string | `created`, or the error code that stopped this one (the others still went through). |
| `items[].review` | object \| null | The created review, or null when this line failed. |
| `items[].review.id` | UUID string | Stable identifier. |
| `items[].review.product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `items[].review.product_title` | string | Product title. |
| `items[].review.product_handle` | string | Product URL handle. |
| `items[].review.rating` | integer | Star rating, 1 to 5. |
| `items[].review.title` | string \| null | Headline, or null. |
| `items[].review.body` | string | Review text. |
| `items[].review.status` | enum string | `pending`, `approved`, `rejected` or `hidden`. |
| `items[].review.bulk_checkout` | boolean | True when the order was a bulk checkout. |
| `items[].review.submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].review.can_edit` | boolean | The one edit: allowed while `can_edit`. `edit_used` says why it stopped, `edit_until` when. |
| `items[].review.edit_used` | boolean | True once the edit was spent. After that, tell the customer to contact support |
| `items[].review.edit_until` | ISO 8601 UTC string | 14 days after submitting |
| `items[].review.store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `items[].review.store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |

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

`result` is `created` or the error code that stopped that product (`review_exists`,
`review_window_closed`, `review_order_not_eligible`, `review_target_not_found`). Reviews stored this
way have `bulk_checkout: true` when the order held more than one product. One thank-you email is sent
for the whole call.

### PATCH /reviews/{review_id}

Edits the customer's own review, once, within 14 days of writing it; the edit sends the review back to the quick check.

**Access:** Customer Bearer token  
**Rate limit:** `10/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `review_id` | UUID string | Yes | - | Identifier of the review. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `rating` | integer \| null | No | Min 1.0; Max 5.0 | New rating; leave out to keep the current one. |
| `title` | string \| null | No | Max length 120 | New headline; leave out to keep the current one. |
| `body` | string \| null | No | Min length 10; Max length 2000 | New text; leave out to keep the current one. |

**Example**

```json
{
  "rating": 1.0,
  "title": "Sunset over hills",
  "body": "stringstri"
}
```

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "product_handle": "sunset-over-hills-a1b2c3",
  "rating": 1,
  "title": "Sunset over hills",
  "body": "Sharp colours and the paper feels great.",
  "status": "pending",
  "bulk_checkout": true,
  "submitted_at": "2026-10-20T12:00:00Z",
  "can_edit": true,
  "edit_used": true,
  "edit_until": "2026-10-20T12:00:00Z",
  "store_reply": null,
  "store_reply_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `product_id` | UUID string | The window is found from the delivery; the order is never sent |
| `product_title` | string | Product title. |
| `product_handle` | string | Product URL handle. |
| `rating` | integer | Star rating, 1 to 5. |
| `title` | string \| null | Headline, or null. |
| `body` | string | Review text. |
| `status` | enum string | `pending`, `approved`, `rejected` or `hidden`. |
| `bulk_checkout` | boolean | True when the order was a bulk checkout. |
| `submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `can_edit` | boolean | The one edit: allowed while `can_edit`. `edit_used` says why it stopped, `edit_until` when. |
| `edit_used` | boolean | True once the edit was spent. After that, tell the customer to contact support |
| `edit_until` | ISO 8601 UTC string | 14 days after submitting |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `404` | No review with this id exists |
| `409` | The one edit was already spent; More than 14 days since the review was written; The review is `hidden`, or was recorded by staff |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `review_not_found` | 404 | null | - | No review with this id exists. |
| `review_edit_used` | 409 | null | - | The one edit was already spent. Show: contact support |
| `review_edit_window_closed` | 409 | null | - | More than 14 days since the review was written |
| `review_not_editable` | 409 | null | - | The review is `hidden`, or was recorded by staff |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

**Request**: send at least one of `rating` (1 to 5), `title` (empty string clears it), `body` (10 to 2000 chars). `rating` and `body` cannot be cleared. Unsent fields keep their value.

### GET /reviews/products/{handle}

Lists the approved reviews of a live product with its average and the count per star; public, no sign-in.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `handle` | string | Yes | - | Product URL handle. |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `sort` | enum string | No | One of: `newest`, `highest`, `lowest`; Default `"newest"` | Order of the list. |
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
      "author_name": "Ada L.",
      "rating": 1,
      "title": "Sunset over hills",
      "body": "Sharp colours and the paper feels great.",
      "submitted_at": "2026-10-20T12:00:00Z",
      "verified_buyer": true,
      "store_reply": null,
      "store_reply_at": "2026-10-20T12:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "pages": 1,
  "rating_avg": 1.5,
  "rating_count": 1,
  "breakdown": {
    "key": 1
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The records on this page. |
| `items[].author_name` | string | Name shown with the review. |
| `items[].rating` | integer | Star rating, 1 to 5. |
| `items[].title` | string \| null | Headline, or null. |
| `items[].body` | string | Review text. |
| `items[].submitted_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].verified_buyer` | boolean | Always true: only buyers can review. |
| `items[].store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |
| `items[].store_reply_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `total` | integer | Count of all matching records, not just this page. |
| `page` | integer | 1-indexed page number. |
| `page_size` | integer | Items per page. |
| `pages` | integer | Total number of pages. Use this value, do not compute it. |
| `rating_avg` | number \| null | Average rating over all approved reviews, or null when there are none. |
| `rating_count` | integer | Number of approved reviews. |
| `breakdown` | object (map of integer) | Count of reviews per star, keyed `"1"` to `"5"`. |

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

**Notes**

`{handle}` is the product's `handle` from the catalog.

`rating_avg` is null while `rating_count` is 0. `breakdown` counts approved reviews per star and always
adds up to `rating_count`. Nothing that identifies the customer or the order is returned.

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired`, `token_invalid` | 401 | Re-authenticate |
| `rate_limited` | 429 | Over 10 writes a minute. Respect `Retry-After` |
| `validation_error` | 422 | `field` names the failing field |
| `internal_error` | 500 | Do not retry automatically |

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `inject_order_item_not_found` | 404 | No such order item | `POST /admin/reviews/inject` |
| `product_not_found` | 404 | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). | `GET /reviews/products/{handle}` |
| `review_not_found` | 404 | No review with this id exists. | `DELETE /admin/reviews/{review_id}/reply`; `GET /admin/reviews/{review_id}`; `PATCH /admin/reviews/{review_id}`; `PATCH /reviews/{review_id}`; `POST /admin/reviews/{review_id}/moderate`; `PUT /admin/reviews/{review_id}/reply` |
| `review_target_not_found` | 404 | Nothing to review here: no delivered order contains this product for this customer | `POST /reviews` |
| `inject_customer_deleted` | 409 | The account was deleted | `POST /admin/reviews/inject` |
| `inject_order_not_delivered` | 409 | The order has not been delivered | `POST /admin/reviews/inject` |
| `inject_order_not_eligible` | 409 | The order was cancelled or refunded | `POST /admin/reviews/inject` |
| `inject_review_exists` | 409 | The customer already reviewed this product | `POST /admin/reviews/inject` |
| `review_edit_used` | 409 | The one edit was already spent. Show: contact support | `PATCH /reviews/{review_id}` |
| `review_edit_window_closed` | 409 | More than 14 days since the review was written | `PATCH /reviews/{review_id}` |
| `review_exists` | 409 | The customer already reviewed this product (one per customer per product, however many times it was bought) | `POST /reviews` |
| `review_invalid_transition` | 409 | The review's current status cannot move to the requested one (`meta.from` and `meta.to` name the two statuses). | `POST /admin/reviews/{review_id}/moderate` |
| `review_not_editable` | 409 | The review is `hidden`, or was recorded by staff | `PATCH /reviews/{review_id}` |
| `review_order_not_eligible` | 409 | The order was cancelled or refunded | `POST /reviews` |
| `review_window_closed` | 409 | The latest delivery of this product was more than 60 days ago | `POST /reviews` |
| `validation_error` | 422 | A field failed validation. | `POST /reviews` |

## Changelog

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22 NON-BREAKING

**Added**
- The whole domain: `GET /reviews/requests`, `GET /reviews/mine`, `POST /reviews`, `POST /reviews/bulk`, `PATCH /reviews/{id}`, `GET /reviews/products/{handle}`, and the `/admin/reviews` routes.
- Catalog: product responses carry `rating_avg` and `rating_count`; search accepts `min_rating` and `sort=rating` (catalog.md).
- Email: `review_request`, `review_reminder`, `review_thanks` (the `reviews` switch) and `review_added` (always sent); see notify.md.

**Frontend Migration**
- Show a "write a review" prompt from `GET /reviews/requests`; hide it when `total` is 0.
- Use `can_edit` and `edit_used` from `GET /reviews/mine` to drive the edit button and the "contact support" message.
- Show `rating_avg` as "no reviews yet" when it is null.

### 2026-10-23 NON-BREAKING

**Fixed**
- `GET /reviews/requests`: a product bought as more than one line of the same order (two sizes or colours) was listed once per line, with the same `product_id` repeated inside the order's `items`, and `total` counted the lines. It is now listed once per order, and `total` and the pages count products, as documented. The review-request and reminder emails list each product once for the same reason (notify.md).

**Frontend Migration**
- None required. Anything keyed by `product_id` inside one order's `items` can no longer see a repeat. A page that was already deduplicating can keep doing so.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Admin routes

All under `/api/v1/admin/reviews`; each change is recorded in the audit log.
