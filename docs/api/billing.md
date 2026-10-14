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

Query: `page` (default 1), `page_size` (default 20, max 100). Response `{items, total, page, page_size, pages}`:

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID string | Pass as `saved_card_id` when paying |
| `last4` | string | |
| `expiry_month` | integer | 1 to 12 |
| `expiry_year` | integer | 4 digits |
| `created_at` | ISO 8601 UTC | |

Card numbers, tokens and provider ids are never returned. Expired cards still list; paying with one returns `404 card_not_found`. Cards are only saved when the customer passes `save_card: true` on a successful payment.

**Status Codes**: `200`, `401`, `403`, `422 validation_error` (bad paging).

### DELETE /cards/{card_id}

Removes a saved card so it can no longer be used; idempotent (a second call also returns `204`).

**Status Codes**: `204 No Content`, `401`, `403`, `404 card_not_found` (unknown or not yours).

### GET /invoices

Lists the caller's invoices, newest first. Same paging as above.

**Response item** (also the shape of the next two routes):

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID string | |
| `number` | string | `INV-<year>-<6 digits>`, gapless per year |
| `order_id` | UUID string | One invoice per order |
| `currency` | string | `USD` |
| `subtotal_minor`, `discount_minor`, `shipping_minor`, `tax_minor`, `total_minor` | integer | `total = subtotal - discount + shipping + tax`, always |
| `tax_rule`, `shipping_rule` | string | Plain-language rule that produced the amount, e.g. `GH 15.0%` |
| `status` | enum string | `issued` or `void` |
| `issued_at` | ISO 8601 UTC | |
| `lines[]` | array | `position`, `sku`, `title`, `quantity`, `unit_minor`, `line_total_minor` |

An invoice is a snapshot of the order at payment time and never changes. It is issued right after a payment is confirmed; for a short window after payment it may not exist yet (`404`), so retry briefly.

### GET /invoices/{invoice_id}

One invoice. **Errors**: `404 invoice_not_found` (unknown or not yours).

### GET /orders/{order_id}/invoice

The invoice for an order. **Errors**: `404 invoice_not_found`.

### GET /admin/invoices

Admin: all invoices, paged. **Status Codes**: `200`, `401`, `403`.

### GET /admin/credit-notes

Admin: all credit notes, paged. Item fields: `id`, `number` (`CN-<year>-<6 digits>`), `invoice_id`, `amount_minor`, `tax_minor` (the tax included in the refunded amount), `reason`, `issued_at`.

## Error Codes

| Code | HTTP | When |
|------|------|------|
| `card_not_found` | 404 | Saved card unknown or not yours |
| `invoice_not_found` | 404 | Invoice unknown or not yours |
| `validation_error` | 422 | Bad `page` / `page_size` |
| `unauthenticated`, `token_expired`, `invalid_token` | 401 | Authentication |
| `forbidden_role` | 403 | Wrong role |
| `rate_limited` | 429 | Respect `Retry-After` |

## Changelog

### 2026-10-14 NON-BREAKING

**Added**
- New domain: `GET /cards`, `DELETE /cards/{card_id}`, `GET /invoices`, `GET /invoices/{invoice_id}`, `GET /orders/{order_id}/invoice`, `GET /admin/invoices`, `GET /admin/credit-notes`.

**Frontend Migration**
- Add a "Pay with saved card" option using `GET /cards` and `saved_card_id` on pay.
- Show the invoice link on paid orders via `GET /orders/{order_id}/invoice`.
