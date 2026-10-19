# Analytics: Domain Specification

## Purpose

Analytics gives the shop's administrators a few honest counts about the business, so the shop can
serve families better: what sells in each season, where orders go, how often refunds happen and why,
how long delivery takes, and whether orders arrive when the shop said they would. It exists because
these answers sit in the orders, payments and fulfillment data the platform already owns, and without
a place to ask for them the only signal is a complaint. It describes groups of orders, never a person.
It sits beside the other domains as a reader: it asks them for data and never changes anything.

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

**The promise.** When an order is paid, the shop works out the date it expects to ship the order and
the date it expects it to arrive, and records both on the order. They are fixed at that moment and
never move. They are what "on time" is measured against.

## Entities

**Insight result.** The answer to one insight for a date range: a list of rows, each with a group
label (a collection, a country, a refund reason), a month, and either a count or a `withheld` mark.

**Date range.** A start and end that bound the orders or refunds considered. The default is the last
90 days. The longest allowed range is 366 days. Rows are grouped by calendar month in UTC.

**Order dates.** Besides its existing history, an order carries three dates that the delivery insights
use: the promised ship date, the promised delivery date, and the delivered date. The orders domain
owns and sets them. Analytics only reads them.

The analytics domain owns no table.

**Relationships**
- Sales and country insights read paid orders and the collections their items belong to.
- The refund insight reads refunds and their stated reason.
- The delivery insights read when an order was paid, when it was delivered, and the delivery date
  promised when it was paid.

### The insights

| Insight | Question it answers | Group | Counts |
|---|---|---|---|
| `sales_by_collection` | What sells in each season | collection | paid orders containing an item from the collection, per month |
| `orders_by_country` | Where our customers are | shipping country | paid orders per month |
| `refunds_by_reason` | How often and why money goes back | `defect`, `lost`, `preference`, `cancel_pre_production` | refunds per month |
| `delivery_days_by_country` | How long delivery takes | shipping country | median days from paid to delivered, per month |
| `on_time_by_country` | Whether we keep our promise | shipping country | delivered orders that arrived on or before the promised date, and those that did not, per month |

An order counts as paid when it has reached the paid state or any later state except cancelled and
refunded. A cancelled or fully refunded order is not a sale.

## Behaviors

**Admin only.** Only a signed-in administrator can ask for an insight. A customer or an unauthenticated
caller is refused.

**Audited.** Every successful read records which administrator asked for which insight.

**Read only.** Asking for an insight never changes any record in any domain.

**Withholding.** For every row, if fewer than 10 records produced it, the row carries `withheld: true`
and no count. For `delivery_days_by_country` the same rule applies to the number of orders behind the
median. For `on_time_by_country` it applies to the number of delivered orders in the group.

**Bounded ranges.** A request with a range longer than 366 days, an end before its start, or an
unknown insight name is refused with the standard validation error. A request with no range uses the
default.

**Stable meaning.** A given insight, range and set of records always gives the same answer. Insights
use no estimation and no sampling.

**Promised dates.** When payment is confirmed, the orders domain sets the promised ship date to the end
of the production hold plus the production days the customer was quoted, and the promised delivery date
to that ship date plus the configured transit days for the destination country. The dates are set once.
A replayed payment confirmation, a later change to configuration and a later edit to the catalog never
change them. When the quote carried no production days, no promise is made: both dates stay empty, and
the order is left out of `on_time_by_country`. Orders paid before promised dates existed are likewise
left out.

**Delivered date.** The orders domain records the delivered date the first time the order is reported
delivered. A later repeat of the same report never changes it.

**Statelessness.** The analytics domain has no stateful entity, so it has no state machine. Each answer
is computed when asked and forgotten.

## Use Cases

**Preparing for a season.** Before an occasion, an administrator looks at which collections sold in the
same months last year and in which countries, and decides what to feature and where to promote it.

**Keeping the shipping promise.** An administrator looks at the share of orders that arrived by the
promised date for each country, and at the median days to deliver. If one country is often late, the
shop widens the transit days it assumes for that country, so the next promise is honest.

**Protecting the seasonal deadline.** Before a gifting deadline, an administrator checks how long
delivery has taken recently for each country and publishes a last order date that leaves room.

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

**The promise is fixed when the order is paid**
- Decision: Promised dates are set once at payment confirmation and never recomputed.
- Why: A promise that moves with the data is not a promise. Measuring against a moving date would make
  lateness invisible. Fixing it also follows the rule that order truth is frozen at the moment it is
  made.
- Tradeoff: If the transit assumption was wrong, orders already paid keep the old promise. The
  correction only helps later orders.

**No promise when production time is unknown**
- Decision: If the quote carried no production days, the order has no promised dates.
- Why: The platform defaults to doing nothing over guessing. An invented date would be measured as
  on time or late for no reason.
- Tradeoff: Some orders are not counted in `on_time_by_country`.

**Transit time is a stated assumption, not a measurement**
- Decision: Transit days come from configuration, one default with optional per-country values.
- Why: The platform does not receive a carrier delivery estimate. A visible number the shop controls is
  more honest than a hidden one.
- Tradeoff: The shop must keep the numbers current. `on_time_by_country` is how it learns they are off.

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
- A promised date, once set, never changes. The delivered date, once set, never changes.

**Non-Goals**
- No machine learning, scoring or segmentation of individual customers.
- No data is sold or shared with any outside party, and no outside party receives any of it.
- No personalization. Insights never feed recommendations, pricing, emails or any per-customer
  decision.
- No collection of visitor behavior, cookies, identifiers or fingerprints by the backend.
- No raw export and no per-customer lookup of any kind.
- No revenue figures in this release. The insights count; money reporting belongs to payments and
  billing.
- No carrier tracking integration for delivery estimates. Transit days are configured.
- No email or notification statistics.

## Side Effects

**On an insight read.** One audit record is written naming the administrator and the insight. No other
domain is changed or notified.

**On a refused read.** Nothing is written beyond the normal authentication and rate limit handling.

**On payment confirmed.** The orders domain records the promised dates on the order and notes them,
with the production days and transit days used, in the order's history. This is part of the orders
domain's own payment step, not an action of analytics.

**On an order reported delivered.** The orders domain records the delivered date once.

## Glossary

**Insight**: A named, read-only summary counted by group and by month.

**Group**: The label a row is counted under, such as a collection, country or refund reason.

**Minimum group size**: The smallest number of records for which a row shows a number. It is 10.

**Withheld**: The mark on a row whose group is below the minimum group size.

**Paid order**: An order that reached the paid state or a later one, and is not cancelled or refunded.

**Promised ship date**: The date the shop expected to ship an order, fixed when the order was paid.

**Promised delivery date**: The date the shop expected the order to arrive, fixed when the order was
paid.

**Delivered date**: The moment the order was first reported delivered.

**Transit days**: The configured number of days from shipping to arrival for a destination country.

**On time**: Delivered on or before the promised delivery date.

## Changelog

### 2026-10-19

**Changed**
- Scope reduced to read-only business insights. The earlier draft in this branch described a gateway
  for storefront events, server-raised events and forwarding to an outside tool. All of that is
  removed. Visitor behavior measurement is the storefront's concern and is not part of this backend.
- Insights are five: sales by collection, orders by country, refunds by reason, delivery days by
  country, and on time by country. No email statistics are included.

**Added**
- The promise: promised ship and delivery dates and the delivered date on the order, set by the orders
  domain, so that on-time delivery can be measured. Replaces the earlier statement that on-time
  delivery could not be reported.

**Impact**
- The backend has no outbound calls, no worker task and no analytics service settings. It does gain
  two settings for transit days and one migration on the orders table.
- Anything that assumed the backend receives or forwards storefront events is no longer true.
- Orders paid before this release have no promise and are not counted in `on_time_by_country`.
