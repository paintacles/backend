"""Emails about promotions: the announcement when one goes live, a reward or hidden find the
moment it is issued, and two reminders (halfway through, and 48 hours before the end) to the
customers it is for who have not used it.

An announcement goes out when the promotion is activated, before it starts if it starts later
(the email says when), so customers hear about it as soon as it is committed, never while it is
still a draft that can change.

Every message is promotional mail: it goes only to customers who agreed to promotional email
(the shared gate in `workers.dispatch`), carries its own unsubscribe link, and is sent at most
once per customer, promotion and stage (`PromotionNotice`). A customer who has not agreed is
never mailed and never recorded; the coupon is in their account regardless.

Nothing here says why a customer qualified. A hidden find says only what was found and, for one
tied to a product or collection, where.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import frontend_base_url
from domains.catalog.models import Collection, Product
from domains.customers import repository as customers_repo
from domains.customers.models import Customer
from domains.promotions import qualification, repository
from domains.promotions.models import (
    GrantStatus,
    Promotion,
    PromotionAudience,
    PromotionGrant,
    PromotionNotice,
    PromotionStatus,
)
from shared.money import format_money

BATCH = 200
REMIND_BEFORE_END = timedelta(hours=48)
# Under this a window is too short for two reminders: only the halfway one is sent.
MIN_WINDOW_FOR_EXPIRY_REMINDER = timedelta(hours=96)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def value_text(promotion: Promotion) -> str:
    if promotion.kind == "percent":
        assert promotion.percent_bp is not None
        return f"{promotion.percent_bp / 100:g}% off"
    assert promotion.amount_usd_minor is not None
    return f"{format_money(promotion.amount_usd_minor, 'USD')} off"


def ends_on(moment: datetime) -> str:
    moment = _utc(moment)
    return f"{moment.day} {moment:%B %Y}"


async def _place(db: AsyncSession, promotion: Promotion) -> str:
    """For a hidden find tied to a product or collection, its name; otherwise nothing."""
    parsed = qualification.parse(promotion.qualification)
    if parsed is None:
        return ""
    for rule in parsed.rules:
        if isinstance(rule, qualification.PurchasedProduct):
            title = await db.scalar(select(Product.title).where(Product.id == rule.product_id))
        elif isinstance(rule, qualification.PurchasedCollection):
            title = await db.scalar(
                select(Collection.title).where(Collection.id == rule.collection_id)
            )
        else:
            continue
        if title:
            return str(title)
    return ""


async def _mark(db: AsyncSession, promotion_id: UUID, customer_id: UUID, stage: str) -> bool:
    """Record the stage; False when it was already recorded (so it is not sent twice)."""
    try:
        async with db.begin_nested():
            db.add(PromotionNotice(promotion_id=promotion_id, customer_id=customer_id, stage=stage))
            await db.flush()
    except IntegrityError:
        return False
    return True


async def notify(
    db: AsyncSession,
    promotion: Promotion,
    customer_id: UUID,
    *,
    template: str,
    stage: str,
    expires_at: datetime | None = None,
    ending: bool = False,
) -> bool:
    """Queue one email to one customer, once per stage. True when it was queued."""
    from workers import dispatch

    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None or customer.deleted_at is not None or not customer.marketing_emails:
        return False  # nobody to write to, or promotional mail was not agreed to
    if not await _mark(db, promotion.id, customer_id, stage):
        return False
    context: dict = {
        "title": promotion.title,
        "description": promotion.description or "",
        "value": value_text(promotion),
        "code": promotion.code or "",
        "ends_on": ends_on(expires_at or promotion.ends_at),
        "starts_on": (
            ends_on(promotion.starts_at) if _utc(promotion.starts_at) > datetime.now(UTC) else ""
        ),
        "link": frontend_base_url(),
    }
    if template == "promotion_reminder":
        context["ending"] = ending
    if template == "egg_discovered":
        context["place"] = await _place(db, promotion)
    await dispatch.enqueue_promotion_email(
        db,
        template=template,
        dedupe=f"promo:{promotion.id}:{customer_id}:{stage}",
        customer_id=customer_id,
        to_email=customer.email,
        to_name=customer.first_name or "there",
        context=context,
    )
    return True


# -- announcing --------------------------------------------------------------------------


async def announce(db: AsyncSession, now: datetime, limit: int = BATCH) -> dict:
    """Send the announcement of each live promotion that asked for one, a batch at a time (the
    promotion remembers how far it got). Only customers who agreed to promotional mail and,
    for a qualified promotion, only those who qualify."""
    promotions = (
        (
            await db.execute(
                select(Promotion)
                .where(
                    Promotion.status == PromotionStatus.ACTIVE.value,
                    Promotion.send_email.is_(True),
                    Promotion.announced_at.is_(None),
                    Promotion.ends_at > now,
                )
                .order_by(Promotion.created_at, Promotion.id)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    for promotion in promotions:
        rule = qualification.parse(promotion.qualification)
        ids = await qualification.customers_after(
            db, rule, after=promotion.announce_cursor, limit=limit, marketing_only=True
        )
        for customer_id in ids:
            if await notify(
                db, promotion, customer_id, template="promotion_announcement", stage="announce"
            ):
                sent += 1
        if len(ids) < limit:
            promotion.announced_at = now
        elif ids:
            promotion.announce_cursor = ids[-1]
        await repository.save(db, promotion)
    return {"announced": sent}


# -- reminding ---------------------------------------------------------------------------


def due_stage(start: datetime, end: datetime, now: datetime) -> str | None:
    """Which reminder is due for something that ran from `start` to `end`: the one 48 hours
    before the end if the window is long enough to have both, else the halfway one. Whichever
    is due; if both are, the later (a sweep that was down does not send two at once)."""
    start, end = _utc(start), _utc(end)
    if now >= end:
        return None
    if end - start >= MIN_WINDOW_FOR_EXPIRY_REMINDER and now >= end - REMIND_BEFORE_END:
        return "expiry"
    if now >= start + (end - start) / 2:
        return "half"
    return None


async def remind_coupon_holders(db: AsyncSession, now: datetime, limit: int = BATCH) -> int:
    """Holders of an unused coupon, halfway through its life and 48 hours before it ends."""
    rows = await db.execute(
        select(PromotionGrant, Promotion)
        .join(Promotion, Promotion.id == PromotionGrant.promotion_id)
        .join(Customer, Customer.id == PromotionGrant.customer_id)
        .where(
            Customer.marketing_emails.is_(True),
            Customer.deleted_at.is_(None),
            PromotionGrant.status == GrantStatus.AVAILABLE.value,
            PromotionGrant.expires_at > now,
            Promotion.status == PromotionStatus.ACTIVE.value,
            Promotion.ends_at > now,
            Promotion.starts_at <= now,
            # Their coupon stage is tracked per coupon, so each stage is sent once.
            ~exists().where(
                PromotionNotice.promotion_id == PromotionGrant.promotion_id,
                PromotionNotice.customer_id == PromotionGrant.customer_id,
                PromotionNotice.stage == "expiry",
            ),
        )
        .order_by(PromotionGrant.expires_at, PromotionGrant.id)
        .limit(limit * 5)
    )
    sent = 0
    for grant, promotion in rows.all():
        expires = min(_utc(grant.expires_at), _utc(promotion.ends_at))
        stage = due_stage(_utc(grant.created_at), expires, now)
        if stage is None:
            continue
        if stage == "expiry":  # the halfway one is skipped, not sent late as well
            await _mark(db, promotion.id, grant.customer_id, "half")
        if await notify(
            db,
            promotion,
            grant.customer_id,
            template="promotion_reminder",
            stage=stage,
            expires_at=expires,
            ending=stage == "expiry",
        ):
            sent += 1
        if sent >= limit:
            break
    return sent


async def remind_audience(db: AsyncSession, now: datetime, limit: int = BATCH) -> int:
    """For a live promotion that has not turned announcements off: the customers it applies to
    who have not used it, halfway through its window and 48 hours before the end."""
    promotions = (
        (
            await db.execute(
                select(Promotion).where(
                    Promotion.status == PromotionStatus.ACTIVE.value,
                    Promotion.send_email.is_(True),
                    Promotion.starts_at <= now,
                    Promotion.ends_at > now,
                    Promotion.audience.in_(
                        (PromotionAudience.PUBLIC.value, PromotionAudience.QUALIFIED.value)
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    for promotion in promotions:
        stage = due_stage(promotion.starts_at, promotion.ends_at, now)
        if stage is None:
            continue
        rule = qualification.parse(promotion.qualification)
        ids = await qualification.customers_after(
            db,
            rule,
            after=None,
            limit=limit,
            marketing_only=True,
            without_notice=(promotion.id, stage),
            without_redemption_for=promotion.id,
        )
        for customer_id in ids:
            if stage == "expiry":
                await _mark(db, promotion.id, customer_id, "half")
            if await notify(
                db,
                promotion,
                customer_id,
                template="promotion_reminder",
                stage=stage,
                ending=stage == "expiry",
            ):
                sent += 1
    return sent
