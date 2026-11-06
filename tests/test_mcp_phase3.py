"""Tests for Phase 3 MCP tools: Addresses, Quotes, Promotions, Gifts, and Guarded Checkout."""

import uuid
from datetime import UTC, datetime, timedelta

from domains.catalog.models import Variant
from tests.support import map_variant, register

MCP_URL = "/api/v1/mcp"
CATALOG_URL = "/api/v1/catalog"
CUSTOMER_URL = "/api/v1/customers"
PROMO_ADMIN_URL = "/api/v1/admin/promotions"


async def _create_live_product(client, admin_headers, price=3000):
    key = uuid.uuid4().hex[:8]
    r = await client.post(
        f"{CATALOG_URL}/products",
        json={
            "slug": f"mcp-p3-tee-{key}",
            "title": "Paintacles Phase 3 Tee",
            "description": "High quality cotton tee for MCP phase 3 testing.",
            "variants": [
                {"sku": f"MCP3-{key}-M", "title": "Medium", "price_minor": price, "position": 0},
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
        json={"name": "Phase 3 Checkout Agent", "scopes": scopes},
        headers=customer_auth,
    )
    assert r.status_code == 201, r.text
    token_str = r.json()["token"]
    return {"Authorization": f"Bearer {token_str}"}


async def _add_customer_address(client, customer_auth):
    r = await client.post(
        f"{CUSTOMER_URL}/me/addresses",
        json={
            "first_name": "Jane",
            "last_name": "Doe",
            "line1": "100 Innovation Way",
            "city": "Austin",
            "province": "TX",
            "postal_code": "78701",
            "country": "US",
            "is_default": True,
        },
        headers=customer_auth,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _create_and_activate_promotion(client, admin_headers, code="P3DISCOUNT"):
    now = datetime.now(UTC)
    r = await client.post(
        PROMO_ADMIN_URL,
        json={
            "name": f"Promo {code}",
            "title": f"Promo {code}",
            "code": code,
            "audience": "public",
            "kind": "percent",
            "percent_bp": 1000,  # 10% discount
            "scope": "order",
            "starts_at": (now - timedelta(minutes=5)).isoformat(),
            "ends_at": (now + timedelta(days=14)).isoformat(),
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    promo_id = r.json()["id"]

    act_r = await client.post(f"{PROMO_ADMIN_URL}/{promo_id}/activate", headers=admin_headers)
    assert act_r.status_code == 200, act_r.text
    return promo_id


async def test_phase3_tools_list_enumeration(client):
    payload = {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
    r = await client.post(MCP_URL, json=payload)
    assert r.status_code == 200
    data = r.json()
    tool_names = {t["name"] for t in data["result"]["tools"]}

    phase3_tools = {
        "get_customer_addresses",
        "quote_checkout",
        "apply_promo_code",
        "remove_promo_code",
        "configure_gift",
        "place_order",
    }
    assert phase3_tools.issubset(tool_names)


async def test_phase3_scope_guards(client):
    # Unauthenticated requests to private tools must fail with code -32003
    protected_calls = [
        ("get_customer_addresses", {}),
        ("quote_checkout", {}),
        ("apply_promo_code", {"code": "TEST"}),
        ("remove_promo_code", {}),
        ("configure_gift", {"is_gift": True}),
        ("place_order", {"expected_total_minor": 1000}),
    ]

    for tool_name, args in protected_calls:
        r = await client.post(
            MCP_URL,
            json={
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
                "id": 101,
            },
        )
        assert r.status_code == 200
        error = r.json().get("error")
        assert error is not None, f"Expected scope refusal for {tool_name}"
        assert error["code"] == -32003


async def test_addresses_and_gift_configuration(client, admin_headers):
    customer_auth = await register(client)
    address_id = await _add_customer_address(client, customer_auth)

    # Issue token with addresses:read and cart:write
    agent_auth = await _issue_agent_token(
        client, customer_auth, scopes=["addresses:read", "cart:write"]
    )

    # 1. get_customer_addresses via MCP
    addr_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_customer_addresses", "arguments": {}},
            "id": 201,
        },
        headers=agent_auth,
    )
    assert addr_r.status_code == 200
    addr_res = addr_r.json()["result"]
    assert addr_res["isError"] is False
    assert len(addr_res["addresses"]) >= 1
    found = next((a for a in addr_res["addresses"] if a["id"] == address_id), None)
    assert found is not None
    assert found["is_default"] is True
    assert found["city"] == "Austin"

    # 2. configure_gift via MCP
    gift_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "configure_gift",
                "arguments": {
                    "is_gift": True,
                    "message": "Happy Birthday to a wonderful friend!",
                    "recipient_name": "Charlie",
                    "recipient_email": "charlie@example.com",
                },
            },
            "id": 202,
        },
        headers=agent_auth,
    )
    assert gift_r.status_code == 200
    gift_res = gift_r.json()["result"]
    assert gift_res["isError"] is False
    assert gift_res["is_gift"] is True
    assert gift_res["recipient_name"] == "Charlie"


async def test_quoting_promotions_and_checkout_lifecycle(client, admin_headers, db):
    # 1. Setup product, customer, address, and promotion
    _, variant_ids = await _create_live_product(client, admin_headers, price=4000)
    variant = await db.get(Variant, uuid.UUID(variant_ids[0]))
    attrs = dict(variant.attributes or {})
    attrs["cost_minor"] = 1500
    variant.attributes = attrs
    await db.commit()

    customer_auth = await register(client)
    await _add_customer_address(client, customer_auth)
    promo_code = f"SALE{uuid.uuid4().hex[:4].upper()}"
    await _create_and_activate_promotion(client, admin_headers, code=promo_code)

    # Issue token with checkout:create (auto-expands to cart:write, quotes:read, addresses:read)
    agent_auth = await _issue_agent_token(client, customer_auth, scopes=["checkout:create"])

    # 2. Add product variant to active cart
    add_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "add_item_to_cart",
                "arguments": {"variant_id": variant_ids[0], "quantity": 1},
            },
            "id": 301,
        },
        headers=agent_auth,
    )
    assert add_r.status_code == 200
    assert add_r.json()["result"]["isError"] is False

    # 3. Quote checkout prior to promo code
    quote_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "quote_checkout", "arguments": {}},
            "id": 302,
        },
        headers=agent_auth,
    )
    assert quote_r.status_code == 200
    q_res = quote_r.json()["result"]
    assert q_res["isError"] is False
    quote_data = q_res["quote"]
    assert quote_data["subtotal_minor"] == 4000
    initial_total = quote_data["total_minor"]
    assert initial_total >= 4000

    # 4. Apply promotional discount code
    promo_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "apply_promo_code", "arguments": {"code": promo_code}},
            "id": 303,
        },
        headers=agent_auth,
    )
    assert promo_r.status_code == 200
    p_res = promo_r.json()["result"]
    assert p_res["isError"] is False
    assert p_res["discount_minor"] == 400  # 10% of 4000

    # 5. Quote checkout with discount applied
    discounted_quote_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "quote_checkout", "arguments": {}},
            "id": 304,
        },
        headers=agent_auth,
    )
    assert discounted_quote_r.status_code == 200
    discounted_quote = discounted_quote_r.json()["result"]["quote"]
    assert discounted_quote["discount_minor"] == 400
    discounted_total = discounted_quote["total_minor"]
    assert discounted_total == initial_total - 400

    # 6. Guarded order placement: test price guard rejection
    mismatched_order_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {"expected_total_minor": 99999},  # Wrong total
            },
            "id": 305,
        },
        headers=agent_auth,
    )
    assert mismatched_order_r.status_code == 200
    mismatch_res = mismatched_order_r.json()["result"]
    assert mismatch_res["isError"] is True
    assert mismatch_res["error_code"] == "price_changed"
    assert mismatch_res["current_total_minor"] == discounted_total

    # 7. Guarded order placement: commit order with matching expected total and idempotency key
    idempotency_key = str(uuid.uuid4())
    place_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {
                    "expected_total_minor": discounted_total,
                    "idempotency_key": idempotency_key,
                },
            },
            "id": 306,
        },
        headers=agent_auth,
    )
    assert place_r.status_code == 200
    order_res = place_r.json()["result"]
    assert order_res["isError"] is False
    order_data = order_res["order"]
    assert order_data["status"] == "pending_payment"
    assert order_data["total_minor"] == discounted_total
    assert order_data["created"] is True
    order_id = order_data["order_id"]

    # 8. Idempotent replay: sending identical payload and idempotency key must not create duplicate order
    replay_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {
                    "expected_total_minor": discounted_total,
                    "idempotency_key": idempotency_key,
                },
            },
            "id": 307,
        },
        headers=agent_auth,
    )
    assert replay_r.status_code == 200
    replay_data = replay_r.json()["result"]["order"]
    assert replay_data["order_id"] == order_id
    assert replay_data["created"] is False


async def test_phase3_edge_cases_and_error_envelopes(client):
    customer_auth = await register(client)
    await _add_customer_address(client, customer_auth)
    agent_auth = await _issue_agent_token(
        client,
        customer_auth,
        scopes=["quotes:read", "cart:write", "checkout:create", "addresses:read"],
    )

    # 1. apply_promo_code with None code
    promo_none_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "apply_promo_code", "arguments": {"code": None}},
            "id": 401,
        },
        headers=agent_auth,
    )
    assert promo_none_r.status_code == 200
    res = promo_none_r.json()["result"]
    assert res["isError"] is True
    assert "invalid_parameter" in res["content"][0]["text"]

    # 2. quote_checkout with invalid destination country
    quote_inv_dest_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "quote_checkout",
                "arguments": {"destination": {"country": "INVALID_COUNTRY"}},
            },
            "id": 402,
        },
        headers=agent_auth,
    )
    assert quote_inv_dest_r.status_code == 200
    res = quote_inv_dest_r.json()["result"]
    assert res["isError"] is True
    assert "invalid_destination" in res["content"][0]["text"]

    # 3. quote_checkout with non-existent cart_id
    quote_inv_cart_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "quote_checkout",
                "arguments": {
                    "cart_id": str(uuid.uuid4()),
                    "destination": {"country": "US", "postal_code": "90210"},
                },
            },
            "id": 403,
        },
        headers=agent_auth,
    )
    assert quote_inv_cart_r.status_code == 200
    res = quote_inv_cart_r.json()["result"]
    assert res["isError"] is True
    assert "cart_not_found" in res["content"][0]["text"]

    # 4. place_order with idempotency_key > 128 characters
    long_key = "k" * 129
    place_long_key_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {
                    "expected_total_minor": 1000,
                    "idempotency_key": long_key,
                },
            },
            "id": 404,
        },
        headers=agent_auth,
    )
    assert place_long_key_r.status_code == 200
    res = place_long_key_r.json()["result"]
    assert res["isError"] is True
    assert "invalid_parameter" in res["content"][0]["text"]

    # 5. place_order with non-existent cart_id
    place_inv_cart_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {
                    "expected_total_minor": 1000,
                    "cart_id": str(uuid.uuid4()),
                },
            },
            "id": 405,
        },
        headers=agent_auth,
    )
    assert place_inv_cart_r.status_code == 200
    res = place_inv_cart_r.json()["result"]
    assert res["isError"] is True
    assert "cart_not_found" in res["content"][0]["text"]


async def test_place_order_enforces_spend_cap(client):
    customer_auth = await register(client)
    r = await client.post(
        f"{CUSTOMER_URL}/agent-tokens",
        json={
            "name": "Capped Checkout Agent",
            "scopes": ["checkout:create"],
            "max_spend_per_order_minor": 5000,
            "max_lifetime_spend_minor": 10000,
        },
        headers=customer_auth,
    )
    assert r.status_code == 201
    token_str = r.json()["token"]
    agent_auth = {"Authorization": f"Bearer {token_str}"}

    # Order exceeds per-order spend cap (6000 > 5000)
    place_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {
                    "expected_total_minor": 6000,
                    "cart_id": str(uuid.uuid4()),
                },
            },
            "id": 601,
        },
        headers=agent_auth,
    )
    assert place_r.status_code == 200
    res = place_r.json()["result"]
    assert res["isError"] is True
    assert "spend_cap_exceeded" in res["content"][0]["text"]
    assert "spending limit" in res["content"][0]["text"]
