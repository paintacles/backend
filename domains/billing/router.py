"""Billing routes: saved cards and invoices (customer scoped), admin listings.

Customers only ever see their own rows; another customer's id reads as 404.
Admin routes use the admin role and are read-only.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin, require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import TokenPayload
from domains.billing import service
from domains.billing.errors import CardNotFoundError, InvoiceNotFoundError
from domains.billing.schemas import (
    CreditNoteResponse,
    InvoiceResponse,
    SavedCardResponse,
)

router = APIRouter(prefix="/billing", tags=["billing"])


def _card_404(exc: CardNotFoundError) -> AppError:
    return AppError(status.HTTP_404_NOT_FOUND, "card_not_found", str(exc))


def _invoice_404(exc: InvoiceNotFoundError) -> AppError:
    return AppError(status.HTTP_404_NOT_FOUND, "invoice_not_found", str(exc))


@router.get("/cards", response_model=PaginatedResponse[SavedCardResponse])
@limit("default")
async def list_cards(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[SavedCardResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_cards(db, UUID(payload.sub), params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.delete("/cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
@limit("default")
async def delete_card(
    request: Request,
    card_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> Response:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        await service.delete_card(db, customer_id, card_id, actor=f"customer:{customer_id}")
    except CardNotFoundError as exc:
        raise _card_404(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/invoices", response_model=PaginatedResponse[InvoiceResponse])
@limit("default")
async def list_invoices(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[InvoiceResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_invoices(db, params.page, params.page_size, UUID(payload.sub))
    return PaginatedResponse.build(items, total, params)


@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
@limit("default")
async def get_invoice(
    request: Request,
    invoice_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> InvoiceResponse:
    _ = request
    try:
        return await service.get_invoice(db, invoice_id, UUID(payload.sub))
    except InvoiceNotFoundError as exc:
        raise _invoice_404(exc) from exc


@router.get("/orders/{order_id}/invoice", response_model=InvoiceResponse)
@limit("default")
async def get_order_invoice(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> InvoiceResponse:
    _ = request
    try:
        return await service.get_invoice_for_order(db, UUID(payload.sub), order_id)
    except InvoiceNotFoundError as exc:
        raise _invoice_404(exc) from exc


@router.get("/admin/invoices", response_model=PaginatedResponse[InvoiceResponse])
@limit("default")
async def admin_list_invoices(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[InvoiceResponse]:
    _ = request, payload
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_invoices(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.get("/admin/credit-notes", response_model=PaginatedResponse[CreditNoteResponse])
@limit("default")
async def admin_list_credit_notes(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CreditNoteResponse]:
    _ = request, payload
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_credit_notes(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)
