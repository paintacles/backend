"""Tests for Agent token issuance, scope dependency expansion, and revocation."""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from core.security import AgentScope, expand_scopes
from domains.account import service as account_service
from domains.customers.models import AgentToken, Customer

C = "/api/v1/customers"


def _customer_payload():
    return {
        "email": f"agent-owner-{uuid.uuid4().hex[:8]}@example.com",
        "password": "correct-horse-battery-12",
        "phone": "+2348031234567",
        "first_name": "Ada",
        "last_name": "Lovelace",
    }


async def _register(client):
    r = await client.post(f"{C}/register", json=_customer_payload())
    assert r.status_code == 201, r.text
    return r.json(), {"Authorization": f"Bearer {r.json()['token']}"}


def test_scope_dependency_expansion():
    # checkout:pay must expand to include all base scopes
    expanded = expand_scopes([AgentScope.CHECKOUT_PAY])
    assert AgentScope.CHECKOUT_PAY.value in expanded
    assert AgentScope.CHECKOUT_CREATE.value in expanded
    assert AgentScope.ADDRESSES_READ.value in expanded
    assert AgentScope.QUOTES_READ.value in expanded
    assert AgentScope.CART_WRITE.value in expanded
    assert AgentScope.CART_READ.value in expanded
    assert AgentScope.CATALOG_READ.value in expanded

    # cart:write must expand to cart:read and catalog:read
    cart_expanded = expand_scopes([AgentScope.CART_WRITE])
    assert AgentScope.CART_WRITE.value in cart_expanded
    assert AgentScope.CART_READ.value in cart_expanded
    assert AgentScope.CATALOG_READ.value in cart_expanded
    assert AgentScope.CHECKOUT_CREATE.value not in cart_expanded


async def test_agent_token_lifecycle(client):
    _, auth = await _register(client)

    # 1. Create a scoped agent token
    create_payload = {
        "name": "Shopping Assistant",
        "scopes": ["checkout:pay"],
        "max_spend_per_order_minor": 5000,
        "max_lifetime_spend_minor": 15000,
        "expires_in_days": 30,
    }
    r = await client.post(f"{C}/agent-tokens", json=create_payload, headers=auth)
    assert r.status_code == 201, r.text
    data = r.json()

    assert data["name"] == "Shopping Assistant"
    assert data["token"].startswith("pnt_agent_")
    assert data["token_prefix"].startswith("pnt_")
    assert data["max_spend_per_order_minor"] == 5000
    assert data["max_lifetime_spend_minor"] == 15000
    assert data["spent_so_far_minor"] == 0
    assert data["expires_at"] is not None
    # Scopes were auto-expanded
    assert "checkout:create" in data["scopes"]
    assert "cart:read" in data["scopes"]
    token_id = data["id"]

    # 2. List agent tokens
    list_r = await client.get(f"{C}/agent-tokens", headers=auth)
    assert list_r.status_code == 200
    tokens = list_r.json()
    assert len(tokens) >= 1
    found = next((t for t in tokens if t["id"] == token_id), None)
    assert found is not None
    assert "token" not in found  # Plaintext token is NEVER returned in listing
    assert found["token_prefix"] == data["token_prefix"]
    assert found["revoked_at"] is None

    # 3. Revoke agent token
    del_r = await client.delete(f"{C}/agent-tokens/{token_id}", headers=auth)
    assert del_r.status_code == 204

    # 4. Listing now reflects revoked_at
    list_r2 = await client.get(f"{C}/agent-tokens", headers=auth)
    tokens2 = list_r2.json()
    revoked_token = next(t for t in tokens2 if t["id"] == token_id)
    assert revoked_token["revoked_at"] is not None

    # 5. Revoking again returns 404
    del_r2 = await client.delete(f"{C}/agent-tokens/{token_id}", headers=auth)
    assert del_r2.status_code == 404


async def test_agent_token_invalid_scope_rejected(client):
    _, auth = await _register(client)
    r = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Bad Scope Agent", "scopes": ["invalid:nonexistent:scope"]},
        headers=auth,
    )
    assert r.status_code == 422


async def test_agent_token_spend_limit_bounds_rejected(client):
    _, auth = await _register(client)
    # per-order spend exceeds lifetime spend cap
    r = await client.post(
        f"{C}/agent-tokens",
        json={
            "name": "Invalid Spend Agent",
            "scopes": ["catalog:read"],
            "max_spend_per_order_minor": 10000,
            "max_lifetime_spend_minor": 5000,
        },
        headers=auth,
    )
    assert r.status_code == 422


async def test_agent_token_rejected_on_deleted_or_locked_customer(client, db):
    cust_data, auth = await _register(client)
    r = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Lock Test Agent", "scopes": ["catalog:read", "cart:read"]},
        headers=auth,
    )
    assert r.status_code == 201
    token_str = r.json()["token"]
    agent_headers = {"Authorization": f"Bearer {token_str}"}

    # 1. Normal call works
    res = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 1,
        },
        headers=agent_headers,
    )
    assert res.status_code == 200

    # 2. Lock customer account
    cust_id = uuid.UUID(cust_data["customer"]["id"])
    await db.execute(
        update(Customer)
        .where(Customer.id == cust_id)
        .values(locked_until=datetime.now(UTC) + timedelta(minutes=30))
    )
    await db.commit()

    lock_res = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 2,
        },
        headers=agent_headers,
    )
    assert lock_res.status_code == 403
    assert lock_res.json()["error"]["code"] == "account_locked"

    # 3. Soft-delete customer account
    await db.execute(
        update(Customer)
        .where(Customer.id == cust_id)
        .values(deleted_at=datetime.now(UTC), locked_until=None)
    )
    await db.commit()

    del_res = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 3,
        },
        headers=agent_headers,
    )
    assert del_res.status_code == 401
    assert del_res.json()["error"]["code"] == "account_deleted"


async def test_delete_account_revokes_agent_tokens(client, db):
    cust_data, auth = await _register(client)
    r = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Account Deletion Test Agent", "scopes": ["catalog:read"]},
        headers=auth,
    )
    assert r.status_code == 201
    token_str = r.json()["token"]
    agent_headers = {"Authorization": f"Bearer {token_str}"}

    cust_id = uuid.UUID(cust_data["customer"]["id"])

    # Verify agent token is not revoked
    token_row = (
        await db.execute(select(AgentToken).where(AgentToken.customer_id == cust_id))
    ).scalar_one()
    assert token_row.revoked_at is None

    # Delete customer account
    await account_service.delete_account(db, cust_id, "correct-horse-battery-12")

    # Agent token in DB must now have revoked_at populated
    await db.refresh(token_row)
    assert token_row.revoked_at is not None

    # Calling MCP endpoint with the token is rejected as invalid/revoked
    res = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "search_catalog", "arguments": {"query": "shirt"}},
            "id": 10,
        },
        headers=agent_headers,
    )
    assert res.status_code == 401
    assert res.json()["error"]["code"] in ("invalid_agent_token", "account_deleted")


async def test_list_available_scopes_endpoint(client):
    r = await client.get(f"{C}/agent-tokens/scopes")
    assert r.status_code == 200
    scopes = r.json()
    assert len(scopes) == 12

    by_scope = {s["scope"]: s for s in scopes}
    assert "catalog:read" in by_scope
    assert "cart:write" in by_scope
    assert "checkout:pay" in by_scope

    # Check structure
    cw = by_scope["cart:write"]
    assert cw["name"] == "Cart Write"
    assert "cart items" in cw["description"].lower()
    assert cw["category"] == "Cart & Wishlist"
    assert "cart:read" in cw["implies"]
    assert "catalog:read" in cw["implies"]


async def test_patch_agent_token_updates_scopes_and_caps_without_rotating_secret(client):
    _, auth = await _register(client)

    # 1. Create initial token with catalog:read only
    create_r = await client.post(
        f"{C}/agent-tokens",
        json={
            "name": "Initial Bot",
            "scopes": ["catalog:read"],
            "max_spend_per_order_minor": 2000,
            "max_lifetime_spend_minor": 5000,
        },
        headers=auth,
    )
    assert create_r.status_code == 201
    created_data = create_r.json()
    token_id = created_data["id"]
    token_str = created_data["token"]
    agent_headers = {"Authorization": f"Bearer {token_str}"}

    # 2. PATCH token with expanded scopes and updated caps
    patch_r = await client.patch(
        f"{C}/agent-tokens/{token_id}",
        json={
            "name": "Promoted Bot",
            "scopes": ["checkout:pay"],
            "max_spend_per_order_minor": 4500,
            "max_lifetime_spend_minor": 15000,
        },
        headers=auth,
    )
    assert patch_r.status_code == 200
    patch_data = patch_r.json()
    assert patch_data["name"] == "Promoted Bot"
    assert patch_data["max_spend_per_order_minor"] == 4500
    assert patch_data["max_lifetime_spend_minor"] == 15000
    # Transitive dependencies were automatically expanded
    assert "checkout:pay" in patch_data["scopes"]
    assert "checkout:create" in patch_data["scopes"]
    assert "cart:write" in patch_data["scopes"]
    assert "cart:read" in patch_data["scopes"]
    assert "catalog:read" in patch_data["scopes"]

    # 3. Existing plaintext token secret still authenticates without rotation
    mcp_r = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_active_cart", "arguments": {}},
            "id": 1,
        },
        headers=agent_headers,
    )
    assert mcp_r.status_code == 200
    assert mcp_r.json()["result"]["isError"] is False

    # 4. Cross-customer isolation: Customer B cannot patch Customer A's token
    _, auth_b = await _register(client)
    forbidden_r = await client.patch(
        f"{C}/agent-tokens/{token_id}",
        json={"name": "Attacker Hijack"},
        headers=auth_b,
    )
    assert forbidden_r.status_code == 404
    assert forbidden_r.json()["error"]["code"] == "agent_token_not_found"


async def test_patch_agent_token_spend_caps_validation_errors(client):
    _, auth = await _register(client)
    create_r = await client.post(
        f"{C}/agent-tokens",
        json={
            "name": "Cap Bot",
            "max_spend_per_order_minor": 2000,
            "max_lifetime_spend_minor": 5000,
        },
        headers=auth,
    )
    assert create_r.status_code == 201
    token_id = create_r.json()["id"]

    # 1. Body-level validation error when per_order > lifetime
    r_body = await client.patch(
        f"{C}/agent-tokens/{token_id}",
        json={"max_spend_per_order_minor": 8000, "max_lifetime_spend_minor": 3000},
        headers=auth,
    )
    assert r_body.status_code == 422
    assert r_body.json()["error"]["code"] == "validation_error"

    # 2. Database-level validation error when new per_order > existing lifetime cap
    r_conflict = await client.patch(
        f"{C}/agent-tokens/{token_id}",
        json={"max_spend_per_order_minor": 6000},
        headers=auth,
    )
    assert r_conflict.status_code == 422
    assert r_conflict.json()["error"]["code"] == "invalid_spend_caps"


async def test_patch_agent_token_revoked_and_expired_fail_closed(client, db):
    _, auth = await _register(client)

    # 1. Revoked token cannot be patched
    create_r1 = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Revoke Test Bot"},
        headers=auth,
    )
    assert create_r1.status_code == 201
    tok1_id = create_r1.json()["id"]

    del_r = await client.delete(f"{C}/agent-tokens/{tok1_id}", headers=auth)
    assert del_r.status_code == 204

    patch_revoked = await client.patch(
        f"{C}/agent-tokens/{tok1_id}",
        json={"name": "Revived Bot"},
        headers=auth,
    )
    assert patch_revoked.status_code == 404
    assert patch_revoked.json()["error"]["code"] == "agent_token_not_found"

    # 2. Expired token cannot be patched
    create_r2 = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Expire Test Bot", "expires_in_days": 1},
        headers=auth,
    )
    assert create_r2.status_code == 201
    tok2_id = create_r2.json()["id"]

    past_time = datetime.now(UTC) - timedelta(hours=2)
    await db.execute(
        update(AgentToken).where(AgentToken.id == uuid.UUID(tok2_id)).values(expires_at=past_time)
    )
    await db.commit()

    patch_expired = await client.patch(
        f"{C}/agent-tokens/{tok2_id}",
        json={"name": "Zombie Bot"},
        headers=auth,
    )
    assert patch_expired.status_code == 404
    assert patch_expired.json()["error"]["code"] == "agent_token_not_found"


async def test_mcp_tools_list_proactive_scope_annotations(client):
    # 1. Anonymous tools/list
    anon_r = await client.post(
        "/api/v1/mcp",
        json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
    )
    assert anon_r.status_code == 200
    tools = {t["name"]: t["description"] for t in anon_r.json()["result"]["tools"]}

    assert "[Scope: Public - Available]" in tools["search_catalog"]
    assert "[Scope: Public - Available]" in tools["list_categories"]
    assert "[Requires: cart:write - Status: LOCKED" in tools["add_item_to_cart"]
    assert "[Requires: checkout:create - Status: LOCKED" in tools["place_order"]

    # 2. Scoped agent tools/list (with cart:write)
    _, auth = await _register(client)
    tok_r = await client.post(
        f"{C}/agent-tokens",
        json={"name": "Cart Bot", "scopes": ["cart:write"]},
        headers=auth,
    )
    assert tok_r.status_code == 201
    agent_headers = {"Authorization": f"Bearer {tok_r.json()['token']}"}

    scoped_r = await client.post(
        "/api/v1/mcp",
        json={"jsonrpc": "2.0", "method": "tools/list", "id": 2},
        headers=agent_headers,
    )
    assert scoped_r.status_code == 200
    scoped_tools = {t["name"]: t["description"] for t in scoped_r.json()["result"]["tools"]}

    # cart:write is granted
    assert "[Requires: cart:write - Status: GRANTED]" in scoped_tools["add_item_to_cart"]
    assert "[Requires: cart:read - Status: GRANTED]" in scoped_tools["get_active_cart"]
    # checkout:create is still locked
    assert "[Requires: checkout:create - Status: LOCKED" in scoped_tools["place_order"]


async def test_mcp_agent_permissions_resource(client):
    # 1. Anonymous read of paintacles://agent/permissions
    anon_r = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "resources/read",
            "params": {"uri": "paintacles://agent/permissions"},
            "id": 1,
        },
    )
    assert anon_r.status_code == 200
    anon_content = json.loads(anon_r.json()["result"]["contents"][0]["text"])
    assert anon_content["authenticated"] is False
    assert anon_content["granted_scopes"] == []
    assert len(anon_content["available_system_scopes"]) == 12

    # 2. Authenticated read with agent token
    _, auth = await _register(client)
    tok_r = await client.post(
        f"{C}/agent-tokens",
        json={
            "name": "Resource Bot",
            "scopes": ["cart:write"],
            "max_spend_per_order_minor": 3000,
            "max_lifetime_spend_minor": 9000,
        },
        headers=auth,
    )
    assert tok_r.status_code == 201
    agent_headers = {"Authorization": f"Bearer {tok_r.json()['token']}"}

    scoped_r = await client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "resources/read",
            "params": {"uri": "paintacles://agent/permissions"},
            "id": 2,
        },
        headers=agent_headers,
    )
    assert scoped_r.status_code == 200
    scoped_content = json.loads(scoped_r.json()["result"]["contents"][0]["text"])
    assert scoped_content["authenticated"] is True
    assert scoped_content["token_prefix"].startswith("pnt_")
    assert "cart:write" in scoped_content["granted_scopes"]
    assert "cart:read" in scoped_content["granted_scopes"]
    assert scoped_content["max_spend_per_order_minor"] == 3000
    assert scoped_content["max_lifetime_spend_minor"] == 9000
    assert scoped_content["remaining_lifetime_budget_minor"] == 9000
    assert len(scoped_content["available_system_scopes"]) == 12
    cat_read = next(
        s for s in scoped_content["available_system_scopes"] if s["scope"] == "cart:write"
    )
    assert "cart:read" in cat_read["implies"]
    assert "catalog:read" in cat_read["implies"]
