"""Webhook routes. Inbound provider posts verify via fetch-and-confirm in
the service; an optional operator shared secret gates all three endpoints.
Claim reads/transitions are admin-only.
"""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import TokenPayload
from domains.webhooks import service
from domains.webhooks.errors import (
    BadSharedSecretError,
    ClaimNotFoundError,
    UnknownProviderError,
)
from domains.webhooks.schemas import ClaimResponse, ClaimStatusUpdate, ProcessedEventResponse

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def _ingest(provider: str, request: Request, db: AsyncSession) -> dict:
    try:
        service.check_shared_secret(request.headers.get("X-Webhook-Secret"))
    except BadSharedSecretError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "bad_webhook_secret", "Bad webhook secret"
        ) from None
    raw_body = await request.body()
    if provider == "printify":
        try:
            service.check_printify_signature(raw_body, request.headers.get("X-Pfy-Signature"))
        except BadSharedSecretError:
            raise AppError(
                status.HTTP_401_UNAUTHORIZED, "bad_webhook_signature", "Bad webhook signature"
            ) from None
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be JSON"
        ) from None
    if not isinstance(body, dict):
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be a JSON object"
        )
    try:
        applied, note = await service.ingest(db, provider, body, actor=f"provider:{provider}")
    except UnknownProviderError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "unknown_provider", str(exc)) from exc
    except RuntimeError as exc:  # registry missing creds → provider unconfigured
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", str(exc)
        ) from exc
    return {"applied": applied, "note": note}


@router.post("/printful", response_model=dict, status_code=202)
@limit("webhooks")
async def printful_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    return await _ingest("printful", request, db)


@router.post("/test", response_model=dict, status_code=202)
@limit("webhooks")
async def test_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    # Dev/test path serving the TestAdapter shape.
    return await _ingest("test", request, db)


@router.post("/printify", response_model=dict, status_code=202)
@limit("webhooks")
async def printify_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    return await _ingest("printify", request, db)


@router.get("/claims", response_model=PaginatedResponse[ClaimResponse])
@limit("default")
async def list_claims(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ClaimResponse]:
    _ = request
    _ = payload
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_claims(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.post("/claims/{claim_id}/status", response_model=ClaimResponse)
@limit("default")
async def update_claim(
    request: Request,
    claim_id: UUID,
    body: ClaimStatusUpdate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ClaimResponse:
    _ = request
    try:
        return await service.update_claim(db, claim_id, body.status, actor=f"admin:{payload.sub}")
    except ClaimNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "claim_not_found", str(exc)) from exc
    except ValueError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "claim_transition_invalid", str(exc)) from exc


@router.get("/events", response_model=PaginatedResponse[ProcessedEventResponse])
@limit("default")
async def recent_events(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ProcessedEventResponse]:
    _ = request
    _ = payload
    from domains.webhooks import repository

    params = PaginationParams(page=page, page_size=page_size)
    items, total = await repository.recent_events(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)
