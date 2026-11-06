"""Stateless Model Context Protocol (MCP) JSON-RPC 2.0 dispatch engine for Paintacles."""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.security import AgentScope
from domains.mcp.audit import record_tool_audit
from domains.mcp.deps import AgentContext
from domains.mcp.errors import (
    InsufficientScopeError,
    McpProtocolError,
    build_jsonrpc_error,
    format_tool_error,
)

log = get_logger("paintacles.mcp.server")

SERVER_NAME = "paintacles"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"


@dataclass
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    required_scope: AgentScope | None
    handler: Callable[..., Coroutine[Any, Any, Any]]


class McpServer:
    """Stateless JSON-RPC 2.0 MCP server."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register_tool(
        self,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        required_scope: AgentScope | None,
        handler: Callable[..., Coroutine[Any, Any, Any]],
    ) -> None:
        """Register an MCP tool definition and handler."""
        self._tools[name] = ToolDefinition(
            name=name,
            description=description,
            input_schema=input_schema,
            required_scope=required_scope,
            handler=handler,
        )

    def list_tools(self, context: AgentContext) -> list[dict[str, Any]]:
        """List tools available to the given context."""
        tools_list = []
        for tool in self._tools.values():
            tools_list.append(
                {
                    "name": tool.name,
                    "description": tool.description,
                    "inputSchema": tool.input_schema,
                }
            )
        return tools_list

    async def execute_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: AgentContext,
        db: AsyncSession,
    ) -> dict[str, Any]:
        """Verify scope and execute an MCP tool, logging non-repudiation audit entry."""
        tool = self._tools.get(name)
        if tool is None:
            raise McpProtocolError(-32601, f"Tool '{name}' not found")

        import time

        start = time.monotonic()
        outcome = "success"
        try:
            if tool.required_scope is not None:
                context.assert_scope(tool.required_scope)

            result = await tool.handler(arguments=arguments, context=context, db=db)
            if isinstance(result, dict) and "content" in result:
                return result
            return {
                "content": [{"type": "text", "text": str(result)}],
                "isError": False,
            }
        except InsufficientScopeError:
            outcome = "denied"
            raise
        except Exception as exc:  # noqa: BLE001
            outcome = "error"
            log.warning("Tool %s execution failed: %s", name, exc)
            return format_tool_error(exc)
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            await record_tool_audit(
                db=db,
                context=context,
                tool_name=name,
                arguments=arguments,
                status=outcome,
                latency_ms=latency_ms,
            )

    async def dispatch(
        self, payload: Any, context: AgentContext, db: AsyncSession
    ) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 message."""
        if not isinstance(payload, dict):
            return build_jsonrpc_error(None, -32600, "Invalid Request: body must be a JSON object")

        rpc_version = payload.get("jsonrpc")
        if rpc_version != "2.0":
            return build_jsonrpc_error(
                payload.get("id"), -32600, "Invalid Request: jsonrpc must be '2.0'"
            )

        method = payload.get("method")
        rpc_id = payload.get("id")
        params = payload.get("params", {}) or {}

        # Handle notifications (no id)
        if rpc_id is None:
            if method == "notifications/initialized":
                return None
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {},
                        "prompts": {},
                    },
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "version": SERVER_VERSION,
                    },
                },
            }

        elif method == "ping":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}

        elif method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"tools": self.list_tools(context)},
            }

        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments", {})
            if not tool_name:
                return build_jsonrpc_error(
                    rpc_id, -32602, "Invalid params: 'name' is required for tools/call"
                )

            try:
                result = await self.execute_tool(tool_name, tool_args, context, db)
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": result,
                }
            except McpProtocolError as exc:
                return build_jsonrpc_error(rpc_id, exc.code, exc.message, exc.data)
            except Exception:
                log.exception("Unhandled error executing tool %s", tool_name)
                return build_jsonrpc_error(rpc_id, -32603, "Internal server error")

        else:
            return build_jsonrpc_error(rpc_id, -32601, f"Method '{method}' not found")


# Global singleton MCP server instance
mcp_server = McpServer()
