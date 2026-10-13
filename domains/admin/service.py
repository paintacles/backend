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
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders import service as orders_service
from domains.orders.models import Order, OrderStatus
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

    claims = await webhooks_repo.list_claims(db, 100, 0)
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
    return items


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
    fulfillment = await fulfillment_service.cancel(
        db, order_id, actor=f"{actor}:cancel-after-route"
    )
    await orders_service.record_adjustment(
        db, order_id, actor, {"cancel_after_route": True, "reason": reason}
    )
    return fulfillment
