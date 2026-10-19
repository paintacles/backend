"""Review routes: what the customer can review and has written, and the public list of approved
reviews for a product. Writes need a customer who bought the product and has had it delivered;
anything that does not match reads as "nothing to review here", never which part failed."""

from math import ceil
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
from domains.catalog import service as catalog_service
from domains.catalog.errors import ProductNotFoundError
from domains.catalog.models import ProductStatus
from domains.reviews import service
from domains.reviews.errors import (
    ReviewEditUsedError,
    ReviewEditWindowClosedError,
    ReviewExistsError,
    ReviewNotEditableError,
    ReviewNotFoundError,
    ReviewOrderNotEligibleError,
    ReviewTargetNotFoundError,
    ReviewWindowClosedError,
)
from domains.reviews.schemas import (
    BulkLine,
    BulkResult,
    MyReview,
    PublicReviewList,
    ReviewableOrder,
    ReviewBulkCreate,
    ReviewCreate,
    ReviewEdit,
)

router = APIRouter(prefix="/reviews", tags=["reviews"])


def _failure(exc: Exception) -> AppError:
    """One mapping for every customer-facing refusal, so a code means the same on every route."""
    table: dict[type[Exception], tuple[int, str]] = {
        ReviewTargetNotFoundError: (status.HTTP_404_NOT_FOUND, "review_target_not_found"),
        ReviewNotFoundError: (status.HTTP_404_NOT_FOUND, "review_not_found"),
        ReviewExistsError: (status.HTTP_409_CONFLICT, "review_exists"),
        ReviewWindowClosedError: (status.HTTP_409_CONFLICT, "review_window_closed"),
        ReviewOrderNotEligibleError: (status.HTTP_409_CONFLICT, "review_order_not_eligible"),
        ReviewEditUsedError: (status.HTTP_409_CONFLICT, "review_edit_used"),
        ReviewEditWindowClosedError: (status.HTTP_409_CONFLICT, "review_edit_window_closed"),
        ReviewNotEditableError: (status.HTTP_409_CONFLICT, "review_not_editable"),
    }
    code_status, code = table[type(exc)]
    message = str(exc) if code_status != status.HTTP_404_NOT_FOUND else "Nothing to review here"
    if isinstance(exc, ReviewNotFoundError):
        message = "Review not found"
    return AppError(code_status, code, message)


@router.get("/requests", response_model=PaginatedResponse[ReviewableOrder])
@limit("default")
async def list_reviewable(
    request: Request,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ReviewableOrder]:
    """Products the customer can still review, grouped by order, soonest-to-close first. The
    page counts products; an order can continue on the next page. Products already reviewed,
    orders that were cancelled or refunded, and products whose window has passed are not listed."""
    _ = request
    items, total = await service.list_reviewable(
        db, UUID(payload.sub), params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build(items, total, params)


@router.get("/mine", response_model=PaginatedResponse[MyReview])
@limit("default")
async def list_mine(
    request: Request,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[MyReview]:
    """The customer's own reviews in every status, newest first. `can_edit` says whether the one
    edit is still available."""
    _ = request
    items, total = await service.list_mine(
        db, UUID(payload.sub), params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build(items, total, params)


@router.post("", response_model=MyReview, status_code=status.HTTP_201_CREATED)
@limit("review_write")
async def create_review(
    request: Request,
    body: ReviewCreate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> MyReview:
    """Review a product from a delivered order. It is held for a quick check (`status: pending`)
    before it appears on the product page, and the customer is thanked by email."""
    _ = request
    try:
        review = await service.submit(db, UUID(payload.sub), body)
    except (
        ReviewTargetNotFoundError,
        ReviewExistsError,
        ReviewWindowClosedError,
        ReviewOrderNotEligibleError,
    ) as exc:
        raise _failure(exc) from exc
    return await service.view_mine(db, review)


@router.post("/bulk", response_model=BulkResult)
@limit("review_write")
async def create_reviews_for_order(
    request: Request,
    body: ReviewBulkCreate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> BulkResult:
    """Review several products of one order in one call. Each is stored as its own review (marked
    `bulk_checkout` when the order held more than one product); a result per product says
    `created` or the code that stopped it, and one failing never blocks the others."""
    _ = request
    try:
        results = await service.submit_bulk(db, UUID(payload.sub), body.order_id, body.reviews)
    except ReviewTargetNotFoundError as exc:
        raise _failure(exc) from exc
    lines = []
    for data, review, result in results:
        lines.append(
            BulkLine(
                product_id=data.product_id,
                result=result,
                review=await service.view_mine(db, review) if review is not None else None,
            )
        )
    return BulkResult(order_id=body.order_id, items=lines)


@router.patch("/{review_id}", response_model=MyReview)
@limit("review_write")
async def edit_review(
    request: Request,
    review_id: UUID,
    body: ReviewEdit,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> MyReview:
    """Edit your review once, within 14 days of writing it. The edit sends it back to the quick
    check, so an approved review stops showing until it is approved again. After that, contact
    support."""
    _ = request
    try:
        review = await service.edit_once(db, UUID(payload.sub), review_id, body)
    except (
        ReviewNotFoundError,
        ReviewEditUsedError,
        ReviewEditWindowClosedError,
        ReviewNotEditableError,
    ) as exc:
        raise _failure(exc) from exc
    return await service.view_mine(db, review)


@router.get("/products/{handle}", response_model=PublicReviewList)
@limit("default")
async def list_product_reviews(
    request: Request,
    handle: str,
    sort: Literal["newest", "highest", "lowest"] = "newest",
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PublicReviewList:
    """Approved reviews of a live product, with its average and the count per star. Nothing that
    is pending, rejected or hidden is ever returned. `handle` is the product's `handle`."""
    _ = request
    try:
        product = await catalog_service.get_by_handle(db, handle)
    except ProductNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "product_not_found", "Product not found") from exc
    if product.status != ProductStatus.ACTIVE:
        raise AppError(status.HTTP_404_NOT_FOUND, "product_not_found", "Product not found")
    items, total, avg, count, per_star = await service.list_public(
        db, product, sort, params.page_size, (params.page - 1) * params.page_size
    )
    return PublicReviewList(
        items=items,
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=ceil(total / params.page_size),
        rating_avg=avg,
        rating_count=count,
        breakdown=per_star,
    )
