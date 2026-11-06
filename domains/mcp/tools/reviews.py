"""Review and recommendation MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.catalog import recommendation_service
from domains.catalog import service as catalog_service
from domains.catalog.errors import ProductNotFoundError
from domains.mcp.deps import AgentContext
from domains.mcp.sanitizer import sanitize_for_agent, wrap_user_content
from domains.mcp.schemas import McpReviewSummary
from domains.mcp.tools.catalog import product_to_summary
from domains.reviews import service as reviews_service


async def get_product_reviews(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Retrieve public product reviews with XML prompt injection boundary protection."""
    _ = context
    raw_id = str(arguments.get("product_id") or "").strip()
    if not raw_id:
        raise AppError(400, "invalid_parameter", "product_id is required")

    try:
        product_id = UUID(raw_id)
    except ValueError:
        raise AppError(400, "invalid_parameter", "product_id must be a valid UUID") from None

    try:
        product = await catalog_service.get_by_id(db, product_id)
    except ProductNotFoundError:
        raise AppError(404, "product_not_found", f"Product '{product_id}' not found") from None

    limit = min(max(int(arguments.get("limit", 5)), 1), 5)

    reviews, total, avg_rating, count, _ = await reviews_service.list_public(
        db, product, sort="newest", limit=limit, offset=0
    )

    summaries = []
    for r in reviews[:limit]:
        # Enclose review comments inside secure XML boundaries
        safe_comment = wrap_user_content(r.body or "", tag="user_review")
        summaries.append(
            McpReviewSummary(
                rating=r.rating,
                author=sanitize_for_agent(r.author_name, max_length=60),
                comment=safe_comment,
                created_at=r.submitted_at,
            ).model_dump(mode="json")
        )

    return {
        "content": [
            {
                "type": "text",
                "text": f"Found {len(summaries)} reviews for {product.title} (Average: {avg_rating or 'N/A'})",
            }
        ],
        "reviews": summaries,
        "total": total,
        "average_rating": avg_rating,
        "review_count": count,
        "isError": False,
    }


async def get_cart_recommendations(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Provide trending and cross-sell recommendations complementary to current items."""
    limit = min(max(int(arguments.get("limit", 5)), 1), 5)

    if context.customer_id is not None and "cart:read" in context.scopes:
        recommended = await recommendation_service.for_cart(db, context.customer_id, limit=limit)
    else:
        recommended = await recommendation_service.trending(db, limit=limit)

    items = [product_to_summary(rec.product) for rec in recommended[:limit]]
    return {
        "content": [
            {
                "type": "text",
                "text": f"Recommended {len(items)} complementary or trending items",
            }
        ],
        "recommendations": items,
        "isError": False,
    }
