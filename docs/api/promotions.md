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
- **A minimum charge.** Whatever a line costs, the items of an order never come to less than
  `MIN_CHARGE_USD_MINOR` (default 50, i.e. $0.50, converted to the order's currency) after a
  discount, so no sale reaches zero and none falls under what the card processor will charge. Set it
  to your processor's minimum. A discount that would break it is cut back (`discount_limited`), and
  an order already under the minimum gets none.
- **Nothing is deleted.** Promotions are archived, never deleted (there is no `DELETE`). Coupons
  customers hold and orders that used them stay on record forever; the foreign keys refuse a delete.
- **Codes cannot be probed.** A code that does not work for the customer is always the same answer,
  `422 code_invalid`, whatever the reason (unknown, not started, ended, used up, not theirs).

## Audiences

| `audience` | Who can use it |
|---|---|
| `public` | Anyone who has the code |
| `personal` | Only a customer an admin issued a coupon to. The code does nothing for anyone else |
| `qualified` | One shared code that works for every customer who meets a `qualification` (below) |
| `loyalty` | A coupon issued automatically to each customer who earned it (milestones, frequency, birthday month). The code works for that customer only |
| `egg` | A hidden find: a coupon a customer discovers, with a hard limit on how many can (`max_discoveries`, 1 to 1000). The code works for those who found it only |

The audience of a promotion cannot be changed after it is created: make a new one.

## Qualification

`qualification` is `{"match": "all" | "any", "rules": [...]}` with 1 to 5 rules from a closed list.
There is no free-form expression. **Customers never see a qualification**: not in a coupon, an email,
an error or any response. The only customer-facing words are the promotion's own `title` and
`description`, so the rules cannot be read off the platform and played.

| `type` | Fields | True when |
|---|---|---|
| `orders_count` | `min` (1 to 1000) | at least `min` settled orders (a milestone) |
| `orders_in_window` | `min` (2 to 100), `days` (1 to 365) | at least `min` settled orders delivered in the last `days` days (frequency) |
| `lifetime_spend` | `min_usd_minor` (100 and up) | settled orders add up to at least this, in USD |
| `birthday_month` | none | it is the customer's birthday month (customers.md) |
| `purchased_product` | `product_id` | a settled order contains that product |
| `purchased_collection` | `collection_id` | a settled order contains a product the collection shows |

A **settled** order is one that was delivered at least `REWARD_SETTLE_DAYS` ago (default 30, 0 to 365)
and has never had a refund of any amount. A reward is issued after an order settles, never on payment,
so a customer cannot buy, claim and ask for a refund. Spend is counted in USD from the amount the
customer paid (`orders.total_usd_minor`, converted back with the rate frozen on the order, rounded
down), so the currency a customer pays in does not change what they qualify for.

Rules by audience:

- `loyalty`: a qualification is required and may only use `orders_count`, `orders_in_window`,
  `lifetime_spend` and `birthday_month`. Rewards are for loyal customers; a single purchase is not
  loyalty (use an egg). Win-back is not automated: an admin issues it after review (a `personal`
  coupon).
- `qualified`: a qualification is required.
- `egg`: `max_discoveries` is required. A qualification is optional: with one, customers find the
  egg by meeting it; without one, anyone who enters the code finds it.
- `public` and `personal`: no qualification.

## Hidden finds (eggs)

A customer discovers an egg when they meet its rule (found by the sweep, below) or when they enter its
code at the cart and meet the rule. The first `max_discoveries` customers get it; after that it
is silent: the code is `422 code_invalid`, no email goes out, and nothing says it ever existed. The
count is taken under a lock on the promotion, so two customers cannot both take the last place.
Finding one sends a promotional email ("a hidden find") that names only what was found and, when
tied to a product or collection, where. Like every coupon it lasts until the promotion ends, never
longer than the window limit.

## Emails

All four are promotional mail (`marketing_emails` opt-in, unsubscribe link and one-click header, never
to a suppressed address; notify.md) and are sent **at most once per customer, promotion and stage**.
A customer who has not opted in is never mailed, never recorded, and still has the coupon in their
account.

| Template | When | To |
|---|---|---|
| `promotion_announcement` | once, when the promotion is activated and `send_email` is ticked (before it starts if it starts later: the email says when). Never for a draft, which can still change | everyone who qualifies and opted in, sent in batches. For `public` and `qualified` promotions only |
| `reward_issued` | the moment a loyalty coupon is issued | that customer |
| `egg_discovered` | the moment a hidden find is made | that customer |
| `promotion_reminder` | halfway through the window, and 48 hours before the end (only the halfway one when the window is under 96 hours) | customers it applies to who have not used it: `public` and `qualified` promotions with `send_email` ticked, and holders of an unused coupon (loyalty, egg and personal), who need no `send_email`. A sweep that was down sends one, not two |

`send_email` is a tick on the create form (a boolean, default `false`): ticked, the promotion emails the
customers it applies to when it is activated and reminds those who have not used it; unticked, nobody
is mailed about it. It can be changed while the promotion is a draft and is locked once it is active.
It applies to `public` and `qualified` promotions. Reminders are not incentives to hurry: the wording
is neutral and no code is made to expire sooner.

Every promotional email (these four and the cart reminder, orders.md) ends with the same footer: the
sender's postal address (`COMPANY_POSTAL_ADDRESS`), why the customer receives it, and a "Stop these
emails" link. Production with `NOTIFY_PROVIDER=brevo` refuses to boot without the address.

## Admin routes

All need an admin session; all changes are audited.

| Method | Path | Body / query | Success | Errors |
|---|---|---|---|---|
| POST | `/admin/promotions` | `PromotionCreate` (below) | 201 promotion, as a **draft** | 409 `promotion_code_taken`, 422 `promotion_ttl_too_long` / `promotion_ended` / `promotion_scope_unknown` / `validation_error` |
| GET | `/admin/promotions?state=&page=&page_size=` | `state`: `draft`, `active`, `expired`, `archived` | 200 paginated, newest first. Besides its terms a promotion carries `activated_at` (null while draft), `announced_at` (when the announcement email finished sending, null until then), `created_by` (the admin), and `max_window_days` (the longest window allowed right now, `PROMOTION_MAX_DAYS`) | — |
| GET | `/admin/promotions/{id}` | | 200 promotion | 404 `promotion_not_found` |
| PATCH | `/admin/promotions/{id}` | `PromotionUpdate` | 200 promotion | 404, 409 `promotion_locked` (`meta.fields`) / `promotion_state`, 422 `promotion_terms_invalid` / `promotion_ttl_too_long` |
| POST | `/admin/promotions/{id}/activate` | none | 200. Draft becomes usable from its start time | 409 `promotion_state`, 422 `promotion_ended` |
| POST | `/admin/promotions/{id}/archive` | none | 200. Stops it for good | 409 `promotion_state` |
| GET | `/admin/promotions/{id}/audience` | | 200 numbers (below) | 404 |
| GET | `/admin/promotions/{id}/grants?page=&page_size=` | | 200 paginated coupons, with the admin's reasons. Item: `{id, promotion_id, customer_id, source (issued by an admin, claimed by the customer, reward, or egg), reason, issued_by, status, expires_at, used_order_id, revoked_at, revoked_by, created_at}` | 404 |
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
 "total_cap": 500, "per_customer_cap": 1,
 "qualification": null, "max_discoveries": null, "send_email": false}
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
- `qualification`, `max_discoveries` and `send_email`: see "Qualification", "Hidden finds" and "Emails".
  Unknown fields are refused (`422`), including `audience` on an edit.

### Editing

While a promotion is a **draft**, anything can change except its audience. Once it is **active** only
`name`, `title`, `description`, `ends_at`, `total_cap` and `per_customer_cap` can: asking to change
the deal (`code`, `kind`, `percent_bp`, `amount_usd_minor`, the limits, `scope`, `scope_ids`,
`starts_at`, `qualification`, `max_discoveries`, `send_email`)
is `409 promotion_locked` and nothing changes. An ended or archived promotion cannot be edited.
`total_cap` cannot go below the number already used.

### Promotion fields you get back

`state` says what it is right now: `draft`, `scheduled` (active, not started), `live`, `expired`,
`archived`. `status` is what is stored (the daily sweep moves `active` to `expired` after the end).

### Audience numbers

`GET /admin/promotions/{id}/audience`:

```json
{"promotion_id": "…", "audience": "qualified", "state": "live",
 "qualifying_now": 240, "emailable": 180, "discovered": null, "discoveries_left": null,
 "granted": 12, "unused": 7, "held": 1, "redeemed": 4, "released": 0,
 "as_of": "2026-11-03T09:00:00Z"}
```

`granted` / `unused` count coupons issued and not yet used. `held` is orders that carry the offer but
are unpaid, `redeemed` orders that paid with it, `released` orders cancelled before paying.
Works on a **draft** too, so you can see how many customers qualify **before** activating, and again
after. `qualifying_now` is how many customers meet the rule today (`null` when there is no rule),
`emailable` how many of those opted in to promotional email (for a `public` code, everyone who has).
For an egg, `discovered` and `discoveries_left` count the finds. `redeemed` is how many orders paid
with it since it went live.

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
concurrent checkouts cannot overshoot.

**Holds lapse.** An unpaid order keeps its place for `PROMOTION_HOLD_HOURS` (default 24, 1 to 168).
After that the sweep gives the place back (`held` becomes `released`, the coupon returns to
`available`), so abandoned checkouts cannot use up a small `total_cap`. Orders with a payment in
flight keep theirs. The order itself is untouched and can still be paid:

- When the customer pays (`POST /payments/orders/{id}/pay`) the place is taken again if one is free,
  **before** any charge. If it is not (the promotion ended or ran out, or the coupon was used on
  another order) the answer is `409 promotion_hold_lapsed` and nothing is charged: the client tells
  the customer the offer is no longer available and offers to cancel the order and check out again.
- If a payment lands anyway (a payment that was already in flight), the price the customer was
  promised is honoured and the redemption becomes `consumed`.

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
| `promotion_updated` | promotion | `changes` (`{field: [before, after]}`, including `qualification`, `max_discoveries` and `send_email`); not written when nothing changed |
| `promotion_activated` | promotion | |
| `promotion_archived` | promotion | |
| `promotion_granted` | promotion | `customer_id`, `grant_id`, `reason`, `expires_at` |
| `promotion_grant_revoked` | promotion | `grant_id`, `customer_id`, `reason` |

## Operations

`PROMOTION_MAX_DAYS` (default 89, 1 to 89) is the longest a promotion may run. `REWARD_SETTLE_DAYS`
(default 30, 0 to 365) is how long after delivery an order counts toward a reward.
`MIN_CHARGE_USD_MINOR` (50) and `PROMOTION_HOLD_HOURS` (24) are described under "The rules that always hold" and "Redemptions". Every 15 minutes
a sweep (`sync.promotion_rewards`, mirror `POST /internal/sync/promotion-rewards`, ops.md) sends
announcements, issues loyalty coupons, hands out hidden finds and sends reminders. It is bounded,
idempotent and safe to run twice. A daily sweep
(`sync.expire_promotions`, mirror `POST /internal/sync/expire-promotions`, ops.md) marks ended
promotions and unused coupons `expired`; it changes status only and deletes nothing.
Code attempts are limited to 20 per minute per customer.

## Changelog

### 2026-10-19

- New: promotions and coupons (this page). Cart and quote gain `promotion` and `discount_minor`,
  order items gain `discount_minor`, and the order's `price_breakdown` gains `promotion` and
  `discount_limited`.
- New: `PUT`/`DELETE /orders/carts/{id}/promotion`, `GET /customers/me/coupons`.

### 2026-10-20

- New: `qualified`, `loyalty` and `egg` audiences; `qualification`, `max_discoveries` and `send_email`
  on create and edit; `emailable`, `discovered` and `discoveries_left` on the audience numbers.
- New: `birthday_month` on the customer profile (customers.md).
- New: four promotional emails (notify.md) and the `sync.promotion_rewards` sweep.
- Changed: `PATCH /admin/promotions/{id}` refuses unknown fields.

### 2026-10-21

- New: a minimum charge on discounted orders (`MIN_CHARGE_USD_MINOR`).
- New: unpaid orders give their promotion place back after `PROMOTION_HOLD_HOURS`; paying takes it
  again or answers `409 promotion_hold_lapsed` (payments.md). The rewards sweep reports `holds_released`.
- Changed: the announcement goes out when a promotion is activated, not when it starts, and says when it starts.
- Changed: the flag is named `send_email` (it was `announce`), a plain boolean tick on create (default `false`, no hidden
  default per audience); reminders no longer wait for the announcement.
- Changed: promotional email has one footer with the postal address, the reason and the way out.
