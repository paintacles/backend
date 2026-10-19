"""Review rules: who may review, the one edit, moderation, and the admin's tools.

Reviews are verified-buyer only. A customer may review a product once, within a window that
opens when the order is delivered. The window is stored on a `ReviewRequest` per order item and
judged against the clock when used; no status flips when it lapses. Every review starts pending.
Only `change_status` moves a review between statuses, and it keeps the product's rating counters
in step, so the average can never drift from what is shown.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import review_edit_days
from domains.catalog.image_service import thumbnail_url
from domains.catalog.models import Product
from domains.customers.models import Customer
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders.models import Order, OrderItem
from domains.reviews import filters, repository, rules, thanks_copy
from domains.reviews.errors import (
    InjectionRefusedError,
    InvalidReviewTransitionError,
    ReviewEditUsedError,
    ReviewEditWindowClosedError,
    ReviewExistsError,
    ReviewNotEditableError,
    ReviewNotFoundError,
    ReviewOrderNotEligibleError,
    ReviewTargetNotFoundError,
    ReviewWindowClosedError,
)
from domains.reviews.models import (
    Review,
    ReviewRequest,
    ReviewSource,
    ReviewStatus,
)
from domains.reviews.schemas import (
    AdminEdit,
    AdminReview,
    AdminReviewDetail,
    InjectRequest,
    MyReview,
    PublicReview,
    ReviewableItem,
    ReviewableOrder,
    ReviewCreate,
    ReviewEdit,
    ReviewEventView,
)
from shared import audit

log = logging.getLogger("paintacles.reviews")


def _now() -> datetime:
    return datetime.now(UTC)


# -- opening the window -----------------------------------------------------------------------


async def open_requests_for_order(
    db: AsyncSession, order_id: UUID, delivered_at: datetime | None = None
) -> int:
    """Delivery opens the review window for every product in the order. Safe to call twice: an
    item that already has a request is left alone. Returns how many were opened."""
    opened_at = delivered_at or _now()
    order = await db.get(Order, order_id)
    if order is None:
        return 0
    have = await repository.request_item_ids(db, order_id)
    opened = 0
    for item, product_id in await repository.order_products(db, order_id):
        if item.id in have:
            continue
        db.add(
            ReviewRequest(
                customer_id=order.customer_id,
                product_id=product_id,
                order_id=order_id,
                order_item_id=item.id,
                opens_at=opened_at,
                expires_at=rules.window_closes(opened_at),
            )
        )
        opened += 1
    await db.flush()
    return opened


# -- eligibility ------------------------------------------------------------------------------


async def eligibility(
    db: AsyncSession, customer_id: UUID, product_id: UUID, now: datetime
) -> tuple[ReviewRequest, bool]:
    """The request that lets this customer review this product, and whether its order held more
    than one product. Raises with the reason when there is none.

    Order of checks matters for what the customer is told: nothing bought is a 404 (it does not
    say whether the product exists or the order is someone else's); an existing review beats a
    closed window; a cancelled or refunded order beats a closed window.
    """
    found = await repository.requests_for_customer_product(db, customer_id, product_id)
    if not found:
        raise ReviewTargetNotFoundError(product_id)
    if await repository.get_by_customer_product(db, customer_id, product_id) is not None:
        raise ReviewExistsError()
    standing = [(r, o) for r, o in found if o.status not in repository.NOT_REVIEWABLE]
    if not standing:
        raise ReviewOrderNotEligibleError()
    open_ones = [(r, o) for r, o in standing if rules.aware(r.expires_at) > now]
    if not open_ones:
        raise ReviewWindowClosedError()
    request, _ = max(open_ones, key=lambda pair: rules.aware(pair[0].expires_at))
    siblings = {r.product_id for r in await repository.requests_for_order(db, request.order_id)}
    return request, len(siblings) > 1


# -- writing ----------------------------------------------------------------------------------


async def _author(db: AsyncSession, customer_id: UUID) -> Customer:
    customer = await db.get(Customer, customer_id)
    if customer is None or customer.deleted_at is not None:
        raise ReviewTargetNotFoundError()
    return customer


async def submit(
    db: AsyncSession, customer_id: UUID, data: ReviewCreate, *, notify: bool = True
) -> Review:
    """Create one review, pending. The unique (customer, product) constraint is the backstop for
    two requests racing past the check."""
    now = _now()
    customer = await _author(db, customer_id)
    request, bulk = await eligibility(db, customer_id, data.product_id, now)
    review = Review(
        customer_id=customer_id,
        product_id=data.product_id,
        order_id=request.order_id,
        order_item_id=request.order_item_id,
        rating=data.rating,
        title=data.title,
        body=data.body,
        status=ReviewStatus.PENDING,
        source=ReviewSource.CUSTOMER,
        bulk_checkout=bulk,
        author_name=rules.public_name(customer.first_name, customer.last_name),
        flag_reasons=filters.flag_reasons(data.title, data.body),
        submitted_at=now,
        edit_until=rules.edit_deadline(now),
        edit_count=0,
    )
    try:
        async with db.begin_nested():
            db.add(review)
            await db.flush()
    except IntegrityError as exc:
        raise ReviewExistsError() from exc
    await repository.add_event(
        db, review.id, "created", audit.customer(customer_id), to_status=review.status.value
    )
    if notify:
        await _thank(db, customer, [review])
    return review


async def submit_bulk(
    db: AsyncSession, customer_id: UUID, order_id: UUID, items: list[ReviewCreate]
) -> list[tuple[ReviewCreate, Review | None, str]]:
    """Review several products of one order in one call. Each is stored on its own (and flagged
    `bulk_checkout` when the order held more than one product); one failing never blocks the rest.
    One thank-you covers the whole call."""
    order = await db.get(Order, order_id)
    if order is None or order.customer_id != customer_id:
        raise ReviewTargetNotFoundError(order_id)
    in_order = {r.product_id for r in await repository.requests_for_order(db, order_id)}
    results: list[tuple[ReviewCreate, Review | None, str]] = []
    created: list[Review] = []
    for data in items:
        if data.product_id not in in_order:
            results.append((data, None, "review_target_not_found"))
            continue
        try:
            async with db.begin_nested():
                review = await submit(db, customer_id, data, notify=False)
            created.append(review)
            results.append((data, review, "created"))
        except ReviewTargetNotFoundError:
            results.append((data, None, "review_target_not_found"))
        except ReviewWindowClosedError:
            results.append((data, None, "review_window_closed"))
        except ReviewOrderNotEligibleError:
            results.append((data, None, "review_order_not_eligible"))
        except ReviewExistsError:
            results.append((data, None, "review_exists"))
    if created:
        await _thank(db, await _author(db, customer_id), created)
    return results


async def _thank(db: AsyncSession, customer: Customer, reviews: list[Review]) -> None:
    from workers import dispatch

    titles = []
    for review in reviews:
        product = await db.get(Product, review.product_id)
        if product is not None:
            titles.append(product.title)
    order = await db.get(Order, reviews[0].order_id)
    name = customer.first_name or "there"
    subject, paragraphs = thanks_copy.compose(
        seed=str(reviews[0].id),
        name=name,
        titles=titles or ["your order"],
        order_number=order.order_number if order else "your order",
        ratings=[r.rating for r in reviews],
        edit_days=review_edit_days(),
    )
    await dispatch.enqueue_review_thanks(
        db,
        dedupe=f"review-thanks:{reviews[0].id}",
        customer_id=customer.id,
        to_email=customer.email,
        to_name=name,
        context={"subject_line": subject, "paragraphs": paragraphs},
    )


# -- the one customer edit --------------------------------------------------------------------


def can_edit(review: Review, now: datetime) -> bool:
    return (
        review.edit_count == 0
        and review.status != ReviewStatus.HIDDEN
        and rules.aware(review.edit_until) >= now
        and review.source == ReviewSource.CUSTOMER
    )


async def edit_once(
    db: AsyncSession, customer_id: UUID, review_id: UUID, data: ReviewEdit
) -> Review:
    """The customer's single edit, within `REVIEW_EDIT_DAYS` of submitting.

    The conditional UPDATE is the whole guard: `edit_count = 0` and the deadline are checked by
    the database in the same statement that writes, so two simultaneous edits cannot both win.
    An edit sends the review back to the queue, so what was approved is not what is shown.
    """
    now = _now()
    review = await repository.get_for_customer(db, customer_id, review_id)
    if review is None:
        raise ReviewNotFoundError(review_id)
    if review.status == ReviewStatus.HIDDEN or review.source != ReviewSource.CUSTOMER:
        raise ReviewNotEditableError()
    previous_status, previous_rating = review.status, review.rating
    values: dict = {"edit_count": 1, "edited_at": now}
    rating = data.rating if "rating" in data.model_fields_set else review.rating
    title = (data.title or None) if "title" in data.model_fields_set else review.title
    body = data.body if "body" in data.model_fields_set else review.body
    values.update(
        rating=rating, title=title, body=body, flag_reasons=filters.flag_reasons(title, body)
    )
    result = await db.execute(
        update(Review)
        .where(
            Review.id == review_id,
            Review.customer_id == customer_id,
            Review.edit_count == 0,
            Review.edit_until >= now,
            Review.status != ReviewStatus.HIDDEN,
        )
        .values(**values)
        .execution_options(synchronize_session=False)  # refreshed below; SQLite dates are naive
    )
    if result.rowcount != 1:
        await db.refresh(review)
        if review.edit_count >= 1:
            raise ReviewEditUsedError()
        if review.status == ReviewStatus.HIDDEN:
            raise ReviewNotEditableError()
        raise ReviewEditWindowClosedError()
    await db.refresh(review)
    await repository.add_event(
        db, review.id, "edit", audit.customer(customer_id), note="edited by customer"
    )
    if previous_status in (ReviewStatus.APPROVED, ReviewStatus.REJECTED):
        # A changed review is read again before it is shown again. The counted rating is the
        # one that was in the average, not the new one.
        await change_status(
            db,
            review,
            ReviewStatus.PENDING,
            audit.customer(customer_id),
            note="edited by customer",
            counted_rating=previous_rating,
        )
    return review


# -- moderation -------------------------------------------------------------------------------


async def change_status(
    db: AsyncSession,
    review: Review,
    to: ReviewStatus,
    actor: str,
    *,
    note: str | None = None,
    counted_rating: int | None = None,
) -> Review:
    """The only place a review's status changes: checks the move is allowed, records who and
    why, and moves the review in or out of the product's rating. `counted_rating` is the star it
    was counted under when that differs from `review.rating` (an edit that already wrote the new
    one)."""
    current = review.status
    if to == current or to not in rules.ALLOWED[current]:
        raise InvalidReviewTransitionError(current.value, to.value)
    delta = rules.aggregate_delta(current, to)
    review.status = to
    review.moderated_at = _now()
    review.moderated_by = actor
    await db.flush()
    if delta:
        await repository.bump_rating(
            db,
            review.product_id,
            counted_rating if counted_rating is not None else review.rating,
            delta,
        )
    await repository.add_event(
        db, review.id, "status", actor, from_status=current.value, to_status=to.value, note=note
    )
    return review


async def moderate(
    db: AsyncSession, admin_subject: str, review_id: UUID, to: ReviewStatus, note: str | None
) -> Review:
    review = await repository.get(db, review_id, for_update=True)
    if review is None:
        raise ReviewNotFoundError(review_id)
    return await change_status(db, review, to, audit.admin(admin_subject), note=note)


async def set_reply(db: AsyncSession, admin_subject: str, review_id: UUID, text: str) -> Review:
    review = await repository.get(db, review_id, for_update=True)
    if review is None:
        raise ReviewNotFoundError(review_id)
    review.store_reply = text
    review.store_reply_at = _now()
    review.store_reply_by = audit.admin(admin_subject)
    await db.flush()
    await repository.add_event(db, review.id, "reply", audit.admin(admin_subject))
    return review


async def clear_reply(db: AsyncSession, admin_subject: str, review_id: UUID) -> Review:
    review = await repository.get(db, review_id, for_update=True)
    if review is None:
        raise ReviewNotFoundError(review_id)
    review.store_reply = review.store_reply_at = review.store_reply_by = None
    await db.flush()
    await repository.add_event(db, review.id, "reply_cleared", audit.admin(admin_subject))
    return review


async def admin_edit(
    db: AsyncSession, admin_subject: str, review_id: UUID, data: AdminEdit
) -> Review:
    """Fix a review's words or stars at any time (a customer asked, or a typo). Does not use up
    the customer's edit. An approved review's star in the average moves with it."""
    review = await repository.get(db, review_id, for_update=True)
    if review is None:
        raise ReviewNotFoundError(review_id)
    old_rating = review.rating
    if "rating" in data.model_fields_set and data.rating is not None:
        review.rating = data.rating
    if "title" in data.model_fields_set:
        review.title = data.title or None
    if "body" in data.model_fields_set and data.body is not None:
        review.body = data.body
    review.flag_reasons = filters.flag_reasons(review.title, review.body)
    await db.flush()
    if review.status == ReviewStatus.APPROVED and review.rating != old_rating:
        await repository.bump_rating(db, review.product_id, old_rating, -1)
        await repository.bump_rating(db, review.product_id, review.rating, +1)
    await repository.add_event(
        db, review.id, "admin_edit", audit.admin(admin_subject), note=data.note
    )
    return review


async def inject(db: AsyncSession, admin_subject: str, data: InjectRequest) -> Review:
    """Record a review a customer sent by email. It must hang off a real, delivered, standing order
    item of a live account, and the customer must not already have reviewed the product. The
    window does not apply (the customer did write back); the customer cannot edit it afterwards."""
    now = _now()
    item = await db.get(OrderItem, data.order_item_id)
    if item is None or item.variant_id is None:
        raise InjectionRefusedError("order_item_not_found")
    order = await db.get(Order, item.order_id)
    if order is None or order.status in repository.NOT_REVIEWABLE:
        raise InjectionRefusedError("order_not_eligible")
    delivered = await _delivered(db, order.id)
    if not delivered:
        raise InjectionRefusedError("order_not_delivered")
    customer = await db.get(Customer, order.customer_id)
    if customer is None or customer.deleted_at is not None:
        raise InjectionRefusedError("customer_deleted")
    product_id = next(
        (p for i, p in await repository.order_products(db, order.id) if i.id == item.id), None
    )
    if product_id is None:
        raise InjectionRefusedError("order_item_not_found")
    if await repository.get_by_customer_product(db, customer.id, product_id) is not None:
        raise InjectionRefusedError("review_exists")
    siblings = {p for _, p in await repository.order_products(db, order.id)}
    review = Review(
        customer_id=customer.id,
        product_id=product_id,
        order_id=order.id,
        order_item_id=item.id,
        rating=data.rating,
        title=data.title,
        body=data.body,
        status=ReviewStatus.PENDING,
        source=ReviewSource.ADMIN_ENTERED,
        bulk_checkout=len(siblings) > 1,
        author_name=rules.public_name(customer.first_name, customer.last_name),
        flag_reasons=filters.flag_reasons(data.title, data.body),
        submitted_at=now,
        edit_until=now,
        edit_count=1,  # entered on the customer's behalf: changes go through support
    )
    try:
        async with db.begin_nested():
            db.add(review)
            await db.flush()
    except IntegrityError as exc:
        raise InjectionRefusedError("review_exists") from exc
    actor = audit.admin(admin_subject)
    await repository.add_event(
        db, review.id, "injected", actor, to_status="pending", note=data.note
    )
    if data.status == "approved":
        await change_status(db, review, ReviewStatus.APPROVED, actor, note=data.note)
    from workers import dispatch

    product = await db.get(Product, product_id)
    await dispatch.enqueue_review_added(
        db,
        dedupe=f"review-added:{review.id}",
        to_email=customer.email,
        to_name=customer.first_name or "there",
        context={"product": product.title if product else "your order"},
    )
    return review


async def _delivered(db: AsyncSession, order_id: UUID) -> bool:
    from sqlalchemy import select

    return (
        await db.execute(
            select(Fulfillment.id).where(
                Fulfillment.order_id == order_id, Fulfillment.status == FulfillmentStatus.DELIVERED
            )
        )
    ).first() is not None


# -- keeping the average honest ---------------------------------------------------------------


async def reconcile_ratings(db: AsyncSession) -> dict:
    """Compare every product's counters with its approved reviews and rewrite any that differ.
    Counters are kept in step by `change_status`; this is the backstop for a crash or a manual
    edit. Returns {"checked": products compared, "repaired": products rewritten}."""
    truth = await repository.approved_tally(db)
    counters = await repository.product_counters(db)
    repaired = 0
    for product_id, current in counters.items():
        wanted = {star: truth.get(product_id, {}).get(star, 0) for star in range(1, 6)}
        if current != wanted:
            log.warning(
                "reviews.reconcile repaired product=%s was=%s now=%s", product_id, current, wanted
            )
            await repository.set_counters(db, product_id, wanted)
            repaired += 1
    return {"checked": len(counters), "repaired": repaired}


def days_left(request: ReviewRequest, now: datetime) -> int:
    return max((rules.aware(request.expires_at) - now).days, 0)


# -- reading ----------------------------------------------------------------------------------


def _my_review(review: Review, product: Product, now: datetime) -> MyReview:
    return MyReview(
        id=review.id,
        product_id=review.product_id,
        product_title=product.title,
        product_handle=product.handle,
        rating=review.rating,
        title=review.title,
        body=review.body,
        status=review.status.value,
        bulk_checkout=review.bulk_checkout,
        submitted_at=review.submitted_at,
        can_edit=can_edit(review, now),
        edit_used=review.edit_count >= 1,
        edit_until=review.edit_until,
        store_reply=review.store_reply,
        store_reply_at=review.store_reply_at,
    )


async def view_mine(db: AsyncSession, review: Review) -> MyReview:
    product = await db.get(Product, review.product_id)
    assert product is not None  # reviews cascade with their product
    return _my_review(review, product, _now())


async def list_mine(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[MyReview], int]:
    rows, total = await repository.list_mine(db, customer_id, limit, offset)
    now = _now()
    return [_my_review(r, p, now) for r, p in rows], total


async def list_reviewable(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[ReviewableOrder], int]:
    """Products the customer can still review, grouped by order, soonest-to-close first. The page
    counts products, so one order can continue on the next page."""
    now = _now()
    rows, total = await repository.open_requests_page(db, customer_id, now, limit, offset)
    images = await repository.first_images(db, [p.id for _, _, p in rows])
    grouped: dict[UUID, ReviewableOrder] = {}
    for request, order, product in rows:
        entry = grouped.get(order.id)
        if entry is None:
            siblings = {r.product_id for r in await repository.requests_for_order(db, order.id)}
            entry = grouped[order.id] = ReviewableOrder(
                order_id=order.id,
                order_number=order.order_number,
                bulk_checkout=len(siblings) > 1,
                items=[],
            )
        image = images.get(product.id)
        entry.items.append(
            ReviewableItem(
                product_id=product.id,
                product_handle=product.handle,
                product_title=product.title,
                image_url=thumbnail_url(image.renditions, image.url) if image else None,
                expires_at=request.expires_at,
                days_left=days_left(request, now),
            )
        )
    return list(grouped.values()), total


async def list_public(
    db: AsyncSession, product: Product, sort: str, limit: int, offset: int
) -> tuple[list[PublicReview], int, float | None, int, dict[str, int]]:
    rows, total = await repository.list_public(db, product.id, sort, limit, offset)
    avg, count, per_star = await repository.breakdown(db, product.id)
    return (
        [
            PublicReview(
                author_name=r.author_name,
                rating=r.rating,
                title=r.title,
                body=r.body,
                submitted_at=r.submitted_at,
                store_reply=r.store_reply,
                store_reply_at=r.store_reply_at,
            )
            for r in rows
        ],
        total,
        avg,
        count,
        per_star,
    )


def _admin_view(review: Review, product: Product, order_number: str) -> AdminReview:
    return AdminReview(
        id=review.id,
        product_id=review.product_id,
        product_title=product.title,
        customer_id=review.customer_id,
        order_id=review.order_id,
        order_number=order_number,
        author_name=review.author_name,
        rating=review.rating,
        title=review.title,
        body=review.body,
        status=review.status.value,
        source=review.source.value,
        bulk_checkout=review.bulk_checkout,
        flag_reasons=list(review.flag_reasons or []),
        submitted_at=review.submitted_at,
        edit_count=review.edit_count,
        moderated_at=review.moderated_at,
        moderated_by=review.moderated_by,
        store_reply=review.store_reply,
        store_reply_at=review.store_reply_at,
        store_reply_by=review.store_reply_by,
        anonymized=review.anonymized_at is not None,
    )


async def admin_list(
    db: AsyncSession, limit: int, offset: int, **filters_
) -> tuple[list[AdminReview], int]:
    rows, total = await repository.admin_page(db, limit=limit, offset=offset, **filters_)
    return [_admin_view(r, p, n) for r, p, n in rows], total


async def admin_detail(db: AsyncSession, review_id: UUID) -> AdminReviewDetail:
    row = await repository.admin_row(db, review_id)
    if row is None:
        raise ReviewNotFoundError(review_id)
    review, product, number = row
    events = await repository.events_for(db, review_id)
    return AdminReviewDetail(
        **_admin_view(review, product, number).model_dump(),
        events=[
            ReviewEventView(
                kind=e.kind,
                from_status=e.from_status,
                to_status=e.to_status,
                actor=e.actor,
                note=e.note,
                created_at=e.created_at,
            )
            for e in events
        ],
    )
