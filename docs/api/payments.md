# Payments — `/api/v1/payments`

Intents + append-only transaction ledger behind a PSP port (TestProvider in
dev; Flutterwave later without touching services). Amounts always come from
the order total. Refunds carry reasons: `defect`/`lost` open provider
claims; `preference`/`cancel_pre_production` settle as store cost.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/orders/{id}/pay` | customer (owner) | — | 201 confirmed (replay-safe: same payment back) | 409 `order_not_payable` |
| GET | `/orders/{id}` | customer (owner) | — | 200 payment | 404 `payment_not_found` |
| POST | `/{id}/refund` | customer (owner) | `{amount_minor>0, reason}` | 200 (partial or full; full flips order to refunded) | 404, 409 `refund_not_allowed`/`over_refund` |
| GET | `/{id}/transactions?page=&page_size=` | customer (owner) | — | 200 paginated ledger | 404 `payment_not_found` |

Payment machine: `pending → confirmed → partially_refunded → refunded`
(`failed` stays payable). Every charge/refund attempt is ledgered.
