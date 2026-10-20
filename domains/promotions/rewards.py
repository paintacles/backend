"""Rewards that find their customers: loyalty coupons, hidden finds (Easter eggs) and the sweep
that sends the promotional emails.

- **Loyalty** coupons are issued to every customer who qualifies (milestones, frequency, birthday
  month) and has none yet. Win-back is not here: that is an admin's decision after a review.
- **Eggs** are discovered, never announced. A customer finds one by doing what its rule asks (a
  settled order containing a product or collection) or by entering its code. Each egg has a hard
  limit on discoveries (at most 1000); once they are used up it is silent, and nothing says it
  ever existed. The count is taken under a lock on the promotion, so two customers cannot both
  take the last place.

The sweep is the same function in worker and serverless mode and is safe to run twice.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.promotions import notices, qualification, repository, service
from domains.promotions.errors import GrantExistsError
from domains.promotions.models import (
    Promotion,
    PromotionAudience,
    PromotionGrant,
    PromotionStatus,
)

BATCH = 200


async def discover(
    db: AsyncSession, promotion_id: UUID, customer_id: UUID, *, now: datetime | None = None
) -> PromotionGrant | None:
    """Give this customer the egg if they may have it and a place is left; otherwise nothing,
    and no way to tell which. Returns the new coupon, or None."""
    now = now or datetime.now(UTC)
    promotion = await service.get(db, promotion_id, for_update=True)
    if promotion.audience != PromotionAudience.EGG.value or not service.is_live(promotion, now):
        return None
    if await repository.get_grant(db, promotion.id, customer_id) is not None:
        return None
    taken = sum((await repository.grant_counts(db, promotion.id)).values())
    if promotion.max_discoveries is None or taken >= promotion.max_discoveries:
        return None
    rule = qualification.parse(promotion.qualification)
    if not await qualification.qualifies(db, rule, customer_id):
        return None
    try:
        grant = await service._insert_grant(
            db,
            promotion,
            customer_id,
            source="egg",
            reason=None,
            issued_by="system:egg",
            ttl_days=None,
            now=now,
        )
    except GrantExistsError:
        return None
    await notices.notify(
        db,
        promotion,
        customer_id,
        template="egg_discovered",
        stage="issued",
        expires_at=grant.expires_at,
    )
    return grant


async def discover_eggs(db: AsyncSession, now: datetime, limit: int = BATCH) -> int:
    """Hand out eggs whose rule customers have met since the last run. An egg with no rule is
    found only by entering its code, so it is never handed out here."""
    eggs = (
        (
            await db.execute(
                select(Promotion).where(
                    Promotion.audience == PromotionAudience.EGG.value,
                    Promotion.status == PromotionStatus.ACTIVE.value,
                    Promotion.qualification.is_not(None),
                    Promotion.starts_at <= now,
                    Promotion.ends_at > now,
                )
            )
        )
        .scalars()
        .all()
    )
    found = 0
    for egg in eggs:
        taken = sum((await repository.grant_counts(db, egg.id)).values())
        if egg.max_discoveries is None or taken >= egg.max_discoveries:
            continue
        ids = await qualification.customers_after(
            db,
            qualification.parse(egg.qualification),
            after=None,
            limit=min(limit, egg.max_discoveries - taken),
            marketing_only=False,
            without_grant_for=egg.id,
        )
        for customer_id in ids:
            if await discover(db, egg.id, customer_id, now=now) is not None:
                found += 1
    return found


async def issue_loyalty(db: AsyncSession, now: datetime, limit: int = BATCH) -> int:
    """A coupon for each customer who now qualifies for a loyalty promotion and has none."""
    promotions = (
        (
            await db.execute(
                select(Promotion).where(
                    Promotion.audience == PromotionAudience.LOYALTY.value,
                    Promotion.status == PromotionStatus.ACTIVE.value,
                    Promotion.starts_at <= now,
                    Promotion.ends_at > now,
                )
            )
        )
        .scalars()
        .all()
    )
    issued = 0
    for promotion in promotions:
        ids = await qualification.customers_after(
            db,
            qualification.parse(promotion.qualification),
            after=None,
            limit=limit,
            marketing_only=False,
            without_grant_for=promotion.id,
        )
        for customer_id in ids:
            try:
                grant = await service._insert_grant(
                    db,
                    promotion,
                    customer_id,
                    source="reward",
                    reason=None,
                    issued_by="system:loyalty",
                    ttl_days=None,
                    now=now,
                )
            except GrantExistsError:
                continue  # another run got there first
            issued += 1
            await notices.notify(
                db,
                promotion,
                customer_id,
                template="reward_issued",
                stage="issued",
                expires_at=grant.expires_at,
            )
    return issued


async def run(db: AsyncSession, now: datetime | None = None) -> dict:
    """One pass of everything that finds customers for promotions. Each part is bounded, so a
    large audience is reached over several runs."""
    now = now or datetime.now(UTC)
    announced = await notices.announce(db, now)
    return {
        "holds_released": await service.release_stale_holds(db, now),
        "announced": announced["announced"],
        "loyalty_issued": await issue_loyalty(db, now),
        "eggs_found": await discover_eggs(db, now),
        "reminders": await notices.remind_coupon_holders(db, now)
        + await notices.remind_audience(db, now),
    }
