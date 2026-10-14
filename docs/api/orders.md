# Orders — `/api/v1/orders`

Carts plus idempotent checkout. Totals are server-computed (minor units);
the client never sends a total. `Idempotency-Key` header is required on
checkout — missing key is 400, replay returns the same order.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/carts` | customer | — | 201 cart | — |
| POST | `/carts/{id}/items` | customer (owner) | `{variant_id, quantity 1–99}` | 200 cart (upsert, capped 99) | 404 `cart_not_found`, 409 `cart_converted` |
| POST | `/checkout` | customer + `Idempotency-Key` | `{cart_id, address_id, currency}` | 201 order (frozen breakdown + snapshots) | 400 `idempotency_key_required`, 404 cart/address, 409 `cart_unusable`/`variant_unavailable` |
| GET | `?page=&page_size=` | customer | — | 200 paginated (items + events) | — |
| GET | `/{id}` | customer (owner) | — | 200 order + events ledger | 404 `order_not_found` |
| POST | `/{id}/cancel` | customer (owner) | none | 200 cancelled (a paid order also gets a refund **request** for admin approval, see payments.md) | 404, 409 `illegal_transition` |

Order machine: `pending_payment → paid → routed → fulfilled`, with
`cancelled`/`refunded` exits. Cancel allowed pre-route only. Events are
append-only and actor-attributed.
