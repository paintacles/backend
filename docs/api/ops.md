# Ops API

## Overview

The Ops domain is the unversioned operations surface: two health probes and the secret-guarded `/internal` routes that a scheduler calls when the app runs without a background worker (serverless mode). The storefront and admin console do not call these; whoever runs the deployment wires them to an external cron. Each sweep mirrors a worker-mode cron one to one, runs the same function inline, and is safe to run twice.

## Base URL

```
(none: these routes are not under /api/v1)
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

20 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

No route here takes a Bearer token. Each route states in its **Access** line what it requires (a shared secret header, a signed token in the query or nothing), and its failures are listed in its own section.

## Headers

| Header | Required | Description |
|---|---|---|
| `X-Task-Secret` | Conditional | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /internal/tasks/pull

Runs up to 10 due background tasks (emails, order releases, syncs) from the task outbox inline; call it at least once a minute in serverless mode.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "executed": 3,
  "failed": 0
}
```

| Field | Type | Notes |
|---|---|---|
| `executed` | integer | Tasks run in this call. |
| `failed` | integer | Tasks that failed and were rescheduled or dead-lettered. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/reconcile-fulfillments

Advances fulfillments that the provider has moved on without a webhook reaching us.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "swept": 4,
  "advanced": 1,
  "failed": 0
}
```

The sweep report (schedule `0 * * * *`; worker-mode equivalent `sync.reconcile_fulfillments`):

| Field | Type | Notes |
|---|---|---|
| `swept` | integer | Fulfillments checked. |
| `advanced` | integer | Fulfillments whose state moved. |
| `failed` | integer | Items that failed and were dead-lettered. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/printify-availability

Re-reads stock for the least recently checked Printify products and takes unbuyable products off the store highlights.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "swept": 10,
  "flags_changed": 1,
  "levels_written": 42,
  "failed": 0,
  "warnings": []
}
```

The sweep report (schedule `*/15 * * * *`; worker-mode equivalent `sync.printify_availability`):

| Field | Type | Notes |
|---|---|---|
| `swept` | integer | Products checked. |
| `flags_changed` | integer | Products whose availability flag changed. |
| `levels_written` | integer | Stock levels written. |
| `failed` | integer | Items that failed and were dead-lettered. |
| `warnings` | array of object | Products taken off the store highlights because they could no longer be bought (also saved to the sync warnings log). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/reconcile-payments

The backstop for lost payment webhooks: re-reads charges and refunds with an unknown outcome and backfills missing invoices.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "charges_confirmed": 1,
  "charges_failed": 0,
  "charges_waiting": 0,
  "refunds_settled": 1,
  "refunds_waiting": 0,
  "invoices_backfilled": 0,
  "skipped": 0,
  "errors": 0
}
```

The sweep report (schedule `*/10 * * * *`; worker-mode equivalent `sync.reconcile_payments`):

| Field | Type | Notes |
|---|---|---|
| `charges_confirmed` | integer | Charge attempts confirmed paid. |
| `charges_failed` | integer | Attempts marked failed. |
| `charges_waiting` | integer | Attempts still waiting on the provider. |
| `refunds_settled` | integer | Refunds completed. |
| `refunds_waiting` | integer | Refunds still waiting. |
| `invoices_backfilled` | integer | Paid orders from the last 7 days that were missing an invoice and got one. |
| `skipped` | integer | Items another sweep held at that moment. |
| `errors` | integer | Items that failed and were dead-lettered. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/printify-shipping

Refreshes Printify's published shipping rates for the products we sell, the fallback used when a live quote is impossible.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "synced": 5,
  "failed": 0,
  "pending": 12
}
```

The sweep report (schedule `0 3 * * *`; worker-mode equivalent `sync.printify_shipping`):

| Field | Type | Notes |
|---|---|---|
| `synced` | integer | Blueprint and print-provider pairs refreshed in this run. |
| `failed` | integer | Pairs that failed (dead letter `shipping.sync`). |
| `pending` | integer | Pairs still waiting for a later run. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/release-held-orders

Backstop that sends every paid order whose production hold has passed to print, in case its release task was lost.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "examined": 2,
  "released": 2
}
```

The sweep report (schedule `*/15 * * * *`; worker-mode equivalent `sync.release_held_orders`):

| Field | Type | Notes |
|---|---|---|
| `examined` | integer | Due orders looked at. |
| `<outcome>` | integer | One count per outcome, such as `released` or `left_for_admin`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/purge-outbox

Daily clean-up of data that should not be kept: finished outbox rows, old search counts, read sync warnings and expired gift recipient audit records.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "purged": 120,
  "search_terms_purged": 30,
  "sync_warnings_purged": 2,
  "gift_records_purged": 1
}
```

The sweep report (schedule `0 4 * * *`; worker-mode equivalent `sync.purge_outbox`):

| Field | Type | Notes |
|---|---|---|
| `purged` | integer | Finished outbox rows older than 14 days that were deleted. |
| `search_terms_purged` | integer | Search term counts older than `SEARCH_LOG_RETENTION_DAYS` (default 90) that were deleted. |
| `sync_warnings_purged` | integer | Read sync warnings older than `SYNC_WARNING_RETENTION_DAYS` (default 180) that were deleted; unread ones are never deleted. |
| `gift_records_purged` | integer | Gift recipient audit records past their `expires_at` (`GIFT_AUDIT_DAYS`, default 90, after the address left the order) that were deleted. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/recommendations

Keeps product recommendations current: counts new sales, folds in refunds and views, rebuilds trending, and refreshes stale similar-product lists.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "count": {
    "orders": 12
  },
  "trending": {
    "rebuilt": true,
    "listed": 20
  }
}
```

The sweep report (schedule `7,37 * * * *`; worker-mode equivalent `catalog.recommendations_refresh`):

| Field | Type | Notes |
|---|---|---|
| `<step>` | object | One entry per step that ran (`count`, `refunds`, `views`, `trending`, `similar`, `guard`, `prune`), each with its own counts. |
| `failed` | array of string | Steps that failed (each is dead-lettered); the others still ran. |
| `skipped` | string | Present, as `another refresh is running`, when another run holds the bookmark. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/notify-health

Raises an error-level alert when outgoing emails keep failing.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "failing": 0,
  "threshold": 5,
  "alert": false
}
```

The sweep report (schedule `5 * * * *`; worker-mode equivalent `sync.notify_health`):

| Field | Type | Notes |
|---|---|---|
| `failing` | integer | Emails currently failing. |
| `threshold` | integer | How many failures raise the alert. |
| `alert` | boolean | True when the alert was raised. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/image-renditions

Backstop that resizes up to 5 product images whose resized versions are still pending.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "processed": 3,
  "done": 3
}
```

The sweep report (schedule `*/10 * * * *`; worker-mode equivalent `catalog.image_renditions`):

| Field | Type | Notes |
|---|---|---|
| `processed` | integer | Images worked on. |
| `<outcome>` | integer | One count per outcome, such as `done`, `retry` or `failed`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/retire-event-products

Deletes the event product of each admin-created order, here and at the print provider, and empties the design file addresses stored for the order's lines, once the order has been fulfilled or cancelled for `BULK_RETIRE_AFTER_DAYS` (7) days. The order itself stays: its item titles, SKUs, quantities and prices are the record of the sale. An order with an open refund request or a refund still in flight, a product another unfinished order or a cart still uses, and a product that is no longer a draft are left for a later run.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "retired": 2,
  "waiting": 1,
  "failed": 0
}
```

The sweep report (schedule `20 5 * * *`; worker-mode equivalent `sync.retire_event_products`). At most 10 orders are handled a run: orders not yet looked at come first, then the ones looked at longest ago, so orders that stay stuck cannot keep newer ones waiting. Running it again changes nothing for an order already retired:

| Field | Type | Notes |
|---|---|---|
| `retired` | integer | Orders whose event product and design file addresses were deleted. |
| `waiting` | integer | Orders held back (open refund, product still in use or no longer a draft); tried again next run. |
| `failed` | integer | Orders where the print provider did not answer; nothing was deleted for them and the next run tries again. Listed under dead letters as `bulk.retire_product`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/abandon-carts

Marks active carts that nobody has touched for `CART_ABANDON_DAYS` as abandoned. Their items are kept; their gift details are dropped. An idle cart with no items stays active but loses its gift details too.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "abandoned": 3
}
```

The sweep report (schedule `30 4 * * *`; worker-mode equivalent `sync.abandon_carts`):

| Field | Type | Notes |
|---|---|---|
| `abandoned` | integer | Carts marked abandoned. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/expire-promotions

Marks promotions past their end, and unused coupons past theirs, as expired; status only.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "promotions_expired": 1,
  "coupons_expired": 14
}
```

The sweep report (schedule `45 4 * * *`; worker-mode equivalent `sync.expire_promotions`):

| Field | Type | Notes |
|---|---|---|
| `promotions_expired` | integer | Active promotions marked expired. |
| `coupons_expired` | integer | Unused coupons marked expired. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/bulk-payment-reminders

Queues the one reminder email for each admin-created order its buyer has not paid for `BULK_PAYMENT_REMINDER_DAYS` (default 3), at most 100 orders per run. An order with a payment in progress, a paid or cancelled order and an ordinary customer order are left alone. Each order is marked when its reminder is queued, so it is never reminded twice, even when its buyer cannot be mailed.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "reminders": 2,
  "skipped": 0
}
```

The sweep report (schedule `40 17 * * *`; worker-mode equivalent `sync.bulk_payment_reminders`):

| Field | Type | Notes |
|---|---|---|
| `reminders` | integer | Reminder emails actually queued. |
| `skipped` | integer | Orders paid or claimed by another run in the meantime, buyers who cannot be mailed, and emails the send gate stopped. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/cart-reminders

Queues the one reminder email for each cart left alone for `CART_REMINDER_HOURS`, at most 100 carts per run.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "cart_reminders": 4
}
```

The sweep report (schedule `10,40 * * * *`; worker-mode equivalent `sync.cart_reminders`):

| Field | Type | Notes |
|---|---|---|
| `cart_reminders` | integer | Reminder emails actually queued. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/review-requests

Queues the review request email 7 days after delivery and the one reminder at day 30 for products still unreviewed.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "review_requests": 6,
  "review_reminders": 2,
  "skipped": 1
}
```

The sweep report (schedule `30 9 * * *`; worker-mode equivalent `sync.review_requests`):

| Field | Type | Notes |
|---|---|---|
| `review_requests` | integer | Request emails queued. |
| `review_reminders` | integer | Reminder emails queued. |
| `skipped` | integer | Orders decided without an email (opted out, deleted account, everything reviewed). |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/review-aggregates

Compares every product's rating counters with its approved reviews and rewrites any that differ.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "checked": 120,
  "repaired": 0
}
```

The sweep report (schedule `15 4 * * *`; worker-mode equivalent `sync.review_aggregates`):

| Field | Type | Notes |
|---|---|---|
| `checked` | integer | Products compared. |
| `repaired` | integer | Products whose counters were wrong and were rewritten; anything above 0 is worth a look. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/prune-visits

Deletes anonymous visit tallies older than the 26-month retention window, one day at a time.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "swept": 31
}
```

The sweep report (schedule `40 4 * * *`; worker-mode equivalent `sync.prune_visits`):

| Field | Type | Notes |
|---|---|---|
| `swept` | integer | Tallies deleted. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/wishlist-digest

Queues this hour's back-in-stock emails for saved items; it acts only on Saturdays between 10:00 and 15:59 UTC.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "wishlist_digests": 25
}
```

The sweep report (schedule `20 10-15 * * 6`; worker-mode equivalent `sync.wishlist_digest`):

| Field | Type | Notes |
|---|---|---|
| `wishlist_digests` | integer | Digest emails queued in this run. |
| `skipped` | string | Present, as `not_digest_window`, when called outside the Saturday window. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### POST /internal/sync/promotion-rewards

One bounded pass of everything that finds customers for promotions: announcements, loyalty coupons, hidden finds, reminders, and returning lapsed order holds.

**Access:** Scheduler call, authenticated by the `X-Task-Secret` header  
**Rate limit:** `200/minute`

**Request**

Headers:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `X-Task-Secret` | string | Yes | - | The shared secret `TASK_PULL_SECRET`. Missing or wrong is `401 bad_task_secret`; when the server has none configured the routes answer `503 pull_unconfigured`. |

**Response**

`200` `application/json`

```json
{
  "holds_released": 1,
  "announced": 50,
  "loyalty_issued": 3,
  "eggs_found": 0,
  "reminders": 0
}
```

The sweep report (schedule `3,18,33,48 * * * *`; worker-mode equivalent `sync.promotion_rewards`):

| Field | Type | Notes |
|---|---|---|
| `holds_released` | integer | Unpaid orders whose promotion place was given back. |
| `announced` | integer | Announcement emails queued. |
| `loyalty_issued` | integer | Loyalty coupons issued. |
| `eggs_found` | integer | Hidden finds handed out. |
| `reminders` | integer | Halfway and 48-hour reminders queued. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `401` | The `X-Task-Secret` header is missing or wrong |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |
| `503` | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `bad_task_secret` | 401 | null | - | The `X-Task-Secret` header is missing or wrong. |
| `pull_unconfigured` | 503 | null | - | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

### GET /health

Liveness probe: answers while the process is up, without touching any dependency.

**Access:** Public

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "status": "ok"
}
```

| Field | Type | Notes |
|---|---|---|
| `status` | string | Always `ok`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

No route-specific error codes beyond the domain-wide ones.

### GET /ready

Readiness probe: answers only when the app can reach its database.

**Access:** Public

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
{
  "status": "ready"
}
```

On success `200`; when the database cannot be reached the status is `503` with `{"status": "not_ready"}`.

| Field | Type | Notes |
|---|---|---|
| `status` | string | `ready`, or `not_ready` with HTTP 503. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

No route-specific error codes beyond the domain-wide ones.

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
| `validation_error` | 422 | A path, query or body value failed validation. `field` is the first failing field; `meta.errors` lists every failure as `{field, type, message}`. The submitted value is never echoed back. |
| `payload_too_large` | 413 | The request body is over the size limit for the route. |
| `rate_limited` | 429 | Too many requests. Wait for the number of seconds in the `Retry-After` header, then retry. `meta.limit` names the limit hit. |

An unexpected server failure returns `500`. Its body is not guaranteed to use the envelope, so do not parse it and do not retry automatically; report the `X-Request-ID`.

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `bad_task_secret` | 401 | The `X-Task-Secret` header is missing or wrong. | `POST /internal/sync/abandon-carts`; `POST /internal/sync/bulk-payment-reminders`; `POST /internal/sync/cart-reminders`; `POST /internal/sync/expire-promotions`; `POST /internal/sync/image-renditions`; `POST /internal/sync/notify-health`; `POST /internal/sync/printify-availability`; `POST /internal/sync/printify-shipping`; `POST /internal/sync/promotion-rewards`; `POST /internal/sync/prune-visits`; `POST /internal/sync/purge-outbox`; `POST /internal/sync/recommendations`; `POST /internal/sync/reconcile-fulfillments`; `POST /internal/sync/reconcile-payments`; `POST /internal/sync/release-held-orders`; `POST /internal/sync/retire-event-products`; `POST /internal/sync/review-aggregates`; `POST /internal/sync/review-requests`; `POST /internal/sync/wishlist-digest`; `POST /internal/tasks/pull` |
| `pull_unconfigured` | 503 | The server has no `TASK_PULL_SECRET`, so the scheduler routes are disabled. | `POST /internal/sync/abandon-carts`; `POST /internal/sync/bulk-payment-reminders`; `POST /internal/sync/cart-reminders`; `POST /internal/sync/expire-promotions`; `POST /internal/sync/image-renditions`; `POST /internal/sync/notify-health`; `POST /internal/sync/printify-availability`; `POST /internal/sync/printify-shipping`; `POST /internal/sync/promotion-rewards`; `POST /internal/sync/prune-visits`; `POST /internal/sync/purge-outbox`; `POST /internal/sync/recommendations`; `POST /internal/sync/reconcile-fulfillments`; `POST /internal/sync/reconcile-payments`; `POST /internal/sync/release-held-orders`; `POST /internal/sync/retire-event-products`; `POST /internal/sync/review-aggregates`; `POST /internal/sync/review-requests`; `POST /internal/sync/wishlist-digest`; `POST /internal/tasks/pull` |

## Changelog

### 2026-11-10 (bulk payment reminders) NON-BREAKING

**Added**
- `POST /internal/sync/bulk-payment-reminders` (worker `sync.bulk_payment_reminders`, cron `40 17 * * *`): queues the one reminder email for each admin-created order unpaid after `BULK_PAYMENT_REMINDER_DAYS` days. The cron repo needs a matching job: see `docs/cron/jobs.json`.

### 2026-11-10 (retire event products) NON-BREAKING

**Added**
- `POST /internal/sync/retire-event-products` (worker `sync.retire_event_products`, cron `20 5 * * *`): deletes the event product and stored design file addresses of admin-created orders `BULK_RETIRE_AFTER_DAYS` days after they are fulfilled or cancelled. The cron repo needs a matching job: see `docs/cron/jobs.json`.

### 2026-10-23 NON-BREAKING

**Changed**
- A gift order still waiting for the owner is reminded again every `GIFT_REMINDER_HOURS` (6), up to
  `GIFT_REMINDER_MAX` (new, default 4) reminders in all, instead of once. The `gift.remind_owner`
  payload gains an optional `attempt`.
- `gift_recipient_records.reason` is constrained to `sent`, `suppressed`, `cancelled`, `refunded` or
  `expired`.
- `gift.forget_recipient_email` is queued when the order is placed (only for an order with a
  recipient email), not at payment, so an order that is never paid is covered too.
- `POST /internal/sync/abandon-carts` also clears the gift details of idle carts with no items. The
  carts stay `active` and `abandoned` does not count them.

### 2026-10-22 NON-BREAKING

**Changed**
- A gift recipient's address that leaves the order is kept in an encrypted audit record for
  `GIFT_AUDIT_DAYS` (default 90). `POST /internal/sync/purge-outbox` deletes expired records and reports
  `gift_records_purged`.
- `POST /internal/sync/abandon-carts` also clears a cart's gift details when it marks it abandoned.
- The `gift.remind_owner` task answers `skipped` (was `noop`) when no owner could be written to.

**Frontend Migration**
- None required.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Serverless cron surface. Every route needs `X-Task-Secret: $TASK_PULL_SECRET`
(401 without it, 503 when unconfigured). These mirror the worker-mode taskiq
crons 1:1, same run functions, inline execution.

| Worker cron | Serverless route | Schedule |
|---|---|---|
| `sync.reconcile_fulfillments` hourly | `POST /internal/tasks/pull` (queued rows) + `POST /internal/sync/reconcile-fulfillments` | hourly |
| `sync.printify_availability` every 15 min | `POST /internal/sync/printify-availability` | `*/15 * * * *` |
| `sync.reconcile_payments` every 10 min | `POST /internal/sync/reconcile-payments` | `*/10 * * * *` |
| `sync.release_held_orders` every 15 min (backstop) | `POST /internal/sync/release-held-orders` | `*/15 * * * *` |
| `sync.printify_shipping` daily | `POST /internal/sync/printify-shipping` | `0 3 * * *` |
| `sync.purge_outbox` daily | `POST /internal/sync/purge-outbox` | `0 4 * * *` |
| `sync.abandon_carts` daily | `POST /internal/sync/abandon-carts` | `30 4 * * *` |
| `sync.retire_event_products` daily | `POST /internal/sync/retire-event-products` | `20 5 * * *` |
| `sync.bulk_payment_reminders` daily | `POST /internal/sync/bulk-payment-reminders` | `40 17 * * *` |
| `sync.expire_promotions` daily | `POST /internal/sync/expire-promotions` | `45 4 * * *` |
| `sync.cart_reminders` every 30 min | `POST /internal/sync/cart-reminders` | `10,40 * * * *` |
| `sync.wishlist_digest` hourly, acts only Saturday 10:00 to 15:59 UTC | `POST /internal/sync/wishlist-digest` (call hourly) | `20 10-15 * * 6` |
| `sync.review_requests` daily | `POST /internal/sync/review-requests` | `30 9 * * *` |
| `sync.review_aggregates` daily | `POST /internal/sync/review-aggregates` | `15 4 * * *` |
| `sync.prune_visits` daily | `POST /internal/sync/prune-visits` | `40 4 * * *` |
| `sync.promotion_rewards` every 15 min | `POST /internal/sync/promotion-rewards` | `3,18,33,48 * * * *` |
| `sync.notify_health` hourly | `POST /internal/sync/notify-health` | `5 * * * *` |
| `catalog.image_renditions` every 10 min (backstop) | `POST /internal/sync/image-renditions` | `*/10 * * * *` |
| `catalog.recommendations_refresh` twice an hour | `POST /internal/sync/recommendations` | `7,37 * * * *` |

Example (cron-job.org / GitHub Actions / systemd, or any external cron):

```bash
curl -XPOST https://YOUR_API/internal/sync/printify-availability \
  -H "X-Task-Secret: $TASK_PULL_SECRET"
```

Responses are the sweep reports (`{swept, flags_changed, levels_written,
failed, warnings}` / `{swept, advanced, failed}`). `warnings` lists the products the availability sweep took off the
store highlights because they could no longer be bought (each is also saved to the sync warnings log, admin.md). Per-item failures dead-letter to
`dead_letters`; rows never 500-loop the cron.

### Review emails and rating repair

`POST /internal/sync/review-requests` sends the one request email for orders delivered at least
`REVIEW_REQUEST_DELAY_DAYS` (7) ago and the one reminder at `REVIEW_REMINDER_DAY` (30), only for products
still unreviewed and inside their window. Each order is decided once, whether or not an email went out
(opted out, deleted account, everything reviewed). Report: `{review_requests, review_reminders, skipped}`.
`POST /internal/sync/review-aggregates` compares every product's rating counters with its approved
reviews and rewrites any that differ. Report: `{checked, repaired}`; anything above 0 repaired is worth a look.
Both are safe to run twice.
`POST /internal/sync/prune-visits` deletes anonymous analytics visit tallies from before the first of the
month 26 months back, one day at a time. Report: `{swept}` (tallies deleted); safe to run twice.

### Abandoned carts

`POST /internal/sync/abandon-carts` (worker mode: `sync.abandon_carts`, cron `30 4 * * *`; both run
`workers.tasks.sync.run_abandon_carts`) marks active carts with items that were last touched more
than `CART_ABANDON_DAYS` (default 30, 1 to 365) ago as `abandoned`. Report: `{abandoned}`. The items
are kept, the gift details (message, recipient name and email) are cleared, and `updated_at`
keeps the customer's last touch. The customer's next `POST /orders/carts`
reactivates the latest abandoned cart with its items. An idle cart with no items is not marked
abandoned and is not counted in the report, but its gift details are cleared in the same pass.

### Expired promotions

`POST /internal/sync/expire-promotions` (worker mode: `sync.expire_promotions`, cron `45 4 * * *`; both run
`workers.tasks.sync.run_expire_promotions`) marks active promotions past their end `expired` and unused
coupons past theirs `expired`. Report: `{promotions_expired, coupons_expired}`. It changes status
only: nothing is deleted, and customers already see these as archived without waiting for it.

### Cart reminders

`POST /internal/sync/cart-reminders` (worker mode: `sync.cart_reminders`, cron `10,40 * * * *`; both
run `workers.tasks.sync.run_cart_reminders`) queues the one reminder email for each active cart that
has been untouched for `CART_REMINDER_HOURS` (default 48, 1 to 720, and always less than
`CART_ABANDON_DAYS` in hours) and not longer than that plus 72 hours. Report: `{cart_reminders}`.
Bounded to 100 carts a run and safe to run twice: the cart records `reminded_at`, taken with one
conditional update just before the email is queued (nothing is locked while carts are priced, and a
cart the customer touched in the meantime is skipped). Only emails actually queued are counted in
the report; a customer who cannot be mailed (suppressed address) is still marked, so the cart does
not come back every run. The email goes through the outbox, so the worker or `/internal/tasks/pull`
must be running.

### Promotion rewards

`POST /internal/sync/promotion-rewards` (worker mode: `sync.promotion_rewards`, cron
`3,18,33,48 * * * *`; both run `workers.tasks.sync.run_promotion_rewards`) does, in one bounded pass:
sends announcements of promotions that asked for one (a batch at a time), issues loyalty coupons to
customers who now qualify, hands out hidden finds to customers who met their rule, and sends
halfway and 48-hour reminders, and gives back the promotion places of orders left unpaid for
`PROMOTION_HOLD_HOURS` (promotions.md). Report: `{holds_released, announced, loyalty_issued, eggs_found, reminders}`. Safe to
run twice: a coupon and each email are recorded once per customer and stage. A large audience is
reached over several runs. `REWARD_SETTLE_DAYS` (default 30, 0 to 365) is how long after delivery an
order counts toward a reward. The emails go through the outbox, so the worker or `/internal/tasks/pull`
must be running.

### Payment reconcile sweep

`POST /internal/sync/reconcile-payments` (worker mode: taskiq task
`sync.reconcile_payments`, cron `*/10 * * * *`; both run
`workers.tasks.sync.run_reconcile_payments`). It is the backstop for lost
webhooks and unknown outcomes:

- charge attempts `initiated` > 2 min (looked up by reference; `abandoned` and
  failed after 10 min if the provider never saw them), `pending` /
  `requires_action` > 15 min (re-read from the provider; `requires_action`
  expires after 24 h);
- refunds `initiated` (the POST is replayed with the same idempotency key) or
  `pending` > 2 min (re-read);
- recently paid orders (last 7 days) missing an invoice.

Each item is locked per order with SKIP LOCKED and committed on its own, so a
sweep never blocks a webhook for long and a failing item is dead-lettered
(`payments.reconcile_*`) while the rest continue. Response:
`{charges_confirmed, charges_failed, charges_waiting, refunds_settled,
refunds_waiting, invoices_backfilled, skipped, errors}`.

Operator alerts (dead letters, task `payments.<kind>`): `charge_mismatch`,
`paid_order_not_payable` (refund needed), `invoice_failed`, `refund_failed`,
`refund_mismatch`, `credit_note_failed`, `customer_mapping_conflict`,
`duplicate_charge` (the customer was charged twice for one order; the duplicate attempt is recorded with status `duplicate`).

A `charge_mismatch` freezes that attempt (ledger status `mismatch`, evidence on the row) and
blocks new attempts on the order (`payment_under_review`) until an operator resolves it. Both
`charge_mismatch` and `duplicate_charge` open a **payment review** (`docs/api/payments.md`, payment
review desk): the operator refunds the captured charge through Paintacles or closes it as handled
externally. A refund the provider fails raises `refund_failed` and reopens the review.

Dead letters are upserted by (task, key) and safe under concurrent sweeps: an overlapping sweep
updates the row (attempts + 1) instead of failing.

### Production hold: how paid orders reach print

When payment is confirmed the order gets a `fulfillment_release_at` and a `fulfillment.release_order`
outbox row scheduled for that time (written in the payment's transaction, so a rolled-back payment
schedules nothing). The release itself:

- **Primary path:** the outbox row. In worker mode the relay (every minute) pumps due rows to
  taskiq; in serverless mode `POST /internal/tasks/pull` runs them. **Hit `/internal/tasks/pull`
  at least once a minute** or holds will end late.
- **Backstop:** `POST /internal/sync/release-held-orders` (or the taskiq cron) releases any order
  whose time has passed, in case a task was lost. Both call the same locked per-order function,
  so a second run on an already released or cancelled order does nothing.
- **What it will not do automatically:** an order with an open refund request or payment review, or
  whose routing rationale says no provider holds stock, is left for an admin (review queue).
  A failure where nothing was sent (missing provider ids, rate limited) retries with backoff
  (10 min, 20 min, ... capped at 6 h; dead letter `fulfillment.auto_release`). A failure whose
  outcome is unknown (a timeout after the request left) is **never** retried automatically,
  because a retry could create a second Printify order: the order is left for an admin
  (dead letter `fulfillment.auto_release_ambiguous`, review-queue item).

**Gift orders are the exception.** A paid gift order gets the same `fulfillment_release_at` (the
customer's refund window) but no `fulfillment.release_order` row, and the release sweep skips it:
`release_order` answers `gift`. Instead a `gift.remind_owner` outbox row is scheduled for
`fulfillment_release_at` plus `GIFT_REMINDER_HOURS` (default 6); when it runs and the order is still
paid and unsent, every active owner gets the `admin_gift_waiting` email (it carries the order number
and the wait, never the message or the customer). The run answers `sent`, `noop` (nothing to remind
about) or `skipped` when no owner could be written to (every address suppressed); a skipped alert is
logged as `notify.staff_alert_lost`. It rides the same `/internal/tasks/pull`, so there is no separate
schedule. A failed run is a dead letter `gift.remind_owner`.

While the order is still waiting, each run (`sent` or `skipped`) queues the next reminder
`GIFT_REMINDER_HOURS` later, as a new `gift.remind_owner` row with payload
`{"order_id", "attempt"}` (the first row has no `attempt`, read as 1) and dedupe key
`order:{id}:gift-reminder:{attempt}`. Each reminder is its own email (the first keeps the key
`admin:gift:{id}:reminder:{admin}`, the later ones `admin:gift:{id}:reminder:{attempt}:{admin}`), so
the sender does not collapse them into the first. There are at most
`GIFT_REMINDER_MAX` reminders (default 4, so over a day with the defaults); after the last, the order
waits in the review queue (`gift_awaiting_owner`) with no more email. A `noop` (sent, cancelled or
refunded meanwhile) queues nothing.

Two more per-gift tasks, both on the same `/internal/tasks/pull` with no schedule of their own, carry
only the order id (the recipient's email address is never copied into an outbox row):

- `gift.recipient_check_in`: queued when the gift is reported delivered, to run `GIFT_RECIPIENT_DELAY_HOURS`
  (default 24) later. It reads the address from the order, sends the one `gift_check_in` email and
  takes the address off the order. It waits (no-op) if the gift is not delivered, and takes the address
  off without sending if the order was cancelled or refunded or the address is suppressed. A provider
  failure keeps the address for the retry.
- `gift.forget_recipient_email`: queued when the order is placed (only if it has a recipient email), to
  run `GIFT_EMAIL_KEEP_DAYS` (default 90) later; it takes off the order an address that was never
  used. An order that is never paid is covered too.

Whenever the address leaves the order (sent, suppressed, cancelled, refunded or expired), it moves to
an audit record, `gift_recipient_records`: one row per order, the address encrypted, the reason, and
`expires_at` = then + `GIFT_AUDIT_DAYS` (default 90). It is never used to write to anyone, and the daily
`sync.purge_outbox` deletes it after `expires_at`. There is no route that reads it.

The owners are also emailed (`admin_gift_paid`) the moment a gift order is paid.

### Printify shipping rates

`sync.printify_shipping` refreshes Printify's published shipping rates for the products we sell,
a few `(blueprint, print provider)` pairs per run, least recently synced first (catalog calls are
limited to 60 a minute). These rates are the **fallback** when Printify cannot be asked for a live
quote, and are only used while younger than `SHIPPING_MAX_AGE_HOURS`. Importing a new product queues
one sync for it. Failures dead-letter as `shipping.sync` and rate limiting ends the batch quietly.

### Outbox and search-count retention

`sync.purge_outbox` is the daily clean-up of data that should not be kept. It deletes finished (`done`)
outbox rows older than 14 days, and the anonymous per-day search term counts older than
`SEARCH_LOG_RETENTION_DAYS` (default 90, 1 to 730), and sync warnings that were marked read more than
`SYNC_WARNING_RETENTION_DAYS` ago (default 180, 1 to 3650; unread warnings are never deleted), and gift
recipient audit records past their `expires_at` (`GIFT_AUDIT_DAYS`, default 90, 1 to 3650). Its report is
`{"purged": n, "search_terms_purged": n, "sync_warnings_purged": n, "gift_records_purged": n}`.
Outbox rows: They hold the rendered
emails, some with live links (confirm email, reset password) until those expire. Failed rows and dead
letters are left for an operator. When a customer deletes their account their finished email rows are
removed at once.

### Recommendations refresh

`catalog.recommendations_refresh` keeps product recommendations current (catalog.md, Recommendations). One run,
in order, each step bounded and safe to repeat:

1. **count**: newly paid orders, oldest first, up to 500. An order counts 24 hours after payment, and only if it
   is still paid, routed or fulfilled, so a quick cancel or refund never counts. A bookmark (`cursor_at`,
   `cursor_id`) moves in the same transaction as the counters, so no order is counted twice or lost.
2. **refunds**: approved refunds, oldest decision first, up to 500 a batch, are folded into each product's refund
   rate, once each (a second bookmark, `refund_cursor_at`/`refund_cursor_id`). A refund decided after the sale
   settled and before the count step has reached that sale waits, and the refunds behind it with it, so none is
   skipped. Products whose rate changed are re-judged at once.
3. **views**: the day's anonymous view counts are folded into the counters and deleted.
4. **trending**: the trending list is rebuilt when sales or views changed it, at most once an hour.
5. **similar**: up to 100 lists are recomputed: products with none, then those whose title or tags changed, then
   the longest unrefreshed (every list is rechecked about monthly, as a safety net). A recomputed product is also
   pushed into the lists of the products most like it, so a new product appears beside its neighbours at once. A
   list that takes more than 3 seconds to compute is stored empty (`slow` in the report). It reads
   the search index.
6. **guard**: once a day, the catalog's average refund rate is recomputed and every product with sales or refunds is
   re-judged against it, which also lets flags lift as evidence fades (catalog.md, Refund guard).
7. **prune**: once a day, counters untouched for two years are deleted.

Only one run works at a time: a run that finds another holding the bookmark returns
`{"skipped": "another refresh is running"}` at once, so the worker schedule and the serverless route can both
be on. An admin can force this work for a group of products (`POST /catalog/recommendations/refresh`, catalog.md): small
groups are rebuilt at once and large ones are put at the front of step 5's queue.

A step that fails is recorded as a dead letter (`catalog.recommendations_refresh`, key = the step name)
and shown under `failed` in the report; the other steps still run, and the next run tries again.
`GET /catalog/recommendations/status` (admin) shows how far orders are counted and what is waiting.

### Resized product images

Adding or importing images queues one `catalog.image_renditions` run (primary path); the */10 sweep is the
backstop. A run resizes up to 5 pending images (fetch, Pillow, upload to R2) and queues another run while any
are left. A transient failure (source 5xx or timeout, R2 trouble) is retried by later runs up to 5 times; a
source that can never work (wrong type, too large, host not allowed) is marked failed once. Failures show on the
image row (`rendition_status`, `rendition_error`), and `POST /catalog/products/{id}/images/renditions` resets
a product's images. In serverless mode each run resizes inline, so the pull request that executes it takes a
few seconds per image.

A changed or removed supplier image queues one `catalog.image_cleanup` outbox row after 60 seconds. It
deletes the old R2 mirror and resized copies only when no picture row still references them; a storage
failure is retried and then dead-lettered, leaving the files in place.
