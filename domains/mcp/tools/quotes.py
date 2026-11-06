"""Quoting and shipping estimation MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import order_hold_minutes
from core.errors import AppError
from domains.customers import repository as customers_repo
from domains.customers.errors import AddressNotFoundError
from domains.fulfillment.errors import (
    DestinationNotServedError,
    ShippingUnavailableError,
)
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import McpQuoteResponse
from domains.orders import service as orders_service
from domains.orders.errors import (
    CartNotFoundError,
    UnsupportedCurrencyError,
)
from domains.orders.schemas import QuoteDestination, QuoteRequest


async def quote_checkout(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Calculate exact shipping, taxes, promotions, and total pricing for customer cart."""
    if context.customer_id is None:
        raise InsufficientScopeError("quotes:read")

    # Resolve Cart
    raw_cart_id = arguments.get("cart_id")
    if raw_cart_id:
        try:
            cart_id = UUID(str(raw_cart_id).strip())
            cart = await orders_service.get_cart(db, context.customer_id, cart_id)
        except ValueError:
            raise AppError(400, "invalid_parameter", "cart_id must be a valid UUID") from None
        except CartNotFoundError:
            raise AppError(404, "cart_not_found", f"Cart '{cart_id}' not found") from None
    else:
        try:
            cart = await orders_service.get_active_cart(db, context.customer_id)
        except CartNotFoundError:
            cart = await orders_service.create_cart(db, context.customer_id)

    # Resolve Destination
    raw_addr_id = arguments.get("address_id")
    dest_dict = arguments.get("destination")
    address_id: UUID | None = None
    dest_obj: QuoteDestination | None = None

    if raw_addr_id:
        try:
            address_id = UUID(str(raw_addr_id).strip())
        except ValueError:
            raise AppError(400, "invalid_parameter", "address_id must be a valid UUID") from None
    elif dest_dict and isinstance(dest_dict, dict):
        try:
            dest_obj = QuoteDestination(
                country=str(dest_dict.get("country") or "").strip().upper(),
                postal_code=str(dest_dict.get("postal_code") or ""),
                province=dest_dict.get("province"),
            )
        except (ValueError, ValidationError) as exc:
            raise AppError(400, "invalid_destination", str(exc)) from exc
    else:
        # Fall back to customer's default address if available
        default_addr = await customers_repo.get_default_address(db, context.customer_id)
        if default_addr is not None:
            address_id = default_addr.id
        else:
            raise AppError(
                400,
                "destination_required",
                "Either address_id or destination is required to calculate shipping and taxes",
            )

    req_currency = arguments.get("currency")
    try:
        code = await orders_service.resolve_currency(db, context.customer_id, req_currency)
    except UnsupportedCurrencyError as exc:
        raise AppError(
            400, "unsupported_currency", f"Unsupported currency: {exc.currency}"
        ) from exc

    quote_req = QuoteRequest(
        cart_id=cart.id,
        address_id=address_id,
        destination=dest_obj,
        currency=code,
    )

    try:
        quote_result = await orders_service.quote_for_customer(
            db, context.customer_id, cart, quote_req, code
        )
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except AddressNotFoundError:
        raise AppError(404, "address_not_found", f"Address '{address_id}' not found") from None
    except (ShippingUnavailableError, DestinationNotServedError) as exc:
        raise AppError(
            422,
            "shipping_unavailable",
            f"Shipping is unavailable for the selected destination: {exc}",
        ) from exc

    b = quote_result.breakdown
    lines = [
        {
            "variant_id": str(vid),
            "sku": sku,
            "title": sanitize_for_agent(title, max_length=80),
            "quantity": qty,
            "unit_minor": unit,
            "line_total_minor": unit * qty,
            "discount_minor": quote_result.discount_by_variant.get(str(vid), 0),
        }
        for vid, sku, title, qty, unit, _cost in quote_result.lines
    ]
    unavailable = [{"variant_id": str(v), "reason": r} for v, r in quote_result.unavailable]

    mcp_quote = McpQuoteResponse(
        cart_id=cart.id,
        currency=code,
        subtotal_minor=b.subtotal_minor,
        shipping_minor=b.shipping_minor,
        shipping_label=b.shipping_rule,
        tax_minor=b.tax_minor,
        discount_minor=b.discount_minor,
        total_minor=b.total_minor,
        production_days=quote_result.production_days,
        hold_minutes=order_hold_minutes(),
        lines=lines,
        unavailable=unavailable,
    )

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Checkout Quote: Subtotal: {mcp_quote.subtotal_minor} {code}, "
                    f"Shipping: {mcp_quote.shipping_minor} {code}, "
                    f"Tax: {mcp_quote.tax_minor} {code}, "
                    f"Discount: {mcp_quote.discount_minor} {code}, "
                    f"Total: {mcp_quote.total_minor} {code}"
                ),
            }
        ],
        "quote": mcp_quote.model_dump(mode="json"),
        "isError": False,
    }
