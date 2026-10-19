"""Promotion routes. The admin's CRUD, lifecycle and coupon issuing under `/admin/promotions`,
and the customer's coupon wallet under `/customers/me/coupons`.

Applying a code to a cart lives with the cart (orders/router.py). Every admin change is audited."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.promotions import repository, service
from domains.promotions.errors import (
    GrantExistsError,
    GrantNotFoundError,
    GrantStateError,
    PromotionCodeTakenError,
    PromotionLockedError,
    PromotionNotFoundError,
    PromotionScopeError,
    PromotionStateError,
    PromotionTermsError,
    PromotionWindowError,
    RecipientNotFoundError,
)
from domains.promotions.schemas import (
    AudienceResponse,
    CouponResponse,
    GrantAdminResponse,
    GrantCreate,
    GrantRevoke,
    PromotionCreate,
    PromotionResponse,
    PromotionUpdate,
)

admin_router = APIRouter(prefix="/admin/promotions", tags=["promotions"])
customer_router = APIRouter(prefix="/customers/me/coupons", tags=["promotions"])


def _http(exc: Exception) -> AppError:
    """One place that says how each domain error reaches the client."""
    if isinstance(exc, PromotionNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "promotion_not_found", str(exc))
    if isinstance(exc, GrantNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "coupon_not_found", str(exc))
    if isinstance(exc, RecipientNotFoundError):
        return AppError(
            status.HTTP_404_NOT_FOUND, "customer_not_found", str(exc), field="customer_id"
        )
    if isinstance(exc, PromotionCodeTakenError):
        return AppError(status.HTTP_409_CONFLICT, "promotion_code_taken", str(exc), field="code")
    if isinstance(exc, PromotionWindowError):
        field = "starts_at" if exc.code == "promotion_window_inverted" else "ends_at"
        return AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.code, str(exc), field=field)
    if isinstance(exc, PromotionLockedError):
        return AppError(
            status.HTTP_409_CONFLICT,
            "promotion_locked",
            str(exc),
            meta={"fields": exc.fields},
        )
    if isinstance(exc, PromotionStateError):
        return AppError(
            status.HTTP_409_CONFLICT,
            "promotion_state",
            str(exc),
            meta={"status": exc.status},
        )
    if isinstance(exc, PromotionTermsError):
        return AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "promotion_terms_invalid", str(exc))
    if isinstance(exc, PromotionScopeError):
        return AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "promotion_scope_unknown",
            str(exc),
            field="scope_ids",
            meta={"ids": [str(i) for i in exc.ids]},
        )
    if isinstance(exc, GrantExistsError):
        return AppError(status.HTTP_409_CONFLICT, "coupon_exists", str(exc))
    if isinstance(exc, GrantStateError):
        return AppError(
            status.HTTP_409_CONFLICT, "coupon_state", str(exc), meta={"status": exc.status}
        )
    raise exc


# -- admin -------------------------------------------------------------------------------


@admin_router.post("", response_model=PromotionResponse, status_code=201)
@limit("default")
async def create_promotion(
    request: Request,
    body: PromotionCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PromotionResponse:
    """A new promotion, as a draft (nothing applies until it is activated). `ends_at` is
    required and the window must be shorter than 90 days (`promotion_ttl_too_long`)."""
    _ = request
    try:
        promotion = await service.create_promotion(db, body, f"admin:{admin.id}")
    except (PromotionWindowError, PromotionCodeTakenError, PromotionScopeError) as exc:
        raise _http(exc) from exc
    await audit.record(
        db,
        admin,
        "promotion_created",
        "promotion",
        promotion.id,
        name=promotion.name,
        audience=promotion.audience,
        kind=promotion.kind,
        ends_at=promotion.ends_at.isoformat(),
    )
    return service.view(promotion)


@admin_router.get("", response_model=PaginatedResponse[PromotionResponse])
@limit("default")
async def list_promotions(
    request: Request,
    state: Literal["draft", "active", "expired", "archived"] | None = None,
    params: PaginationParams = Depends(pagination),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[PromotionResponse]:
    """Newest first. `state` filters on the stored status; each item's `state` says what it is
    right now (scheduled, live, expired)."""
    _ = (request, admin)
    rows, total = await repository.list_promotions(
        db, state, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build([service.view(p) for p in rows], total, params)


@admin_router.get("/{promotion_id}", response_model=PromotionResponse)
@limit("default")
async def get_promotion(
    request: Request,
    promotion_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PromotionResponse:
    _ = (request, admin)
    try:
        return service.view(await service.get(db, promotion_id))
    except PromotionNotFoundError as exc:
        raise _http(exc) from exc


@admin_router.patch("/{promotion_id}", response_model=PromotionResponse)
@limit("default")
async def update_promotion(
    request: Request,
    promotion_id: UUID,
    body: PromotionUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PromotionResponse:
    """Edit a promotion. While it is a draft anything can change. Once active only the wording,
    the end date and the caps can (409 `promotion_locked` names the rest). The end date is held
    to the same window rule as at creation, measured from the start."""
    _ = request
    try:
        promotion, changes = await service.update_promotion(db, promotion_id, body)
    except (
        PromotionNotFoundError,
        PromotionLockedError,
        PromotionStateError,
        PromotionTermsError,
        PromotionWindowError,
        PromotionCodeTakenError,
        PromotionScopeError,
    ) as exc:
        raise _http(exc) from exc
    if changes:
        await audit.record(
            db, admin, "promotion_updated", "promotion", promotion.id, changes=changes
        )
    return service.view(promotion)


@admin_router.post("/{promotion_id}/activate", response_model=PromotionResponse)
@limit("default")
async def activate_promotion(
    request: Request,
    promotion_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PromotionResponse:
    """Make a draft usable (from its start time). 409 `promotion_state` unless it is a draft;
    422 `promotion_ended` when its end date has passed."""
    _ = request
    try:
        promotion = await service.activate(db, promotion_id)
    except (PromotionNotFoundError, PromotionStateError, PromotionWindowError) as exc:
        raise _http(exc) from exc
    await audit.record(db, admin, "promotion_activated", "promotion", promotion.id)
    return service.view(promotion)


@admin_router.post("/{promotion_id}/archive", response_model=PromotionResponse)
@limit("default")
async def archive_promotion(
    request: Request,
    promotion_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PromotionResponse:
    """Stop a promotion for good. Coupons already issued stay on record (shown to their holders
    as withdrawn) and orders that already carry it are unaffected. There is no delete."""
    _ = request
    try:
        promotion = await service.archive(db, promotion_id)
    except (PromotionNotFoundError, PromotionStateError) as exc:
        raise _http(exc) from exc
    await audit.record(db, admin, "promotion_archived", "promotion", promotion.id)
    return service.view(promotion)


@admin_router.get("/{promotion_id}/audience", response_model=AudienceResponse)
@limit("default")
async def promotion_audience(
    request: Request,
    promotion_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AudienceResponse:
    """How many hold it, how many orders have used it (paid), have it unpaid, or released it."""
    _ = (request, admin)
    try:
        return await service.audience(db, promotion_id)
    except PromotionNotFoundError as exc:
        raise _http(exc) from exc


@admin_router.get("/{promotion_id}/grants", response_model=PaginatedResponse[GrantAdminResponse])
@limit("default")
async def list_grants(
    request: Request,
    promotion_id: UUID,
    params: PaginationParams = Depends(pagination),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[GrantAdminResponse]:
    _ = (request, admin)
    try:
        await service.get(db, promotion_id)
    except PromotionNotFoundError as exc:
        raise _http(exc) from exc
    rows, total = await repository.list_grants(
        db, promotion_id, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build(
        [GrantAdminResponse.model_validate(g) for g in rows], total, params
    )


@admin_router.post("/{promotion_id}/grants", response_model=GrantAdminResponse, status_code=201)
@limit("default")
async def issue_grant(
    request: Request,
    promotion_id: UUID,
    body: GrantCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> GrantAdminResponse:
    """Give one customer a coupon from a personal promotion, with the reason you reviewed them
    (kept for the admin, never shown to the customer). The coupon expires after `ttl_days`
    (default and limit: the configured promotion window) and never after the promotion."""
    _ = request
    try:
        grant = await service.issue_grant(
            db,
            promotion_id,
            body.customer_id,
            source="issued",
            reason=body.reason,
            issued_by=f"admin:{admin.id}",
            ttl_days=body.ttl_days,
        )
    except (
        PromotionNotFoundError,
        PromotionStateError,
        RecipientNotFoundError,
        GrantExistsError,
    ) as exc:
        raise _http(exc) from exc
    await audit.record(
        db,
        admin,
        "promotion_granted",
        "promotion",
        promotion_id,
        customer_id=str(body.customer_id),
        grant_id=str(grant.id),
        reason=body.reason,
        expires_at=grant.expires_at.isoformat(),
    )
    return GrantAdminResponse.model_validate(grant)


@admin_router.post("/{promotion_id}/grants/{grant_id}/revoke", response_model=GrantAdminResponse)
@limit("default")
async def revoke_grant(
    request: Request,
    promotion_id: UUID,
    grant_id: UUID,
    body: GrantRevoke,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> GrantAdminResponse:
    """Withdraw a coupon its holder has not used. 409 `coupon_state` once it is used, expired
    or already withdrawn. The holder sees it as archived (withdrawn)."""
    _ = request
    try:
        existing = await repository.get_grant_by_id(db, grant_id)
        if existing is None or existing.promotion_id != promotion_id:
            raise GrantNotFoundError(grant_id)
        grant = await service.revoke_grant(db, grant_id, f"admin:{admin.id}")
    except (GrantNotFoundError, GrantStateError) as exc:
        raise _http(exc) from exc
    await audit.record(
        db,
        admin,
        "promotion_grant_revoked",
        "promotion",
        promotion_id,
        grant_id=str(grant.id),
        customer_id=str(grant.customer_id),
        reason=body.reason,
    )
    return GrantAdminResponse.model_validate(grant)


# -- customer ----------------------------------------------------------------------------


@customer_router.get("", response_model=PaginatedResponse[CouponResponse])
@limit("default")
async def my_coupons(
    request: Request,
    state: Literal["available", "used", "archived"] | None = None,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CouponResponse]:
    """The signed-in customer's coupons, newest first. Coupons that ran out or were withdrawn
    are `archived`, never removed; used ones are `used`."""
    _ = request
    items, total = await service.wallet(
        db, UUID(payload.sub), state, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build(items, total, params)
