# Customers — `/api/v1/customers`

Register/login are public behind the 10/min auth ceiling. Everything else
needs a customer token; address reads are owner-scoped (cross-owner → 404).

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/register` | — (10/min) | `{email, password≥12, phone, first/last?, preferred_currency?}` | 201 `{customer, token}` (hash never serialized) | 409 `email_taken`, 422 |
| POST | `/login` | — (10/min) | `{email, password}` | 200 `{customer, token}` | 401 `invalid_credentials` (email-blind) |
| GET | `/me` | customer | — | 200 profile (with `onboarding`) | 401 |
| PATCH | `/me` | customer | names, `phone`, `email`, `preferred_currency` | 200 profile | 409 `email_taken`, 422 |
| POST | `/me/onboarding` | customer | `{address}` | 200 profile. Saves the first (default) address; safe to repeat | 422 |
| POST | `/me/password` | customer | `{current_password, new_password≥12}` | 204 | 401 `invalid_credentials` |
| POST | `/me/addresses` | customer | `AddressCreate` | 201 address | 422 |
| GET | `/me/addresses?page=&page_size=` | customer | — | 200 paginated | — |
| PATCH | `/me/addresses/{id}` | customer | `AddressUpdate` (`is_default` switches atomically) | 200 address | 404 `address_not_found`, 422 |
| DELETE | `/me/addresses/{id}` | customer | — | 204 | 404 `address_not_found` |

## Email

Emails are case-insensitive: stored and compared lowercase. `Jane@x.com` and `jane@x.com` are the
same account.

## Phone

Required at registration, in international format with a leading `+` (8 to 15 digits). Spaces,
dashes and brackets are accepted and removed: `+1 (415) 555-0100` is stored `+14155550100`. It is
stored encrypted, saved once, and used as the default phone of every address and order, so the
customer is not asked again. It cannot be removed, only replaced.

## Preferred currency

`preferred_currency` (`USD`, `EUR`, `GBP`, `NGN`; default `USD`) is the currency carts, quotes and
checkout use when the request does not name one.

## Onboarding

`GET /me` returns `onboarding: {has_address, complete}` (the phone comes with registration). Send new customers
through a setup step until `complete`, then use `POST /me/onboarding` to save the first address. Checkout also accepts a different address inline, so the setup address is only the default.

## Addresses and validation errors

`AddressCreate`: `first_name`, `last_name`, `line1`, `line2?`, `city`, `country`, `province?`,
`postal_code`, `phone?`, `label?`, `is_default?`. `country` is a 2-letter code (case-insensitive,
stored uppercase) and must be one the shop ships to: **get the list, with each country's postal-code
and state rules, from `GET /meta/countries`** and build the form from it.

A 422 uses the standard envelope; key the UI on `error.meta.errors[]` (`{field, type, message}`):

| `type` | Field | Meaning |
|---|---|---|
| `unsupported_country` | `country` | Not a country we ship to |
| `invalid_postal_code` | `postal_code` | Wrong format for the country (or missing where required) |
| `province_required` | `province` | The country needs a state/province (US, CA, AU) |
| `invalid_province` | `province` | Not a valid state/province code for the country |
| `invalid_phone` | `phone` | Not an international number |
| `unsupported_currency` | `preferred_currency` | |

Editing an address re-checks it as a whole: changing only the country can fail on the stored postal
code (`error.code` is then the type above and `error.field` the field to fix).

## Changelog

### 2026-10-16 BREAKING

- `phone` is **required** on `POST /register` (international format). `phone` is stored encrypted.
- `country` is validated against the registry (`GET /meta/countries`), not just two letters;
  lowercase is accepted. `postal_code` and `province` are validated per country.
- New: `preferred_currency`, `onboarding` on the profile, `POST /me/onboarding`.
- `customer` in auth responses and `GET /me` is the profile (adds `onboarding`).
- Emails are case-insensitive.
