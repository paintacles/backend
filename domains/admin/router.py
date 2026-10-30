"""Admin routes. All writes need reason + confirmed=true; all reads and
writes need the admin role.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.admin import audit, service
from domains.admin.deps import current_admin
from domains.admin.errors import (
    OverrideNotAllowedError,
    RateChangeTooLargeError,
    UnconfirmedError,
    UnsupportedRateCurrencyError,
)
from domains.admin.models import Admin
from domains.admin.schemas import (
    AdminCustomerDetail,
    AdminCustomerSummary,
    CancelAfterRouteRequest,
    CurrencyRateRequest,
    CurrencyRateResponse,
    CurrencyRatesResponse,
    ForceFulfillRequest,
    MarkWarningsRead,
    OverrideTotalRequest,
    PrintifyDiscoverReport,
    PrintifyDiscoverRequest,
    PrintifyImportRequest,
    ReasonedRequest,
    RefreshAllReport,
    ReviewQueueResponse,
    SyncReport,
    SyncRequest,
    SyncWarningResponse,
    UnreadWarningCount,
    WarningsMarked,
)
from domains.fulfillment.errors import (
    CancelNotAllowedError,
    FulfillmentNotFoundError,
    IllegalFulfillmentTransitionError,
)
from domains.fulfillment.schemas import FulfillmentResponse
from domains.ops import service as ops_service
from domains.orders.errors import OrderNotFoundError
from domains.orders.schemas import OrderResponse
from shared.providers import ProviderError

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/review-queue", response_model=ReviewQueueResponse)
@limit("default")
async def review_queue(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ReviewQueueResponse:
    _ = request
    _ = payload
    return ReviewQueueResponse(items=await service.review_queue(db))


@router.post("/orders/{order_id}/override-total", response_model=OrderResponse)
@limit("default")
async def override_total(
    request: Request,
    order_id: UUID,
    body: OverrideTotalRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    _ = request
    try:
        order = await service.override_total(
            db,
            order_id,
            body.new_total_minor,
            body.reason,
            body.confirmed,
            actor=f"admin:{payload.sub}",
        )
        return OrderResponse.model_validate(order)
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except OverrideNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "override_not_allowed", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc


@router.post("/orders/{order_id}/force-fulfilled", response_model=FulfillmentResponse)
@limit("default")
async def force_fulfilled(
    request: Request,
    order_id: UUID,
    body: ForceFulfillRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        fulfillment = await service.force_fulfilled(
            db, order_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
        )
        return FulfillmentResponse.model_validate(fulfillment)
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc
    except IllegalFulfillmentTransitionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc


@router.post("/orders/{order_id}/cancel-after-route", response_model=FulfillmentResponse)
@limit("default")
async def cancel_after_route(
    request: Request,
    order_id: UUID,
    body: CancelAfterRouteRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        fulfillment = await service.cancel_after_route(
            db, order_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
        )
        return FulfillmentResponse.model_validate(fulfillment)
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc
    except CancelNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cancel_not_allowed", str(exc)) from exc
    except ProviderError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "provider_cancel_failed", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc


def _sync_report(product_id: UUID, slug: str, report: dict) -> SyncReport:
    """Format a sync execution report into a SyncReport response envelope.

    :param product_id: Synced product UUID.
    :param slug: Product URL handle slug.
    :param report: Dictionary summary of synchronization metrics and actions.
    :return: Formatted SyncReport instance.
    """
    return SyncReport(product_id=str(product_id), slug=slug, report=report)


@router.post("/sync/printify/import", response_model=SyncReport)
@limit("default")
async def printify_import(
    request: Request,
    body: PrintifyImportRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> SyncReport:
    """Import a Printify shop product (content + availability, one pass)."""
    _ = request
    from domains.catalog.errors import (
        ProductNotFoundError,
        ProviderPayloadError,
        SkuConflictError,
    )

    try:
        product, report = await service.printify_import(
            db,
            body.printify_product_id,
            body.reason,
            body.confirmed,
            actor=f"admin:{admin.id}",
            mirror_images=body.mirror_images,
        )
    except SkuConflictError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "sync_conflict", str(exc)) from exc
    except ProviderPayloadError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_payload_invalid", str(exc)
        ) from exc
    except ProductNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "printify_product_not_found", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except RuntimeError as exc:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "printify_imported",
        "product",
        product.id,
        printify_product_id=body.printify_product_id,
        reason=body.reason,
        mirror_images=body.mirror_images,
    )
    return _sync_report(product.id, product.slug, report)


@router.post("/sync/printify/products/{product_id}/refresh", response_model=SyncReport)
@limit("default")
async def printify_refresh(
    request: Request,
    product_id: UUID,
    body: SyncRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> SyncReport:
    """Content sync: changed rows only, merchandising untouched."""
    _ = request
    from domains.catalog.errors import ProductNotFoundError, ProviderPayloadError, SkuConflictError

    try:
        product, report = await service.printify_refresh(
            db,
            product_id,
            body.reason,
            body.confirmed,
            actor=f"admin:{admin.id}",
            mirror_images=body.mirror_images,
        )
    except ProductNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except SkuConflictError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "sync_conflict", str(exc)) from exc
    except ProviderPayloadError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_payload_invalid", str(exc)
        ) from exc
    except ValueError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "sync_not_linked", str(exc)) from exc
    except RuntimeError as exc:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "printify_refreshed",
        "product",
        product.id,
        reason=body.reason,
        mirror_images=body.mirror_images,
    )
    return _sync_report(product.id, product.slug, report)


@router.post("/sync/printify/refresh-all", response_model=RefreshAllReport)
@limit("default")
async def printify_refresh_all(
    request: Request,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> RefreshAllReport:
    """Queue a content refresh for every Printify product; the task runner does the work."""
    _ = request
    try:
        counts = await service.printify_refresh_all(
            db, body.reason, body.confirmed, actor=f"admin:{admin.id}"
        )
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    await audit.record(
        db, admin, "printify_refresh_all_queued", None, None, reason=body.reason, **counts
    )
    return RefreshAllReport(**counts)


@router.post("/sync/printify/discover", response_model=PrintifyDiscoverReport)
@limit("default")
async def printify_discover(
    request: Request,
    body: PrintifyDiscoverRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PrintifyDiscoverReport:
    """Discover all products from Printify: import missing items and refresh existing ones."""
    _ = request
    try:
        report = await service.printify_discover(
            db,
            body.reason,
            body.confirmed,
            actor=f"admin:{admin.id}",
            mirror_images=body.mirror_images,
            sync_now=body.sync_now,
            refresh_existing=body.refresh_existing,
        )
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except RuntimeError as exc:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "printify_discovered",
        None,
        None,
        reason=body.reason,
        discovered=report["discovered"],
        imported=report["imported"],
        imported_queued=report["imported_queued"],
        refreshed=report["refreshed"],
        refreshed_queued=report["refreshed_queued"],
        already_queued=report["already_queued"],
        skipped_existing=report["skipped_existing"],
        refresh_existing=body.refresh_existing,
        sync_now=body.sync_now,
    )
    return PrintifyDiscoverReport(**report)


@router.post("/sync/printify/products/{product_id}/availability", response_model=SyncReport)
@limit("default")
async def printify_availability(
    request: Request,
    product_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> SyncReport:
    """Availability sync: flags + inventory levels only, no content writes."""
    _ = request
    from domains.catalog.errors import ProductNotFoundError

    try:
        product, report = await service.printify_availability(
            db, product_id, body.reason, body.confirmed, actor=f"admin:{admin.id}"
        )
    except ProductNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ValueError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "sync_not_linked", str(exc)) from exc
    except RuntimeError as exc:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unconfigured", str(exc)
        ) from exc
    await audit.record(
        db, admin, "printify_availability_synced", "product", product.id, reason=body.reason
    )
    return _sync_report(product.id, product.slug, report)


@router.put("/currency-rates/{currency}", response_model=CurrencyRateResponse)
@limit("default")
async def set_currency_rate(
    request: Request,
    currency: str,
    body: CurrencyRateRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CurrencyRateResponse:
    """Set the rate that derives a currency's prices from USD (units per 1 USD)."""
    _ = request
    try:
        rate = await service.set_currency_rate(
            db,
            currency.upper(),
            body.per_usd,
            body.round_step_minor,
            body.reason,
            body.confirmed,
            body.allow_large_change,
            actor=f"admin:{admin.id}",
        )
    except UnsupportedRateCurrencyError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unsupported_currency",
            str(exc),
            field="currency",
        ) from exc
    except RateChangeTooLargeError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "rate_change_too_large", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "currency_rate_set",
        "currency",
        currency.upper(),
        per_usd=str(body.per_usd),
        reason=body.reason,
    )
    return rate


@router.get("/currency-rates", response_model=CurrencyRatesResponse)
@limit("default")
async def list_currency_rates(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CurrencyRatesResponse:
    _ = request
    _ = payload
    return await service.list_currency_rates(db)


@router.get("/customers", response_model=PaginatedResponse[AdminCustomerSummary])
@limit("default")
async def list_customers(
    request: Request,
    email: str | None = None,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdminCustomerSummary]:
    """Find customers by email prefix. Phones are masked here; open one to see it in full."""
    _ = request
    _ = payload
    items, total = await service.list_customers(db, email, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.get("/customers/{customer_id}", response_model=AdminCustomerDetail)
@limit("default")
async def get_customer(
    request: Request,
    customer_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminCustomerDetail:
    """The customer with the phone in full. Every call writes an access-log row."""
    _ = request
    from domains.customers.errors import InvalidCredentialsError

    try:
        return await service.get_customer_for_admin(db, customer_id, f"admin:{payload.sub}")
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "customer_not_found", "Customer not found"
        ) from None


# --- sync warnings -----------------------------------------------------------------------


@router.get("/sync-warnings", response_model=PaginatedResponse[SyncWarningResponse])
@limit("default")
async def list_sync_warnings(
    request: Request,
    unread: bool | None = None,
    kind: str | None = Query(None, min_length=1, max_length=64),
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[SyncWarningResponse]:
    """What provider syncs did that an admin should know about, newest first. `unread=true`
    shows only the unread, `unread=false` only the read; `kind` narrows to one sort of warning
    (for example `highlight_removed`, a product taken off the store highlights because it can
    no longer be bought)."""
    _ = request
    _ = payload
    items, total = await ops_service.list_warnings(
        db,
        unread=unread,
        kind=kind,
        limit=params.page_size,
        offset=(params.page - 1) * params.page_size,
    )
    return PaginatedResponse.build(
        [SyncWarningResponse.model_validate(w) for w in items], total, params
    )


@router.get("/sync-warnings/unread-count", response_model=UnreadWarningCount)
@limit("default")
async def unread_sync_warnings(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UnreadWarningCount:
    """How many warnings are unread (for a badge)."""
    _ = request
    _ = payload
    return UnreadWarningCount(unread=await ops_service.unread_warning_count(db))


@router.post("/sync-warnings/read", response_model=WarningsMarked)
@limit("default")
async def mark_sync_warnings_read(
    request: Request,
    body: MarkWarningsRead,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> WarningsMarked:
    """Mark the named warnings read (`ids`), or every unread one (`all: true`). Ones already
    read are left as they were. Answers how many changed."""
    _ = request
    marked = await ops_service.mark_warnings_read(db, admin.email, ids=body.ids)
    if marked:
        await audit.record(
            db,
            admin,
            "sync_warnings_marked_read",
            "sync_warning",
            body.ids[0] if body.ids and len(body.ids) == 1 else None,
            count=marked,
            all=True if body.all else None,
        )
    return WarningsMarked(marked=marked)


@router.post("/sync-warnings/{warning_id}/read", response_model=SyncWarningResponse)
@limit("default")
async def mark_sync_warning_read(
    request: Request,
    warning_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> SyncWarningResponse:
    """Mark one warning read (404 if it does not exist; reading it twice is fine)."""
    _ = request
    warning = await ops_service.get_warning(db, warning_id)
    if warning is None:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "warning_not_found", f"warning not found: {warning_id}"
        )
    if warning.read_at is None:
        await ops_service.mark_warnings_read(db, admin.email, ids=[warning_id])
        await db.refresh(warning)
        await audit.record(
            db, admin, "sync_warnings_marked_read", "sync_warning", warning_id, count=1
        )
    return SyncWarningResponse.model_validate(warning)
