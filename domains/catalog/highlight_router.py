"""Store highlight routes: the public list (cacheable, rechecked for buyability on every read)
and the admin's pick (whole-list replace)."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.catalog import highlight_service as highlights
from domains.catalog.errors import HighlightProductsError
from domains.catalog.highlight_schemas import (
    HighlightAdminItem,
    HighlightItem,
    HighlightsResponse,
    HighlightsSet,
)
from domains.catalog.router import _Fx, _optional_admin, _view, storefront_currency

router = APIRouter(prefix="/catalog", tags=["highlights"])

PUBLIC_CACHE = "public, max-age=300"
PRIVATE_CACHE = "private, no-store"


@router.get("/highlights", response_model=HighlightsResponse)
@limit("default")
async def get_highlights(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
) -> HighlightsResponse:
    """The (up to 8) products the store features, in order. Picks that cannot be bought right
    now are skipped and filled from what is trending (`curated: false`), so the list is never
    short of live products."""
    is_admin = await _optional_admin(request, db) is not None
    response.headers["Cache-Control"] = PRIVATE_CACHE if is_admin else PUBLIC_CACHE
    items = await highlights.public_highlights(db)
    return HighlightsResponse(
        items=[
            HighlightItem(
                position=i.position, curated=i.curated, product=_view(i.product, is_admin, fx)
            )
            for i in items
        ],
        curated_count=sum(1 for i in items if i.curated),
    )


@router.get("/highlights/curated", response_model=list[HighlightAdminItem])
@limit("default")
async def get_curated_highlights(
    request: Request,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[HighlightAdminItem]:
    """The admin's raw picks, first spot first, each marked live or not (not live: the public
    list skips it)."""
    _ = (request, admin)
    return [
        HighlightAdminItem(
            position=position,
            product_id=product.id,
            handle=product.handle,
            title=product.title,
            status=product.status.value,
            live=live,
        )
        for position, product, live in await highlights.curated(db)
    ]


@router.put("/highlights", response_model=list[HighlightAdminItem])
@limit("default")
async def replace_highlights(
    request: Request,
    body: HighlightsSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[HighlightAdminItem]:
    """Replace the whole list (up to 8 products, first spot first; an empty list clears it).
    Every product must be active: 422 `highlight_unknown_product` or `highlight_not_active`
    name the offenders in `meta.product_ids`."""
    _ = request
    try:
        before, after = await highlights.set_highlights(db, body.product_ids)
    except HighlightProductsError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            exc.code,
            str(exc),
            field="product_ids",
            meta={"product_ids": [str(i) for i in exc.product_ids]},
        ) from exc
    await audit.record(
        db,
        admin,
        "highlights_replaced",
        "highlights",
        None,
        before=[str(i) for i in before],
        after=[str(i) for i in after],
    )
    return [
        HighlightAdminItem(
            position=position,
            product_id=product.id,
            handle=product.handle,
            title=product.title,
            status=product.status.value,
            live=live,
        )
        for position, product, live in await highlights.curated(db)
    ]
