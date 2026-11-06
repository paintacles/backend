"""Customer shipping address discovery MCP tools for Paintacles."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from domains.customers import service as customers_service
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import McpAddressSummary


async def get_customer_addresses(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Retrieve saved shipping addresses for the customer with default flag."""
    _ = arguments
    if context.customer_id is None:
        raise InsufficientScopeError("addresses:read")

    addresses, total = await customers_service.list_addresses(
        db, context.customer_id, page=1, page_size=10
    )

    # Sort default address first for straightforward agent selection
    sorted_addresses = sorted(addresses, key=lambda a: not a.is_default)

    summaries = [
        McpAddressSummary(
            id=addr.id,
            label=sanitize_for_agent(addr.label or "", max_length=50) if addr.label else None,
            is_default=addr.is_default,
            first_name=sanitize_for_agent(addr.first_name or "", max_length=50)
            if addr.first_name
            else None,
            last_name=sanitize_for_agent(addr.last_name or "", max_length=50)
            if addr.last_name
            else None,
            line1=sanitize_for_agent(addr.line1 or "", max_length=100) if addr.line1 else None,
            city=sanitize_for_agent(addr.city, max_length=60),
            province=sanitize_for_agent(addr.province or "", max_length=60)
            if addr.province
            else None,
            country=addr.country.upper(),
            postal_code=sanitize_for_agent(addr.postal_code or "", max_length=20)
            if addr.postal_code
            else None,
        ).model_dump(mode="json")
        for addr in sorted_addresses
    ]

    return {
        "content": [
            {
                "type": "text",
                "text": f"Found {len(summaries)} saved shipping addresses (Total: {total})",
            }
        ],
        "addresses": summaries,
        "total": total,
        "isError": False,
    }
