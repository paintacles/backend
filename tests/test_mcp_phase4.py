"""Tests for Phase 4 MCP: Delegated Payments, Spend Caps, Post-Purchase, Resources & Prompts."""

import uuid

from tests.support import make_order, pay_body, register

MCP_URL = "/api/v1/mcp"
CUSTOMER_URL = "/api/v1/customers"


async def _issue_agent_token(
    client,
    customer_auth,
    scopes,
    max_spend_per_order_minor=None,
    max_lifetime_spend_minor=None,
):
    payload = {"name": "Phase 4 Payment Agent", "scopes": scopes}
    if max_spend_per_order_minor is not None:
        payload["max_spend_per_order_minor"] = max_spend_per_order_minor
    if max_lifetime_spend_minor is not None:
        payload["max_lifetime_spend_minor"] = max_lifetime_spend_minor

    r = await client.post(
        f"{CUSTOMER_URL}/agent-tokens",
        json=payload,
        headers=customer_auth,
    )
    assert r.status_code == 201, r.text
    token_str = r.json()["token"]
    return {"Authorization": f"Bearer {token_str}"}


async def test_phase4_tool_resource_and_prompt_enumeration(client):
    # 1. tools/list
    r = await client.post(MCP_URL, json={"jsonrpc": "2.0", "method": "tools/list", "id": 1})
    assert r.status_code == 200
    tool_names = {t["name"] for t in r.json()["result"]["tools"]}
    phase4_tools = {
        "pay_with_saved_card",
        "get_payment_approval_link",
        "get_order_status",
        "cancel_pending_order",
    }
    assert phase4_tools.issubset(tool_names)

    # 2. resources/list
    res_r = await client.post(MCP_URL, json={"jsonrpc": "2.0", "method": "resources/list", "id": 2})
    assert res_r.status_code == 200
    resource_uris = {r["uri"] for r in res_r.json()["result"]["resources"]}
    expected_resources = {
        "paintacles://catalog/categories",
        "paintacles://cart/active",
        "paintacles://orders/latest",
    }
    assert expected_resources.issubset(resource_uris)

    # 3. prompts/list
    prompt_r = await client.post(
        MCP_URL, json={"jsonrpc": "2.0", "method": "prompts/list", "id": 3}
    )
    assert prompt_r.status_code == 200
    prompt_names = {p["name"] for p in prompt_r.json()["result"]["prompts"]}
    expected_prompts = {"recommend_gift", "size_and_fit_advisor"}
    assert expected_prompts.issubset(prompt_names)


async def test_phase4_prompts_and_resources_read(client, admin_headers):
    # 1. prompts/get for recommend_gift
    p1_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "prompts/get",
            "params": {
                "name": "recommend_gift",
                "arguments": {"recipient": "Mom", "occasion": "Birthday", "budget_usd": "60"},
            },
            "id": 11,
        },
    )
    assert p1_r.status_code == 200
    p1_data = p1_r.json()["result"]
    assert "messages" in p1_data
    assert "Mom" in p1_data["messages"][0]["content"]["text"]

    # 2. prompts/get for size_and_fit_advisor (valid)
    p2_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "prompts/get",
            "params": {
                "name": "size_and_fit_advisor",
                "arguments": {"product_title": "Classic Cotton Tee", "preferred_fit": "relaxed"},
            },
            "id": 12,
        },
    )
    assert p2_r.status_code == 200
    p2_data = p2_r.json()["result"]
    assert "Classic Cotton Tee" in p2_data["messages"][0]["content"]["text"]

    # 3. prompts/get for size_and_fit_advisor missing required product_title
    p2_fail_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "prompts/get",
            "params": {
                "name": "size_and_fit_advisor",
                "arguments": {"preferred_fit": "relaxed"},
            },
            "id": 13,
        },
    )
    assert p2_fail_r.status_code == 200
    assert p2_fail_r.json().get("error")["code"] == -32602
    assert "product_title" in p2_fail_r.json()["error"]["message"]

    # 4. resources/read for categories
    cat_res_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "resources/read",
            "params": {"uri": "paintacles://catalog/categories"},
            "id": 14,
        },
    )
    assert cat_res_r.status_code == 200
    res_contents = cat_res_r.json()["result"]["contents"]
    assert len(res_contents) == 1
    assert res_contents[0]["uri"] == "paintacles://catalog/categories"

    # 5. resources/read for invalid order UUID (parenthesized error handling test)
    customer_auth = await register(client)
    agent_auth = await _issue_agent_token(client, customer_auth, scopes=["orders:read"])
    bad_order_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "resources/read",
            "params": {"uri": "paintacles://orders/not-a-valid-uuid"},
            "id": 15,
        },
        headers=agent_auth,
    )
    assert bad_order_r.status_code == 200
    assert bad_order_r.json().get("error") is not None
    assert bad_order_r.json()["error"]["code"] == -32000
    assert "order_not_found" in bad_order_r.json()["error"]["message"]


async def test_phase4_scope_guards(client):
    # Unauthenticated requests to private tools must fail with code -32003
    protected_calls = [
        ("pay_with_saved_card", {"order_id": str(uuid.uuid4())}),
        ("get_payment_approval_link", {"order_id": str(uuid.uuid4())}),
        ("get_order_status", {}),
        ("cancel_pending_order", {"order_id": str(uuid.uuid4())}),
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


async def test_delegated_payments_spend_caps_and_approval_link(client, admin_headers):
    # 1. Setup customer and save a card via an initial order
    customer_auth = await register(client)
    order1 = await make_order(client, customer_auth, admin_headers)
    pay_r = await client.post(
        f"/api/v1/payments/orders/{order1['id']}/pay",
        json=pay_body(save_card=True),
        headers=customer_auth,
    )
    assert pay_r.status_code == 201

    # Verify saved card exists
    cards_r = await client.get("/api/v1/billing/cards", headers=customer_auth)
    assert cards_r.json()["total"] >= 1

    # 2. Make second order (order2 is in pending_payment status)
    order2 = await make_order(client, customer_auth, admin_headers)
    order2_id = order2["id"]
    order2_total = order2["total_minor"]

    # 3. Issue agent token with restrictive per-order spend cap
    agent_restricted_auth = await _issue_agent_token(
        client,
        customer_auth,
        scopes=["checkout:pay"],
        max_spend_per_order_minor=50,  # Far below order total
    )

    # 4. Attempt pay_with_saved_card: must fail with spend_cap_exceeded
    cap_fail_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "pay_with_saved_card",
                "arguments": {"order_id": order2_id},
            },
            "id": 201,
        },
        headers=agent_restricted_auth,
    )
    assert cap_fail_r.status_code == 200
    cap_res = cap_fail_r.json()["result"]
    assert cap_res["isError"] is True
    assert "spend_cap_exceeded" in cap_res["content"][0]["text"]

    # 5. Fallback: get_payment_approval_link
    link_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_payment_approval_link",
                "arguments": {"order_id": order2_id},
            },
            "id": 202,
        },
        headers=agent_restricted_auth,
    )
    assert link_r.status_code == 200
    link_res = link_r.json()["result"]
    assert link_res["isError"] is False
    assert link_res["approval"]["checkout_url"] == f"/checkout/pay?order_id={order2_id}"

    # 6. Issue authorized agent token with sufficient budget
    agent_full_auth = await _issue_agent_token(
        client,
        customer_auth,
        scopes=["checkout:pay"],
        max_spend_per_order_minor=100000,
        max_lifetime_spend_minor=200000,
    )

    # 7. Authorize payment via pay_with_saved_card
    pay_mcp_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "pay_with_saved_card",
                "arguments": {"order_id": order2_id},
            },
            "id": 203,
        },
        headers=agent_full_auth,
    )
    assert pay_mcp_r.status_code == 200
    pay_res = pay_mcp_r.json()["result"]
    assert pay_res["isError"] is False
    assert pay_res["payment"]["status"] == "paid"
    assert pay_res["payment"]["total_minor"] == order2_total

    # 8. Verify order status is updated to paid
    o_check = await client.get(f"/api/v1/orders/{order2_id}", headers=customer_auth)
    assert o_check.json()["status"] == "paid"

    # 9. Test lifetime spend cap exhaustion on agent token
    order3 = await make_order(client, customer_auth, admin_headers)
    agent_capped_auth = await _issue_agent_token(
        client,
        customer_auth,
        scopes=["checkout:pay"],
        max_lifetime_spend_minor=order3["total_minor"],
    )
    # First payment consumes full lifetime budget
    p3_1 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "pay_with_saved_card",
                "arguments": {"order_id": order3["id"]},
            },
            "id": 204,
        },
        headers=agent_capped_auth,
    )
    assert p3_1.status_code == 200
    assert p3_1.json()["result"]["isError"] is False

    # Second payment exceeds lifetime budget and is blocked
    order4 = await make_order(client, customer_auth, admin_headers)
    p3_2 = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "pay_with_saved_card",
                "arguments": {"order_id": order4["id"]},
            },
            "id": 205,
        },
        headers=agent_capped_auth,
    )
    assert p3_2.status_code == 200
    res_capped = p3_2.json()["result"]
    assert res_capped["isError"] is True
    assert "lifetime_spend_cap_exceeded" in res_capped["content"][0]["text"]


async def test_order_status_and_cancellation_lifecycle(client, admin_headers):
    customer_auth = await register(client)
    agent_auth = await _issue_agent_token(
        client, customer_auth, scopes=["orders:read", "orders:cancel"]
    )

    # 1. Place order (unpaid)
    order = await make_order(client, customer_auth, admin_headers)
    order_id = order["id"]

    # 2. get_order_status via MCP
    status_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_order_status",
                "arguments": {"order_id": order_id},
            },
            "id": 301,
        },
        headers=agent_auth,
    )
    assert status_r.status_code == 200
    status_res = status_r.json()["result"]
    assert status_res["isError"] is False
    assert status_res["order"]["order_id"] == order_id
    assert status_res["order"]["status"] == "pending_payment"

    # 3. cancel_pending_order via MCP
    cancel_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "cancel_pending_order",
                "arguments": {"order_id": order_id, "reason": "Customer change of mind"},
            },
            "id": 302,
        },
        headers=agent_auth,
    )
    assert cancel_r.status_code == 200
    cancel_res = cancel_r.json()["result"]
    assert cancel_res["isError"] is False
    assert cancel_res["cancellation"]["status"] == "cancelled"
    assert cancel_res["cancellation"]["was_paid"] is False

    # 4. Verify order is now cancelled in database and cancellation reason was recorded in ledger
    o_after = await client.get(f"/api/v1/orders/{order_id}", headers=customer_auth)
    assert o_after.json()["status"] == "cancelled"

    o_admin = await client.get(f"/api/v1/admin/orders/{order_id}", headers=admin_headers)
    assert o_admin.status_code == 200
    adjustment_events = [
        e for e in o_admin.json()["events"] if e["kind"] == "adjustment" and e.get("meta")
    ]
    assert any(
        e["meta"].get("cancel_reason") == "Customer change of mind" for e in adjustment_events
    )

    # 5. Test cancellation of a PAID order (automatic full refund)
    order_paid = await make_order(client, customer_auth, admin_headers)
    order_paid_id = order_paid["id"]
    pay_r = await client.post(
        f"/api/v1/payments/orders/{order_paid_id}/pay",
        json=pay_body(),
        headers=customer_auth,
    )
    assert pay_r.status_code == 201

    cancel_paid_r = await client.post(
        MCP_URL,
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "cancel_pending_order",
                "arguments": {"order_id": order_paid_id, "reason": "Accidental order"},
            },
            "id": 303,
        },
        headers=agent_auth,
    )
    assert cancel_paid_r.status_code == 200
    cancel_paid_res = cancel_paid_r.json()["result"]
    assert cancel_paid_res["isError"] is False
    assert cancel_paid_res["cancellation"]["status"] == "cancelled"
    assert cancel_paid_res["cancellation"]["was_paid"] is True
    assert cancel_paid_res["cancellation"]["refund_initiated"] is True
    assert "full refund has been initiated" in cancel_paid_res["content"][0]["text"]
