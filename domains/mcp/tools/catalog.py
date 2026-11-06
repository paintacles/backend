"""Catalog discovery and category navigation MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import frontend_base_url
from core.errors import AppError
from domains.catalog import category_service, rules
from domains.catalog import service as catalog_service
from domains.catalog.errors import ProductNotFoundError
from domains.catalog.models import ProductStatus
from domains.catalog.search_repository import SearchFilters
from domains.catalog.search_service import search
from domains.mcp.deps import AgentContext
from domains.mcp.sanitizer import sanitize_for_agent
from domains.mcp.schemas import (
    McpCategorySummary,
    McpProductDetail,
    McpProductSummary,
    McpVariantSummary,
)


def product_to_summary(product: Any) -> dict[str, Any]:
    """Serialize a catalog product to token-budgeted summary using canonical availability rules."""
    variants = product.variants or []
    min_price = min((v.price_minor for v in variants), default=0) if variants else 0
    thumb = product.images[0].url if product.images else None
    product_status = getattr(product, "status", None)
    in_stock = (
        any(rules.unavailable_reason(v, product_status, currency="USD") is None for v in variants)
        if variants
        else False
    )

    handle = getattr(product, "handle", None) or getattr(product, "slug", "")
    canonical_url = f"{frontend_base_url().rstrip('/')}/products/{handle}" if handle else None

    summary = McpProductSummary(
        id=product.id,
        title=sanitize_for_agent(product.title, max_length=120),
        slug=product.slug,
        url=canonical_url,
        price_minor=min_price,
        currency="USD",
        thumbnail_url=thumb,
        in_stock=in_stock,
        short_description=sanitize_for_agent(product.description or "", max_length=300),
    )
    return summary.model_dump(mode="json")


async def search_catalog(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Search active catalog products with optional category filtering and token budgeting."""
    _ = context
    raw_query = str(arguments.get("query") or "").strip() or None
    category_slug = arguments.get("category_slug")
    limit = min(max(int(arguments.get("limit", 10)), 1), 10)

    category_id = None
    if category_slug:
        cat = await category_service.resolve_filter(db, category_slug)
        if cat is not None:
            category_id = cat.id

    filters = SearchFilters(status=ProductStatus.ACTIVE, category_id=category_id)
    search_result = await search(
        db=db,
        raw_query=raw_query,
        filters=filters,
        sort="featured",
        page=1,
        page_size=limit,
        count_it=False,
        with_facets=False,
    )

    items = [product_to_summary(p) for p in search_result.products[:limit]]
    return {
        "content": [
            {
                "type": "text",
                "text": f"Found {len(items)} products matching query: {raw_query or 'all'}",
            }
        ],
        "products": items,
        "total": search_result.total,
        "isError": False,
    }


async def get_product_details(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Fetch complete variant breakdown and specifications for a single product."""
    _ = context
    ref = str(arguments.get("product_id_or_slug") or "").strip()
    if not ref:
        raise AppError(400, "invalid_parameter", "product_id_or_slug is required")

    product = None
    try:
        product_uuid = UUID(ref)
        product = await catalog_service.get_by_id(db, product_uuid)
    except ValueError, ProductNotFoundError:
        pass

    if product is None:
        try:
            product = await catalog_service.get_by_handle(db, ref)
        except ProductNotFoundError as exc:
            raise AppError(404, "product_not_found", f"Product '{ref}' not found") from exc

    variants = [
        McpVariantSummary(
            id=v.id,
            title=sanitize_for_agent(v.title, max_length=80),
            sku=v.sku,
            price_minor=v.price_minor,
            compare_at_minor=v.compare_at_minor,
            attributes=v.attributes or {},
        )
        for v in (product.variants or [])
    ]

    min_price = min((v.price_minor for v in variants), default=0) if variants else 0
    thumb = product.images[0].url if product.images else None
    handle = getattr(product, "handle", None) or getattr(product, "slug", "")
    canonical_url = f"{frontend_base_url().rstrip('/')}/products/{handle}" if handle else None

    detail = McpProductDetail(
        id=product.id,
        title=sanitize_for_agent(product.title, max_length=120),
        slug=product.slug,
        url=canonical_url,
        description=sanitize_for_agent(product.description or "", max_length=300),
        price_minor=min_price,
        currency="USD",
        thumbnail_url=thumb,
        variants=variants,
    )

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Product: {detail.title} ({len(variants)} variants available"
                    f"{f', URL: {detail.url}' if detail.url else ''})"
                ),
            }
        ],
        "product": detail.model_dump(mode="json"),
        "isError": False,
    }


async def list_categories(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """List public browse categories for taxonomy discovery."""
    _ = (arguments, context)
    categories = await category_service.list_categories(db, public=True)
    summaries = [
        McpCategorySummary(
            id=c.id,
            name=sanitize_for_agent(c.name, max_length=80),
            slug=c.slug,
        ).model_dump(mode="json")
        for c in categories
    ]

    return {
        "content": [{"type": "text", "text": f"Found {len(summaries)} categories"}],
        "categories": summaries,
        "isError": False,
    }
