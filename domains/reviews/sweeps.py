"""The two scheduled jobs of the reviews feature.

Requests. A week after delivery each order gets one "how did it turn out" email listing the
products still unreviewed, and one reminder later in the window if some remain. Neither offers
anything. A request is marked handled whether or not an email went out (the customer opted out,
the account is gone, everything is already reviewed), so the sweep decides each order once.

Reconcile. Rating counters are kept in step by every status change; the nightly pass compares them
with the reviews themselves and repairs any drift.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    frontend_base_url,
    review_reminder_day,
    review_request_delay_days,
)
from domains.catalog.models import Product
from domains.customers.models import Customer
from domains.orders.models import Order
from domains.reviews import repository, service
from domains.reviews.models import ReviewRequest

BATCH = 100


async def _orders_due(
    db: AsyncSession,
    *,
    handled_column,
    due_before: datetime,
    now: datetime,
    limit: int,
    extra: list,
) -> list[UUID]:
    rows = await db.execute(
        select(ReviewRequest.order_id)
        .where(
            handled_column.is_(None),
            ReviewRequest.opens_at <= due_before,
            ReviewRequest.expires_at > now,
            *extra,
        )
        .group_by(ReviewRequest.order_id)
        .order_by(func.min(ReviewRequest.opens_at), ReviewRequest.order_id)
        .limit(limit)
    )
    return list(rows.scalars().all())


async def _unreviewed_titles(
    db: AsyncSession, order: Order, requests: list[ReviewRequest], now: datetime
) -> tuple[list[dict], datetime | None]:
    """(titles of the products still open for review, when the last window closes). Each product is
    listed once, however many lines of the order held it: the email says reviews are one per
    product."""
    items: list[dict] = []
    listed: set[UUID] = set()
    closes: datetime | None = None
    for request in requests:
        if service.rules.aware(request.expires_at) <= now:
            continue
        if await repository.get_by_customer_product(db, order.customer_id, request.product_id):
            continue
        product = await db.get(Product, request.product_id)
        if product is None:
            continue
        expiry = service.rules.aware(request.expires_at)
        closes = expiry if closes is None or expiry > closes else closes
        if request.product_id not in listed:
            listed.add(request.product_id)
            items.append({"title": product.title})
    return items, closes


async def _stage(db: AsyncSession, now: datetime, limit: int, *, reminder: bool) -> dict[str, int]:
    from workers import dispatch

    if reminder:
        handled = ReviewRequest.reminder_handled_at
        due_before = now - timedelta(days=review_reminder_day())
        # A reminder needs the request to have gone out a planned gap ago, so a sweep that was
        # down does not send both at once.
        gap = timedelta(days=review_reminder_day() - review_request_delay_days())
        extra = [
            ReviewRequest.request_handled_at.is_not(None),
            ReviewRequest.request_handled_at <= now - gap,
        ]
    else:
        handled = ReviewRequest.request_handled_at
        due_before = now - timedelta(days=review_request_delay_days())
        extra = []
    sent = skipped = 0
    for order_id in await _orders_due(
        db, handled_column=handled, due_before=due_before, now=now, limit=limit, extra=extra
    ):
        requests = [
            r
            for r in await repository.requests_for_order(db, order_id)
            if (r.reminder_handled_at if reminder else r.request_handled_at) is None
        ]
        order = await db.get(Order, order_id)
        customer = await db.get(Customer, order.customer_id) if order else None
        queued = False
        if (
            order is not None
            and customer is not None
            and customer.deleted_at is None
            and order.status not in repository.NOT_REVIEWABLE
        ):
            items, closes = await _unreviewed_titles(db, order, requests, now)
            if items and closes is not None:
                context = {
                    "order_number": order.order_number,
                    "items": items,
                    "link": f"{frontend_base_url()}/account/reviews?order={order_id}",
                }
                if reminder:
                    context["closes_on"] = f"{closes.day} {closes:%B %Y}"
                queued = await dispatch.enqueue_review_request(
                    db,
                    dedupe=f"review-{'reminder' if reminder else 'request'}:{order_id}",
                    customer_id=customer.id,
                    to_email=customer.email,
                    to_name=customer.first_name or "there",
                    context=context,
                    reminder=reminder,
                )
        column = "reminder_handled_at" if reminder else "request_handled_at"
        await db.execute(
            update(ReviewRequest)
            .where(ReviewRequest.id.in_([r.id for r in requests]))
            .values({column: now})
        )
        sent += int(queued)
        skipped += int(not queued)
    return {"sent": sent, "skipped": skipped}


async def run_requests(db: AsyncSession, now: datetime, limit: int = BATCH) -> dict:
    """Queue this run's request and reminder emails. Safe to run twice."""
    first = await _stage(db, now, limit, reminder=False)
    second = await _stage(db, now, limit, reminder=True)
    return {
        "review_requests": first["sent"],
        "review_reminders": second["sent"],
        "skipped": first["skipped"] + second["skipped"],
    }


async def run_reconcile(db: AsyncSession) -> dict:
    return await service.reconcile_ratings(db)
