# Build Plan: Email Preferences, Wishlist, Reviews and Ratings

Status: built and verified (2026-10-19). Gaps found in review were closed: sweep and serverless route tests, delivery hook failure test, rating write guard, preference export and deletion test, a PostgreSQL race test for the wishlist cap (which found and fixed a real overshoot), the thank-you email now has 22 versions (12 that affirm the purchase, 10 for critical reviews), and the blocked-terms list is a full list (about 300 entries). Not done by choice: opening review windows for orders delivered before this release (only later deliveries open one), and a production boot test (not in production yet).
Branch: `indigo/wishlist-reviews-email-prefs` (from `indigo/festive-ramanujan-a1175v`).
Governing rules: `.agents/references/principles.md`, and the FastAPI skills in `.claude/skills/`.

This is a build plan, not a fix plan. The plan-creator task format is kept (numbered, atomic, file and
function named) with `Need / Build / Touches` in place of `Problem / Fix / Touches`.

Three vertical slices, built in this order because each depends on the one before:

1. Email preferences (A and B): extend the system that already exists. Wishlist alerts and review emails need it.
2. Wishlist (C).
3. Reviews and ratings (D, E, F), then account integration (G) and docs (H).

Every slice is finished (model, migration, repository, service, router, schemas, emails, tests, docs)
before the next starts.

---

## Reconciliation with the merged code

The first draft was written against an old checkout. The branch already ships most of the preference
plumbing, so Phase A and B shrink to extending it. Task numbers are kept stable; dropped tasks say why.

| Draft assumed | What exists | Consequence |
|---|---|---|
| New `domains/preferences` domain, `email_preferences` table | `domains/notify`: `CustomerEmailPreference` (sparse, unique `(customer_id, category)`), `registry.CATEGORY_DEFAULTS`, `notify_service.category_enabled / set_category / skip_reason`, `GET/PATCH /customers/me/email-preferences`, `POST /email/unsubscribe?token=` | Extend, do not rebuild. No preference migration is needed (`category` is a free `String(32)`) |
| Move marketing consent into the new table (D3) | `marketing_emails` stays on the customer row by design (one consent and timestamp, `_set_marketing`) | D3 is withdrawn. Marketing is untouched |
| Scoped unsubscribe token to build | `domains/notify/unsubscribe.py`: HMAC token naming one customer and one category, one-click header via `link_for_one_click` | The wishlist-only unsubscribe is a category in that token. Nothing new to build |
| `shared/notify_templates.py` python templates | Jinja pairs in `domains/notify/templates/emails/`, `TEMPLATE_META`, `SAMPLE_CONTEXTS`, `tests/test_notify_templates.py` | New emails are `.txt.j2` + `.html.j2` pairs, registered in `registry.py` and `samples.py` |
| `_send` gate to build | `workers/dispatch.py: _send` already gates, adds footer link and one-click header for any non-mandatory template with a `customer_id` | New emails only need an `enqueue_*` function that passes `customer_id` |
| Search filter in `list_products` | `catalog/search_repository.py` (`SearchFilters`, `_where`, `_order`), `search_service.search`, `GET /catalog/search` | `min_rating` and rating sort go into the search layer |
| Brevo headers, `API_BASE_URL`, `COMPANY_POSTAL_ADDRESS`, boot checks | All exist (`api_base_url`, `company_postal_address`, promotional footer) | Dropped |
| Sweeps | `cart_reminders` pattern: `orders/reminders.py`, `workers/tasks/sync.py`, cron in `workers/scheduler.py`, mirror in `domains/ops/router.py` | Wishlist digest and review sweeps copy it |
| Migration head `k4c2b1d30f2a` | Head is `v5d4c3b2e1f0` | New revisions `w6e5d4c3f2a1_wishlist.py` and `x7f6e5d4a3b2_reviews.py` |
| Opt-out recheck at send time | Gate runs at enqueue; the outbox is relayed within a minute | Not added. A choice made inside that minute is honoured on the next email |

---

## Decisions this plan assumes

Each is a default that can be changed with a config value or one sentence from the owner.

| # | Decision | Default |
|---|---|---|
| D1 | Email categories | Existing: `order_money`, `account_security` (compulsory), `order_updates` (optional, on), `marketing` (optional, off), `admin` (staff). New optional: `reviews` (on), `wishlist_alerts` (on) |
| D2 | Admin team emails (`admin_*`) | Not customer mail. They skip the preference system |
| D3 | Preference storage | Withdrawn: stays as merged. Non-marketing choices in `customer_email_preferences`, marketing on the customer row |
| D4 | Unsubscribe | The existing signed per-category token. The digest link flips `wishlist_alerts` only |
| D5 | Review window | 60 days after delivery. The deadline is stored when delivery happens |
| D6 | Review edit | Once, within 14 days of submission, any non-hidden status. Anything else returns an error telling the customer to contact support. Admin can edit any time |
| D7 | Moderation | Every review starts `pending`. Automatic filters only add `flag_reasons` for the moderator. No auto-approve |
| D8 | Review content | Rating 1 to 5, optional title (max 120), body 10 to 2000 characters, text only. Public name is first name plus last initial |
| D9 | Rating filter | `min_rating` applies only to products with at least 3 approved reviews (setting) |
| D10 | Account deletion | Review text is kept, the author becomes "Verified buyer". Wishlist rows, review requests and preference rows are deleted |
| D11 | Wishlist | Variant based, 100 item cap, move-to-cart is single use (the row is locked and deleted in the same transaction) |
| D12 | Digest | Saturdays, hourly runs 10:00 to 15:00 UTC, 500 customers per run, 6 items per email plus a "see all" link |
| D13 | Review request email | 7 days after delivery, one email per order listing every item, one reminder at day 30 |
| D14 | `review_added` (admin injection notice) | Mandatory, category `account_security`: it is a record of something done in the customer's name |

Open items that need the owner (the build proceeds with the defaults above until answered):

1. Resolved: the thank-you email has 22 versions built on true facts about made to order items (`domains/reviews/thanks_copy.py`).
2. Resolved: the blocked-terms file is a full list (`shared/data/blocked_terms.txt`).
3. Real values for `API_BASE_URL` and `COMPANY_POSTAL_ADDRESS` in production (the settings exist already).

---

## Fix Tasks (build tasks)

### Phase A. Shared plumbing

1. ADD review and wishlist settings in `core/config.py`
   Need: windows, caps and batch sizes are tunable, not constants.
   Build: add `review_window_days` (60, 1-365), `review_edit_days` (14, 1-90), `review_request_delay_days` (7, 0-60), `review_reminder_day` (30, 1-90), `review_filter_min_count` (3, 1-100), `wishlist_max_items` (100, 1-500), `wishlist_digest_max_items` (6, 1-20), `wishlist_digest_batch` (500, 10-5000), `spec_token_minutes` (30, 5-120), all through `_env_int`.
   Touches: `core/config.py`

2. DROPPED. `api_base_url()` and `company_postal_address()` already exist in `core/config.py`.

3. DROPPED. The boot checks for the footer address and API host already exist.

4. DROPPED. `EmailMessage` already carries `unsubscribe_url` and the one-click header.

5. DROPPED. `notify/service.py: send_email` already passes it through.

6. DROPPED. See "Opt-out recheck" in the reconciliation table.

7. DROPPED for unsubscribe (exists in `domains/notify/unsubscribe.py`). The wishlist spec-confirmation token is built in task 31.

8. ADD `LIMITS["review_write"] = "10/minute"` keyed by `_customer_or_ip` in `core/rate_limit.py`
   Need: review writes need a per-customer limit that survives shared IPs.
   Build: add the surface to `LIMITS` and `_KEY_FUNCS`.
   Touches: `core/rate_limit.py`

### Phase B. Email preferences (extend the merged system)

9. ADD categories `reviews` and `wishlist_alerts` to `domains/notify/registry.py`
   Need: both new optional kinds of mail need a switch the customer can see and a token that can name them.
   Build: constants `REVIEWS`, `WISHLIST_ALERTS`; `CATEGORY_DEFAULTS` gets both as `True`; the module comment above it is updated (it still says only marketing lives on the customer row, which stays true).
   Touches: `domains/notify/registry.py`

10. DROPPED. No new preference model: `CustomerEmailPreference` already stores any category.

11. DROPPED. No new model module to register.

12. DROPPED. No migration: `customer_email_preferences.category` is a free string.

13. DROPPED. `notify_service.set_category / category_enabled` are the repository functions.

14. ADD `reviews` and `wishlist_alerts` to `EmailPreferencesUpdate` and `EmailPreferencesResponse` in `domains/customers/schemas.py`
    Need: the screen must be able to read and write the new switches, and the body stays strict (`extra="forbid"`).
    Build: two optional booleans on the update, two required booleans on the response.
    Touches: `domains/customers/schemas.py`

15. ADD the two categories to `customers/service.py: update_email_preferences`
    Need: the new switches must be stored through `notify_service.set_category`.
    Build: loop over `order_updates`, `reviews`, `wishlist_alerts` (non-marketing optionals); marketing keeps `_set_marketing`. `unsubscribe` already routes any non-marketing category to `set_category`.
    Touches: `domains/customers/service.py`

16. DROPPED. The routes already exist (`/customers/me/email-preferences`, `/email/unsubscribe`).

17. DROPPED. Nothing to mount.

18. to 22. DROPPED. Export (`account/service.py`) already writes `customer_preferences()` and deletion already removes preference rows, so both pick up the new categories without change. Task 124 proves it.

23. DROPPED. `_send` already gates, adds `unsubscribe_url` and the one-click header.

24. DROPPED. Optional-mail footers come from the Jinja layout (`layouts/message.html.j2`) when `unsubscribe_url` is set; each new template reuses it.

### Phase C. Wishlist

25. CREATE `WishlistItem` in `domains/wishlist/models.py`
    Need: variant-level saves with a restock marker.
    Build: `id`, `customer_id` FK CASCADE, `variant_id` FK `variants.id` CASCADE, `restocked_at` nullable timestamptz, `notified_at` nullable timestamptz, `created_at`; `UniqueConstraint(customer_id, variant_id)`; indexes on `customer_id` and `variant_id`; partial index on `restocked_at` where not null (`postgresql_where` and `sqlite_where`).
    Touches: `domains/wishlist/__init__.py`, `domains/wishlist/models.py`

26. REGISTER `domains.wishlist.models` in `alembic/env.py: MODELS_MODULES` (after `domains.catalog.models`) and `tests/conftest.py: _schema`
    Need: registration rule.
    Build: add module string and import.
    Touches: `alembic/env.py`, `tests/conftest.py`

27. CREATE Alembic revision `w6e5d4c3f2a1_wishlist.py` (down_revision `v5d4c3b2e1f0`)
    Need: persist the table, constraints and indexes.
    Build: `create_table` with the constraint and indexes from task 25; `downgrade` drops them.
    Touches: `alembic/versions/w6e5d4c3f2a1_wishlist.py`

28. CREATE `domains/wishlist/errors.py`
    Need: stable codes for every refusal.
    Build: `WishlistFullError` (409 `wishlist_full`), `VariantNotFoundError` (404 `variant_not_found`), `WishlistItemNotFoundError` (404 `wishlist_item_not_found`), `SpecChangedError` (409 `wishlist_spec_changed`, carries the fresh preview), `VariantUnavailableError` (409 `variant_unavailable`, carries `reason`), `SpecTokenInvalidError` (422 `spec_token_invalid`).
    Touches: `domains/wishlist/errors.py`

29. CREATE `domains/wishlist/schemas.py`
    Need: explicit request and response contracts.
    Build: `WishlistAdd(variant_id)`; `WishlistMerge(variant_ids: list[UUID], max 20)`; `WishlistVariantView(variant_id, title, options, availability, price_minor, currency, image_url)` with `availability` in `available | unavailable | removed`; `WishlistProductGroup(product_id, slug, title, image_url, variants)`; `CartPreview(variant_id, title, options, price_minor, currency, availability, spec_token)`; `MoveToCart(spec_token, quantity: int = 1, ge=1, le=10)`; `MergeResult(items: list[{variant_id, status}])`.
    Touches: `domains/wishlist/schemas.py`

30. CREATE `domains/wishlist/repository.py`
    Need: all wishlist SQL, owner scoped.
    Build: `count(db, customer_id)`, `get(db, customer_id, variant_id, for_update=False)`, `add(db, customer_id, variant_id)`, `delete(...)`, `list_grouped(db, customer_id, limit, offset)` loading variant, product and images in one query (no N+1), `mark_restocked(db, variant_ids, now)` (one UPDATE with `WHERE variant_id IN (...)`), `eligible_customers(db, limit)`, `eligible_items(db, customer_id)`, `mark_notified(db, item_ids, now)`.
    Touches: `domains/wishlist/repository.py`

31. CREATE `availability_state` in `domains/wishlist/service.py`
    Need: one rule for what a customer sees.
    Build: call `catalog.rules.unavailable_reason(variant, product_status, None, currency="USD")`; `None` gives `available`; reasons `retired` or a non-active product give `removed`; everything else gives `unavailable`.
    Touches: `domains/wishlist/service.py`

32. CREATE `list_wishlist` in `domains/wishlist/service.py`
    Need: grouped, paginated list that includes unavailable variants.
    Build: use `repository.list_grouped` and `availability_state`; price from the same conversion cart views use; never the storefront "sellable" filter.
    Touches: `domains/wishlist/service.py`

33. CREATE `add_item` in `domains/wishlist/service.py`
    Need: idempotent add with a cap.
    Build: reject unknown variants and non-ACTIVE products with `VariantNotFoundError`; return existing row without error; raise `WishlistFullError` at `wishlist_max_items()`; the unique constraint backs concurrent adds (catch `IntegrityError` and treat it as already present).
    Touches: `domains/wishlist/service.py`

34. CREATE `merge_items` in `domains/wishlist/service.py`
    Need: carry guest picks across sign-in without server-side guest storage.
    Build: loop `add_item` inside a SAVEPOINT per id; return per-id `added | exists | not_found | full`; never raise for a single bad id.
    Touches: `domains/wishlist/service.py`

35. CREATE `remove_item` in `domains/wishlist/service.py`
    Need: idempotent delete.
    Build: delete the owner's row if present; no error when absent.
    Touches: `domains/wishlist/service.py`

36. CREATE `spec_token` helpers in `domains/wishlist/service.py`
    Need: the customer confirms exactly what they saw.
    Build: `_spec_hash(variant, price_minor, currency)` = sha256 of canonical JSON of title, customer-facing options and price; `issue_spec_token` embeds customer id, variant id and hash via `issue_scoped_token` (purpose `wishlist_spec`, `spec_token_minutes`); `check_spec_token` verifies purpose, customer and variant.
    Touches: `domains/wishlist/service.py`

37. CREATE `cart_preview` in `domains/wishlist/service.py`
    Need: live spec, live price, availability and a token.
    Build: strip internal keys from `variant.attributes` using the internal-key set in `domains/catalog/schemas.py`; price via `orders_service.preview_lines` for one line in `orders_service.resolve_currency`; owner scoped (404 for others).
    Touches: `domains/wishlist/service.py`

38. CREATE `move_to_cart` in `domains/wishlist/service.py`
    Need: wrong-size purchases are prevented and the move is single use.
    Build: lock the wishlist row (`for_update=True`); verify the spec token against a freshly computed hash, else `SpecChangedError` with a fresh preview; refuse any `availability` other than `available` with `VariantUnavailableError`; resolve the active cart (create one if none) and call `orders_service.add_item`; delete the wishlist row in the same transaction.
    Touches: `domains/wishlist/service.py`

39. CREATE `domains/wishlist/router.py` with prefix `/wishlist`
    Need: the customer contract.
    Build: `GET ""`, `POST "/items"` (201 on add, 200 when present), `POST "/merge"`, `DELETE "/items/{variant_id}"` (204), `GET "/items/{variant_id}/cart-preview"`, `POST "/items/{variant_id}/move-to-cart"`; all `Depends(require_customer)`, `@limit("default")`, `responses={}` documenting 404 and 409 codes.
    Touches: `domains/wishlist/router.py`

40. MOUNT `wishlist_router` in `main.py`
    Need: serve the routes.
    Build: import and include.
    Touches: `main.py`

41. ADD a restock stamp in `domains/catalog/printify_sync.py: apply_availability_sync`
    Need: the digest must know which variants just came back.
    Build: inside the loop that already compares `provider_enabled` and `provider_available` (around line 800), record variants that were unavailable (`provider_available is False` or `provider_enabled is False`) and are now enabled and available; after the loop call `wishlist_repository.mark_restocked(db, ids, now)`.
    Touches: `domains/catalog/printify_sync.py`

42. CREATE `thumbnail_url` in `domains/catalog/image_service.py`
    Need: tiny email thumbnails from the existing renditions.
    Build: choose the smallest rendition with width at least the target (96), fall back to the original; return an absolute URL; `None` when no image.
    Touches: `domains/catalog/image_service.py`

43. CHECK `core/config.py: image_rendition_widths` default includes a width of 160 or less
    Need: a 96 pixel thumbnail should not download a 1200 pixel image.
    Build: if the default has no small width, add 96 to the default tuple; the existing `run_image_renditions` backfills.
    Touches: `core/config.py`

44. CREATE `domains/wishlist/digest.py: build_digest`
    Need: the weekly payload per customer.
    Build: for a customer, take eligible items (`restocked_at` not null and `notified_at` null or older than `restocked_at`), re-check each with `availability_state` (skip anything not `available`), order by `restocked_at` desc, return the first `wishlist_digest_max_items()` plus `more_count` and the ids of all eligible items.
    Touches: `domains/wishlist/digest.py`

45. CREATE `enqueue_wishlist_digest` in `workers/dispatch.py`
    Need: exactly-once intent per customer per week.
    Build: dedupe key `wishlist-digest:{customer_id}:{iso_year}-W{iso_week}`; passes `customer_id` so `_send` applies the `wishlist_alerts` gate.
    Touches: `workers/dispatch.py`

46. CREATE the `wishlist_digest` pair in `domains/notify/templates/emails/` and register it
    Need: a text-first email with tiny images, in the merged Jinja system.
    Build: `wishlist_digest.txt.j2` (subject, preview line, text list) and `wishlist_digest.html.j2` on `layouts/message.html.j2`; each row has a 64 by 64 image with alt text and explicit width and height, product title and option text, a link to `{{ link }}`; a "See all N items" button when `more_count > 0`; `TEMPLATE_META` entry (`CUSTOMER`, `WISHLIST_ALERTS`, optional, defaults for `name`, `more_count`, `unsubscribe_url`) and a `SAMPLE_CONTEXTS` entry.
    Touches: `domains/notify/templates/emails/wishlist_digest.*.j2`, `domains/notify/registry.py`, `domains/notify/samples.py`

47. CREATE `run_wishlist_digest` and `run_wishlist_digest_wrapper` in `workers/tasks/sync.py`
    Need: the Saturday sweep in the same shape as the other sweeps.
    Build: return `{"skipped": "not_digest_window"}` unless `now` is Saturday UTC between 10:00 and 15:59; take up to `wishlist_digest_batch()` customers with eligible items (verified email, not deleted), enqueue a digest, then `mark_notified` on every eligible item of that customer in the same flush; flush only, the caller commits; register the taskiq task like its neighbours.
    Touches: `workers/tasks/sync.py`

48. SCHEDULE `wishlist_digest` in `workers/scheduler.py: main`
    Need: hourly runs across the Saturday window.
    Build: `await sync.wishlist_digest.schedule_by_cron(source, "0 10-15 * * 6")` with a comment that the serverless mirror must be called hourly.
    Touches: `workers/scheduler.py`

49. CREATE `POST /internal/sync/wishlist-digest` in `domains/ops/router.py`
    Need: serverless mirror, same as the other sweeps.
    Build: copy the existing mirror shape (`_require_pull_secret`, `@limit("default")`) calling `run_wishlist_digest`.
    Touches: `domains/ops/router.py`

### Phase D. Reviews and ratings core

50. CREATE enums and models in `domains/reviews/models.py`
    Need: reviews, their append-only history, and per-order-item requests.
    Build: `ReviewStatus` (`pending`, `approved`, `rejected`, `hidden`), `ReviewSource` (`customer`, `admin_entered`); `Review` with `customer_id` FK RESTRICT, `product_id` FK CASCADE, `order_id` FK RESTRICT, `order_item_id` FK SET NULL, `rating` SmallInteger CHECK 1..5, `title` String(120) null, `body` Text CHECK length 10..2000, `status`, `source`, `bulk_checkout` Boolean, `author_name` String(80), `anonymized_at` null, `flag_reasons` JSONB default `[]`, `submitted_at`, `edit_until`, `edit_count` SmallInteger CHECK 0..1, `edited_at` null, `moderated_at` null, `moderated_by` String(255) null, `store_reply` Text null, `store_reply_at` null, `store_reply_by` String(255) null; `UniqueConstraint(customer_id, product_id)`; partial index on `(product_id, submitted_at)` where status is approved; index on `(status, submitted_at)`. `ReviewEvent` append-only (`review_id` FK CASCADE, `from_status` null, `to_status`, `actor` String(255), `note` String(500) null, `created_at`). `ReviewRequest` (`customer_id`, `product_id`, `order_id`, `order_item_id` unique, `opens_at`, `expires_at`, `request_handled_at` null, `reminder_handled_at` null).
    Touches: `domains/reviews/__init__.py`, `domains/reviews/models.py`

51. ADD rating counter columns to `Product` in `domains/catalog/models.py`
    Need: aggregates with one source of truth, usable in SQL filters.
    Build: five `Integer` NOT NULL columns `rating_1_count` to `rating_5_count` (default 0, CHECK >= 0) and two stored generated columns via `Computed(..., persisted=True)`: `rating_count` (sum of the five) and `rating_avg` (`ROUND(1.0 * (r1 + 2*r2 + 3*r3 + 4*r4 + 5*r5) / NULLIF(r1+r2+r3+r4+r5, 0), 2)`), written dialect neutral so it runs on PostgreSQL and SQLite; index `(status, rating_avg)`.
    Touches: `domains/catalog/models.py`

52. REGISTER `domains.reviews.models` in `alembic/env.py: MODELS_MODULES` (after `domains.fulfillment.models`) and `tests/conftest.py: _schema`
    Need: registration rule; reviews FK orders and products.
    Build: add module string and import.
    Touches: `alembic/env.py`, `tests/conftest.py`

53. CREATE Alembic revision `x7f6e5d4a3b2_reviews.py` (down_revision `w6e5d4c3f2a1`)
    Need: tables, constraints, indexes, product counters and generated columns.
    Build: create the three tables and enums; add the five counter columns with `server_default='0'`; add the generated columns with `op.execute("ALTER TABLE products ADD COLUMN rating_count integer GENERATED ALWAYS AS (...) STORED")` and the same for `rating_avg numeric(3,2)`; downgrade drops them in reverse.
    Touches: `alembic/versions/x7f6e5d4a3b2_reviews.py`

54. CREATE `domains/reviews/errors.py`
    Need: stable codes with no purchase oracle.
    Build: `ReviewTargetNotFoundError` (404 `review_target_not_found`, used for not bought, not delivered and not yours), `ReviewWindowClosedError` (409 `review_window_closed`), `ReviewOrderNotEligibleError` (409 `review_order_not_eligible`, refunded or cancelled), `ReviewExistsError` (409 `review_exists`), `ReviewNotFoundError` (404 `review_not_found`), `ReviewEditUsedError` (409 `review_edit_used`), `ReviewEditWindowClosedError` (409 `review_edit_window_closed`), `ReviewNotEditableError` (409 `review_not_editable`, hidden), `InvalidReviewTransitionError` (409 `review_invalid_transition`); edit messages say to contact support.
    Touches: `domains/reviews/errors.py`

55. CREATE `domains/reviews/rules.py`
    Need: the state machine and the time math in one pure module.
    Build: `ALLOWED = {pending: {approved, rejected}, approved: {hidden, pending}, rejected: {approved, pending}, hidden: {approved}}`; `window_closes(opens_at)`, `edit_deadline(submitted_at)`, `public_name(first_name, last_name)` (first name plus last initial, "Verified buyer" when unknown), `aggregate_delta(old_status, new_status)`.
    Touches: `domains/reviews/rules.py`

56. CREATE `domains/reviews/filters.py: flag_reasons`
    Need: help moderators without deciding for them.
    Build: normalize with NFKC, casefold and zero-width stripping, then return a sorted list from `contains_link`, `contains_contact_info`, `blocked_term`, `repeated_characters`, `shouting`; blocked terms read once from `shared/data/blocked_terms.txt` with word-boundary matching.
    Touches: `domains/reviews/filters.py`

57. CREATE `shared/data/blocked_terms.txt`
    Need: the word list is owner-maintained data, not code.
    Build: a list of one term or phrase per line, comment lines allowed.
    Touches: `shared/data/blocked_terms.txt`

58. CREATE `domains/reviews/schemas.py`
    Need: separate request, public, customer and admin shapes.
    Build: `ReviewCreate(product_id, rating 1-5, title max 120 optional, body 10-2000)` with `extra="forbid"`; `ReviewBulkCreate(order_id, reviews: list[ReviewCreate] 1-20)`; `ReviewEdit(rating, title, body)` all optional with at least one set; `PublicReview(author_name, rating, title, body, submitted_at, store_reply, store_reply_at, verified: bool = True)`; `PublicReviewList(items, total, page, page_size, pages, rating_avg, rating_count, breakdown: dict[str,int])`; `MyReview` adds `status`, `edit_until`, `can_edit`, `edit_used`; `ReviewRequestView(order_id, order_number, product_id, product_slug, product_title, image_url, expires_at, days_left)`; admin: `AdminReview`, `AdminReviewDetail(events)`, `ModerateRequest(to_status, note)`, `ReplyRequest(text 1-1000)`, `AdminEdit`, `InjectRequest(order_item_id, rating, title, body, status = approved, note, customer_consented: Literal[True])`.
    Touches: `domains/reviews/schemas.py`

59. CREATE `domains/reviews/repository.py` (reads and writes)
    Need: all review SQL, no N+1.
    Build: `get_for_customer(db, customer_id, review_id, for_update=False)`, `get_by_customer_product(...)`, `requests_for_customer_product(...)`, `list_requests_open(db, customer_id, now, limit, offset)`, `list_mine(...)`, `list_public(db, product_id, sort, limit, offset)` which always filters `status = approved`, `public_breakdown(db, product_id)`, `admin_list(db, filters, limit, offset)`, `add_event(db, review_id, from_status, to_status, actor, note)`.
    Touches: `domains/reviews/repository.py`

60. CREATE `bump_rating` in `domains/reviews/repository.py`
    Need: atomic counter changes with no read-modify-write.
    Build: `UPDATE products SET rating_{star}_count = rating_{star}_count + :delta WHERE id = :id` using `getattr(Product, f"rating_{star}_count")` after validating `star` is an int 1..5; never string-built SQL.
    Touches: `domains/reviews/repository.py`

61. CREATE `open_requests_for_order` in `domains/reviews/service.py`
    Need: deliveries open review windows.
    Build: for each `OrderItem` with a non-null `variant_id`, resolve its product, insert a `ReviewRequest` (`opens_at = now`, `expires_at = now + review_window_days`) with `ON CONFLICT (order_item_id) DO NOTHING` semantics (insert-or-ignore, dialect safe).
    Touches: `domains/reviews/service.py`

62. CALL `open_requests_for_order` from `domains/fulfillment/service.py: apply_update` in the `DELIVERED` branch
    Need: the hook, without ever blocking the delivery update.
    Build: run it inside `db.begin_nested()`; on any exception log it and `ops_service.record_failure("reviews.open_requests", str(order_id), ...)` and continue.
    Touches: `domains/fulfillment/service.py`

63. CREATE `eligibility` in `domains/reviews/service.py`
    Need: one rule that submit, listing and the request sweep share, with reason codes.
    Build: given customer and product, find the request with the latest `expires_at`; none gives `review_target_not_found`; `expires_at <= now` gives `review_window_closed`; order status `CANCELLED` or `REFUNDED` gives `review_order_not_eligible`; an existing review gives `review_exists`.
    Touches: `domains/reviews/service.py`

64. CREATE `submit` in `domains/reviews/service.py`
    Need: create one review.
    Build: run `eligibility`; compute `flag_reasons`, `author_name`, `edit_until`, `bulk_checkout` (more than one distinct `product_id` among the order's requests); insert as `pending`; write a `ReviewEvent`; enqueue the thank-you; catch `IntegrityError` on the unique constraint as `ReviewExistsError`.
    Touches: `domains/reviews/service.py`

65. CREATE `submit_bulk` in `domains/reviews/service.py`
    Need: one call covers a multi-product checkout, each review stored individually.
    Build: verify the order belongs to the customer (404 otherwise); `begin_nested()` per item so one failure never blocks the others; return per-item `created | error_code`; `bulk_checkout` true on every stored review when the order has more than one distinct product; enqueue one thank-you for the whole call.
    Touches: `domains/reviews/service.py`

66. CREATE `change_status` in `domains/reviews/service.py`
    Need: the only function allowed to change `Review.status`.
    Build: validate against `rules.ALLOWED` (else `InvalidReviewTransitionError`); set status, `moderated_at`, `moderated_by`; write the `ReviewEvent`; apply `bump_rating` for the delta from `rules.aggregate_delta`; all in the caller's transaction.
    Touches: `domains/reviews/service.py`

67. CREATE `edit_once` in `domains/reviews/service.py`
    Need: exactly one customer edit, enforced by the database.
    Build: reject hidden reviews, then run a conditional `UPDATE reviews SET rating=..., title=..., body=..., edit_count=1, edited_at=:now WHERE id=:id AND customer_id=:c AND edit_count=0 AND edit_until>=:now`; zero rows means decide the error (`review_edit_used` when `edit_count = 1`, otherwise `review_edit_window_closed`); then recompute flags and call `change_status(..., pending)` when it was approved, rejected or pending.
    Touches: `domains/reviews/service.py`

68. CREATE `list_requests` and `list_mine` in `domains/reviews/service.py`
    Need: what the customer can still review and what they have written.
    Build: `list_requests` returns unexpired requests without a review, grouped by order; `list_mine` returns own reviews in every status with `can_edit` computed from `edit_count`, `edit_until` and status.
    Touches: `domains/reviews/service.py`

69. CREATE `list_public` in `domains/reviews/service.py`
    Need: storefront reviews, approved only.
    Build: product must be ACTIVE (else 404 `product_not_found`); sorts `newest`, `highest`, `lowest`; include `rating_avg`, `rating_count` and the five-way `breakdown` from the product counters.
    Touches: `domains/reviews/service.py`

70. CREATE `domains/reviews/router.py` with prefix `/reviews`
    Need: customer and public contract.
    Build: `GET /requests`, `GET /mine`, `POST ""` (201), `POST /bulk` (200 with per-item results), `PATCH /{review_id}`, and public `GET /products/{slug}`; writes use `@limit("review_write")`; every other route `@limit("default")`; cross-owner access is 404.
    Touches: `domains/reviews/router.py`

71. MOUNT `reviews_router` in `main.py`
    Need: serve the routes.
    Build: import and include.
    Touches: `main.py`

72. ADD rating fields to `ProductResponse` in `domains/catalog/schemas.py` and to `domains/catalog/router.py: _view`
    Need: storefront and admin responses show the average and count.
    Build: `rating_avg: float | None`, `rating_count: int`; the admin dict view includes them too.
    Touches: `domains/catalog/schemas.py`, `domains/catalog/router.py`

73. ADD `min_rating` and `sort` to the search layer (`domains/catalog/search_repository.py: SearchFilters, _where, _order`, `search_service.search` and `GET /catalog/search` in `router.py: _search_filters`)
    Need: the search filter.
    Build: `min_rating: float | None = Query(None, ge=1, le=5)` and a `rating` value on the existing search `sort`; `SearchFilters` gets `min_rating` and `_where` adds `rating_count >= review_filter_min_count() AND rating_avg >= :min` and, for `rating`, orders by `rating_avg DESC NULLS LAST, rating_count DESC, id`; applies to the items query and the total.
    Touches: `domains/catalog/router.py`, `domains/catalog/search_repository.py`, `domains/catalog/search_service.py`

74. GUARD against writes to counter columns in `domains/catalog/schemas.py: ProductUpdate` (and the sync writers)
    Need: nothing outside `bump_rating` may change ratings.
    Build: confirm `ProductUpdate` is `extra="forbid"` and has no rating fields; add that assertion as a test target.
    Touches: `domains/catalog/schemas.py`

### Phase E. Reviews admin

75. CREATE `admin_list` and `admin_detail` in `domains/reviews/service.py`
    Need: a moderation queue and a review with its full history.
    Build: filters `status`, `flagged`, `product_id`, `source`, date range; sort oldest-pending first; detail includes every `ReviewEvent`.
    Touches: `domains/reviews/service.py`

76. CREATE `moderate` in `domains/reviews/service.py`
    Need: status changes by an admin.
    Build: call `change_status` with actor `shared.audit.admin(subject)` and the note.
    Touches: `domains/reviews/service.py`

77. CREATE `set_reply` and `clear_reply` in `domains/reviews/service.py`
    Need: public store reply.
    Build: write `store_reply`, `store_reply_at`, `store_reply_by`; clearing nulls the three; an event row records both.
    Touches: `domains/reviews/service.py`

78. CREATE `admin_edit` in `domains/reviews/service.py`
    Need: admin can fix text or rating at any time.
    Build: apply fields, adjust the aggregate by `-old + new` when the review is approved, write an event with the actor; does not touch `edit_count`.
    Touches: `domains/reviews/service.py`

79. CREATE `inject` in `domains/reviews/service.py`
    Need: record feedback a customer sent by email.
    Build: the `order_item_id` must resolve to a delivered, non-refunded order item of a non-deleted customer; reject when a review for that customer and product exists; bypass the window; store `source = admin_entered`, `author_name` from the customer, `submitted_at = now`, `bulk_checkout` computed as in `submit`; status is the one the admin chose (default `approved`) through `change_status`; enqueue the `review_added` notice.
    Touches: `domains/reviews/service.py`

80. CREATE `domains/reviews/admin_router.py` with prefix `/admin/reviews`
    Need: admin contract.
    Build: `GET ""`, `GET "/{id}"`, `POST "/{id}/moderate"`, `PUT "/{id}/reply"`, `DELETE "/{id}/reply"` (204), `PATCH "/{id}"`, `POST "/inject"` (201); all `Depends(require_admin)`, `@limit("default")`.
    Touches: `domains/reviews/admin_router.py`, `main.py`

81. CALL `domains/admin/audit.py: record` from every mutating admin review route
    Need: attributable admin actions.
    Build: actions `review.moderate`, `review.reply`, `review.reply_clear`, `review.edit`, `review.inject` with `target_type="review"`, mirroring the call pattern in `domains/admin/router.py`.
    Touches: `domains/reviews/admin_router.py`

### Phase F. Review emails and sweeps

82. CREATE templates `review_request`, `review_reminder`, `review_thanks`, `review_added` in `domains/notify/templates/emails/` and register them
    Need: the four review emails, in the merged Jinja system.
    Build: `.txt.j2` and `.html.j2` pairs. `review_request` and `review_reminder` list the order's items with a link each to `/account/reviews?order={order_id}`; `review_thanks` thanks the customer by first name, names the product, states the review will appear after a quick check, and adds one or two lines that are true about the purchase (owner supplies them); no product grid, no discount, no countdown, no flattery; `review_added` states what was recorded on their behalf and how to ask for removal. `TEMPLATE_META`: the first three `REVIEWS` optional, `review_added` `ACCOUNT_SECURITY` mandatory (D14); matching `SAMPLE_CONTEXTS` entries.
    Touches: `domains/notify/templates/emails/review_*.j2`, `domains/notify/registry.py`, `domains/notify/samples.py`

83. CREATE `enqueue_review_request`, `enqueue_review_reminder`, `enqueue_review_thanks`, `enqueue_review_added` in `workers/dispatch.py`
    Need: exactly-once intent per event.
    Build: dedupe keys `review-request:{order_id}`, `review-reminder:{order_id}`, `review-thanks:{first_review_id}`, `review-added:{review_id}`; the first three pass `customer_id` for the `reviews` gate; `review_added` is the compulsory `account` category.
    Touches: `workers/dispatch.py`

84. CREATE `run_review_requests` and wrapper in `workers/tasks/sync.py`
    Need: send request and reminder emails once per order.
    Build: select requests with `request_handled_at IS NULL`, `opens_at + review_request_delay_days <= now` and `expires_at > now`, oldest first, bounded; group by order; skip orders that are cancelled or refunded; drop products already reviewed; enqueue one email per order; set `request_handled_at` on every row of the order (even when opted out); the reminder pass does the same with `review_reminder_day` and `reminder_handled_at`; flush only.
    Touches: `workers/tasks/sync.py`

85. CREATE `run_review_aggregates_reconcile` and wrapper in `workers/tasks/sync.py`
    Need: a backstop against counter drift.
    Build: one grouped query of approved reviews by product and rating compared with the product counters; rewrite any mismatch with an UPDATE; report `{"checked": n, "repaired": m}` and log each repair at warning level.
    Touches: `workers/tasks/sync.py`

86. SCHEDULE the two review sweeps in `workers/scheduler.py: main` and add mirrors in `domains/ops/router.py`
    Need: worker and serverless modes behave the same.
    Build: crons `30 9 * * *` for requests and `15 4 * * *` for the reconcile; routes `POST /internal/sync/review-requests` and `POST /internal/sync/review-aggregates`.
    Touches: `workers/scheduler.py`, `domains/ops/router.py`

### Phase G. Account integration

87. ADD `wishlist` and `reviews` sections to `domains/account/service.py: export_data`
    Need: the export must include everything held about the customer.
    Build: wishlist rows (variant sku, title, added date); reviews with rating, text, status, store reply, dates; review requests are omitted (derived from orders).
    Touches: `domains/account/service.py`

88. ADD wishlist, review request and review handling to `domains/account/service.py: delete_account`
    Need: D10.
    Build: delete the customer's `WishlistItem` and `ReviewRequest` rows; for each `Review` set `author_name = 'Verified buyer'` and `anonymized_at = now`; never change status or counters.
    Touches: `domains/account/service.py`

### Phase H. Documentation and operations

89. UPDATE `.env.example` with every new setting from task 1
    Need: operators can configure the features.
    Build: one commented line per variable with its default.
    Touches: `.env.example`

90. UPDATE `docs/api/notify.md` for the two new categories
    Need: the frontend contract for the preference screen and the new emails.
    Build: add `reviews` and `wishlist_alerts` to the email table, the controls table and the unsubscribe section, with a dated changelog entry.
    Touches: `docs/api/notify.md`

91. CREATE `docs/api/wishlist.md`
    Need: frontend contract.
    Build: every route, the `availability` enum, the spec-token confirm flow and the 409 `wishlist_spec_changed` payload.
    Touches: `docs/api/wishlist.md`

92. CREATE `docs/api/reviews.md`
    Need: frontend contract.
    Build: customer, public and admin routes, every error code, pagination, the bulk result shape.
    Touches: `docs/api/reviews.md`

93. UPDATE `docs/api/catalog.md`, `docs/api/customers.md`, `docs/api/account.md` and `docs/api/README.md`
    Need: changed contracts must be recorded.
    Build: catalog gets `min_rating`, `sort`, `rating_avg`, `rating_count`; customers records the two new email preference fields; account records the export and deletion changes; README links the two new files; each gets a dated changelog entry marked non-breaking.
    Touches: the four files listed

94. CREATE `docs/wishlist/spec.md` and `docs/reviews/spec.md` (the preference mental model stays in `docs/api/notify.md`)
    Need: the mental model for each domain.
    Build: follow the domain-spec skill sections (purpose, concepts, entities, behaviors, state machines, use cases, design decisions with tradeoffs, constraints and non-goals, side effects, glossary, changelog); reviews documents the status machine and the window and edit rules.
    Touches: the two spec files

95. ADD a short pointer to the two specs in `docs/plan.md`
    Need: keep the plan index current.
    Build: a two-line list with links.
    Touches: `docs/plan.md`

---

## Verification Tasks (read the code, trace the flow)

96. Verify every template in `TEMPLATE_META` has a category and the right mandatory flag
    Check: every `account_*` and order template is mandatory; the four new optional emails (`wishlist_digest`, `review_request`, `review_reminder`, `review_thanks`) are not; `review_added` is mandatory; no mandatory category can receive an unsubscribe token.
    Method: read `domains/notify/registry.py` against `domains/notify/unsubscribe.py: make_token` (it refuses categories outside `CATEGORY_DEFAULTS`).

97. Verify `workers/dispatch.py: _send` cannot suppress a compulsory category
    Check: ADMIN and compulsory templates never call `is_enabled`; optional templates without `customer_id` raise instead of sending.
    Method: trace each `enqueue_*` caller into `_send`.

98. Verify an unsubscribe token cannot act as a login token and a wishlist token cannot be reused for another variant
    Check: `unsubscribe.read_token` output is not accepted by `verify_token`; the spec token is bound to customer id and variant id.
    Method: read `core/security.py` decode paths and `wishlist/service.py` token helpers.

99. Verify the `marketing_emails` field and consent time are untouched
    Check: `RegisterRequest`, `PreferencesUpdate`, `CustomerProfileResponse` and `_set_marketing` are unchanged by this work.
    Method: `git diff` on `domains/customers`.

100. Verify the new categories reach export and deletion
    Check: `customer_preferences()` returns the new categories so the export lists them; `delete_account` deletes every `CustomerEmailPreference` row of the customer.
    Method: read `notify/service.py: customer_preferences` and `account/service.py`.

101. Verify every wishlist query is owner scoped
    Check: no repository function reads a row by `variant_id` alone for customer routes; cross-owner access reads as 404.
    Method: read `domains/wishlist/repository.py` and each service entry point.

102. Verify `move_to_cart` is single use under concurrency
    Check: the wishlist row is locked before the token check and deleted in the same transaction as the cart add; a second call finds no row.
    Method: trace `service.move_to_cart` and the repository lock.

103. Verify the spec hash covers what the customer sees
    Check: title, customer-facing options and price are in the hash; internal `provider_*` attributes are not.
    Method: read `_spec_hash` against the internal-key set in `domains/catalog/schemas.py`.

104. Verify the restock stamp fires only on a real unavailable to available flip
    Check: first-time `None` to `True` and `True` to `True` do not stamp; `False` to `True` and disabled to enabled do.
    Method: read the comparison block in `printify_sync.apply_availability_sync`.

105. Verify the digest cannot send twice for one week or after an opt-out
    Check: the dedupe key carries ISO year and week; `mark_notified` runs in the same flush as the outbox write; `_send` and `run_send_email` both check `wishlist_alerts`.
    Method: trace `run_wishlist_digest` into `dispatch` and the task.

106. Verify the only code that assigns `Review.status` is `change_status`
    Check: grep finds no other assignment in services, routers, tasks or admin code.
    Method: search for `.status =` on `Review` objects and for raw UPDATEs on `reviews`.

107. Verify the public review query cannot return a non-approved row
    Check: every function used by `GET /reviews/products/{slug}` and the breakdown filters on `status = approved`.
    Method: read `repository.list_public` and `public_breakdown`.

108. Verify the edit-once update is one atomic statement
    Check: the check and the increment are in the same UPDATE; there is no read-then-write window.
    Method: read `service.edit_once`.

109. Verify the 404 versus 409 split leaks nothing about purchases
    Check: not bought, not delivered and not yours all produce `review_target_not_found`; only a customer who truly has a request sees window or order errors.
    Method: trace `eligibility`.

110. Verify admin injection cannot create a review without a real delivered order item
    Check: `order_item_id` ownership, delivery, non-refund and customer-not-deleted are all checked before insert.
    Method: read `service.inject`.

111. Verify aggregate deltas for every transition
    Check: approved to hidden, approved to pending, rejected to approved, hidden to approved and admin rating edits each move exactly one star counter up and one down as expected.
    Method: tabulate `rules.aggregate_delta` against `change_status` and `admin_edit`.

112. Verify the hook in `fulfillment.service.apply_update` cannot roll back a delivery
    Check: the call is inside `begin_nested()` and failures are recorded, not raised.
    Method: read the DELIVERED branch.

113. Verify account deletion leaves counters and statuses untouched
    Check: reviews are anonymized only; wishlist, requests and preferences are deleted; export includes the new sections.
    Method: read `delete_account` and `export_data`.

114. Verify the rating filter applies to both the items query and the total
    Check: the same `WHERE` clause feeds `select` and `count`.
    Method: read `catalog/repository.py: list_products`.

115. Verify all new routes declare auth, `response_model`, status codes and documented error responses
    Check: the contracts skill's route checklist passes for every route in the three new routers and the admin router.
    Method: read each decorator.

116. Verify nothing in the new code uses an em dash, a TODO without a ticket, or a comment that restates code
    Check: comments explain why, per the comments skill; existing comments in touched files are preserved or updated.
    Method: search the diff.

---

## Validation Tasks (write and run)

Test conventions: files in `tests/`, SQLite by default, `_pg` suffix files run against `PAINT_TEST_DB_URL` (PostgreSQL) following `tests/test_catalog_concurrency_pg.py`. Production uses PostgreSQL, so every constraint, lock and generated column below also runs on PostgreSQL.

117. Run `alembic upgrade head`, `downgrade -1`, `upgrade head` for revisions `w6e5d4c3f2a1` and `x7f6e5d4a3b2` on PostgreSQL
     Input: a database seeded with customers that have `marketing_emails` true and false.
     Expected: all three round trips succeed; consent rows survive the round trip.
     Validates: 27, 53

118. Assert the generated rating columns on SQLite and PostgreSQL in `tests/test_reviews_aggregates.py`
     Input: set the five counters to known values.
     Expected: `rating_count` and `rating_avg` match hand-computed values on both engines; `rating_avg` is null at zero reviews.
     Validates: 51, 53

119. Assert category completeness in `tests/test_notify_templates.py`
     Input: iterate `TEMPLATE_META` including the five new emails.
     Expected: the new optional emails are non-mandatory in their categories, `review_added` is mandatory, and `CATEGORY_DEFAULTS` holds exactly `order_updates`, `marketing`, `reviews`, `wishlist_alerts`.
     Validates: 9, 82, 96

120. Call the preference routes in `tests/test_notify_api.py`
     Input: `GET`, then `PATCH` `{"reviews": false}`, `{"wishlist_alerts": false}`, `{"order_money": false}`, `{"nope": true}`.
     Expected: 200 with `reviews` and `wishlist_alerts` present; 200 with each change persisted and the others unchanged; 422 for the last two (strict body).
     Validates: 14, 15

121. Call `POST /email/unsubscribe` with a `wishlist_alerts` token in `tests/test_notify_api.py`
     Input: a valid `wishlist_alerts` token; a token for `marketing`; a tampered token; the same token twice.
     Expected: 200 `{unsubscribed: "wishlist_alerts"}` and only `wishlist_alerts` flips (`reviews`, `order_updates`, `marketing` unchanged); 400 for the tampered one; the second call is still 200.
     Validates: 9, 15, 98

122. Assert gating of the new emails in `tests/test_notify_dispatch.py`
     Input: opt a customer out of `reviews`, then enqueue `review_request`, `order_shipped` and `account_locked`; opt out of `wishlist_alerts` and enqueue a digest.
     Expected: no outbox row for `review_request` or the digest; rows for the other two; optional rows carry the unsubscribe link and one-click URL.
     Validates: 9, 45, 97

123. Assert default-on for the new categories in `tests/test_notify_service.py`
     Input: a fresh customer; `category_enabled` for `reviews` and `wishlist_alerts`; set both off then back on.
     Expected: both true by default; a choice equal to the default stores no row.
     Validates: 9

124. Assert export and deletion with the new categories in `tests/test_account_controls.py`
     Input: switch `reviews` off, export, delete the account.
     Expected: the export `email_preferences` shows `reviews: false` and `wishlist_alerts: true`; no preference rows remain after deletion.
     Validates: 9, 100

125. Call the wishlist routes in `tests/test_wishlist.py`
     Input: add the same variant twice, add a draft product's variant, add an unknown id, add past the cap, merge 25 ids.
     Expected: 201 then 200; 404 `variant_not_found`; 404; 409 `wishlist_full`; 422 for 25 ids; merge reports per-id results.
     Validates: 28, 29, 33, 34, 39, 101

126. Call the wishlist list in `tests/test_wishlist.py`
     Input: one available, one provider-unavailable, one archived-product variant.
     Expected: `available`, `unavailable` (still listed), `removed`; another customer's list never shows them.
     Validates: 31, 32, 101

127. Call cart preview and move-to-cart in `tests/test_wishlist.py`
     Input: preview, then move with the token; change the variant price and move with the old token; move an unavailable variant; move twice.
     Expected: item in cart and wishlist row gone; 409 `wishlist_spec_changed` with a fresh token; 409 `variant_unavailable`; second move 404 `wishlist_item_not_found`.
     Validates: 36, 37, 38, 102, 103

128. Run a concurrent double move in `tests/test_wishlist_concurrency_pg.py`
     Input: two simultaneous `move_to_cart` calls for one wishlist row.
     Expected: exactly one succeeds; the cart quantity increased once.
     Validates: 38, 102

129. Run a concurrent add past the cap in `tests/test_wishlist_concurrency_pg.py`
     Input: customer at 99 items, two simultaneous adds.
     Expected: no duplicate rows, no error other than `wishlist_full` or success, never more than 100 rows.
     Validates: 25, 33

130. Run the restock stamp in `tests/test_wishlist_digest.py`
     Input: `apply_availability_sync` with variants going false to true, true to true and first-seen.
     Expected: only the first set `restocked_at`.
     Validates: 41, 104

131. Run the digest in `tests/test_wishlist_digest.py`
     Input: a customer with 8 restocked variants (some sold out again), opted in, on a Saturday 11:00 UTC; the same run on a Wednesday; a second Saturday run; an opted-out customer.
     Expected: one email with 6 items and `more_count` 2 and none of the sold-out ones; skipped on Wednesday; no second email; nothing for the opted-out customer; all eligible rows have `notified_at` set.
     Validates: 44, 45, 46, 47, 105

132. Assert digest email markup in `tests/test_wishlist_digest.py`
     Input: render `wishlist_digest`.
     Expected: table layout, every `<img>` has width, height and alt, unsubscribe and manage links and the postal address present, the plain text part has the same links, "See all" button only when `more_count > 0`.
     Validates: 24, 46

133. Assert the thumbnail helper in `tests/test_image_renditions.py`
     Input: an image with renditions of 96, 480 and 1200 pixels; an image with none; a product without images.
     Expected: the 96 rendition URL; the original URL; `None`.
     Validates: 42, 43

134. Call review submit in `tests/test_reviews_submit.py`
     Input: delivered order within 60 days; day 61; not delivered; refunded; someone else's product; a second submit for the same product.
     Expected: 201 `pending` with `bulk_checkout` false; 409 `review_window_closed`; 404 `review_target_not_found`; 409 `review_order_not_eligible`; 404; 409 `review_exists`.
     Validates: 54, 61, 63, 64, 109

135. Call bulk submit in `tests/test_reviews_submit.py`
     Input: an order with three products, one of them already reviewed, one with a body too short.
     Expected: per-item results (one `created`, one `review_exists`, one validation error), the created review has `bulk_checkout = true`, one thank-you email enqueued.
     Validates: 65

136. Assert request opening in `tests/test_reviews_submit.py`
     Input: mark a fulfillment delivered through `apply_update`; force `open_requests_for_order` to raise.
     Expected: one request per order item with `expires_at = opens_at + 60 days`; the second case still marks the fulfillment delivered and records a dead letter.
     Validates: 61, 62, 112

137. Call the review edit rules in `tests/test_reviews_edit.py`
     Input: edit on day 3; second edit; edit on day 15 of a fresh review; edit of a hidden review.
     Expected: 200 and status back to `pending`; 409 `review_edit_used`; 409 `review_edit_window_closed`; 409 `review_not_editable`; messages mention contacting support.
     Validates: 54, 67, 108

138. Run concurrent edits in `tests/test_reviews_concurrency_pg.py`
     Input: two simultaneous edits of one review.
     Expected: exactly one succeeds; `edit_count = 1`.
     Validates: 67, 108

139. Assert the state machine in `tests/test_reviews_moderation.py`
     Input: every pair of statuses via `POST /admin/reviews/{id}/moderate`.
     Expected: allowed pairs return 200 and write an event; the rest return 409 `review_invalid_transition`; events are append-only and ordered.
     Validates: 55, 66, 76, 106

140. Assert public visibility in `tests/test_reviews_moderation.py`
     Input: one review in each status.
     Expected: `GET /reviews/products/{slug}` returns only the approved one; the owner's `GET /reviews/mine` returns all four; a draft product returns 404.
     Validates: 59, 68, 69, 107

141. Assert aggregate arithmetic in `tests/test_reviews_aggregates.py`
     Input: approve, hide, re-approve, admin-edit the rating on, and customer-edit reviews with ratings 5, 4 and 1.
     Expected: product counters, `rating_count`, `rating_avg` and the public `breakdown` match after every step.
     Validates: 60, 66, 78, 111

142. Run concurrent approvals in `tests/test_reviews_concurrency_pg.py`
     Input: 20 reviews of one product approved in parallel.
     Expected: counters sum to 20 with no lost update.
     Validates: 60

143. Run the reconcile sweep in `tests/test_reviews_aggregates.py`
     Input: corrupt a product's counters by hand.
     Expected: `run_review_aggregates_reconcile` reports a repair and restores them; a clean run reports zero repairs.
     Validates: 85

144. Call the catalog filter in `tests/test_reviews_search_filter.py`
     Input: products with 0, 2, 3 and 10 approved reviews at assorted averages; `min_rating=4`; `sort=rating`; the public total.
     Expected: only products with at least 3 reviews and average 4 or more; correct order; total matches items.
     Validates: 72, 73, 114

145. Assert catalog write protection in `tests/test_catalog_hardening.py`
     Input: `PATCH` a product with `rating_1_count` and `rating_avg` in the body.
     Expected: 422; counters unchanged.
     Validates: 74

146. Call admin injection in `tests/test_reviews_admin.py`
     Input: an item delivered 90 days ago; an undelivered item; a refunded order; a deleted customer; a duplicate; `customer_consented` false.
     Expected: 201 stored as `admin_entered` and `approved` with counters updated and a `review_added` email; 404 or 409 with the right codes for the invalid ones; 422 for the missing consent.
     Validates: 79, 110

147. Call admin reply, edit and audit in `tests/test_reviews_admin.py`
     Input: set a reply, clear it, edit text; a non-admin token on each route.
     Expected: public response shows the reply; events and `admin_audit` rows exist for each action; 401 or 403 for non-admins.
     Validates: 77, 78, 80, 81

148. Assert review emails in `tests/test_review_emails.py`
     Input: run `run_review_requests` at delivery plus 6 days, plus 8 days, plus 31 days (nothing reviewed), after a review, for a refunded order, and for an opted-out customer.
     Expected: nothing at day 6; one email listing every unreviewed item at day 8; one reminder at day 31; no further email; none for refunded or opted-out.
     Validates: 82, 83, 84

149. Assert the thank-you and added-notice in `tests/test_review_emails.py`
     Input: submit one review, bulk-submit three, admin-inject one for an opted-out customer.
     Expected: one thank-you per submit call; no product recommendations, no price, no coupon text in the rendered HTML; the `review_added` notice is delivered despite the `reviews` opt-out.
     Validates: 82, 83, 85

150. Assert account export and deletion in `tests/test_account_controls.py`
     Input: a customer with wishlist items, two reviews (one approved) and preferences; export; delete.
     Expected: export contains all three sections; after deletion wishlist, requests and preferences are gone, reviews remain `approved` with "Verified buyer", and product counters are unchanged.
     Validates: 87, 88, 113

151. Run the full suite on SQLite, then on PostgreSQL with `PAINT_TEST_DB_URL`
     Input: `pytest -q` both ways, plus the repo's lint and type checks.
     Expected: all green; no skipped `_pg` tests on the PostgreSQL run.
     Validates: 1 to 95

152. Boot the app in production mode with and without `API_PUBLIC_URL` and `COMPANY_POSTAL_ADDRESS`
     Input: `ENV=production` and the two variables unset, then set.
     Expected: startup fails closed when unset, succeeds when set.
     Validates: 2, 3

153. Smoke test the worker and serverless paths
     Input: call each new `POST /internal/sync/*` route with and without `X-Task-Secret`; start `workers/scheduler.py` against a test Redis and list the registered schedules.
     Expected: 401 or 403 without the secret and a result dict with it; the three new schedules are registered.
     Validates: 48, 49, 86

---

Total: 95 build tasks + 21 verifications + 37 validations = 153 tasks.
