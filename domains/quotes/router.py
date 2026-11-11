"""Customer-facing routes for submitting and viewing quote requests."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.rate_limit import limit
from core.security import TokenPayload
from domains.quotes import service
from domains.quotes.errors import (
    DeliveryDateTooSoonError,
    DuplicatePendingQuoteError,
    InactiveCatalogItemError,
    ProductNotFoundError,
    QuantityBelowMinimumError,
    TooManyCustomRequestsError,
    VariantNotFoundError,
)
from domains.quotes.schemas import (
    BulkQuoteCreateRequest,
    BulkQuoteResponse,
    CustomerQuotesListResponse,
    PersonalisationQuoteCreateRequest,
    PersonalisationQuoteResponse,
)

router = APIRouter(prefix="/quotes", tags=["quotes"])


@router.post(
    "/personalisation",
    response_model=PersonalisationQuoteResponse,
    status_code=status.HTTP_201_CREATED,
)
@limit("quote_write")
async def create_personalisation_quote(
    request: Request,
    body: PersonalisationQuoteCreateRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PersonalisationQuoteResponse:
    """Submit an assisted-sales inquiry to add custom text, change color, or transfer artwork to an exact variant."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.create_personalisation_quote(db, customer_id, body)
    except DuplicatePendingQuoteError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "duplicate_pending_request",
            "You already have a pending quote request for this item. We are reviewing it and will email you shortly.",
            field="variant_id",
            meta={"variant_id": str(exc.item_id)},
        ) from exc
    except (VariantNotFoundError, InactiveCatalogItemError) as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "variant_not_found",
            "That product variant is not available for customization.",
            field="variant_id",
        ) from exc


@router.post(
    "/bulk",
    response_model=BulkQuoteResponse,
    status_code=status.HTTP_201_CREATED,
)
@limit("quote_write")
async def create_bulk_quote(
    request: Request,
    body: BulkQuoteCreateRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> BulkQuoteResponse:
    """Submit an assisted-sales inquiry for a bulk volume order (20+ units)."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.create_bulk_quote(db, customer_id, body)
    except QuantityBelowMinimumError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "quantity_below_minimum",
            f"Bulk pricing starts at {exc.minimum} units. For smaller orders, please buy directly through the store.",
            field="quantity",
            meta={"minimum": exc.minimum, "provided": exc.quantity},
        ) from exc
    except DeliveryDateTooSoonError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "delivery_date_too_soon",
            "Target delivery date must be at least 7 days in the future to allow for production and freight transit.",
            field="target_delivery_date",
        ) from exc
    except DuplicatePendingQuoteError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "duplicate_pending_request",
            "You already have a pending bulk quote request for this product.",
            field="product_id",
            meta={"product_id": str(exc.item_id)},
        ) from exc
    except TooManyCustomRequestsError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "custom_request_limit",
            "You already have several custom design requests waiting. We will answer them before you send another.",
            meta={"limit": exc.limit},
        ) from exc
    except (ProductNotFoundError, InactiveCatalogItemError) as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "product_not_found",
            "That product is not available for bulk ordering.",
            field="product_id",
        ) from exc


@router.get("/me", response_model=CustomerQuotesListResponse)
@limit("default")
async def list_my_quotes(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerQuotesListResponse:
    """List all customisation and bulk quote requests submitted by the logged-in customer."""
    _ = request
    customer_id = UUID(payload.sub)
    return await service.get_customer_quotes(db, customer_id)
