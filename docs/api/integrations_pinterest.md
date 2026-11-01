# Pinterest Integration API

## Overview

The Pinterest Shopping integration generates an RSS 2.0 XML product feed conforming to the Google Merchant Center / Pinterest Catalog specifications. Pinterest's catalog crawler (`Pinterestbot`) fetches this feed on a recurring schedule to ingest and update dynamic shoppable Product Pins.

Only products with status `active` are included. Products whose `metafields.channels.pinterest` is explicitly set to `false` are excluded.

## Base URL

```
/api/v1/integrations/pinterest
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

1 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

No route here takes a Bearer token.

## Headers

| Header | Required | Description |
|---|---|---|
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### GET /feed.xml

Download the Pinterest shopping catalog RSS 2.0 XML feed. `<g:image_link>` and `<g:additional_image_link>` point to the primary high-resolution WebP rendition hosted on Cloudflare R2 when renditions exist, falling back to the supplier mockup URL only while renditions are pending.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/xml`

```xml
<?xml version="1.0" encoding="utf-8"?>
<rss xmlns:g="http://base.google.com/ns/1.0" version="2.0">
  <channel>
    <title>Paintacles Catalog</title>
    <link>https://paintacles.com</link>
    <description>Paintacles product catalog for Pinterest Shopping</description>
    <item>
      <g:id>SKU-12345</g:id>
      <g:item_group_id>sunset-mug-k3x9q2m7</g:item_group_id>
      <g:title>Sunset Ceramic Mug</g:title>
      <g:description>Handcrafted ceramic mug with seasonal sunset design.</g:description>
      <g:link>https://paintacles.com/products/sunset-mug-k3x9q2m7?variant=SKU-12345</g:link>
      <g:image_link>https://images.paintacles.com/mug-front.jpg</g:image_link>
      <g:price>24.00 USD</g:price>
      <g:availability>in stock</g:availability>
      <g:condition>new</g:condition>
      <g:brand>Paintacles</g:brand>
      <g:google_product_category>Home &amp; Garden &gt; Kitchen &amp; Dining &gt; Drinkware</g:google_product_category>
      <g:product_type>Drinkware &gt; Autumn 2026</g:product_type>
      <g:custom_label_0>autumn-2026</g:custom_label_0>
      <g:custom_label_1>drinkware</g:custom_label_1>
      <g:custom_label_2>featured</g:custom_label_2>
    </item>
  </channel>
</rss>
```

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `429` | Rate limit exceeded (`rate_limited`) |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

## Error Codes

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

## Changelog

- Serve primary Cloudflare R2 WebP renditions in `<g:image_link>` and `<g:additional_image_link>` rather than raw supplier fallback URLs.
- Initial release of the Pinterest Catalog XML feed endpoint (`/feed.xml`).
