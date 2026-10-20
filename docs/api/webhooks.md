# Webhooks — `/api/v1/webhooks`

Inbound provider posts. Printify deliveries verify `X-Pfy-Signature`
(HMAC-SHA256 of the raw body) against `PRINTIFY_WEBHOOK_SECRET`. Printful signs
nothing, so its URL carries a shared secret (`/printful/<PRINTFUL_WEBHOOK_SECRET>`, a path segment, never a query string; several comma separated values may overlap during a rotation; logs and error reports redact it).
In production an unset secret refuses the request (503) and the app does not boot without
it; outside production an unset secret leaves the endpoint open. Every
provider additionally goes through fetch-and-confirm (re-read the order
from the provider API; mismatches quarantine). All endpoints return 202
with `{applied, note}` — providers retry webhooks, so nothing 500-loops.

| Method | Path | Auth | Body | Success |
|---|---|---|---|---|
| POST | `/printful/{token}` | path token + 60/min | provider body | 202 applied / duplicate / quarantined / unrecognized; 401 bad token; 503 unconfigured |
| POST | `/printify` | HMAC + 60/min | provider body | 202 (same); 401 bad signature; 503 unconfigured |
| POST | `/flutterwave` | HMAC + 60/min | provider body | **200** `{applied, note}` / 401 bad signature / 503 retry later |
| POST | `/brevo/{token}` | path token + 60/min | Brevo event (or an array of up to 100) | **200** `{applied, received}`; 400 bad body; 401 bad token; 503 unconfigured. See notify.md |
| POST | `/test` | 60/min | test shape | 202 (dev and test only; 404 in production) |
| GET | `/claims?page=&page_size=` | admin | — | 200 paginated claims. Item: `{id, provider, provider_order_id, order_id, kind (defect or lost), status, evidence, created_at, updated_at}` |
| POST | `/claims/{id}/status` | admin | `{status: approved\|denied}` (once) | 200 claim / 404 / 409 |
| GET | `/events?page=&page_size=` | admin | — | 200 paginated ingest ledger. Item: `{id, provider, event_id (the provider's id, the dedupe key), applied, note, created_at}` |

Each event is stored with its body up to 16 KiB; a larger body is kept as `{truncated, bytes, sha256}` (dedupe and processing
use the parsed event, not the stored copy). A request body over 256 KiB is refused with `413 payload_too_large`.

Claims (`defect`/`lost`) open automatically on matching refunds and carry
evidence refs for the provider ticket.

Printify product events (`product:publish:*`) carry no order: `succeeded`
enqueues a `sync.printify_refresh` outbox row for the linked local product
(executed by the route pull / worker relay; no-op when the hash matches),
all other product topics record-only.

## Flutterwave (payments)

`POST /api/v1/webhooks/flutterwave` receives `charge.completed` and
`refund.completed`. Flutterwave counts anything other than `200` as a failure
and retries (3 times, 30 minutes apart, 60 second timeout), so this route
answers `200` for handled, duplicate, unknown and ignored events and a
non-200 only when a retry is wanted.

- Signature: header `flutterwave-signature` must equal
  `base64(HMAC-SHA256(raw body, FLUTTERWAVE_<ENV>_WEBHOOK_SECRET))`, compared
  in constant time before anything is read or written. `401 bad_webhook_signature`
  on mismatch; `503 provider_unconfigured` if the secret is not set (fail closed).
- Dedupe: `webhook_id` (or `id`) in `processed_events`; replays answer
  `{applied:false, note:"duplicate acknowledged"}`.
- The payload only locates our records. Status, amount, currency and
  reference come from a fresh provider read; a disagreement is never confirmed
  (a `mismatch` ledger row, a `payments.charge_mismatch` dead letter and a
  payment review for an admin are created instead). A redelivery whose read later agrees
  does not release a frozen mismatch; only an admin decision does.
- `503 provider_unavailable` when that provider read fails: nothing is
  recorded, so Flutterwave's retry is processed. The reconcile sweep
  (`docs/api/ops.md`) is the backstop for lost webhooks.

### Changelog

#### 2026-10-14 NON-BREAKING
**Added**: `POST /flutterwave`. **Changed**: nothing for existing providers.
