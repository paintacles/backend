# Orders — `/api/v1/orders`

Carts, a price preview, idempotent checkout, order tracking and cancel. Totals are
server-computed (minor units); the client never sends a total as an input. `Idempotency-Key`
header is required on checkout: missing key is 400, replay returns the same order.

Flow: **cart → quote → checkout → pay → short hold → print → ship**.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/cart-preview` | **public** | `{items: [{variant_id, quantity}], currency?}` (1 to 50 lines) | 200 priced and checked lines with `subtotal_minor` (no shipping) | 422 `unsupported_currency` |
| POST | `/carts/merge?currency=` | customer | `{items: [{variant_id, quantity}]}` | 200 `{cart, skipped: [{variant_id, reason}]}`. Folds a browser-held cart into the account cart; safe to repeat | 422 `unsupported_currency` |
| POST | `/carts?currency=` | customer | — | 201 cart. Returns the **active cart**, creating one only if there is none (never a second). A cart the sweep marked abandoned comes back, with its items, instead of an empty one | — |
| GET | `/carts/active?currency=` | customer | — | 200 cart | 404 `cart_not_found` |
| GET | `/carts/{id}?currency=` | customer (owner) | — | 200 cart | 404 `cart_not_found` |
| POST | `/carts/{id}/items?currency=` | customer (owner) | `{variant_id, quantity 1–99}` | 200 cart (upsert, capped 99) | 404 `cart_not_found`, 409 `cart_converted`, 409 `variant_unavailable`/`currency_unavailable` (`meta.reason`), 422 `unsupported_currency` |
| PATCH | `/carts/{id}/items/{item_id}?currency=` | customer (owner) | `{quantity 1–99}` | 200 cart (raising a quantity re-checks availability) | 404 `cart_not_found`/`cart_item_not_found`, 409 |
| DELETE | `/carts/{id}/items/{item_id}?currency=` | customer (owner) | — | 200 cart | 404 `cart_item_not_found` |
| PUT | `/carts/{id}/promotion?currency=` | customer (owner), 20/min | `{code}` | 200 cart with the discount. One code per cart; applying another replaces it | 404 `cart_not_found`, 409 `cart_converted` / `promotion_not_applicable` (`meta.reason`: `no_eligible_items` or `min_subtotal`, `meta.min_subtotal_minor`), 422 `code_invalid` (always the same answer for a code that does not work for this customer), 429 |
| DELETE | `/carts/{id}/promotion?currency=` | customer (owner) | none | 200 cart without the code (a no-op when there is none) | 404 `cart_not_found`, 409 `cart_converted` |
| POST | `/carts/{id}/acknowledge?currency=` | customer (owner) | none | 200 cart with `changes: []`. "The customer has seen this cart as it stands" (see "What changed since the customer looked") | 404 `cart_not_found`, 409 `cart_converted`, 422 `unsupported_currency` |
| POST | `/quote` | customer | `{cart_id, address_id \| destination{country, province?, postal_code?}, currency?}` | 200 quote (writes nothing) | 404, 422, 503 `shipping_unavailable`, 422 `destination_not_served` |
| POST | `/checkout` | customer + `Idempotency-Key` | `{cart_id, address_id \| shipping_address, save_address?, currency?, expected_total_minor}` | 201 order (frozen breakdown + snapshots) | see "Checkout errors" |
| GET | `?page=&page_size=` | customer | — | 200 paginated orders (with tracking when shipped) | — |
| GET | `/{id}` | customer (owner) | — | 200 order (events projected, tracking included) | 404 `order_not_found` |
| POST | `/{id}/cancel` | customer (owner) | none | 200 cancelled. **A paid order is refunded in full automatically** (see below) | 404, 409 `order_in_production`, 409 `illegal_transition` |

## Before sign-in: the browser keeps the cart

There is no guest checkout, and no server cart without an account. So until the customer signs in,
keep the cart in the browser (`localStorage`) as a list of `{variant_id, quantity}`:

1. **While signed out**, show it with `POST /orders/cart-preview` (public): the same prices, the same
   currency conversion and the same availability rule as the real cart, so a sold-out or retired line is
   already struck out. Product pages still read from `/catalog` as before. Shipping needs an address, so it
   is not in the preview.
2. **Checkout needs an account**: send the customer to sign in or register (a new account must also confirm
   its email before it can check out, see customers.md).
3. **Right after sign-in or sign-up**, call `POST /orders/carts/merge` with the stored list, then **clear it
   from the browser** and show the returned `cart`. Anything that cannot be bought now comes back in
   `skipped` with a `reason` (`retired`, `out_of_stock`, ...): tell the customer, do not retry it.
   Merging is safe to repeat (a variant already in the cart keeps the larger quantity, never the sum),
   so a double submit or a retry after a dropped response changes nothing.
4. From then on the server cart is the truth; stop writing to `localStorage`.

## Currency

`currency` is `USD`, `EUR`, `GBP` or `NGN`. When omitted it is the customer's `preferred_currency`.
USD is the base price; other currencies are the USD price times an admin-set rate, rounded up, and
are offered only while that rate is fresh (`GET /meta/currencies` says which are available). A
currency without a fresh rate answers `409 currency_unavailable`. The order's currency is fixed at
checkout, together with the rate used (`price_breakdown.fx`).

## Cart

Every cart response prices each line in the chosen currency and judges it by the rule checkout
applies, so nothing surprising waits at checkout:

```json
{"id": "…", "status": "active", "currency": "EUR", "has_unavailable": true, "subtotal_minor": 3700,
 "items": [{"id": "…", "variant_id": "…", "quantity": 2, "sku": "T-1", "title": "M",
            "unit_minor": 1850, "line_total_minor": 3700,
            "available": false, "unavailable_reason": "out_of_stock"}]}
```

`unavailable_reason`: `not_active`, `not_listed`, `retired`, `out_of_stock`, `not_priced`,
`currency_unavailable`. Unavailable lines are not in `subtotal_minor`; show them struck out and
let the customer remove them. They cannot be added, increased or checked out. A line that stops
being sellable is **kept**, never removed behind the customer's back.

### Discount codes

`PUT /carts/{id}/promotion` puts a discount code on the cart (promotions.md has the rules). The cart
then carries `promotion` and `discount_minor`; `subtotal_minor` stays the price of the items before the
discount, so the discounted items total is `subtotal_minor - discount_minor`. Shipping and tax are
never discounted. The same fields are on the quote, with `discount_minor` per line.

The code is checked again on every read and at checkout. If it stops working (it ended, was used up,
was withdrawn) the cart keeps it but shows `promotion.applied: false` with an `issue`, the discount
becomes 0, and checkout answers `409 price_changed` until the customer confirms the new total.
`promotion.discount_limited: true` comes with a fixed `notice` to show as is.

### The customer's coupons in the cart

Both places the cart is shown, **the cart page and the slide-in cart panel**, also fetch the
customer's coupons: `GET /customers/me/coupons?state=available` (customers.md, promotions.md). Show
them as a short "Your coupons" list under the items, each with its `title`, `value` and `expires_at`,
and a button that applies it with `PUT /carts/{id}/promotion {code}` using the coupon's `code`. A
coupon the customer has already applied is shown as applied (compare with `cart.promotion.code`) and
can be removed with `DELETE /carts/{id}/promotion`.

- Fetch again whenever the cart changes (an item added, removed or changed) and after applying or
  removing a code, because a coupon that does not fit the new cart answers `409
  promotion_not_applicable` (`meta.reason`: `no_eligible_items` or `min_subtotal`). Say so next to the
  coupon in plain words ("This coupon does not apply to the items in your cart", "Add more to use
  this coupon") and keep it in the list: it may fit later.
- A coupon is only ever listed for the signed-in customer, never for anyone else. If there are none,
  show nothing, not an empty box. The customer can still type a code by hand.
- Do not show why a customer holds a coupon or how to get more. The API does not say, and the cart
  should not guess.
- A code a customer received but does not hold as a coupon (a shared code from an email) is typed in
  by hand; once applied it appears in the list from then on.

### What changed since the customer looked

The cart remembers, per line, the price and availability the customer last saw. `changes` lists
every line that differs now:

```json
"changes": [
  {"item_id": "…", "variant_id": "…", "kind": "price_up", "was_minor": 1850, "now_minor": 2100},
  {"item_id": "…", "variant_id": "…", "kind": "unavailable", "was_minor": 1850, "now_minor": null}
]
```

| `kind` | Meaning |
|---|---|
| `price_up` / `price_down` | The unit price is not the one last seen (a price edit or a currency rate move). `was_minor` and `now_minor` are unit prices in the cart's currency |
| `unavailable` | The line could be bought when last seen and cannot now (`items[].unavailable_reason` says why) |
| `back_available` | The line could not be bought when last seen and can now |

- Reading the cart never clears `changes`. Show them, then call
  `POST /orders/carts/{id}/acknowledge` (the customer dismissed the notice or went on to
  checkout). It stores the current prices and availability as the new baseline.
- Adding the same variant again or changing a quantity does **not** reset a line's baseline, so a
  pending change cannot be hidden by editing the cart.
- Prices are compared only in the currency they were seen in. After the customer switches
  currency, the first price change in the new currency is reported once they have acknowledged
  the cart in it; until then the checkout guard below is what protects them.
- This is information, not a price lock. **Checkout always charges the live price**, and refuses
  to create an order unless the customer confirmed the live total (next sections).

### Abandoned carts

An active cart with items that nobody has touched for `CART_ABANDON_DAYS` (default 30) is marked
`abandoned` by a daily sweep. Nothing is deleted. The next `POST /carts` returns that cart,
active again, with its items. A converted cart is never touched. (Operators: ops.md.)

### Cart reminder email

A customer who agreed to promotional email (`marketing_emails`, customers.md) gets **one** reminder
when a cart has sat untouched for `CART_REMINDER_HOURS` (default 48). It lists up to three items and
counts the rest, at **today's** prices in the customer's currency (USD when their own has no rate),
and says the total is before shipping and tax. It offers nothing: no discount, no countdown. It is
not sent for an empty cart, one with nothing left to buy, a converted or abandoned cart, or when the
customer has ordered since they last touched the cart.

- **Once per idle period.** Touching the cart again starts a new one, so a cart that is left alone a
  second time is reminded a second time.
- **No weekly limit.** Someone who shops two or three times a week gets a reminder for each cart
  they leave.
- A sweep that was down still sends it for up to 72 hours after the 48 are up, not later.
- The button links to `{FRONTEND_BASE_URL}/cart`: the storefront must serve that path.
- Like every promotional email it ends with the footer described in notify.md (postal address, why the
  customer receives it, a "Stop these emails" link).
- The reminder never changes `updated_at` (it says when the customer last touched the cart).

## Quote (price preview)

Call it whenever the cart, destination or currency changes. It uses the same pricing code as
checkout, so the numbers match the order.

```json
{"currency": "NGN", "lines": [{"variant_id": "…", "sku": "T-1", "title": "M", "quantity": 2,
  "unit_minor": 3000000, "line_total_minor": 6000000}], "subtotal_minor": 6000000,
 "shipping_minor": 1400000, "shipping_label": "Standard shipping to NG", "tax_minor": 450000,
 "total_minor": 7850000, "production_days": 10, "hold_minutes": 60,
 "fx": {"per_usd": "1500.00000000"}, "unavailable": []}
```

- Shipping is **Printify's own price for this cart and address**, plus the shop's markup, in the
  chosen currency. It is asked of Printify live (and remembered for 5 minutes so the preview and
  checkout agree). If Printify cannot be reached, Printify's published rates are used while they
  are recent; otherwise the call answers `503 shipping_unavailable`: show "try again" and retry.
- `422 destination_not_served` (`field: destination.country`): Printify does not ship these items
  there. Ask for another address.
- `production_days` is Printify's production time when known (else `null`); it does not include
  transit. `unavailable` lists lines left out of the totals and why.
- Pass the quoted `total_minor` to checkout as `expected_total_minor` (required).

## Checkout

Where it ships: exactly one of `address_id` (a saved address) or `shipping_address` (the same shape
as `POST /customers/me/addresses`, validated with the same country rules). `save_address: true`
also saves an inline address. The recipient phone is the address's own, else the account's.

`expected_total_minor` is **required**: the total the customer confirmed (the last quote's
`total_minor`). It is a guard, not an input. If the server's total differs (a price, the rate,
shipping or an applied offer changed since the quote) nothing is created and the answer is
`409 price_changed`. `meta` carries the fresh `total_minor`, the `currency` and the whole new
`quote` (the same shape as `POST /quote`), so the new numbers can be shown without another request.
Let the customer confirm the new total and send checkout again with it. A missing
`expected_total_minor` is `422` (`field: body.expected_total_minor`) and creates nothing.

Replaying a checkout with the same `Idempotency-Key` returns the order that key created, before
any price check, so a retry after a dropped response never turns into `price_changed`.

### Checkout errors

| Status | Code | Meaning / what to show |
|---|---|---|
| 400 | `idempotency_key_required` | Send `Idempotency-Key` |
| 404 | `cart_not_found`, `address_not_found` | |
| 409 | `email_not_verified` | `field: email`: the account's email is not confirmed yet. Show the confirm-email banner (customers.md); the cart is kept |
| 409 | `cart_unusable` | Cart already converted or empty |
| 409 | `variant_unavailable` | `meta.variant_id`, `meta.reason`: remove or replace that line. The cart stays active |
| 409 | `currency_unavailable` | The currency has no fresh rate: offer another |
| 409 | `price_changed` | `meta.total_minor`, `meta.currency`, `meta.quote`: show the new total and let the customer confirm it |
| 422 | `unsupported_currency` | |
| 422 | `destination_not_served` | `field: shipping_address.country` |
| 422 | `validation_error` | Address/body problems; see `meta.errors[].type` in customers.md |
| 503 | `shipping_unavailable` | Retry shortly. No order was created |

## After checkout: the production hold

Paying an order does not send it to print immediately. It waits for a **hold** (60 minutes by
default; `hold_minutes` in the quote). During the hold the customer can cancel and is refunded in
full automatically. Then the order goes to print and can no longer be cancelled.

What the frontend should show after payment succeeds:

1. "Payment received. You have until **{fulfillment_release_at}** to cancel for a full refund."
   (`fulfillment_release_at` is UTC ISO on the order; show a countdown.) The same is in the
   confirmation email.
2. A **Cancel order** button until that time, calling `POST /orders/{id}/cancel`.
3. After that time (or when `status` is `routed`), hide the button. A cancel attempt answers
   `409 order_in_production`.
4. Later states: `routed` (in production), `fulfilled` (shipped; `fulfillment.tracking_number`,
   `tracking_url`, `carrier` appear on the order and in the list), delivered is in the events.

`fulfillment_release_at` is `null` while unpaid (and if an admin must release it by hand).

### Cancel

`POST /{id}/cancel` works on an unpaid order and, until the order goes to print, on a paid one:

- unpaid: cancelled, nothing charged;
- paid and not yet printing: cancelled **and the whole payment is refunded automatically** (no
  request, no approval). Card refunds take 3 to 15 days to reach the customer (the same text is
  in the email). If the payment provider is briefly unreachable the cancel still succeeds and the
  refund completes shortly after (the order history shows `refund_pending_provider`);
- paid and already printing: `409 order_in_production`.

Order machine: `pending_payment → paid → routed → fulfilled`, with `cancelled`/`refunded` exits.
Events are append-only and actor-attributed.

## Order response notes

- `provider`, the routing rationale and how shipping was priced are internal and are not returned
  to customers (`provider` is `null`). `price_breakdown` has `subtotal_minor`, `shipping_minor`,
  `shipping_rule` (a plain label), `tax_minor`, `total_minor`, `currency`, and `fx` for non-USD.
- `shipping_address.phone` is the recipient phone, returned to the order's own customer only.
- `fulfillment` is `{status, carrier, tracking_number, tracking_url}` once the order is sent to
  print, else `null`.

## Events (customer view)

The ledger behind an order is append-only and records who did what and why, including admin
identities, written decision reasons and provider detail. Customers receive a projection of it:

| Field | What the customer sees |
|---|---|
| `actor` | Their own `customer:<id>` for their actions; `staff` for any admin; `system` for providers, webhooks, sweeps and automatic actions. Admin ids are never returned |
| `meta` | Empty for status events (`created`, `paid`, `payment_failed`, `routed`, `fulfilled`, `cancelled`, `refunded`). For `adjustment` events only an allowlist is shown: `production_hold_until` (the release time), `refund_pending_provider`, `refund_requested` (+ `amount_minor`, `reason`), `refund_request_cancelled`, `refund_approved` (+ `amount_minor`), `refund_rejected`, `delivered`, `fulfillment_cancelled` |

Every other `adjustment` (admin overrides, forced fulfillment, claims, provider status notes, early
release, payment reviews) is omitted from the customer view. The allowlist fails closed.

## Emails

| When | Email |
|---|---|
| Payment confirmed | "Payment received": total, the hold and its end time, how to cancel |
| Receipt issued | Receipt (payments.md / billing.md) |
| Cancelled | Cancellation notice; for a paid order, that the full payment is being refunded automatically |
| Shipped | Carrier, tracking number and a tracking link |
| Delivered | Delivery notice |
| A cart left alone for 48 hours | One reminder, promotional opt-in only (see "Cart reminder email") |

Nothing is emailed when an order is merely created at checkout.

## Changelog

### 2026-10-21 (coupons in the cart)

- Documented: the cart page and the slide-in cart panel also fetch the customer's coupons and offer to apply them. No API shape changed.

### 2026-10-20 (cart reminder)

- New: a cart reminder email (`cart_reminder`) and the `CART_REMINDER_HOURS` setting. No API shape changed.

### 2026-10-19 (discount codes)

- New: `PUT`/`DELETE /carts/{id}/promotion`. Cart and quote responses gain `promotion` and
  `discount_minor`; quote lines and order items gain `discount_minor`; the order's `price_breakdown`
  gains `promotion` and `discount_limited`. See promotions.md.

### 2026-10-19 BREAKING

- Checkout: `expected_total_minor` is **required** (422 without it). `409 price_changed` now carries the
  whole fresh `quote` in `meta.quote`.
- Cart responses have `changes` (`price_up`, `price_down`, `unavailable`, `back_available`); new
  `POST /carts/{id}/acknowledge` clears them.
- Carts untouched for `CART_ABANDON_DAYS` (30) become `abandoned`; `POST /carts` brings the latest one
  back with its items.

**Frontend Migration**
- Send the last quote's `total_minor` as `expected_total_minor` on every checkout.
- On `price_changed`, show `meta.quote`, let the customer confirm and resubmit with
  `meta.total_minor`.
- Show `changes` on the cart and call `acknowledge` once the customer has seen them.

### 2026-10-17

- New: `POST /cart-preview` (public) and `POST /carts/merge` for carts built before sign-in.

### 2026-10-16 BREAKING

- Checkout: `address_id` is optional (use `shipping_address` for a one-off address); `currency` is
  optional (customer preference); new `expected_total_minor`, `save_address`; new errors
  `price_changed`, `currency_unavailable`, `destination_not_served`,
  `shipping_unavailable`; `variant_unavailable` now carries `meta.reason`.
- New: `GET /carts/active`, `GET /carts/{id}`, `PATCH`/`DELETE` cart items, `POST /quote`;
  `POST /carts` returns the existing active cart instead of creating another.
- Carts and orders are priced in `USD`, `EUR`, `GBP` or `NGN`.
- Paid orders wait out a production hold; `fulfillment_release_at` and `fulfillment` added to the
  order; cancelling a paid order before print now **refunds automatically** (it used to open a
  refund request); `order_in_production` replaces `illegal_transition` once printing.
- Checkout needs a confirmed email address (`409 email_not_verified`).
- Customer order JSON no longer includes the routing provider, its rationale or shipping-pricing
  internals; `provider` is `null`.
- Shipping is Printify's price (live, with a saved-rates fallback) plus a markup, not a flat table.
- The "order confirmed" email is sent when payment is confirmed, not at checkout, and now shows the
  total as money ("$25.00") and the hold.

### 2026-10-14 (follow-up) BREAKING for clients that read internal events

**Changed**
- `events` on every customer order response is now the projection above. Previously it returned the raw
  ledger, which exposed `admin:<id>` actors and the admin's written reason on refund decisions, override
  reasons and provider status notes.

**Frontend Migration**
- Render the timeline from `kind` and `created_at`. Do not depend on `actor` or on `meta` keys other than
  the allowlisted keys above. Treat `actor` of `staff` or `system` as display text only.
