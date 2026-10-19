"""Store highlights: up to 8 products an admin picked for the storefront's spots.

The list is replaced whole and atomically. A highlight is only ever an active product, and what
the public sees is rechecked on every read (a pick that is sold out is skipped and a trending
product fills in), so a stale pick never shows as a dead tile. Archiving a highlighted product
is refused until it is taken off, and a provider sync that leaves a pick unsellable takes it off
by itself and logs a warning (see drop_unavailable).
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import highlight_repository as repo
from domains.catalog import recommendation_repository as rec_repo
from domains.catalog import recommendation_service as recommend
from domains.catalog.errors import HighlightProductsError
from domains.catalog.models import HIGHLIGHT_LIMIT, Product, ProductStatus
from domains.ops import service as ops_service

KIND_REMOVED = "highlight_removed"


@dataclass
class Highlighted:
    position: int
    curated: bool
    product: Product


async def set_highlights(
    db: AsyncSession, product_ids: list[UUID]
) -> tuple[list[UUID], list[UUID]]:
    """Replace the list. Returns (before, after) as product ids in order. Unknown ids and
    products that are not active are refused with the offenders named."""
    await repo.lock_list(db)
    before = [h.product_id for h in await repo.list_all(db)]
    found = await repo.products_for_share(db, product_ids)
    missing = [i for i in product_ids if i not in found]
    if missing:
        raise HighlightProductsError("highlight_unknown_product", missing)
    inactive = [i for i in product_ids if found[i].status != ProductStatus.ACTIVE]
    if inactive:
        raise HighlightProductsError("highlight_not_active", inactive)
    await repo.replace_all(db, product_ids)
    return before, list(product_ids)


async def curated(db: AsyncSession) -> list[tuple[int, Product, bool]]:
    """The raw list for the admin: (position, product, live now?)."""
    picks = await repo.list_all(db)
    ids = [h.product_id for h in picks]
    live = await rec_repo.live_ids(db, ids)
    by_id = {p.id: p for p in await rec_repo.load_products(db, ids)}
    return [
        (h.position, by_id[h.product_id], h.product_id in live)
        for h in picks
        if h.product_id in by_id
    ]


async def public_highlights(db: AsyncSession) -> list[Highlighted]:
    """What the storefront shows: the picks that can be bought right now, in order, then (when
    some are unavailable or fewer than 8 were picked) the trending list fills the rest."""
    picks = await repo.list_all(db)
    ids = [h.product_id for h in picks]
    live = await rec_repo.live_ids(db, ids)
    live_ids = [i for i in ids if i in live]
    by_id = {p.id: p for p in await rec_repo.load_products(db, live_ids)}
    items = [
        Highlighted(position, True, by_id[i]) for position, i in enumerate(live_ids) if i in by_id
    ]
    room = HIGHLIGHT_LIMIT - len(items)
    if room > 0:
        for extra in await recommend.trending(db, room, exclude=set(ids)):
            items.append(Highlighted(len(items), False, extra.product))
    return items


async def drop_unavailable(db: AsyncSession, product: Product, source: str) -> dict | None:
    """Called after a provider sync changed a product. If it is highlighted and can no longer
    be bought (not active, or no sellable variant left), take it off the list and log a
    warning. Returns the warning as a dict (for the sync report) or None.

    Runs inside the sync's transaction, so the removal and the warning commit with the
    changes that caused them, and a second sync finds nothing left to remove."""
    position = await repo.position_of(db, product.id)
    if position is None:
        return None
    if product.id in await rec_repo.live_ids(db, [product.id]):
        return None
    await repo.remove(db, product.id)
    message = (
        f"{product.title} was removed from the store highlights (it was at position "
        f"{position + 1}) because it can no longer be bought."
    )
    row = await ops_service.record_warning(
        db,
        KIND_REMOVED,
        source,
        message,
        product_id=product.id,
        product_title=product.title,
        details={"position": position, "status": product.status.value},
    )
    return {
        "id": str(row.id),
        "kind": KIND_REMOVED,
        "product_id": str(product.id),
        "product_title": product.title,
        "position": position,
        "message": message,
    }
