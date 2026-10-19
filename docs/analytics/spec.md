# Analytics: Domain Specification

## Purpose

Analytics gives the shop's administrators a few honest counts about the business, so the shop can
serve families better: what sells in each season, where orders go, how often refunds happen and why,
how long orders actually take to ship and arrive, and whether our emails are welcome. It exists
because these answers sit in the orders, payments, fulfillment and notification data the platform
already owns, and without a place to ask for them
the only signal is a complaint. It describes groups of orders, never a person. It sits beside the other
domains as a reader: it asks them for data and never changes anything.

How visitors move around the storefront (pages, devices, funnels) is measured by the storefront
itself and is outside this backend. The backend neither receives that data nor depends on how it is
collected.

## Core Concepts

**Insight.** A named, read-only summary of one business question, counted by group and by month.
The set of insights is fixed. Adding one is a change to this specification first.

**Truth stays where it lives.** Every insight is computed from the domain that owns the fact, at the
moment it is asked. Nothing is copied into a second store, so an insight can never disagree with the
order or refund record it came from.

**Minimum group size.** A group with fewer than 10 underlying records is reported as withheld, not as
a number. This prevents a row from singling out one customer, for example the only order shipped to a
small country in a month.

**Counts only.** An insight returns counts and elapsed days. It never returns a customer, an order,
an address, an email, an amount or a free text field.

**Report what happened, never predict.** The fulfillment provider prints and ships the orders, and the
shop does not forecast how long that takes. Insights report the days orders actually took. They are
evidence for the shop's decisions, not a promise to customers.

## Entities

**Insight result.** The answer to one insight for a date range: a list of rows, each with a group
label (a collection, a country, a refund reason), a month, and either a count or a `withheld` mark.

**Date range.** A start and end that bound the orders or refunds considered. The default is the last
90 days. The longest allowed range is 366 days. Rows are grouped by calendar month in UTC.

**Delivered date.** The moment an order was first reported delivered. The orders domain owns and sets
it. Analytics only reads it.

The analytics domain owns no table.

**Relationships**
- Sales and country insights read paid orders and the collections their items belong to.
- The refund insight reads refunds and their stated reason.
- The shipping and delivery insights read when an order was paid, when the provider reported it
  fulfilled or shipped, and when it was reported delivered.
- The email insight reads the email choices customers have made in the notification domain.

### The insights

| Insight | Question it answers | Group | Counts |
|---|---|---|---|
| `sales_by_collection` | What sells in each season | collection | paid orders containing an item from the collection, per month |
| `orders_by_country` | Where our customers are | shipping country | paid orders per month |
| `refunds_by_reason` | How often and why money goes back | `defect`, `lost`, `preference`, `cancel_pre_production` | refunds per month |
| `ship_days_by_country` | How long before an order leaves the provider | shipping country | median days from paid until the provider reported the order fulfilled or shipped, per month |
| `delivery_days_by_country` | How long delivery takes | shipping country | median days from paid until reported delivered, per month |
| `email_unsubscribes_by_category` | Whether our emails are welcome | `order_updates`, `reviews`, `wishlist_alerts` | customers who unsubscribed from the category, per month |

An order counts as paid when it has reached the paid state or any later state except cancelled and
refunded. A cancelled or fully refunded order is not a sale.

## Behaviors

**Admin only.** Only a signed-in administrator can ask for an insight. A customer or an unauthenticated
caller is refused.

**Audited.** Every successful read records which administrator asked for which insight.

**Read only.** Asking for an insight never changes any record in any domain.

**Withholding.** For every row, if fewer than 10 records produced it, the row carries `withheld: true`
and no count. For the two median insights the rule applies to the number of orders behind the median.

**Bounded ranges.** A request with a range longer than 366 days, an end before its start, or an
unknown insight name is refused with the standard validation error. A request with no range uses the
default.

**Stable meaning.** A given insight, range and set of records always gives the same answer. Insights
use no estimation and no sampling.

**Delivered date.** The orders domain records the delivered date the first time the order is reported
delivered. A later repeat of the same report never changes it. Orders delivered before this date
existed have none and are not counted in `delivery_days_by_country`.

**Email unsubscribes.** The email insight counts customers who are currently unsubscribed from a
category, by the month they unsubscribed. A customer who unsubscribes and later turns the category
back on is no longer counted, because the notification domain keeps no record of the earlier choice.
The insight covers the three categories that are on by default. Marketing email is on only when a
customer asks for it, and turning it off keeps no date, so marketing is not part of this insight.
Order money and account security emails cannot be turned off and are never counted.

**Statelessness.** The analytics domain has no stateful entity, so it has no state machine. Each answer
is computed when asked and forgotten.

## Use Cases

**Preparing for a season.** Before an occasion, an administrator looks at which collections sold in the
same months last year and in which countries, and decides what to feature and where to promote it.

**Choosing a last order date.** Before a gifting deadline, an administrator looks at how many days
orders recently took to ship and to arrive in each country, and decides what last order date to
publish, with room to spare. The shop makes no promise per order; the published date is its own
judgment from the evidence.

**Spotting a slow country or provider step.** If shipping days are fine but delivery days are long for
one country, the delay is in transit. If shipping days are long, it is at the provider. The two
insights together point at where to look.

**Noticing that a message is not welcome.** After changing a reminder or alert email, an administrator
compares unsubscribes for that category with the previous months. A rise means the change is not
serving customers, whatever it does for sales. This is the check that keeps the shop from becoming
pushy.

**Understanding refunds.** A rise in `preference` refunds suggests customers are surprised by what
arrives, which points at product pages or previews. A rise in `defect` points at a provider or a
product.

**Knowing where customers are.** Before a launch in a new country, an administrator sees how many
orders already ship there.

## Design Decisions

**Compute on demand, store nothing**
- Decision: Insights are queries over existing data. The domain keeps no table, rollup or cache.
- Why: A stored copy can drift from the real records and would need its own retention and deletion
  rules. Account deletion already removes what it should from the owning domains.
- Tradeoff: A wide range costs a query each time. The readers are a handful of administrators.

**Counts with a minimum group size, never rows**
- Decision: Nothing in an insight is about one order or one customer, and small groups are withheld.
- Why: The shop wants to understand groups, and a small enough group is a person.
- Tradeoff: Small countries and rare reasons often show as withheld.

**Business questions only**
- Decision: The backend answers questions about what the business did, and nothing about what
  individual visitors did on the storefront.
- Why: Visitor behavior is measured where it happens, and carrying it through the backend would add a
  dependency and a place for personal detail to leak.
- Tradeoff: There is no per-device or per-page view here.

**Observe, do not promise**
- Decision: The platform stores no promised or predicted delivery date. It reports elapsed days after
  the fact.
- Why: The fulfillment provider controls printing and shipping, so any number the shop stated would be
  a guess it cannot keep. Observed days are true by definition.
- Tradeoff: There is no per-order lateness measure. The shop reads country-level medians and decides
  for itself.

**Median, not average**
- Decision: Elapsed days are reported as medians.
- Why: A few lost or stuck orders would drag an average far from what a typical customer experienced.
- Tradeoff: Rare very slow orders do not show in the number. Refunds for `lost` show them instead.

**One route for every insight**
- Decision: A single read route takes the insight name as a path value.
- Why: Insights share the same rules (admin, audit, range, withholding). One route keeps them in one
  place and makes a new insight a small addition.
- Tradeoff: The response shape is generic across insights.

## Constraints and Non-Goals

**Constraints**
- No insight returns an id, name, email, address, phone number, amount or free text.
- A group of fewer than 10 records is never shown as a number.
- Asking for an insight never changes data in any domain.
- Only administrators can read insights, and every read is audited.
- An insight is computed from the owning domain's data, never from a copy.
- The delivered date, once set, never changes.

**Non-Goals**
- No machine learning, scoring or segmentation of individual customers.
- No data is sold or shared with any outside party, and no outside party receives any of it.
- No personalization. Insights never feed recommendations, pricing, emails or any per-customer
  decision.
- No collection of visitor behavior, cookies, identifiers or fingerprints by the backend.
- No raw export and no per-customer lookup of any kind.
- No revenue figures in this release. The insights count; money reporting belongs to payments and
  billing.
- No delivery promises, predicted dates or transit estimates. Printify handles shipping and the shop
  does not forecast it.
- No email delivery statistics (sent, bounced, opened or clicked). No tracking pixels or tracked
  links. Only the count of people who have unsubscribed from a category.

## Side Effects

**On an insight read.** One audit record is written naming the administrator and the insight. No other
domain is changed or notified.

**On a refused read.** Nothing is written beyond the normal authentication and rate limit handling.

**On an order reported delivered.** The orders domain records the delivered date once. This is part of
the orders domain's own delivery step, not an action of analytics.

## Glossary

**Insight**: A named, read-only summary counted by group and by month.

**Group**: The label a row is counted under, such as a collection, country or refund reason.

**Minimum group size**: The smallest number of records for which a row shows a number. It is 10.

**Withheld**: The mark on a row whose group is below the minimum group size.

**Paid order**: An order that reached the paid state or a later one, and is not cancelled or refunded.

**Ship days**: Whole days from an order being paid until the provider reported it fulfilled or shipped.

**Delivery days**: Whole days from an order being paid until it was first reported delivered.

**Delivered date**: The moment the order was first reported delivered.

**Unsubscribed**: A customer who has turned off one of the default-on email categories and has not
turned it back on.

## Changelog

### 2026-10-19

**Changed**
- Scope reduced to read-only business insights. The earlier draft in this branch described a gateway
  for storefront events, server-raised events and forwarding to an outside tool. All of that is
  removed. Visitor behavior measurement is the storefront's concern and is not part of this backend.
- Insights are six: sales by collection, orders by country, refunds by reason, ship days by country,
  delivery days by country and email unsubscribes by category. The email insight was removed in an
  earlier revision of this change by mistake and is restored. It measures whether emails are welcome
  and has nothing to do with tracking.
- A draft that stored promised delivery dates and transit-day settings was withdrawn before being
  built. The shop does not predict or promise shipping time; Printify handles shipping.

**Added**
- The delivered date on the order, set once by the orders domain, so delivery days can be measured.

**Impact**
- The backend has no outbound calls, no worker task, no analytics settings and no new environment
  variables. It gains one nullable column on the orders table.
- Orders delivered before this release have no delivered date and are not counted in delivery days.
