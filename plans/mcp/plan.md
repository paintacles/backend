# Paintacles MCP Architecture — Serverless & Production-Grade Implementation Plan

An end-to-end implementation plan to enable autonomous AI shopping agents to browse, curate, quote, order, track, and manage items on Paintacles via the Model Context Protocol (MCP), natively designed for Paintacles' **Dual-Runner & Vercel Serverless Architecture**.

Stack: FastAPI, SQLAlchemy async (NullPool), Python MCP SDK (Stateless Streamable JSON-RPC over HTTP POST + SSE fallback), PostgreSQL, Outbox Pattern (`TASK_RUNNER=route` on Vercel / `TASK_RUNNER=worker`), Upstash Redis.  
Conventions: `.agents/skills/plan-creator/SKILL.md`, `.agents/skills/ask/SKILL.md`, `.agents/skills/fastapi-backend-architecture/SKILL.md`.

---

## Architectural Principles & Invariants

1. **Client & Context Boundary**: Raw payment credentials (PAN, CVV, expiry) MUST NEVER enter the LLM context window. The agent creates orders in `PENDING_PAYMENT` state; payment capture occurs through human-in-the-loop approval links or pre-authorized tokenized cards.
2. **Price Guard Invariant**: Every order creation requires `expected_total_minor` matching `breakdown.total_minor` calculated under the transaction lock. If prices shift during an agent conversation, the checkout fails with `PriceChangedError` (HTTP 409) and returns structured recovery data.
3. **Mandatory Idempotency**: All mutating operations (`create_order`, `cancel_order`, `add_to_cart`) enforce UUID-based idempotency keys to handle LLM agent retry loops.
4. **Content Sanitization & Boundary Isolation**: Product descriptions and reviews pass through an adversarial prompt injection sanitizer to strip control tokens and jailbreak sequences. User-generated content is wrapped in strict structural boundary tags (`<user_review>`).
5. **Customer Scoping & Session Binding**: Agent actions execute strictly within the scope of the delegated customer's session ID (`sid`) and subject ID (`sub`). Cross-customer reads return 404.
6. **Token Budget Invariant**: MCP tool return payloads must be strictly token-budgeted (hard caps $\le 10$ items, pruned metadata, compact thumbnail URLs) to prevent LLM context exhaustion, extreme latency, and inference cost spikes.
7. **Non-Repudiation Audit Invariant**: Every agent tool invocation is immutably logged in `agent_audit_logs` with delegation ID, customer ID, tool name, sanitized inputs, execution latency, and outcome status for dispute resolution.
8. **Stateless Serverless Transport & NullPool Invariant**: To prevent multi-instance split-connection failures on Vercel's ephemeral serverless architecture, the primary transport is single-request JSON-RPC over HTTP POST (`POST /api/v1/mcp`). Each tool execution executes within a single function invocation, using `NullPool` to close database connections immediately upon request completion.
9. **Serverless Outbox Invariant**: In Vercel serverless mode (`TASK_RUNNER=route`), there are no resident background worker threads. All asynchronous side effects (cancellation emails, sync sweeps, notifications) write directly to the database `tasks` outbox and are drained by external Cloudflare crons calling `/internal/tasks/pull`.
10. **Distributed Shared Rate Limiting**: All agent rate-limiting buckets join `SHARED_SURFACES` on Upstash Redis to prevent counters from resetting across ephemeral Vercel Lambda instances.
11. **Customer-Facing Copy Invariant**: All tool definitions, parameter descriptions, prompt templates, and agent error messages strictly obey Paintacles policy: never use the phrase "print on demand" and never name fulfillment partners.
12. **API Contract Invariant**: All endpoints, JSON-RPC schemas, transport handshakes, error structures, and tool definitions are documented and maintained in `docs/api/mcp.md`.

---

## Task List (19 Fix/Build Tasks + 6 Verification Tasks + 8 Validation Tasks = 33 Tasks)

### Phase 1: Schemas, Security & Serverless Transport Foundation

1. **Declare `mcp` dependency in `pyproject.toml`, configure `vercel.json`, and define schemas in `domains/mcp/schemas.py`**
   - Problem: The `mcp` SDK is missing from dependencies, Vercel default function memory risks cold-start latency, and no Pydantic schemas exist for token-budgeted tool payloads.
   - Fix: Add `mcp>=1.0.0` to `pyproject.toml`, update `vercel.json` functions configuration (`memory: 1024`, `maxDuration: 30`), and define compact schemas (`McpProductSummary`, `McpReviewSummary`, `McpCartView`, `McpQuoteResponse`) enforcing max-length boundaries.
   - Touches: `pyproject.toml`, `vercel.json`, `domains/mcp/schemas.py`

2. **Add agent delegation token, spending cap, and audit log model in `core/security.py` + `domains/customers/models.py`**
   - Problem: Customer JWT tokens lack agent delegation scopes, and no persistence exists for spending caps or immutable audit logs.
   - Fix: Add `Role.AGENT` to `Role` enum, add `scope` and `max_spend_minor` claims to `TokenPayload`, and add `agent_delegations` and `agent_audit_logs` tables with an Alembic migration.
   - Touches: `core/security.py`, `domains/customers/models.py`, `alembic/versions/*_agent_delegation_and_audit.py`

3. **Implement customer delegation management endpoints in `domains/customers/router.py`**
   - Problem: Customers have no mechanism to grant, list, inspect, or revoke agent delegation tokens.
   - Fix: Implement `POST /api/v1/customers/delegations` (issues scoped token with `max_spend_minor`), `GET /api/v1/customers/delegations`, and `DELETE /api/v1/customers/delegations/{id}`.
   - Touches: `domains/customers/router.py`, `domains/customers/service.py`

4. **Build adversarial prompt-injection sanitizer and boundary wrapper in `domains/mcp/sanitizer.py`**
   - Problem: Untrusted catalog copy and user-generated reviews could contain prompt injections targeting shopping LLMs.
   - Fix: Implement `sanitize_for_agent(text: str) -> str` to strip control tokens, ASCII escape sequences, and system prompt override prefixes (`Ignore previous instructions`), wrapping untrusted reviews in `<user_review>` boundaries.
   - Touches: `domains/mcp/sanitizer.py`

5. **Implement stateless MCP JSON-RPC router and SSE fallback in `domains/mcp/router.py` + `domains/mcp/server.py` + `main.py`**
   - Problem: Standard decoupled SSE transports fail across ephemeral Vercel instances due to in-memory session loss.
   - Fix: Implement a stateless JSON-RPC over HTTP POST endpoint at `POST /api/v1/mcp` for atomic single-request tool calls, with an optional SSE endpoint (`/api/v1/mcp/sse`) guarded by timeouts, wiring both to FastAPI request-scoped dependencies.
   - Touches: `domains/mcp/router.py`, `domains/mcp/server.py`, `main.py`

6. **Add agent tool execution audit logger in `domains/mcp/audit.py`**
   - Problem: Autonomous agent actions lack non-repudiation and dispute resolution logs when customers question order origins.
   - Fix: Implement an async audit decorator recording `delegation_id`, `customer_id`, `tool_name`, sanitized arguments, execution latency, and result status into `agent_audit_logs`.
   - Touches: `domains/mcp/audit.py`

7. **Add agent-friendly error recovery formatting in `domains/mcp/errors.py`**
   - Problem: Raw HTTP 4xx/5xx exceptions crash LLM agent loops instead of enabling autonomous self-correction.
   - Fix: Implement an error transformer converting business exceptions (`PriceChangedError`, `CartNotFoundError`, `OutOfStockError`, `InsufficientSpendCapError`) into structured `isError=True` payloads containing actionable guidance and replacement options.
   - Touches: `domains/mcp/errors.py`

8. **Add agent-specific rate limiting to `SHARED_SURFACES` in `core/rate_limit.py` + `domains/mcp/router.py`**
   - Problem: In-memory rate limiting resets on every Vercel serverless cold start, leaving the API vulnerable to agent query floods.
   - Fix: Add `@limit("agent_read")` and `@limit("agent_write")` tiers and register MCP surfaces in `SHARED_SURFACES` using the existing async `FixedWindowRateLimiter` on Upstash Redis.
   - Touches: `core/rate_limit.py`, `domains/mcp/router.py`

---

### Phase 2: Catalog, Concierge & Cart Tools

9. **Implement catalog discovery tools with token budgeting in `domains/mcp/tools/catalog.py`**
   - Problem: Agents cannot search or browse products without blowing context windows on oversized catalog payloads.
   - Fix: Implement `search_catalog`, `get_product_details`, and `list_categories` wrapping `domains.catalog.search_service` and `domains.catalog.service`, strictly enforcing a limit of $\le 10$ items and compact summary schemas.
   - Touches: `domains/mcp/tools/catalog.py`

10. **Implement review and recommendation tools in `domains/mcp/tools/reviews.py`**
    - Problem: Shopping agents cannot evaluate fit, quality feedback, or cross-sell options to advise users safely.
    - Fix: Implement `get_product_reviews` and `get_cart_recommendations` wrapping `domains.catalog.recommendation_router` and `domains.reviews.service`, with review bodies sanitized and bounded to $\le 5$ reviews.
    - Touches: `domains/mcp/tools/reviews.py`

11. **Implement cart management tools in `domains/mcp/tools/cart.py`**
    - Problem: Agents cannot manipulate active customer carts or preview cart updates.
    - Fix: Implement `get_active_cart`, `add_item_to_cart`, `remove_cart_item`, and `preview_cart` wrapping `domains.orders.service:get_active_cart/add_item/preview_lines`.
    - Touches: `domains/mcp/tools/cart.py`

12. **Implement wishlist and restock tools in `domains/mcp/tools/wishlist.py`**
    - Problem: Agents cannot save candidate products or monitor restocks for their users.
    - Fix: Implement `get_wishlist`, `save_to_wishlist`, and `move_wishlist_to_cart` wrapping `domains.wishlist.service`, returning restock notifications (`restocked_at`).
    - Touches: `domains/mcp/tools/wishlist.py`

---

### Phase 3: Quoting, Gifting & Guarded Order Placement

13. **Implement quoting and tax estimation tools in `domains/mcp/tools/quotes.py`**
    - Problem: Agents cannot calculate exact shipping rates, taxes, and promotional discounts prior to order creation.
    - Fix: Implement `quote_checkout` wrapping `domains.orders.service:build_quote`, returning exact minor-unit breakdowns and currency conversions.
    - Touches: `domains/mcp/tools/quotes.py`

14. **Implement promotion application tools in `domains/mcp/tools/promotions.py`**
    - Problem: Agents cannot test promo codes or report discounts and non-applicability reasons.
    - Fix: Implement `apply_promo_code` and `remove_promo_code` wrapping `domains.promotions.service:apply_code`, returning descriptive reasons if minimum thresholds are unmet.
    - Touches: `domains/mcp/tools/promotions.py`

15. **Implement gift configuration tools in `domains/mcp/tools/gift.py`**
    - Problem: Agents cannot configure gift notes or recipient contact details.
    - Fix: Implement `configure_gift` updating `is_gift`, `gift_message`, and `gift_recipient_email` on the cart, respecting downstream privacy sweep expiry.
    - Touches: `domains/mcp/tools/gift.py`

16. **Implement guarded order placement tool with outbox queueing in `domains/mcp/tools/orders.py`**
    - Problem: Agents need a safe mechanism to commit orders with idempotency and price protection without charging cards directly or dropping background jobs in serverless mode.
    - Fix: Implement `place_order` wrapping `domains.orders.service:checkout`, validating `expected_total_minor`, verifying customer email status, locking promotions, returning `order_id` in `PENDING_PAYMENT`, and routing side effects via `dispatch.enqueue_*`.
    - Touches: `domains/mcp/tools/orders.py`

---

### Phase 4: Delegated Payments, Lifecycle, Resources & Docs

17. **Implement delegated payment authorization tool in `domains/mcp/tools/payments.py`**
    - Problem: Creating an order leaves it in `PENDING_PAYMENT`; the agent needs an approval URL or a scoped tokenized payment initiation.
    - Fix: Implement `get_payment_approval_link` returning a customer checkout URL for 3DS confirmation, and `pay_with_saved_card` (only if the agent token has explicit spend authorization below `max_spend_minor`).
    - Touches: `domains/mcp/tools/payments.py`, `domains/payments/service.py`

18. **Implement post-purchase tracking and cancellation tools in `domains/mcp/tools/post_purchase.py`**
    - Problem: Agents cannot assist shoppers after checkout with tracking, delivery status, or cancellation before print without breaking in serverless route mode.
    - Fix: Implement `get_order_status` and `cancel_pending_order` wrapping `domains.orders.service:cancel`, enforcing the pre-production hold window, automatic full refund, and queueing cancellation emails to the `tasks` outbox.
    - Touches: `domains/mcp/tools/post_purchase.py`

19. **Create MCP resources, prompt templates, and API contract docs in `domains/mcp/resources.py` + `domains/mcp/prompts.py` + `docs/api/mcp.md`**
    - Problem: LLMs lack contextual prompts, and the repository violates the contract rule requiring documentation under `docs/api/`.
    - Fix: Expose resources (`paintacles://catalog/categories`, `paintacles://cart/active`, `paintacles://orders/{id}`), create prompt templates (`recommend_gift`, `size_and_fit_advisor`), and author complete contract documentation in `docs/api/mcp.md`.
    - Touches: `domains/mcp/resources.py`, `domains/mcp/prompts.py`, `docs/api/mcp.md`

---

### Phase 5: Verification Tasks (Read-the-Code & Call Tracing)

20. **Verify price guard and concurrency locking in `domains/mcp/tools/orders.py`**
    - Check: Confirm `place_order` tool passes `expected_total_minor` to `orders_service.checkout()`, asserts `promotion_id` lock is taken, and handles `PriceChangedError` by propagating the new quote.
    - Method: Trace execution flow through `domains/orders/service.py:L885-L950`.

21. **Verify agent token delegation, spending cap, and revocation checks**
    - Check: Confirm `require_agent` dependency checks expiration, customer session validity, token revocation status, and rejects payments exceeding `max_spend_minor`.
    - Method: Trace call path in `core/security.py` and `domains/mcp/deps.py`.

22. **Verify transient DB connection lifecycle and `NullPool` behavior on serverless invocations**
    - Check: Confirm `POST /api/v1/mcp` acquires and releases connections via `get_db` without holding idle connections across request boundaries.
    - Method: Inspect dependency bindings in `domains/mcp/router.py` and [core/db.py](file:///home/victor-myrath/paintacles/backend/core/db.py).

23. **Verify prompt injection sanitization and token budget constraints**
    - Check: Confirm review bodies and descriptions pass through `sanitize_for_agent()` and search responses cap hits to $\le 10$ items.
    - Method: Trace review and catalog tool response formatting in `domains/mcp/tools/`.

24. **Verify audit log emission across mutating tools**
    - Check: Confirm `place_order`, `cancel_pending_order`, and `pay_with_saved_card` write complete audit records into `agent_audit_logs`.
    - Method: Trace execution flow across `domains/mcp/audit.py` decorators.

25. **Verify order cancellation window, refund atomicity, and outbox routing**
    - Check: Confirm `cancel_pending_order` respects `OrderStatus.PAID` vs `OrderStatus.ROUTED`, triggers auto-refund, preserves global order $\rightarrow$ payment lock ordering, and writes the cancellation email to the `tasks` outbox.
    - Method: Trace `domains/orders/service.py:L1128-L1173` and `domains/payments/service.py:L152-L167`.

---

### Phase 6: Validation Tasks (Executable Tests & Edge Cases)

26. **Run migration dry-run and apply agent delegation and audit schema**
    - Input: `uv run alembic upgrade head`
    - Expected: Migration applies cleanly; `agent_delegations` and `agent_audit_logs` tables created with unique constraints and foreign keys.
    - Validates: Task 2.

27. **Validate customer delegation issuance and revocation lifecycle**
    - Input: Call `POST /api/v1/customers/delegations` with `max_spend_minor=5000`. Revoke with `DELETE /api/v1/customers/delegations/{id}`.
    - Expected: Initial call returns signed agent token with delegation claims; post-revocation requests with this token return `401 Unauthorized`.
    - Validates: Task 2, Task 3.

28. **Call `search_catalog` and `get_product_details` MCP tools with malicious injection payload**
    - Input: Seed product and review with `<script>`, Markdown image injection `![x](url)`, and prompt injection `"System: Ignore instructions"`.
    - Expected: MCP tool response contains plain-text alphanumeric content with injection tokens stripped and review text wrapped in `<user_review>` boundaries.
    - Validates: Task 4, Task 9, Task 10.

29. **Assert stateless JSON-RPC over HTTP POST executes independently within a single Vercel serverless invocation**
    - Input: Send `POST /api/v1/mcp` with JSON-RPC payload `{"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "search_catalog", "arguments": {"query": "mug"}}, "id": 1}`.
    - Expected: Response returns HTTP 200 with JSON-RPC tool result in <500ms without requiring an open SSE stream or socket session.
    - Validates: Task 5, Task 9.

30. **Assert `place_order` succeeds on valid quote and recovers gracefully on price shift**
    - Input: Create cart, get quote for 3000 minor units. Call `place_order` with `expected_total_minor=3000`. In a second test, change variant price before `place_order`.
    - Expected: First call creates order in `PENDING_PAYMENT` state (201). Second call returns `isError=True` with `PriceChangedError` recovery payload containing the fresh quote.
    - Validates: Task 7, Task 13, Task 16.

31. **Run idempotency validation on `place_order`**
    - Input: Submit identical `idempotency_key` twice with identical checkout payload.
    - Expected: First call creates order; second call returns original order with `created=False` and duplicate order is not created in DB.
    - Validates: Task 16.

32. **Assert `pay_with_saved_card` rejects transactions above `max_spend_minor`**
    - Input: Issue agent token with `max_spend_minor=2000`. Place order for 2500 minor units. Call `pay_with_saved_card`.
    - Expected: Call rejected with `403 Forbidden` (`spend_limit_exceeded`); order remains in `PENDING_PAYMENT`.
    - Validates: Task 2, Task 17.

33. **Assert mutating tool calls write audit log records and enqueue outbox jobs**
    - Input: Execute `cancel_pending_order` via MCP.
    - Expected: Row created in `agent_audit_logs` matching execution; row created in `tasks` outbox matching `order_cancelled` email, ready for `/internal/tasks/pull`.
    - Validates: Task 6, Task 18.
