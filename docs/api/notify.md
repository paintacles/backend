# Notify API

## Overview

The Notify domain is every email the shop sends and the controls around them. This document's route is the public one-click unsubscribe that the storefront's `/unsubscribe` page calls; the customer's email switches live under Customers (`docs/api/customers.md`), the staff tools under Admin Console, and Brevo's delivery feedback under Webhooks. The sections below the routes describe every email, its category and when it is sent.

## Base URL

```
/api/v1
```

All routes in this document are relative to this base unless a path starts with `/api/` or `/internal/`. Prefix with the API host for absolute URLs.

## Authentication

1 route(s) are public or use a shared secret instead of a token; each route's **Access** line says which.

No route here takes a Bearer token. Each route states in its **Access** line what it requires (a shared secret header, a signed token in the query or nothing), and its failures are listed in its own section.

## Headers

| Header | Required | Description |
|---|---|---|
| `X-Request-ID` | No | Send your own id to correlate a request; the response always echoes one (generated when absent). Quote it in bug reports. |

## Routes

### POST /email/unsubscribe

Switches off one category of optional email using the signed token from an email link, with no sign-in; it only ever switches off and is safe to repeat.

**Access:** Public; authenticated by the signed `token`  
**Rate limit:** `200/minute`

**Request**

Query parameters:

| Name | Type | Required | Constraints | Notes |
|---|---|---|---|---|
| `token` | string | Yes | - | The `token` query parameter of the unsubscribe link (`{FRONTEND_BASE_URL}/unsubscribe?token=...`). Signed; names the customer and the category; does not expire. |

**Response**

`200` `application/json`

```json
{
  "unsubscribed": "marketing"
}
```

| Field | Type | Notes |
|---|---|---|
| `unsubscribed` | string | The category that was switched off: `marketing`, `order_updates`, `reviews` or `wishlist_alerts`. |

**Status Codes**

| Code | When |
|---|---|
| `200` | Success |
| `400` | The token is not one we signed, or was tampered with |
| `422` | Request validation failed (`validation_error`) |
| `429` | Rate limit exceeded; honour `Retry-After` (`rate_limited`) |
| `500` | Unexpected server error; the body may not use the error envelope |

**Error Codes**

Errors use the standard envelope documented under Domain-Wide Codes.

| Code | HTTP | `field` | `meta` | When |
|---|---|---|---|---|
| `invalid_unsubscribe_link` | 400 | null | - | The token is not one we signed, or was tampered with. The answer deliberately says nothing about why. |
| `validation_error` | 422 | First failing field | `errors` (list of `{field, type, message}`) | A field failed type or constraint validation |
| `rate_limited` | 429 | null | `limit` | Too many requests |

**Notes**

Build the storefront page `{FRONTEND_BASE_URL}/unsubscribe`: read `token` from the URL, call this route and show the result. The link switches off the category in the token and nothing else, and cannot be pointed at another customer. A `GET` does nothing (`405`), so a mail scanner that opens links cannot unsubscribe anyone. When `API_BASE_URL` is set, optional emails also carry `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`, which mail clients POST to this same route. Rotating `SECRET_KEY` makes the links in already-sent emails invalid.

## Error Codes

Every error response uses one envelope:

```json
{
  "error": {
    "code": "invoice_not_found",
    "message": "Human-readable text; do not parse it",
    "field": null,
    "meta": null
  }
}
```

`code` is the stable machine-readable value to switch on. `field` names the offending request field when one applies. `meta` carries extra structured data for some codes and is documented per code.

### Domain-Wide Codes

These can appear on any route in this domain that has the matching **Access** requirement.

| Code | HTTP | When |
|---|---|---|
| `validation_error` | 422 | A path, query or body value failed validation. `field` is the first failing field; `meta.errors` lists every failure as `{field, type, message}`. The submitted value is never echoed back. |
| `payload_too_large` | 413 | The request body is over the size limit for the route. |
| `rate_limited` | 429 | Too many requests. Wait for the number of seconds in the `Retry-After` header, then retry. `meta.limit` names the limit hit. |

An unexpected server failure returns `500`. Its body is not guaranteed to use the envelope, so do not parse it and do not retry automatically; report the `X-Request-ID`.

### Codes by Route

Every route-specific code this domain returns, with the routes that can return it.

| Code | HTTP | When | Routes |
|---|---|---|---|
| `invalid_unsubscribe_link` | 400 | The token is not one we signed, or was tampered with. The answer deliberately says nothing about why. | `POST /email/unsubscribe` |

## Changelog

### 2026-11-10 (bulk order emails) NON-BREAKING

**Added**
- Templates `bulk_payment_reminder`, `bulk_design_deleted` (customer) and `admin_bulk_order_paid` (staff). They are in `GET /admin/notify/templates` and can be previewed like the others.

### 2026-10-20 NON-BREAKING

**Changed**
- Every route now has its own section with request fields, a response example and field table, status codes and error codes. No behavior changed.

**Frontend Migration**
- None required. The contract is unchanged; this only documents it in full.

### 2026-10-22 NON-BREAKING (review emails)

**Added**
- Templates `review_request`, `review_reminder`, `review_thanks` (switch `reviews`, each with its own unsubscribe link) and `review_added` (always sent, no link).

**Frontend Migration**
- None: the `reviews` switch already exists. Label it "Review requests and thank-yous".

---

### 2026-10-22 NON-BREAKING

**Added**
- `GET/PATCH /customers/me/email-preferences`: two optional switches, `reviews` and `wishlist_alerts`, both on by default. The GET response carries both; the PATCH body accepts both (still strict: any other key is a `422`).
- `POST /email/unsubscribe`: tokens for the two new categories; each switches off its own category and nothing else.

**Frontend Migration**
- Show two more switches on the email preferences screen and send them in the same PATCH.
- The data export's `email_preferences` object now lists the two new keys.

---

### 2026-10-21

- Promotional email now has one footer: postal address, the reason, the unsubscribe link. New setting `COMPANY_POSTAL_ADDRESS`, required in production with Brevo.

### 2026-10-20

- New: `cart_reminder`.
- New: the first marketing emails: `promotion_announcement`, `promotion_reminder`, `reward_issued`, `egg_discovered`.

### 2026-10-17 NON-BREAKING

- New: `GET` and `PATCH /customers/me/email-preferences`, `POST /email/unsubscribe`,
  `POST /webhooks/brevo/{token}`, admin suppression list and lift, dead-letter replay, the hourly health
  check. New settings: `BREVO_WEBHOOK_SECRET`, `API_BASE_URL`, `NOTIFY_ALERT_THRESHOLD`.
- **Behaviour change:** shipped and delivered emails can now be switched off by the customer. They were
  always sent before.
- **Fixed:** the send task was never retried by the broker (the retry label was missing), so one
  transient provider failure lost the email. Receipts, credit notes and refund and charge notices now
  also skip deleted accounts, like every other email.

### 2026-10-23 NON-BREAKING

**Fixed**
- `review_request` and `review_reminder`: `items` now lists each product once. An order that held two sizes of one product used to list its title twice, in an email that says reviews are one per product. No template or field changed.

**Frontend Migration**
- None required.

## Behavior Notes

Rules and background that sit behind the routes above. The route sections are the contract; these notes explain why it behaves that way.

### Introduction

Email is the only channel. Every message is written to the task outbox in the same transaction as the
event that causes it (a rolled-back payment sends nothing), then sent by the worker or by
`/internal/tasks/pull`. A send ledger makes each message go out once, and provider feedback (bounces,
complaints) keeps us from writing to addresses that cannot or do not want to receive mail.

### Every email we send

Each template has a **category**. Mandatory categories are never affected by a customer's choices.

| Template | Category | Mandatory | Sent when |
|---|---|---|---|
| `order_confirmation` | `order_money` | yes | Payment confirmed |
| `bulk_order_ready` | `order_money` | yes | The shop set up an order for the buyer and it is ready for payment. Carries the pay link and says custom designs are deleted `BULK_RETIRE_AFTER_DAYS` days after delivery or cancellation |
| `bulk_payment_reminder` | `order_money` | yes | The one reminder, `BULK_PAYMENT_REMINDER_DAYS` days after the shop set up an order the buyer has not paid. Carries the same pay link |
| `bulk_design_deleted` | `order_updates` | yes | After the event product and the stored design files of an admin-created order were deleted, `BULK_RETIRE_AFTER_DAYS` days after delivery or cancellation. A report, sent once |
| `order_receipt` | `order_money` | yes | Invoice issued |
| `order_cancelled` | `order_money` | yes | Order cancelled |
| `credit_note_issued` | `order_money` | yes | Credit note issued |
| `refund_approved`, `refund_declined` | `order_money` | yes | A refund request is decided (an approval on an offline payment says the owner will send the refund directly, not to a card) |
| `charge_returned` | `order_money` | yes | An unexpected charge is being returned |
| `order_shipped`, `order_delivered` | `order_updates` | **no** | Fulfillment reports shipped, delivered |
| `account_verify_email`, `account_password_reset`, `account_password_changed`, `account_confirm_email_change`, `account_email_change_requested`, `account_email_changed`, `account_locked`, `account_data_exported`, `account_deleted` | `account_security` | yes | The matching account event |
| `gift_check_in` | `gifts` | yes (a gift's recipient has no account or preferences) | Once, about 24 hours after a gift order is delivered, to the recipient email the sender gave. Asks "Have you received your gift?"; no prices, order number, address, message, marketing or sender name, and nothing follows it. The address leaves the order as it is sent and is kept in an audit record for `GIFT_AUDIT_DAYS` (90) days, which the email states |
| `admin_invite`, `admin_mfa_reset`, `admin_mfa_enabled`, `admin_mfa_disabled`, `admin_password_reset`, `admin_password_changed`, `admin_new_signin`, `admin_backup_code_used`, `admin_gift_paid`, `admin_gift_waiting` | `admin` | yes (staff only) | The matching admin event |
| `admin_bulk_order_paid` | `admin` | yes (staff only) | An admin-created order was paid by the buyer's card, or an owner recorded it as paid outside the card processor (then it names the method, the reference and who recorded it, so the other owners can check). Goes to every active owner |
| `admin_manual_refund_due` | `admin` | yes (staff only) | A refund on an offline payment was approved and is waiting for the owner to send the money. Goes to every active owner (every active admin when there is no owner) |

| `wishlist_digest` | `wishlist_alerts` | **no** | Saturdays, when saved items are back in stock (wishlist.md) |
| `review_request`, `review_reminder` | `reviews` | **no** | 7 days after delivery, and one reminder at day 30 if products are still unreviewed (reviews.md); they offer nothing |
| `review_thanks` | `reviews` | **no** | A review is submitted (reviews.md). The wording varies: one of 22 versions, chosen from the review id and the rating, so the same review always gets the same email |
| `review_added` | `account_security` | yes | Staff recorded a review the customer sent by email (reviews.md) |
| `cart_reminder` | `marketing` | **no** | A cart has been left alone for 48 hours (orders.md); offers nothing |
| `promotion_announcement`, `promotion_reminder`, `reward_issued`, `egg_discovered` | `marketing` | **no** | A promotion goes live, is halfway or 48 hours from its end, or a reward or hidden find is issued (promotions.md) |

Every promotional email ends with one footer: the postal address (`COMPANY_POSTAL_ADDRESS`, one line),
why the customer is receiving it, and a "Stop these emails" link (the same link as the one-click header).
Shipping updates keep their own note.

The promotional emails go only to customers who opted in (`marketing_emails`), never to a
suppressed address, carry an unsubscribe link and the one-click header, and are sent once per
customer, promotion and stage. They never say why a customer qualified.

### Templates

Each email is two files in `domains/notify/templates/emails/`: `<name>.txt.j2` (the plain text, and
the home of the **subject** and the inbox **preview line**) and `<name>.html.j2` (the branded message).
They are rendered by `domains/notify/rendering.py` with Jinja2:

- `layouts/base.html.j2`: the shell (logo or wordmark, one white card with an amber top bar, footer,
  dark mode). `layouts/message.html.j2`: eyebrow, heading, paragraphs, optional button. Most emails
  only set a few variables and write their paragraphs.
- `macros/ui.html.j2`: heading, paragraph, meta line, bulletproof button, line items, totals.
- HTML is autoescaped, so nothing a customer typed can become markup. Text is not, so a subject never
  carries `&amp;`.
- **Strict.** A value a template needs and that has no default raises instead of sending a blank.
  Optional values and their defaults are declared per template in `domains/notify/registry.py`
  (`TEMPLATE_META`, which also holds the category and mandatory flag). A blank or null value for a key
  that has a default counts as not given (no first name reads "Hi there,").
- `domains/notify/samples.py` holds a realistic context for every email. It is the contract for each
  template's inputs, the test fixture, and what the preview script renders.

**Adding or changing an email:** add the pair of files, add the name to `TEMPLATE_META` and
`SAMPLE_CONTEXTS`, and run `pytest tests/test_notify_templates.py`. It checks the subject, strict
inputs, escaping, that text and HTML carry the same values, Outlook-safe structure, brand colours only,
and contrast.

**Previewing:** `python scripts/preview_emails.py` writes all 39 emails (HTML and text) and an index
page to `./email-previews`. Open them in a browser; switch the system to dark mode for the dark layout.

**Logo:** set `EMAIL_LOGO_URL` and `EMAIL_LOGO_DARK_URL` (https, 453 x 80 px, shown at 227 x 40; the
dark one has cream lettering). Without both, the header is the text wordmark.

**Look:** Paintacles colour system. Navy headings and primary button (amber with ink text in dark mode),
amber only as the top bar and the eyebrow badge (never as text on a light surface), cream page, white
card, Fraunces for headings and Hanken Grotesk for text where the client can load them (Georgia and
Arial otherwise).

### Customer controls

- Defaults: `order_updates`, `reviews` and `wishlist_alerts` on, `marketing` off. `always_sent` lists the categories that cannot be
  switched (`order_money`, `account_security`).
- The body is strict: naming anything else (`order_money`, `receipts`, a typo) is a `422`, never a
  silent no-op, so a screen cannot show a switch that does nothing.
- `marketing` is the same setting as `marketing_emails` on `PATCH /me/preferences`, with the same
  consent time. Use either; they cannot disagree.
- A choice equal to the default is stored as no row.

#### Unsubscribe links

Optional emails carry a link in the body: `{FRONTEND_BASE_URL}/unsubscribe?token=...`. The storefront
page reads `token`, then calls `POST /email/unsubscribe?token=...` (no sign-in) and shows the result.
The link switches **off** the category in the token and nothing else; it never switches anything on, is
safe to repeat, and cannot be pointed at another customer. Links are signed with a key derived from
`SECRET_KEY` and do not expire, so rotating `SECRET_KEY` makes the links in already-sent emails invalid. A `GET` does nothing (`405`), so a mail
scanner that opens links cannot unsubscribe anyone.

When `API_BASE_URL` (this API's public https address) is set, optional emails also carry
`List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`, which mail clients show as an
unsubscribe button and POST to the same route. Unset, the header is omitted and the body link still works.

### Delivery feedback

`POST /webhooks/brevo/{BREVO_WEBHOOK_SECRET}` receives Brevo transactional events. Configure it in Brevo
for: delivered, hard bounce, blocked, spam (and invalid email if offered). The secret is the last path
segment (URL safe characters; several comma separated values overlap during a rotation; logs redact it).
Unset: open outside production, `503` in production. Wrong: `401`. Always `200` for a handled,
duplicate or ignored event, so Brevo does not retry-loop. A JSON array of up to 100 events is accepted.

| Event | Effect |
|---|---|
| `delivered` | Stamps `delivered_at` on the message |
| `hard_bounce`, `invalid_email` | Stamps `bounced_at`; suppresses the address (`hard_bounce`) |
| `blocked` | Same, reason `blocked` |
| `spam` | Suppresses the address (`complaint`) |
| `unsubscribe` | Suppresses optional mail only (`unsubscribe`) |
| anything else | Recorded as the message's last event; nothing else changes |

A suppressed address gets **no email of any kind**, mandatory included, except that an `unsubscribe`
only stops optional mail. A later bounce upgrades an `unsubscribe`; nothing downgrades a suppression, and
only an admin removes one. A bounce is never undone by a late `delivered`.

What we keep of an event is `{event, message_id}`. The recipient, subject and Brevo's reason text (which
often quotes the address) are not stored.

### Admin tools

Under `/admin` (a live admin session; writes are `{reason (10+ chars), confirmed: true}` and audited).

`replay` re-queues the original outbox row (the dead letter itself keeps no message). It answers `409` when
that row has been purged (14 days) or is already queued. A replay of an email that did go out is skipped by
the send ledger. A successful send clears the email's dead letter.

### What we keep about people

- **Suppressions hold an email address** (lower-cased), the reason, and the provider's message id. They
  are kept after the person deletes their account, on purpose: the address is what we must not write
  to, and forgetting it would send mail to a dead or complaining mailbox again. An admin can lift one.
- **Choices** are deleted with the account and included in the data export (`email_preferences`).
- The send ledger holds no address; the outbox keeps rendered emails until the 14 day purge (and until
  a deleted account's finished rows are removed).

### Reliability

- **Once.** `notification_log` has one row per `(channel, dedupe_key)`. A sender claims the key
  (`claimed`), sends, then marks it `sent`; a failure marks it `failed`. Both stay sendable on retry.
  A crash between the provider accepting a message and `sent` can duplicate one email; money never
  relies on this ledger.
- **Retries.** The send task is retried with backoff, up to 5 attempts, in worker mode. A refusal no
  retry can fix (Brevo `401`, `402`, `403`: bad key, no credits, account refused) stops at once.
  In serverless mode a failed send is dead-lettered and re-driven by `replay`.
- **Alerts.** Hourly (`sync.notify_health`, mirror `POST /internal/sync/notify-health`) counts
  `notify.send_email` dead letters touched in the last hour and logs an **error** line,
  `notify.failure_spike`, at `NOTIFY_ALERT_THRESHOLD` (default 5). Route error logs to your pager.
- **No addresses in logs or ledgers.** Failure records keep the provider's status and code, never the
  recipient or the body. Dead letters keep a masked recipient and the subject.

### Before the first real send (not enforceable from code)

1. In Brevo, verify the sender domain and address. Publish its SPF and DKIM records and a DMARC policy;
   without them, sign-up and password-reset mail lands in spam.
2. Set `NOTIFY_PROVIDER=brevo`, `BREVO_API_KEY`, `BREVO_SENDER_EMAIL` and `COMPANY_POSTAL_ADDRESS` (the
   footer of promotional mail needs a postal address; production refuses to boot without it).
3. Add the Brevo webhook (above) and set `BREVO_WEBHOOK_SECRET`.
4. Set `API_BASE_URL` to enable the one-click unsubscribe header.
5. Have the storefront serve `/unsubscribe` (reads `token`, POSTs it) and an email-preferences screen.
6. Send a test message to a mailbox you control and check the headers.
