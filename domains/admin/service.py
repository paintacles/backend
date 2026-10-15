"""Admin logic: review queue reads plus compensated writes.

Review queue surfaces orders that need a human: stale unpaid, paid but
unrouted, open claims, and fulfillments stuck on unmapped provider states.
Writes are reasoned + confirmed, and every one ledger an order event with
the admin identity attached.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.admin.errors import OverrideNotAllowedError, UnconfirmedError
from domains.admin.schemas import ReviewItem
from domains.catalog.models import Product
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders import service as orders_service
from domains.orders.models import Order, OrderStatus
from domains.payments import repository as payments_repo
from domains.payments.models import PaymentReviewKind, PaymentReviewStatus, RefundRequestStatus
from domains.webhooks import repository as webhooks_repo

STALE_UNPAID_HOURS = 24


def _need_confirmation(confirmed: bool) -> None:
    if confirmed is not True:
        raise UnconfirmedError()


async def review_queue(db: AsyncSession) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    stale_before = datetime.now(UTC) - timedelta(hours=STALE_UNPAID_HOURS)

    unpaid = (
        await db.execute(
            select(Order).where(
                Order.status == OrderStatus.PENDING_PAYMENT, Order.created_at < stale_before
            )
        )
    ).scalars()
    for order in unpaid:
        items.append(
            ReviewItem(
                kind="stale_unpaid",
                order_id=order.id,
                detail=f"unpaid for >{STALE_UNPAID_HOURS}h",
                created_at=order.created_at,
            )
        )

    paid_unrouted = (
        await db.execute(
            select(Order).where(Order.status == OrderStatus.PAID).order_by(Order.created_at)
        )
    ).scalars()
    for order in paid_unrouted:
        from domains.fulfillment import repository as fulfillment_repo

        routed = await fulfillment_repo.get_for_order(db, order.id)
        if routed is None:
            items.append(
                ReviewItem(
                    kind="paid_unrouted",
                    order_id=order.id,
                    detail="paid but never routed",
                    created_at=order.created_at,
                )
            )

    pending_refunds, _ = await payments_repo.list_refund_requests_admin(
        db, RefundRequestStatus.REQUESTED, 100, 0
    )
    for req, order_id, _payment_status in pending_refunds:
        items.append(
            ReviewItem(
                kind="refund_requested",
                order_id=order_id,
                detail=f"refund of {req.amount_minor} ({req.reason}) awaiting a decision",
                created_at=req.created_at,
            )
        )

    open_reviews, _ = await payments_repo.list_review_rows(
        db, PaymentReviewStatus.OPEN, None, 100, 0
    )
    for row in open_reviews:
        review = row.review
        items.append(
            ReviewItem(
                kind=(
                    "payment_under_review"
                    if review.kind == PaymentReviewKind.MISMATCH
                    else "duplicate_charge"
                ),
                order_id=row.order_id,
                detail=(
                    f"{review.why}: provider captured {review.charged_minor} "
                    f"{review.charged_currency}, order payment {row.expected_minor}"
                ),
                created_at=review.created_at,
            )
        )

    claims, _ = await webhooks_repo.list_claims(db, 100, 0)
    for claim in claims:
        if claim.status.value == "opened":
            items.append(
                ReviewItem(
                    kind="open_claim",
                    order_id=claim.order_id,
                    detail=f"{claim.kind.value} claim open",
                    created_at=claim.created_at,
                )
            )

    stuck = (
        await db.execute(select(Fulfillment).where(Fulfillment.status == FulfillmentStatus.CREATED))
    ).scalars()
    for fulfillment in stuck:
        items.append(
            ReviewItem(
                kind="fulfillment_created",
                order_id=fulfillment.order_id,
                detail="created but never confirmed routed",
                created_at=fulfillment.created_at,
            )
        )

    items.extend(await _catalog_money_items(db))
    return items


# Catalog findings per kind that one response carries (newest first); the rest is
# summarized in a `queue_truncated` item so a long tail is never silently dropped.
MAX_CATALOG_ITEMS_PER_KIND = 200


async def _catalog_money_items(db: AsyncSession) -> list[ReviewItem]:
    """Scan EVERY product for two money signals, paging through the catalog:

    - price_drift: retail differs from the provider's price (sync records
      provider_price_minor but never moves retail unless sync.manage_price is set).
    - below_cost: retail is at or under the provider's production cost, so each
      sale loses money.
    """
    from domains.catalog import repository as catalog_repo
    from domains.catalog import rules
    from domains.catalog.models import ProductStatus

    drift: list[ReviewItem] = []
    below: list[ReviewItem] = []
    async for page in catalog_repo.iter_products(db):
        for product in page:
            if product.status == ProductStatus.ARCHIVED:
                continue
            sync = (product.metafields or {}).get("sync", {}) or {}
            if not sync.get("manage_price"):
                drifted = sum(
                    1
                    for v in product.variants
                    if (v.attributes or {}).get("provider_price_minor") is not None
                    and v.price_minor != (v.attributes or {})["provider_price_minor"]
                )
                if drifted:
                    drift.append(
                        ReviewItem(
                            kind="price_drift",
                            product_id=product.id,
                            detail=f"{drifted} variant(s) priced off provider",
                            created_at=product.updated_at,
                        )
                    )
            loss = sum(1 for v in product.variants if rules.is_listed(v) and rules.is_below_cost(v))
            if loss:
                below.append(
                    ReviewItem(
                        kind="below_cost",
                        product_id=product.id,
                        detail=f"{loss} variant(s) priced at or below production cost",
                        created_at=product.updated_at,
                    )
                )

    out: list[ReviewItem] = []
    for kind, found in (("price_drift", drift), ("below_cost", below)):
        found.sort(key=lambda item: item.created_at, reverse=True)
        out.extend(found[:MAX_CATALOG_ITEMS_PER_KIND])
        if len(found) > MAX_CATALOG_ITEMS_PER_KIND:
            hidden = len(found) - MAX_CATALOG_ITEMS_PER_KIND
            out.append(
                ReviewItem(
                    kind="queue_truncated",
                    detail=f"{hidden} more {kind} item(s) not shown; fix the newest first",
                    created_at=datetime.now(UTC),
                )
            )
    return out


async def override_total(
    db: AsyncSession, order_id: UUID, new_total_minor: int, reason: str, confirmed: bool, actor: str
) -> Order:
    _need_confirmation(confirmed)
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        from domains.orders.errors import OrderNotFoundError

        raise OrderNotFoundError(order_id)
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise OverrideNotAllowedError(order_id, order.status.value)
    old_total = order.total_minor
    order.total_minor = new_total_minor
    from domains.orders import repository as orders_repo

    await orders_repo.save(db, order)
    await orders_service.record_adjustment(
        db,
        order.id,
        actor,
        {"override": {"from": old_total, "to": new_total_minor, "reason": reason}},
    )
    await db.refresh(order, attribute_names=["items", "events"])
    return order


async def force_fulfilled(
    db: AsyncSession, order_id: UUID, reason: str, confirmed: bool, actor: str
):
    _need_confirmation(confirmed)
    fulfillment = await fulfillment_service.get_for_order(db, order_id)
    if fulfillment.status not in (FulfillmentStatus.ROUTED, FulfillmentStatus.SHIPPED):
        from domains.fulfillment.errors import IllegalFulfillmentTransitionError

        raise IllegalFulfillmentTransitionError(fulfillment.status.value, "fulfilled")
    fulfillment.status = FulfillmentStatus.FULFILLED
    from domains.fulfillment import repository as fulfillment_repo

    await fulfillment_repo.save(db, fulfillment)
    await orders_service.mark_fulfilled(db, order_id, actor)
    await orders_service.record_adjustment(
        db, order_id, actor, {"force_fulfilled": True, "reason": reason}
    )
    return fulfillment


async def cancel_after_route(
    db: AsyncSession, order_id: UUID, reason: str, confirmed: bool, actor: str
):
    _need_confirmation(confirmed)
    fulfillment = await fulfillment_service.cancel(db, order_id, actor=actor)
    await orders_service.record_adjustment(
        db, order_id, actor, {"cancel_after_route": True, "reason": reason}
    )
    return fulfillment


async def printify_import(
    db: AsyncSession,
    printify_product_id: str,
    reason: str,
    confirmed: bool,
    actor: str,
    *,
    mirror_images: bool = False,
) -> tuple[object, dict]:
    """Import a Printify shop product as a new local product (content +
    availability in one pass). Provider fetch + size guide included."""
    from domains.catalog import printify_sync
    from domains.catalog.errors import ProductNotFoundError
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=printify_product_id)
    if not raw.get("id"):
        raise ProductNotFoundError(printify_product_id)
    size_guide: dict | None = None
    if isinstance(raw.get("blueprint_id"), int):
        try:
            size_guide = await adapter.get_size_guide(blueprint_id=raw["blueprint_id"])
        except Exception:  # noqa: BLE001 — guide is enrichment; sync survives without it
            size_guide = None
    product, report = await printify_sync.import_printify_product(
        db, raw, size_guide, mirror_images=mirror_images
    )
    await _availability_pass(db, product, raw)
    return product, report


async def printify_refresh(
    db: AsyncSession,
    product_id: UUID,
    reason: str,
    confirmed: bool,
    actor: str,
    *,
    mirror_images: bool = False,
) -> tuple[object, dict]:
    """Content sync for an already-imported product. No merchandising writes."""
    from domains.catalog import printify_sync
    from domains.catalog import service as catalog_service
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    product = await catalog_service.get_by_id(db, product_id)
    pid = ((product.metafields or {}).get("provider", {}) or {}).get("printify_product_id")
    if not pid:
        raise ValueError("product is not linked to Printify")
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=str(pid))
    size_guide: dict | None = None
    if isinstance(raw.get("blueprint_id"), int):
        try:
            size_guide = await adapter.get_size_guide(blueprint_id=raw["blueprint_id"])
        except Exception:  # noqa: BLE001
            size_guide = None
    # Lock only after the provider answered: the row lock must not span HTTP calls.
    # (With mirror_images the image downloads still run under it, by design.)
    product = await catalog_service.get_by_id(db, product_id, for_update=True)
    report = await printify_sync.apply_content_sync(
        db, product, raw, size_guide, mirror_images=mirror_images
    )
    return product, report


async def printify_availability(
    db: AsyncSession, product_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[object, dict]:
    """Light availability sync: flags + inventory levels only."""
    from domains.catalog import printify_sync
    from domains.catalog import service as catalog_service
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    product = await catalog_service.get_by_id(db, product_id)
    pid = ((product.metafields or {}).get("provider", {}) or {}).get("printify_product_id")
    if not pid:
        raise ValueError("product is not linked to Printify")
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=str(pid))
    product = await catalog_service.get_by_id(db, product_id, for_update=True)
    report = await printify_sync.apply_availability_sync(db, product, raw)
    return product, report


async def _availability_pass(db: AsyncSession, product: object, raw: dict) -> dict:
    from domains.catalog import printify_sync

    assert isinstance(product, Product)
    return await printify_sync.apply_availability_sync(db, product, raw)
