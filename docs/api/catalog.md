# Catalog — `/api/v1/catalog`

Products, variants, images, artwork snapshots, collections, search, recommendations.

**Visibility.** Reads are role-aware. Admins see every product in full,
including `metafields`. Everyone else sees **only active products**, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
Drafts and archived products do not exist for the public: by id or handle they
return the same 404 `product_not_found` as an unknown product, and the list's
`total` does not count them. All writes need the admin role (401 without a
token, 403 for non-admins).

## Handles: `<slug>-<uid>`

Products and collections are addressed in public URLs by a **handle**, for example
`/products/blue-mug-k3x9q2m7`. Every product and collection has two fields for it:

- `uid`: 8 random characters (`2-9` and `a-z` without `i l o`), always at least one digit and
  one letter. It is minted once, can never be sent or changed through the API, and is the only
  part that identifies the item.
- `slug`: plain words for people and search engines. Admins can change it (`PATCH /products/{id}`
  or `/collections/{id}`), and it does **not** have to be unique: two products may share one.
- `handle`: `slug` + `-` + `uid`, the canonical public path segment. It is in every product and
  collection response, in the storefront view, and in search suggestions.

How a handle is read: the uid is the text after the last hyphen. The slug in front of it is
ignored, so `old-name-k3x9q2m7`, `anything-k3x9q2m7` and `k3x9q2m7` all return the same item. The
response's `handle` is the canonical one: **when it differs from the path you asked for, the
storefront should redirect the visitor** (a 301 for search engines) to the canonical URL. The
API itself never redirects, so the storefront decides how.

When there is no match (no uid, a mistyped uid, or a uid nobody has), the answer is `404`
(`product_not_found` or `collection_not_found`) and the visitor should land on a "this page does
not exist, but here are related products" view. The error already carries what that view needs:

- `error.meta.search_query`: the handle's words without the uid or anything that looks like a
  mistyped one, e.g. `blue mug` for `blue-mug`, `blue-mug-k3x9q2m7` or `blue-mug-k3x9q2`.
  Put it in the search box. `null` when no words are left (a bare uid).
- `error.meta.related`: the first 8 results of that search, in the storefront view and the
  requested `?currency=`: live products only, the same ranking, typo tolerance and synonyms as
  `GET /search`. Empty when nothing matches. Showing them needs no second request.

The lookup is not counted as a search, so dead links do not distort the search insights.
Drafts and archived items answer exactly like a missing one (same `meta`, and they are never in
`related`), so nothing unpublished is revealed.

Imported (Printify) products get their slug from the title, with no suffix.

## Products

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products` | admin | `ProductCreate` (slug, title, variants[]) | 201 product | 401/403, 409 `variant_conflict`, 422 |
| GET | `/products?page=&page_size=&artwork=` | role-aware | none | 200 paginated (public: active only). `artwork=missing\|present` (admin only) keeps products without / with any print file | 403 `admin_required` (public with `artwork`), 422 `validation_error` |
| GET | `/products/handle/{handle}` | role-aware | none | 200 product | 404 `product_not_found` with `meta.search_query` (also for non-active, public) |
| GET | `/products/handle/{handle}/storefront` | none | none | 200 public view (active only) | 404 `product_not_found` with `meta.search_query` |
| GET | `/products/{id}` | role-aware | none | 200 product | 404 `product_not_found` (also for non-active, public) |
| PATCH | `/products/{id}` | admin | `ProductUpdate` (slug, title, description, metafields; never the uid) | 200 product | 401/403, 404, 422 |
| POST | `/products/{id}/publish` | admin | none | 200 active | 401/403, 404, 409 `illegal_transition`, 409 `product_not_sellable` |
| POST | `/products/{id}/archive` | admin | none | 200 archived | 401/403, 404, 409 `illegal_transition` |
| DELETE | `/products/{id}` | admin | none | 204 (drafts only) | 401/403, 404, 409 `illegal_transition` |
| POST | `/products/{id}/images` | admin | `ImageCreate` | 201 image | 401/403, 404, 422 `image_variant_mismatch` / validation |
| POST | `/products/{id}/images/renditions` | admin | none | 202 `{queued: n}`. Rebuilds the resized copies of all the product's images | 401/403, 404 |

`page >= 1`, `1 <= page_size <= 100`; anything else is a 422 envelope.

### Create and edit rules

Every write on this page by an admin (products, variants, images, collections, artwork, upload grants) is
recorded in the admin audit log (`GET /admin/team/audit-log`, owners) with the admin, the target and what
changed (field names, never values; a price change also carries its `reason`). A request that fails, or
an edit that changes nothing, leaves no row.

- Variant positions are unique per product and SKUs are globally unique, both
  409 `variant_conflict` (including two variants with the same SKU in one
  request, and a lost race on either key).
- `description` is at most 20,000 characters (create and edit; Printify sync stores its own cleaned text).
- An image's `position` is `0 .. 2147483647`.
- `price_minor` is an integer in minor units, `1 .. 2147483647`.
  `compare_at_minor` is optional and must be `>= price_minor`. `position` is
  `0 .. 10000`.
- `metafields` may not contain the sync-owned keys `provider`, `sync`,
  `images_meta`, `version`, and is capped at 16 KiB serialized. Variant
  `attributes` may not contain the sync-owned keys `provider`,
  `provider_variant_id`, `provider_enabled`, `provider_available`,
  `provider_price_minor`, `cost_minor`, `grams`, `express_eligible`,
  `economy_eligible`, and are capped at 4 KiB. Violations are 422.
- `PATCH` semantics: `metafields` is a top-level merge. Keys you send are set,
  keys you omit are kept (so sync-written options, size guide and tags survive
  an unrelated edit), and a key sent as `null` is deleted. `description: null`
  clears the description; omitting `description` leaves it alone.
- Image `url` must be `https` without credentials and its host must be in the
  allowlist: the host of `R2_PUBLIC_BASE` plus the comma-separated
  `IMAGE_HOST_ALLOWLIST`. **With neither configured, every image URL is
  rejected** (fail closed). Max length 2048.

### Status machine and the publish gate

`draft → active | archived`, `active → archived`; archived is terminal. Status
changes take a row lock, so a concurrent publish and archive cannot both win.

Publishing (`→ active`) is refused with 409 `product_not_sellable` unless:

1. at least one variant is **sellable** (listed, reported available by the
   provider, price `>= 1`), and
2. every sellable variant has a provider mapping (`PUT /fulfillment/variant-map`)
   with print files, except mappings for the `test` provider, and
3. no sellable variant is priced at or below its known production cost
   (`cost_minor`, recorded by Printify sync).

The error's `meta.reasons` lists what is missing. A refused publish changes
nothing.

Archive (`POST /products/{id}/archive`) is not gated by the publish rules, but a product that is one of
the [store highlights](#store-highlights) is refused with 409 `product_in_highlights` (`error.meta.position`
is its spot, 0 first). The UI should ask the admin, then repeat the call with the optional body
`{"remove_from_highlights": true}`, which takes it off the highlights and archives it in one step (the other
highlights keep their spots). Without a body the call behaves as before for any product that is not highlighted.

## Variants

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products/{id}/variants` | admin | `VariantAdd` (sku, title, price_minor, position?) | 201 variant | 401/403, 404, 409 `variant_conflict`/`product_archived`, 422 |
| PATCH | `/variants/{id}` | admin | `VariantUpdate` | 200 variant | 401/403, 404 `variant_not_found`, 409 `product_archived`/`variant_conflict`/`product_not_sellable`, 422 `unconfirmed`/`below_cost`/`provider_owned_field`/`invalid_variant` |
| DELETE | `/variants/{id}` | admin | none | 204 (draft products only) | 401/403, 404, 409 `variant_not_deletable` |
| PUT | `/products/{id}/variants/order` | admin | `{variant_ids: [...]}` the complete new order | 200 variants in order | 401/403, 404, 409 `product_archived`, 422 `variant_order_mismatch` |
| GET | `/variants/{id}/price-history?page=&page_size=` | admin | none | 200 paginated audit rows, newest first. Row: `{id, variant_id, product_id, sku, old_price_minor, new_price_minor, old_compare_at_minor, new_compare_at_minor, actor, reason, created_at}` (the compare-at values are null when unset) | 401/403, 404 |

- **SKU is identity** and cannot be changed. `position` defaults to the end;
  reordering swaps safely (send every variant id once).
- **Only fields you send change.** `attributes` is a top-level merge (a `null`
  value deletes the key); `compare_at_minor: null` clears it. Sync-owned
  attribute keys are rejected, as on create.
- **Withdraw a live variant** with `{"attributes": {"listed": false}}`. Deleting
  is only for variants of draft products, because orders and history refer to
  live ones.
- **A variant added to a live product starts unlisted**, so customers cannot buy
  it before it can be fulfilled. Listing it (`{"attributes": {"listed": true}}`)
  runs the publish checks for that variant (mapping with print files, not below
  cost) and returns 409 `product_not_sellable` with `meta.reasons` if it is not
  ready.
- **Price edits are deliberate.** On a product that is live, changing
  `price_minor` needs `reason` (10 to 1000 characters) and `confirmed: true`,
  otherwise 422 `unconfirmed`. A price at or below the variant's known
  production cost is refused with 422 `below_cost` unless the request also
  sends `allow_below_cost: true`. `compare_at_minor` must stay `>= price_minor`.
  Every price or compare-at change appends an audit row (actor, reason, old and
  new values), readable through `price-history`.
- **Provider-owned fields.** For a variant linked to Printify, `title` is
  overwritten by sync and is refused (422 `provider_owned_field`); so is
  `price_minor` while `sync.manage_price` is on.

## Storefront view and the sellable rule

The public view lists only **listed** variants (not retired by the provider,
not hidden locally) and tells you which of them can be bought right now:

```json
{"id": "…", "title": "…", "currency": "USD", "available": false, "price_from_minor": null,
 "variants": [{"id": "…", "sku": "…", "price_minor": 2500, "compare_at_minor": null,
  "options": {"Size": "S"}, "position": 0, "available": false,
  "unavailable_reason": "out_of_stock"}], "options": [...]}
```

`available` is the same rule cart and checkout enforce (see orders.md): a
variant with `available: false` is shown but cannot be carted or bought.
`options` contain only values some listed variant still uses.

## Artwork

Artwork is a **product's print files**, one current file per print position (`front`, `back`,
`neck_label`, ...). It belongs to the product, never to a variant, and it is product information
only: checkout does not freeze it and fulfillment never sends it to a provider (what gets printed is
the variant's provider mapping, see fulfillment.md).

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products/{id}/artwork?placement=front` | admin, multipart file (up to 10 MiB) | none | 201 product artwork | 403, 404 `product_not_found`, 413 `payload_too_large`, 422 `artwork_rejected`, 503 `storage_unavailable` |
| POST | `/media/upload-grant` | admin | `{product_id, placement, content_type, filename}` | 200 `{grant_id, product_id, placement, storage_key, upload_url, expires_at, max_bytes}` | 401/403, 404 `product_not_found`, 422 `validation_error` / `artwork_rejected`, 503 `storage_unavailable` |
| POST | `/media/upload-grant/{grant_id}/finalize` | admin | none | 201 product artwork (200 if it already existed) | 404 `grant_not_found`, 409 `upload_missing`/`grant_rejected`, 410 `grant_expired`, 422 `artwork_rejected`, 503 `storage_unavailable` |

There is no variant artwork and no per-order artwork: `POST /variants/{id}/artwork`,
`GET /orders/{id}/artwork` and `variant_id` on a grant were removed. A grant issued for a variant
before that is refused at finalize (`409 grant_rejected`, the staged file is deleted); ask for a new
one with `product_id`. Rows written under the old model stay in the database, unread.

### Product artwork (the print file, not the mockup)

Admin product responses carry the actual design files alongside the mockup `images`:

- `has_artwork` (bool): the product has at least one print file.
- `artwork[]`: the current file per print position: `placement` (`front`, `back`, ...), `source`
  (`admin` or `printify`), `content_type`, `byte_size`, `sha256`, `width_px`/`height_px`, and `url`, a
  signed link that lasts one hour (`null` if storage is not configured).
- `artwork_missing_placements[]`: positions Printify has a design on that we hold no file for.

Never present on the storefront views: print files stay private.

Filter the admin list with `GET /products?artwork=missing` (no print file at all) or `artwork=present`.
A product with only some of its positions has `has_artwork: true` and a non-empty `artwork_missing_placements`.

Where the files come from:

- **Printify sync.** The product JSON from Printify lists the design file placed on each print
  position (`print_areas[].placeholders[].images[]`, with its own download URL). Import and refresh
  fetch these into our storage. A product whose designs differ per variant (light art on dark
  shirts) keeps the file used by the most variants for each position. A download that fails is
  reported (`artwork_failed`) and retried on the next refresh; it never fails the sync. When Printify
  swaps the design file, the new file becomes current.
- **Admin upload** (`POST /products/{id}/artwork?placement=`, files up to 10 MiB; bigger ones use an
  upload grant, see "Large files" below). The newest upload per position is current, and a Printify
  sync never replaces an admin upload. History is kept as revisions.

### What an upload must satisfy

- Type: png / jpeg / webp / tiff / pdf, at most 100 MiB. **A direct upload through the API
  (`POST /products/{id}/artwork`) is limited to 10 MiB**: a larger file gets `422 artwork_rejected`
  whose message points to the upload grant below, and a request body over 12 MiB is refused with
  `413 payload_too_large` before it is read. Files up to 100 MiB go through an upload grant, which
  never passes through the API. The file's leading bytes must match its declared type (a renamed
  executable is rejected).
- `placement` is `[a-z0-9_]{1,32}` and is required.
- **Print size.** Raster images are measured from their file header and must be
  at least `ARTWORK_MIN_PIXELS` (default 1000) on the shortest side and at most
  `ARTWORK_MAX_PIXELS` (default 30000) on the longest; an unreadable header is
  refused. The stored asset reports `width_px` and `height_px`. PDFs have no
  pixel size (both null) and are not size-checked.
- The direct upload is read with a hard cap, so an oversize file is rejected
  without being buffered.

**Revisions are per product and position.** Each position has its own revision history. The
stored object is content-addressed and shared, so identical bytes uploaded for another product, or
for another position of the same product, create that position's own asset row pointing at the same
object. Uploading the bytes that are already a position's current file returns the existing asset
(idempotent). Uploading older bytes again creates a new revision and becomes the current file.

### Large files: grant, upload, finalize

1. `POST /media/upload-grant` with `{product_id, placement, content_type, filename}` returns a
   signed PUT URL (valid for 15 minutes) and a `grant_id`. The browser must send the same
   `Content-Type` it asked for.
2. The browser PUTs the file straight to storage.
3. `POST /media/upload-grant/{grant_id}/finalize` reads the stored object back
   and only then trusts it: size, signature against the declared type, pixel
   size, and a SHA-256 hash, all pinned to the object's ETag. The validated
   object is copied to its immutable `artworks/{sha256}.{ext}` key (the copy
   fails if the object was replaced after it was checked) and registered as the
   product's newest file at the grant's position, with `source: "admin"`, so a Printify sync never
   replaces it. The staging object is deleted. The response is the same product artwork object the
   direct upload returns.

Finalize is idempotent and must happen within an hour of the grant.
`upload_missing` (409) means nothing has been uploaded yet; the grant stays
pending, so upload and retry. A file that fails inspection is deleted and the
grant becomes final (`grant_rejected` on any further call); ask for a new one.
Abandoned grants are expired, and their objects deleted, a few at a time
whenever a new grant is issued. Set a bucket lifecycle rule on the `uploads/`
prefix (for example one day) as a backstop for anything left behind.

`storage_unavailable` (503) means the storage backend is misconfigured or
failing; its message is generic and never names configuration or backend
errors. `artwork_rejected` (422) always means the upload itself is unacceptable.

## Collections

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/collections` | admin | `CollectionCreate` | 201 | 401/403, 422 |
| GET | `/collections?page=&page_size=` | none | none | 200 paginated | 422 `validation_error` |
| GET | `/collections/{id}` | none | none | 200 collection | 404 `collection_not_found` |
| GET | `/collections/handle/{handle}` | none | none | 200 collection | 404 `collection_not_found` with `meta.search_query` |
| PATCH | `/collections/{id}` | admin | `CollectionUpdate` | 200 collection | 401/403, 404, 409 `collection_change_unconfirmed`, 422 |
| DELETE | `/collections/{id}` | admin | none | 204 | 401/403, 404 `collection_not_found` |
| GET | `/collections/{id}/products?page=&page_size=` | role-aware | none | 200 paginated products | 404, 422 |
| POST | `/collections/{id}/products` | admin | `{product_id, position?}` | 201 member (200 if already in) | 401/403, 404, 422 |
| PUT | `/collections/{id}/products/order` | admin | `{product_ids: [...]}` | 200 members in the new order | 401/403, 404, 422 `member_order_mismatch` |
| GET | `/collections/{id}/exclusions?page=&page_size=` | admin | none | 200 paginated `{collection_id, product_id, slug, title}` | 401/403, 404 |
| POST | `/collections/{id}/exclusions` | admin | `{product_id}` | 201 exclusion (200 if already excluded) | 401/403, 404, 409 `collection_has_no_rule` / `product_is_pinned` |
| DELETE | `/collections/{id}/exclusions/{product_id}` | admin | none | 204 | 401/403, 404 `exclusion_not_found` |
| DELETE | `/collections/{id}/products/{product_id}` | admin | none | 204 | 401/403, 404 `member_not_found` |
| PUT | `/collections/{id}/images/{slot}` | admin | `{url, alt}` | 200 collection | 401/403, 404 `collection_not_found`, 422 (unknown slot, missing or blank `alt`, URL not https or host not allowed) |
| DELETE | `/collections/{id}/images/{slot}` | admin | none | 204 (also when the slot was empty) | 401/403, 404 `collection_not_found`, 422 unknown slot |

### Pictures: `banner` and `card`

A collection has two picture slots. The `banner` is the wide picture at the top of the collection's own page.
The `card` is the tile picture for the home page and the `/collections` list. Collection responses carry both as
`banner` and `card` (each an object or `null`):

```json
{"slot": "card", "url": "https://...", "alt": "Rolling waves", "width": 2400, "height": 1200,
 "renditions": [{"width": 320, "height": 160, "url": "https://..."}], "source": "own"}
```

- `PUT /collections/{id}/images/{slot}` with `{url, alt}` sets or replaces one slot (`slot` is `banner` or
  `card`). `alt` is required (1 to 255 characters, not blank) because it is what screen readers say. `url` must be
  https on the image host allowlist, the same rule as product images. The response is the whole collection.
- `DELETE /collections/{id}/images/{slot}` clears a slot, and the fallback below applies again.
- Pictures are resized by the same worker sweep as product images. Right after a set, `renditions` is empty and
  `width`/`height` are `null`: show `url` until they fill in, then build `srcset` as for products (see
  "Resized images"). Replacing a picture starts the resizing over.
- **Fallbacks**, so a page is rarely bare. `source` says which one applied: `own` (set for that slot), `card` (a
  banner with none of its own uses the card picture) and `product` (a card with none of its own uses the first
  picture of the collection's first live product, in the order shoppers see the collection). Only active products
  lend a picture. With no picture of its own and no product with a picture, the field is `null`.
- Deleting a collection deletes its pictures.

### Kinds

A collection has **pinned members** (products added by hand, in `position` order),
optionally a **rule**, and, when it has a rule, **exclusions** (products the rule must never
show). The response reports which of three kinds it is:

| `kind` | Shape | Products shown |
|---|---|---|
| `manual` | no rule | the pinned members, by `position` |
| `smart` | a rule, no pinned members | the products the rule matches, newest first |
| `hybrid` | a rule plus pinned members | pinned members first (by `position`), then the rule's matches, newest first. A product that is both appears once, in the pinned part |

Whatever the kind, a collection shows **its pinned members, plus what its rule matches, less
its exclusions**. `member_count` counts pinned members and `exclusion_count` counts
exclusions; exclusions never change `kind`.

`smart: true` means "has a rule" (smart or hybrid). `member_count` counts pinned members
only. Pinning a product on a rule-driven collection makes it a hybrid; unpinning the last
one makes it smart again. Unpinning a product the rule still matches does not hide it: exclude
it to do that.

Product reads follow the same visibility as everywhere else: the public sees only active
products in the storefront view, admins see every product in full, and the `total` never
counts what the caller cannot see.

### Editing

`PATCH /collections/{id}` takes any of `slug`, `title`, `rule`, plus `confirm` and
`pin_current_matches`; at least one of slug, title or rule is required. Slugs are mutable
(not unique, see Handles below). Changing it never breaks a link: the uid in the handle is
what identifies the collection.

`rule` has three states: absent leaves the rule alone, an object sets or replaces it, and an
explicit `null` removes it (so the collection becomes manual, keeping only its pinned
members).

A rule change that would make **live** (active) products appear or disappear is refused with
`409 collection_change_unconfirmed` until it is repeated with `"confirm": true`. The refusal
changes nothing and reports the effect in `error.meta`:

```json
{"kind_from": "smart", "kind_to": "manual", "products_added": 0, "products_removed": 12}
```

Drafts and archived products are not counted, and products already pinned are not counted
(they show either way). A change that alters nothing live, such as one that only touches
drafts, applies without `confirm`.

To switch a smart collection to manual **without losing anything**, send
`{"rule": null, "pin_current_matches": true}`. Every product the rule matches today (drafts
included) is pinned as a member, in the order the collection showed them, so the listing is
identical before and after and no `confirm` is needed. It is only valid together with
`"rule": null`. To go back, set a rule again; the pinned products stay pinned (a hybrid).

### Ordering

`POST /collections/{id}/products` without `position` appends after the last member. `PUT
/collections/{id}/products/order` sets the whole order: `product_ids` must list every pinned
member exactly once, else `422 member_order_mismatch` and nothing changes. Products a rule
adds are not members and always follow the pinned ones.

### Exclusions

`POST /collections/{id}/exclusions` with `{"product_id": ...}` stops a rule from showing that
product, whatever it matches, for the public and for admins alike. It holds when the product
is later published or retitled. `DELETE .../exclusions/{product_id}` lets the rule show it
again (if it still matches).

- A collection with **no rule** has nothing to exclude from: `409 collection_has_no_rule`.
  Unpin the product instead.
- A product is **pinned, excluded, or neither**, never both. Excluding a pinned product is
  `409 product_is_pinned`; pinning an excluded one is `409 product_is_excluded`. Undo one
  first.
- Exclusions survive rule changes. Removing a rule leaves them in place (inert), so putting a
  rule back restores the same collection. `pin_current_matches` does not pin excluded
  products, since they were not showing.
- Excluded products are not counted in the `collection_change_unconfirmed` numbers, which
  only count what shoppers would see appear or disappear.

### Deleting

Its handle stops resolving (404, with the search hint described above); the slug itself is free to use again.
Its slug can be reused.

### Rules

A rule is `{"match": "all" | "any", "conditions": [...]}` with 1 to 10 conditions, each
`{field, op, value}` (plus `name` for `option`):

| field | ops | value |
|---|---|---|
| `title` | `contains`, `not_contains`, `equals`, `starts_with` (case-insensitive) | text, 1 to 100 chars |
| `tag` | `equals`, `not_equals` (case-insensitive, against `metafields.tags`) | text, 1 to 100 chars |
| `option` | `equals` (case-insensitive value; `name` is the option, matched exactly, e.g. `Size`) | text, 1 to 100 chars |
| `price_minor` | `gte`, `lte` (the product's lowest sellable variant) | integer `0 .. 2147483647` |
| `age_days` | `lte` (new arrivals), `gte` (older than) | integer `0 .. 3650`, days since created |
| `on_sale` | `is` | `true` / `false`: a sellable variant has a compare-at price above its price |
| `available` | `is` | `true` / `false`: at least one variant can be bought now |

"Sellable" is the same rule the storefront and checkout use: listed, not retired by the
provider, in stock at the provider, and priced at 1 or more. `option`, `price_minor`,
`on_sale` and `available` look only at sellable variants. `name` is required for `option`
and rejected elsewhere. Anything else is a 422. Rules written before the newer fields still
mean what they did.

The database evaluates the rule and pages the result, so reading a smart collection costs
the same however large the catalog is, and membership is always current (nothing is stored).
A stored rule that no longer validates matches nothing.

## Store highlights

The (at most 8) products the store features in its highlight spots. An admin picks them; the public list is
always safe to render.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| GET | `/highlights?currency=` | none (admins see the full product) | none | 200 `{items, curated_count}` | 422 `unsupported_currency` |
| GET | `/highlights/curated` | admin | none | 200 the raw picks `[{position, product_id, handle, title, status, live}]` | 401/403 |
| PUT | `/highlights` | admin | `{product_ids: [...]}` the complete list, first spot first | 200 the new raw picks | 401/403, 422 `highlight_unknown_product` / `highlight_not_active` (`error.meta.product_ids` names the offenders), 422 for more than 8 or a repeated id |

- **Replace whole.** `PUT` replaces the list atomically; an empty list clears it. A refused call changes nothing.
  Only `active` products can be highlighted. The limit of 8 is also enforced by the database.
- **Public read.** `GET /highlights` returns the picks in order, each `{position, curated: true, product}`. A pick
  that cannot be bought right now (sold out, no sellable variant, withdrawn) is skipped on every read, and the
  gap is filled from what is trending (the same list as `/recommendations/trending`, never a product already
  shown) with `curated: false`, so the list is not short of live products. `curated_count` is how many are real
  picks. With no picks at all the list is simply what is trending or new. `position` is the spot in the list as
  shown (0 first). Anonymous reads are cacheable for 5 minutes (`Cache-Control: public, max-age=300`); admin reads
  are `private, no-store`.
- **Admin list.** `GET /highlights/curated` shows the stored picks, each with `live` (buyable now). A pick with
  `live: false` is hidden from the public until it can be bought again.
- **Switching it off from our side.** An admin cannot turn a highlighted product off without it being deliberate.
  Two actions are refused with 409 `product_in_highlights` (`error.meta.position` is its spot, 0 first) until the
  product is off the list: archiving it ("Status machine and the publish gate"), and unlisting **any of its variants**
  with `PATCH /variants/{id}` `{"attributes": {"listed": false}}`. Both take the optional `remove_from_highlights:
  true`, which takes the product off the list and does the action in one step; a refusal changes nothing. The
  provider sync is different: it is authoritative, so it is never blocked. It removes the product and logs a warning
  (below). A highlight replacement and an archive
  at the same moment cannot leave an archived product highlighted.
- **Provider sync.** Printify sync never archives a product; it can leave it with no sellable variant (all variants
  retired, out of stock, or the product deleted at the provider). When a sync (availability or content, one product
  or the sweep) leaves a highlighted product unbuyable, it is **removed from the highlights** and a warning is
  logged (see admin.md, "Sync warnings"). The removal happens in the same transaction as the sync. If the product
  comes back, it is not re-added: an admin picks again. The sync report gains `warnings`: a list of
  `{id, kind: "highlight_removed", product_id, product_title, position, message}` (empty when nothing was removed);
  the availability sweep result has the same list.

## Recommendations

Products to show beside a product, in a cart, on an account and on the home page. They come from what customers
bought together, from products alike in title and tags, and from what is selling lately, and each one says why it
is there. A background refresh (ops.md) does the heavy work, so reads are a few keyed lookups.

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/catalog/products/{id}/recommendations?limit=&currency=` | none | Beside a product. `limit` 1 to 24, default 8. 404 `product_not_found` for a product the public cannot see |
| GET | `/catalog/recommendations/trending?limit=&currency=` | none | Home page |
| GET | `/catalog/recommendations/cart?limit=&currency=` | customer | Goes with what is in the caller's active cart, never what is in it. With no cart, the general list |
| GET | `/catalog/recommendations/me?limit=&currency=` | customer | From the caller's own purchases, never what they own. `personalized: false` when they have none |
| POST | `/catalog/products/{id}/view` | none | Anonymous view beacon. Always 204 |
| GET | `/catalog/products/{id}/recommendation-overrides?page=&page_size=` | admin | Pins and exclusions on this product's page |
| PUT | `/catalog/products/{id}/recommendation-overrides/order` | admin | `{related_ids: [...]}`: every pinned product exactly once, in the order they lead. 200 the pins in the new order, 404 `product_not_found`, 422 `pin_order_mismatch` |
| POST | `/catalog/recommendations/refresh` | admin | Refresh now for a group of products (see Forcing a refresh). 200 done, 202 queued |
| POST | `/catalog/products/{id}/recommendation-overrides` | admin | `{related_id, action: "pin" \| "exclude"}`. 201 added, 200 changed or unchanged. 404 `product_not_found`, 422 `recommendation_self` |
| DELETE | `/catalog/products/{id}/recommendation-overrides/{related_id}` | admin | 204, 404 `override_not_found` |
| GET | `/catalog/recommendations/status` | admin | How current things are, and how many products the refund guard is holding back |
| GET | `/catalog/recommendations/quality?held_back=&page=&page_size=` | admin | Products with refunds, worst first (see Refund guard) |
| GET | `/catalog/products/{id}/quality?days=` | admin | One product's refund rate by reason and by variant. `days` 7 to 365, default 180. 404 `product_not_found` |

Every list is `{"items": [{"reason": {"source", "times"?}, "product": ...}], "personalized": bool}`, the product in
the same storefront view (and `currency`) as the product list. `source` says why:

| `source` | Meaning |
|---|---|
| `pinned` | An admin pinned it on this product |
| `bought_together` | Customers bought it in the same order; `times` is how often |
| `similar` | Alike in title and tags |
| `trending` | Selling and being viewed lately |
| `new` | The newest products; the last resort, so a list is never empty |

Ranking. Bought-together and similar evidence is blended into one score (a purchase signal counts 1.0, similar
wording 0.4) and added up across the products asked about, so with two things in a cart, something that goes with
both ranks above something that goes with one. Pinned products lead, and trending then new fill what is left.

- **Bought together** needs 3 co-purchases (ever) and is scored by how strongly the two sell together against
  how often each sells at all (cosine), so a best seller that is in everyone's order is not a partner for
  everything.
- **Counters fade.** A pair's weight halves every 90 days and trending halves every 7, so last year's habit does
  not outrank this month's, and a pair whose faded weight drops below 1 is no longer suggested.
- **Only products that can be bought right now** are returned, checked against the live catalog on every read: a
  product that sells out or is withdrawn disappears at once, whatever the age of the lists.
- Excluded products never appear; the product itself and (for cart and account) what is already in the cart or
  owned never appear. Overrides apply to a product's own page only.
- A sale counts 24 hours after payment and only if still a sale, once per order however many of a product it holds
  (an order is capped at 10 distinct products). Refunds after that feed the refund guard below, not the scores.
- **Products with a high refund rate are left out** (see Refund guard). They stay on sale.

What an admin can do. Any signed-in admin can: pin a product so it always leads another product's recommendations,
exclude a product so it never appears there, switch a pin to an exclusion or back, remove an override, reorder the
pins in place, list a product's overrides, read the recommendations of a product that is not yet published (with the
full admin product view), read `/catalog/recommendations/status`, and force a refresh for a group of products. Every
change is audited (`recommendation_pinned`, `recommendation_excluded`, `recommendation_override_removed`,
`recommendation_pins_reordered`, `recommendations_refreshed`). Overrides apply to that product's own page only, and a
pinned product still has to be buyable to be shown. An admin cannot change the scoring, thresholds or half-lives (they
are code), or recommend a product on the home page or in carts.

Pins are ordered by `position`: a new pin goes to the end, and `PUT .../recommendation-overrides/order` sets the whole
order (every pinned product exactly once, else 422 `pin_order_mismatch` and nothing changes). Changes to one product's
pins are applied one after the other, so pins added at the same moment never share a place.

### Refund guard

A product that customers keep getting refunds for stops being recommended: it is dropped from product pages, carts,
account picks and trending. It is **never hidden from sale, search or its own page**, and an admin pin still shows
it. This is advice for shoppers, not a verdict on the product; the list below is for people to look at.

How the rate is worked out:

- Refunds are recorded per payment (an amount and a reason), not per line, so each approved refund is turned into a
  **share of its order** (amount over order total, at most 1) and spread over that order's products: a full refund
  counts against every product in it, a 40% refund counts 0.4 of each unit. That is exact for a one-product order and
  an approximation for a mixed one.
- The reason scales it: `defect` and `lost` count in full, `preference` counts half, and `cancel_pre_production`
  not at all (nothing was made, so it says nothing about the product). A reason this list does not know counts in full.
- A refund counts once, when it is decided after the sale had settled (24 hours after payment; a refund inside that
  window is covered by the normal sale rule) and after the sale itself has been counted. Both sales and refunds
  fade with a 90 day half-life, and a refund fades from the day of the sale it refunds, so it cancels exactly what that
  sale added.
- The rate is `refunded / sold`, **smoothed toward the catalog average** (as if each product had ten more sales at
  the average), so one refund on two sales does not condemn a product. The catalog average is recomputed once a day.

A product is held back only when **all three** hold: it has sold at least `REFUND_GUARD_MIN_UNITS` (default 10,
faded), its smoothed rate is at least `REFUND_GUARD_MIN_PERCENT` (default 15) percent, and the rate is at least
`REFUND_GUARD_MULTIPLE` (default 3) times the catalog average. The last test means a shop where everything is
refunded often holds nothing back: it is about products that are unusual for this catalog. Flags are judged when a
product's sales or refunds change and again every day, so a flag lifts by itself when sales outweigh the refunds or
when the evidence fades. The rate is only as good as the data: until real orders show how the settings behave,
treat the defaults as a starting point and tune them.

`GET /catalog/recommendations/quality` (admin) lists products with refunds, worst smoothed rate first, with
`units` (sold, faded), `refunded` (reason-weighted refunded units), `raw_rate`, `rate` (smoothed, the one judged),
`held_back`, plus the catalog `average_rate` and the active `thresholds` (`{min_units, min_rate, multiple_of_average}`: a product is held back only when it clears all three). `held_back=true` or `false` filters it.
`GET /catalog/products/{id}/quality` shows one product's picture over the last `days` days, with refunds by reason
(count and refunded units) and by variant with units sold beside them, because a defect usually traces to one size,
colour or print before it shows on the whole product. It returns the same numbers as the list row plus `average_rate`, `thresholds`, `days`, `by_reason` (`{key, refunds, units}`: approved refund requests and refunded units, not reason weighted) and `by_variant` (`{variant_id, title, sold, refunded}`, worst first). `GET /catalog/recommendations/status` reports
`held_back_products`, `refund_rate_average` and `refunds_counted_through`.

### Forcing a refresh

The refresh normally runs by itself (see Freshness). `POST /catalog/recommendations/refresh` makes it happen now for
a group of products, for example after a bulk edit of tags or when one product's list looks wrong.

```json
{"scope": "tag", "tag": "mugs", "trending": true}
```

| `scope` | Needs | Covers |
|---|---|---|
| `product` | `product_id` | One product |
| `products` | `product_ids` (1 to 100) | A list of products |
| `collection` | `collection_id` | Everything shown in the collection: pinned products, plus what its rule matches, less its exclusions |
| `tag` | `tag` | Everything with that tag (case-insensitive) |
| `rule` | `rule` | Everything a collection rule matches: title, tag, option, price, age, on sale, available, combined with all or any |
| `all` | `confirm: true` | Every live product |

Exactly the field its scope names is allowed, anything else is a 422. Unknown products and collections are 404 (an
unknown id is never treated as an empty scope). Only live products have similar lists, so only they count toward
`matched`.

- **A small scope** (up to 25 live products) is rebuilt during the request (`mode: "inline"`, 200): each list is
  recomputed whether or not anything changed, and pushed into its neighbours' lists. `recomputed`, `pushed` and
  `slow` (lists that exceeded the 3 second limit and were stored empty) say what happened.
- **A larger scope** goes to the front of the scheduled refresh's queue (`mode: "queued"`, 202, `queued` = how many).
  The scheduled run works through it 100 lists at a time, twice an hour, so `all` on a large catalog takes a while.
  Nothing is lost if it is interrupted: what is not yet done stays at the front.
- `mode: "none"` means nothing in the scope is live.
- `count_orders: true` also counts newly paid orders now, and `trending: true` rebuilds the trending list now even
  within its hour. These are global, not per product (orders are counted once, for everyone), and they still honor the
  24-hour settling window. If a scheduled refresh is running at that moment they are skipped with
  `{"skipped": "another refresh is running"}` rather than waiting.

Rebuilds of similar lists take turns, so a forced refresh that overlaps a scheduled batch waits for it to finish (a
few seconds) instead of racing it. The call is audited as `recommendations_refreshed` (scope, how many matched, the
mode) when it did something.

Freshness. The refresh runs twice an hour. A sale appears in lists within about a day and an hour (it counts 24
hours after payment, then the next run). A new or retitled product gets its similar list on the next run and is
pushed into the lists of the products most like it at the same time; every list is fully rechecked about monthly,
so a product that stopped being alike lingers in a neighbour's list for at most that long. A list that mentions a
product that has since been deleted or hidden simply omits it. Public responses are cacheable for 5 minutes
(`Cache-Control: public, max-age=300`); admin, cart and account responses are `private, no-store`.

What is stored. Counters about products (sales, pairs bought together, views, similar lists) and nothing about
customers: no list says who bought what. Account picks are worked out from the caller's own orders when asked and not
kept. The view beacon records one view in five (counted as five) against the product and the day, reads nothing about
the viewer, and ignores unknown and unpublished products; views only nudge trending, and a product's views count for
at most 1000 a day.

`GET /catalog/recommendations/status` returns `counted_through` (paid orders up to this time are counted),
`uncounted_orders` (waiting, capped at 1000), `trending_built_at`, `trending_stale`, `trending_listed`,
`live_products`, `live_products_with_similar`, `oldest_similar`, `products_with_sales_or_views` and `pairs`.

## Audit trail

Every catalog write by an admin (recommendation overrides included) leaves one row in the admin audit log, in the same transaction as the
write, naming the acting admin (id and email). A refused or no-op call (a 409 awaiting `confirm`, a 404, a
repeat that changes nothing) leaves none. `target` is the row's `target_type` and `target_id`; `meta` holds
the extra fields shown.

| Action | Target | Meta |
|---|---|---|
| `product_created` | product | `slug` |
| `product_updated` | product | `fields` (the fields sent) |
| `product_published` | product | |
| `product_archived` | product | `removed_from_highlights`, `highlight_position` (only when the archive took it off the highlights) |
| `product_deleted` | product | |
| `product_image_added` | product | `image_id`, `url` |
| `image_renditions_rebuilt` | product | `queued` |
| `variant_added` | variant | `product_id`, `sku` |
| `variant_updated` | variant | `fields`, `reason`, `removed_from_highlights` and `highlight_position` (only when the change took the product off the highlights) |
| `variants_reordered` | product | |
| `variant_deleted` | variant | |
| `product_artwork_uploaded` | product | `placement`, `content_type`, `bytes` |
| `artwork_upload_granted` | product | `grant_id`, `content_type`, `placement` |
| `artwork_upload_finalized` | product | `asset_id`, `placement`, `created` |
| `collection_created` | collection | `slug` |
| `collection_updated` | collection | `changed` (slug, title, rule), `kind` (after the change), `slug`, `pinned_matches` (when `pin_current_matches` was used) |
| `collection_deleted` | collection | `slug` |
| `collection_product_added` | collection | `product_id` |
| `collection_product_removed` | collection | `product_id` |
| `collection_products_reordered` | collection | `count` |
| `collection_product_excluded` | collection | `product_id` |
| `collection_exclusion_removed` | collection | `product_id` |
| `collection_image_set` | collection | `slot`, `alt` |
| `collection_image_removed` | collection | `slot` (only when the slot had a picture) |
| `highlights_replaced` | none | `before`, `after` (product ids in order) |
| `recommendation_pinned` | product | `related_id` |
| `recommendation_excluded` | product | `related_id` |
| `recommendation_override_removed` | product | `related_id`, `was` (`pin` or `exclude`) |
| `recommendation_pins_reordered` | product | `count` |
| `recommendations_refreshed` | product, collection or none | `scope`, `matched`, `mode`, `tag`, `counted_orders`, `trending` |

Search records nothing in the audit log: it is a read, and the anonymous term counts are described under Search.

## Search

Full-text product search that runs in the database (PostgreSQL full text and trigrams): no search service to
run, nothing to keep in sync. It is public and role-aware like the product list: shoppers see live products in
the storefront view, admins also see the rest (`status=`).

| Method | Path | Notes |
|---|---|---|
| GET | `/catalog/search` | Ranked, paginated, filterable. Public. |
| GET | `/catalog/suggest?q=` | As-you-type: up to 8 live product titles and up to 5 popular searches. Public. |
| GET | `/catalog/search/insights?days=&limit=&min_count=` | What shoppers search for and what finds nothing. Admin. |

Search and suggest use the default read limit (200 a minute per address); clients should debounce as-you-type calls.

### Query

`q` is cleaned (Unicode normalized, control characters and extra spaces removed, cut at 100 characters). What
it understands:

- **Stemming and accents:** `tees` finds Tee, `cafe` finds Café. Case does not matter.
- **Operators:** `"blue mug"` is a phrase, `-poster` excludes, `poster or mug` widens.
  An exclusion means exactly that word: its synonyms are not excluded as well.
- **Prefix:** the last word also matches as a prefix, so `blue hoo` finds Blue Hoodie while typing.
- **Synonyms:** `tee`, `t-shirt` and `tshirt` search together, `sweatshirt` finds `crewneck`, and so on. The
  groups are in `domains/catalog/search_synonyms.py`; a test rejects a term in two groups.
- **Typos:** if nothing matches exactly, the close matches are returned with `fuzzy: true` and, when it is
  clear what was meant, `suggestion` (`hodie` gives `hoodie`). Exclusions and filters still apply.
- It never errors on odd input (`"`, `-`, `(`, quotes, SQL): it is text.

Words are matched in the title (weighted most), tags, then description. Ties go to an exact title, then a title
that starts with the query, then products that can be bought, are on sale, or are newer.

Without `q` the endpoint lists products, newest first, so filters work on their own.

### Filters, sort, facets

| Parameter | Meaning |
|---|---|
| `tag` (up to 4) | The product has every tag given |
| `option=Size:Large` (up to 3) | A buyable variant has that option value |
| `min_price`, `max_price` | In the `currency` asked for, in its minor units, on the cheapest buyable variant. A bound includes a product exactly when the price shown for it is inside |
| `on_sale`, `available` | `true` or `false`, same meaning as the collection rules |
| `min_rating` | 1 to 5. Keeps products whose average of approved reviews is at least that, but only products with at least 3 approved reviews (`REVIEW_FILTER_MIN_COUNT`); a product with fewer reviews has no rating for this purpose |
| `sort` | `relevance` (default), `newest`, `price_asc`, `price_desc`, `rating`. Products with no buyable price sort last; `rating` puts the best average first, and products without enough reviews last |
| `facets=true` | Add `facets` counted over **everything matched**, not just the page |
| `page`, `page_size`, `currency` | As on the product list |

Filters are the smart-collection rule compiler, so "tag = summer" means the same here and in a collection.

A currency with no fresh rate prices and sells nothing, like the rest of the storefront: price filters are refused
(422 `currency_unavailable`), `available=true` finds nothing, and the price facet is empty.

Facets: `tags` (top 20), `options` (per option name, top 12 values; values that differ only by case count as one),
`price_minor` (`min`, `max` of the buyable prices, in the asked currency), `on_sale` and `available` counts, and
`total`.

Errors: 422 `invalid_search_filter` (too many filters, `option` not `Name:Value`, blank tag, `min_price` above
`max_price`), 403 `admin_required` for `status` from a non-admin.

### What is remembered

Each first-page public search adds one to a count for **(day, term)**, and to a second count if it found nothing.
That is all that is stored: no account, address, device, session, filters, results or time of day, so a row cannot
be traced to a person or joined into one person's history. Admin searches, further pages, suggestions and empty
queries are not counted. The term is words only (operators and punctuation dropped, lower case, at most 8 words and
64 characters). A query that looks like personal data (contains `@`, a link, or a run of five or more digits) or a
sentence is not stored at all, and a failed count never fails the search. The daily purge deletes days older than
`SEARCH_LOG_RETENTION_DAYS` (default 90).

`GET /catalog/search/insights` (admin) returns the top terms and the terms that found nothing over the last `days`
(default 30). The response is `{days, min_count, searches, zero_result_searches, distinct_terms, top, zero_results}`; `top` and `zero_results` hold `{term, searches, zero_results}` (how many of those searches found nothing). Terms searched fewer than `min_count` times (default 2) are left out, so a one-off query is never
shown. The totals (`searches`, `zero_result_searches`, `distinct_terms`) include them. `/suggest` offers a past search only after 5 or more searches, mostly finding
results.

### Operating it

Migration `d81a3c5e7f20` enables `pg_trgm` and `unaccent` (trusted extensions: a database owner can create them), adds
two stored generated columns on `products` (`search_vector`, `search_text`) with GIN indexes, and the
`search_terms` table. The columns follow the product by themselves: there is nothing to reindex when a product
changes. Adding them rewrites `products` once. They are not on the ORM model;
`alembic/env.py` leaves them out of autogenerate. `domains/catalog/search_index.py` holds the SQL, shared by the
migration and the Postgres test schema.

## Currency on storefront reads

Every public product read (`GET /products`, `/products/{id}`, `/products/handle/{handle}`,
`/products/handle/{handle}/storefront`, collection products) takes `?currency=USD|EUR|GBP|NGN`
(default `USD`; anything else is `422 unsupported_currency`, `field: currency`). Admin reads are
always the USD base.

- Non-USD prices are the USD price times an admin-set rate, **rounded up**, so `price_minor` and
  `compare_at_minor` are already in the asked-for currency. The cart, quote and order use the same
  conversion: the price shown here times the quantity is the line total.
- A currency without a fresh rate still returns `200`, with every variant `available: false` and
  `unavailable_reason: "currency_unavailable"` (and `price_minor: null`). Check
  `GET /meta/currencies` to offer only available currencies.
- Product-level `available` (any variant can be bought) and `price_from_minor` (the lowest
  available variant price, or `null`) let list pages show "from $X" and "sold out" without
  scanning variants.
- `unavailable_reason` is one of `not_listed`, `retired`, `out_of_stock`, `not_priced`,
  `currency_unavailable`; it is `null` when `available` is true. Same rule as cart and checkout.

### Changelog 2026-10-22 (ratings) NON-BREAKING

- Product responses (public and storefront) carry `rating_avg` (number \| null, null until a review is approved) and `rating_count` (integer). Read the reviews themselves from reviews.md.
- `GET /catalog/search` accepts `min_rating` and `sort=rating`; `GET /catalog/products` accepts `min_rating`.
- Nothing in the catalog API writes a rating; `rating_avg` and `rating_count` are computed from approved reviews.

### Changelog 2026-10-16

- Added `currency`, `compare_at_minor`, `unavailable_reason` per variant, and `available`,
  `price_from_minor`, `currency` per product in the public view; added `?currency=`.

## Resized images (`renditions`)

Every image in a product response (`images[]`, on admin and storefront reads) carries the original and
web-sized copies:

```json
{"url": "https://…/front.jpg", "alt": "front", "position": 0, "width": 2400, "height": 1600,
 "renditions": [{"width": 320, "height": 213, "url": "https://cdn…/renditions/ab12…/320.webp"},
                {"width": 640, "height": 427, "url": "…/640.webp"},
                {"width": 1024, "height": 683, "url": "…/1024.webp"},
                {"width": 1600, "height": 1067, "url": "…/1600.webp"}]}
```

- Renditions are **WebP**, smallest first, never enlarged (an 800 px original gets 320, 640 and an 800 px
  copy), with orientation applied and EXIF/GPS removed. Widths are configured with `IMAGE_RENDITION_WIDTHS`.
- They are made shortly after an image is added or imported (a worker run, within seconds to a couple of
  minutes; a backstop sweep runs every 10 minutes). **Until then `renditions` is `[]` and `width`/`height`
  are `null`: use `url`.** An image that cannot be resized (not PNG/JPEG/WebP, too large, host not allowed) simply
  stays that way; `url` always works.
- Build `srcset` from them and pick `sizes` for your layout:
  `srcset = renditions.map(r => `${r.url} ${r.width}w`).join(", ")`, and use `width`/`height` (or the
  rendition's) as the intrinsic size so the page does not jump while loading.
- Rendition URLs are content-addressed and served with `Cache-Control: public, max-age=31536000, immutable`.
  A changed source gets new URLs, so never cache the product JSON for as long.
- The source host must be on `IMAGE_HOST_ALLOWLIST` (or be the R2 public host). **Add Printify's mockup
  host there**, or imported mockups stay unresized.

### Changelog 2026-10-20

- New: collection `banner` and `card` pictures (`PUT`/`DELETE /collections/{id}/images/{slot}`); store highlights
  (`GET /highlights`, `GET /highlights/curated`, `PUT /highlights`); archiving a highlighted product answers
  409 `product_in_highlights`, and so does unlisting any of its variants; `POST /products/{id}/archive` and
  `PATCH /variants/{id}` take an optional `remove_from_highlights`. Sync reports gain `warnings`.

### Changelog 2026-10-19

- New: `width`, `height` and `renditions` on every image; `POST /products/{id}/images/renditions`.

### Changelog 2026-10-17

- New: `has_artwork`, `artwork[]`, `artwork_missing_placements[]` on admin product responses;
  `GET /products?artwork=missing|present`; `POST /products/{id}/artwork`. Printify import and
  refresh now fetch the design files (reports gain `artwork_fetched` and `artwork_failed`).
- The first refresh after deploy re-syncs every Printify product once (the artwork ids joined the
  content hash), which also backfills their artwork.
