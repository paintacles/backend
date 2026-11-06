"""MCP Resource providers for Paintacles."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.catalog import category_service
from domains.fulfillment import repository as fulfillment_repo
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError, McpProtocolError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import (
    McpCategorySummary,
    McpFulfillmentTracking,
    McpOrderTrackingSummary,
    McpResourceDescriptor,
)
from domains.mcp.tools.cart import to_mcp_cart_view
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.errors import CartNotFoundError, OrderNotFoundError


def get_resource_descriptors() -> list[dict[str, Any]]:
    """List standard Paintacles MCP resources."""
    descriptors = [
        McpResourceDescriptor(
            uri="paintacles://catalog/categories",
            name="Product Categories",
            description="Live catalog taxonomy and category slugs for browsing products.",
            mimeType="application/json",
        ),
        McpResourceDescriptor(
            uri="paintacles://cart/active",
            name="Active Shopping Cart",
            description="Current active shopping cart items, quantities, and pricing for authenticated customer.",
            mimeType="application/json",
        ),
        McpResourceDescriptor(
            uri="paintacles://orders/latest",
            name="Latest Customer Order",
            description="Latest customer order details, items, pricing, and fulfillment tracking status.",
            mimeType="application/json",
        ),
        McpResourceDescriptor(
            uri="paintacles://agent/permissions",
            name="Agent Permissions & Spend Limits",
            description="Active granted scopes, remaining spend budgets, and catalog of all system permissions.",
            mimeType="application/json",
        ),
    ]
    return [d.model_dump(mode="json") for d in descriptors]


async def read_resource(uri: str, context: AgentContext, db: AsyncSession) -> dict[str, Any]:
    """Read a registered MCP resource URI and return content payload."""
    clean_uri = uri.strip()

    if clean_uri == "paintacles://agent/permissions":
        from core.security import SCOPE_DEPENDENCIES, SCOPE_REGISTRY

        all_scopes = [
            {
                "scope": s.value,
                "name": meta.name,
                "description": meta.description,
                "category": meta.category,
                "implied_by": sorted([d.value for d in SCOPE_DEPENDENCIES.get(s, set())]),
            }
            for s, meta in SCOPE_REGISTRY.items()
        ]
        if context.token_id is not None:
            remaining_budget = (
                max(0, context.max_lifetime_spend_minor - context.spent_so_far_minor)
                if context.max_lifetime_spend_minor is not None
                else None
            )
            payload = {
                "authenticated": True,
                "token_prefix": context.token_prefix,
                "granted_scopes": sorted(context.scopes),
                "max_spend_per_order_minor": context.max_spend_per_order_minor,
                "max_lifetime_spend_minor": context.max_lifetime_spend_minor,
                "spent_so_far_minor": context.spent_so_far_minor,
                "remaining_lifetime_budget_minor": remaining_budget,
                "available_system_scopes": all_scopes,
            }
        else:
            payload = {
                "authenticated": False,
                "granted_scopes": [],
                "max_spend_per_order_minor": None,
                "max_lifetime_spend_minor": None,
                "spent_so_far_minor": 0,
                "remaining_lifetime_budget_minor": None,
                "available_system_scopes": all_scopes,
            }

        return {
            "contents": [
                {
                    "uri": clean_uri,
                    "mimeType": "application/json",
                    "text": json.dumps(payload, default=str),
                }
            ]
        }

    if clean_uri == "paintacles://catalog/categories":
        categories = await category_service.list_categories(db, public=True)
        items = [
            McpCategorySummary(
                id=c.id,
                name=sanitize_for_agent(c.name, max_length=80),
                slug=c.slug,
            ).model_dump(mode="json")
            for c in categories
        ]
        text_data = json.dumps({"categories": items, "total": len(items)}, default=str)
        return {
            "contents": [
                {
                    "uri": clean_uri,
                    "mimeType": "application/json",
                    "text": text_data,
                }
            ]
        }

    if clean_uri == "paintacles://cart/active":
        if context.customer_id is None:
            raise InsufficientScopeError("cart:read")

        try:
            cart = await orders_service.get_active_cart(db, context.customer_id)
        except CartNotFoundError:
            cart = await orders_service.create_cart(db, context.customer_id)

        currency = await orders_service.resolve_currency(db, context.customer_id, None)
        view = await orders_service.cart_view(db, cart, currency)
        mcp_view = to_mcp_cart_view(view)
        return {
            "contents": [
                {
                    "uri": clean_uri,
                    "mimeType": "application/json",
                    "text": json.dumps(mcp_view.model_dump(mode="json"), default=str),
                }
            ]
        }

    if clean_uri.startswith("paintacles://orders/"):
        if context.customer_id is None:
            raise InsufficientScopeError("orders:read")

        sub = clean_uri.replace("paintacles://orders/", "").strip()
        if sub == "latest":
            orders, _ = await orders_repo.list_orders(db, context.customer_id, limit=1, offset=0)
            if not orders:
                raise AppError(404, "order_not_found", "No orders found for this customer")
            order = orders[0]
        else:
            try:
                order_id = UUID(sub)
                order = await orders_service.get_order(db, context.customer_id, order_id)
            except ValueError, OrderNotFoundError:
                raise AppError(404, "order_not_found", f"Order '{sub}' not found") from None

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

        return {
            "contents": [
                {
                    "uri": clean_uri,
                    "mimeType": "application/json",
                    "text": json.dumps(summary.model_dump(mode="json"), default=str),
                }
            ]
        }

    raise McpProtocolError(-32602, f"Resource URI '{uri}' not recognized")
