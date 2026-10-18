# Promotions — `/api/v1/admin/promotions`, `/api/v1/customers/me/coupons`, cart codes

Discount codes an admin defines, the coupons customers hold, and how a code reaches the cart, the
quote and the order. Nothing is hardcoded: every promotion is a row an admin creates, and every
promotion **ends**.

Applying a code lives with the cart (`PUT /orders/carts/{id}/promotion`, orders.md). This page
covers the admin side, the customer's coupon list and the rules.

## The rules that always hold

- **A promotion always ends.** `ends_at` is required, and `ends_at - starts_at` must be **under
  90 days** (`PROMOTION_MAX_DAYS`, default 89, never more). The same check runs on every edit, always
  measured from `starts_at`, so editing cannot stretch a window. The database refuses a window of 90
  days or more as well.
- **One promotion per order.** A cart holds at most one code. There is no stacking.
- **Caps.** `per_customer_cap` defaults to **1** when unset. `total_cap` is optional. Unpaid and paid
  orders both count against the caps (see "Redemptions").
- **Never a loss, never a free sale.** Only item lines are discounted (never shipping or tax) and no
  discounted line is sold for less than it costs us to make. A line we cannot cost is not discounted.
  When this trims a discount the customer sees `discount_limited: true` and a fixed notice: the cost
  itself is never sent.
- **Nothing is deleted.** Promotions are archived, never deleted (there is no `DELETE`). Coupons
  customers hold and orders that used them stay on record forever; the foreign keys refuse a delete.
- **Codes cannot be probed.** A code that does not work for the customer is always the same answer,
  `422 code_invalid`, whatever the reason (unknown, not started, ended, used up, not theirs).

## Audiences

| `audience` | Who can use it |
|---|---|
| `public` | Anyone who has the code |
| `personal` | Only a customer an admin issued a coupon to. The code does nothing for anyone else |

(`qualified`, `loyalty` and `egg` audiences arrive with the rewards release.)

## Admin routes

All need an admin session; all changes are audited.

| Method | Path | Body / query | Success | Errors |
|---|---|---|---|---|
| POST | `/admin/promotions` | `PromotionCreate` (below) | 201 promotion, as a **draft** | 409 `promotion_code_taken`, 422 `promotion_ttl_too_long` / `promotion_ended` / `promotion_scope_unknown` / `validation_error` |
| GET | `/admin/promotions?state=&page=&page_size=` | `state`: `draft`, `active`, `expired`, `archived` | 200 paginated, newest first | — |
| GET | `/admin/promotions/{id}` | | 200 promotion | 404 `promotion_not_found` |
| PATCH | `/admin/promotions/{id}` | `PromotionUpdate` | 200 promotion | 404, 409 `promotion_locked` (`meta.fields`) / `promotion_state`, 422 `promotion_terms_invalid` / `promotion_ttl_too_long` |
| POST | `/admin/promotions/{id}/activate` | none | 200. Draft becomes usable from its start time | 409 `promotion_state`, 422 `promotion_ended` |
| POST | `/admin/promotions/{id}/archive` | none | 200. Stops it for good | 409 `promotion_state` |
| GET | `/admin/promotions/{id}/audience` | | 200 numbers (below) | 404 |
| GET | `/admin/promotions/{id}/grants?page=&page_size=` | | 200 paginated coupons, with the admin's reasons | 404 |
| POST | `/admin/promotions/{id}/grants` | `{customer_id, reason, ttl_days?}` | 201 coupon | 404 `customer_not_found`, 409 `coupon_exists` / `promotion_state`, 422 |
| POST | `/admin/promotions/{id}/grants/{grant_id}/revoke` | `{reason}` | 200 coupon (`status: revoked`) | 404 `coupon_not_found`, 409 `coupon_state` |

### `PromotionCreate`

```json
{"name": "Autumn sale", "title": "10% off", "description": "Ten percent off your order",
 "code": "AUTUMN10", "audience": "public",
 "kind": "percent", "percent_bp": 1000,
 "max_discount_usd_minor": 2000, "min_subtotal_usd_minor": 5000,
 "scope": "order", "scope_ids": [],
 "starts_at": "2026-11-01T00:00:00Z", "ends_at": "2026-11-30T23:59:59Z",
 "total_cap": 500, "per_customer_cap": 1}
```

- `name` is yours; `title` and `description` are what the customer reads.
- `code`: 3 to 32 letters, digits, `-` or `_`; stored upper case; unique.
- `kind: percent` takes `percent_bp` (1 to 10000; 1500 is 15%) and optionally `max_discount_usd_minor`.
  `kind: fixed_amount` takes `amount_usd_minor`. Fixed amounts are USD and convert to the order's
  currency with the shop's rate.
- `scope`: `order` (everything), `collections` or `products` (then `scope_ids` names them; they must
  exist). A collection covers the products it shows, pinned or by rule, minus its exclusions.
- `min_subtotal_usd_minor` is judged on the whole order's items, before any discount.
- `starts_at` defaults to now. Times need a UTC offset (`Z`).
- `ends_at` is required.

### Editing

While a promotion is a **draft**, anything can change. Once it is **active** only `name`, `title`,
`description`, `ends_at`, `total_cap` and `per_customer_cap` can: asking to change the deal
(`code`, `kind`, `percent_bp`, `amount_usd_minor`, the limits, `scope`, `scope_ids`, `starts_at`)
is `409 promotion_locked` and nothing changes. An ended or archived promotion cannot be edited.
`total_cap` cannot go below the number already used.

### Promotion fields you get back

`state` says what it is right now: `draft`, `scheduled` (active, not started), `live`, `expired`,
`archived`. `status` is what is stored (the daily sweep moves `active` to `expired` after the end).

### Audience numbers

`GET /admin/promotions/{id}/audience`:

```json
{"promotion_id": "…", "audience": "personal", "state": "live",
 "qualifying_now": null, "granted": 12, "unused": 7, "held": 1, "redeemed": 4, "released": 0,
 "as_of": "2026-11-03T09:00:00Z"}
```

`granted` / `unused` count coupons issued and not yet used. `held` is orders that carry the offer but
are unpaid, `redeemed` orders that paid with it, `released` orders cancelled before paying.
`qualifying_now` is `null` for an offer open to everyone.

### Issuing a coupon

`POST /admin/promotions/{id}/grants` gives one customer a coupon from a **personal** promotion (live,
not draft). `reason` is for you: it is saved with the coupon and in the audit log and is **never
shown to the customer**. The coupon lasts `ttl_days` (1 to 89; default the configured limit) and
never past the promotion's own end. A customer holds one coupon per promotion. Win-back offers are
issued this way, by an admin after review, never automatically.

`POST …/revoke` withdraws a coupon its holder has not used. Used, expired and already withdrawn
coupons cannot be revoked (409 `coupon_state`).

## Redemptions

A redemption follows its order:

| Order | Redemption | Coupon |
|---|---|---|
| Created at checkout (unpaid) | `held` (counts against the caps) | `used` |
| Paid | `consumed` | stays `used` |
| Cancelled **before** payment | `released` (the place is free again) | back to `available` (or `expired` if it ran out meanwhile) |
| Refunded or cancelled **after** payment | stays `consumed` | stays `used` |

A failed payment attempt leaves the order payable, so it keeps its offer. A refund never gives an
offer back: otherwise a customer could buy, refund and reuse it.

Caps are checked when the code is applied and again, under a lock on the promotion, at checkout, so
concurrent checkouts cannot overshoot. An unpaid order holds its place until it is paid or
cancelled; stale unpaid orders show in the admin review queue and cancelling one frees the offer.

## The customer's coupons

`GET /customers/me/coupons?state=&page=&page_size=` (customer): `state` is `available`, `used` or
`archived`.

```json
{"items": [{"id": "…", "code": "THANKYOU10", "title": "Thank you", "description": "…",
            "value": {"kind": "percent", "percent_bp": 1000, "amount_usd_minor": null},
            "expires_at": "2026-12-01T00:00:00Z", "status": "available",
            "archived_reason": null, "received_at": "2026-11-03T09:00:00Z"}],
 "total": 1, "page": 1, "page_size": 20, "pages": 1}
```

- Coupons that ran out or were withdrawn are `archived` (`archived_reason`: `expired` or
  `withdrawn`). They are **never deleted**; the list keeps them.
- `expires_at` is the earlier of the coupon's own expiry and the promotion's end.
- Nothing here says why the customer holds a coupon or who else does.
- To use one, show `code` and let the customer apply it to the cart.

## What the customer sees on the cart, quote and order

Cart and quote carry `promotion` and `discount_minor` (orders.md):

```json
"promotion": {"code": "AUTUMN10", "title": "10% off", "applied": true, "discount_minor": 500,
              "discount_limited": false, "notice": null, "issue": null, "min_subtotal_minor": null}
```

- `discount_limited: true` comes with a fixed `notice`: "This offer has a maximum saving on some items
  in your cart. Your discount has been adjusted." Show it as is.
- `applied: false` means the cart still has the code but it no longer works. `issue` says why:
  `code_invalid` (ended, used up, withdrawn…), `no_eligible_items` or `min_subtotal`. The discount is
  then 0, which changes the total, so checkout answers `409 price_changed` until the customer
  confirms the new total.
- The order freezes the discount: `price_breakdown.discount_minor`, `price_breakdown.promotion`
  (`code`, `title`, `discount_by_sku`) and `items[].discount_minor`. Editing a promotion later never
  changes an order that already has it.

## Audit actions

| `action` | `target_type` | `meta` |
|---|---|---|
| `promotion_created` | promotion | `name`, `audience`, `kind`, `ends_at` |
| `promotion_updated` | promotion | `changes` (`{field: [before, after]}`); not written when nothing changed |
| `promotion_activated` | promotion | |
| `promotion_archived` | promotion | |
| `promotion_granted` | promotion | `customer_id`, `grant_id`, `reason`, `expires_at` |
| `promotion_grant_revoked` | promotion | `grant_id`, `customer_id`, `reason` |

## Operations

`PROMOTION_MAX_DAYS` (default 89, 1 to 89) is the longest a promotion may run. A daily sweep
(`sync.expire_promotions`, mirror `POST /internal/sync/expire-promotions`, ops.md) marks ended
promotions and unused coupons `expired`; it changes status only and deletes nothing.
Code attempts are limited to 20 per minute per customer.

## Changelog

### 2026-10-19

- New: promotions and coupons (this page). Cart and quote gain `promotion` and `discount_minor`,
  order items gain `discount_minor`, and the order's `price_breakdown` gains `promotion` and
  `discount_limited`.
- New: `PUT`/`DELETE /orders/carts/{id}/promotion`, `GET /customers/me/coupons`.
