"""Promotion logic: the admin's lifecycle, whether a customer may use one, what it takes off a
cart, and the redemption ledger that keeps the caps honest.

Direction of dependencies: orders call in here (to price a cart, to hold, consume or release a
redemption). Nothing here imports the orders service.

A redemption follows its order: held when the order is created, consumed when it is paid,
released when it is cancelled unpaid. A refund after payment does not give a coupon back; that
is what stops a customer buying, refunding and reusing the same offer.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import min_charge_usd_minor, promotion_hold_hours, promotion_max_days
from domains.catalog import repository as catalog_repo
from domains.catalog import service as catalog_service
from domains.catalog.models import Product
from domains.customers import repository as customers_repo
from domains.promotions import qualification, repository
from domains.promotions.errors import (
    CodeInvalidError,
    GrantExistsError,
    GrantNotFoundError,
    GrantStateError,
    PromotionCodeTakenError,
    PromotionHoldLapsedError,
    PromotionLockedError,
    PromotionNotApplicableError,
    PromotionNotFoundError,
    PromotionScopeError,
    PromotionStateError,
    PromotionTermsError,
    PromotionWindowError,
    RecipientNotFoundError,
)
from domains.promotions.models import (
    GrantStatus,
    Promotion,
    PromotionAudience,
    PromotionGrant,
    PromotionRedemption,
    PromotionStatus,
    RedemptionStatus,
)
from domains.promotions.rules import DiscountLine, DiscountResult, Terms, compute
from domains.promotions.schemas import (
    AudienceResponse,
    CouponResponse,
    CouponValue,
    PromotionCreate,
    PromotionResponse,
    PromotionUpdate,
    TermsIn,
    check_audience,
    normalize_code,
)
from shared.fx import FxRate, convert_usd_minor

# Fields that decide what the offer is: fixed once a customer can be relying on them.
_DEAL_FIELDS = frozenset(
    {
        "code",
        "kind",
        "percent_bp",
        "amount_usd_minor",
        "max_discount_usd_minor",
        "min_subtotal_usd_minor",
        "scope",
        "scope_ids",
        "starts_at",
        "qualification",
        "max_discoveries",
        "send_email",
    }
)
_NOT_CLEARABLE = frozenset(
    {
        "name",
        "title",
        "code",
        "kind",
        "scope",
        "scope_ids",
        "starts_at",
        "ends_at",
        "per_customer_cap",
        "send_email",
    }
)
_TERM_FIELDS = (
    "kind",
    "percent_bp",
    "amount_usd_minor",
    "max_discount_usd_minor",
    "min_subtotal_usd_minor",
    "scope",
    "scope_ids",
)
# Audiences a customer needs a coupon of their own to use.
_NEEDS_GRANT = frozenset(
    {
        PromotionAudience.PERSONAL.value,
        PromotionAudience.LOYALTY.value,
        PromotionAudience.EGG.value,
    }
)


def _utc(moment: datetime) -> datetime:
    """SQLite hands back naive datetimes; they are UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def state_of(promotion: Promotion, now: datetime) -> str:
    """What the promotion is right now: draft, scheduled, live, expired or archived."""
    if promotion.status == PromotionStatus.ARCHIVED.value:
        return "archived"
    if promotion.status == PromotionStatus.DRAFT.value:
        return "draft"
    if now >= _utc(promotion.ends_at) or promotion.status == PromotionStatus.EXPIRED.value:
        return "expired"
    if now < _utc(promotion.starts_at):
        return "scheduled"
    return "live"


def view(promotion: Promotion, now: datetime | None = None) -> PromotionResponse:
    now = now or datetime.now(UTC)
    base = {
        c: getattr(promotion, c) for c in PromotionResponse.model_fields if hasattr(promotion, c)
    }
    return PromotionResponse.model_validate(
        {**base, "state": state_of(promotion, now), "max_window_days": promotion_max_days()}
    )


# -- the window --------------------------------------------------------------------------


def check_window(starts_at: datetime, ends_at: datetime, now: datetime) -> None:
    """A promotion ends in the future and runs for less than `PROMOTION_MAX_DAYS` plus a day
    (never 90 days or more). The same check runs on create and on every edit, always measured
    from the start, so repeated edits cannot stretch it."""
    if ends_at <= starts_at:
        raise PromotionWindowError("promotion_window_inverted", "ends_at must be after starts_at")
    if ends_at <= now:
        raise PromotionWindowError("promotion_ended", "ends_at must be in the future")
    limit = promotion_max_days()
    if ends_at - starts_at > timedelta(days=limit):
        raise PromotionWindowError(
            "promotion_ttl_too_long",
            f"a promotion runs for at most {limit} days from its start",
        )


# -- admin lifecycle ---------------------------------------------------------------------


async def _check_scope(db: AsyncSession, scope: str, ids: list[UUID]) -> None:
    if scope == "order" or not ids:
        return
    from domains.catalog.models import Collection

    model = Product if scope == "products" else Collection
    found = set((await db.execute(select(model.id).where(model.id.in_(ids)))).scalars())
    missing = [i for i in ids if i not in found]
    if missing:
        raise PromotionScopeError(missing)


async def _check_qualification_targets(
    db: AsyncSession, rule: qualification.Qualification | None
) -> None:
    """A rule that names a product or collection must name one that exists."""
    if rule is None:
        return
    from domains.catalog.models import Collection

    missing: list[UUID] = []
    for item in rule.rules:
        if isinstance(item, qualification.PurchasedProduct):
            found = await db.scalar(select(Product.id).where(Product.id == item.product_id))
            if found is None:
                missing.append(item.product_id)
        elif isinstance(item, qualification.PurchasedCollection):
            found = await db.scalar(
                select(Collection.id).where(Collection.id == item.collection_id)
            )
            if found is None:
                missing.append(item.collection_id)
    if missing:
        raise PromotionScopeError(missing)


async def get(db: AsyncSession, promotion_id: UUID, *, for_update: bool = False) -> Promotion:
    promotion = await repository.get(db, promotion_id, for_update=for_update)
    if promotion is None:
        raise PromotionNotFoundError(promotion_id)
    return promotion


async def create_promotion(db: AsyncSession, data: PromotionCreate, actor: str) -> Promotion:
    now = datetime.now(UTC)
    starts_at = data.starts_at or now
    check_window(starts_at, data.ends_at, now)
    await _check_scope(db, data.scope, data.scope_ids)
    await _check_qualification_targets(db, data.qualification)
    assert data.code is not None
    if await repository.code_taken(db, data.code):
        raise PromotionCodeTakenError(data.code)
    promotion = Promotion(
        name=data.name,
        title=data.title,
        description=data.description,
        code=data.code,
        audience=data.audience,
        kind=data.kind,
        percent_bp=data.percent_bp,
        amount_usd_minor=data.amount_usd_minor,
        max_discount_usd_minor=data.max_discount_usd_minor,
        min_subtotal_usd_minor=data.min_subtotal_usd_minor,
        scope=data.scope,
        scope_ids=[str(i) for i in data.scope_ids],
        starts_at=starts_at,
        ends_at=data.ends_at,
        total_cap=data.total_cap,
        per_customer_cap=data.per_customer_cap,
        qualification=(
            data.qualification.model_dump(mode="json") if data.qualification is not None else None
        ),
        max_discoveries=data.max_discoveries,
        send_email=data.send_email,
        status=PromotionStatus.DRAFT.value,
        created_by=actor,
    )
    try:
        async with db.begin_nested():
            await repository.save(db, promotion)
    except IntegrityError as exc:  # lost a race for the code
        raise PromotionCodeTakenError(data.code) from exc
    return promotion


async def update_promotion(
    db: AsyncSession, promotion_id: UUID, data: PromotionUpdate
) -> tuple[Promotion, dict]:
    """Returns the promotion and what changed ({field: [before, after]}). Locked fields on an
    active promotion are refused whole, not silently dropped."""
    promotion = await get(db, promotion_id, for_update=True)
    now = datetime.now(UTC)
    if promotion.status in (PromotionStatus.ARCHIVED.value, PromotionStatus.EXPIRED.value) or (
        state_of(promotion, now) == "expired"
    ):
        raise PromotionStateError(promotion.id, state_of(promotion, now), "edited")
    sent = data.model_dump(exclude_unset=True)
    if "qualification" in sent:
        sent["qualification"] = (
            data.qualification.model_dump(mode="json") if data.qualification is not None else None
        )
    if promotion.status != PromotionStatus.DRAFT.value:
        locked = sorted(_DEAL_FIELDS & set(sent))
        if locked:
            raise PromotionLockedError(locked)

    new_code = sent.get("code")
    if (
        new_code is not None
        and new_code != promotion.code
        and await repository.code_taken(db, new_code, exclude=promotion.id)
    ):
        raise PromotionCodeTakenError(new_code)
    if any(f in sent for f in _TERM_FIELDS):
        merged = {f: getattr(promotion, f) for f in _TERM_FIELDS}
        merged["scope_ids"] = [UUID(i) for i in promotion.scope_ids]
        merged.update({f: sent[f] for f in _TERM_FIELDS if f in sent})
        try:
            TermsIn.model_validate(merged)
        except ValidationError as exc:
            raise PromotionTermsError(
                "; ".join(str(e["msg"]).removeprefix("Value error, ") for e in exc.errors())
            ) from exc
        await _check_scope(db, merged["scope"], merged["scope_ids"])
    if {"qualification", "max_discoveries", "send_email"} & set(sent):
        merged_q = sent.get("qualification", promotion.qualification)
        try:
            check_audience(
                promotion.audience,
                qualification.parse(merged_q),
                sent.get("max_discoveries", promotion.max_discoveries),
                sent.get("send_email", promotion.send_email),
            )
        except ValueError as exc:
            raise PromotionTermsError(str(exc)) from exc
        if "qualification" in sent:
            await _check_qualification_targets(db, qualification.parse(merged_q))
    starts_at = sent.get("starts_at") or _utc(promotion.starts_at)
    ends_at = sent.get("ends_at") or _utc(promotion.ends_at)
    if "starts_at" in sent or "ends_at" in sent:
        check_window(starts_at, ends_at, now)
    if "total_cap" in sent and sent["total_cap"] is not None:
        used, _ = await repository.usage(db, promotion.id, UUID(int=0))
        if sent["total_cap"] < used:
            raise PromotionTermsError(f"total_cap cannot be below the {used} already used")

    changes: dict[str, list] = {}
    for field, value in sent.items():
        if value is None and field in _NOT_CLEARABLE:
            raise PromotionTermsError(f"{field} cannot be cleared")
        stored = [str(i) for i in value] if field == "scope_ids" and value is not None else value
        before = getattr(promotion, field)
        if before != stored:
            changes[field] = [_plain(before), _plain(stored)]
            setattr(promotion, field, stored)
    if changes:
        await repository.save(db, promotion)
    return promotion, changes


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, datetime) else value


async def activate(db: AsyncSession, promotion_id: UUID) -> Promotion:
    promotion = await get(db, promotion_id, for_update=True)
    if promotion.status != PromotionStatus.DRAFT.value:
        raise PromotionStateError(promotion.id, promotion.status, "active")
    now = datetime.now(UTC)
    check_window(_utc(promotion.starts_at), _utc(promotion.ends_at), now)
    promotion.status = PromotionStatus.ACTIVE.value
    promotion.activated_at = now
    await repository.save(db, promotion)
    return promotion


async def archive(db: AsyncSession, promotion_id: UUID) -> Promotion:
    """Stop a promotion for good. Coupons already issued stay on record and show as withdrawn;
    orders that already carry it are unaffected."""
    promotion = await get(db, promotion_id, for_update=True)
    if promotion.status == PromotionStatus.ARCHIVED.value:
        raise PromotionStateError(promotion.id, promotion.status, "archived")
    promotion.status = PromotionStatus.ARCHIVED.value
    await repository.save(db, promotion)
    return promotion


# -- may this customer use it ------------------------------------------------------------


@dataclass
class LineInput:
    """One cart line as the discount needs it. Prices are in the order's currency, the cost in
    USD (converted here)."""

    key: str
    product_id: UUID
    quantity: int
    unit_minor: int
    cost_usd_minor: int | None


@dataclass
class Evaluation:
    promotion: Promotion
    grant: PromotionGrant | None
    discount: DiscountResult


def is_live(promotion: Promotion, now: datetime) -> bool:
    return state_of(promotion, now) == "live"


async def usable_grant(
    db: AsyncSession, promotion: Promotion, customer_id: UUID, now: datetime
) -> PromotionGrant | None:
    """Raises CodeInvalidError unless this customer may use the promotion now. Returns the
    coupon they hold when the audience needs one. One error for every reason."""
    if not is_live(promotion, now):
        raise CodeInvalidError()
    grant: PromotionGrant | None = None
    if promotion.audience in _NEEDS_GRANT:
        grant = await repository.get_grant(db, promotion.id, customer_id)
        if (
            grant is None
            or grant.status != GrantStatus.AVAILABLE.value
            or _utc(grant.expires_at) <= now
        ):
            raise CodeInvalidError()
    elif promotion.audience == PromotionAudience.QUALIFIED.value:
        # One shared code that only works for customers who qualify today. Their coupon (made
        # when they first apply it) is a record in their wallet, not a requirement.
        if not await qualification.qualifies(
            db, qualification.parse(promotion.qualification), customer_id
        ):
            raise CodeInvalidError()
        held = await repository.get_grant(db, promotion.id, customer_id)
        if held is not None and held.status == GrantStatus.REVOKED.value:
            raise CodeInvalidError()
        if held is not None and held.status == GrantStatus.AVAILABLE.value:
            grant = held
    elif promotion.audience != PromotionAudience.PUBLIC.value:
        raise CodeInvalidError()
    used, by_customer = await repository.usage(db, promotion.id, customer_id)
    if promotion.total_cap is not None and used >= promotion.total_cap:
        raise CodeInvalidError()
    if by_customer >= promotion.per_customer_cap:
        raise CodeInvalidError()
    return grant


async def find_by_code(db: AsyncSession, raw_code: str) -> Promotion:
    """The promotion a typed code names. Whether this customer may use it is `evaluate`'s call;
    a code that names nothing is the same error as one they may not use."""
    code = normalize_code(raw_code)
    promotion = await repository.get_by_code(db, code) if code else None
    if promotion is None:
        raise CodeInvalidError()
    return promotion


async def _eligible_products(
    db: AsyncSession, promotion: Promotion, product_ids: list[UUID]
) -> set[UUID]:
    if promotion.scope == "order":
        return set(product_ids)
    scope_ids = [UUID(i) for i in promotion.scope_ids]
    if promotion.scope == "products":
        return set(product_ids) & set(scope_ids)
    clauses = []
    dialect = db.get_bind().dialect.name
    for collection_id in scope_ids:
        collection = await catalog_repo.get_collection(db, collection_id)
        if collection is not None:
            clauses.append(catalog_service.membership_clause(collection, dialect))
    if not clauses or not product_ids:
        return set()
    rows = await db.execute(select(Product.id).where(Product.id.in_(product_ids), or_(*clauses)))
    return set(rows.scalars())


async def evaluate(
    db: AsyncSession,
    promotion: Promotion,
    customer_id: UUID,
    lines: list[LineInput],
    fx: FxRate | None,
) -> Evaluation:
    """What this promotion takes off these lines for this customer. Raises CodeInvalidError when
    they may not use it, PromotionNotApplicableError when the code is theirs but the cart does
    not fit it. `lines` are the lines that can be bought."""
    now = datetime.now(UTC)
    grant = await usable_grant(db, promotion, customer_id, now)
    eligible = await _eligible_products(db, promotion, [line.product_id for line in lines])
    discount_lines = [
        DiscountLine(
            key=line.key,
            quantity=line.quantity,
            unit_minor=line.unit_minor,
            cost_unit_minor=(
                None if line.cost_usd_minor is None else convert_usd_minor(line.cost_usd_minor, fx)
            ),
            eligible=line.product_id in eligible,
        )
        for line in lines
    ]
    result = compute(
        Terms(
            kind=promotion.kind,
            percent_bp=promotion.percent_bp,
            amount_usd_minor=promotion.amount_usd_minor,
            max_discount_usd_minor=promotion.max_discount_usd_minor,
            min_subtotal_usd_minor=promotion.min_subtotal_usd_minor,
        ),
        discount_lines,
        fx,
        convert_usd_minor(min_charge_usd_minor(), fx),
    )
    return Evaluation(promotion, grant, result)


def require_applicable(evaluation: Evaluation) -> Evaluation:
    """For the moment a customer applies a code: a code that would take nothing off this cart
    is refused with the reason, rather than applied and doing nothing."""
    result = evaluation.discount
    if result.reason is not None:
        raise PromotionNotApplicableError(result.reason, result.min_subtotal_minor)
    return evaluation


# -- the redemption ledger ---------------------------------------------------------------


async def lock(db: AsyncSession, promotion_id: UUID) -> None:
    """Serialise checkouts of one promotion: cap checks and the redemption they lead to happen
    one checkout at a time."""
    await repository.get(db, promotion_id, for_update=True)


async def hold(
    db: AsyncSession,
    evaluation: Evaluation,
    customer_id: UUID,
    order_id: UUID,
    currency: str,
) -> PromotionRedemption:
    if evaluation.grant is None and evaluation.promotion.audience == (
        PromotionAudience.QUALIFIED.value
    ):
        held = await repository.get_grant(db, evaluation.promotion.id, customer_id)
        if held is None:  # used without being applied first: it is in their wallet now
            held = await _insert_grant(
                db,
                evaluation.promotion,
                customer_id,
                source="claimed",
                reason=None,
                issued_by=f"customer:{customer_id}",
                ttl_days=None,
                now=datetime.now(UTC),
            )
        evaluation.grant = held
    redemption = PromotionRedemption(
        promotion_id=evaluation.promotion.id,
        customer_id=customer_id,
        order_id=order_id,
        grant_id=evaluation.grant.id if evaluation.grant else None,
        discount_minor=evaluation.discount.total_minor,
        currency=currency,
        status=RedemptionStatus.HELD.value,
    )
    if evaluation.grant is not None:
        evaluation.grant.status = GrantStatus.USED.value
        evaluation.grant.used_order_id = order_id
        db.add(evaluation.grant)
    await repository.save(db, redemption)
    return redemption


async def consume_for_order(db: AsyncSession, order_id: UUID) -> None:
    """The order was paid. Safe to call for an order with no promotion, or twice. A place that
    had been given back (the order sat unpaid) is taken again: the money is in and the customer
    was promised this price, so it is honoured whatever the caps say now."""
    redemption = await repository.get_redemption_for_order(db, order_id, for_update=True)
    if redemption is None or redemption.status not in (
        RedemptionStatus.HELD.value,
        RedemptionStatus.RELEASED.value,
    ):
        return
    was_released = redemption.status == RedemptionStatus.RELEASED.value
    redemption.status = RedemptionStatus.CONSUMED.value
    redemption.settled_at = datetime.now(UTC)
    await repository.save(db, redemption)
    if was_released and redemption.grant_id is not None:
        grant = await repository.get_grant_by_id(db, redemption.grant_id, for_update=True)
        if grant is not None and grant.status == GrantStatus.AVAILABLE.value:
            grant.status = GrantStatus.USED.value
            grant.used_order_id = order_id
            await repository.save(db, grant)


async def release_for_order(db: AsyncSession, order_id: UUID) -> None:
    """The order was cancelled before it was paid: the place it held is free again, and the
    customer's coupon (if it was one) returns to the wallet unless it has run out meanwhile."""
    redemption = await repository.get_redemption_for_order(db, order_id, for_update=True)
    if redemption is None or redemption.status != RedemptionStatus.HELD.value:
        return
    await _release(db, redemption)


async def _release(db: AsyncSession, redemption: PromotionRedemption) -> None:
    now = datetime.now(UTC)
    redemption.status = RedemptionStatus.RELEASED.value
    redemption.settled_at = now
    await repository.save(db, redemption)
    if redemption.grant_id is None:
        return
    grant = await repository.get_grant_by_id(db, redemption.grant_id, for_update=True)
    if grant is not None and grant.status == GrantStatus.USED.value:
        grant.status = (
            GrantStatus.AVAILABLE.value
            if _utc(grant.expires_at) > now
            else GrantStatus.EXPIRED.value
        )
        grant.used_order_id = None
        await repository.save(db, grant)


async def release_stale_holds(db: AsyncSession, now: datetime, limit: int = 200) -> int:
    """Give back the places of orders that have sat unpaid for `PROMOTION_HOLD_HOURS`, so
    abandoned checkouts cannot use up a cap. The order is untouched and can still be paid:
    `reclaim_for_order` takes the place again then, if one is free."""
    held_before = now - timedelta(hours=promotion_hold_hours())
    released = 0
    for redemption in await repository.stale_holds(db, held_before, limit):
        await _release(db, redemption)
        released += 1
    return released


async def reclaim_for_order(db: AsyncSession, order_id: UUID, customer_id: UUID) -> None:
    """Before an unpaid order is paid: if its place was given back, take it again. Raises
    `PromotionHoldLapsedError` when it cannot be had (the promotion ended or ran out, or the
    coupon was used on another order), so the customer is not charged a price we cannot honour.
    Nothing to do for an order with no promotion or one whose place is still held."""
    seen = await repository.get_redemption_for_order(db, order_id)
    if seen is None or seen.status != RedemptionStatus.RELEASED.value:
        return
    promotion = await repository.get(db, seen.promotion_id, for_update=True)  # one at a time
    redemption = await repository.get_redemption_for_order(db, order_id, for_update=True)
    if promotion is None or redemption is None:
        raise PromotionHoldLapsedError(order_id)
    if redemption.status != RedemptionStatus.RELEASED.value:
        return  # another request got there first
    try:
        grant = await usable_grant(db, promotion, customer_id, datetime.now(UTC))
    except CodeInvalidError:
        raise PromotionHoldLapsedError(order_id) from None
    if grant is not None:
        grant.status = GrantStatus.USED.value
        grant.used_order_id = order_id
        await repository.save(db, grant)
    redemption.status = RedemptionStatus.HELD.value
    redemption.settled_at = None
    await repository.save(db, redemption)


# -- coupons -----------------------------------------------------------------------------


async def issue_grant(
    db: AsyncSession,
    promotion_id: UUID,
    customer_id: UUID,
    *,
    source: str,
    reason: str | None,
    issued_by: str,
    ttl_days: int | None = None,
) -> PromotionGrant:
    """Give one customer a coupon. It expires after `ttl_days` (at most the configured limit)
    and never after the promotion does. One per customer per promotion."""
    promotion = await get(db, promotion_id, for_update=True)
    now = datetime.now(UTC)
    if not is_live(promotion, now):
        raise PromotionStateError(promotion.id, state_of(promotion, now), "issued from")
    if promotion.audience not in _NEEDS_GRANT:
        raise PromotionStateError(promotion.id, promotion.audience, "issued from")
    if await customers_repo.get_customer(db, customer_id) is None:
        raise RecipientNotFoundError(customer_id)
    if await repository.get_grant(db, promotion.id, customer_id) is not None:
        raise GrantExistsError(promotion.id, customer_id)
    return await _insert_grant(
        db,
        promotion,
        customer_id,
        source=source,
        reason=reason,
        issued_by=issued_by,
        ttl_days=ttl_days,
        now=now,
    )


async def _insert_grant(
    db: AsyncSession,
    promotion: Promotion,
    customer_id: UUID,
    *,
    source: str,
    reason: str | None,
    issued_by: str,
    ttl_days: int | None,
    now: datetime,
    status: str = GrantStatus.AVAILABLE.value,
    used_order_id: UUID | None = None,
) -> PromotionGrant:
    """The one place a coupon is made: it lasts `ttl_days` (never more than the configured
    limit) and never past the promotion's own end."""
    days = min(ttl_days or promotion_max_days(), promotion_max_days())
    grant = PromotionGrant(
        promotion_id=promotion.id,
        customer_id=customer_id,
        source=source,
        reason=reason,
        issued_by=issued_by,
        expires_at=min(now + timedelta(days=days), _utc(promotion.ends_at)),
        status=status,
        used_order_id=used_order_id,
    )
    try:
        async with db.begin_nested():
            await repository.save(db, grant)
    except IntegrityError as exc:
        raise GrantExistsError(promotion.id, customer_id) from exc
    return grant


async def claim(db: AsyncSession, promotion: Promotion, customer_id: UUID) -> None:
    """A customer applied a shared code that qualified them: put it in their wallet (once)."""
    if promotion.audience != PromotionAudience.QUALIFIED.value:
        return
    if await repository.get_grant(db, promotion.id, customer_id) is not None:
        return
    await _insert_grant(
        db,
        promotion,
        customer_id,
        source="claimed",
        reason=None,
        issued_by=f"customer:{customer_id}",
        ttl_days=None,
        now=datetime.now(UTC),
    )


async def revoke_grant(db: AsyncSession, grant_id: UUID, actor: str) -> PromotionGrant:
    grant = await repository.get_grant_by_id(db, grant_id, for_update=True)
    if grant is None:
        raise GrantNotFoundError(grant_id)
    if grant.status != GrantStatus.AVAILABLE.value:
        raise GrantStateError(grant.id, grant.status)
    grant.status = GrantStatus.REVOKED.value
    grant.revoked_at = datetime.now(UTC)
    grant.revoked_by = actor
    await repository.save(db, grant)
    return grant


def coupon_view(grant: PromotionGrant, promotion: Promotion, now: datetime) -> CouponResponse:
    """A coupon as its holder sees it: wording, value, expiry and where it stands. Nothing
    about why they hold it or how they qualified."""
    archived_reason: str | None = None
    if grant.status == GrantStatus.USED.value:
        status = "used"
    elif grant.status == GrantStatus.REVOKED.value or promotion.status == (
        PromotionStatus.ARCHIVED.value
    ):
        status, archived_reason = "archived", "withdrawn"
    elif (
        grant.status == GrantStatus.EXPIRED.value
        or _utc(grant.expires_at) <= now
        or _utc(promotion.ends_at) <= now
        or promotion.status == PromotionStatus.EXPIRED.value
    ):
        status, archived_reason = "archived", "expired"
    else:
        status = "available"
    expires = min(_utc(grant.expires_at), _utc(promotion.ends_at))
    return CouponResponse(
        id=grant.id,
        code=promotion.code,
        title=promotion.title,
        description=promotion.description,
        value=CouponValue(
            kind=promotion.kind,
            percent_bp=promotion.percent_bp,
            amount_usd_minor=promotion.amount_usd_minor,
        ),
        expires_at=expires,
        status=status,
        archived_reason=archived_reason,
        received_at=_utc(grant.created_at),
    )


async def wallet(
    db: AsyncSession, customer_id: UUID, state: str | None, limit: int, offset: int
) -> tuple[list[CouponResponse], int]:
    now = datetime.now(UTC)
    rows, total = await repository.wallet(db, customer_id, state, now, limit, offset)
    return [coupon_view(g, p, now) for g, p in rows], total


# -- admin numbers -----------------------------------------------------------------------


async def audience(db: AsyncSession, promotion_id: UUID) -> AudienceResponse:
    """How a promotion is doing. Works on a draft as well as a live one, so an admin can see
    how many customers qualify before activating and how it goes after."""
    promotion = await get(db, promotion_id)
    now = datetime.now(UTC)
    grants = await repository.grant_counts(db, promotion.id)
    redemptions = await repository.redemption_counts(db, promotion.id)
    rule = qualification.parse(promotion.qualification)
    qualifying: int | None = None
    emailable: int | None = None
    if rule is not None:
        qualifying = await qualification.count(db, rule)
        emailable = await qualification.count(db, rule, marketing_only=True)
    elif promotion.audience == PromotionAudience.PUBLIC.value:
        emailable = await qualification.count(db, None, marketing_only=True)
    discovered = sum(grants.values()) if promotion.audience == PromotionAudience.EGG.value else None
    return AudienceResponse(
        promotion_id=promotion.id,
        audience=promotion.audience,
        state=state_of(promotion, now),
        qualifying_now=qualifying,
        emailable=emailable,
        discovered=discovered,
        discoveries_left=(
            None
            if discovered is None or promotion.max_discoveries is None
            else max(promotion.max_discoveries - discovered, 0)
        ),
        granted=sum(grants.values()),
        unused=grants[GrantStatus.AVAILABLE.value],
        held=redemptions[RedemptionStatus.HELD.value],
        redeemed=redemptions[RedemptionStatus.CONSUMED.value],
        released=redemptions[RedemptionStatus.RELEASED.value],
        as_of=now,
    )


async def expire_due(db: AsyncSession) -> dict:
    promotions, grants = await repository.expire_due(db, datetime.now(UTC))
    return {"promotions_expired": promotions, "coupons_expired": grants}
