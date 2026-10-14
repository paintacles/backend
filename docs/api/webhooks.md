# Webhooks — `/api/v1/webhooks`

Inbound provider posts. Printful relies on fetch-and-confirm (re-read the
order from the provider API; mismatches quarantine) plus an optional
operator shared secret (`WEBHOOK_SHARED_SECRET` → `X-Webhook-Secret`
header). Printify additionally verifies `X-Pfy-Signature`
(HMAC-SHA256 of the raw body) against `PRINTIFY_WEBHOOK_SECRET` when set.
All endpoints return 202 with `{applied, note}` — providers retry webhooks,
so nothing 500-loops.

| Method | Path | Auth | Body | Success |
|---|---|---|---|---|
| POST | `/printful` | secret? + 60/min | provider body | 202 applied / duplicate / quarantined / unrecognized |
| POST | `/printify` | secret? + 60/min | provider body | 202 (same) |
| POST | `/test` | secret? + 60/min | test shape | 202 (dev) |
| GET | `/claims?page=&page_size=` | admin | — | 200 paginated claims |
| POST | `/claims/{id}/status` | admin | `{status: approved\|denied}` (once) | 200 claim / 404 / 409 |
| GET | `/events?page=&page_size=` | admin | — | 200 paginated ingest ledger |

Claims (`defect`/`lost`) open automatically on matching refunds and carry
evidence refs for the provider ticket.

Printify product events (`product:publish:*`) carry no order: `succeeded`
enqueues a `sync.printify_refresh` outbox row for the linked local product
(executed by the route pull / worker relay; no-op when the hash matches),
all other product topics record-only.
