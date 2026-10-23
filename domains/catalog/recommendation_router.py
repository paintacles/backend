"""Recommendation routes. Reads are public and cacheable (the list is the same for every
shopper); the cart and account picks are the caller's own and never cached. Overrides and
status are admin only."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin, require_customer
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.catalog import recommendation_jobs, service
from domains.catalog import recommendation_repository as repo
from domains.catalog import recommendation_service as recommend
from domains.catalog.errors import (
    CollectionNotFoundError,
    PinOrderMismatchError,
    ProductNotFoundError,
)
from domains.catalog.models import ProductStatus
from domains.catalog.recommendation_models import OverrideAction
from domains.catalog.recommendation_schemas import (
    OverrideResponse,
    OverrideSet,
    PinOrder,
    ProductQuality,
    QualityList,
    RecommendationItem,
    RecommendationReason,
    RecommendationsResponse,
    RecommendationStatus,
    RefreshRequest,
    RefreshResult,
)
from domains.catalog.router import (
    _error,
    _Fx,
    _optional_admin,
    _view,
    storefront_currency,
)

router = APIRouter(prefix="/catalog", tags=["recommendations"])

# Shoppers get the same list from a shared cache for this long; the refresh runs every half
# hour, so this adds a few minutes of staleness at most, and buyability is rechecked on the
# next uncached read.
PUBLIC_CACHE = "public, max-age=300"
PRIVATE_CACHE = "private, no-store"


def _response(
    items: list[recommend.Recommended], is_admin: bool, fx: _Fx, personalized: bool = False
) -> RecommendationsResponse:
    return RecommendationsResponse(
        items=[
            RecommendationItem(
                reason=RecommendationReason(source=i.source, times=i.times),
                product=_view(i.product, is_admin, fx),
            )
            for i in items
        ],
        personalized=personalized,
    )


@router.get("/products/{product_id}/recommendations", response_model=RecommendationsResponse)
@limit("default")
async def product_recommendations(
    request: Request,
    response: Response,
    product_id: UUID,
    count: int = Query(recommend.DEFAULT_LIMIT, alias="limit", ge=1, le=recommend.MAX_LIMIT),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """Products to show beside this one: pinned by an admin, bought with it, alike in title and
    tags, then what is trending, then what is new, so the list is never empty. Only products
    that can be bought now. Each item says why it is there."""
    is_admin = await _optional_admin(request, db) is not None
    current = await repo.product_status(db, product_id)
    if current is None or (not is_admin and current != ProductStatus.ACTIVE):
        raise _error(
            status.HTTP_404_NOT_FOUND, "product_not_found", f"product not found: {product_id}"
        )
    response.headers["Cache-Control"] = PRIVATE_CACHE if is_admin else PUBLIC_CACHE
    return _response(await recommend.for_product(db, product_id, count), is_admin, fx)


@router.get("/recommendations/trending", response_model=RecommendationsResponse)
@limit("default")
async def trending_recommendations(
    request: Request,
    response: Response,
    count: int = Query(recommend.DEFAULT_LIMIT, alias="limit", ge=1, le=recommend.MAX_LIMIT),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """What is selling and being looked at lately (the home page). Falls back to the newest
    products while a store has no sales yet."""
    is_admin = await _optional_admin(request, db) is not None
    response.headers["Cache-Control"] = PRIVATE_CACHE if is_admin else PUBLIC_CACHE
    return _response(await recommend.trending(db, count), is_admin, fx)


@router.get("/recommendations/cart", response_model=RecommendationsResponse)
@limit("default")
async def cart_recommendations(
    request: Request,
    response: Response,
    count: int = Query(recommend.DEFAULT_LIMIT, alias="limit", ge=1, le=recommend.MAX_LIMIT),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """Products that go with what is in the caller's active cart, never what is already in
    it. With no cart or an empty one, the general list."""
    _ = request
    response.headers["Cache-Control"] = PRIVATE_CACHE
    items = await recommend.for_cart(db, UUID(payload.sub), count)
    return _response(items, False, fx)


@router.get("/recommendations/me", response_model=RecommendationsResponse)
@limit("default")
async def my_recommendations(
    request: Request,
    response: Response,
    count: int = Query(recommend.DEFAULT_LIMIT, alias="limit", ge=1, le=recommend.MAX_LIMIT),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """Picks for the caller from what they have bought, never what they already own. Worked
    out from their own orders when asked and not stored."""
    _ = request
    response.headers["Cache-Control"] = PRIVATE_CACHE
    items, personalized = await recommend.for_customer(db, UUID(payload.sub), count)
    return _response(items, False, fx, personalized)


@router.post("/products/{product_id}/view", status_code=204)
@limit("default")
async def record_view(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Tell us a product page was viewed. Anonymous, nothing about the viewer is read, and only
    some views are recorded. Always 204, whether or not it counted and whether or not the
    product exists, so it reveals nothing."""
    _ = request
    await recommend.record_view(db, product_id)
    return Response(status_code=204)


# --- admin ------------------------------------------------------------------------------


def _override_row(override, slug: str, title: str) -> OverrideResponse:
    return OverrideResponse(
        product_id=override.product_id,
        related_id=override.related_id,
        slug=slug,
        title=title,
        action=override.action.value,
        position=override.position,
    )


@router.get(
    "/products/{product_id}/recommendation-overrides",
    response_model=PaginatedResponse[OverrideResponse],
)
@limit("default")
async def list_recommendation_overrides(
    request: Request,
    product_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """The products pinned to, or excluded from, this product's recommendations (admin)."""
    _ = request
    _ = payload
    try:
        await service.get_by_id(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    rows, total = await repo.list_overrides(
        db, product_id, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build([_override_row(o, s, t) for o, s, t in rows], total, params)


@router.post(
    "/products/{product_id}/recommendation-overrides",
    response_model=OverrideResponse,
    status_code=201,
    responses={
        200: {
            "model": OverrideResponse,
            "description": "The override replaced the other action or was already so.",
        }
    },
)
@limit("default")
async def set_recommendation_override(
    request: Request,
    response: Response,
    product_id: UUID,
    body: OverrideSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Pin a product so it always leads this product's recommendations, or exclude it so it is
    never shown there. A product is pinned or excluded, not both: the other action replaces
    the first. 201 when added, 200 when it changed or was already so."""
    _ = request
    if body.related_id == product_id:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recommendation_self",
            "a product cannot be recommended on its own page",
        )
    try:
        row, outcome = await recommend.set_override(
            db, product_id, body.related_id, OverrideAction(body.action)
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    if outcome != "same":
        await audit.record(
            db,
            admin,
            "recommendation_pinned" if body.action == "pin" else "recommendation_excluded",
            "product",
            product_id,
            related_id=str(body.related_id),
        )
    response.status_code = status.HTTP_201_CREATED if outcome == "created" else status.HTTP_200_OK
    related = await service.get_by_id(db, body.related_id)
    return _override_row(row, related.slug, related.title)


@router.put(
    "/products/{product_id}/recommendation-overrides/order",
    response_model=list[OverrideResponse],
)
@limit("default")
async def reorder_recommendation_pins(
    request: Request,
    product_id: UUID,
    body: PinOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Set the order the pinned products lead in. `related_ids` must list every pinned product
    exactly once, else 422 `pin_order_mismatch` and nothing changes."""
    _ = request
    try:
        pins, changed = await recommend.reorder_pins(db, product_id, body.related_ids)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except PinOrderMismatchError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "pin_order_mismatch", str(exc)) from exc
    if changed:
        await audit.record(
            db, admin, "recommendation_pins_reordered", "product", product_id, count=len(pins)
        )
    rows, _total = await repo.list_overrides(db, product_id, 100, 0)
    titles = {o.related_id: (slug, title) for o, slug, title in rows}
    return [_override_row(p, *titles[p.related_id]) for p in pins]


@router.delete("/products/{product_id}/recommendation-overrides/{related_id}", status_code=204)
@limit("default")
async def remove_recommendation_override(
    request: Request,
    product_id: UUID,
    related_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    _ = request
    removed = await recommend.remove_override(db, product_id, related_id)
    if removed is None:
        raise _error(
            status.HTTP_404_NOT_FOUND, "override_not_found", "no such recommendation override"
        )
    await audit.record(
        db,
        admin,
        "recommendation_override_removed",
        "product",
        product_id,
        related_id=str(related_id),
        was=removed,
    )
    return Response(status_code=204)


@router.post(
    "/recommendations/refresh",
    response_model=RefreshResult,
    responses={
        202: {
            "model": RefreshResult,
            "description": (
                "The scope is larger than the inline limit, so its lists were put at the front "
                "of the scheduled refresh (`mode: queued`, `queued` says how many)."
            ),
        }
    },
)
@limit("default")
async def refresh_recommendations(
    request: Request,
    response: Response,
    body: RefreshRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Refresh recommendations now for a group of products: one product, a list, a
    collection, a tag, anything a collection rule can match, or all (with `confirm`).
    A small group (up to 25 live products) is rebuilt during the call (`mode: inline`); a
    larger one goes to the front of the scheduled refresh's queue (`mode: queued`, 202).
    `count_orders` and `trending` also run those global steps now."""
    _ = request
    try:
        out = await recommend.refresh(db, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    if out.mode in ("inline", "queued") or out.orders or out.trending:
        target = {
            "product": ("product", body.product_id),
            "collection": ("collection", body.collection_id),
        }.get(body.scope, (None, None))
        await audit.record(
            db,
            admin,
            "recommendations_refreshed",
            *target,
            scope=body.scope,
            matched=out.matched,
            mode=out.mode,
            tag=body.tag,
            counted_orders=body.count_orders or None,
            trending=body.trending or None,
        )
    if out.mode == "queued":
        response.status_code = status.HTTP_202_ACCEPTED
    return RefreshResult(**vars(out))


@router.get("/recommendations/status", response_model=RecommendationStatus)
@limit("default")
async def recommendation_status(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """How current recommendations are: how far orders are counted, when trending was last
    rebuilt, and how many live products still have no similar list (admin)."""
    _ = request
    _ = payload
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    state = await repo.get_state(db)
    counts = await repo.status_counts(db)
    built = state.trending_built_at if state else None
    return RecommendationStatus(
        counted_through=state.cursor_at if state else None,
        uncounted_orders=await repo.backlog(db, state, now - recommendation_jobs.SETTLE),
        trending_built_at=built,
        trending_stale=bool(state and state.trending_dirty),
        trending_listed=len(state.trending) if state and state.trending else 0,
        refund_rate_average=round(state.refund_prior, 4) if state else 0.0,
        refunds_counted_through=state.refund_cursor_at if state else None,
        **counts,
    )


@router.get("/recommendations/quality", response_model=QualityList)
@limit("default")
async def refund_quality(
    request: Request,
    params: PaginationParams = Depends(pagination),
    held_back: bool | None = None,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Products with refunds, worst first by refund rate (admin). A product is held back from
    recommendations when it has sold enough, its rate is high and several times the catalog
    average; `held_back=true` lists only those. The rate is smoothed toward the average so a
    handful of sales cannot condemn a product; `raw_rate` is the plain share. Held-back
    products stay on sale: this is a list to look at, not a verdict."""
    _ = request
    _ = payload
    items, total, average = await recommend.quality_list(
        db, held_back, params.page, params.page_size
    )
    page = PaginatedResponse.build(items, total, params)
    return QualityList(
        **page.model_dump(), average_rate=round(average, 4), thresholds=recommend.thresholds()
    )


@router.get("/products/{product_id}/quality", response_model=ProductQuality)
@limit("default")
async def product_refund_quality(
    request: Request,
    product_id: UUID,
    days: int = Query(recommend.QUALITY_DAYS, ge=7, le=365),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """One product's refund rate and where the refunds come from over the last `days` days:
    by reason, and by variant with units sold beside them (admin). Defects usually trace to
    one size, colour or print, which this shows before it shows on the whole product."""
    _ = request
    _ = payload
    try:
        return await recommend.product_quality(db, product_id, days)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
