"""Pinterest catalog shopping feed router."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.rate_limit import limit
from domains.integrations.pinterest import service

router = APIRouter(prefix="/integrations/pinterest", tags=["integrations"])


@router.get(
    "/feed.xml",
    summary="Pinterest Shopping Catalog Feed",
    description="Returns product catalog in RSS 2.0 XML format for Pinterest catalog ingestion.",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "content": {"application/xml": {}},
            "description": "Valid RSS 2.0 catalog XML feed.",
        }
    },
)
@limit("default")
async def get_pinterest_feed(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Generate and return the XML feed for Pinterest Shopping."""
    _ = request
    feed_bytes = await service.generate_feed(db)
    return Response(
        content=feed_bytes,
        media_type="application/xml",
        headers={
            "Cache-Control": "public, max-age=3600, stale-while-revalidate=86400",
            "Content-Type": "application/xml; charset=utf-8",
        },
    )
