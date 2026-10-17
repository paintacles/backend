# Meta — `/api/v1/meta`

Public reference data the storefront builds its forms from. No auth; rate-limited.

| Method | Path | Success | Cache |
|---|---|---|---|
| GET | `/countries` | 200 list of countries the shop ships to | `public, max-age=3600` |
| GET | `/currencies` | 200 list of currencies and whether each is on offer now | `public, max-age=60` |

## `GET /countries`

```json
[{"code": "US", "name": "United States", "postal_required": true,
  "postal_pattern": "^\\d{5}(-\\d{4})?$", "postal_example": "90210",
  "province_required": true, "provinces": ["AL", "AK", "…"]}]
```

This is the same registry the server validates addresses against, so a form built from it cannot
submit a country, postal code or state the server will refuse. Use `postal_example` as the
placeholder, `postal_pattern` for client-side checks (JavaScript regex; the server is the
authority), hide the postal field when `postal_required` is false, and render a state/province
select from `provinces` when `province_required`. Countries we cannot ship to are not listed.

Whether a particular product can be shipped to a listed country is decided at quote time
(`422 destination_not_served`).

## `GET /currencies`

```json
[{"code": "USD", "symbol": "$", "exponent": 2, "available": true},
 {"code": "EUR", "symbol": "€", "exponent": 2, "available": false}]
```

USD is always available. Another currency is `available` only while its admin-set rate is fresh;
offer only available ones in the currency switcher. Amounts are integers in minor units
(`exponent` digits after the decimal point).
