# Inventory — `/api/v1/inventory`

One location row per provider (`printify`, `printful`). Levels are synced
snapshots (webhooks + bounded polling), never live reads. Reads public;
sync requires admin.

| Method | Path | Auth | Body | Success | Errors |
|---|---|---|---|---|---|
| GET | `/locations` | — | — | 200 both locations (auto-seeded). Item: `{id, provider, display_name, external_ref, created_at, updated_at}` | — |
| POST | `/sync` | admin | `{provider, levels: [{sku, quantity}] ≤5000}` | 200 `{touched}` | 401/403, 422 `unknown_provider`, 409 `location_missing` |
| GET | `/availability/{sku}` | — | — | 200 `{sku, total, by_provider}` (unknown SKU → zeros) | — |
| GET | `/levels/{sku}?page=&page_size=` | — | — | 200 paginated per-provider levels + timestamps | — |
