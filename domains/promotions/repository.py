"""Promotion data access. Counting what has been used always counts held and consumed
redemptions together: an unpaid order that carries a promotion has already taken its place."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.orders.models import Order, OrderStatus
from domains.payments.models import Payment, PaymentStatus
from domains.promotions.models import (
    GrantStatus,
    Promotion,
    PromotionGrant,
    PromotionRedemption,
    PromotionStatus,
    RedemptionStatus,
)

_COUNTED = (RedemptionStatus.HELD.value, RedemptionStatus.CONSUMED.value)


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get(
    db: AsyncSession, promotion_id: UUID, *, for_update: bool = False
) -> Promotion | None:
    query = select(Promotion).where(Promotion.id == promotion_id)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def get_by_code(db: AsyncSession, code: str, *, for_update: bool = False) -> Promotion | None:
    query = select(Promotion).where(Promotion.code == code)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def code_taken(db: AsyncSession, code: str, exclude: UUID | None = None) -> bool:
    query = select(Promotion.id).where(Promotion.code == code)
    if exclude is not None:
        query = query.where(Promotion.id != exclude)
    return (await db.execute(query.limit(1))).first() is not None


async def list_promotions(
    db: AsyncSession, status: str | None, limit: int, offset: int
) -> tuple[list[Promotion], int]:
    base = select(Promotion)
    count = select(func.count()).select_from(Promotion)
    if status is not None:
        base = base.where(Promotion.status == status)
        count = count.where(Promotion.status == status)
    rows = await db.execute(
        base.order_by(Promotion.created_at.desc(), Promotion.id).limit(limit).offset(offset)
    )
    return list(rows.scalars()), await db.scalar(count) or 0


async def usage(db: AsyncSession, promotion_id: UUID, customer_id: UUID) -> tuple[int, int]:
    """(redemptions in total, redemptions by this customer) that count against the caps."""
    row = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(PromotionRedemption.customer_id == customer_id),
            ).where(
                PromotionRedemption.promotion_id == promotion_id,
                PromotionRedemption.status.in_(_COUNTED),
            )
        )
    ).one()
    return int(row[0]), int(row[1])


async def redemption_counts(db: AsyncSession, promotion_id: UUID) -> dict[str, int]:
    rows = await db.execute(
        select(PromotionRedemption.status, func.count())
        .where(PromotionRedemption.promotion_id == promotion_id)
        .group_by(PromotionRedemption.status)
    )
    counts = {status.value: 0 for status in RedemptionStatus}
    counts.update({status: int(n) for status, n in rows.all()})
    return counts


async def get_redemption_for_order(
    db: AsyncSession, order_id: UUID, *, for_update: bool = False
) -> PromotionRedemption | None:
    query = select(PromotionRedemption).where(PromotionRedemption.order_id == order_id)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def get_grant(
    db: AsyncSession, promotion_id: UUID, customer_id: UUID, *, for_update: bool = False
) -> PromotionGrant | None:
    query = select(PromotionGrant).where(
        PromotionGrant.promotion_id == promotion_id, PromotionGrant.customer_id == customer_id
    )
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def get_grant_by_id(
    db: AsyncSession, grant_id: UUID, *, for_update: bool = False
) -> PromotionGrant | None:
    query = select(PromotionGrant).where(PromotionGrant.id == grant_id)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def grant_counts(db: AsyncSession, promotion_id: UUID) -> dict[str, int]:
    rows = await db.execute(
        select(PromotionGrant.status, func.count())
        .where(PromotionGrant.promotion_id == promotion_id)
        .group_by(PromotionGrant.status)
    )
    counts = {status.value: 0 for status in GrantStatus}
    counts.update({status: int(n) for status, n in rows.all()})
    return counts


async def list_grants(
    db: AsyncSession, promotion_id: UUID, limit: int, offset: int
) -> tuple[list[PromotionGrant], int]:
    where = PromotionGrant.promotion_id == promotion_id
    rows = await db.execute(
        select(PromotionGrant)
        .where(where)
        .order_by(PromotionGrant.created_at.desc(), PromotionGrant.id)
        .limit(limit)
        .offset(offset)
    )
    total = await db.scalar(select(func.count()).select_from(PromotionGrant).where(where))
    return list(rows.scalars()), total or 0


def _archived(now: datetime):
    """A coupon that can no longer be used and is not used up: it ran out, or was withdrawn."""
    return or_(
        PromotionGrant.status.in_((GrantStatus.EXPIRED.value, GrantStatus.REVOKED.value)),
        and_(
            PromotionGrant.status == GrantStatus.AVAILABLE.value,
            or_(
                PromotionGrant.expires_at <= now,
                Promotion.ends_at <= now,
                Promotion.status.in_(
                    (PromotionStatus.ARCHIVED.value, PromotionStatus.EXPIRED.value)
                ),
            ),
        ),
    )


async def wallet(
    db: AsyncSession, customer_id: UUID, state: str | None, now: datetime, limit: int, offset: int
) -> tuple[list[tuple[PromotionGrant, Promotion]], int]:
    """A customer's coupons with their promotions. `state` is available, used or archived."""
    where = [PromotionGrant.customer_id == customer_id]
    archived = _archived(now)
    used = PromotionGrant.status == GrantStatus.USED.value
    if state == "archived":
        where.append(archived)
    elif state == "used":
        where.append(used)
    elif state == "available":
        where.extend([~archived, ~used])
    base = (
        select(PromotionGrant, Promotion)
        .join(Promotion, Promotion.id == PromotionGrant.promotion_id)
        .where(*where)
    )
    count = (
        select(func.count())
        .select_from(PromotionGrant)
        .join(Promotion, Promotion.id == PromotionGrant.promotion_id)
        .where(*where)
    )
    rows = await db.execute(
        base.order_by(PromotionGrant.created_at.desc(), PromotionGrant.id)
        .limit(limit)
        .offset(offset)
    )
    return [(g, p) for g, p in rows.all()], await db.scalar(count) or 0


async def stale_holds(
    db: AsyncSession, held_before: datetime, limit: int
) -> list[PromotionRedemption]:
    """Held places of orders that are still unpaid and have no payment in flight, taken before
    `held_before`. Oldest first, locked so two sweeps do not release the same place."""
    in_flight = (
        select(Payment.id)
        .where(
            Payment.order_id == PromotionRedemption.order_id,
            Payment.status.in_((PaymentStatus.PENDING, PaymentStatus.REQUIRES_ACTION)),
        )
        .exists()
    )
    rows = await db.execute(
        select(PromotionRedemption)
        .join(Order, Order.id == PromotionRedemption.order_id)
        .where(
            PromotionRedemption.status == RedemptionStatus.HELD.value,
            PromotionRedemption.created_at < held_before,
            Order.status == OrderStatus.PENDING_PAYMENT,
            ~in_flight,
        )
        .order_by(PromotionRedemption.created_at, PromotionRedemption.id)
        .limit(limit)
        .with_for_update(of=PromotionRedemption, skip_locked=True)
    )
    return list(rows.scalars())


async def expire_due(db: AsyncSession, now: datetime) -> tuple[int, int]:
    """Tidy statuses: promotions past their end become expired, unused coupons past theirs
    become expired. Nothing is removed; the wallet already treats these as archived."""
    promotions = await db.execute(
        update(Promotion)
        .where(Promotion.status == PromotionStatus.ACTIVE.value, Promotion.ends_at <= now)
        .values(status=PromotionStatus.EXPIRED.value)
        .execution_options(synchronize_session=False)
    )
    grants = await db.execute(
        update(PromotionGrant)
        .where(
            PromotionGrant.status == GrantStatus.AVAILABLE.value,
            PromotionGrant.expires_at <= now,
        )
        .values(status=GrantStatus.EXPIRED.value)
        .execution_options(synchronize_session=False)
    )
    return promotions.rowcount or 0, grants.rowcount or 0
