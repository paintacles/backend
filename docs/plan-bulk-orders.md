# Paintacles Backend: Admin-Created Bulk Orders Plan

Format: `plan-creator` (atomic tasks, then verification, then validation). Conventions as in `docs/plan.md`. Task numbers are stable references. Status: built (all fix tasks 1 to 39, A1 and B1 to B15), with the checks below still open for the owner. Revised in round 2 after owner review and a live check against the owner's Printify shop: the original tasks keep their numbers, and the tasks added in round 2 are lettered B1 onward. This document is the backend half; the storefront half is `src/docs/plan-bulk-orders.md` in `paintacles/frontend` and carries the same revision.

## Start here (for an implementer who was not in the planning conversation)

Everything below was verified by reading the code at `main` commit `f35f67d`. Function names are reliable, line numbers drift. Round 2 checks were made at `003df5d` and against Printify's live API. Anything not verified is listed under "Unverified" so you can check it before relying on it.

**How to work in this repo**

- Read `CLAUDE.md` first, then `docs/plan.md` (task conventions) and the matching skill in `.agents/skills/` before writing code. Domains live in `domains/<name>/`, routers are mounted in `main.py` under `/api/v1`.
- Run `uv run pytest`, `uv run ruff check .` and `uv run ruff format .`. Tests that end in `_pg.py` need Postgres.
- Any change to a route needs the matching section in `docs/api/` in the same change. `tests/test_docs_contract.py` fails otherwise, and `openapi.json` must be regenerated with `python scripts/export_openapi.py`.
- Customer-facing text never says "print on demand" and never names the fulfilment partner.
- Money is integer minor units, never floats. Client-supplied prices are untrusted.
- Test helpers: `tests/support.py` (`register`, `map_variant`, `expected_total`, `pay_body`), fixtures `client`, `db`, `admin_headers` in `tests/conftest.py`, and `tests/flutterwave_fake.py` for card payments.

**Glossary**

- **Organizer / buyer:** the customer who buys for a gathering. Must already have a Paintacles account.
- **Event product:** a Printify product the owner created for one buyer, imported into our catalog as DRAFT. Its variant `price_minor` (USD minor units) is the **regular price**: what one unit would cost at storefront prices. It is retired (deleted) 7 days after its order is fulfilled or cancelled.
- **Print provider:** Printify's manufacturer. Its id is `provider_refs["print_provider_id"]` on the variant map. Not the same as our `provider` field, which is `printify`.
- **Printify Choice:** print provider id `99` (read from Printify's catalog API, where it is titled "Printify Choice"). The seller does not pick the real manufacturer. Every normal product in the owner's shop uses it, because it guarantees the gift message. It is never used for bulk orders: the builder refuses any provider in `BULK_BLOCKED_PRINT_PROVIDER_IDS` (default `99`).
- **Bulk eligibility:** whether Printify lists the product and provider as "Bulk discount eligible". The owner enforces it when designing the product, using the Catalog filter. The code cannot see it and does not ask the admin to attest to it per order.
- **Floor:** the least the order's items may total, in USD: the catalog cost of the lines, plus the provider's shipping for this exact order (simulated live), plus an estimate of the tax Printify charges us, minus the shipping the buyer is charged (a separate line on the order). The items must also total strictly more than the catalog cost. The admin can set any higher price.
- **Set price:** the per-unit USD price the admin chooses for each line. The items must total at least the floor. The **saving** shown to the buyer is the regular subtotal minus the order's subtotal, shown only when positive.
- **Kind:** `standard` or `bulk` on the order. Bulk means 20 or more units in one admin-created order.
- **`bulk_meta`:** admin-only JSON on the order. Non-null means the order was created through the admin builder (either kind).
- **Pay link:** the storefront address where the buyer opens and pays the order, `{FRONTEND_BASE_URL}/orders/{id}`. The create route returns it so the owner can send it directly. Only the buyer's own login can open it.
- **Offline payment:** money received outside Flutterwave, recorded by the owner as a CONFIRMED payment with provider `offline`.
- **Manual refund:** a refund on an offline payment. The system records the decision and tells the owner. The owner sends the money by hand and confirms it, and only then does the payment read as refunded.
- **Retirement:** deleting an event product, its Printify copy and the stored design file addresses of its order, 7 days after the order is fulfilled or cancelled.
- **Hold:** the existing wait after payment (`ORDER_HOLD_MINUTES`) before a paid order is sent to Printify.

**Owner-side preconditions for an event product** (done by hand, outside this code)

1. Create the product in Printify with a print provider chosen by hand. It must not be Printify Choice (`99`). Pick it with the Catalog filter "Bulk discount eligible". Eligibility is your check: the code only refuses blocked providers.
2. Products meant to be sold together in one order must use the same print provider. They may be different product types. The shipping discount follows the provider. The product discount may follow the blueprint instead, so a mixed order is not guaranteed one (see Evidence).
3. Import it into our catalog (it arrives as DRAFT) and do not publish it.
4. Set each variant's price (the regular price) and make sure each variant has a provider mapping with print files and provider refs, including `print_provider_id`. Whether import does this for you is verification 54.
5. Do not delete the product yourself after the sale: the retirement sweep does it 7 days after the order is fulfilled or cancelled.

**Worked pricing example** (illustrative numbers, US destination, 20 units)

- Catalog cost per unit 1913 (USD $19.13), so 20 units cost 38260.
- Provider shipping for exactly these 20 units, from the live quote: 2020. (The Printify shipping calculator quoted $20.20 for 20 units of one shirt to a US address and $48.55 for 19, so the quote already includes the shipping discount from 20 units.) The buyer is charged it plus the 20% markup (`customer_shipping_usd`): 2424.
- Tax estimate: US 6% of cost, 38260 x 0.06 = 2295.6, rounded up to 2296.
- Floor: 38260 + 2020 + 2296 = 42576. Less the shipping charged, the items must total at least **40152**, and strictly more than the cost of 38260, so the minimum is 40152.
- Regular price per unit 2999. The admin sets **2500**: items 50000, accepted, with headroom 50000 + 2424 - 42576 = 9848. Setting 2000 gives 40000, below 40152, and is refused with `price_below_floor` and `meta.floor_minor` 40152.
- The buyer's tax comes from `TAX_RATES` through `price()`, exactly as at checkout (US is 0). Total 50000 + 2424 + 0 = 52424.
- Regular subtotal 20 x 2999 = 59980, so the buyer is shown "you save" 9980.
- Everything is computed in USD. `price()` converts the amounts into the buyer's currency with the stored FX rate, and the floor is compared in USD.
- Printify's tax is the one figure that cannot be simulated: the shipping calculator returns none, and the real tax appears only on the order Printify creates. Task 20 records it so the percentages can be corrected.

**API contract to build** (shapes the storefront will code against; the `docs/api/` sections in tasks 34 to 38 and B15 must match this)

`POST /api/v1/admin/orders/bulk/quote` (any admin, writes nothing). Request:

```json
{
  "customer_id": "uuid",
  "lines": [{ "variant_id": "uuid", "quantity": 20, "unit_price_usd_minor": 2500 }],
  "address_id": "uuid",
  "currency": "USD"
}
```

`unit_price_usd_minor` is optional here (the line is then priced at its regular price, so the admin can read the headroom). Send exactly one of `address_id` or `shipping_address` (the `AddressCreate` shape from `domains/customers/schemas.py`). Response:

```json
{
  "kind": "bulk",
  "currency": "USD",
  "lines": [{
    "variant_id": "uuid", "sku": "...", "title": "...", "quantity": 20,
    "cost_unit_usd_minor": 1913, "regular_unit_usd_minor": 2999,
    "set_unit_usd_minor": 2500, "unit_minor": 2500, "line_total_minor": 50000
  }],
  "subtotal_minor": 50000, "shipping_minor": 2424, "tax_minor": 0, "total_minor": 52424,
  "regular_subtotal_minor": 59980, "you_save_minor": 9980,
  "floor": {
    "cost_usd_minor": 38260, "provider_shipping_usd_minor": 2020,
    "tax_allowance_usd_minor": 2296, "total_usd_minor": 42576,
    "shipping_charged_usd_minor": 2424, "min_items_usd_minor": 40152,
    "headroom_usd_minor": 9848
  },
  "shipping_source": "live",
  "expectation": { "shipping_discount_expected": true, "product_discount": "unknown" }
}
```

`shipping_source` is `live`, `recent` or `saved_rates`. The quote shows a `saved_rates` answer so the admin can retry, and the create route refuses it.

`POST /api/v1/admin/orders/bulk` (any admin, header `Idempotency-Key` required). Request: the quote request with `unit_price_usd_minor` required on every line, plus `notify_buyer` (default true). Response `201` (mirror how `orders/router.py: checkout` answers a replay):

```json
{ "id": "uuid", "order_number": "PT-...", "status": "pending_payment", "kind": "bulk",
  "customer_id": "uuid", "currency": "USD", "total_minor": 52424,
  "pay_url": "https://<storefront>/orders/<id>" }
```

It deliberately does not return the admin order detail: that route discloses the recipient's phone and logs the read, which creating an order must not trigger. The admin opens the detail afterwards if needed. `pay_url` is the link to send to the buyer.

`POST /api/v1/payments/admin/orders/{order_id}/offline` (owner only). Request `{ "reason": "10+ chars", "confirmed": true, "method": "bank_transfer", "reference": "3 to 120 chars" }`. Response: the existing `AdminPayment` shape from `domains/admin/console_schemas.py`.

Refunds on an offline payment use the existing refund request and approval routes, which behave differently only in what they do after the approval is recorded: no provider call is made, the refund transaction stays `pending` with `raw.manual = true`, and `admin_manual_refund_due` is sent to the staff. The owner then confirms with `POST /api/v1/payments/admin/refunds/{transaction_id}/manual-sent` (owner only). Request `{ "reason": "10+ chars", "confirmed": true, "method": "bank_transfer", "reference": "3 to 120 chars" }`. Response: the `AdminPayment` shape.

Errors (all use the standard envelope with `error.code`):

| Code | HTTP | Where |
| --- | --- | --- |
| `customer_not_found` | 404 | create, quote |
| `variant_not_found` | 404 | create, quote |
| `order_not_found` | 404 | offline payment |
| `refund_not_found` | 404 | manual refund confirmation |
| `owner_required` | 403 | offline payment, manual refund confirmation |
| `price_below_floor` (`meta.floor_minor`, `meta.items_minor`) | 422 | create |
| `shipping_quote_not_live` (`meta.source`) | 422 | create |
| `cost_unknown`, `product_archived`, `mixed_print_providers`, `print_provider_unknown`, `print_provider_blocked` (`meta.print_provider_id`), `bulk_requires_printify`, `bulk_quantity` (`meta.min`, `meta.max`) | 422 | create, quote |
| `unconfirmed`, `invalid_kind` | 422 | offline payment and manual refund confirmation, order list |
| `idempotency_key_required` | same status as checkout | create |
| `offline_payment_not_allowed` | 409 | offline payment |
| `manual_refund_not_pending` | 409 | manual refund confirmation |

Admin order detail gains `kind` and `bulk`: `created_by`, `cost_unit_usd_minor` and `regular_unit_usd_minor` and `set_unit_usd_minor` keyed by SKU, the `floor` breakdown as in the quote, `tax_estimate_percent`, `print_provider_id`, `expect_shipping_discount`, `threshold`, `shipping_source`, `pay_url` while the order is unpaid, `retire_on` (null until the order is fulfilled or cancelled) and `retired_at`, `observed` (`shipping_quoted`, `shipping_charged`, `shipping_discount_applied`, `product_cost_catalog`, `product_cost_charged`, `product_discount_applied`, `tax_charged`) once routed, and `offline_payment` (`method`, `reference`, `recorded_by`) once recorded. The customer's order gains `kind` and `bulk` (`regular_subtotal_minor`, `you_save_minor`) and nothing else.

**Verified in round 2**

- `domains/fulfillment/adapters/printify.py: quote_shipping` posts every line and its quantity to `POST /shops/{shop}/orders/shipping.json` in one request and reads `standard`. That is the endpoint the owner's test called, so the buyer's shipping is already the discounted price from 20 units. Saved rates (the fallback) carry no bulk discount.
- Print provider `99` is "Printify Choice". 38 of the owner's 40 products use it. The rest are on `29` (Monster Digital) and `219` (Lumient).
- `catalog/service.py: delete_draft` deletes only DRAFT products and queues cleanup of our stored images. It does not touch Printify. `OrderItem.variant_id` is `SET NULL`, and `OrderPrintFile.urls` keeps the design file addresses per line.
- `payments/service.py: _execute_approved` creates the refund transaction and the approval, then `_send_refund` calls the provider. `RefundRequestStatus` is a Postgres enum, so the plan reuses the transaction status `pending` instead of adding a value.
- Staff emails already exist (`admin_quote_waiting`, `admin_gift_paid`), so `admin_manual_refund_due` follows that pattern.

**Unverified (confirm by reading code before relying on it)**

1. Whether a Printify import creates variant maps with print files and `print_provider_id` (verification 54). This decides whether a fix is needed before task 13.
2. Whether `PUT /fulfillment/variant-map` accepts `provider_refs` (task 33).
3. The exact Printify order field names `total_price` and `total_tax` (task 20). The code already reads `total_shipping`.
4. Whether `route_order` calls `send_to_production` or leaves the Printify order on hold (verification 48).
5. Whether the `admin_headers` fixture is an owner, which the offline route needs.
6. The status code and header handling `checkout` uses for a missing or replayed `Idempotency-Key`.
7. The signatures of `_post_confirm`, `_lock_order`, `_settle_refund` and the `fee_minor` column on `PaymentTransaction` (tasks 17 and B2).
8. Whether Printify's `DELETE /shops/{shop}/products/{product}.json` is refused for a product with an order that is not yet produced, and that deleting it does not break an order already created (task B9). The sweep only runs after the order is fulfilled or cancelled, so this should not arise.
9. Whether the order Printify creates through the API is charged the bulk shipping discount that the calculator quotes (task 75), and whether any product discount applies.
10. How the existing refund decision email is worded and templated (task B8), and who receives `admin_quote_waiting` (verification B21).
11. Which timestamp marks a cancelled order, for the 7 day rule (verification B23).
12. Whether the storefront path `/orders/{id}` is the one the owner means (open question 2).

**Implementation notes (what building it showed)**

- Verification 54 and B20: a Printify import creates the variant maps with `print_provider_id` as an integer, and print files are wired from the stored artwork. The code compares provider ids as text, so `99` and `"99"` are the same.
- Verification 48: `route_order` creates the Printify order and never calls `send_to_production`, so a routed order sits at Printify until Printify auto-approves it (its docs say within 24 hours) or someone approves it in the dashboard. Check this before the sandbox run (task 75).
- Verification 33: `PUT /fulfillment/variant-map` accepts `provider_refs`; `tests/support.py: map_variant` now passes it.
- B21: `admin_manual_refund_due` goes to every active owner (every active admin when there is none), the same as `admin_quote_waiting`.
- B23: cancellation is recorded as a CANCELLED order event, so the 7 day rule uses the first FULFILLED or CANCELLED event.
- The retirement sweep also waits for a pending manual refund, a product that another open order or a cart uses, and a product that is no longer a draft.
- B30 is done (2026-11-10, run by the developer with the shop's own token through the shipping calculator, which creates no order): see Evidence.
- Round 3 (2026-11-10): the owners are emailed when an admin-created order is paid (`admin_bulk_order_paid`: by card, or recorded offline with the method, the reference and who recorded it, so a second owner can check the first). The buyer gets one reminder after `BULK_PAYMENT_REMINDER_DAYS` (3) days unpaid (`bulk_payment_reminder`, daily sweep `bulk-payment-reminders`, which needs a matching cron job) and one notice after the design is deleted (`bulk_design_deleted`). One offline reference can pay only one order.
- Still open: task 75 (owner's sandbox run), the Postgres-only race test `tests/test_bulk_orders_concurrency_pg.py` (written, skipped without `PAINT_TEST_DB_URL`), and running the migration against Postgres (checked as offline SQL only).

**Suggested slicing and done**

One pull request is fine. If you split, keep docs with the routes they describe, because the docs contract test fails for a route without a section: (1) tasks 1 to 12 and 33, (2) 13 to 16, 21, 22, 27 to 29 and B1 with their docs, (3) 17 to 19, 30, A1 and B2 to B8 with docs, (4) 20 and 23 to 26, (5) 31, 32, B14 and B15, (6) B9 to B13, last, because the sweep adds a scheduled job and needs a matching pull request in `paintacles/cron`. Done means: all 111 tasks complete, `uv run pytest`, `ruff check` and `ruff format --check` green, `openapi.json` regenerated, and the owner has run task 75 in the sandbox.

## Why this exists

- Souvenirs for gatherings (family reunions, church groups, office parties, school events) are bought by an **organizer**, in **bulk**, not by individual shoppers browsing. Market-wide Christmas statistics do not describe this buyer.
- For that buyer **customization matters most, and quantity**. The catalog matters little. The goal is to serve an organizer well once so they come back for the next gathering.
- The process is **manual and human-led**, not automated. There is still no photo upload and no product customiser (see `CLAUDE.md`).

The flow this plan supports:

1. An organizer reaches the owner (the channel does not matter) and the owner handles the conversation.
2. They agree on the customization. The owner creates the product in Printify (choosing the print provider by hand), and sends the organizer a mockup.
3. The owner creates a **bulk order for that buyer in the Paintacles admin panel**: product, quantity, address, a simulated shipping fee, and a price.
4. The create route returns a pay link, which the owner can send to the buyer directly. The buyer opens it signed in, sees the order in their profile, pays at checkout by default, and tracks delivery there. If they already paid outside the site, the owner records that and the amount is still tracked.
5. After payment and the production hold the order goes to Printify through the existing fulfillment path.
6. Seven days after the order is fulfilled or cancelled, the event product is retired: deleted here and at Printify, and the stored design file addresses are cleared. Customers are told their custom designs are not kept.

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
| D13 | The floor is catalog cost plus the shipping for that exact order (simulated live) plus Printify's tax, checked on the whole order. The admin may always go higher. | Replaces the flat 6% allowance. Printify's tax can only be estimated (Defaults 2). |
| D14 | Printify Choice (provider id 99) is refused for bulk orders by id. Bulk eligibility is the owner's job at product design, not an order-time checkbox. | All of the owner's normal products are Choice, so an event product must use another provider. |
| D15 | The create route returns the order's pay link so the owner can send it to the buyer directly. | The buyer must be signed in as the order's customer. |
| D16 | A refund on an offline payment is a manual refund: the system knows the payment was offline, tells the owner, and the owner confirms once the money is sent. | Replaces "refused in v1". |
| D17 | Event products are retired 7 days after the order is fulfilled or cancelled. Retirement also deletes the Printify copy and clears the stored design file addresses. The Terms, the privacy policy, the bulk page and the "ready for payment" email say custom designs are not kept. | The policy text is in the storefront plan. |
| D18 | Bulk orders get their own reward criteria and are excluded from the existing ones. | Rule type `bulk_orders_count`. |
| D19 | Different product types from the same print provider may share one bulk order. | The shipping discount follows the provider. A product discount is never assumed. |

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

### The owner's catalog (read through the Printify API, round 2)

- Print provider `99` is titled "Printify Choice". 38 of the shop's 40 products use it.
- The other two are the Christmas Fireplace Shirt on provider `29` (Monster Digital) and the Heart Gift Box Trinket Tray on provider `219` (Lumient). They are on different providers and different blueprints.
- So no normal product qualifies for bulk. An event product is a product made on purpose with a bulk-eligible provider.

### The shipping calculator, run against the owner's shop (round 2)

`POST /shops/{shop}/orders/shipping.json`, the endpoint `quote_shipping` calls. It creates no order. Destination: a US address. Amounts are USD cents, Standard method.

| Items | Standard shipping | Note |
| --- | --- | --- |
| Monster Digital shirt, 1 unit | 535 | |
| same, 19 units | 4855 | 535 plus 240 for each additional item |
| same, 20 units | 2020 | the dashboard showed $20.20 for 20 units |
| same, 10 of one variant plus 10 of another | 2020 | variants of one product count together |
| Choice product, 1 unit | 909 | |
| Choice product, 20 units | 13620 | no drop at 20: ordinary multi-item pricing |

What it shows: the discount appears at exactly 20 units, the quote the API gives already includes it, variants of one product pool, and Choice gets none. What it does not show: mixed products (the shop has no two non-Choice products on one provider), the product discount, or what a real order is charged.

### Still an assumption (verify, do not rely)

- **The order Printify creates through the API is charged the bulk discounts.** The calculator the API exposes already returns the discounted shipping (table above), which is strong evidence for shipping. The charge on a real order is only visible in its `total_shipping`, `total_price` and `total_tax`, and the product discount is not visible before an order exists. The article does not name the API, and a search-tool summary that said API orders are eligible reworded the article and cited third-party sites, so it is not evidence. Verification: task 75 (sandbox run) and task 20 (records what Printify actually charged).
- **The shipping discount follows the print provider, counted across blueprints (B30, run 2026-11-10).** The shop has one product on each non-Choice provider (29 and 219), so the calculator was called with catalog line items (`print_provider_id`, `blueprint_id`, `variant_id`) for provider 29 (Monster Digital), US destination, Standard, amounts in cents:

  | Lines | Standard shipping |
  |---|---|
  | 19 tees (one variant) | 4855 |
  | 20 tees (one variant) | 2020 |
  | 10 tees + 10 tees (two variants) | 2020 |
  | 10 tees + 9 hoodies (19 units, two blueprints) | 5246 |
  | 10 tees + 10 hoodies (20 units, two blueprints) | 2870 |
  | 20 hoodies | 3720 |
  | 19 mugs / 20 mugs | 6331 / 6640 |
  | 10 tees + 9 mugs / 10 tees + 10 mugs | 5896 / 6205 |

  The discount starts at 20 units, and two blueprints on one provider count together: tees plus hoodies at 20 units cost the average of the two discounted 20 unit prices (2870), and at 19 units cost the undiscounted price. Mugs got no discount at 20 units, with or without tees, so it depends on the product type, not only on the provider. Nothing in the code needs to change: the floor uses the live quote for the exact order, so a product without the discount has a higher floor and a higher shipping charge to the buyer, and `expectation.shipping_discount_expected` is only a hint. The owner should compare the quote with the calculator for a product type not listed here. The product discount follows the blueprint only on the owner's reading; it shows only on a real order (task 75).
- That Choice products can never be bulk-discounted. Two tests showed none (the dashboard clock at 100 units and the calculator at 20 units of a Choice product) and the article is silent. Choice is refused for bulk orders by provider id, so the plan never depends on it.
- Whether `total_price` and `total_tax` are the exact field names in Printify's order response. The code already reads `total_shipping`.

### Corrections to earlier guesses in the planning discussion

- "Printify does not discount by volume" was wrong. It does, under the rules above.
- Suggested caps (200 units), a minimum order value and a Dec 1 cutoff were invented and are withdrawn. The only limits in this plan are configurable (`BULK_MIN_UNITS`, `BULK_MAX_UNITS`).

## Defaults this plan chose (change one and the tasks change)

1. **Admin prices in USD minor units.** `price()` already converts to the buyer's currency with the stored FX rate.
2. **Floor** (checked on the whole order, in USD) = the lines' catalog cost (`cost_minor`) plus the provider's shipping for this exact order from the live quote (already discounted from 20 units) plus an estimate of Printify's tax on the cost (`BULK_COST_TAX_PERCENT`, a per-destination list, default `US:6,DEFAULT:6`, from the 5.0% to 5.7% seen in the US), rounded up, minus the shipping the buyer is charged. The items must also total strictly more than cost. The buyer's own tax is separate: `price()` computes it from `TAX_RATES` exactly as at checkout, and it is collected for the tax authority. Printify's tax is the one figure that cannot be simulated, because the calculator returns none and the real tax appears only on the order Printify creates. Unknown cost fails closed. Printify's product discount is not assumed, so any real discount is margin. The admin can always go higher.
3. **Bulk threshold 20 units**, matching Printify's shipping threshold and the existing bulk quote minimum. Ceiling 1,000 by default (`BULK_MAX_UNITS`, up to 10,000). Below 20 an admin-created order is `standard`: same builder, no bulk rules.
4. **Event products stay DRAFT.** DRAFT products cannot be bought from a cart or seen on the storefront, but the admin builder judges them without the status check. ARCHIVED is refused.
5. **Bulk eligibility is enforced by the owner at product design**, using the Catalog filter. The code refuses blocked provider ids (`BULK_BLOCKED_PRINT_PROVIDER_IDS`, default `99`, Printify Choice), requires one provider per bulk order and requires Standard shipping. Different product types from the same provider may share an order.
6. **Offline payment** is owner-only, needs a reason and `confirmed`, creates a CONFIRMED payment with provider `offline` plus a ledger row, and is audited. It is a deliberate second path to PAID next to the card confirmation path.
7. **Refunds on offline payments are manual refunds.** Approving the request records the decision and notifies the owner (`admin_manual_refund_due`) without calling Flutterwave. The owner sends the money by hand and confirms it with a method and reference, and only then is the payment marked refunded.
8. **The buyer must already have an account.** The admin finds them with `GET /admin/customers`.
9. **`bulk_meta` non-null means admin-created** (either kind). It is admin-only and never part of a customer schema.
10. **Kind is a string with a check constraint**, not a Postgres enum, and order events use the existing ADJUSTMENT kind (hidden from customers by the allowlist), so no enum migration is needed.
11. **A mandatory "bulk order ready" email** (money trail) tells the buyer to pay. The admin can suppress it (`notify_buyer=false`) when marking paid straight away.
12. **Free shipping never applies to bulk orders**, even if `FREE_SHIPPING_AT_USD_MINOR` is set later.
13. **The floor is not rechecked at payment time**, same as normal checkout.
14. **Bulk orders are excluded from the recommendation refresh by default**, and counted in analytics (the revenue is real).
15. **The existing override-total action is refused on admin-created orders** (`override_not_allowed`). To change the price of an admin-created order, cancel it and create a new one, so the floor always holds.
16. **The pay link** is `{FRONTEND_BASE_URL}/orders/{id}`, returned by the create route and shown in the admin detail while the order is unpaid. It is not a magic link: only the buyer's own login can open it.
17. **Bulk orders are created only from a live or recent shipping quote.** Saved rates carry no bulk discount and would overcharge the buyer, so a quote that fell back to them is refused with `shipping_quote_not_live` and the admin retries.
18. **Event products are retired** `BULK_RETIRE_AFTER_DAYS` (default 7) days after the order is fulfilled or cancelled, by a daily sweep. It deletes the Printify product, the catalog product and the stored design file addresses of the order's lines, and records `retired_at`. It waits while a refund is open.
19. **Bulk rewards** use their own rule type, `bulk_orders_count`. Bulk orders are excluded from the existing order-count and spend rules.

## Open questions (the plan proceeds on the defaults above unless the owner decides otherwise)

1. Closed: the rule is built to match the existing ones (`type` plus `min`, like `orders_count`), and the reward itself is an ordinary loyalty promotion the owner creates in the promotions admin, which already emails `reward_issued`. Units or spend can be added as rule types later if wanted.
2. Is the pay link path right? The storefront's order page is `src/routes/orders/[id]` (checked in the frontend repo: the account list links to it, it shows the pay step for an unpaid order, and a signed-out visitor is sent to sign in and back), so the plan uses `/orders/{id}`. The owner said the first guess was not the right URL. Re-checked in the frontend repo on 2026-11-10: `src/routes/orders/[id]/+page.svelte` shows `PaymentStep` while the status is `pending_payment`. Closed.
3. Confirm excluding bulk orders from recommendations (task 31).
4. The tax estimate is `US:6,DEFAULT:6` from US observations only. Other destinations need the first real orders to calibrate it. Task 20 records `tax_charged`.
5. Does the product discount follow the blueprint, as the owner believes, or the provider? B30 settled the shipping side (the provider, across blueprints, from 20 units, not for mugs). The product side shows only on a real order.
6. Closed by the owner: the delay is 7 days (`BULK_RETIRE_AFTER_DAYS`) and the buyer is emailed once the deletion has happened (`bulk_design_deleted`). The first email promises the deletion and the last one reports it. Neither mentions backups.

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
- `fulfillment/shipping.py` and `adapters/printify.py: quote_shipping`: one live request for every line, so the buyer's shipping is already the discounted price. Saved rates are the fallback and are undiscounted (tasks 15, 16 and B16).
- `payments/service.py: _execute_approved` creates the refund transaction, then `_send_refund` calls the provider. The manual refund branch stops after the transaction is `pending` and reuses `_settle_refund` when the owner confirms (tasks 19 and B2).
- `catalog/service.py: delete_draft` deletes only DRAFT products and does not touch Printify, `OrderItem.variant_id` becomes null, and `OrderPrintFile.urls` keeps the design file addresses for every line. Retirement has to handle all three for "we do not keep your designs" to be true (tasks B9 to B11, verification B19).
- The staff emails `admin_quote_waiting` and `admin_gift_paid` are the pattern for the owner's refund notice (tasks B4 to B7).

## Deferred (each needs its own plan)

- Linking an order to an existing bulk quote request and marking the quote completed.
- Sending an offline refund from inside the system (the owner sends it by hand and confirms it).
- Rechecking the floor when the buyer pays.
- Creating buyer accounts from the admin panel.
- A "reorder this event" action (the repeat-business idea).
- Moving the floor to Printify's actual discounted cost once the API test passes.

## Order of work and conditions

1. Run verification 54 first. If a Printify import does not create variant maps with print files, add a fix before task 13 that creates them.
2. Build tasks 1 to 33, A1 and B1 to B14, then docs 34 to 39 and B15. The storefront's Track B starts after the backend merges and the client is regenerated from `openapi.json`.
3. Read the matching skills in `.agents/skills/` before writing code, as `CLAUDE.md` requires.
4. Printify has no sandbox. A routed order is real unless cancelled while on hold. Check task 48 before the sandbox run (task 75).
5. Refresh the context graph with `trail build` after the big changes (the CLI was not available while planning).
6. B30 is done: it needed no second product, because the calculator accepts catalog line items.
7. Build the retirement sweep (B9 to B13) last. It adds a scheduled job, so `CLAUDE.md` requires the cron manifest and docs, the sync script and a pull request in `paintacles/cron` in the same change, and this repo's pull request must say the cron repo needs a matching one.

## Task List: 55 problems → 111 tasks

### Fix Tasks (55)

1. Add `kind`, `bulk_meta` and `bulk_regular_subtotal_minor` to `Order` in `domains/orders/models.py`
   Problem: orders cannot be tagged bulk or carry admin-only pricing data.
   Fix: add `kind String(16) default/server_default "standard"` with `CheckConstraint("kind IN ('standard','bulk')", name="kind_valid")`, `bulk_meta JSONB null` (non-null means admin-created, admin-only, never in a customer schema) and `bulk_regular_subtotal_minor Integer null`; add `ORDER_KIND_STANDARD` and `ORDER_KIND_BULK` constants.
   Touches: `domains/orders/models.py: Order`

2. Add migration `alembic/versions/b0e1d2c3a4f5_bulk_orders.py` with `down_revision` set to the current head
   Problem: the three columns need a schema change that keeps old orders valid. Confirm the head with `uv run alembic heads`, since `main` has moved.
   Fix: `op.add_column` three times (`kind` with `server_default="standard"`), `op.create_check_constraint(op.f("ck_orders_kind_valid"), ...)`, and a downgrade that drops the constraint then the columns.
   Touches: `alembic/versions/b0e1d2c3a4f5_bulk_orders.py`

3. Add `bulk_min_units()`, `bulk_max_units()`, `bulk_cost_tax_percent(country)`, `bulk_blocked_print_provider_ids()` and `bulk_retire_after_days()` after `shipping_markup_percent()` in `core/config.py`
   Problem: the threshold, the ceiling, the tax estimate, the blocked provider list and the retirement delay would otherwise be literals.
   Fix: `_env_int("BULK_MIN_UNITS", 20, 2, 1000)`; `_env_int("BULK_MAX_UNITS", 1000, 20, 10000)` returning `max(value, bulk_min_units())`; `BULK_COST_TAX_PERCENT` as a list such as `US:6,DEFAULT:6`, parsed into a country to percent map (each a `Decimal` from 0 to 30, `DEFAULT` required, a bad entry fails at boot, following the existing helpers in the file) with `bulk_cost_tax_percent(country)` falling back to `DEFAULT`; `BULK_BLOCKED_PRINT_PROVIDER_IDS` as a comma list of strings, default `99`; `_env_int("BULK_RETIRE_AFTER_DAYS", 7, 1, 90)`.
   Touches: `core/config.py`

4. Add `BULK_MIN_UNITS`, `BULK_MAX_UNITS`, `BULK_COST_TAX_PERCENT`, `BULK_BLOCKED_PRINT_PROVIDER_IDS` and `BULK_RETIRE_AFTER_DAYS` with one-line comments to `.env.example`
   Problem: `tests/test_env_example.py` requires every setting to be listed.
   Fix: append the keys with their defaults (`20`, `1000`, `US:6,DEFAULT:6`, `99`, `7`) near `SHIPPING_MARKUP_PERCENT`. Say in the comments that the tax percentages estimate Printify's tax on cost and should be corrected from the recorded charges, and that `99` is Printify Choice.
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

11. Add `PriceBelowFloorError`, `CostUnknownError`, `MixedPrintProvidersError`, `PrintProviderUnknownError`, `PrintProviderBlockedError`, `BulkRequiresPrintifyError`, `BulkQuantityError`, `ProductArchivedError` and `ShippingNotLiveError` to `domains/orders/errors.py`
    Problem: bulk rules have no typed failures for the router to map.
    Fix: add each class with the fields the response `meta` needs (`floor_minor`, `items_minor`, `print_provider_id`, `min`, `max`, `source`).
    Touches: `domains/orders/errors.py`

12. Create `domains/orders/bulk_schemas.py` with `BulkLineIn`, `BulkOrderQuoteRequest`, `BulkCreateRequest`, `BulkOrderQuoteLine`, `BulkFloor`, `BulkOrderQuoteResponse`, `BulkExpectation` and `BulkCreated`
    Problem: no contract exists for the admin bulk routes.
    Fix: `extra="forbid"`; `BulkLineIn(variant_id, quantity ge=1 le=10000, unit_price_usd_minor ge=1)`; the quote lets the price be omitted (the line is then priced at its regular price); create requires it; `lines` min 1 max 50; exactly one of `address_id` or `shipping_address`; `customer_id` and `notify_buyer` (default true); there is no provider attestation field; `BulkFloor` carries `cost_usd_minor`, `provider_shipping_usd_minor`, `tax_allowance_usd_minor`, `total_usd_minor`, `shipping_charged_usd_minor`, `min_items_usd_minor` and `headroom_usd_minor`; `BulkCreated` carries `id`, `order_number`, `status`, `kind`, `customer_id`, `currency`, `total_minor` and `pay_url`; responses never include supplier names.
    Touches: `domains/orders/bulk_schemas.py`

13. Add `compute_floor(lines, provider_shipping_usd, shipping_charged_usd, country)` in `domains/orders/bulk.py`
    Problem: there is no server-side minimum, and it must cover shipping and Printify's tax, not only cost.
    Fix: read `rules.cost_minor(variant)` per line and raise `CostUnknownError` when `None`; `cost_total = sum(cost x quantity)`; `tax = ceil(cost_total x bulk_cost_tax_percent(country) / 100)` with `Decimal` and `ROUND_CEILING` (the pattern of `customer_shipping_usd`); `total = cost_total + provider_shipping_usd + tax`; `min_items = max(total - shipping_charged_usd, cost_total + 1)`; return a `BulkFloor` with `headroom = items_total + shipping_charged_usd - total`. The comparison is on the whole order, so one cheap line can be offset by a dearer one.
    Touches: `domains/orders/bulk.py: compute_floor`

14. Add `assess_bulk(lines, maps, country, provider)` in `domains/orders/bulk.py`
    Problem: nothing enforces one provider, a non-Choice provider or Standard shipping.
    Fix: below `bulk_min_units()` return kind `standard` with no bulk checks; at or above it require total units `<= bulk_max_units()`, `provider == "printify"`, exactly one distinct non-null `provider_refs["print_provider_id"]` across `fulfillment_repo.list_maps` (compared as strings), and that id not in `bulk_blocked_print_provider_ids()` (`PrintProviderBlockedError`; `99` is Printify Choice). Return the admin-only expectation (shipping discount expected only for US, CA, DE; product discount "unknown"). Different product types from the same provider are allowed. There is no per-order attestation: eligibility is the owner's check at product design.
    Touches: `domains/orders/bulk.py: assess_bulk`

15. Add `quote_bulk(db, request)` in `domains/orders/bulk.py`
    Problem: the admin cannot see shipping, floor and regular price before creating an order.
    Fix: load variants with `catalog_repo.get_variants_with_status`, reject ARCHIVED, judge with `rules.unavailable_reason(variant, None, rate, currency=...)` so DRAFT passes, get the rate from `orders_service.rate_for` and the shipping from `orders_service.shipping_for` (it asks Printify live for exactly these lines and this address, so from 20 units it is already the discounted price) plus `customer_shipping_usd`, build totals with `price(..., allow_free_shipping=False)`, price any line without a given price at its regular price, call `compute_floor`, and return per-line cost, regular and set price, the `BulkFloor`, `shipping_source` (`live`, `recent` or `saved_rates`) and the `assess_bulk` result. Write nothing.
    Touches: `domains/orders/bulk.py: quote_bulk`

16. Add `create_bulk_order(db, admin_actor, request, idempotency_key)` in `domains/orders/bulk.py`
    Problem: an admin cannot create a payable order owned by the buyer.
    Fix: return the existing order on `repository.get_order_by_key`; for kind `bulk`, refuse with `ShippingNotLiveError` when the shipping source is `saved_rates` (saved rates carry no bulk discount and would overcharge the buyer, so the admin retries); compute the floor with `compute_floor` and reject `items_total < min_items` with `PriceBelowFloorError(floor_minor=min_items, items_minor=items_total)` before anything is written; build `Order(PENDING_PAYMENT, kind, bulk_meta, bulk_regular_subtotal_minor)` and lines as `checkout()` does (`generate_order_number`, `to_usd_minor`, `cost_minor` per line); record CREATED and a hidden ADJUSTMENT `bulk_order_created`; call `fulfillment_repo.freeze_print_files`; enqueue the buyer email unless `notify_buyer` is false; no cart, no promotion, no verified-email gate. The floor applies to both kinds; below the threshold only the bulk rules (one provider, blocked provider, Standard shipping, live shipping) are skipped. `bulk_meta` holds: creator, `product_ids` and variant ids (the variant link disappears when the product is retired), cost, regular and set unit prices per SKU, the floor breakdown, the tax estimate percent, print provider id, expected shipping discount, shipping source and threshold.
    Touches: `domains/orders/bulk.py: create_bulk_order`

17. Add `OFFLINE_PROVIDER = "offline"` and `record_offline_payment(db, admin, order_id, method, reference, reason, confirmed)` in `domains/payments/service.py`, and rewrite the module docstring claim that `mark_paid` is reachable only from `_confirm`
    Problem: an admin cannot record money received outside Flutterwave, and fulfillment requires a CONFIRMED payment.
    Fix: lock the order with `_lock_order`; require `PENDING_PAYMENT` and `order.bulk_meta is not None`; allow no payment or a FAILED one; create `Payment(provider="offline", amount_minor=order.total_minor, status=CONFIRMED)` plus a succeeded charge `PaymentTransaction(reference=f"offline-{payment.id}", provider_ref=reference, fee_minor=0)`; call `orders_service.mark_paid` and `_post_confirm`; write `audit.record(..., "order_paid_offline", ...)`. The amount is never a client input. Also store `{method, reference, recorded_by}` under `bulk_meta["offline_payment"]` by assigning a new dict, so the admin order detail can show it.
    Touches: `domains/payments/service.py`

18. Add `OfflinePaymentNotAllowedError` and `ManualRefundNotPendingError` to `domains/payments/errors.py`
    Problem: the offline path and its manual refund confirmation have no error types.
    Fix: add both classes with fields for the 409 mapping, and reuse the existing not-found error for an unknown refund transaction.
    Touches: `domains/payments/errors.py`

19. Branch `_execute_approved()` in `domains/payments/service.py` for offline payments
    Problem: approving a refund on an offline payment would call Flutterwave with a reference it does not know.
    Fix: after the refund transaction and the approval are written (so the cap, the audit row and the customer's decision email behave as for a card), when `payment.provider == OFFLINE_PROVIDER` set the transaction `status="pending"` with `raw={"manual": True, "refund_request": ...}`, enqueue `admin_manual_refund_due` (B7), commit and return without calling `_send_refund`. The order and the payment stay as they were until the owner confirms (B2). Existing statuses are reused: `RefundRequestStatus` is a Postgres enum and no new value is needed.
    Touches: `domains/payments/service.py: _execute_approved`

20. Extend `_reconcile_shipping()` in `domains/fulfillment/service.py`
    Problem: nothing shows whether the Printify API applied a bulk discount or what tax it charged.
    Fix: store `total_price` and `total_tax` from `provider_raw` in `fulfillment.raw["cost"]`; when `order.bulk_meta` is set, write `observed: {shipping_quoted, shipping_charged, shipping_discount_applied, product_cost_catalog, product_cost_charged, product_discount_applied, tax_charged}` into it by assigning a new dict (`product_cost_charged = total_price - total_shipping - total_tax`, compared with the catalog cost of the lines). Confirm the field names against a real response.
    Touches: `domains/fulfillment/service.py: _reconcile_shipping`

21. Add `kind` and `bulk` to `OrderResponse` and `customer_view()` in `domains/orders/schemas.py`
    Problem: buyers cannot see the bulk tag or their saving.
    Fix: add `kind: str = "standard"` and `bulk: BulkSavings | None` (`regular_subtotal_minor`, `you_save_minor`), set in `customer_view` only when `kind == "bulk"` and regular exceeds `price_breakdown["subtotal_minor"]`; never declare `bulk_meta`.
    Touches: `domains/orders/schemas.py`

22. Add `kind` to `AdminOrderSummary` and `kind` plus `bulk: AdminBulkInfo | None` to `AdminOrderDetail`, and map them in `list_orders()` and `get_order()`
    Problem: the admin cannot see tag, cost, floor, expectation, observed discount, the offline payment, the pay link or the retirement date.
    Fix: add `AdminBulkInfo` with the fields listed in the contract (`pay_url` only while the order is `PENDING_PAYMENT`, `retire_on` null until the order is fulfilled or cancelled, `retired_at`) and fill them from `bulk_meta`. A pending manual refund shows on the order's payment as a refund transaction with `manual` true.
    Touches: `domains/admin/console_schemas.py`, `domains/admin/console_service.py`

23. Add `"bulk_order_ready": TemplateMeta(CUSTOMER, ORDER_MONEY, True, {**_NAME, "link": ""})` in `domains/notify/registry.py: TEMPLATE_META`
    Problem: the buyer is never told an order is waiting for payment.
    Fix: register a mandatory money-trail email.
    Touches: `domains/notify/registry.py`

24. Add the `bulk_order_ready` template under `domains/notify/templates/emails/` following the `order_confirmation` file pattern
    Problem: the registered email has no content.
    Fix: write the copy (order number, total, pay link from `order_pay_url`, and one plain sentence that custom designs are not kept: they are deleted `retire_days` days after delivery or cancellation); never "print on demand" or the supplier's name.
    Touches: `domains/notify/templates/emails/`

25. Add a `bulk_order_ready` entry to `SAMPLE_CONTEXTS` in `domains/notify/samples.py`
    Problem: the template test suite renders every template from a sample.
    Fix: add `order_number`, `name`, `total`, `link`, `retire_days`.
    Touches: `domains/notify/samples.py`

26. Add `enqueue_bulk_order_ready(db, *, order_id, order_number, total_minor, currency, to_email, to_name, link)` in `workers/dispatch.py`
    Problem: there is no outbox call for the email.
    Fix: mirror `enqueue_order_confirmation` with dedupe key `order:{order_id}:bulk-ready`, and add `retire_days=bulk_retire_after_days()` to the context.
    Touches: `workers/dispatch.py`

27. Add `POST /admin/orders/bulk/quote` in `domains/admin/console_router.py`
    Problem: no read-only simulation route.
    Fix: `current_admin` and `@limit("default")` on a route that calls `bulk.quote_bulk`, and map the bulk errors to 422 with the codes `cost_unknown`, `mixed_print_providers`, `print_provider_unknown`, `print_provider_blocked`, `bulk_requires_printify`, `bulk_quantity` and `product_archived`. `price_below_floor` and `shipping_quote_not_live` are raised only by create; the quote reports the headroom and the shipping source instead.
    Touches: `domains/admin/console_router.py`

28. Add `POST /admin/orders/bulk` in `domains/admin/console_router.py`
    Problem: no route creates the order.
    Fix: require `Idempotency-Key` (`idempotency_key_required` like checkout), call `bulk.create_bulk_order` with `actor=f"admin:{admin.id}"`, write `audit.record(db, admin, "bulk_order_created", "order", order.id)`, return 201 with the compact `{id, order_number, status, kind, customer_id, currency, total_minor, pay_url}` (not the admin order detail, which discloses the recipient's phone and logs the read), 404 `customer_not_found` for a missing or deleted buyer, and map `price_below_floor` and `shipping_quote_not_live` as well as the codes the quote maps. Declare both bulk routes before `/orders/{order_id}`.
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

32. Exclude bulk orders from the existing order-count and spend rules in `domains/promotions/qualification.py`
    Problem: a 100-unit order would count as one order and its whole value toward `orders_count`, `orders_in_window` and `lifetime_spend`, which are meant for retail behaviour.
    Fix: carry `Order.kind` through `_settled` and exclude `kind == "bulk"` from those three rules. `PurchasedProduct` and `PurchasedCollection` cannot match a retired product, so they need no change. Read `build` first to see how `_settled` is shared.
    Touches: `domains/promotions/qualification.py`

33. Add a `provider_refs` parameter to `map_variant()` in `tests/support.py`
    Problem: tests for the one-provider rule need to set `print_provider_id`.
    Fix: pass `provider_refs` through to `PUT /fulfillment/variant-map` (confirm the route accepts it).
    Touches: `tests/support.py`

34. Add sections for the two bulk routes, the `kind` filter, `pay_url` and the new error codes to `docs/api/admin.md`
    Problem: `tests/test_docs_contract.py` fails on undocumented routes.
    Fix: add `### POST /admin/orders/bulk/quote` and `### POST /admin/orders/bulk`, each with **Access:**, **Request**, **Response**, **Status Codes**, **Error Codes**, plus a changelog line. Document the `floor` object, `shipping_source` and `pay_url`.
    Touches: `docs/api/admin.md`

35. Add `kind` and `bulk` to the order response docs in `docs/api/orders.md`
    Problem: the frontend contract lacks the new fields.
    Fix: document both and state that cost, floor and supplier are never returned. Add a Behavior Note that an event product and the stored design file addresses of its order are deleted `BULK_RETIRE_AFTER_DAYS` days after the order is fulfilled or cancelled. Add a changelog line.
    Touches: `docs/api/orders.md`

36. Add the offline payment route, the manual refund confirmation route, their owner-only rules and the refund behavior to `docs/api/payments.md`
    Problem: the second path to paid and the way offline money is returned must be documented.
    Fix: add the two route sections, the codes `offline_payment_not_allowed` and `manual_refund_not_pending`, and a Behavior Note that approving a refund on an offline payment calls no provider, leaves the refund transaction `pending` and emails the staff, and that the order reads as refunded only after the owner confirms. Add a changelog line.
    Touches: `docs/api/payments.md`

37. Add `bulk_order_ready` and `admin_manual_refund_due` to the email table in `docs/api/notify.md`
    Problem: that file lists every email we send.
    Fix: add a row for each (`bulk_order_ready`: `order_money`, mandatory, "A bulk order is ready for payment"; `admin_manual_refund_due`: staff, mandatory, "A refund on an offline payment is waiting to be sent").
    Touches: `docs/api/notify.md`

38. Add the five `BULK_*` settings to Deployment notes in `docs/api/README.md`
    Problem: deployers need to know the meaning and ranges.
    Fix: add a short Bulk orders paragraph covering the threshold, the ceiling, the tax estimate list, the blocked provider ids and the retirement delay.
    Touches: `docs/api/README.md`

39. Regenerate `openapi.json` with `python scripts/export_openapi.py`
    Problem: the committed file goes stale and `tests/test_openapi_export.py` fails.
    Fix: run the script and commit the result.
    Touches: `openapi.json`

A1. Reject `override_total` on admin-created orders in `domains/admin/service.py`
    Problem: `override_total` sets `order.total_minor` to any non-negative value on an unpaid order, so an admin could lower a bulk order below its floor and defeat D8 and D9.
    Fix: after loading the order, raise `OverrideNotAllowedError(order_id, "admin_created")` when `order.bulk_meta is not None`, and add that reason to the `override_not_allowed` entry in `docs/api/admin.md`. To change an admin-created order's price, cancel it and create a new one.
    Touches: `domains/admin/service.py: override_total`, `docs/api/admin.md`

B1. Add `ORDER_PAGE_PATH = "/orders"` and `order_pay_url(order_id)` in `domains/orders/bulk.py`
    Problem: the owner must be able to send the buyer a direct link, and the path must live in one place.
    Fix: return `f"{frontend_base_url().rstrip('/')}{ORDER_PAGE_PATH}/{order_id}"` and use it in the create response, the admin order detail (while the order is `PENDING_PAYMENT`) and the `bulk_order_ready` email. The storefront page `src/routes/orders/[id]` shows the pay step for an unpaid order and sends a signed-out visitor to sign in and back. Only the order's own customer can open it. Confirm the path with the owner (open question 2).
    Touches: `domains/orders/bulk.py`, `domains/admin/console_schemas.py`

B2. Add `confirm_manual_refund(db, admin, transaction_id, method, reference, reason, confirmed)` in `domains/payments/service.py`
    Problem: after a manual refund is approved there is no way to record that the owner sent the money.
    Fix: lock the payment; require a refund transaction with `status="pending"`, `raw.manual` true and `payment.provider == OFFLINE_PROVIDER`, else `ManualRefundNotPendingError`; set `provider_ref` to `reference`; store `{method, reference, recorded_by}` in `raw` by assigning a new dict; call `_settle_refund` so the payment status, credit note and ledger behave as for a card refund; write `audit.record(..., "refund_sent_offline", ...)`. Read `_settle_refund` first.
    Touches: `domains/payments/service.py`

B3. Add `POST /payments/admin/refunds/{transaction_id}/manual-sent` in `domains/payments/admin_router.py`
    Problem: no route confirms a manual refund.
    Fix: `require_owner`, a body extending `ReasonedRequest` plus `method: Literal["bank_transfer","cash","other"]` and `reference: str` (3 to 120 characters), call `service.confirm_manual_refund`, map `UnconfirmedError`, `ManualRefundNotPendingError` and the not-found error, and return the `AdminPayment` shape.
    Touches: `domains/payments/admin_router.py`, `domains/payments/schemas.py`

B4. Add `"admin_manual_refund_due": TemplateMeta(STAFF, ADMIN, True, {**_NAME})` plus its context keys in `domains/notify/registry.py: TEMPLATE_META`
    Problem: the owner is not told that an offline refund is waiting to be sent.
    Fix: register a mandatory staff email beside `admin_quote_waiting`, with keys `order_number`, `amount`, `original_method`, `original_reference` and `link`.
    Touches: `domains/notify/registry.py`

B5. Add the `admin_manual_refund_due` template under `domains/notify/templates/emails/` following the `admin_quote_waiting` file
    Problem: the registered email has no content.
    Fix: write the copy: which order, how much, how it was originally paid and the reference, and a link to the order in the console. Staff-facing, so it may name the print provider but never needs to.
    Touches: `domains/notify/templates/emails/`

B6. Add an `admin_manual_refund_due` entry to `SAMPLE_CONTEXTS` in `domains/notify/samples.py`
    Problem: the template test suite renders every template from a sample.
    Fix: add the keys from B4.
    Touches: `domains/notify/samples.py`

B7. Add `enqueue_admin_manual_refund_due(db, *, transaction_id, order_number, amount_minor, currency, original_method, original_reference, link)` in `workers/dispatch.py`
    Problem: there is no outbox call for the staff email.
    Fix: mirror the staff email enqueue used for `admin_quote_waiting` (same recipients) with dedupe key `refund:{transaction_id}:manual-due`.
    Touches: `workers/dispatch.py`

B8. Tell the customer, in the existing refund decision email, that an offline refund is sent by the owner
    Problem: the decision email would read as if the money returns to a card.
    Fix: read `_notify_refund_decision` and its template, add a `manual` context flag set when the payment is offline, and word that case plainly (we will send the refund to you directly and let you know when it is on its way) without naming the supplier. Add the flag to the registry defaults and the sample.
    Touches: `domains/payments/service.py: _notify_refund_decision`, `domains/notify/`

B9. Add `delete_product(product_id)` to the Printify adapter in `domains/fulfillment/adapters/printify.py`
    Problem: `delete_draft` leaves the product, and therefore the customer's design, in Printify.
    Fix: `DELETE /shops/{shop}/products/{product_id}.json`; treat 404 as already deleted; raise the adapter's existing transient error on 5xx, 429 and timeouts so the sweep retries; never log the product's contents.
    Touches: `domains/fulfillment/adapters/printify.py`

B10. Add `clear_print_file_urls(db, order_id)` in `domains/fulfillment/repository.py` and amend the `OrderPrintFile` docstring
    Problem: each order line keeps the design file addresses in `order_print_files.urls` forever, which contradicts "we do not keep your designs".
    Fix: set `urls` to `[]` for the order's lines (keep the provider variant id and refs, which hold no design), and change the docstring's "never updated" to say the one exception is retirement.
    Touches: `domains/fulfillment/repository.py`, `domains/fulfillment/models.py`

B11. Create `domains/orders/bulk_retention.py` with `retire_event_products(db, now)`
    Problem: event products pile up in the catalog and keep a customer's design after the order is done.
    Fix: select orders with `bulk_meta` set, `retired_at` unset, status FULFILLED or CANCELLED for at least `bulk_retire_after_days()` days (use the first FULFILLED event as `_settled` does, and the cancellation timestamp found in verification B23), with no open refund request and no pending refund transaction. For each product id in `bulk_meta`: skip it if it is not DRAFT or if another open order or a cart still references it; call the adapter's `delete_product`; then `catalog service.delete_draft`; then `clear_print_file_urls`. Write `bulk_meta["retired_at"]` by assigning a new dict, a hidden ADJUSTMENT event and `audit.record(..., "bulk_product_retired", ...)`. Every step is safe to repeat: a failure leaves the product in place and the next run retries.
    Touches: `domains/orders/bulk_retention.py`

B12. Register the sweep in `workers/scheduler.py` and its internal route, following the other sweeps
    Problem: nothing runs `retire_event_products`.
    Fix: schedule it daily (one run a day is enough for a 7 day delay) and expose it the same way the other sweeps are exposed to the cron repo, so serverless mode works. Read how `payments.reconcile` or the availability sweep is wired and copy that shape.
    Touches: `workers/scheduler.py`, `workers/`, the internal router

B13. Update `docs/cron/jobs.json` and `docs/cron/jobs.md`, run `python scripts/sync_cron_docs.py <path to a cron checkout>` and open a pull request in `paintacles/cron`
    Problem: `CLAUDE.md` requires scheduled work to reach the cron repo in the same change.
    Fix: add the job with its route, schedule, what it does, returns and needs; run the sync script; open the cron pull request with the copy; say in this repo's pull request that the cron repo needs a matching pull request.
    Touches: `docs/cron/jobs.json`, `docs/cron/jobs.md`

B14. Add a `BulkOrdersCount` rule to `domains/promotions/qualification.py`
    Problem: bulk buyers have no reward criteria of their own once bulk orders are excluded from the existing ones (task 32).
    Fix: `type: "bulk_orders_count"`, `min` 1 to 100, counting the customer's settled bulk orders (FULFILLED, past `settle_days`, never refunded); add it to `AnyRule` and to `LOYALTY_TYPES`. What the reward is stays a promotions setting (open question 1).
    Touches: `domains/promotions/qualification.py`

B15. Document `bulk_orders_count` in `docs/api/promotions.md`
    Problem: the qualification rule types are part of the admin contract.
    Fix: add the rule to the list of types with its fields, and a changelog line.
    Touches: `docs/api/promotions.md`

### Verification Tasks (27)

40. Verify the migration matches the model
    Check: column types, defaults and constraint name `ck_orders_kind_valid` are identical in `orders/models.py` and the migration; downgrade reverses upgrade.
    Method: read both files.

41. Verify `bulk_meta`, cost and floor never reach a customer
    Check: no customer schema declares `bulk_meta`; `customer_view` strips internals; the account data export (`domains/account/service.py`) and MCP order tools (`domains/mcp/tools/orders.py`, `post_purchase.py`) do not serialize raw `Order` columns that include it.
    Method: trace each serializer.

42. Verify the floor cannot be bypassed
    Check: the floor derives only from `rules.cost_minor(variant)`, the live shipping quote and the configured tax list; no request field carries a floor, a shipping figure or a tax; the price check runs before the `Order` is built; unknown cost fails closed; the comparison is on the whole order and items must also exceed cost.
    Method: trace `create_bulk_order` and `compute_floor`.

43. Verify all money math is integer or `Decimal`
    Check: no `float` in `bulk.py`; ceiling rounding in the floor; line totals are `quantity * unit`.
    Method: read `bulk.py`.

44. Verify offline payment is the only other way to PAID
    Check: callers of `orders_service.mark_paid` are exactly `_confirm` and `record_offline_payment`; the route is `require_owner` and requires `confirmed`.
    Method: grep and read.

45. Verify refund and cancel paths with an offline payment
    Check: `approve_refund_request`, direct refund and `orders_service.cancel` never reach a provider call when `payment.provider == "offline"`; `request_refund_for_cancellation` only opens a request; the pending manual refund transaction is created once; only `confirm_manual_refund` settles it.
    Method: trace each to `_execute_approved`, `_send_refund` and `_settle_refund`.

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

50. Verify the reconcile sweeps skip offline payments and manual refunds
    Check: `payments.service.reconcile` selects only PENDING or REQUIRES_ACTION payments, and no sweep polls a `pending` refund transaction whose payment is offline or whose `raw.manual` is true, so no provider fetch uses an offline reference.
    Method: read `reconcile` and every sweep that reads refund transactions.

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
    Check: read `promotions/qualification.py`, `catalog/recommendation_repository.py` and `analytics/repository.py` and confirm the defaults: excluded from recommendations, counted in analytics, excluded from `orders_count`, `orders_in_window` and `lifetime_spend`, counted by `bulk_orders_count`.
    Method: read the three files.

57. Verify every renamed helper has no stale call site
    Check: `_shipping_for`, `_rate_for` and `_generate_order_number` no longer appear anywhere in the repo.
    Method: grep for the old names.

A2. Verify nothing else changes an admin-created order's total or lines after creation
    Check: the only writers of `Order.total_minor` and `OrderItem.unit_minor` are `checkout`, `create_bulk_order` and `override_total` (now refused for admin-created orders), and no promotion or refund path rewrites them.
    Method: grep for assignments to both fields across `domains/`.

B16. Verify the quote reaches Printify as one request with every quantity
    Check: `build_quote_line_items` sends every line with its quantity, `_cache_key` includes quantity, `shipping_for` exposes the source, and the `saved_rates` fallback is the only undiscounted path.
    Method: read `fulfillment/shipping.py`, the adapter and `orders/service.py: shipping_for`.

B17. Verify every refund notice reads correctly for a manual refund
    Check: the customer's decision email, the staff email and the admin console wording never promise a card refund for an offline payment, and avoid "print on demand" and the supplier's name in customer text.
    Method: read B5, B8 and the rendered samples.

B18. Verify retirement is safe
    Check: nothing runs before `BULK_RETIRE_AFTER_DAYS`; only DRAFT products are deleted; a product still referenced by another open order or a cart is skipped; an open refund request or pending refund transaction blocks it; a Printify 404 counts as done and a Printify 5xx leaves the product for the next run; a second run changes nothing.
    Method: read `retire_event_products` against each condition.

B19. Verify nothing keeps a design after retirement
    Check: list every place a design file or its address can live (`ProviderVariantMap.print_files`, `OrderPrintFile.urls`, product images and mockups in storage, the Printify product, `Fulfillment.raw`, outbox payloads, order events, logs) and confirm each is deleted, cleared or never holds one. Report what remains (database backups) so the policy wording matches.
    Method: grep for `print_files`, `urls`, `image` and `raw` writes across `domains/` and `workers/`.

B20. Verify the blocked provider check against the owner's catalog
    Check: provider ids `99`, `29` and `219` read from the import are the same type the check compares (string or integer), and an imported product's variant maps carry `print_provider_id`.
    Method: read `admin.service.printify_import` and `fulfillment_repo.list_maps`, then compare with the API read from the owner's shop.

B21. Verify who receives `admin_manual_refund_due`
    Check: the recipients match `admin_quote_waiting` and include the owner.
    Method: read the enqueue for `admin_quote_waiting` and its recipient resolution.

B22. Verify the floor arithmetic
    Check: all amounts are integers or `Decimal`; the tax estimate rounds up; shipping charged comes from `customer_shipping_usd`; the comparison is done in USD on the whole order; `min_items` is the larger of `total - shipping_charged` and `cost_total + 1`.
    Method: read `compute_floor` and its tests.

B23. Verify which event marks a cancelled order for the 7 day rule
    Check: the `OrderEventKind` or column that records cancellation, and that the first FULFILLED event is used for fulfilled orders, as `_settled` does.
    Method: read `orders/models.py`, `orders/service.py: cancel` and `promotions/qualification.py: _settled`.

### Validation Tasks (29)

58. Run the migration both ways
    Command: `uv run alembic upgrade head`, `uv run alembic downgrade -1`, `uv run alembic upgrade head`, `uv run alembic heads`
    Expected: clean runs and a single head.
    Validates: 1, 2, 40.

59. Assert the kind constraint
    Input: insert an `Order` with `kind="weird"`.
    Expected: `IntegrityError` on `ck_orders_kind_valid`.
    Validates: 1, 2.

60. Assert floor behavior in `tests/test_bulk_orders.py`
    Input: items one minor unit under `min_items`, exactly `min_items`, items at catalog cost with shipping that would otherwise cover them, a destination with no tax entry (uses `DEFAULT`), and a variant with no `cost_minor`.
    Expected: 422 `price_below_floor` with `meta.floor_minor` and `meta.items_minor`; 201; 422 `price_below_floor`; the `DEFAULT` percentage used; 422 `cost_unknown`.
    Validates: 13, 16, 42.

61. Assert the threshold boundaries
    Input: 19, 20 and `BULK_MAX_UNITS + 1` units.
    Expected: kind `standard`, kind `bulk`, 422 `bulk_quantity`.
    Validates: 3, 5, 14.

62. Assert enforcement
    Input: two variants with different `print_provider_id`, a missing id, provider id `99`, a non-Printify provider, and two different products on one provider.
    Expected: 422 `mixed_print_providers`, `print_provider_unknown`, `print_provider_blocked`, `bulk_requires_printify`; the last case succeeds.
    Validates: 11, 14.

63. Assert the shipping simulation
    Input: 20 units to US, to DE and to NG, with the adapter faked.
    Expected: `shipping_minor` equals provider shipping plus markup, `shipping_source` is reported, and the shipping discount is expected true, true, false.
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

69. Assert the manual refund path
    Input: the owner records an offline payment, the buyer cancels in the hold window, an admin approves the refund request, then the owner confirms with a reference; also a non-owner confirming, and a second confirmation.
    Expected: after approval the request is APPROVED, one refund transaction is `pending` with `raw.manual`, one `admin_manual_refund_due` outbox row exists, the fake records zero refund calls, and the order and payment are unchanged; after confirmation the payment is REFUNDED and the credit note is written; 403 `owner_required`; 409 `manual_refund_not_pending`.
    Validates: 18, 19, 45, B2 to B8.

70. Assert idempotent create
    Input: the same `Idempotency-Key` twice.
    Expected: the same order id, one CREATED event, one `bulk_order_ready` outbox row.
    Validates: 16, 26, 46.

71. Assert no leaks in exports
    Input: buyer order list, order detail, account data export, MCP order tools.
    Expected: none contains `bulk_meta`, `floor`, `cost_minor` or "printify".
    Validates: 21, 41.

72. Render the new emails
    Command: `uv run pytest tests/test_notify_templates.py`
    Expected: `bulk_order_ready` and `admin_manual_refund_due` render and contain no forbidden phrases, and `bulk_order_ready` states the retirement delay.
    Validates: 23, 24, 25, 52, B4 to B6.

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
    Expected: `bulk_meta.observed.shipping_discount_applied` shows whether the API applied the shipping discount, and `product_discount_applied` and `tax_charged` show the rest. Correct `BULK_COST_TAX_PERCENT` from `tax_charged`. Printify has no sandbox, so check task 48 first and cancel the Printify order while it is on hold if it should not be produced.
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

B24. Assert the pay link
    Input: create a bulk order, then read the admin detail while it is unpaid and after it is paid.
    Expected: the create response and the unpaid detail carry `pay_url` equal to `{FRONTEND_BASE_URL}/orders/{id}`; the paid detail omits it.
    Validates: B1, 16, 22, 28.

B25. Assert the live-shipping guard
    Input: a bulk create where the shipping source is `saved_rates`, then `live`, then `recent`; and a standard (below 20) create on `saved_rates`.
    Expected: 422 `shipping_quote_not_live` with `meta.source`, 201, 201, 201.
    Validates: 11, 16, B16.

B26. Assert the retirement sweep
    Input: an order fulfilled 6 days ago, then 7 days ago; a cancelled order at 7 days; a product used by another open order; an order with an open refund request; a Printify 404; a Printify 500; a second run.
    Expected: nothing at 6 days; at 7 days the Printify delete is called once, the catalog product is deleted, the order's `urls` are `[]` and `retired_at` is set; cancelled behaves the same; the shared product and the open refund are skipped; 404 counts as done; 500 leaves the product and the next run finishes it; the second run is a no-op.
    Validates: B9, B10, B11, B18.

B27. Assert nothing of the design remains and the order still reads
    Input: after retirement, read the buyer's order, the admin detail, the receipt and the invoice, and the account data export.
    Expected: all render with the item title, sku, quantity and price; none contains a design file address; `variant_id` is null on the lines.
    Validates: B10, B11, B19.

B28. Assert rewards
    Input: one fulfilled standard order and one fulfilled bulk order for a customer, then evaluate `orders_count`, `lifetime_spend` and `bulk_orders_count` rules.
    Expected: the first two count only the standard order; `bulk_orders_count` counts the bulk one.
    Validates: 32, B14.

B29. Assert the Printify delete adapter
    Input: a mocked client returning 204, 404, 429, 500 and a timeout.
    Expected: success, success, a transient error three times, and the request is `DELETE /shops/{shop}/products/{id}.json`.
    Validates: B9.

B30. Run the shipping calculator for two blueprints on one provider (owner and developer)
    Command: call `POST /shops/{shop}/orders/shipping.json` with catalog line items (`print_provider_id`, `blueprint_id`, `variant_id`) for two blueprints on one provider, 10 units of each, and compare with 20 units of one; record the result in Evidence. Done 2026-11-10.
    Expected: the answer says whether the shipping discount follows the provider across blueprints. It creates no order. The product discount can only be read from a real order (task 75).
    Validates: 15, B16.

B31. Run the cron contract checks
    Command: `uv run pytest tests/test_cron_manifest.py`, then `python scripts/sync_cron_docs.py <path to a cron checkout>`
    Expected: the test passes, the copy in the cron checkout differs only by the new job, and the cron pull request is open.
    Validates: B12, B13.

Total: 55 fixes + 27 verifications + 29 validations = 111 tasks
