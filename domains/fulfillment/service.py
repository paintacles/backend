"""Fulfillment logic: paid-gated routing, guarded provider updates.

Money gate: route() calls payments.assert_paid first — no confirmed
payment, no provider call, no partial rows. Hold gate: a paid order is not
routed before fulfillment_release_at (release_order does it on schedule; an
admin needs an explicit early-release confirmation). Routing is idempotent per
order (existing fulfillment returns as-is). Provider updates only move
along the allow-list; anything else is recorded, never applied.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.config import (
    gift_audit_days,
    gift_recipient_delay_hours,
    gift_reminder_hours,
    gift_reminder_max,
)
from core.crypto import decrypt_field
from core.logging import get_logger
from domains.fulfillment import repository
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.printify import PRINTIFY_STANDARD_SHIPPING
from domains.fulfillment.errors import (
    CancelNotAllowedError,
    FulfillmentNotFoundError,
    GiftHoldActiveError,
    GiftNeedsOwnerError,
    HoldActiveError,
    HoldNotElapsedError,
    IllegalFulfillmentTransitionError,
    MissingPrintFilesError,
    MissingProviderRefsError,
    MissingVariantMapError,
)
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.ops import service as ops_service
from domains.orders import service as orders_service
from domains.orders.errors import OrderNotFoundError
from domains.orders.models import Order, OrderStatus
from domains.payments import service as payments_service
from shared.providers import (
    CreateOrder,
    FulfillmentLine,
    ProviderLineUnmapped,
    ProviderRateLimited,
    Recipient,
)

log = get_logger("paintacles.fulfillment")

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


async def _load_order(db: AsyncSession, order_id: UUID, *, lock: bool = False) -> Order:
    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    if lock:
        # Held until the transaction ends: cancel and the release to print take this same
        # lock, so a customer cancelling and the order going to print cannot interleave.
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(stmt)
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    return order


def _snapshot_phone(address: dict) -> str | None:
    """The recipient phone from the order's frozen address (stored encrypted)."""
    if address.get("phone_enc"):
        return decrypt_field(address["phone_enc"], "order.shipping_phone")
    return address.get("phone")


_RECIPIENT_KEYS = ("address_to", "recipient", "shipping_address", "shipping")
_PERSONAL = ("phone", "email", "first_name", "last_name", "address1", "address2", "zip")


def _redact_recipient(raw: object) -> object:
    """Provider payloads echo the recipient; keep the evidence, drop the personal data."""
    if isinstance(raw, dict):
        out = {}
        for key, value in raw.items():
            if key in _RECIPIENT_KEYS and isinstance(value, dict):
                out[key] = {k: ("[redacted]" if k in _PERSONAL else v) for k, v in value.items()}
            else:
                out[key] = _redact_recipient(value)
        return out
    if isinstance(raw, list):
        return [_redact_recipient(item) for item in raw]
    return raw


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def hold_ends_at(order: Order) -> datetime | None:
    """When the order's production hold (a gift's refund hold) ends, timezone-aware; None when
    it has none."""
    return _aware(order.fulfillment_release_at) if order.fulfillment_release_at else None


def awaiting_owner(order: Order, *, routed: bool, now: datetime | None = None) -> bool:
    """A gift order the owner has to send to print by hand now: paid, not sent yet, and past
    its refund hold. The review queue and the admin order detail both ask here, so they agree."""
    if not order.is_gift or order.status != OrderStatus.PAID or routed:
        return False
    ends = hold_ends_at(order)
    return ends is None or ends <= (now or datetime.now(UTC))


async def route(
    db: AsyncSession,
    order_id: UUID,
    actor: str,
    *,
    early_release: bool = False,
    now: datetime | None = None,
) -> Fulfillment:
    """Send a paid order to its provider, once it has waited out the production hold.

    Takes the order row lock first and re-checks everything under it. Automatic actors may
    not route before `fulfillment_release_at`; an admin may, only with `early_release`,
    and the bypass is ledgered.
    """
    order = await _load_order(db, order_id, lock=True)
    existing = await repository.get_for_order(db, order_id)
    if existing is not None:
        return existing
    if order.status != OrderStatus.PAID:
        raise IllegalFulfillmentTransitionError(order.status.value, "routed")
    bypassed = False
    release_at = order.fulfillment_release_at
    if order.is_gift and not actor.startswith("admin:"):
        raise GiftNeedsOwnerError(order.id)  # the owner adds the gift message by hand
    if release_at is not None and _aware(release_at) > (now or datetime.now(UTC)):
        if not actor.startswith("admin:"):
            raise HoldNotElapsedError(release_at)
        if order.is_gift:
            raise GiftHoldActiveError(release_at)  # the refund window is not for sale
        if not early_release:
            raise HoldActiveError(release_at)
        bypassed = True
    await payments_service.assert_paid(db, order_id)

    adapter = registry.get(order.provider)
    lines: list[FulfillmentLine] = []
    files_source: dict[str, str] = {}
    for item in order.items:
        if item.variant_id is None:
            # The variant was deleted after the sale: unroutable, loudly.
            raise MissingVariantMapError(item.sku, order.provider)
        # What existed at checkout is frozen: the mapping is editable, and an order
        # already sold must not print differently because someone changed it later.
        frozen = await repository.get_frozen_print_file(db, item.id)
        provider_variant_id = frozen.provider_variant_id if frozen else None
        mapped_files = [str(u) for u in frozen.urls] if frozen else []
        refs = dict(frozen.provider_refs or {}) if frozen else {}
        mapped_source = "map_snapshot" if frozen else "map_live"
        if not provider_variant_id or not mapped_files or not refs:
            # Something was missing when the order was placed. An operator mapping it afterwards is the repair for a paid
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
        # What gets printed comes from the provider mapping alone. Artwork (the product's
        # print files) is for product info; it is never read here or at checkout.
        files = mapped_files
        files_source[item.sku] = mapped_source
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
                    phone=_snapshot_phone(addr),
                ),
                lines=lines,
            ),
            **(
                {"shipping_method": PRINTIFY_STANDARD_SHIPPING}
                if adapter.name == "printify"
                else {}
            ),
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
            "create": _redact_recipient(created.raw),
            "shipping_method": PRINTIFY_STANDARD_SHIPPING if order.provider == "printify" else None,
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
    await _reconcile_shipping(db, order, result, refreshed.raw)
    if bypassed:
        await orders_service.record_adjustment(db, order.id, actor, {"hold_bypassed_by": actor})
    if order.is_gift:
        await orders_service.record_adjustment(db, order.id, actor, {"gift_sent_by": actor})
    return result


async def _reconcile_shipping(
    db: AsyncSession, order: Order, fulfillment: Fulfillment, provider_raw: dict | None
) -> None:
    """Keep what we quoted next to what the provider charged, and say so when we under-quoted."""
    quote = (order.price_breakdown or {}).get("shipping_quote") or {}
    quoted = quote.get("provider_usd_minor")
    raw = provider_raw or {}
    charged = raw.get("total_shipping")
    total_price, total_tax = raw.get("total_price"), raw.get("total_tax")
    fulfillment.raw = {
        **(fulfillment.raw or {}),
        "shipping": {
            "quoted_usd_minor": quoted,
            "provider_charged_usd_minor": charged,
            "source": quote.get("source"),
        },
        # What the provider charged in all, kept for every order so the tax estimate and the
        # bulk discounts can be checked against reality.
        "cost": {"total_price": total_price, "total_tax": total_tax, "total_shipping": charged},
    }
    await repository.save(db, fulfillment)
    if order.bulk_meta is not None:
        await _record_observed_charges(db, order, quoted, charged, total_price, total_tax)
    if isinstance(quoted, int) and isinstance(charged, int) and charged > quoted:
        await ops_service.record_failure(
            db,
            "shipping.underquoted",
            str(order.id),
            f"provider charged {charged} for shipping but {quoted} was quoted",
            {"order_id": str(order.id), "quoted": quoted, "charged": charged},
        )


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _record_observed_charges(
    db: AsyncSession,
    order: Order,
    quoted: object,
    charged: object,
    total_price: object,
    total_tax: object,
) -> None:
    """On an admin-created order, write down what the provider really charged next to what the
    floor assumed, so the owner can see whether the bulk discounts reached an order made through
    the API and correct the tax estimate. A figure the provider did not return is left null,
    never guessed. The field names are the provider's documented ones, to be confirmed on the
    first real order."""
    quoted_i, charged_i = _int_or_none(quoted), _int_or_none(charged)
    price_i, tax_i = _int_or_none(total_price), _int_or_none(total_tax)
    catalog = sum((item.cost_minor or 0) * item.quantity for item in order.items)
    known_cost = all(item.cost_minor is not None for item in order.items)
    product_charged = (
        price_i - charged_i - tax_i
        if price_i is not None and charged_i is not None and tax_i is not None
        else None
    )
    order.bulk_meta = {
        **(order.bulk_meta or {}),
        "observed": {
            "shipping_quoted": quoted_i,
            "shipping_charged": charged_i,
            # The quote already carries the bulk shipping discount, so a charge at or under it
            # means the discount applied to the real order too.
            "shipping_discount_applied": (
                charged_i <= quoted_i if quoted_i is not None and charged_i is not None else None
            ),
            "product_cost_catalog": catalog if known_cost else None,
            "product_cost_charged": product_charged,
            "product_discount_applied": (
                product_charged < catalog if product_charged is not None and known_cost else None
            ),
            "tax_charged": tax_i,
        },
    }
    await db.flush()


# -- the automatic release ------------------------------------------------------------------

RELEASE_BATCH = 5  # small: each release holds the order lock across a provider call
_BACKOFF_BASE = timedelta(minutes=5)
_BACKOFF_CAP = timedelta(hours=6)


async def release_order(db: AsyncSession, order_id: UUID, now: datetime | None = None) -> str:
    """Send one held order to print if (and only if) it is due. Returns what happened:
    noop, not_due, manual, review, retry_later or ambiguous or routed.

    Failures where nothing was sent are retried later with backoff. A failure whose outcome
    is unknown (the request may have reached the provider) is NEVER retried automatically:
    a retry could create a second provider order, so the order is left for an admin.
    """
    from domains.payments import repository as payments_repo

    now = now or datetime.now(UTC)
    order = await _load_order(db, order_id, lock=True)
    if order.status != OrderStatus.PAID:
        return "noop"
    if order.is_gift:
        return "gift"  # waits for the owner, who sends it by hand once the message is typed
    release_at = order.fulfillment_release_at
    if release_at is None:
        return "manual"  # handed to a person (ambiguous release, or cleared by an admin)
    if _aware(release_at) > now:
        return "not_due"
    if await repository.get_for_order(db, order_id) is not None:
        return "noop"
    # Ambiguity goes to a person, never to an automatic action.
    rationale = (order.price_breakdown or {}).get("provider_rationale", "")
    if rationale.startswith("no provider holds stock"):
        return "review"
    payment = await payments_repo.get_payment_for_order(db, order_id)
    if payment is not None and await payments_repo.has_open_case(db, payment.id):
        return "review"
    try:
        async with db.begin_nested():
            await route(db, order_id, "system:auto-release", now=now)
    except (
        MissingProviderRefsError,
        MissingVariantMapError,
        MissingPrintFilesError,
        ProviderRateLimited,
    ) as exc:
        row = await ops_service.record_failure(
            db,
            "fulfillment.auto_release",
            str(order_id),
            f"{type(exc).__name__}: {exc}",
            {"order_id": str(order_id)},
        )
        delay = min(_BACKOFF_BASE * (2**row.attempts), _BACKOFF_CAP)
        order = await _load_order(db, order_id, lock=True)
        order.fulfillment_release_at = now + delay
        await db.flush()
        await ops_service.enqueue_once(
            db,
            "fulfillment.release_order",
            {"order_id": str(order_id)},
            dedupe_key=f"order:{order_id}:release",
        )
        return "retry_later"
    except Exception as exc:  # noqa: BLE001 - unknown outcome: stop automating, tell a person
        await ops_service.record_failure(
            db,
            "fulfillment.auto_release_ambiguous",
            str(order_id),
            f"{type(exc).__name__}: {exc}",
            {"order_id": str(order_id)},
        )
        order = await _load_order(db, order_id, lock=True)
        order.fulfillment_release_at = None
        await db.flush()
        return "ambiguous"
    return "routed"


async def remind_owner_of_gift(
    db: AsyncSession, order_id: UUID, now: datetime | None = None, attempt: int = 1
) -> str:
    """Email the owners that a gift order is still waiting for them. Returns `sent`, `noop`
    when there is nothing to remind about (cancelled, refunded, already sent to print), or
    `skipped` when no owner could be written to (every address suppressed).

    While the order still waits, the next reminder is queued `GIFT_REMINDER_HOURS` later, up to
    `GIFT_REMINDER_MAX` in all (`attempt` counts from 1). A reminder nobody could receive still
    counts: an owner may be reachable by the next one."""
    from workers import dispatch

    now = now or datetime.now(UTC)
    order = await _load_order(db, order_id)
    if not order.is_gift or order.status != OrderStatus.PAID:
        return "noop"
    if await repository.get_for_order(db, order_id) is not None:
        return "noop"
    waited_since = order.fulfillment_release_at or order.created_at
    hours = max(int((now - _aware(waited_since)).total_seconds() // 3600), 0)
    queued = await dispatch.enqueue_staff_alert(
        db,
        kind="gift_waiting",
        dedupe=f"gift:{order.id}:reminder" + (f":{attempt}" if attempt > 1 else ""),
        order_number=order.order_number,
        hours=hours,
    )
    if attempt < gift_reminder_max():
        await ops_service.enqueue_once(
            db,
            "gift.remind_owner",
            {"order_id": str(order.id), "attempt": attempt + 1},
            dedupe_key=f"order:{order.id}:gift-reminder:{attempt + 1}",
            run_at=now + timedelta(hours=gift_reminder_hours()),
        )
    return "sent" if queued else "skipped"


async def _schedule_gift_check_in(db: AsyncSession, order_id: UUID) -> None:
    """The one email to a gift's recipient is queued when the gift is delivered, for a little
    later. Only the order id travels: the address is read, used and dropped at send time."""
    order = await _load_order(db, order_id)
    if not order.is_gift or not order.gift_recipient_email:
        return
    await ops_service.enqueue_once(
        db,
        "gift.recipient_check_in",
        {"order_id": str(order_id)},
        dedupe_key=f"order:{order_id}:gift-check-in",
        run_at=datetime.now(UTC) + timedelta(hours=gift_recipient_delay_hours()),
    )


async def send_gift_check_in(db: AsyncSession, order_id: UUID) -> str:
    """Send the recipient their one "have you received your gift?" email, then move their
    address off the order into its audit record. Returns `sent`, `skipped` when the address is suppressed (it is dropped), or
    `noop` when there is nobody to write to (no address, the order was cancelled or refunded,
    the gift is not delivered).

    The order is read without its row lock and locked only to drop the address after the
    send, so cancel, refunds and the release never wait on the email provider. The send is
    once per order (its dedupe key), so a run racing this one cannot write twice."""
    from domains.notify import service as notify_service
    from domains.notify.rendering import render
    from shared.notify import notifier_from_env

    order = await _load_order(db, order_id)
    address = order.gift_recipient_email
    if not order.is_gift or not address:
        return "noop"
    if order.status in (OrderStatus.CANCELLED, OrderStatus.REFUNDED):
        await _forget_gift_email_locked(db, order_id, order.status.value)
        return "noop"
    shipment = await repository.get_for_order(db, order_id)
    if shipment is None or shipment.status != FulfillmentStatus.DELIVERED:
        return "noop"  # not delivered (yet): the address is kept until it is, or expires
    skip = await notify_service.skip_reason(
        db, template="gift_check_in", to_email=address, customer_id=None
    )
    if skip is not None:
        await _forget_gift_email_locked(db, order_id, "suppressed")
        return "skipped"
    name = order.gift_recipient_name or ""
    subject, html, text = render("gift_check_in", {"name": name, "keep_days": gift_audit_days()})
    port = notifier_from_env()
    try:
        await notify_service.send_email(
            db,
            port,
            dedupe_key=f"order:{order_id}:gift-check-in",
            to_email=address,
            to_name=name,
            subject=subject,
            html=html,
            text=text,
        )
    finally:
        await port.aclose()
    await _forget_gift_email_locked(db, order_id, "sent")
    return "sent"


async def _forget_gift_email_locked(db: AsyncSession, order_id: UUID, reason: str) -> bool:
    """Move the recipient's address off the order (into its audit record) under the order's
    row lock. False when it was already gone."""
    order = await _load_order(db, order_id, lock=True)
    if not order.gift_recipient_email:
        return False
    await orders_service.forget_recipient_email(db, order, reason)
    return True


async def forget_gift_email(db: AsyncSession, order_id: UUID) -> str:
    """The expiry: drop the recipient's address if it was never used."""
    return "forgotten" if await _forget_gift_email_locked(db, order_id, "expired") else "noop"


async def release_due(
    db: AsyncSession, limit: int = RELEASE_BATCH, now: datetime | None = None
) -> dict:
    """Backstop sweep: release every held order whose time has come (the per-order task is the
    primary path; this catches a lost task)."""
    now = now or datetime.now(UTC)
    ids = (
        (
            await db.execute(
                select(Order.id)
                .where(
                    Order.status == OrderStatus.PAID,
                    Order.is_gift.is_(False),
                    Order.fulfillment_release_at.is_not(None),
                    Order.fulfillment_release_at <= now,
                )
                .order_by(Order.fulfillment_release_at, Order.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    counts: dict[str, int] = {}
    for order_id in ids:
        outcome = await release_order(db, order_id, now)
        counts[outcome] = counts.get(outcome, 0) + 1
    return {"examined": len(ids), **counts}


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
        "last_report": _redact_recipient(raw or {}),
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
    previous = fulfillment.status
    fulfillment.status = target
    await repository.save(db, fulfillment)
    if target == FulfillmentStatus.FULFILLED or target == FulfillmentStatus.SHIPPED:
        # A provider may report fulfilled and then shipped: the order is already fulfilled
        # by the first report, and a second transition would be illegal.
        order = await _load_order(db, fulfillment.order_id)
        if order.status != OrderStatus.FULFILLED:
            await orders_service.mark_fulfilled(db, fulfillment.order_id, actor)
        if target == FulfillmentStatus.SHIPPED and previous != FulfillmentStatus.SHIPPED:
            await _email_customer(db, fulfillment, "shipped")
    elif target == FulfillmentStatus.DELIVERED:
        await orders_service.record_adjustment(db, fulfillment.order_id, actor, {"delivered": True})
        await _email_customer(db, fulfillment, "delivered")
        await _open_review_window(db, fulfillment.order_id)
        await _schedule_gift_check_in(db, fulfillment.order_id)
    elif target == FulfillmentStatus.CANCELLED:
        await orders_service.record_adjustment(
            db, fulfillment.order_id, actor, {"fulfillment_cancelled_by_provider": True}
        )
    return fulfillment


async def _open_review_window(db: AsyncSession, order_id: UUID) -> None:
    """Delivery lets the customer review what they received. A failure here is recorded and
    never blocks the delivery update: the provider will not resend it, and a missing review
    window is recoverable (an admin can record a review by hand), a lost delivery is not."""
    from domains.ops import service as ops_service
    from domains.reviews import service as reviews_service

    try:
        async with db.begin_nested():
            await reviews_service.open_requests_for_order(db, order_id)
    except Exception as exc:
        log.exception("reviews.open_requests failed order=%s", order_id)
        await ops_service.record_failure(
            db, "reviews.open_requests", str(order_id), f"{type(exc).__name__}: {exc}", {}
        )


async def _email_customer(db: AsyncSession, fulfillment: Fulfillment, kind: str) -> None:
    """Shipped / delivered notice, written with the status change (deduped per order)."""
    from workers import dispatch

    order = await _load_order(db, fulfillment.order_id)
    contact = await orders_service.customer_contact(db, order.customer_id)
    if contact is None:
        return
    if kind == "shipped":
        await dispatch.enqueue_order_shipped(
            db,
            order_id=order.id,
            order_number=order.order_number,
            to_email=contact[0],
            to_name=contact[1],
            carrier=fulfillment.carrier,
            tracking_number=fulfillment.tracking_number,
            tracking_url=fulfillment.tracking_url,
            customer_id=order.customer_id,
        )
    else:
        await dispatch.enqueue_order_delivered(
            db,
            order_id=order.id,
            order_number=order.order_number,
            to_email=contact[0],
            to_name=contact[1],
            customer_id=order.customer_id,
        )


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
