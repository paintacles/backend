# Catalog — `/api/v1/catalog`

Products, variants, images, artwork snapshots, collections. Reads are
role-aware (admins see the full product incl. `metafields`; everyone else
gets the storefront view: no provider ids, cost, safety raw, or sync
internals). All writes need the admin role (401 without token, 403 for
non-admins).

## Products

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products` | admin | `ProductCreate` (slug, title, variants[]) | 201 product | 401/403, 409 `slug_conflict`, `variant_conflict` |
| GET | `/products?page=&page_size=` | role-aware | — | 200 paginated | — |
| GET | `/products/slug/{slug}` | role-aware | — | 200 product | 404 `product_not_found` |
| GET | `/products/slug/{slug}/storefront` | — | — | 200 public view (active only) | 404 `product_not_found` |
| GET | `/products/{id}` | role-aware | — | 200 product | 404 `product_not_found` |
| PATCH | `/products/{id}` | admin | `ProductUpdate` (slug immutable) | 200 product | 401/403, 404 `product_not_found` |
| POST | `/products/{id}/publish` | admin | — | 200 active | 401/403, 404, 409 `illegal_transition` |
| POST | `/products/{id}/archive` | admin | — | 200 archived | 401/403, 404, 409 `illegal_transition` |
| DELETE | `/products/{id}` | admin | — | 204 (drafts only) | 401/403, 404, 409 `illegal_transition` |
| POST | `/products/{id}/images` | admin | `ImageCreate` | 201 image | 401/403, 404, 422 `image_variant_mismatch` |

Variant positions must be unique per product (409 `variant_conflict`).
SKUs globally unique (409 `variant_conflict`). Prices in minor units, `>= 0`.

## Artwork

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/variants/{id}/artwork` | admin, multipart file | — | 201 asset (deduped by bytes) | 403, 422 `artwork_rejected` |
| GET | `/orders/{order_id}/artwork` | customer (owner) | — | 200 snapshots | 404 `order_not_found` |
| POST | `/media/upload-grant` | admin | `{filename, content_type}` | 200 `{storage_key, upload_url}` | 403, 422, 503 `storage_unavailable` |

Allowed types: png/jpeg/webp/tiff/pdf, ≤ 100 MiB. Checkout freezes the
latest variant artwork per order line (immutable thereafter).

## Collections

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/collections` | — | `CollectionCreate` | 201 | 409 `slug_conflict` |
| GET | `/collections?page=&page_size=` | — | — | 200 paginated | — |

Members are idempotent (re-adding returns the existing row).
