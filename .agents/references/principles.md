# Governing Principles

> Paintacles: custom FastAPI ecommerce backend for print-on-demand commerce.
> Core domains: catalog (products, variants, artwork), carts/checkout, orders,
> payments, POD fulfillment via Printify and Printful adapters, webhooks/reconciliation,
> media storage (R2). This file constrains every backend decision.

---

## Paintacles First Principles

### 1. API-First Commerce

Every storefront capability must exist as an explicit, versioned API contract first. Browsing, cart, checkout, order tracking, and admin operations all consume the same routes/services — no hidden side-channel logic, no UI-only truth.

### 2. Providers Are Adapters, Never the Core

Printify and Printful are fulfillment adapters, not the domain. Core entities (Product, Variant, Order, Fulfillment) speak Paintacles language. Provider blueprints, variant IDs, webhook shapes, and quirks live in adapter mappings — never in core business rules. Swapping or adding a provider must not rewrite checkout.

### 3. One Capability, Multiple Surfaces

If a function exists, its business rules must be consistent across storefront API, admin API, webhooks, background jobs, and provider sync. Different surfaces may differ in ergonomics, but never in truth. The price, availability, or order state a customer sees must match what admin sees and what fulfillment acts on.

### 4. Safety Before Speed of Exposure

New capabilities are only "shipped" when auth, validation, money correctness, fulfillment guards, auditability, and rollback/reconciliation behavior are explicit. A fast release that can double-charge, lose an order, or misroute fulfillment is a failed release.

### 5. State Must Be Legible

Operators and customers must be able to tell what happened, what is happening now, and what can happen next. Order, payment, and fulfillment lifecycles are explicit state machines — hidden transitions, silent retries, or invisible provider failures are defects, not implementation details.

### 6. Progressive Power

Beginner flows must be simple and guided (browse → cart → checkout → track); advanced workflows (custom artwork, bulk/B2B orders, multi-provider routing, manual review queues) must be composable and high-leverage. Complexity is opt-in and layered, never forced at first contact.

### 7. Deterministic Core, Flexible Interaction

Core domain outcomes must be deterministic for the same inputs, regardless of entry point. Pricing, tax, shipping, and provider-routing decisions compute the same result for the same cart + address + catalog snapshot. Flexibility belongs in interaction patterns, not in money or fulfillment correctness.

### 8. Explainability as a Product Feature

Critical outcomes should be explainable in plain language: why this price total, which rule applied, which provider was chosen and why, which input drove an ETA or failure. Trust is built by traceable decisions — especially when money and third-party fulfillment are involved.

### 9. Defaults That Prevent Footguns

System defaults bias toward correctness, reversibility, and least surprise. Default to no-charge, no-fulfill, and manual review on ambiguity. Charge, refund, cancel, and externally-fulfill operations require explicit intent and idempotency keys. Unsafe operations must never be the zero-config path.

### 10. Instrumentation Is Part of the Product

Observability, audit trails, webhook logs, provider raw payloads, and failure signals are not "ops extras." They are required product surfaces for money reconciliation, fulfillment debugging, and continuous improvement.

---

## Paintacles Constraints

There is no great commerce system without constraints. Constraints are deliberate calculations that protect money correctness, fulfillment reliability, security, and customer/operator trust.

### Product, catalog, and artwork constraints

- Storefront completion is mandatory: browse → product → cart → checkout → order tracking must be fully achievable through versioned API paths alone.
- No split-brain behavior across surfaces: storefront API, admin API, background jobs, webhooks, and provider sync must resolve to the same product/price/order truth.
- Catalog truth lives in Paintacles: titles, slugs, pricing, variants, and availability shown to customers come from our DB, never live provider reads at request time. Provider data is synced in, then reconciled.
- Artwork/print files are immutable referenced assets (R2 or equivalent): validated, virus/size/type-checked, and frozen at order time. Fulfillment always uses the frozen snapshot, never a mutable latest.
- Unsafe actions (price override, manual refund, cancel-after-route, force-fulfill) require explicit intent, confirmation, and auditable traces.

### Access and authorization constraints

- Every domain operation is customer-scoped or admin-scoped; admin and storefront principals are distinct roles.
- Mutating routes require authenticated principals and role/permission checks before service execution. Checkout mutations verify cart ownership; admin mutations require admin role.
- Unauthorized access must fail closed; no partial side effects (no charge, no reservation, no provider call) are allowed on denied operations.

### Data model and persistence constraints

- Primary keys are UUID-based across core entities (products, variants, carts, orders, fulfillments, customers).
- Referential integrity is enforced with explicit foreign keys and on-delete policies (CASCADE/SET NULL as modeled). Orders and fulfillments are never hard-deleted; they transition state.
- Uniqueness is enforced where identity depends on it (e.g., product slugs, SKUs, order numbers, idempotency keys, provider external IDs per provider).
- Required fields are persisted as non-nullable columns; optionality is explicit and never implied.
- Enum-backed fields constrain allowed states for order status, payment status, fulfillment status, providers (`printify` / `printful`), and webhook processing states.
- JSONB is used for structured metadata with schema-aware usage at application boundaries (variant attributes, provider raw payloads, shipping/tax breakdowns).

### Money, pricing, and checkout constraints

- Money is computed server-side in minor units (integers), never floats. Client-supplied totals are hints, never truth — the server reprices from catalog + shipping + tax rules.
- Checkout is idempotent: same idempotency key → same order, no double charge, no double fulfillment routing.
- No fulfillment routing before payment confirmation. No capture/charge without a persisted order intent that can be reconciled.
- Refunds, discounts, taxes, and shipping adjustments are explicit ledgered events, not silent mutations of a total.

### POD provider integration constraints

- Providers are isolated behind adapters with a common interface (publish product, price/availability sync, create fulfillment order, fetch status/tracking, cancel). Core services never import provider SDKs directly.
- Paintacles DB is the source of truth for customer-facing state; the provider is the source of truth for print/ship execution. The two are reconciled via verified webhooks plus bounded polling — never polling alone, never webhooks alone.
- Every provider call is logged with request/response snapshots, retry counts, and correlation to order/fulfillment IDs. Raw payloads are retained for reconciliation.
- Webhook handlers verify signatures/secrets, deduplicate by provider event ID, process idempotently, and never trust status transitions that violate the fulfillment state machine (e.g., `delivered` before `shipped`).
- Provider failures must land in retry queues / dead-letter records with operator-visible state — never silent drops, never infinite blind retries.

### Execution and concurrency constraints

- Order routing and stock/availability reservation paths must use lock semantics or transactional claims to prevent double-routing and race-condition oversell.
- Async tasks (provider sync, webhook processing, email/SMS notifications, media processing) must be awaited, bounded, retried with backoff ceilings, and instrumented.
- Idempotency is required for all retriable operations: checkout, charge/capture, provider order creation, webhook ingestion, and refund flows.

### Notification and rate-control constraints

- Notification dispatch (order confirmations, shipping updates, failures) is bounded by event filters, max-attempt ceilings, and queue state. Customers get exactly-once intent per state transition.
- Provider API calls respect rate limits with throttling, batching, and backoff. Sync jobs use explicit limit/offset and deterministic sort semantics for operational predictability.

### Media, backup, and recovery constraints

- Product/artwork media records are tied to product/variant/order identity with immutable references and audit timestamps. Replacing artwork creates a new asset revision — never mutates a frozen order snapshot.
- Order/payment/fulfillment audit history is append-only and attributable to actor/provider-event.
- Restore/replay failures (failed webhook replays, failed provider retries) must land in dead-letter records rather than disappear from observability.

### Operational constraints

- Diagnostics, audit logs, provider correlation IDs, and telemetry are first-class outputs for every critical domain (checkout, payments, fulfillment).
- Event ordering, state transitions, and side effects must be explicit and test-enforced — especially money × fulfillment interactions.
- Import/model registration order for migration autogeneration is constrained and must be preserved.

### Testing and contract constraints

- Route/service contracts are enforced by regression tests for auth boundaries, money correctness (server repricing, no client-trust totals), idempotent checkout, webhook signature/dedupe guarantees, and fulfillment state-machine safety.
- New constraints are incomplete until encoded in both runtime guards and automated tests.

Constraint inventory source of truth: current implementation in domain services/routers, POD adapter modules, webhook handlers, and Alembic revisions. This section summarizes those enforced constraints and must evolve with schema, tests, and runtime guards.

---

## Decision Order

When trade-offs conflict, Paintacles decisions are made in this strict order:

1. **Protect money correctness and order truth first.**
   - Never ship speed, convenience, or aesthetics at the cost of charging wrong, losing orders, or corrupting catalog/fulfillment truth.
   - Preserve pricing invariants, causal ordering, idempotent checkout, payment reconciliation, and auditability before anything else.

2. **Protect customer safety, fulfillment safety, and authorization boundaries second.**
   - Fail closed on access uncertainty.
   - Ensure every mutation is attributable, permissioned, and reversible or compensable where required.
   - Never charge, refund, fulfill, or cancel externally without explicit intent and a reconcilable record.

3. **Protect storefront task completion third.**
   - Core buyer outcomes (browse → cart → checkout → track) must remain fully achievable through the API.
   - Provider dashboards, sync tools, and power interfaces may accelerate operations, but cannot be required for baseline buying or fulfillment.

4. **Protect reliability and operability fourth.**
   - Favor deterministic behavior, clear failure modes, backpressure, lock discipline, and observability.
   - Prefer designs that can be monitored, debugged, and recovered under stress.

5. **Optimize performance and cost fifth.**
   - After correctness, safety, storefront completion, and reliability are secured, minimize latency, compute, and storage cost.
   - Apply mathematical and physics-inspired optimizations without violating higher-order constraints.

6. **Optimize elegance and local developer convenience last.**
   - Internal neatness matters, but never above product truth or runtime guarantees.
   - If a cleaner abstraction weakens constraints, the abstraction is wrong.

Tie-breaker rule: when two options appear equivalent, choose the option that reduces irreversible risk and increases inspectability of system behavior.

---

## Mathematical Rules

### 1. Deduplication (Set Theory)

Never store or process the same piece of data twice. If something already exists, reference it — don't copy it. Duplicates waste memory and processing time.

### 2. Lazy Evaluation (Deferred Computation)

Don't calculate something until you actually need the result. Doing work upfront that might never be used is pure waste.

### 3. Memoization (Caching Known Results)

If you've already solved a problem once, remember the answer. Never solve the same problem twice — look it up instead.

### 4. Divide and Conquer

Break large problems into smaller independent pieces and solve each piece separately. Smaller problems are faster to solve and easier to parallelize.

### 5. Amortization (Spreading Cost)

Spread expensive operations over time instead of doing them all at once. A little cost paid regularly is better than one massive cost paid suddenly.

### 6. Approximation (Good Enough is Often Perfect)

You don't always need the exact answer. A result that is 99% accurate but 10x faster is often the better engineering choice.

### 7. Compression (Information Density)

Represent the same information using fewer bits. Less data to move means faster transmission and lower memory usage.

### 8. Elimination of Redundancy

Any step in a process that doesn't change the output should be removed. Every unnecessary instruction is time stolen from the user.

### 9. Indexing (Pre-organized Lookup)

Organize your data in advance so that finding things later is instant. Searching through everything every time is exponentially expensive.

### 10. Locality of Reference

Keep data that is used together stored together. Accessing nearby memory is dramatically faster than jumping around randomly.

### 11. Asymptotic Complexity (Big-O Thinking)

The way your algorithm scales matters more than how fast it runs today. An algorithm that gets exponentially slower as data grows will eventually destroy performance no matter how fast the hardware is.

### 12. Logarithmic Reduction

Instead of checking every item one by one, structure your search so that each step cuts the remaining work in half. Doubling your data should add only one extra step, not double the work.

### 13. Sparse Representation

If most of your data is empty or zero, don't store the empty parts. Only store what actually has a value and reconstruct the rest on demand.

### 14. Probability and Sampling

You often don't need to analyze all the data — a well-chosen sample gives you the same answer. Bloom filters, HyperLogLog, and probabilistic counters are built on this idea.

### 15. Modular Arithmetic (Hashing)

Map large, complex keys to small fixed-size buckets using a formula. This turns expensive searches into instant direct lookups.

### 16. Graph Shortest Path

When navigating dependencies, execution order, or network hops, always find the minimum-cost route. Traversing unnecessary nodes wastes time.

### 17. Matrix Sparsity

When representing relationships between many things, most pairs have no relationship. Store only the connections that exist, not all the ones that don't.

### 18. Fixed-Point Convergence

Instead of recalculating something from scratch every time, start from the last known result and iterate toward the answer. Convergence is almost always faster than starting over.

### 19. Normalization

Store each fact in exactly one place. If a piece of data lives in five places and one changes, you now have four lies in your system. One source of truth always wins.

### 20. Order of Operations

The sequence in which you perform steps drastically affects performance. Filter before sorting, sort before joining, and join before aggregating — always reduce the dataset as early as possible.

### 21. Symmetry Breaking

When two paths are equivalent, pick one rule and always follow it. Indecision and branching at runtime wastes cycles. Conventions eliminate choices.

### 22. Dimensional Reduction

If you can solve a problem in fewer dimensions without losing meaningful information, do it. Strip every axis of complexity that doesn't affect the answer.

### 23. Monotonic Functions

Design systems where things only move in one direction — version numbers only go up, logs only append, states only forward. Reversibility is expensive.

### 24. Idempotency

Performing the same operation twice should produce the same result as doing it once. This makes retries safe, caching trivial, and systems predictable.

### 25. Invariant Preservation

Define rules that must always be true and enforce them at the boundary, not scattered throughout the code. Checking invariants deep inside logic multiplies cost.

---

## Physics-Inspired Rules

### 26. Conservation of Energy (Do Less Work)

Every operation costs energy — CPU cycles, memory reads, network bytes. Treat computation like a limited resource and spend it wisely.

### 27. Least Action Principle

Nature always takes the path requiring the least effort. Your code should too — always find the shortest logical path to the result.

### 28. Entropy (Disorder Costs)

Disorganized systems degrade over time and become expensive to operate. Structured, clean data and code stays fast longer.

### 29. Parallelism (Force Multiplication)

Just as physical forces can act simultaneously, independent tasks should run at the same time, not one after another.

### 30. Pipeline Principle (Assembly Line)

While one task is being processed, the next one should already be loading. Never let a worker sit idle waiting for the previous step to finish.

### 31. Resonance / Batching

Group similar operations together and execute them at the same time. Context-switching between different types of work is expensive — batch work by type.

### 32. Thermal Throttling (Avoid Overload)

A system pushed past its limits slows everything down to protect itself. Design so that peak load never saturates the system — leave headroom.

### 33. Signal-to-Noise Ratio

Only transmit and process what is meaningful. Every byte of irrelevant data you send or store dilutes performance and wastes capacity.

### 34. Impedance Matching (Eliminate Bottlenecks)

A system is only as fast as its slowest part. Find the constraint — the narrowest pipe — and widen it before optimizing anything else.

### 35. Gravity (Pull, Don't Push)

Bring computation close to the data, not the other way around. Moving large data across a network is expensive — move the logic instead.

### 36. Newton's First Law (Inertia)

A system at rest tends to stay at rest. Don't wake up processes, threads, or services unless there is actual work to do. Idle spinning wastes everything.

### 37. Newton's Third Law (Every Action Has a Reaction)

Every network call, every lock, every write has a cost that comes back to you. Design with the assumption that every action will have a measurable counter-effect.

### 38. Pressure Equalization

Work should flow toward where there is capacity, not pile up behind a single point. Load balancing is just pressure seeking equilibrium.

### 39. Capacitance (Buffering)

Absorb sudden bursts by storing them temporarily instead of processing them instantly. Queues and buffers are the electrical capacitors of software.

### 40. Resistance (Latency Is Friction)

Every layer you add — a proxy, a wrapper, a middleware — adds resistance. Each one slows the signal down. Only add layers that earn their cost.

### 41. Superposition (Concurrent Non-Interference)

Independent operations should be able to run simultaneously without affecting each other. Shared mutable state is what prevents superposition and destroys concurrency.

### 42. Wave Interference (Avoiding Thundering Herd)

When many things are synchronized to wake up at the same moment, they collide and destroy performance. Introduce random jitter to desynchronize them.

### 43. Diffusion (Data Locality Over Time)

Frequently accessed data naturally migrates toward faster storage layers — CPU cache, RAM, SSD. Design your access patterns to work with this, not against it.

### 44. Half-Life (Data Expiry)

Not all data stays relevant forever. Stale data that is never evicted wastes space and eventually serves wrong answers. Everything cached should have a decay rule.

### 45. Phase Transitions (Know Your Thresholds)

Systems don't degrade gradually — they collapse suddenly at a threshold, just like water turning to ice. Know your limits before you hit them, not after.

### 46. Bernoulli's Principle (Fast Paths Stay Open)

The more you narrow a pipeline for critical fast paths, the more pressure builds. Keep your hot paths wide, clean, and unobstructed by secondary logic.

### 47. Refraction (Context Switching)

When a signal crosses boundaries — threads, processes, machines — it bends and slows. Minimize the number of context switches your hot path crosses.

### 48. Quantum Tunneling (Zero-Copy)

The fastest way to move data is to not move it at all. Pass a pointer, a reference, a handle. Let the reader come to the data instead of shipping the data to the reader.

### 49. Doppler Effect (Backpressure)

If a consumer is slower than a producer, the gap grows. The system must signal the producer to slow down before the buffer overflows. Backpressure is how fast systems stay stable.

### 50. Second Law of Thermodynamics (Complexity Only Grows)

Left unattended, systems become more complex, slower, and more disordered over time. Performance must be actively maintained — it does not preserve itself.

---

## Systems & Architecture Rules

### 51. Separation of Concerns

Fast paths and slow paths should never share the same code, thread, or process. Mixing them forces the fast path to inherit the cost of the slow one.

### 52. Fail Fast

Detect and reject bad input at the earliest possible moment. The deeper an error travels into a system before being caught, the more work gets thrown away.

### 53. Precomputation

Anything that can be calculated at build time or startup should never be calculated at runtime. Move work left in time whenever possible.

### 54. Pull Over Push

Let consumers request data when they are ready rather than having producers force it on them. Push overwhelms slow consumers; pull naturally regulates flow.

### 55. Immutability

Data that cannot change can be safely shared, cached, and parallelized without locks. Mutability is the root cause of most concurrency overhead.

### 56. Statelessness

A component that holds no state can be replicated infinitely and horizontally. State is what makes scaling hard. Eliminate it where you can, isolate it where you can't.

### 57. Event-Driven Over Polling

Never check whether something has happened — wait to be told. Polling burns CPU continuously; events wake the system only when there is real work.

### 58. Tiered Storage

Not all data deserves the same speed of storage. Put hot data in fast memory, warm data on fast disk, cold data in cheap storage. Paying for speed you don't need is waste.

### 59. Bulkhead Pattern

Isolate failures so they cannot cascade. A slow or broken subsystem should never be able to drag down unrelated parts of the system.

### 60. Mechanical Sympathy

Understand the hardware your software runs on. Code written with awareness of CPU cache lines, branch predictors, and memory buses outperforms code that ignores them, even if both are logically identical.

---

## The Unified Philosophy

Performance is not a feature you add — it is a property you preserve.
Every decision you make either spends or saves compute, memory, and time.
The rules above are simply ways of seeing where that spending is happening so you can stop paying for things you don't need.

The Master Rule: Everything is a trade-off between time, space, and complexity.
Every optimization rule above trades one of these for another.
Understanding which resource is your actual bottleneck tells you which rules to apply first.
