# Reviews: Domain Specification

## Purpose

Reviews let people who received a product tell future buyers how it turned out, and give the shop an
honest average to show. They exist because a print-on-demand shop cannot show a physical product in
hand, and buyers decide on what other buyers say. Without a verified source, ratings are easy to fake
and the average means nothing. The domain sits between orders and fulfillment (which prove a purchase
and a delivery), the catalog (which shows the average) and notify (which asks for and thanks reviews).

## Core Concepts

**Verified buyer.** Only a customer who received the product can review it. The proof is a delivered
order that was not cancelled or refunded, never something the customer types.

**Review window.** Delivery opens a window of 60 days for each product in the order. The window is a
permission recorded per delivered order item (a review request); whether it is still open is judged
against the clock every time, so nothing has to run to close it. A later delivery of the same product
opens a new window.

**One review per customer per product.** However many times a customer bought the product, they have
one review of it. The database enforces this, so two simultaneous submissions cannot both succeed.

**Moderation status.** Every review has a status: `pending`, `approved`, `rejected` or `hidden`. Every
status keeps the row. Only `approved` is public, and only `approved` counts in the product's average.

**One edit.** A customer can change their review once, within 14 days of writing it. The edit sends the
review back to `pending`. After that, changes go through support.

## Entities

**Review.** A rating from 1 to 5, an optional title, a body, the status, who wrote it (the customer or a
staff member recording an emailed review), the name shown, whether the order held several products
(`bulk_checkout`), and the edit and reply state. It is tied to the customer, the product and the order
it came from.

**Review request.** The permission to review one delivered order item: when it opened, when it closes,
and whether the request and reminder emails for it have been decided.

**Review event.** One line of an append-only history: the status change or action, who did it, and a
note. It is never changed or deleted.

**Rating counters.** Five counters per product, one per star, count its approved reviews. The count and
the average are computed from them by the database, so they cannot disagree with each other.

## Behaviors

**Eligibility.** A review is accepted when the customer has an open window for the product, the order
is not cancelled or refunded, and no review of that product exists. Otherwise the customer is told why
(no purchase, window closed, order not eligible, already reviewed). A product the customer never
received reads as "nothing to review here", and so does someone else's order.

**Name shown.** First name and the first letter of the last name ("Ada L."), or "Verified buyer" when
there is no name. The email and the full surname are never shown.

**Automatic checks.** A link, an email address or phone number, a word or phrase from the blocked list (`shared/data/blocked_terms.txt`: spam, scams, off-shop contact, paid reviews, adult and gambling wording, profanity, abuse), repeated characters or shouting marks a review as flagged. Flags never
reject a review: the review is accepted as `pending` and the flag only tells the moderator to look
closely.

**Bulk checkout.** When an order held several products, the customer can review them in one call. Each
product still gets its own review, and one failing does not stop the others. The reviews carry
`bulk_checkout` so staff can spot a batch.

**Edit.** The customer's edit is allowed once, only inside the 14 days, and never on a hidden review.
The check and the write are one database statement, so two devices cannot both edit. If the review was
approved, its old stars leave the average at once and the new ones join only when it is approved again.

**Moderation.** Staff move a review along `pending` to `approved` or `rejected`; `approved` to `hidden`
or back to `pending`; `rejected` to `approved` or `pending`; `hidden` to `approved`. Every move is
recorded with who and why, and the product's counters change in the same transaction.

**Store reply.** Staff can write one public answer under a review and remove it. It shows once the
review is public.

**Staff corrections.** Staff can correct stars, title or text at any time with a note. This does not
use up the customer's edit and does not change the status.

**Emailed reviews.** When a customer sends a review by email, staff record it against a real delivered
order item. They must confirm the customer agreed to it being published. The time window does not
apply, the review is marked as entered by staff, and the customer is told.

**Rating in search.** Products show their average and count. Search can filter by a minimum rating and
sort by rating, but a product's rating counts for the filter only once it has at least three approved
reviews, so one five-star review cannot top the list.

**Emails.** Seven days after delivery, one email lists what is still unreviewed; if some remain, one
reminder follows near the end of the window. A review is thanked once, with one of 22 versions picked from the review's id. The thank-you is meant to make the customer feel they chose well and that the shop is glad to have them, using true things about the purchase (it was made after they ordered, nothing was left over). Reviews averaging 3.5 stars or more get the "you chose well" versions; lower ones get versions that thank the customer for being candid and point to support. The wording lives in `domains/reviews/thanks_copy.py`. None of them offers a discount,
recommends a product or flatters. Customers can switch these off with the `reviews` email choice. The
notice that staff recorded an emailed review is always sent.

**Counters repair.** A nightly pass compares each product's counters with its approved reviews and
rewrites any that differ.

## State Machines

### Review status

| State | Meaning |
|-------|---------|
| `pending` | Waiting for a check. Not public, not counted. |
| `approved` | Public and counted. |
| `rejected` | Not public, not counted. Can be approved later or re-queued. |
| `hidden` | Was public, now withdrawn. Not counted. Can only come back as approved. |

```
pending  ──► approved ──► hidden
   │           │  ▲          │
   ▼           ▼  │          ▼
rejected ◄──── pending    approved
rejected ──► approved | pending
```

The customer's edit moves `approved` and `rejected` reviews to `pending`; a `pending` review stays
pending. No state is final.

## Use Cases

**Reviewing after delivery.** A parcel arrives. A week later the customer gets an email listing what
they have not reviewed. They write a review, get a thank-you email, and it appears on the product page
after a check.

**Fixing a mistake.** A customer picked four stars and meant five. They edit once. The review goes back
for a check, and until it is approved again it does not count.

**Recording an emailed review.** A customer replies to a shipping email with their opinion. Staff find
the order item, confirm consent and record it. The customer is told, and cannot write a second one.

**Handling a bad review.** A review contains a link. It is flagged and waits. Staff reject it; the row
and its history stay.

**Leaving the shop.** A customer deletes their account. Their reviews stay, shown as "Verified buyer",
because other buyers rely on them and the stars are not personal data once the name is gone.

## Design Decisions

**Verified buyers only.** Decision: no review without a delivered order. Why: it is the only reliable
proof the reviewer owns the product. Tradeoff: someone who bought elsewhere cannot review.

**The window is a permission, judged by the clock.** Why: nothing needs to run to expire it, and a
sweep that is down cannot leave a window open or closed wrongly. Tradeoff: reading the window means
comparing times on every use.

**Flags send to pending, never reject.** Why: automatic filters make mistakes, and an honest review
wrongly rejected silently is worse than a person reading one more. Tradeoff: moderators see spam too.

**Every status keeps its row.** Why: the history is evidence for disputes and appeals. Tradeoff: the
table grows with spam.

**Counters per star, computed average.** Why: an atomic increment cannot lose an update under
concurrency, and a stored average could drift. Tradeoff: five columns and a repair job.

**Edit sends the review back to check.** Why: otherwise an approved review could be swapped for
anything. Tradeoff: a corrected review disappears for a while.

**The notice of a staff-recorded review is mandatory mail.** Why: it records something done in the
customer's name. Tradeoff: it ignores the `reviews` switch.

**No photos, no product recommendations in review mail.** Why: photos need storage and moderation we do
not have, and mail about a review must not turn into sales mail. Tradeoff: reviews are text only.

## Constraints and Non-Goals

**Constraints.** A review always belongs to a delivered, paid order. A customer never has two reviews of
one product. Only approved reviews are public or counted. The history is append-only. A rating is never
written through the product API.

**Non-goals.** Review photos, voting on helpfulness, reviews by visitors, rating variants separately,
price or discount incentives for reviewing, replying by anyone but staff, automatic approval.

## Side Effects

**On delivery.** A review request is opened for each product in the order. A failure here never blocks
the delivery update; it is recorded for follow-up.

**On submitting.** One thank-you email is queued, unless the customer switched `reviews` off.

**On approval, hiding or an edit.** The product's counters change, and so its average and count in the
catalog and search.

**On account deletion.** The customer's reviews are anonymised, their review requests are removed, and
the data export lists their reviews.

## Glossary

**Review request.** The recorded permission to review one delivered order item.

**Window.** The 60 days after delivery in which a review can be written.

**Flag.** An automatic mark (link or blocked word) telling a moderator to look closely.

**Bulk checkout.** An order with more than one product, whose products were reviewed together.

**Store reply.** The shop's public answer under a review.

**Counters.** The five per-star totals of approved reviews kept on each product.

## Changelog

### 2026-10-22

**Added**
- The domain: purpose, concepts, behaviors, the status machine and the decisions above.

**Impact**
- Any product screen can rely on `rating_avg` being null until a review is approved.
