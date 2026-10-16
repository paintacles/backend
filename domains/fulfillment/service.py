"""Fulfillment logic: paid-gated routing, guarded provider updates.

Money gate: route() calls payments.assert_paid first — no confirmed
payment, no provider call, no partial rows. Routing is idempotent per
order (existing fulfillment returns as-is). Provider updates only move
along the allow-list; anything else is recorded, never applied.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.catalog import artwork_service
from domains.fulfillment import repository
from domains.fulfillment.adapters import registry
from domains.fulfillment.errors import (
    CancelNotAllowedError,
    FulfillmentNotFoundError,
    IllegalFulfillmentTransitionError,
    MissingPrintFilesError,
    MissingProviderRefsError,
    MissingVariantMapError,
)
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders import service as orders_service
from domains.orders.errors import OrderNotFoundError
from domains.orders.models import Order, OrderStatus
from domains.payments import service as payments_service
from shared.providers import CreateOrder, FulfillmentLine, ProviderLineUnmapped, Recipient

_TRANSITIONS: dict[FulfillmentStatus, set[FulfillmentStatus]] = {
    FulfillmentStatus.CREATED: {FulfillmentStatus.ROUTED, FulfillmentStatus.CANCELLED},
    FulfillmentStatus.ROUTED: {
        FulfillmentStatus.FULFILLED,
        FulfillmentStatus.SHIPPED,
        FulfillmentStatus.CANCELLED,
    },
    FulfillmentStatus.FULFILLED: {FulfillmentStatus.SHIPPED, FulfillmentStatus.CANCELLED},
    FulfillmentStatus.SHIPPED: {FulfillmentStatus.DELIVERED},
    FulfillmentStatus.DELIVERED: set(),
    FulfillmentStatus.CANCELLED: set(),
}

# Adapter state name → our status. Adapters already normalize; this is the
# second gate (defense in depth: adapter output re-validated here).
_ADAPTER_STATES = {s.value for s in FulfillmentStatus}


async def _load_order(db: AsyncSession, order_id: UUID) -> Order:
    result = await db.execute(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    return order


async def route(db: AsyncSession, order_id: UUID, actor: str) -> Fulfillment:
    existing = await repository.get_for_order(db, order_id)
    if existing is not None:
        return existing

    order = await _load_order(db, order_id)
    if order.status != OrderStatus.PAID:
        raise IllegalFulfillmentTransitionError(order.status.value, "routed")
    await payments_service.assert_paid(db, order_id)

    adapter = registry.get(order.provider)
    lines: list[FulfillmentLine] = []
    files_source: dict[str, str] = {}
    for item in order.items:
        if item.variant_id is None:
            # Legacy line whose variant was deleted: unroutable, loudly.
            raise MissingVariantMapError(item.sku, order.provider)
        # What existed at checkout is frozen: the mapping is editable, and an order
        # already sold must not print differently because someone changed it later.
        frozen = await artwork_service.frozen_print_file(db, item.id)
        provider_variant_id = frozen.provider_variant_id if frozen else None
        mapped_files = [str(u) for u in frozen.urls] if frozen else []
        refs = dict(frozen.provider_refs or {}) if frozen else {}
        mapped_source = "map_snapshot" if frozen else "map_legacy"
        if not provider_variant_id or not mapped_files or not refs:
            # Something was missing when the order was placed (or the order predates
            # snapshots). An operator mapping it afterwards is the repair for a paid
            # order that cannot otherwise be fulfilled, so the live mapping may supply
            # ONLY what is missing, and the record says so.
            live = await repository.get_map(db, item.variant_id, order.provider)
            if live is not None:
                completed = False
                if not refs and live.provider_refs:
                    refs = dict(live.provider_refs)
                    completed = True
                if not provider_variant_id:
                    provider_variant_id = live.provider_variant_id
                    completed = True
                if not mapped_files:
                    mapped_files = [str(u) for u in (live.print_files or {}).get("urls", [])]
                    completed = completed or bool(mapped_files)
                if completed and frozen is not None:
                    mapped_source = "map_completed"
        if not provider_variant_id:
            raise MissingVariantMapError(str(item.variant_id), order.provider)
        # Uploaded artwork frozen onto the line takes precedence over mapped files.
        files = await artwork_service.frozen_urls_for_item(db, item.id)
        files_source[item.sku] = "snapshot" if files else mapped_source
        if not files:
            files = mapped_files
        if adapter.name != "test" and not files:
            raise MissingPrintFilesError(item.variant_id)
        lines.append(
            FulfillmentLine(
                sku=item.sku,
                quantity=item.quantity,
                provider_variant_id=provider_variant_id,
                files=files,
                provider_refs=refs,
            )
        )

    addr = order.shipping_address
    # Shipping method is standard (1) until checkout offers express/economy;
    # per-variant eligibility lives in variant attributes (express_eligible,
    # economy_eligible) for that future choice. Recorded for audit.
    try:
        created = await adapter.create_order(
            CreateOrder(
                external_id=str(order.id),
                recipient=Recipient(
                    name=f"{addr.get('first_name', '')} {addr.get('last_name', '')}".strip()
                    or "Customer",
                    address1=addr.get("line1", ""),
                    address2=addr.get("line2"),
                    city=addr.get("city", ""),
                    province=addr.get("province"),
                    postal_code=addr.get("postal_code", ""),
                    country=addr.get("country", "US"),
                    phone=addr.get("phone"),
                ),
                lines=lines,
            ),
            **({"shipping_method": 1} if adapter.name == "printify" else {}),
        )
    except ProviderLineUnmapped as exc:
        # Raised before any request was sent: the order stays paid and unrouted, and the
        # operator sees exactly which line lacks which provider reference.
        raise MissingProviderRefsError(exc.sku, order.provider, exc.reason) from exc
    fulfillment = Fulfillment(
        order_id=order.id,
        provider=order.provider,
        provider_order_id=created.provider_order_id,
        status=FulfillmentStatus.CREATED,
        tracking_number=created.tracking_number,
        tracking_url=created.tracking_url,
        carrier=created.carrier,
        raw={
            "create": created.raw,
            "shipping_method": 1 if order.provider == "printify" else None,
            "files_source": files_source,
        },
    )
    await repository.save(db, fulfillment)
    await orders_service.mark_routed(db, order.id, actor)
    # Immediately reconcile: providers often confirm synchronously.
    refreshed = await adapter.get_order(provider_order_id=created.provider_order_id)
    await apply_update(
        db,
        order.provider,
        created.provider_order_id,
        refreshed.status_raw,
        tracking_number=refreshed.tracking_number,
        tracking_url=refreshed.tracking_url,
        carrier=refreshed.carrier,
        raw=refreshed.raw,
        actor=f"provider:{order.provider}",
    )
    result = await repository.get_for_order(db, order_id)
    assert result is not None
    return result


async def apply_update(
    db: AsyncSession,
    provider: str,
    provider_order_id: str,
    status_raw: str,
    *,
    tracking_number: str | None = None,
    tracking_url: str | None = None,
    carrier: str | None = None,
    raw: dict | None = None,
    actor: str,
) -> Fulfillment | None:
    """Apply a provider status report. Unknown → recorded, never transitioned."""
    fulfillment = await repository.get_by_provider_id(db, provider, provider_order_id)
    if fulfillment is None:
        return None
    adapter = registry.get(provider)
    mapped = adapter.map_status(status_raw, has_tracking=tracking_number is not None)
    if tracking_number is not None and mapped in ("created", "routed", "fulfilled", None):
        # Tracking is proof of shipment: floor at shipped. Explicit
        # delivered/cancelled/shipped pass through untouched.
        mapped = "shipped"
    fulfillment.raw = {
        **(fulfillment.raw or {}),
        "last_report": raw or {},
        "last_status_raw": status_raw,
    }
    if tracking_number:
        fulfillment.tracking_number = tracking_number
    if tracking_url:
        fulfillment.tracking_url = tracking_url
    if carrier:
        fulfillment.carrier = carrier
    if mapped is None or mapped not in _ADAPTER_STATES:
        # Unknown provider state: persist the evidence, move nothing.
        await repository.save(db, fulfillment)
        await orders_service.record_adjustment(
            db, fulfillment.order_id, actor, {"unmapped_status": status_raw}
        )
        return fulfillment
    target = FulfillmentStatus(mapped)
    if target == fulfillment.status:
        await repository.save(db, fulfillment)
        return fulfillment
    if target not in _TRANSITIONS[fulfillment.status]:
        await repository.save(db, fulfillment)
        await orders_service.record_adjustment(
            db,
            fulfillment.order_id,
            actor,
            {"rejected_transition": f"{fulfillment.status.value}->{target.value}"},
        )
        return fulfillment
    fulfillment.status = target
    await repository.save(db, fulfillment)
    if target == FulfillmentStatus.FULFILLED or target == FulfillmentStatus.SHIPPED:
        await orders_service.mark_fulfilled(db, fulfillment.order_id, actor)
    elif target == FulfillmentStatus.DELIVERED:
        await orders_service.record_adjustment(db, fulfillment.order_id, actor, {"delivered": True})
    elif target == FulfillmentStatus.CANCELLED:
        await orders_service.record_adjustment(
            db, fulfillment.order_id, actor, {"fulfillment_cancelled_by_provider": True}
        )
    return fulfillment


async def cancel(db: AsyncSession, order_id: UUID, actor: str) -> Fulfillment:
    fulfillment = await repository.get_for_order(db, order_id)
    if fulfillment is None:
        raise FulfillmentNotFoundError(order_id)
    if fulfillment.status not in (FulfillmentStatus.CREATED, FulfillmentStatus.ROUTED):
        raise CancelNotAllowedError(fulfillment.id, fulfillment.status.value)
    adapter = registry.get(fulfillment.provider)
    await adapter.cancel_order(provider_order_id=fulfillment.provider_order_id)
    fulfillment.status = FulfillmentStatus.CANCELLED
    await repository.save(db, fulfillment)
    await orders_service.record_adjustment(
        db, fulfillment.order_id, actor, {"fulfillment_cancelled": True}
    )
    return fulfillment


async def get_for_order(db: AsyncSession, order_id: UUID) -> Fulfillment:
    fulfillment = await repository.get_for_order(db, order_id)
    if fulfillment is None:
        raise FulfillmentNotFoundError(order_id)
    return fulfillment


async def get_by_provider_id_safe(
    db: AsyncSession, provider: str, provider_order_id: str
) -> Fulfillment | None:
    """Non-raising lookup for webhook dispatch (unknown ids record, never 500)."""
    return await repository.get_by_provider_id(db, provider, provider_order_id)


async def get_for_customer(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Fulfillment:
    order = await _load_order(db, order_id)
    if order.customer_id != customer_id:
        raise OrderNotFoundError(order_id)  # cross-owner: 404, no oracle
    return await get_for_order(db, order_id)


async def upsert_variant_map(
    db: AsyncSession,
    variant_id: UUID,
    provider: str,
    provider_variant_id: str,
    print_files: dict,
    provider_refs: dict | None = None,
):
    return await repository.upsert_map(
        db, variant_id, provider, provider_variant_id, print_files, provider_refs
    )
