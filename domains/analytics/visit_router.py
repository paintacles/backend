"""The public visit beacon. It takes no body and answers the same way for every caller, so
it cannot be used to learn how a visit was classified or whether it counted."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.rate_limit import limit
from domains.analytics import service

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.post("/visits", status_code=status.HTTP_204_NO_CONTENT)
@limit("visits")
async def report_visit(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    await service.report_visit(db, request.headers.get("user-agent"), request.headers)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
