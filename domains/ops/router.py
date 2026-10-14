"""Internal ops routes (not versioned API): route-mode task pull."""

import os

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from workers.runner import run_pulled

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/tasks/pull", response_model=dict)
@limit("default")
async def pull_tasks(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """External cron hits this in serverless mode. Secret-guarded; claims
    due outbox rows and executes them inline."""
    _ = request
    expected = os.getenv("TASK_PULL_SECRET", "")
    if not expected:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "pull_unconfigured",
            "TASK_PULL_SECRET is not set",
        )
    import hmac

    if not x_task_secret or not hmac.compare_digest(x_task_secret, expected):
        raise AppError(status.HTTP_401_UNAUTHORIZED, "bad_task_secret", "Bad task secret")
    return await run_pulled(db, worker_id="route-pull", limit=10)
