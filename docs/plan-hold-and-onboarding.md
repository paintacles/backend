# Paintacles Backend: Paid-Order Hold, Onboarding and Checkout Plan

Format: `plan-creator` (atomic tasks, then verification, then validation). Conventions as in `docs/plan.md`. Task numbers are stable references.

## Decisions this plan assumes

- **Hold:** a paid order waits 60 minutes before it goes to the print provider. The clock starts when payment is confirmed (`mark_paid`), not at checkout. `ORDER_HOLD_MINUTES` configures it (0 = no hold). The customer can cancel until the order is routed. An admin can release early only with explicit confirmation, and that is ledgered.
- **Cancel before production refunds automatically.** If the order is still `paid` (not routed) when the customer cancels, checked under the order row lock, the full remaining payment is refunded with no admin step. This is a deliberate, narrow exception to "customers only request, an admin approves": it is reachable only from `orders.cancel`, it goes through the same durable-intent refund path as an admin refund (cap, idempotency key, ledger, credit note, customer email), and it never fails the cancellation if the payment provider is down (the reconcile sweep finishes the refund). Refunds after routing stay admin-approved requests.
- **Automatic actions are intent-backed and fail toward manual review.** The release to print is the buyer's payment plus the hold they were told about; the refund is the buyer's own cancel click. The release skips anything ambiguous (open refund request or payment review, a routing rationale of "no provider holds stock", missing provider refs) and leaves it for an admin; a provider error whose outcome is unknown (timeout, 5xx after sending) is never retried automatically, because a retry could create a second Printify order.
- **Orders already paid before deploy** have no release time and are never auto-released; they stay manual.
- **Phone:** required at registration, E.164, AES-256-GCM at rest with a rotating key ring, copied into address and order snapshots in encrypted form, redacted from provider payloads, masked in admin lists, disclosed in full only on the admin detail route, and every disclosure is logged.
- **Currencies:** USD is the base. EUR, GBP and NGN are derived: displayed price = USD price x an admin-set rate, rounded UP to a per-currency step. A rate change needs a reason and confirmation, and a change above 25% needs an extra flag. A rate older than `FX_MAX_AGE_HOURS` (default 72) or missing makes that currency unavailable instead of selling at a stale price. The rate used is frozen into the order breakdown. Flutterwave already accepts all four currencies on your account.
- **Shipping is computed from Printify's own shipping profiles, synced into our database, not asked of Printify at checkout.** Printify publishes flat per-country rates per print provider and product (first item, additional items, plus a `REST_OF_THE_WORLD` profile). A scheduled sync stores them; checkout computes shipping deterministically from the stored rows, so the same cart and address always give the same price and no provider call sits on the buyer's request path. The buyer pays that amount plus **20%** (`SHIPPING_MARKUP_PERCENT`, default 20), converted with the same FX rate. If the profiles for a product are missing or older than `SHIPPING_MAX_AGE_HOURS` (default 72), checkout answers 503 `shipping_unavailable` and an operator alert is raised; it never guesses a fee. After an order is created at Printify, the shipping Printify actually charged is compared with what we quoted and an under-quote raises an alert. Free shipping is off by default because a threshold means you absorb the provider's shipping cost.
- **Countries:** every ISO country except those one or both providers do not serve (`CU IR KP SY RU BY UA PS EC XK`). Which countries a given product ships to is whatever its synced shipping profiles cover (`destination_not_served` otherwise), so the registry can never promise more than the stored profiles; a script reports mismatches before each release.
- **Customer-facing order JSON** stops exposing the routing provider, its rationale and the shipping quote internals.
- **Printful is out of scope until it is built.** There is no Printful integration yet, so an order routed to Printful cannot be priced for shipping and is refused (503 `shipping_unavailable`). Printify is the only provider this plan supports end to end.

## Open questions (the plan proceeds on the defaults above unless you decide otherwise)

1. Carts with items from different factories (Printify print providers) ship as separate packages, each with its own shipping charge. The plan charges each factory's own published rate and adds them, so it never charges less than Printify bills; if Printify ever discounts across factories, the buyer pays slightly more than needed. Every order compares our quote with Printify's actual charge, so the real rule becomes visible. Recommended answer: accept this.
1. Do you want a free-shipping threshold? It is off by default. When on, you pay the provider's shipping for orders above it (and the plan compares the USD subtotal, so rounding in another currency cannot flip eligibility).
1. Rounding steps for derived prices. Proposed: EUR and GBP round up to the next 0.50, NGN to the next 100 NGN. Each is a column an admin can change.
1. Does Flutterwave return its processing fee when you refund? If not, every free in-hold cancellation costs you that fee. Worth confirming with them, because you are advertising free cancellation.

## Deferred (each needs its own plan)

- Multi-package shipments (`Fulfillment` is one per order and the Printify adapter reads `shipments[0]`).
- Splitting an order across providers when no single provider covers every line (the shipping quote assumes one provider per order, matching today's routing).
- Reprint and replacement flow, customer photo evidence for defects, and address change after ordering.
- Discounts and promo codes, abandoned-cart and unpaid-order expiry, admin order list and reporting.
- Account deletion and data export (orders are `ON DELETE RESTRICT`, so deletion must anonymise in place).
- A transit-time estimate for the buyer (Printify publishes production handling days only; the plan shows `production_days`).

## Review against `.agents/references/principles.md`

- **Conflict, fixed in the plan: live provider read on the request path.** The constraints say customer-facing price and availability come from our database and pricing must be deterministic for the same cart, address and snapshot (principle 7). A live shipping quote at preview and checkout broke both, and added a provider rate limit and an outage to every purchase. Shipping now comes from synced profiles, with a post-order comparison against what Printify charged (tasks #36 to #101).
- **Conflict, fixed in the plan: polling alone.** The constraints want events plus bounded polling, never polling alone, and principles 36 and 57 say not to wake for nothing. The release was an every-minute scan of all paid orders. It is now a delayed task per order, scheduled in the same transaction as the payment confirmation, plus a 15-minute backstop sweep (tasks #96, #98).
- **Gap, fixed in the plan: ambiguity must go to manual review, and retries must not be blind (principle 9, provider constraints).** An automatic retry after a timeout could create a second Printify order. `release_due` now separates errors that happened before anything was sent (retry with backoff) from errors whose outcome is unknown (dead letter, no automatic retry), and skips orders whose routing rationale already says manual review (#94).
- **Defect, fixed in the plan: state legibility (principle 5).** The admin review queue lists every paid order without a fulfillment as "paid but never routed", so every order in its hold would be flagged as a problem for an hour. Held orders get their own state, and failed automatic releases appear as queue items (#100).
- **Deliberate carve-outs, now stated in the terms of principle 9.** Automatic refund on cancel and automatic release to print are the only actions taken without an admin. Each rests on explicit buyer intent (payment plus the advertised hold; the cancel click), runs under an idempotency key (refund transaction id, Printify `external_id` plus the routing lock), is attributable (`system:` actors), and is ledgered. Nothing else becomes automatic.
- **Already compliant, kept:** provider quirks stay in adapter mappings (the Printify line fix stores ids on the variant mapping, frozen per order, instead of reading product metafields in fulfillment); orders are never deleted and every new history table is append-only; the FX rate and shipping rule used are frozen in the order breakdown, so an order explains its own price (principle 8); new failure paths land in dead letters (principle 10); all new routes are customer- or admin-scoped and rate limited; money stays integer minor units with Decimal conversion.
- **Called out, not changed:** `Customer.phone` stays nullable in the database because existing customers have none; it is required for new accounts and enforced at checkout (explicit optionality, per the data-model constraint). Fees on refunded charges and FX movement between rate updates are money risks the plan bounds (72-hour staleness, 25% change guard) but cannot remove.
- **Needs your sign-off, not a conflict:** the principles file lists constraints "enforced today". Two of them gain documented exceptions (automatic refund, automatic release). I have not edited `principles.md`; tell me if you want the exceptions written into it.

## Task List: 123 problems → 197 tasks

### Fix Tasks (123)

#### Phase 1: Shared foundations (no behaviour change yet)

1. Add `order_hold_minutes()` in `core/config.py`
   Problem: The hold length has no single source, so it would end up hard-coded in several places.
   Fix: Parse `ORDER_HOLD_MINUTES` (int, default 60, allowed 0 to 1440, 0 means no hold) and raise `ConfigError` for anything else.
   Touches: `core/config.py`

2. Add `encrypt_field()` and `decrypt_field()` in new `core/crypto.py`
   Problem: No at-rest field encryption exists; `domains/payments/flutterwave/crypto.py` only protects provider requests.
   Fix: AES-256-GCM with a random 96-bit nonce, output `v1:<key_id>:<base64(nonce+ciphertext)>`, keys read from `PII_ENCRYPTION_KEYS` (`id:base64key,id2:base64key2`; the first entry encrypts, every entry can decrypt, so keys rotate without downtime), column label bound as AAD.
   Touches: `core/crypto.py` (new)

3. Add `assert_pii_key_safe()` in `core/config.py` and call it next to `assert_payment_provider_safe()` at startup
   Problem: A missing or malformed key would only fail on the first phone write, in production, mid-request.
   Fix: Refuse to boot when `ENV` is not `local` or `test` and no valid 32-byte key is configured; in local and test derive a fixed development key.
   Touches: `core/config.py`, `main.py`

4. Add the `EncryptedText` `TypeDecorator` in new `core/encrypted.py`
   Problem: Without a column type, every service would have to remember to call encrypt and decrypt.
   Fix: `process_bind_param` encrypts, `process_result_value` decrypts, `None` passes through, `cache_ok = True`, the column label is the AAD.
   Touches: `core/encrypted.py` (new)

5. Add EUR, GBP and NGN to `CURRENCY_EXPONENT` and `_SYMBOL` in `shared/money.py`
   Problem: `format_money` and the Decimal helpers raise `unsupported currency` for everything except USD.
   Fix: Add exponent 2 for each and the symbols for euro, pound and naira.
   Touches: `shared/money.py`

6. Add the country registry loader with `normalize_country()`, `validate_postal()` and `validate_province()` in new `shared/geo.py`
   Problem: `country` accepts any two capital letters (`ZZ` passes), postal code is only length-checked, and province is never required even where providers reject orders without it.
   Fix: Load `shared/data/countries.json` (built by #7). Each row: `code`, `name`, `shippable`, `postal_required`, postal regex and example, `province_required`, province codes where required. `BLOCKED = {CU, IR, KP, SY, RU, BY, UA, PS, EC, XK}` (countries Printify or Printful excludes) are `shippable: false`. Functions raise `ValueError` carrying stable codes `unsupported_country`, `invalid_postal_code`, `province_required`, `invalid_province`. Normalization uppercases and strips before lookup so `us` becomes `US`.
   Touches: `shared/geo.py` (new)

7. Add `scripts/build_country_table.py` and commit its output `shared/data/countries.json`
   Problem: Typing postal and province rules for about 250 countries by hand invites mistakes, and a runtime dependency just for country names is unnecessary.
   Fix: The script reads ISO 3166-1 data from `pycountry` (dev-only, not a runtime dependency), applies hand-written postal patterns and `province_required` for the priority set (US, CA, GB, AU, NG, GH, ZA, KE, IE, DE, FR, ES, IT, NL, IN, BR, MX, JP), a generic `^[A-Za-z0-9][A-Za-z0-9 -]{1,9}$` elsewhere, and `postal_required: false` for countries known to have no postal codes; marks `BLOCKED` countries; writes sorted JSON that is reviewed and committed.
   Touches: `scripts/build_country_table.py` (new), `shared/data/countries.json` (new)

8. Add `scripts/verify_country_coverage.py`
   Problem: The registry is a snapshot of provider exclusions, and each product's real coverage is whatever its stored shipping profiles say.
   Fix: Read `provider_shipping_profiles` (no network), expand `REST_OF_THE_WORLD` to every registry country that is `shippable`, and for each active product report registry-shippable countries its profiles do not serve and profile countries missing from the registry; exit non-zero when a shippable registry country is served by no active product at all; documented as a pre-release and monthly check.
   Touches: `scripts/verify_country_coverage.py` (new)

9. Add `normalize_phone()` in new `shared/phone.py`
   Problem: Phone is free text up to 40 characters; providers and couriers need a dialable number.
   Fix: Strip spaces, dashes, dots and parentheses; require a leading `+` then 8 to 15 digits with first digit 1 to 9; return canonical `+<digits>`; raise `ValueError("invalid_phone")` otherwise.
   Touches: `shared/phone.py` (new)

10. Add `phone`, `phone_enc`, `line1`, `line2`, `postal_code` and `shipping_address` to `_SENSITIVE_KEYS` in `core/sentry.py`
   Problem: The scrubber filters card and credential keys only, so an address dict placed in `extra` or `contexts` would reach Sentry.
   Fix: Add the keys so `_walk` filters them.
   Touches: `core/sentry.py`

11. Add `ORDER_HOLD_MINUTES`, `PII_ENCRYPTION_KEYS`, `FX_MAX_AGE_HOURS`, `SHIPPING_MARKUP_PERCENT`, `SHIPPING_MAX_AGE_HOURS` and `FREE_SHIPPING_AT_USD_MINOR` to `.env.example`
   Problem: New required settings would be undiscoverable.
   Fix: Add entries with defaults (60, none, 72, 20, 72, 0) and a one-line key generation command (`python -c "import os,base64;print('k1:'+base64.b64encode(os.urandom(32)).decode())"`).
   Touches: `.env.example`

#### Phase 2: Models

12. Add `Order.fulfillment_release_at` (`DateTime(timezone=True)`, nullable, indexed) in `domains/orders/models.py`
   Problem: Nothing records when a paid order may go to print, so no sweep can find held orders.
   Fix: Add the column; NULL means "not under an automatic hold" (legacy paid orders stay manual).
   Touches: `domains/orders/models.py: Order`

13. Add `OrderItem.cost_minor` (`Integer`, nullable) and `OrderItem.cost_currency` (`String(3)`, nullable) in `domains/orders/models.py`
   Problem: Provider cost is not frozen at sale time, so margin cannot be reported once the catalog changes.
   Fix: Add both columns, populated at checkout.
   Touches: `domains/orders/models.py: OrderItem`

14. Add partial unique index `uq_cart_one_active_per_customer` on `carts.customer_id` where `status = 'active'` in `Cart.__table_args__`
   Problem: `create_cart` creates a new active cart on every call, so returning customers cannot find their cart and orphans pile up.
   Fix: Declare the index with both `postgresql_where` and `sqlite_where` so the test database enforces it too.
   Touches: `domains/orders/models.py: Cart`

15. Replace `Customer.phone` (`String(40)`) with `EncryptedText` in `domains/customers/models.py`
   Problem: Account phone is stored in plaintext.
   Fix: Change the column type to `EncryptedText`, keep it nullable at the database level for legacy rows; the schema layer makes it mandatory for new rows.
   Touches: `domains/customers/models.py: Customer.phone`

16. Replace `Address.phone` (`String(40)`) with `EncryptedText` in `domains/customers/models.py`
   Problem: Address phone is stored in plaintext.
   Fix: Change the column type to `EncryptedText`.
   Touches: `domains/customers/models.py: Address.phone`

17. Add `Customer.preferred_currency` (`String(3)`, not null, default `USD`) in `domains/customers/models.py`
   Problem: There is no account preference for currency, so checkout cannot default to the customer's currency.
   Fix: Add the column.
   Touches: `domains/customers/models.py: Customer`

18. Add the append-only `CustomerAccessLog` model (`id`, `customer_id` FK `SET NULL` indexed, `admin_actor`, `field`, `created_at`) in `domains/customers/models.py`
   Problem: Nothing records which admin read which customer's decrypted PII.
   Fix: Add the model; no update or delete path is written for it.
   Touches: `domains/customers/models.py`

19. Add the `CurrencyRate` model (`currency` unique, `per_usd` `Numeric(18,8)` greater than 0, `round_step_minor` `Integer` at least 1, `updated_by`, `updated_at`) in `domains/catalog/models.py`
   Problem: Nothing stores the admin's FX rate, so non-USD prices cannot be derived.
   Fix: Add the table. `per_usd` is units of the currency per 1 USD; `round_step_minor` is the multiple (in minor units) that derived prices round up to.
   Touches: `domains/catalog/models.py`

20. Add the append-only `CurrencyRateChange` model (`currency`, `old_per_usd` nullable, `new_per_usd`, `old_step`, `new_step`, `actor`, `reason`, `created_at`) in `domains/catalog/models.py`
   Problem: A rate change moves every price in a currency, and there would be no record of who changed it or why.
   Fix: Add the model; no update or delete path is written for it.
   Touches: `domains/catalog/models.py`

21. Add the `ProviderShippingProfile` model (`provider`, `blueprint_id`, `print_provider_id`, `variant_ids` JSONB, `countries` JSONB, `first_item_minor`, `additional_item_minor`, `currency`, `handling_days`, `synced_at`, index on `(provider, blueprint_id, print_provider_id)`) in `domains/fulfillment/models.py`
   Problem: Printify's shipping rates are not stored anywhere, so shipping can only come from a hard-coded table.
   Fix: Add the table; one row per Printify profile; a sync replaces all rows of one `(provider, blueprint_id, print_provider_id)` in one transaction. Kept in an already-registered models module so the migration import order is unchanged.
   Touches: `domains/fulfillment/models.py`

#### Phase 3: Migrations (single chain, parent `f7c2b9d41e68`)

22. Add an Alembic revision for the `orders` columns and the active-cart index
   Problem: The new order and cart columns have no schema path.
   Fix: Add `fulfillment_release_at` plus index, `order_items.cost_minor` and `cost_currency`; before creating `uq_cart_one_active_per_customer` mark every active cart except the newest per customer `abandoned`; downgrade drops all of it. Existing paid orders keep NULL release time on purpose.
   Touches: `alembic/versions/<new>_order_hold.py`

23. Add an Alembic revision that lowercases `customers.email` and creates unique index `uq_customers_email_lower`
   Problem: Emails are case-sensitive, so `Jane@x.com` and `jane@x.com` can both register.
   Fix: First select groups of `lower(email)` with count above 1 and abort with a message listing them (never auto-merge accounts), then update to lowercase and create the index.
   Touches: `alembic/versions/<new>_email_lower.py`

24. Add an Alembic revision for customer PII, preference and the access log
   Problem: Phone columns cannot hold ciphertext and existing phones are plaintext.
   Fix: Widen both phone columns to `Text`, add `preferred_currency`, create `customer_access_log`, then encrypt existing phones in batches of 500 using `core.crypto`, skipping values already starting `v1:` so reruns are safe. Downgrade decrypts and therefore needs the same keys.
   Touches: `alembic/versions/<new>_customer_pii.py`

25. Add an Alembic revision that rewrites `orders.shipping_address['phone']` to `phone_enc`
   Problem: Order address snapshots store the phone in plaintext JSON.
   Fix: In batches, set `phone_enc = encrypt_field(phone)` and remove the `phone` key; skip rows without a phone.
   Touches: `alembic/versions/<new>_order_snapshot_phone.py`

26. Add an Alembic revision creating `currency_rates` and `currency_rate_changes`
   Problem: The FX tables have no schema path.
   Fix: Create both tables with their constraints. No seed rows: EUR, GBP and NGN stay unavailable until an admin sets a rate (fail closed).
   Touches: `alembic/versions/<new>_fx_rates.py`

27. Add an Alembic revision creating `provider_shipping_profiles`
   Problem: The shipping profile table has no schema path.
   Fix: Create the table and index; no seed rows: a product's shipping is unavailable until its first sync (fail closed).
   Touches: `alembic/versions/<new>_shipping_profiles.py`

#### Phase 4: FX, provider shipping, pricing and availability rules

28. Add `FxRate` and `convert_usd_minor()` in new `shared/fx.py`
   Problem: There is no currency conversion; floats would give off-by-one-minor-unit errors and every surface would round differently.
   Fix: `FxRate(currency, per_usd: Decimal, round_step_minor: int, set_at)`; `convert_usd_minor(usd_minor, rate)` uses Decimal only: `usd_minor / 100 * per_usd * 10**exponent(currency)`, then rounds UP (`ROUND_CEILING`) to a multiple of `round_step_minor`; a `None` rate means USD and returns the input; reject negative input and non-positive rate. Storefront, cart, quote, checkout and shipping all call this one function.
   Touches: `shared/fx.py` (new)

29. Add `fx_max_age_hours()` in `core/config.py` and `FxRate.is_fresh(now)`
   Problem: A forgotten rate would keep selling at a stale price.
   Fix: Parse `FX_MAX_AGE_HOURS` (int, default 72, minimum 1, otherwise `ConfigError`); `is_fresh` compares `set_at`. A missing or stale rate means the currency is unavailable.
   Touches: `core/config.py`, `shared/fx.py`

30. Add `get_rate()` and `list_rates()` in `domains/catalog/repository.py`
   Problem: Callers have no way to load the current rate.
   Fix: Return `FxRate` objects; `list_rates` is one query; no caching in the repository.
   Touches: `domains/catalog/repository.py`

31. Add route `PUT /admin/currency-rates/{currency}` and `set_currency_rate()` in `domains/admin`
   Problem: `CurrencyRate` has no writer.
   Fix: Admin-only; body `{per_usd, round_step_minor, reason, confirmed, allow_large_change}`; reject USD and unsupported codes; require `reason` and `confirmed` (a rate change moves every price in that currency, like a price edit on an active product); reject a change above 25% from the current rate unless `allow_large_change` (fat-finger guard); upsert and append a `CurrencyRateChange` (Python clock, actor from the token).
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

32. Add route `GET /admin/currency-rates`
   Problem: Admins cannot see which currencies are close to going stale.
   Fix: Admin-only; each supported non-USD currency with `per_usd`, `round_step_minor`, `set_at`, `age_hours`, `fresh`, and the last 20 changes.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`

33. Add `unavailable_reason(variant, product_status, rate)` in `domains/catalog/rules.py` and rebuild `is_sellable(variant, rate=None)` on it
   Problem: Sellability is a boolean, so the cart and storefront cannot tell the customer why a variant is unavailable, and it ignores currency.
   Fix: Return `None` or one of `not_listed`, `retired`, `not_active`, `out_of_stock`, `not_priced` (USD base below 1), `currency_unavailable` (a non-USD currency was requested but its `FxRate` is missing or stale), using the exact checks `is_sellable` has today; `is_sellable` becomes the same checks minus the product status, so there is still one definition.
   Touches: `domains/catalog/rules.py`

34. Add `price_for(variant, rate)` and `compare_at_for(variant, rate)` in `domains/catalog/rules.py`
   Problem: Price is read straight from `variant.price_minor`, which is USD only.
   Fix: Both call `fx.convert_usd_minor`; with no rate they return the stored USD values; storefront, cart, quote and checkout use them and nothing else.
   Touches: `domains/catalog/rules.py`

35. Add `ShippingUnavailableError` and `DestinationNotServedError` in `domains/fulfillment/errors.py`
   Problem: Shipping pricing has two different failures (no fresh profile, destination not covered) that need different customer messages and different operator actions.
   Fix: Add both exceptions carrying the SKU or country and a short reason; `ShippingUnavailableError` also raises an operator alert at the call site.
   Touches: `domains/fulfillment/errors.py`

36. Add `fetch_shipping_profiles(blueprint_id, print_provider_id)` to `PrintifyAdapter` in `domains/fulfillment/adapters/printify.py`
   Problem: There is no way to read Printify's shipping rates.
   Fix: `GET /v1/catalog/blueprints/{blueprint_id}/print_providers/{print_provider_id}/shipping.json`; parse `handling_time` and `profiles[] {variant_ids, first_item{currency,cost}, additional_items{currency,cost}, countries}` (the documented shape); reject any currency other than USD; return typed profiles; 429 raises `ProviderRateLimited` through the shared HTTP helper (catalog calls are limited to 60 per minute).
   Touches: `domains/fulfillment/adapters/printify.py`

37. Add `replace_shipping_profiles()` and `profiles_for()` in `domains/fulfillment/repository.py`
   Problem: Profiles need an atomic replace and a lookup by blueprint and print provider.
   Fix: Delete-and-insert in the caller's transaction for one `(provider, blueprint_id, print_provider_id)`; `profiles_for(db, pairs)` loads many pairs in one query.
   Touches: `domains/fulfillment/repository.py`

38. Add `shipping_max_age_hours()` in `core/config.py`
   Problem: Stored rates would be trusted forever after a failed sync.
   Fix: Parse `SHIPPING_MAX_AGE_HOURS` (int, default 72, minimum 1, otherwise `ConfigError`).
   Touches: `core/config.py`

39. Add `quote_usd(db, lines, country, now)` in new `domains/fulfillment/shipping.py`
   Problem: Shipping is a flat table, not Printify's rates, and there is no explainable rule.
   Fix: Group lines by `(blueprint_id, print_provider_id)` from the frozen provider refs; per group pick the profile that lists the variant and the destination country, else its `REST_OF_THE_WORLD` profile; cost = first-item rate for the first unit plus additional-item rate for every other unit; sum the groups; raise `DestinationNotServedError` when no profile covers a line and `ShippingUnavailableError` when profiles are missing or older than #38; return the USD amount, the production days (max `handling_days`) and a plain-language rule string (for example "Printify standard to GB: 1 item at 4.00 plus 2 more at 2.00") that is stored in the internal breakdown. Pure and deterministic.
   Touches: `domains/fulfillment/shipping.py` (new)

40. Add `sync_profiles(db, adapter, limit)` in `domains/fulfillment/shipping.py`
   Problem: Nothing keeps the stored rates current.
   Fix: Select the distinct `(blueprint_id, print_provider_id)` pairs from Printify variant mappings' `provider_refs`, oldest `synced_at` first, at most `limit` per run; fetch with #36 and replace with #37; stop the batch on `ProviderRateLimited`; a failing pair is recorded with `ops_service.record_failure('shipping.sync', pair, ...)` and the batch continues.
   Touches: `domains/fulfillment/shipping.py`

41. Add `run_printify_shipping_sync()` and taskiq task `sync.printify_shipping` in `workers/tasks/sync.py`, registered in `workers/tasks/relay.py` and `workers/runner.py`
   Problem: The sync needs a runnable entry in worker and route modes.
   Fix: Mirror `run_printify_availability_sweep`: own session, bounded `limit`, commit, dead-letter on exception; add the task name to the relay map and to the route-mode runner's local set.
   Touches: `workers/tasks/sync.py`, `workers/tasks/relay.py`, `workers/runner.py`

42. Schedule `printify_shipping` daily in `workers/scheduler.py: main()` and add route `POST /internal/sync/printify-shipping` in `domains/ops/router.py`
   Problem: Shipping rates change rarely, so scanning them often would waste provider quota.
   Fix: Cron `0 3 * * *` with the serverless mirror documented, secret-guarded like the other sweeps.
   Touches: `workers/scheduler.py`, `domains/ops/router.py`

43. Enqueue a shipping sync for the product's `(blueprint_id, print_provider_id)` from `_ensure_maps()` in `domains/catalog/printify_sync.py`
   Problem: A newly imported product would have no shipping until the next daily run.
   Fix: In the same transaction as the import or refresh, write an outbox row for `sync.printify_shipping` with dedupe key `shipping:{blueprint_id}:{print_provider_id}` (skipped when a fresh profile exists).
   Touches: `domains/catalog/printify_sync.py`

44. Add `shipping_markup_percent()` in `core/config.py` and apply it in new `orders.service.customer_shipping_usd()`
   Problem: The buyer should pay Printify's shipping plus 20%, and there is no setting for that percentage.
   Fix: Parse `SHIPPING_MARKUP_PERCENT` as a `Decimal` (0 to 100, default 20, otherwise `ConfigError`); amount = ceil(profile_usd_minor * (100 + percent) / 100) in USD minor units, applied before currency conversion; the internal `shipping_quote` records the profile amount, the percentage and the rule string.
   Touches: `core/config.py`, `domains/orders/service.py`

45. Show the shipping line to the customer as one amount in `QuoteResponse` and `customer_view()` without the quote or percentage
   Problem: Showing the provider's cost and the percentage would expose the margin on shipping.
   Fix: Expose only `shipping_minor` (already marked up and converted); the cost and percentage live in the admin-only `shipping_quote`.
   Touches: `domains/orders/schemas.py`

46. Remove `SHIPPING_FEES` and the flat-rate branch from `price()` in `domains/orders/pricing.py` and add a required `shipping_usd_minor` parameter
   Problem: The flat table is the wrong source of truth and cannot be right for every item and country.
   Fix: `price()` takes the already-marked-up USD shipping amount and records the rule string from #39; `TAX_RATES` stays.
   Touches: `domains/orders/pricing.py: price()`

47. Add an optional `fx: FxRate | None` parameter to `price()` in `domains/orders/pricing.py`
   Problem: `price()` is USD-scale and cannot produce EUR, GBP or NGN totals.
   Fix: When given, convert each unit price first (so a line total is quantity times the displayed unit), convert shipping, compute tax on the converted taxable amount, and sum the converted parts; the breakdown carries `fx {currency, per_usd, round_step_minor, set_at}` frozen for audit; the USD path is unchanged.
   Touches: `domains/orders/pricing.py: price()`, `PriceBreakdown`

48. Replace `FREE_SHIPPING_AT` with `free_shipping_at_usd_minor()` read from `FREE_SHIPPING_AT_USD_MINOR` (default 0, off) in `domains/orders/pricing.py`
   Problem: The constant 20000 gives free shipping on carts where the provider's shipping may exceed the margin, and it is USD-scale.
   Fix: Compare the USD subtotal before conversion against it, so rounding in another currency cannot flip eligibility; the rule text records the threshold when applied.
   Touches: `domains/orders/pricing.py`, `core/config.py`

49. Add a `rate` parameter to `present_public()` in `domains/catalog/printify_sync.py`
   Problem: The storefront view returns USD `price_minor` and `available` only, and has no product-level availability for list pages.
   Fix: Compute `price_minor`, `compare_at_minor` and `available` through `rules.price_for`, `compare_at_for` and `unavailable_reason`; add `unavailable_reason` per variant, product-level `available` (any sellable variant) and `price_from_minor`.
   Touches: `domains/catalog/printify_sync.py: present_public()`

50. Add a validated `currency` query parameter to `get_product_storefront`, `get_product_by_slug`, `get_product` and `list_products` in `domains/catalog/router.py`
   Problem: The UI has no way to ask for a product in the customer's currency.
   Fix: Accept `?currency=EUR`, validate against `SUPPORTED_CURRENCIES` (422 `unsupported_currency`, `field=currency`), default `USD`, load the `FxRate`, pass it to `_view`; a currency without a fresh rate still returns 200 with `available=false` and reason `currency_unavailable`, so the page renders.
   Touches: `domains/catalog/router.py`

#### Phase 5: Customers, onboarding and addresses

51. Add a lowercasing `field_validator('email')` to `RegisterRequest`, `LoginRequest` and `CustomerUpdate` in `domains/customers/schemas.py`
   Problem: Email comparisons are case-sensitive in `repository.get_by_email` and `email_taken`.
   Fix: Strip and lowercase in the schema so every downstream query already sees the canonical form.
   Touches: `domains/customers/schemas.py`

52. Add a required `phone` field normalized by `normalize_phone` to `RegisterRequest` in `domains/customers/schemas.py`
   Problem: Registration does not collect a phone, but couriers and the product require one.
   Fix: Required, validator converts `invalid_phone` into a `PydanticCustomError` with type `invalid_phone` so the UI receives a stable `meta.errors[].type`.
   Touches: `domains/customers/schemas.py: RegisterRequest`

53. Persist `phone` in `register()` in `domains/customers/service.py`
   Problem: The new field would be dropped.
   Fix: Pass `phone=data.phone` into `Customer(...)`.
   Touches: `domains/customers/service.py: register()`

54. Normalize `phone` and validate `preferred_currency` in `CustomerUpdate` and apply both in `update_profile()`
   Problem: Profile edits can set phone to any text and cannot clear-by-null into an invalid state; there is no preference edit.
   Fix: Phone optional in the patch but, when present, normalized and non-empty; reject explicit null; `preferred_currency` validated against `SUPPORTED_CURRENCIES`; `update_profile` assigns both.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: update_profile()`

55. Add `preferred_currency` to `RegisterRequest` (optional, default `USD`) and `CustomerResponse`
   Problem: The preference cannot be set at signup or read back.
   Fix: Add the field with the same validator; `register()` stores it.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: register()`

56. Add computed `onboarding` (`has_phone`, `has_address`, `complete`) to the profile response of `get_me` and `update_me`
   Problem: The frontend cannot tell whether the customer finished setup without several calls.
   Fix: Introduce `CustomerProfileResponse` extending `CustomerResponse`; `service.get_profile_summary()` returns the customer plus an address count; both routes use it.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py`, `domains/customers/router.py`

57. Add route `POST /customers/me/onboarding` and `complete_onboarding()` in `domains/customers`
   Problem: Phone and first address are separate calls, so a half-finished setup is possible and replays create duplicate addresses.
   Fix: Body `{phone, address: AddressCreate}`; one transaction sets the phone and creates (or updates, if one exists) the default address; replay-safe; returns the profile response.
   Touches: `domains/customers/router.py`, `domains/customers/service.py`, `domains/customers/schemas.py`

58. Replace the `^[A-Z]{2}$` pattern on `country` in `AddressCreate` and `AddressUpdate` with a `mode='before'` validator using `geo.normalize_country`
   Problem: Any two capital letters pass, and lowercase is rejected instead of normalized.
   Fix: Normalize then look up; reject unknown codes with `PydanticCustomError('unsupported_country', ...)`.
   Touches: `domains/customers/schemas.py`

59. Add a `model_validator(mode='after')` to `AddressCreate` calling `validate_postal` and `validate_province`
   Problem: Postal code is only length-checked and province is never required.
   Fix: Raise custom errors typed `invalid_postal_code`, `province_required`, `invalid_province` with `loc` pointing at the offending field so the UI highlights it.
   Touches: `domains/customers/schemas.py: AddressCreate`

60. Re-validate the merged address in `update_address()` in `domains/customers/service.py`
   Problem: A PATCH of only `country` can leave an existing postal code or province invalid for the new country, and `AddressUpdate` validators cannot see stored values.
   Fix: After applying the patch run `geo` validation on the merged row; raise new `AddressInvalidError(field, code)` mapped in the router to 422 with `field` set.
   Touches: `domains/customers/service.py: update_address()`, `domains/customers/errors.py`, `domains/customers/router.py`

61. Default `Address.phone` to the account phone in `create_address()` and normalize it in `AddressCreate`/`AddressUpdate`
   Problem: Address phone is optional free text, but the courier needs one per destination.
   Fix: Normalize when present; when absent copy the customer's phone; if neither exists raise `PhoneRequiredError` (409 `phone_required`, `field=phone`).
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: create_address()`

62. Add domain `domains/meta` with route `GET /api/v1/meta/countries` and register it in `main.py`
   Problem: The UI has no authoritative list of allowed countries or postal and province rules, so it cannot validate before submit.
   Fix: Public, rate-limited, returns `[ {code, name, postal_example, postal_pattern, province_required, provinces?} ]` built from `COUNTRIES`, with `Cache-Control: public, max-age=3600`.
   Touches: `domains/meta/router.py` (new), `main.py`

63. Add route `GET /api/v1/meta/currencies` in `domains/meta/router.py`
   Problem: The UI cannot know which currencies it may offer right now (a currency without a fresh rate is unavailable).
   Fix: Public, rate-limited, `[ {code, symbol, exponent, available} ]`; USD always available, others only with a fresh rate; `Cache-Control: public, max-age=60`.
   Touches: `domains/meta/router.py`

64. Add route `GET /admin/customers` in `domains/admin/router.py`
   Problem: Admins have no way to find a customer.
   Fix: Admin-only, paginated, filter `email` prefix; response `AdminCustomerSummary` with phone masked to the last four digits.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

65. Add route `GET /admin/customers/{customer_id}` and `get_customer_for_admin()` that writes `CustomerAccessLog` before returning
   Problem: Admins must be able to retrieve the full phone, and every disclosure of PII needs an attributable record.
   Fix: Admin-only; insert the access log row (field `phone`) in the same transaction as the read; return decrypted phone and addresses in `AdminCustomerDetail`; unknown id is 404.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

#### Phase 6: Cart, quote and checkout

66. Add a `reason` argument to `VariantUnavailableError` in `domains/orders/errors.py` and return it in `meta` from `add_item` and `checkout` routes
   Problem: The customer is told only "variant unavailable", never why.
   Fix: Carry `unavailable_reason` through; routes return 409 `variant_unavailable` with `meta={variant_id, reason}`.
   Touches: `domains/orders/errors.py`, `domains/orders/router.py`

67. Replace `create_cart()` in `domains/orders/service.py` with get-or-create of the active cart
   Problem: Every call creates a new active cart.
   Fix: Return the existing `ACTIVE` cart; on `IntegrityError` from `uq_cart_one_active_per_customer` re-read and return the winner.
   Touches: `domains/orders/service.py: create_cart()`, `domains/orders/repository.py`

68. Add routes `GET /orders/carts/active` and `GET /orders/carts/{cart_id}` in `domains/orders/router.py`
   Problem: There is no way to read a cart back.
   Fix: Owner-scoped (cross-owner 404 `cart_not_found`); `active` returns 404 when none exists.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`

69. Add route `PATCH /orders/carts/{cart_id}/items/{item_id}` and `set_item_quantity()`
   Problem: Quantity can only grow through `add_item`.
   Fix: Body `{quantity: 1..99}`; increases re-check `unavailable_reason`; decreases always allowed; non-ACTIVE cart is 409 `cart_converted`.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`, `domains/orders/schemas.py`

70. Add route `DELETE /orders/carts/{cart_id}/items/{item_id}` and `remove_item()`
   Problem: Items cannot be removed.
   Fix: Owner-scoped, 204, removing an item that is already gone is 404 `cart_item_not_found`.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`

71. Add `cart_view()` in `domains/orders/service.py` and extend `CartItemResponse` with `sku`, `title`, `unit_minor`, `line_total_minor`, `available`, `unavailable_reason`; add `CartResponse.has_unavailable` and a `currency` query parameter on the cart routes
   Problem: A cart returns variant ids and quantities only, so stale or retired items surface for the first time at checkout.
   Fix: One bulk `get_variants_with_status` call per read; prices come from `rules.price_for` in `?currency=` (default the customer's preference); every cart route returns this view judged by `rules.unavailable_reason`.
   Touches: `domains/orders/service.py`, `domains/orders/schemas.py`, `domains/orders/router.py`

72. Use `unavailable_reason` with the customer's rate in `add_item()` in `domains/orders/service.py`
   Problem: `add_item` calls the boolean `is_sellable` (line 83) and cannot report why or judge per currency.
   Fix: Replace the condition with `unavailable_reason(variant, status, rate)` and raise `VariantUnavailableError(variant_id, reason)`.
   Touches: `domains/orders/service.py: add_item()`

73. Extract `build_quote()` from `checkout()` in `domains/orders/service.py`
   Problem: Pricing logic lives inside `checkout`, so a preview would duplicate it and could drift, and shipping needs the provider choice and the refs before pricing.
   Fix: `build_quote(db, customer_id, cart, destination, currency)` loads the `FxRate`, loads variants, applies `unavailable_reason`, gathers availability, calls `choose_provider` first, computes shipping with #39, applies #44, calls `price()` with the rate and returns lines, breakdown, production days and the unavailable list; `checkout` calls it and adds only the writes. The preview and the order use the same function, so they cannot disagree.
   Touches: `domains/orders/service.py`

74. Add `QuoteRequest`, `QuoteDestination` and `QuoteResponse` in `domains/orders/schemas.py`
   Problem: The preview needs its own contract that does not expose internal routing data.
   Fix: `QuoteRequest {cart_id, address_id | destination{country, postal_code?, province?}, currency?}` with an exactly-one validator; `QuoteResponse {currency, fx{per_usd}, lines, subtotal_minor, shipping_minor, shipping_label, tax_minor, total_minor, production_days|null, unavailable[], hold_minutes}` with no `provider`, `provider_rationale`, `shipping_quote` or markup; `shipping_label` is plain language such as "Standard shipping to United Kingdom".
   Touches: `domains/orders/schemas.py`

75. Add route `POST /orders/quote` in `domains/orders/router.py`
   Problem: Customers see shipping and tax only after an order already exists.
   Fix: Customer auth, `@limit('default')`, performs no writes, maps errors like checkout.
   Touches: `domains/orders/router.py`

76. Map `ShippingUnavailableError` and `DestinationNotServedError` in `quote` and `checkout` in `domains/orders/router.py`
   Problem: Shipping pricing failures would surface as 500.
   Fix: `ShippingUnavailableError` becomes 503 `shipping_unavailable` (retryable, no order or cart change); `DestinationNotServedError` becomes 422 `destination_not_served` with `field` set to the destination country input.
   Touches: `domains/orders/router.py`

77. Replace required `address_id` in `CheckoutRequest` with exactly one of `address_id` or inline `shipping_address: AddressCreate`, add `save_address: bool = False`, and make `currency` optional
   Problem: Checkout forces a saved address, so shipping somewhere else requires a detour, and currency is hard-defaulted to USD.
   Fix: Add a `model_validator` mirroring `PayOrderRequest._one_instrument`; `save_address` only valid with inline; `currency` `None` resolves to the customer's `preferred_currency`.
   Touches: `domains/orders/schemas.py: CheckoutRequest`

78. Resolve the destination, phone and currency in `checkout()` in `domains/orders/service.py`
   Problem: The service reads only a saved address and takes currency from the request.
   Fix: Load saved or use inline (optionally persist via `customers.service.create_address` when `save_address`); phone = address phone else account phone else `PhoneRequiredError`; currency = request else preference; refuse when the currency has no fresh rate (`currency_unavailable`) or any line is unavailable; freeze the rate into the breakdown.
   Touches: `domains/orders/service.py: checkout()`

79. Add `expected_total_minor` to `CheckoutRequest` and raise `PriceChangedError` in `checkout()` on mismatch
   Problem: If the total shown in the preview differs from what checkout computes, the customer is charged an amount they never saw.
   Fix: Optional field; when present and different from the computed total, raise before any write; the route returns 409 `price_changed` with `meta={total_minor, currency}`.
   Touches: `domains/orders/schemas.py`, `domains/orders/service.py`, `domains/orders/errors.py`, `domains/orders/router.py`

80. Store the recipient phone as `phone_enc` in the `Order.shipping_address` snapshot built in `checkout()` and decrypt it in `fulfillment.service.route()`
   Problem: The snapshot JSON holds the phone in plaintext.
   Fix: `phone_enc = encrypt_field(phone, label='order.shipping_phone')`; add `orders.service.shipping_phone(order)` used by `route()` for `Recipient.phone`.
   Touches: `domains/orders/service.py`, `domains/fulfillment/service.py: route()`

81. Map `phone_enc` back to `phone` in `customer_view()` in `domains/orders/schemas.py`
   Problem: `OrderResponse.shipping_address` is the raw JSON dict, so the ciphertext would leak to the owner and the plaintext key would be missing.
   Fix: Decrypt for the owning customer only and drop `phone_enc` from the output.
   Touches: `domains/orders/schemas.py: customer_view()`

82. Redact recipient phone from provider payloads stored in `Fulfillment.raw` in `fulfillment.service.route()` and `apply_update()`
   Problem: `raw={'create': created.raw}` and `last_report` store provider responses that echo the recipient phone and address.
   Fix: Add `_redact_recipient(raw)` removing `phone` (and `email`) under `address_to` and `recipient` and apply it before saving.
   Touches: `domains/fulfillment/service.py`

83. Freeze `cost_minor` and `cost_currency` onto each `OrderItem` in `checkout()`
   Problem: Margin per order cannot be computed after the catalog changes.
   Fix: Extend the `frozen` tuples with `rules.cost_minor(variant)` and write `cost_currency='USD'` when known.
   Touches: `domains/orders/service.py: checkout()`

84. Remove `provider`, `price_breakdown.provider`, `price_breakdown.provider_rationale` and `price_breakdown.shipping_quote` from `customer_view()`
   Problem: Customers receive the routing decision and its rationale, such as "no provider holds stock, manual review required", and would also receive the raw shipping quote.
   Fix: Delete those keys from the customer projection; admin routes keep the full object.
   Touches: `domains/orders/schemas.py: customer_view()`, `OrderResponse`

#### Phase 7: The one-hour production hold

85. Set `fulfillment_release_at` in `mark_paid()` in `domains/orders/service.py` and ledger it
   Problem: Paid orders have no release time and nothing routes them.
   Fix: After the `PAID` transition set `fulfillment_release_at = now + order_hold_minutes()` once (never overwrite on a replayed confirm) and record an `ADJUSTMENT` event `{production_hold_until: <iso>}` attributed to the same actor.
   Touches: `domains/orders/service.py: mark_paid()`

86. Add `fulfillment_release_at` to `OrderResponse` and `production_hold_until` to `_CUSTOMER_ADJUSTMENTS` in `domains/orders/schemas.py`
   Problem: The frontend cannot show a countdown or the hold event.
   Fix: Expose the timestamp (UTC ISO) and allow the ledger key through the customer projection.
   Touches: `domains/orders/schemas.py`

87. Lock the order row and re-check its status inside `cancel()` in `domains/orders/service.py`
   Problem: `cancel` reads the order without a lock, so it can race the release sweep.
   Fix: Use `SELECT ... FOR UPDATE` (same helper style as `payments._lock_order`) before `_transition`, and re-validate `status` after the lock.
   Touches: `domains/orders/service.py: cancel()`

88. Raise `OrderInProductionError` from `cancel()` when status is `routed` or `fulfilled` and map it to 409 `order_in_production`
   Problem: After release the customer gets the generic 409 `illegal_transition`, which tells the UI nothing.
   Fix: Add the error, raise it before `_transition`, map it in `cancel_order` with a message naming the hold window.
   Touches: `domains/orders/errors.py`, `domains/orders/service.py`, `domains/orders/router.py`

89. Add `cancel_open_requests(db, payment_id, actor)` in `domains/payments/repository.py`
   Problem: A refund request the customer opened earlier would stay `requested` after an automatic refund and could be approved later.
   Fix: Set every `REQUESTED` refund request of the payment to `CANCELLED` with `decided_by = actor` and `decided_at`, returning the count.
   Touches: `domains/payments/repository.py`

90. Add `auto_refund_for_cancellation(db, order_id, actor)` in `domains/payments/service.py`
   Problem: A customer who cancels a paid order before production only opens a refund request, so the money waits for an admin although nothing was produced.
   Fix: Called with the order row already locked; lock the payment; proceed only when it is `CONFIRMED` or `PARTIALLY_REFUNDED`; cancel open requests (#89); amount = payment amount minus committed refunds; create the request with `customer_ask=False` and reason `cancel_pre_production`; run `_execute_approved(..., reason='Cancelled before production', actor)` so the cap, durable intent, idempotency key, ledger event, credit note and customer email are exactly those of an admin refund. This is the one deliberate exception to "only an admin approves a refund"; no route calls it except through `orders.cancel` on a `PAID` order.
   Touches: `domains/payments/service.py`

91. Replace the `request_refund_for_cancellation` call in `cancel()` in `domains/orders/service.py` with `auto_refund_for_cancellation`, and tolerate a provider outage
   Problem: The cancel path opens a request and stops, and a provider outage during an automatic refund must not fail the cancellation.
   Fix: Only when `was_paid` (status `PAID` under the lock, so not routed); on `PaymentProviderUnavailableError` (outcome unknown) record the adjustment `refund_pending_provider` and return the cancelled order normally, because the cancel and the refund intent are already committed and the reconcile sweep finishes the refund; keep `request_refund_for_cancellation` only for the paid-after-cancel case in `payments._confirm`.
   Touches: `domains/orders/service.py: cancel()`

92. Lock the order row and re-check `status == PAID` in `route()` in `domains/fulfillment/service.py`
   Problem: `route` loads the order without a lock, then calls the provider, so a concurrent cancel can still produce a provider order for a cancelled order.
   Fix: Replace `_load_order` with a locked load (`with_for_update`, `populate_existing`), keep the lock until the fulfillment row is saved, re-check status after the lock.
   Touches: `domains/fulfillment/service.py: route()`

93. Guard `route()` with the hold: reject non-admin actors before `fulfillment_release_at` and require explicit confirmation from admins
   Problem: Anything calling `route` could bypass the hold, and an admin could do so by accident.
   Fix: Add `HoldNotElapsedError`; `route(..., early_release=False)`: system actors before release raise; admin actors before release need `early_release=True` (route query `?confirm_early_release=true`, else 409 `hold_active` with `meta.release_at`) and record `ADJUSTMENT {hold_bypassed_by: actor}`.
   Touches: `domains/fulfillment/service.py`, `domains/fulfillment/router.py: route_order`, `domains/fulfillment/errors.py`

94. Add `release_due(db, limit, now)` in `domains/fulfillment/service.py`
   Problem: No process moves held orders to print, and a naive automatic retry could create a duplicate Printify order or hide an order that needs a person.
   Fix: Backstop and per-order path: select `PAID` orders with `fulfillment_release_at <= now` and no fulfillment, `FOR UPDATE SKIP LOCKED`, small batch; skip (and leave for an admin) an order with a `REQUESTED` refund request, an `OPEN` payment review, or `price_breakdown.provider_rationale` saying no provider holds stock; call `route(actor='system:auto-release')` inside `begin_nested`; classify failures: nothing was sent (`MissingProviderRefsError`, `MissingVariantMapError`, `MissingPrintFilesError`, `ProviderRateLimited`) retries with backoff `min(5 minutes * 2**attempts, 6 hours)` via `ops_service.record_failure('fulfillment.auto_release', order_id, ...)`; outcome unknown (timeout, 5xx after sending) is never retried automatically: set `fulfillment_release_at` to NULL, record the failure as `fulfillment.auto_release_ambiguous` and leave the order for an admin; return counts.
   Touches: `domains/fulfillment/service.py`

95. Add `run_release_order(order_id)` and taskiq task `fulfillment.release_order`, plus `run_release_held_orders()` and task `sync.release_held_orders`, in `workers/tasks/sync.py`
   Problem: The release needs one runnable entry per order and one backstop entry.
   Fix: `run_release_order` opens its own session, locks the order, re-checks it is still `PAID` and due (a cancelled or already-routed order is a no-op) and calls the single-order path of #94; `run_release_held_orders` mirrors `run_reconcile_payments` and calls `release_due`.
   Touches: `workers/tasks/sync.py`

96. Enqueue the release in `mark_paid()` in `domains/orders/service.py`
   Problem: Without an event, only a scan can find orders when their hold ends.
   Fix: In the same transaction as the PAID transition write an outbox row `fulfillment.release_order` with `run_at = fulfillment_release_at`, payload `{order_id}` and dedupe key `order:{id}:release` (never kick the broker before commit), so a rolled-back payment never schedules a release.
   Touches: `domains/orders/service.py: mark_paid()`

97. Register `fulfillment.release_order` in `_TASKS` in `workers/tasks/relay.py` and in `_LOCAL` and the dispatch in `workers/runner.py`
   Problem: The outbox relay and the route-mode runner only run task names they know.
   Fix: Add the name to both; the route-mode runner calls `run_release_order(**payload)`.
   Touches: `workers/tasks/relay.py`, `workers/runner.py`

98. Schedule the `release_held_orders` backstop every 15 minutes in `workers/scheduler.py: main()`
   Problem: The per-order task can be lost (Redis flush, relay outage), and the constraints forbid relying on one signal.
   Fix: `schedule_by_cron(source, '*/15 * * * *')`; comment names the serverless mirror and that the primary path is the per-order task.
   Touches: `workers/scheduler.py`

99. Add route `POST /internal/sync/release-held-orders` in `domains/ops/router.py`
   Problem: Serverless mode has no scheduler for the backstop.
   Fix: Copy `pull_reconcile_payments`: `_require_pull_secret`, call `run_release_held_orders(db)`; document a 15-minute external cron (the per-order tasks ride the existing `/internal/tasks/pull`, which must be hit at least every minute for a 60-minute hold to end on time).
   Touches: `domains/ops/router.py`

100. Give held orders their own state and surface failed automatic releases in `review_queue()` in `domains/admin/service.py`
   Problem: The queue lists every `PAID` order without a fulfillment as `paid_unrouted` ("paid but never routed"), so every order inside its hold would be flagged as a problem, and an order the automatic release gave up on is not visible at all.
   Fix: Orders with `fulfillment_release_at` in the future are excluded from `paid_unrouted` and shown as `held` with the release time; `paid_unrouted` applies to orders past their release time or with no release time; dead letters `fulfillment.auto_release` and `fulfillment.auto_release_ambiguous` and `shipping.underquoted` appear as queue items with the order id.
   Touches: `domains/admin/service.py: review_queue()`, `domains/admin/schemas.py`

101. Compare Printify's charged shipping with the quote in `fulfillment.service.route()` and store both
   Problem: Without a comparison the shipping rule's assumptions about mixed carts are never tested against reality, and an under-quote loses money silently.
   Fix: After the immediate `adapter.get_order`, read `raw['total_shipping']` (cents, documented on the order resource); store it with the quoted profile amount in `Fulfillment.raw['shipping']`; when Printify charged more than the profile amount, `ops_service.record_failure('shipping.underquoted', order_id, ...)`.
   Touches: `domains/fulfillment/service.py: route()`

#### Phase 8: Emails

102. Move `enqueue_order_confirmation` from `checkout()` to `mark_paid()` in `domains/orders/service.py`
   Problem: The "order confirmed" email is sent at checkout, before payment, and says the order will route shortly.
   Fix: Delete the call (and the customer lookup) in `checkout`; enqueue after the `PAID` transition, same dedupe key `order:{id}:confirmation`, same transaction as the status change.
   Touches: `domains/orders/service.py`

103. Add `currency`, `release_at` and `hold_minutes` parameters to `enqueue_order_confirmation()` and format the total with `format_money`
   Problem: The email shows `str(total_minor)` such as "2500" instead of "$25.00" and has no hold information.
   Fix: Pass formatted total, ISO release time and minutes in the render context.
   Touches: `workers/dispatch.py: enqueue_order_confirmation()`

104. Replace the `order_confirmation` branch of `render()` with `_render_order_confirmation()` in `shared/notify_templates.py`
   Problem: The text promises routing "shortly" and never tells the customer about the hold or how to cancel.
   Fix: Subject "Payment received for order X"; body states the order is held for N minutes until a stated time, can be cancelled from the account until then, and cannot after it goes to print; HTML-escaped, reuses `_PAGE` and `_row`, plain-text twin included.
   Touches: `shared/notify_templates.py`

105. Add `enqueue_order_shipped()` in `workers/dispatch.py` and call it from `apply_update()` on the first transition to `SHIPPED`
   Problem: The `order_shipped` template exists but nothing sends it.
   Fix: Dedupe key `order:{id}:shipped`; fire only when the previous status was not `SHIPPED`; look up recipient via a new `orders.service.customer_contact()`; context carries carrier, tracking number and URL.
   Touches: `workers/dispatch.py`, `domains/fulfillment/service.py: apply_update()`, `domains/orders/service.py`

106. Replace the `order_shipped` branch with `_render_order_shipped()` in `shared/notify_templates.py`
   Problem: The current text is a bare paragraph with no tracking link.
   Fix: Render a tracking button only when the URL scheme is `http` or `https`, escape all values, include the number as plain text.
   Touches: `shared/notify_templates.py`

107. Add `enqueue_order_delivered()` in `workers/dispatch.py` and call it from `apply_update()` on `DELIVERED`
   Problem: The `order_delivered` template is never sent.
   Fix: Dedupe key `order:{id}:delivered`.
   Touches: `workers/dispatch.py`, `domains/fulfillment/service.py: apply_update()`

108. Add `enqueue_order_cancelled()` in `workers/dispatch.py`, call it from `cancel()`, and correct the `order_cancelled` wording
   Problem: The template says "Refunds land within 5-10 days" but a refund of a paid cancellation previously needed admin approval and now starts automatically.
   Fix: Send on cancel with dedupe key `order:{id}:cancelled`; for a paid order the text says the order had not gone to print, the full payment is being refunded automatically, and card refunds can take 3 to 15 days (the same wording the credit note email uses); unpaid orders get a plain cancellation.
   Touches: `workers/dispatch.py`, `domains/orders/service.py: cancel()`, `shared/notify_templates.py`

109. Remove the unused `order_refunded` template from `TEMPLATES` and the `else` branch in `render()`
   Problem: Refund emails use `refund_approved` and `refund_declined`; `order_refunded` is dead and its fallthrough branch hides typos in template names.
   Fix: Delete the name and branch so an unknown name raises.
   Touches: `shared/notify_templates.py`

110. Attach a customer-safe fulfillment summary (`status`, `carrier`, `tracking_number`, `tracking_url`) to `get_order` and `list_orders` responses
   Problem: Tracking lives only on `/fulfillment/orders/{id}`, so the order page needs a second call and the list page cannot show it.
   Fix: Add `FulfillmentSummary` and `fulfillment: FulfillmentSummary | None` to `OrderResponse`; add `fulfillment.repository.list_for_orders(db, ids)` and compose it in `orders.router` with a lazy import (keeps module-load edges acyclic).
   Touches: `domains/orders/schemas.py`, `domains/orders/router.py`, `domains/fulfillment/repository.py`

#### Phase 9: Currency switch-on and error copy (after every dependency)

111. Replace `SUPPORTED_CURRENCIES = frozenset({'USD'})` with `{'USD', 'EUR', 'GBP', 'NGN'}` in `core/config.py`
   Problem: Only USD is accepted.
   Fix: Change the set and its comment. Gate: an admin has set a fresh rate for each of EUR, GBP and NGN (#31), the shipping profile parser has been verified against a real authenticated call (#140), and every active product has fresh shipping profiles (#40).
   Touches: `core/config.py`

112. Strip the `Value error, ` prefix from messages in `validation_error_handler()` in `core/errors.py`
   Problem: The comment in the handler says the prefix is stripped, but the code never does, so UI copy shows "Value error, ...".
   Fix: Remove the prefix when building each `message`; keep `type` untouched as the stable code.
   Touches: `core/errors.py: validation_error_handler()`

#### Phase 10: Docs and stale comments (last)

113. Update `docs/api/orders.md`
   Problem: Frontend is not told about the hold, the automatic refund, the new cart and quote routes, the checkout changes or the new codes.
   Fix: Add: hold rules and `fulfillment_release_at`; a "what to show after checkout" section (payment received, countdown, cancel button until release with the promise of an automatic full refund and the 3 to 15 day card timing, no cancel after); cart routes with `?currency=`; `POST /orders/quote` (shipping label, `production_days`, 503 `shipping_unavailable`, 422 `destination_not_served`); checkout one-of destination and `expected_total_minor`; the frozen `fx` in the breakdown; new codes `price_changed`, `order_in_production`, `phone_required`, `currency_unavailable`, `variant_unavailable.meta.reason`; correct the line "Cancel allowed pre-route only" and the cancel route row (a paid order now refunds automatically).
   Touches: `docs/api/orders.md`

114. Update `docs/api/customers.md`
   Problem: Docs show optional phone, `^[A-Z]{2}$` country and no onboarding.
   Fix: Document required E.164 phone, `preferred_currency`, onboarding route and status, country, postal and province rules, the `meta.errors[].type` codes the UI should key on.
   Touches: `docs/api/customers.md`

115. Create `docs/api/meta.md`
   Problem: The new countries and currencies endpoints have no contract document.
   Fix: Document both routes, response shapes, caching, and how to build the address form and the currency switcher from them.
   Touches: `docs/api/meta.md` (new)

116. Update `docs/api/catalog.md`
   Problem: Currency query, derived prices and availability fields are undocumented.
   Fix: Document `?currency=`, that non-USD prices are derived and rounded up, `compare_at_minor`, `available`, `unavailable_reason` including `currency_unavailable`, and `price_from_minor`.
   Touches: `docs/api/catalog.md`

117. Update `docs/api/admin.md`
   Problem: Customer read, PII access logging, currency rates and early release are undocumented.
   Fix: Document `GET /admin/customers`, `GET /admin/customers/{id}` (phone disclosure is logged), `PUT` and `GET /admin/currency-rates` (reason, confirmation, 25% guard, staleness), and `confirm_early_release` on the fulfillment route.
   Touches: `docs/api/admin.md`, `docs/api/fulfillment.md`

118. Update `docs/api/payments.md` and `docs/api/ops.md`
   Problem: Currencies, the automatic refund exception and the new sweeps are undocumented.
   Fix: payments.md: supported currencies, order currency locked at checkout, the automatic refund on cancellation before production (conditions, actor `system:hold-cancel`, what the customer sees); ops.md: `POST /internal/sync/release-held-orders` (15-minute backstop), `POST /internal/sync/printify-shipping` (daily), and that `/internal/tasks/pull` must be hit at least once a minute for holds to end on time.
   Touches: `docs/api/payments.md`, `docs/api/ops.md`

119. Update `docs/api/README.md`
   Problem: Domain table and deployment notes miss `meta`, the env vars and the new crons.
   Fix: Add the meta row, `ORDER_HOLD_MINUTES`, `PII_ENCRYPTION_KEYS` (rotation procedure), `FX_MAX_AGE_HOURS`, `SHIPPING_MARKUP_PERCENT` (default 20), `SHIPPING_MAX_AGE_HOURS`, `FREE_SHIPPING_AT_USD_MINOR`, the 15-minute backstop and daily shipping sync crons, the once-a-minute `/internal/tasks/pull` requirement, and a changelog entry listing every contract change in this plan.
   Touches: `docs/api/README.md`

120. Correct the module docstrings of `domains/orders/service.py` and `domains/orders/router.py`
   Problem: They describe a checkout that sends the confirmation and has no quote or hold.
   Fix: Update the text to the new flow; keep existing comments about idempotency and repricing.
   Touches: `domains/orders/service.py`, `domains/orders/router.py`

121. Correct the module docstring and the shipping-method comment in `domains/fulfillment/service.py`
   Problem: "Money gate" no longer tells the whole story (hold gate added).
   Fix: Describe both gates and the auto-release actor.
   Touches: `domains/fulfillment/service.py`

122. Add the automatic-refund exception to the "Money rules" docstring of `domains/payments/service.py`
   Problem: The module docstring says refunds are only asynchronous admin decisions; a future reader would treat the automatic refund as a bug.
   Fix: Add one bullet naming the exception, its single caller and its conditions; keep every existing bullet.
   Touches: `domains/payments/service.py`

123. Correct the USD-only text in `core/config.py`, `domains/orders/pricing.py` and `domains/payments/flutterwave/provider.py` (line 1), and the flat-shipping text in `pricing.py`
   Problem: Comments still say USD only and describe a flat shipping table that no longer exists.
   Fix: Replace with the supported set, where derived prices come from, and that shipping is the provider's quote.
   Touches: `core/config.py`, `domains/orders/pricing.py`, `domains/payments/flutterwave/provider.py`

### Verification Tasks (23)

124. Verify `fulfillment_release_at` is set on every path to PAID and never reset
   Check: Webhook, 3DS return and reconcile sweep all reach `payments._confirm` then `orders.mark_paid`; a replayed confirm hits the early return (`payment.status in _PAID_STATES`) and cannot call `mark_paid` again; #85 only writes when the column is NULL.
   Method: Trace `apply_charge_event`, `continue_authorization`, `reconcile` into `_confirm`; read `_transition` for the PAID case.

125. Verify `fulfillment.service.route` has no caller that skips the hold
   Check: Only the admin route and `release_due` call it; both pass an actor string that matches `check_actor`; no worker, webhook or payment code imports it.
   Method: `grep -rn 'fulfillment_service.route\|service.route('` across `domains` and `workers`; read #93.

126. Verify lock order cannot deadlock between cancel, route, payments and the sweep
   Check: Every path takes the order row first, then payment, then ledger rows (the order documented in `payments._lock_payment`); #87 and #92 follow it; `request_refund_for_cancellation` runs after the order lock inside `cancel`.
   Method: Read the three functions and list the lock sequence for each.

127. Verify holding the order row lock across the provider HTTP call is bounded
   Check: Adapter calls have a finite timeout (`TIMEOUT` in `fulfillment/adapters/http.py`); `release_due` uses `limit` small enough that one slow provider cannot hold more than a few rows; `SKIP LOCKED` keeps other workers moving.
   Method: Read `adapters/http.py` and the batch size chosen in #94.

128. Verify `ORDER_HOLD_MINUTES=0` means immediate eligibility, not disabled routing
   Check: With 0, `fulfillment_release_at = now`, the next sweep routes it, the email text omits the countdown wording.
   Method: Read #1, #85, #104 branches for 0.

129. Verify no query filters or sorts on an encrypted column and no log line prints a phone
   Check: No `where(Customer.phone == ...)` or `ILIKE` on phone; `grep -rn 'phone'` in `log.` calls, f-strings and exception messages shows no value interpolation; Sentry keys cover phone (#10).
   Method: Repo-wide grep for `phone` in `domains`, `workers`, `core`.

130. Verify every reader of `shipping_address` uses `phone_enc` correctly
   Check: `fulfillment.route`, `customer_view`, admin order responses, invoices and `billing` do not read `shipping_address['phone']`; legacy rows are migrated by #25.
   Method: `grep -rn "shipping_address" domains workers shared`.

131. Verify every `is_sellable` caller passes the rate and agrees with the storefront
   Check: Callers: `orders/service.py` (add_item, checkout, cart_view), `printify_sync.present_public`, `catalog/service.py` publish gate, `collection_rules.py`; each passes the `FxRate` or intentionally uses the USD base.
   Method: `grep -rn 'is_sellable\|unavailable_reason' domains`; read each call site after #33 and #34.

132. Verify geo and phone errors reach the UI as stable codes with a `field`
   Check: 422 body has `error.field` set to the offending input (for example `shipping_address.postal_code`) and `meta.errors[].type` equal to `unsupported_country`, `invalid_postal_code`, `province_required`, `invalid_province` or `invalid_phone`.
   Method: Read #58, #59, #112 and `validation_error_handler` output shape.

133. Verify customer order JSON exposes no internal field
   Check: `OrderResponse` for customers contains no `provider`, `provider_rationale`, `phone_enc`, `cost_minor`, `cost_currency`, admin identities; `price_breakdown` is the allowlisted shape.
   Method: Read #84, #81, `customer_view`, and `OrderItemResponse` fields.

134. Verify admin PII access is authenticated, logged first and unreachable by customers
   Check: Both admin customer routes use `require_admin`; the access log insert precedes the response in the same transaction; a customer token gets 403.
   Method: Read #65 and `core.dependencies.require_admin`.

135. Verify email timing, dedupe and escaping
   Check: Confirmation is enqueued only in `mark_paid`; each template uses a distinct dedupe key; user content passes through `html.escape`; tracking URLs are scheme-checked; outbox rows are written inside the business transaction.
   Method: Read #102 to #108 and `ops_service.enqueue` callers.

136. Verify currency flows end to end with no USD assumption left
   Check: Checkout locks `order.currency` and freezes the rate in the breakdown; `payments.initiate` charges that currency; the Flutterwave provider converts with the same exponent table; billing invoice and credit note carry currency; `grep -rn '"USD"'` shows only the base-price, cost and default sites.
   Method: Trace #78, `payments.service.initiate`, `flutterwave/provider.py`, `billing/service.py`.

137. Verify `convert_usd_minor` is the only conversion site and uses Decimal
   Check: No `float` arithmetic on money in `shared/fx.py`, `orders`, `catalog`; `grep -rn 'per_usd'` shows only the conversion, the repository, the admin route and the breakdown snapshot; a displayed unit price times quantity equals the line total.
   Method: Read #28, #47, #34 and grep.

138. Verify the automatic refund exception is as narrow as claimed
   Check: `auto_refund_for_cancellation` has exactly one caller (`orders.cancel`), is reached only when the order was `PAID` under the lock, refunds at most the remaining payment, uses the idempotency key of the refund transaction, and no router exposes it; admin approval paths are unchanged.
   Method: `grep -rn 'auto_refund_for_cancellation'`; read #90, #91.

139. Verify the request path never calls a provider for shipping and never guesses a fee
   Check: `quote` and `checkout` read only `provider_shipping_profiles`; no adapter call is reachable from `build_quote`; missing or stale profiles raise `ShippingUnavailableError`; there is no default shipping amount anywhere; the stored rule string and the percentage used are in the internal breakdown.
   Method: Trace #73, #39, #76; grep for `adapter` in `domains/orders`.

140. Verify the shipping profile parser and the order shipping field against a real call before go-live
   Check: #36 was written from the official reference (`GET /v1/catalog/blueprints/{id}/print_providers/{id}/shipping.json`, profiles with `variant_ids`, `first_item`, `additional_items`, `countries`, `handling_time`); this environment has no Printify token and the endpoint answers 401. Still required: one authenticated call saved redacted under `tests/fixtures/providers/`, one real order in the Printify sandbox shop to confirm the line shapes from the shipped fix and that `total_shipping` is present on the order response read by #101.
   Method: Run the calls with the store token, save the bodies, and diff them against the parser fixtures used by #182.

141. Verify the release has an event path and a backstop and that neither can double-route
   Check: The per-order task and the 15-minute sweep both call the same locked single-order path; a second run on a routed or cancelled order is a no-op; the outbox row is written in the payment transaction and deduped by order id.
   Method: Read #96, #95, #94, #98.

142. Verify new tables are registered for migration autogeneration
   Check: `CurrencyRate`, `CurrencyRateChange`, `CustomerAccessLog` and `ProviderShippingProfile` live in modules already imported by `alembic/env.py`; `alembic check` shows no drift.
   Method: Read `alembic/env.py` module list; run `alembic check` after the new revisions.

143. Verify invoices and credit notes match non-USD orders to the minor unit
   Check: `billing.issue_invoice` totals equal `order.total_minor`; line, shipping and tax amounts come from the frozen breakdown (already converted), not recomputed; credit-note pro-rata tax keeps working at exponent 2 for EUR, GBP and NGN.
   Method: Read `billing/service.py` `issue_invoice` and `issue_credit_note` against #47.

144. Verify the migration chain
   Check: One head; chain starts at `f7c2b9d41e68`; each revision has a working downgrade (the PII one documented as needing keys); no revision imports app models; partial indexes work on SQLite and Postgres.
   Method: `alembic heads`, read each revision.

145. Verify every new route has a rate limit and ownership scope
   Check: All customer routes use `@limit` and the token subject; cart and order lookups include `customer_id`; admin routes use `require_admin`; the public `meta` route is limited.
   Method: Read every route added by #68, #75, #57, #62, #64.

146. Verify docs match routes and codes
   Check: Every route and error code added in Phases 4 to 8 appears once in `docs/api`, with identical names and status codes; the "what to show after checkout" section matches #86.
   Method: Compare router decorators and `AppError` codes against the docs.

### Validation Tasks (51)

147. Run: pay an order and read it back to validate the hold is recorded
   Input: Test provider order; `ORDER_HOLD_MINUTES=60`; pay; `GET /orders/{id}` as the owner.
   Expected: `fulfillment_release_at` is within 2 seconds of paid time plus 60 minutes; events include `production_hold_until`; admin and customer views agree.
   Validates: #1, #12, #85, #86

148. Run: confirm the same charge twice to validate the release time is not reset
   Input: Call `apply_charge_event` twice for one payment (duplicate webhook).
   Expected: `fulfillment_release_at` identical after both; one confirmation email enqueued; one `paid` event.
   Validates: #85, #102

149. Run: `ORDER_HOLD_MINUTES=0` to validate immediate release
   Input: Env 0; pay; call `release_due(now=paid_at)`.
   Expected: Order routes on the first sweep.
   Validates: #1, #94

150. Seed a paid order with NULL release time to validate legacy orders are never auto-released
   Input: Insert PAID order without release time; call `release_due` far in the future.
   Expected: Nothing is routed; the order stays PAID until an admin routes it.
   Validates: #12, #22, #94

151. Call the admin route before release to validate explicit-intent bypass
   Input: `POST /fulfillment/orders/{id}/route` without then with `?confirm_early_release=true`; also with a customer token.
   Expected: Without flag 409 `hold_active` and `meta.release_at`; with flag 201 and a ledger entry `hold_bypassed_by`; customer token 403.
   Validates: #93, #125

152. Cancel inside the hold to validate the automatic refund
   Input: Paid order, cancel at +10 minutes, test provider, adapter call counter attached, then `release_due` at +61 minutes.
   Expected: Order `cancelled`; one refund transaction for the full amount reaches `succeeded`; payment `refunded`; credit note issued; `refund_approved` and cancellation emails once each; adapter `create_order` call count 0; `release_due` routes nothing; no admin action needed.
   Validates: #87, #89, #90, #91, #94, #108

153. Make the refund provider fail during cancel to validate the cancel still succeeds
   Input: Paid order; scripted PSP raises a transport error on refund; cancel; then run the payments reconcile.
   Expected: Cancel returns 200 with status `cancelled`; refund transaction stays `initiated`; adjustment `refund_pending_provider` recorded; after reconcile exactly one refund succeeds and none is duplicated.
   Validates: #91, #90

154. Cancel with an open customer refund request to validate it is closed
   Input: Paid order with a `requested` refund request for the full amount; cancel.
   Expected: Request becomes `cancelled`; exactly one refund of the full amount runs; no second request or refund.
   Validates: #89, #90

155. Cancel twice to validate a single refund
   Input: Cancel a paid order, then cancel again with the same token.
   Expected: Second call 409 `illegal_transition`; still one refund transaction.
   Validates: #91, #88

156. Cancel after release to validate the distinct error
   Input: Release the order, then `POST /orders/{id}/cancel`.
   Expected: 409 with code `order_in_production`.
   Validates: #88

157. Run on Postgres: concurrent cancel and `release_due` to validate the lock
   Input: Two tasks started together on a due order (`PAINT_TEST_DB_URL`, pattern of `test_catalog_concurrency_pg.py`), repeated 25 times.
   Expected: Exactly one wins each round; never a fulfillment row for a cancelled order; no deadlock.
   Validates: #87, #92, #126

158. Seed an open refund request and an open payment review to validate they block release
   Input: Paid due order with a `REQUESTED` refund request; second order with an `OPEN` review.
   Expected: Neither is routed; both reported as skipped.
   Validates: #94

159. Run checkout then payment to validate email timing and content
   Input: Checkout only, then pay, with `TestNotifier`.
   Expected: No email after checkout; exactly one after payment with subject "Payment received for order ...", total like "$25.00", the release time and 60 minutes; payment replay adds none.
   Validates: #102, #103, #104

160. Drive fulfillment updates to validate shipped and delivered emails
   Input: `apply_update` with `shipped` twice, then `delivered`; one update with a `javascript:` tracking URL.
   Expected: One shipped email, one delivered email; the unsafe URL renders no link.
   Validates: #105, #106, #107

161. Register with mixed case to validate email normalization
   Input: Register `Jane@Example.com`, then `jane@example.com`, then login with `JANE@EXAMPLE.COM`.
   Expected: Second register 409 `email_taken`; login 200; stored email lowercase.
   Validates: #51, #23

162. Run the email migration on duplicate-case data to validate it aborts safely
   Input: Seed `A@x.com` and `a@x.com` at the previous revision; `alembic upgrade head`.
   Expected: Upgrade aborts with a message listing the duplicate group and changes no rows.
   Validates: #23

163. Register with phone boundary values to validate E.164 rules
   Input: Omitted, empty, `+1234567` (7 digits), `+12345678` (8), `+123456789012345` (15), `+1234567890123456` (16), `0123456789`, `+1 (415) 555-0100`, `+abc`.
   Expected: Omitted, empty, 7, 16, leading zero, letters rejected with `field=phone` and type `invalid_phone`; 8, 15 and the formatted number accepted and stored canonical.
   Validates: #9, #52

164. Read raw database rows to validate encryption at rest
   Input: Register, add an address, place an order; raw SQL select of phone columns and `orders.shipping_address`.
   Expected: Values start with `v1:`; the API returns plaintext to the owner; `Fulfillment.raw` contains no phone.
   Validates: #2, #4, #15, #16, #80, #82

165. Rotate keys to validate decryption continuity and boot guard
   Input: Encrypt with `k1`; set `PII_ENCRYPTION_KEYS=k2:...,k1:...`; read old rows; write new rows; separately boot with `ENV=production` and no key.
   Expected: Old rows decrypt, new rows carry `k2`; boot fails closed with `ConfigError`.
   Validates: #2, #3

166. Call admin customer routes to validate disclosure and logging
   Input: Admin token and customer token on list and detail.
   Expected: List shows masked phone; detail shows full phone and inserts one `CustomerAccessLog` row per call; customer token 403.
   Validates: #64, #65, #18

167. Submit countries to validate the registry
   Input: `us`, `US`, `ZZ`, `USA`, `U1`, empty, `" gb "`, and each blocked code (`RU`, `CU`, `UA`, `EC`).
   Expected: `us`, `US`, `gb` accepted and stored uppercase; `ZZ`, `USA`, `U1`, empty and the blocked codes rejected with type `unsupported_country` and `field=country`.
   Validates: #6, #58

168. Submit postal and province combinations to validate per-country rules
   Input: US `90210`, `9021`, `90210-1234`; US without province; US province `ZZ`; GB `SW1A 1AA`; NG `100001`; CA `K1A 0B1`; PATCH an existing US address to `GB`.
   Expected: Valid ones pass; invalid ones return the right type with the correct `field`; the PATCH is rejected because the stored postal code no longer matches.
   Validates: #59, #60

169. Call `GET /meta/countries` to validate shape and caching
   Input: Anonymous GET twice.
   Expected: 200 with the registry rows, `Cache-Control: public, max-age=3600`, every code accepted by address validation and nothing else.
   Validates: #62

170. Run the onboarding flow to validate status and idempotency
   Input: Register, `GET /me`, `POST /me/onboarding` twice with the same body.
   Expected: Before: complete false; after: true; second call creates no second address and leaves one default.
   Validates: #56, #57

171. Check out with inline and saved addresses to validate destination rules
   Input: Saved only; inline only; both; neither; inline with `save_address`; no account phone and inline without phone.
   Expected: Saved and inline succeed; both and neither 422; save persists one address; missing phone 409 `phone_required`; snapshot holds `phone_enc`.
   Validates: #77, #78, #80

172. Compare quote to checkout across generated carts to validate they cannot drift
   Input: 20 seeded carts (1 to 5 lines, 4 countries, free-shipping threshold edges); call quote then checkout.
   Expected: Totals, shipping, tax identical; quote leaves row counts unchanged; quote exposes no provider fields.
   Validates: #73, #74, #75

173. Send a stale `expected_total_minor` to validate the guard
   Input: Quote, change a variant price, checkout with the old total; then with the new one.
   Expected: First 409 `price_changed` with the new total in `meta` and no order or cart change; second 201.
   Validates: #79

174. Exercise the cart to validate get-or-create, edit and availability
   Input: `POST /carts` twice; PATCH and DELETE items; mark a variant `provider_available=false`; GET cart; add it; checkout.
   Expected: Same cart id both times; edits apply; GET shows `available=false` with `unavailable_reason`; add is 409 `variant_unavailable` with `meta.reason`; checkout 409 and the cart stays ACTIVE.
   Validates: #67, #68, #69, #70, #71, #72, #66

175. Run on Postgres: concurrent cart creation to validate the unique index
   Input: Ten concurrent `POST /carts` for one customer.
   Expected: One active cart row; all calls return that id.
   Validates: #14, #67

176. Run EUR, GBP and NGN checkouts end to end to validate multi-currency
   Input: Rates EUR 0.92 step 50 and NGN 1500 step 10000, none for GBP; customer preference NGN; checkout without currency; checkout in EUR; checkout in GBP; `JPY`; pay with the test provider; read the invoice.
   Expected: NGN order uses derived NGN prices, converted shipping and the NGN symbol on payment and invoice; each line total equals displayed unit times quantity; the breakdown holds the frozen `fx`; GBP 409 `currency_unavailable`; `JPY` 422 `unsupported_currency`; all amounts are integers with exponent 2.
   Validates: #5, #34, #47, #78, #55, #111

177. Compute shipping from stored profiles to validate the rule
   Input: Profiles: US first 400 additional 200; REST_OF_THE_WORLD first 900 additional 500; two blueprints on one cart. Carts: 1 unit US; 3 units US; 1 unit in a country only REST_OF_THE_WORLD covers; two groups; a country no profile covers; profiles missing; profiles older than `SHIPPING_MAX_AGE_HOURS`.
   Expected: 400; 800; 900; sum of each group's own rate; `DestinationNotServedError`; `ShippingUnavailableError`; `ShippingUnavailableError`; identical inputs always give identical output and a rule string.
   Validates: #39, #38, #21

178. Price a cart with the default 20 percent to validate markup, conversion and free shipping
   Input: Profile amount 500 USD minor; default env; then `SHIPPING_MARKUP_PERCENT=0`, `12.5`; a profile amount of 501; the same cart in EUR; `FREE_SHIPPING_AT_USD_MINOR` 0 then 5000 with subtotals just below and at the threshold; bad values `-1`, `100.5`, `abc`.
   Expected: Default gives 600; 0 gives 500; 12.5 gives 563 (rounded up); 501 at 20 percent gives 602; EUR shipping is the converted, rounded-up amount; free shipping off by default and applies at and above the USD threshold only, regardless of currency rounding; bad values raise `ConfigError` at startup.
   Validates: #44, #46, #47, #48

179. Read quote and order JSON to validate the markup is not exposed
   Input: Quote and `GET /orders/{id}` as customer and as admin.
   Expected: Customer JSON shows only `shipping_minor` and `shipping_label`; no profile amount, percentage, provider or rule string; the admin view holds the internal `shipping_quote` with all of them.
   Validates: #45, #84

180. Make shipping unpriceable to validate the error contract
   Input: Delete a product's profiles; then set them older than the limit; then use a country no profile covers; call quote and checkout.
   Expected: 503 `shipping_unavailable` on both for the first two, with no order created, the cart still active and an operator alert recorded; 422 `destination_not_served` with the country field for the third.
   Validates: #76, #35, #139

181. Run the shipping sync with a faked adapter to validate bounds and failure handling
   Input: Three `(blueprint, print provider)` pairs, limit 2; one pair raising; one raising `ProviderRateLimited`; then rerun.
   Expected: At most 2 fetched per run, oldest first; the failing pair is dead-lettered and the others still stored; rate limiting stops the batch without dead-lettering; a replace is atomic (a failed fetch leaves the old rows); the import of a new product enqueues exactly one sync.
   Validates: #40, #37, #43, #41

182. Parse the official example to validate the Printify shipping profile parser
   Input: The documented response (handling_time, two profiles including REST_OF_THE_WORLD) and variants with a non-USD currency, missing `profiles`, and a 429.
   Expected: Profiles parsed with cents as integers; non-USD rejected; malformed bodies raise a provider error and store nothing; 429 raises `ProviderRateLimited`.
   Validates: #36

183. Route an order whose provider shipping exceeds the quote to validate the alert
   Input: Fake adapter returns `total_shipping` above, equal to and below the profile amount.
   Expected: Above: `shipping.underquoted` dead letter and an admin queue item; equal or below: none; both amounts stored in `Fulfillment.raw['shipping']`.
   Validates: #101, #100

184. Run the per-order release at 59 and 61 minutes to validate the boundary
   Input: Order paid at T; run `run_release_order` with the clock at T+59m, T+61m, T+61m again; run the backstop sweep afterwards.
   Expected: First run does nothing, second routes exactly one fulfillment (status `routed`), third and the sweep do nothing.
   Validates: #95, #94, #93, #96

185. Pay and cancel to validate the scheduled release is atomic with the payment
   Input: Pay an order; read the outbox; separately roll back a payment confirmation; cancel a paid order and run its release row.
   Expected: One `fulfillment.release_order` row with `run_at` equal to the release time and dedupe key `order:{id}:release`; a rolled-back confirmation leaves no row; the cancelled order's row is a no-op.
   Validates: #96, #97, #87

186. Inject provider failures into the release to validate retry versus manual review
   Input: Adapter raises `MissingProviderRefsError`; then `ProviderRateLimited`; then a transport timeout after the request was sent; then 5xx.
   Expected: The first two keep the order PAID, no partial fulfillment, dead letter `attempts` increments and `fulfillment_release_at` moves 10 then 20 minutes (capped at 6 hours); the timeout and 5xx set `fulfillment_release_at` to NULL, record `auto_release_ambiguous` and are never retried by the sweep; none creates a second provider order.
   Validates: #94

187. Read the admin review queue during and after a hold to validate state legibility
   Input: A paid order at +10 minutes, at +61 minutes with release failing, and after routing.
   Expected: At +10 minutes it appears as `held` with its release time and not as `paid_unrouted`; at +61 with failure it appears as a failed release; after routing it is gone.
   Validates: #100

188. Call `POST /internal/sync/release-held-orders` and `/internal/sync/printify-shipping` to validate the serverless mirrors
   Input: No secret, wrong secret, correct secret; one due order; one stale pair.
   Expected: 503 if `TASK_PULL_SECRET` unset, 401 wrong, 200 and the work done with the right secret.
   Validates: #99, #42, #95

189. Convert boundary prices to validate rounding
   Input: USD 1999 minor at EUR 0.92 step 50; USD 1999 at NGN 1500 step 10000; USD 2500 at EUR 0.92 step 50; USD identity; USD 0; negative input; rate 0 and negative; step 0.
   Expected: 1999 to EUR 1850; 1999 to NGN 3000000; 2500 to EUR 2300; USD returns the input; 0 returns 0; negative input, non-positive rate and step 0 raise.
   Validates: #28

190. Call the rate route with bad and good bodies to validate its guards
   Input: Missing `reason`; `confirmed` false; USD; a 30% change without then with `allow_large_change`; a customer token; a valid change.
   Expected: First four rejected (422 or 409 as defined), USD rejected, large change accepted only with the flag, customer token 403, valid change stored with one `CurrencyRateChange` row naming the actor.
   Validates: #31, #32, #20

191. Age a rate past the limit to validate fail-closed pricing
   Input: Set a rate, advance the clock beyond `FX_MAX_AGE_HOURS`, then call storefront, add to cart, quote, checkout and `/meta/currencies`; then set a new rate; separately read an order created before the change.
   Expected: While stale: `available=false`, 409 `currency_unavailable`, `/meta/currencies` shows unavailable; after the new rate everything recovers; the earlier order keeps its frozen rate and total.
   Validates: #29, #33, #78, #63

192. Call `GET /meta/currencies` to validate availability flags
   Input: Anonymous GET with fresh, stale and missing rates.
   Expected: USD always available; each other currency available only with a fresh rate; `Cache-Control: public, max-age=60`.
   Validates: #63

193. Run the coverage script offline to validate its exit codes
   Input: Profile rows in the test database: one case where a shippable registry country is served by no active product, one with `REST_OF_THE_WORLD` covering everything.
   Expected: Exit 1 listing the country in the first case, exit 0 in the second; no network access is used.
   Validates: #8, #6, #7

194. Request storefront views per currency to validate derived prices
   Input: `?currency=EUR` with a fresh rate, `?currency=EUR` with a rate older than `FX_MAX_AGE_HOURS`, `?currency=XXX`, none.
   Expected: EUR shows converted `price_minor` and `compare_at_minor` and per-variant `available`; stale gives `available=false` with `currency_unavailable` and still 200; `XXX` 422 `unsupported_currency`; none behaves as USD; product-level `available` and `price_from_minor` present.
   Validates: #49, #50, #34, #29

195. Fetch an order after shipping to validate tracking in the order response
   Input: Route, ship with tracking, `GET /orders/{id}` and the list.
   Expected: Both include `fulfillment` with carrier, number and URL; other customers' orders unaffected.
   Validates: #110

196. Run migrations forward, backward and on legacy data to validate them
   Input: Empty Postgres: `alembic upgrade head`; database seeded at `f7c2b9d41e68` with plaintext phones, plaintext snapshots, multiple active carts and paid orders: upgrade; `alembic downgrade -1` repeatedly; `alembic check`.
   Expected: No errors; phones and snapshots encrypted; one active cart per customer; paid orders have NULL release time; `alembic check` reports no drift.
   Validates: #22, #23, #24, #25, #26, #27

197. Run the full suite on SQLite and Postgres and the linters
   Input: `ruff check .`, `ruff format --check .`, `pytest`, then `PAINT_TEST_DB_URL=postgresql+asyncpg://... pytest`.
   Expected: All green on both databases; no test skipped by this change.
   Validates: all fix tasks

---
Total: 123 fixes + 23 verifications + 51 validations = 197 tasks
