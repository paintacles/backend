# Analytics: Domain Specification

## Purpose

Analytics lets the shop learn how people use the storefront and how well the shop keeps its promises,
so the shop can serve families better. It exists because a seasonal shop has a few short windows each
year to get things right, and without some honest measurement the only way to find a confusing
checkout or a late delivery is a customer complaint. It is built to answer questions about groups
(which device, which country, which season), never about a person. The domain sits at the edge of the
system: the storefront feeds it, the other domains tell it when something happened, and it forwards
what it accepts to a separately hosted Umami instance and reads business facts back out of the
domains that already own them.

## Core Concepts

**Anonymous by construction.** No event identifies a person, an order or a payment. The rule is
enforced by what the domain accepts, not by a promise to ignore fields: a field that is not in the
event catalog cannot be sent, stored or forwarded. Anonymity is not a setting that can be turned off.

**The gateway.** The storefront never talks to Umami. It sends events to one public route on this
API, the gateway, which checks each event against the catalog, reduces it to its safe form and
forwards it. This is what makes the anonymity rule true even when a frontend change goes wrong.

**The event catalog.** A closed list of event names, each with the exact data keys it may carry and
the closed set of values each key may take. The catalog is the contract between the storefront, the
backend and the people who read the dashboards. Adding to it is a change to this specification first.

**Two kinds of truth.** Behavior (what people looked at and where they gave up) lives in Umami.
Business facts (what was sold, refunded, delivered, and when) live in the domains that own them and
are never copied. Analytics never reports a money figure from Umami, and never asks Umami about
business facts. Each question has exactly one place it can be answered.

**Care metrics.** Alongside conversion, the domain reports the signals that show a change hurt people:
unsubscribe rate, refund rate by reason, late deliveries. A change that raises conversion while
raising these is a bad change. Care metrics are part of the product, not an extra.

## Entities

**Analytics event.** One thing that happened, described by a name from the catalog and its permitted
data. It is a request in flight, not a record: the domain keeps no table of events. It is either
sent by the storefront through the gateway (a browser event) or raised by another domain after a
business fact is committed (a server event).

**Umami site.** The configured destination: the address of the Umami instance, the id of the one
website inside it, and the hostname reported for it. It belongs to the deployment, not the database.
Umami is operated elsewhere and its storage is not this domain's concern.

**Business insight.** A read-only summary computed on demand from other domains' own data, for
example deliveries on time per month. It is never stored. It describes groups and carries a minimum
group size below which it is withheld.

**Relationships**
- Browser events reach Umami only through the gateway.
- Server events are written with the business change that caused them and reach Umami afterwards.
- A business insight reads from orders, payments, fulfillment, notify and reviews through those
  domains' own query functions, and writes nothing.
- The existing anonymous search term counts (catalog) and product view counts (recommendations) are
  separate features with their own purpose. Analytics reads the first and never feeds the second.

### The event catalog

Every value below is from a closed set, or a slug (lowercase letters, digits and hyphens, at most 80
characters). Free text is never allowed.

| Event | Origin | Data keys and values |
|---|---|---|
| `pageview` | browser | the page path, reduced to a template (see Behaviors) |
| `search_performed` | browser | `results`: `none`, `few`, `many`. The search words are never sent |
| `add_to_cart` | browser | `product`: slug. `collection`: slug or `none` |
| `wishlist_add` | browser | `product`: slug |
| `checkout_started` | browser | none |
| `checkout_step` | browser | `step`: `shipping`, `payment`, `review` |
| `checkout_field_error` | browser | `field`: `email`, `name`, `address_line`, `city`, `region`, `postal_code`, `country`, `phone` |
| `payment_declined` | browser | `reason`: `insufficient_funds`, `card_declined`, `authentication_failed`, `expired_card`, `other` |
| `review_started` | browser | none |
| `order_paid` | server | `items`: `1`, `2_3`, `4_plus`. `collection`: slug or `mixed` |
| `order_delivered` | server | `on_time`: `yes`, `no` |
| `refund_issued` | server | `reason`: `defect`, `lost`, `preference`, `cancel_pre_production` |
| `review_submitted` | server | `rating`: `1` to `5` |
| `email_unsubscribed` | server | `category`: a notification category name |

No event carries an amount, a currency, a name, an email, an address, a phone number, an order
number, a customer id or a card detail.

## Behaviors

**Acceptance.** The gateway accepts a browser event only if its name is a browser event in the
catalog, every key is permitted for that name, and every value is in the permitted set. Anything else
is rejected with a validation error naming the problem. The gateway never stores a rejected event.

**Path reduction.** A page path is reduced before it goes anywhere. The query string and fragment are
removed. The path is matched against the list of storefront page templates: a product or collection
page keeps its slug, every other page is reported as its template (an order page as `/orders/:id`,
an account page as `/account/*`). A path that matches no template is reported as `/other`. A path
containing an `@` is reported as `/other`. Order numbers, tokens and identifiers therefore cannot
reach Umami through a URL.

**Referrer reduction.** Only the hostname of an external referrer is forwarded. A referrer on the
shop's own host is dropped.

**Privacy signals.** An event that arrives with `Sec-GPC: 1` or `DNT: 1` is discarded. The gateway
answers as if it had accepted it, so the storefront behaves the same for everyone.

**Geography and device.** Country and device class are not sent by the storefront. The gateway
passes the caller's address and browser identification to Umami in the forwarded request so Umami can
derive them, and this domain stores neither. The address used is the one the trusted proxy header
names (see the rate limit rules), never one the caller supplied. The aim is country level geography
and a device class (mobile, tablet, desktop) with operating system and browser family. Nothing finer
is wanted, and a deployment that stores finer geography is out of line with this specification.

**Forwarding.** Browser events are forwarded after the response is sent. The gateway waits no more
than a few seconds for Umami, never retries, and drops the event if Umami is unreachable. A dropped
analytics event is acceptable and is never visible to the shopper.

**Server events.** A server event is queued in the same transaction as the business change that
caused it, so it exists exactly when the change committed. It is forwarded by a background task with
the usual bounded retries. A server event is a bare fact with its permitted data and nothing else.

**Fail open.** Analytics never blocks, delays or fails a purchase, a delivery update, a refund or a
review. If analytics is disabled, misconfigured or down, the rest of the platform behaves exactly as
it does with analytics working.

**Kill switch.** When analytics is disabled by configuration, the gateway accepts and discards every
event, and no server event is queued. Disabling it changes nothing else.

**Abuse limits.** The gateway is public, so it has its own rate limit per caller address and a small
body size limit. Exceeding either returns the standard error. These limits keep a bad actor from
filling Umami with noise.

**Business insights.** Insights are available only to administrators, are read-only, and are
recorded in the admin audit trail when read. An insight group with fewer than the minimum group size
(default 10) is reported as withheld, not as a small number, so no row can single out a customer.

**Statelessness.** The domain keeps no tables in its first release. A business insight is computed
when asked.

## State Machines

Analytics has no stateful entity. An event is accepted or rejected in a single step and is not
tracked afterwards, and a business insight is recomputed each time. The absence of a state machine is
intentional.

## Use Cases

**Finding where mobile shoppers give up.** Someone reviewing the checkout sees that most people who
start checkout on a phone leave at the payment step, while desktop shoppers do not. Because device
class is derived for every event, this shows up without anyone being followed individually. The fix
is to the phone payment screen, and the same view later shows whether it worked.

**Learning what is missing from the catalog.** Searches that return nothing are counted and shown
with how often they happen, so the shop can see that people look for a family-portrait mug it does
not yet offer. The existing anonymous search term counts supply the words, and `search_performed`
supplies how often results were few or none, by device and country.

**Keeping the seasonal promise.** Before each occasion the shop looks at the share of orders delivered
on time, by country and by provider, and at how many orders arrive close to the last safe order date.
That tells the shop when to move its published cutoff, long before customers write in.

**Noticing that a nudge is hurting.** After a reminder email change, the shop compares unsubscribe
and "preference" refund rates with the previous period. A small rise in recovered carts that comes
with a large rise in unsubscribes is read as a failure of the change.

**Understanding where customers are.** A launch for the United Kingdom is planned, and the shop looks
at how many visits and orders already come from there, and at how delivery times to the United Kingdom
compare with the United States, using country only.

## Design Decisions

**The storefront sends to the gateway, not to Umami**
- Decision: Browsers never contact Umami. They call one route on this API.
- Why: Umami accepts whatever data it is given, so a careless frontend change could send an email
  address or an order number. The gateway makes the event catalog binding, keeps Umami off the public
  internet, and keeps analytics on the shop's own domain so blockers do not silently remove it.
- Tradeoff: Every browser event costs one request to this API and the gateway must be kept in step
  with the storefront's pages and events.

**Browser events are forwarded without being stored; server events go through the outbox**
- Decision: Browser events are sent after the response and dropped on failure. Server events are
  written to the outbox with the business change.
- Why: Browser events are high volume and a lost one costs almost nothing, so writing each to the
  database would add load for no benefit. Server events are few and tied to money and fulfillment,
  so they must exist exactly when the change committed, and a rolled-back order must not report a sale.
- Tradeoff: Two delivery paths to maintain, and browser event counts are approximate.

**No copy of business data in Umami**
- Decision: Umami receives the fact that something happened, never amounts, ids or addresses.
- Why: Principle 3 requires one truth. Revenue in Umami would eventually disagree with revenue in
  orders, and Umami is not under the shop's money controls.
- Tradeoff: Revenue by device or by country cannot be read from Umami. Insights that need money read
  it from orders by shipping country, and device is not available for them.

**Search words stay in the catalog, not in Umami**
- Decision: `search_performed` carries only a coarse result bucket.
- Why: People type names, emails and addresses into search boxes. The catalog already keeps cleaned,
  anonymous, thresholded daily term counts, and duplicating the words elsewhere would multiply the
  places a stray personal detail could sit.
- Tradeoff: A search cannot be traced from Umami to its words. The two views are joined by a person
  reading both, never by data.

**Pseudonymous visit grouping is accepted**
- Decision: Umami groups a visit by a hash of address, browser identification and a rotating salt. The
  shop accepts this, and does not add its own visitor identifier.
- Why: It enables funnels without cookies and without any stored identifier, and the grouping resets
  on Umami's salt schedule.
- Tradeoff: A hash of this kind is pseudonymous, not perfectly anonymous. The salt rotation period
  should be kept short in the Umami deployment.

**Insights are computed, never stored**
- Decision: Business insights are queries over existing data with a minimum group size.
- Why: A stored rollup is a second copy that can drift, and it would need its own retention and
  deletion rules. Account deletion already removes what it should from the source domains.
- Tradeoff: Heavy insights cost a query each time. Their volume is a handful of administrators.

## Constraints and Non-Goals

**Constraints**
- An event that is not in the catalog is never accepted, forwarded or stored.
- No event, forwarded or stored, contains a customer id, order id or number, email, name, address,
  phone number, amount, currency, card detail, token, search words or free text.
- This domain never stores a caller's address, browser identification or location.
- Analytics never changes the outcome of a purchase, delivery, refund, review or email.
- A money figure shown anywhere in analytics comes from orders or payments, never from Umami.
- An insight group smaller than the minimum group size is never shown as a number.
- Disabling analytics by configuration stops all forwarding and queuing.

**Non-Goals**
- No machine learning, scoring, segmentation of individual customers or lookalike audiences.
- No data is sold, shared with advertisers or sent to any third party. The only destination is the
  shop's own Umami instance.
- No personalization. Analytics does not feed recommendations, pricing, emails or any per-customer
  decision.
- No tracking of an individual across visits, devices or sites. No cookies, local storage identifiers
  or fingerprinting are set by this domain.
- No email open or click tracking pixels.
- No session replay, heat maps or keystroke capture.
- No data export of raw events, and no per-person lookup of any kind.
- This domain does not run, size or back up Umami. It needs only its address and website id.
- This domain does not read statistics back out of Umami. Dashboards live in Umami.

## Side Effects

**On a browser event accepted.** One forwarded request to Umami, after the response. Nothing is
written to this API's database.

**On a browser event rejected.** The caller receives a validation error. Nothing is forwarded.

**On an order paid.** An analytics task is queued with the order's confirmation email, in the same
transaction. If payment confirmation rolls back, no event exists.

**On an order delivered.** An analytics task is queued with the delivery update. It states whether the
delivery met the promised date.

**On a refund decided in the customer's favor.** An analytics task is queued with the refund reason.

**On a review submitted.** An analytics task is queued with the rating only.

**On a notification category unsubscribed.** An analytics task is queued with the category only.

**On analytics disabled.** The gateway discards events, and the producers above queue nothing. No other
domain notices.

**On Umami unavailable.** Browser events are dropped. Server event tasks are retried within their
bounds and then recorded as a dead letter for the operators to see. Shoppers and the rest of the
platform are not affected.

## Glossary

**Gateway**: The public route that receives browser analytics events, checks them and forwards them.

**Event catalog**: The closed list of event names with their permitted data keys and values.

**Browser event**: An event sent by the storefront through the gateway.

**Server event**: An event raised by this API after a business change has committed.

**Umami site**: The configured Umami address, website id and hostname that receive forwarded events.

**Path template**: The reduced form of a page path that is reported instead of the real path.

**Business insight**: A read-only group summary computed on demand from other domains' data.

**Minimum group size**: The smallest number of underlying records for which an insight group is shown.

**Care metric**: A measure of harm or friction, such as unsubscribe rate, that guards against
improving a number at customers' expense.

**Fail open**: The rule that analytics trouble never stops the platform from doing its real work.

## Changelog

### 2026-10-19

**Added**
- First version of the Analytics specification: purpose, event catalog, gateway behavior, server
  events, business insights, design decisions, constraints and non-goals.

**Impact**
- The storefront has one place to send analytics (the gateway) and a closed list of what it may send.
- Umami is operated outside this repository. This repository needs only its address and website id.
