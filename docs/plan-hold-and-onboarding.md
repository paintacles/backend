# Paintacles Backend: Paid-Order Hold, Onboarding and Checkout Plan

Format: `plan-creator` (atomic tasks, then verification, then validation). Conventions as in `docs/plan.md`. Task numbers are stable references.

## Decisions this plan assumes

- **Hold:** a paid order waits 60 minutes before it goes to the print provider. The clock starts when payment is confirmed (`mark_paid`), not at checkout. `ORDER_HOLD_MINUTES` configures it (0 = no hold). The customer can cancel during the hold; after release they cannot. An admin can release early only with explicit confirmation, and that is ledgered.
- **Cancel inside the hold** keeps today's behaviour: a paid order opens a refund REQUEST that an admin approves. Nothing is auto-refunded (see open question 1).
- **Orders already paid before deploy** have no release time and are never auto-released; they stay manual.
- **Phone:** required at registration, E.164, AES-256-GCM at rest with a rotating key ring, copied into address and order snapshots in encrypted form, redacted from provider payloads, masked in admin lists, disclosed in full only on the admin detail route, and every disclosure is logged.
- **Currencies:** USD, EUR, GBP, NGN. Prices are explicit per-currency rows set by an admin; the system never converts at checkout. A variant with no row for a currency is simply not sellable in it. An admin-maintained rate table is used only for the below-cost margin guard.
- **Countries:** the allowed set is a static registry exposed by `GET /meta/countries`, so the UI and the server share one list.
- **Customer-facing order JSON** stops exposing the routing provider and its rationale.

## Open questions (the plan proceeds on the defaults above unless you decide otherwise)

1. Should a cancel inside the hold refund automatically instead of opening a request? (Recommended for a hold you advertise as free cancellation; it is a small follow-up, not in this plan.)
1. Per-currency admin-set prices (assumed) or prices derived from USD by an FX rate with rounding rules?
1. Finance values for shipping fees and the free-shipping threshold in EUR, GBP and NGN. The import-time guard in task #28 blocks the currency switch until they exist.
1. Does the Flutterwave account accept EUR, GBP and NGN cards, and what are the limits and fees per currency? The provider code is already currency-parametrised; the account is the unknown.
1. Which countries do you ship to? The registry needs the intersection of what Printify and Printful cover.

## Deferred (each needs its own plan)

- Provider shipping rates instead of the flat table (the Printify shipping quote contract must be verified against their docs first).
- Multi-package shipments (`Fulfillment` is one per order and the Printify adapter reads `shipments[0]`).
- Splitting an order across providers when no single provider covers every line.
- Reprint and replacement flow, customer photo evidence for defects, and address change after ordering.
- Discounts and promo codes, abandoned-cart and unpaid-order expiry, admin order list and reporting.
- Account deletion and data export (orders are `ON DELETE RESTRICT`, so deletion must anonymise in place).

## Task List: 97 problems → 148 tasks

### Fix Tasks (97)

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

6. Add the `COUNTRIES` registry with `normalize_country()`, `validate_postal()` and `validate_province()` in new `shared/geo.py`
   Problem: `country` accepts any two capital letters (`ZZ` passes), postal code is only length-checked, and province is never required even where providers reject orders without it.
   Fix: Static table per shippable country: name, postal regex, postal example, `province_required`, province codes where required (US, CA, AU at minimum). Functions raise `ValueError` carrying stable codes `unsupported_country`, `invalid_postal_code`, `province_required`, `invalid_province`. Normalization uppercases and strips before lookup so `us` becomes `US`.
   Touches: `shared/geo.py` (new)

7. Add `normalize_phone()` in new `shared/phone.py`
   Problem: Phone is free text up to 40 characters; providers and couriers need a dialable number.
   Fix: Strip spaces, dashes, dots and parentheses; require a leading `+` then 8 to 15 digits with first digit 1 to 9; return canonical `+<digits>`; raise `ValueError("invalid_phone")` otherwise.
   Touches: `shared/phone.py` (new)

8. Add `phone`, `phone_enc`, `line1`, `line2`, `postal_code` and `shipping_address` to `_SENSITIVE_KEYS` in `core/sentry.py`
   Problem: The scrubber filters card and credential keys only, so an address dict placed in `extra` or `contexts` would reach Sentry.
   Fix: Add the keys so `_walk` filters them.
   Touches: `core/sentry.py`

9. Add `ORDER_HOLD_MINUTES` and `PII_ENCRYPTION_KEYS` to `.env.example`
   Problem: New required settings would be undiscoverable.
   Fix: Add entries with the default and a one-line key generation command (`python -c "import os,base64;print('k1:'+base64.b64encode(os.urandom(32)).decode())"`).
   Touches: `.env.example`

#### Phase 2: Models

10. Add `Order.fulfillment_release_at` (`DateTime(timezone=True)`, nullable, indexed) in `domains/orders/models.py`
   Problem: Nothing records when a paid order may go to print, so no sweep can find held orders.
   Fix: Add the column; NULL means "not under an automatic hold" (legacy paid orders stay manual).
   Touches: `domains/orders/models.py: Order`

11. Add `OrderItem.cost_minor` (`Integer`, nullable) and `OrderItem.cost_currency` (`String(3)`, nullable) in `domains/orders/models.py`
   Problem: Provider cost is not frozen at sale time, so margin cannot be reported once the catalog changes.
   Fix: Add both columns, populated at checkout.
   Touches: `domains/orders/models.py: OrderItem`

12. Add partial unique index `uq_cart_one_active_per_customer` on `carts.customer_id` where `status = 'active'` in `Cart.__table_args__`
   Problem: `create_cart` creates a new active cart on every call, so returning customers cannot find their cart and orphans pile up.
   Fix: Declare the index with both `postgresql_where` and `sqlite_where` so the test database enforces it too.
   Touches: `domains/orders/models.py: Cart`

13. Replace `Customer.phone` (`String(40)`) with `EncryptedText` in `domains/customers/models.py`
   Problem: Account phone is stored in plaintext.
   Fix: Change the column type to `EncryptedText`, keep it nullable at the database level for legacy rows; the schema layer makes it mandatory for new rows.
   Touches: `domains/customers/models.py: Customer.phone`

14. Replace `Address.phone` (`String(40)`) with `EncryptedText` in `domains/customers/models.py`
   Problem: Address phone is stored in plaintext.
   Fix: Change the column type to `EncryptedText`.
   Touches: `domains/customers/models.py: Address.phone`

15. Add `Customer.preferred_currency` (`String(3)`, not null, default `USD`) in `domains/customers/models.py`
   Problem: There is no account preference for currency, so checkout cannot default to the customer's currency.
   Fix: Add the column.
   Touches: `domains/customers/models.py: Customer`

16. Add the append-only `CustomerAccessLog` model (`id`, `customer_id` FK `SET NULL` indexed, `admin_actor`, `field`, `created_at`) in `domains/customers/models.py`
   Problem: Nothing records which admin read which customer's decrypted PII.
   Fix: Add the model; no update or delete path is written for it.
   Touches: `domains/customers/models.py`

17. Add the `VariantPrice` model (`variant_id` FK cascade, `currency`, `price_minor`, `compare_at_minor`, unique `(variant_id, currency)`, check `price_minor >= 0`) and `Variant.prices` relationship in `domains/catalog/models.py`
   Problem: `Variant.price_minor` is one USD integer, so EUR, GBP and NGN cannot be priced.
   Fix: Add the table for non-USD prices; `Variant.price_minor` stays the USD base so existing code keeps working; a missing row means "not sellable in that currency", never an FX conversion.
   Touches: `domains/catalog/models.py`

18. Add `VariantPriceChange.currency` (`String(3)`, default `USD`) in `domains/catalog/models.py`
   Problem: The price-change trail cannot say which currency changed.
   Fix: Add the column.
   Touches: `domains/catalog/models.py: VariantPriceChange`

19. Add the `CurrencyRate` model (`currency` unique, `usd_per_unit` `Numeric(18,8)`, `updated_by`, `updated_at`) in `domains/catalog/models.py`
   Problem: The below-cost guard compares retail to provider cost, and provider cost is USD; non-USD prices need a rate for that comparison.
   Fix: Add the table. It is used only for the margin guard and reporting, never to compute a charge.
   Touches: `domains/catalog/models.py`

#### Phase 3: Migrations (single chain, parent `d4a8e6b19f03`)

20. Add an Alembic revision for the `orders` columns and the active-cart index
   Problem: The new order and cart columns have no schema path.
   Fix: Add `fulfillment_release_at` plus index, `order_items.cost_minor` and `cost_currency`; before creating `uq_cart_one_active_per_customer` mark every active cart except the newest per customer `abandoned`; downgrade drops all of it. Existing paid orders keep NULL release time on purpose.
   Touches: `alembic/versions/<new>_order_hold.py`

21. Add an Alembic revision that lowercases `customers.email` and creates unique index `uq_customers_email_lower`
   Problem: Emails are case-sensitive, so `Jane@x.com` and `jane@x.com` can both register.
   Fix: First select groups of `lower(email)` with count above 1 and abort with a message listing them (never auto-merge accounts), then update to lowercase and create the index.
   Touches: `alembic/versions/<new>_email_lower.py`

22. Add an Alembic revision for customer PII, preference and the access log
   Problem: Phone columns cannot hold ciphertext and existing phones are plaintext.
   Fix: Widen both phone columns to `Text`, add `preferred_currency`, create `customer_access_log`, then encrypt existing phones in batches of 500 using `core.crypto`, skipping values already starting `v1:` so reruns are safe. Downgrade decrypts and therefore needs the same keys.
   Touches: `alembic/versions/<new>_customer_pii.py`

23. Add an Alembic revision that rewrites `orders.shipping_address['phone']` to `phone_enc`
   Problem: Order address snapshots store the phone in plaintext JSON.
   Fix: In batches, set `phone_enc = encrypt_field(phone)` and remove the `phone` key; skip rows without a phone.
   Touches: `alembic/versions/<new>_order_snapshot_phone.py`

24. Add an Alembic revision creating `variant_prices` and `currency_rates` and adding `variant_price_changes.currency`
   Problem: The multi-currency tables have no schema path.
   Fix: Create both tables with their constraints and add the column with server default `USD` for existing rows. No backfill of `variant_prices`: USD stays on `variants.price_minor`.
   Touches: `alembic/versions/<new>_multi_currency.py`

#### Phase 4: Catalog rules, pricing tables and currency admin

25. Add `unavailable_reason(variant, product_status, currency)` in `domains/catalog/rules.py` and rebuild `is_sellable` on it
   Problem: Sellability is a boolean, so the cart and storefront cannot tell the customer why a variant is unavailable.
   Fix: Return `None` or one of `not_listed`, `retired`, `not_active`, `out_of_stock`, `not_priced` using the exact checks `is_sellable` has today; `is_sellable` becomes `unavailable_reason(...) is None`, so there is still one definition.
   Touches: `domains/catalog/rules.py`

26. Add `price_for(variant, currency)` in `domains/catalog/rules.py` and require it in `unavailable_reason`
   Problem: Price is read straight from `variant.price_minor`, which is USD only.
   Fix: USD returns `price_minor`; other currencies return the matching `VariantPrice.price_minor` or `None`; `None` or below 1 yields `not_priced`.
   Touches: `domains/catalog/rules.py`

27. Add `currency` and `rate` parameters to `is_below_cost()` in `domains/catalog/rules.py`
   Problem: The below-cost guard compares a possibly non-USD price to a USD cost.
   Fix: Convert the price to USD with `CurrencyRate.usd_per_unit`; with no rate return `False` (cannot say), matching today's unknown-cost behaviour.
   Touches: `domains/catalog/rules.py`

28. Replace `SHIPPING_FEES` and `FREE_SHIPPING_AT` with per-currency tables and add a `currency` parameter to `price()` in `domains/orders/pricing.py`
   Problem: Shipping fees and the free-shipping threshold are USD-scale integers; applying them to NGN or EUR would charge wrong amounts.
   Fix: `SHIPPING_FEES[currency][country]` and `FREE_SHIPPING_AT[currency]`; `price()` raises `UnsupportedCurrencyError` for a currency without tables; add an import-time assertion that every member of `SUPPORTED_CURRENCIES` has both tables, which blocks #86 until finance supplies the values.
   Touches: `domains/orders/pricing.py: price()`

29. Add a `currency` parameter to `present_public()` in `domains/catalog/printify_sync.py`
   Problem: The storefront view returns USD `price_minor` and `available` only, and has no product-level availability for list pages.
   Fix: Compute `price_minor` and `available` per currency through `rules.price_for` and `rules.unavailable_reason`; add `unavailable_reason` per variant, product-level `available` (any sellable variant) and `price_from_minor`.
   Touches: `domains/catalog/printify_sync.py: present_public()`

30. Add a validated `currency` query parameter to `get_product_storefront`, `get_product_by_slug`, `get_product` and `list_products` in `domains/catalog/router.py`
   Problem: The UI has no way to ask for a product in the customer's currency.
   Fix: Accept `?currency=EUR`, validate against `SUPPORTED_CURRENCIES` (422 `unsupported_currency`, `field=currency`), default `USD`, pass to `_view`.
   Touches: `domains/catalog/router.py`

31. Add route `PUT /catalog/variants/{variant_id}/prices/{currency}` with schema `VariantPriceSet` in `domains/catalog/router.py` and `schemas.py`
   Problem: There is no way to set a non-USD price.
   Fix: Admin-only; body `{price_minor, compare_at_minor?, reason?, confirmed, allow_below_cost}` (same fields `update_variant` takes); `currency` must be a supported non-USD code; returns the variant prices.
   Touches: `domains/catalog/router.py`, `domains/catalog/schemas.py`

32. Add `set_variant_price()` in `domains/catalog/service.py`
   Problem: Price edits must keep the audit trail and the below-cost guard that USD edits already have.
   Fix: Apply the same rules `update_variant` applies to USD: `PriceChangeUnconfirmedError` when the product is ACTIVE and `confirmed` or `reason` is missing, `BelowCostError` via `is_below_cost(variant, currency, rate)` unless `allow_below_cost`, `compare_at >= price`; then upsert the `VariantPrice` row and write a `VariantPriceChange` carrying `currency` (Python clock for `created_at`, as the USD path does).
   Touches: `domains/catalog/service.py`

33. Add route `DELETE /catalog/variants/{variant_id}/prices/{currency}` in `domains/catalog/router.py`
   Problem: A currency cannot be withdrawn from sale for one variant.
   Fix: Admin-only; deletes the row (variant becomes `not_priced` in that currency) and writes a trail row with `new_price_minor = 0`; USD is rejected with 409 because it is the base price.
   Touches: `domains/catalog/router.py`, `domains/catalog/service.py`

34. Add route `PUT /admin/currency-rates/{currency}` and `set_currency_rate()` in `domains/admin/router.py` and `service.py`
   Problem: `CurrencyRate` has no writer.
   Fix: Admin-only; body `{usd_per_unit}` positive Decimal; upsert with `updated_by` set from the admin actor; reject USD.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

#### Phase 5: Customers, onboarding and addresses

35. Add a lowercasing `field_validator('email')` to `RegisterRequest`, `LoginRequest` and `CustomerUpdate` in `domains/customers/schemas.py`
   Problem: Email comparisons are case-sensitive in `repository.get_by_email` and `email_taken`.
   Fix: Strip and lowercase in the schema so every downstream query already sees the canonical form.
   Touches: `domains/customers/schemas.py`

36. Add a required `phone` field normalized by `normalize_phone` to `RegisterRequest` in `domains/customers/schemas.py`
   Problem: Registration does not collect a phone, but couriers and the product require one.
   Fix: Required, validator converts `invalid_phone` into a `PydanticCustomError` with type `invalid_phone` so the UI receives a stable `meta.errors[].type`.
   Touches: `domains/customers/schemas.py: RegisterRequest`

37. Persist `phone` in `register()` in `domains/customers/service.py`
   Problem: The new field would be dropped.
   Fix: Pass `phone=data.phone` into `Customer(...)`.
   Touches: `domains/customers/service.py: register()`

38. Normalize `phone` and validate `preferred_currency` in `CustomerUpdate` and apply both in `update_profile()`
   Problem: Profile edits can set phone to any text and cannot clear-by-null into an invalid state; there is no preference edit.
   Fix: Phone optional in the patch but, when present, normalized and non-empty; reject explicit null; `preferred_currency` validated against `SUPPORTED_CURRENCIES`; `update_profile` assigns both.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: update_profile()`

39. Add `preferred_currency` to `RegisterRequest` (optional, default `USD`) and `CustomerResponse`
   Problem: The preference cannot be set at signup or read back.
   Fix: Add the field with the same validator; `register()` stores it.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: register()`

40. Add computed `onboarding` (`has_phone`, `has_address`, `complete`) to the profile response of `get_me` and `update_me`
   Problem: The frontend cannot tell whether the customer finished setup without several calls.
   Fix: Introduce `CustomerProfileResponse` extending `CustomerResponse`; `service.get_profile_summary()` returns the customer plus an address count; both routes use it.
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py`, `domains/customers/router.py`

41. Add route `POST /customers/me/onboarding` and `complete_onboarding()` in `domains/customers`
   Problem: Phone and first address are separate calls, so a half-finished setup is possible and replays create duplicate addresses.
   Fix: Body `{phone, address: AddressCreate}`; one transaction sets the phone and creates (or updates, if one exists) the default address; replay-safe; returns the profile response.
   Touches: `domains/customers/router.py`, `domains/customers/service.py`, `domains/customers/schemas.py`

42. Replace the `^[A-Z]{2}$` pattern on `country` in `AddressCreate` and `AddressUpdate` with a `mode='before'` validator using `geo.normalize_country`
   Problem: Any two capital letters pass, and lowercase is rejected instead of normalized.
   Fix: Normalize then look up; reject unknown codes with `PydanticCustomError('unsupported_country', ...)`.
   Touches: `domains/customers/schemas.py`

43. Add a `model_validator(mode='after')` to `AddressCreate` calling `validate_postal` and `validate_province`
   Problem: Postal code is only length-checked and province is never required.
   Fix: Raise custom errors typed `invalid_postal_code`, `province_required`, `invalid_province` with `loc` pointing at the offending field so the UI highlights it.
   Touches: `domains/customers/schemas.py: AddressCreate`

44. Re-validate the merged address in `update_address()` in `domains/customers/service.py`
   Problem: A PATCH of only `country` can leave an existing postal code or province invalid for the new country, and `AddressUpdate` validators cannot see stored values.
   Fix: After applying the patch run `geo` validation on the merged row; raise new `AddressInvalidError(field, code)` mapped in the router to 422 with `field` set.
   Touches: `domains/customers/service.py: update_address()`, `domains/customers/errors.py`, `domains/customers/router.py`

45. Default `Address.phone` to the account phone in `create_address()` and normalize it in `AddressCreate`/`AddressUpdate`
   Problem: Address phone is optional free text, but the courier needs one per destination.
   Fix: Normalize when present; when absent copy the customer's phone; if neither exists raise `PhoneRequiredError` (409 `phone_required`, `field=phone`).
   Touches: `domains/customers/schemas.py`, `domains/customers/service.py: create_address()`

46. Add domain `domains/meta` with route `GET /api/v1/meta/countries` and register it in `main.py`
   Problem: The UI has no authoritative list of allowed countries or postal and province rules, so it cannot validate before submit.
   Fix: Public, rate-limited, returns `[ {code, name, postal_example, postal_pattern, province_required, provinces?} ]` built from `COUNTRIES`, with `Cache-Control: public, max-age=3600`.
   Touches: `domains/meta/router.py` (new), `main.py`

47. Add route `GET /admin/customers` in `domains/admin/router.py`
   Problem: Admins have no way to find a customer.
   Fix: Admin-only, paginated, filter `email` prefix; response `AdminCustomerSummary` with phone masked to the last four digits.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

48. Add route `GET /admin/customers/{customer_id}` and `get_customer_for_admin()` that writes `CustomerAccessLog` before returning
   Problem: Admins must be able to retrieve the full phone, and every disclosure of PII needs an attributable record.
   Fix: Admin-only; insert the access log row (field `phone`) in the same transaction as the read; return decrypted phone and addresses in `AdminCustomerDetail`; unknown id is 404.
   Touches: `domains/admin/router.py`, `domains/admin/service.py`, `domains/admin/schemas.py`

#### Phase 6: Cart, quote and checkout

49. Add a `reason` argument to `VariantUnavailableError` in `domains/orders/errors.py` and return it in `meta` from `add_item` and `checkout` routes
   Problem: The customer is told only "variant unavailable", never why.
   Fix: Carry `unavailable_reason` through; routes return 409 `variant_unavailable` with `meta={variant_id, reason}`.
   Touches: `domains/orders/errors.py`, `domains/orders/router.py`

50. Replace `create_cart()` in `domains/orders/service.py` with get-or-create of the active cart
   Problem: Every call creates a new active cart.
   Fix: Return the existing `ACTIVE` cart; on `IntegrityError` from `uq_cart_one_active_per_customer` re-read and return the winner.
   Touches: `domains/orders/service.py: create_cart()`, `domains/orders/repository.py`

51. Add routes `GET /orders/carts/active` and `GET /orders/carts/{cart_id}` in `domains/orders/router.py`
   Problem: There is no way to read a cart back.
   Fix: Owner-scoped (cross-owner 404 `cart_not_found`); `active` returns 404 when none exists.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`

52. Add route `PATCH /orders/carts/{cart_id}/items/{item_id}` and `set_item_quantity()`
   Problem: Quantity can only grow through `add_item`.
   Fix: Body `{quantity: 1..99}`; increases re-check `unavailable_reason`; decreases always allowed; non-ACTIVE cart is 409 `cart_converted`.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`, `domains/orders/schemas.py`

53. Add route `DELETE /orders/carts/{cart_id}/items/{item_id}` and `remove_item()`
   Problem: Items cannot be removed.
   Fix: Owner-scoped, 204, removing an item that is already gone is 404 `cart_item_not_found`.
   Touches: `domains/orders/router.py`, `domains/orders/service.py`

54. Add `cart_view()` in `domains/orders/service.py` and extend `CartItemResponse` with `sku`, `title`, `unit_minor`, `line_total_minor`, `available`, `unavailable_reason`; add `CartResponse.has_unavailable`
   Problem: A cart returns variant ids and quantities only, so stale or retired items surface for the first time at checkout.
   Fix: One bulk `get_variants_with_status` call per read; every cart route returns the enriched view judged by `rules.unavailable_reason` in the cart's currency.
   Touches: `domains/orders/service.py`, `domains/orders/schemas.py`

55. Pass the customer's currency and use `unavailable_reason` in `add_item()` in `domains/orders/service.py`
   Problem: `add_item` calls the boolean `is_sellable` (line 83) and cannot report why or judge per currency.
   Fix: Replace the condition with `unavailable_reason(variant, status, currency)` and raise `VariantUnavailableError(variant_id, reason)`.
   Touches: `domains/orders/service.py: add_item()`

56. Extract `build_quote()` from `checkout()` in `domains/orders/service.py`
   Problem: Pricing logic lives inside `checkout`, so a preview would duplicate it and could drift.
   Fix: `build_quote(db, customer_id, cart, destination, currency)` loads variants, applies `unavailable_reason`, gathers availability, calls `price()` and returns lines, breakdown and unavailable list; `checkout` calls it and adds only the writes.
   Touches: `domains/orders/service.py`

57. Add `QuoteRequest`, `QuoteDestination` and `QuoteResponse` in `domains/orders/schemas.py`
   Problem: The preview needs its own contract that does not expose internal routing data.
   Fix: `QuoteRequest {cart_id, address_id | destination{country, postal_code?, province?}, currency?}` with an exactly-one validator; `QuoteResponse {currency, lines, subtotal_minor, shipping_minor, tax_minor, total_minor, free_shipping_remaining_minor, unavailable[], hold_minutes}` with no `provider` or `provider_rationale`.
   Touches: `domains/orders/schemas.py`

58. Add route `POST /orders/quote` in `domains/orders/router.py`
   Problem: Customers see shipping and tax only after an order already exists.
   Fix: Customer auth, `@limit('default')`, performs no writes, maps errors like checkout.
   Touches: `domains/orders/router.py`

59. Replace required `address_id` in `CheckoutRequest` with exactly one of `address_id` or inline `shipping_address: AddressCreate`, add `save_address: bool = False`, and make `currency` optional
   Problem: Checkout forces a saved address, so shipping somewhere else requires a detour, and currency is hard-defaulted to USD.
   Fix: Add a `model_validator` mirroring `PayOrderRequest._one_instrument`; `save_address` only valid with inline; `currency` `None` resolves to the customer's `preferred_currency`.
   Touches: `domains/orders/schemas.py: CheckoutRequest`

60. Resolve the destination, phone and currency in `checkout()` in `domains/orders/service.py`
   Problem: The service reads only a saved address and takes currency from the request.
   Fix: Load saved or use inline (optionally persist via `customers.service.create_address` when `save_address`); phone = address phone else account phone else `PhoneRequiredError`; currency = request else preference; reject lines not priced in it.
   Touches: `domains/orders/service.py: checkout()`

61. Add `expected_total_minor` to `CheckoutRequest` and raise `PriceChangedError` in `checkout()` on mismatch
   Problem: If the total shown in the preview differs from what checkout computes, the customer is charged an amount they never saw.
   Fix: Optional field; when present and different from the computed total, raise before any write; the route returns 409 `price_changed` with `meta={total_minor, currency}`.
   Touches: `domains/orders/schemas.py`, `domains/orders/service.py`, `domains/orders/errors.py`, `domains/orders/router.py`

62. Store the recipient phone as `phone_enc` in the `Order.shipping_address` snapshot built in `checkout()` and decrypt it in `fulfillment.service.route()`
   Problem: The snapshot JSON holds the phone in plaintext.
   Fix: `phone_enc = encrypt_field(phone, label='order.shipping_phone')`; add `orders.service.shipping_phone(order)` used by `route()` for `Recipient.phone`.
   Touches: `domains/orders/service.py`, `domains/fulfillment/service.py: route()`

63. Map `phone_enc` back to `phone` in `customer_view()` in `domains/orders/schemas.py`
   Problem: `OrderResponse.shipping_address` is the raw JSON dict, so the ciphertext would leak to the owner and the plaintext key would be missing.
   Fix: Decrypt for the owning customer only and drop `phone_enc` from the output.
   Touches: `domains/orders/schemas.py: customer_view()`

64. Redact recipient phone from provider payloads stored in `Fulfillment.raw` in `fulfillment.service.route()` and `apply_update()`
   Problem: `raw={'create': created.raw}` and `last_report` store provider responses that echo the recipient phone and address.
   Fix: Add `_redact_recipient(raw)` removing `phone` (and `email`) under `address_to` and `recipient` and apply it before saving.
   Touches: `domains/fulfillment/service.py`

65. Freeze `cost_minor` and `cost_currency` onto each `OrderItem` in `checkout()`
   Problem: Margin per order cannot be computed after the catalog changes.
   Fix: Extend the `frozen` tuples with `rules.cost_minor(variant)` and write `cost_currency='USD'` when known.
   Touches: `domains/orders/service.py: checkout()`

66. Remove `provider`, `price_breakdown.provider` and `price_breakdown.provider_rationale` from `customer_view()`
   Problem: Customers receive the routing decision and its rationale, such as "no provider holds stock, manual review required".
   Fix: Delete those keys from the customer projection; admin routes keep the full object.
   Touches: `domains/orders/schemas.py: customer_view()`, `OrderResponse`

#### Phase 7: The one-hour production hold

67. Set `fulfillment_release_at` in `mark_paid()` in `domains/orders/service.py` and ledger it
   Problem: Paid orders have no release time and nothing routes them.
   Fix: After the `PAID` transition set `fulfillment_release_at = now + order_hold_minutes()` once (never overwrite on a replayed confirm) and record an `ADJUSTMENT` event `{production_hold_until: <iso>}` attributed to the same actor.
   Touches: `domains/orders/service.py: mark_paid()`

68. Add `fulfillment_release_at` to `OrderResponse` and `production_hold_until` to `_CUSTOMER_ADJUSTMENTS` in `domains/orders/schemas.py`
   Problem: The frontend cannot show a countdown or the hold event.
   Fix: Expose the timestamp (UTC ISO) and allow the ledger key through the customer projection.
   Touches: `domains/orders/schemas.py`

69. Lock the order row and re-check its status inside `cancel()` in `domains/orders/service.py`
   Problem: `cancel` reads the order without a lock, so it can race the release sweep.
   Fix: Use `SELECT ... FOR UPDATE` (same helper style as `payments._lock_order`) before `_transition`, and re-validate `status` after the lock.
   Touches: `domains/orders/service.py: cancel()`

70. Raise `OrderInProductionError` from `cancel()` when status is `routed` or `fulfilled` and map it to 409 `order_in_production`
   Problem: After release the customer gets the generic 409 `illegal_transition`, which tells the UI nothing.
   Fix: Add the error, raise it before `_transition`, map it in `cancel_order` with a message naming the hold window.
   Touches: `domains/orders/errors.py`, `domains/orders/service.py`, `domains/orders/router.py`

71. Lock the order row and re-check `status == PAID` in `route()` in `domains/fulfillment/service.py`
   Problem: `route` loads the order without a lock, then calls the provider, so a concurrent cancel can still produce a provider order for a cancelled order.
   Fix: Replace `_load_order` with a locked load (`with_for_update`, `populate_existing`), keep the lock until the fulfillment row is saved, re-check status after the lock.
   Touches: `domains/fulfillment/service.py: route()`

72. Guard `route()` with the hold: reject non-admin actors before `fulfillment_release_at` and require explicit confirmation from admins
   Problem: Anything calling `route` could bypass the hold, and an admin could do so by accident.
   Fix: Add `HoldNotElapsedError`; `route(..., early_release=False)`: system actors before release raise; admin actors before release need `early_release=True` (route query `?confirm_early_release=true`, else 409 `hold_active` with `meta.release_at`) and record `ADJUSTMENT {hold_bypassed_by: actor}`.
   Touches: `domains/fulfillment/service.py`, `domains/fulfillment/router.py: route_order`, `domains/fulfillment/errors.py`

73. Add `release_due(db, limit, now)` in `domains/fulfillment/service.py`
   Problem: No process moves held orders to print.
   Fix: Select `PAID` orders with `fulfillment_release_at <= now` and no fulfillment, `FOR UPDATE SKIP LOCKED`; skip orders with a `REQUESTED` refund request or an `OPEN` payment review; call `route(actor='system:auto-release')` inside `begin_nested`; on failure `ops_service.record_failure('fulfillment.auto_release', order_id, ...)` and push `fulfillment_release_at` by `min(5 minutes * 2**attempts, 6 hours)`; return counts.
   Touches: `domains/fulfillment/service.py`

74. Add `run_release_held_orders()` and taskiq task `sync.release_held_orders` in `workers/tasks/sync.py`
   Problem: The sweep needs a runnable entry in worker mode.
   Fix: Mirror `run_reconcile_payments` and `run_payments_wrapper`: own session, commit, dead-letter on exception.
   Touches: `workers/tasks/sync.py`

75. Schedule `release_held_orders` every minute in `workers/scheduler.py: main()`
   Problem: Without a schedule the hold never ends.
   Fix: `schedule_by_cron(source, '* * * * *')` with a comment naming the serverless mirror.
   Touches: `workers/scheduler.py`

76. Add route `POST /internal/sync/release-held-orders` in `domains/ops/router.py`
   Problem: Serverless mode has no scheduler.
   Fix: Copy `pull_reconcile_payments`: `_require_pull_secret`, call `run_release_held_orders(db)`; document the one-minute external cron.
   Touches: `domains/ops/router.py`

#### Phase 8: Emails

77. Move `enqueue_order_confirmation` from `checkout()` to `mark_paid()` in `domains/orders/service.py`
   Problem: The "order confirmed" email is sent at checkout, before payment, and says the order will route shortly.
   Fix: Delete the call (and the customer lookup) in `checkout`; enqueue after the `PAID` transition, same dedupe key `order:{id}:confirmation`, same transaction as the status change.
   Touches: `domains/orders/service.py`

78. Add `currency`, `release_at` and `hold_minutes` parameters to `enqueue_order_confirmation()` and format the total with `format_money`
   Problem: The email shows `str(total_minor)` such as "2500" instead of "$25.00" and has no hold information.
   Fix: Pass formatted total, ISO release time and minutes in the render context.
   Touches: `workers/dispatch.py: enqueue_order_confirmation()`

79. Replace the `order_confirmation` branch of `render()` with `_render_order_confirmation()` in `shared/notify_templates.py`
   Problem: The text promises routing "shortly" and never tells the customer about the hold or how to cancel.
   Fix: Subject "Payment received for order X"; body states the order is held for N minutes until a stated time, can be cancelled from the account until then, and cannot after it goes to print; HTML-escaped, reuses `_PAGE` and `_row`, plain-text twin included.
   Touches: `shared/notify_templates.py`

80. Add `enqueue_order_shipped()` in `workers/dispatch.py` and call it from `apply_update()` on the first transition to `SHIPPED`
   Problem: The `order_shipped` template exists but nothing sends it.
   Fix: Dedupe key `order:{id}:shipped`; fire only when the previous status was not `SHIPPED`; look up recipient via a new `orders.service.customer_contact()`; context carries carrier, tracking number and URL.
   Touches: `workers/dispatch.py`, `domains/fulfillment/service.py: apply_update()`, `domains/orders/service.py`

81. Replace the `order_shipped` branch with `_render_order_shipped()` in `shared/notify_templates.py`
   Problem: The current text is a bare paragraph with no tracking link.
   Fix: Render a tracking button only when the URL scheme is `http` or `https`, escape all values, include the number as plain text.
   Touches: `shared/notify_templates.py`

82. Add `enqueue_order_delivered()` in `workers/dispatch.py` and call it from `apply_update()` on `DELIVERED`
   Problem: The `order_delivered` template is never sent.
   Fix: Dedupe key `order:{id}:delivered`.
   Touches: `workers/dispatch.py`, `domains/fulfillment/service.py: apply_update()`

83. Add `enqueue_order_cancelled()` in `workers/dispatch.py`, call it from `cancel()`, and correct the `order_cancelled` wording
   Problem: The template says "Refunds land within 5-10 days" but a paid cancellation only opens a refund request that an admin must approve.
   Fix: Send on cancel with dedupe key `order:{id}:cancelled`; text states that for paid orders a refund request was opened and a decision email follows.
   Touches: `workers/dispatch.py`, `domains/orders/service.py: cancel()`, `shared/notify_templates.py`

84. Remove the unused `order_refunded` template from `TEMPLATES` and the `else` branch in `render()`
   Problem: Refund emails use `refund_approved` and `refund_declined`; `order_refunded` is dead and its fallthrough branch hides typos in template names.
   Fix: Delete the name and branch so an unknown name raises.
   Touches: `shared/notify_templates.py`

85. Attach a customer-safe fulfillment summary (`status`, `carrier`, `tracking_number`, `tracking_url`) to `get_order` and `list_orders` responses
   Problem: Tracking lives only on `/fulfillment/orders/{id}`, so the order page needs a second call and the list page cannot show it.
   Fix: Add `FulfillmentSummary` and `fulfillment: FulfillmentSummary | None` to `OrderResponse`; add `fulfillment.repository.list_for_orders(db, ids)` and compose it in `orders.router` with a lazy import (keeps module-load edges acyclic).
   Touches: `domains/orders/schemas.py`, `domains/orders/router.py`, `domains/fulfillment/repository.py`

#### Phase 9: Currency switch-on and error copy (after every dependency)

86. Replace `SUPPORTED_CURRENCIES = frozenset({'USD'})` with `{'USD', 'EUR', 'GBP', 'NGN'}` in `core/config.py`
   Problem: Only USD is accepted.
   Fix: Change the set and its comment. Gate: finance has filled the #28 values and Flutterwave has confirmed EUR, GBP and NGN card acceptance on the account.
   Touches: `core/config.py`

87. Strip the `Value error, ` prefix from messages in `validation_error_handler()` in `core/errors.py`
   Problem: The comment in the handler says the prefix is stripped, but the code never does, so UI copy shows "Value error, ...".
   Fix: Remove the prefix when building each `message`; keep `type` untouched as the stable code.
   Touches: `core/errors.py: validation_error_handler()`

#### Phase 10: Docs and stale comments (last)

88. Update `docs/api/orders.md`
   Problem: Frontend is not told about the hold, the new cart and quote routes, the checkout changes or the new codes.
   Fix: Add: hold rules and `fulfillment_release_at`, a "what to show after checkout" section (payment received, countdown, cancel button until release, no cancel after), cart routes, `POST /orders/quote`, checkout one-of destination, `expected_total_minor`, new error codes `price_changed`, `order_in_production`, `phone_required`, `variant_unavailable.meta.reason`; correct the line "Cancel allowed pre-route only".
   Touches: `docs/api/orders.md`

89. Update `docs/api/customers.md`
   Problem: Docs show optional phone, `^[A-Z]{2}$` country and no onboarding.
   Fix: Document required E.164 phone, `preferred_currency`, onboarding route and status, country, postal and province rules, the `meta.errors[].type` codes the UI should key on.
   Touches: `docs/api/customers.md`

90. Create `docs/api/meta.md`
   Problem: The new countries endpoint has no contract document.
   Fix: Document route, response shape, caching and how to build the address form from it.
   Touches: `docs/api/meta.md` (new)

91. Update `docs/api/catalog.md`
   Problem: Currency query, price maps, availability fields and price admin routes are undocumented.
   Fix: Document `?currency=`, `prices`, `available`, `unavailable_reason`, `price_from_minor`, `PUT/DELETE /variants/{id}/prices/{currency}`.
   Touches: `docs/api/catalog.md`

92. Update `docs/api/admin.md`
   Problem: Customer read, PII access logging and currency rates are undocumented.
   Fix: Document `GET /admin/customers`, `GET /admin/customers/{id}` (phone disclosure is logged), `PUT /admin/currency-rates/{currency}`, and `confirm_early_release` on the fulfillment route.
   Touches: `docs/api/admin.md`, `docs/api/fulfillment.md`

93. Update `docs/api/payments.md` and `docs/api/ops.md`
   Problem: Currencies and the new sweep are undocumented.
   Fix: payments.md: supported currencies and that the order currency is locked at checkout; ops.md: `POST /internal/sync/release-held-orders`, one-minute cadence.
   Touches: `docs/api/payments.md`, `docs/api/ops.md`

94. Update `docs/api/README.md`
   Problem: Domain table and deployment notes miss `meta`, the env vars and the new cron.
   Fix: Add the meta row, `ORDER_HOLD_MINUTES`, `PII_ENCRYPTION_KEYS` (rotation procedure), and a changelog entry listing every contract change in this plan.
   Touches: `docs/api/README.md`

95. Correct the module docstrings of `domains/orders/service.py` and `domains/orders/router.py`
   Problem: They describe a checkout that sends the confirmation and has no quote or hold.
   Fix: Update the text to the new flow; keep existing comments about idempotency and repricing.
   Touches: `domains/orders/service.py`, `domains/orders/router.py`

96. Correct the module docstring and the shipping-method comment in `domains/fulfillment/service.py`
   Problem: "Money gate" no longer tells the whole story (hold gate added).
   Fix: Describe both gates and the auto-release actor.
   Touches: `domains/fulfillment/service.py`

97. Correct the USD-only text in `core/config.py`, `domains/orders/pricing.py` and `domains/payments/flutterwave/provider.py` (line 1)
   Problem: Three comments still say USD only.
   Fix: Replace with the supported set and where prices come from.
   Touches: `core/config.py`, `domains/orders/pricing.py`, `domains/payments/flutterwave/provider.py`

### Verification Tasks (16)

98. Verify `fulfillment_release_at` is set on every path to PAID and never reset
   Check: Webhook, 3DS return and reconcile sweep all reach `payments._confirm` then `orders.mark_paid`; a replayed confirm hits the early return (`payment.status in _PAID_STATES`) and cannot call `mark_paid` again; #67 only writes when the column is NULL.
   Method: Trace `apply_charge_event`, `continue_authorization`, `reconcile` into `_confirm`; read `_transition` for the PAID case.

99. Verify `fulfillment.service.route` has no caller that skips the hold
   Check: Only the admin route and `release_due` call it; both pass an actor string that matches `check_actor`; no worker, webhook or payment code imports it.
   Method: `grep -rn 'fulfillment_service.route\|service.route('` across `domains` and `workers`; read #72.

100. Verify lock order cannot deadlock between cancel, route, payments and the sweep
   Check: Every path takes the order row first, then payment, then ledger rows (the order documented in `payments._lock_payment`); #69 and #71 follow it; `request_refund_for_cancellation` runs after the order lock inside `cancel`.
   Method: Read the three functions and list the lock sequence for each.

101. Verify holding the order row lock across the provider HTTP call is bounded
   Check: Adapter calls have a finite timeout (`TIMEOUT` in `fulfillment/adapters/http.py`); `release_due` uses `limit` small enough that one slow provider cannot hold more than a few rows; `SKIP LOCKED` keeps other workers moving.
   Method: Read `adapters/http.py` and the batch size chosen in #73.

102. Verify `ORDER_HOLD_MINUTES=0` means immediate eligibility, not disabled routing
   Check: With 0, `fulfillment_release_at = now`, the next sweep routes it, the email text omits the countdown wording.
   Method: Read #1, #67, #79 branches for 0.

103. Verify no query filters or sorts on an encrypted column and no log line prints a phone
   Check: No `where(Customer.phone == ...)` or `ILIKE` on phone; `grep -rn 'phone'` in `log.` calls, f-strings and exception messages shows no value interpolation; Sentry keys cover phone (#8).
   Method: Repo-wide grep for `phone` in `domains`, `workers`, `core`.

104. Verify every reader of `shipping_address` uses `phone_enc` correctly
   Check: `fulfillment.route`, `customer_view`, admin order responses, invoices and `billing` do not read `shipping_address['phone']`; legacy rows are migrated by #23.
   Method: `grep -rn "shipping_address" domains workers shared`.

105. Verify every `is_sellable` caller passes a currency and agrees with the storefront
   Check: Callers: `orders/service.py` (add_item, checkout), `printify_sync.present_public`, `catalog/service.py` publish gate, `collection_rules.py`; each uses `price_for` or intentionally USD.
   Method: `grep -rn 'is_sellable\|unavailable_reason' domains`; read each call site after #25 and #26.

106. Verify geo and phone errors reach the UI as stable codes with a `field`
   Check: 422 body has `error.field` set to the offending input (for example `shipping_address.postal_code`) and `meta.errors[].type` equal to `unsupported_country`, `invalid_postal_code`, `province_required`, `invalid_province` or `invalid_phone`.
   Method: Read #42, #43, #87 and `validation_error_handler` output shape.

107. Verify customer order JSON exposes no internal field
   Check: `OrderResponse` for customers contains no `provider`, `provider_rationale`, `phone_enc`, `cost_minor`, `cost_currency`, admin identities; `price_breakdown` is the allowlisted shape.
   Method: Read #66, #63, `customer_view`, and `OrderItemResponse` fields.

108. Verify admin PII access is authenticated, logged first and unreachable by customers
   Check: Both admin customer routes use `require_admin`; the access log insert precedes the response in the same transaction; a customer token gets 403.
   Method: Read #48 and `core.dependencies.require_admin`.

109. Verify email timing, dedupe and escaping
   Check: Confirmation is enqueued only in `mark_paid`; each template uses a distinct dedupe key; user content passes through `html.escape`; tracking URLs are scheme-checked; outbox rows are written inside the business transaction.
   Method: Read #77 to #83 and `ops_service.enqueue` callers.

110. Verify currency flows end to end with no USD assumption left
   Check: Checkout locks `order.currency`; `payments.initiate` charges that currency; Flutterwave provider converts with the same exponent table; billing invoice and credit note carry currency; `grep -rn '"USD"'` shows only the base-price and default sites.
   Method: Trace #60, `payments.service.initiate`, `flutterwave/provider.py`, `billing/service.py`.

111. Verify the migration chain
   Check: One head; chain starts at `d4a8e6b19f03`; each revision has a working downgrade (the PII one documented as needing keys); no revision imports app models; partial indexes work on SQLite and Postgres.
   Method: `alembic heads`, read each revision.

112. Verify every new route has a rate limit and ownership scope
   Check: All customer routes use `@limit` and the token subject; cart and order lookups include `customer_id`; admin routes use `require_admin`; the public `meta` route is limited.
   Method: Read every route added by #51, #58, #41, #46, #47.

113. Verify docs match routes and codes
   Check: Every route and error code added in Phases 4 to 8 appears once in `docs/api`, with identical names and status codes; the "what to show after checkout" section matches #68.
   Method: Compare router decorators and `AppError` codes against the docs.

### Validation Tasks (35)

114. Run: pay an order and read it back to validate the hold is recorded
   Input: Test provider order; `ORDER_HOLD_MINUTES=60`; pay; `GET /orders/{id}` as the owner.
   Expected: `fulfillment_release_at` is within 2 seconds of paid time plus 60 minutes; events include `production_hold_until`; admin and customer views agree.
   Validates: #1, #10, #67, #68

115. Run: confirm the same charge twice to validate the release time is not reset
   Input: Call `apply_charge_event` twice for one payment (duplicate webhook).
   Expected: `fulfillment_release_at` identical after both; one confirmation email enqueued; one `paid` event.
   Validates: #67, #77

116. Run: `release_due` at 59 and 61 minutes to validate the boundary
   Input: Order paid at T; call `release_due(now=T+59m)` then `release_due(now=T+61m)` then again.
   Expected: First call routes none, second routes exactly one (status `routed`), third routes none; fulfillment row exists once.
   Validates: #73, #72

117. Run: `ORDER_HOLD_MINUTES=0` to validate immediate release
   Input: Env 0; pay; call `release_due(now=paid_at)`.
   Expected: Order routes on the first sweep.
   Validates: #1, #73

118. Seed a paid order with NULL release time to validate legacy orders are never auto-released
   Input: Insert PAID order without release time; call `release_due` far in the future.
   Expected: Nothing is routed; the order stays PAID until an admin routes it.
   Validates: #10, #20, #73

119. Call the admin route before release to validate explicit-intent bypass
   Input: `POST /fulfillment/orders/{id}/route` without then with `?confirm_early_release=true`; also with a customer token.
   Expected: Without flag 409 `hold_active` and `meta.release_at`; with flag 201 and a ledger entry `hold_bypassed_by`; customer token 403.
   Validates: #72, #99

120. Cancel inside the hold to validate no provider call and refund request
   Input: Paid order, cancel at +10 minutes, then `release_due` at +61 minutes, adapter call counter attached.
   Expected: Order `cancelled`, refund request `requested`, cancellation email once, adapter `create_order` call count 0, `release_due` routes nothing.
   Validates: #69, #73, #83

121. Cancel after release to validate the distinct error
   Input: Release the order, then `POST /orders/{id}/cancel`.
   Expected: 409 with code `order_in_production`.
   Validates: #70

122. Run on Postgres: concurrent cancel and `release_due` to validate the lock
   Input: Two tasks started together on a due order (`PAINT_TEST_DB_URL`, pattern of `test_catalog_concurrency_pg.py`), repeated 25 times.
   Expected: Exactly one wins each round; never a fulfillment row for a cancelled order; no deadlock.
   Validates: #69, #71, #100

123. Inject a provider failure into `release_due` to validate backoff and rollback
   Input: Adapter raises on `create_order`; run `release_due` three times with advancing clocks.
   Expected: Order stays PAID with no partial fulfillment row; dead letter `attempts` increments; `fulfillment_release_at` moves by 10 then 20 minutes; the sweep skips it until due; capped at 6 hours.
   Validates: #73

124. Seed an open refund request and an open payment review to validate they block release
   Input: Paid due order with a `REQUESTED` refund request; second order with an `OPEN` review.
   Expected: Neither is routed; both reported as skipped.
   Validates: #73

125. Call `POST /internal/sync/release-held-orders` to validate the serverless mirror
   Input: No secret, wrong secret, correct secret; one due order.
   Expected: 503 if `TASK_PULL_SECRET` unset, 401 wrong, 200 and one order routed with the right secret.
   Validates: #76, #74

126. Run checkout then payment to validate email timing and content
   Input: Checkout only, then pay, with `TestNotifier`.
   Expected: No email after checkout; exactly one after payment with subject "Payment received for order ...", total like "$25.00", the release time and 60 minutes; payment replay adds none.
   Validates: #77, #78, #79

127. Drive fulfillment updates to validate shipped and delivered emails
   Input: `apply_update` with `shipped` twice, then `delivered`; one update with a `javascript:` tracking URL.
   Expected: One shipped email, one delivered email; the unsafe URL renders no link.
   Validates: #80, #81, #82

128. Register with mixed case to validate email normalization
   Input: Register `Jane@Example.com`, then `jane@example.com`, then login with `JANE@EXAMPLE.COM`.
   Expected: Second register 409 `email_taken`; login 200; stored email lowercase.
   Validates: #35, #21

129. Run the email migration on duplicate-case data to validate it aborts safely
   Input: Seed `A@x.com` and `a@x.com` at the previous revision; `alembic upgrade head`.
   Expected: Upgrade aborts with a message listing the duplicate group and changes no rows.
   Validates: #21

130. Register with phone boundary values to validate E.164 rules
   Input: Omitted, empty, `+1234567` (7 digits), `+12345678` (8), `+123456789012345` (15), `+1234567890123456` (16), `0123456789`, `+1 (415) 555-0100`, `+abc`.
   Expected: Omitted, empty, 7, 16, leading zero, letters rejected with `field=phone` and type `invalid_phone`; 8, 15 and the formatted number accepted and stored canonical.
   Validates: #7, #36

131. Read raw database rows to validate encryption at rest
   Input: Register, add an address, place an order; raw SQL select of phone columns and `orders.shipping_address`.
   Expected: Values start with `v1:`; the API returns plaintext to the owner; `Fulfillment.raw` contains no phone.
   Validates: #2, #4, #13, #14, #62, #64

132. Rotate keys to validate decryption continuity and boot guard
   Input: Encrypt with `k1`; set `PII_ENCRYPTION_KEYS=k2:...,k1:...`; read old rows; write new rows; separately boot with `ENV=production` and no key.
   Expected: Old rows decrypt, new rows carry `k2`; boot fails closed with `ConfigError`.
   Validates: #2, #3

133. Call admin customer routes to validate disclosure and logging
   Input: Admin token and customer token on list and detail.
   Expected: List shows masked phone; detail shows full phone and inserts one `CustomerAccessLog` row per call; customer token 403.
   Validates: #47, #48, #16

134. Submit countries to validate the registry
   Input: `us`, `US`, `ZZ`, `USA`, `U1`, empty, `" gb "`.
   Expected: `us`, `US`, `gb` accepted and stored uppercase; `ZZ`, `USA`, `U1`, empty rejected with type `unsupported_country` and `field=country`.
   Validates: #6, #42

135. Submit postal and province combinations to validate per-country rules
   Input: US `90210`, `9021`, `90210-1234`; US without province; US province `ZZ`; GB `SW1A 1AA`; NG `100001`; CA `K1A 0B1`; PATCH an existing US address to `GB`.
   Expected: Valid ones pass; invalid ones return the right type with the correct `field`; the PATCH is rejected because the stored postal code no longer matches.
   Validates: #43, #44

136. Call `GET /meta/countries` to validate shape and caching
   Input: Anonymous GET twice.
   Expected: 200 with the registry rows, `Cache-Control: public, max-age=3600`, every code accepted by address validation and nothing else.
   Validates: #46

137. Run the onboarding flow to validate status and idempotency
   Input: Register, `GET /me`, `POST /me/onboarding` twice with the same body.
   Expected: Before: complete false; after: true; second call creates no second address and leaves one default.
   Validates: #40, #41

138. Check out with inline and saved addresses to validate destination rules
   Input: Saved only; inline only; both; neither; inline with `save_address`; no account phone and inline without phone.
   Expected: Saved and inline succeed; both and neither 422; save persists one address; missing phone 409 `phone_required`; snapshot holds `phone_enc`.
   Validates: #59, #60, #62

139. Compare quote to checkout across generated carts to validate they cannot drift
   Input: 20 seeded carts (1 to 5 lines, 4 countries, free-shipping threshold edges); call quote then checkout.
   Expected: Totals, shipping, tax identical; quote leaves row counts unchanged; quote exposes no provider fields.
   Validates: #56, #57, #58

140. Send a stale `expected_total_minor` to validate the guard
   Input: Quote, change a variant price, checkout with the old total; then with the new one.
   Expected: First 409 `price_changed` with the new total in `meta` and no order or cart change; second 201.
   Validates: #61

141. Exercise the cart to validate get-or-create, edit and availability
   Input: `POST /carts` twice; PATCH and DELETE items; mark a variant `provider_available=false`; GET cart; add it; checkout.
   Expected: Same cart id both times; edits apply; GET shows `available=false` with `unavailable_reason`; add is 409 `variant_unavailable` with `meta.reason`; checkout 409 and the cart stays ACTIVE.
   Validates: #50, #51, #52, #53, #54, #55, #49

142. Run on Postgres: concurrent cart creation to validate the unique index
   Input: Ten concurrent `POST /carts` for one customer.
   Expected: One active cart row; all calls return that id.
   Validates: #12, #50

143. Run EUR, GBP and NGN checkouts end to end to validate multi-currency
   Input: Variant with EUR and NGN prices and no GBP price; customer preference NGN; checkout without currency; checkout in GBP; `JPY`; pay with the test provider; read invoice.
   Expected: NGN order uses NGN price and tables, payment and invoice in NGN with the naira symbol; GBP 409 `not_priced`; `JPY` 422 `unsupported_currency`; amounts are integers with exponent 2.
   Validates: #5, #26, #28, #60, #39, #86

144. Set non-USD prices to validate trail and margin guard
   Input: PUT EUR price below converted cost, then above; DELETE EUR; DELETE USD.
   Expected: Without `confirmed` and `reason` on an active product rejected; below cost rejected unless `allow_below_cost`; trail rows carry `currency`; EUR delete makes the variant `not_priced`; USD delete 409.
   Validates: #31, #32, #33, #34, #27

145. Request storefront views per currency to validate projection
   Input: `?currency=EUR`, `?currency=XXX`, none.
   Expected: EUR shows EUR prices and per-variant `available`; `XXX` 422 `unsupported_currency`; none behaves as USD; product-level `available` and `price_from_minor` present.
   Validates: #29, #30

146. Fetch an order after shipping to validate tracking in the order response
   Input: Route, ship with tracking, `GET /orders/{id}` and the list.
   Expected: Both include `fulfillment` with carrier, number and URL; other customers' orders unaffected.
   Validates: #85

147. Run migrations forward, backward and on legacy data to validate them
   Input: Empty Postgres: `alembic upgrade head`; database seeded at `d4a8e6b19f03` with plaintext phones, plaintext snapshots, multiple active carts and paid orders: upgrade; `alembic downgrade -1` repeatedly; `alembic check`.
   Expected: No errors; phones and snapshots encrypted; one active cart per customer; paid orders have NULL release time; `alembic check` reports no drift.
   Validates: #20, #21, #22, #23, #24

148. Run the full suite on SQLite and Postgres and the linters
   Input: `ruff check .`, `ruff format --check .`, `pytest`, then `PAINT_TEST_DB_URL=postgresql+asyncpg://... pytest`.
   Expected: All green on both databases; no test skipped by this change.
   Validates: all fix tasks

---
Total: 97 fixes + 16 verifications + 35 validations = 148 tasks
