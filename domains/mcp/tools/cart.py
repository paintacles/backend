"""Cart management and pricing preview MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import McpCartLine, McpCartView
from domains.orders import service as orders_service
from domains.orders.errors import (
    CartConvertedError,
    CartItemNotFoundError,
    CartNotFoundError,
)
from domains.orders.schemas import CartItemAdd, CartLine, CartResponse


def to_mcp_cart_view(view: CartResponse) -> McpCartView:
    lines = [
        McpCartLine(
            line_id=item.id,
            variant_id=item.variant_id,
            product_title=sanitize_for_agent(item.title or "Item", max_length=120),
            variant_title=sanitize_for_agent(item.title or "Standard", max_length=80),
            quantity=item.quantity,
            unit_price_minor=item.unit_minor or 0,
            line_total_minor=item.line_total_minor or 0,
        )
        for item in view.items
    ]
    return McpCartView(
        cart_id=view.id,
        currency=view.currency,
        item_count=sum(i.quantity for i in view.items),
        subtotal_minor=view.subtotal_minor,
        lines=lines,
    )


_to_mcp_cart_view = to_mcp_cart_view


async def get_active_cart(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Retrieve the current contents and pricing of the customer's active cart."""
    _ = arguments
    if context.customer_id is None:
        raise InsufficientScopeError("cart:read")

    currency = await orders_service.resolve_currency(db, context.customer_id, None)
    cart = await orders_service.create_cart(db, context.customer_id)
    view = await orders_service.cart_view(db, cart, currency)
    mcp_view = _to_mcp_cart_view(view)

    return {
        "content": [
            {
                "type": "text",
                "text": f"Active Cart: {mcp_view.item_count} items, Subtotal: {mcp_view.subtotal_minor} {mcp_view.currency}",
            }
        ],
        "cart": mcp_view.model_dump(mode="json"),
        "isError": False,
    }


async def add_item_to_cart(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Add a product variant to the customer's active cart with quantity."""
    if context.customer_id is None:
        raise InsufficientScopeError("cart:write")

    raw_variant_id = str(arguments.get("variant_id") or "").strip()
    if not raw_variant_id:
        raise AppError(400, "invalid_parameter", "variant_id is required")

    try:
        variant_id = UUID(raw_variant_id)
    except ValueError:
        raise AppError(400, "invalid_parameter", "variant_id must be a valid UUID") from None

    quantity = min(max(int(arguments.get("quantity", 1)), 1), 99)

    currency = await orders_service.resolve_currency(db, context.customer_id, None)
    cart = await orders_service.create_cart(db, context.customer_id)
    item_add = CartItemAdd(variant_id=variant_id, quantity=quantity)

    cart = await orders_service.add_item(
        db, context.customer_id, cart.id, item_add, currency=currency
    )
    view = await orders_service.cart_view(db, cart, currency)
    mcp_view = _to_mcp_cart_view(view)

    return {
        "content": [
            {
                "type": "text",
                "text": f"Added item to cart. Total items: {mcp_view.item_count}, Subtotal: {mcp_view.subtotal_minor} {mcp_view.currency}",
            }
        ],
        "cart": mcp_view.model_dump(mode="json"),
        "isError": False,
    }


async def remove_cart_item(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Remove a line item from the active cart."""
    if context.customer_id is None:
        raise InsufficientScopeError("cart:write")

    raw_line_id = str(arguments.get("line_id") or "").strip()
    if not raw_line_id:
        raise AppError(400, "invalid_parameter", "line_id is required")

    try:
        line_id = UUID(raw_line_id)
    except ValueError:
        raise AppError(400, "invalid_parameter", "line_id must be a valid UUID") from None

    currency = await orders_service.resolve_currency(db, context.customer_id, None)
    try:
        cart = await orders_service.get_active_cart(db, context.customer_id)
        cart = await orders_service.remove_item(db, context.customer_id, cart.id, line_id)
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except CartItemNotFoundError:
        raise AppError(
            404, "cart_item_not_found", f"Cart line item '{line_id}' not found"
        ) from None
    except CartConvertedError:
        raise AppError(409, "cart_converted", "Cart has already been converted") from None

    view = await orders_service.cart_view(db, cart, currency)
    mcp_view = _to_mcp_cart_view(view)

    return {
        "content": [
            {
                "type": "text",
                "text": f"Removed line {line_id}. Remaining items: {mcp_view.item_count}, Subtotal: {mcp_view.subtotal_minor} {mcp_view.currency}",
            }
        ],
        "cart": mcp_view.model_dump(mode="json"),
        "isError": False,
    }


async def preview_cart(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Simulate pricing and item availability for prospective lines without mutating cart."""
    raw_lines = arguments.get("lines", [])
    if not isinstance(raw_lines, list) or not raw_lines:
        raise AppError(400, "invalid_parameter", "lines list is required")

    parsed_lines: list[CartLine] = []
    for line in raw_lines:
        vid_str = line.get("variant_id", "")
        qty = min(max(int(line.get("quantity", 1)), 1), 99)
        try:
            parsed_lines.append(CartLine(variant_id=UUID(vid_str), quantity=qty))
        except ValueError, TypeError:
            raise AppError(
                400, "invalid_parameter", f"Invalid variant_id in preview: {vid_str}"
            ) from None

    currency = "USD"
    if context.customer_id is not None:
        currency = await orders_service.resolve_currency(db, context.customer_id, None)

    preview = await orders_service.preview_lines(db, parsed_lines, currency)

    lines_output = [
        {
            "variant_id": str(item.variant_id),
            "quantity": item.quantity,
            "title": sanitize_for_agent(item.title or "Item", max_length=80),
            "unit_price_minor": item.unit_minor or 0,
            "line_total_minor": (item.unit_minor or 0) * item.quantity,
            "available": item.available,
            "unavailable_reason": item.unavailable_reason,
        }
        for item in preview.items
    ]

    return {
        "content": [
            {
                "type": "text",
                "text": f"Preview: Subtotal {preview.subtotal_minor} {preview.currency}, has_unavailable={preview.has_unavailable}",
            }
        ],
        "currency": preview.currency,
        "subtotal_minor": preview.subtotal_minor,
        "has_unavailable": preview.has_unavailable,
        "lines": lines_output,
        "isError": False,
    }
