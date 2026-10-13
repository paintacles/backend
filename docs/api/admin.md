# Admin — `/api/v1/admin`

Human-in-the-loop operations. Every write needs a reason (≥ 10 chars) AND
`confirmed: true`, the admin role, and writes an actor-attributed order
event. There is no quiet admin path.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| GET | `/review-queue` | — | 200 `{items: [{kind, order_id, detail}]}` kinds: `stale_unpaid`, `paid_unrouted`, `open_claim`, `fulfillment_created` | 403 |
| POST | `/orders/{id}/override-total` | `{new_total_minor, reason, confirmed}` (pending-payment orders only) | 200 repriced order + adjustment event | 404, 409 `override_not_allowed`, 422 `unconfirmed`/short reason |
| POST | `/orders/{id}/force-fulfilled` | `{reason, confirmed}` (routed/shipped only) | 200 fulfilled + events | 404, 409 `illegal_transition`, 422 `unconfirmed` |
| POST | `/orders/{id}/cancel-after-route` | `{reason, confirmed}` | 200 cancelled fulfillment + event | 404, 409 `cancel_not_allowed`/`provider_cancel_failed`, 422 `unconfirmed` |
