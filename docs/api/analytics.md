# Analytics API

## Overview

Analytics gives administrators a few anonymous counts about the business: what sells in each
collection, where orders go, how often and why refunds happen, and how many days orders take to
ship and arrive. The admin console uses one read route for all five insights. Every answer is
computed from the live order and refund records when asked; nothing is stored, and no row ever
names a customer, an order, an address or an amount.

## Base URL

```
/api/v1/admin/analytics
```

## Authentication

Admin Bearer token only (`Authorization: Bearer <access_token>`). A missing or expired token is
`401`; a customer token is `403`.

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer <token>` |

The route is rate limited like the other admin reads; over the limit is `429 rate_limited` with
`Retry-After`.

## Routes

### GET /insights/{name}

Returns one named insight, counted by group and by UTC calendar month, because the shop reads these as seasonal trends rather than as single orders.

**Request**

| Parameter | In | Type | Required | Notes |
|-----------|----|------|----------|-------|
| `name` | path | enum string | Yes | One of the five insights below. Any other value is `422 validation_error` |
| `start` | query | date `YYYY-MM-DD` | No | First day, inclusive. Default: 89 days before `end` |
| `end` | query | date `YYYY-MM-DD` | No | Last day, inclusive. Default: today (UTC) |

A range covers at most 366 days, and `end` may not be before `start`; either breach is
`422 invalid_range`. With neither parameter the answer covers the last 90 days.

| `name` | Group | `unit` | `count` is |
|--------|-------|--------|------------|
| `sales_by_collection` | collection handle (`<slug>-<uid>`) | `orders` | paid orders with an item from the collection, by the month the order was paid |
| `orders_by_country` | shipping country code | `orders` | paid orders, by the month they were paid |
| `refunds_by_reason` | `defect`, `lost`, `preference`, `cancel_pre_production` | `refunds` | approved refunds, by the month of the decision |
| `ship_days_by_country` | shipping country code | `days` | median days from paid until the provider first reported the order fulfilled or shipped, by the month of that report |
| `delivery_days_by_country` | shipping country code | `days` | median days from paid until the order was first reported delivered, by the month of that report |

**Example**

```
GET /api/v1/admin/analytics/insights/ship_days_by_country?start=2026-06-01&end=2026-06-30
```

**Response**

```json
{
  "name": "ship_days_by_country",
  "unit": "days",
  "start": "2026-06-01",
  "end": "2026-06-30",
  "items": [
    { "group": "CA", "month": "2026-06", "count": null, "withheld": true },
    { "group": "US", "month": "2026-06", "count": 4, "withheld": false }
  ]
}
```

| Field | Type | Notes |
|-------|------|-------|
| `name` | enum string | The insight asked for |
| `unit` | enum string | `orders`, `refunds` or `days`. Says what `count` measures |
| `start`, `end` | date | The range actually used, including defaults |
| `items[].group` | string | The label the row is counted under |
| `items[].month` | string | UTC calendar month, `YYYY-MM`. Rows are ordered by month, then group |
| `items[].count` | integer \| null | `null` exactly when `withheld` is true |
| `items[].withheld` | boolean | True when fewer than 10 records stand behind the row. For the two day insights the records are the orders behind the median |

Rules the frontend should rely on:
- A group with no records in a month has no row; do not treat a missing row as zero.
- A withheld row is never a number. Show it as "fewer than 10".
- Orders never reported fulfilled or delivered are absent from the matching day insight, not counted as zero days.
- Day figures are whole days. An even count takes the mean of the middle pair, rounded half up.
- A paid order is one that reached paid or any later state except cancelled and refunded. A partly
  refunded order is still a sale and also appears in `refunds_by_reason`.
- `sales_by_collection` follows the shop's own collection membership (pinned products, or the rule
  less exclusions). An order line whose product variant was later deleted cannot be traced to a
  collection and is not counted.
- Each successful read is recorded in the admin audit log as `analytics.insight_read`.

**Status Codes**

| Code | When |
|------|------|
| `200 OK` | The insight is returned, possibly with no items |
| `401 Unauthorized` | Missing, expired or invalid token |
| `403 Forbidden` | Valid token that is not an admin's |
| `422 Unprocessable Entity` | Unknown `name`, a malformed date, or a bad range |
| `429 Too Many Requests` | Rate limit |

**Error Codes**

| Code | HTTP | `field` | When |
|------|------|---------|------|
| `validation_error` | 422 | `name`, `start` or `end` | Unknown insight name or a date that does not parse |
| `invalid_range` | 422 | `start` or `end` | The range is longer than 366 days (`start`), or `end` is before `start` (`end`) |

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired`, `token_invalid` | 401 | Re-authenticate |
| `rate_limited` | 429 | Respect `Retry-After` |
| `internal_error` | 500 | Do not retry automatically |

## Changelog

### 2026-10-19 NON-BREAKING

**Added**
- The whole domain: `GET /admin/analytics/insights/{name}` with the five insights.

**Frontend Migration**
- Add an insights screen that calls the route per insight, shows withheld rows as "fewer than 10", and
  never treats a missing row as zero.
