---
name: shopify-schema-reference
description: Reference and navigation guide for Shopify Admin REST API resource docs, used as a schema/convention model when designing or extending Paintacles' own FastAPI backend (products, variants, inventory, orders, fulfillment, Printify/Printful sync, etc). Use this whenever Victor asks how Shopify structures a resource, wants a Paintacles endpoint/model modeled after Shopify's shape, needs a field/payload/error-format lookup, or wants to pull additional Shopify resource docs not yet downloaded. Also trigger for any "how does Shopify do X" or "what would Shopify call this" question during Paintacles API design.
---

# Shopify Schema Reference

Shopify's Admin REST API is being used as a **design reference**, not a live integration —
Paintacles doesn't call Shopify's API. The value here is in the shape: resource modeling,
field naming, request/response envelopes, error conventions, and — especially — the
inventory/location model, which maps directly onto multi-fulfiller sync (Printify, Printful).

This skill is a map, not a ranking. Every Shopify Admin REST resource is potentially useful
as a reference at some point in Paintacles' life — a resource not downloaded yet is simply
"not yet needed," not "not needed." Treat the resource list below as a menu, not a verdict.

## What's already local

`references/` contains resource docs already pulled as clean Markdown (frontmatter + endpoints
+ field schema + JSON examples) via `scripts/pull_shopify_docs.py`. Check what's there before
fetching anything — no point re-pulling:

```bash
ls references/
```

If a file exists for the resource you need, read it directly — don't re-fetch and don't rely
on training-data memory of Shopify's schema, since fields/endpoints shift release to release.
Always prefer the local `.md` over recalling the shape from memory.

## Pulling a resource not yet local

Any Shopify Admin REST resource can be pulled on demand — this isn't limited to a fixed set:

```bash
python scripts/pull_shopify_docs.py --list          # see every known slug, by rough grouping
python scripts/pull_shopify_docs.py <slug> [<slug2> ...]   # pull specific resource(s)
python scripts/pull_shopify_docs.py --supporting     # pull the commerce + supporting set
python scripts/pull_shopify_docs.py --all            # pull everything Shopify exposes
```

If `--list` doesn't show a slug you expect, the resource may have been renamed or merged in a
newer API version — search `shopify.dev/docs/api/admin-rest/latest/resources/` for the current
slug and pull it directly:

```
https://shopify.dev/docs/api/admin-rest/{version}/resources/{slug}.md
```

`{version}` can be `latest` or a pinned release like `2026-07`. The `.md` suffix returns clean
markdown instead of the rendered HTML page — always use it over fetching the HTML page directly.

## Resource map

Grouped by the kind of concern each resource speaks to, so you can find "the thing that handles
X" regardless of whether it's downloaded yet. This grouping is about *domain*, not *priority* —
nothing here is more "core" than anything else, just closer to different parts of what
Paintacles already does. Check `references/` yourself (via `ls`) to see what's local before
deciding whether to pull.

### Catalog & product structure
| Resource | Speaks to |
|---|---|
| `product` | Base catalog object — the top-level item |
| `variant` | Size/color/material variants of a product |
| `image` | Product images, positioning, variant association |
| `metafield` | Extensible custom fields — DPI, canvas size, frame options, anything schema-less |
| `customcollection` | Manually curated product grouping |
| `smartcollection` | Rule-based/automated product grouping |
| `collectionlisting` | Collections published to a sales channel (multi-channel concept) |
| `productlisting` | Products published to a sales channel |

### Inventory & fulfillment sync
This is the cluster most relevant to Printify/Printful sync — `InventoryItem` +
`InventoryLevel` + `Location` together model "how much of what exists where," which is
structurally identical to "how much of what does each print provider report."

| Resource | Speaks to |
|---|---|
| `inventoryitem` | The SKU-level physical-good record (1:1 with a variant) |
| `inventorylevel` | Quantity of an inventory item at a specific location |
| `location` | A place stock lives — model each print provider as one |
| `fulfillment` | A fulfillment record — what shipped, tracking info |
| `fulfillmentorder` | Newer, more granular fulfillment routing — better fit than legacy `fulfillment` for multi-provider setups |
| `locationsformove` | Which locations a fulfillment order could be reassigned to |
| `cancellationrequest` | A fulfillment service's request to cancel part of an order |
| `country` / `province` | Shipping zone geography |

### Orders & money
| Resource | Speaks to |
|---|---|
| `order` | Order lifecycle — the central transactional object |
| `refund` | Refund records against an order |
| `transaction` | Payment/money movement tied to an order |
| `draftorder` | Manually-created/unfinalized orders |
| `discountcode` | Legacy discount code resource |
| `giftcard` | Gift card resource |
| `order_risk` | Fraud risk scoring on an order |
| `abandoned_checkouts` | Checkouts started but not completed |

### Customers
| Resource | Speaks to |
|---|---|
| `customer` | Buyer records |
| `customeraddress` | A customer's saved addresses |

### Events & extensibility
| Resource | Speaks to |
|---|---|
| `webhook` | Event subscription structure — good model for Paintacles' own event system |
| `event` | Shop-level activity log |
| `deprecation` | API usage deprecation reporting pattern |

### Shop-level / platform concerns
Mostly not applicable to a single custom store, but occasionally useful for conventions
(settings shape, policy text structure, etc).

| Resource | Speaks to |
|---|---|
| `shop` | Shop-level settings/info object |
| `policy` | Shop policy text (refund, privacy, ToS) |
| `currency` | Enabled currencies |
| `redirect` | 301 redirect management |
| `user` | Staff account (Shopify Plus) |

### Billing, Payments, POS, CMS, Marketing
Shopify-platform-specific — billing relationships with the App Store, Shopify Payments
internals, point-of-sale, and blog/page CMS. Unlikely to map onto Paintacles' domain, but
included for completeness; pull individually if a specific convention becomes relevant
(e.g. `applicationcharge`'s request/response shape if Paintacles ever bills sub-merchants).

`applicationcharge`, `applicationcredit`, `recurringapplicationcharge`, `usagecharge`,
`balance`, `payout`, `dispute`, `article`, `blog`, `page`, `comment`,
`asset`, `theme`, `marketingevent`, `resourcefeedback`,
`storefrontaccesstoken`, `collect`

## Using a resource doc once fetched

Each `.md` file follows the same internal shape:
1. Frontmatter — title, description, `api_version`
2. A short prose description of what the resource models and how it relates to others
3. `## Endpoints` — every HTTP verb + path this resource supports
4. `### Properties` — full field list, with type/nullability/read-only notes and a link to
   the GraphQL equivalent field (useful if you ever want to cross-check against Shopify's
   *current* direction, since REST is the legacy surface)
5. A full example JSON object for the resource
6. Per-endpoint detail: parameters, curl example, and example request/response JSON

When translating a resource into a Paintacles Pydantic model:
- Field names can be copied close to verbatim (Shopify's `snake_case` REST convention matches
  Python/FastAPI conventions naturally)
- Read-only fields (marked `**read-only**` in the doc) should map to fields excluded from
  create/update request models but present in response models
- Nested resources (e.g. `variant` inside `product`) map to nested Pydantic submodels
- The JSON example blocks are the fastest way to sanity-check a draft model — diff your
  Pydantic-serialized output against Shopify's example shape

## What this skill does NOT do

- Doesn't call Shopify's live API — everything here is static documentation, pulled once and
  read locally
- Doesn't make a build decision for you — a resource being documented here doesn't mean
  Paintacles should adopt its exact shape, only that the shape is available to compare against
- Doesn't track Shopify API changes automatically — docs are pulled at whatever `{version}` was
  specified at fetch time; if a `references/` file feels stale, re-pull it rather than trusting
  it's current
