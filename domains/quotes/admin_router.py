"""Admin routes for reviewing and resolving assisted-sales quotes."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.quotes import repository, service
from domains.quotes.errors import (
    DeclineReasonRequiredError,
    InvalidQuoteTransitionError,
    QuoteNotFoundError,
)
from domains.quotes.models import QuoteStatus
from domains.quotes.schemas import (
    AdminQuotePageResponse,
    BulkQuoteResponse,
    PersonalisationQuoteResponse,
    QuoteAdminUpdateRequest,
)

router = APIRouter(prefix="/admin/quotes", tags=["admin-quotes"])


@router.get("", response_model=AdminQuotePageResponse)
@limit("default")
async def list_quotes(
    request: Request,
    quote_type: Literal["all", "personalisation", "bulk"] = "all",
    quote_status: QuoteStatus | None = Query(QuoteStatus.PENDING, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminQuotePageResponse:
    """List quotes waiting for staff review or previously handled, paginated."""
    _ = (request, admin)
    return await service.list_quotes_for_admin(
        db, quote_type=quote_type, status=quote_status, page=page, page_size=page_size
    )


@router.get("/personalisation/{quote_id}", response_model=PersonalisationQuoteResponse)
@limit("default")
async def get_personalisation_quote(
    request: Request,
    quote_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PersonalisationQuoteResponse:
    """Fetch details of a specific personalisation quote."""
    _ = (request, admin)
    quote = await repository.get_personalisation_by_id(db, quote_id)
    if quote is None:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "quote_not_found",
            "Personalisation quote not found.",
            field="quote_id",
        )
    return service._to_personalisation_response(quote)


@router.patch("/personalisation/{quote_id}", response_model=PersonalisationQuoteResponse)
@limit("default")
async def update_personalisation_quote(
    request: Request,
    quote_id: UUID,
    body: QuoteAdminUpdateRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PersonalisationQuoteResponse:
    """Update personalisation quote status (completed or declined), add internal notes, or decline with notice."""
    _ = request
    try:
        return await service.admin_update_personalisation_quote(db, admin, quote_id, body)
    except QuoteNotFoundError as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "quote_not_found",
            "Personalisation quote not found.",
            field="quote_id",
        ) from exc
    except InvalidQuoteTransitionError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "invalid_quote_transition",
            f"Cannot change quote status from {exc.from_status} to {exc.to_status}.",
            field="status",
        ) from exc
    except DeclineReasonRequiredError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "decline_reason_required",
            "A decline reason is required when marking a quote as declined.",
            field="decline_reason",
        ) from exc


@router.get("/bulk/{quote_id}", response_model=BulkQuoteResponse)
@limit("default")
async def get_bulk_quote(
    request: Request,
    quote_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BulkQuoteResponse:
    """Fetch details of a specific bulk order quote."""
    _ = (request, admin)
    quote = await repository.get_bulk_by_id(db, quote_id)
    if quote is None:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "quote_not_found", "Bulk quote not found.", field="quote_id"
        )
    return service._to_bulk_response(quote)


@router.patch("/bulk/{quote_id}", response_model=BulkQuoteResponse)
@limit("default")
async def update_bulk_quote(
    request: Request,
    quote_id: UUID,
    body: QuoteAdminUpdateRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BulkQuoteResponse:
    """Update bulk quote status (completed or declined), add internal notes, or decline with notice."""
    _ = request
    try:
        return await service.admin_update_bulk_quote(db, admin, quote_id, body)
    except QuoteNotFoundError as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "quote_not_found", "Bulk quote not found.", field="quote_id"
        ) from exc
    except InvalidQuoteTransitionError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "invalid_quote_transition",
            f"Cannot change quote status from {exc.from_status} to {exc.to_status}.",
            field="status",
        ) from exc
    except DeclineReasonRequiredError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "decline_reason_required",
            "A decline reason is required when marking a quote as declined.",
            field="decline_reason",
        ) from exc
