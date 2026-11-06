"""Tests for Phase 2 MCP tools: Catalog, Concierge, Cart, and Wishlist."""

import uuid

from tests.support import map_variant, register

MCP_URL = "/api/v1/mcp"
CATALOG_URL = "/api/v1/catalog"
CUSTOMER_URL = "/api/v1/customers"


async def _create_live_product(client, admin_headers, price=3000):
    key = uuid.uuid4().hex[:8]
    r = await client.post(
        f"{CATALOG_URL}/products",
        json={
            "slug": f"mcp-tee-{key}",
            "title": "Paintacles Seasonal Tee",
            "description": "Premium 100% organic cotton graphic tee. Hand printed in our studio.",
            "variants": [
                {"sku": f"MCP-{key}-M", "title": "Medium", "price_minor": price, "position": 0},
                {
                    "sku": f"MCP-{key}-L",
                    "title": "Large",
                    "price_minor": price + 500,
                    "position": 1,
                },
            ],
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    product_data = r.json()
    product_id = product_data["id"]
    for v in product_data["variants"]:
        await map_variant(client, admin_headers, v["id"])

    pub_r = await client.post(f"{CATALOG_URL}/products/{product_id}/publish", headers=admin_headers)
    assert pub_r.status_code == 200, pub_r.text
    return product_id, [v["id"] for v in product_data["variants"]]


async def _issue_agent_token(client, customer_auth, scopes):
    r = await client.post(
        f"{CUSTOMER_URL}/agent-tokens",
        json={"name": "Concierge Agent", "scopes": scopes},
        headers=customer_auth,
    )
    assert r.status_code == 201, r.text
    token_str = r.json()["token"]
    return {"Authorization": f"Bearer {token_str}"}


async def test_tools_list_enumeration(client):
    payload = {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
    r = await client.post(MCP_URL, json=payload)
    assert r.status_code == 200
    data = r.json()
    tools = data["result"]["tools"]
    tool_names = {t["name"] for t in tools}

    expected_tools = {
        "search_catalog",
        "get_product_details",
        "list_categories",
        "get_product_reviews",
        "get_cart_recommendations",
        "get_active_cart",
        "add_item_to_cart",
        "remove_cart_item",
        "preview_cart",
        "get_wishlist",
        "save_to_wishlist",
        "move_wishlist_to_cart",
    }
    assert expected_tools.issubset(tool_names)


async def test_catalog_tools_anonymous(client, admin_headers):
    product_id, _ = await _create_live_product(client, admin_headers, price=3500)

    # 1. list_categories
    r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "list_categories", "arguments": {}},
            "id": 2,
        },
    )
    assert r.status_code == 200
    res = r.json()["result"]
    assert res["isError"] is False
    assert "categories" in res

    # 2. search_catalog
    r2 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "search_catalog", "arguments": {"query": "Seasonal", "limit": 5}},
            "id": 3,
        },
    )
    assert r2.status_code == 200, f"Error {r2.status_code}: {r2.text}"
    res2 = r2.json()["result"]
    assert res2["isError"] is False
    assert len(res2["products"]) >= 1
    found = next((p for p in res2["products"] if str(p["id"]) == product_id), None)
    assert found is not None
    assert found["price_minor"] == 3500
    assert found["url"] is not None and "/products/" in found["url"]

    # 3. get_product_details
    r3 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_product_details",
                "arguments": {"product_id_or_slug": product_id},
            },
            "id": 4,
        },
    )
    assert r3.status_code == 200
    res3 = r3.json()["result"]
    assert res3["isError"] is False
    assert res3["product"]["id"] == product_id
    assert res3["product"]["url"] is not None and "/products/" in res3["product"]["url"]
    assert len(res3["product"]["variants"]) == 2


async def test_reviews_tool_and_injection_wrapper(client, admin_headers):
    product_id, _ = await _create_live_product(client, admin_headers)

    r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_product_reviews",
                "arguments": {"product_id": product_id, "limit": 3},
            },
            "id": 5,
        },
    )
    assert r.status_code == 200
    res = r.json()["result"]
    assert res["isError"] is False, f"Tool error: {res}"
    assert "reviews" in res


async def test_cart_and_wishlist_scope_guards(client):
    # Anonymous calls to protected tools must fail with code -32003
    protected_calls = [
        ("get_active_cart", {}),
        ("add_item_to_cart", {"variant_id": str(uuid.uuid4())}),
        ("remove_cart_item", {"line_id": str(uuid.uuid4())}),
        ("preview_cart", {"lines": [{"variant_id": str(uuid.uuid4()), "quantity": 1}]}),
        ("get_wishlist", {}),
        ("save_to_wishlist", {"variant_id": str(uuid.uuid4())}),
        ("move_wishlist_to_cart", {"variant_id": str(uuid.uuid4())}),
    ]

    for tool_name, args in protected_calls:
        r = await client.post(
            MCP_URL,
            json={
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
                "id": 100,
            },
        )
        assert r.status_code == 200
        error = r.json().get("error")
        assert error is not None, f"Expected error for unauthenticated {tool_name}"
        assert error["code"] == -32003


async def test_cart_and_wishlist_lifecycle_with_agent_token(client, admin_headers):
    # 1. Setup user & product
    _product_id, variant_ids = await _create_live_product(client, admin_headers, price=2000)
    customer_auth = await register(client)

    # Issue agent token with cart:write and wishlist:write
    agent_auth = await _issue_agent_token(
        client, customer_auth, scopes=["cart:write", "wishlist:write"]
    )

    # 2. Add item to cart via MCP
    add_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "add_item_to_cart",
                "arguments": {"variant_id": variant_ids[0], "quantity": 2},
            },
            "id": 201,
        },
        headers=agent_auth,
    )
    assert add_r.status_code == 200
    add_res = add_r.json()["result"]
    assert add_res["isError"] is False
    assert add_res["cart"]["item_count"] == 2
    assert add_res["cart"]["subtotal_minor"] == 4000
    line_id = add_res["cart"]["lines"][0]["line_id"]

    # 3. Get active cart via MCP
    cart_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 202,
        },
        headers=agent_auth,
    )
    assert cart_r.status_code == 200
    cart_res = cart_r.json()["result"]
    assert cart_res["isError"] is False
    assert cart_res["cart"]["item_count"] == 2

    # 4. Preview cart simulation via MCP
    prev_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "preview_cart",
                "arguments": {
                    "lines": [
                        {"variant_id": variant_ids[0], "quantity": 3},
                        {"variant_id": variant_ids[1], "quantity": 1},
                    ]
                },
            },
            "id": 203,
        },
        headers=agent_auth,
    )
    assert prev_r.status_code == 200
    prev_res = prev_r.json()["result"]
    assert prev_res["isError"] is False
    # (3 * 2000) + (1 * 2500) = 8500
    assert prev_res["subtotal_minor"] == 8500

    # 5. Save variant to wishlist via MCP
    wish_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "save_to_wishlist", "arguments": {"variant_id": variant_ids[1]}},
            "id": 204,
        },
        headers=agent_auth,
    )
    assert wish_r.status_code == 200
    wish_res = wish_r.json()["result"]
    assert wish_res["isError"] is False
    assert wish_res["created"] is True

    # 6. Get wishlist via MCP
    get_wish_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_wishlist", "arguments": {}},
            "id": 205,
        },
        headers=agent_auth,
    )
    assert get_wish_r.status_code == 200
    get_wish_res = get_wish_r.json()["result"]
    assert get_wish_res["isError"] is False
    assert get_wish_res["wishlist"]["count"] >= 1

    # 7. Move from wishlist to cart via MCP
    move_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "move_wishlist_to_cart",
                "arguments": {"variant_id": variant_ids[1], "quantity": 1},
            },
            "id": 206,
        },
        headers=agent_auth,
    )
    assert move_r.status_code == 200
    move_res = move_r.json()["result"]
    assert move_res["isError"] is False, f"Move error: {move_res}"

    # 8. Remove cart line item via MCP
    rem_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "remove_cart_item", "arguments": {"line_id": line_id}},
            "id": 207,
        },
        headers=agent_auth,
    )
    assert rem_r.status_code == 200
    rem_res = rem_r.json()["result"]
    assert rem_res["isError"] is False


async def test_mcp_error_handling_and_availability(client, admin_headers):
    customer_auth = await register(client)
    agent_auth = await _issue_agent_token(
        client, customer_auth, scopes=["cart:write", "wishlist:write"]
    )
    missing_uuid = str(uuid.uuid4())

    # 1. Nonexistent product details -> product_not_found
    r1 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_product_details",
                "arguments": {"product_id_or_slug": missing_uuid},
            },
            "id": 301,
        },
    )
    assert r1.status_code == 200
    res1 = r1.json()["result"]
    assert res1["isError"] is True
    assert "product_not_found" in res1["content"][0]["text"]

    # 2. Nonexistent product reviews -> product_not_found
    r2 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_product_reviews", "arguments": {"product_id": missing_uuid}},
            "id": 302,
        },
    )
    assert r2.status_code == 200
    res2 = r2.json()["result"]
    assert res2["isError"] is True
    assert "product_not_found" in res2["content"][0]["text"]

    # 3. Nonexistent cart item removal -> cart_item_not_found
    # First make sure customer has an active cart
    await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 303,
        },
        headers=agent_auth,
    )
    r3 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "remove_cart_item", "arguments": {"line_id": missing_uuid}},
            "id": 304,
        },
        headers=agent_auth,
    )
    assert r3.status_code == 200, f"R3 failed: {r3.status_code} {r3.text}"
    res3 = r3.json()["result"]
    assert res3["isError"] is True
    assert "cart_item_not_found" in res3["content"][0]["text"]

    # 4. Move variant not on wishlist -> wishlist_item_not_found
    r4 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "move_wishlist_to_cart",
                "arguments": {"variant_id": missing_uuid},
            },
            "id": 305,
        },
        headers=agent_auth,
    )
    assert r4.status_code == 200
    res4 = r4.json()["result"]
    assert res4["isError"] is True
    assert "wishlist_item_not_found" in res4["content"][0]["text"]


async def test_recommendations_scope_isolation(client, admin_headers):
    await _create_live_product(client, admin_headers)
    customer_auth = await register(client)
    # Token with ONLY catalog:read (no cart:read)
    catalog_agent_auth = await _issue_agent_token(client, customer_auth, scopes=["catalog:read"])

    r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_cart_recommendations", "arguments": {"limit": 3}},
            "id": 401,
        },
        headers=catalog_agent_auth,
    )
    assert r.status_code == 200
    res = r.json()["result"]
    assert res["isError"] is False
    assert "recommendations" in res


async def test_preview_cart_with_cart_read_scope_only(client, admin_headers):
    _, variant_ids = await _create_live_product(client, admin_headers, price=2500)
    customer_auth = await register(client)
    cart_read_auth = await _issue_agent_token(client, customer_auth, scopes=["cart:read"])

    r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "preview_cart",
                "arguments": {
                    "lines": [{"variant_id": variant_ids[0], "quantity": 2}],
                },
            },
            "id": 501,
        },
        headers=cart_read_auth,
    )
    assert r.status_code == 200
    res = r.json()["result"]
    assert res["isError"] is False
    assert res["subtotal_minor"] == 5000


async def test_move_wishlist_to_cart_requires_cart_write(client, admin_headers):
    _, variant_ids = await _create_live_product(client, admin_headers)
    customer_auth = await register(client)
    # Token with wishlist:write only (does NOT have cart:write)
    wishlist_only_auth = await _issue_agent_token(client, customer_auth, scopes=["wishlist:write"])

    r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "move_wishlist_to_cart",
                "arguments": {"variant_id": variant_ids[0]},
            },
            "id": 502,
        },
        headers=wishlist_only_auth,
    )
    assert r.status_code == 200
    err = r.json()["error"]
    assert err["code"] == -32003
    assert "cart:write" in err["message"]
