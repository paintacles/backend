"""Webhook routes. Printify posts verify via HMAC and Printful ones via a shared token in the
URL path; all providers go through fetch-and-confirm in the service. Claim reads/transitions are
admin-only.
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
from shared.providers import ProviderError

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def _ingest(
    provider: str, request: Request, db: AsyncSession, token: str | None = None
) -> dict:
    raw_body = await request.body()
    if provider in ("printify", "printful"):
        try:
            if provider == "printify":
                service.check_printify_signature(raw_body, request.headers.get("X-Pfy-Signature"))
            else:
                service.check_printful_token(token)
        except BadSharedSecretError:
            raise AppError(
                status.HTTP_401_UNAUTHORIZED, "bad_webhook_signature", "Bad webhook signature"
            ) from None
        except RuntimeError:  # ConfigError: no secret in production, fail closed
            raise AppError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "provider_unconfigured",
                f"{provider.capitalize()} is not configured",
            ) from None
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except json.JSONDecodeError, UnicodeDecodeError:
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


@router.post("/printful/{token}", response_model=dict, status_code=202)
@limit("webhooks")
async def printful_hook(request: Request, token: str, db: AsyncSession = Depends(get_db)) -> dict:
    return await _ingest("printful", request, db, token)


@router.post("/printful", response_model=dict, status_code=202, include_in_schema=False)
@limit("webhooks")
async def printful_hook_no_token(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    # Dev convenience when no secret is set; with one set this is a 401 like any bad token.
    return await _ingest("printful", request, db, None)


@router.post("/test", response_model=dict, status_code=202)
@limit("webhooks")
async def test_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    # Dev/test path serving the TestAdapter shape.
    return await _ingest("test", request, db)


@router.post("/printify", response_model=dict, status_code=202)
@limit("webhooks")
async def printify_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    return await _ingest("printify", request, db)


@router.post("/brevo/{token}", response_model=dict, status_code=200)
@limit("webhooks")
async def brevo_hook(request: Request, token: str, db: AsyncSession = Depends(get_db)) -> dict:
    """Brevo delivery events (bounces, spam complaints, blocks). Brevo retries anything but a
    2xx, so 200 means "handled, duplicate or ignored"."""
    return await _brevo(request, db, token)


@router.post("/brevo", response_model=dict, status_code=200, include_in_schema=False)
@limit("webhooks")
async def brevo_hook_no_token(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    # Dev convenience when no secret is set; with one set this is a 401 like any bad token.
    return await _brevo(request, db, None)


async def _brevo(request: Request, db: AsyncSession, token: str | None) -> dict:
    raw_body = await request.body()
    try:
        service.check_brevo_token(token)
    except BadSharedSecretError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "bad_webhook_signature", "Bad webhook signature"
        ) from None
    except RuntimeError:  # ConfigError: no secret in production, fail closed
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", "Brevo is not configured"
        ) from None
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except json.JSONDecodeError, UnicodeDecodeError:
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be JSON"
        ) from None
    events = body if isinstance(body, list) else [body]
    if not events or not all(isinstance(event, dict) for event in events) or len(events) > 100:
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be a JSON object"
        )
    applied = 0
    for event in events:
        done, _ = await service.ingest_brevo(db, event)
        applied += int(done)
    return {"applied": applied, "received": len(events)}


@router.post("/flutterwave", response_model=dict, status_code=200)
@limit("webhooks")
async def flutterwave_hook(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    """Flutterwave v4 events. Flutterwave treats anything but 200 as a failure and
    retries (3x, 30 min apart), so 200 means "handled, duplicate or ignored" and
    every retryable problem answers non-200."""
    raw_body = await request.body()
    try:
        service.check_flutterwave_signature(raw_body, request.headers.get("flutterwave-signature"))
    except BadSharedSecretError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "bad_webhook_signature", "Bad webhook signature"
        ) from None
    except RuntimeError:  # ConfigError: provider unconfigured, fail closed
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "provider_unconfigured",
            "Flutterwave is not configured",
        ) from None
    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except json.JSONDecodeError, UnicodeDecodeError:
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be JSON"
        ) from None
    if not isinstance(body, dict):
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "bad_webhook_body", "Body must be a JSON object"
        )
    try:
        applied, note = await service.ingest_flutterwave(db, body)
    except ProviderError:
        # Could not confirm with Flutterwave right now: not handled, ask for a retry.
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "provider_unavailable",
            "Could not confirm the event with the provider; retry later",
        ) from None
    return {"applied": applied, "note": note}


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
