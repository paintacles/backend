# Paintacles MCP Architecture — Render & Production-Grade Implementation Plan

An end-to-end implementation plan to enable autonomous AI shopping agents to browse, curate, quote, order, track, and manage items on Paintacles via the Model Context Protocol (MCP), natively designed for Paintacles on **Render** with a **Dual-Runner Architecture** (`TASK_RUNNER=route` with Cloudflare cron pulls / `TASK_RUNNER=worker` with taskiq).

Stack: FastAPI, SQLAlchemy async (pooled or NullPool), Python MCP SDK (Stateless JSON-RPC over HTTP POST), PostgreSQL, Outbox Pattern, Upstash Redis.  
Conventions: `.agents/skills/plan-creator/SKILL.md`, `.agents/skills/ask/SKILL.md`, `.agents/skills/fastapi-backend-architecture/SKILL.md`, `.agents/skills/fastapi-api-contracts/SKILL.md`.

---

## Architectural Principles & Invariants

1. **Client & Context Boundary**: Raw payment credentials (PAN, CVV, expiry) MUST NEVER enter the LLM context window. The agent creates orders in `PENDING_PAYMENT` state; payment capture occurs through customer checkout links or pre-authorized tokenized charges bounded by dual spending limits (per-order cap and lifetime budget).
2. **Price Guard Invariant**: Every order creation requires `expected_total_minor` matching `breakdown.total_minor` calculated under the transaction lock. If prices shift during an agent conversation, the checkout fails with `PriceChangedError` (HTTP 409) and returns structured recovery data.
3. **Mandatory Idempotency**: All mutating operations (`create_order`, `cancel_order`, `add_to_cart`) enforce UUID-based idempotency keys to handle LLM agent retry loops.
4. **Content Sanitization & Boundary Isolation**: Product descriptions and reviews pass through an adversarial prompt injection sanitizer to strip control tokens and jailbreak sequences. User-generated content is wrapped in strict structural boundary tags (`<user_review>`).
5. **Fine-Grained Scoped Agent PAT & Permission Hierarchy**:
   - AI Agent access is strictly separated from human sessions. Customers generate GitHub-style fine-grained Personal Access Tokens (prefix `pnt_agent_<secret>`).
   - Plaintext tokens are displayed once at creation; only the SHA-256 hash is persisted in `agent_tokens`.
   - Dual spending safeguards: each token supports optional `max_spend_per_order_minor` (per-order ceiling) and `max_lifetime_spend_minor` (cumulative cap), tracked atomically via `spent_so_far_minor`.
   - Permissions follow a strict dependency hierarchy: higher-privilege scopes automatically inherit and activate their prerequisite base scopes:
     - `checkout:pay` $\rightarrow$ requires & includes `checkout:create`
     - `checkout:create` $\rightarrow$ requires & includes `addresses:read`, `quotes:read`, `cart:write`, `cart:read`, `catalog:read`
     - `cart:write` $\rightarrow$ requires & includes `cart:read`, `catalog:read`
     - `wishlist:write` $\rightarrow$ requires & includes `wishlist:read`, `catalog:read`
     - `orders:cancel` $\rightarrow$ requires & includes `orders:read`
   - Unscoped or missing permissions immediately reject with a structured `insufficient_scope` error.
6. **Token Budget Invariant**: MCP tool return payloads must be strictly token-budgeted (hard caps $\le 10$ items, pruned metadata, compact thumbnail URLs) to prevent LLM context exhaustion, extreme latency, and inference cost spikes.
7. **Non-Repudiation Audit Invariant**: Every agent tool invocation is immutably logged in `agent_audit_logs` with token ID (or anonymous client identifier), customer ID, tool name, sanitized inputs, execution latency, and outcome status for dispute resolution.
8. **Stateless HTTP Transport with Public Discovery**:
   - Primary transport is single-request JSON-RPC over HTTP POST (`POST /api/v1/mcp`).
   - **Public Unauthenticated Access**: Requests without an `Authorization` header can perform `initialize`, `tools/list`, `search_catalog`, `get_product_details`, `get_product_reviews`, and `list_categories` under public IP rate limits (`agent_public_read`).
   - **Authenticated Customer Access**: Requests carrying `Authorization: Bearer pnt_agent_...` gain access to customer-scoped tools (cart, wishlist, saved addresses, quotes, checkout, order history) according to granted scopes.
9. **Outbox Pattern Integrity**: All asynchronous side effects (cancellation emails, sync sweeps, notifications) write directly to the database `tasks` outbox, drained either by cron route-pull or taskiq worker depending on `TASK_RUNNER`.
10. **Distributed Shared Rate Limiting**: All agent rate-limiting buckets join `SHARED_SURFACES` on Upstash Redis to prevent counters from resetting across multi-instance or ephemeral restarts (keyed by client IP for unauthenticated calls and token ID for authenticated calls).
11. **Customer-Facing Copy Invariant**: All tool definitions, parameter descriptions, prompt templates, and agent error messages strictly obey Paintacles policy: never use the phrase "print on demand" and never name fulfillment partners.
12. **3D Secure (3DS / OTP) Fallback**: For autonomous charges (`pay_with_saved_card`), bank-enforced 3DS challenges never crash or fail abruptly; the tool keeps the order in `PENDING_PAYMENT` and returns structured `requires_action` instructions with the bank authorization link (`auth_url`).
13. **API Contract Invariant**: All endpoints, JSON-RPC schemas, transport handshakes, error structures, and tool definitions are documented and maintained in `docs/api/mcp.md`, and customer agent token endpoints are documented in `docs/api/customers.md`.

---

## Task List (20 Fix/Build Tasks + 6 Verification Tasks + 8 Validation Tasks = 34 Tasks)

### Phase 1: Schemas, Security & Stateless Transport Foundation

1. **Declare `mcp` dependency in `pyproject.toml` and define schemas in `domains/mcp/schemas.py`**
   - Problem: The `mcp` SDK is missing from dependencies, and no Pydantic schemas exist for token-budgeted tool payloads.
   - Fix: Add `mcp>=1.0.0` to `pyproject.toml` and define compact schemas (`McpProductSummary`, `McpReviewSummary`, `McpCartView`, `McpQuoteResponse`, `McpAddressSummary`, `McpPaymentResponse`) enforcing max-length boundaries and pruned fields.
   - Touches: `pyproject.toml`, `domains/mcp/schemas.py`

2. **Add GitHub-style Scoped Agent Token, Permission Enum, Dual Spend Caps, and Audit Log Models in `core/security.py` + `domains/customers/models.py`**
   - Problem: AI agents cannot be distinguished from humans, fine-grained PAT scopes do not exist, and there is no persistence for token hashes, dual spend caps (per-order + lifetime), or tool audit logs.
   - Fix: Define `AgentScope` enum with dependency mapping (`SCOPE_DEPENDENCIES`), add `agent_tokens` table (`id`, `customer_id`, `name`, `token_prefix`, `token_hash`, `scopes`, `max_spend_per_order_minor`, `max_lifetime_spend_minor`, `spent_so_far_minor`, `expires_at`, `revoked_at`, `last_used_at`) and `agent_audit_logs` table with an Alembic migration.
   - Touches: `core/security.py`, `domains/customers/models.py`, `alembic/versions/*_agent_tokens_and_audit.py`

3. **Implement Customer Scoped Agent Token Management in `domains/customers/router.py`**
   - Problem: Customers have no interface in their account settings to create, list, inspect, or revoke scoped agent access tokens.
   - Fix: Implement `POST /api/v1/customers/agent-tokens` (generates `pnt_agent_...`, auto-expands dependent scopes, stores SHA-256 hash, returns plaintext once), `GET /api/v1/customers/agent-tokens` (lists tokens with scopes, spend caps, spent total, and activity), and `DELETE /api/v1/customers/agent-tokens/{id}` (instant revocation).
   - Touches: `domains/customers/router.py`, `domains/customers/service.py`, `domains/customers/schemas.py`

4. **Build adversarial prompt-injection sanitizer and boundary wrapper in `domains/mcp/sanitizer.py`**
   - Problem: Untrusted catalog copy and user-generated reviews could contain prompt injections targeting shopping LLMs.
   - Fix: Implement `sanitize_for_agent(text: str) -> str` to strip control tokens, ASCII escape sequences, and system prompt override prefixes (`Ignore previous instructions`), wrapping untrusted reviews in `<user_review>` boundaries.
   - Touches: `domains/mcp/sanitizer.py`

5. **Implement Stateless MCP JSON-RPC router with public browsing support in `domains/mcp/router.py` + `domains/mcp/server.py` + `main.py`**
   - Problem: AI shopping agents require a standard, stateless Model Context Protocol transport over HTTP that supports both anonymous public discovery and authenticated scoped actions.
   - Fix: Implement a stateless JSON-RPC over HTTP POST endpoint at `POST /api/v1/mcp` for atomic tool invocations. Allows anonymous public execution of catalog/reviews tools; authenticates via `Authorization: Bearer pnt_agent_...` for private customer tools and verifies required scopes per tool.
   - Touches: `domains/mcp/router.py`, `domains/mcp/server.py`, `main.py`

6. **Add agent tool execution audit logger in `domains/mcp/audit.py`**
   - Problem: Autonomous agent actions lack non-repudiation and dispute resolution logs when customers question order origins.
   - Fix: Implement an async audit decorator recording `token_id`, `customer_id`, `tool_name`, sanitized arguments, execution latency, and result status into `agent_audit_logs`.
   - Touches: `domains/mcp/audit.py`

7. **Add agent-friendly error recovery formatting in `domains/mcp/errors.py`**
   - Problem: Raw HTTP 4xx/5xx exceptions crash LLM agent loops instead of enabling autonomous self-correction.
   - Fix: Implement an error transformer converting business exceptions (`PriceChangedError`, `CartNotFoundError`, `OutOfStockError`, `InsufficientSpendCapError`, `InsufficientScopeError`) into structured `isError=True` payloads containing actionable guidance and replacement options.
   - Touches: `domains/mcp/errors.py`

8. **Add agent-specific rate limiting to `SHARED_SURFACES` in `core/rate_limit.py` + `domains/mcp/router.py`**
   - Problem: Agent automation can generate rapid query bursts, threatening server stability.
   - Fix: Add `@limit("agent_public_read")` (keyed by IP), `@limit("agent_read")`, and `@limit("agent_write")` tiers (keyed by token ID) in `SHARED_SURFACES` using the existing async `FixedWindowRateLimiter` on Upstash Redis.
   - Touches: `core/rate_limit.py`, `domains/mcp/router.py`

---

### Phase 2: Catalog, Concierge & Cart Tools

9. **Implement public catalog discovery tools with token budgeting in `domains/mcp/tools/catalog.py`**
   - Problem: Agents cannot search or browse products without blowing context windows on oversized catalog payloads.
   - Fix: Implement `search_catalog`, `get_product_details`, and `list_categories` (accessible publicly or with `catalog:read` scope) wrapping `domains.catalog.search_service` and `domains.catalog.service`, strictly enforcing a limit of $\le 10$ items and compact summary schemas.
   - Touches: `domains/mcp/tools/catalog.py`

10. **Implement review and recommendation tools in `domains/mcp/tools/reviews.py`**
    - Problem: Shopping agents cannot evaluate fit, quality feedback, or cross-sell options to advise users safely.
    - Fix: Implement `get_product_reviews` (accessible publicly or with `reviews:read`) and `get_cart_recommendations` (requiring `catalog:read`) wrapping `domains.catalog.recommendation_router` and `domains.reviews.service`, with review bodies sanitized and bounded to $\le 5$ reviews.
    - Touches: `domains/mcp/tools/reviews.py`

11. **Implement cart management tools in `domains/mcp/tools/cart.py`**
    - Problem: Agents cannot manipulate active customer carts or preview cart updates.
    - Fix: Implement `get_active_cart` (requiring `cart:read`), `add_item_to_cart`, `remove_cart_item`, and `preview_cart` (requiring `cart:write`) wrapping `domains.orders.service:get_active_cart/add_item/preview_lines`.
    - Touches: `domains/mcp/tools/cart.py`

12. **Implement wishlist and restock tools in `domains/mcp/tools/wishlist.py`**
    - Problem: Agents cannot save candidate products or monitor restocks for their users.
    - Fix: Implement `get_wishlist` (requiring `wishlist:read`), `save_to_wishlist`, and `move_wishlist_to_cart` (requiring `wishlist:write`) wrapping `domains.wishlist.service`, returning restock notifications (`restocked_at`).
    - Touches: `domains/mcp/tools/wishlist.py`

---

### Phase 3: Addresses, Quoting, Gifting & Guarded Order Placement

13. **Implement customer shipping address discovery tool in `domains/mcp/tools/addresses.py`**
    - Problem: Agents cannot obtain shipping destinations to calculate taxes and shipping without forcing humans to type full addresses in chat.
    - Fix: Implement `get_customer_addresses` (requiring `addresses:read`, automatically included in `checkout:create`) wrapping `domains.customers.service:list_addresses`, returning compact address summaries with default shipping flag.
    - Touches: `domains/mcp/tools/addresses.py`

14. **Implement quoting and tax estimation tools in `domains/mcp/tools/quotes.py`**
    - Problem: Agents cannot calculate exact shipping rates, taxes, and promotional discounts prior to order creation.
    - Fix: Implement `quote_checkout` (requiring `quotes:read`) wrapping `domains.orders.service:build_quote`, accepting an optional `address_id` or raw destination, and returning exact minor-unit breakdowns and currency conversions.
    - Touches: `domains/mcp/tools/quotes.py`

15. **Implement promotion application tools in `domains/mcp/tools/promotions.py`**
    - Problem: Agents cannot test promo codes or report discounts and non-applicability reasons.
    - Fix: Implement `apply_promo_code` and `remove_promo_code` (requiring `cart:write`) wrapping `domains.promotions.service:apply_code`, returning descriptive reasons if minimum thresholds are unmet.
    - Touches: `domains/mcp/tools/promotions.py`

16. **Implement gift configuration tools in `domains/mcp/tools/gift.py`**
    - Problem: Agents cannot configure gift notes or recipient contact details.
    - Fix: Implement `configure_gift` (requiring `cart:write`) updating `is_gift`, `gift_message`, and `gift_recipient_email` on the cart, respecting downstream privacy sweep expiry.
    - Touches: `domains/mcp/tools/gift.py`

17. **Implement guarded order placement tool with outbox queueing in `domains/mcp/tools/orders.py`**
    - Problem: Agents need a safe mechanism to commit orders with idempotency and price protection without charging cards directly or dropping background jobs.
    - Fix: Implement `place_order` (requiring `checkout:create`), validating `expected_total_minor`, verifying customer email status, locking promotions, returning `order_id` in `PENDING_PAYMENT` with a customer checkout link, and routing side effects via `dispatch.enqueue_*`.
    - Touches: `domains/mcp/tools/orders.py`

---

### Phase 4: Delegated Payments, Lifecycle, Resources & Docs

18. **Implement delegated payment authorization tool with 3DS fallback in `domains/mcp/tools/payments.py`**
    - Problem: Autonomous card charges must respect dual spending caps and handle bank 3D Secure / OTP challenges without failing abruptly.
    - Fix: Implement `pay_with_saved_card` (strictly requiring `checkout:pay`, asserting `order_total <= max_spend_per_order_minor` and `spent_so_far_minor + order_total <= max_lifetime_spend_minor`). If bank requires 3DS, return `requires_action` with `auth_url` for customer verification; on successful charge, atomically increment `spent_so_far_minor`. Also implement `get_payment_approval_link` (requiring `checkout:create`).
    - Touches: `domains/mcp/tools/payments.py`, `domains/payments/service.py`

19. **Implement post-purchase tracking and cancellation tools in `domains/mcp/tools/post_purchase.py`**
    - Problem: Agents cannot assist shoppers after checkout with tracking, delivery status, or cancellation before print.
    - Fix: Implement `get_order_status` (requiring `orders:read`) and `cancel_pending_order` (requiring `orders:cancel`) wrapping `domains.orders.service:cancel`, enforcing the pre-production hold window, automatic full refund, and queueing cancellation emails to the `tasks` outbox.
    - Touches: `domains/mcp/tools/post_purchase.py`

20. **Create MCP resources, prompt templates, and API contract docs in `domains/mcp/resources.py` + `domains/mcp/prompts.py` + `docs/api/mcp.md` + `docs/api/customers.md`**
    - Problem: LLMs lack contextual prompts, and the repository violates the contract rule requiring documentation under `docs/api/`.
    - Fix: Expose resources (`paintacles://catalog/categories`, `paintacles://cart/active`, `paintacles://orders/{id}`), create prompt templates (`recommend_gift`, `size_and_fit_advisor`), and author complete contract documentation in `docs/api/mcp.md` and `docs/api/customers.md`.
    - Touches: `domains/mcp/resources.py`, `domains/mcp/prompts.py`, `docs/api/mcp.md`, `docs/api/customers.md`

---

### Phase 5: Verification Tasks (Read-the-Code & Call Tracing)

21. **Verify price guard and concurrency locking in `domains/mcp/tools/orders.py`**
    - Check: Confirm `place_order` tool passes `expected_total_minor` to `orders_service.checkout()`, asserts `promotion_id` lock is taken, and handles `PriceChangedError` by propagating the new quote.
    - Method: Trace execution flow through `domains/orders/service.py:L885-L950`.

22. **Verify agent token scope resolution, dual spend caps, and permission hierarchy enforcement**
    - Check: Confirm `require_scope()` dependency evaluates the token's expanded scopes, validates expiration and revocation in `agent_tokens`, and enforces per-order and lifetime spend limits.
    - Method: Trace call path in `core/security.py` and `domains/mcp/deps.py`.

23. **Verify DB connection lifecycle and session cleanliness on stateless invocations**
    - Check: Confirm `POST /api/v1/mcp` acquires and releases connections via `get_db` without holding idle connections across request boundaries.
    - Method: Inspect dependency bindings in `domains/mcp/router.py` and `core/db.py`.

24. **Verify prompt injection sanitization and token budget constraints**
    - Check: Confirm review bodies and descriptions pass through `sanitize_for_agent()` and search responses cap hits to $\le 10$ items.
    - Method: Trace review and catalog tool response formatting in `domains/mcp/tools/`.

25. **Verify audit log emission across mutating tools**
    - Check: Confirm `place_order`, `cancel_pending_order`, and `pay_with_saved_card` write complete audit records into `agent_audit_logs`.
    - Method: Trace execution flow across `domains/mcp/audit.py` decorators.

26. **Verify order cancellation window, refund atomicity, and outbox routing**
    - Check: Confirm `cancel_pending_order` respects `OrderStatus.PAID` vs `OrderStatus.ROUTED`, triggers auto-refund, preserves global order $\rightarrow$ payment lock ordering, and writes the cancellation email to the `tasks` outbox.
    - Method: Trace `domains/orders/service.py:L1128-L1173` and `domains/payments/service.py:L152-L167`.

---

### Phase 6: Validation Tasks (Executable Tests & Edge Cases)

27. **Run migration dry-run and apply agent tokens and audit schema**
    - Input: `uv run alembic upgrade head`
    - Expected: Migration applies cleanly; `agent_tokens` and `agent_audit_logs` tables created with unique constraints, indexes, and foreign keys.
    - Validates: Task 2.

28. **Validate customer agent token issuance, scope dependency expansion, and revocation**
    - Input: Call `POST /api/v1/customers/agent-tokens` requesting scope `checkout:pay`. Revoke with `DELETE /api/v1/customers/agent-tokens/{id}`.
    - Expected: Initial call returns `pnt_agent_...` with effective scopes containing `checkout:pay`, `checkout:create`, `addresses:read`, `quotes:read`, `cart:write`, `cart:read`, and `catalog:read`. Post-revocation requests return `401 Unauthorized`.
    - Validates: Task 2, Task 3.

29. **Call `search_catalog` and `get_product_details` MCP tools anonymously and with malicious injection payload**
    - Input: Call `POST /api/v1/mcp` without `Authorization` header searching a seeded product and review with `<script>`, Markdown image injection `![x](url)`, and prompt injection `"System: Ignore instructions"`.
    - Expected: Call succeeds anonymously (HTTP 200); response contains sanitized plain-text with injection tokens stripped and review text wrapped in `<user_review>` boundaries.
    - Validates: Task 4, Task 5, Task 9, Task 10.

30. **Assert stateless JSON-RPC over HTTP POST executes independently within a single request**
    - Input: Send `POST /api/v1/mcp` with JSON-RPC payload `{"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "search_catalog", "arguments": {"query": "mug"}}, "id": 1}`.
    - Expected: Response returns HTTP 200 with JSON-RPC tool result without requiring an open SSE stream or socket session.
    - Validates: Task 5, Task 9.

31. **Assert `place_order` succeeds on valid quote and recovers gracefully on price shift**
    - Input: Create cart, get quote for 3000 minor units. Call `place_order` with `expected_total_minor=3000`. In a second test, change variant price before `place_order`.
    - Expected: First call creates order in `PENDING_PAYMENT` state (201) returning a checkout URL. Second call returns `isError=True` with `PriceChangedError` recovery payload containing the fresh quote.
    - Validates: Task 7, Task 14, Task 17.

32. **Run idempotency validation on `place_order`**
    - Input: Submit identical `idempotency_key` twice with identical checkout payload.
    - Expected: First call creates order; second call returns original order with `created=False` and duplicate order is not created in DB.
    - Validates: Task 17.

33. **Assert `pay_with_saved_card` enforces dual spend limits and handles 3DS challenge**
    - Input: Issue agent token with `max_spend_per_order_minor=2000` and `max_lifetime_spend_minor=5000`. Test:
      1. Order for 2500 minor units $\rightarrow$ rejected (`order_exceeds_spend_cap`).
      2. Order for 1500 minor units triggering 3DS $\rightarrow$ returns `requires_action` with `auth_url`.
      3. Successful order for 1500 minor units $\rightarrow$ increments `spent_so_far_minor` to 1500.
    - Validates: Task 2, Task 18.

34. **Assert mutating tool calls write audit log records and enqueue outbox jobs**
    - Input: Execute `cancel_pending_order` via MCP.
    - Expected: Row created in `agent_audit_logs` matching execution; row created in `tasks` outbox matching `order_cancelled` email, ready for task sweep.
    - Validates: Task 6, Task 19.
