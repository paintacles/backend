"""Agent-friendly error representations and JSON-RPC error transformers for MCP."""

from typing import Any

from core.errors import AppError


class McpProtocolError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class InsufficientScopeError(McpProtocolError):
    def __init__(self, required_scope: str) -> None:
        super().__init__(
            code=-32003,
            message=f"Access denied: this tool requires the '{required_scope}' scope.",
            data={"required_scope": required_scope, "error_type": "insufficient_scope"},
        )


class SpendLimitExceededError(McpProtocolError):
    def __init__(self, detail: str, limit_minor: int, requested_minor: int) -> None:
        super().__init__(
            code=-32004,
            message=detail,
            data={
                "error_type": "spend_limit_exceeded",
                "limit_minor": limit_minor,
                "requested_minor": requested_minor,
            },
        )


class PriceChangedError(McpProtocolError):
    def __init__(
        self, expected_minor: int, actual_minor: int, new_quote: dict | None = None
    ) -> None:
        super().__init__(
            code=-32005,
            message=(
                f"Price has changed. Expected {expected_minor} minor units, "
                f"but current total is {actual_minor} minor units. Please confirm with the customer."
            ),
            data={
                "error_type": "price_changed",
                "expected_total_minor": expected_minor,
                "actual_total_minor": actual_minor,
                "new_quote": new_quote,
            },
        )


def build_jsonrpc_error(rpc_id: Any, code: int, message: str, data: Any = None) -> dict:
    """Build standard JSON-RPC 2.0 error response."""
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error_obj["data"] = data
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "error": error_obj,
    }


def format_tool_error(exc: Exception) -> dict:
    """Transform an exception into an MCP ToolResult payload with isError=True."""
    if isinstance(exc, McpProtocolError):
        msg = exc.message
    elif isinstance(exc, AppError):
        msg = f"Operation rejected: {exc.code} — {exc.message}"
    else:
        msg = "Action failed due to an internal server error."

    return {
        "content": [{"type": "text", "text": msg}],
        "isError": True,
    }
