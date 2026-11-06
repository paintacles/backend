"""Tests for stateless MCP JSON-RPC protocol handling, router, and scope enforcement."""

import uuid

from sqlalchemy import select

from core.security import AgentScope
from domains.customers.models import AgentAuditLog
from domains.mcp.server import mcp_server

MCP_URL = "/api/v1/mcp"
CUST_URL = "/api/v1/customers"


def _customer_payload():
    return {
        "email": f"mcp-tester-{uuid.uuid4().hex[:8]}@example.com",
        "password": "correct-horse-battery-12",
        "phone": "+2348031234567",
        "first_name": "Alan",
        "last_name": "Turing",
    }


async def _setup_customer_and_token(client, scopes):
    r = await client.post(f"{CUST_URL}/register", json=_customer_payload())
    assert r.status_code == 201
    customer_auth = {"Authorization": f"Bearer {r.json()['token']}"}

    create_token_r = await client.post(
        f"{CUST_URL}/agent-tokens",
        json={"name": "Test Agent", "scopes": scopes},
        headers=customer_auth,
    )
    assert create_token_r.status_code == 201
    token_data = create_token_r.json()
    return token_data, {"Authorization": f"Bearer {token_data['token']}"}, customer_auth


async def test_mcp_get_health(client):
    r = await client.get(MCP_URL)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "healthy"
    assert data["transport"] == "stateless_http_post"
    assert data["protocolVersion"] == "2024-11-05"


async def test_mcp_initialize_and_ping_anonymous(client):
    # 1. initialize
    init_payload = {
        "jsonrpc": "2.0",
        "method": "initialize",
        "params": {"protocolVersion": "2024-11-05"},
        "id": 1,
    }
    r = await client.post(MCP_URL, json=init_payload)
    assert r.status_code == 200
    res = r.json()
    assert res["jsonrpc"] == "2.0"
    assert res["id"] == 1
    assert res["result"]["protocolVersion"] == "2024-11-05"
    assert res["result"]["serverInfo"]["name"] == "paintacles"

    # 2. ping
    ping_payload = {"jsonrpc": "2.0", "method": "ping", "id": 2}
    r_ping = await client.post(MCP_URL, json=ping_payload)
    assert r_ping.status_code == 200
    assert r_ping.json()["result"] == {}


async def test_mcp_invalid_jsonrpc_errors(client):
    # Invalid JSON-RPC version
    r1 = await client.post(MCP_URL, json={"jsonrpc": "1.0", "method": "ping", "id": 1})
    assert r1.status_code == 200
    assert r1.json()["error"]["code"] == -32600

    # Unknown method
    r2 = await client.post(
        MCP_URL, json={"jsonrpc": "2.0", "method": "unknown_rpc_method", "id": 2}
    )
    assert r2.status_code == 200
    assert r2.json()["error"]["code"] == -32601

    # tools/call missing name
    r3 = await client.post(
        MCP_URL, json={"jsonrpc": "2.0", "method": "tools/call", "params": {}, "id": 3}
    )
    assert r3.status_code == 200
    assert r3.json()["error"]["code"] == -32602


async def test_mcp_tool_execution_scope_enforcement_and_audit(client, db):
    # Register a protected dummy tool for testing
    async def dummy_checkout_handler(arguments, context, db):
        return {"content": [{"type": "text", "text": f"Order staged: {arguments.get('cart_id')}"}]}

    mcp_server.register_tool(
        name="test_guarded_order",
        description="A guarded order tool",
        input_schema={"type": "object", "properties": {"cart_id": {"type": "string"}}},
        required_scope=AgentScope.CHECKOUT_CREATE,
        handler=dummy_checkout_handler,
    )

    # 1. Anonymous call must fail with insufficient_scope
    call_payload = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "params": {
            "name": "test_guarded_order",
            "arguments": {"cart_id": "test-cart-123"},
        },
        "id": 10,
    }
    anon_r = await client.post(MCP_URL, json=call_payload)
    assert anon_r.status_code == 200
    assert anon_r.json()["error"]["code"] == -32003
    assert "checkout:create" in anon_r.json()["error"]["data"]["required_scope"]

    # 2. Call with token having only catalog:read must fail with status="denied" recorded
    read_token_data, read_auth, _ = await _setup_customer_and_token(client, ["catalog:read"])
    read_r = await client.post(MCP_URL, json=call_payload, headers=read_auth)
    assert read_r.status_code == 200
    assert read_r.json()["error"]["code"] == -32003

    denied_query = select(AgentAuditLog).where(
        AgentAuditLog.tool_name == "test_guarded_order",
        AgentAuditLog.token_id == uuid.UUID(read_token_data["id"]),
    )
    denied_res = await db.execute(denied_query)
    denied_row = denied_res.scalar_one_or_none()
    assert denied_row is not None
    assert denied_row.status == "denied"

    # 3. Call with token having checkout:create must succeed
    token_data, full_auth, cust_auth = await _setup_customer_and_token(client, ["checkout:create"])
    success_r = await client.post(MCP_URL, json=call_payload, headers=full_auth)
    assert success_r.status_code == 200
    result = success_r.json()["result"]
    assert result["content"][0]["text"] == "Order staged: test-cart-123"

    # 4. Verify audit log entry was created
    audit_query = select(AgentAuditLog).where(
        AgentAuditLog.tool_name == "test_guarded_order",
        AgentAuditLog.token_id == uuid.UUID(token_data["id"]),
    )
    audit_res = await db.execute(audit_query)
    audit_row = audit_res.scalar_one_or_none()
    assert audit_row is not None
    assert audit_row.status == "success"
    assert audit_row.arguments["cart_id"] == "test-cart-123"

    # 5. Revoking the token turns subsequent calls into 401
    del_r = await client.delete(f"{CUST_URL}/agent-tokens/{token_data['id']}", headers=cust_auth)
    assert del_r.status_code == 204

    revoked_r = await client.post(MCP_URL, json=call_payload, headers=full_auth)
    assert revoked_r.status_code == 401
    assert revoked_r.json()["error"]["code"] == "token_revoked"
