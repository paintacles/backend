# Analytics: Domain Specification

## Purpose

Analytics gives the shop's administrators a few honest counts about the business, so the shop can
serve families better: what sells in each season, where orders go, how often refunds happen and why,
how long delivery takes, and how many people opt out of emails. It exists because these answers sit
in the orders, payments, fulfillment and notification data the platform already owns, and without a
place to ask for them the only signal is a complaint. It describes groups of orders and customers,
never a person. It sits beside the other domains as a reader: it asks them for data and never changes
anything.

How visitors move around the storefront (pages, devices, funnels) is measured by the storefront
itself and is outside this backend. The backend neither receives that data nor depends on how it is
collected.

## Core Concepts

**Insight.** A named, read-only summary of one business question, counted by group and by month.
The set of insights is fixed. Adding one is a change to this specification first.

**Truth stays where it lives.** Every insight is computed from the domain that owns the fact, at the
moment it is asked. Nothing is copied into a second store, so an insight can never disagree with the
order, refund or email record it came from.

**Minimum group size.** A group with fewer than 10 underlying records is reported as withheld, not as
a number. This prevents a row from singling out one customer, for example the only order shipped to a
small country in a month.

**Counts only.** An insight returns counts and elapsed days. It never returns a customer, an order,
an address, an email, an amount or a free text field.

## Entities

**Insight result.** The answer to one insight for a date range: a list of rows, each with a group
label (a collection, a country, a refund reason, an email category), a month, and either a count or a
`withheld` mark.

**Date range.** A start and end that bound the orders, refunds or emails considered. The default is
the last 90 days. The longest allowed range is 366 days. Rows are grouped by calendar month in UTC.

There is no stored entity. The domain owns no table.

**Relationships**
- Sales and country insights read paid orders and the collections their items belong to.
- The refund insight reads refunds and their stated reason.
- The delivery insight reads the timestamps of the order's paid and fulfilled events.
- The email insight reads customers' email preference choices.

### The insights

| Insight | Question it answers | Group | Counts |
|---|---|---|---|
| `sales_by_collection` | What sells in each season | collection | paid orders containing an item from the collection, per month |
| `orders_by_country` | Where our customers are | shipping country | paid orders per month |
| `refunds_by_reason` | How often and why money goes back | `defect`, `lost`, `preference`, `cancel_pre_production` | refunds per month |
| `delivery_days_by_country` | How long delivery takes | shipping country | median days from paid to fulfilled, per month |
| `email_opt_outs` | Whether our emails are welcome | email category | customers who turned the category off, per month |

An order counts as paid when it has reached the paid state or any later state except cancelled and
refunded. A cancelled or fully refunded order is not a sale.

## Behaviors

**Admin only.** Only a signed-in administrator can ask for an insight. A customer or an unauthenticated
caller is refused.

**Audited.** Every successful read records which administrator asked for which insight.

**Read only.** Asking for an insight never changes any record in any domain.

**Withholding.** For every row, if fewer than 10 records produced it, the row carries `withheld: true`
and no count. For `delivery_days_by_country` the same rule applies to the number of orders behind the
median.

**Bounded ranges.** A request with a range longer than 366 days, an end before its start, or an
unknown insight name is refused with the standard validation error. A request with no range uses the
default.

**Stable meaning.** A given insight, range and set of records always gives the same answer. Insights
use no estimation and no sampling.

**Statelessness.** The domain has no stateful entity, so it has no state machine. Each answer is
computed when asked and forgotten.

## Use Cases

**Preparing for a season.** Before an occasion, an administrator looks at which collections sold in the
same months last year and in which countries, and decides what to feature and where to promote it.

**Checking the shipping promise.** An administrator compares the median days from paid to fulfilled for
each country. If one country is far slower, the shop adjusts the cutoff date it publishes for that
country.

**Noticing harm.** After changing a reminder email, an administrator compares opt outs for that
category with the previous months. A rise means the change is not serving customers, whatever it does
for sales.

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
- Why: Visitor behavior is already measured where it happens, and carrying it through the backend
  would add a dependency and a place for personal detail to leak.
- Tradeoff: There is no per-device or per-page view here. Device and page questions are answered by
  the storefront's own measurement.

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

**Non-Goals**
- No machine learning, scoring or segmentation of individual customers.
- No data is sold or shared with any outside party, and no outside party receives any of it.
- No personalization. Insights never feed recommendations, pricing, emails or any per-customer
  decision.
- No collection of visitor behavior, cookies, identifiers or fingerprints by the backend.
- No raw export and no per-customer lookup of any kind.
- No revenue figures in this release. The insights count; money reporting belongs to payments and
  billing.
- No promised delivery date comparison. The platform does not store a promised date, so on-time
  delivery cannot be reported. The median days insight stands in for it.

## Side Effects

**On an insight read.** One audit record is written naming the administrator and the insight. No other
domain is changed or notified.

**On a refused read.** Nothing is written beyond the normal authentication and rate limit handling.

## Glossary

**Insight**: A named, read-only summary counted by group and by month.

**Group**: The label a row is counted under, such as a collection, country, refund reason or email
category.

**Minimum group size**: The smallest number of records for which a row shows a number. It is 10.

**Withheld**: The mark on a row whose group is below the minimum group size.

**Paid order**: An order that reached the paid state or a later one, and is not cancelled or refunded.

## Changelog

### 2026-10-19

**Changed**
- Scope reduced to read-only business insights. The earlier draft in this branch described a gateway
  for storefront events, server-raised events and forwarding to an outside tool. All of that is
  removed. Visitor behavior measurement is the storefront's concern and is not part of this backend.
- Insights reduced to five: sales by collection, orders by country, refunds by reason, delivery days
  by country, email opt outs.

**Impact**
- The backend has no analytics environment variables, no outbound calls, no worker task and no
  migration for this domain.
- Anything that assumed the backend receives or forwards storefront events is no longer true.
