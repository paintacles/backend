# Paintacles API — domain contracts

Base: `/api/v1`. Errors are always `{"error": {"code", "message", "field?", "meta?"}}`.
Lists are always `{items, total, page, page_size, pages}`.
Mutating checkout/payment routes require `Idempotency-Key` semantics (see orders).

| Domain | Doc |
|---|---|
| catalog | [catalog.md](catalog.md) — products, variants, images, artwork, collections |
| customers | [customers.md](customers.md) — register/login, profile, addresses |
| orders | [orders.md](orders.md) — carts, idempotent checkout, tracking, cancel |
| payments | [payments.md](payments.md) — pay, refunds with reasons, ledger |
| inventory | [inventory.md](inventory.md) — provider locations, levels, availability |
| fulfillment | [fulfillment.md](fulfillment.md) — routing, variant maps, cancel |
| webhooks | [webhooks.md](webhooks.md) — provider ingestion, claims, events |
| admin | [admin.md](admin.md) — review queue, overrides, force actions, Printify sync |
| ops | [ops.md](ops.md) — serverless cron surface (task pull + sweeps) |
