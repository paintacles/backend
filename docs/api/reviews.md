# Reviews API

## Overview

Reviews let a verified buyer rate and describe a product they received. The storefront uses this domain
for the "write a review" prompts after delivery, the customer's own review list, the review section on
a product page, and the moderation screens in the admin console. Only people who bought the product,
and only for 60 days after it was delivered, can review it. Every review is checked before it is shown,
and only approved reviews are public or counted in a product's average.

## Base URL

```
/api/v1/reviews          customers and visitors
/api/v1/admin/reviews    staff
```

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

### GET /requests

Lists the products the customer can still review, grouped by order, so the storefront can show what is waiting and how long is left.

**Request**

| Query | Type | Default | Notes |
|-------|------|---------|-------|
| `page` | integer | 1 | 1-indexed |
| `page_size` | integer | 20 (max 100) | Counts products, not orders; an order can continue on the next page |

**Response**

```json
{
  "items": [
    {
      "order_id": "uuid",
      "order_number": "P-3A53AA29DA",
      "bulk_checkout": true,
      "items": [
        {
          "product_id": "uuid",
          "product_handle": "sunset-tee-ab12cd",
          "product_title": "Sunset Tee",
          "image_url": "https://cdn.example.com/a-320.webp",
          "expires_at": "2026-12-20T10:00:00Z",
          "days_left": 49
        }
      ]
    }
  ],
  "total": 1, "page": 1, "page_size": 20, "pages": 1
}
```

Products already reviewed, orders that were cancelled or refunded, and products whose 60 days have
passed are not listed. `days_left` is whole days, rounded down; use `expires_at` for the exact time.
`bulk_checkout` is true when the order held more than one product.

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | Always, including an empty list |
| `401 Unauthorized` | Missing or expired token |

### GET /mine

Lists the customer's own reviews in every status, newest first, with what they can still do.

**Request**: the same `page` and `page_size` as above.

**Response**

```json
{
  "items": [
    {
      "id": "uuid",
      "product_id": "uuid",
      "product_title": "Sunset Tee",
      "product_handle": "sunset-tee-ab12cd",
      "rating": 4,
      "title": "Lovely",
      "body": "Printed beautifully and arrived well packed.",
      "status": "pending",
      "bulk_checkout": false,
      "submitted_at": "2026-10-22T10:00:00Z",
      "can_edit": true,
      "edit_used": false,
      "edit_until": "2026-11-05T10:00:00Z",
      "store_reply": null,
      "store_reply_at": null
    }
  ],
  "total": 1, "page": 1, "page_size": 20, "pages": 1
}
```

| Field | Type | Notes |
|-------|------|-------|
| `status` | enum | `pending`, `approved`, `rejected` or `hidden`. Show `pending` as "waiting for a quick check". Do not explain a `rejected` or `hidden` review beyond "not shown"; support handles questions |
| `can_edit` | boolean | True while the one edit is unused, inside `edit_until`, and the review is not `hidden`. Use it to show or hide the edit button |
| `edit_used` | boolean | True once the edit was spent. After that, tell the customer to contact support |
| `edit_until` | ISO 8601 UTC | 14 days after submitting |
| `store_reply` | string \| null | The shop's public answer; shown to the customer even while the review is not approved |

**Status Codes**: `200 OK`, `401 Unauthorized`.

### POST /

Creates one review for a product from a delivered order; it starts `pending` and the customer gets a thank-you email.

**Request**

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `product_id` | UUID string | Yes | A product the customer received | The window is found from the delivery; the order is never sent |
| `rating` | integer | Yes | 1 to 5 | |
| `title` | string | No | Up to 120 chars | An empty string is stored as no title |
| `body` | string | Yes | 10 to 2000 chars | Surrounding spaces are trimmed |

Any other key (for example `photos`) is `422`. Reviews have no photos.

```json
{"product_id": "uuid", "rating": 4, "title": "Lovely", "body": "Printed beautifully and arrived well packed."}
```

**Response**: one review as in `GET /mine`, `status: "pending"`, `can_edit: true`.

The name shown with the review is the first name and the first letter of the last name ("Ada L."), or
"Verified buyer" when the customer has no name. Reviews that contain a link or a blocked word are still
accepted as `pending`; they are only marked for a closer look by staff, and the customer is not told.

**Status Codes**

| Code | When |
|------|------|
| `201 Created` | Stored as `pending` |
| `401 Unauthorized` | Missing or expired token |
| `404 Not Found` | The customer never received this product, or it is someone else's order |
| `409 Conflict` | See error codes |
| `422 Unprocessable Entity` | A field is outside its limits or an unknown field was sent |
| `429 Too Many Requests` | More than 10 writes a minute |

**Error Codes**

| Code | HTTP | When |
|------|------|------|
| `review_target_not_found` | 404 | Nothing to review here: no delivered order contains this product for this customer |
| `review_exists` | 409 | The customer already reviewed this product (one per customer per product, however many times it was bought) |
| `review_window_closed` | 409 | The latest delivery of this product was more than 60 days ago |
| `review_order_not_eligible` | 409 | The order was cancelled or refunded |
| `validation_error` | 422 | `field` names the failing field |

### POST /bulk

Reviews several products of one order in one call; each is stored as its own review, and one failing does not stop the others.

**Request**

| Field | Type | Required | Constraints | Notes |
|-------|------|----------|-------------|-------|
| `order_id` | UUID string | Yes | The customer's own delivered order | |
| `reviews` | array | Yes | 1 to 20 entries | Each entry has the fields of `POST /`. A product may appear once: a repeat is `422` |

**Response**

```json
{
  "order_id": "uuid",
  "items": [
    {"product_id": "uuid", "result": "created", "review": {"id": "uuid", "status": "pending"}},
    {"product_id": "uuid", "result": "review_exists", "review": null}
  ]
}
```

`result` is `created` or the error code that stopped that product (`review_exists`,
`review_window_closed`, `review_order_not_eligible`, `review_target_not_found`). Reviews stored this
way have `bulk_checkout: true` when the order held more than one product. One thank-you email is sent
for the whole call.

**Status Codes**: `200 OK` (read each `result`), `401`, `404 review_target_not_found` (the order is not the customer's), `422`, `429`.

### PATCH /{review_id}

Edits the customer's own review, once, within 14 days of writing it; the edit sends the review back to the quick check.

**Request**: send at least one of `rating` (1 to 5), `title` (empty string clears it), `body` (10 to 2000 chars). `rating` and `body` cannot be cleared. Unsent fields keep their value.

```json
{"rating": 5, "body": "Even better after a wash."}
```

**Response**: the review as in `GET /mine`, with `status: "pending"` (an approved or rejected review is
re-checked), `edit_used: true`, `can_edit: false`. Until it is approved again an approved review is not
shown on the product page and no longer counts in its average.

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | Edited |
| `404 Not Found` | Not the customer's review |
| `409 Conflict` | See error codes |
| `422 Unprocessable Entity` | Nothing to change, or a field outside its limits |
| `429 Too Many Requests` | Too many writes |

**Error Codes**

| Code | HTTP | When |
|------|------|------|
| `review_not_found` | 404 | No such review for this customer |
| `review_edit_used` | 409 | The one edit was already spent. Show: contact support |
| `review_edit_window_closed` | 409 | More than 14 days since the review was written |
| `review_not_editable` | 409 | The review is `hidden`, or was recorded by staff |

### GET /products/{handle}

Lists the approved reviews of a live product with its average and the count per star; public, no sign-in.

**Request**

| Query | Type | Default | Notes |
|-------|------|---------|-------|
| `sort` | `newest` \| `highest` \| `lowest` | `newest` | |
| `page`, `page_size` | integer | 1, 20 (max 100) | |

`{handle}` is the product's `handle` from the catalog.

**Response**

```json
{
  "items": [
    {
      "author_name": "Ada L.",
      "rating": 5,
      "title": "Lovely",
      "body": "Printed beautifully and arrived well packed.",
      "submitted_at": "2026-10-22T10:00:00Z",
      "verified_buyer": true,
      "store_reply": "Thank you, we passed this on to the print team.",
      "store_reply_at": "2026-10-23T09:00:00Z"
    }
  ],
  "total": 12, "page": 1, "page_size": 20, "pages": 1,
  "rating_avg": 4.67,
  "rating_count": 12,
  "breakdown": {"1": 0, "2": 1, "3": 0, "4": 3, "5": 8}
}
```

`rating_avg` is null while `rating_count` is 0. `breakdown` counts approved reviews per star and always
adds up to `rating_count`. Nothing that identifies the customer or the order is returned.

**Status Codes**: `200 OK`, `404 product_not_found` (no such handle, or the product is not live), `422`.

## Admin routes

All under `/api/v1/admin/reviews`; each change is recorded in the audit log.

### GET /admin/reviews

The moderation queue: pending reviews first (oldest waiting at the top), then the rest newest first. Every review is here whatever its status.

**Request**

| Query | Type | Notes |
|-------|------|-------|
| `status_filter` | `pending` \| `approved` \| `rejected` \| `hidden` | |
| `flagged` | boolean | True: only reviews the link or blocked-word check marked |
| `product_id` | UUID | |
| `source` | `customer` \| `admin_entered` | |
| `bulk_checkout` | boolean | |
| `since`, `until` | ISO 8601 | On `submitted_at` |
| `page`, `page_size` | integer | |

**Response**: a page of `{id, product_id, product_title, customer_id, order_id, order_number, author_name, rating, title, body, status, source, bulk_checkout, flag_reasons, submitted_at, edit_count, moderated_at, moderated_by, store_reply, store_reply_at, store_reply_by, anonymized}`.
`flag_reasons` holds any of `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`; flags only help the moderator and never decide.
`anonymized` is true after the customer deleted their account (the name reads "Verified buyer").

**Status Codes**: `200`, `401`, `403`, `422`.

### GET /admin/reviews/{review_id}

One review with its full history.

**Response**: the fields above plus `events`, oldest first: `{kind, from_status, to_status, actor, note, created_at}`. `kind` is `created`, `status`, `edit` (the customer's), `admin_edit`, `reply`, `reply_cleared` or `injected`; the history is append-only.

**Status Codes**: `200`, `401`, `403`, `404 review_not_found`.

### POST /admin/reviews/{review_id}/moderate

Moves a review to another status; the history keeps who and why.

**Request**: `{"to_status": "approved" | "rejected" | "hidden" | "pending", "note": "optional, up to 500 chars"}`

Allowed moves: `pending` to `approved` or `rejected`; `approved` to `hidden` or `pending`; `rejected` to
`approved` or `pending`; `hidden` to `approved`. Only `approved` reviews are public and counted.

**Response**: the detail view. **Status Codes**: `200`, `404 review_not_found`, `409 review_invalid_transition` (`meta.from`, `meta.to`), `422`.

### PUT /admin/reviews/{review_id}/reply and DELETE /admin/reviews/{review_id}/reply

Sets or removes the shop's public answer (1 to 1000 chars), shown under the review once it is public.
`PUT` returns the detail view (`200`); `DELETE` returns `204`. `404 review_not_found`.

### PATCH /admin/reviews/{review_id}

Corrects stars, title or text at any time. Needs `note` (3 to 500 chars). It does not use up the customer's own edit and does not change the status; an approved review keeps counting under its corrected stars.

**Request**: `{"rating"?, "title"?, "body"?, "note": "customer asked by email"}`. **Response**: detail view. **Status Codes**: `200`, `404`, `422`.

### POST /admin/reviews/inject

Records a review the customer sent by email, tied to a real delivered order item.

**Request**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `order_item_id` | UUID | Yes | Must be a delivered, not cancelled or refunded item of a live account |
| `rating`, `title`, `body` | | Yes (`title` no) | Same limits as `POST /` |
| `status` | `approved` \| `pending` | No (default `approved`) | |
| `note` | string | Yes | 3 to 500 chars: where the email came from |
| `customer_consented` | `true` | Yes | The admin confirms the customer agreed to publish it under their name. Anything else is `422` |

The 60 day window does not apply. The review has `source: "admin_entered"`, the customer is told by email (that notice is always sent), and they cannot write another review of that product.

**Response**: detail view, `201 Created`.

| Code | HTTP | When |
|------|------|------|
| `inject_order_item_not_found` | 404 | No such order item |
| `inject_order_not_delivered` | 409 | The order has not been delivered |
| `inject_order_not_eligible` | 409 | The order was cancelled or refunded |
| `inject_customer_deleted` | 409 | The account was deleted |
| `inject_review_exists` | 409 | The customer already reviewed this product |

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired`, `token_invalid` | 401 | Re-authenticate |
| `rate_limited` | 429 | Over 10 writes a minute. Respect `Retry-After` |
| `validation_error` | 422 | `field` names the failing field |
| `internal_error` | 500 | Do not retry automatically |

## Changelog

### 2026-10-22 NON-BREAKING

**Added**
- The whole domain: `GET /reviews/requests`, `GET /reviews/mine`, `POST /reviews`, `POST /reviews/bulk`, `PATCH /reviews/{id}`, `GET /reviews/products/{handle}`, and the `/admin/reviews` routes.
- Catalog: product responses carry `rating_avg` and `rating_count`; search accepts `min_rating` and `sort=rating` (catalog.md).
- Email: `review_request`, `review_reminder`, `review_thanks` (the `reviews` switch) and `review_added` (always sent); see notify.md.

**Frontend Migration**
- Show a "write a review" prompt from `GET /reviews/requests`; hide it when `total` is 0.
- Use `can_edit` and `edit_used` from `GET /reviews/mine` to drive the edit button and the "contact support" message.
- Show `rating_avg` as "no reviews yet" when it is null.
