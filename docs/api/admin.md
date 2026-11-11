# Admin Console API

## Overview

The Admin Console domain is where staff act on the shop: the review queue of things that need a person, order overrides and cancellations, Printify sync, currency rates, customer support actions, the dashboard, and the health of background jobs. The admin console is the only client. Every write needs a `reason` of at least 10 characters and `confirmed: true`, needs a live admin session (see `docs/api/admin-auth.md`), and leaves an actor-attributed record, because there is no quiet admin path.

## Base URL

```
/api/v1/admin
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

29 route(s) need an admin access token (from `POST /api/v1/admin/auth/login`). Admin requests can also be refused by the network allowlist.

Every route states its requirement in its **Access** line. A missing, expired or invalid token returns `401`; a valid token of the wrong kind returns `403 forbidden_role`. Codes are listed under Domain-Wide Codes.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | Yes (token routes) | `Bearer <access_token>`. See Authentication. |
| `Content-Type` | Yes (routes with a body) | `application/json` unless the route says otherwise. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### GET /orders

Find orders.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `status_filter` | string \| null | No | - | Only orders in this status: `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled` or `refunded`. Anything else is `422 invalid_status`. |
| `kind` | string \| null | No | - | Only orders of this kind: `standard` or `bulk`. Anything else is `422 invalid_kind`. |
| `email` | string \| null | No | - | Customer email prefix. |
| `number` | string \| null | No | - | Order number prefix. |
| `since` | ISO 8601 UTC string \| null | No | - | Only orders created at or after this time (ISO 8601). |
| `until` | ISO 8601 UTC string \| null | No | - | Only orders created before this time (ISO 8601). |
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
      "status": "paid",
      "kind": "standard",
      "currency": "USD",
      "total_minor": 3000,
      "customer_id": "550e8400-e29b-41d4-a716-446655440000",
      "customer_email": "customer@example.com",
      "fulfillment_release_at": "2026-10-20T12:00:00Z",
      "is_gift": true,
      "gift_recipient_email": "t***@example.com",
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
| `items[].order_number` | string | Human-readable order number shown to the customer. |
| `items[].status` | string | `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled` or `refunded`. |
| `items[].kind` | string | `standard`, or `bulk` for an admin-created order of 20 or more units. |
| `items[].currency` | string | ISO 4217 currency code. |
| `items[].total_minor` | integer | Amount in minor currency units (cents). |
| `items[].customer_id` | UUID string | Identifier of the customer. |
| `items[].customer_email` | string | The customer's email. |
| `items[].fulfillment_release_at` | ISO 8601 UTC string \| null | When the production hold ends and the order goes to print on its own; null when no hold applies. |
| `items[].is_gift` | boolean | True when the customer marked the order as a gift. |
| `items[].gift_recipient_email` | string \| null | The gift recipient's email, masked (`t***@example.com`); null when none was given. The message is on the order detail only. |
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
| `422` | The `status_filter` value is not one of the order statuses, or `kind` is not `standard` or `bulk` |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_kind` | 422 | `kind` | - | The `kind` value is not `standard` or `bulk`. |
| `invalid_status` | 422 | `status_filter` | - | The `status_filter` value is not one of the order statuses. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /orders/{order_id}

The whole order.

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
  "order_number": "PT-1001",
  "status": "paid",
  "currency": "USD",
  "total_minor": 3000,
  "provider": "printify",
  "fulfillment_release_at": "2026-10-20T12:00:00Z",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_email": "customer@example.com",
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
  "gift": {
    "is_gift": true,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "t***@example.com"
  },
  "awaiting_owner": false,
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
    "discount_limited": false,
    "provider": "printify",
    "provider_rationale": "preferred provider covers every line",
    "shipping_quote": {
      "source": "printify",
      "quoted_usd_minor": 500
    }
  },
  "items": [
    {
      "sku": "POSTER-18X24",
      "title": "Sunset over hills",
      "quantity": 1,
      "unit_minor": 2500,
      "cost_minor": 1200,
      "cost_currency": "USD"
    }
  ],
  "events": [
    {
      "kind": "paid",
      "amount_minor": 2500,
      "actor": "system:payments",
      "meta": {},
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "payments": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "confirmed",
      "amount_minor": 2500,
      "currency": "USD",
      "provider": "flutterwave",
      "provider_ref": "chg_Ab12Cd34",
      "failure_code": null,
      "created_at": "2026-10-20T12:00:00Z",
      "manual_refunds": []
    }
  ],
  "refund_requests": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "payment_id": "550e8400-e29b-41d4-a716-446655440000",
      "amount_minor": 2500,
      "reason": "defect",
      "status": "requested",
      "requested_by": "customer:550e8400-e29b-41d4-a716-446655440000",
      "decided_by": null,
      "created_at": "2026-10-20T12:00:00Z"
    }
  ],
  "shipment": {
    "status": "shipped",
    "provider": "printify",
    "provider_order_id": "5a9c8f2e1d",
    "carrier": "UPS",
    "tracking_number": "1Z999AA10123456784",
    "tracking_url": "https://carrier.example/track/1Z999AA10123456784"
  },
  "invoice_number": "INV-2026-000042",
  "created_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `order_number` | string | Human-readable order number. |
| `status` | string | `pending_payment`, `paid`, `routed`, `fulfilled`, `cancelled` or `refunded`. |
| `currency` | string | ISO 4217 currency code. |
| `total_minor` | integer | Amount in minor currency units (cents). |
| `provider` | string | The print provider the order was routed to (`printify` or `printful`). |
| `fulfillment_release_at` | ISO 8601 UTC string \| null | When the production hold ends; null when no hold applies. |
| `customer_id` | UUID string | Identifier of the customer. |
| `customer_email` | string | The customer's email. |
| `shipping_address` | object | The delivery address frozen at checkout: `first_name`, `last_name`, `line1`, `line2`, `city`, `province`, `postal_code`, `country` and, where the caller may see it, `phone`. |
| `gift` | object | The gift details the customer set: copy `message` and `recipient_name` into the provider's dashboard by hand. Always present. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message (max 200 characters, cleaned of control characters, may contain line breaks). |
| `gift.recipient_name` | string \| null | Who the gift is for. |
| `gift.recipient_email` | string \| null | Masked, always. Staff never see the whole address. |
| `kind` | string | `standard`, or `bulk` for an admin-created order of 20 or more units. |
| `bulk` | object \| null | Present for any admin-created order (bulk or standard), null otherwise. See below. |
| `awaiting_owner` | boolean | True for a paid gift order past its refund hold that has not been sent to print yet: the owner's cue to type the message into Printify and send it. |
| `price_breakdown` | object | How the total was computed, frozen at checkout: `lines`, `subtotal_minor`, `discount_minor`, `discount_reason`, `shipping_minor`, `shipping_rule`, `tax_minor`, `tax_rule`, `total_minor`, `currency`, `fx` (rate used, null for USD), `promotion`, `discount_limited`. |
| `items` | array of object | The order lines with the provider cost. |
| `items[].sku` | string | Stock keeping unit of the variant. |
| `items[].title` | string | Product and variant title at the time of purchase. |
| `items[].quantity` | integer | Number of units. |
| `items[].unit_minor` | integer | Price of one unit in minor currency units. |
| `items[].cost_minor` | integer \| null | What the provider charges for this unit; null until known. |
| `items[].cost_currency` | string \| null | Currency of `cost_minor`; null until known. |
| `events` | array of object | The whole append-only ledger with actors. |
| `events[].kind` | string | `created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded` or `adjustment`. |
| `events[].amount_minor` | integer \| null | Amount in minor currency units (cents). |
| `events[].actor` | string | Who did it: `customer:<id>`, `admin:<id>`, `provider:<name>` or `system:<job>`. |
| `events[].meta` | object | Extra detail for the event; the keys depend on `kind`. |
| `events[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `payments` | array of object | Every payment attempt. |
| `payments[].id` | UUID string | Stable identifier. |
| `payments[].status` | string | `pending`, `requires_action`, `confirmed`, `failed`, `refunded` or `partially_refunded`. |
| `payments[].amount_minor` | integer | Amount in minor currency units (cents). |
| `payments[].currency` | string | ISO 4217 currency code. |
| `payments[].provider` | string | Payment gateway name. |
| `payments[].provider_ref` | string \| null | The gateway's reference; null before a charge exists. |
| `payments[].failure_code` | string \| null | Short machine code when the payment failed, else null. |
| `payments[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `payments[].manual_refunds[]` | array of object | Refunds on an offline payment, which the owner sends by hand: `id` (the refund transaction, the id for `POST /payments/admin/refunds/{transaction_id}/manual-sent`), `amount_minor`, `status` (`pending` until the owner confirms, then `succeeded`) and `created_at`. Empty for card payments. |
| `refund_requests` | array of object | Refund requests on the order's payments. |
| `refund_requests[].id` | UUID string | Stable identifier. |
| `refund_requests[].payment_id` | UUID string | Identifier of the payment. |
| `refund_requests[].amount_minor` | integer | Amount in minor currency units (cents). |
| `refund_requests[].reason` | string | `defect`, `lost`, `preference` or `cancel_pre_production`. |
| `refund_requests[].status` | string | `requested`, `approved`, `rejected` or `cancelled`. |
| `refund_requests[].requested_by` | string | Who asked: a customer id or an admin id. |
| `refund_requests[].decided_by` | string \| null | The admin who decided; null while open. |
| `refund_requests[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `shipment` | object \| null | Fulfillment details; null before the order is routed. |
| `shipment.status` | string | `created`, `routed`, `fulfilled`, `shipped`, `delivered` or `cancelled`. |
| `shipment.provider` | string | Print provider. |
| `shipment.provider_order_id` | string | Identifier of the provider order. |
| `shipment.carrier` | string \| null | Carrier name; null until shipped. |
| `shipment.tracking_number` | string \| null | Null until shipped. |
| `shipment.tracking_url` | string \| null | Null until shipped. |
| `invoice_number` | string \| null | Invoice number once one exists, else null. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |

`bulk` (admin-created orders only; nothing in it ever reaches a customer):

| Field | Type | Notes |
|---|---|---|
| `bulk.created_by` | string \| null | The admin who created it (`admin:<id>`). |
| `bulk.cost_unit_usd_minor` | object | Catalog cost per unit, keyed by SKU, in USD minor units. |
| `bulk.regular_unit_usd_minor` | object | Regular catalog price per unit, keyed by SKU. |
| `bulk.set_unit_usd_minor` | object | The price the admin set per unit, keyed by SKU. |
| `bulk.floor` | object \| null | The floor the order was priced against, as in `POST /orders/bulk/quote`. |
| `bulk.tax_estimate_percent` | string \| null | The estimated tax percentage on cost that the floor used. |
| `bulk.print_provider_id` | string \| null | The print provider that makes it. |
| `bulk.expect_shipping_discount` | boolean | Whether a shipping discount was expected. |
| `bulk.threshold` | integer \| null | The bulk threshold (units) when it was created. |
| `bulk.shipping_source` | string \| null | `live`, `recent` or `saved_rates`. |
| `bulk.pay_url` | string \| null | The buyer's pay link, only while the order is `pending_payment`. |
| `bulk.retire_on` | ISO 8601 UTC string \| null | When the event product and the stored design file addresses will be deleted: `BULK_RETIRE_AFTER_DAYS` days after the order is fulfilled or cancelled. Null until then, and after retirement. |
| `bulk.retired_at` | ISO 8601 UTC string \| null | When they were deleted. |
| `bulk.observed` | object \| null | Once the order is sent to print, what the provider actually charged: `shipping_quoted`, `shipping_charged`, `shipping_discount_applied`, `product_cost_catalog`, `product_cost_charged`, `product_discount_applied` and `tax_charged`. A figure the provider did not return is null. Use `tax_charged` to correct `BULK_COST_TAX_PERCENT`. |
| `bulk.offline_payment` | object \| null | Once an owner records an offline payment: `method`, `reference`, `recorded_by`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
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

**Notes**

Unlike the customer view this shows the routing provider and rationale, the full price breakdown, the whole event ledger with actors, payments, refund requests and the shipment. Reading it discloses the recipient's phone, and that read is logged against the customer.

### POST /orders/{order_id}/cancel

Cancel an unpaid or paid-but-not-yet-printing order; a paid one is refunded in full automatically.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "order_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "cancelled"
}
```

| Field | Type | Notes |
|---|---|---|
| `order_id` | UUID string | The order that was cancelled. |
| `status` | string | Always `cancelled`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`); The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed) |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `order_in_production` | 409 | null | - | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`). |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /orders/bulk/quote

Price an order for a buyer and show the floor, writing nothing. Lines without a price are priced at their regular price, so the headroom can be read before choosing prices.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | The buyer. They must already have an account (find them with `GET /customers`). A missing or deleted customer is `404 customer_not_found`. |
| `lines` | array of object | Yes | 1 to 50 items; each variant at most once | What to sell. |
| `lines[].variant_id` | UUID string | Yes | - | A variant of an event product. The product may be a draft: the builder judges it without the storefront's "must be live" rule. An archived product is refused. |
| `lines[].quantity` | integer | Yes | 1 to 10000 | Units of this variant. |
| `lines[].unit_price_usd_minor` | integer \| null | No | 1 to 100000000 | What one unit sells for, in USD minor units. Omit it on a quote and the line is priced at its regular price. |
| `address_id` | UUID string \| null | One of the two | - | One of the buyer's saved addresses. Send exactly one of `address_id` or `shipping_address`. |
| `shipping_address` | object \| null | One of the two | The `AddressCreate` shape of `POST /customers/me/addresses` | A one-off address. It is not saved to the buyer's account. |
| `currency` | string \| null | No | 3 letters | The buyer's currency. Defaults to their preferred currency. Prices are always entered in USD; the stored exchange rate converts them. |

**Example**

```json
{
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "lines": [
    { "variant_id": "550e8400-e29b-41d4-a716-446655440001", "quantity": 20, "unit_price_usd_minor": 2500 }
  ],
  "address_id": "550e8400-e29b-41d4-a716-446655440002",
  "currency": "USD"
}
```

**Response**

`200` `application/json`

```json
{
  "kind": "bulk",
  "currency": "USD",
  "lines": [
    {
      "variant_id": "550e8400-e29b-41d4-a716-446655440001",
      "sku": "EVT-REUNION-M",
      "title": "Reunion Tee, M",
      "quantity": 20,
      "cost_unit_usd_minor": 1913,
      "regular_unit_usd_minor": 2999,
      "set_unit_usd_minor": 2500,
      "unit_minor": 2500,
      "line_total_minor": 50000
    }
  ],
  "subtotal_minor": 50000,
  "shipping_minor": 2424,
  "tax_minor": 0,
  "total_minor": 52424,
  "regular_subtotal_minor": 59980,
  "you_save_minor": 9980,
  "floor": {
    "cost_usd_minor": 38260,
    "provider_shipping_usd_minor": 2020,
    "tax_allowance_usd_minor": 2296,
    "total_usd_minor": 42576,
    "shipping_charged_usd_minor": 2424,
    "min_items_usd_minor": 40152,
    "headroom_usd_minor": 9848
  },
  "shipping_source": "live",
  "expectation": { "shipping_discount_expected": true, "product_discount": "unknown" }
}
```

| Field | Type | Notes |
|---|---|---|
| `kind` | string | `bulk` from `BULK_MIN_UNITS` (20) units in the order, else `standard`. |
| `currency` | string | The currency of the amounts below. |
| `lines[]` | array of object | One per requested line: `variant_id`, `sku`, `title`, `quantity`; `cost_unit_usd_minor` (what the provider charges us for one unit), `regular_unit_usd_minor` (the variant's catalog price), `set_unit_usd_minor` (the price used for this line); `unit_minor` and `line_total_minor` in the buyer's currency. |
| `subtotal_minor` | integer | The items, in the buyer's currency. |
| `shipping_minor` | integer | What the buyer pays for shipping: the provider's price for exactly this order plus the shipping markup. Free shipping never applies to these orders. |
| `tax_minor` | integer | The buyer's tax, computed as at checkout. |
| `total_minor` | integer | What the buyer would pay. |
| `regular_subtotal_minor` | integer | The same items at regular prices, in the buyer's currency. |
| `you_save_minor` | integer | `regular_subtotal_minor` minus `subtotal_minor`, never below 0. This is what the buyer is shown as their saving. |
| `floor` | object | The least the items may total, in USD minor units (see below). |
| `shipping_source` | string | `live` (the provider answered for this order), `recent` (the same question was answered live moments ago) or `saved_rates` (the provider could not be asked and its published rates were used, which carry no bulk discount). Creating a bulk order from `saved_rates` is refused; retry the quote. |
| `expectation` | object | `shipping_discount_expected` (true only for a bulk order to the US, Canada or Germany) and `product_discount` (always `"unknown"`: it is only visible on a real order). Admin information, never shown to the buyer. |

`floor` fields, all USD minor units: `cost_usd_minor` (the lines at catalog cost), `provider_shipping_usd_minor` (the provider's shipping for this exact order, already discounted from 20 units when the quote is live), `tax_allowance_usd_minor` (an estimate of the tax the provider charges on the cost, `BULK_COST_TAX_PERCENT`, rounded up), `total_usd_minor` (the three added), `shipping_charged_usd_minor` (what the buyer pays for shipping), `min_items_usd_minor` (the least the items may total: `total` minus the shipping charged, and always more than the cost) and `headroom_usd_minor` (how far above the floor the current prices are; negative means below it).

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | The customer, a variant or the saved address does not exist |
| `409` | A line cannot be sold right now (retired, out of stock, not priced, or its currency has no fresh rate) |
| `422` | The request is invalid, or the order breaks a bulk rule (see Error Codes) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Shipping could not be priced right now; retry |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `customer_not_found` | 404 | null | - | The customer does not exist or was deleted. |
| `variant_not_found` | 404 | null | `variant_id` is not in the body | A variant does not exist. |
| `address_not_found` | 404 | null | - | The saved address is not one of the buyer's. |
| `variant_unavailable` | 409 | null | `variant_id`, `reason` | The variant cannot be sold (`retired`, `out_of_stock`, `not_priced`, `not_listed` or `currency_unavailable`). |
| `cost_unknown` | 422 | null | `variant_id` | A line has no known cost, so no floor can be computed. |
| `product_archived` | 422 | null | `variant_id` | The product is archived. |
| `mixed_print_providers` | 422 | null | - | A bulk order must come from one print provider. |
| `print_provider_unknown` | 422 | null | - | A line's variant map does not say which print provider makes it. |
| `print_provider_blocked` | 422 | null | `print_provider_id` | The print provider is not allowed for bulk orders (`BULK_BLOCKED_PRINT_PROVIDER_IDS`, by default Printify Choice, id `99`). |
| `bulk_requires_printify` | 422 | null | - | A bulk order needs the Printify provider. |
| `bulk_quantity` | 422 | null | `min`, `max` | A bulk order holds `BULK_MIN_UNITS` to `BULK_MAX_UNITS` units. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not supported. |
| `destination_not_served` | 422 | null | - | The items cannot be shipped to that country. |
| `shipping_unavailable` | 503 | null | - | Shipping could not be priced. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation (including both or neither of `address_id` and `shipping_address`, and a variant listed twice) |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /orders/bulk

Create an order for a buyer, who then pays it from their own account (the pay link is in the response). The same builder makes single and bulk orders; from `BULK_MIN_UNITS` units the order is `bulk` and the bulk rules apply.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Header: `Idempotency-Key` (required). The same key returns the same order and writes nothing more.

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | The buyer. They must already have an account (find them with `GET /customers`). A missing or deleted customer is `404 customer_not_found`. |
| `lines` | array of object | Yes | 1 to 50 items; each variant at most once | What to sell. |
| `lines[].variant_id` | UUID string | Yes | - | A variant of an event product. The product may be a draft: the builder judges it without the storefront's "must be live" rule. An archived product is refused. |
| `lines[].quantity` | integer | Yes | 1 to 10000 | Units of this variant. |
| `lines[].unit_price_usd_minor` | integer \| null | Yes | 1 to 100000000 | What one unit sells for, in USD minor units. Required here. The items must total at least the floor of the quote (`floor.min_items_usd_minor`), or the order is refused with `price_below_floor`. |
| `address_id` | UUID string \| null | One of the two | - | One of the buyer's saved addresses. Send exactly one of `address_id` or `shipping_address`. |
| `shipping_address` | object \| null | One of the two | The `AddressCreate` shape of `POST /customers/me/addresses` | A one-off address. It is not saved to the buyer's account. |
| `currency` | string \| null | No | 3 letters | The buyer's currency. Defaults to their preferred currency. Prices are always entered in USD; the stored exchange rate converts them. |
| `notify_buyer` | boolean | No | Default `true` | Send the buyer the "your order is ready for payment" email. Turn it off when you will send the link yourself or record an offline payment at once. |

The price, shipping, tax and floor are computed by the server. No request field can move them.

**Example**

```json
{
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "lines": [
    { "variant_id": "550e8400-e29b-41d4-a716-446655440001", "quantity": 20, "unit_price_usd_minor": 2500 }
  ],
  "address_id": "550e8400-e29b-41d4-a716-446655440002",
  "notify_buyer": true
}
```

**Response**

`201` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "order_number": "P-3F9A12BC",
  "status": "pending_payment",
  "kind": "bulk",
  "customer_id": "550e8400-e29b-41d4-a716-446655440000",
  "currency": "USD",
  "total_minor": 52424,
  "pay_url": "https://shop.example.com/orders/550e8400-e29b-41d4-a716-446655440000"
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | The order. |
| `order_number` | string | Human-readable order number. |
| `status` | string | Always `pending_payment` for a new order. |
| `kind` | string | `bulk` or `standard`. |
| `customer_id` | UUID string | The buyer. |
| `currency` | string | The order's currency. |
| `total_minor` | integer | What the buyer pays. |
| `pay_url` | string | The buyer's own order page, where they pay. Send it to them if you like. Only the buyer, signed in, can open it. |

This is deliberately not the order detail: that read discloses the recipient's phone and is logged, which creating an order must not do. Open `GET /orders/{order_id}` afterwards if you need more.

**Status Codes**

| Code | When |
|---|---|
| `201` | Created (a replayed `Idempotency-Key` returns the same order, also `201`) |
| `400` | The `Idempotency-Key` header is missing |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | The customer, a variant or the saved address does not exist |
| `409` | A line cannot be sold right now |
| `422` | The request is invalid, the prices are below the floor, or the order breaks a bulk rule |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | Shipping could not be priced right now; retry |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes. Every code of `POST /orders/bulk/quote` can also be returned here, and:

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `idempotency_key_required` | 400 | null | - | The `Idempotency-Key` header is missing. |
| `price_below_floor` | 422 | null | `floor_minor` (the least the items may total), `items_minor` (what they total) | The items total less than the floor: cost, shipping and tax would not be covered. Raise the prices. Nothing was written. |
| `shipping_quote_not_live` | 422 | null | `source` | A bulk order's shipping came from saved rates, which carry no bulk discount and would overcharge the buyer. Try again in a moment. |
| `customer_not_found` | 404 | null | - | The customer does not exist or was deleted. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /customers/{customer_id}/sign-out

End every session of the customer (their tokens stop working at once).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | Identifier of the customer. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No customer with this id exists |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `customer_not_found` | 404 | null | - | No customer with this id exists. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /customers/{customer_id}/unlock

Lift the sign-in pause after too many wrong passwords.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | Identifier of the customer. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /customers/{customer_id}/confirm-email

Mark the customer's email confirmed (so they can check out) when they cannot use the link.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | Identifier of the customer. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /dashboard

Orders by status and paid totals per currency for the last `days` (1 to 365), plus what needs attention right now.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `days` | integer | No | Default `30` | Size of the window in days, 1 to 365. Defaults to 30. |

**Response**

`200` `application/json`

```json
{
  "window_days": 30,
  "orders_by_status": {
    "paid": 12,
    "fulfilled": 40,
    "cancelled": 3
  },
  "paid_total_minor_by_currency": {
    "USD": 125000,
    "EUR": 18000
  },
  "new_customers": 1,
  "held_orders": 1,
  "paid_awaiting_release": 1,
  "open_refund_requests": 1,
  "open_payment_reviews": 1,
  "dead_letters": 1,
  "pending_tasks": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `window_days` | integer | The `days` window used for the windowed numbers. |
| `orders_by_status` | object (map of integer) | Orders created in the window, counted per status. |
| `paid_total_minor_by_currency` | object (map of integer) | Sum of paid orders in the window, per currency, in minor units. |
| `new_customers` | integer | Customers who registered in the window. |
| `held_orders` | integer | Paid orders waiting out their production hold right now. |
| `paid_awaiting_release` | integer | Paid orders not yet sent to print. |
| `open_refund_requests` | integer | Refund requests waiting for a decision. |
| `open_payment_reviews` | integer | Captured charges waiting for an operator decision. |
| `dead_letters` | integer | Failed background tasks nobody has handled. |
| `pending_tasks` | integer | Background tasks waiting to run. A growing number with an old `oldest_pending_at` means the worker or the pull cron is not running. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | days must be 1 to 365 |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_days` | 422 | `days` | - | days must be 1 to 365. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /ops/dead-letters

Background jobs that failed and need a person (the payload is never shown).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `task` | string \| null | No | - | Only dead letters of this task name. |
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
      "task_name": "notify.send_email",
      "dedupe_key": "order_receipt:550e8400",
      "attempts": 5,
      "last_error": "provider timeout",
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
| `items[].task_name` | string | Name of the background task that failed. |
| `items[].dedupe_key` | string | Key that identifies the unit of work; one dead letter exists per key. |
| `items[].attempts` | integer | How many times it was tried. |
| `items[].last_error` | string | The last error text. Payloads are never shown. |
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

### GET /ops/outbox

Task queue health: counts by status and how long the oldest pending task has waited.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "by_status": {
    "pending": 2,
    "done": 340,
    "failed": 0
  },
  "oldest_pending_at": "2026-10-20T12:00:00Z"
}
```

| Field | Type | Notes |
|---|---|---|
| `by_status` | object (map of integer) | Task counts per status: `pending`, `claimed`, `done`, `failed`. |
| `oldest_pending_at` | ISO 8601 UTC string \| null | UTC timestamp. |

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

### POST /ops/dead-letters/{dead_letter_id}/dismiss

Marks a failed background task as handled so it leaves the dead-letter list; nothing is retried.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `dead_letter_id` | UUID string | Yes | - | Identifier of the dead letter. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /ops/dead-letters/{dead_letter_id}/replay

Queue a failed email again (e.g.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `dead_letter_id` | UUID string | Yes | - | Identifier of the dead letter. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The dead letter cannot be replayed (it is not a failed email, or it was already handled) |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `replay_unavailable` | 409 | null | - | The dead letter cannot be replayed (it is not a failed email, or it was already handled). |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /notify/suppressions

Addresses we stopped writing to after a bounce, complaint or block.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string \| null | No | - | Address prefix. |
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
      "email": "customer@example.com",
      "reason": "hard_bounce",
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
| `items[].email` | string | Email address. |
| `items[].reason` | string | `hard_bounce`, `complaint`, `blocked` or `unsubscribe`. |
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
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /notify/suppressions/{suppression_id}/lift

Allow mail to an address again, once its owner has fixed the cause.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `suppression_id` | UUID string | Yes | - | Identifier of the suppression. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No suppression with this id exists |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `suppression_not_found` | 404 | null | - | No suppression with this id exists. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /review-queue

Lists everything that needs a person (stuck payments, open claims, price drift, held and failed releases), newest first within each kind.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "items": [
    {
      "kind": "paid_unrouted",
      "order_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "detail": "Order PT-1001 is paid but has not been routed after 2 hours",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of object | The queue entries. |
| `items[].kind` | string | What needs attention: `stale_unpaid`, `paid_unrouted`, `refund_requested`, `payment_under_review`, `duplicate_charge`, `open_claim`, `fulfillment_created`, `price_drift`, `below_cost`, `held`, `gift_awaiting_owner`, `auto_release`, `auto_release_ambiguous`, `shipping_underquoted` or `queue_truncated`. |
| `items[].order_id` | UUID string \| null | The order concerned, when there is one. |
| `items[].product_id` | UUID string \| null | The product concerned, when there is one. |
| `items[].detail` | string | One line saying what is wrong. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |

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

**Notes**

Each kind shows at most 200 items, newest first; if there are more, one `queue_truncated` item says how many were left out. `price_drift` (retail differs from the provider's price) and `below_cost` (retail is at or under the provider's production cost, so every sale loses money) scan every non-archived product. `held` items are paid orders waiting out their production hold (informational: they release on their own; for a gift order the detail says `gift` and nothing releases it afterwards). `gift_awaiting_owner` is a paid gift order whose refund hold is over: type its message into Printify and send it to print (`POST /fulfillment/orders/{id}/route`); waiting here is by design, not a fault, and the customer can still cancel until you do. `auto_release` is an order whose automatic release was skipped or failed and needs a person; `auto_release_ambiguous` is one whose provider outcome is unknown (never retried automatically: check the provider before routing by hand); `shipping_underquoted` is an order where Printify charged more shipping than we quoted. The payment kinds are decided in `docs/api/payments.md`.

### POST /orders/{order_id}/override-total

Reprices an order that has not been paid yet, with a reason, recording an adjustment event.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the total is being changed. Stored on the adjustment event. |
| `confirmed` | boolean | Yes | - | Must be `true`. |
| `new_total_minor` | integer | Yes | Min 0.0 | The new total in minor units of the order's currency. |

**Example**

```json
{
  "reason": "Customer was promised a goodwill discount by support",
  "confirmed": true,
  "new_total_minor": 2500
}
```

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
| `gift` | object | The gift details the customer set: copy `message` and `recipient_name` into the provider's dashboard by hand. Always present. |
| `gift.is_gift` | boolean | Whether the order is a gift. |
| `gift.message` | string \| null | The card message (max 200 characters, cleaned of control characters, may contain line breaks). |
| `gift.recipient_name` | string \| null | Who the gift is for. |
| `gift.recipient_email` | string \| null | Masked, always. Staff never see the whole address. |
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
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No order with this id exists, or it belongs to another customer |
| `409` | A total can only be overridden before the customer is charged; the order is already past that point |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `order_not_found` | 404 | null | - | No order with this id exists, or it belongs to another customer. |
| `override_not_allowed` | 409 | null | - | A total can only be overridden before the customer is charged, and never on an admin-created order (cancel it and create a new one so its price floor holds). |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /orders/{order_id}/force-fulfilled

Marks a routed or shipped order as fulfilled by hand when the provider's report never arrived.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored on the order event. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Provider confirmed delivery by phone",
  "confirmed": true
}
```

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
| `409` | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed) |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `fulfillment_not_found` | 404 | null | - | The order has no fulfillment yet (it has not been routed to the provider). |
| `illegal_transition` | 409 | null | - | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /orders/{order_id}/cancel-after-route

Cancels an order that has already been sent to the provider, asking the provider to cancel it too.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `order_id` | UUID string | Yes | - | Identifier of the order. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored on the order event. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Customer asked before printing started",
  "confirmed": true
}
```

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
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `fulfillment_not_found` | 404 | null | - | The order has no fulfillment yet (it has not been routed to the provider). |
| `cancel_not_allowed` | 409 | null | - | The fulfillment can no longer be cancelled (it is already shipped, delivered or cancelled). |
| `provider_cancel_failed` | 409 | null | - | The provider refused or could not cancel the order. Nothing was changed locally. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /sync/printify/import

Import a Printify shop product (content + availability, one pass).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the import is being run. Audited. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `printify_product_id` | string | Yes | Min length 1; Max length 64 | The product id in the connected Printify shop. |
| `mirror_images` | boolean | No | Default `false` | Copy Printify mockups to our storage (slow). Off by default. |

**Example**

```json
{
  "reason": "Importing the new spring poster",
  "confirmed": true,
  "printify_product_id": "5d39b4a7e1c4",
  "mirror_images": false
}
```

**Response**

`200` `application/json`

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills-a1b2c3",
  "report": {
    "variants_updated": 2,
    "variants_added": 0,
    "variants_retired": 0,
    "images_reconciled": 1,
    "artwork_fetched": 1,
    "artwork_failed": [],
    "warnings": []
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `product_id` | string | Local product id. |
| `slug` | string | Local product handle. |
| `report` | object | Change counts, e.g. `variants_imported`, `variants_updated`, `variants_added`, `variants_retired`, `images_reconciled`, `artwork_fetched`, `artwork_failed`, `print_files_wired`, `warnings`, `unchanged`, `below_cost`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | Printify has no product with this id in the connected shop |
| `409` | The provider data collides with existing catalog data (for example a new variant's SKU is already taken) |
| `422` | A provider payload that must not be written (no price, no SKU, duplicate SKUs); `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `printify_product_not_found` | 404 | null | - | Printify has no product with this id in the connected shop. |
| `sync_conflict` | 409 | null | - | The provider data collides with existing catalog data (for example a new variant's SKU is already taken). |
| `provider_payload_invalid` | 422 | null | - | A provider payload that must not be written (no price, no SKU, duplicate SKUs). |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Import once, then refresh on schedule or on event. Validation happens before anything is written, so a rejected sync leaves the catalog exactly as it was. Enabled variants must have a positive price and a unique, non-empty SKU. Retail `price_minor` never follows the provider unless `sync.manage_price` is set; the provider price is always recorded as `provider_price_minor`, and drift shows up as `price_drift` review items. A mapping print files already set stays untouched, and `listed`, title and status are never touched. A product the provider reports as deleted has every variant retired and its stock zeroed; if the provider restores it, the next refresh re-enables them. Import and refresh also fetch the design (print) files into our storage: `artwork_fetched` is the number stored and `artwork_failed` lists placements whose download failed (they stay flagged and are retried on the next refresh; the sync itself still succeeds). A placement an admin uploaded is never replaced. Stored artwork is then put onto the provider mappings: a mapping whose print files are still empty gets one file per position it prints on, from the product's current artwork, and `print_files_wired` counts those mappings (a position whose file has not been stored — for example a text-only layer — leaves the whole mapping unwired; the sellability gate refuses such a product until the file arrives). A mapping an admin already filled is never replaced. Every report also carries `warnings`, what the sync did that an admin should know about (`highlight_removed`: a product on the store highlights could no longer be bought, so it was taken off them), also saved to the sync-warnings log.

The report holds `variants_imported`, `skipped_disabled`, `images_imported` and `images_mirrored`, `artwork_fetched` and `artwork_failed`, and `print_files_wired`.

### POST /sync/printify/products/{product_id}/refresh

Content sync: changed rows only, merchandising untouched.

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
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the refresh is being run. Audited. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `mirror_images` | boolean | No | Default `false` | Copy new or changed mockups to our storage (slow). |

**Example**

```json
{
  "reason": "Printify changed the variant list",
  "confirmed": true,
  "mirror_images": false
}
```

**Response**

`200` `application/json`

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills-a1b2c3",
  "report": {
    "variants_updated": 2,
    "variants_added": 0,
    "variants_retired": 0,
    "images_reconciled": 1,
    "artwork_fetched": 1,
    "artwork_failed": [],
    "warnings": []
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `product_id` | string | Local product id. |
| `slug` | string | Local product handle. |
| `report` | object | Change counts, e.g. `variants_imported`, `variants_updated`, `variants_added`, `variants_retired`, `images_reconciled`, `artwork_fetched`, `artwork_failed`, `print_files_wired`, `warnings`, `unchanged`, `below_cost`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `409` | The provider data collides with existing catalog data (for example a new variant's SKU is already taken) |
| `422` | A provider payload that must not be written (no price, no SKU, duplicate SKUs); The product is not linked to a Printify product, so there is nothing to refresh; `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `sync_conflict` | 409 | null | - | The provider data collides with existing catalog data (for example a new variant's SKU is already taken). |
| `provider_payload_invalid` | 422 | null | - | A provider payload that must not be written (no price, no SKU, duplicate SKUs). |
| `sync_not_linked` | 422 | null | - | The product is not linked to a Printify product, so there is nothing to refresh. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The report holds `variants_updated`, `variants_added`, `variants_retired`, `images_reconciled`, `artwork_fetched` and `artwork_failed`, and `print_files_wired`.

Refresh reconciles images by supplier mockup id. A mockup whose source changed is updated in place, a mockup the supplier removed is removed from the gallery, and duplicates left by older syncs are collapsed. Variant-linked rows and images an admin added are never touched. An empty image list is refused rather than allowed to empty the gallery, and a provider-deleted product keeps its last known gallery. When an image changes or is removed, its old R2 objects are deleted after the transaction commits, and only if no other image still references them.

### POST /sync/printify/refresh-all

Queue a content refresh for every product linked to Printify. The refreshes run in the background, one task per product, so the call answers at once. Use it after a release that changes what the sync stores, so existing products pick it up. Watch the results in the sync warnings and the dead letters.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the refresh is being run. Audited. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Backfill the pictures of each colour",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "queued": 42,
  "already_queued": 1,
  "not_linked": 3
}
```

| Field | Type | Notes |
|---|---|---|
| `queued` | integer | Products that now have a refresh waiting for the task runner. |
| `already_queued` | integer | Products that already had a refresh waiting; not queued twice. |
| `not_linked` | integer | Products with no Printify link; nothing to refresh. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

A refresh that finds nothing changed writes nothing, so running this twice is cheap. A product whose refresh fails does not stop the others; its failure is recorded for an operator.

### POST /sync/printify/discover

Discover all products from Printify: import missing products into the local catalog, and optionally refresh existing ones. By default, existing products are skipped to avoid redundant compute, worker queue load, and external Printify API requests.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the discovery is being run. Audited. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `mirror_images` | boolean | No | Default `false` | Copy Printify mockups to our storage for new products (slow). |
| `sync_now` | boolean | No | Default `false` | Run imports inline rather than queueing in the outbox. |
| `refresh_existing` | boolean | No | Default `false` | If true, also queue refreshes for products already in the local catalog. When false (default), existing products are skipped. |

**Example**

```json
{
  "reason": "Discover and import newly published products",
  "confirmed": true,
  "mirror_images": false,
  "sync_now": false,
  "refresh_existing": false
}
```

**Response**

`200` `application/json`

```json
{
  "discovered": 25,
  "imported": 0,
  "imported_queued": 5,
  "refreshed": 0,
  "refreshed_queued": 0,
  "already_queued": 0,
  "skipped_existing": 20,
  "failed": []
}
```

| Field | Type | Notes |
|---|---|---|
| `discovered` | integer | Total products discovered across all pages in the Printify shop. |
| `imported` | integer | Products imported immediately (when `sync_now: true`). |
| `imported_queued` | integer | Products queued for outbox import. |
| `refreshed` | integer | Existing products refreshed immediately (when `sync_now: true`). |
| `refreshed_queued` | integer | Existing products queued for outbox refresh. |
| `already_queued` | integer | Products that already had an import or refresh task pending. |
| `skipped_existing` | integer | Products already in the catalog skipped when `refresh_existing: false`. |
| `failed` | array of object | Failures during inline execution (`sync_now: true`). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /sync/printify/products/{product_id}/availability

Availability sync: flags + inventory levels only, no content writes.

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
| `reason` | string | Yes | Min length 10; Max length 1000 | Why. Stored in the audit log. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |

**Example**

```json
{
  "reason": "Left the team; removing access",
  "confirmed": true
}
```

**Response**

`200` `application/json`

```json
{
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "slug": "sunset-over-hills-a1b2c3",
  "report": {
    "variants_updated": 2,
    "variants_added": 0,
    "variants_retired": 0,
    "images_reconciled": 1,
    "artwork_fetched": 1,
    "artwork_failed": [],
    "warnings": []
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `product_id` | string | Local product id. |
| `slug` | string | Local product handle. |
| `report` | object | Change counts, e.g. `variants_imported`, `variants_updated`, `variants_added`, `variants_retired`, `images_reconciled`, `artwork_fetched`, `artwork_failed`, `print_files_wired`, `warnings`, `unchanged`, `below_cost`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one) |
| `422` | The product is not linked to a Printify product, so there is nothing to refresh |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `product_not_found` | 404 | null | - | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). |
| `sync_not_linked` | 422 | null | - | The product is not linked to a Printify product, so there is nothing to refresh. |
| `provider_unconfigured` | 503 | null | - | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

The report holds `flags_changed` and `levels_written`. No content is written.

### PUT /currency-rates/{currency}

Set the rate that derives a currency's prices from USD (units per 1 USD).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `currency` | string | Yes | - | ISO 4217 currency code. |

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `reason` | string | Yes | Min length 10; Max length 1000 | Why the rate is being set. Audited. |
| `confirmed` | boolean | Yes | - | Explicit second intent; must be true |
| `per_usd` | decimal string | Yes | - | Units of this currency per 1 USD, as a decimal string. |
| `round_step_minor` | integer | Yes | Min 1.0; Max 10000000.0 | The smallest step prices round up to, in minor units (for example 50 means 0.50). |
| `allow_large_change` | boolean | No | Default `false` | Required when the new rate moves more than 25% from the previous one. |

**Example**

```json
{
  "reason": "Weekly rate refresh from the bank rate",
  "confirmed": true,
  "per_usd": "0.92",
  "round_step_minor": 50,
  "allow_large_change": false
}
```

**Response**

`200` `application/json`

```json
{
  "currency": "EUR",
  "per_usd": "0.92",
  "round_step_minor": 50,
  "set_at": "2026-10-20T12:00:00Z",
  "age_hours": 3.5,
  "fresh": true
}
```

| Field | Type | Notes |
|---|---|---|
| `currency` | string | EUR, GBP or NGN. |
| `per_usd` | string | Units of this currency per 1 USD, as a decimal string. |
| `round_step_minor` | integer | Amount in minor currency units (cents). |
| `set_at` | ISO 8601 UTC string | When an admin last set it. |
| `age_hours` | number | Hours since `set_at`. |
| `fresh` | boolean | False once `age_hours` passes `FX_MAX_AGE_HOURS` (72); that currency then stops being offered. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `409` | The new rate moves the currency by more than the allowed percentage; resend with `allow_large_change: true` to confirm it is intended |
| `422` | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`); `confirmed` was not `true`, or the `reason` is too short |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_change_too_large` | 409 | null | - | The new rate moves the currency by more than the allowed percentage; resend with `allow_large_change: true` to confirm it is intended. |
| `unconfirmed` | 422 | null | - | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. |
| `unsupported_currency` | 422 | `currency` | - | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Non-USD prices are the USD price times the rate set here. A currency with no rate, or one older than `FX_MAX_AGE_HOURS` (72), is unavailable: its products read `currency_unavailable` and checkout refuses it. Every change is audited with its reason. Supported currencies: `EUR`, `GBP`, `NGN`.

### GET /currency-rates

Lists the current exchange rates with their age and freshness, the currencies still missing a rate, and the most recent changes.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "rates": [
    {
      "currency": "EUR",
      "per_usd": "0.92",
      "round_step_minor": 50,
      "set_at": "2026-10-20T12:00:00Z",
      "age_hours": 3.5,
      "fresh": true
    }
  ],
  "missing": [
    "NGN"
  ],
  "recent_changes": [
    {
      "currency": "EUR",
      "old_per_usd": "0.90",
      "new_per_usd": "0.92",
      "actor": "admin:550e8400-e29b-41d4-a716-446655440000",
      "reason": "Weekly rate refresh from the bank rate",
      "created_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `rates` | array of object | Current rates. |
| `rates[].currency` | string | EUR, GBP or NGN. |
| `rates[].per_usd` | string | Units of this currency per 1 USD, as a decimal string. |
| `rates[].round_step_minor` | integer | Amount in minor currency units (cents). |
| `rates[].set_at` | ISO 8601 UTC string | When an admin last set it. |
| `rates[].age_hours` | number | Hours since `set_at`. |
| `rates[].fresh` | boolean | False once `age_hours` passes `FX_MAX_AGE_HOURS` (72); that currency then stops being offered. |
| `missing` | array of string | Supported currencies with no rate yet. |
| `recent_changes` | array of object | The latest rate changes, newest first. |
| `recent_changes[].currency` | string | ISO 4217 currency code. |
| `recent_changes[].old_per_usd` | string \| null | Previous rate; null for the first rate. |
| `recent_changes[].new_per_usd` | string | The rate that was set. |
| `recent_changes[].actor` | string | The admin who set it. |
| `recent_changes[].reason` | string | The reason given. |
| `recent_changes[].created_at` | ISO 8601 UTC string | UTC timestamp. |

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

### GET /customers

Find customers by email prefix.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `email` | string \| null | No | - | Customer email prefix. |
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
      "email": "customer@example.com",
      "first_name": "Ada",
      "last_name": "Lovelace",
      "phone_masked": "+1••••0123",
      "preferred_currency": "USD",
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
| `items[].email` | string | Email address. |
| `items[].first_name` | string \| null | Given name. |
| `items[].last_name` | string \| null | Family name. |
| `items[].phone_masked` | string \| null | The phone with the middle hidden; null when none. Open the customer for the full number. |
| `items[].preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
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
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /customers/{customer_id}

The customer with the phone in full.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `customer_id` | UUID string | Yes | - | Identifier of the customer. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "customer@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+14155550123",
  "preferred_currency": "USD",
  "created_at": "2026-10-20T12:00:00Z",
  "addresses": [
    {
      "id": "550e8400-e29b-41d4-a716-446655440000",
      "label": "Home",
      "first_name": "Ada",
      "last_name": "Lovelace",
      "line1": "1 Market Street",
      "line2": "Apt 4",
      "city": "San Francisco",
      "province": "CA",
      "postal_code": "94103",
      "country": "US",
      "phone": "+14155550123",
      "is_default": true
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `email` | string | Email address. |
| `first_name` | string \| null | Given name. |
| `last_name` | string \| null | Family name. |
| `phone` | string \| null | The full decrypted phone. Each read is logged against the customer. |
| `preferred_currency` | string | ISO 4217 code the customer sees prices in. One of USD, EUR, GBP, NGN. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `addresses` | array of object | Saved addresses. |
| `addresses[].id` | UUID string | Stable identifier. |
| `addresses[].label` | string \| null | Optional nickname such as "Home" or "Work". |
| `addresses[].first_name` | string | Given name. |
| `addresses[].last_name` | string | Family name. |
| `addresses[].line1` | string | Street address, first line. |
| `addresses[].line2` | string \| null | Apartment, suite or similar; null when none. |
| `addresses[].city` | string | City or town. |
| `addresses[].province` | string \| null | State or province code. Required for some countries; the allowed codes come from `GET /api/v1/meta/countries`. |
| `addresses[].postal_code` | string | Postal or ZIP code, validated against the country's format (`GET /api/v1/meta/countries`). |
| `addresses[].country` | string | ISO 3166-1 alpha-2 country code. |
| `addresses[].phone` | string \| null | Recipient phone; null when none. |
| `addresses[].is_default` | boolean | True for the address pre-selected at checkout. Only one address is the default. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No customer with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `customer_not_found` | 404 | null | - | No customer with this id exists. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /sync-warnings

What provider syncs did that an admin should know about, newest first.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `unread` | boolean \| null | No | - | `true` lists only unread warnings, `false` only read ones; omit for both. |
| `kind` | string \| null | No | Min length 1; Max length 64 | Only warnings of this kind, e.g. `highlight_removed`. |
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
      "kind": "highlight_removed",
      "source": "content_sync",
      "product_id": "550e8400-e29b-41d4-a716-446655440000",
      "product_title": "Sunset over hills",
      "message": "Sunset over hills could no longer be bought and was removed from the highlights",
      "details": {
        "position": 2,
        "status": "archived"
      },
      "created_at": "2026-10-20T12:00:00Z",
      "read_at": "2026-10-20T12:00:00Z",
      "read_by": null,
      "unread": true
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
| `items[].kind` | string | Kind of warning, e.g. `highlight_removed`. |
| `items[].source` | string | The sync that raised it: `availability_sync` or `content_sync`. |
| `items[].product_id` | UUID string \| null | Null once the product is deleted; `product_title` keeps a copy. |
| `items[].product_title` | string \| null | Title of the product when the warning was raised. |
| `items[].message` | string | What happened, in words. |
| `items[].details` | object | Kind-specific detail. For `highlight_removed`: the `position` and `status` the product had. |
| `items[].created_at` | ISO 8601 UTC string | UTC timestamp. |
| `items[].read_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `items[].read_by` | string \| null | The admin who first read it; null while unread. |
| `items[].unread` | boolean | True while nobody has read it. |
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

### GET /sync-warnings/unread-count

How many warnings are unread (for a badge).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "unread": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `unread` | integer | Number of unread warnings. |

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

### POST /sync-warnings/read

Mark the named warnings read (`ids`), or every unread one (`all: true`).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Body: `application/json`

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `ids` | array of UUID string \| null | No | Min 1 items; Max 200 items | Warning ids to mark read (1 to 200). Send this or `all`, not both. |
| `all` | boolean | No | Default `false` | True to mark every unread warning read. Send this or `ids`, not both. |

**Example**

```json
{
  "ids": [
    "550e8400-e29b-41d4-a716-446655440000"
  ],
  "all": false
}
```

**Response**

`200` `application/json`

```json
{
  "marked": 1
}
```

| Field | Type | Notes |
|---|---|---|
| `marked` | integer | How many warnings changed; ones already read are not counted. |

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

### POST /sync-warnings/{warning_id}/read

Mark one warning read (404 if it does not exist; reading it twice is fine).

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `warning_id` | UUID string | Yes | - | Identifier of the warning. |

**Response**

`200` `application/json`

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "kind": "highlight_removed",
  "source": "content_sync",
  "product_id": "550e8400-e29b-41d4-a716-446655440000",
  "product_title": "Sunset over hills",
  "message": "Sunset over hills could no longer be bought and was removed from the highlights",
  "details": {
    "position": 2,
    "status": "archived"
  },
  "created_at": "2026-10-20T12:00:00Z",
  "read_at": "2026-10-20T12:00:00Z",
  "read_by": null,
  "unread": true
}
```

| Field | Type | Notes |
|---|---|---|
| `id` | UUID string | Stable identifier. |
| `kind` | string | Kind of warning, e.g. `highlight_removed`. |
| `source` | string | The sync that raised it: `availability_sync` or `content_sync`. |
| `product_id` | UUID string \| null | Null once the product is deleted; `product_title` keeps a copy. |
| `product_title` | string \| null | Title of the product when the warning was raised. |
| `message` | string | What happened, in words. |
| `details` | object | Kind-specific detail. For `highlight_removed`: the `position` and `status` the product had. |
| `created_at` | ISO 8601 UTC string | UTC timestamp. |
| `read_at` | ISO 8601 UTC string \| null | UTC timestamp. |
| `read_by` | string \| null | The admin who first read it; null while unread. |
| `unread` | boolean | True while nobody has read it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `404` | No sync warning with this id exists |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `warning_not_found` | 404 | null | - | No sync warning with this id exists. |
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
| `address_not_found` | 404 | The saved address is not one of the buyer's. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `customer_not_found` | 404 | No customer with this id exists. | `GET /customers/{customer_id}`; `POST /customers/{customer_id}/sign-out`; `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `variant_not_found` | 404 | A variant does not exist. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `fulfillment_not_found` | 404 | The order has no fulfillment yet (it has not been routed to the provider). | `POST /orders/{order_id}/cancel-after-route`; `POST /orders/{order_id}/force-fulfilled` |
| `order_not_found` | 404 | No order with this id exists, or it belongs to another customer. | `GET /orders/{order_id}`; `POST /orders/{order_id}/override-total` |
| `printify_product_not_found` | 404 | Printify has no product with this id in the connected shop. | `POST /sync/printify/import` |
| `product_not_found` | 404 | No product with this id or handle exists (for the public, a product that is not live reads the same as an unknown one). | `POST /sync/printify/products/{product_id}/availability`; `POST /sync/printify/products/{product_id}/refresh` |
| `suppression_not_found` | 404 | No suppression with this id exists. | `POST /notify/suppressions/{suppression_id}/lift` |
| `warning_not_found` | 404 | No sync warning with this id exists. | `POST /sync-warnings/{warning_id}/read` |
| `cancel_not_allowed` | 409 | The fulfillment can no longer be cancelled (it is already shipped, delivered or cancelled). | `POST /orders/{order_id}/cancel-after-route` |
| `illegal_transition` | 409 | The current status does not allow this change (for example publishing an archived product, or fulfilling an order that is not routed). | `POST /orders/{order_id}/cancel`; `POST /orders/{order_id}/force-fulfilled` |
| `order_in_production` | 409 | The order has already gone to print and can no longer be cancelled here; use the fulfillment cancel (`POST /api/v1/fulfillment/orders/{order_id}/cancel`). | `POST /orders/{order_id}/cancel` |
| `variant_unavailable` | 409 | The variant cannot be sold (`retired`, `out_of_stock`, `not_priced`, `not_listed` or `currency_unavailable`). | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `override_not_allowed` | 409 | A total can only be overridden before the customer is charged, and never on an admin-created order (its prices are checked against a floor; cancel it and create a new one). | `POST /orders/{order_id}/override-total` |
| `provider_cancel_failed` | 409 | The provider refused or could not cancel the order. Nothing was changed locally. | `POST /orders/{order_id}/cancel-after-route` |
| `rate_change_too_large` | 409 | The new rate moves the currency by more than the allowed percentage; resend with `allow_large_change: true` to confirm it is intended. | `PUT /currency-rates/{currency}` |
| `replay_unavailable` | 409 | The dead letter cannot be replayed (it is not a failed email, or it was already handled). | `POST /ops/dead-letters/{dead_letter_id}/replay` |
| `sync_conflict` | 409 | The provider data collides with existing catalog data (for example a new variant's SKU is already taken). | `POST /sync/printify/import`; `POST /sync/printify/products/{product_id}/refresh` |
| `bulk_quantity` | 422 | A bulk order holds `BULK_MIN_UNITS` to `BULK_MAX_UNITS` units (`meta.min`, `meta.max`). | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `bulk_requires_printify` | 422 | A bulk order needs the Printify provider. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `cost_unknown` | 422 | A line has no known cost, so no floor can be computed. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `destination_not_served` | 422 | The items cannot be shipped to that country. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `invalid_days` | 422 | days must be 1 to 365. | `GET /dashboard` |
| `invalid_kind` | 422 | The `kind` value is not `standard` or `bulk`. | `GET /orders` |
| `mixed_print_providers` | 422 | A bulk order must come from one print provider. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `price_below_floor` | 422 | The items total less than the floor (`meta.floor_minor`, `meta.items_minor`). | `POST /orders/bulk` |
| `print_provider_blocked` | 422 | The print provider is not allowed for bulk orders (`meta.print_provider_id`). | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `print_provider_unknown` | 422 | A line's variant map does not say which print provider makes it. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `product_archived` | 422 | The product is archived. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `shipping_quote_not_live` | 422 | A bulk order's shipping came from saved rates (`meta.source`); try again. | `POST /orders/bulk` |
| `unsupported_currency` | 422 | The currency is not one of the supported display currencies (see `GET /api/v1/meta/currencies`). | `POST /orders/bulk`; `POST /orders/bulk/quote`; `PUT /currency-rates/{currency}` |
| `invalid_status` | 422 | The `status_filter` value is not one of the order statuses. | `GET /orders` |
| `provider_payload_invalid` | 422 | A provider payload that must not be written (no price, no SKU, duplicate SKUs). | `POST /sync/printify/import`; `POST /sync/printify/products/{product_id}/refresh` |
| `sync_not_linked` | 422 | The product is not linked to a Printify product, so there is nothing to refresh. | `POST /sync/printify/products/{product_id}/availability`; `POST /sync/printify/products/{product_id}/refresh` |
| `unconfirmed` | 422 | `confirmed` was not `true`, or the `reason` is too short. Unsafe actions need an explicit second intent. | `POST /customers/{customer_id}/confirm-email`; `POST /customers/{customer_id}/sign-out`; `POST /customers/{customer_id}/unlock`; `POST /notify/suppressions/{suppression_id}/lift`; `POST /ops/dead-letters/{dead_letter_id}/dismiss`; `POST /ops/dead-letters/{dead_letter_id}/replay`; `POST /orders/{order_id}/cancel`; `POST /orders/{order_id}/cancel-after-route`; `POST /orders/{order_id}/force-fulfilled`; `POST /orders/{order_id}/override-total`; `POST /sync/printify/import`; `POST /sync/printify/products/{product_id}/refresh`; `PUT /currency-rates/{currency}` |
| `idempotency_key_required` | 400 | The `Idempotency-Key` header is missing. | `POST /orders/bulk` |
| `shipping_unavailable` | 503 | Shipping could not be priced right now. | `POST /orders/bulk`; `POST /orders/bulk/quote` |
| `provider_unconfigured` | 503 | The provider's secret or credentials are not configured on the server (fail closed), so the event is refused. The provider will retry. | `POST /sync/printify/import`; `POST /sync/printify/products/{product_id}/availability`; `POST /sync/printify/products/{product_id}/refresh` |

## Changelog

### 2026-11-10 (admin-created bulk and event orders) NON-BREAKING

**Added**

- `POST /orders/bulk/quote` and `POST /orders/bulk`: build an order for a buyer, with a price floor, and get the buyer's pay link.
- Orders: `kind` on the list and the detail (`GET /orders` also takes a `kind` filter, `422 invalid_kind`), `bulk` on the detail, and `payments[].manual_refunds[]`.
- `override_not_allowed` now also covers admin-created orders.

### 2026-10-30 (Printify discover skips existing by default) NON-BREAKING

**Added**
- `POST /sync/printify/discover`: Added optional `refresh_existing` boolean in request body (defaults to `false`) and `skipped_existing` integer in response body.
- When `refresh_existing` is `false`, existing products in the local catalog are skipped, avoiding unnecessary external Printify API calls, DB row locks, and background worker queue tasks.
- When `refresh_existing` is `true`, existing products continue to be refreshed as before for disaster recovery or catalog re-syncing.

### 2026-10-25 (Printify edits reach the storefront) NON-BREAKING

**Changed**
- A content refresh now updates a changed mockup in place, removes a mockup the supplier dropped, and collapses duplicates left by older syncs. `images_reconciled` counts the rows it touched.
- `product:updated` webhooks now queue a content refresh, so a changed default variant or mockup on an already-published product reaches the storefront without a manual refresh.
- Old R2 copies and resized versions of changed or removed images are deleted after the commit, and only when no other image references them.

**Frontend Migration**
- None required. The public image contract is unchanged.

**Deploy**
- Run migration `f0a1b2c3d4e5` before the new code serves traffic, then call `POST /sync/printify/refresh-all` once to repair existing products.

### 2026-10-22 (refresh every product) NON-BREAKING

**Added**
- `POST /sync/printify/refresh-all`: queues a content refresh for every Printify product and returns `{queued, already_queued, not_linked}`.

**Frontend Migration**
- Regenerate the client. Offer the call as one button on the catalog sync page, behind the usual reason dialog.

### 2026-10-21 (gift orders wait for the owner) NON-BREAKING

- Review queue: new kind `gift_awaiting_owner`; a gift order inside its refund hold is a `held` item
  whose detail says `gift`. Order detail gains `awaiting_owner`.

### 2026-10-21 (gifts) NON-BREAKING

- Order list rows gain `is_gift` and `gift_recipient_email` (masked). Order detail and
  `override-total` gain `gift` (message, recipient name, masked email). The full recipient email is
  never returned to staff.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-18

- New console routes above. Every admin route now needs a live admin session (admin-auth.md).

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Human-in-the-loop operations. Every write needs a reason (≥ 10 chars) AND
`confirmed: true`, an admin session (sign in at `/admin/auth/login`, see admin-auth.md), and writes an
actor-attributed record (order event, ledger row or the admin audit log). There is no quiet admin path.

### Printify sync

Import once, then refresh on schedule/event. Every call needs `reason`
(≥ 10 chars) + `confirmed: true`. Reports return
`{product_id, slug, report}` with change counts; identical payloads report
`unchanged: true` with (almost) no writes. Retail `price_minor` never
follows the provider unless `sync.manage_price` is set; provider price is
always recorded as `provider_price_minor` (drift surfaces in `price_drift`
review items). `print_files` and local `listed`/title/status are never
touched by sync.

**Catalog money signals.** `price_drift` (retail differs from the provider's
price) and `below_cost` (retail is at or under the provider's production cost, so
every sale loses money) scan every non-archived product, not just the newest.
Each kind shows at most 200 items, newest first; if there are more, one
`queue_truncated` item says how many were left out. Every sync report also
carries `below_cost`, the number of listed variants currently priced at or
below cost, so a provider cost rise is visible the moment it is synced.

Sync validates a payload before writing anything, so a rejected sync leaves
the catalog exactly as it was. Enabled variants must have a positive price and
a non-empty, unique SKU (a missing provider price would otherwise import as a
free variant). A product the provider reports as deleted
(`is_deleted: true`) has every variant retired and its stock zeroed; if the
provider restores it, the next refresh re-enables them. A change of print
provider, blueprint, visibility or lock state counts as a content change.
Availability sync writes a level for every mapped SKU, so a variant that
goes dark immediately reads as zero stock.

Every sync report also carries `warnings`: what the sync did that an admin should know about (empty most of the
time). Today there is one kind, `highlight_removed`: a product on the store highlights (catalog.md, "Store
highlights") could no longer be bought after the sync, so it was taken off them. Each entry is
`{id, kind, product_id, product_title, position, message}`, and it is also saved to the log below.

`mirror_images: true` copies new or changed mockups to R2 (slow); the default keeps
the Printify source URL with `images_meta` tracking what came from where. A changed
mockup replaces the row's URL in place and its old R2 copy and resized versions are
deleted after the commit, unless another image still uses them. A mockup the supplier
removed leaves the gallery, and duplicates left by older syncs are collapsed. An empty
image list is refused rather than allowed to empty the gallery. Rows mirrored by an
older release have no recorded source; a refresh checks each one against the supplier
once, keeps the R2 copy when it still matches, and replaces it when it does not.

Import and refresh also fetch the design (print) files Printify placed on each print position
into our storage. `artwork_fetched` is the number of files stored; `artwork_failed` lists the
placements whose download failed (they stay flagged in `artwork_missing_placements` on the product
and are retried on the next refresh; the sync itself still succeeds). Both keys are absent when
the sync did not try (a refresh that found nothing changed and nothing missing, or a
provider-deleted product). A placement an admin uploaded to is never replaced. See catalog.md.

### Sync warnings

A log of what provider syncs did that needs attention, kept with read/unread so a team can work through it. Written
by the sync itself in the same transaction as the change it describes. Reading it needs the admin role; marking
entries read does not need a reason (it only moves the unread badge) but is audited.

A warning is `{id, kind, source, product_id, product_title, message, details, created_at, read_at, read_by, unread}`.
`source` is the sync that raised it (`availability_sync` or `content_sync`). `product_id` becomes `null` if the product
is later deleted; `product_title` is a copy kept for that case. For `highlight_removed`, `details` holds the `position`
the product had and its `status`. `unread=true` lists only unread entries, `unread=false` only read ones, and `kind`
narrows to one sort of warning.

Marking is safe to repeat: an entry already read keeps its first `read_at` and `read_by`, unknown ids in a bulk call
are ignored, and `marked` counts only the entries that changed. Each call that changed something is audited as
`sync_warnings_marked_read` (`count`, and `all: true` for a mark-all). Read entries are deleted after
`SYNC_WARNING_RETENTION_DAYS` (default 180); **unread entries are never deleted** (ops.md).

### Currency rates

Non-USD prices are the USD price times a rate an admin sets. A currency with no rate, or one older
than `FX_MAX_AGE_HOURS` (72), is unavailable: its products read `currency_unavailable` and checkout
refuses it. Every change is audited with its reason.

### Customers (support)

### Held and failed releases

`held` review items are paid orders waiting out their production hold (informational: they release
on their own; a gift order never does, it becomes `gift_awaiting_owner` for the owner to send). `auto_release` is an order whose automatic release was skipped or failed and needs a
person; `auto_release_ambiguous` is one whose provider outcome is unknown (never retried
automatically, check the provider before routing by hand); `shipping_underquoted` is an order where
Printify charged more shipping than we quoted. See ops.md.

### Console: orders, customers, dashboard, background jobs

Read routes need any admin; writes are reasoned + confirmed and audited.

Order detail fields: `items` hold `{sku, title, quantity, unit_minor, cost_minor, cost_currency}` (the cost fields are null until the provider cost is known); `payments` hold `{id, status, amount_minor, currency, provider, provider_ref (the gateway's reference, null before a charge exists), failure_code, created_at}`; `refund_requests` hold `{id, payment_id, amount_minor, reason, status, requested_by, decided_by, created_at}`; `shipment` is `{status, provider, provider_order_id, carrier, tracking_number, tracking_url}` or null before routing; `invoice_number` is null until an invoice exists.

What an admin can do where, in one place: **catalog** (catalog.md: products, variants, artwork, collections,
Printify import/refresh), **orders** (above, plus override-total, force-fulfilled, cancel-after-route),
**fulfillment** (route, cancel, variant map), **payments** (refund requests, direct refunds, payment
reviews: payments.md; direct refunds and closing a review as handled externally are owner-only), **billing** (invoices and credit notes), **inventory** (sync), **webhooks** (claims
and processed events), **customers** (lookup with phone, the support actions above), **FX** (currency
rates), **team** (admin-auth.md), **ops** (dead letters, queue health, review queue).
