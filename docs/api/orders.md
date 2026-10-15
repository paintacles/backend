# Orders — `/api/v1/orders`

Carts plus idempotent checkout. Totals are server-computed (minor units);
the client never sends a total. `Idempotency-Key` header is required on
checkout — missing key is 400, replay returns the same order.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/carts` | customer | — | 201 cart | — |
| POST | `/carts/{id}/items` | customer (owner) | `{variant_id, quantity 1–99}` | 200 cart (upsert, capped 99) | 404 `cart_not_found`, 409 `cart_converted`, 409 `variant_unavailable` |
| POST | `/checkout` | customer + `Idempotency-Key` | `{cart_id, address_id, currency}` | 201 order (frozen breakdown + snapshots) | 400 `idempotency_key_required`, 404 cart/address, 409 `cart_unusable`/`variant_unavailable` |
| GET | `?page=&page_size=` | customer | — | 200 paginated (items + customer-safe events) | — |
| GET | `/{id}` | customer (owner) | — | 200 order + customer-safe events (see below) | 404 `order_not_found` |
| POST | `/{id}/cancel` | customer (owner) | none | 200 cancelled (a paid order also gets a refund **request** for admin approval, see payments.md) | 404, 409 `illegal_transition` |

**Sellable rule.** A variant can be carted and checked out only if its product
is active and the variant is listed, reported available by the provider, and
priced at least 1 minor unit. It is judged when the item is added and again at
checkout (a cart can outlive an availability change). A replay of an existing
checkout key returns the original order even if availability has since
changed. The storefront view's `available` flag is this same rule.

Order machine: `pending_payment → paid → routed → fulfilled`, with
`cancelled`/`refunded` exits. Cancel allowed pre-route only. Events are
append-only and actor-attributed.

## Events (customer view)

The ledger behind an order is append-only and records who did what and why, including admin
identities, written decision reasons and provider detail. Customers receive a projection of it:

| Field | What the customer sees |
|---|---|
| `actor` | Their own `customer:<id>` for their actions; `staff` for any admin; `system` for providers, webhooks and sweeps. Admin ids are never returned |
| `meta` | Empty for status events (`created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded`). For `adjustment` events only an allowlist is shown: `refund_requested` (+ `amount_minor`, `reason`), `refund_request_cancelled`, `refund_approved` (+ `amount_minor`), `refund_rejected`, `delivered`, `fulfillment_cancelled` |

Every other `adjustment` (admin overrides, forced fulfillment, claims, provider status notes, payment
reviews) is omitted from the customer view. The allowlist fails closed: a new internal event type stays
hidden until it is approved for customers. Admin routes that return an order (for example
`POST /api/v1/admin/orders/{id}/override-total`) keep the full ledger.

## Changelog

### 2026-10-14 (follow-up) BREAKING for clients that read internal events

**Changed**
- `events` on every customer order response is now the projection above. Previously it returned the raw
  ledger, which exposed `admin:<id>` actors and the admin's written reason on refund decisions, override
  reasons and provider status notes.

**Frontend Migration**
- Render the timeline from `kind` and `created_at`. Do not depend on `actor` or on `meta` keys other than
  the allowlisted refund and delivery keys above. Treat `actor` of `staff` or `system` as display text only.
