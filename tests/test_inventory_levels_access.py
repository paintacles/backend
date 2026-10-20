"""Per-provider stock levels are an admin diagnostic; the storefront uses availability."""

import pytest


@pytest.mark.asyncio
async def test_levels_need_an_admin(client, admin_headers, customer_headers):
    assert (await client.get("/api/v1/inventory/levels/SKU-1")).status_code == 401
    as_customer = await client.get("/api/v1/inventory/levels/SKU-1", headers=customer_headers)
    assert as_customer.status_code == 403
    as_admin = await client.get("/api/v1/inventory/levels/SKU-1", headers=admin_headers)
    assert as_admin.status_code == 200
    assert as_admin.json()["items"] == []
    assert (await client.get("/api/v1/inventory/availability/SKU-1")).status_code == 200
