# Meta API

## Overview

The Meta domain serves public reference data the storefront builds its forms from: the countries the shop ships to, with the address rules the server enforces, and the currencies it can show prices in. No token is needed. Both lists are cacheable and cheap, so fetch them once per session.

## Base URL

```
/api/v1/meta
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

2 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

No route here takes a Bearer token. Each route states in its **Access** line what it requires (a shared secret header, a signed token in the query or nothing), and its failures are listed in its own section.

## Headers

| Header | Required | Description |
|---|---|---|
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### GET /countries

Lists the countries the shop ships to, each with the address rules (postal code format, required state or province) the server enforces.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "code": "US",
    "name": "United States",
    "postal_required": true,
    "postal_pattern": "^\\d{5}(-\\d{4})?$",
    "postal_example": "90210",
    "province_required": true,
    "provinces": [
      "AL",
      "AK",
      "AZ"
    ]
  }
]
```

The body is a JSON array with one object per country:

| Field | Type | Notes |
|---|---|---|
| `code` | string | ISO 3166-1 alpha-2 code. Send this as `country` in addresses. |
| `name` | string | English display name. |
| `postal_required` | boolean | Hide the postal code field when false. |
| `postal_pattern` | string \| null | Regex (JavaScript syntax) the postal code must match; the server is the authority. |
| `postal_example` | string \| null | A valid sample, good as a placeholder. |
| `province_required` | boolean | Whether a state or province is required. |
| `provinces` | array of string | Allowed state or province codes; render a select from it when `province_required` is true. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

This is the same registry the server validates addresses against, so a form built from it cannot submit a country, postal code or state the server will refuse. Use `postal_example` as the placeholder, `postal_pattern` for client-side checks (JavaScript regex; the server is the authority), hide the postal field when `postal_required` is false, and render a state or province select from `provinces` when `province_required`. Countries we cannot ship to are not listed. Whether a particular product can ship to a listed country is decided at quote time (`422 destination_not_served`). Responses carry `Cache-Control: public, max-age=3600`.

This is the same registry the server validates addresses against, so a form built from it cannot
submit a country, postal code or state the server will refuse. Use `postal_example` as the
placeholder, `postal_pattern` for client-side checks (JavaScript regex; the server is the
authority), hide the postal field when `postal_required` is false, and render a state/province
select from `provinces` when `province_required`. Countries we cannot ship to are not listed.

Whether a particular product can be shipped to a listed country is decided at quote time
(`422 destination_not_served`).

### GET /currencies

Lists the display currencies and whether each is on offer right now.

**Access:** Public (no token)  
**Rate limit:** `200/minute`

**Request**

None. This route takes no path, query or body parameters.

**Response**

`200` `application/json`

```json
[
  {
    "code": "USD",
    "symbol": "$",
    "exponent": 2,
    "available": true
  },
  {
    "code": "EUR",
    "symbol": "€",
    "exponent": 2,
    "available": false
  }
]
```

The body is a JSON array with one object per currency:

| Field | Type | Notes |
|---|---|---|
| `code` | string | ISO 4217 code. |
| `symbol` | string | Display symbol. |
| `exponent` | integer | Digits after the decimal point; amounts elsewhere are integers in minor units. |
| `available` | boolean | False when the currency has no fresh exchange rate; do not offer it. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

USD is always available. Another currency is `available` only while its admin-set exchange rate is fresh; offer only available ones in the currency switcher. Amounts are integers in minor units (`exponent` digits after the decimal point). Responses carry `Cache-Control: public, max-age=60`.

USD is always available. Another currency is `available` only while its admin-set rate is fresh;
offer only available ones in the currency switcher. Amounts are integers in minor units
(`exponent` digits after the decimal point).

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

## Changelog

### 2026-10-21 NON-BREAKING

**Changed**
- `GET /countries` and `GET /currencies` now have typed response schemas (`CountryResponse`, `CurrencyResponse`) in `openapi.json`, so a generated client types them. The fields and values are unchanged.

**Frontend Migration**
- None required. Regenerate the client to get the types.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Public reference data the storefront builds its forms from. No auth; rate-limited.
