# MCP API

## Overview

The Model Context Protocol (MCP) domain enables autonomous AI shopping agents to interact with
Paintacles via a stateless JSON-RPC 2.0 protocol over HTTP POST. Agents can browse products,
manage carts, calculate quotes, and initiate orders.

## Base URL

```
/api/v1/mcp
```

## Authentication

Public tools (`initialize`, `ping`, `tools/list`, catalog search, and reviews) can be invoked anonymously without an `Authorization` header.
Mutating operations and private customer resources require a scoped agent Personal Access Token
(`Authorization: Bearer pnt_agent_<secret>`) created by a signed-in customer via `POST /api/v1/customers/agent-tokens`.

## Headers

| Header | Required | Description |
|---|---|---|
| `Authorization` | No (for public tools); Yes (for customer-scoped tools) | `Bearer pnt_agent_<secret>` |
| `Content-Type` | Yes (POST) | `application/json` |
| `X-Request-ID` | No | Request correlation identifier |

## Routes

### POST /

Executes a stateless JSON-RPC 2.0 Model Context Protocol request. Supports `initialize`, `ping`, `tools/list`, and `tools/call`.

**Access:** Public for discovery and read-only catalog tools; Scoped Bearer token (`pnt_agent_...`) for private customer tools.  
**Rate limit:** `120/minute`

**Request**

Body: `application/json` (Standard JSON-RPC 2.0 request payload)

| Field | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `jsonrpc` | string | Yes | Must be `"2.0"` | JSON-RPC version |
| `method` | string | Yes | - | RPC method name (`initialize`, `ping`, `tools/list`, `tools/call`) |
| `params` | object | No | - | Method parameters |
| `id` | string \| integer | No | - | Request identifier (omitted for notifications) |

**Response**

`200 OK` (or `204 No Content` for notifications)

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "protocolVersion": "2024-11-05",
    "capabilities": {
      "tools": {"listChanged": false},
      "resources": {},
      "prompts": {}
    },
    "serverInfo": {
      "name": "paintacles",
      "version": "0.1.0"
    }
  }
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | RPC request processed (includes protocol errors returned as JSON-RPC error objects) |
| `204` | Success for notification (no id) |
| `400` | Parse error: invalid JSON body |
| `401` | Invalid, expired, or revoked agent token |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error |

**Error Codes**

Errors use standard JSON-RPC 2.0 error responses with code, message, and optional structured data:

| Code | HTTP | Description |
|---|---|---|
| `-32700` | 400 | Parse error: Invalid JSON |
| `-32600` | 200 | Invalid Request |
| `-32601` | 200 | Method not found |
| `-32602` | 200 | Invalid params |
| `-32603` | 200 | Internal error |
| `-32003` | 200 | Insufficient scope for tool |
| `-32004` | 200 | Spend limit exceeded |
| `-32005` | 200 | Price changed during conversation |

### GET /

Liveness probe and protocol capability discovery endpoint for the MCP transport.

**Access:** Public  
**Rate limit:** `60/minute`

**Request**

None.

**Response**

`200 OK`

```json
{
  "status": "healthy",
  "transport": "stateless_http_post",
  "endpoint": "/api/v1/mcp",
  "protocolVersion": "2024-11-05"
}
```

**Status Codes**

| Code | When |
|---|---|
| `200` | MCP server transport is active and ready |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error |

**Error Codes**

Errors use the standard error envelope.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

## Registered Tools

| Tool | Required Scope | Arguments | Description |
|---|---|---|---|
| `search_catalog` | None (Public) | `query` (str), `category_slug` (str, opt), `limit` (int, 1-10) | Search active store catalog with token budgeting |
| `get_product_details` | None (Public) | `product_id_or_slug` (str) | Fetch variants, pricing, and specs for a product |
| `list_categories` | None (Public) | None | List public categories and product groupings |
| `get_product_reviews` | None (Public) | `product_id` (str), `limit` (int, 1-5) | Retrieve reviews protected by XML injection boundaries |
| `get_cart_recommendations` | `catalog:read` | `limit` (int, 1-5) | Cross-sell and trending product recommendations |
| `get_active_cart` | `cart:read` | None | Active cart contents, line breakdown, and subtotal |
| `add_item_to_cart` | `cart:write` | `variant_id` (str), `quantity` (int, 1-99) | Add variant quantity to customer active cart |
| `remove_cart_item` | `cart:write` | `line_id` (str) | Remove line item from active cart |
| `preview_cart` | `cart:read` | `lines` (array of `{variant_id, quantity}`) | Simulate pricing and availability without DB mutation |
| `get_wishlist` | `wishlist:read` | None | Retrieve saved customer wishlist items |
| `save_to_wishlist` | `wishlist:write` | `variant_id` (str) | Save variant to customer wishlist |
| `move_wishlist_to_cart` | `wishlist:write` | `variant_id` (str), `quantity` (int, 1-99) | Move saved item from wishlist directly to active cart |
| `get_customer_addresses` | `addresses:read` | None | Retrieve saved customer shipping destinations |
| `quote_checkout` | `quotes:read` | `address_id` (str, opt), `destination` (obj, opt), `currency` (str, opt) | Calculate exact shipping, taxes, discounts, and total |
| `apply_promo_code` | `cart:write` | `code` (str) | Apply promotional discount code to active cart |
| `remove_promo_code` | `cart:write` | None | Remove applied promotion code from active cart |
| `configure_gift` | `cart:write` | `is_gift` (bool), `message` (str, opt), `recipient_name` (str, opt), `recipient_email` (str, opt) | Configure gift packaging and card note |
| `place_order` | `checkout:create` | `expected_total_minor` (int), `address_id` (str, opt), `shipping_address` (obj, opt), `idempotency_key` (str, opt) | Commit cart to pending order with price protection |
| `pay_with_saved_card` | `checkout:pay` | `order_id` (str), `saved_card_id` (str, opt) | Authorize payment via tokenized saved card subject to spend caps |
| `get_payment_approval_link` | `checkout:create` | `order_id` (str) | Generate customer 1-click review and checkout link |
| `get_order_status` | `orders:read` | `order_id` (str, opt) | Retrieve order status and live carrier tracking link |
| `cancel_pending_order` | `orders:cancel` | `order_id` (str), `reason` (str, opt) | Cancel pre-production order with automatic full refund |

## Resources

MCP clients can discover and read resources via `resources/list` and `resources/read`:

| URI | MIME Type | Scope Required | Description |
|---|---|---|---|
| `paintacles://catalog/categories` | `application/json` | None (Public) | Taxonomy and category list for browsing |
| `paintacles://cart/active` | `application/json` | `cart:read` | Customer's active cart breakdown |
| `paintacles://orders/latest` | `application/json` | `orders:read` | Customer's most recent order and tracking |
| `paintacles://orders/{order_id}` | `application/json` | `orders:read` | Snapshot of a specific customer order |
| `paintacles://agent/permissions` | `application/json` | None (Context-aware) | Active granted scopes, remaining spend limits, and complete system permission catalog |

## Prompts

MCP clients can discover and instantiate structured concierge prompt workflows via `prompts/list` and `prompts/get`:

| Prompt | Arguments | Description |
|---|---|---|
| `recommend_gift` | `recipient` (opt), `occasion` (opt), `budget_usd` (opt) | Seasonal gift recommendation guide |
| `size_and_fit_advisor` | `product_title` (req), `preferred_fit` (opt) | Apparel sizing recommendation guide |

## Error Codes

Every standard HTTP error response uses the standard envelope:

```json
{
  "error": {
    "code": "invalid_agent_token",
    "message": "Agent token not recognized",
    "field": null,
    "meta": null
  }
}
```

## Changelog

- **2026-11-06**: Included canonical storefront `url` in `search_catalog` and `get_product_details` MCP responses so clients resolve directly to `FRONTEND_BASE_URL`.
- **2026-11-06**: Initial release of Model Context Protocol (MCP) serverless transport.
