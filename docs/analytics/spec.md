# Analytics: Domain Specification

## Purpose

Analytics gives the shop's administrators a few honest counts about the business, so the shop can
serve families better: what sells in each season, where orders go, how often refunds happen and why,
and how long orders actually take to ship and arrive. It exists because these answers sit in the
orders, payments and fulfillment data the platform already owns, and without a place to ask for them
the only signal is a complaint. It describes groups of orders, never a person. It plugs into the
platform as a reader: it asks the other domains for data and changes nothing in them.

How visitors move around the storefront (pages, devices, funnels) is measured by the storefront
itself and is outside this backend in this release. The backend neither receives that data nor
depends on how it is collected. Coarse, anonymous context such as device class and visitor country is
allowed by the Principles and is planned as a later, separate addition to this specification.

## Principles

Paintacles sells seasonal products that connect families: designs for the people and moments they
love and the memories they cherish. Analytics exists to serve those customers better, and these rules
hold for every insight, now and later.

- **Understand, never exploit.** Data is used to improve the customer experience, the product and the
  platform. It is never used to make the shop habit-forming, to nudge people into buying, or to learn
  one person's behavior.
- **No machine learning and no profiling.** Nothing is trained on customers, and no customer is scored,
  segmented or followed.
- **Never sold or shared.** No data goes to advertisers, data brokers or any outside party.
- **Anonymous by construction.** Only aggregates leave the data. A group too small to be anonymous is
  withheld (see Minimum group size).
- **Coarse context is acceptable.** Facts such as country (for example US or UK) or device class
  (mobile, tablet, desktop) help the shop tune the experience and know where its customers are. They
  describe groups, are not personal, and are allowed when reported only as anonymous aggregates.
  Anything that could identify a person or a device is not.

## Core Concepts

**Insight.** A named, read-only summary of one business question, counted by group and by month.
The set of insights is fixed. Adding one is a change to this specification first.

**Truth stays where it lives.** Every insight is computed from the domain that owns the fact, at the
moment it is asked. Nothing is copied into a second store, so an insight can never disagree with the
order or refund record it came from.

**Minimum group size.** A group with fewer than 10 underlying records is reported as withheld, not as
a number. This prevents a row from singling out one customer, for example the only order shipped to a
small country in a month.

**Anonymous aggregates.** An insight describes a group, never a person, and is safe to read without
learning who anyone is.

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

In this release the analytics domain owns no table and adds nothing to any other domain's tables.
Release 2 (see "Visit context") adds one table of anonymous daily counters, and still changes no
other domain.

**Relationships**
- Sales and country insights read paid orders and the collections their items belong to.
- The refund insight reads refunds and their stated reason.
- The shipping and delivery insights read the order's history: when it was paid, when the provider
  reported it fulfilled or shipped, and when it was first reported delivered.

### The insights

| Insight | Question it answers | Group | Counts |
|---|---|---|---|
| `sales_by_collection` | What sells in each season | collection | paid orders containing an item from the collection, per month |
| `orders_by_country` | Where our customers are | shipping country | paid orders per month |
| `refunds_by_reason` | How often and why money goes back | `defect`, `lost`, `preference`, `cancel_pre_production` | refunds per month |
| `ship_days_by_country` | How long before an order leaves the provider | shipping country | median days from paid until the provider reported the order fulfilled or shipped, per month |
| `delivery_days_by_country` | How long delivery takes | shipping country | median days from paid until first reported delivered, per month |

An order counts as paid when it has reached the paid state or any later state except cancelled and
refunded. A cancelled or fully refunded order is not a sale. A partially refunded order is still a
sale, and it also appears in the refund insight, so the two insights can both include the same order.
A refund counts when an administrator approved it, under the month of that decision.

## Visit context (release 2, planned)

Release 1 describes the business from orders. Release 2 adds the one thing orders cannot say: what
kind of device and which country people browse from, so the storefront can be tuned for the devices
that are actually used and the shop knows where its visitors are, buyers or not.

**Visit count.** A single anonymous tally: how many visits were reported on one day from one device
class, one system family and one country. It is a number under a label, never a record of a visit.

**What may be recorded.** Only these four values, and only as a daily tally:
- the day (UTC);
- the device class: `mobile`, `tablet`, `desktop` or `other`;
- the system family: `android`, `ios`, `windows`, `macos`, `linux` or `other`;
- the country as a two-letter code, or `unknown`.

**Where the values come from.** The server derives device class and system family from the request's
own browser description and maps them to the closed lists above, then throws the description away.
The country comes from the header the shop's edge network writes. Nothing the visitor sends in a body
decides these values, so a script cannot invent a new label.

**What is never recorded.** No IP address, no raw browser description, no cookie, no identifier, no
fingerprint, no account link, no page or path, no referrer, no time of day, no session. Because
nothing links one visit to another, the tally counts visits reported, not unique people.

**Two more insights.**

| Insight | Question it answers | Group | Counts |
|---|---|---|---|
| `visits_by_device` | Which devices do people browse on | `<device class>/<system family>` | visits reported per month |
| `visits_by_country` | Where do visitors come from | country | visits reported per month |

Both follow every rule above: counts only, a group under 10 visits is withheld, admin only, audited,
and a range of at most 366 days.

**Bots.** Visits from recognized crawlers are not counted. Recognition is best effort, so counts are
approximate and are described that way.

**Retention.** Daily tallies older than 26 months are deleted by a scheduled sweep, so the shop keeps
two comparable seasons and no more.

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

**First occurrence.** Shipping and delivery are measured to the first time the order's history records
them, looking at the whole history and not only the requested range. A repeated report from the
provider never moves the measurement. An order is included in a range when that first report falls in
the range, and it is counted under the month of that report.

**How days are counted.** An order's elapsed time is the number of complete 24-hour blocks between two
events in its history. The figure for a group is the median of those numbers; with an even number of
orders it is the mean of the two middle values, rounded half up to a whole day.

**Orders without a measurement.** An order that was never reported fulfilled, shipped or delivered is
simply absent from the matching day insight. It is not counted as zero days.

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

**Plug in, do not change the platform**
- Decision: Analytics only reads. It adds no column, table, setting or behavior to any other domain.
- Why: The other domains are finished and verified. A reader can be added or removed without risk to
  checkout, payments or fulfillment.
- Tradeoff: Analytics can only measure what those domains already record. For example, an order line
  whose product variant was later deleted no longer links to a collection, so `sales_by_collection`
  can undercount.

**Counts with a minimum group size, never rows**
- Decision: Nothing in an insight is about one order or one customer, and small groups are withheld.
- Why: The shop wants to understand groups, and a small enough group is a person.
- Tradeoff: Small countries and rare reasons often show as withheld. The rule protects each row, not a
  series of requests: an administrator who shifts the range by a day can sometimes work out the size of
  a small group. Reads are admin only and audited, which is the accepted control for this.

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

**Tally, not a log (release 2)**
- Decision: A visit is added to a daily counter and nothing about the visit is kept.
- Why: A log of visits, even a thin one, can be joined back to a person by time and place. A counter
  cannot, and it answers the only questions the shop has: which devices, which countries.
- Tradeoff: No unique visitors, no returning-visitor rate and no sessions. Counts are visits reported
  and approximate.

**Server decides the labels (release 2)**
- Decision: Device class, system family and country are derived on the server from the request and
  mapped to closed lists.
- Why: Anything the client could send as a label is a way to write garbage or personal text into the
  tally.
- Tradeoff: A browser the server cannot classify counts as `other`.

## Constraints and Non-Goals

**Constraints**
- No insight returns an id, name, email, address, phone number, amount or free text.
- A group of fewer than 10 records is never shown as a number.
- Asking for an insight never changes data in any domain.
- Only administrators can read insights, and every read is audited.
- An insight is computed from the owning domain's data, never from a copy. The visit tally is the one
  exception: it is the owning data, because no other domain records visits.
- A visit is never stored as a row of its own, and no value that could single out a visitor or device
  is ever written.

**Non-Goals**
- No machine learning, scoring, profiling or segmentation of individual customers.
- No use of insights to make the shop addictive or to push purchases.
- No data is sold or shared with any outside party, and no outside party receives any of it.
- No personalization. Insights never feed recommendations, pricing, emails or any per-customer
  decision.
- No collection of visitor behavior, cookies, identifiers or fingerprints by the backend. The only
  visitor data is the anonymous daily tally in "Visit context" (device class, system family,
  country), which never uses cookies, identifiers or fingerprints.
- No page, path, referrer, time-of-day or session data, and no per-visitor funnel or journey.
- No raw export and no per-customer lookup of any kind.
- No revenue figures in this release. The insights count; money reporting belongs to payments and
  billing.
- No delivery promises, predicted dates or transit estimates. Printify handles shipping and the shop
  does not forecast it.
- No email or notification statistics. The notification domain already manages what customers receive.
- No change to any other domain.

## Side Effects

**On an insight read.** One audit record is written naming the administrator and the insight. No other
domain is changed or notified.

**On a reported visit (release 2).** One daily tally is incremented. Nothing else is written, no
audit record, and no other domain is changed.

**On a refused read.** Nothing is written beyond the normal authentication and rate limit handling.

## Glossary

**Insight**: A named, read-only summary counted by group and by month.

**Group**: The label a row is counted under, such as a collection, country or refund reason.

**Minimum group size**: The smallest number of records for which a row shows a number. It is 10.

**Withheld**: The mark on a row whose group is below the minimum group size.

**Paid order**: An order that reached the paid state or a later one, and is not cancelled or refunded.

**Ship days**: Complete 24-hour blocks from an order being paid until the provider first reported it
fulfilled or shipped, counted under the month of that report.

**Delivery days**: Complete 24-hour blocks from an order being paid until it was first reported
delivered, counted under the month of that report.

## Changelog

### 2026-10-19

**Added**
- First version of the Analytics specification: purpose, the five insights, withholding of small
  groups, admin-only audited reads, and the rule that analytics reads the platform and changes nothing
  in it.

**Clarified**
- Day insights look at the whole history for the first report and are grouped by the month of that
  report; how elapsed days and even-count medians are rounded.
- Partially refunded orders count as sales; refunds count by decision month.
- Known undercount in `sales_by_collection` when a variant was deleted, and the range-shifting limit of
  the minimum group size.

**Principles**
- Added the Principles section: serve families rather than exploit them, no machine learning or
  profiling, nothing sold or shared, anonymous aggregates only, and coarse context (country, device
  class) allowed as anonymous aggregates.

**Visit context**
- Specified release 2: anonymous daily tallies by device class, system family and country, two new
  insights, and a 26 month retention sweep. Not built yet.

**Impact**
- The backend gains one read-only domain. It has no outbound calls, no worker task, no settings, no
  migration and no change to any other domain.
- Visitor behavior measurement is outside this backend.
