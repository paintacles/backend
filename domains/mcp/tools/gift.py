"""Gift configuration and card message MCP tools for Paintacles."""

from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.orders import service as orders_service
from domains.orders.errors import CartConvertedError, CartNotFoundError
from domains.orders.models import GIFT_MESSAGE_MAX
from domains.orders.schemas import GiftUpdate


async def configure_gift(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Configure gift packaging, card message, and recipient contact on customer cart."""
    if context.customer_id is None:
        raise InsufficientScopeError("cart:write")

    is_gift = bool(arguments.get("is_gift", False))
    raw_message = arguments.get("message")
    raw_recipient_name = arguments.get("recipient_name")
    raw_recipient_email = arguments.get("recipient_email")

    sanitized_msg = (
        sanitize_for_agent(str(raw_message).strip(), max_length=GIFT_MESSAGE_MAX)
        if raw_message
        else None
    )
    sanitized_name = (
        sanitize_for_agent(str(raw_recipient_name).strip(), max_length=80)
        if raw_recipient_name
        else None
    )
    clean_email = str(raw_recipient_email).strip().lower() if raw_recipient_email else None

    try:
        gift_update = GiftUpdate(
            is_gift=is_gift,
            message=sanitized_msg,
            recipient_name=sanitized_name,
            recipient_email=clean_email,
        )
    except (ValueError, ValidationError) as exc:
        raise AppError(400, "invalid_gift_configuration", str(exc)) from exc

    try:
        cart = await orders_service.get_active_cart(db, context.customer_id)
    except CartNotFoundError:
        cart = await orders_service.create_cart(db, context.customer_id)

    try:
        cart = await orders_service.set_gift(db, context.customer_id, cart.id, gift_update)
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except CartConvertedError:
        raise AppError(409, "cart_converted", "Cart has already been converted") from None

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Gift packaging {'enabled' if cart.is_gift else 'disabled'}"
                    + (
                        f" for recipient '{cart.gift_recipient_name}'"
                        if cart.gift_recipient_name
                        else ""
                    )
                ),
            }
        ],
        "is_gift": cart.is_gift,
        "gift_message": cart.gift_message,
        "recipient_name": cart.gift_recipient_name,
        "recipient_email": cart.gift_recipient_email,
        "isError": False,
    }
