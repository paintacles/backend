"""Tests for Agent token issuance, scope dependency expansion, and revocation."""

import uuid

from core.security import AgentScope, expand_scopes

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
