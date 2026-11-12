# Paintacles: Refund Guards Plan (backend and storefront)

Format: `plan-creator` (atomic tasks, then verification, then validation). Conventions as in `docs/plan.md`. Task numbers are stable references. Tasks 1 to 40 are in `paintacles/backend`, tasks 41 to 61 are in `paintacles/frontend`. The change of mind rule (customers can no longer file `preference`) is already shipped and is not repeated here.

## Why

Every item is made to order and a refund involves no return. Printify covers faults on its side (misprint, damage, bad quality, and a lost parcel after an investigation) with a free reprint or, if the reprint fails, a refund paid into the Printify account, not back to the card. Its published window for a fault is 30 calendar days from delivery, with photos. It does not cover a wrong or incomplete address, a change of mind or a wrong size or colour. Today the backend lets a customer file `defect` or `lost` on any captured payment, at any time, with no photos, and shows the admin nothing about the order or the customer. Every approved request the supplier will not cover is a cash loss.

## Decisions this plan assumes

- **Customer-side delivery problems get no refund.** Two cases are one category: a wrong or incomplete address, and a parcel the tracking says was delivered. A `lost` request on a delivered order is refused by the API. An address mistake has no machine signal, so the admin rejects it with a standard reason. Both can still be refunded by an admin as goodwill (`POST /admin/{payment_id}/refunds`), which these rules never touch.
- **Rules apply to customer requests only.** The admin direct refund and the system hold-cancel (`system:hold-cancel`) skip them, exactly as they skip the open-request caps today.
- **What a customer may file, by fulfillment state** (`fulfilled` counts as shipped, because Printify's `fulfilled` means all items shipped):

| Reason | Fulfillment state | Result |
|---|---|---|
| `defect` | none, `created`, `routed`, `cancelled` | 409 `refund_too_early` |
| `defect` | shipped, fulfilled or delivered, inside the window | allowed |
| `defect` | past the window | 409 `refund_window_closed` |
| `lost` | none, `created`, `routed`, `cancelled` | 409 `refund_too_early` |
| `lost` | shipped, before `shipped_at` + 21 days | 409 `refund_too_early` (`meta.available_at`) |
| `lost` | shipped, 21 to 60 days after `shipped_at` | allowed |
| `lost` | shipped, after `shipped_at` + 60 days | 409 `refund_window_closed` |
| `lost` | delivered | 409 `refund_not_eligible` (`meta.reason: delivered`) |

- **Defect window:** 21 days after `delivered_at`. If tracking never says delivered, the clock starts at `shipped_at` + 14 days (assumed transit). The window is shorter than Printify's 30 days on purpose: it leaves nine days to review the request and file with the supplier.
- **Photos by email, not upload.** A `defect` approval needs the admin to confirm the photos were seen (`evidence_reviewed`). The admin can email the customer asking for photos from the queue. Upload storage is deferred.
- **A note is required** on every customer request (at least 10 characters after trimming). This is a breaking contract change.
- **Per-customer cap:** at most 10 open requests across all of one customer's payments, on top of the existing 5 per payment.
- **Admin facts are advisory.** Flags never block a decision. All thresholds in the flags are constants in `refund_rules.py`, not environment settings.
- **Fulfillment timestamps are receipt times.** `shipped_at` and `delivered_at` record when our system processed the provider update, not the carrier's own timestamp. The backfill uses `updated_at`, which is also approximate. Both are documented as such.
- **No scheduled job changes.** Nothing here adds or re-times a cron route, so the cron repo needs no pull request (checked again in task 73).

## Open questions (the plan proceeds on the defaults above unless you decide otherwise)

1. An order stuck in production for weeks cannot file a request (`refund_too_early`). The page tells the customer to contact support. Is that enough, or should the API allow `lost` on a routed order after a long wait?
1. Is 21 days before `lost` can be filed right for every destination? International parcels can be slower. A per-country table is deferred.
1. Ask Printify support in writing: (a) if you refund the customer in cash for a fault, do they still reimburse you or only reprint; (b) the claim deadline for a lost parcel; (c) whether account credit can pay for future orders. The answers may change how defect refunds should be offered.
1. A parcel mis-scanned as delivered will be refused with no refund path except goodwill. You decided this. The page says to contact support, and the admin can refund directly.

## Deferred (each needs its own plan)

- Reprint order from admin, so a fault can be replaced before it is refunded (Printify's own order of remedies).
- Photo upload on the request form (needs object storage and a retention rule, see the `cloudflare-r2` skill).
- Auto-closing a request that got no reply to the photo email. It needs a scheduled sweep, so it needs a cron route and a pull request in `paintacles/cron`.
- Claim outcomes: `ProviderClaim.status` has `opened`, `approved` and `denied`, and nothing in the code I read moves it. Task 74 traces this; recording outcomes is a separate plan.
- Using the carrier's own timestamps from the provider payload instead of our receipt time.
- Destination-specific `lost` windows.
- Address edit during the production hold.

## Review against principles

- **Money and order truth first (D1 in the storefront principles).** Each rule exists so no refund is approved that the business cannot recover or that contradicts the order's own tracking.
- **Explicit intent for money movement (principle 9).** Nothing becomes automatic. Customers still only ask, an admin still decides with a written reason and a confirmation. The new `evidence_reviewed` flag is a second explicit confirmation for a defect.
- **Pure rules.** The window and eligibility logic is a pure function of (reason, fulfillment facts, now, settings), so it is testable without a database and gives the same answer for the same inputs.
- **No N+1.** The admin queue enriches 100 rows with two batch queries, not 200 single ones (tasks 25, 26, 77).
- **Privacy.** The admin sees the destination country and postal code only, not the full address. Customer history is counts and totals. No new customer-visible field exposes any of it (task 67).
- **Customer-facing copy.** The email and page text never say "print on demand" and never name the fulfilment partner.
- **Not re-checked here:** I did not re-read the backend `principles.md` for this plan. Run `code-review` against it before merging.

## Task List: 61 problems → 89 tasks

### Fix Tasks (61)

#### Phase 1: Settings and data (backend)

1. Add `refund_window_days()` in `core/config.py`
   Problem: The defect window has no single source, so it would be hard-coded in the rules and the docs.
   Fix: Return `_env_int("REFUND_WINDOW_DAYS", 21, 1, 90)`, next to `order_hold_minutes()`.
   Touches: `core/config.py`

2. Add `refund_assumed_transit_days()` in `core/config.py`
   Problem: An order the tracking never marks delivered has no starting point for the defect window.
   Fix: Return `_env_int("REFUND_ASSUMED_TRANSIT_DAYS", 14, 1, 60)`.
   Touches: `core/config.py`

3. Add `refund_lost_after_days()` in `core/config.py`
   Problem: Nothing says how long after shipping a parcel must be missing before it counts as lost.
   Fix: Return `_env_int("REFUND_LOST_AFTER_DAYS", 21, 1, 120)`.
   Touches: `core/config.py`

4. Add `refund_lost_until_days()` in `core/config.py`
   Problem: A `lost` request has no upper bound, and a bound at or below the lower one would make every request fail.
   Fix: Return `_env_int("REFUND_LOST_UNTIL_DAYS", 60, 2, 365)` and raise `ConfigError` when the value is not greater than `refund_lost_after_days()`.
   Touches: `core/config.py`

5. Add `provider_claim_days()` in `core/config.py`
   Problem: The supplier's claim deadline (30 days from delivery) is not recorded anywhere the admin can see it.
   Fix: Return `_env_int("PROVIDER_CLAIM_DAYS", 30, 1, 120)`.
   Touches: `core/config.py`

6. Add `refund_max_open_per_customer()` in `core/config.py`
   Problem: The open-request caps are per payment, so one customer with many orders can flood the queue.
   Fix: Return `_env_int("REFUND_MAX_OPEN_PER_CUSTOMER", 10, 1, 100)`.
   Touches: `core/config.py`

7. Add `shipped_at` and `delivered_at` columns to `Fulfillment` in `domains/fulfillment/models.py`
   Problem: Only the order event timestamp records when delivery happened, so no window can be computed from the fulfillment.
   Fix: Add two `Mapped[datetime | None]` columns, `DateTime(timezone=True)`, `nullable=True`, below `carrier`.
   Touches: `domains/fulfillment/models.py: Fulfillment`

8. Add the migration `alembic/versions/e3f4a5b6c7d8_fulfillment_shipped_delivered_at.py`
   Problem: The new columns need a schema change and existing rows have no value.
   Fix: Set `revision = 'e3f4a5b6c7d8'` and `down_revision = 'd2e3f4a5b6c7'`, add both columns, backfill `shipped_at` from `updated_at` where status is `shipped`, `fulfilled` or `delivered`, backfill `delivered_at` from `updated_at` where status is `delivered`, and drop both columns in `downgrade()`.
   Touches: `alembic/versions/e3f4a5b6c7d8_fulfillment_shipped_delivered_at.py` (new)

9. Set `shipped_at` in `fulfillment/service.py` where the status becomes `FULFILLED` or `SHIPPED`
   Problem: The shipped time is never stored.
   Fix: In the branch at `if target == FulfillmentStatus.FULFILLED or target == FulfillmentStatus.SHIPPED:`, set `fulfillment.shipped_at = datetime.now(UTC)` when it is `None`, before the `repository.save` call is made, so a repeated provider report never moves it.
   Touches: `domains/fulfillment/service.py` (the status transition function that contains `{"delivered": True}`)

10. Set `delivered_at` in `fulfillment/service.py` where the status becomes `DELIVERED`
    Problem: The delivered time is never stored.
    Fix: In the `elif target == FulfillmentStatus.DELIVERED:` branch, set `fulfillment.delivered_at = datetime.now(UTC)` when it is `None`, and also set `shipped_at` to the same value when it is still `None` (a provider can report delivered without a shipped report).
    Touches: `domains/fulfillment/service.py`

#### Phase 2: Customer rules (backend)

11. Add `FulfillmentFacts` and `request_window()` in new `domains/payments/refund_rules.py`
    Problem: The rules need fulfillment state and times, and the payments service must not depend on a fulfillment ORM object in a pure function.
    Fix: Add a frozen dataclass `FulfillmentFacts(status: str, shipped_at: datetime | None, delivered_at: datetime | None)`, and `defect_window_closes_at(facts, window_days, transit_days) -> datetime | None` returning `delivered_at + window_days`, else `shipped_at + transit_days + window_days`, else `None`.
    Touches: `domains/payments/refund_rules.py` (new)

12. Add `RefundTooEarlyError`, `RefundWindowClosedError` and `RefundNotEligibleError` in `domains/payments/errors.py`
    Problem: A refused request has no typed error, so the router cannot give the customer a specific code.
    Fix: Add three exception classes each carrying `payment_id`, plus `available_at: datetime | None` on the first, `closed_at: datetime` on the second and `reason: str` on the third.
    Touches: `domains/payments/errors.py`

13. Reject a customer request when nothing has shipped in `refund_rules.check_customer_request()`
    Problem: A customer can file `defect` or `lost` while the order is still in production, when neither can be true.
    Fix: Add `check_customer_request(reason, facts, now)` and, as its first rule, raise `RefundTooEarlyError(available_at=None)` when `facts` is `None` or `facts.status` is not one of `shipped`, `fulfilled`, `delivered`.
    Touches: `domains/payments/refund_rules.py: check_customer_request()`

14. Reject `lost` on a delivered order in `refund_rules.check_customer_request()`
    Problem: The customer can claim a parcel is lost when tracking says it was delivered, and the supplier will deny it.
    Fix: Raise `RefundNotEligibleError(reason="delivered")` when `reason == "lost"` and `facts.status == "delivered"`.
    Touches: `domains/payments/refund_rules.py: check_customer_request()`

15. Reject `lost` before the minimum wait in `refund_rules.check_customer_request()`
    Problem: A customer can claim a parcel is lost the day after it ships.
    Fix: Raise `RefundTooEarlyError(available_at=shipped_at + refund_lost_after_days())` when `reason == "lost"` and `now` is before that time.
    Touches: `domains/payments/refund_rules.py: check_customer_request()`

16. Reject `lost` after the maximum wait in `refund_rules.check_customer_request()`
    Problem: A `lost` request has no deadline, so one can arrive months later when no supplier claim is possible.
    Fix: Raise `RefundWindowClosedError(closed_at=shipped_at + refund_lost_until_days())` when `reason == "lost"` and `now` is after that time.
    Touches: `domains/payments/refund_rules.py: check_customer_request()`

17. Reject `defect` after the window in `refund_rules.check_customer_request()`
    Problem: A `defect` request can be filed at any time, including after the supplier's 30-day claim deadline.
    Fix: Raise `RefundWindowClosedError(closed_at=...)` when `reason == "defect"` and `now` is after `defect_window_closes_at(...)`.
    Touches: `domains/payments/refund_rules.py: check_customer_request()`

18. Call `check_customer_request()` from `_create_refund_request()` in `domains/payments/service.py`
    Problem: The service never reads the order's fulfillment, so no rule can run.
    Fix: After the payment status check and before the cap checks, when `actor.startswith("customer:")`, import `get_for_order` from `domains.fulfillment.repository` inside the function (as `orders/service.py` does for its own cycle), build `FulfillmentFacts` from the row, and call `check_customer_request(reason.value, facts, datetime.now(UTC))`.
    Touches: `domains/payments/service.py: _create_refund_request()`

19. Map the three new errors to `AppError` in `domains/payments/router.py: request_refund()`
    Problem: The new exceptions would surface as 500.
    Fix: Add `except` branches returning 409 `refund_too_early` (with `meta.available_at`), 409 `refund_window_closed` (with `meta.closed_at`) and 409 `refund_not_eligible` (with `meta.reason`), using the same `AppError` meta argument as `variant_unavailable` in the orders router.
    Touches: `domains/payments/router.py: request_refund()`

20. Require a note in `RefundRequestCreate.note` in `domains/payments/schemas.py`
    Problem: A request can arrive with no explanation (`note: str | None`), so the admin has nothing to judge.
    Fix: Replace the field with `note: str = Field(..., min_length=10, max_length=500, description="What happened, plain text shown to the reviewer")`; whitespace is already stripped by the model config, so ten spaces fail.
    Touches: `domains/payments/schemas.py: RefundRequestCreate`

21. Add `open_request_count_for_customer()` in `domains/payments/repository.py`
    Problem: No query counts a customer's open requests across payments.
    Fix: Add `async def open_request_count_for_customer(db, customer_id) -> int` that counts `RefundRequest` rows with status `REQUESTED` joined through `Payment` to `Order` where `Order.customer_id == customer_id`.
    Touches: `domains/payments/repository.py`

22. Enforce the per-customer cap in `_create_refund_request()` in `domains/payments/service.py`
    Problem: The caps are per payment (`MAX_OPEN_REFUND_REQUESTS`, `MAX_REFUND_REQUESTS_PER_DAY`), so many orders bypass them.
    Fix: For a customer ask, resolve the customer from the order, and raise `TooManyRefundRequestsError(payment.id, refund_max_open_per_customer())` when `open_request_count_for_customer(...)` is at or above the limit; reuse the existing 409 `too_many_refund_requests` code.
    Touches: `domains/payments/service.py: _create_refund_request()`

#### Phase 3: Facts for the admin (backend)

23. Add `RefundFulfillmentFacts`, `RefundCustomerHistory` and `RefundContext` in `domains/payments/schemas.py`
    Problem: The admin response has no place for order or customer context.
    Fix: Add three `BaseModel` classes. Facts: `status`, `carrier`, `tracking_url`, `shipped_at`, `delivered_at`, `days_since_delivery`, `provider_claim_due_at`, `ship_to_country`, `ship_to_postal_code`. History: `requests_90d`, `approved_90d`, `approved_minor_90d`, `paid_minor_90d`. Context: `fulfillment`, `customer`, `flags: list[str]`.
    Touches: `domains/payments/schemas.py`

24. Add `context: RefundContext | None = None` to `AdminRefundRequestResponse` in `domains/payments/schemas.py`
    Problem: The queue row cannot carry the facts.
    Fix: Add the field; it stays `None` on decision responses and is set only by the list route.
    Touches: `domains/payments/schemas.py: AdminRefundRequestResponse`

25. Add `facts_for_orders()` in `domains/payments/repository.py` and `list_for_orders()` in `domains/fulfillment/repository.py`
    Problem: Fetching a fulfillment and an address per row would be one query each.
    Fix: Add `list_for_orders(db, order_ids) -> dict[UUID, Fulfillment]` (one `IN` query) and a payments-side `order_destinations(db, order_ids) -> dict[UUID, dict]` that selects only `id`, `customer_id` and `shipping_address` for the same ids.
    Touches: `domains/fulfillment/repository.py`, `domains/payments/repository.py`

26. Add `customer_history()` in `domains/payments/repository.py`
    Problem: Nothing summarises a customer's refund history across their orders.
    Fix: Add `async def customer_history(db, customer_ids, since) -> dict[UUID, RefundCustomerHistory]` that runs two grouped queries (requests and approved refunds with totals, and captured payment totals) over the last 90 days, all integer minor units.
    Touches: `domains/payments/repository.py`

27. Add `build_refund_context()` in `domains/payments/refund_rules.py`
    Problem: The flags would otherwise be computed in the router.
    Fix: Add a pure function taking a request, facts, history and `now`, returning `RefundContext`. Flags: `outside_provider_claim_window` (defect, `now` past `delivered_at + provider_claim_days()`), `repeat_requester` (`approved_90d >= 3`), `high_refund_share` (`paid_minor_90d > 0` and `approved_minor_90d * 4 >= paid_minor_90d`). Integer arithmetic only.
    Touches: `domains/payments/refund_rules.py: build_refund_context()`

28. Attach context in `service.list_refund_requests_admin()` and the list route
    Problem: The queue returns rows with no context.
    Fix: In `domains/payments/service.py`, after loading the rows call `facts_for_orders` / `list_for_orders` and `customer_history` once, build one `RefundContext` per row, and return it alongside each row. In `domains/payments/admin_router.py: list_refund_requests()`, pass the context into `_view(...)`.
    Touches: `domains/payments/service.py: list_refund_requests_admin()`, `domains/payments/admin_router.py: _view()`, `list_refund_requests()`

29. Limit the destination to country and postal code in `build_refund_context()`
    Problem: The admin needs the destination to judge an address mistake, but the full address is personal data.
    Fix: Read only the country and postal code keys from the `shipping_address` snapshot, using the key names the existing address snapshot already uses in `domains/orders/service.py`, and never copy any other key.
    Touches: `domains/payments/refund_rules.py: build_refund_context()`

30. Add the context summary to the `refund_requested` item in `domains/admin/service.py`
    Problem: The review queue says only "refund of X (reason) awaiting a decision".
    Fix: Extend `detail` with the fulfillment status, days since delivery and any flags, built from the same `build_refund_context()` call.
    Touches: `domains/admin/service.py` (the loop over `pending_refunds`)

#### Phase 4: Photos (backend)

31. Add `RefundApproveRequest` in `domains/payments/schemas.py`
    Problem: The approve route reuses `RefundDecisionRequest`, which has no way to confirm photo evidence.
    Fix: Add `class RefundApproveRequest(RefundDecisionRequest)` with `evidence_reviewed: bool = False`; keep `RefundDecisionRequest` for the reject route.
    Touches: `domains/payments/schemas.py`

32. Guard `approve_refund_request()` in `domains/payments/service.py`
    Problem: A defect can be approved without anyone confirming photos were seen.
    Fix: Add `EvidenceNotReviewedError` in `domains/payments/errors.py`, raise it when `request.reason == "defect"` and `evidence_reviewed` is not `True`, and write `evidence_reviewed` into the approval's adjustment event meta (not into the customer allowlist).
    Touches: `domains/payments/service.py: approve_refund_request()`, `domains/payments/errors.py`

33. Wire the new body and error in `domains/payments/admin_router.py: approve_refund_request()`
    Problem: The route takes the old body and would return 500 for the new error.
    Fix: Change the body type to `RefundApproveRequest`, pass `evidence_reviewed` through, and map `EvidenceNotReviewedError` to 422 `evidence_not_reviewed` in `_errors()`.
    Touches: `domains/payments/admin_router.py: approve_refund_request()`, `_errors()`

34. Add the `refund_evidence_needed` template entry in `domains/notify/registry.py`
    Problem: The notify registry has no email asking for photos.
    Fix: Add `"refund_evidence_needed": TemplateMeta(CUSTOMER, ORDER_MONEY, True)`, mirroring `"refund_declined"`.
    Touches: `domains/notify/registry.py`

35. Add the `refund_evidence_needed` email template files
    Problem: The registered template has no content.
    Fix: Create the template beside the `refund_declined` one (locate with `rg -l refund_declined emails domains/notify`), with order number, requested date and amount in the context, a plain ask to reply to this email with clear photos of the item and its packaging, and a request to keep both until the decision. No mention of print on demand or the supplier.
    Touches: `emails/` (new template files)

36. Add `enqueue_refund_evidence_request()` in `workers/dispatch.py`
    Problem: There is no outbox function for the new email.
    Fix: Mirror `enqueue_refund_decision` with the key `f"refund-evidence:{request_id}:{utc_date}"` and the template `refund_evidence_needed`, so a repeated click on the same day sends one email.
    Touches: `workers/dispatch.py`

37. Add `request_refund_evidence()` in `domains/payments/service.py`
    Problem: The admin cannot ask for photos from the queue.
    Fix: Lock the request with `_open_request_locked`, record the adjustment `{"evidence_requested": str(request.id)}` through `orders_service.record_adjustment`, and enqueue the email through `dispatch.enqueue_refund_evidence_request` in the same transaction. The request stays `requested`.
    Touches: `domains/payments/service.py`

38. Add `POST /admin/refund-requests/{request_id}/request-evidence` in `domains/payments/admin_router.py`
    Problem: The service function has no route.
    Fix: Add the route with `@limit("default")` and `Depends(require_admin)`, returning `AdminRefundRequestResponse`; unknown id answers 404 `refund_request_not_found`, a decided request answers 409 `refund_request_not_open`.
    Touches: `domains/payments/admin_router.py`

#### Phase 5: Contract (backend)

39. Update `docs/api/payments.md` for every contract change
    Problem: The docs must change in the same change as the routes (repo rule).
    Fix: Document the required `note`, the three new 409 codes with their `meta`, the rules table, the admin list `context` block and flags, the approve body `evidence_reviewed` and `422 evidence_not_reviewed`, the new `request-evidence` route, the new settings, and a BREAKING changelog entry that says fulfillment times are receipt times.
    Touches: `docs/api/payments.md`

40. Regenerate `openapi.json` with `scripts/export_openapi.py`
    Problem: The committed schema must match the routes.
    Fix: Run `uv run python scripts/export_openapi.py` and commit the result.
    Touches: `openapi.json`

#### Phase 6: Storefront (paintacles/frontend)

41. Copy the contract from the backend into the storefront
    Problem: The generated client must come from the backend's `openapi.json`.
    Fix: Copy `openapi.json` and `docs/api/payments.md` byte for byte into `openapi.json` and `src/docs/api/payments.md`, then run `pnpm api:generate`.
    Touches: `openapi.json`, `src/docs/api/payments.md`, `src/lib/api/generated`

42. Add a minimum to `LIMITS.refundNote` in `src/lib/field-limits.ts`
    Problem: The note limit has a maximum only, but the API now needs at least 10 characters.
    Fix: Change the entry to `{ min: 10, max: 500, from: [...] }`.
    Touches: `src/lib/field-limits.ts`

43. Require the note in `refundSchema()` in `src/lib/orders/refund.ts`
    Problem: The form lets an empty note through and the API now refuses it.
    Fix: Add a rule that fails when `characterCount(text.trim()) < LIMITS.refundNote.min`, with a new message `refund_note_too_short`.
    Touches: `src/lib/orders/refund.ts: refundSchema()`, `messages/en.json`

44. Add the new error codes to `refundErrorMessage()` in `src/lib/orders/refund.ts`
    Problem: The new 409 codes would show the generic error.
    Fix: Add cases for `refund_too_early` (with the `available_at` date), `refund_window_closed`, `refund_not_eligible` and `evidence_not_reviewed`, each with a plain message in `messages/en.json` that names no supplier.
    Touches: `src/lib/orders/refund.ts: refundErrorMessage()`, `messages/en.json`

45. Add `refundReasonsFor()` in `src/lib/orders/refund.ts`
    Problem: The form always offers `defect` and `lost`, including `lost` on a delivered order.
    Fix: Return `[]` when `order.fulfillment` is missing or its status is not `shipped`, `fulfilled` or `delivered`, `['defect']` when delivered, and `['defect', 'lost']` otherwise.
    Touches: `src/lib/orders/refund.ts`

46. Replace the boolean in `canAskRefund()` with `refundAvailability()` in `src/lib/orders/refund.ts`
    Problem: The form shows for `paid` and `routed` orders even though the API now refuses before shipping.
    Fix: Return `'none'` for unpaid or cancelled orders and while the customer can still cancel, `'after-ship'` when the order is paid but nothing has shipped, and `'form'` otherwise; update the caller in `src/routes/orders/[id]/+page.svelte`.
    Touches: `src/lib/orders/refund.ts`, `src/routes/orders/[id]/+page.svelte`

47. Use the reasons and add guidance in `src/lib/components/orders/RefundForm.svelte`
    Problem: The reason list is fixed and the form does not say what to expect.
    Fix: Build the options from `refundReasonsFor(order)`, mark the note required, and add helper text: keep the item and packaging, we may ask for photos by email, and the window length.
    Touches: `src/lib/components/orders/RefundForm.svelte`, `messages/en.json`

48. Show the pre-shipment hint in `src/lib/components/orders/RefundSection.svelte`
    Problem: A paid order that has not shipped shows nothing, so the customer does not know when they can ask.
    Fix: When `refundAvailability()` is `'after-ship'`, render one line: "You can ask for a refund once your order has shipped."
    Touches: `src/lib/components/orders/RefundSection.svelte`, `messages/en.json`

49. Send a required note in `requestRefund()` in `src/lib/api/refunds.ts`
    Problem: The body sends `note: ... || null`, which the API now refuses.
    Fix: Send `note: input.note.trim()`.
    Touches: `src/lib/api/refunds.ts: requestRefund()`

50. Update the returns page copy in `src/lib/legal/returns.ts` and `messages/en.json`
    Problem: The page does not say who is responsible for a wrong address, that a delivered parcel is not refunded, the time limit, or that photos are needed.
    Fix: Add `help_returns_*` messages and sections for the window, photos, a wrong address, and tracking that says delivered, with the contact link for anything unusual. Customer text only: no supplier name, no "print on demand".
    Touches: `src/lib/legal/returns.ts`, `messages/en.json`

51. Update the Terms refunds section in `src/lib/legal/terms.ts` and `messages/en.json`
    Problem: The Terms (`legal_terms_refunds_*`) must match the page and the API.
    Fix: State the request window, the photo requirement, that a wrong address and a parcel tracked as delivered are not refunded, and keep the existing line that statutory rights are not limited.
    Touches: `src/lib/legal/terms.ts`, `messages/en.json`

52. Update the FAQ answers in `src/lib/legal/faq.ts` and `messages/en.json`
    Problem: The FAQ does not cover a delivered-but-missing parcel or a wrong address.
    Fix: Add two questions to the refunds group and keep each answer to two sentences.
    Touches: `src/lib/legal/faq.ts`, `messages/en.json`

53. Set `LEGAL_UPDATED` in `src/lib/legal/updated.ts`
    Problem: The terms and help pages change, and the date shown must change with them.
    Fix: Set the constant to the release date.
    Touches: `src/lib/legal/updated.ts`

54. Extend `src/lib/api/admin-payments.ts`
    Problem: The admin client has no function for the new route and the approve call has no evidence field.
    Fix: Add `requestRefundEvidence(client, requestId)` calling the generated SDK function, and add `evidenceReviewed: boolean` to `approveRefundRequest()`.
    Touches: `src/lib/api/admin-payments.ts`

55. Allow the new admin route in the proxy allowlist in `src/lib/server/admin-allowlist.ts`
    Problem: Browser mutations go through an allowlisted `/api/*` route, so the new admin call would be blocked.
    Fix: Add `POST /payments/admin/refund-requests/{request_id}/request-evidence` and update `admin-allowlist.spec.ts` to cover it and still reject its neighbours.
    Touches: `src/lib/server/admin-allowlist.ts`, `src/lib/server/admin-allowlist.spec.ts`

56. Show the context on each request in `src/routes/(admin)/admin/refunds/+page.svelte`
    Problem: The admin decides without the order or customer facts.
    Fix: Render a compact block per request: fulfillment status, delivered date and days since, tracking link, destination country and postal code, supplier claim deadline with days left, customer history, and the flags as badges.
    Touches: `src/routes/(admin)/admin/refunds/+page.svelte`, `messages/en.json`

57. Add the "Ask for photos" button in `src/routes/(admin)/admin/refunds/+page.svelte`
    Problem: The admin has no way to request photos from the queue.
    Fix: Add a button that calls `requestRefundEvidence`, disables itself on success, and shows a toast.
    Touches: `src/routes/(admin)/admin/refunds/+page.svelte`

58. Require the evidence checkbox for defects in `src/routes/(admin)/admin/refunds/+page.svelte`
    Problem: The approve action must send `evidence_reviewed` and the admin must mean it.
    Fix: Add a checkbox "I have seen the photos" shown for `defect` requests, send its value as `evidenceReviewed`, and keep the approve button disabled until it is checked.
    Touches: `src/routes/(admin)/admin/refunds/+page.svelte`

59. Add quick reject reasons in `src/routes/(admin)/admin/refunds/+page.svelte`
    Problem: The two customer-side cases are rejected often and the reason must be 10 or more characters each time.
    Fix: Add buttons that fill the reason: "Address on the order was incomplete or incorrect" and "Tracking shows the parcel was delivered".
    Touches: `src/routes/(admin)/admin/refunds/+page.svelte`, `messages/en.json`

60. Mirror the customer rules in the refund-request handler of `e2e/stub-api.mjs`
    Problem: The stub accepts requests the real API now refuses.
    Fix: Require a note of 10 or more characters, and return 409 `refund_too_early`, `refund_window_closed` and `refund_not_eligible` for fixtures marked shipped, old and delivered.
    Touches: `e2e/stub-api.mjs`

61. Add the admin facts and the new route to `e2e/stub-api.mjs`
    Problem: The admin e2e specs cannot see the context, the photo request or the evidence rule.
    Fix: Return a `context` block on the admin refund list, add the `request-evidence` route, and make approve answer 422 `evidence_not_reviewed` for a defect without the flag.
    Touches: `e2e/stub-api.mjs`

### Verification Tasks (13)

62. Verify `payments/service.py` imports no fulfillment module at load time
    Check: `domains/fulfillment/service.py` imports `domains.payments.service` at module level, so the new import in `_create_refund_request()` must be inside the function and must target `domains/fulfillment/repository.py`, which must not import anything from `domains.payments`.
    Method: Read both import blocks and run `rg "domains.payments" domains/fulfillment/repository.py`; start the app and import `main` to confirm no circular import.

63. Verify the rules run for customer asks only
    Check: `admin_refund()` (actor `admin:`) and the hold-cancel path (`system:hold-cancel`) skip `check_customer_request()` and the per-customer cap, so goodwill refunds and automatic cancels are unaffected.
    Method: Trace every caller of `_create_refund_request()` and read the `actor.startswith("customer:")` guard.

64. Verify `shipped_at` and `delivered_at` are written once
    Check: A replayed provider update, an illegal transition (`rejected_transition`) and a `shipped` report after `fulfilled` never move either timestamp.
    Method: Read the transition function from the rejected-transition early return to the end and trace each branch with a replayed event.

65. Verify the migration is reversible and the backfill is bounded
    Check: Upgrade adds two nullable columns, backfill touches only rows in the named statuses, and downgrade drops both with no data dependency.
    Method: Read the migration file and compare its `down_revision` to `alembic heads`.

66. Verify the new errors use the existing `AppError` meta shape
    Check: `meta` keys serialise the same way as `variant_unavailable` (ISO 8601 UTC strings for dates).
    Method: Read the `variant_unavailable` mapping in the orders router and `core` error types, then the three new branches.

67. Verify no customer-visible response carries admin context or evidence fields
    Check: `RefundRequestResponse` is unchanged, `context` exists only on `AdminRefundRequestResponse`, and the order history allowlist in `docs/api/orders.md` (the section that lists the `adjustment` keys shown) does not include `evidence_requested`, `evidence_reviewed` or `decision_reason`.
    Method: Read both schemas and the customer order-events serializer in `domains/orders/schemas.py`.

68. Verify the admin context fetch is two batch queries, not per row
    Check: `list_refund_requests_admin()` calls `list_for_orders`, `order_destinations` and `customer_history` once each, outside any loop over rows.
    Method: Read the function and count query calls for a page of 100.

69. Verify flag arithmetic uses integers only
    Check: `build_refund_context()` has no `float`, `/`, `round` or `Decimal` on money (`approved_minor_90d * 4 >= paid_minor_90d` is integer).
    Method: Read the function and `rg "float|round\(" domains/payments/refund_rules.py`.

70. Verify customer-facing text names no supplier and avoids the banned phrase
    Check: The email template, the new `messages/en.json` keys, the returns page, Terms and FAQ contain neither "Printify" nor "print on demand" (the Terms of Service may name the partner; the new text does not).
    Method: Run `rg -i "printify|print on demand" emails messages/en.json src/lib/legal` and read every hit.

71. Verify the storefront uses generated types and imports the API only through `#lib/api/index.ts`
    Check: No hand-written type for `RefundContext` or the new routes, and `pnpm lint` passes the import rule.
    Method: Read the new code in `src/lib/api/admin-payments.ts` and the admin page imports.

72. Verify the proxy allowlist grants exactly one new route
    Check: Only the `request-evidence` POST is added and no wildcard widens access to other admin payment routes.
    Method: Read the diff of `src/lib/server/admin-allowlist.ts` and the spec.

73. Verify no scheduled job changed
    Check: No change to `workers/scheduler.py`, `docs/cron/jobs.json` or an `/internal/*` route, so the cron repo rule does not apply.
    Method: Run `git diff --stat -- workers docs/cron` and `uv run pytest tests/test_cron_manifest.py`.

74. Verify what moves `ProviderClaim.status` today
    Check: Whether any code path sets `ClaimStatus.APPROVED` or `DENIED`, so the Deferred item states the gap accurately.
    Method: Run `rg "ClaimStatus\." domains workers` and trace each write.

### Validation Tasks (15)

75. Run a parametrized table test of the customer rules in `tests/test_refund_rules.py`
    Input: Cases for each row of the rules table, with boundary times: `defect` at window day 21 and 22, `lost` at 20 and 21 days after shipping, 60 and 61 days after shipping, `lost` on delivered, and `created`, `routed`, `cancelled` and no fulfillment.
    Expected: Allowed, or the exact 409 code and `meta`, with the pure function tested with no database.
    Validates: 11, 13, 14, 15, 16, 17

76. Call `POST /payments/{id}/refund-requests` through the API for each refusal code
    Input: A seeded delivered order asking `lost`, a routed order asking `defect`, and an old delivered order asking `defect`.
    Expected: 409 `refund_not_eligible`, 409 `refund_too_early`, 409 `refund_window_closed`, each with `meta`, and no `RefundRequest` row or order event written.
    Validates: 12, 18, 19

77. Assert the admin queue query count in `tests/test_refund_context.py`
    Input: 20 seeded requests across 10 customers, then list the queue.
    Expected: The number of SQL statements does not grow with the number of rows, and each row carries a `context`.
    Validates: 25, 26, 28, 68

78. Test the flags with seeded history
    Input: A customer with 3 approved refunds in 90 days, one with approved value at 25% of paid value, and a defect on an order delivered 31 days ago.
    Expected: `repeat_requester`, `high_refund_share` and `outside_provider_claim_window` appear on the right rows only.
    Validates: 27

79. Test the note boundaries
    Input: Notes of 0, 9, 10 and 500 characters, 501 characters, and ten spaces.
    Expected: 422 for 0, 9, 501 and ten spaces; 201 for 10 and 500.
    Validates: 20

80. Test the per-customer cap
    Input: One customer with open requests on two payments totalling 10, then an 11th.
    Expected: 409 `too_many_refund_requests`, and an admin direct refund for the same customer still succeeds.
    Validates: 21, 22, 63

81. Test the admin bypass
    Input: Admin direct refund with `refund_reason: lost` on a delivered order and on an order past every window.
    Expected: 201, since goodwill refunds are unaffected.
    Validates: 18, 63

82. Test the evidence guard
    Input: Approve a `defect` request without the flag, then with it; approve a `lost` request without it; reject a defect without it.
    Expected: 422 `evidence_not_reviewed`, then 200; 200; 200.
    Validates: 31, 32, 33

83. Test `request-evidence`
    Input: Call it twice in one day on an open request, once on a decided request, once with an unknown id, once with a customer token.
    Expected: One email in the outbox with the day key, 409 `refund_request_not_open`, 404 `refund_request_not_found`, 403, and the request still `requested`.
    Validates: 34, 35, 36, 37, 38

84. Run the migration up, down and up on a test database
    Input: `uv run alembic upgrade head`, `downgrade -1`, `upgrade head`, with a seeded delivered fulfillment row before the first upgrade.
    Expected: Both columns exist after upgrade with the backfilled value, are absent after downgrade, and the data survives the cycle.
    Validates: 7, 8

85. Replay a delivery in a fulfillment test
    Input: Apply a shipped update, then a delivered update, then the same delivered update again.
    Expected: `shipped_at` and `delivered_at` are set once and do not change on the replay.
    Validates: 9, 10, 64

86. Run the full backend suite and linters
    Input: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run python scripts/export_openapi.py --check`.
    Expected: All pass and the schema is current.
    Validates: 39, 40

87. Run the storefront unit and component tests
    Input: Add cases in `src/lib/orders/refund.spec.ts` (reasons per fulfillment state, note minimum, each new error message, `refundAvailability`) and in `src/lib/components/orders/RefundSection.svelte.spec.ts` (delivered order offers only `defect`, paid order shows the pre-shipment hint, empty note blocked), then run `pnpm test:unit`.
    Expected: All pass, including the allowlist spec.
    Validates: 42, 43, 44, 45, 46, 47, 48, 49, 55

88. Run the storefront static checks
    Input: `pnpm check`, `pnpm lint`, `pnpm knip`, `pnpm check:i18n`, `pnpm lint:i18n`, and `node scripts/check-attribution.mjs --range origin/main..HEAD`.
    Expected: All pass with 0 errors.
    Validates: 41, 50, 51, 52, 53, 54, 71

89. Run the end to end flows against the stub API
    Input: Extend `e2e/refund.e2e.ts` (delivered order shows only the defect reason, a too-early response shows its message) and the admin console spec (context block, "Ask for photos", evidence checkbox gates approve, quick reject reasons), then run `pnpm test:e2e` with `PW_CHROMIUM_PATH=/opt/pw-browsers/chromium`; finally use the `ui-testing` skill to walk the customer form and the admin queue in a real browser and read the console.
    Expected: All e2e specs pass with no console errors.
    Validates: 56, 57, 58, 59, 60, 61

---
Total: 61 fixes + 13 verifications + 15 validations = 89 tasks
