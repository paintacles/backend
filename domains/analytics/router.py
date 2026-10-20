"""Read-only business insights for administrators: one route, five named insights."""

from datetime import date

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.analytics import service
from domains.analytics.errors import InvalidRangeError
from domains.analytics.schemas import InsightName, InsightResponse

router = APIRouter(prefix="/admin/analytics", tags=["admin-analytics"])


@router.get("/insights/{name}", response_model=InsightResponse)
@limit("default")
async def read_insight(
    request: Request,
    name: InsightName,
    start: date | None = None,
    end: date | None = None,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> InsightResponse:
    try:
        result = await service.compute(db, name, start, end)
    except InvalidRangeError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_range", str(exc), field=exc.field
        ) from exc
    # Written only after the answer exists, so a refused read leaves no record.
    await audit.record(db, admin, "analytics.insight_read", "insight", name.value)
    return result
