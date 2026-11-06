"""Promotions and discount code management MCP tools for Paintacles."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.tools.cart import to_mcp_cart_view
from domains.orders import service as orders_service
from domains.orders.errors import (
    CartConvertedError,
    CartNotFoundError,
)
from domains.promotions.errors import (
    CodeInvalidError,
    PromotionNotApplicableError,
)


async def apply_promo_code(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Validate and apply a promotional discount code to the customer's active cart."""
    if context.customer_id is None:
        raise InsufficientScopeError("cart:write")

    raw_code = str(arguments.get("code") or "").strip()
    if not raw_code:
        raise AppError(400, "invalid_parameter", "code is required")

    try:
        cart = await orders_service.get_active_cart(db, context.customer_id)
    except CartNotFoundError:
        cart = await orders_service.create_cart(db, context.customer_id)

    currency = await orders_service.resolve_currency(db, context.customer_id, None)

    try:
        cart = await orders_service.apply_promotion(
            db, context.customer_id, cart.id, raw_code, currency
        )
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except CartConvertedError:
        raise AppError(409, "cart_converted", "Cart has already been converted") from None
    except CodeInvalidError:
        raise AppError(422, "code_invalid", f"Promotion code '{raw_code}' is not valid") from None
    except PromotionNotApplicableError as exc:
        msg = (
            "This code does not apply to the items in your cart."
            if exc.reason == "no_eligible_items"
            else f"Your cart does not reach the minimum spend ({exc.min_subtotal_minor} minor units) for this code."
        )
        raise AppError(
            409,
            "promotion_not_applicable",
            msg,
            meta={"reason": exc.reason, "min_subtotal_minor": exc.min_subtotal_minor},
        ) from None

    view = await orders_service.cart_view(db, cart, currency)
    mcp_view = to_mcp_cart_view(view)

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Promotion '{raw_code}' applied successfully! "
                    f"Discount: {view.discount_minor} {view.currency}, "
                    f"New Subtotal: {view.subtotal_minor - view.discount_minor} {view.currency}"
                ),
            }
        ],
        "cart": mcp_view.model_dump(mode="json"),
        "discount_minor": view.discount_minor,
        "isError": False,
    }


async def remove_promo_code(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Remove any applied promotion code from the customer's active cart."""
    _ = arguments
    if context.customer_id is None:
        raise InsufficientScopeError("cart:write")

    try:
        cart = await orders_service.get_active_cart(db, context.customer_id)
    except CartNotFoundError:
        cart = await orders_service.create_cart(db, context.customer_id)

    currency = await orders_service.resolve_currency(db, context.customer_id, None)

    try:
        cart = await orders_service.remove_promotion(db, context.customer_id, cart.id)
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except CartConvertedError:
        raise AppError(409, "cart_converted", "Cart has already been converted") from None

    view = await orders_service.cart_view(db, cart, currency)
    mcp_view = to_mcp_cart_view(view)

    return {
        "content": [
            {
                "type": "text",
                "text": f"Removed promotion from cart. Subtotal: {mcp_view.subtotal_minor} {mcp_view.currency}",
            }
        ],
        "cart": mcp_view.model_dump(mode="json"),
        "isError": False,
    }
