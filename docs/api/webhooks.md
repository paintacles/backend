# Webhooks — `/api/v1/webhooks`

Inbound provider posts. Neither provider signs with a documented HMAC, so
authenticity comes from fetch-and-confirm (re-read the order from the
provider API; mismatches quarantine) plus an optional operator shared
secret (`WEBHOOK_SHARED_SECRET` → `X-Webhook-Secret` header). All endpoints
return 202 with `{applied, note}` — providers retry webhooks, so nothing
500-loops.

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
