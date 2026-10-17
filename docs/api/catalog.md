# Catalog — `/api/v1/catalog`

Products, variants, images, artwork snapshots, collections.

**Visibility.** Reads are role-aware. Admins see every product in full,
including `metafields`. Everyone else sees **only active products**, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
Drafts and archived products do not exist for the public: by id or slug they
return the same 404 `product_not_found` as an unknown product, and the list's
`total` does not count them. All writes need the admin role (401 without a
token, 403 for non-admins).

## Products

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products` | admin | `ProductCreate` (slug, title, variants[]) | 201 product | 401/403, 409 `slug_conflict`, `variant_conflict`, 422 |
| GET | `/products?page=&page_size=&artwork=` | role-aware | none | 200 paginated (public: active only). `artwork=missing\|present` (admin only) keeps products without / with any print file | 403 `admin_required` (public with `artwork`), 422 `validation_error` |
| GET | `/products/slug/{slug}` | role-aware | none | 200 product | 404 `product_not_found` (also for non-active, public) |
| GET | `/products/slug/{slug}/storefront` | none | none | 200 public view (active only) | 404 `product_not_found` |
| GET | `/products/{id}` | role-aware | none | 200 product | 404 `product_not_found` (also for non-active, public) |
| PATCH | `/products/{id}` | admin | `ProductUpdate` (slug immutable) | 200 product | 401/403, 404, 422 |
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
nothing. Archive is not gated.

## Variants

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products/{id}/variants` | admin | `VariantAdd` (sku, title, price_minor, position?) | 201 variant | 401/403, 404, 409 `variant_conflict`/`product_archived`, 422 |
| PATCH | `/variants/{id}` | admin | `VariantUpdate` | 200 variant | 401/403, 404 `variant_not_found`, 409 `product_archived`/`variant_conflict`/`product_not_sellable`, 422 `unconfirmed`/`below_cost`/`provider_owned_field`/`invalid_variant` |
| DELETE | `/variants/{id}` | admin | none | 204 (draft products only) | 401/403, 404, 409 `variant_not_deletable` |
| PUT | `/products/{id}/variants/order` | admin | `{variant_ids: [...]}` the complete new order | 200 variants in order | 401/403, 404, 409 `product_archived`, 422 `variant_order_mismatch` |
| GET | `/variants/{id}/price-history?page=&page_size=` | admin | none | 200 paginated audit rows | 401/403, 404 |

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

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products/{id}/artwork?placement=front` | admin, multipart file | none | 201 product artwork | 403, 404 `product_not_found`, 422 `artwork_rejected`, 503 `storage_unavailable` |
| POST | `/variants/{id}/artwork` | admin, multipart file | none | 201 asset | 403, 404 `variant_not_found`, 422 `artwork_rejected`, 503 `storage_unavailable` |
| POST | `/media/upload-grant` | admin | `{variant_id, content_type, filename}` or `{product_id, placement, content_type, filename}` (exactly one owner) | 200 `{grant_id, owner_type, owner_id, placement, storage_key, upload_url, expires_at, max_bytes}` | 401/403, 404 `variant_not_found` / `product_not_found`, 422 `validation_error` / `artwork_rejected`, 503 `storage_unavailable` |
| POST | `/media/upload-grant/{grant_id}/finalize` | admin | none | 201 asset (200 if it already existed) | 404 `grant_not_found`, 409 `upload_missing`/`grant_rejected`, 410 `grant_expired`, 422 `artwork_rejected`, 503 `storage_unavailable` |
| GET | `/orders/{order_id}/artwork` | customer (owner) | none | 200 snapshots | 404 `order_not_found` |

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
  upload grant with `product_id` and `placement`, see "Large files" below). Same validation as variant
  artwork. The newest upload per position is current, and a Printify sync never replaces an admin upload.
  History is kept as revisions.

Checkout still freezes **variant** artwork only; product artwork is not yet used when printing an order.

### What an upload must satisfy

- Type: png / jpeg / webp / tiff / pdf, at most 100 MiB. **A direct upload through the API
  (`POST /variants/{id}/artwork` or `POST /products/{id}/artwork`) is limited to 10 MiB**: a larger
  file gets `422 artwork_rejected` whose message points to the upload grant below, and a request body
  over 12 MiB is refused with `413 payload_too_large` before it is read. Files up to 100 MiB go through
  an upload grant, which never passes through the API. The file's leading
  bytes must match its declared type (a renamed executable is rejected).
- **Print size.** Raster images are measured from their file header and must be
  at least `ARTWORK_MIN_PIXELS` (default 1000) on the shortest side and at most
  `ARTWORK_MAX_PIXELS` (default 30000) on the longest; an unreadable header is
  refused. The stored asset reports `width_px` and `height_px`. PDFs have no
  pixel size (both null) and are not size-checked.
- The direct upload is read with a hard cap, so an oversize file is rejected
  without being buffered.

**Revisions are per owner.** Every variant has its own revision history. The
stored object is content-addressed and shared, so identical bytes uploaded for
a second variant create that variant's own asset row pointing at the same
object. Uploading the bytes that are already the variant's current artwork
returns the existing asset (idempotent). Uploading older bytes again creates a
new revision and becomes the current artwork.

### Large files: grant, upload, finalize

1. `POST /media/upload-grant` returns a signed PUT URL (valid for
   15 minutes) and a `grant_id`. Ask for a variant's artwork with `{variant_id, ...}`, or for one print
   position of a product with `{product_id, placement, ...}` (`placement` is `[a-z0-9_]{1,32}`:
   `front`, `back`, `neck_label`). Exactly one owner; `placement` goes with `product_id` only. The
   browser must send the same `Content-Type` it asked for.
2. The browser PUTs the file straight to storage.
3. `POST /media/upload-grant/{grant_id}/finalize` reads the stored object back
   and only then trusts it: size, signature against the declared type, pixel
   size, and a SHA-256 hash, all pinned to the object's ETag. The validated
   object is copied to its immutable `artworks/{sha256}.{ext}` key (the copy
   fails if the object was replaced after it was checked) and registered as the
   owner's newest revision (for a product, the newest at the grant's position, with
   `source: "admin"`, so a Printify sync never replaces it). The staging object is deleted. The
   response is the asset, now with `placement` (null for a variant) and `source`.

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

Checkout freezes the latest variant artwork per order line (immutable
thereafter). Fulfillment prints the frozen artwork (see fulfillment.md).

## Collections

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/collections` | admin | `CollectionCreate` | 201 | 401/403, 409 `slug_conflict`, 422 |
| GET | `/collections?page=&page_size=` | none | none | 200 paginated | 422 `validation_error` |
| GET | `/collections/{id}` | none | none | 200 collection | 404 `collection_not_found` |
| GET | `/collections/slug/{slug}` | none | none | 200 collection | 404 `collection_not_found` |
| GET | `/collections/{id}/products?page=&page_size=` | role-aware | none | 200 paginated products | 404, 422 |
| POST | `/collections/{id}/products` | admin | `{product_id, position?}` | 201 member (200 if already in) | 401/403, 404, 409 `collection_is_smart`, 422 |
| DELETE | `/collections/{id}/products/{product_id}` | admin | none | 204 | 401/403, 404 `member_not_found`, 409 `collection_is_smart` |

A collection is either **manual** (members added by hand, ordered by
`position`) or **smart** (a `rule`; membership is computed, never added by
hand, and `smart: true` in the response). Setting a rule at creation makes it
smart. Product reads follow the same visibility as everywhere else: the public
sees only active products in the storefront view, admins see every product in
full, and the `total` never counts what the caller cannot see.

A smart collection's `rule` is `{"match": "all" | "any", "conditions": [...]}`
with 1 to 10 conditions, each `{field, op, value}`:

| field | ops | value |
|---|---|---|
| `title` | `contains`, `equals`, `starts_with` (case-insensitive) | text, 1 to 100 chars |
| `tag` | `equals` (case-insensitive, against `metafields.tags`) | text, 1 to 100 chars |
| `price_minor` | `gte`, `lte` (the product's lowest sellable variant) | integer `0 .. 2147483647` |

Anything else is a 422. Membership is evaluated when the collection is read
(newest products first), so it is always current; the cost grows with catalog
size.

## Currency on storefront reads

Every public product read (`GET /products`, `/products/{id}`, `/products/slug/{slug}`,
`/products/slug/{slug}/storefront`, collection products) takes `?currency=USD|EUR|GBP|NGN`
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

### Changelog 2026-10-19

- New: `width`, `height` and `renditions` on every image; `POST /products/{id}/images/renditions`.

### Changelog 2026-10-17

- New: `has_artwork`, `artwork[]`, `artwork_missing_placements[]` on admin product responses;
  `GET /products?artwork=missing|present`; `POST /products/{id}/artwork`. Printify import and
  refresh now fetch the design files (reports gain `artwork_fetched` and `artwork_failed`).
- The first refresh after deploy re-syncs every Printify product once (the artwork ids joined the
  content hash), which also backfills their artwork.
