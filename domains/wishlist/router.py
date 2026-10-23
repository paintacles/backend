"""Wishlist routes. Customer only; every row is the caller's own, and another customer's item
reads as not found. Saving is variant based: the size and colour picked is what is kept."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.orders import service as orders_service
from domains.orders.errors import UnsupportedCurrencyError
from domains.wishlist import service
from domains.wishlist.errors import (
    ItemUnavailableError,
    SpecChangedError,
    SpecTokenInvalidError,
    VariantNotFoundError,
    WishlistFullError,
    WishlistItemNotFoundError,
)
from domains.wishlist.schemas import (
    CartPreview,
    MergeResult,
    MoveResult,
    MoveToCart,
    WishlistAdd,
    WishlistMerge,
    WishlistProductGroup,
)

router = APIRouter(prefix="/wishlist", tags=["wishlist"])


def _not_found(exc: WishlistItemNotFoundError) -> AppError:
    return AppError(
        status.HTTP_404_NOT_FOUND,
        "wishlist_item_not_found",
        "That item is not on your wishlist",
        meta={"variant_id": str(exc.variant_id)},
    )


def _currency_error(exc: UnsupportedCurrencyError) -> AppError:
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "unsupported_currency", str(exc), field="currency"
    )


@router.get("", response_model=PaginatedResponse[WishlistProductGroup])
@limit("default")
async def list_wishlist(
    request: Request,
    currency: str | None = None,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[WishlistProductGroup]:
    """Saved variants grouped by product, newest first, including ones that cannot be bought
    right now (each says so in `availability`). `page_size` counts saved variants, so a group can
    be split across pages."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await orders_service.resolve_currency(db, customer_id, currency)
    except UnsupportedCurrencyError as exc:
        raise _currency_error(exc) from exc
    groups, total = await service.list_wishlist(
        db, customer_id, code, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build(groups, total, params)


@router.post(
    "/items",
    status_code=status.HTTP_201_CREATED,
    response_model=dict,
    responses={
        status.HTTP_200_OK: {
            "model": dict,
            "description": "The variant was already on the wishlist.",
        }
    },
)
@limit("default")
async def add_item(
    request: Request,
    body: WishlistAdd,
    response: Response,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Save a variant. 201 when newly saved, 200 when it was already saved."""
    _ = request
    try:
        added = await service.add_item(db, UUID(payload.sub), body.variant_id)
    except VariantNotFoundError as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "variant_not_found",
            "That item cannot be saved",
            field="variant_id",
        ) from exc
    except WishlistFullError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "wishlist_full",
            str(exc),
            meta={"limit": exc.limit},
        ) from exc
    if not added:
        response.status_code = status.HTTP_200_OK
    return {"variant_id": str(body.variant_id), "added": added}


@router.post("/merge", response_model=MergeResult)
@limit("default")
async def merge_items(
    request: Request,
    body: WishlistMerge,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> MergeResult:
    """Carry over variants a visitor saved before signing in (up to 20). Each id gets its own
    result; one that cannot be saved never fails the rest."""
    _ = request
    return await service.merge_items(db, UUID(payload.sub), body.variant_ids)


@router.delete("/items/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
@limit("default")
async def remove_item(
    request: Request,
    variant_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Remove a saved variant. Safe to repeat."""
    _ = request
    await service.remove_item(db, UUID(payload.sub), variant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/items/{variant_id}/cart-preview", response_model=CartPreview)
@limit("default")
async def cart_preview(
    request: Request,
    variant_id: UUID,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartPreview:
    """The size, options and price to confirm before moving a saved variant to the cart, with
    the `spec_token` that move requires (null when the variant cannot be bought now)."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await orders_service.resolve_currency(db, customer_id, currency)
        return await service.cart_preview(db, customer_id, variant_id, code)
    except UnsupportedCurrencyError as exc:
        raise _currency_error(exc) from exc
    except WishlistItemNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post("/items/{variant_id}/move-to-cart", response_model=MoveResult)
@limit("default")
async def move_to_cart(
    request: Request,
    variant_id: UUID,
    body: MoveToCart,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> MoveResult:
    """Move a saved variant to the cart, once. Needs the `spec_token` from the preview; if the
    options or price changed since, `409 wishlist_spec_changed` carries the fresh preview. The
    saved item is removed in the same step."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await orders_service.resolve_currency(db, customer_id, currency)
        return await service.move_to_cart(
            db, customer_id, variant_id, body.spec_token, body.quantity, code
        )
    except UnsupportedCurrencyError as exc:
        raise _currency_error(exc) from exc
    except WishlistItemNotFoundError as exc:
        raise _not_found(exc) from exc
    except SpecTokenInvalidError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "spec_token_invalid",
            "Please confirm the item again",
            field="spec_token",
        ) from exc
    except SpecChangedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "wishlist_spec_changed",
            "This item changed. Please confirm it again",
            meta={"preview": exc.preview.model_dump(mode="json")},
        ) from exc
    except ItemUnavailableError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "currency_unavailable"
            if exc.reason == "currency_unavailable"
            else "variant_unavailable",
            str(exc),
            meta={"variant_id": str(exc.variant_id), "reason": exc.reason},
        ) from exc
