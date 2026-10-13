# Customers — `/api/v1/customers`

Register/login are public behind the 10/min auth ceiling. Everything else
needs a customer token; address reads are owner-scoped (cross-owner → 404).

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/register` | — (10/min) | `{email, password≥12, first/last?}` | 201 `{customer, token}` (hash never serialized) | 409 `email_taken` |
| POST | `/login` | — (10/min) | `{email, password}` | 200 `{customer, token}` | 401 `invalid_credentials` (email-blind) |
| GET | `/me` | customer | — | 200 customer | 401 |
| PATCH | `/me` | customer | names/phone/email | 200 customer | 409 `email_taken` |
| POST | `/me/password` | customer | `{current_password, new_password≥12}` | 204 | 401 `invalid_credentials` |
| POST | `/me/addresses` | customer | `AddressCreate` (country = 2-letter) | 201 address | 422 validation |
| GET | `/me/addresses?page=&page_size=` | customer | — | 200 paginated | — |
| PATCH | `/me/addresses/{id}` | customer | `AddressUpdate` (`is_default` switches atomically) | 200 address | 404 `address_not_found` |
| DELETE | `/me/addresses/{id}` | customer | — | 204 | 404 `address_not_found` |
