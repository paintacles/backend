"""Wishlist and restock monitoring MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from core.security import AgentScope
from domains.catalog.errors import VariantNotFoundError
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import McpWishlistItem, McpWishlistView
from domains.orders import service as orders_service
from domains.wishlist import service as wishlist_service
from domains.wishlist.errors import WishlistFullError, WishlistItemNotFoundError


async def get_wishlist(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Retrieve saved wishlist items for the customer."""
    _ = arguments
    if context.customer_id is None:
        raise InsufficientScopeError("wishlist:read")

    currency = await orders_service.resolve_currency(db, context.customer_id, None)
    groups, total = await wishlist_service.list_wishlist(
        db, context.customer_id, currency, limit=30, offset=0
    )

    items: list[McpWishlistItem] = []
    for g in groups:
        for v in g.variants:
            items.append(
                McpWishlistItem(
                    variant_id=v.variant_id,
                    product_id=g.product_id,
                    product_title=sanitize_for_agent(g.title, max_length=120),
                    variant_title=sanitize_for_agent(v.title, max_length=80),
                    price_minor=v.price_minor,
                    currency=currency,
                    available=v.availability == "available",
                )
            )

    view = McpWishlistView(items=items, count=total)
    return {
        "content": [
            {
                "type": "text",
                "text": f"Wishlist: {view.count} saved items ({len(items)} variants retrieved)",
            }
        ],
        "wishlist": view.model_dump(mode="json"),
        "isError": False,
    }


async def save_to_wishlist(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Save a variant to the customer's wishlist."""
    if context.customer_id is None:
        raise InsufficientScopeError("wishlist:write")

    raw_variant_id = str(arguments.get("variant_id") or "").strip()
    if not raw_variant_id:
        raise AppError(400, "invalid_parameter", "variant_id is required")

    try:
        variant_id = UUID(raw_variant_id)
    except ValueError:
        raise AppError(400, "invalid_parameter", "variant_id must be a valid UUID") from None

    try:
        added = await wishlist_service.add_item(db, context.customer_id, variant_id)
    except VariantNotFoundError:
        raise AppError(
            404, "variant_not_found", f"Variant '{variant_id}' not found or no longer available"
        ) from None
    except WishlistFullError as exc:
        raise AppError(400, "wishlist_full", str(exc)) from None

    return {
        "content": [
            {
                "type": "text",
                "text": f"Variant {variant_id} {'saved to' if added else 'already in'} wishlist",
            }
        ],
        "variant_id": str(variant_id),
        "created": added,
        "isError": False,
    }


async def move_wishlist_to_cart(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Move a saved variant from the wishlist directly into the active cart."""
    if context.customer_id is None:
        raise InsufficientScopeError("wishlist:write")
    context.assert_scope(AgentScope.CART_WRITE)

    raw_variant_id = str(arguments.get("variant_id") or "").strip()
    if not raw_variant_id:
        raise AppError(400, "invalid_parameter", "variant_id is required")

    try:
        variant_id = UUID(raw_variant_id)
    except ValueError:
        raise AppError(400, "invalid_parameter", "variant_id must be a valid UUID") from None

    quantity = min(max(int(arguments.get("quantity", 1)), 1), 99)
    currency = await orders_service.resolve_currency(db, context.customer_id, None)

    try:
        preview = await wishlist_service.cart_preview(db, context.customer_id, variant_id, currency)
    except WishlistItemNotFoundError:
        raise AppError(
            404, "wishlist_item_not_found", f"Variant '{variant_id}' is not in your wishlist"
        ) from None

    if not preview.spec_token or preview.availability != "available":
        raise AppError(
            400,
            "item_unavailable",
            f"Item is {preview.availability}: {preview.unavailable_reason or 'cannot be ordered'}",
        )

    res = await wishlist_service.move_to_cart(
        db, context.customer_id, variant_id, preview.spec_token, quantity, currency
    )

    return {
        "content": [
            {
                "type": "text",
                "text": f"Successfully moved {preview.title} to cart.",
            }
        ],
        "cart_id": str(res.cart_id),
        "variant_id": str(res.variant_id),
        "quantity": res.quantity,
        "isError": False,
    }
