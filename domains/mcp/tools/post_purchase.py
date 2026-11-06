"""Post-purchase tracking and pre-production cancellation MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.fulfillment import repository as fulfillment_repo
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import (
    McpCancelResponse,
    McpFulfillmentTracking,
    McpOrderTrackingSummary,
)
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.errors import (
    IllegalOrderTransitionError,
    OrderInProductionError,
    OrderNotFoundError,
)
from domains.orders.models import OrderEventKind


async def get_order_status(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Retrieve detailed order status, item breakdown, and live carrier tracking info."""
    if context.customer_id is None:
        raise InsufficientScopeError("orders:read")

    raw_order_id = arguments.get("order_id")
    if raw_order_id:
        try:
            order_id = UUID(str(raw_order_id).strip())
        except ValueError:
            raise AppError(400, "invalid_parameter", "order_id must be a valid UUID") from None
        try:
            order = await orders_service.get_order(db, context.customer_id, order_id)
        except OrderNotFoundError:
            raise AppError(404, "order_not_found", f"Order '{order_id}' not found") from None
    else:
        # Default to latest customer order
        orders, _ = await orders_repo.list_orders(db, context.customer_id, limit=1, offset=0)
        if not orders:
            raise AppError(404, "order_not_found", "No orders found for this customer")
        order = orders[0]

    # Resolve fulfillment tracking
    fulfillments = await fulfillment_repo.list_for_orders(db, [order.id])
    fulfillment = fulfillments.get(order.id)
    tracking_info: McpFulfillmentTracking | None = None
    if fulfillment is not None:
        tracking_info = McpFulfillmentTracking(
            status=fulfillment.status.value,
            carrier=fulfillment.carrier,
            tracking_number=fulfillment.tracking_number,
            tracking_url=fulfillment.tracking_url,
        )

    items = [
        {
            "sku": item.sku,
            "title": sanitize_for_agent(item.title, max_length=80),
            "quantity": item.quantity,
            "unit_minor": item.unit_minor,
            "line_total_minor": item.quantity * item.unit_minor,
            "discount_minor": item.discount_minor,
        }
        for item in (order.items or [])
    ]

    summary = McpOrderTrackingSummary(
        order_id=order.id,
        order_number=order.order_number,
        status=order.status.value,
        total_minor=order.total_minor,
        currency=order.currency,
        created_at=order.created_at.isoformat(),
        item_count=sum(item.quantity for item in (order.items or [])),
        items=items,
        is_gift=order.is_gift,
        tracking=tracking_info,
    )

    tracking_text = ""
    if tracking_info:
        tracking_text = f" Fulfillment: {tracking_info.status.upper()}."
        if tracking_info.tracking_url:
            tracking_text += f" Tracking Link: {tracking_info.tracking_url}"

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Order {order.order_number}: Status {order.status.value.upper()}, "
                    f"Total: {order.total_minor} {order.currency}.{tracking_text}"
                ),
            }
        ],
        "order": summary.model_dump(mode="json"),
        "isError": False,
    }


async def cancel_pending_order(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Cancel an unpaid or pre-production order with automatic full refund if previously paid."""
    if context.customer_id is None:
        raise InsufficientScopeError("orders:cancel")

    raw_order_id = arguments.get("order_id")
    if not raw_order_id:
        raise AppError(400, "invalid_parameter", "order_id is required")

    try:
        order_id = UUID(str(raw_order_id).strip())
    except ValueError:
        raise AppError(400, "invalid_parameter", "order_id must be a valid UUID") from None

    try:
        cancelled_order = await orders_service.cancel(
            db=db,
            customer_id=context.customer_id,
            order_id=order_id,
            actor=f"customer:{context.customer_id}",
        )
    except OrderNotFoundError:
        raise AppError(404, "order_not_found", f"Order '{order_id}' not found") from None
    except OrderInProductionError as exc:
        raise AppError(
            409,
            "order_in_production",
            "This order has already gone to print and can no longer be cancelled.",
            meta={"status": exc.status},
        ) from exc
    except IllegalOrderTransitionError as exc:
        raise AppError(409, "illegal_transition", str(exc)) from exc

    raw_reason = arguments.get("reason")
    if raw_reason:
        reason = sanitize_for_agent(str(raw_reason), max_length=200)
        await orders_service.record_adjustment(
            db, cancelled_order.id, f"customer:{context.customer_id}", {"cancel_reason": reason}
        )

    was_paid = any(
        event.kind in (OrderEventKind.PAID, "paid") for event in (cancelled_order.events or [])
    )

    msg = f"Order {cancelled_order.order_number} has been cancelled successfully." + (
        " A full refund has been initiated to your original payment method." if was_paid else ""
    )

    summary = McpCancelResponse(
        order_id=cancelled_order.id,
        order_number=cancelled_order.order_number,
        status="cancelled",
        was_paid=was_paid,
        refund_initiated=was_paid,
        message=msg,
    )

    return {
        "content": [{"type": "text", "text": msg}],
        "cancellation": summary.model_dump(mode="json"),
        "isError": False,
    }
