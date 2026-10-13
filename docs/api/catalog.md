# Catalog — `/api/v1/catalog`

Products, variants, images, artwork snapshots, collections. Reads public;
writes open in dev, admin-guarded per plan task 17 (artwork upload already
requires admin).

## Products

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| POST | `/products` | — | `ProductCreate` (slug, title, variants[]) | 201 product | 409 `slug_conflict`, `variant_conflict` |
| GET | `/products?page=&page_size=` | — | — | 200 paginated | — |
| GET | `/products/slug/{slug}` | — | — | 200 product | 404 `product_not_found` |
| GET | `/products/{id}` | — | — | 200 product | 404 `product_not_found` |
| PATCH | `/products/{id}` | — | `ProductUpdate` (slug immutable) | 200 product | 404 `product_not_found` |
| POST | `/products/{id}/publish` | — | — | 200 active | 404, 409 `illegal_transition` |
| POST | `/products/{id}/archive` | — | — | 200 archived | 404, 409 `illegal_transition` |
| DELETE | `/products/{id}` | — | — | 204 (drafts only) | 404, 409 `illegal_transition` |
| POST | `/products/{id}/images` | — | `ImageCreate` | 201 image | 404, 422 `image_variant_mismatch` |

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
