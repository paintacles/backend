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
| GET | `/products?page=&page_size=` | role-aware | none | 200 paginated (public: active only) | 422 `validation_error` |
| GET | `/products/slug/{slug}` | role-aware | none | 200 product | 404 `product_not_found` (also for non-active, public) |
| GET | `/products/slug/{slug}/storefront` | none | none | 200 public view (active only) | 404 `product_not_found` |
| GET | `/products/{id}` | role-aware | none | 200 product | 404 `product_not_found` (also for non-active, public) |
| PATCH | `/products/{id}` | admin | `ProductUpdate` (slug immutable) | 200 product | 401/403, 404, 422 |
| POST | `/products/{id}/publish` | admin | none | 200 active | 401/403, 404, 409 `illegal_transition`, 409 `product_not_sellable` |
| POST | `/products/{id}/archive` | admin | none | 200 archived | 401/403, 404, 409 `illegal_transition` |
| DELETE | `/products/{id}` | admin | none | 204 (drafts only) | 401/403, 404, 409 `illegal_transition` |
| POST | `/products/{id}/images` | admin | `ImageCreate` | 201 image | 401/403, 404, 422 `image_variant_mismatch` / validation |

`page >= 1`, `1 <= page_size <= 100`; anything else is a 422 envelope.

### Create and edit rules

- Variant positions are unique per product and SKUs are globally unique, both
  409 `variant_conflict` (including two variants with the same SKU in one
  request, and a lost race on either key).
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
   with print files, except mappings for the `test` provider.

The error's `meta.reasons` lists what is missing. A refused publish changes
nothing. Archive is not gated.

## Storefront view and the sellable rule

The public view lists only **listed** variants (not retired by the provider,
not hidden locally) and tells you which of them can be bought right now:

```json
{"id": "…", "title": "…", "variants": [{"id": "…", "sku": "…", "price_minor": 2500,
  "options": {"Size": "S"}, "position": 0, "available": false}], "options": [...]}
```

`available` is the same rule cart and checkout enforce (see orders.md): a
variant with `available: false` is shown but cannot be carted or bought.
`options` contain only values some listed variant still uses.

## Artwork

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/variants/{id}/artwork` | admin, multipart file | none | 201 asset | 403, 404 `variant_not_found`, 422 `artwork_rejected`, 503 `storage_unavailable` |
| GET | `/orders/{order_id}/artwork` | customer (owner) | none | 200 snapshots | 404 `order_not_found` |
| POST | `/media/upload-grant` | admin | `{filename, content_type}` | 200 `{storage_key, upload_url}` | 403, 422 `artwork_rejected`, 503 `storage_unavailable` |

Allowed types: png / jpeg / webp / tiff / pdf, at most 100 MiB. The file's
leading bytes must match its declared type (a renamed executable is rejected
with 422). The upload is read with a hard cap, so an oversize file is rejected
without being buffered.

**Revisions are per owner.** Every variant has its own revision history. The
stored object is content-addressed and shared, so identical bytes uploaded for
a second variant create that variant's own asset row pointing at the same
object. Uploading the bytes that are already the variant's current artwork
returns the existing asset (idempotent). Uploading older bytes again creates a
new revision and becomes the current artwork.

`storage_unavailable` (503) means the storage backend is misconfigured or
failing; its message is generic and never names configuration or backend
errors. `artwork_rejected` (422) always means the upload itself is unacceptable.

`/media/upload-grant` only checks the declared content type and signs a PUT
URL. Nothing inspects or registers what is uploaded through it afterwards, so
it is not artwork until a validating route accepts it.

Checkout freezes the latest variant artwork per order line (immutable
thereafter). Fulfillment prints the frozen artwork (see fulfillment.md).

## Collections

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/collections` | admin | `CollectionCreate` | 201 | 401/403, 409 `slug_conflict` |
| GET | `/collections?page=&page_size=` | none | none | 200 paginated | 422 `validation_error` |

Members are idempotent in the service (re-adding returns the existing row);
there is no HTTP route for membership yet, and `rule` is stored but not
evaluated.
