"""Review moderation for staff under `/admin/reviews`: the queue, every status change with its
history, the public store reply, corrections, and recording a review a customer sent by email.
Every change is audited."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.reviews import service
from domains.reviews.errors import (
    InjectionRefusedError,
    InvalidReviewTransitionError,
    ReviewNotFoundError,
)
from domains.reviews.models import ReviewSource, ReviewStatus
from domains.reviews.schemas import (
    AdminEdit,
    AdminReview,
    AdminReviewDetail,
    InjectRequest,
    ModerateRequest,
    ReplyRequest,
)

router = APIRouter(prefix="/admin/reviews", tags=["admin-reviews"])

_REFUSALS = {
    "order_item_not_found": (status.HTTP_404_NOT_FOUND, "Order item not found"),
    "order_not_eligible": (status.HTTP_409_CONFLICT, "The order was cancelled or refunded"),
    "order_not_delivered": (status.HTTP_409_CONFLICT, "The order has not been delivered"),
    "customer_deleted": (status.HTTP_409_CONFLICT, "The customer's account was deleted"),
    "review_exists": (status.HTTP_409_CONFLICT, "This customer already reviewed this product"),
}


def _not_found(review_id: UUID) -> AppError:
    return AppError(
        status.HTTP_404_NOT_FOUND,
        "review_not_found",
        "Review not found",
        meta={"id": str(review_id)},
    )


@router.get("", response_model=PaginatedResponse[AdminReview])
@limit("default")
async def list_reviews(
    request: Request,
    status_filter: Literal["pending", "approved", "rejected", "hidden"] | None = None,
    flagged: bool | None = None,
    product_id: UUID | None = None,
    source: Literal["customer", "admin_entered"] | None = None,
    bulk_checkout: bool | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    params: PaginationParams = Depends(pagination),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdminReview]:
    """The moderation queue. Pending reviews come first, oldest waiting at the top, then the rest
    by age. Every review is here whatever its status."""
    _ = (request, admin)
    items, total = await service.admin_list(
        db,
        params.page_size,
        (params.page - 1) * params.page_size,
        status=ReviewStatus(status_filter) if status_filter else None,
        flagged=flagged,
        product_id=product_id,
        source=ReviewSource(source) if source else None,
        bulk_checkout=bulk_checkout,
        since=since,
        until=until,
    )
    return PaginatedResponse.build(items, total, params)


@router.get("/{review_id}", response_model=AdminReviewDetail)
@limit("default")
async def get_review(
    request: Request,
    review_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReviewDetail:
    """One review with its full history: who changed what, when, and why."""
    _ = (request, admin)
    try:
        return await service.admin_detail(db, review_id)
    except ReviewNotFoundError as exc:
        raise _not_found(review_id) from exc


@router.post("/{review_id}/moderate", response_model=AdminReviewDetail)
@limit("default")
async def moderate_review(
    request: Request,
    review_id: UUID,
    body: ModerateRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReviewDetail:
    """Move a review between statuses: pending to approved or rejected; approved to hidden or back
    to pending; rejected to approved or pending; hidden to approved. Only approved reviews are
    public and count toward the product's average."""
    _ = request
    try:
        await service.moderate(
            db, str(admin.id), review_id, ReviewStatus(body.to_status), body.note
        )
    except ReviewNotFoundError as exc:
        raise _not_found(review_id) from exc
    except InvalidReviewTransitionError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "review_invalid_transition",
            str(exc),
            meta={"from": exc.current, "to": exc.wanted},
        ) from exc
    await audit.record(
        db, admin, "review_moderated", "review", review_id, to_status=body.to_status, note=body.note
    )
    return await service.admin_detail(db, review_id)


@router.put("/{review_id}/reply", response_model=AdminReviewDetail)
@limit("default")
async def set_reply(
    request: Request,
    review_id: UUID,
    body: ReplyRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReviewDetail:
    """Write (or replace) the shop's public answer shown under the review."""
    _ = request
    try:
        await service.set_reply(db, str(admin.id), review_id, body.text)
    except ReviewNotFoundError as exc:
        raise _not_found(review_id) from exc
    await audit.record(db, admin, "review_reply_set", "review", review_id)
    return await service.admin_detail(db, review_id)


@router.delete("/{review_id}/reply", status_code=status.HTTP_204_NO_CONTENT)
@limit("default")
async def clear_reply(
    request: Request,
    review_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Remove the shop's public answer."""
    _ = request
    try:
        await service.clear_reply(db, str(admin.id), review_id)
    except ReviewNotFoundError as exc:
        raise _not_found(review_id) from exc
    await audit.record(db, admin, "review_reply_cleared", "review", review_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{review_id}", response_model=AdminReviewDetail)
@limit("default")
async def edit_review(
    request: Request,
    review_id: UUID,
    body: AdminEdit,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReviewDetail:
    """Correct a review's stars, title or text at any time (a customer asked, or a typo). Needs a
    note. It does not use up the customer's own edit."""
    _ = request
    try:
        await service.admin_edit(db, str(admin.id), review_id, body)
    except ReviewNotFoundError as exc:
        raise _not_found(review_id) from exc
    await audit.record(db, admin, "review_edited", "review", review_id, note=body.note)
    return await service.admin_detail(db, review_id)


@router.post("/inject", response_model=AdminReviewDetail, status_code=status.HTTP_201_CREATED)
@limit("default")
async def inject_review(
    request: Request,
    body: InjectRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReviewDetail:
    """Record a review the customer sent by email. It must name a real, delivered order item of a
    customer who has not reviewed that product; the time window does not apply. It is stored with
    `source: admin_entered`, the customer is told, and `customer_consented` must be true."""
    _ = request
    try:
        review = await service.inject(db, str(admin.id), body)
    except InjectionRefusedError as exc:
        code_status, message = _REFUSALS[exc.reason]
        raise AppError(code_status, f"inject_{exc.reason}", message) from exc
    await audit.record(
        db, admin, "review_injected", "review", review.id, order_item_id=str(body.order_item_id)
    )
    return await service.admin_detail(db, review.id)
