"""Stateless Model Context Protocol (MCP) JSON-RPC 2.0 dispatch engine for Paintacles."""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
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
        """List tools available to the given context with proactive scope status annotations."""
        tools_list = []
        for tool in self._tools.values():
            if tool.required_scope is None:
                scope_tag = "[Scope: Public - Available]"
            elif context.has_scope(tool.required_scope):
                scope_tag = f"[Requires: {tool.required_scope.value} - Status: GRANTED]"
            else:
                scope_tag = (
                    f"[Requires: {tool.required_scope.value} - Status: LOCKED - "
                    f"User must grant '{tool.required_scope.value}']"
                )

            desc = f"{tool.description} {scope_tag}" if tool.description else scope_tag
            tools_list.append(
                {
                    "name": tool.name,
                    "description": desc,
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

        elif method == "resources/list":
            from domains.mcp.resources import get_resource_descriptors

            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"resources": get_resource_descriptors()},
            }

        elif method == "resources/read":
            uri = params.get("uri")
            if not uri:
                return build_jsonrpc_error(
                    rpc_id, -32602, "Invalid params: 'uri' is required for resources/read"
                )

            from domains.mcp.resources import read_resource

            try:
                content = await read_resource(uri, context, db)
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": content,
                }
            except McpProtocolError as exc:
                return build_jsonrpc_error(rpc_id, exc.code, exc.message, exc.data)
            except AppError as exc:
                return build_jsonrpc_error(rpc_id, -32000, f"{exc.code}: {exc.message}")

        elif method == "prompts/list":
            from domains.mcp.prompts import get_prompt_descriptors

            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"prompts": get_prompt_descriptors()},
            }

        elif method == "prompts/get":
            prompt_name = params.get("name")
            if not prompt_name:
                return build_jsonrpc_error(
                    rpc_id, -32602, "Invalid params: 'name' is required for prompts/get"
                )

            prompt_args = params.get("arguments", {})
            from domains.mcp.prompts import get_prompt

            try:
                rendered = get_prompt(prompt_name, prompt_args)
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": rendered,
                }
            except McpProtocolError as exc:
                return build_jsonrpc_error(rpc_id, exc.code, exc.message, exc.data)

        else:
            return build_jsonrpc_error(rpc_id, -32601, f"Method '{method}' not found")


# Global singleton MCP server instance
mcp_server = McpServer()


def register_default_tools(server: McpServer) -> None:
    """Register all built-in Phase 2 catalog, review, cart, and wishlist MCP tools."""
    from domains.mcp.tools import (
        addresses as address_tools,
    )
    from domains.mcp.tools import (
        cart as cart_tools,
    )
    from domains.mcp.tools import (
        catalog as catalog_tools,
    )
    from domains.mcp.tools import (
        gift as gift_tools,
    )
    from domains.mcp.tools import (
        orders as order_tools,
    )
    from domains.mcp.tools import (
        payments as payment_tools,
    )
    from domains.mcp.tools import (
        post_purchase as post_purchase_tools,
    )
    from domains.mcp.tools import (
        promotions as promo_tools,
    )
    from domains.mcp.tools import (
        quotes as quote_tools,
    )
    from domains.mcp.tools import (
        reviews as review_tools,
    )
    from domains.mcp.tools import (
        wishlist as wishlist_tools,
    )

    # 1. Catalog discovery tools (Public)
    server.register_tool(
        name="search_catalog",
        description="Search active products with optional category filtering and token budgeting (max 10).",
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search text for title, description, or tags",
                },
                "category_slug": {
                    "type": "string",
                    "description": "Optional category slug to filter products",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum products to return (default 10, max 10)",
                },
            },
        },
        required_scope=None,
        handler=catalog_tools.search_catalog,
    )

    server.register_tool(
        name="get_product_details",
        description="Fetch detailed specifications, pricing, and all variants for a product by ID or slug.",
        input_schema={
            "type": "object",
            "properties": {
                "product_id_or_slug": {
                    "type": "string",
                    "description": "Product UUID or URL handle/slug",
                },
            },
            "required": ["product_id_or_slug"],
        },
        required_scope=None,
        handler=catalog_tools.get_product_details,
    )

    server.register_tool(
        name="list_categories",
        description="List all public store categories and product groupings.",
        input_schema={"type": "object", "properties": {}},
        required_scope=None,
        handler=catalog_tools.list_categories,
    )

    # 2. Reviews & recommendations
    server.register_tool(
        name="get_product_reviews",
        description="Retrieve verified customer reviews for a product with prompt injection protection.",
        input_schema={
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Product UUID"},
                "limit": {
                    "type": "integer",
                    "description": "Maximum reviews to return (default 5, max 5)",
                },
            },
            "required": ["product_id"],
        },
        required_scope=None,
        handler=review_tools.get_product_reviews,
    )

    server.register_tool(
        name="get_cart_recommendations",
        description="Retrieve personalized cross-sell and trending product recommendations.",
        input_schema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Maximum recommendations to return (default 5, max 5)",
                },
            },
        },
        required_scope=AgentScope.CATALOG_READ,
        handler=review_tools.get_cart_recommendations,
    )

    # 3. Cart tools
    server.register_tool(
        name="get_active_cart",
        description="Retrieve current items, item count, and subtotal for the customer's active shopping cart.",
        input_schema={"type": "object", "properties": {}},
        required_scope=AgentScope.CART_READ,
        handler=cart_tools.get_active_cart,
    )

    server.register_tool(
        name="add_item_to_cart",
        description="Add a product variant and quantity to the customer's active shopping cart.",
        input_schema={
            "type": "object",
            "properties": {
                "variant_id": {"type": "string", "description": "Variant UUID to add"},
                "quantity": {
                    "type": "integer",
                    "description": "Quantity to add (default 1, max 99)",
                },
            },
            "required": ["variant_id"],
        },
        required_scope=AgentScope.CART_WRITE,
        handler=cart_tools.add_item_to_cart,
    )

    server.register_tool(
        name="remove_cart_item",
        description="Remove a line item from the active shopping cart by line ID.",
        input_schema={
            "type": "object",
            "properties": {
                "line_id": {"type": "string", "description": "Cart line item UUID to remove"},
            },
            "required": ["line_id"],
        },
        required_scope=AgentScope.CART_WRITE,
        handler=cart_tools.remove_cart_item,
    )

    server.register_tool(
        name="preview_cart",
        description="Simulate pricing and item availability for prospective items without modifying cart.",
        input_schema={
            "type": "object",
            "properties": {
                "lines": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "variant_id": {"type": "string"},
                            "quantity": {"type": "integer"},
                        },
                        "required": ["variant_id"],
                    },
                    "description": "List of variant items and quantities to simulate",
                },
            },
            "required": ["lines"],
        },
        required_scope=AgentScope.CART_READ,
        handler=cart_tools.preview_cart,
    )

    # 4. Wishlist tools
    server.register_tool(
        name="get_wishlist",
        description="Retrieve the customer's saved wishlist items and current availability.",
        input_schema={"type": "object", "properties": {}},
        required_scope=AgentScope.WISHLIST_READ,
        handler=wishlist_tools.get_wishlist,
    )

    server.register_tool(
        name="save_to_wishlist",
        description="Save a product variant to the customer's wishlist.",
        input_schema={
            "type": "object",
            "properties": {
                "variant_id": {"type": "string", "description": "Variant UUID to save"},
            },
            "required": ["variant_id"],
        },
        required_scope=AgentScope.WISHLIST_WRITE,
        handler=wishlist_tools.save_to_wishlist,
    )

    server.register_tool(
        name="move_wishlist_to_cart",
        description="Move an item from the customer's wishlist into their active shopping cart.",
        input_schema={
            "type": "object",
            "properties": {
                "variant_id": {"type": "string", "description": "Saved variant UUID to move"},
                "quantity": {
                    "type": "integer",
                    "description": "Quantity to add to cart (default 1)",
                },
            },
            "required": ["variant_id"],
        },
        required_scope=AgentScope.WISHLIST_WRITE,
        handler=wishlist_tools.move_wishlist_to_cart,
    )

    # 5. Addresses & Checkout Quoting
    server.register_tool(
        name="get_customer_addresses",
        description="Retrieve saved shipping addresses for the customer with default shipping indicator.",
        input_schema={"type": "object", "properties": {}},
        required_scope=AgentScope.ADDRESSES_READ,
        handler=address_tools.get_customer_addresses,
    )

    server.register_tool(
        name="quote_checkout",
        description="Calculate exact taxes, shipping costs, discounts, and total amount for the customer's cart.",
        input_schema={
            "type": "object",
            "properties": {
                "address_id": {
                    "type": "string",
                    "description": "Optional saved address UUID. Defaults to customer's default address",
                },
                "destination": {
                    "type": "object",
                    "description": "Optional inline destination address if no saved address is used",
                    "properties": {
                        "country": {"type": "string", "description": "2-letter ISO country code"},
                        "postal_code": {"type": "string"},
                        "province": {"type": "string"},
                    },
                    "required": ["country"],
                },
                "cart_id": {
                    "type": "string",
                    "description": "Optional cart UUID. Defaults to customer's active cart",
                },
                "currency": {
                    "type": "string",
                    "description": "Optional 3-letter currency code (e.g. USD, EUR, GBP)",
                },
            },
        },
        required_scope=AgentScope.QUOTES_READ,
        handler=quote_tools.quote_checkout,
    )

    # 6. Promotions & Gifts
    server.register_tool(
        name="apply_promo_code",
        description="Apply a discount promotional code to the customer's active shopping cart.",
        input_schema={
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Promotional or coupon code to apply",
                },
            },
            "required": ["code"],
        },
        required_scope=AgentScope.CART_WRITE,
        handler=promo_tools.apply_promo_code,
    )

    server.register_tool(
        name="remove_promo_code",
        description="Remove the applied promotional discount code from the customer's active shopping cart.",
        input_schema={"type": "object", "properties": {}},
        required_scope=AgentScope.CART_WRITE,
        handler=promo_tools.remove_promo_code,
    )

    server.register_tool(
        name="configure_gift",
        description="Configure gift packaging, card note, and recipient details on the customer's active cart.",
        input_schema={
            "type": "object",
            "properties": {
                "is_gift": {
                    "type": "boolean",
                    "description": "Whether this order should be prepared as a gift",
                },
                "message": {
                    "type": "string",
                    "description": "Optional personal message to print on the gift card (max 300 chars)",
                },
                "recipient_name": {
                    "type": "string",
                    "description": "Optional gift recipient full name",
                },
                "recipient_email": {
                    "type": "string",
                    "description": "Optional gift recipient email address for delivery notifications",
                },
            },
            "required": ["is_gift"],
        },
        required_scope=AgentScope.CART_WRITE,
        handler=gift_tools.configure_gift,
    )

    # 7. Order Placement
    server.register_tool(
        name="place_order",
        description="Commit the customer's cart into a pending order with strict price protection and idempotency.",
        input_schema={
            "type": "object",
            "properties": {
                "expected_total_minor": {
                    "type": "integer",
                    "description": "The exact total in minor units previously quoted and confirmed by the customer",
                },
                "address_id": {
                    "type": "string",
                    "description": "Optional saved address UUID. Defaults to customer's default address",
                },
                "shipping_address": {
                    "type": "object",
                    "description": "Optional full shipping destination if no saved address is selected",
                    "properties": {
                        "first_name": {"type": "string"},
                        "last_name": {"type": "string"},
                        "line1": {"type": "string"},
                        "line2": {"type": "string"},
                        "city": {"type": "string"},
                        "province": {"type": "string"},
                        "postal_code": {"type": "string"},
                        "country": {"type": "string"},
                        "phone": {"type": "string"},
                    },
                    "required": ["first_name", "last_name", "line1", "city", "country"],
                },
                "idempotency_key": {
                    "type": "string",
                    "description": "Optional unique UUID to guarantee idempotency on retries",
                },
                "cart_id": {
                    "type": "string",
                    "description": "Optional cart UUID. Defaults to customer's active cart",
                },
                "currency": {
                    "type": "string",
                    "description": "Optional 3-letter currency code (defaults to customer preference)",
                },
            },
            "required": ["expected_total_minor"],
        },
        required_scope=AgentScope.CHECKOUT_CREATE,
        handler=order_tools.place_order,
    )

    # 8. Delegated Payments & Approval
    server.register_tool(
        name="pay_with_saved_card",
        description="Authorize payment for an order using customer's saved tokenized card under dual spend limits.",
        input_schema={
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Order UUID to pay for (must be in pending_payment status)",
                },
                "saved_card_id": {
                    "type": "string",
                    "description": "Optional saved card UUID (defaults to customer's active default card)",
                },
            },
            "required": ["order_id"],
        },
        required_scope=AgentScope.CHECKOUT_PAY,
        handler=payment_tools.pay_with_saved_card,
    )

    server.register_tool(
        name="get_payment_approval_link",
        description="Generate a secure customer checkout link for manual review and 1-click payment authorization.",
        input_schema={
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Order UUID to generate payment approval link for",
                },
            },
            "required": ["order_id"],
        },
        required_scope=AgentScope.CHECKOUT_CREATE,
        handler=payment_tools.get_payment_approval_link,
    )

    # 9. Post-Purchase Tracking & Cancellation
    server.register_tool(
        name="get_order_status",
        description="Retrieve live order status, purchased item breakdown, and carrier tracking links.",
        input_schema={
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Optional order UUID (defaults to customer's most recent order)",
                },
            },
        },
        required_scope=AgentScope.ORDERS_READ,
        handler=post_purchase_tools.get_order_status,
    )

    server.register_tool(
        name="cancel_pending_order",
        description="Cancel an unpaid or pre-production order before printing with automatic full refund if paid.",
        input_schema={
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Order UUID to cancel",
                },
                "reason": {
                    "type": "string",
                    "description": "Optional cancellation reason (max 200 chars)",
                },
            },
            "required": ["order_id"],
        },
        required_scope=AgentScope.ORDERS_CANCEL,
        handler=post_purchase_tools.cancel_pending_order,
    )


register_default_tools(mcp_server)
