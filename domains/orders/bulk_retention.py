"""Retirement of event products.

An event product is made for one buyer and carries that buyer's design. Seven days
(BULK_RETIRE_AFTER_DAYS) after the order is fulfilled or cancelled it is deleted here and at the
print provider, and the design file addresses stored for the order's lines are cleared, so what
the storefront tells customers (custom designs are not kept) is true. The order itself stays:
titles, SKUs, quantities and prices are the record of what was bought, and never hold a design.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.config import bulk_retire_after_days
from domains.admin import audit
from domains.catalog import repository as catalog_repo
from domains.catalog import service as catalog_service
from domains.catalog.models import ProductStatus, Variant
from domains.fulfillment import repository as fulfillment_repo
from domains.fulfillment.adapters import registry as adapter_registry
from domains.ops import service as ops_service
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.models import (
    CartItem,
    Order,
    OrderEvent,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.payments.models import Payment, PaymentTransaction, RefundRequest, RefundRequestStatus
from shared.providers import ProviderError

_END_EVENTS = (OrderEventKind.FULFILLED, OrderEventKind.CANCELLED)


def settled_at(order: Order) -> datetime | None:
    """When the order reached its end: the first FULFILLED event (as the rewards walk does) or
    its CANCELLED event. None while it is still in progress. `order.events` must be loaded."""
    times = [
        e.created_at if e.created_at.tzinfo else e.created_at.replace(tzinfo=UTC)
        for e in order.events
        if e.kind in _END_EVENTS
    ]
    return min(times) if times else None


def retire_on(order: Order) -> datetime | None:
    """When the order's event product is due to be deleted, or None until it is settled."""
    ended = settled_at(order)
    return None if ended is None else ended + timedelta(days=bulk_retire_after_days())


RETIRE_BATCH = 10  # small: each order may call the provider
# Orders in these states still need their product (a payment, a print run or a delivery is
# ahead), so another one that shares it stops the product being deleted.
_OPEN = (OrderStatus.PENDING_PAYMENT, OrderStatus.PAID, OrderStatus.ROUTED)
_ACTOR = "system:bulk-retention"


async def _mark_checked(db: AsyncSession, order: Order, now: datetime) -> None:
    """Note that this run looked at the order and could not retire it. The next run takes the
    orders looked at longest ago first, so a few that stay stuck cannot fill every batch."""
    order.bulk_meta = {**(order.bulk_meta or {}), "retire_checked_at": now.isoformat()}
    await orders_repo.save(db, order)


async def _blocked_by_refund(db: AsyncSession, order_id: UUID) -> bool:
    """An open refund request or a refund still in flight keeps the evidence: the order is not
    retired until the money has settled either way."""
    open_request = (
        select(RefundRequest.id)
        .join(Payment, Payment.id == RefundRequest.payment_id)
        .where(Payment.order_id == order_id, RefundRequest.status == RefundRequestStatus.REQUESTED)
        .exists()
    )
    in_flight = (
        select(PaymentTransaction.id)
        .join(Payment, Payment.id == PaymentTransaction.payment_id)
        .where(
            Payment.order_id == order_id,
            PaymentTransaction.kind == "refund",
            PaymentTransaction.status.in_(("initiated", "pending")),
        )
        .exists()
    )
    return bool(await db.scalar(select(open_request | in_flight)))


async def _still_needed(db: AsyncSession, product_id: UUID, except_order: UUID) -> bool:
    """Another order that is not finished, or a cart, still refers to this product."""
    in_order = await db.scalar(
        select(
            select(OrderItem.id)
            .join(Variant, Variant.id == OrderItem.variant_id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Variant.product_id == product_id,
                Order.id != except_order,
                Order.status.in_(_OPEN),
            )
            .exists()
        )
    )
    in_cart = await db.scalar(
        select(
            select(CartItem.id)
            .join(Variant, Variant.id == CartItem.variant_id)
            .where(Variant.product_id == product_id)
            .exists()
        )
    )
    return bool(in_order or in_cart)


async def _retire_product(db: AsyncSession, product_id: UUID, order_id: UUID) -> str:
    """Delete one event product here and at the provider. Returns `gone` (done, or it was
    already deleted), `kept` (something still needs it) or raises ProviderError (try again
    later). Provider first: the local row holds the provider's product id, so a failure after
    the provider delete would otherwise strand the design there."""
    product = await catalog_repo.get_product(db, product_id, for_update=True)
    if product is None:
        return "gone"
    if product.status != ProductStatus.DRAFT:
        return "kept"  # published or archived by hand: never delete what the owner kept
    if await _still_needed(db, product_id, order_id):
        return "kept"
    provider_id = ((product.metafields or {}).get("provider") or {}).get("printify_product_id")
    if provider_id:
        adapter = adapter_registry.get("printify")
        delete = getattr(adapter, "delete_product", None)
        if delete is not None:
            await delete(product_id=str(provider_id))
    await catalog_service.delete_draft(db, product_id)
    return "gone"


async def retire_event_products(db: AsyncSession, now: datetime | None = None) -> dict:
    """Delete the event product of every admin-created order that was fulfilled or cancelled at
    least BULK_RETIRE_AFTER_DAYS ago, and clear the design file addresses stored for its lines.

    Safe to run any number of times: an order is skipped once `retired_at` is set; a provider
    that does not answer leaves the product in place and the next run finishes the job; a
    provider that already lost the product counts as done. One order failing never stops the
    batch. Flushes only; the caller owns the commit."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=bulk_retire_after_days())
    ended = (
        select(OrderEvent.order_id)
        .where(OrderEvent.kind.in_(_END_EVENTS))
        .group_by(OrderEvent.order_id)
        .having(func.min(OrderEvent.created_at) <= cutoff)
    )
    due = (
        (
            await db.execute(
                select(Order)
                .options(selectinload(Order.events))
                .where(
                    Order.bulk_meta.is_not(None),
                    Order.bulk_meta["retired_at"].as_string().is_(None),
                    Order.id.in_(ended),
                )
                # Never-checked orders first, then the one looked at longest ago: an order that
                # keeps waiting (a refund, a published product) moves to the back each run.
                .order_by(
                    Order.bulk_meta["retire_checked_at"].as_string().asc().nulls_first(),
                    Order.created_at,
                    Order.id,
                )
                .limit(RETIRE_BATCH)
            )
        )
        .scalars()
        .all()
    )
    stats = {"retired": 0, "waiting": 0, "failed": 0}
    for order in due:
        if await _blocked_by_refund(db, order.id):
            stats["waiting"] += 1
            await _mark_checked(db, order, now)
            continue
        stuck = False
        try:
            async with db.begin_nested():
                outcomes = [
                    await _retire_product(db, UUID(pid), order.id)
                    for pid in (order.bulk_meta or {}).get("product_ids", [])
                ]
                if "kept" in outcomes:
                    stats["waiting"] += 1
                    stuck = True
                else:
                    cleared = await fulfillment_repo.clear_print_file_urls(db, order.id)
                    order.bulk_meta = {**(order.bulk_meta or {}), "retired_at": now.isoformat()}
                    await orders_repo.save(db, order)
                    await orders_repo.record_event(
                        db,
                        order,
                        OrderEventKind.ADJUSTMENT,
                        _ACTOR,
                        # Not in the customer allowlist, so hidden from them.
                        meta={"bulk_product_retired": {"print_files_cleared": cleared}},
                    )
                    await audit.record(
                        db,
                        (None, _ACTOR),
                        "bulk_product_retired",
                        "order",
                        order.id,
                        cleared=cleared,
                    )
                    contact = await orders_service.customer_contact(db, order.customer_id)
                    if contact is not None:
                        from workers import dispatch

                        # After the deletion, not before: it is a report, never a promise.
                        await dispatch.enqueue_bulk_design_deleted(
                            db,
                            order_id=order.id,
                            order_number=order.order_number,
                            to_email=contact[0],
                            to_name=contact[1],
                        )
                    stats["retired"] += 1
        except ProviderError as exc:
            # The provider did not answer (or refused): nothing was deleted here for this
            # order, so a later run starts again.
            stats["failed"] += 1
            stuck = True
            await ops_service.record_failure(
                db,
                "bulk.retire_product",
                str(order.id),
                f"{type(exc).__name__}: {exc}",
                {"order_id": str(order.id)},
            )
        if stuck:
            await _mark_checked(db, order, now)
    return stats
