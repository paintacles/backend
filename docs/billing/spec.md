# Billing and Card Payments: Domain Specification

Covers the payment lifecycle (`domains/payments`) and its paper trail (`domains/billing`).
The technical contract lives in `docs/api/payments.md` and `docs/api/billing.md`;
the build plan and task history in `docs/billing-plan.md`.

## Purpose

This domain turns a priced order into captured money and keeps an honest record of it.
It charges a customer's card through a payment provider (Flutterwave v4), proves the
money arrived before anything is fulfilled, refunds it later, and issues the documents
(invoice, credit note, receipt email) that a customer and an accountant rely on. Without
it, orders could ship unpaid, a timeout could charge twice, and refunds would leave no
trace. It sits between checkout (which prices the order) and fulfillment (which must
only act on paid orders).

## Core Concepts

**Durable intent**
Before the provider is ever contacted, the attempt is written down and committed. If the
process dies, times out, or the provider's reply is lost, a record exists that the system
can reconcile by asking the provider what happened. Money never moves without a record
that can be found again.

**One confirm path**
An order becomes paid in exactly one place. The webhook, the customer returning from 3DS,
and the periodic sweep all lead to the same function, which asks the provider for its own
record of the charge and checks status, amount, currency and reference against ours.
What a webhook claims is used only to find the payment, never as proof.

**Unknown is not failed**
When the provider cannot be reached, the outcome of a charge or refund is unknown. The
domain never marks an unknown outcome as failed (the customer might have been charged) and
never retries blindly (it might charge twice). It keeps the attempt open and resolves it by
lookup.

**Documents follow money**
An invoice exists because a payment was confirmed; a credit note exists because a refund
settled. They are issued in the same transaction as the money event, numbered without gaps,
and never edited or deleted.

## Entities

**Payment**
The money side of one order: amount, currency, status, the current attempt number, and, while
a bank step is outstanding, what the customer must do next. An order has at most one payment;
it can have several attempts.

**Ledger transaction**
One charge attempt or one refund. Created before the provider is called and moved forward to
a final status. Charge transactions carry the reference that identifies the attempt to the
provider and the processor fee once known. Refund transactions carry the reason.

**Provider customer**
The provider's identifier for one of our customers, stored so repeat checkouts reuse it.

**Payment review**
A charge the provider captured that must not count as the order's payment: a *mismatch* (amount, currency or reference disagree) or a *duplicate* (a second successful charge on a paid order). Opened when the charge is flagged, one per evidence ledger row; decided by an admin; never deleted. It records what the provider says was captured, who decided, why and when.

**Refund request**
A customer's (or admin's) ask to return an amount for a reason. It records who asked, who decided, why and when. Only an approval creates a refund transaction.

**Saved card**
A provider token for a card the customer chose to keep, plus last four digits and expiry for
display. It never contains the card number or security code. It belongs to one customer.

**Invoice and invoice lines**
A frozen copy of what the customer bought and paid: lines, subtotal, discount, shipping, tax
(with the rule that produced it), total. One per order.

**Credit note**
A frozen record of one completed refund, with the share of tax it returns. Always refers to an
invoice.

**Relationships**
- A payment belongs to exactly one order; an invoice belongs to exactly one order.
- A credit note belongs to exactly one invoice and exactly one completed refund.
- A saved card belongs to exactly one customer and can only be used by that customer.
- A refund request belongs to one payment; an approved one has exactly one refund transaction.
- A payment review belongs to one payment and to exactly one evidence charge row; its refunds (one at a time, earlier failed ones stay in the ledger) point back at that charge.

## Behaviors

**Server-owned money.** The amount, currency, reference and redirect target are never accepted
from the client. The amount is the order total; currency is USD.

**Replay safety.** Asking to pay an order that is already confirmed, or waiting for a bank
step, returns the same payment and charges nothing. Asking while an attempt is mid-flight is
refused. After a failed attempt a new attempt may start, up to five per order.

**Bank steps.** A card may need a 3DS redirect, a PIN, a one-time code, or a billing address.
The payment waits in `requires_action` and reports what is needed. The customer completes it
and the result arrives through the confirm path.

**Refunds need a human decision.** A customer can only ask. Asking records a request and moves nothing; the provider is contacted only when an admin approves, with a written reason and an explicit confirmation, and the approval is stamped with who, why and when. Decisions are final (a request is approved, rejected or withdrawn once). An admin can also refund directly (for example a duplicate charge), under the same safeguards, recorded as a request approved by its author. Open requests reserve nothing; the cap is checked again at approval.

**Cancelling a paid order asks for the money back, it does not take it.** When a customer cancels an order that was already paid (and not yet routed), or a charge is captured after an order was cancelled, the domain opens a refund request for everything still refundable. An admin decides it like any other.

**Customers hear the outcome.** Approving or rejecting a request queues one email to the customer in the same transaction as the decision. The admin's reason is internal and is never in the email.

**Refund reservation.** A refund reserves its amount the moment it is approved, so two
simultaneous refunds cannot together exceed what was captured. Nothing about the payment,
order or documents changes until the provider reports the refund finished. A refund that fails
frees its amount and alerts an operator.

**Mismatch refusal.** If the provider reports success but the amount, currency or reference
disagree with our record, the payment is not confirmed, the attempt is frozen as a mismatch with
the evidence on it, an operator is alerted and a payment review is opened, and the customer cannot start another attempt until
it is resolved (money may have moved).

**Double charges.** If a second charge succeeds for an order that is already paid (for example an
attempt we closed as failed that had actually captured money), it is recorded as a duplicate, an
operator is alerted and a payment review is opened to refund it. It is never silently ignored.

**Late and odd money.** If a charge succeeds after we gave up on it, or after the customer
cancelled the order, the money is kept on record as a confirmed payment (so it can be refunded)
and an operator is alerted. A confirmed payment is never silently dropped.

**Saved cards are opt-in.** A card is saved only when the customer asks, only after a payment
succeeds, and only as a token. Removing a card stops us using it; the provider offers no
deletion, so the token remains on their side.

**Captured money that is not the payment waits for a person.** A mismatch or duplicate opens one payment review. An admin either refunds that charge through the provider (the provider is asked first and must still show it captured for exactly the flagged amount) or attests it was handled outside Paintacles. Both need a written reason and explicit confirmation and are stamped with who, why and when. There is no "accept it as the payment": confirming money that does not match the order would mark it paid for the wrong amount. The refund returns the whole captured amount, outside the order's own refund cap, and never changes the order's payment, invoice or credit notes. A mismatched attempt stays frozen, and the customer cannot retry, until the review is resolved; then the attempt counts as failed and they may pay again. If the provider fails the refund the review reopens, because the money is still out.

**Documents never block money.** If an invoice cannot be built, the payment still confirms and an
operator is alerted; the periodic sweep builds the invoice later. A refund that completes always
settles even if its credit note fails.

**Frozen means frozen.** A mismatch attempt stays a mismatch even if a later provider read agrees; a person decides what happens to it. A refund the provider refuses outright fails once (amount freed, operator alerted) instead of being retried; only an unknown outcome (timeout, idempotency conflict) is retried.

**Customers see outcomes, not internals.** The order timeline a customer reads is a projection of the audit ledger: admin identities, written reasons and provider detail never appear in it.

**Backstop.** A sweep re-checks anything unresolved. It never holds a lock across many provider
calls and skips orders that something else is already handling.

## State Machines

### Payment status

| State | Meaning |
|-------|---------|
| `pending` | An attempt is running or the provider is still processing |
| `requires_action` | Waiting for the customer to finish a bank step |
| `confirmed` | Money captured and verified. Fulfillment may proceed |
| `failed` | The latest attempt did not succeed. A new attempt may start |
| `partially_refunded` | Some, not all, of the money has been returned |
| `refunded` | All of the money has been returned |

```
pending ----------------------> confirmed
pending ----------------------> requires_action ----> confirmed
pending | requires_action -----> failed ----(new attempt)----> pending
confirmed --(refund completes)--> partially_refunded --(rest completes)--> refunded
```

`refunded` is final. `failed` is final for that attempt only. Only the server decides status;
the frontend never predicts it.

### Ledger transaction status

```
charge: initiated -> pending | requires_action -> succeeded | failed | mismatch | duplicate
refund: initiated -> pending -> succeeded | failed
```

States only move forward. `mismatch` rows are evidence and never become `succeeded`.

### Refund request

```
requested --(admin approves)--> approved   (creates the refund; provider called)
requested --(admin rejects)---> rejected
requested --(customer withdraws)--> cancelled
```

All three exits are final. Only `approved` ever has a refund transaction.

### Payment review

```
open --(admin refunds)--> refunding --(provider completes)--> refunded
open --(admin attests handled outside)--> closed_external
refunding --(provider fails the refund)--> open   (alert raised; decide again)
```

`refunded` and `closed_external` are final. `refunding` to `open` is the only backward step, and it is loud. A review is decided once at a time: it cannot be refunded twice or refunded and closed.

### Saved card

`active` -> `deleted`. Deleted is permanent for that token.

### Invoice

`issued` -> `void`. A voided invoice is kept; corrections after a refund are credit notes.

## Use Cases

**Paying with a new card.** The customer enters a card. If the bank asks for nothing further the
payment is confirmed within the same request, the order is paid, an invoice is issued and a
receipt email is queued. If the bank asks for a step, the customer is guided through it and the
order is paid when the bank agrees.

**Paying again with a saved card.** A returning customer picks a saved card; no card details are
typed or sent. The bank may still ask for a step, and the same flow applies.

**A card is declined.** The attempt fails with a short reason, the order stays payable, and the
customer tries another card. The invoice is only ever issued once.

**The provider goes quiet.** The customer is told the outcome is unknown and not to retry yet. The
attempt stays recorded. Within minutes the sweep asks the provider; if the charge exists the order
is paid, if the provider never saw it the attempt is closed and the customer can try again.

**A refund.** The customer asks, with a reason and an optional note. An admin reviews the request in the review queue and approves or rejects it. After approval the refund is pending until the provider completes it,
possibly days later. Then the payment and order change, a credit note is issued and the customer is
emailed. Defects and losses also open a cost-recovery claim with the print provider.

## Design Decisions

**Card data passes through our server.**
- Decision: Use the provider's direct card API; our server encrypts card fields before sending.
- Why: It gives a native checkout and enables saved cards without a hosted page.
- Tradeoff: The card route is in PCI-DSS SAQ D scope. We compensate with no storage, no logging,
  masked types, scrubbed error reports, validation errors that never echo input, and a strict
  rate limit. Completing the SAQ D attestation is a business obligation, not code.

**Commit intent before calling the provider.**
- Decision: The attempt row is committed before the network call.
- Why: A crash between charging and recording would otherwise lose a paid order.
- Tradeoff: A request commits partway through; the sweep exists to finish what a dead request
  could not.

**Confirm by provider read, not by webhook payload.**
- Decision: Always re-read the charge from the provider.
- Why: A forged or stale webhook must not be able to mark an order paid.
- Tradeoff: One extra provider call per payment.

**Refunds are requested by customers and approved by admins.**
- Decision: No customer action sends money back; an admin approval with reason and confirmation is the only trigger.
- Why: Refunds are irreversible money movement (principles 9 and the unsafe-actions constraint): they need explicit intent, confirmation and an auditable trace.
- Tradeoff: Refunds are not instant for the customer; support must work the queue.

**Reviews have two decisions, not three.**
- Decision: refund it, or attest it was handled elsewhere. Never accept it as the payment.
- Why: Principle 1 and the money invariants: an order is paid only for the amount that matches it. A wrong-sized charge is returned and the customer pays again.
- Tradeoff: an operator cannot rescue a mismatch by hand; the cost is one extra checkout for the customer.

**Refunds are asynchronous end to end.**
- Decision: Order, payment and credit note change only on provider-confirmed success.
- Why: Card refunds take days and can fail; treating a request as done would lie to customers.
- Tradeoff: The customer sees "pending" for a while.

**One lock order.**
- Decision: Every path locks the order row, then the payment, then the ledger.
- Why: A different order in the sweep deadlocked against webhooks during validation on Postgres.
- Tradeoff: Slightly coarser locking per order.

**Gapless document numbers from a counter, not a database sequence.**
- Decision: Invoice and credit note numbers come from a per-year counter updated in the issuing
  transaction.
- Why: Sequences leave gaps on rollback; many tax regimes expect none.
- Tradeoff: Issuing documents serializes briefly. Volume makes this irrelevant.

**Runner symmetry.**
- Decision: Webhooks run in the request in both runner modes. The sweep is one function exposed
  as a taskiq cron and as a secret-guarded `/internal` route. Emails use the outbox.
- Why: Serverless deployments have no resident worker; behavior must be identical in both modes.
- Tradeoff: The webhook gets a single provider attempt and answers non-200 to ask for a retry.

## Constraints and Non-Goals

**Constraints**
- Amounts are integers in minor units; the only currency is USD.
- No fulfillment before a confirmed payment.
- Every confirmation matched the provider's own record on status, amount, currency and reference.
- An invoice satisfies `total = subtotal - discount + shipping + tax`; credit notes for an invoice
  never exceed its total, and their tax adds up to the invoice's tax.
- Card numbers, security codes, PINs and OTPs are never stored or logged.
- Production never uses the test provider, and sandbox credentials never run in production.

**Non-Goals**
- Subscriptions and recurring billing schedules.
- Payment methods other than cards; currencies other than USD.
- Chargebacks, payouts, settlement reconciliation, tax filing.
- Deleting a token at the provider (no endpoint exists).
- Backfilling invoices for orders paid before this domain existed.

## Side Effects

**On payment confirmed.** The order becomes paid and fulfillment may route. An invoice is issued and
a receipt email is queued in the outbox (sent by the worker relay or the serverless pull). A card
is saved if the customer opted in.

**On payment failed.** The order remains payable and a payment-failed event is recorded on the order.

**On a refund request decided.** The customer is emailed (approved: sent to the card issuer, 3 to 15 days; rejected: reply for another look). The decision, the requester and the decider are order events.

**On a paid order cancelled.** A refund request is opened for the remaining refundable amount; no money moves.

**On refund completed.** The payment moves to partially refunded or refunded; at fully refunded the
order becomes refunded. A credit note is issued and emailed. Defect and loss refunds open a provider
claim.

**On a payment review decided.** A refund decision queues one customer email in the same transaction (generic: no reason, no provider ids); both decisions write an order event naming the admin, hidden from the customer's timeline. The refund ledger row records which charge it returns.

**On anything unexpected.** Mismatches, charges for cancelled orders, failed refunds and failed
documents each create an operator alert (dead letter, task `payments.<kind>`).

## Glossary

**Attempt**: one try at charging an order; reference `<payment id>-<attempt number>`.
**Reference**: our identifier for an attempt, sent to the provider and echoed back in its records.
**Confirm path**: the single function that turns a provider-verified charge into a paid order.
**Next action**: the bank step a payment is waiting on.
**SAQ D**: the PCI-DSS self-assessment for merchants whose servers handle card numbers.
**Sweep**: the periodic reconcile job.
**Payment review**: an admin decision on a captured charge that is not the order's payment.
**Evidence row**: a ledger charge row frozen as `mismatch` or `duplicate`; never rewritten.
**Outbox**: the table of tasks (emails) written atomically with business changes.

## Changelog

### 2026-10-14 (review desk)
Added payment reviews (mismatch and duplicate charges), their state machine and the two decisions; frozen mismatches stay frozen; rejected refunds fail once instead of retrying; customers see an allowlisted order timeline.

### 2026-10-14
Initial specification: card payments (Flutterwave v4, USD), saved cards, asynchronous refunds,
invoices, credit notes, reconcile sweep.
