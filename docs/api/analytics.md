# Analytics API

## Overview

Analytics gives administrators a few anonymous counts about the business: what sells in each
collection, where orders go, how often and why refunds happen, how many days orders take to ship and
arrive, and which devices and countries visitors browse from. The admin console uses one read route
for all seven insights. The order and refund insights are computed from the live records when asked.
The two visit insights read anonymous daily tallies that the storefront's visit beacon adds to. No
row ever names a customer, an order, an address, an amount or a visitor.

## Base URL

```
/api/v1
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs. The insight routes are under `/admin/analytics`, the public visit beacon under `/analytics`.

## Authentication

The insights need an admin Bearer token only (`Authorization: Bearer <access_token>`). A missing or
expired token is `401`; a customer token is `403`. `POST /visits` is public and takes no token.

## Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer <token>` |

The route is rate limited like the other admin reads; over the limit is `429 rate_limited` with
`Retry-After`.

## Routes

### GET /admin/analytics/insights/{name}

Returns one named insight, counted by group and by UTC calendar month, because the shop reads these as seasonal trends rather than as single orders.

**Access:** Admin Bearer token (any role)  
**Rate limit:** `200/minute`

**Request**

Path parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `name` | enum string | Yes | One of: `sales_by_collection`, `orders_by_country`, `refunds_by_reason`, `ship_days_by_country`, `delivery_days_by_country`, `visits_by_device`, `visits_by_country` | One of the seven insights below. Any other value is `422 validation_error` |

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `start` | date string (YYYY-MM-DD) \| null | No | - | First day, inclusive. Default: 89 days before `end` |
| `end` | date string (YYYY-MM-DD) \| null | No | - | Last day, inclusive. Default: today (UTC) |

**Response**

`200` `application/json`

```json
{
  "name": "sales_by_collection",
  "unit": "orders",
  "start": "2026-10-20",
  "end": "2026-10-20",
  "items": [
    {
      "group": "Ghana",
      "month": "2026-09",
      "count": 1,
      "withheld": true
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `name` | enum string | One of the seven insights below. Any other value is `422 validation_error` |
| `unit` | enum string | `orders`, `refunds`, `visits` or `days`. Says what `count` measures |
| `start` | date string (YYYY-MM-DD) | First day, inclusive. Default: 89 days before `end` |
| `end` | date string (YYYY-MM-DD) | Last day, inclusive. Default: today (UTC) |
| `items` | array of object | One row per group, ordered as documented on the route. |
| `items[].group` | string | The group label; see the table in the route notes (collection handle, country code, refund reason or `<device class>/<system family>` such as `mobile/android`). |
| `items[].month` | string | UTC calendar month, `YYYY-MM`. |
| `items[].count` | integer \| null | The number for the insight unit (orders, refunds, visits or median days). Null when withheld. |
| `items[].withheld` | boolean | True when the group has fewer than 10 records; `count` is then null so no row can single out one customer. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | Missing, expired or invalid token (see Domain-Wide Codes) |
| `403` | Token is not an admin token, or the admin lacks the role or network access |
| `422` | The date range is longer than 366 days (`field: start`) or ends before it starts (`field: end`); A field failed validation |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_range` | 422 | `(varies)` | - | The date range is longer than 366 days (`field: start`) or ends before it starts (`field: end`). |
| `validation_error` | 422 | null | - | A field failed validation. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Insights (`name`), what `group` holds, the `unit` and what `count` is:

| `name` | Group | `unit` | `count` is |
|---|---|---|---|
| `sales_by_collection` | collection handle (`<slug>-<uid>`) | `orders` | paid orders with an item from the collection, by the month the order was paid |
| `orders_by_country` | shipping country code | `orders` | paid orders, by the month they were paid |
| `refunds_by_reason` | `defect`, `lost`, `preference`, `cancel_pre_production` | `refunds` | approved refunds, by the month of the decision |
| `ship_days_by_country` | shipping country code | `days` | median days from paid until the provider first reported the order fulfilled or shipped, by the month of that report |
| `delivery_days_by_country` | shipping country code | `days` | median days from paid until the order was first reported delivered, by the month of that report |
| `visits_by_device` | `<device class>/<system family>`, e.g. `mobile/android` | `visits` | visits reported, by month |
| `visits_by_country` | visitor country code, or `unknown` | `visits` | visits reported, by month |

A range covers at most 366 days, and `end` may not be before `start`; either breach is
`422 invalid_range`. With neither parameter the answer covers the last 90 days.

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
- Visit counts are visits reported, not people: the shop keeps nothing that links one visit to another,
  so one person visiting twice is two visits. Recognized crawlers are not counted, but recognition is
  best effort, so treat the figures as approximate.
- Device class is one of `mobile`, `tablet`, `desktop`, `other`; system family is one of `android`, `ios`,
  `windows`, `macos`, `linux`, `other`. A browser the server cannot classify is `other/other`.
- Each successful read is recorded in the admin audit log as `analytics.insight_read`.

### POST /analytics/visits

Adds one to today's anonymous tally for the caller's device class, system family and country, so the shop can see which devices and countries it serves without ever recording a visitor.

**Access:** Public (no token)  
**Rate limit:** `30/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`204` with no body.

**Status Codes**

| Code | When |
|---|---|
| `204` | Success, no body |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | - | Over the per-address limit. Do not retry before `Retry-After` |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

No body and no required headers. Send it once when a visit starts (the storefront decides when); the
server reads only the browser's own `User-Agent` and the country header the edge network writes.
Anything else in the request is ignored and never stored. Do not send an identifier, a page or a
referrer: there is nowhere for them to go.

`204 No Content` with an empty body for every visit, whether or not it was counted. A crawler, an
unrecognized browser and a real visit all get the same answer, so the response says nothing about how a
visit was classified.

| What the server does | Notes |
|----------------------|-------|
| Device class and system family | Derived from `User-Agent` into the closed lists above. The raw text is discarded |
| Country | The edge's two-letter code, or `unknown`. Read only when the deployment sets `TRUSTED_PROXY_HEADER`; a caller cannot choose it |
| What is stored | One counter per day (UTC), device class, system family and country. Nothing else: no IP address, cookie, identifier, page, referrer, time of day or session |
| How long | Daily tallies older than 26 months are deleted |

## Error Codes

### Domain-Wide Codes

| Code | HTTP | When |
|------|------|------|
| `token_expired`, `token_invalid` | 401 | Re-authenticate |
| `rate_limited` | 429 | Respect `Retry-After` |
| `internal_error` | 500 | Do not retry automatically |

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `invalid_range` | 422 | The date range is longer than 366 days (`field: start`) or ends before it starts (`field: end`). | `GET /admin/analytics/insights/{name}` |
| `validation_error` | 422 | A field failed validation. | `GET /admin/analytics/insights/{name}` |
| `rate_limited` | 429 | Over the per-address limit. Do not retry before `Retry-After` | `POST /analytics/visits` |

## Changelog

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-19 NON-BREAKING

**Added**
- `POST /analytics/visits`: the public, bodyless visit beacon (`204`, 30 a minute per address).
- Insights `visits_by_device` and `visits_by_country`, and the `visits` value of `unit`.
- Deployment: optional `VISITOR_COUNTRY_HEADER` (default `CF-IPCountry`), read only when `TRUSTED_PROXY_HEADER` is set; the daily `sync.prune_visits` sweep (ops.md).

**Frontend Migration**
- Call `POST /api/v1/analytics/visits` once per visit from the storefront, with no body. Ignore the response.
- Add the two visit insights to the insights screen. Their `unit` is `visits`; show withheld rows as "fewer than 10".
- Make sure the edge network writes the visitor country header, or every country reads `unknown`.

### 2026-10-19 NON-BREAKING

**Added**
- The whole domain: `GET /admin/analytics/insights/{name}` with the five insights.

**Frontend Migration**
- Add an insights screen that calls the route per insight, shows withheld rows as "fewer than 10", and
  never treats a missing row as zero.
