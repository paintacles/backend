# Paintacles Backend: Admin-Created Bulk Orders Plan

Format: `plan-creator` (atomic tasks, then verification, then validation). Conventions as in `docs/plan.md`. Task numbers are stable references. Status: planned, nothing built yet. This document is the backend half; the storefront gets its own plan after this merges and `openapi.json` is regenerated.

## Start here (for an implementer who was not in the planning conversation)

Everything below was verified by reading the code at `main` commit `f35f67d`. Function names are reliable, line numbers drift. Anything not verified is listed under "Unverified" so you can check it before relying on it.

**How to work in this repo**

- Read `CLAUDE.md` first, then `docs/plan.md` (task conventions) and the matching skill in `.agents/skills/` before writing code. Domains live in `domains/<name>/`, routers are mounted in `main.py` under `/api/v1`.
- Run `uv run pytest`, `uv run ruff check .` and `uv run ruff format .`. Tests that end in `_pg.py` need Postgres.
- Any change to a route needs the matching section in `docs/api/` in the same change. `tests/test_docs_contract.py` fails otherwise, and `openapi.json` must be regenerated with `python scripts/export_openapi.py`.
- Customer-facing text never says "print on demand" and never names the fulfilment partner.
- Money is integer minor units, never floats. Client-supplied prices are untrusted.
- Test helpers: `tests/support.py` (`register`, `map_variant`, `expected_total`, `pay_body`), fixtures `client`, `db`, `admin_headers` in `tests/conftest.py`, and `tests/flutterwave_fake.py` for card payments.

**Glossary**

- **Organizer / buyer:** the customer who buys for a gathering. Must already have a Paintacles account.
- **Event product:** a Printify product the owner created for one buyer, imported into our catalog as DRAFT. Its variant `price_minor` (USD minor units) is the **regular price**: what one unit would cost at storefront prices.
- **Print provider:** Printify's manufacturer. Its id is `provider_refs["print_provider_id"]` on the variant map. Not the same as our `provider` field, which is `printify`.
- **Printify Choice:** Printify's auto-routing option, where the seller does not pick the print provider. Not used for bulk orders.
- **Floor:** the lowest per-unit USD price an admin may set: catalog cost plus a tax allowance, strictly above cost. Shipping is charged separately.
- **Set price:** the per-unit USD price the admin chooses (at or above the floor). **Saving** shown to the buyer is regular subtotal minus the order's subtotal, shown only when positive.
- **Kind:** `standard` or `bulk` on the order. Bulk means 20 or more units in one admin-created order.
- **`bulk_meta`:** admin-only JSON on the order. Non-null means the order was created through the admin builder (either kind).
- **Offline payment:** money received outside Flutterwave, recorded by the owner as a CONFIRMED payment with provider `offline`.
- **Hold:** the existing wait after payment (`ORDER_HOLD_MINUTES`) before a paid order is sent to Printify.

**Owner-side preconditions for an event product** (done by hand, outside this code)

1. Create the product in Printify with a print provider chosen by hand, using the Catalog filter "Bulk discount eligible".
2. Import it into our catalog (it arrives as DRAFT) and do not publish it.
3. Set each variant's price (the regular price) and make sure each variant has a provider mapping with print files and provider refs. Whether import does this for you is verification 54.

**Worked pricing example** (illustrative numbers, US destination, 20 units)

- Catalog cost per unit 1913 (USD $19.13). Tax allowance 6%: 1913 x 1.06 = 2027.78, rounded up, so the floor is **2028**.
- Regular price per unit 2999. The admin sets **2500**, which is at or above the floor, so it is accepted. 2000 would be refused with `price_below_floor`.
- Items: 20 x 2500 = 50000. Provider shipping 5055 plus the 20% markup (`customer_shipping_usd`) = 6066. Buyer tax from `TAX_RATES` (US is 0). Total 56066.
- Regular subtotal 20 x 2999 = 59980, so the buyer is shown "you save" 9980.
- All of this is computed in USD and converted by `price()` into the buyer's currency with the stored FX rate.

**API contract to build** (shapes the storefront will code against; the `docs/api/` sections in tasks 34 to 38 must match this)

`POST /api/v1/admin/orders/bulk/quote` (any admin, writes nothing). Request:

```json
{
  "customer_id": "uuid",
  "lines": [{ "variant_id": "uuid", "quantity": 20, "unit_price_usd_minor": 2500 }],
  "address_id": "uuid",
  "currency": "USD",
  "print_provider_confirmed": true
}
```

`unit_price_usd_minor` is optional here (the quote then reports the floor). Send exactly one of `address_id` or `shipping_address` (the `AddressCreate` shape from `domains/customers/schemas.py`). Response:

```json
{
  "kind": "bulk",
  "currency": "USD",
  "lines": [{
    "variant_id": "uuid", "sku": "...", "title": "...", "quantity": 20,
    "floor_unit_usd_minor": 2028, "regular_unit_usd_minor": 2999,
    "set_unit_usd_minor": 2500, "unit_minor": 2500, "line_total_minor": 50000
  }],
  "subtotal_minor": 50000, "shipping_minor": 6066, "tax_minor": 0, "total_minor": 56066,
  "regular_subtotal_minor": 59980, "you_save_minor": 9980,
  "expectation": { "shipping_discount_expected": true, "product_discount": "unknown" }
}
```

`POST /api/v1/admin/orders/bulk` (any admin, header `Idempotency-Key` required). Request: the quote request with `unit_price_usd_minor` required on every line, plus `notify_buyer` (default true). Response `201` (mirror how `orders/router.py: checkout` answers a replay):

```json
{ "id": "uuid", "order_number": "PT-...", "status": "pending_payment", "kind": "bulk",
  "customer_id": "uuid", "currency": "USD", "total_minor": 56066 }
```

It deliberately does not return the admin order detail: that route discloses the recipient's phone and logs the read, which creating an order must not trigger. The admin opens the detail afterwards if needed.

`POST /api/v1/payments/admin/orders/{order_id}/offline` (owner only). Request `{ "reason": "10+ chars", "confirmed": true, "method": "bank_transfer", "reference": "3 to 120 chars" }`. Response: the existing `AdminPayment` shape from `domains/admin/console_schemas.py`.

Errors (all use the standard envelope with `error.code`):

| Code | HTTP | Where |
| --- | --- | --- |
| `customer_not_found` | 404 | create, quote |
| `variant_not_found` | 404 | create, quote |
| `order_not_found` | 404 | offline payment |
| `owner_required` | 403 | offline payment |
| `price_below_floor` (`meta.floor_minor`, `meta.sku`) | 422 | create |
| `cost_unknown`, `product_archived`, `mixed_print_providers`, `print_provider_unknown`, `provider_unconfirmed`, `bulk_requires_printify`, `bulk_quantity` (`meta.min`, `meta.max`) | 422 | create, quote |
| `unconfirmed`, `invalid_kind` | 422 | offline payment, order list |
| `idempotency_key_required` | same status as checkout | create |
| `offline_payment_not_allowed` | 409 | offline payment |
| `offline_refund_manual` | 409 | refund approval |

Admin order detail gains `kind` and `bulk` (`created_by`, `floor_unit_usd_minor` and `regular_unit_usd_minor` and `set_unit_usd_minor` keyed by SKU, `allowance_percent`, `print_provider_id`, `provider_confirmed`, `expect_shipping_discount`, `threshold`, `observed` (`shipping_quoted`, `shipping_charged`, `shipping_discount_applied`) once routed, `offline_payment` (`method`, `reference`, `recorded_by`) once recorded). The customer's order gains `kind` and `bulk` (`regular_subtotal_minor`, `you_save_minor`) and nothing else.

**Unverified (confirm by reading code before relying on it)**

1. Whether a Printify import creates variant maps with print files (verification 54). This decides whether a fix is needed before task 13.
2. Whether `PUT /fulfillment/variant-map` accepts `provider_refs` (task 33).
3. The exact Printify order field names `total_price` and `total_tax` (task 20). The code already reads `total_shipping`.
4. Whether `route_order` calls `send_to_production` or leaves the Printify order on hold (verification 48).
5. Whether the `admin_headers` fixture is an owner, which the offline route needs.
6. The status code and header handling `checkout` uses for a missing or replayed `Idempotency-Key`.
7. The signatures of `_post_confirm`, `_lock_order` and the `fee_minor` column on `PaymentTransaction` (task 17).

**Suggested slicing and done**

One pull request is fine. If you split, keep docs with the routes they describe, because the docs contract test fails for a route without a section: (1) tasks 1 to 12 and 33, (2) 13 to 16, 21, 22, 27 to 29 with their docs, (3) 17 to 19, 30 and A1 with docs, (4) 20 and 23 to 26, (5) 31 and 32. Done means: all 80 tasks complete, `uv run pytest`, `ruff check` and `ruff format --check` green, `openapi.json` regenerated, and the owner has run task 75 in the sandbox.

## Why this exists

- Souvenirs for gatherings (family reunions, church groups, office parties, school events) are bought by an **organizer**, in **bulk**, not by individual shoppers browsing. Market-wide Christmas statistics do not describe this buyer.
- For that buyer **customization matters most, and quantity**. The catalog matters little. The goal is to serve an organizer well once so they come back for the next gathering.
- The process is **manual and human-led**, not automated. There is still no photo upload and no product customiser (see `CLAUDE.md`).

The flow this plan supports:

1. An organizer reaches the owner (the channel does not matter) and the owner handles the conversation.
2. They agree on the customization. The owner creates the product in Printify (choosing the print provider by hand), and sends the organizer a mockup.
3. The owner creates a **bulk order for that buyer in the Paintacles admin panel**: product, quantity, address, a simulated shipping fee, and a price.
4. The buyer sees the order in their profile, pays at checkout by default, and tracks delivery there. If they already paid outside the site, the owner records that and the amount is still tracked.
5. After payment and the production hold the order goes to Printify through the existing fulfillment path.

## What the owner decided

| # | Decision | Notes |
| --- | --- | --- |
| D1 | The target buyer is the organizer, buying in bulk. | Ends the "what sells most at Christmas" framing. |
| D2 | Customization and quantity matter, not the catalog. | Catalog "however it is" is fine. |
| D3 | Serve once well, expect repeat gatherings. | Drives the reorder idea (deferred). |
| D4 | The conversation, design, mockup and push to production are manual. | No customiser, no uploads. |
| D5 | Forget Printify Choice. Design the product anyway, find providers with the "Bulk discount eligible" catalog filter, and choose the print provider manually. | Backed by two dashboard tests (see Evidence). |
| D6 | Build on the assumption that the Printify API applies bulk discounts like the dashboard does. The owner will test locally with Flutterwave in sandbox. | Still an assumption, see Evidence. |
| D7 | The admin creates the bulk order for the buyer in the admin panel. The buyer sees it in their profile, tracks delivery there, and checks out by default. The admin can mark it already paid, and the amount stays tracked for transparency. | |
| D8 | The admin must know single from bulk, selects a product and quantity, simulates shipping to get the checkout fee, and can raise the price but never lower it. The computed baseline is the floor. Orders carry a bulk tag. | |
| D9 | Only the admin sees Printify's discount. Buyers see what the admin set. The admin cannot set less than what Printify is expected to charge. | |
| D10 | Items to several addresses mean one order per address. | Matches how Printify counts the discount, per order. |
| D11 | The buyer is shown the discount Paintacles gives: what the items would cost bought one at a time at regular prices, against the bulk price. | Never Printify's discount. |
| D12 | Commits use the owner's identity with no co-author attribution. | Repo-local git config is set in both repos. |

## Evidence behind the decisions

### Printify's published bulk rules (help center article, pasted by the owner)

- Two discounts, applied automatically at checkout, on over 100 eligible products. Eligibility and minimums vary by product and print provider.
- **Shipping discount:** up to 50% off, when a **local** print provider is selected in the **United States, Canada or Germany**, for **20 or more** bulk-eligible items from the **same print provider**.
- **Product discount:** 5% to 46% off, varies by product, typically starting at **51+** units of the **same item** from the same eligible print provider, in **all countries**.
- Bulk shipping discounts apply **only with Standard shipping**. Economy does not qualify.
- Discounts apply "regardless of the order type (manual, sample, bulk, or imported)". The API is not named.
- Eligible products carry a "Bulk discount eligible" tag in the Catalog filter, and each eligible print provider shows a badge.
- If no automatic discount appears, Printify has a form to submit a bulk order.
- Printify Premium lowers production prices and can combine with bulk discounts.

### Printify Choice (Printify's Choice page)

- The seller does not select or see the print provider, and it may change between orders.
- 100+ best-selling products, one fixed price regardless of provider, tries to fulfill all Choice items from one location but may split an order.
- In rare cases it can reduce a design by up to 7%.
- The page says nothing about bulk discounts, minimums or maximums.

### The owner's dashboard tests (Printify bulk order flow, US destination)

| Test | Production | Standard shipping | Tax | Result |
| --- | --- | --- | --- | --- |
| Choice wall clock, 100 units ($29.53 each) | $2,953.00 | $602.80 (Economy $503.30) | $177.18 | Total $3,732.98, **no discount** |
| US-provider shirt, 1 unit | $19.13 | n/a | n/a | Page says "Add 19 more eligible items for a bulk shipping discount" |
| Same provider, 20 units (2XL at $19.13) | $382.85 | $50.55 to **$20.20** (Economy $44.60) | $22.97 | Saved $30.75 |
| Same provider, 100 units (L at $17.28) | $1,728.25 | $242.55 to **$99.40** | $103.70 | Saved $143.55, total $1,931.35 (was $2,074.90) |

What the tests show:

1. A Choice product got no bulk discount at 100 units. A provider chosen by hand got the shipping discount at 20 and 100.
2. The threshold of 20 is counted **inside the order being built**, so separate orders do not pool.
3. The observed shipping discount is about **60%**, more than the article's "up to 50%". No percentage is hardcoded anywhere in this plan.
4. This shirt shows only a "% Shipping" tag: **no product discount** was seen up to 100 units. The two orders were different sizes, so unit prices cannot be compared.
5. Once discounted, **Standard is cheaper than Economy**. Before the discount (the clock) Economy was cheaper.
6. The production total is $0.25 above the item cost on both shirt orders, probably a second print area (front and back design). Worth confirming in the dashboard's Production Total dropdown.
7. Printify tax is not flat: about 5.0% on the clock, 5.7% on the shirts. It is a real cost that the buyer-side tax table does not cover.

### Printify API facts (developers.printify.com)

- `shipping_method`: `1` standard (default when omitted), `2` priority, `3` Printify Express, `4` economy.
- An order can be cancelled only while "on-hold" or "payment-not-received". After production starts it cannot.
- `quantity` is a required integer with no documented maximum.
- Creating a product on the fly needs `print_provider_id` and is slow and timeout-prone.
- The sections read do not mention Printify Choice or bulk discounts.
- Our adapter already sends `shipping_method=1` on every Printify order.

### Still an assumption (verify, do not rely)

- **The API applies the bulk shipping and product discounts.** Plausible given "regardless of order type", but the article does not name the API. A search-tool summary that said API orders are eligible reworded the article and cited third-party sites, so it is not evidence. Verification: task 75 (sandbox run) and task 20 (records what Printify actually charged).
- That Choice products can never be bulk-discounted. One product showed no discount. The article is silent. The plan never depends on it, because the provider is chosen by hand.
- Whether `total_price` and `total_tax` are the exact field names in Printify's order response. The code already reads `total_shipping`.

### Corrections to earlier guesses in the planning discussion

- "Printify does not discount by volume" was wrong. It does, under the rules above.
- Suggested caps (200 units), a minimum order value and a Dec 1 cutoff were invented and are withdrawn. The only limits in this plan are configurable (`BULK_MIN_UNITS`, `BULK_MAX_UNITS`).

## Defaults this plan chose (change one and the tasks change)

1. **Admin prices in USD minor units.** `price()` already converts to the buyer's currency with the stored FX rate.
2. **Floor** = the variant's catalog cost (`cost_minor`) plus a tax allowance (`BULK_COST_ALLOWANCE_PERCENT`, default 6, from the 5.0% to 5.7% seen), rounded up, and strictly above cost. Unknown cost fails closed. Printify's real discount is not assumed, so any real discount is margin. The floor can move to Printify's actual cost after the sandbox run proves the API discounts.
3. **Bulk threshold 20 units**, matching Printify's shipping threshold and the existing bulk quote minimum. Ceiling 1,000 by default (`BULK_MAX_UNITS`, up to 10,000). Below 20 an admin-created order is `standard`: same builder, no bulk rules.
4. **Event products stay DRAFT.** DRAFT products cannot be bought from a cart or seen on the storefront, but the admin builder judges them without the status check. ARCHIVED is refused.
5. **Provider eligibility is attested per order** by the admin (a checkbox: "the provider shows the Bulk discount eligible badge"), because Choice cannot be detected from the API.
6. **Offline payment** is owner-only, needs a reason and `confirmed`, creates a CONFIRMED payment with provider `offline` plus a ledger row, and is audited. It is a deliberate second path to PAID next to the card confirmation path.
7. **Refunds on offline payments are refused in v1** (`offline_refund_manual`). The owner refunds outside the system.
8. **The buyer must already have an account.** The admin finds them with `GET /admin/customers`.
9. **`bulk_meta` non-null means admin-created** (either kind). It is admin-only and never part of a customer schema.
10. **Kind is a string with a check constraint**, not a Postgres enum, and order events use the existing ADJUSTMENT kind (hidden from customers by the allowlist), so no enum migration is needed.
11. **A mandatory "bulk order ready" email** (money trail) tells the buyer to pay. The admin can suppress it (`notify_buyer=false`) when marking paid straight away.
12. **Free shipping never applies to bulk orders**, even if `FREE_SHIPPING_AT_USD_MINOR` is set later.
13. **The floor is not rechecked at payment time**, same as normal checkout.
14. **Bulk orders are excluded from the recommendation refresh by default**, and counted in analytics (the revenue is real).
15. **The existing override-total action is refused on admin-created orders** (`override_not_allowed`). To change the price of an admin-created order, cancel it and create a new one, so the floor always holds.

## Open questions (the plan proceeds on the defaults above unless the owner decides otherwise)

1. Should bulk orders count toward rewards (`domains/promotions/qualification.py`)? Task 32 waits on this.
2. Confirm excluding bulk orders from recommendations (task 31).
3. Is refusing offline refunds in v1 acceptable (default 7)?
4. Is 6% the right tax allowance, or should it differ by destination?

## What in the code shaped the plan

- `payments/service.py`: `_confirm` is documented as the only place a payment becomes paid, and fulfillment's `assert_paid` requires a CONFIRMED payment. Hence the offline path (task 17) must leave a payment row and rewrite that docstring.
- `payments/service.py: _execute_approved` always calls the card provider. An offline payment would send Flutterwave a reference it does not know, hence the guard (task 19).
- `orders/service.py: checkout()` builds orders from carts, freezes print files per line (`freeze_print_files`), and is idempotent by `(customer_id, idempotency_key)`. The bulk builder mirrors it without a cart.
- `orders/pricing.py: PricedLine` caps quantity at 99 and `price()` zeroes shipping above `FREE_SHIPPING_AT_USD_MINOR`. Both would break or lose money on bulk orders (tasks 5 and 6).
- `orders/service.py` helpers `_shipping_for`, `_rate_for`, `_generate_order_number` are private but needed by the new module (tasks 7 to 9).
- `catalog/rules.py: unavailable_reason` refuses non-ACTIVE products unless the caller passes no status, which is how the bulk path orders DRAFT products.
- `fulfillment/service.py: _reconcile_shipping` already records quoted versus charged shipping. Extending it makes the "does the API discount" assumption observable per order (task 20).
- `orders/schemas.py: customer_view` and the event allowlist already keep internals away from customers. New fields must be added deliberately.
- Orders created by an admin pay through the existing `/orders/{id}` pay step and `payments.initiate`, which requires the order's own customer.
- `domains/notify`: every email needs a registry entry, template, sample context and a row in `docs/api/notify.md`.
- Rewards, recommendations and analytics read paid orders (`promotions/qualification.py`, `catalog/recommendation_repository.py`, `analytics/repository.py`).
- `admin/service.py: override_total` sets `order.total_minor` to any non-negative value on an unpaid order and checks no floor. Left alone, an admin could price a bulk order below the floor through it, defeating D8 and D9. Found while planning the storefront (the console offers that action on every unpaid order). Task A1 closes it. It is lettered, not numbered, so the existing task numbers stay stable.

## Deferred (each needs its own plan)

- Linking an order to an existing bulk quote request and marking the quote completed.
- Recording offline refunds in the system.
- Rechecking the floor when the buyer pays.
- Creating buyer accounts from the admin panel.
- A "reorder this event" action (the repeat-business idea).
- Moving the floor to Printify's actual discounted cost once the API test passes.

## Order of work and conditions

1. Run verification 54 first. If a Printify import does not create variant maps with print files, add a fix before task 13 that creates them.
2. Build tasks 1 to 33 and A1, then docs 34 to 39. The storefront starts after the backend merges and the client is regenerated from `openapi.json`.
3. Read the matching skills in `.agents/skills/` before writing code, as `CLAUDE.md` requires.
4. Printify has no sandbox. A routed order is real unless cancelled while on hold. Check task 48 before the sandbox run (task 75).
5. Refresh the context graph with `trail build` after the big changes (the CLI was not available while planning).
6. Commit with the owner's identity and no co-author trailers.

## Task List: 40 problems → 80 tasks

### Fix Tasks (40)

1. Add `kind`, `bulk_meta` and `bulk_regular_subtotal_minor` to `Order` in `domains/orders/models.py`
   Problem: orders cannot be tagged bulk or carry admin-only pricing data.
   Fix: add `kind String(16) default/server_default "standard"` with `CheckConstraint("kind IN ('standard','bulk')", name="kind_valid")`, `bulk_meta JSONB null` (non-null means admin-created, admin-only, never in a customer schema) and `bulk_regular_subtotal_minor Integer null`; add `ORDER_KIND_STANDARD` and `ORDER_KIND_BULK` constants.
   Touches: `domains/orders/models.py: Order`

2. Add migration `alembic/versions/b0e1d2c3a4f5_bulk_orders.py` with `down_revision` set to the current head
   Problem: the three columns need a schema change that keeps old orders valid. Confirm the head with `uv run alembic heads`, since `main` has moved.
   Fix: `op.add_column` three times (`kind` with `server_default="standard"`), `op.create_check_constraint(op.f("ck_orders_kind_valid"), ...)`, and a downgrade that drops the constraint then the columns.
   Touches: `alembic/versions/b0e1d2c3a4f5_bulk_orders.py`

3. Add `bulk_min_units()`, `bulk_max_units()` and `bulk_cost_allowance_percent()` after `shipping_markup_percent()` in `core/config.py`
   Problem: threshold, ceiling and tax allowance would otherwise be literals.
   Fix: `_env_int("BULK_MIN_UNITS", 20, 2, 1000)`, `_env_int("BULK_MAX_UNITS", 1000, 20, 10000)` returning `max(value, bulk_min_units())`, `_env_decimal("BULK_COST_ALLOWANCE_PERCENT", "6", "0", "30")`.
   Touches: `core/config.py`

4. Add `BULK_MIN_UNITS`, `BULK_MAX_UNITS`, `BULK_COST_ALLOWANCE_PERCENT` with one-line comments to `.env.example`
   Problem: `tests/test_env_example.py` requires every setting to be listed.
   Fix: append the three keys with their defaults near `SHIPPING_MARKUP_PERCENT`.
   Touches: `.env.example`

5. Replace `le=99` with `le=10000` in `PricedLine.quantity` in `domains/orders/pricing.py`
   Problem: `price()` raises a validation error for any bulk line above 99 units.
   Fix: raise the model ceiling and add a comment that carts keep their own 99 cap in `CartItemAdd`, `CartLine` and `CartItemSet`.
   Touches: `domains/orders/pricing.py: PricedLine`

6. Add `allow_free_shipping: bool = True` to `price()` in `domains/orders/pricing.py`
   Problem: if `FREE_SHIPPING_AT_USD_MINOR` is ever set, every large bulk order would ship free and the store would pay Printify's shipping.
   Fix: skip the free-shipping branch when the flag is false, and have `quote_bulk` and `create_bulk_order` pass `False`.
   Touches: `domains/orders/pricing.py: price`, `domains/orders/bulk.py`

7. Rename `_shipping_for` to `shipping_for` in `domains/orders/service.py`
   Problem: the bulk module needs the same shipping resolution and must not import a private name.
   Fix: rename the function and its call site in `build_quote()`.
   Touches: `domains/orders/service.py: _shipping_for, build_quote`

8. Rename `_rate_for` to `rate_for` in `domains/orders/service.py`
   Problem: `create_bulk_order` needs the FX rate and cannot import a private name.
   Fix: rename it and update every call site, including `build_quote()`.
   Touches: `domains/orders/service.py`

9. Rename `_generate_order_number` to `generate_order_number` in `domains/orders/service.py`
   Problem: same reason.
   Fix: rename it and update its call in `checkout()`.
   Touches: `domains/orders/service.py`

10. Extract `PRINTIFY_STANDARD_SHIPPING = 1` in `domains/fulfillment/adapters/printify.py` and use it in `create_order()` and `route_order()`
    Problem: the Standard method is a bare `1` in three places, so bulk rules cannot reference it.
    Fix: define the constant, make it the `create_order` default, and replace the literals in `fulfillment/service.py`.
    Touches: `adapters/printify.py: create_order`, `fulfillment/service.py: route_order`

11. Add `PriceBelowFloorError`, `CostUnknownError`, `MixedPrintProvidersError`, `PrintProviderUnknownError`, `ProviderUnconfirmedError`, `BulkRequiresPrintifyError`, `BulkQuantityError`, `ProductArchivedError` to `domains/orders/errors.py`
    Problem: bulk rules have no typed failures for the router to map.
    Fix: add each class with the fields the response `meta` needs (`floor_minor`, `sku`, `min`, `max`).
    Touches: `domains/orders/errors.py`

12. Create `domains/orders/bulk_schemas.py` with `BulkLineIn`, `BulkQuoteRequest`, `BulkCreateRequest`, `BulkQuoteLine`, `BulkQuoteResponse`, `BulkExpectation`
    Problem: no contract exists for the admin bulk routes.
    Fix: `extra="forbid"`; `BulkLineIn(variant_id, quantity ge=1 le=10000, unit_price_usd_minor ge=1)`; quote lets the price be omitted (returns the floor); create requires it; `lines` min 1 max 50; exactly one of `address_id` or `shipping_address`; `customer_id`, `print_provider_confirmed`, `notify_buyer`; responses never include supplier names.
    Touches: `domains/orders/bulk_schemas.py`

13. Add `floor_unit_usd_minor(variant, allowance_percent)` in `domains/orders/bulk.py`
    Problem: there is no server-side minimum price.
    Fix: read `rules.cost_minor(variant)`, raise `CostUnknownError` when `None`, compute `max(ceil(cost * (100 + allowance) / 100), cost + 1)` with `Decimal` and `ROUND_CEILING` (the pattern of `customer_shipping_usd`).
    Touches: `domains/orders/bulk.py: floor_unit_usd_minor`

14. Add `assess_bulk(lines, maps, country, provider, confirmed)` in `domains/orders/bulk.py`
    Problem: nothing enforces one provider, Standard shipping or the attestation.
    Fix: below `bulk_min_units()` return kind `standard` with no checks; at or above it require total units `<= bulk_max_units()`, `provider == "printify"`, exactly one distinct non-null `provider_refs["print_provider_id"]` across `fulfillment_repo.list_maps`, and `confirmed is True`; return the admin-only expectation (shipping discount expected only for US, CA, DE; product discount "unknown").
    Touches: `domains/orders/bulk.py: assess_bulk`

15. Add `quote_bulk(db, request)` in `domains/orders/bulk.py`
    Problem: the admin cannot see shipping, floor and regular price before creating an order.
    Fix: load variants with `catalog_repo.get_variants_with_status`, reject ARCHIVED, judge with `rules.unavailable_reason(variant, None, rate, currency=...)` so DRAFT passes, get the rate from `orders_service.rate_for` and shipping from `orders_service.shipping_for` plus `customer_shipping_usd`, build totals with `price(..., allow_free_shipping=False)`, and return per-line floor, regular, set price and the `assess_bulk` result; write nothing.
    Touches: `domains/orders/bulk.py: quote_bulk`

16. Add `create_bulk_order(db, admin_actor, request, idempotency_key)` in `domains/orders/bulk.py`
    Problem: an admin cannot create a payable order owned by the buyer.
    Fix: return the existing order on `repository.get_order_by_key`; reject a set price below the floor with `PriceBelowFloorError`; build `Order(PENDING_PAYMENT, kind, bulk_meta, bulk_regular_subtotal_minor)` and lines as `checkout()` does (`generate_order_number`, `to_usd_minor`, `cost_minor` per line); record CREATED and a hidden ADJUSTMENT `bulk_order_created`; call `fulfillment_repo.freeze_print_files`; enqueue the buyer email unless `notify_buyer` is false; no cart, no promotion, no verified-email gate. The floor applies to both kinds; below the threshold only the bulk rules (one provider, attestation, Standard shipping) are skipped. `bulk_meta` holds: creator, floor, regular and set unit prices per SKU, allowance, print provider id, attestation, expected shipping discount, threshold.
    Touches: `domains/orders/bulk.py: create_bulk_order`

17. Add `OFFLINE_PROVIDER = "offline"` and `record_offline_payment(db, admin, order_id, method, reference, reason, confirmed)` in `domains/payments/service.py`, and rewrite the module docstring claim that `mark_paid` is reachable only from `_confirm`
    Problem: an admin cannot record money received outside Flutterwave, and fulfillment requires a CONFIRMED payment.
    Fix: lock the order with `_lock_order`; require `PENDING_PAYMENT` and `order.bulk_meta is not None`; allow no payment or a FAILED one; create `Payment(provider="offline", amount_minor=order.total_minor, status=CONFIRMED)` plus a succeeded charge `PaymentTransaction(reference=f"offline-{payment.id}", provider_ref=reference, fee_minor=0)`; call `orders_service.mark_paid` and `_post_confirm`; write `audit.record(..., "order_paid_offline", ...)`. The amount is never a client input. Also store `{method, reference, recorded_by}` under `bulk_meta["offline_payment"]` by assigning a new dict, so the admin order detail can show it.
    Touches: `domains/payments/service.py`

18. Add `OfflinePaymentNotAllowedError` and `OfflineRefundManualError` to `domains/payments/errors.py`
    Problem: the offline path and its refund guard have no error types.
    Fix: add both classes with fields for the 409 mapping.
    Touches: `domains/payments/errors.py`

19. Guard `_execute_approved()` in `domains/payments/service.py`
    Problem: approving a refund on an offline payment would call Flutterwave with a reference it does not know.
    Fix: at the top, raise `OfflineRefundManualError` when `payment.provider == OFFLINE_PROVIDER`, before the refund transaction is created.
    Touches: `domains/payments/service.py: _execute_approved`

20. Extend `_reconcile_shipping()` in `domains/fulfillment/service.py`
    Problem: nothing shows whether the Printify API applied a bulk discount.
    Fix: store `total_price` and `total_tax` from `provider_raw` in `fulfillment.raw["cost"]`; when `order.bulk_meta` is set, write `observed: {shipping_quoted, shipping_charged, shipping_discount_applied}` into it by assigning a new dict. Confirm the field names against a real response.
    Touches: `domains/fulfillment/service.py: _reconcile_shipping`

21. Add `kind` and `bulk` to `OrderResponse` and `customer_view()` in `domains/orders/schemas.py`
    Problem: buyers cannot see the bulk tag or their saving.
    Fix: add `kind: str = "standard"` and `bulk: BulkSavings | None` (`regular_subtotal_minor`, `you_save_minor`), set in `customer_view` only when `kind == "bulk"` and regular exceeds `price_breakdown["subtotal_minor"]`; never declare `bulk_meta`.
    Touches: `domains/orders/schemas.py`

22. Add `kind` to `AdminOrderSummary` and `kind` plus `bulk: AdminBulkInfo | None` to `AdminOrderDetail`, and map them in `list_orders()` and `get_order()`
    Problem: the admin cannot see tag, floor, attestation, expectation, observed discount or the offline payment.
    Fix: add `AdminBulkInfo` fields and fill them from `bulk_meta`.
    Touches: `domains/admin/console_schemas.py`, `domains/admin/console_service.py`

23. Add `"bulk_order_ready": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {**_NAME, "link": ""})` in `domains/notify/registry.py: TEMPLATE_META`
    Problem: the buyer is never told an order is waiting for payment.
    Fix: register a mandatory money-trail email.
    Touches: `domains/notify/registry.py`

24. Add the `bulk_order_ready` template under `domains/notify/templates/emails/` following the `order_confirmation` file pattern
    Problem: the registered email has no content.
    Fix: write the copy (order number, total, pay link) built from `FRONTEND_BASE_URL`; never "print on demand" or the supplier's name.
    Touches: `domains/notify/templates/emails/`

25. Add a `bulk_order_ready` entry to `SAMPLE_CONTEXTS` in `domains/notify/samples.py`
    Problem: the template test suite renders every template from a sample.
    Fix: add `order_number`, `name`, `total`, `link`.
    Touches: `domains/notify/samples.py`

26. Add `enqueue_bulk_order_ready(db, *, order_id, order_number, total_minor, currency, to_email, to_name, link)` in `workers/dispatch.py`
    Problem: there is no outbox call for the email.
    Fix: mirror `enqueue_order_confirmation` with dedupe key `order:{order_id}:bulk-ready`.
    Touches: `workers/dispatch.py`

27. Add `POST /admin/orders/bulk/quote` in `domains/admin/console_router.py`
    Problem: no read-only simulation route.
    Fix: `current_admin` and `@limit("default")` on a route that calls `bulk.quote_bulk`, and map the bulk errors to 422 with the codes `price_below_floor`, `cost_unknown`, `mixed_print_providers`, `print_provider_unknown`, `provider_unconfirmed`, `bulk_requires_printify`, `bulk_quantity`, `product_archived`.
    Touches: `domains/admin/console_router.py`

28. Add `POST /admin/orders/bulk` in `domains/admin/console_router.py`
    Problem: no route creates the order.
    Fix: require `Idempotency-Key` (`idempotency_key_required` like checkout), call `bulk.create_bulk_order` with `actor=f"admin:{admin.id}"`, write `audit.record(db, admin, "bulk_order_created", "order", order.id)`, return 201 with the compact `{id, order_number, status, kind, customer_id, currency, total_minor}` (not the admin order detail, which discloses the recipient's phone and logs the read), 404 `customer_not_found` for a missing or deleted buyer. Declare both bulk routes before `/orders/{order_id}`.
    Touches: `domains/admin/console_router.py`

29. Add a `kind` filter to `list_orders()` in `domains/admin/console_router.py` and `console_service.list_orders`
    Problem: the admin cannot list only bulk orders.
    Fix: accept `kind` validated against `{"standard","bulk"}` with `422 invalid_kind`, and filter `Order.kind`.
    Touches: `console_router.py`, `console_service.py`

30. Add `POST /payments/admin/orders/{order_id}/offline` in `domains/payments/admin_router.py`
    Problem: no route records an offline payment.
    Fix: `require_owner`, a body extending `ReasonedRequest` (from `domains/admin/schemas.py`: `reason` 10+ chars and `confirmed`) plus `method: Literal["bank_transfer","cash","other"]` and `reference: str` (3 to 120 chars), call `service.record_offline_payment`, map `UnconfirmedError` (from `domains/admin/errors.py`) and `OfflinePaymentNotAllowedError`, and return the `AdminPayment` shape.
    Touches: `domains/payments/admin_router.py`, `domains/payments/schemas.py`

31. Exclude `kind == "bulk"` orders from the paid-order walk in `domains/catalog/recommendation_repository.py`
    Problem: a one-off 100-unit event purchase would skew recommendations.
    Fix: add the filter (read the file first, this is the default pending open question 2).
    Touches: `domains/catalog/recommendation_repository.py`

32. Exclude bulk orders from spend qualification in `domains/promotions/qualification.py`, or keep them, per open question 1
    Problem: a 100-unit order could push a buyer past a reward threshold meant for retail spend.
    Fix: filter on `Order.kind` once the owner decides.
    Touches: `domains/promotions/qualification.py`

33. Add a `provider_refs` parameter to `map_variant()` in `tests/support.py`
    Problem: tests for the one-provider rule need to set `print_provider_id`.
    Fix: pass `provider_refs` through to `PUT /fulfillment/variant-map` (confirm the route accepts it).
    Touches: `tests/support.py`

34. Add sections for the two bulk routes, the `kind` filter and the new error codes to `docs/api/admin.md`
    Problem: `tests/test_docs_contract.py` fails on undocumented routes.
    Fix: add `### POST /admin/orders/bulk/quote` and `### POST /admin/orders/bulk`, each with **Access:**, **Request**, **Response**, **Status Codes**, **Error Codes**, plus a changelog line.
    Touches: `docs/api/admin.md`

35. Add `kind` and `bulk` to the order response docs in `docs/api/orders.md`
    Problem: the frontend contract lacks the new fields.
    Fix: document both and state that cost, floor and supplier are never returned; add a changelog line.
    Touches: `docs/api/orders.md`

36. Add the offline payment route, its owner-only rule and the refund guard to `docs/api/payments.md`
    Problem: the second path to paid and the refund limit must be documented.
    Fix: add the route section, the codes `offline_payment_not_allowed` and `offline_refund_manual`, and a Behavior Note that the owner refunds outside the system.
    Touches: `docs/api/payments.md`

37. Add `bulk_order_ready` to the email table in `docs/api/notify.md`
    Problem: that file lists every email we send.
    Fix: add a row (`order_money`, mandatory, "A bulk order is ready for payment").
    Touches: `docs/api/notify.md`

38. Add the three `BULK_*` settings to Deployment notes in `docs/api/README.md`
    Problem: deployers need to know the meaning and ranges.
    Fix: add a short Bulk orders paragraph.
    Touches: `docs/api/README.md`

39. Regenerate `openapi.json` with `python scripts/export_openapi.py`
    Problem: the committed file goes stale and `tests/test_openapi_export.py` fails.
    Fix: run the script and commit the result.
    Touches: `openapi.json`

A1. Reject `override_total` on admin-created orders in `domains/admin/service.py`
    Problem: `override_total` sets `order.total_minor` to any non-negative value on an unpaid order, so an admin could lower a bulk order below its floor and defeat D8 and D9.
    Fix: after loading the order, raise `OverrideNotAllowedError(order_id, "admin_created")` when `order.bulk_meta is not None`, and add that reason to the `override_not_allowed` entry in `docs/api/admin.md`. To change an admin-created order's price, cancel it and create a new one.
    Touches: `domains/admin/service.py: override_total`, `docs/api/admin.md`

### Verification Tasks (19)

40. Verify the migration matches the model
    Check: column types, defaults and constraint name `ck_orders_kind_valid` are identical in `orders/models.py` and the migration; downgrade reverses upgrade.
    Method: read both files.

41. Verify `bulk_meta`, cost and floor never reach a customer
    Check: no customer schema declares `bulk_meta`; `customer_view` strips internals; the account data export (`domains/account/service.py`) and MCP order tools (`domains/mcp/tools/orders.py`, `post_purchase.py`) do not serialize raw `Order` columns that include it.
    Method: trace each serializer.

42. Verify the floor cannot be bypassed
    Check: the floor derives only from `rules.cost_minor(variant)`; no request field carries a floor; the price check runs before the `Order` is built; unknown cost fails closed.
    Method: trace `create_bulk_order` and `floor_unit_usd_minor`.

43. Verify all money math is integer or `Decimal`
    Check: no `float` in `bulk.py`; ceiling rounding in the floor; line totals are `quantity * unit`.
    Method: read `bulk.py`.

44. Verify offline payment is the only other way to PAID
    Check: callers of `orders_service.mark_paid` are exactly `_confirm` and `record_offline_payment`; the route is `require_owner` and requires `confirmed`.
    Method: grep and read.

45. Verify refund and cancel paths with an offline payment
    Check: `approve_refund_request`, direct refund and `orders_service.cancel` never reach a provider call when `payment.provider == "offline"`, and `request_refund_for_cancellation` only opens a request.
    Method: trace each to `_execute_approved` and `_send_refund`.

46. Verify create is idempotent
    Check: a replayed key returns the same order, writes no second event or print-file freeze, and enqueues no second email (dedupe key).
    Method: trace `create_bulk_order` and `repository.get_order_by_key`.

47. Verify Standard shipping reaches Printify for bulk orders
    Check: `route_order` passes `PRINTIFY_STANDARD_SHIPPING` and the adapter rejects other values.
    Method: trace `route_order` to `adapters/printify.py: create_order`.

48. Verify what `route_order` leaves in Printify
    Check: whether `send_to_production` is called at routing or only later, so it is known whether a sandbox run produces a real order.
    Method: read `fulfillment/service.py` and `adapters/printify.py`.

49. Verify the state machine and the release job work with an offline payment
    Check: PENDING_PAYMENT to PAID is legal, `fulfillment_release_at` is set, the release job is enqueued with its dedupe key, and `release_order` passes `assert_paid`.
    Method: trace `mark_paid` to `release_order`.

50. Verify the reconcile sweep skips offline payments
    Check: `payments.service.reconcile` selects only PENDING or REQUIRES_ACTION, so no provider fetch uses an offline reference.
    Method: read `reconcile`.

51. Verify only the buyer can card-pay an admin-created order
    Check: `payments.initiate` requires `order.customer_id == customer_id`, and no admin route starts a card charge for a buyer.
    Method: read `initiate` and `payments/admin_router.py`.

52. Verify customer-facing copy
    Check: the new template, `BulkSavings` labels and error messages avoid "print on demand" and the supplier's name.
    Method: grep the new files.

53. Verify the cart cap survived the `PricedLine` change
    Check: `CartItemAdd`, `CartLine` and `CartItemSet` still have `le=99`.
    Method: read `domains/orders/schemas.py`.

54. Verify an imported Printify product gets a variant map with print files (run first)
    Check: whether `admin.service.printify_import` or the sync creates the map and print-file URLs that `freeze_print_files` copies. If not, add a fix before task 13 to create them.
    Method: trace `printify_import`.

55. Verify error codes in code and docs agree
    Check: every code raised in `bulk.py` and the two payment errors appears in the matching Error Codes tables.
    Method: compare the files.

56. Verify what a bulk order does to rewards, recommendations and analytics
    Check: read `promotions/qualification.py`, `catalog/recommendation_repository.py` and `analytics/repository.py` and confirm the defaults (exclude from recommendations, count in analytics, rewards per the owner's answer).
    Method: read the three files.

57. Verify every renamed helper has no stale call site
    Check: `_shipping_for`, `_rate_for` and `_generate_order_number` no longer appear anywhere in the repo.
    Method: grep for the old names.

A2. Verify nothing else changes an admin-created order's total or lines after creation
    Check: the only writers of `Order.total_minor` and `OrderItem.unit_minor` are `checkout`, `create_bulk_order` and `override_total` (now refused for admin-created orders), and no promotion or refund path rewrites them.
    Method: grep for assignments to both fields across `domains/`.

### Validation Tasks (21)

58. Run the migration both ways
    Command: `uv run alembic upgrade head`, `uv run alembic downgrade -1`, `uv run alembic upgrade head`, `uv run alembic heads`
    Expected: clean runs and a single head.
    Validates: 1, 2, 40.

59. Assert the kind constraint
    Input: insert an `Order` with `kind="weird"`.
    Expected: `IntegrityError` on `ck_orders_kind_valid`.
    Validates: 1, 2.

60. Assert floor behavior in `tests/test_bulk_orders.py`
    Input: unit price below the floor, equal to the floor, and a variant with no `cost_minor`.
    Expected: 422 `price_below_floor` with `meta.floor`, 201, and 422 `cost_unknown`.
    Validates: 13, 16, 42.

61. Assert the threshold boundaries
    Input: 19, 20 and `BULK_MAX_UNITS + 1` units.
    Expected: kind `standard`, kind `bulk`, 422 `bulk_quantity`.
    Validates: 3, 5, 14.

62. Assert enforcement
    Input: two variants with different `print_provider_id`, a missing id, `print_provider_confirmed=false`, and a non-Printify provider.
    Expected: 422 `mixed_print_providers`, `print_provider_unknown`, `provider_unconfirmed`, `bulk_requires_printify`.
    Validates: 11, 14.

63. Assert the shipping simulation
    Input: 20 units to US, to DE and to NG.
    Expected: `shipping_minor` equals provider shipping plus markup; shipping discount expected true, true, false.
    Validates: 7, 15.

64. Assert DRAFT products work in bulk only
    Input: a DRAFT variant, added to a cart and in a bulk create.
    Expected: cart `not_active`; bulk 201; absent from `GET /catalog/products`.
    Validates: 15, 16.

65. Assert the buyer's view
    Input: `GET /orders/{id}` as the buyer.
    Expected: `kind="bulk"`, `bulk.you_save_minor` correct, no `bulk_meta`, `cost_minor`, `provider` or `shipping_quote`.
    Validates: 21, 41.

66. Run buyer payment end to end with the Flutterwave fake (`tests/flutterwave_fake.py`)
    Input: admin creates the order, the buyer pays, `ORDER_HOLD_MINUTES=0`, release runs.
    Expected: PAID, ROUTED, adapter called with `shipping_method=1`, `bulk_meta.observed` filled.
    Validates: 10, 16, 20, 47, 49.

67. Assert offline payment
    Input: owner records bank transfer; then a non-owner admin; then a replay.
    Expected: PAID, a `Payment(provider="offline")`, an invoice, an audit row; 403 `owner_required`; 409.
    Validates: 17, 18, 30, 44.

68. Add `tests/test_bulk_orders_concurrency_pg.py`
    Input: two simultaneous offline payments for one order.
    Expected: exactly one `Payment`, one PAID transition.
    Validates: 17.

69. Assert the refund guard
    Input: cancel an offline-paid order in the hold window, then approve the refund request.
    Expected: a request is opened, approval returns 409 `offline_refund_manual`, the fake records zero refund calls.
    Validates: 19, 45.

70. Assert idempotent create
    Input: the same `Idempotency-Key` twice.
    Expected: the same order id, one CREATED event, one `bulk_order_ready` outbox row.
    Validates: 16, 26, 46.

71. Assert no leaks in exports
    Input: buyer order list, order detail, account data export, MCP order tools.
    Expected: none contains `bulk_meta`, `floor`, `cost_minor` or "printify".
    Validates: 21, 41.

72. Render the new email
    Command: `uv run pytest tests/test_notify_templates.py`
    Expected: `bulk_order_ready` renders and contains no forbidden phrases.
    Validates: 23, 24, 25, 52.

73. Run the contract tests
    Command: `uv run pytest tests/test_docs_contract.py tests/test_openapi_export.py tests/test_openapi_status_codes.py tests/test_env_example.py tests/test_cron_manifest.py`
    Expected: all pass.
    Validates: 4, 34 to 39, 55.

74. Run the full suite and lint
    Command: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`
    Expected: all green.
    Validates: 1 to 39.

75. Run the Flutterwave sandbox end to end (owner)
    Input: create a 20-unit order, pay as the buyer, release.
    Expected: `bulk_meta.observed.shipping_discount_applied` shows whether the API applied the discount. Printify has no sandbox, so check task 48 first and cancel the Printify order while it is on hold if it should not be produced.
    Validates: 20, 48.

76. Assert free shipping never applies to bulk
    Input: set `FREE_SHIPPING_AT_USD_MINOR` low, then quote and create a bulk order and a normal checkout.
    Expected: the bulk order carries shipping; the normal checkout still ships free.
    Validates: 6.

77. Assert recommendations exclude bulk orders
    Input: one paid bulk order and one paid standard order, then run the recommendation refresh.
    Expected: only the standard order contributes.
    Validates: 31.

A3. Assert override-total is refused on an admin-created order
    Input: `POST /admin/orders/{id}/override-total` with a total below the floor on an unpaid bulk order, then the same call on an unpaid retail order.
    Expected: 409 `override_not_allowed` for the bulk order and an unchanged total; the retail order still reprices.
    Validates: A1, A2.

Total: 40 fixes + 19 verifications + 21 validations = 80 tasks
